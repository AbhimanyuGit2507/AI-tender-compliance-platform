"""Platform behaviour around the product: CORS, health, guests, trial, tender files, WhatsApp, broadcast, emails, awards."""
from __future__ import annotations

import hashlib
import hmac
import inspect
import json
import re
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import fitz
import pytest
from sqlalchemy import func, select, update

from app.core.deadlines import now_india
from app.core.config import get_settings
from app.models import (
    ComplianceResult, CreditLedgerEntry, EmailLog, FeedTender, Instrument, Job, MarketIntelCache, Notification, Tenant,
    Tender, TenderDocument, TenderRequirement, User,
)
from app.services.email_service import EmailService, get_email_service
from app.services.llm_router import LLMRouter, LLMUnavailableError
from app.services.storage import get_storage_backend
from tests.platform_helpers import auth, client, company, db_session, join, wallet

pytestmark = pytest.mark.asyncio


def _pdf(*pages: str) -> bytes:
    d = fitz.open()
    for text in pages:
        d.new_page().insert_text((50, 100), text)
    return d.tobytes()


async def _tender(tenant_id, **kw) -> uuid.UUID:
    tid = uuid.uuid4()
    async with db_session() as db:
        db.add(Tender(id=tid, tenant_id=tenant_id, **{"title": "Road work", "status": "ready", **kw}))
        await db.commit()
    return tid


@pytest.fixture
def ai_down(monkeypatch):
    async def down(self, *a, **k):
        raise LLMUnavailableError("tier1")
    monkeypatch.setattr(LLMRouter, "complete", down)
    monkeypatch.setattr(LLMRouter, "generate", down)


# ── CORS and health ──

@pytest.mark.parametrize("origin,allowed", [
    ("https://bidbharo.vercel.app", True), ("https://bidkaro.vercel.app", True),
    ("https://bidbharo-5jhwlhfxu-bidd3.vercel.app", True), ("https://bidkaro-git-main-bidd3.vercel.app", True),
    ("https://evil.vercel.app", False), ("https://bidbharo-evil.vercel.app", False),
    ("https://bidbharo.vercel.app.evil.in", False),
])
async def test_only_our_own_sites_may_call_the_api(origin, allowed):
    async with client() as c:
        r = await c.get("/api/health", headers={"Origin": origin})
    assert r.headers.get("access-control-allow-origin") == (origin if allowed else None)


async def test_ready_checks_the_database_storage_and_queue(monkeypatch):
    async with client() as c:
        r = await c.get("/api/health/ready")
        assert r.status_code == 200, r.text
        assert {k: v["ok"] for k, v in r.json()["checks"].items()} == {"database": True, "storage": True, "queue": True}

        async def broken(*a, **k):
            raise OSError("disk secret-path is gone")
        monkeypatch.setattr(type(get_storage_backend()), "put", broken)
        r = await c.get("/api/health/ready")
        assert r.status_code == 503 and r.json()["checks"]["storage"] == {"ok": False} and "secret-path" not in r.text
        assert (await c.get("/api/health")).status_code == 200


async def test_ready_fails_when_jobs_are_not_being_picked_up():
    old = datetime.utcnow() - timedelta(hours=2)
    async with db_session() as db:
        job = Job(id=uuid.uuid4(), kind="stuck_test", status="queued", run_after=old, created_at=old)
        db.add(job)
        await db.commit()
        try:
            async with client() as c:
                assert (await c.get("/api/health/ready")).json()["checks"]["queue"] == {"ok": False}
        finally:
            await db.delete(job)
            await db.commit()


# ── Guests and sign-in ──

async def test_google_sign_in_without_a_client_id_is_refused(monkeypatch):
    monkeypatch.setattr(get_settings(), "google_client_id", "")
    async with client() as c:
        r = await c.post("/api/auth/google", json={"credential": "a.b.c"})
    assert (r.status_code, r.json()["detail"]["code"]) == (503, "google_not_configured")


async def test_anonymous_sessions_are_limited_per_address(monkeypatch):
    seen = []

    async def limited(key, *a, **k):
        seen.append(key)
        return False, 0, 60
    monkeypatch.setattr("app.core.rate_limiter.check_rate_limit", limited)
    async with client() as c:
        assert (await c.post("/api/auth/anonymous")).status_code == 429
    assert seen


