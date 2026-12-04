"""
[InfluenceOps] poc_tests/test_step4_llmops.py
==============================================================================
Step 4 LLMOps (Prometheus /metrics + Langfuse No-Op 안전 래퍼) 자동 검증 테스트
==============================================================================
"""

import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from main import app  # noqa: E402
from observability import (  # noqa: E402
    is_langfuse_enabled,
    observe_llm,
    propagate_trace_context,
    update_generation_metrics,
)
from telemetry import classify_endpoint, record_llm_usage  # noqa: E402


def test_prometheus_endpoint_label_classification():
    """핵심 AI 경로와 일반 CRUD 경로가 5개 라벨로 정확히 분리되는지 검증"""
    assert classify_endpoint("/api/campaigns/1/upload-file") == "ai_analyze"
    assert classify_endpoint("/api/campaigns/1/discover/analyze") == "ai_analyze"
    assert classify_endpoint("/api/results/42/re-analyze") == "ai_analyze"
    assert classify_endpoint("/api/campaigns/1/discover") == "ai_discover"
    assert classify_endpoint("/api/results/42/fulfillment-check") == "ai_fulfillment"
    assert classify_endpoint("/api/results/42/generate-dm") == "ai_dm"
    assert classify_endpoint("/api/results/42/outreach-dm") == "ai_dm"
    assert classify_endpoint("/api/campaigns") == "crud"
    assert classify_endpoint("/api/results/42/operations") == "crud"
    assert classify_endpoint("/metrics/") is None
    assert classify_endpoint("/api/db-status") is None


def test_metrics_endpoint_and_llm_usage_counters():
    """FastAPI /metrics 엔드포인트가 200 OK와 핵심 Prometheus 지표를 정상 노출하는지 검증"""
    record_llm_usage("gpt-4o-2024-08-06", prompt_tokens=120, completion_tokens=45, cost_usd=0.00075)

    with TestClient(app) as client:
        # CRUD 경로 1회 호출 (인증 없음 -> 401/403 error 카운터 누적 확인)
        client.get("/api/campaigns")

        resp = client.get("/metrics/")
        assert resp.status_code == 200
        body = resp.text

        assert "influenceops_requests_total" in body
        assert 'endpoint="ai_analyze"' in body
        assert 'endpoint="ai_discover"' in body
        assert 'endpoint="ai_fulfillment"' in body
        assert 'endpoint="ai_dm"' in body
        assert 'endpoint="crud"' in body
        assert "influenceops_request_duration_seconds" in body
        assert "influenceops_in_flight_requests" in body
        assert "influenceops_llm_tokens_total" in body
        assert "influenceops_llm_cost_usd_total" in body


def test_langfuse_noop_safety_in_pytest():
    """pytest 환경에서는 Langfuse가 자동 비활성화(No-Op)되어 외부 네트워크 오류 없이 안전 동작하는지 검증"""
    assert os.getenv("PYTEST_CURRENT_TEST")
    assert is_langfuse_enabled() is False

    @observe_llm(name="test_noop_span", as_type="generation")
    def _dummy_fn(x: int) -> int:
        with propagate_trace_context(session_id="test-session", metadata={"prompt_version": "v1"}):
            update_generation_metrics("gpt-4o-mini", 10, 5)
            return x * 2

    assert _dummy_fn(21) == 42
