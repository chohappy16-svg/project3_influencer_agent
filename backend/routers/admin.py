"""
[InfluenceOps] backend/routers/admin.py
==============================================================================
관리자 전용 운영 관제(RBAC: role == 'ADMIN') API 라우터
- GET   /api/admin/overview          : 전체 서비스 KPI, 누적 AI 토큰·비용, 모델별 통계
- GET   /api/admin/users             : 전체 회원 목록 + 회원별 캠페인/후보/토큰·비용 집계
- PATCH /api/admin/users/{user_id}   : 회원 권한(USER/ADMIN) 및 계정 활성/정지 상태 변경
- GET   /api/admin/campaigns         : 전체 사용자의 캠페인 및 분석·승인 현황 모니터링
==============================================================================
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

import models
import schemas
from auth_utils import get_current_admin
from database import get_db

router = APIRouter(prefix="/api/admin", tags=["Admin Console"])


@router.get("/overview", response_model=schemas.AdminOverviewResponse)
def get_admin_overview(
    _admin: models.User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """전체 서비스 핵심 지표(회원, 캠페인, 후보, AI 토큰·비용 및 모델별 사용량)를 집계합니다."""
    total_users = db.query(func.count(models.User.id)).scalar() or 0
    active_users = (
        db.query(func.count(models.User.id))
        .filter((models.User.is_active == True) | (models.User.is_active.is_(None)))
        .scalar()
        or 0
    )
    admin_users = (
        db.query(func.count(models.User.id))
        .filter(func.upper(models.User.role) == "ADMIN")
        .scalar()
        or 0
    )

    total_campaigns = db.query(func.count(models.Campaign.id)).scalar() or 0
    active_campaigns = (
        db.query(func.count(models.Campaign.id))
        .filter((models.Campaign.is_deleted == False) | (models.Campaign.is_deleted.is_(None)))
        .scalar()
        or 0
    )

    total_candidates = db.query(func.count(models.InfluencerResult.id)).scalar() or 0
    approved_candidates = (
        db.query(func.count(models.InfluencerResult.id))
        .filter(models.InfluencerResult.approval_state == "APPROVED")
        .scalar()
        or 0
    )

    token_totals = db.query(
        func.coalesce(func.sum(models.TokenUsage.total_tokens), 0),
        func.coalesce(func.sum(models.TokenUsage.estimated_cost_usd), 0.0),
        func.coalesce(func.sum(models.TokenUsage.estimated_cost_krw), 0.0),
    ).first()

    total_tokens = int(token_totals[0] or 0)
    total_cost_usd = round(float(token_totals[1] or 0.0), 6)
    total_cost_krw = round(float(token_totals[2] or 0.0), 2)

    model_rows = (
        db.query(
            models.TokenUsage.model_name,
            func.count(models.TokenUsage.id),
            func.coalesce(func.sum(models.TokenUsage.total_tokens), 0),
            func.coalesce(func.sum(models.TokenUsage.estimated_cost_usd), 0.0),
            func.coalesce(func.sum(models.TokenUsage.estimated_cost_krw), 0.0),
            func.coalesce(func.avg(models.TokenUsage.latency_sec), 0.0),
        )
        .group_by(models.TokenUsage.model_name)
        .order_by(func.sum(models.TokenUsage.estimated_cost_krw).desc())
        .all()
    )

    model_breakdown = [
        schemas.AdminModelUsageItem(
            model_name=row[0] or "unknown",
            calls=int(row[1] or 0),
            total_tokens=int(row[2] or 0),
            estimated_cost_usd=round(float(row[3] or 0.0), 6),
            estimated_cost_krw=round(float(row[4] or 0.0), 2),
            avg_latency_sec=round(float(row[5] or 0.0), 2),
        )
        for row in model_rows
    ]

    return schemas.AdminOverviewResponse(
        total_users=total_users,
        active_users=active_users,
        admin_users=admin_users,
        total_campaigns=total_campaigns,
        active_campaigns=active_campaigns,
        total_candidates=total_candidates,
        approved_candidates=approved_candidates,
        total_tokens=total_tokens,
        total_cost_usd=total_cost_usd,
        total_cost_krw=total_cost_krw,
        model_breakdown=model_breakdown,
    )


@router.get("/users", response_model=List[schemas.AdminUserItem])
def list_admin_users(
    q: Optional[str] = Query(default=None, description="이메일 또는 회사명 검색어"),
    _admin: models.User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """전체 회원 목록과 회원별 캠페인·후보·토큰·비용 사용량을 반환합니다."""
    query = db.query(models.User)
    if q and q.strip():
        like_term = f"%{q.strip()}%"
        query = query.filter(
            models.User.email.ilike(like_term) | models.User.company_name.ilike(like_term)
        )
    users = query.order_by(models.User.created_at.desc(), models.User.id.desc()).all()

    camp_counts = dict(
        db.query(models.Campaign.user_id, func.count(models.Campaign.id))
        .group_by(models.Campaign.user_id)
        .all()
    )
    cand_counts = dict(
        db.query(models.Campaign.user_id, func.count(models.InfluencerResult.id))
        .join(models.InfluencerResult, models.InfluencerResult.campaign_id == models.Campaign.id)
        .group_by(models.Campaign.user_id)
        .all()
    )
    token_stats = {
        row[0]: (int(row[1] or 0), round(float(row[2] or 0.0), 2))
        for row in db.query(
            models.TokenUsage.user_id,
            func.coalesce(func.sum(models.TokenUsage.total_tokens), 0),
            func.coalesce(func.sum(models.TokenUsage.estimated_cost_krw), 0.0),
        )
        .group_by(models.TokenUsage.user_id)
        .all()
    }

    return [
        schemas.AdminUserItem(
            id=u.id,
            email=u.email,
            company_name=u.company_name,
            role=(u.role or "USER").upper(),
            is_active=True if u.is_active is None else bool(u.is_active),
            created_at=u.created_at,
            campaign_count=int(camp_counts.get(u.id, 0)),
            candidate_count=int(cand_counts.get(u.id, 0)),
            total_tokens=token_stats.get(u.id, (0, 0.0))[0],
            total_cost_krw=token_stats.get(u.id, (0, 0.0))[1],
        )
        for u in users
    ]


@router.patch("/users/{user_id}", response_model=schemas.AdminUserItem)
def update_admin_user(
    user_id: int,
    req: schemas.AdminUserUpdateRequest,
    current_admin: models.User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """회원의 권한(USER/ADMIN) 또는 계정 활성/비활성 상태를 변경합니다."""
    target = db.query(models.User).filter(models.User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="회원을 찾을 수 없습니다.")

    # 자기 자신의 관리자 권한 해제 또는 비활성화 방지
    if target.id == current_admin.id:
        if req.role is not None and req.role != "ADMIN":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="현재 로그인한 본인의 관리자 권한은 해제할 수 없습니다.",
            )
        if req.is_active is False:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="현재 로그인한 본인 계정은 비활성화할 수 없습니다.",
            )

    old_role = (target.role or "USER").upper()
    old_active = True if target.is_active is None else bool(target.is_active)

    if req.role is not None and req.role != old_role:
        target.role = req.role
        db.add(
            models.AdminAuditLog(
                actor_user_id=current_admin.id,
                actor_email=current_admin.email,
                target_user_id=target.id,
                target_email=target.email,
                action="ROLE_CHANGED",
                before_value=old_role,
                after_value=req.role,
                summary=f"{target.email} 권한 변경 ({old_role} → {req.role})",
            )
        )

    if req.is_active is not None and bool(req.is_active) != old_active:
        target.is_active = bool(req.is_active)
        before_label = "ACTIVE" if old_active else "SUSPENDED"
        after_label = "ACTIVE" if target.is_active else "SUSPENDED"
        db.add(
            models.AdminAuditLog(
                actor_user_id=current_admin.id,
                actor_email=current_admin.email,
                target_user_id=target.id,
                target_email=target.email,
                action="STATUS_CHANGED",
                before_value=before_label,
                after_value=after_label,
                summary=f"{target.email} 계정 상태 변경 ({before_label} → {after_label})",
            )
        )

    db.commit()
    db.refresh(target)

    campaign_count = (
        db.query(func.count(models.Campaign.id)).filter(models.Campaign.user_id == target.id).scalar() or 0
    )
    candidate_count = (
        db.query(func.count(models.InfluencerResult.id))
        .join(models.Campaign, models.InfluencerResult.campaign_id == models.Campaign.id)
        .filter(models.Campaign.user_id == target.id)
        .scalar()
        or 0
    )
    tok = (
        db.query(
            func.coalesce(func.sum(models.TokenUsage.total_tokens), 0),
            func.coalesce(func.sum(models.TokenUsage.estimated_cost_krw), 0.0),
        )
        .filter(models.TokenUsage.user_id == target.id)
        .first()
    )

    return schemas.AdminUserItem(
        id=target.id,
        email=target.email,
        company_name=target.company_name,
        role=(target.role or "USER").upper(),
        is_active=True if target.is_active is None else bool(target.is_active),
        created_at=target.created_at,
        campaign_count=int(campaign_count),
        candidate_count=int(candidate_count),
        total_tokens=int(tok[0] or 0),
        total_cost_krw=round(float(tok[1] or 0.0), 2),
    )


@router.get("/campaigns", response_model=List[schemas.AdminCampaignItem])
def list_admin_campaigns(
    include_deleted: bool = Query(default=False, description="휴지통(삭제됨) 캠페인 포함 여부"),
    _admin: models.User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """전체 사용자의 캠페인 목록과 후보·승인 현황을 모니터링합니다."""
    query = db.query(models.Campaign, models.User).join(
        models.User, models.Campaign.user_id == models.User.id
    )
    if not include_deleted:
        query = query.filter(
            (models.Campaign.is_deleted == False) | (models.Campaign.is_deleted.is_(None))
        )
    rows = query.order_by(models.Campaign.created_at.desc(), models.Campaign.id.desc()).limit(200).all()

    approved_map = dict(
        db.query(models.InfluencerResult.campaign_id, func.count(models.InfluencerResult.id))
        .filter(models.InfluencerResult.approval_state == "APPROVED")
        .group_by(models.InfluencerResult.campaign_id)
        .all()
    )
    total_map = dict(
        db.query(models.InfluencerResult.campaign_id, func.count(models.InfluencerResult.id))
        .group_by(models.InfluencerResult.campaign_id)
        .all()
    )

    return [
        schemas.AdminCampaignItem(
            id=camp.id,
            title=camp.title,
            product_name=camp.product_name,
            owner_email=owner.email,
            owner_company=owner.company_name,
            status=camp.status or "READY",
            ai_creator_policy=camp.ai_creator_policy or "EXCLUDE_AI_CREATOR",
            total_candidates=int(total_map.get(camp.id, camp.total_candidates or 0)),
            approved_count=int(approved_map.get(camp.id, 0)),
            is_deleted=bool(camp.is_deleted),
            created_at=camp.created_at,
        )
        for camp, owner in rows
    ]


@router.get("/audit-logs", response_model=List[schemas.AdminAuditLogItem])
def list_admin_audit_logs(
    limit: int = Query(default=100, ge=1, le=200, description="조회할 최신 감사 로그 개수"),
    _admin: models.User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """관리자 권한·계정 상태 변경 감사 로그(Append-Only)를 최신순으로 조회합니다."""
    logs = (
        db.query(models.AdminAuditLog)
        .order_by(models.AdminAuditLog.created_at.desc(), models.AdminAuditLog.id.desc())
        .limit(limit)
        .all()
    )
    return logs
