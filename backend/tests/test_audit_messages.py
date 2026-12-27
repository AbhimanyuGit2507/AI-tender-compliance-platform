"""What the audit of messages, alerts and the scheduler found: nobody twice, nobody left out, nobody who said no."""
from __future__ import annotations

import asyncio
import base64
import json
import time
import uuid
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select, update

from app.core.config import get_settings
from app.models import (CampaignMember, ConsentEvent, EmailCampaign, EmailLog, Job, NewsletterSubscriber, Notification, SavedSearch, Tenant,
                        Tender, User, WhatsAppLog)
from app.services import alerts as alerts_svc
from app.services import reminders, scheduler, whatsapp_service
from app.services.email.tokens import make_token
from app.services.email_service import EmailService
from app.services.lifecycle_emails import run_lifecycle_emails
from app.services.messages import campaigns, control, limits, links
from app.services.scheduler import today_ist
from tests.platform_helpers import auth, client, company, db_session, join
from tests.test_messages import (_feed, _listing, _live, _meta, _text, clean_settings, no_other_alerts, sent, set_control,  # noqa: F401
                                 set_user, to, user_of)

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture(autouse=True)
async def nobody_else():
    """People, subscribers and jobs left by other tests take no part."""
    async with db_session() as db:
        await db.execute(update(User).values(marketing_opt_in=False, newsletter_opt_in=False))
        await db.execute(update(NewsletterSubscriber).values(is_active=False))
        await db.execute(update(EmailCampaign).where(EmailCampaign.status.in_(("scheduled", "sending"))).values(status="cancelled"))
        await db.execute(delete(Job).where(Job.kind.in_((campaigns.KIND, "daily_digest", "daily_reminders"))))
        await db.commit()


async def readers(n: int, **values) -> list[tuple[uuid.UUID, str]]:
    out = []
    for _ in range(n):
        _, uid, _ = await company()
        await set_user(uid, **{"marketing_opt_in": True, **values})
        out.append((uid, (await user_of(uid)).email))
    return out


async def campaign(**kw) -> uuid.UUID:
    async with db_session() as db:
        c = EmailCampaign(**{"subject": "Hello all", "body_markdown": "Body text", "segment": "all_users", "status": "scheduled",
                             "scheduled_at": datetime.utcnow(), "total_recipients": 0, "sent_count": 0, "failed_count": 0, **kw})
        db.add(c)
        await db.commit()
        return c.id


async def state(cid) -> tuple[str, dict[str, int]]:
    async with db_session() as db:
        c = await db.get(EmailCampaign, cid)
        return c.status, (await campaigns.results(db, c))["members"]


def slow_or_failing(monkeypatch, fails=lambda email: False, wait: float = 0):
    """The real sender behind a server that is slow, answers 500, or dies (fails returns an exception)."""
    real = EmailService._send_brevo_email

    async def send(self, to_email, *a, **k):
        await asyncio.sleep(wait)
        bad = fails(to_email)
        if isinstance(bad, BaseException):
            raise bad
        return {"success": False, "error": "HTTP 500"} if bad else await real(self, to_email, *a, **k)
    monkeypatch.setattr(EmailService, "_send_brevo_email", send)


# ── 1, 8: campaigns ──

async def test_two_runs_of_one_campaign_write_to_each_person_once(monkeypatch, sent):
    await set_control()
    people = await readers(6)
    slow_or_failing(monkeypatch, wait=0.03)
    cid = str(await campaign())
    first = asyncio.create_task(campaigns.run_campaign({"id": cid}))
    await asyncio.sleep(0.1)
    assert (await campaigns.run_campaign({"id": cid}))["busy"] == 1  # the next hour's job
    await first
    assert [len(to(sent, e)) for _, e in people] == [1] * 6


