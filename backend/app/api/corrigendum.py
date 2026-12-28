"""
BidKaro — Corrigendum Diff & Supersession Router
GET  /api/corrigendum/{tender_id}       — What each corrigendum changes, before and after
POST /api/corrigendum/{tender_id}/apply — Accept or dismiss changes
"""
from __future__ import annotations

import uuid
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models import CorrigendumChange, Tender
from app.schemas.schemas import CorrigendumChangeRead
from app.services import corrigendum_apply

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/corrigendum", tags=["corrigendum"])


def _read(c: CorrigendumChange, tender: Tender) -> CorrigendumChangeRead:
    out = CorrigendumChangeRead.model_validate(c)
    field = corrigendum_apply.BY_KEY.get(c.field_key or "")
    if field:
        out.field_label, out.field_kind = field.label, field.kind
        # A waiting change is compared with the tender as it is now: another corrigendum may have changed it since.
        out.old_display = corrigendum_apply.show(field, corrigendum_apply.current_value(tender, field) if c.status == "pending" else c.old_value_jsonb)
        out.needs_value = c.new_value_jsonb is None
        out.new_display = None if out.needs_value else corrigendum_apply.show(field, c.new_value_jsonb)
    out.cancels_tender = corrigendum_apply.is_cancellation(c)
    out.removes_condition = isinstance(c.new_value_jsonb, dict) and bool(c.new_value_jsonb.get("deleted"))
    return out


@router.get("/{tender_id}", response_model=list[CorrigendumChangeRead])
async def get_corrigendum_diffs(
    tender_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """
    Retrieve all Corrigendum / Addendum modifications for this tender.
    Presents Original vs Updated side-by-side diff cards with severity.
    """
    tender_res = await db.execute(
        select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id)
    )
    tender = tender_res.scalar_one_or_none()
    if not tender:
        raise HTTPException(status_code=404, detail="Tender not found")

    res = await db.execute(
        select(CorrigendumChange)
        .where(
            CorrigendumChange.tender_id == tender_id,
            CorrigendumChange.tenant_id == user.tenant_id,
        )
        .order_by(CorrigendumChange.created_at.desc())
    )
    changes = res.scalars().all()
    return [_read(c, tender) for c in changes]


class ApplyRequest(BaseModel):
    change_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    dismiss: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    values: dict[uuid.UUID, Any] = Field(default_factory=dict)      # new values the user typed or corrected


@router.post("/{tender_id}/apply")
async def apply_corrigendum(
    tender_id: uuid.UUID,
    body: ApplyRequest,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Accept or dismiss changes: dates and amounts are updated, replaced conditions retired and eligibility checked again (free)."""
    tender = (await db.execute(
        select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id).with_for_update())).scalar_one_or_none()
    if tender is None:
        raise HTTPException(status_code=404, detail="Tender not found")
    if not body.change_ids and not body.dismiss:
        raise HTTPException(status_code=422, detail="Choose a change first.")
    if set(body.change_ids) & set(body.dismiss):
        raise HTTPException(status_code=422, detail="A change is either accepted or dismissed.")
    pending = {c.id: c for c in (await db.execute(select(CorrigendumChange).where(
        CorrigendumChange.tender_id == tender_id, CorrigendumChange.tenant_id == user.tenant_id, CorrigendumChange.status == "pending")
        .order_by(CorrigendumChange.created_at))).scalars().all()}
    if any(i not in pending for i in [*body.change_ids, *body.dismiss]):
        raise HTTPException(status_code=409, detail="This change was already dealt with. Refresh the page.")
    try:
        result = await corrigendum_apply.apply_changes(
            db, tender, [pending[i] for i in dict.fromkeys(body.change_ids)], [pending[i] for i in dict.fromkeys(body.dismiss)], body.values, user_id=user.user_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await db.commit()
    logger.info("corrigendum_applied", tender_id=str(tender_id), applied=result["applied"], dismissed=result["dismissed"])
    return {"tender_id": str(tender_id), **result}
