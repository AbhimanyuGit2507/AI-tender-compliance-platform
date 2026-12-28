"""Second audit of finding tenders, alerts, the admin's numbers and background work: one test per fault found."""
from __future__ import annotations

import asyncio
import socket
import uuid
from datetime import datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select, text, update

from app.api import discovery
from app.core.config import get_settings
from app.core.deadlines import now_india
from app.models import FeedTender, Job, LLMCall, PaymentOrder, PaymentReversal, SavedSearch, StoredFile, Tenant, TenderWatch, WhatsAppLog
from app.services import alerts as alerts_svc
from app.services import jobs as jobs_svc
from app.services import market_intel, memberships, reminders, tender_feed, watches
from app.services import credits as credits_svc
from app.services.tender_feed import ITRClient, TenderFeedError
from tests.platform_helpers import auth, client, company, db_session
from tests.test_jobs import _enqueue
from tests.test_messages import _feed, _listing, clean_settings, no_other_alerts, sent, to, user_of  # noqa: F401
from tests.test_tender_download import Portal, _balance, _irn, _user

pytestmark = pytest.mark.asyncio


@pytest.fixture
def portal(monkeypatch):
    p = Portal()
    monkeypatch.setattr(discovery, "get_tender_feed", lambda: p.feed)
    return p


