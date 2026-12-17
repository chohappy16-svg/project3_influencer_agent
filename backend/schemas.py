"""
[InfluenceOps Phase 2 MVP] backend/schemas.py
==============================================================================
Pydantic v2 입출력 스키마 및 환각(Hallucination) 통제 AI Structured Output 스키마 정의
- 피부 타입, 가족/반려동물 노출 등 미확인 정보에 대한 'UNKNOWN(파악 불가)' 강제 처리 반영
==============================================================================
"""

import re
from datetime import datetime
from typing import List, Literal, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


# ==============================================================================
# 1. AI Structured Output 스키마 (UNKNOWN 환각 통제 포함)
# ==============================================================================
class FrameAnalysisItem(BaseModel):
    aesthetic_score: int = Field(..., ge=1, le=10, description="1~10점 비주얼 감도 점수")
    texture_rendering: Literal["NATURAL_GLOW", "MODERATE_EDIT", "HEAVY_FILTER", "UNANALYZABLE"]
    lifestyle_context: Literal["BEAUTY_HIGH_INVOLVEMENT", "DAILY_CASUAL", "IRRELEVANT", "UNANALYZABLE"]
    scene_type_kr: str = Field(..., max_length=30, description="구체적 촬영 연출 형태 한글 요약")


class InfluencerAIOutputSchema(BaseModel):
    """투트랙 AI 라우팅(1차 Gemini Flash / 2차 GPT-4o) 공통 Structured Output 스키마"""

    overall_match_percentage: int = Field(..., ge=0, le=100, description="종합 매칭률 (0~100%)")
    fit_status: Literal["APPROVE", "CREATIVE_EXCEPTION", "REVIEW_NEEDED", "REJECT", "DATA_INSUFFICIENT"]
    one_line_verdict: str = Field(..., min_length=5, max_length=90, description="리스트 뷰에 표시할 1줄 핵심 판정 요약")

    # 환각(Hallucination) 통제 필드 — 게시물에서 명확히 확인되지 않으면 반드시 'UNKNOWN' 반환
    skin_type: Literal["DRY", "OILY", "COMBINATION", "SENSITIVE", "ACNE_PRONE", "UNKNOWN"] = Field(
        default="UNKNOWN",
        description="캡션·영상에서 명시적으로 확인된 피부 타입 (미확인 시 추측 금지, 반드시 UNKNOWN)",
    )
    family_pet_exposure: Literal["BABY_KIDS", "PET_COMPANION", "BOTH", "NONE_VISIBLE", "UNKNOWN"] = Field(
        default="UNKNOWN",
        description="영유아·자녀 또는 반려동물 노출 여부 (미확인 시 반드시 UNKNOWN)",
    )
    communication_authenticity: Literal["HIGH", "MEDIUM", "LOW", "UNKNOWN"] = Field(
        default="UNKNOWN",
        description="팔로워 소통 및 리뷰 진정성 수준 (단순 전단지/봇은 LOW, 미확인 시 UNKNOWN)",
    )
    feed_coherence: Literal["FOCUSED_NICHE", "MIXED_LIFESTYLE", "UNFOCUSED_MISC", "UNKNOWN"] = Field(
        default="UNKNOWN",
        description=(
            "전체 피드 일관성 판별: "
            "FOCUSED_NICHE(뷰티·스킨케어 등 전문 카테고리 집중) | "
            "MIXED_LIFESTYLE(카페·패션·뷰티·일상이 감각적 톤앤매너로 통일된 라이프스타일) | "
            "UNFOCUSED_MISC(음식·잡화·경품·일상이 무질서하게 섞여 톤과 구도가 중구난방인 잡 계정) | "
            "UNKNOWN(판독 불가)"
        ),
    )
    ad_saturation: Literal["LOW", "MODERATE", "HIGH_QUALITY_AD", "LOW_QUALITY_AD", "UNKNOWN"] = Field(
        default="UNKNOWN",
        description=(
            "협찬·체험단 비중 및 결과물 퀄리티: "
            "LOW(협찬 적음) | MODERATE(적정) | "
            "HIGH_QUALITY_AD(협찬/체험단 도배이나 촬영·연출·제품 표현 퀄리티 우수 -> 검토 필요 대상) | "
            "LOW_QUALITY_AD(성의 없는 의무성 협찬·체험단 도배 -> 부적합) | UNKNOWN"
        ),
    )
    creator_authenticity: Literal["HUMAN_REAL", "AI_SUSPECTED", "AI_CREATOR"] = Field(
        default="HUMAN_REAL",
        description=(
            "크리에이터 실존성 판별 (보수적 기준): "
            "HUMAN_REAL(실존 인물 기반 — 자막/보이스오버/컷편집 등 편집 보조 AI 사용도 반드시 HUMAN_REAL) | "
            "AI_SUSPECTED(가상 캐릭터·AI 생성 화보/영상 비중이 높아 실사 신뢰도 육안 확인 필요) | "
            "AI_CREATOR(바이오·캡션에 가상인간/AI 모델/AI 아티스트를 명시하거나 피드 전반이 AI 생성 캐릭터·영상으로 구성된 계정)"
        ),
    )
    authenticity_note: Optional[str] = Field(
        default=None,
        max_length=120,
        description="AI_CREATOR 또는 AI_SUSPECTED 판정 시에만 작성하는 1줄 근거 (HUMAN_REAL이면 빈 값 또는 생략)",
    )

    expected_collisions: List[str] = Field(default_factory=list)
    rationale_bullets: List[str] = Field(..., min_length=1, max_length=4)
    media_analysis: List[FrameAnalysisItem] = Field(..., min_length=1)


