"""
[InfluenceOps Phase 2 - Step 2] backend/services/discovery_graph.py
==============================================================================
LangGraph(StateGraph) + Tavily Search API 기반 인플루언서 자동 발굴 조건부 루프

아키텍처:
  START
    │
    ▼
  [Node 1: query_planner] ── 검색어 생성 (2라운드부터는 LLM이 연관 키워드·해시태그 자동 확장)
    │
    ▼
  [Node 2: web_search]    ── Tavily Search API(include_domains=['instagram.com'])로 후보 핸들 추출
    │
    ▼
  [Node 3: lightweight_verify] ── 비용 0원 공개·활성 계정 실시간 검증 (비공개·피드 0건·팔로워 구간 필터링)
    │
    ▼
  [Conditional Edge: should_continue]
    ├── 목표 인원 미달 & iteration < max_iterations ➔ query_planner (재탐색 루프!)
    └── 목표 인원 달성 or 최대 라운드 도달           ➔ END
==============================================================================
"""

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, TypedDict

from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph
from observability import observe_llm, propagate_trace_context

from services.influencer_analyzer import check_live_account_status_batch

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env")

INSTAGRAM_RESERVED_PATHS = {
    "p",
    "reel",
    "reels",
    "explore",
    "stories",
    "tv",
    "tags",
    "accounts",
    "about",
    "legal",
    "directory",
    "developer",
    "developers",
    "popular",
    "direct",
    "channel",
    "ar",
    "shop",
    "lite",
    "blog",
    "press",
    "api",
    "static",
    "web",
    "graphql",
    "oauth",
    "challenge",
    "privacy",
    "terms",
    "instagram",
    "nametag",
    "emails",
    "download",
    "session",
    "login",
    "signup",
}

IG_URL_HANDLE_RE = re.compile(r"instagram\.com/([a-zA-Z0-9._]{2,30})(?:[/?#]|$)", re.IGNORECASE)
IG_AT_HANDLE_RE = re.compile(r"(?:^|[\s(])@([a-zA-Z0-9._]{2,30})(?:[\s),.!?:]|$)")


class DiscoveryState(TypedDict):
    seed_keyword: str
    brand_dna: str
    campaign_appeal: str
    target_count: int
    follower_tier: str  # "ALL" | "NANO" | "MICRO" | "MID_PLUS"
    exclude_ids: List[str]
    max_iterations: int
    iteration: int
    used_queries: List[str]
    current_queries: List[str]
    seen_handles: List[str]
    raw_candidates: List[Dict[str, Any]]
    verified_candidates: List[Dict[str, Any]]
    step_logs: List[Dict[str, Any]]


def _is_valid_handle(handle: str) -> bool:
    h = (handle or "").strip().lstrip("@").lower()
    if not h or len(h) < 2 or len(h) > 30:
        return False
    if h in INSTAGRAM_RESERVED_PATHS:
        return False
    if not re.match(r"^[a-z0-9._]{2,30}$", h):
        return False
    if re.match(r"^[0-9.]+$", h):
        return False
    if h.startswith(".") or h.endswith(".") or ".." in h:
        return False
    return True


def _extract_handles_from_search_result(url: str, title: str, content: str) -> List[str]:
    found: List[str] = []
    seen = set()

    for m in IG_URL_HANDLE_RE.finditer(url or ""):
        h = m.group(1).strip().lower()
        if _is_valid_handle(h) and h not in seen:
            seen.add(h)
            found.append(h)

    combined_text = f"{title or ''} {content or ''}"
    for m in IG_AT_HANDLE_RE.finditer(combined_text):
        h = m.group(1).strip().lower()
        if _is_valid_handle(h) and h not in seen:
            seen.add(h)
            found.append(h)

    return found


FALLBACK_ORG_KEYWORDS = ("고객센터", "주식회사", "(주)", "자사몰", "공식몰", "공식 계정", "공식계정")