async def test_someone_a_stopped_server_was_writing_to_is_never_written_to_again(monkeypatch, sent):
    await set_control()
    people = await readers(3)
    order = sorted(e for _, e in people)
    cid = await campaign()
    dies = {order[1]}
    slow_or_failing(monkeypatch, fails=lambda e: asyncio.CancelledError() if e in dies else False)
    with pytest.raises(asyncio.CancelledError):
        await campaigns.run_campaign({"id": str(cid)})
    dies.clear()
    await campaigns.run_campaign({"id": str(cid)})
    assert [len(to(sent, e)) for e in order] == [1, 0, 1]  # it may have gone out: we cannot know
    assert await state(cid) == ("sent", {"sent": 2, "unknown": 1})


async def test_what_the_log_knows_about_an_interrupted_send_is_used(sent):
    await set_control()
    cid = await campaign(status="sending")
    gone, went, broke = (f"{k}_{uuid.uuid4().hex[:8]}@example.in" for k in ("gone", "went", "broke"))
    async with db_session() as db:
        db.add_all([CampaignMember(campaign_id=cid, address=a, status="sending") for a in (gone, went, broke)])
        db.add_all([EmailLog(recipient_email=a, subject="s", template_type="broadcast", status=s, related_id=campaigns.log_id(cid, a))
                    for a, s in ((went, "sent"), (broke, "failed"))])
        await db.commit()
    await campaigns.run_campaign({"id": str(cid)})
    assert await state(cid) == ("partial", {"unknown": 1, "sent": 1, "failed": 1}) and sent == []
    async with db_session() as db:
        await campaigns.go_on(db, await db.get(EmailCampaign, cid))
    await campaigns.run_campaign({"id": str(cid)})
    assert [m["to"][0]["email"] for m in sent] == [broke]
    assert await state(cid) == ("sent", {"unknown": 1, "sent": 2})


async def test_a_tip_and_a_campaign_at_the_same_moment_are_one_message(monkeypatch, sent):
    await set_control()
    people = await readers(5, created_at=datetime.utcnow() - timedelta(days=1, hours=2))
    slow_or_failing(monkeypatch, wait=0.02)
    await asyncio.gather(campaigns.run_campaign({"id": str(await campaign())}), run_lifecycle_emails())
    assert [len(to(sent, e)) for _, e in people] == [1] * 5


async def test_a_campaign_that_starts_late_still_has_its_three_days(monkeypatch, sent):
    await set_control(marketing_per_week=0)
    people = await readers(2)
    cid = await campaign(scheduled_at=datetime.utcnow() - timedelta(days=4))  # it was paused, or the server slept
    await campaigns.run_campaign({"id": str(cid)})
    assert await state(cid) == ("sending", {"waiting": 2})
    async with db_session() as db:
        await db.execute(update(EmailCampaign).where(EmailCampaign.id == cid).values(scheduled_at=datetime.utcnow() - timedelta(days=3, hours=1)))
        await db.commit()
    await campaigns.run_campaign({"id": str(cid)})
    assert await state(cid) == ("partial", {"late": 2}) and sent == []  # never "sent" when people were left out
    await set_control(marketing_per_week=2)
    async with db_session() as db:
        await campaigns.go_on(db, await db.get(EmailCampaign, cid))
    await campaigns.run_campaign({"id": str(cid)})
    assert await state(cid) == ("sent", {"sent": 2}) and all(len(to(sent, e)) == 1 for _, e in people)


async def test_a_campaign_does_not_start_while_campaigns_are_switched_off(sent):
    await set_control()
    await readers(1)
    cid = await campaign(scheduled_at=datetime.utcnow() - timedelta(days=5))
    async with db_session() as db:
        await control.save_override(db, "broadcast", {"email": False}, None)
        await campaigns.start_due(db)
        await db.commit()
        assert (await db.execute(select(func.count()).select_from(Job).where(Job.kind == campaigns.KIND))).scalar_one() == 0
    await campaigns.run_campaign({"id": str(cid)})
    assert await state(cid) == ("scheduled", {}) and sent == []


# ── 2: a no to the newsletter ──

