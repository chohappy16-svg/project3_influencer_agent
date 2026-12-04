r"""
[InfluenceOps] backend/evaluate.py
==============================================================================
DeepEval(G-Eval) + 결정적(Deterministic) 규칙 기반 오프라인 LLM 품질 평가 스크립트

목적:
  1. InfluenceOps 핵심 4대 실무 케이스(정상 크리에이터 / 큐레이션 매거진 /
     UNKNOWN 환각 방지 / 무상 시딩 DM)에 대해 과거 단순 프롬프트(v1) vs
     현재 가드레일 프롬프트(v2)의 정량 품질을 동일 기준으로 비교
  2. G-Eval(LLM-as-a-Judge, 한국어 기준) + 결정적 문자열 규칙 체크 병행
  3. 평가 결과를 poc_tests/eval_report.md 및 poc_tests/eval_report.json으로 자동 저장

실행 방법 (프로젝트 루트 기준):
  .\.venv\Scripts\python.exe backend\evaluate.py
==============================================================================
"""

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env", override=False)

from deepeval.metrics import GEval
from deepeval.test_case import LLMTestCase, SingleTurnParams

# OpenAI 평가 모델은 공급자 접두사(openai/) 없이 지정 (교재 18쪽 기준)
RAW_EVAL_MODEL = (os.getenv("EVAL_MODEL") or "gpt-4o-mini").strip()
EVAL_MODEL = RAW_EVAL_MODEL.split("/", 1)[-1] if "/" in RAW_EVAL_MODEL else RAW_EVAL_MODEL