def _fallback_classify_account_type(handle: str, full_name: str, bio: str) -> str:
    """Gemini & OpenAI 모두 일시 불가할 때만 작동하는 최소 안전 폴백 분류기"""
    combined = f"{full_name or ''} {bio or ''}".lower()
    if any(kw in combined for kw in FALLBACK_ORG_KEYWORDS):
        return "BRAND_OR_STORE"
    return "INDIVIDUAL_CREATOR"


async def _classify_account_types_batch(
    candidates_info: List[Dict[str, Any]],
) -> Dict[str, str]:
    """
    [문맥 기반 3분류 배치 LLM 판별기]
    하드코딩된 아이디 블랙리스트('official' 등)의 과필터링 한계를 없애고,
    계정의 [아이디 + 이름 + 바이오 + 팔로워 수 + 최근 캡션 1줄] 전체 문맥을 바탕으로
    Gemini 2.5 Flash(배치 1회 호출, ~0.1원)가 3가지 유형으로 정밀 분류합니다.
      - INDIVIDUAL_CREATOR: 개인 크리에이터/인플루언서/모델/유튜버 (아이디에 official이 있거나 공구·마켓 병행도 포함)
      - CURATION_MAGAZINE: 여러 브랜드의 뷰티 꿀팁·추천템을 정리해 소개하는 1인/소규모 정보성 큐레이션 계정
      - BRAND_OR_STORE: 자사 제품/서비스를 판매·홍보하는 기업·브랜드(예: 다이슨 코리아, 이니스프리), 쇼핑몰, 병원, 대형 언론사 매거진(보그·얼루어·엘르 등)
    """
    if not candidates_info:
        return {}

    payload_items = [
        {
            "instagram_id": c["instagram_id"],
            "full_name": c.get("full_name") or "",
            "followers_count": c.get("followers_count") or 0,
            "bio": (c.get("bio") or "")[:150],
            "sample_caption": (c.get("sample_caption") or "")[:140],
        }
        for c in candidates_info
    ]

    prompt = (
        "당신은 B2B 인플루언서 마케팅 계정 유형 분류 전문가입니다.\n"
        "아래 인스타그램 계정 목록을 문맥과 브랜드 지식을 바탕으로 각각 다음 3가지 중 하나로 정확히 분류하세요:\n\n"
        "1. INDIVIDUAL_CREATOR (통과): 개인 인플루언서, 뷰티 크리에이터, 모델, 유튜버, 코덕 일상 계정.\n"
        "   - 주의: 아이디에 'official'이 붙었거나(사칭 방지), 개인이 공구/자체 마켓을 병행하더라도 "
        "본인 얼굴·일상·타 브랜드 리뷰 중심의 개인 크리에이터라면 반드시 INDIVIDUAL_CREATOR로 분류하세요.\n"
        "2. CURATION_MAGAZINE (통과): 자사 제품을 파는 곳이 아니라, 여러 브랜드의 화장품 추천템·꿀팁·비교 정보를 "
        "정리해 주는 1인/소규모 정보성 큐레이션·매거진 계정.\n"
        "3. BRAND_OR_STORE (제외): 자사 제품·서비스를 직접 판매·홍보하는 기업/브랜드 공식 계정"
        "(예: 다이슨 코리아 dyson_kr, 이니스프리, 메디킨, 폰케이스 쇼핑몰), 병원/클리닉, "
        "그리고 보그·엘르·얼루어·마리끌레르 같은 대형 출판사/언론사 공식 매거진.\n\n"
        f"[분류 대상 계정 목록]\n{json.dumps(payload_items, ensure_ascii=False)}\n\n"
        '반드시 다음 JSON 형식으로만 응답하세요:\n'
        '{"classifications": {"계정아이디1": "INDIVIDUAL_CREATOR", "계정아이디2": "BRAND_OR_STORE"}}'
    )

    valid_labels = {"INDIVIDUAL_CREATOR", "CURATION_MAGAZINE", "BRAND_OR_STORE"}

    gemini_key = (os.getenv("GEMINI_API_Key") or os.getenv("GEMINI_API_KEY") or "").strip()
    if gemini_key:
        try:
            from google import genai

            def _call_gemini():
                client = genai.Client(api_key=gemini_key)
                return client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=prompt,
                    config={"response_mime_type": "application/json"},
                )

            resp = await asyncio.to_thread(_call_gemini)
            data = json.loads((resp.text or "").strip())
            raw_map = data.get("classifications") or {}
            if isinstance(raw_map, dict) and raw_map:
                return {
                    str(k).strip().lstrip("@").lower(): (v if v in valid_labels else "INDIVIDUAL_CREATOR")
                    for k, v in raw_map.items()
                }
        except Exception:
            pass

    openai_key = (os.getenv("OPENAI_API_KEY") or "").strip()
    if openai_key:
        try:
            from openai import AsyncOpenAI

            client = AsyncOpenAI(api_key=openai_key)
            resp = await client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                temperature=0.0,
            )
            data = json.loads(resp.choices[0].message.content)
            raw_map = data.get("classifications") or {}
            if isinstance(raw_map, dict) and raw_map:
                return {
                    str(k).strip().lstrip("@").lower(): (v if v in valid_labels else "INDIVIDUAL_CREATOR")
                    for k, v in raw_map.items()
                }
        except Exception:
            pass

    # 2중 LLM 모두 실패 시 최소 안전 폴백
    return {
        c["instagram_id"].lower(): _fallback_classify_account_type(
            c["instagram_id"], c.get("full_name") or "", c.get("bio") or ""
        )
        for c in candidates_info
    }


