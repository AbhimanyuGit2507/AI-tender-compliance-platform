"""
BidBharo — Email S0 hotfixes (PLAN-4 Phase A): production needs a Brevo key, honest dev fallback, BidBharo
brand + replyTo + public links + escaped templates + text part, OTP never in a subject, login/reset OTP
namespaces, per-recipient cooldown, 503 email_unavailable when Brevo refuses, consent defaults, no manual email
trigger routes. Brevo is mocked with respx; no test reaches api.brevo.com.
"""
from __future__ import annotations

import uuid

import httpx
import pytest
import respx
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.database import get_session_factory
from app.main import create_app
from app.models import User
from app.services import email_service as email_mod
from app.services.email_service import EmailService, html_to_text

BREVO_SEND = "https://api.brevo.com/v3/smtp/email"
app = create_app()
db_session = get_session_factory()


class Captured:
    def __init__(self, route):
        self.route = route

    @property
    def calls(self):
        import json
        return [json.loads(c.request.content) for c in self.route.calls]

    @property
    def last_json(self):
        return self.calls[-1]


@pytest.fixture
def brevo_key(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "brevo_api_key", "test-brevo-key")
    for name in ("brevo_sender_email", "brevo_sender_name", "brevo_reply_to"):  # code defaults, not the local .env
        monkeypatch.setattr(s, name, Settings.model_fields[name].default)
    monkeypatch.setattr(s, "app_env", "development")
    monkeypatch.setattr(email_mod, "RETRY_DELAYS", (0, 0))
    email_mod._MEMORY_STORE.clear()
    yield s
    email_mod._MEMORY_STORE.clear()


@pytest.fixture
def captured_brevo(brevo_key):
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(BREVO_SEND).mock(return_value=httpx.Response(201, json={"messageId": "<m1@x>"}))
        yield Captured(route)


@pytest.fixture
def svc(monkeypatch):
    s = EmailService()
    monkeypatch.setattr(s, "_get_redis", _no_redis)
    return s


async def _no_redis():
    return None


@pytest.fixture(autouse=True)
def _memory_otp_store(monkeypatch):
    """Tests share one process-wide email service; keep OTP state in memory, not in a shared Redis."""
    monkeypatch.setattr(EmailService, "_get_redis", lambda self: _no_redis())


def _client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _email() -> str:
    return f"hot_{uuid.uuid4().hex[:10]}@example.in"


# ── A1 ──

