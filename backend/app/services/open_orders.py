"""
Orders that Razorpay may have been paid for but that we never heard about: the window was closed, the bank was slow, or the
webhook did not arrive. We ask Razorpay and credit what was captured; settle_purchase credits a payment only once.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import httpx
import structlog
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import get_settings
from app.models import Job, PaymentOrder
from app.services import credits as credits_svc
from app.services.audit_service import log_audit_event
from app.services.email.receipts import send_receipt_once

logger = structlog.get_logger(__name__)

KIND = "open_orders"
EVERY_MINUTES = 10
FRESH = timedelta(hours=3)     # asked every ten minutes, then once a day
LOOK_BACK = timedelta(days=7)


def _open(since: datetime):
    # "failed" is one attempt: Razorpay lets the customer pay the same order again.
    return (PaymentOrder.mode == "razorpay", PaymentOrder.status.in_(("created", "failed")), PaymentOrder.created_at >= since)


async def queue_check(db, now: datetime | None = None) -> None:
    """From the scheduler, once a minute: one job per ten minutes, and only while there is an order to ask about."""
    now = now or datetime.utcnow()
    known = or_(PaymentOrder.created_at >= now - FRESH, PaymentOrder.payment_id.is_not(None))
    if not (await db.execute(select(PaymentOrder.id).where(*_open(now - LOOK_BACK), known).limit(1))).first():
        return
    await db.execute(pg_insert(Job).values(
        id=uuid.uuid4(), kind=KIND, payload={}, dedupe_key=f"{now:%Y%m%d%H}{now.minute // EVERY_MINUTES}", status="queued",
        attempts=0, max_attempts=2).on_conflict_do_nothing(constraint="uq_jobs_kind_dedupe"))


async def _captured(client: httpx.AsyncClient, order_id: str) -> dict | None:
    s = get_settings()
    res = await client.get(f"https://api.razorpay.com/v1/orders/{order_id}/payments",
                           auth=(s.razorpay_key_id.strip(), s.razorpay_key_secret.strip()))
    if res.status_code != 200:
        logger.warning("open_order_not_checked", order_id=order_id, status=res.status_code)
        return None
    return next((p for p in res.json().get("items") or [] if p.get("status") == "captured" and p.get("id")), None)


async def settle_open_orders(tenant_id: uuid.UUID | None = None, days: int = 7) -> int:
    """Credit every open order Razorpay has the money for. Returns how many."""
    from app.services.jobs import _session
    s = get_settings()
    if not (s.razorpay_key_id.strip() and s.razorpay_key_secret.strip()):
        return 0
    async with _session() as db:
        where = [*_open(datetime.utcnow() - timedelta(days=days)), *([PaymentOrder.tenant_id == tenant_id] if tenant_id else [])]
        ids = (await db.execute(select(PaymentOrder.order_id).where(*where).order_by(PaymentOrder.created_at.desc()).limit(200))).scalars().all()
    done = 0
    async with httpx.AsyncClient(timeout=10.0) as client:
        for order_id in ids:
            try:
                payment = await _captured(client, order_id)
                done += bool(payment) and await _settle(order_id, payment)
            except Exception as exc:
                logger.warning("open_order_check_failed", order_id=order_id, error=str(exc)[:200])
    return done


async def _settle(order_id: str, payment: dict) -> bool:
    from app.services.jobs import _session
    async with _session() as db:
        order = (await db.execute(select(PaymentOrder).where(PaymentOrder.order_id == order_id).with_for_update())).scalar_one()
        if int(payment.get("amount") or 0) < order.amount_paise:
            logger.error("open_order_underpaid", order_id=order_id, paid=payment.get("amount"), expected=order.amount_paise)
            return False
        settled = await credits_svc.settle_purchase(db, order, payment["id"], payment.get("method"), "razorpay_webhook")
        if settled is None:
            return False
        await log_audit_event(action="payments.open_order_settled", tenant_id=order.tenant_id, resource_type="credit_ledger",
                              resource_id=str(settled.ledger_id), details={
                                  "razorpay_order_id": order_id, "razorpay_payment_id": payment["id"],
                                  "credits_added": order.credits_to_grant}, db=db)
        await db.commit()
        logger.info("open_order_settled", order_id=order_id)
        await send_receipt_once(db, order)
        return True