# ==============================================================================
# 2. Auth / BrandDNA / Campaign / Batch API 요청·응답 스키마
# ==============================================================================
class UserSignupRequest(BaseModel):
    email: EmailStr = Field(..., examples=["marketer@influenceops.ai"])
    password: str = Field(..., min_length=8, max_length=32, examples=["password1234!"])
    company_name: Optional[str] = Field(default="클린뷰티 랩", examples=["클린뷰티 랩"])
    brand_url: str = Field(..., examples=["https://www.innisfree.com"])

    @field_validator("password")
    @classmethod
    def validate_password_complexity(cls, v: str) -> str:
        if len(v) < 8 or len(v) > 32:
            raise ValueError("비밀번호는 8자 이상 32자 이하로 입력해 주세요.")
        if not re.search(r"[!@#$%^&*(),.?\":{}|<>_\-+=\[\]\\/~`']", v):
            raise ValueError("비밀번호에는 특수문자(!@# 등)가 최소 1개 이상 포함되어야 합니다.")
        return v


class UserSignupResponse(BaseModel):
    message: str
    user_id: int
    email: str
    company_name: Optional[str] = None
    brand_url: str
    brand_dna: str


class UserLoginRequest(BaseModel):
    email: EmailStr = Field(..., examples=["marketer@influenceops.ai"])
    password: str = Field(..., examples=["password1234"])


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: int
    company_name: Optional[str] = None
    role: str = "USER"
    is_active: bool = True
    brand_url: Optional[str] = None
    brand_dna_summary: Optional[str] = None


class UserRead(BaseModel):
    id: int
    email: str
    company_name: Optional[str] = None
    role: str = "USER"
    is_active: bool = True
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class UserMeResponse(BaseModel):
    user_id: int
    email: str
    company_name: Optional[str] = None
    role: str = "USER"
    is_active: bool = True
    brand_url: Optional[str] = None
    brand_dna_summary: Optional[str] = None


class BrandDnaUpdateRequest(BaseModel):
    company_name: Optional[str] = None
    brand_url: str
    full_dna_text: Optional[str] = None
    re_extract: bool = False


class BrandDnaResponse(BaseModel):
    message: str
    user_id: int
    company_name: Optional[str] = None
    brand_url: str
    brand_dna_summary: str


class BrandDNACreate(BaseModel):
    brand_name: str
    brand_url: Optional[str] = None
    target_audience: Optional[str] = None
    visual_mood: Optional[str] = None
    core_selling_point: Optional[str] = None
    full_dna_text: str