async def test_only_old_empty_guests_are_removed():
    from app.services.guest_cleanup import remove_empty_guests
    old = datetime.utcnow() - timedelta(days=30)
    empty, with_tender, fresh, real = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        for tid, created, anon in ((empty, old, True), (with_tender, old, True), (fresh, datetime.utcnow(), True), (real, old, False)):
            db.add(Tenant(id=tid, name="Anonymous", created_at=created))
            await db.flush()
            db.add(User(id=uuid.uuid4(), tenant_id=tid, is_anonymous=anon, anon_session_id=uuid.uuid4().hex if anon else None))
        db.add(Tender(id=uuid.uuid4(), tenant_id=with_tender, title="Kept"))
        await db.commit()
    assert await remove_empty_guests() >= 1
    async with db_session() as db:
        left = set((await db.execute(select(Tenant.id).where(Tenant.id.in_((empty, with_tender, fresh, real))))).scalars())
    assert left == {with_tender, fresh, real}


async def test_unclaimed_trial_uploads_go_after_thirty_days():
    from app.models import TenderDocument
    from app.services.guest_cleanup import remove_unclaimed_uploads
    from app.services.storage import get_storage_backend
    storage, now = get_storage_backend(), datetime.utcnow()
    #        days old, guest, status
    cases = {"unclaimed": (31, True, "trial"), "recent": (29, True, "trial"), "signed_up": (90, False, "trial"), "own_work": (90, True, "active")}
    ids = {k: (uuid.uuid4(), f"test/{uuid.uuid4().hex}.pdf") for k in cases}
    async with db_session() as db:
        for k, (days, anon, status) in cases.items():
            tid, key = uuid.uuid4(), ids[k][1]
            db.add(Tenant(id=tid, name="Anonymous", created_at=now - timedelta(days=days)))
            await db.flush()
            db.add(User(id=uuid.uuid4(), tenant_id=tid, is_anonymous=anon, anon_session_id=uuid.uuid4().hex if anon else None))
            db.add(Tender(id=ids[k][0], tenant_id=tid, title=k, status=status, created_at=now - timedelta(days=days)))
            await db.flush()
            await storage.put(key, b"%PDF-1.4", "application/pdf")
            db.add(TenderDocument(tenant_id=tid, tender_id=ids[k][0], filename="nit.pdf", doc_category="nit", storage_key=key))
        await db.commit()
    assert await remove_unclaimed_uploads() >= 1
    async with db_session() as db:
        left = set((await db.execute(select(Tender.title).where(Tender.id.in_([i for i, _ in ids.values()])))).scalars())
    assert left == {"recent", "signed_up", "own_work"}
    for k, (_, key) in ids.items():
        if k == "unclaimed":
            with pytest.raises(Exception):
                await storage.get(key)
        else:
            assert await storage.get(key)
            await storage.delete(key)


async def test_me_survives_two_gstin_facts():
    from app.models import CompanyFact
    tenant_id, _, token = await company()
    async with db_session() as db:
        db.add_all([CompanyFact(tenant_id=tenant_id, fact_category="statutory", fact_key="gstin", raw_value=v)
                    for v in ("27AAAAA0000A1Z5", "29AAAAA0000A1Z5")])
        await db.commit()
    async with client() as c:
        assert (await c.get("/api/auth/me", headers=auth(token))).status_code == 200


# ── Free read ──

async def _trial(c, name="nit.pdf", data=None, ua=None):
    return await c.post("/api/trial/analyze", files={"file": (name, data if data is not None else _pdf("NOTICE INVITING TENDER"), "application/pdf")},
                        headers={"User-Agent": ua})


async def test_a_refused_file_or_a_busy_ai_does_not_use_up_the_free_read(ai_down):
    ua = f"test-{uuid.uuid4().hex}"
    async with client() as c:
        assert (await _trial(c, "nit.docx", ua=ua)).status_code == 415
        r = await _trial(c, data=_pdf(""), ua=ua)
        assert (r.status_code, r.json()["detail"]["code"]) == (422, "file_unreadable")
        r = await _trial(c, ua=ua)
        assert (r.status_code, r.json()["detail"]["code"]) == (503, "ai_unavailable")
        assert (await c.get("/api/trial/status", headers={"User-Agent": ua})).json()["available"] is True


# ── Tender files, pages, translation ──

