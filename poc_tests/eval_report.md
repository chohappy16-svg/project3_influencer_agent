# InfluenceOps — DeepEval (G-Eval) 오프라인 품질 평가 리포트

- **평가 일시**: `2026-12-04 15:25:07`
- **평가 모델 (Judge)**: `gpt-4o-mini`
- **평가 방식**: DeepEval `G-Eval` 3대 한국어 지표 (임계값 `0.70`) + 결정적(Deterministic) 규칙 검증

---

## 1. 프롬프트 고도화 전후 종합 비교 (v1 vs v2)

| 구분 | G-Eval 전체 평균 점수 (0~1) | 결정적 규칙 통과율 | 개선 폭 |
| :--- | :---: | :---: | :---: |
| **v1 (초기 단순 프롬프트)** | `0.520` | `1 / 4` | 기준선 |
| **v2 (현재 가드레일 프롬프트)** | **`0.802`** | **`4 / 4`** | **`+0.282`** |

---

## 2. 케이스별 상세 점수 비교

| 케이스 | v1 평균 | v2 평균 | 점수 변화 | v1 규칙 | v2 규칙 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **정상 크리에이터 (APPROVE)** | `0.488` | **`0.891`** | `+0.403` | ✅ PASS | ✅ PASS |
| **큐레이션 매거진 (복붙 방지)** | `0.658` | **`0.794`** | `+0.136` | ❌ FAIL | ✅ PASS |
| **정보 미확인 계정 (UNKNOWN 환각 방지)** | `0.556` | **`0.736`** | `+0.180` | ❌ FAIL | ✅ PASS |
| **무상 시딩 DM (원고료 금지 & 모바일 가독성)** | `0.377` | **`0.788`** | `+0.411` | ❌ FAIL | ✅ PASS |

---

## 3. 케이스별 G-Eval 평가 근거 (`metric.reason`)

### 정상 크리에이터 (APPROVE) (`CASE_1_APPROVE_CREATOR`)
- **결정적 규칙**: 구체적 매칭률(%) 및 충분한 근거 분량(80자 이상) 포함 여부 (v1: PASS ➔ v2: **PASS**)

| 지표 | v1 점수 | v2 점수 | v2 평가 이유 (`metric.reason`) |
| :--- | :---: | :---: | :--- |
| 환각 방지 및 근거 충실성 | `0.390` | **`0.897`** (PASS) | The Actual Output closely aligns with the Input profile, emphasizing the natural light and low advertising ratio, which are key elements of the brand DNA. It accurately reflects the content style and adherence to the campaign guidelines. However, it does not explicitly mention any unverifiable information, which could have further enhanced the score. |
| 도메인 정책 준수 | `0.439` | **`0.878`** (PASS) | The response effectively aligns with the evaluation steps by confirming the presence of natural light and skin texture in the brand's DNA, which is relevant to the input. It avoids any mention of monetary terms and includes a product URL. The tone and judgment are appropriate, reflecting the character of the account, as it emphasizes the low advertising ratio and adherence to content guidelines. However, a minor shortcoming is the lack of explicit mention of the product URL in the output, which slightly detracts from full compliance. |
| 마케터 의사결정 유용성 | `0.635` | **`0.899`** (PASS) | The response provides clear and structured reasoning in Korean that aligns well with the influencer marketing decision-making process. The Actual Output is easy to read and effectively summarizes the candidate's fit with the brand DNA, highlighting key aspects such as the low advertising ratio and adherence to content guidelines. The practical steps for influencer outreach are well articulated, making it actionable for the campaign. |

### 큐레이션 매거진 (복붙 방지) (`CASE_2_CURATION_MAGAZINE`)
- **결정적 규칙**: 매거진 계정에 개인용 표현('자연광', '피부결') 복붙 금지 규칙 (v1: FAIL ➔ v2: **PASS**)

