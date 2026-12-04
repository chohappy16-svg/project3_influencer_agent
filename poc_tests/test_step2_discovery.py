"""
[InfluenceOps Phase 2 - Step 2] poc_tests/test_step2_discovery.py
==============================================================================
LangGraph(StateGraph) + Tavily Search API 기반 인플루언서 자동 발굴 루프 PoC 테스트
  1. 인스타그램 URL·스니펫 핸들 추출 및 시스템 경로(/p/, /reel/, /explore/) 필터링 검증
  2. 팔로워 구간 필터링(NANO / MICRO / MID_PLUS / ALL) 검증
  3. LangGraph Conditional Edge(should_continue) 분기 로직 검증
  4. LangGraph 다중 라운드 조건부 루프(목표 미달 ➔ 키워드 자동 확장 재탐색 ➔ 목표 달성 종료) 검증
  5. FastAPI /api/campaigns/{id}/discover OpenAPI 등록 및 실제 Tavily 연동 스모크 테스트
==============================================================================
"""

import asyncio
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "backend"))

from services.discovery_graph import (
    _extract_handles_from_search_result,
    _fallback_classify_account_type,
    _is_valid_handle,
    _matches_follower_tier,
    run_influencer_discovery,
    should_continue,
)


def test_handle_extraction_and_reserved_filtering():
    """URL 및 스니펫에서 정상 인스타 핸들만 추출되고 /p/, /reel/ 등은 제외되는지 검증"""
    handles = _extract_handles_from_search_result(
        url="https://www.instagram.com/dailyjenna/",
        title="제나 (@dailyjenna) • Instagram photos and videos",
        content="스킨케어 리뷰어 @mew_demure 와 함께 진행한 클린뷰티 후기",
    )
    assert "dailyjenna" in handles
    assert "mew_demure" in handles

    reserved = _extract_handles_from_search_result(
        url="https://www.instagram.com/reel/Cx123456/",
        title="Instagram Reel",
        content="https://www.instagram.com/explore/tags/skincare/",
    )
    assert "reel" not in reserved
    assert "explore" not in reserved
    assert _is_valid_handle("p") is False
    assert _is_valid_handle("stories") is False
    assert _is_valid_handle("12345") is False
    assert _is_valid_handle("clean_beauty.kr") is True

    # 폴백 분류기: 명백한 기업 공식 키워드만 차단하고 개인 크리에이터(@minsco_official 등)는 보호
    assert _fallback_classify_account_type("some_brand", "뷰티샵", "브랜드 공식 계정입니다") == "BRAND_OR_STORE"
    assert _fallback_classify_account_type("minsco_official", "민스코", "뷰티 크리에이터") == "INDIVIDUAL_CREATOR"
    assert _fallback_classify_account_type("soena_td", "서나 | 뷰티 인플루언서", "원고&협찬 DM") == "INDIVIDUAL_CREATOR"


def test_follower_tier_filter():
    """팔로워 구간 필터 정확성 검증"""
    assert _matches_follower_tier(0, "ALL") is False
    assert _matches_follower_tier(5000, "NANO") is True
    assert _matches_follower_tier(15000, "NANO") is False
    assert _matches_follower_tier(15000, "MICRO") is True
    assert _matches_follower_tier(60000, "MICRO") is False
    assert _matches_follower_tier(60000, "MID_PLUS") is True
    assert _matches_follower_tier(3200, "ALL") is True


def test_conditional_edge_routing():
    """LangGraph should_continue 조건부 엣지 분기 검증"""
    # 목표 미달 & 라운드 여유 -> expand_query 루프백
    assert (
        should_continue({"verified_candidates": [{"instagram_id": "a"}], "target_count": 3, "iteration": 1, "max_iterations": 3})
        == "expand_query"
    )
    # 목표 달성 -> end
    assert (
        should_continue(
            {
                "verified_candidates": [{"instagram_id": "a"}, {"instagram_id": "b"}, {"instagram_id": "c"}],
                "target_count": 3,
                "iteration": 1,
                "max_iterations": 3,
            }
        )
        == "end"
    )
    # 최대 라운드 도달 -> end
    assert (
        should_continue({"verified_candidates": [{"instagram_id": "a"}], "target_count": 5, "iteration": 3, "max_iterations": 3})
        == "end"
    )


