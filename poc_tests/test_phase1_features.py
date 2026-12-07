"""
[InfluenceOps Phase 1 A안] poc_tests/test_phase1_features.py
==============================================================================
기술 검증(PoC) 단위 테스트 스위트
  1. .xlsx / .csv / .txt 대량 파일 인스타그램 핸들 파싱 테스트
  2. 기존 분석 결과 기반 타 캠페인 고속 재분석 (re-analyze) 로직 테스트
  3. 1:1 맞춤형 섭외 DM 자동 생성 (generate-dm) 엔진 테스트
  4. FastAPI TestClient를 통한 신규 REST API 엔드포인트 연동 테스트
==============================================================================
"""

import io
import json
import os
import sys
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

# backend 모듈 import 경로 추가
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "backend"))

from database import Base, engine, get_db
import models
import schemas
from auth_utils import create_access_token, hash_password
from main import app
from routers.campaigns import _parse_instagram_ids
from services.influencer_analyzer import (
    _apply_quality_and_coherence_guardrail,
    _build_grid_collage_b64,
    _compute_ad_post_stats,
    _run_track1_gemini_screening,
    generate_outreach_dm,
    reanalyze_single_candidate,
)


@pytest.fixture(scope="module")
def setup_db():
    """테스트용 DB 테이블 생성"""
    Base.metadata.create_all(bind=engine)
    yield
    # 필요시 정리


@pytest.fixture(scope="module")
def test_client(setup_db):
    """FastAPI TestClient"""
    return TestClient(app)