def _matches_follower_tier(followers: int, tier: str) -> bool:
    if followers <= 0:
        return False
    t = (tier or "ALL").upper()
    if t == "NANO":
        return followers < 10_000
    if t == "MICRO":
        return 10_000 <= followers < 50_000
    if t == "MID_PLUS":
        return followers >= 50_000
    return True


async def _expand_queries_with_llm(
    seed_keyword: str,
    brand_dna: str,
    used_queries: List[str],
    iteration: int,
) -> List[str]:
    """2라운드 이상에서 목표 인원 미달 시 LLM이 연관 키워드·해시태그 검색어를 스스로 확장"""
    prompt = (
        "당신은 인스타그램 인플루언서 발굴 전문 AI 에이전트입니다.\n"
        f"[핵심 제품/키워드]: {seed_keyword}\n"
        f"[브랜드 DNA 요약]: {brand_dna[:220]}\n"
        f"[이미 시도한 검색어]: {json.dumps(used_queries, ensure_ascii=False)}\n"
        f"[현재 탐색 라운드]: {iteration}회차\n\n"
        "목표 인원을 아직 다 찾지 못했습니다. 기존 검색어와 겹치지 않으면서 "
        "실제 한국 인스타그램 뷰티/라이프스타일 크리에이터 프로필이 잘 검색될 만한 "
        "새로운 검색어 2개를 생성해 주세요.\n"
        "- 검색어는 '인스타그램' 또는 '뷰티 크리에이터', '스킨케어', '코덕', '데일리 메이크업', '리뷰' 등과 조합하세요.\n"
        '- 반드시 JSON 형식으로만 응답하세요: {"queries": ["검색어1", "검색어2"]}'
    )

    gemini_key = (os.getenv("GEMINI_API_Key") or os.getenv("GEMINI_API_KEY") or "").strip()
    if gemini_key:
        try:
            from google import genai

            def _call_gemini():
                client = genai.Client(api_key=gemini_key)
                return client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=prompt,
                    config={"response_mime_type": "application/json"},
                )

            resp = await asyncio.to_thread(_call_gemini)
            data = json.loads((resp.text or "").strip())
            qs = [str(q).strip() for q in (data.get("queries") or []) if str(q).strip()]
            if qs:
                return qs[:2]
        except Exception:
            pass

    openai_key = (os.getenv("OPENAI_API_KEY") or "").strip()
    if openai_key:
        try:
            from openai import AsyncOpenAI

            client = AsyncOpenAI(api_key=openai_key)
            resp = await client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                temperature=0.6,
            )
            data = json.loads(resp.choices[0].message.content)
            qs = [str(q).strip() for q in (data.get("queries") or []) if str(q).strip()]
            if qs:
                return qs[:2]
        except Exception:
            pass

    # 안전한 키워드 확장 폴백 (입력 키워드 중심, 특정 도메인 하드코딩 배제)
    base = (seed_keyword or "").strip() or "라이프스타일"
    fallback_sets = [
        [
            f"{base} 인플루언서 인스타그램",
            f"{base} 크리에이터 리뷰",
            f"{base} 릴스 후기 인스타그램",
        ],
        [
            f"{base} 추천 후기 인스타그램",
            f"{base} 데일리 크리에이터",
            f"{base} 사용후기 인스타",
        ],
        [
            f"{base} 체험단 리뷰 인스타",
            f"{base} 솔직후기 인플루언서",
            f"{base} 공구 크리에이터 인스타그램",
        ],
        [
            f"{base} 일상 리뷰 인스타그램",
            f"{base} 추천템 인스타 크리에이터",
            f"{base} 언박싱 후기 인스타그램",
        ],
    ]
    idx = min(max(0, iteration - 2), len(fallback_sets) - 1)
    return fallback_sets[idx]