class CampaignCreate(BaseModel):
    title: str = Field(..., examples=["순한 수분 앰플 1차 캠페인"])
    product_name: Optional[str] = Field(default="저자극 시카 수분 앰플", examples=["저자극 시카 수분 앰플"])
    product_url: Optional[str] = Field(default=None, examples=["https://brand.com/products/cica-ampoule"])
    product_image_url: Optional[str] = Field(default=None, examples=["https://brand.com/images/cica-ampoule.jpg"])
    preferred_format: str = Field(default="MIXED", examples=["REELS"])
    ai_creator_policy: Literal["EXCLUDE_AI_CREATOR", "ALLOW_AI_CREATOR"] = Field(
        default="EXCLUDE_AI_CREATOR",
        description="AI 크리에이터 허용 정책: EXCLUDE_AI_CREATOR(실사 후기 전용, 기본) | ALLOW_AI_CREATOR(정보성/콘텐츠 협업 허용)",
    )
    status: str = Field(default="READY", examples=["READY"])
    start_date: Optional[str] = Field(default=None, examples=["2026-11-19"])
    end_date: Optional[str] = Field(default=None, examples=["2026-12-19"])
    is_sourcing_completed: Optional[bool] = Field(default=False, description="섭외 완료/마감 여부")
    campaign_appeal: str = Field(
        default=(
            "1. 제품 패키지 정면 노출 1컷 이상 필수\n"
            "2. 앰플 제형이 흐르는 영상/컷 1개 포함\n"
            "3. '피부 장벽 개선', '수분 광채' 키워드 삽입\n"
            "4. 맑은 자연광 및 과도한 필터/광고 전단지 배제\n"
            "5. 필수 해시태그 삽입 (#수분앰플 #클린뷰티)"
        ),
        examples=["1. 맑은 자연광 피부결 표현\n2. 과도한 필터 지양\n3. 제품 제형 컷 포함"],
    )
    brand_dna_id: Optional[int] = Field(default=None, examples=[1])


class CampaignUpdate(BaseModel):
    title: Optional[str] = None
    product_name: Optional[str] = None
    product_url: Optional[str] = None
    product_image_url: Optional[str] = None
    ai_creator_policy: Optional[Literal["EXCLUDE_AI_CREATOR", "ALLOW_AI_CREATOR"]] = None
    status: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    is_sourcing_completed: Optional[bool] = None


class CampaignResponse(BaseModel):
    id: int
    user_id: int
    brand_dna_id: Optional[int] = None
    title: str
    product_name: Optional[str] = None
    product_url: Optional[str] = None
    product_image_url: Optional[str] = None
    preferred_format: Optional[str] = "MIXED"
    ai_creator_policy: Optional[str] = "EXCLUDE_AI_CREATOR"
    status: Optional[str] = "READY"
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    is_sourcing_completed: Optional[bool] = False
    is_deleted: Optional[bool] = False
    deleted_at: Optional[datetime] = None
    campaign_appeal: str
    total_candidates: int
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class InfluencerResultItem(BaseModel):
    id: int
    campaign_id: int
    instagram_id: str
    full_name: Optional[str] = None
    followers_count: int = 0
    posts_count: int = 0
    engagement_rate: float = 0.0
    influencer_tier: Optional[str] = None
    primary_format: Optional[str] = "FEED"
    recommended_fee: Optional[str] = None
    overall_match_percentage: int
    fit_status: str
    approval_state: str
    skin_type: str
    family_pet_exposure: str
    communication_authenticity: str
    creator_authenticity: str = "HUMAN_REAL"
    authenticity_note: Optional[str] = None
    one_line_verdict: Optional[str] = None
    rationale_bullets: List[str] = Field(default_factory=list)
    thumbnails: List[str] = Field(default_factory=list)
    track_stage_completed: Optional[str] = None
    # Step 3: E2E 사후 관리 필드
    negotiation_status: str = "PENDING"
    negotiation_memo: Optional[str] = None
    tracking_carrier: Optional[str] = None
    tracking_number: Optional[str] = None
    shipping_status: str = "NOT_SHIPPED"
    shipped_at: Optional[str] = None
    delivered_at: Optional[str] = None
    due_date: Optional[str] = None
    submitted_post_url: Optional[str] = None
    fulfillment_report: Optional[dict] = None
    is_human_confirmed: bool = False

    model_config = ConfigDict(from_attributes=True)


class TokenUsageSummary(BaseModel):
    track1_gemini_calls: int
    track1_rejected_count: int
    track2_gpt4o_calls: int
    total_prompt_tokens: int
    total_completion_tokens: int
    total_cost_krw: float
    estimated_gpt4o_only_cost_krw: float
    cost_saving_percentage: float


class BatchUploadResponse(BaseModel):
    message: str
    campaign_id: int
    campaign_title: str
    total_uploaded: int
    requested_count: int = 0
    duplicate_skipped_count: int = 0
    newly_analyzed_count: int = 0
    cumulative_total_count: int = 0
    cost_summary: TokenUsageSummary
    results: List[InfluencerResultItem]


