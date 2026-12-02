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


BRAND_HANDLE_KEYWORDS = ("official", "_mall", "_store", "_shop", "_brand", ".official", ".mall", ".store")
BRAND_BIO_KEYWORDS = (
    "공식 계정",
    "공식계정",
    "공식몰",
    "공식 인스타그램",
    "official account",
    "고객센터",
    "스마트스토어",
    "자사몰",
    "할인 프로모션",
)


def _is_brand_official_account(handle: str, full_name: str, bio: str) -> bool:
    """브랜드 공식 계정·쇼핑몰 계정을 필터링하여 개인 크리에이터만 남깁니다."""
    h = (handle or "").strip().lower()
    if any(kw in h for kw in BRAND_HANDLE_KEYWORDS):
        return True
    combined = f"{full_name or ''} {bio or ''}".lower()
    if any(kw in combined for kw in BRAND_BIO_KEYWORDS):
        return True
    return False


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

    # 안전한 키워드 확장 폴백
    fallback_sets = [
        [f"{seed_keyword} 스킨케어 코덕 인스타그램", f"{seed_keyword} 뷰티 크리에이터 리뷰"],
        [f"클린뷰티 데일리 메이크업 인플루언서", f"민감성 피부 스킨케어 루틴 인스타그램"],
        [f"뷰티 체험단 협찬 인스타 크리에이터", f"화장품 솔직후기 뷰티 블로거 인스타그램"],
    ]
    idx = min(max(0, iteration - 2), len(fallback_sets) - 1)
    return fallback_sets[idx]


# ==============================================================================
# LangGraph Nodes
# ==============================================================================
async def query_planner_node(state: DiscoveryState) -> Dict[str, Any]:
    """Node 1: 라운드별 검색 쿼리 생성 (1라운드: 직관 검색 / 2라운드+: 연관 키워드 자동 확장)"""
    next_iter = state["iteration"] + 1
    seed = state["seed_keyword"].strip() or "스킨케어 뷰티"
    used = list(state.get("used_queries") or [])

    if next_iter == 1:
        queries = [
            f"{seed} 뷰티 인플루언서 인스타그램",
            f"{seed} 리뷰 크리에이터 인스타그램",
        ]
    else:
        queries = await _expand_queries_with_llm(
            seed_keyword=seed,
            brand_dna=state.get("brand_dna") or "",
            used_queries=used,
            iteration=next_iter,
        )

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
                    max_results=8,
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
    if raw_candidates and len(verified) < target_count:
        ids_to_check = [c["instagram_id"] for c in raw_candidates]
        live_map = await check_live_account_status_batch(ids_to_check, max_concurrency=6)

        for cand in raw_candidates:
            if len(verified) >= target_count:
                break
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

            # 비공개 / 게시물 0건 / 수집된 미디어 0건 즉시 탈락 (환각 원천 차단)
            if is_priv or posts_cnt <= 0 or has_no_media:
                continue

            # 브랜드 공식몰/기업 계정 제외 (개인 크리에이터만 선별)
            if _is_brand_official_account(prof["instagram_id"], prof.get("full_name") or "", prof.get("bio") or ""):
                continue

            # 팔로워 구간 필터링
            if not _matches_follower_tier(followers_cnt, follower_tier):
                continue

            verified.append(
                {
                    "instagram_id": prof["instagram_id"],
                    "full_name": prof.get("full_name") or prof["instagram_id"],
                    "followers_count": followers_cnt,
                    "posts_count": posts_cnt,
                    "engagement_rate": float(prof.get("engagement_rate") or 0.0),
                    "primary_format": prof.get("primary_format") or "FEED",
                    "thumbnail_url": image_urls[0] if image_urls else None,
                    "bio": (prof.get("bio") or "")[:140],
                    "source_snippet": cand.get("source_snippet") or "",
                    "discovered_round": iteration,
                }
            )
            added_this_round += 1

    logs = list(state.get("step_logs") or [])
    if len(verified) >= target_count:
        note = f"목표 인원({target_count}명) 달성 완료!"
    elif iteration >= int(state.get("max_iterations") or 3):
        note = f"최대 탐색 라운드({iteration}회) 도달로 탐색 종료"
    else:
        note = f"목표 미달({len(verified)}/{target_count}명) ➔ 다음 라운드 연관 키워드 자동 확장 예정"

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
    initial_state: DiscoveryState = {
        "seed_keyword": seed_keyword.strip(),
        "brand_dna": brand_dna or "",
        "campaign_appeal": campaign_appeal or "",
        "target_count": max(1, min(15, int(target_count))),
        "follower_tier": (follower_tier or "ALL").upper(),
        "exclude_ids": [i.strip().lstrip("@").lower() for i in (exclude_ids or []) if i],
        "max_iterations": max(1, min(4, int(max_iterations))),
        "iteration": 0,
        "used_queries": [],
        "current_queries": [],
        "seen_handles": [],
        "raw_candidates": [],
        "verified_candidates": [],
        "step_logs": [],
    }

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