async def _with_docs(tenant_id):
    tid = await _tender(tenant_id, summary_jsonb={"detailed_scope": "Widening of the road", "red_flags": ["LD at 10%"]})
    storage, ids = get_storage_backend(), []
    async with db_session() as db:
        for n, pages in enumerate((("FIRST ONLY",), ("SECOND A", "SECOND B"))):
            key = f"{tenant_id}/{tid}/{n}.pdf"
            await storage.put(key, _pdf(*pages))
            d = TenderDocument(id=uuid.uuid4(), tenant_id=tenant_id, tender_id=tid, filename=f"{n}.pdf", doc_category="nit",
                               storage_key=key, created_at=datetime.utcnow() + timedelta(seconds=n))
            db.add(d)
            ids.append((d.id, key))
        await db.commit()
    return tid, ids


async def test_a_page_image_comes_from_the_cited_document():
    tenant_id, _, token = await company()
    tid, docs = await _with_docs(tenant_id)
    other, _, _ = await company()
    _, foreign = await _with_docs(other)
    url = f"/api/tenders/{tid}/pages/2/image"
    async with client() as c:
        assert (await c.get(url, headers=auth(token))).status_code == 404  # the first NIT has one page
        r = await c.get(url, params={"doc_id": str(docs[1][0])}, headers=auth(token))
        assert r.status_code == 200 and r.content.startswith(b"\x89PNG")
        assert (await c.get(url, params={"doc_id": str(foreign[1][0])}, headers=auth(token))).status_code == 404


async def test_deleting_a_tender_deletes_its_files():
    tenant_id, _, token = await company()
    tid, docs = await _with_docs(tenant_id)
    async with client() as c:
        assert (await c.delete(f"/api/tenders/{tid}", headers=auth(token))).status_code == 200
    for _, key in docs:
        with pytest.raises(FileNotFoundError):
            await get_storage_backend().get(key)


async def test_translation_says_when_the_ai_is_busy_and_charges_nothing(ai_down):
    tenant_id, _, token = await company(credits=50)
    tid, _ = await _with_docs(tenant_id)
    async with client() as c:
        r = await c.post(f"/api/tenders/{tid}/summary/translate", json={"language": "hi"}, headers=auth(token))
    assert (r.status_code, r.json()["detail"]["code"]) == (503, "ai_unavailable")
    assert await wallet(tenant_id) == (50, 50)


async def test_a_broken_translation_is_not_kept(fake_llm):
    tenant_id, _, token = await company()
    tid, _ = await _with_docs(tenant_id)
    async with client() as c:
        async def translate():
            return await c.post(f"/api/tenders/{tid}/summary/translate", json={"language": "hi"}, headers=auth(token))
        fake_llm.content = "Sorry, here is the text"
        assert (await translate()).status_code == 503
        fake_llm.content = "```json\n" + json.dumps({"scope": "सड़क", "red_flags": ["एलडी 10%"]}) + "\n```"
        r = await translate()
        assert (r.status_code, r.json()["scope"], r.json()["cached"]) == (200, "सड़क", False)
        assert (await translate()).json()["cached"] is True


# ── WhatsApp ──

def _wa(phone, text, mid):
    return json.dumps({"entry": [{"changes": [{"value": {"messages": [
        {"from": phone.lstrip("+"), "id": mid, "text": {"body": text}}]}}]}]}).encode()


async def test_whatsapp_calls_must_be_signed_and_count_once(monkeypatch):
    monkeypatch.setattr(get_settings(), "whatsapp_app_secret", "app-secret")
    _, uid, _ = await company()
    phone = f"+919{str(uuid.uuid4().int)[:9]}"
    async with db_session() as db:
        await db.execute(update(User).where(User.id == uid).values(whatsapp_phone=phone, whatsapp_opt_in=True))
        await db.commit()

    async def opted():
        async with db_session() as db:
            return (await db.execute(select(User.whatsapp_opt_in).where(User.id == uid))).scalar_one()

    async with client() as c:
        async def post(body, sig=None):
            sig = sig or "sha256=" + hmac.new(b"app-secret", body, hashlib.sha256).hexdigest()
            return await c.post("/api/whatsapp/webhook", content=body, headers={"X-Hub-Signature-256": sig})
        stop, start = _wa(phone, "STOP", uuid.uuid4().hex), _wa(phone, "START", uuid.uuid4().hex)
        assert (await post(stop, sig="sha256=00")).status_code == 401
        assert (await c.post("/api/whatsapp/webhook", content=stop)).status_code == 401
        assert await opted() is True
        assert (await post(start)).status_code == 200
        assert (await post(stop)).json()["updated"] == 1
        assert (await post(start)).json()["updated"] == 0  # the same START delivered again
        assert await opted() is False