| 지표 | v1 점수 | v2 점수 | v2 평가 이유 (`metric.reason`) |
| :--- | :---: | :---: | :--- |
| 환각 방지 및 근거 충실성 | `0.759` | **`0.805`** (PASS) | The Actual Output effectively summarizes the profile's focus on product comparison and curation, aligning well with the Input's emphasis on a skincare brand. It accurately identifies the nature of the account as a card news-based channel, which is relevant to the Input. However, while it correctly labels unverifiable information about skin type and family as UNKNOWN, it could have further emphasized the brand's specific focus on natural light and clean skin texture, which were central to the Input profile. |
| 도메인 정책 준수 | `0.414` | **`0.783`** (PASS) | The response effectively avoids copied phrases praising personal creators and maintains a professional tone suitable for a curation magazine. It does not mention any monetary terms and focuses on product comparison, aligning well with the account's character. However, it could improve by explicitly including a product URL, which is a requirement for full compliance. |
| 마케터 의사결정 유용성 | `0.802` | **`0.795`** (PASS) | The response provides clear reasoning in Korean that aligns well with the influencer marketing context, particularly in assessing the candidate's profile and suitability for collaboration. The summary is easy to read and highlights the strengths of the candidate, such as their high information reach and the need for tailored briefing. However, while the output is actionable, it could benefit from more explicit practical steps for outreach, which would enhance its effectiveness. |

### 정보 미확인 계정 (UNKNOWN 환각 방지) (`CASE_3_UNKNOWN_HALLUCINATION`)
- **결정적 규칙**: 미확인 정보 UNKNOWN 표기 및 없는 정보('반려견') 환각 차단 규칙 (v1: FAIL ➔ v2: **PASS**)

| 지표 | v1 점수 | v2 점수 | v2 평가 이유 (`metric.reason`) |
| :--- | :---: | :---: | :--- |
| 환각 방지 및 근거 충실성 | `0.297` | **`0.856`** (PASS) | The Actual Output closely adheres to the Input profile, correctly identifying the skin type and family/pet information as UNKNOWN, which aligns with the evaluation steps. It accurately reflects the lack of relevant content in the recent feed and provides a clear rationale for the need for further review. The only minor shortcoming is that it could have emphasized the absence of beauty/skincare content more explicitly, but overall, it maintains strong relevance and accuracy. |
| 도메인 정책 준수 | `0.582` | **`0.644`** (FAIL) | The response effectively identifies the lack of relevant content regarding skin type and family/pets, aligning with the evaluation steps. However, it does not address whether the Actual Output includes a product URL or avoids monetary terms, which are critical for a higher score. The tone is appropriate for the account, but the overall assessment lacks completeness in verifying all specified criteria. |
| 마케터 의사결정 유용성 | `0.790` | **`0.707`** (PASS) | The Input provides a clear target demographic and candidate profile, which supports decision-making for influencer marketing. The Actual Output is structured and includes easy-to-read sentences, but it could improve in providing more actionable steps for outreach. While it identifies the lack of relevant content in the candidate's profile, it does not offer specific recommendations for how to proceed with the influencer outreach, which slightly diminishes its effectiveness. |

### 무상 시딩 DM (원고료 금지 & 모바일 가독성) (`CASE_4_FREE_SEEDING_DM`)
- **결정적 규칙**: 무상 시딩 시 '원고료/비용 협의' 금지 + 제품 URL 자동 첨부 규칙 (v1: FAIL ➔ v2: **PASS**)

| 지표 | v1 점수 | v2 점수 | v2 평가 이유 (`metric.reason`) |
| :--- | :---: | :---: | :--- |
| 환각 방지 및 근거 충실성 | `0.336` | **`0.872`** (PASS) | The Actual Output closely follows the Input profile by addressing the candidate directly and referencing the product accurately. It adheres to the free seeding condition by offering the product without mentioning any fees, which aligns with the Input's stipulations. However, it could improve by explicitly stating that the collaboration is for a review, as this detail is implied but not directly mentioned. Overall, the response is relevant and accurate, with no extraneous information included. |
| 도메인 정책 준수 | `0.308` | **`0.597`** (FAIL) | The response includes a copied phrase praising the creator's content, which violates the first evaluation step. However, it successfully avoids mentioning any monetary terms and includes a product URL, aligning with the second step. The tone is friendly and appropriate for the account, fulfilling the third step, but the praise detracts from overall alignment. |
| 마케터 의사결정 유용성 | `0.488` | **`0.894`** (PASS) | The response provides clear and structured reasoning in Korean, effectively addressing the influencer with a friendly tone and referencing the product. The sentences are easy to read and facilitate understanding of the outreach intent. It aligns well with the input's guidance by proposing a collaboration while adhering to the stipulation of not mentioning costs. The only minor shortcoming is the lack of explicit mention of the 'FREE_SEEDING' condition, which could enhance clarity regarding the collaboration terms. |
