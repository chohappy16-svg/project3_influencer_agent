"""
[InfluenceOps] backend/observability.py
==============================================================================
Langfuse Cloud 기반 LLM 실행 추적(Observability) 안전 래퍼 모듈

설계 원칙:
  1. 민감정보 보호: 기본값으로 capture_input=False, capture_output=False 유지
  2. 무중단 안전성 (No-Op Fallback):
     - .env에 LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY가 없거나
     - pytest 자동 테스트 실행 중(PYTEST_CURRENT_TEST)이거나
     - Langfuse 네트워크/초기화 오류 발생 시
     본 서비스 로직을 절대 방해하지 않고 안전하게 무동작(No-Op) 통과
  3. 프롬프트 버전 태깅 및 모델별 토큰(usage_details) 표준 기록
==============================================================================
"""

import asyncio
import functools
import os
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from dotenv import load_dotenv

# 프로젝트 루트 .env 우선 로드 (backend/에서 실행되더라도 루트 .env 자동 탐색)
_ROOT_ENV = Path(__file__).resolve().parent.parent / ".env"
if _ROOT_ENV.exists():
    load_dotenv(dotenv_path=_ROOT_ENV, override=False)
else:
    load_dotenv(override=False)

_LANGFUSE_CLIENT = None
_LANGFUSE_INIT_TRIED = False


def is_langfuse_enabled() -> bool:
    """Langfuse 키가 설정되어 있고 pytest 테스트 환경이 아닌 경우에만 True 반환"""
    if os.getenv("PYTEST_CURRENT_TEST"):
        return False
    if os.getenv("DISABLE_LANGFUSE", "").lower() in ("1", "true", "yes"):
        return False
    pub = (os.getenv("LANGFUSE_PUBLIC_KEY") or "").strip()
    sec = (os.getenv("LANGFUSE_SECRET_KEY") or "").strip()
    return bool(pub and sec)


def _get_langfuse_client():
    """지연 초기화(Lazy Init)로 Langfuse 클라이언트를 안전하게 반환"""
    global _LANGFUSE_CLIENT, _LANGFUSE_INIT_TRIED
    if not is_langfuse_enabled():
        return None
    if _LANGFUSE_INIT_TRIED:
        return _LANGFUSE_CLIENT
    _LANGFUSE_INIT_TRIED = True
    try:
        from langfuse import get_client

        _LANGFUSE_CLIENT = get_client()
    except Exception:
        _LANGFUSE_CLIENT = None
    return _LANGFUSE_CLIENT


def observe_llm(name: str, as_type: str = "span") -> Callable:
    """
    비동기/동기 함수에 Langfuse @observe를 안전하게 적용하는 데코레이터.
    Langfuse 비활성화 환경에서는 오버헤드 없는 순수 No-Op 통과.
    """

    def _decorator(func: Callable) -> Callable:
        if asyncio.iscoroutinefunction(func):
            @functools.wraps(func)
            async def _async_wrapper(*args, **kwargs):
                if not is_langfuse_enabled():
                    return await func(*args, **kwargs)
                try:
                    from langfuse import observe

                    wrapped = observe(
                        name=name,
                        as_type=as_type,
                        capture_input=False,
                        capture_output=False,
                    )(func)
                    return await wrapped(*args, **kwargs)
                except Exception:
                    return await func(*args, **kwargs)

            return _async_wrapper

        @functools.wraps(func)
        def _sync_wrapper(*args, **kwargs):
            if not is_langfuse_enabled():
                return func(*args, **kwargs)
            try:
                from langfuse import observe

                wrapped = observe(
                    name=name,
                    as_type=as_type,
                    capture_input=False,
                    capture_output=False,
                )(func)
                return wrapped(*args, **kwargs)
            except Exception:
                return func(*args, **kwargs)

        return _sync_wrapper

    return _decorator


@contextmanager
def propagate_trace_context(
    session_id: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
):
    """Langfuse Trace에 session_id 및 prompt_version 등 메타데이터를 안전하게 전파"""
    if not is_langfuse_enabled():
        with nullcontext():
            yield
        return

    try:
        from langfuse import propagate_attributes

        safe_meta = {str(k): str(v) for k, v in (metadata or {}).items() if v is not None}
        kwargs: Dict[str, Any] = {}
        if session_id:
            kwargs["session_id"] = str(session_id)
        if safe_meta:
            kwargs["metadata"] = safe_meta

        with propagate_attributes(**kwargs):
            yield
    except Exception:
        yield


def update_generation_metrics(
    model: str,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    """현재 실행 중인 Langfuse Generation에 모델명·토큰 사용량·메타데이터 기록"""
    lf = _get_langfuse_client()
    if lf is None:
        return
    try:
        kwargs: Dict[str, Any] = {
            "model": model,
            "usage_details": {
                "input": int(prompt_tokens or 0),
                "output": int(completion_tokens or 0),
            },
        }
        if metadata:
            kwargs["metadata"] = {str(k): str(v) for k, v in metadata.items() if v is not None}
        lf.update_current_generation(**kwargs)
    except Exception:
        pass


def flush_observability() -> None:
    """종료 시점 또는 스크립트 실행 후 Langfuse 버퍼 안전 전송"""
    lf = _get_langfuse_client()
    if lf is None:
        return
    try:
        lf.flush()
    except Exception:
        pass