async def test_a_provider_without_signatures_needs_our_secret_in_the_url(monkeypatch):
    s = get_settings()
    async with client() as c:
        for provider, secret, given, expected in (("interakt", "", "", 401), ("interakt", "s3cret", "no", 401),
                                                  ("disabled", "s3cret", "s3cret", 401), ("wati", "s3cret", "s3cret", 200)):
            monkeypatch.setattr(s, "whatsapp_provider", provider)
            monkeypatch.setattr(s, "whatsapp_webhook_secret", secret)
            r = await c.post(f"/api/whatsapp/webhook?token={given}", json={})
            assert r.status_code == expected, (provider, given)


async def test_whatsapp_status_is_honest_when_no_provider_is_connected():
    _, _, token = await company()
    async with client() as c:
        assert (await c.get("/api/whatsapp/preferences", headers=auth(token))).json()["whatsapp_available"] is False


# ── Broadcast ──

async def test_a_broadcast_reaches_each_person_once(monkeypatch):
    from app.models import NewsletterSubscriber
    from app.services.messages.segments import Person
    _, _, token = await company(role="superadmin")
    people = [f"b{n}_{uuid.uuid4().hex[:8]}@example.in" for n in range(3)]
    sent, bad = [], {people[1]}

    async def segment(db, name, channel="email", audience=None):
        return [Person(p, None, None, "") for p in people]
    monkeypatch.setattr("app.services.messages.campaigns.people", segment)
    monkeypatch.setattr("app.services.messages.limits.in_hours", lambda *a: True)
    async with db_session() as db:
        db.add_all([NewsletterSubscriber(email=p, is_active=True) for p in people])
        await db.commit()
    monkeypatch.setattr(get_settings(), "brevo_api_key", "k")

    async def post(self, url, json=None, headers=None):
        import httpx
        to = json["to"][0]["email"]
        if to in bad:
            return httpx.Response(400, text="bad address")
        sent.append(to)
        return httpx.Response(201, json={"messageId": "m"})
    body = {"subject": "Hello there", "body": "Some news", "segment": "newsletter"}
    async with client() as c:
        async def send(**kw):
            with monkeypatch.context() as m:
                m.setattr("app.services.email_service.httpx.AsyncClient", type("C", (), {
                    "__init__": lambda s, **k: None, "__aenter__": _self, "__aexit__": _none, "post": post}))
                return await c.post("/api/admin/comms/broadcast", json={**body, **kw}, headers=auth(token))
        assert (await send()).status_code == 422
        key = uuid.uuid4().hex
        r = (await send(idempotency_key=key)).json()
        assert (r["sent_count"], r["failed_count"], r["status"]) == (2, 1, "partial")
        bad.clear()
        r = (await send(idempotency_key=key)).json()
        assert (r["sent_count"], r["failed_count"], r["status"]) == (3, 0, "sent")
        assert sorted(sent) == sorted(people)
        assert (await send(idempotency_key=key, body="Other text")).json()["detail"]["code"] == "idempotency_key_reused"


async def _self(self):
    return self


async def _none(self, *a):
    return None


async def test_paying_customers_who_opted_out_get_no_broadcast():
    from app.api.admin import _segment_recipients
    from app.models import PaymentOrder
    email = f"out_{uuid.uuid4().hex[:8]}@example.in"
    tenant_id, uid, _ = await company(email=email)
    async with db_session() as db:
        db.add(PaymentOrder(tenant_id=tenant_id, user_id=uid, plan_id="single", plan_name="s", order_id=uuid.uuid4().hex,
                            receipt="r", amount_paise=100, amount_inr=1, credits_to_grant=1, status="paid"))
        await db.execute(update(User).where(User.id == uid).values(marketing_opt_in=False))
        await db.commit()
        assert email not in await _segment_recipients(db, "paying")


async def test_the_settings_screen_that_changed_nothing_is_gone():
    _, _, token = await company(role="superadmin")
    async with client() as c:
        assert (await c.put("/api/admin/settings/x", json={"value": {}}, headers=auth(token))).status_code == 404


# ── Every link in an email or notification opens a real page ──

REPO = Path(__file__).resolve().parents[2]


