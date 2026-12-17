"""
[InfluenceOps] backend/routers/campaigns.py
==============================================================================
협찬 캠페인 관리 및 인플루언서 분석 API 라우터

제공 기능:
  - 캠페인 생성, 조회, 수정(제목/기간/상태), 소프트 삭제(휴지통 30일 보관), 복구, 영구 삭제
  - 제품 판매 링크 입력 시 대표 OpenGraph 썸네일(og:image) 자동 비동기 스크래핑
  - 후보 업로드(.csv / .txt / 수기 입력 가상 파일) 및 2단계 정밀 분석 비동기 파이프라인 가동
  - 캠페인 분석 결과 조회(매칭률 순 정렬), 다중 후보 좌우 비교(Compare), 확정자 엑셀(.xlsx) 내보내기
  - 마케터 섭외 상태 변경(검토 대기 <-> 승인 완료) 및 일괄 승인/취소
==============================================================================
"""

import csv
import io
import json
import re
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response, StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import func
from sqlalchemy.orm import Session

import models
import schemas
from auth_utils import get_current_user
from database import get_db
from rate_limiter import enforce_ai_rate_limit
from url_safety import validate_public_http_url
from services.discovery_graph import run_influencer_discovery
from services.influencer_analyzer import (
    check_live_account_status_batch,
    generate_outreach_dm,
    reanalyze_single_candidate,
    run_batch_analysis,
)

router = APIRouter(prefix="/api/campaigns", tags=["Campaigns & Influencer Analysis"])
results_router = APIRouter(prefix="/api/results", tags=["Influencer Decisions"])

MAX_CANDIDATES_PER_UPLOAD = 50
HEADER_TOKENS = {"instagram_id", "id", "username", "handle", "인스타아이디", "아이디", "계정", "none", "nan", "null", "p", "reel", "explore", "stories"}
HANDLE_PATTERN = re.compile(r"(?:https?://(?:www\.)?instagram\.com/|@)?([a-zA-Z0-9._]{2,30})/?")


def _parse_instagram_ids(raw_bytes: bytes, filename: str) -> List[str]:
    """
    업로드된 파일(.xlsx, .csv, .txt) 또는 수기 입력 가상 파일에서 인스타그램 아이디를 정제 추출합니다.
    - .xlsx: openpyxl 기반 전체 시트/셀을 순회하여 @handle, URL, 순수 아이디 일괄 추출
    - .csv / .txt: 행/열/구분자 파싱 및 정규식 정제
    - 헤더 행 제외, 중복 자동 필터링, 최대 50명까지 지원
    """
    raw_items: List[str] = []
    fname = (filename or "").lower()

    if fname.endswith((".xlsx", ".xlsm", ".xltx")):
        try:
            wb = load_workbook(io.BytesIO(raw_bytes), data_only=True)
            for sheet in wb.worksheets:
                for row in sheet.iter_rows(values_only=True):
                    for cell in row:
                        if cell is not None:
                            val = str(cell).strip()
                            if val:
                                raw_items.append(val)
        except Exception:
            pass
    elif fname.endswith(".csv"):
        text = raw_bytes.decode("utf-8-sig", errors="ignore").strip()
        if text:
            reader = csv.reader(io.StringIO(text))
            for row in reader:
                for col in row:
                    val = col.strip()
                    if val:
                        raw_items.append(val)
    else:
        text = raw_bytes.decode("utf-8-sig", errors="ignore").strip()
        if text:
            for line in re.split(r"[\r\n,;]+", text):
                token = line.strip()
                if token:
                    raw_items.append(token)

    cleaned_ids: List[str] = []
    seen = set()
    for item in raw_items:
        token = item.strip()
        if not token or token.lower() in HEADER_TOKENS:
            continue

        # URL이 들어온 경우 마지막 경로 추출 (예: https://instagram.com/user_id/)
        if "instagram.com/" in token.lower():
            candidate = token.rstrip("/").split("/")[-1].split("?")[0].lstrip("@").strip()
        else:
            m = HANDLE_PATTERN.search(token)
            candidate = m.group(1).lstrip("@").strip() if m else token.lstrip("@").strip()

        if (
            candidate
            and len(candidate) >= 2
            and candidate.lower() not in seen
            and candidate.lower() not in HEADER_TOKENS
            and re.match(r"^[a-zA-Z0-9._]{2,30}$", candidate)
            and not re.match(r"^[0-9.]+$", candidate)
        ):
            seen.add(candidate.lower())
            cleaned_ids.append(candidate)

        if len(cleaned_ids) >= MAX_CANDIDATES_PER_UPLOAD:
            break

    return cleaned_ids


async def extract_product_thumbnail(url: Optional[str]) -> Optional[str]:
    """제품 URL에서 OpenGraph 썸네일(og:image)을 비동기로 추출합니다. 실패 시 None 반환."""
    if not url or not url.strip():
        return None
    target = url.strip()
    if not target.startswith(("http://", "https://")):
        target = "https://" + target
    try:
        target = validate_public_http_url(target)
    except ValueError:
        return None

    parsed_path = urlparse(target).path.lower()
    if parsed_path.endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
        return target

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
    }
    try:
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=True) as client:
            resp = await client.get(target, headers=headers)
            if resp.status_code >= 400:
                return None
            soup = BeautifulSoup(resp.text, "html.parser")
            for attrs in (
                {"property": "og:image"},
                {"name": "og:image"},
                {"name": "twitter:image"},
                {"property": "twitter:image"},
            ):
                tag = soup.find("meta", attrs=attrs)
                if tag and tag.get("content"):
                    return urljoin(str(resp.url), tag["content"].strip())
            link_tag = soup.find("link", rel="image_src")
            if link_tag and link_tag.get("href"):
                return urljoin(str(resp.url), link_tag["href"].strip())
    except Exception:
        return None
    return None


@router.get("/image-proxy")
async def proxy_instagram_image(url: str = Query(..., description="프록시할 외부 이미지 URL")):
    """
    인스타그램 CDN 이미지의 Cross-Origin-Resource-Policy(CORP) 브라우저 차단을 우회해
    안전하게 이미지를 중계합니다 (엄격한 도메인 화이트리스트 + SSRF/리다이렉트 차단 적용).
    """
    try:
        target = validate_public_http_url(url)
    except ValueError:
        raise HTTPException(status_code=400, detail="허용되지 않은 이미지 URL입니다.")

    parsed = urlparse(target)
    host = (parsed.hostname or "").lower().rstrip(".")
    allowed_hosts = ("cdninstagram.com", "fbcdn.net", "instagram.com")
    if not any(host == h or host.endswith("." + h) for h in allowed_hosts):
        raise HTTPException(status_code=400, detail="허용되지 않은 이미지 도메인입니다.")

    try:
        async with httpx.AsyncClient(timeout=6.0, follow_redirects=False) as client:
            resp = await client.get(
                target,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                    "Referer": "https://www.instagram.com/",
                },
            )
            if resp.status_code != 200 or not resp.content:
                raise HTTPException(status_code=404, detail="이미지를 불러올 수 없습니다.")
            ctype = resp.headers.get("content-type", "image/jpeg").split(";")[0].strip()
            if not ctype.startswith("image/"):
                ctype = "image/jpeg"
            return Response(
                content=resp.content,
                media_type=ctype,
                headers={"Cache-Control": "public, max-age=3600"},
            )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=502, detail="이미지 프록시 요청 실패")