# ==============================================================================
# 1. 파일 파싱 단위 테스트 (.xlsx, .csv, .txt)
# ==============================================================================
def test_xlsx_parsing_handles():
    """엑셀(.xlsx) 파일 내 셀에서 @handle, URL, 일반 텍스트가 정상 추출되는지 검증"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "인플루언서_후보"

    # 헤더 행
    ws.append(["instagram_id", "메모", "팔로워"])
    # 데이터 행
    ws.append(["@dailyjenna", "뷰티/스킨케어", "1.2만"])
    ws.append(["https://www.instagram.com/mew_demure/", "데일리 메이크업", "8천"])
    ws.append(["innimsrm", "자연광 감성", "5천"])
    ws.append(["", None, "빈칸"])
    ws.append(["@dailyjenna", "중복 후보", "1.2만"])  # 중복은 1번만 포함되어야 함

    buf = io.BytesIO()
    wb.save(buf)
    raw_bytes = buf.getvalue()

    extracted = _parse_instagram_ids(raw_bytes, "candidates_test.xlsx")
    assert "dailyjenna" in extracted
    assert "mew_demure" in extracted
    assert "innimsrm" in extracted
    assert len(extracted) == 3, f"중복 제거 및 정제 후 3명이어야 함: {extracted}"


def test_csv_and_txt_parsing_handles():
    """.csv 및 .txt 파일에서도 핸들이 정상 추출되는지 회귀 테스트"""
    csv_text = "instagram_id,note\n@chohappy,마케터\nhttps://instagram.com/pure_skin_lab,연구소\n"
    csv_bytes = csv_text.encode("utf-8")
    extracted_csv = _parse_instagram_ids(csv_bytes, "sample.csv")
    assert "chohappy" in extracted_csv
    assert "pure_skin_lab" in extracted_csv

    txt_text = "@beauty_star\nclean_glow\nhttps://www.instagram.com/aesthetic_mood/\n"
    txt_bytes = txt_text.encode("utf-8")
    extracted_txt = _parse_instagram_ids(txt_bytes, "sample.txt")
    assert "beauty_star" in extracted_txt
    assert "clean_glow" in extracted_txt
    assert "aesthetic_mood" in extracted_txt


# ==============================================================================
# 2. 타 캠페인 고속 재분석 로직 단위 테스트 (re-analyze)
# ==============================================================================
def test_reanalyze_candidate_logic():
    """인스타그램 재크롤링 없이 기존 결과를 기반으로 새 캠페인 가이드라인에 맞춰 재분석되는지 검증"""
    import asyncio

    existing_result = {
        "instagram_id": "dailyjenna",
        "full_name": "제나 / 스킨케어",
        "followers_count": 18500,
        "posts_count": 210,
        "engagement_rate": 3.8,
        "primary_format": "REELS",
        "one_line_verdict": "자연스러운 무드와 높은 진정성",
        "thumbnails_json": json.dumps(["https://example.com/thumb1.jpg", "https://example.com/thumb2.jpg"]),
    }

    target_campaign_appeal = (
        "1. 비건 립밤 제품 컬러 발색 1컷 필수\n"
        "2. 끈적임 없는 멜팅 텍스처 강조\n"
        "3. 과도한 형광 조명 지양, 내추럴 무드"
    )

    re_res = asyncio.run(
        reanalyze_single_candidate(
            existing_result=existing_result,
            brand_dna="내추럴 비건 뷰티 브랜드 DNA",
            target_campaign_appeal=target_campaign_appeal,
            target_preferred_format="REELS",
        )
    )

    assert re_res["instagram_id"] == "dailyjenna"
    assert re_res["followers_count"] == 18500
    assert 0 <= re_res["overall_match_percentage"] <= 100
    assert re_res["fit_status"] in ["APPROVE", "CREATIVE_EXCEPTION", "REVIEW_NEEDED", "REJECT", "DATA_INSUFFICIENT"]
    assert len(re_res["one_line_verdict"]) > 0
    assert len(re_res["rationale_bullets"]) >= 1
    assert re_res["track_stage_completed"] == "RE_ANALYZED_CACHE"


# ==============================================================================
# 3. 1:1 맞춤형 섭외 DM 자동 생성 단위 테스트 (generate-dm)
# ==============================================================================
def test_generate_outreach_dm_logic():
    """인플루언서 특성과 제품 정보가 조화된 DM 초안이 올바르게 생성되는지 검증"""
    import asyncio

    dm_res = asyncio.run(
        generate_outreach_dm(
            instagram_id="dailyjenna",
            influencer_name="제나",
            product_name="저자극 시카 수분 앰플",
            campaign_title="봄맞이 수분 앰플 1차 캠페인",
            campaign_appeal="1. 제품 제형 컷 필수 2. 맑은 자연광 무드",
            one_line_verdict="맑고 깨끗한 피드 톤앤매너와 높은 진정성",
            rationale_bullets=["자연광 기반 촬영 감도 우수", "댓글 소통 진정성 높음"],
            primary_format="REELS",
            brand_name="클린랩 코스메틱",
            tone="FRIENDLY_PROFESSIONAL",
            additional_point="이번 봄 신제품 론칭 사전 체험단 초대",
            product_url="https://cleanlab.example.com/products/cica-ampoule",
        )
    )

    assert "dm_subject" in dm_res
    assert "dm_text" in dm_res
    assert len(dm_res["dm_subject"]) > 5
    assert len(dm_res["dm_text"]) > 30
    assert "@dailyjenna" in dm_res["dm_text"] or "제나" in dm_res["dm_text"]
    assert "시카 수분 앰플" in dm_res["dm_text"] or "클린랩" in dm_res["dm_text"]
    # 기본 무상 시딩 모드에서는 원고료 여지 문구가 절대 포함되면 안 됨
    assert "원고료" not in dm_res["dm_text"]
    # 제품 링크가 하단에 자동 첨부되어야 함
    assert "https://cleanlab.example.com/products/cica-ampoule" in dm_res["dm_text"]


def test_zero_feed_or_private_blocked_in_track1():
    """게시물 0개 또는 수집된 미디어/캡션 0건 계정은 Track 1에서 즉시 차단되어 환각 적합 판정이 나지 않는지 검증"""
    import asyncio

    empty_profile = {
        "instagram_id": "empty_ghost_user",
        "full_name": "empty_ghost_user",
        "is_private": False,
        "followers_count": 3200,
        "posts_count": 0,
        "engagement_rate": 0.0,
        "bio": "",
        "captions": [],
        "image_urls": [],
        "b64_images": [],
        "source": "instagram_live_meta",
    }
    res, *_ = asyncio.run(_run_track1_gemini_screening(empty_profile, "클린 뷰티 브랜드 DNA"))
    assert res.passed is False
    assert res.is_private is True

    unfetchable_profile = {
        **empty_profile,
        "posts_count": 50,
        "source": "fetch_unavailable",
    }
    res2, *_ = asyncio.run(_run_track1_gemini_screening(unfetchable_profile, "클린 뷰티 브랜드 DNA"))
    assert res2.passed is False
    assert res2.is_private is True


def test_grid_collage_and_quality_guardrails():
    """3x3/2x2 그리드 콜라주 합성, 협찬 비율 계산, 잡 계정(REJECT)·고퀄 협찬(REVIEW_NEEDED) 가드레일 검증"""
    from PIL import Image

    # 1) 2x2 및 3x3 그리드 콜라주 합성 테스트
    sample_imgs = []
    for i in range(9):
        buf = io.BytesIO()
        Image.new("RGB", (120, 120), (i * 25, 100, 150)).save(buf, format="JPEG")
        sample_imgs.append(buf.getvalue())

    collage_9 = _build_grid_collage_b64(sample_imgs)
    assert collage_9 and collage_9.startswith("data:image/jpeg;base64,")
    collage_4 = _build_grid_collage_b64(sample_imgs[:4])
    assert collage_4 and collage_4.startswith("data:image/jpeg;base64,")
    assert _build_grid_collage_b64(sample_imgs[:2]) is None

    # 2) 정량 협찬 비율 계산 테스트
    ad_stats = _compute_ad_post_stats(
        ["#협찬 시카 앰플 리뷰", "#제품제공 선크림 후기", "오늘 카페 나들이", "#체험단 립밤 후기"]
    )
    assert ad_stats["ad_count"] == 3
    assert ad_stats["total_captions"] == 4
    assert ad_stats["ad_ratio_pct"] == 75.0

    # 3) 잡 계정(UNFOCUSED_MISC) -> 강제 REJECT (48% 이하)
    misc_eval = schemas.InfluencerAIOutputSchema(
        overall_match_percentage=82,
        fit_status="APPROVE",
        one_line_verdict="테스트 요약 문장입니다.",
        feed_coherence="UNFOCUSED_MISC",
        ad_saturation="MODERATE",
        rationale_bullets=["테스트 근거"],
        media_analysis=[
            schemas.FrameAnalysisItem(
                aesthetic_score=5,
                texture_rendering="MODERATE_EDIT",
                lifestyle_context="IRRELEVANT",
                scene_type_kr="잡다한 일상 컷",
            )
        ],
    )
    guarded_misc = _apply_quality_and_coherence_guardrail(misc_eval, ad_stats)
    assert guarded_misc.fit_status == "REJECT"
    assert guarded_misc.overall_match_percentage <= 48

    # 4) 고퀄리티 협찬 도배(HIGH_QUALITY_AD) -> 강제 REVIEW_NEEDED (60~74%)
    hq_ad_eval = schemas.InfluencerAIOutputSchema(
        overall_match_percentage=88,
        fit_status="APPROVE",
        one_line_verdict="협찬 비중이 높지만 결과물이 매우 우수합니다.",
        feed_coherence="FOCUSED_NICHE",
        ad_saturation="HIGH_QUALITY_AD",
        rationale_bullets=["촬영 감도 우수"],
        media_analysis=[
            schemas.FrameAnalysisItem(
                aesthetic_score=9,
                texture_rendering="NATURAL_GLOW",
                lifestyle_context="BEAUTY_HIGH_INVOLVEMENT",
                scene_type_kr="고퀄 제품 연출 컷",
            )
        ],
    )
    guarded_hq = _apply_quality_and_coherence_guardrail(hq_ad_eval, ad_stats)
    assert guarded_hq.fit_status == "REVIEW_NEEDED"
    assert 60 <= guarded_hq.overall_match_percentage <= 74

    # 5) 감각적인 라이프스타일(MIXED_LIFESTYLE + 적정 협찬) -> 과필터링 없이 APPROVE 유지
    lifestyle_eval = schemas.InfluencerAIOutputSchema(
        overall_match_percentage=84,
        fit_status="APPROVE",
        one_line_verdict="톤앤매너가 통일된 감각적 라이프스타일 피드입니다.",
        feed_coherence="MIXED_LIFESTYLE",
        ad_saturation="LOW",
        rationale_bullets=["자연광 톤 통일"],
        media_analysis=[
            schemas.FrameAnalysisItem(
                aesthetic_score=8,
                texture_rendering="NATURAL_GLOW",
                lifestyle_context="DAILY_CASUAL",
                scene_type_kr="자연광 데일리 컷",
            )
        ],
    )
    guarded_life = _apply_quality_and_coherence_guardrail(lifestyle_eval, {"ad_count": 1, "total_captions": 10, "ad_ratio_pct": 10.0})
    assert guarded_life.fit_status == "APPROVE"
    assert guarded_life.overall_match_percentage == 84

    # 6) AI 크리에이터 + 실사 후기 전용(EXCLUDE_AI_CREATOR) -> 강제 REJECT (35% 이하)
    ai_creator_eval = schemas.InfluencerAIOutputSchema(
        overall_match_percentage=85,
        fit_status="APPROVE",
        one_line_verdict="AI 가상 모델 화보 중심 계정입니다.",
        feed_coherence="FOCUSED_NICHE",
        ad_saturation="LOW",
        creator_authenticity="AI_CREATOR",
        authenticity_note="프로필에 가상인간 AI 모델 명시",
        rationale_bullets=["AI 생성 비주얼 퀄리티 높음"],
        media_analysis=[
            schemas.FrameAnalysisItem(
                aesthetic_score=8,
                texture_rendering="MODERATE_EDIT",
                lifestyle_context="BEAUTY_HIGH_INVOLVEMENT",
                scene_type_kr="AI 생성 화보 컷",
            )
        ],
    )
    guarded_ai_exclude = _apply_quality_and_coherence_guardrail(
        ai_creator_eval.model_copy(deep=True),
        {"ad_count": 0, "total_captions": 5, "ad_ratio_pct": 0.0},
        ai_creator_policy="EXCLUDE_AI_CREATOR",
    )
    assert guarded_ai_exclude.fit_status == "REJECT"
    assert guarded_ai_exclude.overall_match_percentage <= 35

    # 7) AI 크리에이터 + 정보성/콘텐츠 협업 허용(ALLOW_AI_CREATOR) -> 감점 없이 APPROVE 유지
    guarded_ai_allow = _apply_quality_and_coherence_guardrail(
        ai_creator_eval.model_copy(deep=True),
        {"ad_count": 0, "total_captions": 5, "ad_ratio_pct": 0.0},
        ai_creator_policy="ALLOW_AI_CREATOR",
    )
    assert guarded_ai_allow.fit_status == "APPROVE"
    assert guarded_ai_allow.overall_match_percentage == 85
    assert guarded_ai_allow.creator_authenticity == "AI_CREATOR"

    # 8) AI 생성 의심(AI_SUSPECTED) -> 자동 탈락 금지 (경고 배지용)
    ai_suspected_eval = ai_creator_eval.model_copy(deep=True)
    ai_suspected_eval.creator_authenticity = "AI_SUSPECTED"
    guarded_suspected = _apply_quality_and_coherence_guardrail(
        ai_suspected_eval,
        {"ad_count": 0, "total_captions": 5, "ad_ratio_pct": 0.0},
        ai_creator_policy="EXCLUDE_AI_CREATOR",
    )
    assert guarded_suspected.fit_status == "APPROVE"
    assert guarded_suspected.creator_authenticity == "AI_SUSPECTED"


# ==============================================================================
# 4. REST API E2E 엔드포인트 연동 테스트 (FastAPI TestClient)
# ==============================================================================
def test_e2e_api_flow(test_client):
    """회원가입 -> 캠페인 2개 생성 -> .xlsx 파일 업로드 -> 타 캠페인 재분석 -> DM 생성 E2E 테스트"""
    # 1. 회원가입 및 토큰 획득
    test_email = f"poc_tester_{os.getpid()}@influenceops.ai"
    reg_res = test_client.post(
        "/api/auth/signup",
        json={
            "email": test_email,
            "password": "Password1234!",
            "company_name": "클린뷰티 랩",
            "brand_url": "https://www.innisfree.com",
        },
    )
    assert reg_res.status_code in (200, 201)
    token = reg_res.json().get("access_token")
    if not token:
        # 로그인 시도
        login_res = test_client.post("/api/auth/login", json={"email": test_email, "password": "Password1234!"})
        token = login_res.json()["access_token"]

    headers = {"Authorization": f"Bearer {token}"}

    # 2. 캠페인 A 생성
    camp_a_res = test_client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "title": "수분 앰플 캠페인 A",
            "product_name": "시카 수분 앰플",
            "preferred_format": "REELS",
            "campaign_appeal": "1. 제형 컷 필수 2. 자연광 3. 비건 키워드",
        },
    )
    assert camp_a_res.status_code == 201
    camp_a_id = camp_a_res.json()["id"]

    # 3. 캠페인 B 생성
    camp_b_res = test_client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "title": "비건 선크림 캠페인 B",
            "product_name": "노세범 톤업 선크림",
            "preferred_format": "FEED",
            "campaign_appeal": "1. 백탁 없는 발림성 2. 피부 톤 보정 전후 3. 야외 연출",
        },
    )
    assert camp_b_res.status_code == 201
    camp_b_id = camp_b_res.json()["id"]

    # 4. .xlsx 파일 업로드 (/upload-file 엔드포인트 검증)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["instagram_id"])
    ws.append(["@dailyjenna"])
    ws_buf = io.BytesIO()
    wb.save(ws_buf)
    ws_buf.seek(0)

    upload_res = test_client.post(
        f"/api/campaigns/{camp_a_id}/upload-file",
        headers=headers,
        files={"file": ("candidates.xlsx", ws_buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert upload_res.status_code == 200
    upload_data = upload_res.json()
    assert upload_data["total_uploaded"] >= 1
    assert len(upload_data["results"]) >= 1
    result_a_id = upload_data["results"][0]["id"]

    # 5. 다른 캠페인에서 재분석 (/api/results/{result_id}/re-analyze)
    re_res = test_client.post(
        f"/api/results/{result_a_id}/re-analyze",
        headers=headers,
        json={"target_campaign_id": camp_b_id},
    )
    assert re_res.status_code == 200
    re_data = re_res.json()
    assert re_data["target_campaign_id"] == camp_b_id
    assert re_data["result"]["instagram_id"] == "dailyjenna"

    # 6. 1:1 맞춤형 섭외 DM 생성 (/api/results/{result_id}/generate-dm)
    dm_api_res = test_client.post(
        f"/api/results/{result_a_id}/generate-dm",
        headers=headers,
        json={"tone": "FRIENDLY_PROFESSIONAL", "additional_point": "신제품 사전 체험단 초대"},
    )
    assert dm_api_res.status_code == 200
    dm_data = dm_api_res.json()
    assert "dm_subject" in dm_data
    assert "dm_text" in dm_data
    assert len(dm_data["dm_text"]) > 20