def test_production_settings_require_brevo_key(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_SECRET_KEY", "x" * 48)
    monkeypatch.setenv("BREVO_API_KEY", "")
    with pytest.raises(ValueError, match="BREVO_API_KEY"):
        Settings()


def test_email_enabled_property(monkeypatch):
    monkeypatch.setenv("BREVO_API_KEY", "")
    assert Settings().email_enabled is False
    monkeypatch.setenv("BREVO_API_KEY", "k")
    assert Settings().email_enabled is True


@pytest.mark.asyncio
async def test_empty_key_outside_development_is_failure(monkeypatch, svc):
    monkeypatch.setattr(svc.settings, "app_env", "staging")
    monkeypatch.setattr(svc.settings, "brevo_api_key", "")
    res = await svc._send_brevo_email(to_email="a@b.in", subject="s", html_content="<p>x</p>", template_type="welcome")
    assert res["success"] is False and res["status"] == "not_configured"


@pytest.mark.asyncio
async def test_empty_key_in_development_is_dev_fallback(monkeypatch, svc):
    monkeypatch.setattr(svc.settings, "app_env", "development")
    monkeypatch.setattr(svc.settings, "brevo_api_key", "")
    res = await svc._send_brevo_email(to_email="a@b.in", subject="s", html_content="<p>x</p>", template_type="welcome")
    assert res["success"] is True and res["status"] == "dev_fallback"


# ── A2 ──

TID = uuid.uuid4()
ALL_TEMPLATE_SENDERS = [
    ("send_welcome_email", {"to_email": "a@b.in", "company_name": "Shree Infra", "trial_credits": 25}),
    ("send_low_credit_warning", {"to_email": "a@b.in", "company_name": "Shree Infra", "current_credits": 4}),
    ("send_credit_expiry_email", {"to_email": "a@b.in", "company_name": "Shree", "expiring_credits": 50,
                                  "expiry_date_str": "1 Jan 2027"}),
    ("send_tender_ready_alert", {"to_email": "a@b.in", "company_name": "Shree", "tender_title": "Road work",
                                 "readiness_score": 72, "tender_id": TID}),
    ("send_new_login_alert", {"to_email": "a@b.in", "ip_address": "1.2.3.4", "device_info": "Firefox"}),
    ("send_payment_success_invoice", {"to_email": "a@b.in", "company_name": "Shree", "plan_name": "Growth",
                                      "credits_added": 500, "amount_inr": 499.0, "payment_id": "pay_1",
                                      "order_id": "order_1", "invoice_no": "INV-1"}),
    ("send_corrigendum_alert", {"to_email": "a@b.in", "company_name": "Shree", "tender_title": "Road",
                                "corrigendum_title": "Corrigendum 1", "impact_summary": "Date moved",
                                "tender_id": TID}),
    ("send_prebid_queries_alert", {"to_email": "a@b.in", "company_name": "Shree", "tender_title": "Road",
                                   "query_count": 3, "tender_id": TID}),
    ("send_bid_package_ready_alert", {"to_email": "a@b.in", "company_name": "Shree", "tender_title": "Road",
                                      "tender_id": TID}),
    ("send_opt_in_confirmation_email", {"to_email": "a@b.in", "name": "Asha", "company": "Shree"}),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("sender", ALL_TEMPLATE_SENDERS, ids=[s[0] for s in ALL_TEMPLATE_SENDERS])
async def test_templates_have_no_localhost_or_old_brand(sender, captured_brevo, svc):
    name, kwargs = sender
    await getattr(svc, name)(**kwargs)
    body = captured_brevo.last_json
    for text in (body["htmlContent"], body["subject"], body["textContent"]):
        assert "localhost" not in text and "BidKaro" not in text and "bidkaro" not in text
    assert body["replyTo"]["email"] == "support@bidbharo.com"
    assert body["sender"] == {"name": "BidBharo", "email": "alerts@mail.bidbharo.com"}
    assert body["textContent"].strip()


@pytest.mark.asyncio
async def test_welcome_escapes_company_name(captured_brevo, svc):
    await svc.send_welcome_email(to_email="a@b.in", company_name='<a href="http://evil">x</a>', trial_credits=25)
    html = captured_brevo.last_json["htmlContent"]
    assert "&lt;a href=" in html and '<a href="http://evil">' not in html


@pytest.mark.asyncio
async def test_links_use_public_app_url(captured_brevo, svc):
    await svc.send_tender_ready_alert(to_email="a@b.in", company_name="S", tender_title="T", readiness_score=50,
                                      tender_id=TID)
    assert f"{get_settings().public_app_url}/tenders/{TID}/overview" in captured_brevo.last_json["htmlContent"]


@pytest.mark.asyncio
async def test_receipt_says_twelve_month_validity(captured_brevo, svc):
    await svc.send_payment_success_invoice(**dict(ALL_TEMPLATE_SENDERS[5][1]))
    body = captured_brevo.last_json
    assert "Credits valid for 12 months" in body["htmlContent"]
    assert "90" not in body["textContent"]
    assert "Receipt" in body["subject"]


def test_html_to_text_keeps_link_urls():
    text = html_to_text('<p>Hello <b>Asha</b></p><a href="https://bidbharo.com/x">Open</a><br>Bye &amp; thanks')
    assert "Hello Asha" in text and "Open (https://bidbharo.com/x)" in text and "Bye & thanks" in text
    assert "<" not in text


# ── A3 ──

@pytest.mark.asyncio
async def test_otp_subject_never_contains_code(captured_brevo, svc):
    await svc.send_otp_email("a@b.in", "483920")
    assert "483920" not in captured_brevo.last_json["subject"]
    assert captured_brevo.last_json["subject"] == "Your BidBharo sign-in code"
    async with db_session() as db:
        subjects = (await db.execute(select(email_mod.EmailLog.subject).where(
            email_mod.EmailLog.recipient_email == "a@b.in"))).scalars().all()
    assert all("483920" not in s for s in subjects)


@pytest.mark.asyncio
async def test_otp_namespaces_are_separate(svc):
    await svc.save_otp("a@b.in", "111111", purpose="login")
    assert (await svc.verify_otp("a@b.in", "111111", purpose="reset"))[0] is False
    assert (await svc.verify_otp("a@b.in", "111111", purpose="login"))[0] is True


@pytest.mark.asyncio
async def test_login_otp_cannot_reset_password(brevo_key):
    email = _email()
    await email_mod.get_email_service().save_otp(email, "111111", purpose="login")
    async with _client() as c:
        r = await c.post("/api/auth/reset-password", json={"email": email, "otp": "111111",
                                                           "new_password": "N3w-pass-123"})
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_otp_send_cooldown_per_recipient(captured_brevo):
    email = _email()
    async with _client() as c:
        assert (await c.post("/api/auth/otp/send", json={"email": email})).status_code == 200
        r = await c.post("/api/auth/otp/send", json={"email": email})
    assert r.status_code == 429 and r.json()["detail"]["code"] == "otp_cooldown"
    assert 0 < r.json()["detail"]["retry_after"] <= 30


@pytest.mark.asyncio
async def test_otp_daily_cap(svc):
    for _ in range(10):
        ok, _wait = await svc.otp_cooldown_ok("cap@b.in", "login")
        assert ok
        email_mod._MEMORY_STORE.pop("otp_cd:login:cap@b.in", None)
    ok, _wait = await svc.otp_cooldown_ok("cap@b.in", "login")
    assert ok is False


@pytest.mark.asyncio
async def test_forgot_password_unknown_email_same_response(captured_brevo):
    known = _email()
    async with db_session() as db:
        from app.models import Tenant
        t = Tenant(name="K", plan_tier="free", credit_balance=0)
        db.add(t)
        await db.flush()
        db.add(User(tenant_id=t.id, email=known, role="owner"))
        await db.commit()
    async with _client() as c:
        k = await c.post("/api/auth/forgot-password", json={"email": known})
        u = await c.post("/api/auth/forgot-password", json={"email": "nobody_" + _email()})
    assert k.status_code == u.status_code == 200
    assert k.json() == u.json()
    assert len(captured_brevo.calls) == 1
    assert captured_brevo.last_json["subject"] == "Your BidBharo password reset code"


# ── A5 ──

@pytest.mark.asyncio
async def test_otp_send_brevo_401_returns_503_with_google_hint(brevo_key):
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(BREVO_SEND).mock(return_value=httpx.Response(
            401, json={"code": "unauthorized", "message": "unrecognised IP address"}))
        async with _client() as c:
            r = await c.post("/api/auth/otp/send", json={"email": _email()})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "email_unavailable"
    assert "Google" in r.json()["detail"]["message"]
    assert route.call_count == 1  # 401 is not retried


@pytest.mark.asyncio
async def test_brevo_5xx_is_retried_twice(brevo_key, svc):
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(BREVO_SEND).mock(side_effect=[httpx.Response(503), httpx.Response(502),
                                                        httpx.Response(201, json={"messageId": "<ok>"})])
        res = await svc._send_brevo_email(to_email="a@b.in", subject="s", html_content="<p>x</p>",
                                          template_type="welcome")
    assert res["success"] is True and route.call_count == 3


@pytest.mark.asyncio
async def test_forgot_password_send_failure_is_503(brevo_key):
    known = _email()
    async with db_session() as db:
        from app.models import Tenant
        t = Tenant(name="K", plan_tier="free", credit_balance=0)
        db.add(t)
        await db.flush()
        db.add(User(tenant_id=t.id, email=known, role="owner"))
        await db.commit()
    with respx.mock(assert_all_called=False) as mock:
        mock.post(BREVO_SEND).mock(return_value=httpx.Response(500))
        async with _client() as c:
            r = await c.post("/api/auth/forgot-password", json={"email": known})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "email_unavailable"


# ── A4 ──

@pytest.mark.asyncio
async def test_signup_without_consent_fields_defaults_marketing_off_alerts_on(captured_brevo):
    email = _email()
    async with _client() as c:
        r = await c.post("/api/auth/register", json={"email": email, "password": "Pw-123456",
                                                     "company_name": "N Infra"})
    assert r.status_code == 201, r.text
    async with db_session() as db:
        u = (await db.execute(select(User).where(User.email == email))).scalar_one()
    assert u.marketing_opt_in is False and u.tender_alerts_opt_in is True and u.newsletter_opt_in is False


@pytest.mark.asyncio
async def test_signup_consents_are_independent(captured_brevo):
    email = _email()
    async with _client() as c:
        r = await c.post("/api/auth/register", json={"email": email, "password": "Pw-123456", "company_name": "N Infra",
                                                     "marketing_opt_in": True, "tender_alerts_opt_in": False})
    assert r.status_code == 201
    async with db_session() as db:
        u = (await db.execute(select(User).where(User.email == email))).scalar_one()
    assert u.marketing_opt_in is True and u.tender_alerts_opt_in is False


# ── A7 ──

@pytest.mark.asyncio
async def test_manual_email_trigger_routes_removed():
    async with _client() as c:
        assert (await c.post("/api/plans/check-low-balance")).status_code == 404
        assert (await c.post("/api/plans/trigger-expiry-check")).status_code == 404


@pytest.mark.asyncio
async def test_digest_sent_when_marketing_off(monkeypatch):
    from datetime import datetime, timedelta

    from app.models import CreditLedgerEntry, SavedSearch
    from app.services import alerts as alerts_svc
    from tests.test_phase2 import FakeEmail, _listing, _make_user, _mock_feed

    now = datetime.utcnow()
    feed, fake = _mock_feed([_listing("TMK1", now, now + timedelta(days=5))], []), FakeEmail()
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: feed)
    monkeypatch.setattr(email_mod, "get_email_service", lambda: fake)
    _, tenant_id, user_id, email = await _make_user()
    async with db_session() as db:
        u = await db.get(User, user_id)
        u.marketing_opt_in, u.tender_alerts_opt_in = False, True
        db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type="razorpay_purchase", credits_delta=100,
                                 idempotency_key=f"rzp-{uuid.uuid4().hex}"))  # the digest is paid-only
        db.add(SavedSearch(tenant_id=tenant_id, user_id=user_id, name="Roads", filters={"q": "road"}, seen_irns=[]))
        await db.commit()
    await alerts_svc.run_daily_digest({"date": "2097-01-01"})
    assert len([1 for to, _ in fake.digests if to == email]) == 1