# ==============================================================================
# LangGraph Nodes
# ==============================================================================
async def query_planner_node(state: DiscoveryState) -> Dict[str, Any]:
    """Node 1: 라운드별 검색 쿼리 생성 (목표 인원에 맞춰 검색 폭 동적 확장)"""
    next_iter = state["iteration"] + 1
    seed = state["seed_keyword"].strip() or "라이프스타일"
    used = list(state.get("used_queries") or [])
    target_count = int(state.get("target_count") or 5)

    if next_iter == 1:
        queries = [
            f"{seed} 인플루언서 인스타그램",
            f"{seed} 리뷰 크리에이터 인스타그램",
            f"{seed} 후기 릴스 인스타그램",
        ]
        if target_count >= 8:
            queries.append(f"{seed} 추천템 데일리 인스타그램")
    else:
        queries = await _expand_queries_with_llm(
            seed_keyword=seed,
            brand_dna=state.get("brand_dna") or "",
            used_queries=used,
            iteration=next_iter,
        )
        if target_count >= 8 and len(queries) < 3:
            extra = f"{seed} 체험단 솔직후기 인스타그램 round{next_iter}"
            if extra not in used and extra not in queries:
                queries.append(extra)

    return {
        "iteration": next_iter,
        "current_queries": queries,
        "used_queries": used + queries,
    }


async def web_search_node(state: DiscoveryState) -> Dict[str, Any]:
    """Node 2: Tavily Search API로 instagram.com 도메인 타깃 검색 및 유효 핸들 추출"""
    tavily_key = (os.getenv("TAVILY_API_KEY") or "").strip()
    queries = state.get("current_queries") or []
    seen = set(h.lower() for h in (state.get("seen_handles") or []))
    excluded = set(h.lower() for h in (state.get("exclude_ids") or []))
    target_count = int(state.get("target_count") or 5)
    per_query_results = 15 if target_count >= 8 else 10

    raw_found: List[Dict[str, Any]] = []

    if tavily_key and queries:
        try:
            from tavily import TavilyClient

            client = TavilyClient(api_key=tavily_key)

            def _run_search(q: str) -> Dict[str, Any]:
                return client.search(
                    query=q,
                    search_depth="basic",
                    include_domains=["instagram.com"],
                    max_results=per_query_results,
                )

            results_list = await asyncio.gather(
                *[asyncio.to_thread(_run_search, q) for q in queries],
                return_exceptions=True,
            )

            for res in results_list:
                if isinstance(res, Exception) or not isinstance(res, dict):
                    continue
                for item in res.get("results") or []:
                    url = item.get("url") or ""
                    title = item.get("title") or ""
                    content = item.get("content") or ""
                    handles = _extract_handles_from_search_result(url, title, content)
                    for h in handles:
                        if h in seen or h in excluded:
                            continue
                        seen.add(h)
                        raw_found.append(
                            {
                                "instagram_id": h,
                                "source_url": url,
                                "source_snippet": (content or title)[:160],
                            }
                        )
                        if len(raw_found) >= 12:
                            break
                    if len(raw_found) >= 12:
                        break
        except Exception:
            pass

    return {
        "raw_candidates": raw_found,
        "seen_handles": list(seen),
    }