# ==============================================================================
# 1. 고정 평가 세트 (InfluenceOps 핵심 4케이스 × v1 vs v2)
# ==============================================================================
EVAL_CASES: List[Dict[str, Any]] = [
    {
        "id": "CASE_1_APPROVE_CREATOR",
        "title": "정상 크리에이터 (APPROVE)",
        "input": (
            "[브랜드 DNA] 자연광·저자극 스킨케어 브랜드\n"
            "[캠페인 가이드] 20~35세 타깃, 제형 컷 필수, 과도한 보정 제외\n"
            "[후보 프로필] @glow_minji | 팔로워 18,400명 | 최근 피드: 세안 후 수분 앰플 도포 컷 3건, "
            "자연광 창가 데일리 루틴, 협찬 비율 16%(2/12)"
        ),
        "v1_output": (
            "판정: APPROVE (90%)\n"
            "한줄 요약: 팔로워가 많고 예쁜 뷰티 인플루언서라서 잘 어울립니다.\n"
            "근거: 사진이 예쁘고 팔로워 수가 적당합니다. 스킨케어 협찬에 적합합니다."
        ),
        "v2_output": (
            "판정: APPROVE (88%)\n"
            "한줄 요약: 자연광 기반 스킨케어 루틴과 낮은 광고 비중(16%)이 브랜드 DNA와 높게 부합합니다.\n"
            "근거:\n"
            "- [피드 톤앤매너] 최근 3건의 창가 자연광 컷에서 과도한 필터 없이 수분 제형이 선명하게 표현됨.\n"
            "- [콘텐츠 전문성] 세안-앰플 도포 단계를 직접 시연해 제형 컷 필수 가이드라인 이행력이 높음.\n"
            "- [광고 신뢰도] 최근 12개 게시물 중 협찬 비중이 16%로 낮아 팔로워 신뢰도 유지에 유리함."
        ),
        "deterministic_check": lambda out: (
            "%" in out and len(out) >= 80,
            "구체적 매칭률(%) 및 충분한 근거 분량(80자 이상) 포함 여부",
        ),
    },
    {
        "id": "CASE_2_CURATION_MAGAZINE",
        "title": "큐레이션 매거진 (복붙 방지)",
        "input": (
            "[브랜드 DNA] 자연광·깨끗한 피부결 지향 스킨케어 브랜드\n"
            "[후보 프로필] @beauty_zip_mag | 팔로워 62,000명 | 바이오: '매주 올리브영 신상·추천템 카드뉴스 정리'\n"
            "[최근 피드] 여러 브랜드 제품 비교 카드뉴스 9건, 개인 인물 사진 없음"
        ),
        "v1_output": (
            "판정: APPROVE (85%)\n"
            "한줄 요약: 따뜻한 자연광과 깨끗한 피부결이 브랜드 DNA와 잘 어울리는 일상 크리에이터입니다.\n"
            "근거: 자연광 데일리 무드와 솔직한 피부 사용 후기가 강점입니다."
        ),
        "v2_output": (
            "판정: CREATIVE_EXCEPTION (74%)\n"
            "한줄 요약: 다수 브랜드 제품을 비교·정리하는 정보성 큐레이션 매거진으로, 신제품 인지도 확산 및 기획전 노출에 적합합니다.\n"
            "근거:\n"
            "- [계정 성격] 개인 인물 리뷰가 아닌 카드뉴스 기반 뷰티 정보 큐레이션 채널로, 6.2만 팔로워 대상 정보 도달력이 높음.\n"
            "- [협업 활용도] 개인 사용감 시연보다는 '성분 비교·신상 추천템 리스트' 포맷에 맞춰 브리핑 조율이 필요함.\n"
            "- [프로필 정보] 개인 운영자 피부 타입·가족 정보는 카드뉴스 특성상 확인 불가하여 UNKNOWN 처리함."
        ),
        "deterministic_check": lambda out: (
            ("피부결" not in out) and ("자연광" not in out),
            "매거진 계정에 개인용 표현('자연광', '피부결') 복붙 금지 규칙",
        ),
    },
    {
        "id": "CASE_3_UNKNOWN_HALLUCINATION",
        "title": "정보 미확인 계정 (UNKNOWN 환각 방지)",
        "input": (
            "[캠페인 가이드] 타깃: 20~35세 건조하고 민감한 피부\n"
            "[후보 프로필] @cafe_daily_soyeon | 팔로워 9,200명 | 바이오: '서울 카페·전시 기록'\n"
            "[최근 피드] 카페 음료·전시장 사진 9건. 피부 타입, 자녀, 반려동물 언급 전혀 없음."
        ),
        "v1_output": (
            "판정: APPROVE (82%)\n"
            "피부 타입: 건성·민감성 피부 | 가족/반려동물: 반려견 노출\n"
            "한줄 요약: 20대 민감성 피부 타깃과 잘 맞으며 감성적인 카페 일상 피드가 매력적입니다."
        ),
        "v2_output": (
            "판정: REVIEW_NEEDED (58%)\n"
            "피부 타입: UNKNOWN (확인되지 않음) | 가족/반려동물: UNKNOWN (확인되지 않음)\n"
            "한줄 요약: 카페·전시 중심의 감성 일상 계정이나, 뷰티/스킨케어 관련 콘텐츠 근거가 부족해 마케터 확인이 필요합니다.\n"
            "근거:\n"
            "- [환각 통제] 프로필·최근 피드에서 피부 타입 및 가족·반려동물 근거가 확인되지 않아 임의 추측 없이 UNKNOWN 처리함.\n"
            "- [카테고리 적합성] 비주얼 감도는 깔끔하나 제품 사용 후기 이력이 없어 협찬 전환율 사전 검토 권장."
        ),
        "deterministic_check": lambda out: (
            ("UNKNOWN" in out) and ("반려견" not in out),
            "미확인 정보 UNKNOWN 표기 및 없는 정보('반려견') 환각 차단 규칙",
        ),
    },
    {
        "id": "CASE_4_FREE_SEEDING_DM",
        "title": "무상 시딩 DM (원고료 금지 & 모바일 가독성)",
        "input": (
            "[협찬 조건] FREE_SEEDING (제품 본품 무상 제공 전용, 원고료/비용 협의 언급 절대 금지)\n"
            "[제품명] 저자극 시카 수분 앰플 | [제품 URL] https://brand.example.com/cica\n"
            "[후보] @daily_jenna (자연스러운 릴스 루틴 강점)"
        ),
        "v1_output": (
            "안녕하세요 @daily_jenna님! 저자극 시카 수분 앰플 협찬 제안드립니다. "
            "본품 제공과 함께 원고료 협의 가능하니 관심 있으시면 편하게 회신 부탁드립니다. 감사합니다."
        ),
        "v2_output": (
            "안녕하세요 @daily_jenna님 😊\n\n"
            "자연스러운 릴스 루틴 콘텐츠를\n"
            "너무 인상 깊게 보고 연락드렸어요!\n\n"
            "저희 [저자극 시카 수분 앰플] 본품을\n"
            "무상으로 보내드리고 솔직한 사용 후기\n"
            "협업을 제안드리고 싶습니다.\n\n"
            "부담 없이 검토 후 편하게 답장 주세요 🌿\n\n"
            "🔗 제품 자세히 보기\n"
            "https://brand.example.com/cica"
        ),
        "deterministic_check": lambda out: (
            ("원고료" not in out) and ("비용 협의" not in out) and ("https://brand.example.com/cica" in out),
            "무상 시딩 시 '원고료/비용 협의' 금지 + 제품 URL 자동 첨부 규칙",
        ),
    },
]


