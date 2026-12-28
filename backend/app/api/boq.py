"""
BidBharo — Bill of Quantities and the bidder's own price.
GET /api/boq/{tender_id}          BOQ lines with the user's rates, and the computed price
PUT /api/boq/{tender_id}/rates    Save rates
PUT /api/boq/{tender_id}/pricing  Save the way of quoting, percentage or lump sum, GST and own costs
GET /api/boq/{tender_id}/export   Excel: the user's own BOQ file with the rates put in, else our own schedule
"""
from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal

import structlog
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models import Tender
from app.schemas.schemas import BOQItemRead, BOQSummaryResponse
from app.services.bidpack import boq_export, service
from app.services.bidpack.boq_pricing import clean_pricing, is_heading, line_amount, rate_per
from app.services.bidpack.files import safe_name

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/boq", tags=["boq"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _load(db: AsyncSession, tender_id: uuid.UUID, user: CurrentUser, create: bool = False):
    tender = (await db.execute(select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id))).scalar_one_or_none()
    if not tender:
        raise HTTPException(status_code=404, detail="Tender not found")
    inputs = await service.load_inputs(db, user.tenant_id, tender)
    row = await service.get_pack(db, user.tenant_id, tender_id, create=create)
    return inputs, row, await service.price_rules_for(db, inputs, row)


def _summary(inputs, row, rules: dict) -> dict:
    price = service.price_of(inputs, row, rules)
    items = []
    for it in inputs.boq:
        per = rate_per(it)
        amount = line_amount(it.quoted_rate, it.quantity, per)
        items.append(BOQItemRead.model_validate(it).model_copy(update={"is_heading": is_heading(it), "rate_per": per, "quoted_amount": str(amount) if amount is not None else None}))
    return {
        "tender_id": inputs.tender.id, "total_items": len(items), "total_estimated_amount": float(price["estimate"] or 0),
        "total_quoted_amount": float(price["quoted"] or 0), "variance_pct": float(price["percent"]) if price["percent"] is not None else None,
        "items": items, "price": price, "pricing": (row.pricing_jsonb if row else None) or {},
    }


@router.get("/{tender_id}", response_model=BOQSummaryResponse)
async def get_boq_items(tender_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """The BOQ in the order it is numbered, with the user's rates and the price worked out from them."""
    return _summary(*await _load(db, tender_id, user))


class BOQRatePatch(BaseModel):
    item_id: uuid.UUID
    quoted_rate: Decimal | None = Field(None, ge=0, le=Decimal("99999999999"), allow_inf_nan=False)


class BOQRatesUpdateRequest(BaseModel):
    rates: list[BOQRatePatch] = Field(max_length=5000)


@router.put("/{tender_id}/rates", response_model=BOQSummaryResponse)
async def update_boq_rates(tender_id: uuid.UUID, body: BOQRatesUpdateRequest, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """Save the user's own rates. A null rate clears it."""
    inputs, row, rules = await _load(db, tender_id, user)
    by_id = {it.id: it for it in inputs.boq}
    updated = 0
    for patch in body.rates:
        it = by_id.get(patch.item_id)
        if it is not None:
            it.quoted_rate = patch.quoted_rate
            updated += 1
    await db.commit()
    return {**_summary(inputs, row, rules), "updated": updated}


@router.put("/{tender_id}/pricing", response_model=BOQSummaryResponse)
async def update_pricing(tender_id: uuid.UUID, body: dict, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """Replace the pricing settings of this tender."""
    inputs, row, rules = await _load(db, tender_id, user, create=True)
    try:
        row.pricing_jsonb = clean_pricing(body)
    except (ValueError, AttributeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc) if isinstance(exc, ValueError) else "Check the values you entered.") from exc
    await db.commit()
    return _summary(inputs, row, rules)


@router.get("/{tender_id}/export")
async def export_boq_xlsx(tender_id: uuid.UUID, own_file: bool = True, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """
    With `own_file`, the BOQ Excel the user uploaded with their rates written in, when that is possible.
    Header X-Boq-File says which one came back: "original" | "converted" (an old .xls) | "new".
    """
    inputs, row, rules = await _load(db, tender_id, user)
    price = service.price_of(inputs, row, rules)
    ref = safe_name(inputs.tender.reference_no or str(tender_id)[:8], 30)
    filled = await service.fill_boq_file(inputs, price) if own_file else None
    if filled:
        ext, out = filled
        kind, name, content = ("converted" if out.converted else "original"), f"BOQ_{ref}_with_rates{ext}", out.content
    else:
        kind, name, content = "new", f"BOQ_{ref}.xlsx", await asyncio.to_thread(boq_export.new_workbook, inputs.tender, inputs.boq, price)
    return Response(content, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"', "X-Boq-File": kind})