class ApprovalStateUpdate(BaseModel):
    approval_state: Literal["PENDING", "APPROVED", "SKIPPED"]


class CompareCandidateItem(BaseModel):
    id: int
    campaign_id: int
    instagram_id: str
    full_name: Optional[str] = None
    followers_count: int = 0
    posts_count: int = 0
    engagement_rate: float = 0.0
    influencer_tier: Optional[str] = None
    primary_format: Optional[str] = "FEED"
    recommended_fee: Optional[str] = None
    overall_match_percentage: int
    fit_status: str
    approval_state: str
    skin_type: str
    family_pet_exposure: str
    communication_authenticity: str
    creator_authenticity: str = "HUMAN_REAL"
    authenticity_note: Optional[str] = None
    one_line_verdict: Optional[str] = None
    rationale_bullets: List[str] = Field(default_factory=list)
    media_analysis: List[dict] = Field(default_factory=list)
    thumbnails: List[str] = Field(default_factory=list)
    negotiation_status: str = "PENDING"
    negotiation_memo: Optional[str] = None
    tracking_carrier: Optional[str] = None
    tracking_number: Optional[str] = None
    shipping_status: str = "NOT_SHIPPED"
    shipped_at: Optional[str] = None
    delivered_at: Optional[str] = None
    due_date: Optional[str] = None
    submitted_post_url: Optional[str] = None
    fulfillment_report: Optional[dict] = None
    is_human_confirmed: bool = False


class CompareResponse(BaseModel):
    campaign_id: int
    campaign_title: str
    compared_count: int
    candidates: List[CompareCandidateItem]


class DecisionRequest(BaseModel):
    decision: Literal["APPROVED", "REJECTED", "PENDING"] = Field(..., examples=["APPROVED"])


class DecisionResponse(BaseModel):
    message: str
    result_id: int
    instagram_id: str
    approval_state: str
    campaign_id: int
    campaign_cumulative_cost_krw: float
    campaign_total_tokens: int


# ==============================================================================
# 5. Phase 1 (A안) 신규 스키마: 다른 캠페인 재분석 & 1:1 맞춤형 섭외 DM 생성
# ==============================================================================
class ReAnalyzeRequest(BaseModel):
    target_campaign_id: int = Field(..., description="재분석 대상 신규 캠페인 ID", examples=[2])


class ReAnalyzeResponse(BaseModel):
    message: str
    target_campaign_id: int
    target_campaign_title: str
    result: InfluencerResultItem


class GenerateDmRequest(BaseModel):
    tone: Optional[str] = Field(
        default="FRIENDLY_PROFESSIONAL",
        description="DM 어조 (FRIENDLY_PROFESSIONAL: 정중하고 세련됨 | WARM_CASUAL: 친근하고 다정함 | HIGH_PREMIUM: 격식있는 프리미엄)",
        examples=["FRIENDLY_PROFESSIONAL"],
    )
    offer_type: Optional[Literal["FREE_SEEDING", "PAID_COLLAB"]] = Field(
        default=None,
        description="협찬 조건 (FREE_SEEDING: 무상 제품 시딩 전용 / PAID_COLLAB: 원고료 포함 유가 협업). 미지정 시 예상 원고료 기준 자동 판단",
        examples=["FREE_SEEDING"],
    )
    additional_point: Optional[str] = Field(
        default=None,
        description="추가 강조 사항 (예: 신제품 론칭 사전 체험, 팝업스토어 초대 등)",
        examples=["이번 봄 신제품 론칭 사전 체험단 초대"],
    )


class GenerateDmResponse(BaseModel):
    result_id: int
    instagram_id: str
    influencer_name: Optional[str] = None
    product_name: str
    campaign_title: str
    dm_subject: str
    dm_text: str
    model_used: str
    created_at: str


class ProductUrlParseRequest(BaseModel):
    url: str = Field(..., description="제품 판매 페이지 링크 URL", examples=["https://brand.com/products/cica-ampoule"])


class ProductUrlParseResponse(BaseModel):
    product_url: str
    product_name: Optional[str] = None
    suggested_title: Optional[str] = None
    product_image_url: Optional[str] = None
    product_description: Optional[str] = None
    message: str


