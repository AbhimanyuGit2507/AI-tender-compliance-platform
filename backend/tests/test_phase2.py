"""
BidBharo — Phase 2: saved searches + daily digest, EMD/BG instruments ledger, reminders/notifications,
and the daily scheduler. ITR is mocked with httpx.MockTransport; email is mocked (nothing is sent).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.core.database import get_session_factory
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.models import CompanyDocument, CreditLedgerEntry, Instrument, Job, Notification, SavedSearch, Tenant, Tender, User
from app.services import alerts as alerts_svc
from app.services import email_service, scheduler
from app.services.reminders import run_daily_reminders
from app.services.scheduler import IST, today_ist
from app.services.tender_feed import ITRClient

app = create_app()
db_session = get_session_factory()


async def _make_user() -> tuple[dict, uuid.UUID, uuid.UUID, str]:
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    email = f"p2_{uuid.uuid4().hex[:8]}@example.in"
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Phase2 Infra", plan_tier="free", credit_balance=10))
        await db.flush()
        db.add(User(id=user_id, tenant_id=tenant_id, email=email, password_hash=hash_password("Password123!"),
                    role="owner", is_anonymous=False))
        await db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(user_id, tenant_id, 'owner')}"}
    return headers, tenant_id, user_id, email


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _listing(irn: str, published: datetime, closing: datetime) -> dict:
    return {"irn": irn, "title": f"Road works {irn}", "buyer": "PWD Division", "state": "maharashtra",
            "category": "works", "value_inr": 2_00_00_000.0, "emd_inr": 2_00_000.0,
            "published_at": _iso(published), "closing_at": _iso(closing), "status": "active",
            "source": {"id": "cppp", "name": "CPPP", "tender_id": f"2026_PWD_{irn}"}, "url": "https://x/y"}


def _mock_feed(tenders: list[dict], calls: list[dict]) -> ITRClient:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(dict(request.url.params))
        return httpx.Response(200, json={"total": len(tenders), "page": 1, "has_more": False, "tenders": tenders})
    return ITRClient(api_key="test-key", transport=httpx.MockTransport(handler))


class FakeEmail:
    def __init__(self):
        self.digests: list[tuple[str, list]] = []
        self.reminders: list[tuple[str, list]] = []

    async def send_tender_digest(self, to_email, sections, tenant_id=None, related_id=None, note=None):
        self.digests.append((to_email, sections))
        return {"success": True}

    async def send_reminders_digest(self, to_email, items, tenant_id=None, related_id=None):
        self.reminders.append((to_email, items))
        return {"success": True}


# ── Saved searches ──────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_saved_search_crud_isolation_and_limit(monkeypatch):
    monkeypatch.setattr("app.services.tender_feed.get_tender_feed", lambda: None)
    h, _, _, _ = await _make_user()
    other, _, _, _ = await _make_user()
    async with _client() as c:
        res = await c.post("/api/alerts/searches", headers=h, json={
            "name": "Pune roads", "filters": {"q": "road", "state": "maharashtra", "value": "5000000-", "fit": "1",
                                              "bogus": "x"}})
        assert res.status_code == 201
        item = res.json()
        assert item["filters"] == {"q": "road", "state": "maharashtra", "value": "5000000-", "fit": "1"}
        assert item["email_digest"] is True and item["new_count"] is None and item["last_run_at"] is None
        sid = item["id"]

        assert (await c.post("/api/alerts/searches", headers=h,
                             json={"name": "x", "filters": {"closing": "abc"}})).status_code == 422
        assert (await c.post("/api/alerts/searches", headers=h, json={"name": "y" * 81})).status_code == 422

        res = await c.patch(f"/api/alerts/searches/{sid}", headers=h, json={"email_digest": False, "name": "Pune"})
        assert res.status_code == 200 and res.json()["email_digest"] is False and res.json()["name"] == "Pune"

        listed = (await c.get("/api/alerts/searches", headers=h)).json()
        assert [s["id"] for s in listed] == [sid] and listed[0]["new_count"] is None  # feed unavailable

        # Another tenant: invisible, 404 on every id route.
        assert (await c.get("/api/alerts/searches", headers=other)).json() == []
        assert (await c.patch(f"/api/alerts/searches/{sid}", headers=other, json={"name": "z"})).status_code == 404
        assert (await c.delete(f"/api/alerts/searches/{sid}", headers=other)).status_code == 404

        for n in range(9):
            assert (await c.post("/api/alerts/searches", headers=h, json={"name": f"s{n}"})).status_code == 201
        res = await c.post("/api/alerts/searches", headers=h, json={"name": "eleventh"})
        assert res.status_code == 422 and res.json()["detail"]["code"] == "limit_reached"

        assert (await c.delete(f"/api/alerts/searches/{sid}", headers=h)).status_code == 204
        assert (await c.post("/api/alerts/searches", headers=h, json={"name": "fits now"})).status_code == 201


def test_filters_map_to_feed_params():
    params, fit = alerts_svc.feed_params({"q": "road", "state": "bihar", "category": "all", "closing": "7",
                                          "value": "-20000000", "fit": "1", "sort": "closing"})
    assert params == {"q": "road", "state": "bihar", "closing_within_days": 7, "max_value": 20000000.0,
                      "sort": "closing"}
    assert fit is True
    assert alerts_svc.feed_params({"value": "100000000-"})[0] == {"min_value": 100000000.0}


@pytest.mark.asyncio
async def test_new_badge_comes_from_the_digest_and_listing_never_calls_the_feed(monkeypatch):
    now = datetime.utcnow()
    calls: list[dict] = []
    feed = _mock_feed([_listing("TNEW1", now, now + timedelta(days=9)),
                       _listing("TNEW2", now - timedelta(minutes=1), now + timedelta(days=9))], calls)
    monkeypatch.setattr("app.services.tender_feed.get_tender_feed", lambda: feed)
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: feed)
    monkeypatch.setattr(email_service, "get_email_service", lambda: FakeEmail())
    h, tenant_id, _, _ = await _make_user()
    async with _client() as c:
        created = await c.post("/api/alerts/searches", headers=h, json={"name": "roads", "filters": {"q": "road"}})
        sid = created.json()["id"]
        before = (await c.get("/api/alerts/searches", headers=h)).json()
        assert before[0]["new_count"] is None and calls == []  # unpaid or not: a page load costs nothing

        async with db_session() as db:
            db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type="razorpay_purchase", credits_delta=100,
                                     idempotency_key=f"rzp-{uuid.uuid4().hex}"))
            await db.commit()
        await alerts_svc.run_daily_digest({})
        calls.clear()
        after = (await c.get("/api/alerts/searches", headers=h)).json()
        assert after[0]["new_count"] == 2 and calls == []

        # New filters are a different search: the old count no longer applies.
        patched = await c.patch(f"/api/alerts/searches/{sid}", headers=h, json={"filters": {"q": "bridge"}})
        assert patched.status_code == 200
        assert (await c.get("/api/alerts/searches", headers=h)).json()[0]["new_count"] is None and calls == []


@pytest.mark.asyncio
async def test_daily_digest_selects_new_future_unseen_and_marks_seen(monkeypatch):
    now = datetime.utcnow()
    future, past = now + timedelta(days=10), now - timedelta(hours=1)
    tenders = ([_listing("TSEEN", now, future), _listing("TCLOSED", now, past)]
               + [_listing(f"TN{n:02d}", now - timedelta(minutes=n), future) for n in range(12)])
    feed = _mock_feed(tenders, [])
    fake = FakeEmail()
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: feed)
    monkeypatch.setattr(email_service, "get_email_service", lambda: fake)

    h, tenant_id, user_id, email = await _make_user()
    async with db_session() as db:
        db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type="razorpay_purchase", credits_delta=100,
                                 idempotency_key=f"rzp-{uuid.uuid4().hex}"))  # the digest is paid-only
        db.add(SavedSearch(tenant_id=tenant_id, user_id=user_id, name="Roads", filters={"q": "road"},
                           seen_irns=["TSEEN"]))
        db.add(SavedSearch(tenant_id=tenant_id, user_id=user_id, name="Muted", filters={"q": "road"},
                           email_digest=False, seen_irns=[]))
        await db.commit()

    await alerts_svc.run_daily_digest({"date": "2026-12-16"})
    mine = [s for to, s in fake.digests if to == email]
    assert len(mine) == 1 and [s["name"] for s in mine[0]] == ["Roads"]
    items = mine[0][0]["items"]
    assert [i["irn"] for i in items] == [f"TN{n:02d}" for n in range(10)]  # newest first, max 10
    assert items[0]["verdict"] == "NEEDS_PROFILE" and items[0]["basis"]
    assert items[0]["link"] == "https://bidbharo.com/find/TN00"  # the free page of that tender, not a paid search

    async with db_session() as db:
        roads = (await db.execute(select(SavedSearch).where(SavedSearch.tenant_id == tenant_id,
                                                            SavedSearch.name == "Roads"))).scalar_one()
        muted = (await db.execute(select(SavedSearch).where(SavedSearch.tenant_id == tenant_id,
                                                            SavedSearch.name == "Muted"))).scalar_one()
    assert roads.last_run_at is not None and len(roads.seen_irns) == 11
    assert muted.last_run_at is not None and muted.new_count == 13  # no channel: its matches show in the app only

    await alerts_svc.run_daily_digest({"date": "2026-12-17"})  # only the 2 left over
    mine = [s for to, s in fake.digests if to == email]
    assert [i["irn"] for i in mine[1][0]["items"]] == ["TN10", "TN11"]

    await alerts_svc.run_daily_digest({"date": "2026-12-18"})  # nothing new: no email
    assert len([1 for to, _ in fake.digests if to == email]) == 2


@pytest.mark.asyncio
async def test_digest_skips_quietly_without_feed(monkeypatch):
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: None)
    assert await alerts_svc.run_daily_digest({}) == {"users": 0, "emails": 0}


# ── Instruments ─────────────────────────────────────────────────────

async def _make_tender(tenant_id: uuid.UUID, **kw) -> uuid.UUID:
    tid = uuid.uuid4()
    async with db_session() as db:
        db.add(Tender(id=tid, tenant_id=tenant_id, title=kw.pop("title", "Bridge works"), status="ready", **kw))
        await db.commit()
    return tid


@pytest.mark.asyncio
async def test_instruments_crud_validation_isolation_and_summary():
    h, tenant_id, _, _ = await _make_user()
    other, other_tenant, _, _ = await _make_user()
    tender_id = await _make_tender(tenant_id)
    foreign_tender = await _make_tender(other_tenant)
    today = today_ist()
    async with _client() as c:
        res = await c.post("/api/instruments", headers=h, json={
            "tender_id": str(tender_id), "kind": "emd", "mode": "online", "amount_inr": 200000,
            "issued_on": str(today), "expires_on": str(today + timedelta(days=20)), "reference_no": "UTR123"})
        assert res.status_code == 201
        emd = res.json()
        assert emd["tender_title"] == "Bridge works" and emd["status"] == "active" and emd["amount_inr"] == 200000.0

        bg = (await c.post("/api/instruments", headers=h, json={
            "kind": "pbg", "mode": "bg", "amount_inr": 500000.5, "bank": "SBI"})).json()
        exempt = await c.post("/api/instruments", headers=h, json={"kind": "bsd", "mode": "exempt", "amount_inr": 0})
        assert exempt.status_code == 201

        bad = await c.post("/api/instruments", headers=h, json={"kind": "emd", "mode": "dd", "amount_inr": 0})
        assert bad.status_code == 422
        bad = await c.post("/api/instruments", headers=h, json={
            "kind": "bg", "mode": "bg", "amount_inr": 10, "issued_on": str(today),
            "expires_on": str(today - timedelta(days=1))})
        assert bad.status_code == 422
        assert (await c.post("/api/instruments", headers=h, json={
            "kind": "emd", "mode": "dd", "amount_inr": 1, "tender_id": str(foreign_tender)})).status_code == 404
        assert (await c.post("/api/instruments", headers=h, json={
            "kind": "xyz", "mode": "dd", "amount_inr": 1})).status_code == 422

        listed = (await c.get("/api/instruments", headers=h)).json()
        assert [i["id"] for i in listed][0] == emd["id"] and len(listed) == 3  # dated first, no expiry last
        assert [i["id"] for i in (await c.get(f"/api/instruments?tender_id={tender_id}", headers=h)).json()] \
            == [emd["id"]]

        res = await c.patch(f"/api/instruments/{bg['id']}", headers=h, json={"status": "refund_due", "notes": "chase"})
        assert res.status_code == 200 and res.json()["status"] == "refund_due" and res.json()["notes"] == "chase"
        assert (await c.patch(f"/api/instruments/{bg['id']}", headers=h, json={"amount_inr": 0})).status_code == 422
        assert [i["id"] for i in (await c.get("/api/instruments?status=refund_due", headers=h)).json()] == [bg["id"]]

        s = (await c.get("/api/instruments/summary", headers=h)).json()
        assert s["locked_inr"] == 700000.5 and s["refund_due_inr"] == 500000.5 and s["count_active"] == 2
        assert [e["id"] for e in s["expiring_30d"]] == [emd["id"]]
        assert s["expiring_30d"][0]["tender_title"] == "Bridge works"

        # Isolation
        assert (await c.get("/api/instruments", headers=other)).json() == []
        assert (await c.get("/api/instruments/summary", headers=other)).json()["locked_inr"] == 0
        assert (await c.patch(f"/api/instruments/{emd['id']}", headers=other, json={"notes": "x"})).status_code == 404
        assert (await c.delete(f"/api/instruments/{emd['id']}", headers=other)).status_code == 404

        assert (await c.delete(f"/api/instruments/{exempt.json()['id']}", headers=h)).status_code == 204
        assert len((await c.get("/api/instruments", headers=h)).json()) == 2


@pytest.mark.asyncio
async def test_lost_tender_moves_active_emds_to_refund_due():
    h, tenant_id, _, _ = await _make_user()
    tender_id = await _make_tender(tenant_id)
    async with _client() as c:
        emd = (await c.post("/api/instruments", headers=h, json={
            "tender_id": str(tender_id), "kind": "emd", "mode": "online", "amount_inr": 1000})).json()
        pbg = (await c.post("/api/instruments", headers=h, json={
            "tender_id": str(tender_id), "kind": "pbg", "mode": "bg", "amount_inr": 5000})).json()
        assert (await c.patch(f"/api/tenders/{tender_id}", headers=h, json={"bid_stage": "lost"})).status_code == 200
        by_id = {i["id"]: i for i in (await c.get("/api/instruments", headers=h)).json()}
    assert by_id[emd["id"]]["status"] == "refund_due"
    assert by_id[pbg["id"]]["status"] == "active"  # only EMDs


# ── Reminders & notifications ───────────────────────────────────────

@pytest.mark.asyncio
async def test_reminders_are_created_once_and_notifications_api(monkeypatch):
    fake = FakeEmail()
    monkeypatch.setattr(email_service, "get_email_service", lambda: fake)
    h, tenant_id, _, email = await _make_user()
    other, _, _, _ = await _make_user()
    today = today_ist()
    closing_ist = datetime.combine(today + timedelta(days=3), datetime.min.time(), IST).replace(hour=15)
    await _make_tender(tenant_id, title="Canal lining", bid_stage="preparing",
                       closing_at=closing_ist.replace(tzinfo=None))
    await _make_tender(tenant_id, title="Dropped job", bid_stage="dropped",
                       closing_at=closing_ist.replace(tzinfo=None))
    async with db_session() as db:
        db.add(CompanyDocument(tenant_id=tenant_id, category="registration", doc_type="gst", filename="GST.pdf",
                               expiry_date=datetime.combine(today + timedelta(days=7), datetime.min.time())))
        db.add(CompanyDocument(tenant_id=tenant_id, category="registration", doc_type="pan", filename="Old.pdf",
                               expiry_date=datetime.combine(today - timedelta(days=5), datetime.min.time())))
        db.add(Instrument(tenant_id=tenant_id, kind="bg", mode="bg", amount_inr=10000,
                          expires_on=today + timedelta(days=30)))
        db.add(Instrument(tenant_id=tenant_id, kind="emd", mode="dd", amount_inr=2000, status="refund_due",
                          status_changed_at=datetime.utcnow() - timedelta(days=40)))
        db.add(Instrument(tenant_id=tenant_id, kind="bg", mode="bg", amount_inr=10000, status="released",
                          expires_on=today + timedelta(days=7)))
        await db.commit()

    await run_daily_reminders({"date": today.isoformat()})
    await run_daily_reminders({"date": today.isoformat()})  # same day again: nothing new
    async with db_session() as db:
        keys = sorted((await db.execute(select(Notification.dedupe_key)
                                        .where(Notification.tenant_id == tenant_id))).scalars().all())
    assert sorted(k.split(":")[0] + ":" + k.split(":")[-1] for k in keys) == sorted([
        "doc-exp:7", "doc-exp:expired", "inst-exp:30",
        f"inst-refund:{(datetime.utcnow() - timedelta(days=40)).replace(tzinfo=timezone.utc).astimezone(IST).date()}",
        "tender-close:3"])
    mine = [items for to, items in fake.reminders if to == email]
    assert len(mine) == 1 and len(mine[0]) == 5
    assert all(i["link"].startswith("https://bidbharo.com/") for i in mine[0])

    async with _client() as c:
        res = (await c.get("/api/notifications", headers=h)).json()
        assert res["unread_count"] == 5 and len(res["items"]) == 5 and res["items"][0]["read"] is False
        links = {i["link"] for i in res["items"]}
        assert "/company/documents" in links and "/instruments" in links
        first = res["items"][0]["id"]
        assert (await c.get("/api/notifications", headers=other)).json() == {"items": [], "unread_count": 0}
        # Another tenant cannot mark ours read.
        assert (await c.post("/api/notifications/read", headers=other, json={"ids": [first]})).json() \
            == {"unread_count": 0}
        assert (await c.post("/api/notifications/read", headers=h, json={"ids": [first]})).json() \
            == {"unread_count": 4}
        unread = (await c.get("/api/notifications?unread=1", headers=h)).json()
        assert len(unread["items"]) == 4 and first not in {i["id"] for i in unread["items"]}
        assert (await c.post("/api/notifications/read", headers=h, json={})).json() == {"unread_count": 0}


# ── Scheduler ───────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_scheduler_enqueues_each_day_once():
    day = datetime(2099, 1, 4, tzinfo=IST)
    try:
        assert await scheduler.tick(day.replace(hour=2)) == []
        # 02:30 IST: nightly ledger reconciliation, and removal of unused guest sessions
        assert await scheduler.tick(day.replace(hour=7)) == ["ledger-reconcile:2099-01-04", "guest-cleanup:2099-01-04", "verdict-refresh:2099-01-04"]
        assert await scheduler.tick(day.replace(hour=7, minute=45)) == ["digest:2099-01-04"]
        assert await scheduler.tick(day.replace(hour=8, minute=30)) == ["reminders:2099-01-04"]
        assert await scheduler.tick(day.replace(hour=9)) == []
        assert await scheduler.tick(day.replace(hour=10, minute=30)) == ["lifecycle:2099-01-04"]  # inside the hours for tips
        assert await scheduler.tick(day.replace(hour=16)) == ["digest-2:2099-01-04"]  # alerts set to twice a day
        assert await scheduler.tick(day.replace(hour=23)) == []  # second instance / later tick: no duplicate
        monday = day.replace(day=5, hour=9)
        assert "weekly:2099-01-05" in await scheduler.tick(monday) and await scheduler.tick(monday) == []
    finally:
        async with db_session() as db:  # never leave these runnable for other tests' drain()
            await db.execute(delete(Job).where(Job.dedupe_key.like("%:2099-01-0%")))
            await db.commit()


# ── Reminders robustness (PLAN-4 A9) ────────────────────────────────

async def _tenant_keys(tenant_id) -> list[str]:
    async with db_session() as db:
        return (await db.execute(select(Notification.dedupe_key).where(Notification.tenant_id == tenant_id))
                ).scalars().all()


@pytest.mark.asyncio
async def test_instrument_expiry_catches_missed_day_once(monkeypatch):
    monkeypatch.setattr(email_service, "get_email_service", lambda: FakeEmail())
    _, tenant_id, _, _ = await _make_user()
    today = today_ist()
    async with db_session() as db:
        inst = Instrument(tenant_id=tenant_id, kind="bg", mode="bg", amount_inr=5000,
                          expires_on=today + timedelta(days=6))  # the 7-day run was missed yesterday
        db.add(inst)
        await db.commit()
    await run_daily_reminders({"date": today.isoformat()})
    await run_daily_reminders({"date": (today + timedelta(days=1)).isoformat()})
    assert await _tenant_keys(tenant_id) == [f"inst-exp:{inst.id}:7"]


@pytest.mark.asyncio
async def test_long_filename_does_not_abort_run(monkeypatch):
    monkeypatch.setattr(email_service, "get_email_service", lambda: FakeEmail())
    _, tenant_id, _, _ = await _make_user()
    today = today_ist()
    async with db_session() as db:
        db.add(CompanyDocument(tenant_id=tenant_id, category="registration", doc_type="gst",
                               filename="x" * 500 + ".pdf", expiry_date=datetime.combine(today, datetime.min.time())))
        await db.commit()
    assert (await run_daily_reminders({"date": today.isoformat()}))["created"] >= 1
    async with db_session() as db:
        title = (await db.execute(select(Notification.title).where(Notification.tenant_id == tenant_id))).scalar_one()
    assert len(title) <= 255 and title.endswith("…")


class FlakyEmail(FakeEmail):
    """First send to `target` fails like a Brevo 500; other recipients (other tests' tenants) are ignored."""
    def __init__(self):
        super().__init__()
        self.target, self.calls = None, 0

    async def send_reminders_digest(self, to_email, items, tenant_id=None, related_id=None):
        if to_email != self.target:
            return {"success": True}
        self.calls += 1
        if self.calls == 1:
            return {"success": False, "error": "Brevo HTTP 500"}
        return await super().send_reminders_digest(to_email, items, tenant_id)


@pytest.mark.asyncio
async def test_failed_reminder_email_retried_next_run(monkeypatch):
    flaky = FlakyEmail()
    monkeypatch.setattr(email_service, "get_email_service", lambda: flaky)
    _, tenant_id, _, email = await _make_user()
    flaky.target = email
    today = today_ist()
    async with db_session() as db:
        db.add(CompanyDocument(tenant_id=tenant_id, category="registration", doc_type="pan", filename="PAN.pdf",
                               expiry_date=datetime.combine(today + timedelta(days=30), datetime.min.time())))
        await db.commit()
    await run_daily_reminders({"date": today.isoformat()})
    await run_daily_reminders({"date": today.isoformat()})
    await run_daily_reminders({"date": today.isoformat()})  # sent already: no third email
    assert flaky.calls == 2 and len([1 for to, _ in flaky.reminders if to == email]) == 1

