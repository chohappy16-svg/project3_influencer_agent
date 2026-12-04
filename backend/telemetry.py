"""
[InfluenceOps] backend/telemetry.py
==============================================================================
Prometheus 기반 LLMOps 운영 메트릭 계측 모듈

역할:
  1. FastAPI 앱에 /metrics 엔드포인트 마운트 (prometheus_client ASGI)
  2. 핵심 API 경로를 5개 도메인 라벨로 정규화해 p95 지연시간 왜곡 방지:
     - ai_analyze     : 대량 분석 / 발굴 후보 정밀 분석 / 재분석
     - ai_discover    : LangGraph + Tavily AI 후보 자동 발굴
     - ai_fulfillment : 업로드 게시물 사후 AI 검수
     - ai_dm          : 맞춤형 섭외 DM 생성
     - crud           : 일반 캠페인·후보 조회/저장/상태 변경
  3. 요청 수(Counter), 응답 지연(Histogram/p95), 동시 처리(Gauge),
     누적 LLM 토큰/추정 비용(Counter) 실시간 계측
==============================================================================
"""

from time import perf_counter
from typing import Optional

from prometheus_client import Counter, Gauge, Histogram, make_asgi_app

ENDPOINT_LABELS = ("ai_analyze", "ai_discover", "ai_fulfillment", "ai_dm", "crud")

INFLUENCEOPS_REQUESTS = Counter(
    "influenceops_requests_total",
    "InfluenceOps 핵심 API 요청 수",
    ["endpoint", "outcome"],
)

INFLUENCEOPS_LATENCY = Histogram(
    "influenceops_request_duration_seconds",
    "InfluenceOps 핵심 API 응답 시간(초)",
    ["endpoint"],
    buckets=(0.1, 0.3, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 40.0, 60.0),
)

INFLUENCEOPS_IN_FLIGHT = Gauge(
    "influenceops_in_flight_requests",
    "현재 처리 중인 InfluenceOps 요청 수",
    ["endpoint"],
)

INFLUENCEOPS_LLM_TOKENS = Counter(
    "influenceops_llm_tokens_total",
    "누적 LLM 토큰 사용량",
    ["model", "token_type"],
)

INFLUENCEOPS_LLM_COST_USD = Counter(
    "influenceops_llm_cost_usd_total",
    "누적 추정 LLM API 비용 (USD)",
    ["model"],
)

# Prometheus 초기 시계열 노출을 위해 주요 라벨 사전 등록
for _ep in ENDPOINT_LABELS:
    INFLUENCEOPS_REQUESTS.labels(endpoint=_ep, outcome="success")
    INFLUENCEOPS_REQUESTS.labels(endpoint=_ep, outcome="error")
    INFLUENCEOPS_IN_FLIGHT.labels(endpoint=_ep).set(0)


def classify_endpoint(path: str) -> Optional[str]:
    """요청 URL 경로를 5개 정규화 라벨로 분류 (모니터링 제외 경로는 None 반환)"""
    if not path:
        return None
    if path.startswith("/api/campaigns"):
        if path.endswith("/upload-file") or path.endswith("/discover/analyze"):
            return "ai_analyze"
        if path.endswith("/discover"):
            return "ai_discover"
        return "crud"
    if path.startswith("/api/results"):
        if path.endswith("/re-analyze"):
            return "ai_analyze"
        if path.endswith("/fulfillment-check"):
            return "ai_fulfillment"
        if path.endswith("/generate-dm") or path.endswith("/outreach-dm"):
            return "ai_dm"
        return "crud"
    return None


def record_llm_usage(
    model: str,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cost_usd: float = 0.0,
) -> None:
    """AI 서비스 호출 완료 시 모델별 토큰·추정 비용 Counter를 안전하게 누적"""
    try:
        m = (model or "unknown").strip() or "unknown"
        if prompt_tokens and prompt_tokens > 0:
            INFLUENCEOPS_LLM_TOKENS.labels(model=m, token_type="input").inc(int(prompt_tokens))
        if completion_tokens and completion_tokens > 0:
            INFLUENCEOPS_LLM_TOKENS.labels(model=m, token_type="output").inc(int(completion_tokens))
        if cost_usd and cost_usd > 0:
            INFLUENCEOPS_LLM_COST_USD.labels(model=m).inc(float(cost_usd))
    except Exception:
        pass


def install_metrics(app) -> None:
    """FastAPI 인스턴스에 /metrics 엔드포인트와 HTTP 계측 미들웨어 연결"""
    app.mount("/metrics", make_asgi_app())

    @app.middleware("http")
    async def _prometheus_record_middleware(request, call_next):
        ep = classify_endpoint(request.url.path)
        if ep is None:
            return await call_next(request)

        started = perf_counter()
        INFLUENCEOPS_IN_FLIGHT.labels(endpoint=ep).inc()
        outcome = "error"
        try:
            response = await call_next(request)
            outcome = "error" if response.status_code >= 400 else "success"
            return response
        finally:
            INFLUENCEOPS_IN_FLIGHT.labels(endpoint=ep).dec()
            INFLUENCEOPS_REQUESTS.labels(endpoint=ep, outcome=outcome).inc()
            INFLUENCEOPS_LATENCY.labels(endpoint=ep).observe(perf_counter() - started)