class GuidelineDraftRequest(BaseModel):
    product_name: str = Field(..., min_length=1, max_length=120, description="홍보 대상 제품명")
    product_url: Optional[str] = Field(default=None, description="제품 판매 페이지 URL (선택)")
    product_description: Optional[str] = Field(default=None, description="제품 페이지에서 추출된 설명 텍스트 (선택)")
    campaign_brief: Optional[str] = Field(default=None, max_length=300, description="마케터의 이번 캠페인 1줄 핵심 의도 (선택)")
    preferred_format: Optional[str] = Field(default="MIXED", description="희망 포맷 (REELS / FEED / MIXED)")


class GuidelineDraftResponse(BaseModel):
    g1: str
    g2: str
    g3: str
    g4: str
    g5: str
    message: str


class RefreshStatusResponse(BaseModel):
    message: str
    campaign_id: int
    checked_count: int
    updated_to_unavailable_count: int
    results: List[InfluencerResultItem]


# ==============================================================================
# 6. Phase 2 Step 2: LangGraph 기반 인플루언서 자동 발굴 루프 스키마
# ==============================================================================
class DiscoveryRequest(BaseModel):
    seed_keyword: str = Field(..., min_length=1, max_length=120, examples=["저자극 시카 수분 앰플"])
    target_count: int = Field(default=5, ge=1, le=15, description="목표 발굴 인원 (1~15명)")
    follower_tier: Literal["ALL", "NANO", "MICRO", "MID_PLUS"] = Field(
        default="ALL",
        description="희망 팔로워 구간 (ALL: 전체 | NANO: ~1만 | MICRO: 1만~5만 | MID_PLUS: 5만+)",
    )
    max_iterations: int = Field(default=3, ge=1, le=4, description="최대 조건부 재탐색 라운드 (기본 3회)")


class DiscoveredCandidateItem(BaseModel):
    instagram_id: str
    full_name: Optional[str] = None
    followers_count: int = 0
    posts_count: int = 0
    engagement_rate: float = 0.0
    primary_format: str = "FEED"
    account_type: Literal["INDIVIDUAL_CREATOR", "CURATION_MAGAZINE"] = "INDIVIDUAL_CREATOR"
    thumbnail_url: Optional[str] = None
    bio: Optional[str] = None
    source_snippet: Optional[str] = None
    discovered_round: int = 1


class DiscoveryStepLog(BaseModel):
    round: int
    queries: List[str] = Field(default_factory=list)
    raw_found: int = 0
    verified_added: int = 0
    total_verified: int = 0
    note: str


class DiscoveryResponse(BaseModel):
    message: str
    campaign_id: int
    seed_keyword: str
    target_count: int
    follower_tier: str
    rounds_executed: int
    discovered_count: int
    candidates: List[DiscoveredCandidateItem]
    step_logs: List[DiscoveryStepLog]


class DiscoveryAnalyzeRequest(BaseModel):
    instagram_ids: List[str] = Field(..., min_length=1, max_length=50, description="정밀 분석할 발굴 인스타 ID 목록")


# ==============================================================================
# 7. Phase 2 Step 3: E2E 사후 관리 (섭외 · 배송 · 일정 · 사후 콘텐츠 검수) 스키마
# ==============================================================================
class GuidelineComplianceItem(BaseModel):
    rule_name: str = Field(..., description="캠페인 5대 가이드라인 또는 공정위 표기 항목")
    is_passed: bool = Field(..., description="이행 여부")
    evidence: str = Field(..., description="게시물 이미지·캡션에서 확인된 구체적 근거")


class MarketingQualityScore(BaseModel):
    hook_3sec_score: int = Field(..., ge=0, le=100, description="3초 룰 (첫 컷 시인성·후킹력)")
    pas_story_score: int = Field(..., ge=0, le=100, description="PAS 법칙 (고민-공감-해결책 스토리텔링)")
    cta_conversion_score: int = Field(..., ge=0, le=100, description="CTA 및 구매·저장 유도력")
    re_collaboration_grade: Literal["S", "A", "B", "C"] = Field(..., description="재협찬 추천 등급")
    marketing_comment: str = Field(..., description="팀장 보고서용 1줄 마케팅 퀄리티 총평")


class FulfillmentReportSchema(BaseModel):
    overall_status: Literal["PASS", "REVISION_NEEDED", "FAIL"]
    compliance_items: List[GuidelineComplianceItem] = Field(..., min_length=1)
    quality: MarketingQualityScore
    revision_dm_draft: str = Field(..., description="누락 항목 수정 요청 멘트 (통과 시 감사 멘트)")