async def lightweight_verify_node(state: DiscoveryState) -> Dict[str, Any]:
    """Node 3: 비용 0원 실시간 공개·활성 계정 검증 및 팔로워 구간 필터링"""
    raw_candidates = state.get("raw_candidates") or []
    verified = list(state.get("verified_candidates") or [])
    target_count = int(state.get("target_count") or 5)
    follower_tier = state.get("follower_tier") or "ALL"
    iteration = state.get("iteration") or 1
    queries = state.get("current_queries") or []

    added_this_round = 0
    brand_filtered_cnt = 0
    if raw_candidates and len(verified) < target_count:
        ids_to_check = [c["instagram_id"] for c in raw_candidates]
        live_map = await check_live_account_status_batch(ids_to_check, max_concurrency=6)

        # 1) 공개·활성 계정 및 팔로워 구간 통과 후보 1차 추림 (비용 0원)
        public_pool: List[Dict[str, Any]] = []
        for cand in raw_candidates:
            ig_id = cand["instagram_id"].lower()
            prof = live_map.get(ig_id)
            if not prof:
                continue

            is_priv = bool(prof.get("is_private"))
            posts_cnt = int(prof.get("posts_count") or 0)
            followers_cnt = int(prof.get("followers_count") or 0)
            image_urls = prof.get("image_urls") or []
            captions = prof.get("captions") or []
            has_no_media = len(image_urls) == 0 and len(captions) == 0

            if is_priv or posts_cnt <= 0 or has_no_media:
                continue
            if not _matches_follower_tier(followers_cnt, follower_tier):
                continue

            public_pool.append(
                {
                    "cand": cand,
                    "prof": prof,
                    "instagram_id": prof["instagram_id"],
                    "full_name": prof.get("full_name") or prof["instagram_id"],
                    "followers_count": followers_cnt,
                    "posts_count": posts_cnt,
                    "bio": (prof.get("bio") or "")[:150],
                    "sample_caption": captions[0] if captions else (cand.get("source_snippet") or ""),
                    "image_urls": image_urls,
                }
            )

        # 2) 문맥 기반 3분류 배치 LLM 판별 (개인 크리에이터 & 정보성 매거진 유지 / 브랜드·기업 공식 계정 탈락)
        type_map = await _classify_account_types_batch(public_pool) if public_pool else {}

        for item in public_pool:
            if len(verified) >= target_count:
                break
            ig_key = item["instagram_id"].lower()
            acc_type = type_map.get(ig_key, "INDIVIDUAL_CREATOR")
            if acc_type == "BRAND_OR_STORE":
                brand_filtered_cnt += 1
                continue

            prof = item["prof"]
            cand = item["cand"]
            image_urls = item["image_urls"]
            verified.append(
                {
                    "instagram_id": item["instagram_id"],
                    "full_name": item["full_name"],
                    "followers_count": item["followers_count"],
                    "posts_count": item["posts_count"],
                    "engagement_rate": float(prof.get("engagement_rate") or 0.0),
                    "primary_format": prof.get("primary_format") or "FEED",
                    "account_type": "CURATION_MAGAZINE" if acc_type == "CURATION_MAGAZINE" else "INDIVIDUAL_CREATOR",
                    "thumbnail_url": image_urls[0] if image_urls else None,
                    "bio": (prof.get("bio") or "")[:140],
                    "source_snippet": cand.get("source_snippet") or "",
                    "discovered_round": iteration,
                }
            )
            added_this_round += 1

    logs = list(state.get("step_logs") or [])
    brand_note = f" (브랜드·기업 계정 {brand_filtered_cnt}건 자동 제외)" if brand_filtered_cnt > 0 else ""
    if len(verified) >= target_count:
        note = f"목표 인원({target_count}명) 달성 완료!{brand_note}"
    elif iteration >= int(state.get("max_iterations") or 3):
        note = f"최대 탐색 라운드({iteration}회) 도달로 탐색 종료{brand_note}"
    else:
        note = f"목표 미달({len(verified)}/{target_count}명){brand_note} ➔ 다음 라운드 연관 키워드 자동 확장 예정"

    logs.append(
        {
            "round": iteration,
            "queries": queries,
            "raw_found": len(raw_candidates),
            "verified_added": added_this_round,
            "total_verified": len(verified),
            "note": note,
        }
    )

    return {
        "verified_candidates": verified,
        "step_logs": logs,
    }


