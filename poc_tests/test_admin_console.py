"""
[InfluenceOps] poc_tests/test_admin_console.py
관리자 콘솔 RBAC 권한 검증, 회원 관리(권한/정지), 전체 캠페인 및 토큰 집계 API 자동 검증
"""

import os
import sys
from pathlib import Path

os.environ["ACTIVE_DB_MODE"] = "sqlite"

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import models  # noqa: E402
from auth_utils import create_access_token, hash_password  # noqa: E402
from database import get_db  # noqa: E402
from main import app  # noqa: E402


def _make_client_and_session():
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    models.Base.metadata.create_all(bind=test_engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app), TestingSessionLocal


def test_admin_rbac_and_console_apis():
    client, SessionLocal = _make_client_and_session()
    try:
        db = SessionLocal()
        admin_user = models.User(
            email="admin@influenceops.ai",
            password_hash=hash_password("AdminPass123!"),
            company_name="InfluenceOps HQ",
            role="ADMIN",
            is_active=True,
        )
        normal_user = models.User(
            email="marketer@brand.co.kr",
            password_hash=hash_password("UserPass123!"),
            company_name="클린뷰티 랩",
            role="USER",
            is_active=True,
        )
        db.add_all([admin_user, normal_user])
        db.commit()
        db.refresh(admin_user)
        db.refresh(normal_user)

        camp = models.Campaign(
            user_id=normal_user.id,
            title="수분 앰플 체험단",
            product_name="시카 수분 앰플",
            campaign_appeal="5대 가이드라인 테스트",
            total_candidates=1,
        )
        db.add(camp)
        db.commit()
        db.refresh(camp)

        res_row = models.InfluencerResult(
            campaign_id=camp.id,
            instagram_id="beauty_creator_1",
            overall_match_percentage=90,
            fit_status="APPROVE",
            approval_state="APPROVED",
        )
        tok_row = models.TokenUsage(
            user_id=normal_user.id,
            campaign_id=camp.id,
            instagram_id="beauty_creator_1",
            track_stage="TRACK_2_DEEP_EVAL",
            model_name="gpt-4o",
            prompt_tokens=800,
            completion_tokens=200,
            total_tokens=1000,
            estimated_cost_usd=0.01,
            estimated_cost_krw=14.0,
            latency_sec=2.5,
        )
        db.add_all([res_row, tok_row])
        db.commit()
        admin_id, normal_id = admin_user.id, normal_user.id
        db.close()

        user_token = create_access_token({"sub": str(normal_id), "email": "marketer@brand.co.kr"})
        admin_token = create_access_token({"sub": str(admin_id), "email": "admin@influenceops.ai"})
        user_headers = {"Authorization": f"Bearer {user_token}"}
        admin_headers = {"Authorization": f"Bearer {admin_token}"}

        # 1. 일반 유저는 관리자 API 접근 시 403 차단
        assert client.get("/api/admin/overview", headers=user_headers).status_code == 403
        assert client.get("/api/admin/users", headers=user_headers).status_code == 403
        assert client.get("/api/admin/campaigns", headers=user_headers).status_code == 403
        assert client.get("/api/admin/audit-logs", headers=user_headers).status_code == 403

        # 2. 관리자는 전체 KPI 및 모델별 통계 정상 조회
        ov_res = client.get("/api/admin/overview", headers=admin_headers)
        assert ov_res.status_code == 200
        ov = ov_res.json()
        assert ov["total_users"] == 2
        assert ov["admin_users"] == 1
        assert ov["total_campaigns"] == 1
        assert ov["approved_candidates"] == 1
        assert ov["total_tokens"] == 1000
        assert len(ov["model_breakdown"]) == 1
        assert ov["model_breakdown"][0]["model_name"] == "gpt-4o"

        # 3. 전체 회원 목록 및 캠페인 모니터링 조회
        users_res = client.get("/api/admin/users", headers=admin_headers)
        assert users_res.status_code == 200
        assert len(users_res.json()) == 2

        camps_res = client.get("/api/admin/campaigns", headers=admin_headers)
        assert camps_res.status_code == 200
        assert camps_res.json()[0]["owner_email"] == "marketer@brand.co.kr"

        # 4. 본인 권한 해제 및 비활성화 방지 (400)
        assert (
            client.patch(f"/api/admin/users/{admin_id}", json={"role": "USER"}, headers=admin_headers).status_code
            == 400
        )
        assert (
            client.patch(f"/api/admin/users/{admin_id}", json={"is_active": False}, headers=admin_headers).status_code
            == 400
        )

        # 5. 타 회원 정지 처리 후 해당 회원의 /api/auth/me 및 로그인 차단 확인 (403)
        suspend_res = client.patch(
            f"/api/admin/users/{normal_id}",
            json={"is_active": False},
            headers=admin_headers,
        )
        assert suspend_res.status_code == 200
        assert suspend_res.json()["is_active"] is False

        assert client.get("/api/auth/me", headers=user_headers).status_code == 403
        login_res = client.post(
            "/api/auth/login",
            json={"email": "marketer@brand.co.kr", "password": "UserPass123!"},
        )
        assert login_res.status_code == 403

        # 6. 타 회원 복구 및 ADMIN 승격 확인
        promote_res = client.patch(
            f"/api/admin/users/{normal_id}",
            json={"is_active": True, "role": "ADMIN"},
            headers=admin_headers,
        )
        assert promote_res.status_code == 200
        assert promote_res.json()["role"] == "ADMIN"
        assert promote_res.json()["is_active"] is True

        # 7. 감사 로그(Append-Only) 자동 적재 및 조회 확인
        logs_res = client.get("/api/admin/audit-logs", headers=admin_headers)
        assert logs_res.status_code == 200
        logs = logs_res.json()
        # 정지(STATUS_CHANGED 1건) + 복구(STATUS_CHANGED 1건) + 승격(ROLE_CHANGED 1건) = 총 3건
        assert len(logs) == 3
        actions = {log["action"] for log in logs}
        assert "STATUS_CHANGED" in actions
        assert "ROLE_CHANGED" in actions
        assert all(log["actor_email"] == "admin@influenceops.ai" for log in logs)
        assert all(log["target_email"] == "marketer@brand.co.kr" for log in logs)
    finally:
        app.dependency_overrides.clear()
