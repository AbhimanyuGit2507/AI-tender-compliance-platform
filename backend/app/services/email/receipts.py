"""
Payment receipt sent exactly once per Razorpay order, whichever path settles it first (verify or webhook).

A marker row in email_logs (template_type='payment_invoice', related_id=order_id) is unique
(`uq_email_logs_receipt_order`); only the request that inserts it sends the email, and the send updates that row.
"""
from __future__ import annotations

import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import EmailLog, PaymentOrder, Tenant, User
from app.services.memberships import works_in

logger = structlog.get_logger(__name__)

RECEIPT_TEMPLATE = "payment_invoice"


async def _recipient(db: AsyncSession, order: PaymentOrder) -> str | None:
    if order.user_id:
        email = (await db.execute(select(User.email).where(User.id == order.user_id))).scalar_one_or_none()
        if email:
            return email
    return (await db.execute(
        select(User.email).where(works_in(order.tenant_id), User.email.is_not(None),
                                 User.is_anonymous.is_(False)).order_by(User.created_at).limit(1)
    )).scalar_one_or_none()


async def send_receipt_once(db: AsyncSession, order: PaymentOrder) -> bool:
    """
    Call after the payment itself is committed. Commits the marker, then sends. Returns False when a receipt
    for this order was already claimed (or there is no one to send it to). A send failure leaves the marker
    with status 'failed' for the admin email log; it is not retried here.
    """
    if order.status != "paid":
        return False
    to_email = await _recipient(db, order)
    if not to_email:
        return False
    try:
        async with db.begin_nested():
            db.add(EmailLog(tenant_id=order.tenant_id, recipient_email=to_email.strip().lower(),
                            subject=f"Receipt {order.invoice_no or order.order_id}", template_type=RECEIPT_TEMPLATE,
                            status="queued", related_id=order.order_id))
            await db.flush()
    except IntegrityError:
        return False
    await db.commit()

    from app.services.email_service import get_email_service

    company = (await db.execute(select(Tenant.name).where(Tenant.id == order.tenant_id))).scalar_one_or_none()
    try:
        await get_email_service().send_payment_success_invoice(
            to_email=to_email, company_name=company or "", plan_name=order.plan_name,
            credits_added=int(order.credits_to_grant), amount_inr=float(order.amount_inr),
            payment_id=order.payment_id or "", order_id=order.order_id, invoice_no=order.invoice_no or "",
            tenant_id=order.tenant_id, related_id=order.order_id,
        )
    except Exception as exc:
        logger.warning("payment_receipt_send_failed", order_id=order.order_id, error=str(exc))
    return True
