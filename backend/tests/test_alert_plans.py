"""What a pack, a pass and no purchase give in tender alerts; WhatsApp limits; NEW; moved dates; the monthly report; the search cap."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

import httpx
import pytest
from sqlalchemy import delete, select, update

from app.core.config import get_settings
from app.models import (AlertUse, CreditLedgerEntry, EmailLog, Instrument, LLMCall, Notification, SavedSearch, Tenant, TenantEntitlement, Tender,
                        User, WhatsAppLog)
from app.services import alerts as alerts_svc
from app.services import credits, monthly_report, reminders, scheduler, watches
from app.services.scheduler import IST, today_ist
from app.services.tender_feed import ITRClient
from tests.platform_helpers import auth, client, company, db_session
from tests.test_messages import (_feed, _listing, _live, _meta, _text, clean_settings, no_other_alerts, sent, set_user, to,  # noqa: F401
                                 user_of)

pytestmark = pytest.mark.asyncio


async def bought(tenant_id, amount: int, days_ago: int = 0) -> None:
    async with db_session() as db:
        db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type="razorpay_purchase", credits_delta=amount,
                                 idempotency_key=f"rzp-{uuid.uuid4().hex}", created_at=datetime.utcnow() - timedelta(days=days_ago)))
        await db.commit()


async def give_pass(tenant_id) -> None:
    async with db_session() as db:
        now = datetime.utcnow()
        db.add(TenantEntitlement(tenant_id=tenant_id, kind="unlimited_alerts", order_id=uuid.uuid4().hex, starts_at=now,
                                 expires_at=now + timedelta(days=200)))
        await db.commit()


async def alert(tenant_id, uid, name: str, n: int = 0, **kw) -> uuid.UUID:
    async with db_session() as db:
        s = SavedSearch(tenant_id=tenant_id, user_id=uid, name=name, seen_irns=[], **{
            "filters": {"words": name}, "created_at": datetime.utcnow() + timedelta(seconds=n), **kw})
        db.add(s)
        await db.commit()
        return s.id


async def plan_of(tenant_id) -> credits.AlertPlan | None:
    async with db_session() as db:
        one, every = await credits.alert_plans(db, tenant_id), await credits.alert_plans(db)
    assert one.get(tenant_id) == every.get(tenant_id)
    return one.get(tenant_id)


async def use(tenant_id, n: int, days_ago: int = 0) -> None:
    async with db_session() as db:
        db.add(AlertUse(tenant_id=tenant_id, searches=n, created_at=datetime.utcnow() - timedelta(days=days_ago)))
        await db.commit()


def days_left(at: datetime) -> int:
    return round((at - datetime.utcnow()).total_seconds() / 86400)


async def test_each_pack_gives_a_number_of_searches_for_a_year():
    for amount, searches in ((100, 10), (120, 10), (500, 50), (600, 50), (1500, 100), (1800, 100)):
        tenant_id, _, _ = await company()
        assert await plan_of(tenant_id) is None
        await bought(tenant_id, amount)
        p = await plan_of(tenant_id)
        assert (p.kind, p.searches, p.given, days_left(p.until)) == ("pack", searches, searches, 365)
    # Packs add up; what is used is gone, and never goes below zero.
    await bought(tenant_id, 100)
    await use(tenant_id, 30)
    p = await plan_of(tenant_id)
    assert (p.searches, p.given) == (80, 110)
    await use(tenant_id, 90)
    assert (await plan_of(tenant_id)).searches == 0
    # A new pack after that gives all of its searches.
    await bought(tenant_id, 500)
    assert (await plan_of(tenant_id)).searches == 50


async def test_searches_of_a_year_ago_end_and_do_not_use_up_a_newer_pack():
    tenant_id, _, _ = await company()
    await bought(tenant_id, 500, days_ago=400)
    assert await plan_of(tenant_id) is None
    await use(tenant_id, 45, days_ago=200)  # taken from the first pack, which was open then
    await bought(tenant_id, 100, days_ago=100)
    await use(tenant_id, 3, days_ago=50)    # still the first
    await use(tenant_id, 4, days_ago=10)    # the first has ended
    p = await plan_of(tenant_id)
    assert (p.searches, p.given, days_left(p.until)) == (6, 10, 265)


async def test_companies_of_one_owner_share_and_a_pass_is_its_own():
    first, uid, _ = await company()
    second, third = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add_all([Tenant(id=t, name="Other", credit_balance=0, allowance_tenant_id=first) for t in (second, third)])
        await db.commit()
    await bought(first, 100)
    assert (await plan_of(second)).searches == 10
    await bought(second, 500)
    await use(second, 5)
    p = await plan_of(third)
    assert (p.searches, p.given, p.pool) == (55, 60, first)
    await give_pass(third)
    assert (await plan_of(third)).kind == "pass" and (await plan_of(first)).kind == "pack"
    async with db_session() as db:
        assert await credits.use_alert_searches(db, third, 3) is None  # the pass takes nothing from the pack
        assert await credits.use_alert_searches(db, first, 3) == 52


async def test_a_pass_runs_fifteen_searches_a_day_and_each_company_has_its_own():
    first, uid, _ = await company()
    second = uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=second, name="Other", credit_balance=0, allowance_tenant_id=first))
        await db.commit()
    await bought(first, 100)
    await give_pass(first)
    await bought(second, 100)

    async def ran(*alerts) -> list[bool]:
        rows = [(SavedSearch(id=uuid.uuid4(), tenant_id=t, filters={"state": "goa", "more_states": more}, frequency=f, email_digest=True),
                 User(tender_alerts_opt_in=True)) for t, f, more in alerts]
        async with db_session() as db:
            ids = alerts_svc.covered(rows, await credits.alert_plans(db, first))
        return [s.id in ids for s, _ in rows]
    assert await ran(*[(first, "daily", "")] * 16) == [True] * 15 + [False]
    # The afternoon is a second search in each state: 2 x 3 states, twice, leave three.
    assert await ran(*[(first, "twice", "delhi, bihar")] * 3, *[(first, "daily", "")] * 4) == [True, True, False, True, True, True, False]
    # The other company's pack is apart from the pass, and runs every alert while it has searches.
    assert await ran(*[(first, "daily", "")] * 16, *[(second, "daily", "")] * 5) == [True] * 15 + [False] + [True] * 5
    await use(second, 60)
    assert await ran((second, "daily", "")) == [False]


async def test_a_pack_counts_down_says_so_and_then_goes_on_free(monkeypatch, sent, no_other_alerts):  # noqa: F811
    calls, n = [], {"n": 0}
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: _feed([_listing(f"P{n['n']}")], calls))
    tenant_id, uid, token = await company()
    email = (await user_of(uid)).email
    await bought(tenant_id, 100)
    await use(tenant_id, 4)
    old = datetime.utcnow() - timedelta(days=30)
    ids = [str(await alert(tenant_id, uid, "road", created_at=old, filters={"words": "road", "state": "goa", "more_states": "bihar"})),
           str(await alert(tenant_id, uid, "canal", created_at=old + timedelta(seconds=1)))]

    async def plan() -> dict:
        async with client() as c:
            return (await c.get("/api/alerts/ideas", headers=auth(token))).json()["plan"]
    assert {k: v for k, v in (await plan()).items() if k != "until"} == {
        "kind": "pack", "searches": 6, "given": 10, "whatsapp_a_week": 2, "running": ids}
    await alerts_svc.run_daily_digest({})
    assert [c["q"] for c in calls] == ["road", "road", "canal"] and (await plan())["searches"] == 3
    assert "Your pack has 3 tender searches left" in to(sent, email)[0]["htmlContent"]
    n["n"] = 1
    await alerts_svc.run_daily_digest({})
    assert len(calls) == 6 and "left. After that" not in to(sent, email)[1]["htmlContent"]
    p = await plan()  # used up: the first alert, like a company that never bought
    assert (p["kind"], p["used"], p["running"]) == ("free", 10, ids[:1])
    async with db_session() as db:
        told = (await db.execute(select(Notification.title).where(Notification.tenant_id == tenant_id))).scalars().all()
    assert told == ["The tender searches of your pack are used"]
    n["n"] = 2
    await alerts_svc.run_daily_digest({})
    assert len(calls) == 6  # ran today already: the free pace is a week
    await bought(tenant_id, 100)
    await alerts_svc.run_daily_digest({})
    assert len(calls) == 9 and (await plan())["searches"] == 7


async def test_the_last_searches_go_to_the_oldest_alerts_and_a_failed_search_costs_nothing(monkeypatch, sent, no_other_alerts):  # noqa: F811
    calls, broken = [], {"on": True}

    def feed():
        if broken["on"]:
            return ITRClient(api_key="k", transport=httpx.MockTransport(lambda r: httpx.Response(500)))
        return _feed([_listing("L1")], calls)
    monkeypatch.setattr(alerts_svc, "get_tender_feed", feed)
    tenant_id, uid, token = await company()
    await bought(tenant_id, 100)
    await use(tenant_id, 8)
    for k in range(4):
        await alert(tenant_id, uid, f"work{k}", k)
    await alerts_svc.run_daily_digest({})
    assert (await plan_of(tenant_id)).searches == 2
    broken["on"] = False
    await alerts_svc.run_daily_digest({})
    assert [c["q"] for c in calls] == ["work0", "work1"] and (await plan_of(tenant_id)).searches == 0
    async with client() as c:
        await give_pass(tenant_id)
        body = (await c.get("/api/alerts/ideas", headers=auth(token))).json()
    assert (body["running"], body["plan"]["kind"], body["plan"]["searches"], len(body["plan"]["running"])) == (None, "pass", 15, 4)


async def whatsapp_on(uid) -> str:
    phone = f"+9196{uuid.uuid4().int % 10**8:08d}"
    await set_user(uid, whatsapp_phone=phone, whatsapp_opt_in=True, whatsapp_verified_at=datetime.utcnow())
    return phone


async def test_new_tenders_on_whatsapp_two_a_week_daily_with_a_pass_and_never_unasked_for_free(monkeypatch, sent, no_other_alerts):  # noqa: F811
    async def digests(uid) -> int:
        async with db_session() as db:
            return len((await db.execute(select(WhatsAppLog.id).where(WhatsAppLog.user_id == uid))).all())

    async def older(uid, days: int) -> None:
        async with db_session() as db:
            await db.execute(update(WhatsAppLog).where(WhatsAppLog.user_id == uid).values(created_at=WhatsAppLog.created_at - timedelta(days=days)))
            await db.commit()

    round_, calls = {"n": 0}, []
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: _feed([_listing(f"D{round_['n']}")], calls))
    people = {}
    for kind in ("free", "pack", "pass"):
        tenant_id, uid, _ = await company()
        await whatsapp_on(uid)
        if kind == "pack":
            await bought(tenant_id, 100)
        if kind == "pass":
            await give_pass(tenant_id)
        await alert(tenant_id, uid, f"{kind} works", whatsapp=True)
        people[kind] = uid
    only_chat, chat_uid, _ = await company()
    await whatsapp_on(chat_uid)
    await bought(only_chat, 100)
    await alert(only_chat, chat_uid, "chat only", whatsapp=True, email_digest=False)
    for n in range(4):
        round_["n"] = n
        await alerts_svc.run_daily_digest({})
        for uid in (*people.values(), chat_uid):
            await older(uid, 1)
    assert [await digests(u) for u in people.values()] == [0, 2, 4]
    assert len(to(sent, (await user_of(people["pack"])).email)) == 4  # the email has them all
    # Nowhere to send to: that alert is not searched, so it costs nothing and its tenders come when there is room.
    assert await digests(chat_uid) == 2 and len([c for c in calls if c["q"] == "chat only"]) == 2
    await older(chat_uid, 7)
    await alerts_svc.run_daily_digest({})
    assert await digests(chat_uid) == 3


async def test_new_on_whatsapp_answers_with_the_latest_matches_without_a_search(monkeypatch, sent, no_other_alerts):  # noqa: F811
    feed_calls = []
    calls = _live(monkeypatch, [])
    rows = [_listing(f"N{n}", title=f"School building {n}") for n in range(8)]
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: _feed(rows, feed_calls))
    tenant_id, uid, _ = await company()
    phone = await whatsapp_on(uid)
    sid = await alert(tenant_id, uid, "school")
    async with client() as c:
        await _meta(c, _text(phone, "New"))
        assert "found nothing new in the last 7 days" in str(calls[-1])
        await alerts_svc.run_daily_digest({})
        searched = len(feed_calls)
        await _meta(c, _text(phone, "NEW please"))
        answer = str(calls[-1])
        assert "School building 0" in answer and "/find/N0" in answer and "2 more: " in answer and "School building 7" not in answer
        async with db_session() as db:  # closed since
            s = await db.get(SavedSearch, sid)
            s.last_matches = [{**s.last_matches[0], "closing_at": "2026-01-01T10:00:00+05:30"}]
            await db.commit()
        await _meta(c, _text(phone, "new"))
        assert "found nothing new" in str(calls[-1])
        before = len(calls)
        await _meta(c, _text(phone, "new prices are too high"))  # about something else
        assert len(calls) == before
        await _meta(c, _text(f"+9195{uuid.uuid4().int % 10**8:08d}", "new"))  # not a number we know
        assert "School" not in str(calls[-1]) and "Write NEW" in str(calls[-1])
    assert len(feed_calls) == searched == 1


async def test_a_moved_date_of_their_own_tender_is_told_and_nothing_is_changed(monkeypatch, sent):  # noqa: F811
    tenant_id, uid, _ = await company()
    today, irn = today_ist(), f"O{uuid.uuid4().hex[:10]}"
    at = datetime.combine(today + timedelta(days=3), datetime.min.time()) + timedelta(hours=15)
    async with db_session() as db:
        t = Tender(tenant_id=tenant_id, title="Hostel at Wai", status="ready", bid_stage="preparing", closing_at=at, summary_jsonb={"itr_irn": irn})
        db.add(t)
        await db.commit()
        tid = t.id
    asked = []

    async def get_tender(feed, i, bucket, cap):
        asked.append(i)
        return {"title": "Hostel at Wai", "dates": {"bid_submission_end": f"{today + timedelta(days=10)}T17:00:00+05:30"}}
    monkeypatch.setattr("app.services.tender_library.get_tender", get_tender)
    monkeypatch.setattr(watches, "get_tender_feed", lambda: object())
    async with db_session() as db:
        await watches.follow(db, uid, tenant_id, irn, {"title": "Hostel at Wai", "closing_at": at.isoformat() + "+05:30"})
    for _ in range(2):
        await reminders.run_daily_reminders({"date": today.isoformat()})
    mail, = to(sent, (await user_of(uid)).email)
    assert mail["subject"] == "Closing date may have changed: Hostel at Wai and 1 more" and irn in asked
    assert "Look for a corrigendum on the portal" in mail["htmlContent"] and f"/tenders/{tid}/changes" in mail["htmlContent"]
    async with db_session() as db:
        assert (await db.get(Tender, tid)).closing_at == at
        assert len((await db.execute(select(Notification.id).where(Notification.tenant_id == tenant_id, Notification.kind == "closing_changed"))).all()) == 1


async def test_the_month_in_numbers_is_a_report_for_who_did_something(sent):  # noqa: F811
    tenant_id, uid, _ = await company(credits=100, op="razorpay_purchase")
    quiet, quiet_uid, _ = await company()
    member_of, muted_uid, _ = await company(credits=100, op="razorpay_purchase")
    await set_user(muted_uid, weekly_summary_opt_in=False)
    inside, before = datetime(2026, 11, 30, 19, 0), datetime(2026, 11, 30, 18, 0)  # India: 1 December 00:30, and 30 November 23:30
    async with db_session() as db:
        read = [Tender(tenant_id=t, title="Road", status="ready", created_at=at) for t, at in (
            (tenant_id, inside), (tenant_id, inside), (tenant_id, before), (member_of, inside), (quiet, before))]
        won = Tender(tenant_id=tenant_id, title="Won", status="ready", created_at=before, bid_stage="won", bid_stage_updated_at=inside)
        db.add_all([*read, won])
        await db.flush()
        for n, (t, op, delta) in enumerate(((read[0], "stage2_eligibility", -25), (read[1], "stage2_eligibility", -25),
                                            (read[1], "refund_stage2_eligibility", 25), (read[0], "stage3_compile", -60))):
            db.add(CreditLedgerEntry(tenant_id=tenant_id, tender_id=t.id, operation_type=op, credits_delta=delta, created_at=inside,
                                     idempotency_key=f"m{n}:{uuid.uuid4().hex}"))
        db.add(Instrument(tenant_id=tenant_id, tender_id=won.id, kind="emd", mode="online", amount_inr=50000, status="refund_due",
                          status_changed_at=inside))
        await db.commit()
    for _ in range(2):
        await monthly_report.run_monthly_report({"date": "2027-01-01"})
    mail, = to(sent, (await user_of(uid)).email)
    assert mail["subject"] == "December 2026 in numbers: your tenders" and "List-Unsubscribe" in mail["headers"]
    for line in ("2 tenders read", "1 eligibility check made", "1 bid file made", "Results: 1 won, 0 lost",
                 "₹50,000 of EMD and guarantees still to come back (1 item)", "85 credits used, 100 left"):
        assert f">{line}</li>" in mail["htmlContent"], line
    assert to(sent, (await user_of(quiet_uid)).email) == [] == to(sent, (await user_of(muted_uid)).email)
    async with db_session() as db:
        found = (await db.execute(select(Notification.title).where(Notification.tenant_id.in_((tenant_id, quiet)), Notification.kind == "monthly_report"))).scalars().all()
    assert found == ["December 2026 in numbers"]


async def test_the_month_is_queued_once_also_when_the_server_slept_on_the_first():
    day = datetime(2098, 3, 2, 12, 0, tzinfo=IST)
    assert "monthly:2098-03-01" in await scheduler.tick(day)
    assert "monthly:2098-03-01" not in await scheduler.tick(day + timedelta(days=1))
    assert not [k for k in await scheduler.tick(day + timedelta(days=30)) if k.startswith("monthly:2098-03")]
    from app.models import Job
    async with db_session() as db:
        await db.execute(delete(Job).where(Job.dedupe_key.like("%:2098-%")))
        await db.commit()


async def test_admins_hear_once_a_day_that_searches_run_out(monkeypatch):
    tenant_id, uid, token = await company(role="admin")
    feed = ITRClient(api_key="k", global_daily_cap=5, transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"total": 0, "tenders": []})))

    async def told() -> list[str]:
        async with db_session() as db:
            return list((await db.execute(select(Notification.title).where(Notification.user_id == uid, Notification.kind == "admin_notice"))).scalars())
    async with db_session() as db:  # another test may have crossed it today
        await db.execute(delete(Notification).where(Notification.kind == "admin_notice"))
        await db.commit()
    for n in range(3):
        await feed.search(q=f"w{n}")
    assert await told() == []
    for n in range(3, 5):
        await feed.search(q=f"w{n}")
    assert await told() == ["Tender searches: 4 of today's 5 are used"]
    async with client() as c:
        searches = (await c.get("/api/admin/comms/health", headers=auth(token))).json()["searches"]
    assert searches["cap"] == get_settings().itr_global_daily_calls and searches["today"] >= 5


async def test_packs_say_what_alerts_they_give():
    async with client() as c:
        packs = {p["tier_id"]: p for p in (await c.get("/api/plans?languages=true")).json()}
    got = {k: p["alerts"] for k, p in packs.items()}
    assert got["single_pack"] == {"searches": 10, "days": 365} == got["language_single"]
    assert got["growth_pack"]["searches"] == 50 and got["pro_contractor"]["searches"] == 100
    assert got["annual_alerts"] == {"a_day": 15, "days": 365}
    assert packs["annual_alerts"]["features"][0] == "15 tender searches a day with Email & WhatsApp alerts for 12 months"
    assert "nlimited" not in str(packs)
    assert [packs[k]["price_inr"] for k in ("single_pack", "growth_pack", "pro_contractor", "annual_alerts")] == [199, 499, 999, 4999]
