"""Third audit: accounts made with somebody else's email, memory and cost limits for strangers, alert searches nobody received."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pymupdf
import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select, update

from app.core import safe_input
from app.core.config import get_settings
from app.core.log_privacy import mask_emails
from app.models import AuditLog, CompanyFact, EmailSuppression, PaymentReversal, Tenant, TenantMembership, User
from app.services import alerts as alerts_svc
from app.services import credits
from app.services.email_service import get_email_service
from app.services.messages import control
from tests.platform_helpers import WEBHOOK_SECRET, auth, buy, client, company, db_session, join
from tests.test_alert_plans import alert, bought, plan_of
from tests.test_messages import _feed, _listing, _live, _meta, _text, clean_settings, no_other_alerts, sent, set_user, user_of  # noqa: F401

pytestmark = pytest.mark.asyncio


async def _registered(c) -> tuple[str, str]:
    email = f"victim_{uuid.uuid4().hex[:8]}@example.in"
    r = await c.post("/api/auth/register", json={"email": email, "password": "AttackerPass123!", "company_name": "Victim Infra"})
    return email, r.json()["access_token"]


async def test_an_account_made_with_someone_elses_email_cannot_join_a_company_until_it_is_confirmed():
    _, _, boss = await company(name="Attacker Co")
    async with client() as c:
        email, token = await _registered(c)
        invite = (await c.post("/api/team/invites", headers=auth(boss), json={"email": email, "role": "admin"})).json()
        body = {"token": invite["accept_url"].split("token=")[1]}
        r = await c.post("/api/team/invites/accept", headers=auth(token), json=body)
        assert r.status_code == 403 and r.json()["detail"]["code"] == "email_not_verified"
        await get_email_service().save_otp(email, "246810", purpose="confirm")
        assert (await c.post("/api/auth/email/confirm", headers=auth(token), json={"otp": "246810"})).status_code == 200
        assert (await c.post("/api/team/invites/accept", headers=auth(token), json=body)).status_code == 200


@pytest.mark.parametrize("way", ["code", "reset"])
async def test_the_real_owner_starts_in_their_own_company_without_what_a_stranger_linked(way):
    attacker_co, _, _ = await company(name="Attacker Co")
    async with client() as c:
        email, _ = await _registered(c)
        async with db_session() as db:  # joined before a confirmed email was asked for
            u = (await db.execute(select(User).where(User.email == email))).scalar_one()
            uid, own = u.id, u.tenant_id
            db.add(TenantMembership(user_id=uid, tenant_id=attacker_co, role="member"))
            u.last_tenant_id, u.whatsapp_phone, u.whatsapp_opt_in, u.message_prefs = attacker_co, "+919812312312", True, {"wa_code": "abcdefgh"}
            await db.commit()
        if way == "code":
            await get_email_service().save_otp(email, "135790", purpose="login")
            got = (await c.post("/api/auth/otp/verify", json={"email": email, "otp": "135790"})).json()
        else:
            await get_email_service().save_otp(email, "135790", purpose="reset")
            await c.post("/api/auth/reset-password", json={"email": email, "otp": "135790", "new_password": "OwnersPass123!"})
            got = (await c.post("/api/auth/login", json={"email": email, "password": "OwnersPass123!"})).json()
        me = (await c.get("/api/auth/me", headers=auth(got["access_token"]))).json()
    assert str(own) in str(me) and str(attacker_co) not in str(me)
    async with db_session() as db:
        u = await db.get(User, uid)
        assert (u.whatsapp_phone, u.whatsapp_opt_in, u.message_prefs.get("wa_code"), u.last_tenant_id) == (None, False, None, None)
        assert (await db.execute(select(TenantMembership.tenant_id).where(TenantMembership.user_id == uid))).scalars().all() in ([], [own])


async def test_a_whatsapp_code_links_one_phone_once(monkeypatch):
    _live(monkeypatch, [])
    _, uid, _ = await company()
    code = uuid.uuid4().hex[:8].translate(str.maketrans("01", "xy"))
    await set_user(uid, message_prefs={"wa_code": code})
    first, second = (f"+9197{uuid.uuid4().int % 10**8:08d}" for _ in range(2))
    async with client() as c:
        for phone in (first, second, first):
            await _meta(c, _text(phone, f"START {code.upper()}"))
    u = await user_of(uid)
    assert (u.whatsapp_phone, u.whatsapp_opt_in, u.message_prefs) == (first, True, {})


async def test_refused_sign_ins_are_recorded_and_slowed_per_account(monkeypatch):
    asked = []

    async def limit(key, most, seconds):
        asked.append(key)
        return len(asked) < 3, 0, 60
    monkeypatch.setattr("app.api.auth.check_rate_limit", limit)
    email = f"who_{uuid.uuid4().hex[:8]}@example.in"
    async with client() as c:
        codes = [(await c.post("/api/auth/login", json={"email": email.upper(), "password": "Wrong12345"})).status_code for _ in range(3)]
    assert codes == [401, 401, 429] and set(asked) == {f"login_account:{email}"}
    async with db_session() as db:
        rows = (await db.execute(select(AuditLog.details_jsonb).where(AuditLog.action == "auth.login_failed",
                                                                      AuditLog.details_jsonb["email"].astext == email))).scalars().all()
    assert len(rows) == 2


async def test_a_poster_size_page_and_a_huge_picture_do_not_fill_the_memory():
    doc = pymupdf.open()
    doc.new_page(width=7200, height=7200)
    doc.new_page(width=595, height=842)
    assert safe_input.draw_page(doc[0]).width <= 3001
    assert safe_input.draw_page(doc[1]).width == pytest.approx(595 * 150 / 72, abs=2)  # an A4 page as before
    import io

    from PIL import Image
    out = io.BytesIO()
    Image.new("1", (9000, 9000)).save(out, "PNG")
    with pytest.raises(ValueError, match="too large"):
        safe_input.open_picture(out.getvalue())
    _, _, token = await company()
    async with client() as c:
        r = await c.post("/api/company/letterhead/upload", headers=auth(token), files={"file": ("a.png", out.getvalue(), "image/png")})
        assert r.status_code in (400, 413, 422), r.text
        r = await c.post("/api/company/letterhead/upload", headers=auth(token), files={"file": ("a.pdf", doc.tobytes(), "application/pdf")})
        assert r.status_code == 200, r.text
        r = await c.post("/api/tenders/upload", headers=auth(token), files=[("files", (f"{n}.pdf", b"%PDF-1.4", "application/pdf")) for n in range(11)])
        assert r.status_code == 400 and "at most 10 files" in r.text
        r = await c.post("/api/whatsapp/webhook", content=b"x" * 1_100_000)
        assert r.status_code == 413


async def test_a_guest_cannot_use_the_ai_of_the_company_pages():
    async with client() as c:
        guest = (await c.post("/api/auth/anonymous")).json()["access_token"]
        for path in ("/api/company/upload-old-bid", "/api/company/letterhead/upload"):
            r = await c.post(path, headers=auth(guest), files={"file": ("a.png", b"x", "image/png")})
            assert r.status_code in (401, 403), (path, r.text)


# ── Alert searches are taken only for what reached the person ──

async def test_an_alert_rests_while_nothing_can_reach_the_person(monkeypatch, sent, no_other_alerts):  # noqa: F811
    calls = []
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: _feed([_listing(f"R{uuid.uuid4().hex[:6]}")], calls))
    tenant_id, uid, token = await company()
    await bought(tenant_id, 100)
    await alert(tenant_id, uid, "road")
    email = (await user_of(uid)).email
    async with db_session() as db:
        db.add(EmailSuppression(email=email, reason="hard_bounce"))
        await db.commit()
    await alerts_svc.run_daily_digest({})
    assert calls == [] and (await plan_of(tenant_id)).searches == 10
    async with client() as c:
        assert (await c.get("/api/alerts/ideas", headers=auth(token))).json()["plan"]["running"] == []
    async with db_session() as db:
        await db.execute(delete(EmailSuppression).where(EmailSuppression.email == email))
        await control.save_override(db, "tender_digest", {"email": False, "whatsapp": True}, None)
        await db.commit()
    await alerts_svc.run_daily_digest({})
    assert calls == [] and (await plan_of(tenant_id)).searches == 10


async def test_a_message_that_failed_takes_no_search_and_comes_again(monkeypatch, sent, no_other_alerts):  # noqa: F811
    calls, ok = [], {"on": False}
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: _feed([_listing("SAME")], calls))
    svc = get_email_service()
    real = svc.send_tender_digest

    async def send(*a, **kw):
        return await real(*a, **kw) if ok["on"] else {"success": False, "error": "down"}
    monkeypatch.setattr(svc, "send_tender_digest", send)
    tenant_id, uid, _ = await company()
    await bought(tenant_id, 100)
    await alert(tenant_id, uid, "road")
    for _ in range(3):
        await alerts_svc.run_daily_digest({})
    assert (await plan_of(tenant_id)).searches == 10
    ok["on"] = True
    await alerts_svc.run_daily_digest({})
    assert (await plan_of(tenant_id)).searches == 9 and len(sent) == 1


async def test_the_pass_gives_sister_companies_no_pack_and_a_part_refund_keeps_its_part(monkeypatch):
    monkeypatch.setattr(get_settings(), "razorpay_webhook_secret", WEBHOOK_SECRET)
    first, uid, _ = await company()
    sister = uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=sister, name="Sister", credit_balance=0, allowance_tenant_id=first))
        await db.commit()
    async with client() as c:
        await buy(c, first, uid, plan_id="annual_alerts", amount_inr=4999)
        assert await plan_of(sister) is None and (await plan_of(first)).kind == "pass"
        other, uid2, _ = await company()
        _, payment = await buy(c, other, uid2)
    assert (await plan_of(other)).searches == 50
    async with db_session() as db:
        db.add(PaymentReversal(payment_id=payment, tenant_id=other, kind="refund", provider_ref=f"rfnd_{uuid.uuid4().hex}",
                               amount_paise=49900 * 6 // 10, status="applied"))
        await db.commit()
    assert (await plan_of(other)).searches == 20


async def test_credits_stay_in_a_suspended_company_and_a_twice_known_detail_can_be_corrected():
    a, uid, token = await company(credits=100, op="razorpay_purchase")
    b, _, _ = await company()
    await join(uid, b, "owner")
    async with db_session() as db:
        await db.execute(update(Tenant).where(Tenant.id == a).values(is_active=False))
        await db.commit()
        with pytest.raises(HTTPException) as e:
            await credits.transfer(db, uid, a, b, 50, "k1")
        assert e.value.detail["code"] == "company_suspended"
        await db.rollback()
        await db.execute(update(Tenant).where(Tenant.id == a).values(is_active=True))
        now = datetime.utcnow()
        db.add_all([CompanyFact(tenant_id=a, fact_category="profile", fact_key="pan", raw_value=v, source_type="manual", created_at=now - timedelta(days=d))
                    for d, v in ((2, "OLD"), (1, "NEW"))])
        await db.commit()
    async with client() as c:
        r = await c.post("/api/company/facts", headers=auth(token), json={"fact_category": "profile", "fact_key": "pan", "raw_value": "ABCDE1234F"})
    assert r.status_code == 200, r.text
    async with db_session() as db:
        left = (await db.execute(select(CompanyFact.raw_value).where(CompanyFact.tenant_id == a).order_by(CompanyFact.created_at))).scalars().all()
    assert left == ["OLD", "ABCDE1234F"]


async def test_addresses_are_hidden_in_the_logs():
    assert mask_emails(None, "info", {"event": "x", "email": "asha@example.in", "recipient": None}) == {
        "event": "x", "email": "as***@example.in", "recipient": None}