@router.post("", response_model=schemas.CampaignResponse, status_code=status.HTTP_201_CREATED)
async def create_campaign(
    req: schemas.CampaignCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """로그인한 마케터의 신규 협찬 캠페인을 생성하고 브랜드 DNA를 연결합니다."""
    target_dna_id = req.brand_dna_id
    if target_dna_id is not None:
        dna_obj = (
            db.query(models.BrandDNA)
            .filter(models.BrandDNA.id == target_dna_id, models.BrandDNA.user_id == current_user.id)
            .first()
        )
        if not dna_obj:
            target_dna_id = None

    if target_dna_id is None and current_user.brand_dnas:
        target_dna_id = current_user.brand_dnas[-1].id

    image_url = req.product_image_url
    if not image_url and req.product_url:
        image_url = await extract_product_thumbnail(req.product_url)

    new_campaign = models.Campaign(
        user_id=current_user.id,
        brand_dna_id=target_dna_id,
        title=req.title,
        product_name=req.product_name,
        product_url=req.product_url,
        product_image_url=image_url,
        preferred_format=req.preferred_format or "MIXED",
        ai_creator_policy=req.ai_creator_policy or "EXCLUDE_AI_CREATOR",
        status=req.status or "READY",
        start_date=req.start_date,
        end_date=req.end_date,
        is_sourcing_completed=req.is_sourcing_completed or False,
        is_deleted=False,
        campaign_appeal=req.campaign_appeal,
        total_candidates=0,
    )
    db.add(new_campaign)
    db.commit()
    db.refresh(new_campaign)
    return new_campaign


@router.get("", response_model=List[schemas.CampaignResponse])
def list_my_campaigns(
    trash: bool = Query(default=False, description="휴지통(삭제 예정) 목록 조회 여부"),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """현재 로그인한 마케터가 생성한 캠페인 목록을 최신순으로 반환합니다 (30일 지난 휴지통 항목 자동 영구 삭제)."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    expired = (
        db.query(models.Campaign)
        .filter(
            models.Campaign.user_id == current_user.id,
            models.Campaign.is_deleted == True,
            models.Campaign.deleted_at != None,
            models.Campaign.deleted_at < cutoff,
        )
        .all()
    )
    if expired:
        for exp in expired:
            db.delete(exp)
        db.commit()

    query = db.query(models.Campaign).filter(models.Campaign.user_id == current_user.id)
    if trash:
        query = query.filter(models.Campaign.is_deleted == True)
    else:
        query = query.filter((models.Campaign.is_deleted == False) | (models.Campaign.is_deleted == None))

    campaigns = query.order_by(models.Campaign.id.desc()).all()
    return campaigns


@router.patch("/{campaign_id}", response_model=schemas.CampaignResponse)
async def update_campaign(
    campaign_id: int,
    req: schemas.CampaignUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """캠페인 기간(연기/연장), 진행 상태(READY/IN_PROGRESS/COMPLETED), 제목을 수정합니다."""
    campaign = (
        db.query(models.Campaign)
        .filter(models.Campaign.id == campaign_id, models.Campaign.user_id == current_user.id)
        .first()
    )
    if not campaign:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")

    if req.title is not None:
        campaign.title = req.title
    if req.product_name is not None:
        campaign.product_name = req.product_name
    if req.product_url is not None:
        campaign.product_url = req.product_url
        if not req.product_image_url:
            extracted = await extract_product_thumbnail(req.product_url)
            campaign.product_image_url = extracted
    if req.product_image_url is not None:
        campaign.product_image_url = req.product_image_url
    if req.ai_creator_policy is not None:
        campaign.ai_creator_policy = req.ai_creator_policy
    if req.status is not None:
        campaign.status = req.status
    if req.start_date is not None:
        campaign.start_date = req.start_date
    if req.end_date is not None:
        campaign.end_date = req.end_date
    if req.is_sourcing_completed is not None:
        campaign.is_sourcing_completed = req.is_sourcing_completed

    db.commit()
    db.refresh(campaign)
    return campaign


@router.delete("/{campaign_id}")
def soft_delete_campaign(
    campaign_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """캠페인을 휴지통으로 이동합니다 (30일간 보관 후 자동 영구 삭제)."""
    campaign = (
        db.query(models.Campaign)
        .filter(models.Campaign.id == campaign_id, models.Campaign.user_id == current_user.id)
        .first()
    )
    if not campaign:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")

    campaign.is_deleted = True
    campaign.deleted_at = datetime.now(timezone.utc)
    db.commit()
    return {"message": "휴지통으로 이동되었습니다. 30일 이내 언제든 복구할 수 있습니다."}


@router.post("/{campaign_id}/restore", response_model=schemas.CampaignResponse)
def restore_campaign(
    campaign_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """휴지통에 있는 캠페인을 복구합니다."""
    campaign = (
        db.query(models.Campaign)
        .filter(models.Campaign.id == campaign_id, models.Campaign.user_id == current_user.id)
        .first()
    )
    if not campaign:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")

    campaign.is_deleted = False
    campaign.deleted_at = None
    db.commit()
    db.refresh(campaign)
    return campaign


@router.delete("/{campaign_id}/permanent")
def permanent_delete_campaign(
    campaign_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """휴지통의 캠페인을 즉시 영구 삭제합니다."""
    campaign = (
        db.query(models.Campaign)
        .filter(models.Campaign.id == campaign_id, models.Campaign.user_id == current_user.id)
        .first()
    )
    if not campaign:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")

    db.delete(campaign)
    db.commit()
    return {"message": "캠페인이 영구 삭제되었습니다."}


@router.post("/{campaign_id}/upload", response_model=schemas.BatchUploadResponse)
@router.post("/{campaign_id}/upload-file", response_model=schemas.BatchUploadResponse)
async def upload_and_analyze_candidates(
    campaign_id: int,
    file: UploadFile = File(..., description="인스타그램 아이디 목록이 담긴 .xlsx, .csv 또는 .txt 파일 (최대 50명)"),
    current_user: models.User = Depends(enforce_ai_rate_limit("heavy")),
    db: Session = Depends(get_db),
):
    """
    [2단계 핵심 엔진 & Phase 1 A안] .xlsx/.csv/.txt 파일(최대 50명)을 업로드받아 투트랙 AI 비동기 병렬 분석을 수행합니다.
    - 1차(Gemini 2.5 Flash): 광고 봇·비공개 계정 즉시 REJECT
    - 2차(GPT-4o): 생존 후보 미디어 3장 규격화, UNKNOWN 환각 방어 정밀 분석 및 원고료 산정
    - token_usages 비용 로깅 후 overall_match_percentage 내림차순 정렬 반환
    """
    campaign = (
        db.query(models.Campaign)
        .filter(models.Campaign.id == campaign_id, models.Campaign.user_id == current_user.id)
        .first()
    )
    if not campaign:
        raise HTTPException(status_code=404, detail="해당 캠페인을 찾을 수 없거나 접근 권한이 없습니다.")

    filename = file.filename or "candidates.txt"
    fname_lower = filename.lower()
    if not (fname_lower.endswith(".txt") or fname_lower.endswith(".csv") or fname_lower.endswith(".xlsx") or fname_lower.endswith(".xlsm")):
        raise HTTPException(status_code=400, detail=".xlsx, .csv 또는 .txt 파일만 업로드 가능합니다.")

    raw_bytes = await file.read()
    instagram_ids = _parse_instagram_ids(raw_bytes, filename)
    if not instagram_ids:
        raise HTTPException(status_code=400, detail="파일에서 유효한 인스타그램 아이디를 찾지 못했습니다.")

    # 동일 캠페인 내 이미 분석·등록된 중복 인플루언서 계정 자동 제외 (API 비용 이중 과금 방지)
    existing_ids = {
        row[0].strip().lstrip("@").lower()
        for row in db.query(models.InfluencerResult.instagram_id)
        .filter(models.InfluencerResult.campaign_id == campaign.id)
        .all()
        if row[0]
    }
    skipped_existing = 0
    unique_new_ids: List[str] = []
    for ig_id in instagram_ids:
        if ig_id.strip().lstrip("@").lower() in existing_ids:
            skipped_existing += 1
        else:
            unique_new_ids.append(ig_id)

    if not unique_new_ids:
        raise HTTPException(
            status_code=400,
            detail=f"업로드하신 {len(instagram_ids)}명의 인플루언서가 이미 이 캠페인에 등록되어 있습니다. 새로운 후보자를 업로드해 주세요.",
        )
    instagram_ids = unique_new_ids

    # 유저의 브랜드 DNA 텍스트 조회
    brand_dna_text = "등록된 브랜드 DNA 없음 (캠페인 5대 가이드라인을 기준으로 평가)"
    if campaign.brand_dna_id:
        dna_row = db.query(models.BrandDNA).filter(models.BrandDNA.id == campaign.brand_dna_id).first()
        if dna_row:
            brand_dna_text = dna_row.full_dna_text
    elif current_user.brand_dnas:
        brand_dna_text = current_user.brand_dnas[-1].full_dna_text

    # 비동기 병렬 투트랙 AI 파이프라인 실행
    analyzed_outputs = await run_batch_analysis(
        instagram_ids=instagram_ids,
        brand_dna=brand_dna_text,
        campaign_appeal=campaign.campaign_appeal,
        preferred_format=getattr(campaign, "preferred_format", None) or "MIXED",
        ai_creator_policy=getattr(campaign, "ai_creator_policy", None) or "EXCLUDE_AI_CREATOR",
    )

    saved_items: List[schemas.InfluencerResultItem] = []
    track1_calls = 0
    track1_rejected = 0
    track2_calls = 0
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost_krw = 0.0

    for out in analyzed_outputs:
        rdata = out["result_data"]
        tlogs = out["token_logs"]

        db_result = models.InfluencerResult(
            campaign_id=campaign.id,
            instagram_id=rdata["instagram_id"],
            full_name=rdata["full_name"],
            followers_count=rdata["followers_count"],
            posts_count=rdata["posts_count"],
            engagement_rate=rdata["engagement_rate"],
            influencer_tier=rdata["influencer_tier"],
            primary_format=rdata.get("primary_format", "FEED"),
            recommended_fee=rdata["recommended_fee"],
            overall_match_percentage=rdata["overall_match_percentage"],
            fit_status=rdata["fit_status"],
            approval_state=rdata["approval_state"],
            skin_type=rdata["skin_type"],
            family_pet_exposure=rdata["family_pet_exposure"],
            communication_authenticity=rdata["communication_authenticity"],
            creator_authenticity=rdata.get("creator_authenticity") or "HUMAN_REAL",
            authenticity_note=rdata.get("authenticity_note"),
            one_line_verdict=rdata["one_line_verdict"],
            rationale_json=json.dumps(rdata["rationale_bullets"], ensure_ascii=False),
            media_analysis_json=rdata["media_analysis_json"],
            thumbnails_json=rdata["thumbnails_json"],
        )
        db.add(db_result)
        db.flush()  # 생성된 db_result.id 확보

        for log in tlogs:
            db_log = models.TokenUsage(
                user_id=current_user.id,
                campaign_id=campaign.id,
                instagram_id=log["instagram_id"],
                track_stage=log["track_stage"],
                model_name=log["model_name"],
                prompt_tokens=log["prompt_tokens"],
                completion_tokens=log["completion_tokens"],
                total_tokens=log["total_tokens"],
                estimated_cost_usd=log["estimated_cost_usd"],
                estimated_cost_krw=log["estimated_cost_krw"],
                latency_sec=log["latency_sec"],
            )
            db.add(db_log)

            total_prompt_tokens += log["prompt_tokens"]
            total_completion_tokens += log["completion_tokens"]
            total_cost_krw += log["estimated_cost_krw"]
            if log["track_stage"] == "TRACK_1_SCREENING":
                track1_calls += 1
            elif log["track_stage"] == "TRACK_2_DEEP_EVAL":
                track2_calls += 1

        if rdata["track_stage_completed"] == "TRACK_1_REJECTED":
            track1_rejected += 1

        saved_items.append(
            schemas.InfluencerResultItem(
                id=db_result.id,
                campaign_id=campaign.id,
                instagram_id=db_result.instagram_id,
                full_name=db_result.full_name,
                followers_count=db_result.followers_count,
                posts_count=db_result.posts_count,
                engagement_rate=db_result.engagement_rate,
                influencer_tier=db_result.influencer_tier,
                primary_format=db_result.primary_format,
                recommended_fee=db_result.recommended_fee,
                overall_match_percentage=db_result.overall_match_percentage,
                fit_status=db_result.fit_status,
                approval_state=db_result.approval_state,
                skin_type=db_result.skin_type,
                family_pet_exposure=db_result.family_pet_exposure,
                communication_authenticity=db_result.communication_authenticity,
                creator_authenticity=getattr(db_result, "creator_authenticity", None) or "HUMAN_REAL",
                authenticity_note=getattr(db_result, "authenticity_note", None),
                one_line_verdict=db_result.one_line_verdict,
                rationale_bullets=rdata["rationale_bullets"],
                thumbnails=json.loads(rdata["thumbnails_json"]) if rdata.get("thumbnails_json") else [],
                track_stage_completed=rdata["track_stage_completed"],
            )
        )

    campaign.total_candidates = (campaign.total_candidates or 0) + len(saved_items)
    db.commit()

    # 매칭률(overall_match_percentage) 내림차순 정렬 (95% -> 80% -> 15%)
    saved_items.sort(key=lambda x: x.overall_match_percentage, reverse=True)

    # 전원 GPT-4o(1건당 약 13.9원 기준) 단독 처리 시 대비 비용 절감률 계산
    est_gpt4o_only = round(len(saved_items) * 13.9, 2)
    rounded_cost = round(total_cost_krw, 2)
    saving_pct = round(max(0.0, (1 - (rounded_cost / est_gpt4o_only)) * 100), 1) if est_gpt4o_only > 0 else 0.0

    requested_cnt = len(unique_new_ids) + skipped_existing
    summary_msg = (
        f"총 {requested_cnt}건 중 중복 {skipped_existing}건 제외 ➔ 신규 {len(saved_items)}건 분석 완료 (캠페인 누적 {campaign.total_candidates}명)"
        if skipped_existing > 0
        else f"총 {len(saved_items)}건 분석 완료 (캠페인 누적 {campaign.total_candidates}명)"
    )
    return schemas.BatchUploadResponse(
        message=summary_msg,
        campaign_id=campaign.id,
        campaign_title=campaign.title,
        total_uploaded=len(saved_items),
        requested_count=requested_cnt,
        duplicate_skipped_count=skipped_existing,
        newly_analyzed_count=len(saved_items),
        cumulative_total_count=campaign.total_candidates or len(saved_items),
        cost_summary=schemas.TokenUsageSummary(
            track1_gemini_calls=track1_calls,
            track1_rejected_count=track1_rejected,
            track2_gpt4o_calls=track2_calls,
            total_prompt_tokens=total_prompt_tokens,
            total_completion_tokens=total_completion_tokens,
            total_cost_krw=rounded_cost,
            estimated_gpt4o_only_cost_krw=est_gpt4o_only,
            cost_saving_percentage=saving_pct,
        ),
        results=saved_items,
    )


@router.post("/shorten-url")
async def shorten_product_url(
    req: schemas.ProductUrlParseRequest,
    current_user: models.User = Depends(get_current_user),
):
    """
    [UX v3 #1] 긴 제품 링크에서 추적 파라미터(utm_, fbclid, NaPm 등)를 1차 제거하고,
    무료 TinyURL API로 짧은 링크를 생성해 반환합니다.
    """
    from urllib.parse import parse_qsl, quote, urlencode, urlparse, urlunparse

    raw_url = (req.url or "").strip()
    if not raw_url:
        raise HTTPException(status_code=400, detail="단축할 URL을 입력해 주세요.")
    if not raw_url.startswith(("http://", "https://")):
        raw_url = "https://" + raw_url

    # 1단계: 추적 파라미터 제거 (클린 브랜드 URL)
    clean_url = raw_url
    try:
        p = urlparse(raw_url)
        if p.query:
            drop_prefixes = ("utm_", "n_", "fbclid", "gclid", "napm", "cafe_mkt", "igshid", "igsh", "ref", "ct")
            kept = [
                (k, v)
                for k, v in parse_qsl(p.query, keep_blank_values=False)
                if not any(k.lower().startswith(dp) for dp in drop_prefixes)
            ]
            clean_url = urlunparse(p._replace(query=urlencode(kept)))
    except Exception:
        clean_url = raw_url

    # 2단계: TinyURL 무료 API로 단축 링크 생성 (실패 시 클린 URL 반환)
    short_url = clean_url
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            r = await client.get(f"https://tinyurl.com/api-create.php?url={quote(clean_url, safe='')}")
            if r.status_code == 200 and r.text.strip().startswith("http"):
                short_url = r.text.strip()
    except Exception:
        short_url = clean_url

    return {
        "original_url": raw_url,
        "clean_url": clean_url,
        "short_url": short_url,
        "shortened": short_url != raw_url,
    }


@router.post("/parse-product-url", response_model=schemas.ProductUrlParseResponse)
async def parse_product_url_metadata(
    req: schemas.ProductUrlParseRequest,
    current_user: models.User = Depends(get_current_user),
):
    """
    [비용 0원 자동 채우기] 제품 판매 페이지 URL에서 OpenGraph 제목(og:title)과 썸네일(og:image)을 추출하여
    제공 제품명과 캠페인명을 LLM 비용 없이 0.5초 만에 자동 제안합니다.
    """
    target = (req.url or "").strip()
    if not target:
        raise HTTPException(status_code=400, detail="제품 링크 URL을 입력해 주세요.")
    if not target.startswith(("http://", "https://")):
        target = "https://" + target
    try:
        target = validate_public_http_url(target)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
    }
    product_name: Optional[str] = None
    product_image_url: Optional[str] = None
    product_description: Optional[str] = None

    # 호스팅 플랫폼 기본 타이틀 / 차단 페이지 노이즈 필터
    _NOISE_TITLES = {
        "카페24", "cafe24", "카페24 쇼핑몰", "네이버", "naver", "스마트스토어",
        "네이버 스마트스토어", "쿠팡", "coupang", "올리브영", "로그인", "login",
        "접근 제한", "access denied", "just a moment...", "403 forbidden", "404 not found",
        "홈", "home", "index", "shopping mall",
    }

    def _clean_product_title(raw: str) -> Optional[str]:
        t = re.sub(r"\s+", " ", (raw or "")).strip()
        if not t:
            return None
        t = re.split(r"\s*[\|\-–—:]\s*(?=[^\|\-–—:]{1,25}$)", t)[0].strip() or t
        t = re.sub(r"^(카페24|cafe24)\s*[-|:]?\s*", "", t, flags=re.I).strip()
        low = t.lower()
        if not t or len(t) < 2 or low in _NOISE_TITLES:
            return None
        return t[:100]

    def _extract_from_url_slug(url_str: str) -> Optional[str]:
        try:
            from urllib.parse import unquote, urlparse

            path_parts = [unquote(p).strip() for p in urlparse(url_str).path.split("/") if p.strip()]
            if "product" in [p.lower() for p in path_parts]:
                idx = [p.lower() for p in path_parts].index("product")
                if idx + 1 < len(path_parts):
                    slug = path_parts[idx + 1]
                    if not slug.isdigit() and slug.lower() not in ("detail.html", "list.html"):
                        cleaned = re.sub(r"[-_]+", " ", slug).strip()
                        return _clean_product_title(cleaned)
        except Exception:
            pass
        return None

    try:
        async with httpx.AsyncClient(timeout=6.0, follow_redirects=True) as client:
            resp = await client.get(target, headers=headers)
            if resp.status_code < 400:
                soup = BeautifulSoup(resp.text, "html.parser")

                # 1순위: JSON-LD (@type: Product -> name / image)
                for ld_script in soup.find_all("script", attrs={"type": "application/ld+json"}):
                    try:
                        ld_data = json.loads(ld_script.string or "")
                        items = ld_data if isinstance(ld_data, list) else [ld_data]
                        for obj in items:
                            if not isinstance(obj, dict):
                                continue
                            obj_type = str(obj.get("@type") or "").lower()
                            if "product" in obj_type and obj.get("name"):
                                cand = _clean_product_title(str(obj.get("name")))
                                if cand:
                                    product_name = cand
                                if not product_image_url and obj.get("image"):
                                    img_v = obj["image"]
                                    img_u = img_v[0] if isinstance(img_v, list) and img_v else (img_v if isinstance(img_v, str) else None)
                                    if img_u:
                                        product_image_url = urljoin(str(resp.url), img_u.strip())
                                if not product_description and obj.get("description"):
                                    product_description = re.sub(r"\s+", " ", str(obj["description"])).strip()[:800]
                                break
                        if product_name:
                            break
                    except Exception:
                        continue

                # 2순위: 국내 주요 쇼핑몰(카페24/아임웹/고도몰/올리브영 등) 상품명 DOM 셀렉터
                if not product_name:
                    for selector in (
                        ".headingArea h2",
                        ".infoArea h2",
                        ".prd_name",
                        ".product_title",
                        ".item_detail_tit h3",
                        "h1",
                    ):
                        el = soup.select_one(selector)
                        if el:
                            cand = _clean_product_title(el.get_text(" ", strip=True))
                            if cand:
                                product_name = cand
                                break

                # 3순위: OpenGraph / Twitter 메타 제목 (호스팅 기본명 제외)
                if not product_name:
                    for attrs in (
                        {"property": "og:title"},
                        {"name": "og:title"},
                        {"name": "twitter:title"},
                    ):
                        t_tag = soup.find("meta", attrs=attrs)
                        if t_tag and t_tag.get("content"):
                            cand = _clean_product_title(t_tag.get("content"))
                            if cand:
                                product_name = cand
                                break

                # 4순위: URL 경로 슬러그 복원 (카페24 /product/제품명/번호/)
                if not product_name:
                    product_name = _extract_from_url_slug(str(resp.url)) or _extract_from_url_slug(target)

                # 5순위: HTML <title> (최후 수단, 노이즈 필터 통과 시)
                if not product_name and soup.title and soup.title.string:
                    product_name = _clean_product_title(soup.title.string)

                # 이미지 추출
                if not product_image_url:
                    for attrs in (
                        {"property": "og:image"},
                        {"name": "og:image"},
                        {"name": "twitter:image"},
                        {"property": "twitter:image"},
                    ):
                        img_tag = soup.find("meta", attrs=attrs)
                        if img_tag and img_tag.get("content"):
                            product_image_url = urljoin(str(resp.url), img_tag["content"].strip())
                            break

                # 제품 설명 텍스트 추출 (가이드라인 자동 초안의 핵심 근거)
                if not product_description:
                    for attrs in (
                        {"property": "og:description"},
                        {"name": "description"},
                        {"name": "twitter:description"},
                    ):
                        d_tag = soup.find("meta", attrs=attrs)
                        if d_tag and d_tag.get("content"):
                            d_txt = re.sub(r"\s+", " ", d_tag["content"]).strip()
                            if len(d_txt) >= 10:
                                product_description = d_txt[:800]
                                break
    except Exception:
        pass

    if not product_name:
        product_name = _extract_from_url_slug(target)

    month_label = f"{datetime.now().month}월"
    suggested_title = f"{month_label} {product_name} 체험단" if product_name else None

    return schemas.ProductUrlParseResponse(
        product_url=target,
        product_name=product_name,
        suggested_title=suggested_title,
        product_image_url=product_image_url,
        product_description=product_description,
        message=(
            "제품 정보를 자동으로 불러왔습니다."
            if product_name
            else "페이지에서 제품명을 자동 추출하지 못했습니다. 제품명을 직접 입력해 주세요."
        ),
    )


@router.post("/generate-guidelines", response_model=schemas.GuidelineDraftResponse)
async def generate_campaign_guidelines_draft(
    req: schemas.GuidelineDraftRequest,
    current_user: models.User = Depends(enforce_ai_rate_limit("light")),
):
    """
    [UX v3 #2] 브랜드 DNA가 아닌 '이 제품 자체(제품명 + 제품 페이지 설명 + 마케터 1줄 의도)'를
    1순위 근거로 5대 캠페인 가이드라인 초안을 1초 내(~0.3원)로 자동 생성합니다.
    """
    import asyncio
    import os
    from openai import AsyncOpenAI

    prod_name = req.product_name.strip()
    prod_desc = (req.product_description or "").strip()
    brief = (req.campaign_brief or "").strip()
    fmt = (req.preferred_format or "MIXED").upper()
    fmt_kr = "릴스 숏폼" if fmt == "REELS" else ("피드 이미지" if fmt == "FEED" else "릴스·피드 혼합")

    latest_dna = current_user.brand_dnas[-1] if current_user.brand_dnas else None
    brand_dna_ref = (latest_dna.full_dna_text or "")[:300] if latest_dna else ""

    prompt = (
        "당신은 한국 B2B 인플루언서 마케팅 실무 전략가입니다.\n"
        "아래 [홍보 제품 정보]와 [마케터 핵심 의도]를 최우선으로 반영하여, "
        "이 제품만을 위한 인스타그램 협찬 캠페인 5대 가이드라인 초안을 한국어로 작성하세요.\n"
        "주의: 브랜드 DNA는 참고용 보조 톤일 뿐이며, 반드시 '이번 제품'의 특성과 타깃에 맞게 구체적으로 작성하세요.\n\n"
        f"[홍보 제품명]: {prod_name}\n"
        f"[제품 페이지 설명]: {prod_desc or '(미제공 - 제품명 기반으로 추론)'}\n"
        f"[마케터 1줄 핵심 의도]: {brief or '(미입력)'}\n"
        f"[희망 콘텐츠 포맷]: {fmt_kr}\n"
        f"[참고 브랜드 DNA (보조)]: {brand_dna_ref or '(없음)'}\n\n"
        "반드시 아래 5개 키를 가진 순수 JSON 객체로만 응답하세요 (각 항목은 실무 마케터가 바로 쓸 수 있게 1줄, 20~55자):\n"
        '{"g1": "타깃 고객", "g2": "콘텐츠 무드", "g3": "핵심 메시지", "g4": "필수 조건", "g5": "제외 조건"}'
    )

    parsed = None
    gemini_key = (os.getenv("GEMINI_API_Key") or os.getenv("GEMINI_API_KEY") or "").strip()
    if gemini_key:
        try:
            from google import genai

            def _call_gem():
                client = genai.Client(api_key=gemini_key)
                return client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=prompt,
                    config={"response_mime_type": "application/json"},
                )

            resp = await asyncio.to_thread(_call_gem)
            parsed = json.loads((resp.text or "").strip())
        except Exception:
            parsed = None

    if not parsed:
        openai_key = (os.getenv("OPENAI_API_KEY") or "").strip()
        if openai_key:
            try:
                client = AsyncOpenAI(api_key=openai_key)
                o_resp = await client.chat.completions.create(
                    model="gpt-4o-mini",
                    messages=[{"role": "user", "content": prompt}],
                    response_format={"type": "json_object"},
                    temperature=0.4,
                )
                parsed = json.loads(o_resp.choices[0].message.content)
            except Exception:
                parsed = None

    if isinstance(parsed, dict) and all(str(parsed.get(k) or "").strip() for k in ("g1", "g2", "g3", "g4", "g5")):
        return schemas.GuidelineDraftResponse(
            g1=str(parsed["g1"]).strip(),
            g2=str(parsed["g2"]).strip(),
            g3=str(parsed["g3"]).strip(),
            g4=str(parsed["g4"]).strip(),
            g5=str(parsed["g5"]).strip(),
            message=f"'{prod_name}' 맞춤 5대 가이드라인 초안을 생성했습니다. 필요한 항목만 수정해 주세요.",
        )

    return schemas.GuidelineDraftResponse(
        g1=f"{prod_name} 실사용 관심도가 높은 20~30대 핵심 타깃층",
        g2="제품의 실제 사용 장면이 돋보이는 깔끔하고 진정성 있는 데일리 톤",
        g3=brief or f"{prod_name}의 핵심 강점과 실사용 만족감을 솔직한 후기로 전달",
        g4=f"제품 정면 노출 및 실사용 컷 포함 · {fmt_kr} · 공개 계정 필수",
        g5="전단지형 저품질 광고 계정, 과도한 보정, 동종 경쟁 제품 동시 노출 제외",
        message="기본 제품 맞춤 초안을 채워드렸습니다. 캠페인 의도에 맞게 다듬어 주세요.",
    )


@router.post("/{campaign_id}/refresh-status", response_model=schemas.RefreshStatusResponse)
async def refresh_campaign_account_status(
    campaign_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    [비용 0원 비공개·피드 상태 일괄 점검]
    LLM을 전혀 호출하지 않고, 캠페인 내 기존 인플루언서들의 현재 공개/비공개 여부와 게시물 수만 실시간 재확인합니다.
    - 비공개 전환 또는 열람 가능한 피드 0건으로 확인된 기존 기록은 즉시 DATA_INSUFFICIENT(판독 불가)로 정리합니다.
    """
    campaign = (
        db.query(models.Campaign)
        .filter(models.Campaign.id == campaign_id, models.Campaign.user_id == current_user.id)
        .first()
    )
    if not campaign:
        raise HTTPException(status_code=404, detail="해당 캠페인을 찾을 수 없거나 접근 권한이 없습니다.")

    rows = (
        db.query(models.InfluencerResult)
        .filter(models.InfluencerResult.campaign_id == campaign.id)
        .all()
    )
    if not rows:
        return schemas.RefreshStatusResponse(
            message="점검할 후보가 없습니다.",
            campaign_id=campaign.id,
            checked_count=0,
            updated_to_unavailable_count=0,
            results=[],
        )

    ig_ids = [r.instagram_id for r in rows]
    live_map = await check_live_account_status_batch(ig_ids)

    updated_unavail = 0
    for r in rows:
        key = r.instagram_id.strip().lstrip("@").lower()
        prof = live_map.get(key)
        if not prof:
            continue

        is_priv = bool(prof.get("is_private"))
        posts_cnt = int(prof.get("posts_count") or 0)
        has_no_media = len(prof.get("image_urls") or []) == 0 and len(prof.get("captions") or []) == 0
        is_ad_bot_src = prof.get("source") == "detected_ad_bot"

        if is_priv or (not is_ad_bot_src and (posts_cnt <= 0 or has_no_media)):
            if r.fit_status != "DATA_INSUFFICIENT":
                updated_unavail += 1
            r.fit_status = "DATA_INSUFFICIENT"
            r.overall_match_percentage = 0
            r.primary_format = "UNKNOWN"
            r.engagement_rate = 0.0
            r.recommended_fee = "협찬 불가 (비공개)" if is_priv else "산정 불가"
            r.one_line_verdict = (
                "비공개 계정으로 확인되어 콘텐츠 판독 불가 처리됨."
                if is_priv
                else "게시물이 없거나 열람 가능한 공개 피드가 없어 판독 불가 처리됨."
            )
            r.rationale_json = json.dumps([r.one_line_verdict], ensure_ascii=False)
        else:
            if prof.get("followers_count", 0) > 0:
                r.followers_count = int(prof["followers_count"])
            if posts_cnt > 0:
                r.posts_count = posts_cnt

    db.commit()

    # 최신 결과 재정렬 반환
    refreshed_rows = (
        db.query(models.InfluencerResult)
        .filter(models.InfluencerResult.campaign_id == campaign.id)
        .order_by(models.InfluencerResult.overall_match_percentage.desc())
        .all()
    )
    items: List[schemas.InfluencerResultItem] = []
    for r in refreshed_rows:
        try:
            bullets = json.loads(r.rationale_json) if r.rationale_json else []
        except Exception:
            bullets = []
        try:
            thumbs = json.loads(r.thumbnails_json) if r.thumbnails_json else []
        except Exception:
            thumbs = []
        try:
            f_report = json.loads(r.fulfillment_report) if getattr(r, "fulfillment_report", None) else None
        except Exception:
            f_report = None
        items.append(
            schemas.InfluencerResultItem(
                id=r.id,
                campaign_id=r.campaign_id,
                instagram_id=r.instagram_id,
                full_name=r.full_name,
                followers_count=r.followers_count,
                posts_count=r.posts_count,
                engagement_rate=r.engagement_rate,
                influencer_tier=r.influencer_tier,
                primary_format=r.primary_format,
                recommended_fee=r.recommended_fee,
                overall_match_percentage=r.overall_match_percentage,
                fit_status=r.fit_status,
                approval_state=r.approval_state,
                skin_type=r.skin_type,
                family_pet_exposure=r.family_pet_exposure,
                communication_authenticity=r.communication_authenticity,
                creator_authenticity=getattr(r, "creator_authenticity", None) or "HUMAN_REAL",
                authenticity_note=getattr(r, "authenticity_note", None),
                one_line_verdict=r.one_line_verdict,
                rationale_bullets=bullets,
                thumbnails=thumbs,
                negotiation_status=getattr(r, "negotiation_status", None) or "PENDING",
                negotiation_memo=getattr(r, "negotiation_memo", None),
                tracking_carrier=getattr(r, "tracking_carrier", None),
                tracking_number=getattr(r, "tracking_number", None),
                shipping_status=getattr(r, "shipping_status", None) or "NOT_SHIPPED",
                shipped_at=getattr(r, "shipped_at", None),
                delivered_at=getattr(r, "delivered_at", None),
                due_date=getattr(r, "due_date", None),
                submitted_post_url=getattr(r, "submitted_post_url", None),
                fulfillment_report=f_report,
                is_human_confirmed=bool(getattr(r, "is_human_confirmed", False)),
            )
        )

    msg = (
        f"상태 점검 완료 (총 {len(rows)}명 확인 · 비공개/피드없음 {updated_unavail}건 판독 불가로 정리됨)"
        if updated_unavail > 0
        else f"상태 점검 완료 (총 {len(rows)}명 확인 · 새로 비공개 전환된 계정 없음)"
    )
    return schemas.RefreshStatusResponse(
        message=msg,
        campaign_id=campaign.id,
        checked_count=len(rows),
        updated_to_unavailable_count=updated_unavail,
        results=items,
    )


@router.post("/{campaign_id}/check-uploads", response_model=schemas.CampaignUploadCheckResponse)
async def check_campaign_uploads(
    campaign_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    [비용 0원 업로드 시그널 일괄 확인]
    진행/선정 후보들의 최근 공개 피드 캡션을 LLM 호출 없이 가볍게 스캔하여
    브랜드명·제품명 키워드 또는 협찬 태그가 감지되면 업로드 시그널을 반환합니다.
    """
    campaign = (
        db.query(models.Campaign)
        .filter(models.Campaign.id == campaign_id, models.Campaign.user_id == current_user.id)
        .first()
    )
    if not campaign:
        raise HTTPException(status_code=404, detail="캠페인을 찾을 수 없습니다.")

    targets = (
        db.query(models.InfluencerResult)
        .filter(models.InfluencerResult.campaign_id == campaign.id)
        .all()
    )
    active_targets = [
        r
        for r in targets
        if r.approval_state == "APPROVED" or (r.negotiation_status in ("NEGOTIATING", "ACCEPTED"))
    ]
    if not active_targets:
        return schemas.CampaignUploadCheckResponse(
            message="확인할 진행 후보가 없습니다.",
            campaign_id=campaign.id,
            checked_count=0,
            detected_count=0,
            signals=[],
        )

    # 매칭 키워드 풀 구성 (브랜드명 + 제품명 핵심 단어 2자 이상)
    keywords: List[str] = []
    if current_user.company_name:
        keywords.append(current_user.company_name.strip().lower())
    if campaign.product_name:
        for tok in re.split(r"[\s/\-_()\[\],]+", campaign.product_name):
            t = tok.strip().lower()
            if len(t) >= 2 and not t.isdigit():
                keywords.append(t)
    keywords = list(dict.fromkeys(keywords))

    live_map = await check_live_account_statuses([r.instagram_id for r in active_targets])
    signals: List[schemas.UploadSignalItem] = []
    detected_count = 0

    for r in active_targets:
        if r.submitted_post_url or r.is_human_confirmed:
            detected_count += 1
            signals.append(
                schemas.UploadSignalItem(
                    result_id=r.id,
                    instagram_id=r.instagram_id,
                    detected=True,
                    matched_keyword="제출 완료",
                    evidence="업로드 게시물 URL 또는 검수 완료 기록이 이미 등록되어 있습니다.",
                )
            )
            continue

        prof = live_map.get(r.instagram_id.strip().lstrip("@").lower()) or {}
        captions = prof.get("captions") or []
        matched_kw = None
        matched_cap = None
        for cap in captions:
            low_cap = (cap or "").lower()
            for kw in keywords:
                if kw in low_cap:
                    matched_kw = kw
                    matched_cap = (cap or "").strip()[:120]
                    break
            if matched_kw:
                break

        if matched_kw:
            detected_count += 1
            signals.append(
                schemas.UploadSignalItem(
                    result_id=r.id,
                    instagram_id=r.instagram_id,
                    detected=True,
                    matched_keyword=matched_kw,
                    evidence=f"최근 피드에서 '{matched_kw}' 언급 감지: {matched_cap}",
                )
            )
        else:
            signals.append(
                schemas.UploadSignalItem(
                    result_id=r.id,
                    instagram_id=r.instagram_id,
                    detected=False,
                    matched_keyword=None,
                    evidence=None,
                )
            )

    return schemas.CampaignUploadCheckResponse(
        message=f"총 {len(active_targets)}명 확인 완료 · {detected_count}건의 업로드 시그널을 감지했습니다.",
        campaign_id=campaign.id,
        checked_count=len(active_targets),
        detected_count=detected_count,
        signals=signals,
    )


@router.post("/{campaign_id}/discover", response_model=schemas.DiscoveryResponse)
async def discover_campaign_influencers(
    campaign_id: int,
    req: schemas.DiscoveryRequest,
    current_user: models.User = Depends(enforce_ai_rate_limit("heavy")),
    db: Session = Depends(get_db),
):
    """
    [Phase 2 Step 2] LangGraph 조건부 루프 + Tavily Search API 기반 인플루언서 자동 발굴
    - 목표 인원 미달 시 LLM이 연관 키워드·해시태그를 스스로 확장하며 최대 max_iterations회 재탐색
    - 비용 0원 실시간 공개·활성 계정 검증을 통과한 계정만 반환 (기존 캠페인 등록 계정 자동 제외)
    """
    campaign = (
        db.query(models.Campaign)
        .filter(models.Campaign.id == campaign_id, models.Campaign.user_id == current_user.id)
        .first()
    )
    if not campaign:
        raise HTTPException(status_code=404, detail="해당 캠페인을 찾을 수 없거나 접근 권한이 없습니다.")

    existing_ids = [
        row[0].strip().lstrip("@").lower()
        for row in db.query(models.InfluencerResult.instagram_id)
        .filter(models.InfluencerResult.campaign_id == campaign.id)
        .all()
        if row[0]
    ]

    brand_dna_text = ""
    if campaign.brand_dna_id:
        dna_row = db.query(models.BrandDNA).filter(models.BrandDNA.id == campaign.brand_dna_id).first()
        if dna_row:
            brand_dna_text = dna_row.full_dna_text or ""
    elif current_user.brand_dnas:
        brand_dna_text = current_user.brand_dnas[-1].full_dna_text or ""

    disc = await run_influencer_discovery(
        seed_keyword=req.seed_keyword,
        brand_dna=brand_dna_text,
        campaign_appeal=campaign.campaign_appeal or "",
        target_count=req.target_count,
        follower_tier=req.follower_tier,
        exclude_ids=existing_ids,
        max_iterations=req.max_iterations,
    )

    msg = (
        f"총 {disc['rounds_executed']}라운드 탐색 완료 · 공개 활성 후보 {disc['discovered_count']}명을 발굴했습니다."
        if disc["discovered_count"] > 0
        else "조건에 맞는 공개 계정을 찾지 못했습니다. 키워드를 조금 더 넓게 입력하거나 팔로워 구간을 '전체'로 변경해 보세요."
    )
    return schemas.DiscoveryResponse(
        message=msg,
        campaign_id=campaign.id,
        seed_keyword=disc["seed_keyword"],
        target_count=disc["target_count"],
        follower_tier=disc["follower_tier"],
        rounds_executed=disc["rounds_executed"],
        discovered_count=disc["discovered_count"],
        candidates=[schemas.DiscoveredCandidateItem(**c) for c in disc["candidates"]],
        step_logs=[schemas.DiscoveryStepLog(**s) for s in disc["step_logs"]],
    )


@router.post("/{campaign_id}/discover/analyze", response_model=schemas.BatchUploadResponse)
async def analyze_discovered_influencers(
    campaign_id: int,
    req: schemas.DiscoveryAnalyzeRequest,
    current_user: models.User = Depends(enforce_ai_rate_limit("heavy")),
    db: Session = Depends(get_db),
):
    """
    [Phase 2 Step 2] 자동 발굴된 후보 중 마케터가 선택한 인스타 ID 목록을
    기존 투트랙 AI 정밀 분석 파이프라인(run_batch_analysis)으로 즉시 실행·적재합니다.
    """
    campaign = (
        db.query(models.Campaign)
        .filter(models.Campaign.id == campaign_id, models.Campaign.user_id == current_user.id)
        .first()
    )
    if not campaign:
        raise HTTPException(status_code=404, detail="해당 캠페인을 찾을 수 없거나 접근 권한이 없습니다.")

    cleaned_ids: List[str] = []
    seen = set()
    for raw in req.instagram_ids:
        cand = raw.strip().lstrip("@").strip()
        if cand and cand.lower() not in seen:
            seen.add(cand.lower())
            cleaned_ids.append(cand)
        if len(cleaned_ids) >= MAX_CANDIDATES_PER_UPLOAD:
            break

    if not cleaned_ids:
        raise HTTPException(status_code=400, detail="분석할 유효한 인스타그램 아이디가 없습니다.")

    existing_ids = {
        row[0].strip().lstrip("@").lower()
        for row in db.query(models.InfluencerResult.instagram_id)
        .filter(models.InfluencerResult.campaign_id == campaign.id)
        .all()
        if row[0]
    }
    skipped_existing = 0
    unique_new_ids: List[str] = []
    for ig_id in cleaned_ids:
        if ig_id.lower() in existing_ids:
            skipped_existing += 1
        else:
            unique_new_ids.append(ig_id)

    if not unique_new_ids:
        raise HTTPException(
            status_code=400,
            detail=f"선택하신 {len(cleaned_ids)}명이 이미 이 캠페인에 등록되어 있습니다.",
        )

    brand_dna_text = "등록된 브랜드 DNA 없음 (캠페인 5대 가이드라인을 기준으로 평가)"
    if campaign.brand_dna_id:
        dna_row = db.query(models.BrandDNA).filter(models.BrandDNA.id == campaign.brand_dna_id).first()
        if dna_row:
            brand_dna_text = dna_row.full_dna_text
    elif current_user.brand_dnas:
        brand_dna_text = current_user.brand_dnas[-1].full_dna_text

    analyzed_outputs = await run_batch_analysis(
        instagram_ids=unique_new_ids,
        brand_dna=brand_dna_text,
        campaign_appeal=campaign.campaign_appeal,
        preferred_format=getattr(campaign, "preferred_format", None) or "MIXED",
        ai_creator_policy=getattr(campaign, "ai_creator_policy", None) or "EXCLUDE_AI_CREATOR",
    )

    saved_items: List[schemas.InfluencerResultItem] = []
    track1_calls = 0
    track1_rejected = 0
    track2_calls = 0
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost_krw = 0.0

    for out in analyzed_outputs:
        rdata = out["result_data"]
        tlogs = out["token_logs"]

        db_result = models.InfluencerResult(
            campaign_id=campaign.id,
            instagram_id=rdata["instagram_id"],
            full_name=rdata["full_name"],
            followers_count=rdata["followers_count"],
            posts_count=rdata["posts_count"],
            engagement_rate=rdata["engagement_rate"],
            influencer_tier=rdata["influencer_tier"],
            primary_format=rdata.get("primary_format", "FEED"),
            recommended_fee=rdata["recommended_fee"],
            overall_match_percentage=rdata["overall_match_percentage"],
            fit_status=rdata["fit_status"],
            approval_state=rdata["approval_state"],
            skin_type=rdata["skin_type"],
            family_pet_exposure=rdata["family_pet_exposure"],
            communication_authenticity=rdata["communication_authenticity"],
            creator_authenticity=rdata.get("creator_authenticity") or "HUMAN_REAL",
            authenticity_note=rdata.get("authenticity_note"),
            one_line_verdict=rdata["one_line_verdict"],
            rationale_json=json.dumps(rdata["rationale_bullets"], ensure_ascii=False),
            media_analysis_json=rdata["media_analysis_json"],
            thumbnails_json=rdata["thumbnails_json"],
        )
        db.add(db_result)
        db.flush()

        for log in tlogs:
            db.add(
                models.TokenUsage(
                    user_id=current_user.id,
                    campaign_id=campaign.id,
                    instagram_id=log["instagram_id"],
                    track_stage=log["track_stage"],
                    model_name=log["model_name"],
                    prompt_tokens=log["prompt_tokens"],
                    completion_tokens=log["completion_tokens"],
                    total_tokens=log["total_tokens"],
                    estimated_cost_usd=log["estimated_cost_usd"],
                    estimated_cost_krw=log["estimated_cost_krw"],
                    latency_sec=log["latency_sec"],
                )
            )
            total_prompt_tokens += log["prompt_tokens"]
            total_completion_tokens += log["completion_tokens"]
            total_cost_krw += log["estimated_cost_krw"]
            if log["track_stage"] == "TRACK_1_SCREENING":
                track1_calls += 1
            elif log["track_stage"] == "TRACK_2_DEEP_EVAL":
                track2_calls += 1

        if rdata["track_stage_completed"] == "TRACK_1_REJECTED":
            track1_rejected += 1

        saved_items.append(
            schemas.InfluencerResultItem(
                id=db_result.id,
                campaign_id=campaign.id,
                instagram_id=db_result.instagram_id,
                full_name=db_result.full_name,
                followers_count=db_result.followers_count,
                posts_count=db_result.posts_count,
                engagement_rate=db_result.engagement_rate,
                influencer_tier=db_result.influencer_tier,
                primary_format=db_result.primary_format,
                recommended_fee=db_result.recommended_fee,
                overall_match_percentage=db_result.overall_match_percentage,
                fit_status=db_result.fit_status,
                approval_state=db_result.approval_state,
                skin_type=db_result.skin_type,
                family_pet_exposure=db_result.family_pet_exposure,
                communication_authenticity=db_result.communication_authenticity,
                creator_authenticity=getattr(db_result, "creator_authenticity", None) or "HUMAN_REAL",
                authenticity_note=getattr(db_result, "authenticity_note", None),
                one_line_verdict=db_result.one_line_verdict,
                rationale_bullets=rdata["rationale_bullets"],
                thumbnails=json.loads(rdata["thumbnails_json"]) if rdata.get("thumbnails_json") else [],
                track_stage_completed=rdata["track_stage_completed"],
            )
        )

    campaign.total_candidates = (campaign.total_candidates or 0) + len(saved_items)
    db.commit()

    saved_items.sort(key=lambda x: x.overall_match_percentage, reverse=True)
    est_gpt4o_only = round(len(saved_items) * 13.9, 2)
    rounded_cost = round(total_cost_krw, 2)
    saving_pct = round(max(0.0, (1 - (rounded_cost / est_gpt4o_only)) * 100), 1) if est_gpt4o_only > 0 else 0.0

    requested_cnt = len(unique_new_ids) + skipped_existing
    summary_msg = (
        f"AI 자동 발굴 후보 총 {requested_cnt}건 중 중복 {skipped_existing}건 제외 ➔ 신규 {len(saved_items)}건 분석 완료 (캠페인 누적 {campaign.total_candidates}명)"
        if skipped_existing > 0
        else f"AI 자동 발굴 후보 총 {len(saved_items)}건 정밀 분석 완료 (캠페인 누적 {campaign.total_candidates}명)"
    )
    return schemas.BatchUploadResponse(
        message=summary_msg,
        campaign_id=campaign.id,
        campaign_title=campaign.title,
        total_uploaded=len(saved_items),
        requested_count=requested_cnt,
        duplicate_skipped_count=skipped_existing,
        newly_analyzed_count=len(saved_items),
        cumulative_total_count=campaign.total_candidates or len(saved_items),
        cost_summary=schemas.TokenUsageSummary(
            track1_gemini_calls=track1_calls,
            track1_rejected_count=track1_rejected,
            track2_gpt4o_calls=track2_calls,
            total_prompt_tokens=total_prompt_tokens,
            total_completion_tokens=total_completion_tokens,
            total_cost_krw=rounded_cost,
            estimated_gpt4o_only_cost_krw=est_gpt4o_only,
            cost_saving_percentage=saving_pct,
        ),
        results=saved_items,
    )


@router.get("/{campaign_id}/results", response_model=List[schemas.InfluencerResultItem])
def get_campaign_results(
    campaign_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """캠페인에 저장된 후보자 분석 리스트를 overall_match_percentage 내림차순으로 반환합니다."""
    campaign = (
        db.query(models.Campaign)
        .filter(models.Campaign.id == campaign_id, models.Campaign.user_id == current_user.id)
        .first()
    )
    if not campaign:
        raise HTTPException(status_code=404, detail="해당 캠페인을 찾을 수 없거나 접근 권한이 없습니다.")

    rows = (
        db.query(models.InfluencerResult)
        .filter(models.InfluencerResult.campaign_id == campaign_id)
        .order_by(models.InfluencerResult.overall_match_percentage.desc())
        .all()
    )

    items: List[schemas.InfluencerResultItem] = []
    seen_ig = set()
    for r in rows:
        norm_ig = (r.instagram_id or "").strip().lstrip("@").lower()
        if norm_ig in seen_ig:
            continue
        seen_ig.add(norm_ig)
        try:
            bullets = json.loads(r.rationale_json) if r.rationale_json else []
        except Exception:
            bullets = []
        try:
            thumbs = json.loads(r.thumbnails_json) if r.thumbnails_json else []
        except Exception:
            thumbs = []
        try:
            f_report = json.loads(r.fulfillment_report) if getattr(r, "fulfillment_report", None) else None
        except Exception:
            f_report = None
        items.append(
            schemas.InfluencerResultItem(
                id=r.id,
                campaign_id=r.campaign_id,
                instagram_id=r.instagram_id,
                full_name=r.full_name,
                followers_count=r.followers_count,
                posts_count=r.posts_count,
                engagement_rate=r.engagement_rate,
                influencer_tier=r.influencer_tier,
                primary_format=getattr(r, "primary_format", None) or "FEED",
                recommended_fee=r.recommended_fee,
                overall_match_percentage=r.overall_match_percentage,
                fit_status=r.fit_status,
                approval_state=r.approval_state,
                skin_type=r.skin_type,
                family_pet_exposure=r.family_pet_exposure,
                communication_authenticity=r.communication_authenticity,
                creator_authenticity=getattr(r, "creator_authenticity", None) or "HUMAN_REAL",
                authenticity_note=getattr(r, "authenticity_note", None),
                one_line_verdict=r.one_line_verdict,
                rationale_bullets=bullets,
                thumbnails=thumbs,
                negotiation_status=getattr(r, "negotiation_status", None) or "PENDING",
                negotiation_memo=getattr(r, "negotiation_memo", None),
                tracking_carrier=getattr(r, "tracking_carrier", None),
                tracking_number=getattr(r, "tracking_number", None),
                shipping_status=getattr(r, "shipping_status", None) or "NOT_SHIPPED",
                shipped_at=getattr(r, "shipped_at", None),
                delivered_at=getattr(r, "delivered_at", None),
                due_date=getattr(r, "due_date", None),
                submitted_post_url=getattr(r, "submitted_post_url", None),
                fulfillment_report=f_report,
                is_human_confirmed=bool(getattr(r, "is_human_confirmed", False)),
            )
        )
    return items


@router.get("/{campaign_id}/compare", response_model=schemas.CompareResponse)
def compare_candidates(
    campaign_id: int,
    ids: str = Query(..., description="비교할 후보자 result_id를 쉼표로 구분해 입력 (예: 16,17)"),
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    [3단계 ①] 대시보드에서 체크박스로 선택한 2~3명의 후보자 상세 데이터를 좌우 비교용으로 반환합니다.
    """
    campaign = (
        db.query(models.Campaign)
        .filter(models.Campaign.id == campaign_id, models.Campaign.user_id == current_user.id)
        .first()
    )
    if not campaign:
        raise HTTPException(status_code=404, detail="해당 캠페인을 찾을 수 없거나 접근 권한이 없습니다.")

    try:
        id_list = [int(x.strip()) for x in ids.split(",") if x.strip()]
    except ValueError:
        raise HTTPException(status_code=400, detail="ids 파라미터는 쉼표로 구분된 정수여야 합니다 (예: 16,17).")

    if not id_list or len(id_list) > 5:
        raise HTTPException(status_code=400, detail="비교할 인플루언서 ID는 1개 이상 5개 이하로 지정해 주세요.")

    rows = (
        db.query(models.InfluencerResult)
        .filter(models.InfluencerResult.campaign_id == campaign_id, models.InfluencerResult.id.in_(id_list))
        .all()
    )
    if not rows:
        raise HTTPException(status_code=404, detail="요청하신 ID에 해당하는 후보자 데이터를 찾지 못했습니다.")

    row_map = {r.id: r for r in rows}
    ordered_rows = [row_map[i] for i in id_list if i in row_map]

    candidates: List[schemas.CompareCandidateItem] = []
    for r in ordered_rows:
        try:
            bullets = json.loads(r.rationale_json) if r.rationale_json else []
        except Exception:
            bullets = []
        try:
            media_list = json.loads(r.media_analysis_json) if r.media_analysis_json else []
        except Exception:
            media_list = []
        try:
            thumbs = json.loads(r.thumbnails_json) if r.thumbnails_json else []
        except Exception:
            thumbs = []
        try:
            f_report = json.loads(r.fulfillment_report) if getattr(r, "fulfillment_report", None) else None
        except Exception:
            f_report = None

        candidates.append(
            schemas.CompareCandidateItem(
                id=r.id,
                campaign_id=r.campaign_id,
                instagram_id=r.instagram_id,
                full_name=r.full_name,
                followers_count=r.followers_count,
                posts_count=r.posts_count,
                engagement_rate=r.engagement_rate,
                influencer_tier=r.influencer_tier,
                primary_format=getattr(r, "primary_format", None) or "FEED",
                recommended_fee=r.recommended_fee,
                overall_match_percentage=r.overall_match_percentage,
                fit_status=r.fit_status,
                approval_state=r.approval_state,
                skin_type=r.skin_type,
                family_pet_exposure=r.family_pet_exposure,
                communication_authenticity=r.communication_authenticity,
                creator_authenticity=getattr(r, "creator_authenticity", None) or "HUMAN_REAL",
                authenticity_note=getattr(r, "authenticity_note", None),
                one_line_verdict=r.one_line_verdict,
                rationale_bullets=bullets,
                media_analysis=media_list,
                thumbnails=thumbs,
                negotiation_status=getattr(r, "negotiation_status", None) or "PENDING",
                negotiation_memo=getattr(r, "negotiation_memo", None),
                tracking_carrier=getattr(r, "tracking_carrier", None),
                tracking_number=getattr(r, "tracking_number", None),
                shipping_status=getattr(r, "shipping_status", None) or "NOT_SHIPPED",
                shipped_at=getattr(r, "shipped_at", None),
                delivered_at=getattr(r, "delivered_at", None),
                due_date=getattr(r, "due_date", None),
                submitted_post_url=getattr(r, "submitted_post_url", None),
                fulfillment_report=f_report,
                is_human_confirmed=bool(getattr(r, "is_human_confirmed", False)),
            )
        )

    return schemas.CompareResponse(
        campaign_id=campaign.id,
        campaign_title=campaign.title,
        compared_count=len(candidates),
        candidates=candidates,
    )


@results_router.patch("/{result_id}/decision", response_model=schemas.DecisionResponse)
def update_candidate_decision(
    result_id: int,
    req: schemas.DecisionRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    [3단계 ②] 마케터의 Human-in-the-Loop 최종 승인/반려 상태 전이(PENDING ➔ APPROVED / REJECTED)
    및 해당 캠페인의 누적 토큰 과금 요약을 함께 반환합니다.
    """
    row = (
        db.query(models.InfluencerResult)
        .join(models.Campaign, models.InfluencerResult.campaign_id == models.Campaign.id)
        .filter(models.InfluencerResult.id == result_id, models.Campaign.user_id == current_user.id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="해당 후보자 결과를 찾을 수 없거나 수정 권한이 없습니다.")

    row.approval_state = req.decision
    db.commit()
    db.refresh(row)

    usage_agg = (
        db.query(
            func.coalesce(func.sum(models.TokenUsage.estimated_cost_krw), 0.0),
            func.coalesce(func.sum(models.TokenUsage.total_tokens), 0),
        )
        .filter(models.TokenUsage.campaign_id == row.campaign_id)
        .first()
    )
    cum_cost_krw = round(float(usage_agg[0] if usage_agg else 0.0), 2)
    cum_tokens = int(usage_agg[1] if usage_agg else 0)

    return schemas.DecisionResponse(
        message=f"@{row.instagram_id} 후보자의 최종 상태가 '{row.approval_state}'(으)로 변경되었습니다.",
        result_id=row.id,
        instagram_id=row.instagram_id,
        approval_state=row.approval_state,
        campaign_id=row.campaign_id,
        campaign_cumulative_cost_krw=cum_cost_krw,
        campaign_total_tokens=cum_tokens,
    )


@results_router.delete("/{result_id}")
def delete_candidate_result(
    result_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """분석 결과 목록에서 특정 인플루언서 후보 1명을 삭제합니다."""
    row = (
        db.query(models.InfluencerResult)
        .join(models.Campaign, models.InfluencerResult.campaign_id == models.Campaign.id)
        .filter(
            models.InfluencerResult.id == result_id,
            models.Campaign.user_id == current_user.id,
        )
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="해당 후보자 결과를 찾을 수 없거나 삭제 권한이 없습니다.")

    camp = db.query(models.Campaign).filter(models.Campaign.id == row.campaign_id).first()
    ig_id = row.instagram_id
    camp_id = row.campaign_id
    db.delete(row)
    if camp and camp.total_candidates and camp.total_candidates > 0:
        camp.total_candidates -= 1
    db.commit()
    return {
        "message": f"@{ig_id} 후보자가 목록에서 삭제되었습니다.",
        "deleted_id": result_id,
        "campaign_id": camp_id,
    }


@results_router.post("/{result_id}/re-analyze", response_model=schemas.ReAnalyzeResponse)
async def reanalyze_result_in_campaign(
    result_id: int,
    req: schemas.ReAnalyzeRequest,
    current_user: models.User = Depends(enforce_ai_rate_limit("heavy")),
    db: Session = Depends(get_db),
):
    """
    [Phase 1 A안] 기존 분석 결과를 활용하여 다른 캠페인 기준에 맞춰 인스타그램 재크롤링 없이 3초 만에 재분석합니다.
    - 기존 프로필, 썸네일 3장, 활동 지표를 100% 재활용하여 API 비용과 시간을 절감합니다.
    - 대상 신규 캠페인(target_campaign_id)의 5대 가이드라인으로 새롭게 평가한 결과를 해당 캠페인에 등록합니다.
    """
    orig_result = (
        db.query(models.InfluencerResult)
        .join(models.Campaign, models.InfluencerResult.campaign_id == models.Campaign.id)
        .filter(models.InfluencerResult.id == result_id, models.Campaign.user_id == current_user.id)
        .first()
    )
    if not orig_result:
        raise HTTPException(status_code=404, detail="분석 결과 후보를 찾을 수 없거나 접근 권한이 없습니다.")

    target_campaign = (
        db.query(models.Campaign)
        .filter(models.Campaign.id == req.target_campaign_id, models.Campaign.user_id == current_user.id)
        .first()
    )
    if not target_campaign:
        raise HTTPException(status_code=404, detail="대상 캠페인을 찾을 수 없거나 접근 권한이 없습니다.")

    if target_campaign.id == orig_result.campaign_id:
        raise HTTPException(status_code=400, detail="현재 소속된 캠페인과 동일한 캠페인으로는 재분석할 수 없습니다.")

    existing_in_target = (
        db.query(models.InfluencerResult)
        .filter(
            models.InfluencerResult.campaign_id == target_campaign.id,
            func.lower(models.InfluencerResult.instagram_id) == orig_result.instagram_id.lower(),
        )
        .first()
    )

    brand_dna_text = ""
    if target_campaign.brand_dna:
        brand_dna_text = target_campaign.brand_dna.full_dna_text or ""
    elif current_user.brand_dnas:
        brand_dna_text = current_user.brand_dnas[0].full_dna_text or ""

    existing_dict = {
        "instagram_id": orig_result.instagram_id,
        "full_name": orig_result.full_name,
        "followers_count": orig_result.followers_count,
        "posts_count": orig_result.posts_count,
        "engagement_rate": orig_result.engagement_rate,
        "primary_format": orig_result.primary_format,
        "one_line_verdict": orig_result.one_line_verdict,
        "thumbnails_json": orig_result.thumbnails_json,
    }

    new_eval = await reanalyze_single_candidate(
        existing_result=existing_dict,
        brand_dna=brand_dna_text,
        target_campaign_appeal=target_campaign.campaign_appeal or "",
        target_preferred_format=target_campaign.preferred_format or "MIXED",
        target_ai_creator_policy=getattr(target_campaign, "ai_creator_policy", None) or "EXCLUDE_AI_CREATOR",
    )

    if existing_in_target:
        target_record = existing_in_target
        target_record.influencer_tier = new_eval["influencer_tier"]
        target_record.recommended_fee = new_eval["recommended_fee"]
        target_record.overall_match_percentage = new_eval["overall_match_percentage"]
        target_record.fit_status = new_eval["fit_status"]
        target_record.approval_state = "PENDING"
        target_record.skin_type = new_eval["skin_type"]
        target_record.family_pet_exposure = new_eval["family_pet_exposure"]
        target_record.communication_authenticity = new_eval["communication_authenticity"]
        target_record.creator_authenticity = new_eval.get("creator_authenticity") or "HUMAN_REAL"
        target_record.authenticity_note = new_eval.get("authenticity_note")
        target_record.one_line_verdict = new_eval["one_line_verdict"]
        target_record.rationale_json = json.dumps(new_eval["rationale_bullets"], ensure_ascii=False)
        target_record.media_analysis_json = new_eval["media_analysis_json"]
        target_record.thumbnails_json = new_eval["thumbnails_json"]
    else:
        target_record = models.InfluencerResult(
            campaign_id=target_campaign.id,
            instagram_id=new_eval["instagram_id"],
            full_name=new_eval["full_name"],
            followers_count=new_eval["followers_count"],
            posts_count=new_eval["posts_count"],
            engagement_rate=new_eval["engagement_rate"],
            influencer_tier=new_eval["influencer_tier"],
            primary_format=new_eval["primary_format"],
            recommended_fee=new_eval["recommended_fee"],
            overall_match_percentage=new_eval["overall_match_percentage"],
            fit_status=new_eval["fit_status"],
            approval_state="PENDING",
            skin_type=new_eval["skin_type"],
            family_pet_exposure=new_eval["family_pet_exposure"],
            communication_authenticity=new_eval["communication_authenticity"],
            creator_authenticity=new_eval.get("creator_authenticity") or "HUMAN_REAL",
            authenticity_note=new_eval.get("authenticity_note"),
            one_line_verdict=new_eval["one_line_verdict"],
            rationale_json=json.dumps(new_eval["rationale_bullets"], ensure_ascii=False),
            media_analysis_json=new_eval["media_analysis_json"],
            thumbnails_json=new_eval["thumbnails_json"],
        )
        db.add(target_record)
        target_campaign.total_candidates = (target_campaign.total_candidates or 0) + 1

    db.commit()
    db.refresh(target_record)

    bullets = []
    if target_record.rationale_json:
        try:
            bullets = json.loads(target_record.rationale_json)
        except Exception:
            bullets = [target_record.rationale_json]

    thumbs = []
    if target_record.thumbnails_json:
        try:
            thumbs = json.loads(target_record.thumbnails_json)
        except Exception:
            thumbs = []

    result_item = schemas.InfluencerResultItem(
        id=target_record.id,
        campaign_id=target_record.campaign_id,
        instagram_id=target_record.instagram_id,
        full_name=target_record.full_name,
        followers_count=target_record.followers_count,
        posts_count=target_record.posts_count,
        engagement_rate=target_record.engagement_rate,
        influencer_tier=target_record.influencer_tier,
        primary_format=target_record.primary_format,
        recommended_fee=target_record.recommended_fee,
        overall_match_percentage=target_record.overall_match_percentage,
        fit_status=target_record.fit_status,
        approval_state=target_record.approval_state,
        skin_type=target_record.skin_type,
        family_pet_exposure=target_record.family_pet_exposure,
        communication_authenticity=target_record.communication_authenticity,
        creator_authenticity=getattr(target_record, "creator_authenticity", None) or "HUMAN_REAL",
        authenticity_note=getattr(target_record, "authenticity_note", None),
        one_line_verdict=target_record.one_line_verdict,
        rationale_bullets=bullets,
        thumbnails=thumbs,
        track_stage_completed="RE_ANALYZED_CACHE",
    )

    return schemas.ReAnalyzeResponse(
        message=f"'{target_campaign.title}' 캠페인 기준에 맞게 재분석이 완료되었습니다.",
        target_campaign_id=target_campaign.id,
        target_campaign_title=target_campaign.title,
        result=result_item,
    )


@results_router.post("/{result_id}/generate-dm", response_model=schemas.GenerateDmResponse)
async def generate_dm_for_influencer(
    result_id: int,
    req: schemas.GenerateDmRequest,
    current_user: models.User = Depends(enforce_ai_rate_limit("light")),
    db: Session = Depends(get_db),
):
    """
    [Phase 1 A안] 선정/적합 후보에 대해 AI가 피드 분석 결과와 제품 정보를 융합한 1:1 맞춤형 섭외 DM 초안을 생성합니다.
    """
    result = (
        db.query(models.InfluencerResult)
        .join(models.Campaign, models.InfluencerResult.campaign_id == models.Campaign.id)
        .filter(models.InfluencerResult.id == result_id, models.Campaign.user_id == current_user.id)
        .first()
    )
    if not result:
        raise HTTPException(status_code=404, detail="해당 후보를 찾을 수 없거나 접근 권한이 없습니다.")

    campaign = result.campaign
    bullets = []
    if result.rationale_json:
        try:
            bullets = json.loads(result.rationale_json)
        except Exception:
            bullets = [result.rationale_json]

    brand_name = current_user.company_name
    if campaign.brand_dna and campaign.brand_dna.brand_name:
        brand_name = campaign.brand_dna.brand_name

    # 협찬 조건 자동 판단 (무상 시딩 / 0원 계정은 원고료 언급을 원천 차단)
    fee_str = (result.recommended_fee or "").strip()
    if req.offer_type:
        effective_offer_type = req.offer_type
    elif not fee_str or "무상" in fee_str or "0원" in fee_str or "불가" in fee_str or "확인 필요" in fee_str:
        effective_offer_type = "FREE_SEEDING"
    else:
        effective_offer_type = "PAID_COLLAB"

    dm_res = await generate_outreach_dm(
        instagram_id=result.instagram_id,
        influencer_name=result.full_name,
        product_name=campaign.product_name or campaign.title,
        campaign_title=campaign.title,
        campaign_appeal=campaign.campaign_appeal or "",
        one_line_verdict=result.one_line_verdict,
        rationale_bullets=bullets,
        primary_format=result.primary_format or campaign.preferred_format or "FEED",
        brand_name=brand_name,
        tone=req.tone or "FRIENDLY_PROFESSIONAL",
        offer_type=effective_offer_type,
        additional_point=req.additional_point,
        product_url=campaign.product_url,
    )

    return schemas.GenerateDmResponse(
        result_id=result.id,
        instagram_id=result.instagram_id,
        influencer_name=result.full_name,
        product_name=campaign.product_name or campaign.title,
        campaign_title=campaign.title,
        dm_subject=dm_res["dm_subject"],
        dm_text=dm_res["dm_text"],
        model_used=dm_res["model_used"],
        created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )


@router.get("/{campaign_id}/export")
def export_approved_candidates_xlsx(
    campaign_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    [3단계 ③] 최종 승인(approval_state == 'APPROVED')된 인플루언서만 추려 .xlsx 엑셀 파일로 다운로드합니다.
    """
    campaign = (
        db.query(models.Campaign)
        .filter(models.Campaign.id == campaign_id, models.Campaign.user_id == current_user.id)
        .first()
    )
    if not campaign:
        raise HTTPException(status_code=404, detail="해당 캠페인을 찾을 수 없거나 접근 권한이 없습니다.")

    approved_rows = (
        db.query(models.InfluencerResult)
        .filter(
            models.InfluencerResult.campaign_id == campaign_id,
            models.InfluencerResult.approval_state == "APPROVED",
        )
        .order_by(models.InfluencerResult.overall_match_percentage.desc())
        .all()
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "확정 인플루언서 리스트"

    headers = [
        "No",
        "인스타그램 ID",
        "이름",
        "팔로워 수",
        "게시물 수",
        "참여율(%)",
        "인플루언서 티어",
        "예상 원고료",
        "AI 매칭률(%)",
        "AI 판정",
        "최종 상태",
        "피부 타입",
        "가족/반려동물 노출",
        "소통 진정성",
        "AI 1줄 핵심 요약",
        "상세 판정 사유",
        "섭외 협상 상태",
        "협상 메모",
        "택배사",
        "운송장 번호",
        "제품 발송일",
        "업로드 마감일",
        "업로드 게시물 URL",
        "최종 검수 승인",
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    neg_label_map = {
        "PENDING": "미정",
        "NEGOTIATING": "조건 조율중",
        "ACCEPTED": "섭외 확정",
        "REJECTED": "거절",
    }

    for idx, r in enumerate(approved_rows, start=1):
        try:
            bullets = json.loads(r.rationale_json) if r.rationale_json else []
            bullets_str = " / ".join(bullets)
        except Exception:
            bullets_str = ""

        ws.append(
            [
                idx,
                f"@{r.instagram_id}",
                r.full_name or "",
                r.followers_count,
                r.posts_count,
                r.engagement_rate,
                r.influencer_tier or "",
                r.recommended_fee or "",
                r.overall_match_percentage,
                r.fit_status,
                r.approval_state,
                r.skin_type,
                r.family_pet_exposure,
                r.communication_authenticity,
                r.one_line_verdict or "",
                bullets_str,
                neg_label_map.get(getattr(r, "negotiation_status", None) or "PENDING", "미정"),
                getattr(r, "negotiation_memo", None) or "",
                getattr(r, "tracking_carrier", None) or "",
                getattr(r, "tracking_number", None) or "",
                getattr(r, "shipped_at", None) or "",
                getattr(r, "due_date", None) or "",
                getattr(r, "submitted_post_url", None) or "",
                "승인 완료" if getattr(r, "is_human_confirmed", False) else "대기",
            ]
        )

    col_widths = [6, 20, 22, 12, 12, 11, 20, 18, 13, 18, 12, 13, 16, 13, 45, 60, 14, 30, 14, 18, 13, 13, 38, 12]
    for i, w in enumerate(col_widths, start=1):
        col_letter = ws.cell(row=1, column=i).column_letter
        ws.column_dimensions[col_letter].width = w

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)

    filename = f"influenceops_campaign_{campaign_id}_approved.xlsx"
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
