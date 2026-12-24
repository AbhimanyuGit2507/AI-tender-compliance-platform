"""
BidBharo — Payment and pack hardening (PLAN-5 A5): /consume removed, demo checkout only in development,
webhook errors are retried by Razorpay (500) and credit exactly once, verify stays pending when Razorpay cannot
be reached, honest invoices and packs, masked OTPs in admin email logs, signup bonus only after verification.
Real local Postgres; Razorpay is never called (httpx is mocked); Brevo runs in dev fallback.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import uuid

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.api import plans as plans_api
from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.models import CreditLedgerEntry, EmailLog, PaymentOrder, SubscriptionPlan, Tenant, User
from app.services.email_service import get_email_service

app = create_app()
db_session = get_session_factory()


@pytest.fixture(autouse=True)
def _no_brevo(monkeypatch):
    monkeypatch.setattr(get_settings(), "brevo_api_key", "")


async def _user(balance: int = 0, role: str = "owner") -> tuple[uuid.UUID, uuid.UUID, str]:
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Pay Infra", plan_tier="free", credit_balance=balance))
        await db.flush()
        if balance:
            db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type="signup_bonus", credits_delta=balance))
        db.add(User(id=user_id, tenant_id=tenant_id, role=role, email=f"pay_{uuid.uuid4().hex[:8]}@example.in",
                    email_verified=True, password_hash=hash_password("Password123!")))
        await db.commit()
    return tenant_id, user_id, create_access_token(user_id, tenant_id, role)


async def _order(tenant_id, user_id, mode: str = "razorpay", credits: int = 100, amount_inr: int = 199) -> str:
    order_id = f"order_{'demo_' if mode == 'demo' else ''}{uuid.uuid4().hex[:14]}"
    async with db_session() as db:
        db.add(PaymentOrder(tenant_id=tenant_id, user_id=user_id, plan_id="single_pack", plan_name="Single",
                            order_id=order_id, receipt="rcpt_t", amount_paise=amount_inr * 100,
                            amount_inr=amount_inr, credits_to_grant=credits, mode=mode, status="created"))
        await db.commit()
    return order_id


async def _ledger(tenant_id) -> tuple[int, int, int]:
    async with db_session() as db:
        bal = (await db.execute(select(Tenant.credit_balance).where(Tenant.id == tenant_id))).scalar_one()
        total, n = (await db.execute(select(func.coalesce(func.sum(CreditLedgerEntry.credits_delta), 0),
                                            func.count()).where(CreditLedgerEntry.tenant_id == tenant_id))).one()
    return int(bal), int(total), int(n)


def _client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _webhook_body(order_id: str, payment_id: str, amount_paise: int) -> bytes:
    return json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {
        "id": payment_id, "order_id": order_id, "amount": amount_paise, "method": "upi"}}}}).encode()


def _sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


@pytest.mark.asyncio
async def test_consume_endpoint_removed():
    _, _, token = await _user(100)
    async with _client() as c:
        r = await c.post("/api/plans/consume", json={"stage": "read"}, headers=_auth(token))
    assert r.status_code == 410
    assert r.json()["detail"]["code"] == "endpoint_removed"


@pytest.mark.asyncio
@pytest.mark.parametrize("app_env,allow", [("staging", True), ("production", True), ("development", False)])
async def test_demo_checkout_refused_outside_development(monkeypatch, app_env, allow):
    s = get_settings()
    monkeypatch.setattr(s, "app_env", app_env)
    monkeypatch.setattr(s, "allow_demo_checkout", allow)
    monkeypatch.setattr(s, "razorpay_key_id", "")
    monkeypatch.setattr(s, "razorpay_key_secret", "")
    tenant_id, user_id, token = await _user()
    order_id = await _order(tenant_id, user_id, mode="demo")
    async with _client() as c:
        created = await c.post("/api/plans/razorpay/create-order", json={"plan_id": "single_pack"}, headers=_auth(token))
        verified = await c.post("/api/plans/razorpay/verify-payment", headers=_auth(token), json={
            "razorpay_order_id": order_id, "razorpay_payment_id": f"pay_demo_{uuid.uuid4().hex[:8]}",
            "razorpay_signature": "demo"})
    assert created.status_code in (403, 503)
    assert verified.status_code == 403
    assert await _ledger(tenant_id) == (0, 0, 0)


@pytest.mark.asyncio
async def test_demo_checkout_works_in_development_when_allowed(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "app_env", "development")
    monkeypatch.setattr(s, "allow_demo_checkout", True)
    monkeypatch.setattr(s, "razorpay_key_id", "")
    monkeypatch.setattr(s, "razorpay_key_secret", "")
    tenant_id, _, token = await _user()
    async with _client() as c:
        created = await c.post("/api/plans/razorpay/create-order", json={"plan_id": "single_pack"}, headers=_auth(token))
        assert created.status_code == 200, created.text
        assert created.json()["validity_days"] == 365
        verified = await c.post("/api/plans/razorpay/verify-payment", headers=_auth(token), json={
            "razorpay_order_id": created.json()["order_id"], "razorpay_payment_id": f"pay_demo_{uuid.uuid4().hex[:8]}",
            "razorpay_signature": "demo"})
    assert verified.status_code == 200
    credits = created.json()["credits"]
    assert await _ledger(tenant_id) == (credits, credits, 1)


@pytest.mark.asyncio
async def test_webhook_returns_500_on_processing_error_and_retry_credits_once(monkeypatch):
    secret = "whsec_test_hardening"
    s = get_settings()
    monkeypatch.setattr(s, "razorpay_webhook_secret", secret)
    monkeypatch.setattr(s, "razorpay_key_id", "rzp_test_x")
    monkeypatch.setattr(s, "razorpay_key_secret", "key_secret_x")
    tenant_id, user_id, token = await _user()
    order_id = await _order(tenant_id, user_id, credits=100, amount_inr=199)
    payment_id = f"pay_{uuid.uuid4().hex[:14]}"
    body = _webhook_body(order_id, payment_id, 19900)
    headers = {"X-Razorpay-Signature": _sign(secret, body), "Content-Type": "application/json"}

    real_audit = plans_api.log_audit_event

    async def boom(*a, **kw):
        raise RuntimeError("db blip")

    monkeypatch.setattr(plans_api, "log_audit_event", boom)
    async with _client() as c:
        first = await c.post("/api/plans/razorpay/webhook", content=body, headers=headers)
        assert first.status_code == 500
        assert await _ledger(tenant_id) == (0, 0, 0)

        monkeypatch.setattr(plans_api, "log_audit_event", real_audit)
        second = await c.post("/api/plans/razorpay/webhook", content=body, headers=headers)
        third = await c.post("/api/plans/razorpay/webhook", content=body, headers=headers)
        sig = hmac.new(b"key_secret_x", f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
        verify = await c.post("/api/plans/razorpay/verify-payment", headers=_auth(token), json={
            "razorpay_order_id": order_id, "razorpay_payment_id": payment_id, "razorpay_signature": sig})
    assert (second.status_code, third.status_code, verify.status_code) == (200, 200, 200), second.text
    assert verify.json()["idempotent"] is True
    assert await _ledger(tenant_id) == (100, 100, 1)
    async with db_session() as db:
        keys = (await db.execute(select(CreditLedgerEntry.idempotency_key).where(
            CreditLedgerEntry.tenant_id == tenant_id))).scalars().all()
    assert keys == [f"rzp-{payment_id}"]


@pytest.mark.asyncio
async def test_verify_pending_when_razorpay_fetch_fails(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "razorpay_key_id", "rzp_test_x")
    monkeypatch.setattr(s, "razorpay_key_secret", "key_secret_x")
    tenant_id, user_id, token = await _user()
    order_id = await _order(tenant_id, user_id)
    payment_id = f"pay_{uuid.uuid4().hex[:14]}"
    sig = hmac.new(b"key_secret_x", f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()

    async def down(self, url, *a, **kw):
        raise httpx.ConnectError("razorpay down")

    monkeypatch.setattr(httpx.AsyncClient, "get", down)
    async with _client() as c:
        r = await c.post("/api/plans/razorpay/verify-payment", headers=_auth(token), json={
            "razorpay_order_id": order_id, "razorpay_payment_id": payment_id, "razorpay_signature": sig})
    assert r.status_code == 202
    assert r.json()["status"] == "pending"
    assert await _ledger(tenant_id) == (0, 0, 0)
    async with db_session() as db:
        status = (await db.execute(select(PaymentOrder.status).where(PaymentOrder.order_id == order_id))).scalar_one()
    assert status == "created"


@pytest.mark.asyncio
async def test_unknown_invoice_is_404():
    _, _, token = await _user()
    async with _client() as c:
        r = await c.get("/api/plans/invoice/INV-000000-NOPE01", headers=_auth(token))
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "invoice_not_found"


async def _plan(credits: int, price: int = 99) -> str:
    plan_id = f"t{credits}_{uuid.uuid4().hex[:8]}"
    async with db_session() as db:
        db.add(SubscriptionPlan(id=plan_id, name=f"Test {credits}", price_inr=price, credits=credits,
                                features=[], is_active=True, sort_order=999))
        await db.commit()
    return plan_id


async def _drop_plan(plan_id: str) -> None:
    async with db_session() as db:
        await db.delete(await db.get(SubscriptionPlan, plan_id))
        await db.commit()


@pytest.mark.asyncio
async def test_db_pack_with_50_credits_grants_50(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "app_env", "development")
    monkeypatch.setattr(s, "allow_demo_checkout", True)
    monkeypatch.setattr(s, "razorpay_key_id", "")
    monkeypatch.setattr(s, "razorpay_key_secret", "")
    plan_id = await _plan(50)
    try:
        tenant_id, _, token = await _user()
        async with _client() as c:
            created = await c.post("/api/plans/razorpay/create-order", json={"plan_id": plan_id}, headers=_auth(token))
            assert created.status_code == 200, created.text
            assert created.json()["credits"] == 50
            listed = {p["tier_id"]: p for p in (await c.get("/api/plans")).json()}
            assert listed[plan_id]["credits"] == 50
            await c.post("/api/plans/razorpay/verify-payment", headers=_auth(token), json={
                "razorpay_order_id": created.json()["order_id"], "razorpay_payment_id": f"pay_demo_{uuid.uuid4().hex[:8]}",
                "razorpay_signature": "demo"})
        assert await _ledger(tenant_id) == (50, 50, 1)
    finally:
        await _drop_plan(plan_id)


@pytest.mark.asyncio
async def test_retired_code_pack_not_purchasable_when_db_has_packs(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "app_env", "development")
    monkeypatch.setattr(s, "allow_demo_checkout", True)
    monkeypatch.setitem(plans_api.PACK_CONFIG, "legacy_only_pack", {
        "title": "Legacy", "plan_tier": "legacy_only_pack", "price_inr": 1.0, "credits": 9999, "validity_days": 365})
    plan_id = await _plan(100)
    try:
        _, _, token = await _user()
        async with _client() as c:
            r = await c.post("/api/plans/razorpay/create-order", json={"plan_id": "legacy_only_pack"},
                             headers=_auth(token))
        assert r.status_code == 400
    finally:
        await _drop_plan(plan_id)


@pytest.mark.asyncio
async def test_zero_price_pack_rejected():
    _, _, token = await _user(role="admin")
    async with _client() as c:
        r = await c.post("/api/admin/plans", headers=_auth(token), json={
            "id": f"free_{uuid.uuid4().hex[:6]}", "name": "Free pack", "price_inr": 0, "credits": 100})
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_email_logs_mask_otp_codes():
    _, _, token = await _user(role="admin")
    recipient = f"otp_{uuid.uuid4().hex[:8]}@example.in"
    async with db_session() as db:
        db.add(EmailLog(recipient_email=recipient, subject="Your BidKaro code is 483920", template_type="otp",
                        status="sent"))
        db.add(EmailLog(recipient_email=recipient, subject="Order 123456 receipt", template_type="payment_invoice",
                        status="sent"))
        await db.commit()
    async with _client() as c:
        r = await c.get("/api/admin/email-logs", params={"recipient": recipient}, headers=_auth(token))
    subjects = {i["template_type"]: i["subject"] for i in r.json()["items"]}
    assert subjects["otp"] == "Your BidKaro code is ••••••"
    assert subjects["payment_invoice"] == "Order 123456 receipt"


async def _otp_login(c, email: str):
    code = "246810"
    await get_email_service().save_otp(email, code, purpose="login")
    return await c.post("/api/auth/otp/verify", json={"email": email, "otp": code})


@pytest.mark.asyncio
async def test_password_signup_gets_no_bonus_until_verified():
    email = f"bonus_{uuid.uuid4().hex[:8]}@example.in"
    async with _client() as c:
        r = await c.post("/api/auth/register", json={"email": email, "password": "Password123!",
                                                     "company_name": "Bonus Infra"})
        assert r.status_code == 201, r.text
        tenant_id = uuid.UUID(r.json()["tenant_id"])
        assert await _ledger(tenant_id) == (0, 0, 0)
        assert (await _otp_login(c, email)).status_code == 200
    assert await _ledger(tenant_id) == (25, 25, 1)


@pytest.mark.asyncio
async def test_signup_bonus_granted_once_on_verified_login():
    email = f"bonus_{uuid.uuid4().hex[:8]}@example.in"
    async with _client() as c:
        first = await _otp_login(c, email)
        assert first.status_code == 200, first.text
        second = await _otp_login(c, email)
        assert second.status_code == 200
    tenant_id = uuid.UUID(first.json()["tenant_id"])
    assert await _ledger(tenant_id) == (25, 25, 1)
    async with db_session() as db:
        key = (await db.execute(select(CreditLedgerEntry.idempotency_key).where(
            CreditLedgerEntry.tenant_id == tenant_id))).scalar_one()
    assert key == f"signup-bonus:{tenant_id}"


@pytest.mark.asyncio
async def test_confirming_the_email_gives_the_welcome_credits_once_and_keeps_the_password():
    email = f"confirm_{uuid.uuid4().hex[:8]}@example.in"
    login = {"email": email, "password": "Password123!"}
    async with _client() as c:
        made = (await c.post("/api/auth/register", json={**login, "company_name": "Confirm Infra"})).json()
        h, tenant_id = _auth(made["access_token"]), uuid.UUID(made["tenant_id"])
        assert (await c.get("/api/plans/credits", headers=h)).json()["welcome_credits_waiting"] == 25
        assert (await c.post("/api/auth/email/send-code")).status_code == 401
        svc = get_email_service()
        await svc.save_otp(email, "135790", purpose="login")  # a sign-in code does not confirm
        assert (await c.post("/api/auth/email/confirm", json={"otp": "135790"}, headers=h)).status_code == 400
        await svc.save_otp(email, "246810", purpose="confirm")
        assert (await c.post("/api/auth/email/confirm", json={"otp": "000000"}, headers=h)).status_code == 400
        assert await _ledger(tenant_id) == (0, 0, 0)
        done = await c.post("/api/auth/email/confirm", json={"otp": "246810"}, headers=h)
        assert done.status_code == 200 and done.json() == {"credits_added": 25}, done.text
        assert (await c.post("/api/auth/email/confirm", json={"otp": "246810"}, headers=h)).status_code == 409
        assert (await c.post("/api/auth/email/send-code", headers=h)).status_code == 409
        wallet = (await c.get("/api/plans/credits", headers=h)).json()
        assert (wallet["available_credits"], wallet["welcome_credits_waiting"]) == (25, 0)
        assert (await c.post("/api/auth/login", json=login)).status_code == 200
        assert (await _otp_login(c, email)).status_code == 200
    assert await _ledger(tenant_id) == (25, 25, 1)