def answering(answer, **kw) -> tuple[ITRClient, list[str]]:
    """A feed whose billed calls all get `answer(request)`."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/account"):
            return httpx.Response(200, json={"balance_inr": 500})
        calls.append(request.url.path)
        return answer(request)
    return ITRClient(api_key="k", transport=httpx.MockTransport(handler), **kw), calls


# ── Documents someone paid for ──

async def test_paid_documents_stay_when_the_tender_leaves_the_feed(portal):
    headers, tenant_id = await _user()
    stranger, _ = await _user()
    irn = _irn()
    async with client() as c:
        assert (await c.post(f"/api/discovery/tender/{irn}/documents/1000/download", headers=headers)).status_code == 200
        paid = await _balance(tenant_id)
        gone, _ = answering(lambda r: httpx.Response(410, json={"error": "gone"}))
        portal.feed = gone
        async with db_session() as db:  # our copy is past its twelve hours
            await db.execute(update(FeedTender).where(FeedTender.irn == irn).values(fetched_at=datetime.utcnow() - timedelta(days=2)))
            await db.commit()
        assert (await c.get(f"/api/discovery/tender/{irn}", headers=headers)).status_code == 200
        again = await c.post(f"/api/discovery/tender/{irn}/documents/1000/download", headers=headers)
        assert again.status_code == 200 and again.content == b"bytes of https://files.test/1000"
        assert await _balance(tenant_id) == paid
        # Someone who did not buy them is told that the tender is gone, not sold an old copy.
        assert (await c.get(f"/api/discovery/tender/{irn}", headers=stranger)).status_code == 404


# ── A feed that answers nonsense ──

@pytest.mark.parametrize("answer", [
    lambda r: httpx.Response(200, text="<html>Down for maintenance</html>"),
    lambda r: httpx.Response(200, json=["not", "an", "object"]),
    lambda r: httpx.Response(200, json={"tenders": "none"}),
    lambda r: httpx.Response(503, json=["error"]),
])
async def test_a_feed_that_answers_nonsense_is_a_feed_that_is_down(monkeypatch, answer):
    feed, _ = answering(answer)
    monkeypatch.setattr(discovery, "get_tender_feed", lambda: feed)
    headers, _ = await _user()
    async with client() as c:
        r = await c.get("/api/discovery/feed?q=road", headers=headers)
        assert r.status_code in (502, 503), r.text
        r = await c.get("/api/discovery/public/feed?q=nothing-has-this-name")
        assert r.status_code == 200 and r.json()["cached_fallback"] is True


async def test_one_odd_tender_does_not_hide_the_page(monkeypatch):
    good = _listing("TGOOD1")
    page = {"total": 5, "page": 1, "has_more": False, "tenders": [
        {"title": "no id"}, "text", None,
        {**good, "irn": "TODD1", "buyer": {"chain": ["PWD", "Division 2"]}, "value_inr": "2500000", "emd_inr": "n/a", "source": "cppp",
         "status": None, "url": None, "title": None},
        good]}
    feed, _ = answering(lambda r: httpx.Response(200, json=page))
    monkeypatch.setattr(discovery, "get_tender_feed", lambda: feed)
    headers, _ = await _user()
    async with client() as c:
        for path in ("/api/discovery/feed", "/api/discovery/public/feed"):
            r = await c.get(path, headers=headers)
            assert r.status_code == 200, r.text
            odd, fine = r.json()["feed"]
            assert (odd["external_id"], odd["authority"], odd["estimated_value_inr"], odd["emd_inr"]) == ("TODD1", "PWD, Division 2", 2_500_000, None)
            assert fine["external_id"] == "TGOOD1"


async def test_reminders_go_out_while_the_feed_answers_nonsense(monkeypatch):
    feed, calls = answering(lambda r: httpx.Response(200, text="<html>"))
    monkeypatch.setattr(watches, "get_tender_feed", lambda: feed)
    tenant_id, uid, _ = await company()
    closing = now_india().replace(tzinfo=None, microsecond=0) + timedelta(days=1)
    async with db_session() as db:
        db.add(TenderWatch(user_id=uid, tenant_id=tenant_id, irn=_irn(), title="Road", closing_at=closing))
        await db.commit()
        await watches.refresh_due(db, now_india().date())
    assert calls


# ── Money: billed feed calls ──

async def test_more_companies_do_not_give_more_free_searches(monkeypatch):
    feed, calls = answering(lambda r: httpx.Response(200, json={"total": 0, "page": 1, "has_more": False, "tenders": []}))
    monkeypatch.setattr(discovery, "get_tender_feed", lambda: feed)
    monkeypatch.setattr(get_settings(), "itr_free_tenant_daily_calls", 3)
    tenant_id, uid, token = await company()
    async with db_session() as db:
        other = (await memberships.create_company(db, uid, "Second Co")).id
        await db.commit()
    from app.core.security import create_access_token
    tokens = [token, create_access_token(uid, other, "owner")]
    async with client() as c:
        codes = [(await c.get(f"/api/discovery/feed?q=w{i}", headers=auth(tokens[i % 2]))).status_code for i in range(8)]
    assert len(calls) == 3 and codes == [200] * 3 + [429] * 5


async def test_the_days_spending_survives_a_restart(monkeypatch):
    async with db_session() as db:
        await db.execute(delete(LLMCall).where(LLMCall.provider == "itr_feed"))
        db.add_all([LLMCall(operation_type="itr_search", tier="external_api", provider="itr_feed", model_id="itr_v1", cost_inr=0.5, baseline_cost_inr=0.5)
                    for _ in range(4)])
        db.add(LLMCall(operation_type="itr_search", tier="external_api", provider="itr_feed", model_id="itr_v1", cost_inr=0.5, baseline_cost_inr=0.5,
                       created_at=datetime.utcnow() - timedelta(days=2)))
        await db.commit()
    s = get_settings()
    monkeypatch.setattr(s, "itr_api_key", "k")
    monkeypatch.setattr(s, "itr_global_daily_calls", 5)
    monkeypatch.setattr(tender_feed, "_client", None)
    feed = tender_feed.get_tender_feed()  # what a fresh process has
    feed._client = httpx.AsyncClient(base_url="https://feed.test", transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"balance_inr": 500, "tenders": []})))
    await feed.search(q="one")
    with pytest.raises(TenderFeedError) as e:
        await feed.search(q="two")
    assert e.value.code == "global_daily_cap"


async def test_guests_do_not_spend_the_paid_award_lookups(monkeypatch):
    from app.core.security import create_access_token
    spent = []
    monkeypatch.setattr(market_intel, "_consume_intel_budget", lambda: spent.append(1) or False)
    monkeypatch.setattr(get_settings(), "itr_api_key", "k")
    from app.models import User
    tenant_id, uid = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Guest"))
        await db.flush()
        db.add(User(id=uid, tenant_id=tenant_id, role="owner", is_anonymous=True))
        await db.commit()
    guest = auth(create_access_token(uid, tenant_id, "owner", is_anonymous=True))
    _, _, member = await company()
    async with client() as c:
        for path in ("awards?category=zzz", "winner/some-one", "tender/T123ABC/history"):
            assert (await c.get(f"/api/intel/{path}", headers=guest)).status_code in (401, 403)
        assert not spent
        for path in ("winner/a%3Fpage=2", "tender/a%3Fx=1/history", "winner/.."):
            assert (await c.get(f"/api/intel/{path}", headers=auth(member))).status_code in (404, 422), path
        assert not spent
        assert (await c.get("/api/intel/winner/some-one-pvt-ltd", headers=auth(member))).status_code == 200
        assert spent == [1]


async def test_a_file_link_never_reaches_our_own_network(monkeypatch):
    feed = ITRClient(api_key="k")
    reached = []
    lookup = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: lookup(host, *a, **k) if not str(host).endswith("example.com") else [(2, 1, 6, "", ("10.1.2.3" if host.startswith("inside") else "93.184.216.34", 0))])

    async def handler(request: httpx.Request) -> httpx.Response:
        reached.append(str(request.url))
        if request.url.host == "files.example.com":
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data"})
        return httpx.Response(200, content=b"secret")
    real = httpx.AsyncClient
    monkeypatch.setattr(tender_feed.httpx, "AsyncClient", lambda **kw: real(**{**kw, "transport": httpx.MockTransport(handler)}))
    for url in ("http://127.0.0.1:8000/x", "https://localhost/x", "https://10.0.0.5/x", "https://[::1]/x", "https://inside.example.com/x", "https://files.example.com/a", "file:///etc/passwd", None):
        with pytest.raises(TenderFeedError) as e:
            await feed.fetch_file(url)
        assert e.value.status_code == 502
    assert reached == ["https://files.example.com/a"]


# ── The public list when the feed cannot be asked ──

async def test_the_saved_list_keeps_to_the_filters(monkeypatch):
    monkeypatch.setattr(discovery, "get_tender_feed", lambda: None)
    word = f"Bridge{uuid.uuid4().hex[:8]}"
    now = now_india().replace(tzinfo=None, microsecond=0)

    def saved(name: str, value, days: int, state: str):
        irn = f"T{name}{uuid.uuid4().hex[:6].upper()}"
        return FeedTender(irn=irn, fetched_at=datetime.utcnow(), payload={
            "irn": irn, "title": f"{word} {name}", "status": "active", "category": "works", "value_inr": value, "location": {"state": state},
            "dates": {"bid_submission_end": (now + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S+05:30")}})
    rows = [saved("SMALL", 1_000_000, 20, "Tamil Nadu"), saved("BIG", 90_000_000, 5, "tamil-nadu"), saved("CLOSED", 5_000_000, -1, "Tamil Nadu"),
            saved("UNKNOWN", None, 10, "Kerala")]
    async with db_session() as db:
        db.add_all(rows)
        await db.commit()

    async def names(**params) -> list[str]:
        async with client() as c:
            r = await c.get("/api/discovery/public/feed", params={"q": word, **params})
        assert r.status_code == 200, r.text
        return [t["title"].split()[1] for t in r.json()["feed"]]
    try:
        assert set(await names()) == {"SMALL", "BIG", "UNKNOWN"}  # one that has closed is not an open tender
        assert set(await names(state="tamil-nadu")) == {"SMALL", "BIG"}
        assert await names(min_value=50_000_000) == ["BIG"]
        assert await names(max_value=50_000_000) == ["SMALL"]
        assert await names(closing_within_days=7) == ["BIG"]
        assert await names(sort="closing") == ["BIG", "UNKNOWN", "SMALL"]
        assert await names(sort="value") == ["BIG", "SMALL", "UNKNOWN"]
        assert await names(sort="value_asc") == ["SMALL", "BIG", "UNKNOWN"]
    finally:
        async with db_session() as db:
            await db.execute(delete(FeedTender).where(FeedTender.irn.in_([r.irn for r in rows])))
            await db.commit()


# ── Alerts ──

async def test_a_person_who_left_does_not_keep_the_companys_alert(monkeypatch, sent, no_other_alerts):  # noqa: F811
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: _feed([_listing("T1")], []))
    tenant_id, uid, _ = await company()
    _, left, _ = await company()  # worked here once: no membership any more
    async with db_session() as db:
        for who, hours in ((left, 5), (uid, 1)):
            db.add(SavedSearch(tenant_id=tenant_id, user_id=who, name="A", filters={"words": "road"}, seen_irns=[],
                               created_at=datetime.utcnow() - timedelta(hours=hours)))
        await db.commit()
    await alerts_svc.run_daily_digest({})
    assert len(to(sent, (await user_of(uid)).email)) == 1
    assert to(sent, (await user_of(left)).email) == []


async def test_whatsapp_never_gets_a_line_break_from_a_title():
    from app.services.whatsapp_service import get_whatsapp_service
    tenant_id, uid, _ = await company()
    r = await get_whatsapp_service().send_template("+919812345678", "tender_digest_alert", ["1", "Road\nworks\t  at     Pune ", "https://x.test/a"],
                                                   tenant_id=tenant_id, user_id=uid)
    assert r["success"]
    async with db_session() as db:
        log = (await db.execute(select(WhatsAppLog).where(WhatsAppLog.user_id == uid))).scalar_one()
    assert "Road works at Pune" in str(log.params_jsonb if hasattr(log, "params_jsonb") else log.params)


# ── Background work ──

@pytest_asyncio.fixture
async def empty_queue():
    async def clear():
        async with db_session() as db:
            await db.execute(text("DELETE FROM jobs WHERE status IN ('queued','running')"))
            await db.commit()
    await clear()
    yield
    await clear()


async def test_a_long_line_of_reads_does_not_hold_up_other_work(monkeypatch, empty_queue):
    done: list[str] = []
    release = asyncio.Event()

    async def ingest(payload, ctx):
        done.append("read begins")
        await release.wait()

    async def other(payload, ctx):
        done.append(ctx.kind)
    monkeypatch.setitem(jobs_svc._handlers, jobs_svc.KIND_INGEST_DOCUMENT, jobs_svc._Handler(ingest))
    for kind in ("test_order", "daily_reminders"):
        monkeypatch.setitem(jobs_svc._handlers, kind, jobs_svc._Handler(other))
    for _ in range(4):
        await _enqueue(jobs_svc.KIND_INGEST_DOCUMENT, {"tender_id": str(uuid.uuid4())}, str(uuid.uuid4()))
    await _enqueue("test_order", {}, str(uuid.uuid4()))
    await _enqueue("daily_reminders", {}, str(uuid.uuid4()))
    worker = jobs_svc.JobWorker(concurrency=2, poll_seconds=0.05)
    monkeypatch.setattr(jobs_svc, "MAINTENANCE_SECONDS", 3600)
    await worker.start()
    try:
        for _ in range(60):
            await asyncio.sleep(0.05)
            if len(done) >= 3:
                break
        assert sorted(done) == ["daily_reminders", "read begins", "test_order"]
        release.set()
        for _ in range(60):
            await asyncio.sleep(0.05)
            if done.count("read begins") == 4:
                break
        assert done.count("read begins") == 4
    finally:
        release.set()
        await worker.stop()


async def test_old_work_and_unbought_copies_do_not_pile_up(monkeypatch):
    from app.models import CreditLedgerEntry, Tender
    from app.services import guest_cleanup
    from app.services.storage import DatabaseStorageBackend  # what production uses
    storage = DatabaseStorageBackend()
    monkeypatch.setattr(guest_cleanup, "get_storage_backend", lambda: storage)
    bought, brought_in, other, fresh = irns = [_irn() for _ in range(4)]
    tenant_id, _, _ = await company(credits=100)
    old = datetime.utcnow() - timedelta(days=200)
    async with db_session() as db:
        db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type="documents_unlock", credits_delta=-10, model_id=bought,
                                 idempotency_key=credits_svc._documents_key(tenant_id, bought)))
        db.add(Tender(tenant_id=tenant_id, title="Road", status="ready", summary_jsonb={"itr_irn": brought_in}))
        db.add_all([FeedTender(irn=i, payload={"irn": i, "documents": [{"id": 1}]}, fetched_at=datetime.utcnow() if i == fresh else old) for i in irns])
        await db.commit()
    for irn in irns:
        await storage.put(f"itr-cache/{irn}/1", b"x", "application/pdf")
    ids = {name: await _enqueue("test_old", {}, str(uuid.uuid4())) for name in ("done", "failed", "queued", "new")}
    async with db_session() as db:
        for name, i in ids.items():
            await db.execute(text("UPDATE jobs SET status=:s, updated_at=now() - make_interval(days => :d) WHERE id=:i"),
                             {"s": "done" if name == "new" else name, "d": 1 if name == "new" else 200, "i": i})
        await db.commit()
    await jobs_svc._run_guest_cleanup({}, None)
    async with db_session() as db:
        left = set((await db.execute(select(FeedTender.irn).where(FeedTender.irn.in_(irns)))).scalars())
        files = set((await db.execute(select(StoredFile.key).where(StoredFile.key.in_([f"itr-cache/{i}/1" for i in irns])))).scalars())
        jobs = set((await db.execute(select(Job.id).where(Job.id.in_(ids.values())))).scalars())
        await db.execute(delete(Job).where(Job.kind == "test_old"))
        await db.commit()
    assert left == {bought, brought_in, fresh}
    assert files == {f"itr-cache/{i}/1" for i in left}
    assert jobs == {ids["queued"], ids["new"]}


# ── The admin's figures ──

async def test_money_that_went_back_is_not_revenue():
    from app.api.admin import platform_metrics
    tenants = [(await company())[0] for _ in range(3)]
    async with db_session() as db:
        for tid, back, state in ((tenants[0], 0, None), (tenants[1], 49_900, "applied"), (tenants[2], 10_000, "restored")):
            pay = f"pay_{uuid.uuid4().hex[:14]}"
            db.add(PaymentOrder(tenant_id=tid, plan_id="p", plan_name="P", order_id=f"order_{uuid.uuid4().hex[:14]}", receipt="r", payment_id=pay,
                                amount_paise=49_900, amount_inr=499, credits_to_grant=500, mode="razorpay", status="paid", paid_at=datetime.utcnow()))
            if state:
                db.add(PaymentReversal(provider_ref=f"rfnd_{uuid.uuid4().hex[:12]}", kind="refund", payment_id=pay, tenant_id=tid,
                                       amount_paise=back, status=state))
        await db.commit()
        m = await platform_metrics(db, tenants)
    assert (m["revenue_inr_incl_gst"], m["revenue_30d_inr_incl_gst"], m["paying_tenants"], m["avg_order_value_inr"]) == (998, 998, 2, 499)


async def test_the_cost_page_counts_by_indian_days_and_shows_every_sale():
    _, _, token = await company(role="admin")
    tenant_id, _, _ = await company()
    async with db_session() as db:
        await db.execute(delete(LLMCall))
        await db.execute(delete(PaymentOrder))
        day = (datetime.utcnow() - timedelta(days=5)).replace(hour=20, minute=0, second=0, microsecond=0)  # 01:30 the next day in India
        db.add(LLMCall(operation_type="itr_market_intel", tier="external_api", provider="itr_awards", model_id="/stats/awards", cost_inr=0.5, baseline_cost_inr=0.5, created_at=day))
        db.add(PaymentOrder(tenant_id=tenant_id, plan_id="p", plan_name="P", order_id=f"order_{uuid.uuid4().hex[:14]}", receipt="r",
                            amount_paise=49_900, amount_inr=499, credits_to_grant=500, mode="razorpay", status="paid", paid_at=day - timedelta(days=2)))
        await db.commit()
    async with client() as c:
        r = await c.get("/api/admin/cost-analytics?days=30", headers=auth(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["summary"]["itr_cost_inr"], body["summary"]["ai_cost_inr"]) == (0.5, 0)
    assert [(p["period"], p["revenue_inr"], p["itr_cost_inr"]) for p in body["series"]] == [
        (f"{day - timedelta(days=1):%Y-%m-%d}", 499, 0), (f"{day + timedelta(days=1):%Y-%m-%d}", 0, 0.5)]


async def test_the_customer_list_knows_who_owns_an_added_company():
    from app.models import User
    _, _, token = await company(role="admin")
    _, uid, _ = await company()
    email = (await user_of(uid)).email
    name = f"Added {uuid.uuid4().hex[:8]}"
    async with db_session() as db:
        added = (await memberships.create_company(db, uid, name)).id
        guest = uuid.uuid4()
        db.add(Tenant(id=guest, name=name + " guest"))
        await db.flush()
        db.add(User(id=uuid.uuid4(), tenant_id=guest, role="owner", is_anonymous=True))
        await db.commit()
    async with client() as c:
        async def found(q):
            r = await c.get("/api/admin/tenants", params={"q": q}, headers=auth(token))
            assert r.status_code == 200, r.text
            return r.json()
        mine = await found(name)
        assert [(t["id"], t["owner_email"]) for t in mine["items"]] == [(str(added), email)] and mine["total"] == 1
        assert {t["id"] for t in (await found(email.upper()))["items"]} >= {str(added)} and (await found(email))["total"] == 2
        assert (await found("%_%"))["total"] == 0
        users = (await c.get(f"/api/admin/tenants/{added}", headers=auth(token))).json()["users"]
    assert [(u["email"], u["role"]) for u in users] == [(email, "owner")]


async def test_every_admin_address_refuses_everyone_else():
    import re
    from app.main import app
    _, _, member = await company()
    routes = [(m.upper(), re.sub(r"\{[^}]+\}", str(uuid.uuid4()), path)) for path, ways in app.openapi()["paths"].items()
              if path.startswith("/api/admin") for m in ways]
    assert len(routes) > 20
    async with client() as c:
        for method, path in routes:
            assert (await c.request(method, path, json={})).status_code == 401, (method, path)
            assert (await c.request(method, path, json={}, headers=auth(member))).status_code == 403, (method, path)


async def test_a_short_database_restart_does_not_run_finished_work_again(monkeypatch, empty_queue):
    runs, broken = [], {"left": 0}
    real = jobs_svc._session

    def session():
        if broken["left"]:
            broken["left"] -= 1
            raise ConnectionRefusedError("the database is restarting")
        return real()

    async def work(payload, ctx):
        runs.append(1)
        broken["left"] = 2  # it goes away just as the work is done
    monkeypatch.setattr(jobs_svc, "_session", session)
    monkeypatch.setattr(jobs_svc, "FINISH_RETRY_SECONDS", (0.01, 0.01, 0.01), raising=False)
    monkeypatch.setitem(jobs_svc._handlers, "test_blip", jobs_svc._Handler(work))
    job = await _enqueue("test_blip", {}, str(uuid.uuid4()))
    try:
        await jobs_svc.run_one("w")
    except ConnectionRefusedError:
        pass
    broken["left"] = 0
    async with db_session() as db:
        assert (await db.execute(select(Job.status).where(Job.id == job))).scalar_one() == "done"
        await db.execute(delete(Job).where(Job.id == job))
        await db.commit()
    assert runs == [1]


# ── Checked and found sound ──

async def test_a_title_with_html_stays_text_and_hindi_reaches_the_feed_whole(monkeypatch, sent, no_other_alerts):  # noqa: F811
    asked: list[dict] = []
    title = 'Road <script>alert(1)</script><img src=x onerror=alert(2)> सड़क "निर्माण" & Co'
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: _feed([_listing("THTML", title=title, buyer="<b>PWD</b>")], []))
    monkeypatch.setattr(discovery, "get_tender_feed", lambda: _feed([], asked))
    tenant_id, uid, token = await company(name="<i>Evil</i> Infra")
    async with db_session() as db:
        db.add(SavedSearch(tenant_id=tenant_id, user_id=uid, name="<u>mine</u>", filters={"words": "road"}, seen_irns=[]))
        await db.commit()
    await alerts_svc.run_daily_digest({})
    mail, = to(sent, (await user_of(uid)).email)
    html = mail["htmlContent"]
    assert "सड़क" in html and not any(x in html for x in ("<script>alert", "<img src=x", "<b>PWD</b>", "<u>mine</u>"))
    async with client() as c:
        assert (await c.get("/api/discovery/feed", params={"q": 'सड़क निर्माण & "c/w" 100%'}, headers=auth(token))).status_code == 200
    assert asked[0]["q"] == 'सड़क निर्माण & "c/w" 100%'
