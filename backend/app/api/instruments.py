"""
BidBharo — EMD / bank guarantee ledger.
GET    /api/instruments?status=&tender_id=   — list (expires_on ascending, no expiry last)
GET    /api/instruments/summary             — money locked, refunds due, expiring in 30 days
POST   /api/instruments                     — create
PATCH  /api/instruments/{id}                — partial update
DELETE /api/instruments/{id}
GET    /api/instruments/{id}/timeline       — what happened to it: created, status changes, letters made
POST   /api/instruments/{id}/letter         — refund / return letter as DOCX, recorded on the timeline

When a tender's bid_stage becomes lost, dropped or cancelled, its active EMDs become refund_due
(PATCH /api/tenders/{id}; services/emd_recovery.py).
"""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.alerts import iso_z
from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models import Instrument, Tender
from app.services import emd_recovery
from app.services.scheduler import today_ist

router = APIRouter(prefix="/api/instruments", tags=["instruments"])

Kind = Literal["emd", "bg", "pbg", "bsd"]
Mode = Literal["online", "dd", "bg", "fdr", "exempt"]
Status = Literal["active", "refund_due", "refunded", "forfeited", "released"]


class InstrumentCreate(BaseModel):
    tender_id: uuid.UUID | None = None
    kind: Kind
    mode: Mode
    amount_inr: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    reference_no: str | None = Field(default=None, max_length=128)
    bank: str | None = Field(default=None, max_length=128)
    issued_on: date | None = None
    expires_on: date | None = None
    status: Status = "active"
    refund_due_on: date | None = None
    notes: str | None = Field(default=None, max_length=5000)


class InstrumentPatch(BaseModel):
    tender_id: uuid.UUID | None = None
    kind: Kind | None = None
    mode: Mode | None = None
    amount_inr: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    reference_no: str | None = Field(default=None, max_length=128)
    bank: str | None = Field(default=None, max_length=128)
    issued_on: date | None = None
    expires_on: date | None = None
    status: Status | None = None
    refund_due_on: date | None = None
    notes: str | None = Field(default=None, max_length=5000)


NOT_NULL = ("kind", "mode", "amount_inr", "status")


def _invalid(message: str, field: str) -> HTTPException:
    return HTTPException(status_code=422, detail={"code": "invalid_instrument", "field": field, "message": message})


def _validate(i: Instrument) -> None:
    if i.mode != "exempt" and not (i.amount_inr and Decimal(i.amount_inr) > 0):
        raise _invalid("Amount must be more than 0 unless the mode is exempt.", "amount_inr")
    if i.issued_on and i.expires_on and i.expires_on < i.issued_on:
        raise _invalid("Expiry date cannot be before the issue date.", "expires_on")


async def _check_tender(db: AsyncSession, tender_id: uuid.UUID | None, user: CurrentUser) -> str | None:
    if tender_id is None:
        return None
    title = (await db.execute(select(Tender.title).where(Tender.id == tender_id,
                                                         Tender.tenant_id == user.tenant_id))).scalar_one_or_none()
    if title is None:
        raise HTTPException(status_code=404, detail="Tender not found")
    return title


def _item(i: Instrument, tender_title: str | None) -> dict[str, Any]:
    return {
        "id": str(i.id), "tender_id": str(i.tender_id) if i.tender_id else None, "tender_title": tender_title,
        "kind": i.kind, "mode": i.mode, "amount_inr": float(i.amount_inr),
        "reference_no": i.reference_no, "bank": i.bank,
        "issued_on": i.issued_on.isoformat() if i.issued_on else None,
        "expires_on": i.expires_on.isoformat() if i.expires_on else None,
        "status": i.status, "notes": i.notes, "status_changed_at": iso_z(i.status_changed_at),
        # When the money is due back, and the tender clause that says so (both null: not stated in the tender).
        "refund_due_on": i.refund_due_on.isoformat() if i.refund_due_on else None, "refund_rule": i.refund_rule,
        "created_at": iso_z(i.created_at), "updated_at": iso_z(i.updated_at),
    }


async def _owned(db: AsyncSession, instrument_id: uuid.UUID, user: CurrentUser) -> Instrument:
    i = (await db.execute(select(Instrument).where(Instrument.id == instrument_id,
                                                   Instrument.tenant_id == user.tenant_id))).scalar_one_or_none()
    if i is None:
        raise HTTPException(status_code=404, detail="Instrument not found")
    return i


