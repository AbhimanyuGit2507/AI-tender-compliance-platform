"""Payments: only captured money becomes credits, refunds and disputes take them back once, the annual pass gives
what it advertises, and unused credits expire oldest first after a warning."""
from __future__ import annotations

import hashlib
import hmac
import uuid
from datetime import datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select, update

from app.api.plans import _resolve_plan_pack
from app.core.config import get_settings
from app.models import CreditLedgerEntry, Notification, PaymentReversal, SubscriptionPlan, Tender
from app.services import credits as credits_svc
from tests.platform_helpers import WEBHOOK_SECRET, auth, buy, client, company, db_session, order, wallet, webhook

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _razorpay(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "razorpay_webhook_secret", WEBHOOK_SECRET)
    monkeypatch.setattr(s, "razorpay_key_id", "rzp_test_x")
    monkeypatch.setattr(s, "razorpay_key_secret", "key_secret_x")


def _payment_status(monkeypatch, status: str, amount: int = 49900):
    real_get = httpx.AsyncClient.get

    async def get(self, url, *a, **kw):
        if "api.razorpay.com" in str(url):
            return httpx.Response(200, json={"status": status, "amount": amount, "method": "upi"})
        return await real_get(self, url, *a, **kw)

    monkeypatch.setattr(httpx.AsyncClient, "get", get)