async def test_a_no_to_the_newsletter_counts_wherever_it_was_given(sent):
    from app.api.messages import _one_report
    await set_control(marketing_per_week=0)  # the members are fixed, nobody has room yet
    tag = uuid.uuid4().hex[:8]
    by_brevo, by_link, stays = (f"{k}_{tag}@example.in" for k in ("brevo", "link", "stays"))
    _, uid, token = await company(email=f"user_{tag}@example.in")
    _, uid2, token2 = await company(email=f"old_{tag}@example.in")
    async with db_session() as db:
        db.add_all([NewsletterSubscriber(email=e, is_active=True) for e in (by_brevo, by_link, stays, f"user_{tag}@example.in", f"old_{tag}@example.in")])
        await db.commit()
    await set_user(uid, newsletter_opt_in=True)
    await set_user(uid2, newsletter_opt_in=True)
    cid = str(await campaign(segment="newsletter"))
    await campaigns.run_campaign({"id": cid})
    async with db_session() as db:
        for e in (by_brevo, f"user_{tag}@example.in"):
            await _one_report(db, {"event": "unsubscribed", "email": e})
        await db.commit()
    async with client() as c:
        assert (await c.post(links.off_url(by_link, "news").removeprefix(links.url("")))).status_code == 200
        r = await c.patch("/api/newsletter/preferences", headers=auth(token2), json={
            "marketing_opt_in": False, "tender_alerts_opt_in": True, "newsletter_opt_in": False})
        assert r.status_code == 200
    await set_control(marketing_per_week=2)
    await campaigns.run_campaign({"id": cid})
    await campaigns.run_campaign({"id": str(await campaign(segment="newsletter"))})
    assert {m["to"][0]["email"] for m in sent} == {stays}
    async with db_session() as db:
        active = (await db.execute(select(NewsletterSubscriber.email).where(NewsletterSubscriber.is_active.is_(True)))).scalars().all()
        assert active == [stays]
        assert (await db.execute(select(ConsentEvent.granted).where(ConsentEvent.address == by_brevo))).scalars().all() == [False]


async def test_a_campaign_skips_an_address_nobody_confirmed(sent):
    await set_control()
    (_, known), (_, typed) = (*await readers(1), *await readers(1, email_verified=False))
    await campaigns.run_campaign({"id": str(await campaign())})
    assert len(to(sent, known)) == 1 and to(sent, typed) == []


# ── 3, 4, 5, 11: reminders ──

async def tender(tenant_id, days: int, title: str = "Road work") -> uuid.UUID:
    async with db_session() as db:
        t = Tender(tenant_id=tenant_id, title=title, status="ready", bid_stage="new",
                   closing_at=datetime.combine(today_ist() + timedelta(days=days), datetime.min.time()) + timedelta(hours=23, minutes=59))
        db.add(t)
        await db.commit()
        return t.id


async def test_a_colleague_whose_reminder_failed_gets_it_on_the_next_run_and_the_others_do_not(monkeypatch, sent):
    tenant_id, one, _ = await company()
    _, two, _ = await company()
    await join(two, tenant_id, "member")
    first, second = (await user_of(one)).email, (await user_of(two)).email
    await tender(tenant_id, 1)
    down = {second}
    slow_or_failing(monkeypatch, fails=lambda e: e in down)
    await reminders.run_daily_reminders()
    assert (len(to(sent, first)), len(to(sent, second))) == (1, 0)
    down.clear()
    await reminders.run_daily_reminders()
    await reminders.run_daily_reminders()
    assert (len(to(sent, first)), len(to(sent, second))) == (1, 1)


async def test_a_restart_in_the_middle_of_the_reminders_repeats_nobody(monkeypatch, sent):
    emails = []
    for _ in range(3):
        tenant_id, uid, _ = await company()
        await tender(tenant_id, 1)
        emails.append((await user_of(uid)).email)
    tries = []

    def third(email):
        tries.extend([email] if email in emails else [])
        return asyncio.CancelledError() if email in emails and len(tries) == 3 else False
    slow_or_failing(monkeypatch, fails=third)
    with pytest.raises(asyncio.CancelledError):
        await reminders.run_daily_reminders()
    await reminders.run_daily_reminders()
    assert [len(to(sent, e)) for e in emails] == [1, 1, 1]


