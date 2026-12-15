"""
BidBharo — In-app notifications (reminders created by the daily job; user_id NULL = whole tenant).
GET  /api/notifications?unread=1   — latest 50 + unread_count
POST /api/notifications/read       — {ids?: [...]}; no ids marks all read. Returns {unread_count}.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.alerts import iso_z
from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models import Notification

router = APIRouter(prefix="/api/notifications", tags=["notifications"])

LIST_LIMIT = 50


def _visible(user: CurrentUser):
    return (Notification.tenant_id == user.tenant_id) & or_(Notification.user_id.is_(None),
                                                            Notification.user_id == user.user_id)


async def _unread_count(db: AsyncSession, user: CurrentUser) -> int:
    return (await db.execute(select(func.count(Notification.id))
                             .where(_visible(user), Notification.read_at.is_(None)))).scalar() or 0


@router.get("")
async def list_notifications(unread: bool = Query(False), db: AsyncSession = Depends(get_db),
                             user: CurrentUser = Depends(get_current_user)):
    q = select(Notification).where(_visible(user))
    if unread:
        q = q.where(Notification.read_at.is_(None))
    rows = (await db.execute(q.order_by(Notification.created_at.desc(), Notification.id).limit(LIST_LIMIT))).scalars()
    return {
        "items": [{"id": str(n.id), "kind": n.kind, "title": n.title, "body": n.body, "link": n.link,
                   "created_at": iso_z(n.created_at), "read": n.read_at is not None} for n in rows],
        "unread_count": await _unread_count(db, user),
    }


class MarkReadRequest(BaseModel):
    ids: list[uuid.UUID] | None = Field(default=None, max_length=500)


@router.post("/read")
async def mark_read(body: MarkReadRequest | None = None, db: AsyncSession = Depends(get_db),
                    user: CurrentUser = Depends(get_current_user)):
    stmt = update(Notification).where(_visible(user), Notification.read_at.is_(None))
    if body is not None and body.ids is not None:
        stmt = stmt.where(Notification.id.in_(body.ids))
    await db.execute(stmt.values(read_at=datetime.utcnow()).execution_options(synchronize_session=False))
    await db.commit()
    return {"unread_count": await _unread_count(db, user)}
