"""BidBharo — Team Review, Assignment & Sign-Off Workflow API."""
from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, role_forbidden
from app.models import Tender, TenderComment, User
from app.services.memberships import MANAGERS, people_by_company, role_in

router = APIRouter(prefix="/api/tenders", tags=["team"])


class ReviewUpdateRequest(BaseModel):
    review_status: Literal["draft", "in_review", "approved_to_submit"]
    assigned_to_user_id: uuid.UUID | None = None


class CommentCreateRequest(BaseModel):
    body: str = Field(..., min_length=1, max_length=2000)
    clause_ref: str | None = Field(None, max_length=80)


@router.get("/{tender_id}/team")
async def get_tender_team(
    tender_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    tender = (
        await db.execute(select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id))
    ).scalar_one_or_none()
    if not tender:
        raise HTTPException(status_code=404, detail="Tender not found")

    comments = (
        await db.execute(
            select(TenderComment)
            .where(TenderComment.tender_id == tender_id, TenderComment.tenant_id == user.tenant_id)
            .order_by(desc(TenderComment.created_at))
            .limit(100)
        )
    ).scalars().all()
    members = (await people_by_company(db, [user.tenant_id]))[user.tenant_id]
    return {
        "review_status": tender.review_status or "draft",
        "assigned_to_user_id": str(tender.assigned_to_user_id) if tender.assigned_to_user_id else None,
        "members": [{"id": str(m.id), "name": m.display_name or m.email or "Member"} for m in members],
        "comments": [
            {
                "id": str(c.id),
                "author_name": c.author_name,
                "clause_ref": c.clause_ref,
                "body": c.body,
                "created_at": c.created_at.isoformat() if c.created_at else None,
                "can_delete": c.user_id == user.user_id or user.role in MANAGERS,
            }
            for c in comments
        ],
    }


@router.patch("/{tender_id}/review")
async def update_tender_review(
    tender_id: uuid.UUID,
    body: ReviewUpdateRequest,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    tender = (
        await db.execute(select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id))
    ).scalar_one_or_none()
    if not tender:
        raise HTTPException(status_code=404, detail="Tender not found")

    if body.assigned_to_user_id is not None:
        if await role_in(db, body.assigned_to_user_id, user.tenant_id) is None:
            raise HTTPException(status_code=422, detail={
                "code": "not_a_member", "message": "Choose someone who works in this company."})
    tender.review_status = body.review_status
    tender.assigned_to_user_id = body.assigned_to_user_id
    await db.commit()
    return {
        "review_status": tender.review_status,
        "assigned_to_user_id": str(tender.assigned_to_user_id) if tender.assigned_to_user_id else None,
    }


@router.post("/{tender_id}/comments", status_code=201)
async def add_tender_comment(
    tender_id: uuid.UUID,
    body: CommentCreateRequest,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    tender = (
        await db.execute(select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id))
    ).scalar_one_or_none()
    if not tender:
        raise HTTPException(status_code=404, detail="Tender not found")

    u = await db.get(User, user.user_id)
    author = (u.display_name or u.email or "Team Member") if u else "Team Member"
    c = TenderComment(
        id=uuid.uuid4(),
        tenant_id=user.tenant_id,
        tender_id=tender_id,
        user_id=user.user_id,
        author_name=author[:128],
        clause_ref=body.clause_ref.strip()[:80] if body.clause_ref else None,
        body=body.body.strip(),
    )
    db.add(c)
    await db.commit()
    return {
        "id": str(c.id),
        "author_name": c.author_name,
        "clause_ref": c.clause_ref,
        "body": c.body,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


@router.delete("/{tender_id}/comments/{comment_id}")
async def delete_tender_comment(
    tender_id: uuid.UUID,
    comment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    c = (
        await db.execute(
            select(TenderComment).where(
                TenderComment.id == comment_id,
                TenderComment.tender_id == tender_id,
                TenderComment.tenant_id == user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if not c:
        raise HTTPException(status_code=404, detail="Comment not found")
    if c.user_id != user.user_id and user.role not in MANAGERS:
        raise role_forbidden("You can delete only your own notes.")
    await db.delete(c)
    await db.commit()
    return {"deleted": True}