async def test_a_reminder_sent_a_day_late_says_what_is_true_that_day(monkeypatch, sent):
    tenant_id, uid, _ = await company()
    email = (await user_of(uid)).email
    closed = await tender(tenant_id, 0, "Bridge at Pune")
    await tender(tenant_id, 6, "School at Nashik")
    down = {email}
    slow_or_failing(monkeypatch, fails=lambda e: e in down)
    await reminders.run_daily_reminders()
    down.clear()
    async with db_session() as db:  # one day later
        await db.execute(update(Notification).where(Notification.tenant_id == tenant_id).values(created_at=datetime.utcnow() - timedelta(days=1)))
        await db.execute(update(Tender).where(Tender.id == closed).values(closing_at=Tender.closing_at - timedelta(days=1)))
        await db.commit()
    await reminders.run_daily_reminders({"date": (today_ist() + timedelta(days=1)).isoformat()})
    mail, = to(sent, email)
    assert mail["subject"] == "School at Nashik closes in 5 days" and "Bridge" not in mail["htmlContent"]


async def test_a_suspended_company_gets_nothing_and_costs_nothing(monkeypatch, sent, no_other_alerts):  # noqa: F811
    await set_control()
    calls = []
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: _feed([_listing("T1")], calls))
    tenant_id, uid, _ = await company(credits=100, op="razorpay_purchase")
    await set_user(uid, marketing_opt_in=True, created_at=datetime.utcnow() - timedelta(days=1, hours=2))
    await tender(tenant_id, 1)
    async with db_session() as db:
        db.add(SavedSearch(tenant_id=tenant_id, user_id=uid, name="A", filters={"q": "road"}, seen_irns=[]))
        await db.execute(update(Tenant).where(Tenant.id == tenant_id).values(is_active=False))
        await db.commit()
    await reminders.run_daily_reminders()
    await run_lifecycle_emails()
    await alerts_svc.run_daily_digest({})
    assert to(sent, (await user_of(uid)).email) == [] and calls == []


# ── 6, 7: alerts ──

async def alert(tenant_id, uid, name="A", **kw) -> uuid.UUID:
    async with db_session() as db:
        s = SavedSearch(**{"tenant_id": tenant_id, "user_id": uid, "name": name, "seen_irns": [], "filters": {"words": "road"}, **kw})
        db.add(s)
        await db.commit()
        return s.id


async def row(search_id) -> SavedSearch:
    async with db_session() as db:
        return await db.get(SavedSearch, search_id)


async def on_whatsapp(uid):
    await set_user(uid, whatsapp_phone=f"+9198{uuid.uuid4().int % 10**8:08d}", whatsapp_opt_in=True, whatsapp_verified_at=datetime.utcnow())
    async with db_session() as db:
        await control.save_override(db, "tender_digest", {"whatsapp": True}, None)


async def test_a_tender_on_a_whatsapp_alert_still_comes_by_email_from_the_other(monkeypatch, sent, no_other_alerts):  # noqa: F811
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: _feed([_listing("T1")], []))
    tenant_id, uid, _ = await company(credits=100, op="razorpay_purchase")
    await on_whatsapp(uid)
    await alert(tenant_id, uid, "Chat", email_digest=False, whatsapp=True, created_at=datetime.utcnow() - timedelta(hours=1))
    await alert(tenant_id, uid, "Mail", filters={"words": "road, cement"})
    await alerts_svc.run_daily_digest({})
    mail, = to(sent, (await user_of(uid)).email)
    assert "T1" in mail["htmlContent"]
    async with db_session() as db:
        assert (await db.execute(select(func.count()).select_from(WhatsAppLog).where(WhatsAppLog.user_id == uid))).scalar_one() == 1


