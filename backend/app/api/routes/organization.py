from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.rbac import require_role
from app.db.session import get_db
from app.models.user import User
from app.schemas.nodes import BulkActionResponse
from app.schemas.organization import (
    DuplicateCandidates,
    MatchBy,
    OrganizationApply,
    OrganizationPreview,
    OrganizationRequest,
    ResourceCandidates,
)
from app.services.node_hierarchy import lock_node_hierarchy
from app.services.organization import (
    StaleOrganizationPlan,
    apply_organization_plan,
    build_organization_plan,
    duplicate_candidates,
    legacy_link_candidates,
    organization_receipt,
    read_organization_token,
    sign_organization_plan,
)


router = APIRouter(prefix="/teams/{team_id}/organization", tags=["organization"])


@router.post("/preview", response_model=OrganizationPreview)
async def organization_preview(
    team_id: uuid.UUID,
    payload: OrganizationRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> OrganizationPreview:
    await require_role(db, user=user, team_id=team_id, min_role="member")
    try:
        plan = await build_organization_plan(db, team_id=team_id, payload=payload)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if plan.preview.affected and not plan.preview.conflicts:
        plan.preview.preview_token = sign_organization_plan(plan, payload, team_id=team_id, user_id=user.id)
    return plan.preview


@router.post("/apply", response_model=BulkActionResponse)
async def organization_apply(
    team_id: uuid.UUID,
    payload: OrganizationApply,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> BulkActionResponse:
    await require_role(db, user=user, team_id=team_id, min_role="member")
    try:
        preview_id, fingerprint = read_organization_token(
            payload.preview_token, payload, team_id=team_id, user_id=user.id
        )
        await lock_node_hierarchy(db, team_id=team_id)
        previous = await organization_receipt(db, team_id=team_id, preview_id=preview_id)
        if previous is not None:
            return BulkActionResponse(affected=previous)
        plan = await build_organization_plan(db, team_id=team_id, payload=payload, lock=True)
        affected = await apply_organization_plan(
            db, plan=plan, payload=payload, team_id=team_id, user=user,
            preview_id=preview_id, fingerprint=fingerprint,
        )
    except (StaleOrganizationPlan, LookupError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await db.commit()
    return BulkActionResponse(affected=affected)


@router.get("/legacy-links", response_model=ResourceCandidates)
async def organization_legacy_links(
    team_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ResourceCandidates:
    await require_role(db, user=user, team_id=team_id, min_role="viewer")
    return await legacy_link_candidates(db, team_id=team_id, limit=limit, offset=offset)


@router.get("/duplicates", response_model=DuplicateCandidates)
async def organization_duplicates(
    team_id: uuid.UUID,
    match_by: MatchBy = "url",
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DuplicateCandidates:
    await require_role(db, user=user, team_id=team_id, min_role="viewer")
    return await duplicate_candidates(db, team_id=team_id, match_by=match_by, limit=limit, offset=offset)
