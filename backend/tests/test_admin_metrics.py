"""
BidBharo — Honest admin metrics (PLAN-5 A4): paying tenants from paid orders, stage counts from the ledger,
anonymous tenants excluded, minted/burned net of refunds, no invented AI margin. platform_metrics() is scoped to
this test's tenants because the shared test database holds many unrelated tenants.
"""
from __future__ import annotations

import uuid
from datetime import datetime

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.admin import platform_metrics
from app.core.database import get_session_factory
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.models import PaymentOrder, Tenant, User
from app.services import credits

app = create_app()
db_session = get_session_factory()


async def _tenant(balance: int = 0, plan_tier: str = "free", anonymous: bool = False, role: str = "owner"):
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Metric Infra", plan_tier=plan_tier, credit_balance=balance))
        await db.flush()
        db.add(User(id=user_id, tenant_id=tenant_id, is_anonymous=anonymous, role=role,
                    email=None if anonymous else f"m_{uuid.uuid4().hex[:8]}@example.in", email_verified=not anonymous,
                    password_hash=None if anonymous else hash_password("Password123!")))
        await db.commit()
    return tenant_id, create_access_token(user_id, tenant_id, role, is_anonymous=anonymous)


async def _paid_order(tenant_id, amount_inr: int = 499, mode: str = "razorpay", status: str = "paid"):
    async with db_session() as db:
        db.add(PaymentOrder(tenant_id=tenant_id, plan_id="growth_pack", plan_name="Growth",
                            order_id=f"order_{uuid.uuid4().hex[:14]}", receipt="r", amount_paise=amount_inr * 100,
                            amount_inr=amount_inr, credits_to_grant=500, mode=mode, status=status,
                            paid_at=datetime.utcnow() if status == "paid" else None))
        await db.commit()


async def _metrics(*tenant_ids) -> dict:
    async with db_session() as db:
        return await platform_metrics(db, list(tenant_ids))


@pytest.mark.asyncio
async def test_paying_tenants_counts_paid_orders_not_plan_tier():
    a, _ = await _tenant(plan_tier="growth_pack")
    b, _ = await _tenant()
    c, _ = await _tenant()
    await _paid_order(b)
    await _paid_order(c, mode="demo")
    m = await _metrics(a, b, c)
    assert m["paying_tenants"] == 1
    assert m["revenue_inr_incl_gst"] == 499
    assert m["revenue_30d_inr_incl_gst"] == 499


@pytest.mark.asyncio
async def test_stage_counts_use_ledger_not_status():
    t, _ = await _tenant(balance=200)
    tenders = [uuid.uuid4() for _ in range(3)]
    async with db_session() as db:
        await credits.charge(db, t, None, "read", tenders[0])        # daily free pass
        await credits.charge(db, t, None, "read", tenders[1])        # paid read
        await credits.charge(db, t, None, "eligibility", tenders[0])
        await credits.charge(db, t, None, "eligibility", tenders[1])
        await credits.charge(db, t, None, "bid_file", tenders[2])
        await credits.refund(db, t, tenders[1], "eligibility", "extraction failed")
        await db.commit()
    m = await _metrics(t)
    assert m["stage_counts"] == {"read": 2, "eligibility": 1, "bid_file": 1}
    assert m["credits_minted"] == 0                      # a refund is not minting
    assert m["credits_burned_net"] == 15 + 25 + 60       # debits minus the refunded 25


@pytest.mark.asyncio
async def test_anonymous_tenants_excluded_from_totals():
    real, _ = await _tenant()
    anon, _ = await _tenant(anonymous=True)
    m = await _metrics(real, anon)
    assert (m["tenants_total"], m["tenants_active"]) == (1, 1)


@pytest.mark.asyncio
async def test_metrics_endpoint_has_no_invented_numbers():
    _, token = await _tenant(role="admin")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/admin/metrics", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    body = r.json()
    for key in ("revenue_inr_incl_gst", "revenue_30d_inr_incl_gst", "paying_tenants", "tenants_total",
                "tenants_active", "stage_counts", "credits_minted", "credits_burned_net"):
        assert key in body
    assert "tokens_processed" not in r.text and "margin" not in r.text