async def test_matches_whatsapp_could_not_bring_come_again(monkeypatch, sent, no_other_alerts):  # noqa: F811
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: _feed([_listing("T1")], []))
    _live(monkeypatch, [])
    await set_control(whatsapp_monthly_inr=0)
    tenant_id, uid, _ = await company(credits=100, op="razorpay_purchase")
    await on_whatsapp(uid)
    chat = await alert(tenant_id, uid, email_digest=False, whatsapp=True)
    await alerts_svc.run_daily_digest({})
    assert (await row(chat)).seen_irns == [] and (await row(chat)).new_count == 1
    await set_control(whatsapp_monthly_inr=500_000)
    await alerts_svc.run_daily_digest({})
    assert (await row(chat)).seen_irns == ["T1"]


async def test_an_alert_with_no_channel_shows_its_matches_in_the_app(monkeypatch, sent, no_other_alerts):  # noqa: F811
    calls = []
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: _feed([_listing("T1")], calls))
    tenant_id, uid, token = await company(credits=100, op="razorpay_purchase")
    await alert(tenant_id, uid, email_digest=False)
    # Alerts made for email rest while the person has them switched off: nobody asked for those searches.
    other, uid2, _ = await company(credits=100, op="razorpay_purchase")
    await set_user(uid2, tender_alerts_opt_in=False)
    await alert(other, uid2, filters={"words": "bridge"})
    await alerts_svc.run_daily_digest({})
    async with client() as c:
        item, = (await c.get("/api/alerts/searches", headers=auth(token))).json()
    assert item["new_count"] == 1 and item["last_match_at"] and sent == [] and len(calls) == 1


async def test_two_late_digests_are_one_email(monkeypatch, sent, no_other_alerts):  # noqa: F811
    monkeypatch.setattr("app.services.messages.once.WAIT_SECONDS", 0.05)
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: _feed([_listing("T1")], []))
    slow_or_failing(monkeypatch, wait=0.05)
    await set_control(second_digest_hour="00:00")  # both hours have passed when the server wakes up
    tenant_id, uid, _ = await company(credits=100, op="razorpay_purchase")
    await alert(tenant_id, uid, frequency="twice")
    day = today_ist().isoformat()
    await asyncio.gather(alerts_svc.run_daily_digest({"date": day}), alerts_svc.run_daily_digest({"date": day, "slot": "afternoon"}))
    assert len(to(sent, (await user_of(uid)).email)) == 1


async def test_a_digest_that_starts_again_keeps_to_the_days_free_calls(monkeypatch, sent, no_other_alerts):  # noqa: F811
    calls = []
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: _feed([_listing("T1")], calls))
    await set_control(free_alert_calls=2)
    for n in range(4):
        tenant_id, uid, _ = await company()
        await alert(tenant_id, uid, filters={"q": f"road {n}"})
    for _ in range(2):
        await alerts_svc.run_daily_digest({"date": today_ist().isoformat()})
    assert len(calls) == 2 and len(sent) == 2


async def test_a_digest_mailed_just_before_a_restart_is_not_mailed_again(monkeypatch, sent, no_other_alerts):  # noqa: F811
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: _feed([_listing("T1")], []))
    tenant_id, uid, _ = await company(credits=100, op="razorpay_purchase")
    a = await alert(tenant_id, uid)
    await alerts_svc.run_daily_digest({"date": today_ist().isoformat()})
    async with db_session() as db:  # the server stopped before it could note what the alert had shown
        await db.execute(update(SavedSearch).where(SavedSearch.id == a).values(seen_irns=[], last_run_at=None))
        await db.commit()
    await alerts_svc.run_daily_digest({"date": today_ist().isoformat()})
    assert len(sent) == 1 and (await row(a)).seen_irns == ["T1"]


