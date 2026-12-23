"""Shared set-up for the platform tests: companies, people, signed Razorpay calls. Real local Postgres."""
from __future__ import annotations

import hashlib
import hmac
import json
import uuid

from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.database import get_session_factory
from app.core.security import create_access_token
from app.main import create_app
from app.models import CreditLedgerEntry, PaymentOrder, Tenant, TenantMembership, User

app = create_app()
db_session = get_session_factory()
WEBHOOK_SECRET = "whsec_platform"


def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def company(credits: int = 0, op: str = "signup_bonus", email: str | None = None, role: str = "owner",
                  name: str = "Asha Infra", verified: bool = True):
    """(tenant_id, user_id, token) of a new company with its owner. `role` is the platform role (users.role)."""
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name=name, credit_balance=credits))
        await db.flush()
        if credits:
            db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type=op, credits_delta=credits,
                                     idempotency_key=f"seed:{tenant_id}"))
        db.add(User(id=user_id, tenant_id=tenant_id, role=role, email_verified=verified, display_name="Asha",
                    email=email or f"plat_{uuid.uuid4().hex[:10]}@example.in"))
        await db.commit()
    return tenant_id, user_id, create_access_token(user_id, tenant_id, role)


async def join(user_id, tenant_id, role: str) -> str:
    """Make an existing user a member of another company; returns a token for that company."""
    async with db_session() as db:
        db.add(TenantMembership(user_id=user_id, tenant_id=tenant_id, role=role))
        await db.commit()
    return create_access_token(user_id, tenant_id, role)


async def wallet(tenant_id) -> tuple[int, int]:
    """(balance, sum of the ledger): these must always be equal."""
    async with db_session() as db:
        bal = (await db.execute(select(Tenant.credit_balance).where(Tenant.id == tenant_id))).scalar_one()
        total = (await db.execute(select(func.coalesce(func.sum(CreditLedgerEntry.credits_delta), 0))
                                  .where(CreditLedgerEntry.tenant_id == tenant_id))).scalar_one()
    return int(bal), int(total)


async def order(tenant_id, user_id, credits: int = 500, amount_inr: int = 499, plan_id: str = "growth_pack") -> str:
    order_id = f"order_{uuid.uuid4().hex[:14]}"
    async with db_session() as db:
        db.add(PaymentOrder(tenant_id=tenant_id, user_id=user_id, plan_id=plan_id, plan_name=plan_id,
                            order_id=order_id, receipt="rcpt_t", amount_paise=amount_inr * 100, amount_inr=amount_inr,
                            credits_to_grant=credits, mode="razorpay", status="created"))
        await db.commit()
    return order_id


async def webhook(c: AsyncClient, event: str, **entities):
    """POST one signed Razorpay event: webhook(c, "refund.processed", refund={...}, payment={...})."""
    body = json.dumps({"event": event, "payload": {k: {"entity": v} for k, v in entities.items()}}).encode()
    sig = hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return await c.post("/api/plans/razorpay/webhook", content=body,
                        headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"})


async def buy(c: AsyncClient, tenant_id, user_id, **kw) -> tuple[str, str]:
    """A captured purchase through the webhook. Returns (order_id, payment_id)."""
    order_id = await order(tenant_id, user_id, **kw)
    payment_id = f"pay_{uuid.uuid4().hex[:14]}"
    amount = kw.get("amount_inr", 499) * 100
    r = await webhook(c, "payment.captured",
                      payment={"id": payment_id, "order_id": order_id, "amount": amount, "method": "upi"})
    assert r.status_code == 200, r.text
    return order_id, payment_id
