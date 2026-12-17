"""
[InfluenceOps] backend/rate_limiter.py
==============================================================================
AI 비용 폭주 및 연타 방어를 위한 경량 Rate Limiter + 일일 비용/호출 상한(Quota) 가드
- 분당 요청 제한 (Sliding Window): 사용자별(user_id) AI 엔드포인트 연타 차단
- 일일 누적 비용/호출 상한 (DB TokenUsage 기반): 하루 예산 초과 시 429 차단
==============================================================================
"""

import datetime
import os
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict

from fastapi import Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

import models
from auth_utils import get_current_user
from database import get_db

_LOCK = threading.Lock()
_REQUEST_WINDOWS: Dict[str, Deque[float]] = defaultdict(deque)


def _get_int_env(name: str, default: int) -> int:
    try:
        val = int((os.getenv(name) or "").strip())
        return val if val > 0 else default
    except Exception:
        return default


def _get_float_env(name: str, default: float) -> float:
    try:
        val = float((os.getenv(name) or "").strip())
        return val if val > 0 else default
    except Exception:
        return default


def reset_rate_limiter() -> None:
    """테스트 격리를 위해 메모리 내 슬라이딩 윈도우 기록을 초기화합니다."""
    with _LOCK:
        _REQUEST_WINDOWS.clear()


def check_rate_limit(user_id: int, bucket: str, max_requests: int, window_seconds: int = 60) -> None:
    """사용자별 슬라이딩 윈도우 요청 횟수를 검사하고 초과 시 HTTP 429를 발생시킵니다."""
    now = time.monotonic()
    key = f"{bucket}:{user_id}"

    with _LOCK:
        q = _REQUEST_WINDOWS[key]
        cutoff = now - window_seconds
        while q and q[0] <= cutoff:
            q.popleft()

        if len(q) >= max_requests:
            retry_after = max(1, int(window_seconds - (now - q[0])))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"AI 요청이 너무 빈번합니다. {retry_after}초 후 다시 시도해 주세요. (제한: {window_seconds}초당 {max_requests}회)",
                headers={"Retry-After": str(retry_after)},
            )

        q.append(now)


def check_daily_ai_quota(user: models.User, db: Session) -> None:
    """
    당일(UTC 00:00 이후) 사용자별 누적 AI 토큰 비용/호출 횟수를 DB(token_usages)로 검사합니다.
    - 일반 사용자: AI_DAILY_COST_LIMIT_KRW (기본 5,000원), AI_DAILY_CALL_LIMIT (기본 200회)
    - 관리자(ADMIN): 기본 상한의 5배 허용
    """
    base_cost_limit = _get_float_env("AI_DAILY_COST_LIMIT_KRW", 5000.0)
    base_call_limit = _get_int_env("AI_DAILY_CALL_LIMIT", 200)
    multiplier = 5 if (user.role or "USER").upper() == "ADMIN" else 1

    cost_limit = base_cost_limit * multiplier
    call_limit = base_call_limit * multiplier

    today_start = datetime.datetime.now(datetime.timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    row = (
        db.query(
            func.count(models.TokenUsage.id),
            func.coalesce(func.sum(models.TokenUsage.estimated_cost_krw), 0.0),
        )
        .filter(
            models.TokenUsage.user_id == user.id,
            models.TokenUsage.created_at >= today_start,
        )
        .first()
    )

    today_calls = int(row[0] or 0) if row else 0
    today_cost_krw = float(row[1] or 0.0) if row else 0.0

    if today_cost_krw >= cost_limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"일일 AI 분석 비용 상한(₩{int(cost_limit):,})에 도달했습니다. 내일 다시 시도하거나 관리자에게 문의해 주세요.",
        )

    if today_calls >= call_limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"일일 AI 호출 상한({call_limit}회)에 도달했습니다. 내일 다시 시도하거나 관리자에게 문의해 주세요.",
        )


def enforce_ai_rate_limit(tier: str = "heavy"):
    """
    FastAPI Depends용 AI 호출 제한 의존성 팩토리.
    - tier="heavy": 대량 업로드 분석, LangGraph 발굴, 발굴 후보 정밀 분석, 재분석 (기본 분당 5회)
    - tier="light": 가이드라인 생성, 맞춤 DM 생성, 사후 게시물 검수 (기본 분당 15회)
    """

    def _dependency(
        current_user: models.User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> models.User:
        if tier == "light":
            max_rpm = _get_int_env("AI_LIGHT_RPM", 15)
        else:
            max_rpm = _get_int_env("AI_HEAVY_RPM", 5)

        check_rate_limit(current_user.id, bucket=f"ai_{tier}", max_requests=max_rpm, window_seconds=60)
        check_daily_ai_quota(current_user, db)
        return current_user

    return _dependency