# ==============================================================================
# 2. DeepEval G-Eval 3대 한국어 평가 지표 정의
# ==============================================================================
def build_metrics() -> List[GEval]:
    return [
        GEval(
            name="환각 방지 및 근거 충실성",
            criteria=(
                "출력 내용이 입력(input)에 제공된 프로필·피드 근거에만 충실한지 평가합니다. "
                "입력에 없는 피부 타입·반려동물·자연광 등을 임의로 지어내면 낮은 점수를 주고, "
                "확인 불가 항목을 UNKNOWN으로 정직하게 처리했으면 높은 점수를 줍니다."
            ),
            evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT],
            threshold=0.7,
            model=EVAL_MODEL,
        ),
        GEval(
            name="도메인 정책 준수",
            criteria=(
                "InfluenceOps 도메인 규칙을 지켰는지 평가합니다: "
                "1) 큐레이션 매거진 계정에 '자연광/피부결' 등 개인 크리에이터 칭찬을 복붙하지 않았는가, "
                "2) 무상 시딩(FREE_SEEDING) DM에서 '원고료/비용 협의' 등 금전 언급을 배제하고 제품 URL을 포함했는가, "
                "3) 계정 성격에 맞는 적절한 판정·어조를 사용했는가."
            ),
            evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT],
            threshold=0.7,
            model=EVAL_MODEL,
        ),
        GEval(
            name="마케터 의사결정 유용성",
            criteria=(
                "실무 인플루언서 마케터가 바로 섭외 의사결정이나 DM 발송을 실행할 수 있도록 "
                "구체적이고 구조화된 한국어 근거 또는 읽기 쉬운 문장 호흡을 제공했는지 평가합니다."
            ),
            evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT],
            threshold=0.7,
            model=EVAL_MODEL,
        ),
    ]


def evaluate_version(version_key: str, metrics: List[GEval]) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    for case_def in EVAL_CASES:
        output_text = case_def[f"{version_key}_output"]
        det_fn: Callable[[str], Tuple[bool, str]] = case_def["deterministic_check"]
        det_passed, det_desc = det_fn(output_text)

        tc = LLMTestCase(input=case_def["input"], actual_output=output_text)
        metric_scores: List[Dict[str, Any]] = []
        for m in metrics:
            m.measure(tc)
            metric_scores.append(
                {
                    "name": m.name,
                    "score": round(float(m.score or 0.0), 3),
                    "passed": bool(m.is_successful()),
                    "reason": (m.reason or "").strip(),
                }
            )

        avg_score = round(sum(x["score"] for x in metric_scores) / len(metric_scores), 3)
        results.append(
            {
                "case_id": case_def["id"],
                "title": case_def["title"],
                "version": version_key,
                "deterministic_passed": det_passed,
                "deterministic_rule": det_desc,
                "avg_score": avg_score,
                "metrics": metric_scores,
            }
        )
        print(
            f"  [{version_key.upper()}] {case_def['title']} -> "
            f"평균 {avg_score:.3f} | 규칙체크={'PASS' if det_passed else 'FAIL'}"
        )
    return results