async def _verify(c, token, order_id, payment_id):
    sig = hmac.new(b"key_secret_x", f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
    return await c.post("/api/plans/razorpay/verify-payment", headers=auth(token), json={
        "razorpay_order_id": order_id, "razorpay_payment_id": payment_id, "razorpay_signature": sig})


# ── Only captured payments give credits ──

@pytest.mark.parametrize("status", ["authorized", "created", None])
async def test_a_payment_that_is_not_captured_gives_no_credits(monkeypatch, status):
    tenant_id, user_id, token = await company()
    order_id, payment_id = await order(tenant_id, user_id), f"pay_{uuid.uuid4().hex[:14]}"
    _payment_status(monkeypatch, status)
    async with client() as c:
        r = await _verify(c, token, order_id, payment_id)
        assert (r.status_code, r.json()["status"]) == (202, "pending")
        assert await wallet(tenant_id) == (0, 0)
        _payment_status(monkeypatch, "captured")
        r = await _verify(c, token, order_id, payment_id)
    assert r.status_code == 200 and r.json()["credits_added"] == 500
    assert await wallet(tenant_id) == (500, 500)


# ── Refunds and disputes ──

async def _reversal(ref) -> PaymentReversal:
    async with db_session() as db:
        return (await db.execute(select(PaymentReversal).where(PaymentReversal.provider_ref == ref))).scalar_one()


async def test_partial_refunds_take_credits_in_proportion_and_only_once():
    tenant_id, user_id, _ = await company()
    async with client() as c:
        _, pay = await buy(c, tenant_id, user_id)
        first = {"id": f"rfnd_{uuid.uuid4().hex[:12]}", "payment_id": pay, "amount": 9980}  # 20%
        for _ in range(3):
            assert (await webhook(c, "refund.processed", refund=first)).status_code == 200
        assert await wallet(tenant_id) == (400, 400)
        rest = {"id": f"rfnd_{uuid.uuid4().hex[:12]}", "payment_id": pay, "amount": 39920}
        await webhook(c, "refund.processed", refund=rest)
    assert await wallet(tenant_id) == (0, 0)


async def test_a_refund_that_only_started_changes_nothing():
    tenant_id, user_id, _ = await company()
    async with client() as c:
        _, pay = await buy(c, tenant_id, user_id)
        await webhook(c, "refund.created", refund={"id": f"rfnd_{uuid.uuid4().hex[:12]}", "payment_id": pay, "amount": 49900})
    assert await wallet(tenant_id) == (500, 500)


async def test_refund_after_credits_were_spent_stops_at_zero_and_records_what_is_owed():
    tenant_id, user_id, _ = await company()
    async with client() as c:
        _, pay = await buy(c, tenant_id, user_id)
        async with db_session() as db:
            await credits_svc.admin_adjust(db, tenant_id, user_id, -450, "used", "spend")
            await db.commit()
        ref = f"rfnd_{uuid.uuid4().hex[:12]}"
        await webhook(c, "refund.processed", refund={"id": ref, "payment_id": pay, "amount": 49900})
    assert await wallet(tenant_id) == (0, 0)
    row = await _reversal(ref)
    assert (row.credits_taken, row.credits_owed, row.status) == (50, 450, "applied")


async def test_a_dispute_holds_the_credits_and_a_won_dispute_returns_them_once():
    tenant_id, user_id, _ = await company()
    async with client() as c:
        _, pay = await buy(c, tenant_id, user_id)
        d = {"id": f"disp_{uuid.uuid4().hex[:12]}", "payment_id": pay, "amount": 49900, "amount_deducted": 0}
        await webhook(c, "payment.dispute.created", dispute=d)
        assert await wallet(tenant_id) == (0, 0)
        await webhook(c, "payment.dispute.won", dispute=d)
        await webhook(c, "payment.dispute.won", dispute=d)
        await webhook(c, "payment.dispute.created", dispute=d)  # delivered late
    assert await wallet(tenant_id) == (500, 500)
    assert (await _reversal(d["id"])).status == "restored"


async def test_a_lost_dispute_and_a_refund_of_the_same_payment_never_take_more_than_was_bought():
    tenant_id, user_id, _ = await company(credits=25)
    async with client() as c:
        _, pay = await buy(c, tenant_id, user_id)
        await webhook(c, "payment.dispute.lost", dispute={"id": f"disp_{uuid.uuid4().hex[:12]}", "payment_id": pay,
                                                          "amount": 49900, "amount_deducted": 49900})
        await webhook(c, "refund.processed", refund={"id": f"rfnd_{uuid.uuid4().hex[:12]}", "payment_id": pay, "amount": 49900})
    assert await wallet(tenant_id) == (25, 25)


async def test_a_refund_that_arrives_before_the_payment_event_is_applied_when_the_payment_is_credited():
    tenant_id, user_id, _ = await company()
    pay, ref = f"pay_{uuid.uuid4().hex[:14]}", f"rfnd_{uuid.uuid4().hex[:12]}"
    order_id = await order(tenant_id, user_id)
    async with client() as c:
        await webhook(c, "refund.processed", refund={"id": ref, "payment_id": pay, "amount": 49900})
        assert (await _reversal(ref)).status == "pending"
        await webhook(c, "payment.captured", payment={"id": pay, "order_id": order_id, "amount": 49900, "method": "upi"})
    assert await wallet(tenant_id) == (0, 0)
    assert (await _reversal(ref)).status == "applied"


# ── Annual pass ──

@pytest_asyncio.fixture
async def no_db_plans():
    async with db_session() as db:
        ids = (await db.execute(select(SubscriptionPlan.id).where(SubscriptionPlan.is_active.is_(True)))).scalars().all()
        await db.execute(update(SubscriptionPlan).values(is_active=False))
        await db.commit()
    yield
    async with db_session() as db:
        await db.execute(update(SubscriptionPlan).where(SubscriptionPlan.id.in_(ids)).values(is_active=True))
        await db.commit()


@pytest.mark.parametrize("plan_id", ["annual", "annual_alerts"])
async def test_the_annual_pass_can_be_bought_when_the_plans_table_is_empty(no_db_plans, plan_id):
    async with db_session() as db:
        pack = await _resolve_plan_pack(db, plan_id)
    assert (pack["plan_tier"], pack["price_inr"], pack["credits"], pack["validity_days"]) == ("annual_alerts", 4999.0, 500, 365)


async def _save_searches(c, token, n):
    codes = []
    for i in range(n):
        codes.append((await c.post("/api/alerts/searches", json={"name": f"s{i}", "filters": {"q": "road"}},
                                   headers=auth(token))).status_code)
    return codes


async def test_the_annual_pass_lifts_the_saved_search_limit_for_its_term_and_a_full_refund_ends_it():
    tenant_id, user_id, token = await company()
    async with client() as c:
        assert await _save_searches(c, token, 11) == [201] * 10 + [422]
        order_id, pay = await buy(c, tenant_id, user_id, plan_id="annual_alerts", amount_inr=4999)
        got = (await c.get("/api/plans/credits", headers=auth(token))).json()["annual_pass"]
        assert got["active"] is True
        assert datetime.fromisoformat(got["expires_at"].rstrip("Z")) > datetime.utcnow() + timedelta(days=364)
        assert await _save_searches(c, token, 3) == [201] * 3
        await webhook(c, "refund.processed", refund={"id": f"rfnd_{uuid.uuid4().hex[:12]}", "payment_id": pay, "amount": 499900})
        assert (await c.get("/api/plans/credits", headers=auth(token))).json()["annual_pass"]["active"] is False
        assert await _save_searches(c, token, 1) == [422]


async def test_renewing_the_annual_pass_early_adds_a_year_to_the_end():
    tenant_id, user_id, token = await company()
    async with client() as c:
        for _ in range(2):
            await buy(c, tenant_id, user_id, plan_id="annual_alerts", amount_inr=4999)
        got = (await c.get("/api/plans/credits", headers=auth(token))).json()["annual_pass"]
    assert datetime.fromisoformat(got["expires_at"].rstrip("Z")) > datetime.utcnow() + timedelta(days=728)


# ── Expiry ──

async def _age(tenant_id, days_left: int, payment_id=None):
    async with db_session() as db:
        q = update(CreditLedgerEntry).where(CreditLedgerEntry.tenant_id == tenant_id, CreditLedgerEntry.expires_at.is_not(None))
        if payment_id:
            q = q.where(CreditLedgerEntry.idempotency_key == f"rzp-{payment_id}")
        await db.execute(q.values(expires_at=datetime.utcnow() + timedelta(days=days_left, hours=1)))
        await db.commit()


async def _run_expiry(now=None):
    from app.services.credit_expiry import run_credit_expiry
    return await run_credit_expiry({"now": now.isoformat()} if now else None)


async def _warnings(tenant_id):
    async with db_session() as db:
        return (await db.execute(select(Notification.title).where(
            Notification.tenant_id == tenant_id, Notification.kind == "credit_expiry")
            .order_by(Notification.created_at))).scalars().all()


async def test_unused_credits_expire_oldest_first_after_two_warnings():
    tenant_id, user_id, token = await company(credits=25)
    async with client() as c:
        _, old = await buy(c, tenant_id, user_id, credits=100, amount_inr=199, plan_id="single_pack")
        await buy(c, tenant_id, user_id)
        await _age(tenant_id, 20, old)
        async with db_session() as db:  # 60 of the oldest 100 are used
            db.add(Tender(id=(tid := uuid.uuid4()), tenant_id=tenant_id, title="T", status="ready"))
            await db.flush()
            await credits_svc.charge(db, tenant_id, user_id, "bid_file", tid)
            await db.commit()
        assert (await c.get("/api/plans/credits", headers=auth(token))).json()["expiring_credits"] == 40
        await _run_expiry()
        await _run_expiry()
        assert len(await _warnings(tenant_id)) == 1
        await _run_expiry(datetime.utcnow() + timedelta(days=14))
        titles = await _warnings(tenant_id)
        assert len(titles) == 2 and all("40 credits" in t for t in titles)
        assert await wallet(tenant_id) == (565, 565)
        await _run_expiry(datetime.utcnow() + timedelta(days=22))
        await _run_expiry(datetime.utcnow() + timedelta(days=22))
        assert await wallet(tenant_id) == (525, 525)
        items = (await c.get("/api/plans/credits/ledger", headers=auth(token))).json()["items"]
    assert (items[0]["operation_type"], items[0]["delta"], items[0]["kind"]) == ("credit_expiry", -40, "expiry")


async def test_welcome_and_given_credits_last_a_year_like_bought_ones():
    for op, amount in (("signup_bonus", 25), ("admin_grant", 300)):
        tenant_id, user_id, token = await company(credits=amount, op=op)

        async def given(days_ago: int) -> None:
            async with db_session() as db:
                await db.execute(update(CreditLedgerEntry).where(CreditLedgerEntry.tenant_id == tenant_id)
                                 .values(created_at=datetime.utcnow() - timedelta(days=days_ago)))
                await db.commit()
        async with client() as c:
            until = (await c.get("/api/plans/credits", headers=auth(token))).json()["expires_at"]
        assert (datetime.fromisoformat(until.rstrip("Z")) - datetime.utcnow()).days in (364, 365)
        await given(300)
        await _run_expiry()
        assert await _warnings(tenant_id) == []
        await given(340)
        await _run_expiry()
        warning, = await _warnings(tenant_id)
        assert warning.startswith(f"{amount} credits expire on")
        await _run_expiry(datetime.utcnow() + timedelta(days=24))
        assert await wallet(tenant_id) == (amount, amount)
        await _run_expiry(datetime.utcnow() + timedelta(days=26))
        assert await wallet(tenant_id) == (0, 0)


async def test_credits_never_expire_without_seven_days_notice():
    """A pack that ran out before warnings existed (or while the server slept) still gets its week."""
    tenant_id, user_id, _ = await company()
    async with client() as c:
        await buy(c, tenant_id, user_id)
    await _age(tenant_id, -40)
    await _run_expiry()
    assert await wallet(tenant_id) == (500, 500)
    assert len(await _warnings(tenant_id)) == 1
    async with db_session() as db:
        await db.execute(update(Notification).where(Notification.tenant_id == tenant_id)
                         .values(created_at=datetime.utcnow() - timedelta(days=8)))
        await db.commit()
    await _run_expiry()
    assert await wallet(tenant_id) == (0, 0)


async def test_a_refunded_charge_goes_back_to_the_pack_it_came_from():
    tenant_id, user_id, _ = await company()
    async with client() as c:
        await buy(c, tenant_id, user_id)
    async with db_session() as db:
        db.add(Tender(id=(tid := uuid.uuid4()), tenant_id=tenant_id, title="T", status="ready"))
        await db.flush()
        await credits_svc.charge(db, tenant_id, user_id, "bid_file", tid)
        await credits_svc.refund(db, tenant_id, tid, "bid_file", "failed")
        await db.commit()
        lots = await credits_svc.open_lots(db, tenant_id)
    assert [(lot.remaining, lot.expires_at is not None) for lot in lots] == [(500, True)]
