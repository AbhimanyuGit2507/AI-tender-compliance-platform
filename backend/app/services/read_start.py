"""Starting the full read of a tender whose files are stored: on request, and for a tender a visitor brings into an account."""
from __future__ import annotations

from datetime import datetime

import structlog
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tender, TenderDocument
from app.services import credits, progress
from app.services import jobs

logger = structlog.get_logger(__name__)
UNREAD = "trial"  # brought in from the free read without an account: only a preview exists


async def queue(db: AsyncSession, tender: Tender, docs: list[TenderDocument], *, in_language: bool) -> list[str]:
    """One job per file, of a read already paid for. A file whose job still waits or runs is not queued twice. The caller commits."""
    tender.status = "pending"
    tender.summary_jsonb = {k: v for k, v in (tender.summary_jsonb or {}).items() if k != "credits_refunded"} or None  # of the last read
    progress.end("read", tender.id)  # a new read has its own clock
    for d in docs:
        await jobs.enqueue(db, jobs.KIND_INGEST_DOCUMENT, {
            "tenant_id": str(tender.tenant_id), "tender_id": str(tender.id), "doc_id": str(d.id), "storage_key": d.storage_key,
            "filename": d.filename, "doc_category": d.doc_category, "is_corrigendum": d.is_corrigendum,
            **({"language": True} if in_language else {}),
        }, dedupe_key=str(d.id))
    return [str(d.id) for d in docs]


def keep_preview(tender: Tender) -> None:
    """The dates and amounts the visitor already saw, until the full read replaces them."""
    facts = (tender.summary_jsonb or {}).get("facts") or {}
    tender.authority = tender.authority or facts.get("authority")
    tender.reference_no = tender.reference_no or (str(facts["tender_ref"])[:255] if facts.get("tender_ref") else None)
    at = facts.get("closing_at") or facts.get("closing_date")
    try:
        tender.closing_at = tender.closing_at or (datetime.fromisoformat(at).replace(tzinfo=None) if at else None)
    except (TypeError, ValueError):
        pass
    for column, key in (("estimated_value_inr", "estimated_value"), ("emd_inr", "emd_amount")):
        if getattr(tender, column) is None and isinstance(facts.get(key), (int, float)):
            setattr(tender, column, facts[key])


async def start_if_free(db: AsyncSession, tender: Tender, user_id) -> bool:
    """
    Start the full read with today's free one. Never spends credits: without a free read the tender waits, and its page
    offers the read with its price. The caller commits.
    """
    docs = list((await db.execute(select(TenderDocument).where(TenderDocument.tender_id == tender.id))).scalars())
    if tender.status != UNREAD or not docs:
        return False
    try:
        async with db.begin_nested():
            await credits.lock_tenant(db, tender.tenant_id)
            if not await credits.daily_free_available(db, tender.tenant_id):
                return False
            if (await credits.charge(db, tender.tenant_id, user_id, "read", tender.id)).cost:
                raise HTTPException(status_code=402, detail="no free read")  # taken a moment ago: undo the charge
            await queue(db, tender, docs, in_language=False)
        return True
    except HTTPException as exc:  # also someone who may only view this company
        logger.info("guest_tender_not_started", tender_id=str(tender.id), status=exc.status_code)
        return False