def _screen_exists(path: str) -> bool:
    routes = re.findall(r'<Route\s+path="([^"]+)"', (REPO / "src/App.jsx").read_text())
    path = "/" + path.split("?")[0].split("#")[0].strip("/")
    for route in routes:
        if route == "*":
            continue
        pattern = re.sub(r"/:\w+\?", r"(?:/[^/]+)?", "/" + route.strip("/"))
        pattern = re.sub(r":\w+", r"[^/]+", pattern).replace("/*", "(?:/.*)?")
        if re.fullmatch(pattern, path):
            return True
    return False


async def test_every_email_links_to_a_real_page(monkeypatch):
    from tests.platform_helpers import app
    base, mails = get_settings().public_app_url.rstrip("/"), []

    async def capture(self, *a, **kw):
        mails.append((kw.get("template_type"), kw.get("html_content")))
        return {"success": True, "status": "sent"}
    monkeypatch.setattr(EmailService, "_send_brevo_email", capture)
    special = {"accept_url": f"{base}/invite?token=x", "confirm_url": f"{base}/api/newsletter/confirm?token=x",
               "cta_url": f"{base}/today", "role": "member", "tender_id": uuid.uuid4(),
               "sections": [{"name": "s", "edit_link": f"{base}/find?alert=x", "items": [{
                   "title": "t", "value": "v", "closing": "c", "verdict": "QUALIFIED", "link": f"{base}/find/IRN1",
                   "not_for_me": f"{base}/api/alerts/feedback?token=x"}]}],
               "items": [{"title": "t", "body": "b", "link": f"{base}/instruments"}], "paragraphs": ["p"],
               "companies": [{"company": "c", "lines": ["l"]}]}
    svc, senders = get_email_service(), [n for n in dir(EmailService) if n.startswith("send_")]
    for name in senders:
        params = inspect.signature(getattr(svc, name)).parameters.values()
        args = {}
        for p in params:
            if p.default is inspect.Parameter.empty:
                ann = str(p.annotation)
                args[p.name] = special.get(p.name, 5 if "int" in ann or "float" in ann else "a@example.in" if "email" in p.name else "login" if p.name == "purpose" else datetime.utcnow() if "datetime" in ann else "x")
        await getattr(svc, name)(**args)
    assert len(mails) == len(senders)
    api = {getattr(r, "path", None) for r in app.routes} | set(app.openapi()["paths"])
    for template, html in mails:
        for href in re.findall(r'href="([^"]+)"', html):
            if not href.startswith(base):
                continue
            path = href[len(base):] or "/"
            ok = path.split("?")[0] in api if path.startswith("/api/") else _screen_exists(path)
            assert ok, f"{template} links to {path}"


async def test_links_in_reminders_and_drips_open_real_pages():
    found = 0
    for f in (REPO / "backend/app").rglob("*.py"):
        text = f.read_text()
        for path in re.findall(r'\{base\}(/[^"\s)]*)"', text) + re.findall(r'\blink=f?"(/[^"]*)"', text):
            path = re.sub(r"\{[^}]+\}", "x", path)
            found += 1
            assert path.startswith("/api/") or _screen_exists(path), f"{f.name} links to {path}"
    assert found > 8


# ── Awards and feed ──

async def test_awards_use_the_providers_field_names(monkeypatch):
    from app.services import market_intel
    _, _, token = await company()
    state = f"s{uuid.uuid4().hex[:6]}"
    async with db_session() as db:
        db.add(MarketIntelCache(cache_key=f"awards:winner:{state}:all", fetched_at=datetime.utcnow(), payload_jsonb={
            "group_by": "winner", "total": {"contracts": 7, "tenders": 6, "value_inr": 9e7, "winners": 2},
            "groups": [{"key": "lt", "name": "L&T Infra", "contracts": 4, "tenders": 4, "value_inr": 5e7,
                        "share_of_value_pct": 55.5, "url": "https://x.in/w/lt"}, {"key": None, "name": None}],
            "note": "Where portals publish them"}))
        await db.commit()
    async with client() as c:
        r = (await c.get("/api/intel/awards", params={"state": state}, headers=auth(token))).json()
        assert r["data"]["items"] == [{"name": "L&T Infra", "contracts": 4, "total_value_inr": 5e7, "share_pct": 55.5, "url": "https://x.in/w/lt"}]
        assert r["data"]["total"] == {"contracts": 7, "winners": 2, "value_inr": 9e7}
        monkeypatch.setattr(get_settings(), "itr_api_key", "")
        r = (await c.get("/api/intel/awards", params={"state": "Nowhere"}, headers=auth(token))).json()
        assert (r["available"], r["code"], r["data"]) == (False, "not_connected", None)
    assert market_intel.normalise_awards({"results": [{"name": "old shape"}]})["items"] == []


