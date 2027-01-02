"""
BidBharo — Daily clean-up: free-trial uploads nobody claimed, guests with nothing in them, finished background jobs and
our copies of portal tenders nobody bought.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import structlog
from sqlalchemy import delete, func, select

from app.models import CreditLedgerEntry, FeedTender, Job, Tenant, Tender, User
from app.services.storage import get_storage_backend
from app.services.tender_delete import delete_with_files

logger = structlog.get_logger(__name__)

UPLOAD_DAYS = 30  # the privacy page states this
COPY_DAYS = 60  # since the listing was last read from the feed; opening the tender later reads it again
JOB_DAYS = {"done": 30, "failed": 90}
KEEP_DAYS = 8  # longer than a guest's token lives, so nobody loses a session they could still use


async def remove_unclaimed_uploads(limit: int = 500) -> int:
    """
    Free-trial tenders older than UPLOAD_DAYS that still sit with a guest. Signing up moves the tender to the new company,
    so what is left here was never claimed. A company with a registered person or any credit entry is never touched.
    """
    from app.services.jobs import _session

    unclaimed = select(Tender.id).where(
        Tender.status == "trial",
        Tender.created_at < datetime.utcnow() - timedelta(days=UPLOAD_DAYS),
        select(User.id).where(User.tenant_id == Tender.tenant_id, User.is_anonymous.is_(True)).exists(),
        ~select(User.id).where(User.tenant_id == Tender.tenant_id, User.is_anonymous.is_(False)).exists(),
        ~select(CreditLedgerEntry.id).where(CreditLedgerEntry.tenant_id == Tender.tenant_id).exists(),
    ).limit(limit)
    async with _session() as db:
        ids = list((await db.execute(unclaimed)).scalars())
    removed = 0
    for tender_id in ids:
        try:
            async with _session() as db:
                # Locked and read again: it may have been claimed a moment ago.
                tender = (await db.execute(select(Tender).where(Tender.id == tender_id, Tender.id.in_(unclaimed.limit(None))).with_for_update())).scalar_one_or_none()
                if tender is not None:
                    await delete_with_files(db, tender)
                    removed += 1
        except Exception as exc:
            logger.error("guest_upload_not_removed", tender_id=str(tender_id), error=str(exc)[:200])
    logger.info("guest_uploads_removed", count=removed)
    return removed


async def remove_empty_guests(limit: int = 5000) -> int:
    """Guest companies older than KEEP_DAYS with no tender, no ledger entry and no registered person."""
    from app.services.jobs import _session

    empty = (
        select(Tenant.id).where(
            Tenant.created_at < datetime.utcnow() - timedelta(days=KEEP_DAYS),
            select(User.id).where(User.tenant_id == Tenant.id, User.is_anonymous.is_(True)).exists(),
            ~select(User.id).where(User.tenant_id == Tenant.id, User.is_anonymous.is_(False)).exists(),
            ~select(Tender.id).where(Tender.tenant_id == Tenant.id).exists(),
            ~select(CreditLedgerEntry.id).where(CreditLedgerEntry.tenant_id == Tenant.id).exists(),
        ).limit(limit)
    )
    async with _session() as db:
        ids = list((await db.execute(empty)).scalars())
        if ids:
            await db.execute(delete(User).where(User.tenant_id.in_(ids)))
            await db.execute(delete(Tenant).where(Tenant.id.in_(ids)))
            await db.commit()
    logger.info("empty_guests_removed", count=len(ids))
    return len(ids)


async def remove_old_work(limit: int = 500) -> int:
    """
    Jobs that ended long ago, and our copy (listing and files) of portal tenders not looked at for COPY_DAYS. The copy
    stays for ever when a company bought the documents or brought the tender in: the portal may have taken it down.
    Returns how many tenders went.
    """
    from app.services.account_close import forget_old_codes
    from app.services.jobs import _session

    async with _session() as db:
        for status, days in JOB_DAYS.items():
            await db.execute(delete(Job).where(Job.status == status, Job.updated_at < func.now() - timedelta(days=days)))
        await forget_old_codes(db)
        await db.commit()
        old = (await db.execute(select(FeedTender.irn, FeedTender.payload).where(
            FeedTender.fetched_at < datetime.utcnow() - timedelta(days=COPY_DAYS),
            ~select(CreditLedgerEntry.id).where(CreditLedgerEntry.operation_type == "documents_unlock", CreditLedgerEntry.model_id == FeedTender.irn).exists(),
            ~select(Tender.id).where(Tender.summary_jsonb["itr_irn"].astext == FeedTender.irn).exists(),
        ).order_by(FeedTender.fetched_at).limit(limit))).all()
    storage, removed = get_storage_backend(), 0
    for irn, payload in old:
        try:
            for doc in (payload or {}).get("documents") or []:
                if doc.get("id") is not None:
                    await storage.delete(f"itr-cache/{irn}/{doc['id']}")
            async with _session() as db:
                await db.execute(delete(FeedTender).where(FeedTender.irn == irn))
                await db.commit()
            removed += 1
        except Exception as exc:  # its row stays, so it is tried again tomorrow
            logger.error("tender_copy_not_removed", irn=irn, error=str(exc)[:200])
    logger.info("tender_copies_removed", count=removed)
    return removed
