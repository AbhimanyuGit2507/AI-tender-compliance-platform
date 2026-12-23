"""
BidBharo — Saved searches (Find-page filters) with a daily email digest.
GET    /api/alerts/searches        — list; `new_count` is what the last digest found (null if none ran lately).
                                     Never calls the billed tender feed.
POST   /api/alerts/searches        — create (max 10 without the annual pass: 422 {code: limit_reached})
PATCH  /api/alerts/searches/{id}   — rename / change filters / toggle the digest
DELETE /api/alerts/searches/{id}
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, role_forbidden
from app.models import SavedSearch
from app.services import alerts as alerts_svc
from app.services import credits as credits_svc

router = APIRouter(prefix="/api/alerts", tags=["alerts"])

MAX_SEARCHES_PER_TENANT = 10  # no limit while the annual alerts pass runs
NEW_COUNT_FRESH_FOR = timedelta(days=2)  # an older digest result (emails off, opted out) is not "new"


def iso_z(dt: datetime | None) -> str | None:
    return dt.isoformat(timespec="seconds") + "Z" if dt else None


def _check_filters(v: dict[str, Any] | None) -> dict[str, str] | None:
    return None if v is None else alerts_svc.validate_filters(v)  # ValueError -> 422


class SavedSearchCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    filters: dict[str, Any] = Field(default_factory=dict)
    email_digest: bool = True

    _filters = field_validator("filters")(_check_filters)


class SavedSearchPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    filters: dict[str, Any] | None = None
    email_digest: bool | None = None

    _filters = field_validator("filters")(_check_filters)


def _item(s: SavedSearch) -> dict[str, Any]:
    fresh = s.last_run_at is not None and datetime.utcnow() - s.last_run_at < NEW_COUNT_FRESH_FOR
    return {
        "id": str(s.id), "name": s.name, "filters": s.filters or {}, "email_digest": s.email_digest,
        "last_run_at": iso_z(s.last_run_at), "new_count": s.new_count if fresh else None, "created_at": iso_z(s.created_at),
    }


async def _owned(db: AsyncSession, search_id: uuid.UUID, user: CurrentUser) -> SavedSearch:
    s = (await db.execute(select(SavedSearch).where(SavedSearch.id == search_id,
                                                    SavedSearch.tenant_id == user.tenant_id))).scalar_one_or_none()
    if s is None:
        raise HTTPException(status_code=404, detail="Saved search not found")
    return s


@router.get("/searches")
async def list_saved_searches(db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    searches = (await db.execute(select(SavedSearch).where(SavedSearch.tenant_id == user.tenant_id)
                                 .order_by(SavedSearch.created_at))).scalars().all()
    return [_item(s) for s in searches]


@router.post("/searches", status_code=201)
async def create_saved_search(body: SavedSearchCreate, db: AsyncSession = Depends(get_db),
                              user: CurrentUser = Depends(get_current_user)):
    count = (await db.execute(select(func.count(SavedSearch.id))
                              .where(SavedSearch.tenant_id == user.tenant_id))).scalar() or 0
    if count >= MAX_SEARCHES_PER_TENANT and not await credits_svc.entitled_until(
            db, user.tenant_id, credits_svc.UNLIMITED_ALERTS):
        raise HTTPException(status_code=422, detail={
            "code": "limit_reached",
            "message": f"You can save up to {MAX_SEARCHES_PER_TENANT} searches. Delete one, or get the annual alerts pass for unlimited searches.",
            "limit": MAX_SEARCHES_PER_TENANT,
        })
    s = SavedSearch(tenant_id=user.tenant_id, user_id=user.user_id, name=body.name.strip(),
                    filters=body.filters, email_digest=body.email_digest, seen_irns=[])
    db.add(s)
    await db.commit()
    await db.refresh(s)
    return _item(s)


@router.patch("/searches/{search_id}")
async def update_saved_search(search_id: uuid.UUID, body: SavedSearchPatch, db: AsyncSession = Depends(get_db),
                              user: CurrentUser = Depends(get_current_user)):
    s = await _owned(db, search_id, user)
    fields = body.model_fields_set
    if "name" in fields and body.name:
        s.name = body.name.strip()
    if "filters" in fields and body.filters is not None and body.filters != s.filters:
        s.filters, s.new_count = body.filters, None
    if "email_digest" in fields and body.email_digest is not None:
        s.email_digest = body.email_digest
    await db.commit()
    await db.refresh(s)
    return _item(s)


@router.delete("/searches/{search_id}", status_code=204)
async def delete_saved_search(search_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                              user: CurrentUser = Depends(get_current_user)):
    s = await _owned(db, search_id, user)
    if s.user_id != user.user_id and user.role not in ("owner", "admin"):
        raise role_forbidden("You can delete only the searches you saved.")
    await db.delete(s)
    await db.commit()
    return Response(status_code=204)