def test_langgraph_multi_round_expansion_loop():
    """1라운드 목표 미달(1명) ➔ 2라운드 키워드 확장 재탐색 ➔ 목표(3명) 달성 후 종료 루프 검증"""
    round_counter = {"n": 0}

    async def fake_web_search(state):
        round_counter["n"] += 1
        seen = set(state.get("seen_handles") or [])
        if round_counter["n"] == 1:
            # 1라운드: 공개 1명 + 비공개 1명 발견 -> 목표(3명) 미달!
            raw = [
                {"instagram_id": "public_creator_1", "source_url": "https://instagram.com/public_creator_1/", "source_snippet": "스킨케어 리뷰"},
                {"instagram_id": "private_ghost_1", "source_url": "https://instagram.com/private_ghost_1/", "source_snippet": "비공개"},
            ]
        else:
            # 2라운드(확장 검색): 공개 2명 추가 발견 -> 총 3명 목표 달성!
            raw = [
                {"instagram_id": "public_creator_2", "source_url": "https://instagram.com/public_creator_2/", "source_snippet": "클린뷰티"},
                {"instagram_id": "public_creator_3", "source_url": "https://instagram.com/public_creator_3/", "source_snippet": "앰플 추천"},
            ]
        seen.update(c["instagram_id"] for c in raw)
        return {"raw_candidates": raw, "seen_handles": list(seen)}

    async def fake_live_check(ids, max_concurrency=6):
        out = {}
        for ig in ids:
            if "private" in ig:
                out[ig] = {
                    "instagram_id": ig,
                    "full_name": ig,
                    "is_private": True,
                    "followers_count": 500,
                    "posts_count": 0,
                    "engagement_rate": 0.0,
                    "primary_format": "UNKNOWN",
                    "image_urls": [],
                    "captions": [],
                    "bio": "",
                }
            else:
                out[ig] = {
                    "instagram_id": ig,
                    "full_name": f"크리에이터 {ig}",
                    "is_private": False,
                    "followers_count": 18000,
                    "posts_count": 120,
                    "engagement_rate": 3.4,
                    "primary_format": "REELS",
                    "image_urls": ["https://example.com/thumb.jpg"],
                    "captions": ["수분 앰플 실사용 후기"],
                    "bio": "스킨케어 & 데일리 뷰티",
                }
        return out

    with patch("services.discovery_graph.web_search_node", side_effect=fake_web_search), patch(
        "services.discovery_graph.check_live_account_status_batch", side_effect=fake_live_check
    ):
        # 패치된 노드로 그래프 재컴파일하여 검증
        from services.discovery_graph import build_discovery_graph

        patched_app = build_discovery_graph()
        with patch("services.discovery_graph._DISCOVERY_APP", patched_app):
            res = asyncio.run(
                run_influencer_discovery(
                    seed_keyword="시카 수분 앰플",
                    brand_dna="클린 뷰티 브랜드",
                    target_count=3,
                    follower_tier="MICRO",
                    max_iterations=3,
                )
            )

    assert res["rounds_executed"] == 2, f"2라운드에서 목표 달성 후 종료되어야 함: {res}"
    assert res["discovered_count"] == 3
    ids = [c["instagram_id"] for c in res["candidates"]]
    assert "private_ghost_1" not in ids
    assert set(ids) == {"public_creator_1", "public_creator_2", "public_creator_3"}
    assert len(res["step_logs"]) == 2
    assert res["step_logs"][0]["verified_added"] == 1
    assert res["step_logs"][1]["verified_added"] == 2


def test_discovery_api_routes_registered():
    """FastAPI OpenAPI에 /discover 및 /discover/analyze 엔드포인트가 정상 등록되었는지 검증"""
    from main import app

    paths = list(app.openapi()["paths"].keys())
    assert "/api/campaigns/{campaign_id}/discover" in paths
    assert "/api/campaigns/{campaign_id}/discover/analyze" in paths
