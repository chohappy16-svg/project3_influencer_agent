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
