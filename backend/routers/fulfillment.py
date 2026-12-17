"""
[InfluenceOps Phase 2 - Step 3] backend/routers/fulfillment.py
==============================================================================
E2E 사후 관리 워크플로우 API 라우터:
  1. PATCH /api/results/{result_id}/operations       — 섭외 상태·메모·운송장·발송일(+7일 마감일 자동 계산)
  2. POST  /api/results/{result_id}/fulfillment-check — 업로드 게시물 URL 기반 AI 가이드라인·퀄리티 검수
  3. PATCH /api/results/{result_id}/human-confirm     — 마케터 최종 검수 승인 확정 (Human-in-the-Loop)
==============================================================================
"""

import json
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

import models
import schemas
from auth_utils import get_current_user
from database import get_db
from rate_limiter import enforce_ai_rate_limit
from services.fulfillment_checker import run_fulfillment_check

router = APIRouter(prefix="/api/results", tags=["Fulfillment & Operations"])


def _get_owned_result(result_id: int, user_id: int, db: Session) -> models.InfluencerResult:
    row = (
        db.query(models.InfluencerResult)
        .join(models.Campaign, models.InfluencerResult.campaign_id == models.Campaign.id)
        .filter(models.InfluencerResult.id == result_id, models.Campaign.user_id == user_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="해당 후보자 결과를 찾을 수 없거나 접근 권한이 없습니다.")
    return row


def _calc_default_due_date(shipped_at: str) -> Optional[str]:
    try:
        dt = datetime.strptime(shipped_at.strip(), "%Y-%m-%d")
        return (dt + timedelta(days=7)).strftime("%Y-%m-%d")
    except Exception:
        return None


@router.patch("/{result_id}/operations", response_model=schemas.OperationsResponse)
def update_result_operations(
    result_id: int,
    req: schemas.OperationsUpdateRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    [Step 3 ①] 섭외 협상 상태 · 협상 메모 · 택배사/운송장 · 제품 발송일 및 업로드 마감일을 저장합니다.
    - shipped_at(YYYY-MM-DD)이 입력되었고 due_date가 비어있다면 자동으로 shipped_at + 7일로 계산합니다.
    """
    row = _get_owned_result(result_id, current_user.id, db)

    if req.negotiation_status is not None:
        row.negotiation_status = req.negotiation_status
    if req.negotiation_memo is not None:
        row.negotiation_memo = req.negotiation_memo.strip() or None
    if req.tracking_carrier is not None:
        row.tracking_carrier = req.tracking_carrier.strip() or None
    if req.tracking_number is not None:
        cleaned_num = "".join(ch for ch in req.tracking_number if ch.isalnum())
        row.tracking_number = cleaned_num or None
    if req.submitted_post_url is not None:
        row.submitted_post_url = req.submitted_post_url.strip() or None

    if req.shipped_at is not None:
        s_val = req.shipped_at.strip() or None
        row.shipped_at = s_val
        if s_val and (row.shipping_status or "NOT_SHIPPED") == "NOT_SHIPPED" and req.shipping_status is None:
            row.shipping_status = "SHIPPED"
        if s_val and (req.due_date is None or not req.due_date.strip()):
            auto_due = _calc_default_due_date(s_val)
            if auto_due:
                row.due_date = auto_due

    if req.shipping_status is not None:
        row.shipping_status = req.shipping_status
        if req.shipping_status == "DELIVERED":
            d_at = (req.delivered_at or "").strip() or row.delivered_at or datetime.now().strftime("%Y-%m-%d")
            row.delivered_at = d_at
            if req.due_date is None or not req.due_date.strip():
                auto_due = _calc_default_due_date(d_at)
                if auto_due:
                    row.due_date = auto_due
        elif req.shipping_status == "NOT_SHIPPED":
            row.delivered_at = None

    if req.delivered_at is not None:
        del_val = req.delivered_at.strip() or None
        row.delivered_at = del_val
        if del_val and (req.due_date is None or not req.due_date.strip()):
            auto_due = _calc_default_due_date(del_val)
            if auto_due:
                row.due_date = auto_due

    if req.due_date is not None:
        d_val = req.due_date.strip()
        if d_val:
            row.due_date = d_val
        elif not row.shipped_at and not row.delivered_at:
            row.due_date = None

    db.commit()
    db.refresh(row)

    return schemas.OperationsResponse(
        message=f"@{row.instagram_id} 후보의 섭외·배송·일정 정보가 저장되었습니다.",
        result_id=row.id,
        instagram_id=row.instagram_id,
        negotiation_status=row.negotiation_status or "PENDING",
        negotiation_memo=row.negotiation_memo,
        tracking_carrier=row.tracking_carrier,
        tracking_number=row.tracking_number,
        shipping_status=row.shipping_status or "NOT_SHIPPED",
        shipped_at=row.shipped_at,
        delivered_at=row.delivered_at,
        due_date=row.due_date,
        submitted_post_url=row.submitted_post_url,
        is_human_confirmed=bool(row.is_human_confirmed),
    )


@router.post("/{result_id}/fulfillment-check", response_model=schemas.FulfillmentCheckResponse)
async def check_post_fulfillment(
    result_id: int,
    req: schemas.FulfillmentCheckRequest,
    current_user: models.User = Depends(enforce_ai_rate_limit("light")),
    db: Session = Depends(get_db),
):
    """
    [Step 3 ②] 인플루언서가 업로드한 최종 게시물 URL(및 선택 캡션)을 바탕으로
    캠페인 5대 가이드라인 + 공정위 표기 + 마케팅 퀄리티(3초 룰/PAS/CTA)를 AI가 사후 검수합니다.
    """
    row = _get_owned_result(result_id, current_user.id, db)
    campaign = row.campaign

    target_url = (req.submitted_post_url or row.submitted_post_url or "").strip() or None
    if not target_url and not (req.manual_caption and req.manual_caption.strip()):
        raise HTTPException(
            status_code=400,
            detail="검수할 게시물 URL 또는 게시물 캡션 본문을 입력해 주세요.",
        )

    if target_url:
        row.submitted_post_url = target_url

    report = await run_fulfillment_check(
        instagram_id=row.instagram_id,
        product_name=campaign.product_name or campaign.title,
        campaign_appeal=campaign.campaign_appeal or "",
        submitted_post_url=target_url,
        manual_caption=req.manual_caption,
    )

    row.fulfillment_report = json.dumps(report.model_dump(), ensure_ascii=False)
    db.commit()
    db.refresh(row)

    return schemas.FulfillmentCheckResponse(
        message=f"@{row.instagram_id} 후보의 사후 콘텐츠 검수가 완료되었습니다.",
        result_id=row.id,
        instagram_id=row.instagram_id,
        submitted_post_url=row.submitted_post_url,
        report=report,
        is_human_confirmed=bool(row.is_human_confirmed),
    )


@router.patch("/{result_id}/human-confirm", response_model=schemas.HumanConfirmResponse)
def confirm_fulfillment_human(
    result_id: int,
    req: schemas.HumanConfirmRequest,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """[Step 3 ③] 마케터가 최종 콘텐츠 이행 검수를 직접 승인 확정(Human-in-the-Loop)합니다."""
    row = _get_owned_result(result_id, current_user.id, db)
    row.is_human_confirmed = bool(req.is_human_confirmed)
    db.commit()
    db.refresh(row)

    state_txt = "최종 검수 승인 완료" if row.is_human_confirmed else "승인 대기"
    return schemas.HumanConfirmResponse(
        message=f"@{row.instagram_id} 후보의 사후 검수 상태가 '{state_txt}'(으)로 변경되었습니다.",
        result_id=row.id,
        instagram_id=row.instagram_id,
        is_human_confirmed=bool(row.is_human_confirmed),
    )
