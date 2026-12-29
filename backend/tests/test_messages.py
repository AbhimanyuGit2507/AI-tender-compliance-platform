"""Messages: what the admin switches, what each person chose, the record of consent, alerts, reminders, tips and campaigns."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select, update

from app.core.config import get_settings
from app.core.deadlines import now_india
from app.models import (CampaignMember, CompanyFact, ConsentEvent, CreditLedgerEntry, EmailCampaign, EmailLog, EmailSuppression, Job,
                        Notification, PaymentOrder, SavedSearch, SystemSetting, Tender, TenderWatch, User, WhatsAppLog)
from app.services import alerts as alerts_svc
from app.services import email_service, reminders, watches, whatsapp_service
from app.services.credits import AlertPlan
from app.services.email_service import EmailService, get_email_service
from app.services.lifecycle_emails import run_lifecycle_emails
from app.services.messages import campaigns, control, limits, links, prefs, stats
from app.services.messages.catalog import BY_KEY, MESSAGES
from app.services.scheduler import today_ist
from app.services.tender_feed import ITRClient
from tests.platform_helpers import auth, client, company, db_session

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture(autouse=True)
async def clean_settings():
    async def clear():
        async with db_session() as db:
            await db.execute(delete(SystemSetting).where(SystemSetting.key.like("messages.%")))
            await db.commit()
        control.forget()
    await clear()
    yield
    await clear()


async def switch_on_new_tips():
    async with db_session() as db:
        for key in control.EMAIL_OFF_BY_DEFAULT:
            await control.save_override(db, key, {"email": True}, None)


async def set_control(**kw):
    """Hours are open all day unless a test says otherwise: tests run at any time."""
    async with db_session() as db:
        await control.save_control(db, {"marketing_from": "00:00", "marketing_to": "23:59", **kw}, None)


@pytest.fixture
def sent(monkeypatch):
    """Every email that would really go to Brevo: [json]."""
    out: list[dict] = []

    async def post(self, url, json=None, headers=None):
        out.append(json)
        return httpx.Response(201, json={"messageId": f"<{uuid.uuid4().hex}@brevo>"})

    async def me(self):
        return self

    async def bye(self, *a):
        return None
    monkeypatch.setattr(get_settings(), "brevo_api_key", "k")
    fake = type("C", (), {"__init__": lambda s, **k: None, "__aenter__": me, "__aexit__": bye, "post": post})
    monkeypatch.setattr("app.services.email_service.httpx", SimpleNamespace(**{**vars(httpx), "AsyncClient": fake}))  # only there
    return out


async def user_of(uid) -> User:
    async with db_session() as db:
        return await db.get(User, uid)


async def set_user(uid, **values):
    async with db_session() as db:
        await db.execute(update(User).where(User.id == uid).values(**values))
        await db.commit()


def to(mails, email):
    return [m for m in mails if m["to"][0]["email"] == email]


# ── The list of messages ──

async def test_every_template_we_send_is_in_the_list():
    from pathlib import Path
    app_dir = Path(__file__).resolve().parents[1] / "app"
    used = set()
    for f in app_dir.rglob("*.py"):
        used |= set(re.findall(r'template_type="([a-z_0-9]+)"', f.read_text()))
    # "admin_test" goes only to the admin who pressed the button.
    assert used - set(BY_KEY) - {"admin_test"} == set()
    assert {m.whatsapp for m in MESSAGES if m.whatsapp} == set(whatsapp_service.WHATSAPP_TEMPLATES)
    for m in MESSAGES:
        assert (m.purpose == "account") == (m.stream is None)
        if m.text:
            control.check_text(m.key, m.text)


async def test_switching_a_message_off_stops_it_but_never_a_sign_in_code(sent):
    async with db_session() as db:
        await control.save_override(db, "tender_ready", {"email": False}, None)
        await control.save_override(db, "otp", {"email": False}, None)
    svc = get_email_service()
    a = await svc._send_brevo_email("a@example.in", "s", "<p>x</p>", "tender_ready")
    b = await svc._send_brevo_email("a@example.in", "s", "<p>x</p>", "otp")
    assert a["status"] == "switched_off" and b["status"] == "sent" and len(sent) == 1
    # A person's own no holds wherever the message comes from.
    _, uid, _ = await company()
    email = (await user_of(uid)).email
    await set_user(uid, message_prefs={"updates": {"email": False}})
    assert (await svc._send_brevo_email(email, "s", "<p>x</p>", "corrigendum_alert"))["status"] == "opted_out" and len(sent) == 1


async def test_every_message_people_can_stop_carries_its_own_links(sent):
    await switch_on_new_tips()
    svc = get_email_service()
    for m in MESSAGES:
        sent.clear()
        await svc._send_brevo_email("a@example.in", "s", svc._base_email_shell("t", "b", "<p>x</p>"), m.key)
        mail = sent[0]
        assert "<!--choices-->" not in mail["htmlContent"]
        if m.stream:
            off = re.search(r"token=([^>]+)>", mail["headers"]["List-Unsubscribe"]).group(1)
            assert mail["headers"]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
            from app.api.messages import _off_subject
            assert _off_subject(off) == ("a@example.in", m.stream)
            assert "/api/messages/manage?token=" in mail["htmlContent"] and "Unsubscribe" in mail["htmlContent"]
        else:
            assert "List-Unsubscribe" not in (mail.get("headers") or {})


# ── What each person chose ──

async def test_deadlines_follow_the_old_switch_until_set_apart():
    tenant_id, uid, token = await company()
    await set_user(uid, tender_alerts_opt_in=False)
    u = await user_of(uid)
    assert [prefs.wants_email(u, s) for s in ("tender_alerts", "deadlines", "updates")] == [False] * 3
    async with client() as c:
        r = (await c.patch("/api/messages/preferences", headers=auth(token), json={
            "streams": {"deadlines": {"email": True}, "tips": {"email": True}}, "closing_days": [1, 7]})).json()
        assert r["streams"]["deadlines"]["email"] and not r["streams"]["tender_alerts"]["email"] and r["closing_days"] == [7, 1]
        # Turning alerts on and off again leaves deadlines alone.
        await c.patch("/api/messages/preferences", headers=auth(token), json={"streams": {"tender_alerts": {"email": True}}})
        r = (await c.patch("/api/messages/preferences", headers=auth(token), json={"streams": {"tender_alerts": {"email": False}}})).json()
        assert r["streams"]["deadlines"]["email"]
        assert (await c.patch("/api/messages/preferences", headers=auth(token), json={"streams": {"nonsense": {"email": True}}})).status_code == 422
    async with db_session() as db:
        rows = (await db.execute(select(ConsentEvent.purpose, ConsentEvent.granted, ConsentEvent.source).where(ConsentEvent.user_id == uid)
                                 .order_by(ConsentEvent.created_at))).all()
    assert ("tips", True, "settings") in rows and ("tender_alerts", False, "settings") in rows


async def test_opening_an_unsubscribe_link_changes_nothing_and_the_button_stops_that_kind_only():
    _, uid, _ = await company()
    email = (await user_of(uid)).email
    off = links.off_url(email, "tender_alerts").split("bidbharo.com")[1]
    async with client() as c:
        assert (await c.get(off)).status_code == 200
        assert prefs.wants_email(await user_of(uid), "tender_alerts")
        assert (await c.post(off)).status_code == 200
        u = await user_of(uid)
        assert not prefs.wants_email(u, "tender_alerts") and prefs.wants_email(u, "deadlines") and prefs.wants_email(u, "weekly_summary")
        assert (await c.post("/api/messages/off?token=bad.token")).status_code == 400
        manage = links.manage_url(email).split("bidbharo.com")[1]
        html = (await c.get(manage)).text
        assert "name='deadlines' value='1' checked" in html and "name='tender_alerts' value='1'>" in html
        await c.post(manage, data={"tender_alerts": "1", "newsletter": "1"})
    u = await user_of(uid)
    assert [prefs.wants_email(u, s) for s in prefs.STREAMS] == [True, False, False, False, False, True]


async def test_brevo_reports_bounces_and_opens(sent):
    _, uid, token = await company()
    email = (await user_of(uid)).email
    await get_email_service()._send_brevo_email(email, "s", "<p>x</p>", "tender_ready")
    async with db_session() as db:
        mid = (await db.execute(select(EmailLog.brevo_message_id).where(EmailLog.recipient_email == email))).scalar_one()
    url = f"/api/messages/brevo/{stats.brevo_secret()}"
    async with client() as c:
        assert (await c.post("/api/messages/brevo/wrong", json={})).status_code == 403
        await c.post(url, json={"event": "unique_proxy_open", "message-id": mid, "email": email})
        async with db_session() as db:
            assert (await db.execute(select(EmailLog.opened_at).where(EmailLog.recipient_email == email))).scalar_one() is None
        await c.post(url, json=[{"event": "click", "message-id": mid, "email": email}])
        stranger = f"never_{uuid.uuid4().hex}@example.in"
        await c.post(url, json={"event": "hard_bounce", "message-id": "x", "email": stranger})
        await c.post(url, json={"event": "hard_bounce", "message-id": mid, "email": email, "reason": "no such box"})
        async with db_session() as db:
            row = (await db.execute(select(EmailLog).where(EmailLog.recipient_email == email))).scalar_one()
            assert row.status == "bounced" and row.opened_at and row.clicked_at
            assert await db.get(EmailSuppression, stranger) is None
        svc = get_email_service()
        assert (await svc._send_brevo_email(email, "s", "<p>x</p>", "tender_ready"))["status"] == "suppressed"
        assert (await svc._send_brevo_email(email, "s", "<p>x</p>", "otp"))["status"] == "sent"  # they may be fixing the box
        assert (await c.get("/api/messages/preferences", headers=auth(token))).json()["email_problem"] == "bounced"


# ── WhatsApp ──

def _live(monkeypatch, calls):
    s = get_settings()
    for k, v in {"whatsapp_provider": "meta_cloud", "whatsapp_access_token": "t", "whatsapp_phone_number_id": "1", "whatsapp_app_secret": "sec"}.items():
        monkeypatch.setattr(s, k, v)

    async def dispatch(self, *a, **kw):
        calls.append((a, kw))
        return f"wamid.{uuid.uuid4().hex}"
    monkeypatch.setattr(whatsapp_service.WhatsAppService, "_dispatch_live", dispatch)
    replies = []

    async def reply(self, phone, text):
        replies.append((phone, text))
        return True
    monkeypatch.setattr(whatsapp_service.WhatsAppService, "reply", reply)
    return replies


async def _meta(c, value):
    import hashlib
    import hmac
    import json
    raw = json.dumps({"entry": [{"changes": [{"value": value}]}]}).encode()
    return await c.post("/api/whatsapp/webhook", content=raw, headers={
        "X-Hub-Signature-256": "sha256=" + hmac.new(b"sec", raw, hashlib.sha256).hexdigest(), "Content-Type": "application/json"})


def _text(phone, body):
    return {"messages": [{"id": uuid.uuid4().hex, "from": phone.lstrip("+"), "type": "text", "text": {"body": body}}]}


async def test_a_typed_number_gets_nothing_until_it_writes_to_us(monkeypatch):
    calls = []
    replies = _live(monkeypatch, calls)
    await set_control(whatsapp_number="+919000000001")
    tenant_id, uid, token = await company()
    phone = f"+9198{uuid.uuid4().int % 10**8:08d}"
    async with client() as c:
        await c.patch("/api/whatsapp/preferences", headers=auth(token), json={"whatsapp_phone": phone, "whatsapp_opt_in": True})
        send = lambda u: whatsapp_service.notify_user_whatsapp(u, "deadline_reminder", ["1", "x", "l"])  # noqa: E731
        assert await send(await user_of(uid)) is None and not calls
        url = (await c.post("/api/whatsapp/link", headers=auth(token))).json()["url"]
        code = url.rsplit("%20", 1)[1]
        assert url.startswith("https://wa.me/919000000001?text=START%20")
        assert (await _meta(c, _text(phone, f"START {code}"))).status_code == 200
        u = await user_of(uid)
        assert u.whatsapp_verified_at and u.whatsapp_opt_in and "You will get" in replies[-1][1]
        assert (await send(u))["success"] and len(calls) == 1
        # Delivery marks only move forward.
        async with db_session() as db:
            mid = (await db.execute(select(WhatsAppLog.provider_message_id).where(WhatsAppLog.recipient_phone == phone, WhatsAppLog.status == "sent"))).scalar_one()
        await _meta(c, {"statuses": [{"id": mid, "status": "read"}]})
        await _meta(c, {"statuses": [{"id": mid, "status": "delivered"}]})
        async with db_session() as db:
            row = (await db.execute(select(WhatsAppLog).where(WhatsAppLog.provider_message_id == mid))).scalar_one()
            assert row.status == "read" and row.delivered_at and row.read_at
            db.add(Tender(tenant_id=tenant_id, title="Canal lining at Karad", status="ready", bid_stage="preparing", closing_at=now_india() + timedelta(days=4)))
            await db.commit()
        await _meta(c, _text(phone, "due"))
        assert "Canal lining at Karad" in replies[-1][1]
        await _meta(c, _text(phone, "Stop"))
        assert not (await user_of(uid)).whatsapp_opt_in and replies[-1][1].startswith("Stopped")
        # A different number has to be confirmed again.
        await c.patch("/api/whatsapp/preferences", headers=auth(token), json={"whatsapp_phone": "+919811111111", "whatsapp_opt_in": True})
        assert (await user_of(uid)).whatsapp_verified_at is None


async def test_whatsapp_tips_need_their_own_yes_and_the_month_has_a_limit(monkeypatch):
    calls = []
    _live(monkeypatch, calls)
    _, uid, _ = await company()
    phone = f"+9197{uuid.uuid4().int % 10**8:08d}"
    await set_user(uid, whatsapp_phone=phone, whatsapp_opt_in=True, whatsapp_verified_at=datetime.utcnow())
    u = await user_of(uid)
    assert prefs.wants_whatsapp(u, "deadlines") and not prefs.wants_whatsapp(u, "tips")
    assert (await whatsapp_service.notify_user_whatsapp(u, "tender_digest_alert", ["1", "x", "l"]))["success"]
    async with db_session() as db:
        await control.save_override(db, "tender_digest", {"whatsapp": False}, None)
    assert await whatsapp_service.notify_user_whatsapp(u, "tender_digest_alert", ["1", "x", "l"]) is None
    async with db_session() as db:
        await control.save_override(db, "tender_digest", {"whatsapp": True}, None)

    # Near the end of the budget new tenders stop, and deadlines still go.
    async def spent():
        return 85.0
    with monkeypatch.context() as m:
        m.setattr(whatsapp_service, "spent_this_month", spent)
        await set_control(whatsapp_monthly_inr=100)
        assert (await whatsapp_service.notify_user_whatsapp(u, "tender_digest_alert", ["1", "x", "l"]))["status"] == "monthly_limit"
        assert (await whatsapp_service.notify_user_whatsapp(u, "deadline_reminder", ["1", "x", "l"]))["success"]
    await set_control(whatsapp_monthly_inr=0)
    assert (await whatsapp_service.notify_user_whatsapp(u, "deadline_reminder", ["1", "x", "l"]))["status"] == "monthly_limit"
    assert (await whatsapp_service.get_whatsapp_service().send_template(phone, "otp_verification", ["123456"]))["success"]


# ── Alerts ──

async def test_words_become_one_search():
    q = alerts_svc.feed_params({"words": "road, cement concrete", "not_words": "supply, manpower services", "emd_max": "200000", "dept": "pwd"})[0]
    assert q == {"q": 'road -supply -"manpower services" or cement concrete -supply -"manpower services"', "dept": "pwd", "max_emd": 200000.0}
    for bad in ({"emd_max": "a lot"}, {"more_states": "goa"}, {"state": "goa", "more_states": "bihar, delhi, assam"}, {"value": "9-1"}):
        with pytest.raises(ValueError):
            alerts_svc.validate_filters(bad)


def _listing(irn, **kw):
    now = datetime.utcnow()
    return {"irn": irn, "title": f"Cement concrete road {irn}", "buyer": "PWD Nashik", "state": "maharashtra", "category": "works",
            "value_inr": 1e7, "emd_inr": 1e5, "published_at": now.isoformat() + "Z", "closing_at": (now + timedelta(days=9)).isoformat() + "Z", **kw}


def _feed(rows, calls):
    def answer(request):
        if "status" in request.url.params:  # a search; the client also reads the provider's price list once
            calls.append(dict(request.url.params))
        return httpx.Response(200, json={"total": len(rows), "page": 1, "has_more": False, "tenders": rows})
    return ITRClient(api_key="k", transport=httpx.MockTransport(answer))


@pytest_asyncio.fixture
async def no_other_alerts():
    async with db_session() as db:
        await db.execute(delete(SavedSearch))
        await db.commit()


async def test_an_alert_sends_only_what_was_asked_and_says_why(monkeypatch, sent, no_other_alerts):
    calls = []
    rows = [_listing("GOOD1"), _listing("SUPPLY1", title="Road furniture supply"), _listing("NEAR1", snippet="Related by meaning"),
            _listing("BIHAR1", state="bihar")]
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: _feed(rows, calls))
    tenant_id, uid, _ = await company(credits=100, op="razorpay_purchase")
    email = (await user_of(uid)).email
    async with db_session() as db:
        db.add(SavedSearch(tenant_id=tenant_id, user_id=uid, name="Roads", seen_irns=[], filters={
            "words": "cement concrete, bituminous", "not_words": "supply", "not_states": "bihar", "state": "maharashtra", "more_states": "goa", "fit": "1"}))
        await db.commit()
    await alerts_svc.run_daily_digest({})
    assert [c["state"] for c in calls] == ["maharashtra", "goa"] and calls[0]["published_within_days"] == "7" and calls[0]["per_page"] == "50"
    mail, = to(sent, email)
    assert mail["subject"].startswith("Cement concrete road GOOD1, closes ")
    html = mail["htmlContent"]
    assert "GOOD1" in html and not any(x in html for x in ("SUPPLY1", "NEAR1", "BIHAR1"))
    assert "“cement concrete” is in the title" in html and "/find/GOOD1" in html and "Add your turnover" in html
    # "Not for me" teaches the alert.
    link = re.search(r'/api/alerts/feedback\?token=[^"]+', html).group(0)
    async with client() as c:
        page = (await c.get(link)).text
        assert "Too big for us" in page and "value='cement'" in page
        assert (await c.post(link, data={"reason": "too_big"})).status_code == 200
        assert (await c.post(link, data={"reason": "work", "word": ["cement", "not-offered"]})).status_code == 200
        assert (await c.post(link, data={"reason": "place"})).status_code == 400  # they chose this state themselves
        assert (await c.get("/api/alerts/feedback?token=x.y")).status_code == 400
    async with db_session() as db:
        f = (await db.execute(select(SavedSearch.filters).where(SavedSearch.tenant_id == tenant_id))).scalar_one()
    assert f["value"] == "-9999999" and f["not_words"] == "supply, cement"


async def test_companies_that_never_paid_share_a_small_daily_budget(monkeypatch, sent, no_other_alerts):
    calls = []
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: _feed([_listing("F1")], calls))
    people = []
    for n in range(3):
        tenant_id, uid, _ = await company()
        people.append((await user_of(uid)).email)
        async with db_session() as db:
            for k in range(2):  # only the first alert of a free company runs
                db.add(SavedSearch(tenant_id=tenant_id, user_id=uid, name=f"a{k}", filters={"q": f"road {n} {k}"}, seen_irns=[],
                                   created_at=datetime.utcnow() + timedelta(seconds=k)))
            await db.commit()
    await set_control(free_alert_calls=2)
    await alerts_svc.run_daily_digest({})
    assert len(calls) == 2 and len([m for m in sent if m["to"][0]["email"] in people]) == 2
    await alerts_svc.run_daily_digest({})  # who waited goes first
    assert {m["to"][0]["email"] for m in sent} >= set(people)
    calls.clear()
    await set_control(free_alert_calls=0)
    await alerts_svc.run_daily_digest({})
    assert calls == []


async def test_how_often_an_alert_runs(no_other_alerts):
    u = User(last_seen_at=datetime.utcnow())
    away = User(last_seen_at=datetime.utcnow() - timedelta(days=60))
    now = datetime.utcnow()
    a_pass = AlertPlan("pass", uuid.uuid4(), 15)
    fresh = AlertPlan("pack", uuid.uuid4(), 2, now + timedelta(days=3), now + timedelta(days=300))
    later = AlertPlan("pack", uuid.uuid4(), 2, now - timedelta(days=3), now + timedelta(days=300))
    due = lambda f, who, slot, monday, plan=a_pass, **s: alerts_svc._due(SavedSearch(frequency=f, **s), who, slot, monday, plan)  # noqa: E731
    assert due("daily", u, "morning", False) and not due("daily", u, "afternoon", False) and due("twice", u, "afternoon", False)
    assert not due("weekly", u, "morning", False) and due("weekly", u, "morning", True)
    assert not due("daily", away, "morning", False) and due("daily", away, "morning", True)
    # A pack: every morning for a time, Mondays after it, never the afternoon.
    assert due("twice", u, "morning", False, fresh) and not due("twice", u, "afternoon", False, fresh)
    assert not due("daily", u, "morning", False, later) and due("daily", u, "morning", True, later)
    # Never bought: every morning for two weeks, then a week apart on any day.
    old, day = {"created_at": now - timedelta(days=20)}, timedelta(days=1)
    assert due("daily", u, "morning", False, None, created_at=now - 5 * day, last_run_at=now - day)
    assert not due("daily", u, "morning", True, None, **old, last_run_at=now - 3 * day)
    assert due("daily", u, "morning", False, None, **old, last_run_at=now - 7 * day) and not due("twice", u, "afternoon", False, None)


async def test_ideas_come_from_their_own_papers():
    tenant_id, _, token = await company()
    async with client() as c:
        assert (await c.get("/api/alerts/ideas", headers=auth(token))).json() == {"ideas": [], "running": 1, "plan": {
            "kind": "free", "searches": 1, "daily_until": None, "until": None, "whatsapp_a_week": 0, "running": []}}
        async with db_session() as db:
            for cat, key, raw, num in (("project", "Construction of CC road at Sinnar", None, 5e6), ("registration", "gstin", "27ABCDE1234F1Z5", None),
                                       ("financial", "max_turnover_a", None, 3e7)):
                db.add(CompanyFact(tenant_id=tenant_id, fact_category=cat, fact_key=key, raw_value=raw, numeric_value=num, verification_status="verified"))
            await db.commit()
        idea = (await c.get("/api/alerts/ideas", headers=auth(token))).json()["ideas"][0]
        assert idea["name"] == "Roads in Maharashtra" and idea["filters"]["state"] == "maharashtra" and idea["filters"]["value"] == "-100000000"
        r = await c.post("/api/alerts/searches", headers=auth(token), json={"name": idea["name"], "filters": idea["filters"], "frequency": "weekly"})
        assert r.status_code == 201 and r.json()["frequency"] == "weekly"
        assert (await c.get("/api/alerts/ideas", headers=auth(token))).json()["ideas"] == []


# ── Reminders ──

async def test_closing_reminders_say_what_is_left_and_follow_the_chosen_days(monkeypatch, sent):
    tenant_id, uid, _ = await company()
    email = (await user_of(uid)).email
    today = today_ist()
    async with db_session() as db:
        t = Tender(tenant_id=tenant_id, title="Hostel block, Pune", status="ready", bid_stage="preparing", emd_inr=50000,
                   closing_at=datetime.combine(today + timedelta(days=7), datetime.min.time()) + timedelta(hours=15),
                   summary_jsonb={"pre_bid_meeting_date": f"{today + timedelta(days=1):%d %b %Y}, 11:00"})
        old = Tender(tenant_id=tenant_id, title="Sent last month", status="ready", bid_stage="submitted",
                     closing_at=datetime.combine(today - timedelta(days=16), datetime.min.time()))
        db.add_all([t, old])
        await db.commit()
        tid = t.id
    await reminders.run_daily_reminders({"date": today.isoformat()})
    mail, = to(sent, email)
    html = mail["htmlContent"]
    assert mail["subject"].startswith("Hostel block, Pune closes in 7 days and 2 more")
    assert "check your eligibility, arrange the EMD of ₹50,000, make the bid file" in html
    assert "Pre-bid meeting tomorrow" in html and "Did you win Sent last month?" in html
    # Someone who asked for the last day only is not written to at 3 days, but the app still shows it.
    await set_user(uid, message_prefs={"closing_days": [0]})
    async with db_session() as db:
        await db.execute(update(Tender).where(Tender.id == tid).values(
            closing_at=datetime.combine(today + timedelta(days=3), datetime.min.time()), summary_jsonb={}))
        await db.commit()
    await reminders.run_daily_reminders({"date": today.isoformat()})
    assert len(to(sent, email)) == 1
    async with db_session() as db:
        keys = (await db.execute(select(Notification.dedupe_key).where(Notification.tenant_id == tenant_id, Notification.kind == "tender_closing"))).scalars().all()
    assert sorted(k[-2:] for k in keys) == [":3", ":7"]
    # No email at all once deadlines are off.
    await set_user(uid, message_prefs={"deadlines": {"email": False}})
    async with db_session() as db:
        await db.execute(update(Tender).where(Tender.id == tid).values(closing_at=datetime.combine(today, datetime.min.time())))
        await db.commit()
    await reminders.run_daily_reminders({"date": today.isoformat()})
    assert len(to(sent, email)) == 1


async def test_following_a_listed_tender_is_free_and_moves_with_the_date(monkeypatch, sent):
    tenant_id, uid, token = await company(credits=25)
    email, irn = (await user_of(uid)).email, f"W{uuid.uuid4().hex[:12]}"
    today = today_ist()
    detail = {"irn": irn, "title": "Water supply at Akole", "buyer": {"name": "MJP", "chain": ["MJP"]}, "value_inr": 5e6, "emd_inr": 5e4,
              "dates": {"bid_submission_end": f"{today + timedelta(days=1)}T15:00:00+05:30"}}
    listing = {"now": detail}

    async def get_tender(feed, i, bucket, cap):
        return listing["now"]
    monkeypatch.setattr("app.services.tender_library.get_tender", get_tender)
    monkeypatch.setattr("app.api.discovery.get_tender_feed", lambda: object())
    monkeypatch.setattr(watches, "get_tender_feed", lambda: object())
    async with client() as c:
        for _ in range(2):
            r = await c.post(f"/api/alerts/watches/{irn}", headers=auth(token))
        assert r.status_code == 201 and r.json()["emd_inr"] == 5e4 and r.json()["closing_at"].endswith("T15:00:00+05:30")
        assert len((await c.get("/api/alerts/watches", headers=auth(token))).json()) == 1
        # The date was extended: they are told so, once, and get no reminder for the old one.
        listing["now"] = {**detail, "dates": {"bid_submission_end": f"{today + timedelta(days=20)}T15:00:00+05:30"}}
        for _ in range(2):
            await reminders.run_daily_reminders({"date": today.isoformat()})
        moved, = to(sent, email)
        assert moved["subject"] == "Closing date changed: Water supply at Akole"
        assert f"It now closes {today + timedelta(days=20):%d %b %Y}, 15:00 IST. Before, it was {today + timedelta(days=1):%d %b %Y}" in moved["htmlContent"]
        async with db_session() as db:
            await db.execute(update(TenderWatch).where(TenderWatch.irn == irn).values(closing_at=now_india() + timedelta(days=3)))
            await db.commit()
        listing["now"] = {**detail, "dates": {"bid_submission_end": f"{today + timedelta(days=3)}T15:00:00+05:30"}}
        await reminders.run_daily_reminders({"date": today.isoformat()})
        assert to(sent, email)[1]["subject"] == "Water supply at Akole closes in 3 days"
        # Another person of the company does not see somebody else's reminder.
        assert (await c.delete(f"/api/alerts/watches/{irn}", headers=auth(token))).status_code == 204
        assert (await c.get("/api/alerts/watches", headers=auth(token))).json() == []
    async with db_session() as db:
        assert (await db.execute(select(func.count()).select_from(CreditLedgerEntry).where(
            CreditLedgerEntry.tenant_id == tenant_id, CreditLedgerEntry.credits_delta < 0))).scalar_one() == 0


# ── Tips ──

async def test_one_tip_a_day_the_most_useful_first_and_only_with_a_yes(sent):
    await set_control(marketing_per_week=2)
    await switch_on_new_tips()
    tenant_id, uid, _ = await company(credits=25)
    email = (await user_of(uid)).email
    await set_user(uid, created_at=datetime.utcnow() - timedelta(days=2, hours=1))
    await run_lifecycle_emails()
    assert to(sent, email) == []  # never said yes
    await set_user(uid, marketing_opt_in=True)
    await run_lifecycle_emails()
    await run_lifecycle_emails()
    first, = to(sent, email)
    assert first["subject"] == "Which tender are you looking at this week?"
    async with db_session() as db:
        await db.execute(update(EmailLog).where(EmailLog.recipient_email == email).values(created_at=datetime.utcnow() - timedelta(days=1)))
        await db.commit()
    await run_lifecycle_emails()
    assert [m["subject"] for m in to(sent, email)][1] == "Stop searching portals every morning"
    async with db_session() as db:
        await db.execute(update(EmailLog).where(EmailLog.recipient_email == email).values(created_at=datetime.utcnow() - timedelta(days=2)))
        await db.commit()
    await set_user(uid, created_at=datetime.utcnow() - timedelta(days=5))
    await run_lifecycle_emails()
    assert len(to(sent, email)) == 2  # two this week is the limit


async def test_paused_out_of_hours_edited_and_kept_back(sent):
    _, uid, _ = await company()
    email = (await user_of(uid)).email
    await set_user(uid, created_at=datetime.utcnow() - timedelta(days=1, hours=2), marketing_opt_in=True)
    await set_control(marketing_paused=True)
    await run_lifecycle_emails()
    assert to(sent, email) == []
    await set_control(marketing_paused=False, holdout_pct=0)
    async with db_session() as db:
        with pytest.raises(ValueError):
            await control.save_override(db, "lifecycle_day1", {"text": {**BY_KEY["lifecycle_day1"].text, "subject": "Hello {password}"}}, None)
        await control.save_override(db, "lifecycle_day1", {"text": {**BY_KEY["lifecycle_day1"].text, "subject": "Namaste {name}"}}, None)
    await run_lifecycle_emails()
    assert to(sent, email)[0]["subject"] == "Namaste Asha"
    assert limits.held_back("x@y.in", 100) and not limits.held_back("x@y.in", 0)
    with pytest.raises(ValueError):
        await set_control(marketing_to="19:30", lifecycle_hour="22:00")


async def test_a_payment_not_finished_is_followed_up_after_a_day_not_an_hour(sent):
    await set_control()
    tenant_id, uid, _ = await company()
    email = (await user_of(uid)).email
    await set_user(uid, marketing_opt_in=True, created_at=datetime.utcnow() - timedelta(days=40))
    async with db_session() as db:
        db.add(PaymentOrder(tenant_id=tenant_id, user_id=uid, plan_id="p", plan_name="Growth pack", order_id=uuid.uuid4().hex, receipt="r",
                            amount_paise=49900, amount_inr=499, credits_to_grant=500, status="created", created_at=datetime.utcnow() - timedelta(hours=3)))
        await db.commit()
    await run_lifecycle_emails()
    assert to(sent, email) == []
    async with db_session() as db:
        await db.execute(update(PaymentOrder).where(PaymentOrder.tenant_id == tenant_id).values(created_at=datetime.utcnow() - timedelta(hours=25)))
        await db.commit()
    await run_lifecycle_emails()
    assert to(sent, email)[0]["subject"] == "Your Growth pack payment did not go through"


# ── Campaigns and the admin panel ──

async def _run_jobs():
    async with db_session() as db:
        rows = (await db.execute(select(Job).where(Job.kind == campaigns.KIND, Job.status == "queued"))).scalars().all()
        for j in rows:
            j.status = "done"
        payloads = [j.payload for j in rows]
        await db.commit()
    for p in payloads:
        await campaigns.run_campaign(p)


async def test_a_campaign_reaches_each_person_once_respects_a_no_and_keeps_some_back(sent, monkeypatch):
    await set_control()
    async with db_session() as db:  # people left by other tests
        await db.execute(update(User).values(marketing_opt_in=False))
        await db.commit()
    _, admin_id, token = await company(role="superadmin")
    people = []
    for n in range(4):
        _, uid, _ = await company(credits=25)
        await set_user(uid, marketing_opt_in=True)
        people.append((uid, (await user_of(uid)).email))
    monkeypatch.setattr("app.services.messages.limits.held_back", lambda a, pct, salt="": a == people[3][1])
    body = {"subject": "New: bid files in Hindi", "body": "One line.", "segment": "no_tender", "cta_label": "Try it", "cta_path": "/tenders",
            "holdout_pct": 10, "idempotency_key": uuid.uuid4().hex}
    async with client() as c:
        reach = (await c.get("/api/admin/comms/audience?segment=no_tender", headers=auth(token))).json()
        assert reach["count"] >= 4 and reach["cost_inr"] == 0
        assert (await c.post("/api/admin/comms/campaigns", headers=auth(token), json={**body, "cta_path": "https://evil.in"})).status_code == 422
        r = await c.post("/api/admin/comms/campaigns", headers=auth(token), json=body)
        assert r.status_code == 201
        cid = r.json()["id"]
        assert (await c.post("/api/admin/comms/campaigns", headers=auth(token), json=body)).json()["id"] == cid
        await set_user(people[2][0], tender_alerts_opt_in=True)
        await _run_jobs()
        await campaigns.run_campaign({"id": cid})
        assert [len(to(sent, e)) for _, e in people] == [1, 1, 1, 0]
        assert "/tenders" in to(sent, people[0][1])[0]["htmlContent"] and "Unsubscribe" in to(sent, people[0][1])[0]["htmlContent"]
        got = next(x for x in (await c.get("/api/admin/comms/campaigns", headers=auth(token))).json() if x["id"] == cid)
        assert got["status"] == "sent" and got["results"]["members"]["held_out"] == 1 and got["sent_count"] == got["total_recipients"]
        # A second campaign the same day waits for the people who already got one.
        r = await c.post("/api/admin/comms/campaigns", headers=auth(token), json={**body, "holdout_pct": 0, "idempotency_key": uuid.uuid4().hex})
        await _run_jobs()
        assert len(to(sent, people[0][1])) == 1
        assert (await c.post(f"/api/admin/comms/campaigns/{r.json()['id']}/cancel", headers=auth(token))).json()["status"] == "cancelled"
        assert (await c.post(f"/api/admin/comms/campaigns/{cid}/cancel", headers=auth(token))).status_code == 409


async def test_a_campaign_stops_after_ten_failures_and_can_go_on(monkeypatch):
    await set_control()
    _, _, token = await company(role="superadmin")
    async with db_session() as db:
        c = EmailCampaign(subject="s", body_markdown="hello", segment="paying", status="sending", scheduled_at=datetime.utcnow())
        db.add(c)
        await db.flush()
        db.add_all([CampaignMember(campaign_id=c.id, address=f"f{n:02d}_{uuid.uuid4().hex[:6]}@example.in") for n in range(12)])
        await db.commit()
        cid = c.id
    tried = []

    async def fail(self, to_email, *a, **kw):
        tried.append(to_email)
        return {"success": False, "error": "daily limit"}
    monkeypatch.setattr(EmailService, "send_broadcast_email", fail)
    await campaigns.run_campaign({"id": str(cid)})
    assert len(tried) == 10

    async def works(self, to_email, *a, **kw):
        return {"success": True, "status": "sent"}
    monkeypatch.setattr(EmailService, "send_broadcast_email", works)
    async with client() as c:
        assert (await c.post(f"/api/admin/comms/campaigns/{cid}/continue", headers=auth(token))).status_code == 200
        await _run_jobs()
    async with db_session() as db:
        done = await db.get(EmailCampaign, cid)
        assert (done.status, done.sent_count, done.failed_count) == ("sent", 12, 0)


async def test_a_campaign_waits_for_its_time_and_the_hours(monkeypatch):
    await set_control()
    async with db_session() as db:
        later = EmailCampaign(subject="later", body_markdown="hello", segment="paying", status="scheduled", scheduled_at=datetime.utcnow() + timedelta(hours=2))
        now = EmailCampaign(subject="now", body_markdown="hello", segment="paying", status="scheduled", scheduled_at=datetime.utcnow())
        db.add_all([later, now])
        await db.commit()
        monkeypatch.setattr(limits, "in_hours", lambda *a: False)
        await campaigns.start_due(db)
        queued = select(Job.payload["id"].astext).where(Job.kind == campaigns.KIND)
        assert str(now.id) not in (await db.execute(queued)).scalars().all()
        monkeypatch.setattr(limits, "in_hours", lambda *a: True)
        await campaigns.start_due(db)
        await campaigns.start_due(db)
        ids = (await db.execute(queued)).scalars().all()
        assert ids.count(str(now.id)) == 1 and str(later.id) not in ids
        await db.execute(update(EmailCampaign).where(EmailCampaign.id.in_((later.id, now.id))).values(status="cancelled"))
        await db.commit()


async def test_admin_sees_and_changes_every_message(sent):
    _, _, owner = await company()
    _, uid, token = await company(role="superadmin")
    h = auth(token)
    async with client() as c:
        for path in ("messages", "health", "campaigns", "suppressions", "audience"):
            assert (await c.get(f"/api/admin/comms/{path}", headers=auth(owner))).status_code == 403
            assert (await c.get(f"/api/admin/comms/{path}", headers=h)).status_code == 200
        r = (await c.get("/api/admin/comms/messages", headers=h)).json()
        by = {m["key"]: m for m in r["messages"]}
        assert by["tender_digest"]["email"] and by["tender_digest"]["whatsapp"] is True and by["weekly_summary"]["whatsapp"] is None
        assert by["tender_digest"]["whatsapp_template"]["price_inr"] == 1.02 and by["reminders"]["whatsapp_template"]["price_inr"] == 0.14
        assert (await c.patch("/api/admin/comms/messages/otp", headers=h, json={"email": False})).status_code == 422
        assert (await c.patch("/api/admin/comms/messages/nope", headers=h, json={"email": False})).status_code == 404
        assert (await c.patch("/api/admin/comms/messages/weekly_summary", headers=h, json={"email": False})).json()["email"] is False
        assert (await c.patch("/api/admin/comms/control", headers=h, json={"digest_hour": "25:00"})).status_code == 422
        assert (await c.patch("/api/admin/comms/control", headers=h, json={"nonsense": 1})).status_code == 422
        assert (await c.patch("/api/admin/comms/control", headers=h, json={"digest_hour": "07:00"})).json()["digest_hour"] == "07:00"
        words = {**by["no_alert"]["text"], "heading": "Hello {name} <b>"}
        p = (await c.post("/api/admin/comms/messages/no_alert/preview", headers=h, json={"text": words})).json()
        assert "Hello Asha &lt;b&gt;" in p["html"]
        assert (await c.post("/api/admin/comms/messages/no_alert/test", headers=h, json={"text": words})).json()["success"]
        assert sent[-1]["subject"].startswith("[TEST]") and sent[-1]["to"][0]["email"] == (await user_of(uid)).email
        health = (await c.get("/api/admin/comms/health", headers=h)).json()
        assert health["whatsapp"]["mode"] == "dry_run" and stats.brevo_secret() in health["email"]["webhook_url"]


async def test_links_fall_back_while_the_domain_is_not_ours(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "public_app_url", "https://bidbharo.com")
    monkeypatch.setattr(links, "_configured", None)
    answers = {"https://bidbharo.com": False}

    async def ours(base):
        return answers[base]
    monkeypatch.setattr(links, "_is_our_site", ours)
    await links.check_site(force=True)
    assert s.public_app_url == "https://bidbharo.com"  # only production looks
    monkeypatch.setattr(s, "app_env", "production")
    await links.check_site(force=True)
    assert links.url("/find") == links.FALLBACK_SITE + "/find"
    answers["https://bidbharo.com"] = True
    await links.check_site(force=True)
    assert links.url("/find") == "https://bidbharo.com/find"


async def test_new_tips_wait_for_the_admin_to_switch_them_on():
    async with db_session() as db:
        control.forget()
        assert not await control.is_on("win_back", "email", db)
        assert await control.is_on("lifecycle_day1", "email", db) and await control.is_on("tender_digest", "email", db)
        await control.save_override(db, "win_back", {"email": True}, None)
        assert await control.is_on("win_back", "email", db)
