"""
[InfluenceOps Phase 2 - Step 3] poc_tests/test_step3_fulfillment.py
==============================================================================
E2E 사후 관리 워크플로우 (섭외 협상 · 배송/일정 · 사후 콘텐츠 검수 · 사람 최종 승인) 테스트
  1. 발송일(shipped_at) 기반 업로드 마감일(+7일) 자동 계산 검증
  2. AI 사후 검수(공정위 표기 + 가이드라인 + 3초룰/PAS/CTA) 로직 검증
  3. FastAPI TestClient E2E 검증:
     PATCH /operations -> POST /fulfillment-check -> PATCH /human-confirm -> GET /results
==============================================================================
"""

import asyncio
import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "backend"))

from database import Base, SessionLocal, engine
import models
from main import app
from routers.fulfillment import _calc_default_due_date
from services.fulfillment_checker import run_fulfillment_check


def test_auto_due_date_plus_7_days():
    """발송일 입력 시 +7일 업로드 마감일 자동 계산 검증"""
    assert _calc_default_due_date("2026-12-02") == "2026-12-09"
    assert _calc_default_due_date("2026-12-28") == "2027-01-04"
    assert _calc_default_due_date("invalid") is None


def test_fulfillment_check_logic_ftc_and_quality():
    """공정위 표기(#협찬) 포함/누락에 따른 사후 검수 결과 및 수정 요청 DM 생성 검증"""
    report_pass = asyncio.run(
        run_fulfillment_check(
            instagram_id="dailyjenna",
            product_name="저자극 시카 수분 앰플",
            campaign_appeal="1. 제품 패키지 노출 2. 제형 컷 포함 3. #협찬 표기 필수",
            submitted_post_url="",
            manual_caption="#협찬 #제품제공 민감한 피부에도 순하게 스며드는 시카 수분 앰플 후기! 제형이 쫀쫀하고 좋아요.",
        )
    )
    assert report_pass.overall_status == "PASS"
    assert any(item.is_passed for item in report_pass.compliance_items)
    assert report_pass.quality.re_collaboration_grade in ("S", "A", "B", "C")
    assert 0 <= report_pass.quality.hook_3sec_score <= 100

    report_missing_ftc = asyncio.run(
        run_fulfillment_check(
            instagram_id="dailyjenna",
            product_name="저자극 시카 수분 앰플",
            campaign_appeal="1. #협찬 표기 필수",
            submitted_post_url="",
            manual_caption="오늘 날씨 너무 좋네요~ 수분 앰플 발라봤어요!",
        )
    )
    assert report_missing_ftc.overall_status in ("REVISION_NEEDED", "FAIL")
    assert "협찬" in report_missing_ftc.revision_dm_draft or "제품제공" in report_missing_ftc.revision_dm_draft


def test_step3_e2e_api_flow():
    """PATCH /operations -> POST /fulfillment-check -> PATCH /human-confirm -> GET /results E2E 검증"""
    Base.metadata.create_all(bind=engine)
    client = TestClient(app)

    email = f"step3_tester_{os.getpid()}@influenceops.ai"
    client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "Password1234!",
            "company_name": "스텝3 테스트랩",
            "brand_url": "https://www.innisfree.com",
        },
    )
    login_res = client.post("/api/auth/login", json={"email": email, "password": "Password1234!"})
    assert login_res.status_code == 200
    token = login_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    camp_res = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "title": "12월 시카 앰플 사후관리 테스트",
            "product_name": "저자극 시카 수분 앰플",
            "preferred_format": "REELS",
            "campaign_appeal": "1. 제품 패키지 노출 2. 제형 컷 포함 3. #협찬 표기 필수",
        },
    )
    assert camp_res.status_code == 201
    camp_id = camp_res.json()["id"]

    # 테스트용 후보 1건 직접 시딩 (크롤링 지연 없이 Step 3 API 집중 검증)
    db = SessionLocal()
    try:
        row = models.InfluencerResult(
            campaign_id=camp_id,
            instagram_id="step3_creator",
            full_name="스텝3 크리에이터",
            followers_count=22000,
            posts_count=150,
            engagement_rate=3.2,
            influencer_tier="마이크로 핵심 (1.5만~5만)",
            primary_format="REELS",
            recommended_fee="15만~25만 원 (릴스)",
            overall_match_percentage=88,
            fit_status="APPROVE",
            approval_state="APPROVED",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        result_id = row.id
    finally:
        db.close()

    # 1) 섭외 상태 · 메모 · 운송장 · 발송일(+7일 마감일 자동 계산) 저장
    op_res = client.patch(
        f"/api/results/{result_id}/operations",
        headers=headers,
        json={
            "negotiation_status": "ACCEPTED",
            "negotiation_memo": "본품 2개 추가 제공 조건으로 릴스 1건 확정",
            "tracking_carrier": "CJ대한통운",
            "tracking_number": "1234-5678-9012",
            "shipped_at": "2026-12-02",
        },
    )
    assert op_res.status_code == 200
    op_data = op_res.json()
    assert op_data["negotiation_status"] == "ACCEPTED"
    assert op_data["tracking_number"] == "123456789012"
    assert op_data["due_date"] == "2026-12-09"

    # 2) 업로드 콘텐츠 사후 AI 검수 실행
    fc_res = client.post(
        f"/api/results/{result_id}/fulfillment-check",
        headers=headers,
        json={
            "submitted_post_url": "https://www.instagram.com/reel/Cxyz12345/",
            "manual_caption": "#협찬 #제품제공 민감성 피부에 딱 맞는 저자극 시카 수분 앰플! 제형이 너무 촉촉해요. 프로필 링크에서 확인하세요!",
        },
    )
    assert fc_res.status_code == 200
    fc_data = fc_res.json()
    assert fc_data["report"]["overall_status"] in ("PASS", "REVISION_NEEDED", "FAIL")
    assert len(fc_data["report"]["compliance_items"]) >= 1
    assert fc_data["is_human_confirmed"] is False

    # 3) 마케터 최종 검수 승인 확정 (Human-in-the-Loop)
    hc_res = client.patch(
        f"/api/results/{result_id}/human-confirm",
        headers=headers,
        json={"is_human_confirmed": True},
    )
    assert hc_res.status_code == 200
    assert hc_res.json()["is_human_confirmed"] is True

    # 4) GET /results에 모든 Step 3 필드가 반영되어 내려오는지 확인
    list_res = client.get(f"/api/campaigns/{camp_id}/results", headers=headers)
    assert list_res.status_code == 200
    item = list_res.json()[0]
    assert item["negotiation_status"] == "ACCEPTED"
    assert item["due_date"] == "2026-12-09"
    assert item["fulfillment_report"] is not None
    assert item["is_human_confirmed"] is True