async def test_not_for_me_never_widens_an_alert():
    learn = lambda value, reason, v: alerts_svc.learn({"value": value}, reason, value=v, state=None, words=[])[0]["value"]  # noqa: E731
    assert learn("-1000000", "too_big", 4e6) == "-1000000" and learn("-9000000", "too_big", 4e6) == "-3999999"
    assert learn("5000000-", "too_small", 1e6) == "5000000-" and learn("-", "too_small", 1e6) == "1000001-"
    for bad in ({"value": "nan-"}, {"value": "-inf"}, {"emd_max": "²"}):
        with pytest.raises(ValueError):
            alerts_svc.validate_filters(bad)


# ── 9: the older broadcast button ──

async def test_the_older_broadcast_keeps_the_same_rules_and_answers(monkeypatch, sent):
    await set_control()
    (_, email), = await readers(1)
    _, _, token = await company(role="superadmin")
    async with client() as c:
        async def send(key):
            return await c.post("/api/admin/comms/broadcast", headers=auth(token), json={
                "subject": "Offer", "body": "Some news", "segment": "all_users", "idempotency_key": key})
        with monkeypatch.context() as m:
            m.setattr(limits, "in_hours", lambda *a: False)
            night = uuid.uuid4().hex
            r = await send(night)
            assert r.status_code == 200 and sent == []
            assert r.json() == {"id": r.json()["id"], "segment": "all_users", "total_recipients": 0, "sent_count": 0, "failed_count": 0, "status": "scheduled"}
        r = (await send(night)).json()
        assert (r["status"], r["total_recipients"], r["sent_count"]) == ("sent", 1, 1) and len(to(sent, email)) == 1
        r = (await send(uuid.uuid4().hex)).json()  # a second one the same day waits, like any campaign
        assert (r["status"], r["sent_count"]) == ("sending", 0) and len(to(sent, email)) == 1
        assert (await c.post("/api/admin/comms/broadcast", headers=auth(token), json={
            "subject": "Offer", "body": "Some news", "segment": "nobody", "idempotency_key": uuid.uuid4().hex})).status_code == 422


# ── 10, 12 and smaller ones ──

async def test_a_zero_is_written_as_a_zero():
    assert control.fill("{credits} left, {done} of 3, {name}{gone}", {"credits": 0, "done": 0, "name": None}) == "0 left, 0 of 3, "


async def test_opening_an_unsubscribe_link_asks_and_the_button_does_it():
    _, uid, _ = await company()
    await set_user(uid, marketing_opt_in=True, newsletter_opt_in=True)
    email = (await user_of(uid)).email
    weekly = "/api/newsletter/weekly-summary/off?token=" + make_token(email, "weekly_summary_off")
    news = "/api/newsletter/unsubscribe?token=" + make_token(email, "newsletter_unsubscribe")
    async with client() as c:
        for link in (weekly, news):
            page = await c.get(link)
            assert page.status_code == 200 and "Stop them" in page.text and "method='post'" in page.text
        u = await user_of(uid)
        assert u.weekly_summary_opt_in and u.marketing_opt_in and u.newsletter_opt_in
        one_click = {"data": {"List-Unsubscribe": "One-Click"}}  # what Gmail posts
        assert (await c.post(weekly, **one_click)).status_code == 200
        r = await c.post(news, **one_click)
        assert r.status_code == 200 and r.json()["success"] is True
        assert "Stopped" in (await c.post(news, headers={"Accept": "text/html"})).text
    u = await user_of(uid)
    assert not (u.weekly_summary_opt_in or u.marketing_opt_in or u.newsletter_opt_in)


async def test_a_short_message_that_begins_with_a_stop_word_stops(monkeypatch):
    _live(monkeypatch, [])
    phone = f"+9198{uuid.uuid4().int % 10**8:08d}"
    _, uid, _ = await company()
    async with client() as c:
        for text, stops in (("STOP.", True), ("Stop please", True), ("Please stop", True), ("stop all", True), ("Opt-out", True), ("बंद करो!", True),
                            ("Band karo bhai", True), ("When will the work stop?", False),
                            ("Cancel the old pump house tender and tell me when it is out again", False)):
            await set_user(uid, whatsapp_phone=phone, whatsapp_opt_in=True, whatsapp_verified_at=datetime.utcnow())
            assert (await _meta(c, _text(phone, text))).status_code == 200
            assert (await user_of(uid)).whatsapp_opt_in is not stops, text


