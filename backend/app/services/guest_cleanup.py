"""BidBharo — Daily removal of guest sessions that were never used."""
from __future__ import annotations

from datetime import datetime, timedelta

import structlog
from sqlalchemy import delete, select

from app.models import CreditLedgerEntry, Tenant, Tender, User

logger = structlog.get_logger(__name__)

KEEP_DAYS = 8  # longer than a guest's token lives, so nobody loses a session they could still use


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
