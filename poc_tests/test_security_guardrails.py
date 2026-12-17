"""
[InfluenceOps] poc_tests/test_security_guardrails.py
JWT 시크릿 하드코딩 제거, AI Rate Limit(분당 상한), 일일 AI 비용 상한(Quota) 자동 검증
"""

import os
import sys
from pathlib import Path

os.environ["ACTIVE_DB_MODE"] = "sqlite"

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import auth_utils  # noqa: E402
import models  # noqa: E402
from rate_limiter import (  # noqa: E402
    check_daily_ai_quota,
    check_rate_limit,
    reset_rate_limiter,
)


def test_jwt_secret_not_hardcoded():
    """auth_utils.py 코드에 기존 고정 JWT 시크릿 문자열이 남아 있지 않고 충분히 긴 키를 사용하는지 검증"""
    source = (BACKEND_DIR / "auth_utils.py").read_text(encoding="utf-8")
    assert "influenceops-super-secret-jwt-key-change-in-prod" not in source
    assert isinstance(auth_utils.SECRET_KEY, str)
    assert len(auth_utils.SECRET_KEY) >= 32


def test_sliding_window_rate_limit_blocks_with_429():
    """분당 상한 초과 시 HTTP 429와 Retry-After 헤더로 차단되는지 검증"""
    reset_rate_limiter()
    for _ in range(3):
        check_rate_limit(user_id=999, bucket="ai_heavy", max_requests=3, window_seconds=60)

    with pytest.raises(HTTPException) as exc_info:
        check_rate_limit(user_id=999, bucket="ai_heavy", max_requests=3, window_seconds=60)

    assert exc_info.value.status_code == 429
    assert exc_info.value.headers and "Retry-After" in exc_info.value.headers
    reset_rate_limiter()


def test_daily_ai_cost_quota_blocks_with_429(monkeypatch):
    """당일 누적 AI 추정 비용이 일일 상한을 초과하면 HTTP 429로 차단되는지 검증"""
    monkeypatch.setenv("AI_DAILY_COST_LIMIT_KRW", "100")
    monkeypatch.setenv("AI_DAILY_CALL_LIMIT", "50")

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    models.Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()
    try:
        user = models.User(
            email="quota_user@example.com",
            password_hash=auth_utils.hash_password("QuotaPass123!"),
            company_name="테스트 브랜드",
            role="USER",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        # 상한 미만(50원) -> 통과
        db.add(
            models.TokenUsage(
                user_id=user.id,
                track_stage="TRACK_2_DEEP_EVAL",
                model_name="gpt-4o",
                total_tokens=500,
                estimated_cost_usd=0.035,
                estimated_cost_krw=50.0,
            )
        )
        db.commit()
        check_daily_ai_quota(user, db)

        # 누적 120원(상한 100원 초과) -> 429 차단
        db.add(
            models.TokenUsage(
                user_id=user.id,
                track_stage="TRACK_2_DEEP_EVAL",
                model_name="gpt-4o",
                total_tokens=700,
                estimated_cost_usd=0.05,
                estimated_cost_krw=70.0,
            )
        )
        db.commit()

        with pytest.raises(HTTPException) as exc_info:
            check_daily_ai_quota(user, db)
        assert exc_info.value.status_code == 429
    finally:
        db.close()