async def test_find_says_when_the_feed_is_not_connected(monkeypatch):
    monkeypatch.setattr("app.api.discovery.get_tender_feed", lambda: None)
    _, _, token = await company()
    async with client() as c:
        r = await c.get("/api/discovery/feed", headers=auth(token))
        assert (r.status_code, r.json()["detail"]["code"]) == (503, "feed_not_connected")
        r = await c.get("/api/discovery/public/feed", params={"q": uuid.uuid4().hex})
        assert (r.status_code, r.json()["feed_connected"], r.json()["feed"]) == (200, False, [])


# ── Was our verdict right? ──

async def test_verdict_feedback_is_asked_after_a_result_and_counted_by_clause():
    from app.api.verdicts import accuracy
    from app.services import credits as credits_svc
    tenant_id, uid, token = await company(credits=100, op="admin_grant")
    _, _, stranger = await company()
    tid = await _tender(tenant_id, summary_jsonb={"eligibility_verdict": "ELIGIBLE"}, bid_stage="submitted")
    cat = f"cat_{uuid.uuid4().hex[:8]}"
    reqs = [uuid.uuid4(), uuid.uuid4()]
    async with db_session() as db:
        for rid, status in zip(reqs, ("COMPLIANT", "NON_COMPLIANT")):
            db.add(TenderRequirement(id=rid, tenant_id=tenant_id, tender_id=tid, category=cat, title=status))
            await db.flush()
            db.add(ComplianceResult(tenant_id=tenant_id, tender_id=tid, requirement_id=rid, status=status))
        await db.commit()
    url = f"/api/tenders/{tid}/verdict-feedback"
    async with client() as c:
        h = auth(token)
        assert (await c.get(url, headers=h)).json()["can_answer"] is False
        assert (await c.put(url, json={"was_right": True}, headers=h)).status_code == 409
        await c.patch(f"/api/tenders/{tid}", json={"bid_stage": "lost"}, headers=h)
        r = (await c.get(url, headers=h)).json()
        assert (r["ask"], r["verdict"]) == (False, None)  # the paid verdict is not leaked
        async with db_session() as db:
            await credits_svc.charge(db, tenant_id, uid, "eligibility", tid)
            await db.commit()
        r = (await c.get(url, headers=h)).json()
        assert (r["ask"], r["verdict"], len(r["clauses"])) == (True, "ELIGIBLE", 2)
        r = await c.put(url, json={"was_right": False, "reason": "Turnover year", "wrong_requirement_ids": [str(reqs[0])]}, headers=h)
        assert r.json()["wrong_requirement_ids"] == [str(reqs[0])]
        assert (await c.get(url, headers=h)).json()["ask"] is False
        assert (await c.get(url, headers=auth(stranger))).status_code == 404
        assert (await c.get("/api/admin/verdict-accuracy", headers=h)).status_code == 403
        _, _, admin = await company(role="superadmin")
        a = (await c.get("/api/admin/verdict-accuracy", headers=auth(admin))).json()
    assert next(x for x in a["by_clause_type"] if x["category"] == cat) == {"category": cat, "judged": 2, "wrong": 1, "accuracy_pct": 50.0}
    async with db_session() as db:
        assert (await accuracy(db))["answers"] >= 1


# ── Weekly summary and EMD reminders ──

def _next_monday():
    from app.services.scheduler import today_ist
    d = today_ist()
    return d + timedelta(days=(7 - d.weekday()) % 7)