@router.get("")
async def list_instruments(
    status: Status | None = Query(None),
    tender_id: uuid.UUID | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    q = (select(Instrument, Tender.title).outerjoin(Tender, Tender.id == Instrument.tender_id)
         .where(Instrument.tenant_id == user.tenant_id))
    if status:
        q = q.where(Instrument.status == status)
    if tender_id:
        q = q.where(Instrument.tender_id == tender_id)
    q = q.order_by(Instrument.expires_on.asc().nulls_last(), Instrument.created_at)
    return [_item(i, title) for i, title in (await db.execute(q)).all()]


@router.get("/summary")
async def instruments_summary(db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    mine = Instrument.tenant_id == user.tenant_id
    locked, refund_due, count_active = (await db.execute(select(
        func.coalesce(func.sum(case((Instrument.status.in_(("active", "refund_due")), Instrument.amount_inr))), 0),
        func.coalesce(func.sum(case((Instrument.status == "refund_due", Instrument.amount_inr))), 0),
        func.count(case((Instrument.status == "active", 1))),
    ).where(mine))).one()
    today = today_ist()
    rows = (await db.execute(
        select(Instrument, Tender.title).outerjoin(Tender, Tender.id == Instrument.tender_id)
        .where(mine, Instrument.status == "active", Instrument.expires_on >= today,
               Instrument.expires_on <= today + timedelta(days=30))
        .order_by(Instrument.expires_on)
    )).all()
    return {
        "locked_inr": float(locked),
        "refund_due_inr": float(refund_due),
        "expiring_30d": [{"id": str(i.id), "kind": i.kind, "amount_inr": float(i.amount_inr),
                          "expires_on": i.expires_on.isoformat(), "tender_title": title} for i, title in rows],
        "count_active": int(count_active),
        "stuck": (await emd_recovery.stuck_by_company(db, [user.tenant_id]))[user.tenant_id],
    }


@router.post("", status_code=201)
async def create_instrument(body: InstrumentCreate, db: AsyncSession = Depends(get_db),
                            user: CurrentUser = Depends(get_current_user)):
    title = await _check_tender(db, body.tender_id, user)
    i = Instrument(tenant_id=user.tenant_id, **body.model_dump())
    _validate(i)
    db.add(i)
    await db.flush()
    emd_recovery.record(db, i, "created", i.status, user.user_id)
    if i.status == "refund_due":
        await emd_recovery.set_due_from_rule(db, i)
    await db.commit()
    await db.refresh(i)
    return _item(i, title)


@router.patch("/{instrument_id}")
async def update_instrument(instrument_id: uuid.UUID, body: InstrumentPatch, db: AsyncSession = Depends(get_db),
                            user: CurrentUser = Depends(get_current_user)):
    i = await _owned(db, instrument_id, user)
    data = body.model_dump(include=body.model_fields_set)
    for k in NOT_NULL:
        if k in data and data[k] is None:
            raise _invalid(f"{k} cannot be null.", k)
    if "tender_id" in data:
        await _check_tender(db, data["tender_id"], user)
    if "status" in data and data["status"] != i.status:
        i.status_changed_at = datetime.utcnow()
        emd_recovery.record(db, i, "status", data["status"], user.user_id)
    for k, v in data.items():
        setattr(i, k, v)
    _validate(i)
    if i.status == "refund_due":
        await emd_recovery.set_due_from_rule(db, i)
    await db.commit()
    await db.refresh(i)
    title = await _check_tender(db, i.tender_id, user) if i.tender_id else None
    return _item(i, title)


@router.delete("/{instrument_id}", status_code=204)
async def delete_instrument(instrument_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                            user: CurrentUser = Depends(get_current_user)):
    await db.delete(await _owned(db, instrument_id, user))
    await db.commit()
    return Response(status_code=204)


@router.get("/{instrument_id}/timeline")
async def instrument_timeline(instrument_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                              user: CurrentUser = Depends(get_current_user)):
    i = await _owned(db, instrument_id, user)
    events = await emd_recovery.timeline(db, i.id)
    sent = {e.detail for e, _ in events if e.kind == "letter"}
    return {
        "next_letter": emd_recovery.next_letter(i, sent) if i.status in ("active", "refund_due") else None,
        "events": [{"id": str(e.id), "kind": e.kind, "detail": e.detail, "by": name, "at": iso_z(e.created_at)}
                   for e, name in events],
    }


class LetterRequest(BaseModel):
    letter: Literal["first_request", "reminder", "escalation", "bg_return"]


@router.post("/{instrument_id}/letter")
async def make_instrument_letter(instrument_id: uuid.UUID, body: LetterRequest, db: AsyncSession = Depends(get_db),
                                 user: CurrentUser = Depends(get_current_user)):
    i = await _owned(db, instrument_id, user)
    name, blob = await emd_recovery.make_letter(db, i, body.letter, user.user_id)
    await db.commit()
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name)
    return Response(content=blob, headers={"Content-Disposition": f'attachment; filename="{safe}"'},
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