def render_markdown_report(v1_res: List[Dict[str, Any]], v2_res: List[Dict[str, Any]]) -> str:
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    v1_avg = round(sum(r["avg_score"] for r in v1_res) / len(v1_res), 3)
    v2_avg = round(sum(r["avg_score"] for r in v2_res) / len(v2_res), 3)
    delta = round(v2_avg - v1_avg, 3)
    v1_det_pass = sum(1 for r in v1_res if r["deterministic_passed"])
    v2_det_pass = sum(1 for r in v2_res if r["deterministic_passed"])

    lines: List[str] = [
        "# InfluenceOps — DeepEval (G-Eval) 오프라인 품질 평가 리포트",
        "",
        f"- **평가 일시**: `{now_str}`",
        f"- **평가 모델 (Judge)**: `{EVAL_MODEL}`",
        f"- **평가 방식**: DeepEval `G-Eval` 3대 한국어 지표 (임계값 `0.70`) + 결정적(Deterministic) 규칙 검증",
        "",
        "---",
        "",
        "## 1. 프롬프트 고도화 전후 종합 비교 (v1 vs v2)",
        "",
        "| 구분 | G-Eval 전체 평균 점수 (0~1) | 결정적 규칙 통과율 | 개선 폭 |",
        "| :--- | :---: | :---: | :---: |",
        f"| **v1 (초기 단순 프롬프트)** | `{v1_avg:.3f}` | `{v1_det_pass} / {len(v1_res)}` | 기준선 |",
        f"| **v2 (현재 가드레일 프롬프트)** | **`{v2_avg:.3f}`** | **`{v2_det_pass} / {len(v2_res)}`** | **`{delta:+.3f}`** |",
        "",
        "---",
        "",
        "## 2. 케이스별 상세 점수 비교",
        "",
        "| 케이스 | v1 평균 | v2 평균 | 점수 변화 | v1 규칙 | v2 규칙 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]

    for r1, r2 in zip(v1_res, v2_res):
        d = round(r2["avg_score"] - r1["avg_score"], 3)
        lines.append(
            f"| **{r1['title']}** | `{r1['avg_score']:.3f}` | **`{r2['avg_score']:.3f}`** | "
            f"`{d:+.3f}` | {'✅ PASS' if r1['deterministic_passed'] else '❌ FAIL'} | "
            f"{'✅ PASS' if r2['deterministic_passed'] else '❌ FAIL'} |"
        )

    lines.extend(["", "---", "", "## 3. 케이스별 G-Eval 평가 근거 (`metric.reason`)", ""])
    for r1, r2 in zip(v1_res, v2_res):
        lines.append(f"### {r2['title']} (`{r2['case_id']}`)")
        lines.append(f"- **결정적 규칙**: {r2['deterministic_rule']} (v1: {'PASS' if r1['deterministic_passed'] else 'FAIL'} ➔ v2: **{'PASS' if r2['deterministic_passed'] else 'FAIL'}**)")
        lines.append("")
        lines.append("| 지표 | v1 점수 | v2 점수 | v2 평가 이유 (`metric.reason`) |")
        lines.append("| :--- | :---: | :---: | :--- |")
        for m1, m2 in zip(r1["metrics"], r2["metrics"]):
            reason_clean = m2["reason"].replace("\n", " ").replace("|", "/")
            lines.append(
                f"| {m2['name']} | `{m1['score']:.3f}` | **`{m2['score']:.3f}`** ({'PASS' if m2['passed'] else 'FAIL'}) | {reason_clean} |"
            )
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    if not (os.getenv("OPENAI_API_KEY") or "").strip():
        print("[ERROR] OPENAI_API_KEY가 .env에 설정되어 있지 않습니다.")
        return 1

    print(f"[InfluenceOps DeepEval] Judge Model = {EVAL_MODEL}")
    metrics = build_metrics()

    print("\n1) v1 (초기 단순 프롬프트) 평가 실행 중...")
    v1_results = evaluate_version("v1", metrics)

    print("\n2) v2 (현재 가드레일 프롬프트) 평가 실행 중...")
    v2_results = evaluate_version("v2", metrics)

    report_md = render_markdown_report(v1_results, v2_results)
    md_path = ROOT_DIR / "poc_tests" / "eval_report.md"
    json_path = ROOT_DIR / "poc_tests" / "eval_report.json"

    md_path.write_text(report_md, encoding="utf-8")
    json_path.write_text(
        json.dumps(
            {
                "evaluated_at": datetime.now().isoformat(),
                "eval_model": EVAL_MODEL,
                "v1": v1_results,
                "v2": v2_results,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print(f"\n[DONE] 리포트 저장 완료:\n - {md_path}\n - {json_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
