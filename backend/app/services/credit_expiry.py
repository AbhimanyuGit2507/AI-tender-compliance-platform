"""
BidBharo — No credit lasts longer than a year: bought, welcome or given by an admin (credit_lots.CREDIT_DAYS).

Each top-up gets a warning when 30 and when 7 days are left (in-app; the daily reminder email carries it too). What
is still unused is removed only after its date AND at least 7 days after the first warning, so a pack that ran out
while no warning could be sent still gets its week. Runs at the start of the daily reminders job; safe to repeat.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import func, select

from app.models import CreditLedgerEntry, Notification
from app.services import credits as credits_svc
from app.services.credit_lots import CREDIT_DAYS
from app.services.scheduler import ist_date

logger = structlog.get_logger(__name__)

WARN_DAYS = (30, 7)
NOTICE = timedelta(days=7)


def _credits(n: int) -> str:
    return f"{n:,} credit{'' if n == 1 else 's'}"


async def _warn_or_expire(db, tenant_id, now: datetime) -> int:
    expired = 0
    for lot in await credits_svc.open_lots(db, tenant_id):
        if lot.expires_at > now + timedelta(days=WARN_DAYS[0]):
            continue
        first_warning = (await db.execute(select(func.min(Notification.created_at)).where(
            Notification.tenant_id == tenant_id, Notification.dedupe_key.like(f"credit-exp:{lot.id}:%")))).scalar_one()
        if lot.expires_at <= now and first_warning and first_warning + NOTICE <= now:
            expired += await credits_svc.expire_lot(db, tenant_id, lot.id)
            continue
        ends = max(lot.expires_at, (first_warning or now) + NOTICE)
        threshold = min(d for d in WARN_DAYS if ends <= now + timedelta(days=d, hours=1))
        await credits_svc.notify(
            db, tenant_id, "credit_expiry", f"{_credits(lot.remaining)} expire on {ist_date(ends):%d %b %Y}",
            "Credits last one year. The ones that expire first are always used first.",
            "/billing", f"credit-exp:{lot.id}:{threshold}")
    return expired


async def run_credit_expiry(payload: dict[str, Any] | None = None, ctx=None) -> dict[str, int]:
    from app.services.jobs import _session

    now = datetime.fromisoformat(payload["now"]) if payload and payload.get("now") else datetime.utcnow()
    async with _session() as db:
        tenant_ids = (await db.execute(select(CreditLedgerEntry.tenant_id).distinct().where(
            CreditLedgerEntry.credits_delta > 0,
            func.coalesce(CreditLedgerEntry.expires_at, CreditLedgerEntry.created_at + timedelta(days=CREDIT_DAYS))
            <= now + timedelta(days=WARN_DAYS[0])))).scalars().all()
    expired = 0
    for tenant_id in tenant_ids:
        try:
            async with _session() as db:
                expired += await _warn_or_expire(db, tenant_id, now)
                await db.commit()
        except Exception as exc:  # one company's failure must not stop the others
            logger.error("credit_expiry_failed", tenant_id=str(tenant_id), error=str(exc)[:300])
    logger.info("credit_expiry_done", tenants=len(tenant_ids), expired=expired)
    return {"tenants": len(tenant_ids), "expired": expired}