class OperationsUpdateRequest(BaseModel):
    negotiation_status: Optional[Literal["PENDING", "NEGOTIATING", "ACCEPTED", "REJECTED"]] = None
    negotiation_memo: Optional[str] = None
    tracking_carrier: Optional[str] = None
    tracking_number: Optional[str] = None
    shipping_status: Optional[Literal["NOT_SHIPPED", "SHIPPED", "DELIVERED"]] = None
    shipped_at: Optional[str] = Field(default=None, description="발송일 (YYYY-MM-DD)")
    delivered_at: Optional[str] = Field(default=None, description="배송완료일 (YYYY-MM-DD)")
    due_date: Optional[str] = Field(default=None, description="마감일 (YYYY-MM-DD). 미입력 시 발송일/배송완료일 + 7일 자동 계산")
    submitted_post_url: Optional[str] = None


class OperationsResponse(BaseModel):
    message: str
    result_id: int
    instagram_id: str
    negotiation_status: str
    negotiation_memo: Optional[str] = None
    tracking_carrier: Optional[str] = None
    tracking_number: Optional[str] = None
    shipping_status: str = "NOT_SHIPPED"
    shipped_at: Optional[str] = None
    delivered_at: Optional[str] = None
    due_date: Optional[str] = None
    submitted_post_url: Optional[str] = None
    is_human_confirmed: bool = False


class UploadSignalItem(BaseModel):
    result_id: int
    instagram_id: str
    detected: bool = False
    matched_keyword: Optional[str] = None
    evidence: Optional[str] = None


class CampaignUploadCheckResponse(BaseModel):
    message: str
    campaign_id: int
    checked_count: int
    detected_count: int
    signals: List[UploadSignalItem] = Field(default_factory=list)


class FulfillmentCheckRequest(BaseModel):
    submitted_post_url: Optional[str] = Field(default=None, description="인플루언서가 업로드한 피드/릴스 URL")
    manual_caption: Optional[str] = Field(default=None, description="인스타 접근 제한 시 보완용 게시물 캡션 (선택)")


class FulfillmentCheckResponse(BaseModel):
    message: str
    result_id: int
    instagram_id: str
    submitted_post_url: Optional[str] = None
    report: FulfillmentReportSchema
    is_human_confirmed: bool


class HumanConfirmRequest(BaseModel):
    is_human_confirmed: bool = Field(..., description="마케터 최종 검수 승인 여부")


class HumanConfirmResponse(BaseModel):
    message: str
    result_id: int
    instagram_id: str
    is_human_confirmed: bool


# ==============================================================================
# 4. 관리자 콘솔 (Admin RBAC) 전용 스키마
# ==============================================================================
class AdminModelUsageItem(BaseModel):
    model_name: str
    calls: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    estimated_cost_krw: float = 0.0
    avg_latency_sec: float = 0.0


class AdminOverviewResponse(BaseModel):
    total_users: int = 0
    active_users: int = 0
    admin_users: int = 0
    total_campaigns: int = 0
    active_campaigns: int = 0
    total_candidates: int = 0
    approved_candidates: int = 0
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    total_cost_krw: float = 0.0
    model_breakdown: List[AdminModelUsageItem] = Field(default_factory=list)


class AdminUserItem(BaseModel):
    id: int
    email: str
    company_name: Optional[str] = None
    role: str = "USER"
    is_active: bool = True
    created_at: Optional[datetime] = None
    campaign_count: int = 0
    candidate_count: int = 0
    total_tokens: int = 0
    total_cost_krw: float = 0.0


class AdminUserUpdateRequest(BaseModel):
    role: Optional[Literal["USER", "ADMIN"]] = None
    is_active: Optional[bool] = None


class AdminCampaignItem(BaseModel):
    id: int
    title: str
    product_name: Optional[str] = None
    owner_email: str
    owner_company: Optional[str] = None
    status: str = "READY"
    ai_creator_policy: str = "EXCLUDE_AI_CREATOR"
    total_candidates: int = 0
    approved_count: int = 0
    is_deleted: bool = False
    created_at: Optional[datetime] = None


class AdminAuditLogItem(BaseModel):
    id: int
    actor_email: str
    target_email: str
    action: str
    before_value: Optional[str] = None
    after_value: Optional[str] = None
    summary: str
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)