def should_continue(state: DiscoveryState) -> Literal["expand_query", "end"]:
    """Conditional Edge: 목표 인원 달성 또는 최대 라운드 도달 시 종료, 미달 시 query_planner로 루프백"""
    verified_cnt = len(state.get("verified_candidates") or [])
    target_cnt = int(state.get("target_count") or 5)
    iteration = int(state.get("iteration") or 0)
    max_iter = int(state.get("max_iterations") or 3)

    if verified_cnt >= target_cnt:
        return "end"
    if iteration >= max_iter:
        return "end"
    return "expand_query"


def build_discovery_graph():
    """LangGraph StateGraph 컴파일"""
    builder = StateGraph(DiscoveryState)
    builder.add_node("query_planner", query_planner_node)
    builder.add_node("web_search", web_search_node)
    builder.add_node("lightweight_verify", lightweight_verify_node)

    builder.add_edge(START, "query_planner")
    builder.add_edge("query_planner", "web_search")
    builder.add_edge("web_search", "lightweight_verify")
    builder.add_conditional_edges(
        "lightweight_verify",
        should_continue,
        {
            "expand_query": "query_planner",
            "end": END,
        },
    )
    return builder.compile()


_DISCOVERY_APP = build_discovery_graph()


@observe_llm(name="langgraph_influencer_discovery", as_type="span")
async def run_influencer_discovery(
    seed_keyword: str,
    brand_dna: str = "",
    campaign_appeal: str = "",
    target_count: int = 5,
    follower_tier: str = "ALL",
    exclude_ids: Optional[List[str]] = None,
    max_iterations: int = 3,
) -> Dict[str, Any]:
    """LangGraph 자동 발굴 루프 실행 엔트리포인트"""
    effective_target = max(1, min(15, int(target_count)))
    effective_max_iter = max(1, min(5, max(int(max_iterations), 5 if effective_target >= 8 else 3)))
    initial_state: DiscoveryState = {
        "seed_keyword": seed_keyword.strip(),
        "brand_dna": brand_dna or "",
        "campaign_appeal": campaign_appeal or "",
        "target_count": effective_target,
        "follower_tier": (follower_tier or "ALL").upper(),
        "exclude_ids": [i.strip().lstrip("@").lower() for i in (exclude_ids or []) if i],
        "max_iterations": effective_max_iter,
        "iteration": 0,
        "used_queries": [],
        "current_queries": [],
        "seen_handles": [],
        "raw_candidates": [],
        "verified_candidates": [],
        "step_logs": [],
    }

    with propagate_trace_context(
        session_id=f"discover-{seed_keyword.strip()[:30]}",
        metadata={"prompt_version": "discovery_v2_3way_classifier", "follower_tier": follower_tier},
    ):
        final_state = await _DISCOVERY_APP.ainvoke(initial_state)
    return {
        "seed_keyword": final_state["seed_keyword"],
        "target_count": final_state["target_count"],
        "follower_tier": final_state["follower_tier"],
        "rounds_executed": final_state["iteration"],
        "discovered_count": len(final_state["verified_candidates"]),
        "candidates": final_state["verified_candidates"],
        "step_logs": final_state["step_logs"],
    }