async def test_whatsapp_carries_the_whole_message_the_form_allows(monkeypatch):
    sent_params = []
    _live(monkeypatch, sent_params)
    await whatsapp_service.get_whatsapp_service().send_template("+919876543210", "offer_update", ["Asha", "x" * 600, "l"])
    assert "x" * 600 in str(sent_params)


async def test_odd_input_is_refused_not_a_server_error():
    body = base64.urlsafe_b64encode(json.dumps({"s": "a", "p": "msg_manage", "e": int(time.time()) + 999}).encode()).decode().rstrip("=")
    _, _, token = await company(role="superadmin")
    async with client() as c:
        for path in (f"/api/messages/manage?token={body}.é", "/api/blog/posts?q=%00", "/api/blog/posts/%00",
                     "/api/blog/posts?offset=99999999999999999999", "/api/admin/tenants?page=999999999999999999"):
            assert 400 <= (await c.get(path, headers=auth(token))).status_code < 500, path


async def test_unticking_everything_leaves_a_record_for_each():
    _, uid, _ = await company()
    email = (await user_of(uid)).email
    async with client() as c:
        assert (await c.post(links.manage_url(email).removeprefix(links.url("")), data={})).status_code == 200
    async with db_session() as db:
        said = set((await db.execute(select(ConsentEvent.purpose).where(ConsentEvent.user_id == uid, ConsentEvent.granted.is_(False)))).scalars())
    assert {"tender_alerts", "deadlines", "updates", "weekly_summary"} <= said


# ── The scheduler ──

@pytest.mark.parametrize("hour, used", [("09:00", "09:30"), ("20:00", "09:30"), ("9:45", "09:45"), ("soon", "10:30"), ("", "10:30")])
async def test_a_wrong_hour_in_the_settings_never_stops_the_scheduler(monkeypatch, hour, used):
    monkeypatch.setattr(get_settings(), "lifecycle_hour_ist", hour)
    monkeypatch.setattr(get_settings(), "reconcile_hour_ist", hour)
    assert (await control.get_control()).lifecycle_hour == used
    late = datetime.combine(today_ist() + timedelta(days=300 + len(hour)), datetime.min.time(), scheduler.IST) + timedelta(hours=23)
    made = await scheduler.tick(late)
    day = late.date().isoformat()
    assert {f"{p}:{day}" for p in ("digest", "digest-2", "reminders", "lifecycle", "ledger-reconcile")} <= set(made) | await _keys(day)


async def _keys(day: str) -> set[str]:
    async with db_session() as db:
        return set((await db.execute(select(Job.dedupe_key).where(Job.dedupe_key.like(f"%:{day}")))).scalars())


async def test_one_failing_entry_does_not_hold_up_the_others(monkeypatch):
    real = scheduler.enqueue_daily

    async def enqueue(db, kind, prefix, day):
        if prefix == "digest":
            await db.execute(select(func.nextval("no_such_sequence")))
        return await real(db, kind, prefix, day)

    async def broken(*a):
        raise RuntimeError("no")
    monkeypatch.setattr(scheduler, "enqueue_daily", enqueue)
    monkeypatch.setattr(campaigns, "start_due", broken)
    late = datetime.combine(today_ist() + timedelta(days=400 + uuid.uuid4().int % 5000), datetime.min.time(), scheduler.IST) + timedelta(hours=23)
    made = {k.rpartition(":")[0] for k in await scheduler.tick(late)}
    assert {"reminders", "lifecycle", "ledger-reconcile"} <= made and "digest" not in made
