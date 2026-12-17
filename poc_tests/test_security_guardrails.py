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


def test_ssrf_url_validator_blocks_internal_and_metadata_urls():
    """SSRF 방어 유틸이 AWS 메타데이터·루프백·사설IP·내부 호스트를 차단하고 공개 URL만 허용하는지 검증"""
    from url_safety import validate_public_http_url

    blocked_urls = [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8000/metrics",
        "http://localhost:5432/",
        "http://10.0.0.1/admin",
        "http://192.168.1.1/",
        "http://db:5432/",
        "file:///etc/passwd",
    ]
    for bad in blocked_urls:
        with pytest.raises(ValueError):
            validate_public_http_url(bad)

    assert validate_public_http_url("https://www.innisfree.com/kr/ko/Main.do") == "https://www.innisfree.com/kr/ko/Main.do"


def test_cors_and_db_hardcoded_passwords_removed():
    """main.py 전체 CORS 정규식 제거 및 database.py/docker-compose.yml 기본 비밀번호 하드코딩 제거 검증"""
    main_src = (BACKEND_DIR / "main.py").read_text(encoding="utf-8")
    assert 'allow_origin_regex=r"^https?://.*"' not in main_src

    db_src = (BACKEND_DIR / "database.py").read_text(encoding="utf-8")
    assert '"abcd1234"' not in db_src
    assert '"0000"' not in db_src

    compose_src = (ROOT_DIR / "docker-compose.yml").read_text(encoding="utf-8")
    assert "POSTGRES_PASSWORD:-postgres" not in compose_src


def test_image_proxy_blocks_spoofed_domains_and_internal_urls():
    """image-proxy가 유사 도메인(evil-instagram.com)과 내부 IP URL을 400으로 차단하는지 검증"""
    from fastapi.testclient import TestClient
    import main

    client = TestClient(main.app)
    for bad_url in (
        "https://evil-instagram.com/pic.jpg",
        "https://notcdninstagram.com/pic.jpg",
        "http://127.0.0.1:8001/metrics",
    ):
        resp = client.get("/api/campaigns/image-proxy", params={"url": bad_url})
        assert resp.status_code == 400, f"Expected 400 for {bad_url}, got {resp.status_code}"


def test_health_and_db_status_protect_internal_schema():
    """루트 헬스체크는 테이블 목록을 노출하지 않고, /api/db-status는 관리자 인증을 요구하는지 검증"""
    from fastapi.testclient import TestClient
    import main

    client = TestClient(main.app)
    health_resp = client.get("/")
    assert health_resp.status_code == 200
    assert "created_tables" not in health_resp.json()

    db_status_resp = client.get("/api/db-status")
    assert db_status_resp.status_code in (401, 403)