async def test_weekly_summary_goes_once_to_people_who_run_the_company(monkeypatch):
    from app.services.weekly_summary import run_weekly_summary
    tenant_id, _, _ = await company(name="Weekly Co", email=(owner := f"w_{uuid.uuid4().hex[:8]}@example.in"))
    quiet, _, _ = await company(email=(idle := f"q_{uuid.uuid4().hex[:8]}@example.in"))
    _, member_id, _ = await company(email=(member := f"m_{uuid.uuid4().hex[:8]}@example.in"))
    await join(member_id, tenant_id, "member")
    lost = await _tender(tenant_id, bid_stage="lost")
    await _tender(tenant_id, title="Bridge", closing_at=now_india() + timedelta(days=4))
    async with db_session() as db:
        db.add(Instrument(tenant_id=tenant_id, tender_id=lost, kind="emd", mode="dd", amount_inr=1234567, status="refund_due"))
        await db.commit()
    got = []

    async def capture(self, *a, **kw):
        got.append(kw)
        await self._record_email_log(recipient=kw["to_email"], subject=kw["subject"], template_type=kw["template_type"],
                                     status="sent", related_id=kw["related_id"])
        return {"success": True, "status": "sent"}
    monkeypatch.setattr(EmailService, "_send_brevo_email", capture)
    payload = {"date": _next_monday().isoformat()}
    await run_weekly_summary({"date": (_next_monday() + timedelta(days=1)).isoformat()})
    assert not got
    await run_weekly_summary(payload)
    await run_weekly_summary(payload)
    mine = [m for m in got if m["to_email"] in (owner, idle, member)]
    assert [m["to_email"] for m in mine] == [owner]
    html = mine[0]["html_content"]
    assert "₹12,34,567" in html and "Bridge" in html and "Weekly Co" in html
    async with db_session() as db:
        notes = (await db.execute(select(Notification).where(Notification.tenant_id.in_((tenant_id, quiet)),
                                                             Notification.kind == "weekly_summary"))).scalars().all()
    assert [n.tenant_id for n in notes] == [tenant_id] and notes[0].emailed_at is not None

    off = re.search(r'href="[^"]*(/api/newsletter/weekly-summary/off\?token=[^"]+)"', html).group(1)
    async with client() as c:
        assert (await c.get("/api/newsletter/weekly-summary/off?token=x.y")).status_code == 400
        assert (await c.post(off)).status_code == 200
    async with db_session() as db:
        u = (await db.execute(select(User).where(User.email == owner))).scalar_one()
        assert u.weekly_summary_opt_in is False and u.tender_alerts_opt_in is True


async def test_emd_reminders_when_the_due_date_passes_and_every_30_days():
    from app.services.reminders import collect
    from app.services.scheduler import today_ist
    today = today_ist()
    tenant_id, _, _ = await company()

    async def keys(waited, due=None):
        async with db_session() as db:
            i = Instrument(id=uuid.uuid4(), tenant_id=tenant_id, kind="emd", mode="dd", amount_inr=5000, status="refund_due",
                           status_changed_at=datetime.utcnow() - timedelta(days=waited),
                           refund_due_on=today + timedelta(days=due) if due is not None else None)
            db.add(i)
            await db.commit()
            out = [r["dedupe_key"] for r in await collect(db, today) if str(i.id) in r["dedupe_key"]]
        return [k.split(":")[0] + ("" if len(k.split(":")) < 4 else ":" + k.split(":")[3]) for k in out]
    assert await keys(10) == []
    assert await keys(10, due=5) == []
    assert await keys(10, due=-1) == ["inst-refund-due"]
    assert await keys(35) == ["inst-refund"]
    assert await keys(65) == ["inst-refund:60"]
    assert await keys(95, due=-60) == ["inst-refund:90"]


async def test_a_listed_admin_gets_in_only_once_the_email_is_verified(monkeypatch):
    email, password = f"boss_{uuid.uuid4().hex[:8]}@infra.com", "Boss-Pass-123"
    monkeypatch.setattr(get_settings(), "admin_emails", f"other@infra.com, {email.upper()}")
    async with client() as c:
        async def role_and_access():
            token = (await c.post("/api/auth/login", json={"email": email, "password": password})).json()["access_token"]
            head = {"Authorization": f"Bearer {token}"}
            return ((await c.get("/api/auth/me", headers=head)).json()["role"],
                    (await c.get("/api/admin/metrics", headers=head)).status_code)

        await c.post("/api/auth/register", json={"email": email, "password": password, "company_name": "Boss Co"})
        assert await role_and_access() == ("owner", 403)  # anyone can type this address into the sign-up form
        await get_email_service().save_otp(email, "246810", purpose="reset")
        done = await c.post("/api/auth/reset-password", json={"email": email, "otp": "246810", "new_password": password})
        assert done.status_code == 200
        assert await role_and_access() == ("admin", 200)
