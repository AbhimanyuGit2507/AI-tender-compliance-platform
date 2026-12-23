"""BidBharo — The consultant's desk: every company one person works in, side by side. Reads only; nothing is charged."""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deadlines import closing_iso, now_india, still_open
from app.models import CompanyDocument, CreditLedgerEntry, Tender
from app.services import emd_recovery
from app.services.memberships import companies_of
from app.services.scheduler import today_ist

OPEN_STAGES = ("new", "reviewing", "preparing")
DEADLINE_DAYS = 14
EXPIRY_DAYS = 30
MAX_LISTED = 20  # per company and list; the counts are complete


async def deadlines(db: AsyncSession, tenant_ids, days: int) -> dict[uuid.UUID, list[dict[str, Any]]]:
    out: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
    for t in (await db.execute(select(Tender).where(
            Tender.tenant_id.in_(tenant_ids), Tender.bid_stage.in_(OPEN_STAGES), still_open(Tender.closing_at),
            Tender.closing_at <= now_india() + timedelta(days=days)).order_by(Tender.closing_at))).scalars():
        out[t.tenant_id].append({"tender_id": str(t.id), "title": t.title, "closing_at": closing_iso(t.closing_at),
                                 "days_left": (t.closing_at.date() - today_ist()).days, "bid_stage": t.bid_stage})
    return out


async def expiring_papers(db: AsyncSession, tenant_ids, days: int) -> dict[uuid.UUID, list[dict[str, Any]]]:
    """Company papers that expire within `days`, or already have."""
    out: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
    for d in (await db.execute(select(CompanyDocument).where(
            CompanyDocument.tenant_id.in_(tenant_ids), CompanyDocument.expiry_date.is_not(None),
            CompanyDocument.expiry_date <= datetime.utcnow() + timedelta(days=days))
            .order_by(CompanyDocument.expiry_date))).scalars():
        out[d.tenant_id].append({"document_id": str(d.id), "name": d.filename or d.doc_type,
                                 "expires_on": d.expiry_date.date().isoformat(),
                                 "days_left": (d.expiry_date.date() - today_ist()).days})
    return out


async def _verdicts(db: AsyncSession, tenant_ids) -> dict[uuid.UUID, list[dict[str, Any]]]:
    """Eligibility verdicts of open tenders whose eligibility check is paid (the paywall holds here too)."""
    paid = select(CreditLedgerEntry.tender_id).where(
        CreditLedgerEntry.tenant_id == Tender.tenant_id, CreditLedgerEntry.tender_id == Tender.id,
        CreditLedgerEntry.idempotency_key.like("debit:%:stage2_eligibility"))
    verdict = Tender.summary_jsonb["eligibility_verdict"].astext
    out: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
    for t, v in (await db.execute(select(Tender, verdict).where(
            Tender.tenant_id.in_(tenant_ids), Tender.bid_stage.in_(OPEN_STAGES), verdict.is_not(None), paid.exists())
            .order_by(Tender.closing_at.asc().nulls_last()))).all():
        out[t.tenant_id].append({"tender_id": str(t.id), "title": t.title, "verdict": v,
                                 "closing_at": closing_iso(t.closing_at)})
    return out


async def desk(db: AsyncSession, user_id) -> dict[str, Any]:
    companies = await companies_of(db, user_id)
    ids = [t.id for t, _ in companies]
    open_counts = dict((await db.execute(select(Tender.tenant_id, func.count()).where(
        Tender.tenant_id.in_(ids), Tender.bid_stage.in_(OPEN_STAGES)).group_by(Tender.tenant_id))).all())
    due, papers = await deadlines(db, ids, DEADLINE_DAYS), await expiring_papers(db, ids, EXPIRY_DAYS)
    verdicts, stuck = await _verdicts(db, ids), await emd_recovery.stuck_by_company(db, ids)
    rows = [{
        "tenant_id": str(t.id), "name": t.name, "role": role, "credits": int(t.credit_balance),
        "open_tenders": int(open_counts.get(t.id, 0)),
        "deadlines_count": len(due[t.id]), "deadlines": due[t.id][:MAX_LISTED],
        "verdicts": verdicts[t.id][:MAX_LISTED],
        "expiring_documents_count": len(papers[t.id]), "expiring_documents": papers[t.id][:MAX_LISTED],
        "emd_stuck": {**stuck[t.id], "items": stuck[t.id]["items"][:MAX_LISTED]},
    } for t, role in companies]
    return {
        "totals": {
            "companies": len(rows), "open_tenders": sum(r["open_tenders"] for r in rows),
            "deadlines_14d": sum(r["deadlines_count"] for r in rows),
            "expiring_documents": sum(r["expiring_documents_count"] for r in rows),
            "emd_stuck_inr": sum(r["emd_stuck"]["total_inr"] for r in rows),
        },
        "companies": rows,
    }
