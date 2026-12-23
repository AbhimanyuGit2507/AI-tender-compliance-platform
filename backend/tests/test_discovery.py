"""
BidBharo — Tests for the live tender discovery feed (India Tenders Register adapter).
The ITR API is mocked with httpx.MockTransport; no network or API key needed.
"""
from __future__ import annotations

import uuid

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.api import discovery
from app.core.database import get_session_factory
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.models import CompanyFact, Tenant, Tender, User
from app.services.tender_feed import ITRClient, TenderFeedError

app = create_app()
db_session = get_session_factory()

SEARCH_PAYLOAD = {
    "total": 2, "page": 1, "per_page": 20, "has_more": False, "next_page": None,
    "tenders": [
        {"irn": "TFBC02998D0BE", "title": "Road surface repair works", "buyer": "NE Rly / Engineering",
         "state": "uttar-pradesh", "category": "works", "district": None, "value_inr": 2_00_00_000.0,
         "emd_inr": 2_00_000.0, "published_at": "2026-11-20T10:48:00.000Z",
         "closing_at": "2026-12-30T09:30:00.000Z", "status": "active",
         "source": {"id": "ireps", "name": "IREPS", "tender_id": "NER-IZN-2026-125"},
         "url": "https://indiatendersregister.com/tender/x-TFBC02998D0BE"},
        {"irn": "TBAC752AED2FA", "title": "Mega bridge package", "buyer": "NHAI", "state": "bihar",
         "category": "works", "value_inr": 500_00_00_000.0, "emd_inr": 5_00_00_000.0,
         "closing_at": "2027-01-10T09:30:00.000Z", "status": "active",
         "source": {"id": "cppp", "name": "CPPP", "tender_id": "2026_NHAI_1"}, "url": "https://x/y"},
    ],
}
DETAIL_PAYLOAD = {
    "irn": "TFBC02998D0BE", "title": "Road surface repair works", "ref_no": "NER-IZN-2026-125",
    "buyer": {"chain": ["Indian Railways", "NE Rly", "Engineering"]},
    "source": {"id": "ireps", "name": "IREPS", "tender_id": "NER-IZN-2026-125"},
    "category": "works", "value_inr": 2_00_00_000.0, "emd_inr": 2_00_000.0,
    "dates": {"bid_submission_end": "2026-12-30T09:30:00.000Z"}, "location": {"text": "Izzatnagar"},
    "status": "active", "flags": {}, "corrigenda": [], "url": "https://x/t",
    "documents": [{"id": 11, "name": "NIT.pdf", "kind": "nit"}, {"id": 12, "name": "drawing.dwg", "kind": "drawing"}],
}


def _mock_itr(calls: list[str]) -> ITRClient:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        assert request.headers["Authorization"] == "Bearer test-key"
        if request.url.path.endswith("/tenders/search"):
            return httpx.Response(200, json=SEARCH_PAYLOAD)
        if request.url.path.endswith("/tender/TFBC02998D0BE"):
            return httpx.Response(200, json=DETAIL_PAYLOAD)
        if request.url.path.endswith("/tender/TMISSING00000"):
            return httpx.Response(404, json={"error": "not_found", "message": "No such tender."})
        return httpx.Response(402, json={"error": "insufficient_balance", "message": "Top up."})

    return ITRClient(api_key="test-key", transport=httpx.MockTransport(handler))


async def _make_user(with_vault: bool) -> tuple[str, uuid.UUID]:
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    email = f"disc_{uuid.uuid4().hex[:8]}@example.in"
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Test Infra", plan_tier="free", credit_balance=10))
        await db.flush()
        db.add(User(id=user_id, tenant_id=tenant_id, email=email, password_hash=hash_password("Password123!"),
                    role="owner", is_anonymous=False))
        if with_vault:
            for year, amt in ((2024, 1_00_00_000.0), (2023, 90_00_000.0), (2022, 80_00_000.0)):
                db.add(CompanyFact(tenant_id=tenant_id, fact_category="turnover", fact_key=f"turnover_{year}",
                                   numeric_value=amt, json_payload={"year": year}, verification_status="verified"))
            db.add(CompanyFact(tenant_id=tenant_id, fact_category="project", fact_key="Rail road works",
                               numeric_value=1_80_00_000.0, json_payload={"completion_year": 2025}, verification_status="verified"))
        await db.commit()
    token = create_access_token(user_id, tenant_id, "owner")
    return token, tenant_id


@pytest.mark.asyncio
async def test_client_maps_errors_and_caches():
    calls: list[str] = []
    client = _mock_itr(calls)
    await client.search(q="road")
    await client.search(q="road")
    assert calls.count("GET /api/v1/tenders/search") == 1  # second call served from cache
    with pytest.raises(TenderFeedError) as e404:
        await client.tender("TMISSING00000")
    assert e404.value.status_code == 404
    with pytest.raises(TenderFeedError) as e402:
        await client.download(99)
    assert e402.value.status_code == 503  # wallet problems are ops issues, not client errors
    with pytest.raises(ValueError):
        await client.search(bogus="x")


@pytest.mark.asyncio
async def test_feed_unconfigured_returns_503(monkeypatch):
    monkeypatch.setattr(discovery, "get_tender_feed", lambda: None)
    token, _ = await _make_user(with_vault=False)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        res = await c.get("/api/discovery/feed", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 503


@pytest.mark.asyncio
async def test_feed_prequalifies_against_real_vault(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(discovery, "get_tender_feed", lambda: _mock_itr(calls))

    token, _ = await _make_user(with_vault=False)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        res = await c.get("/api/discovery/feed?q=road", headers={"Authorization": f"Bearer {token}"})
    body = res.json()
    assert res.status_code == 200 and body["profile_complete"] is False
    assert {i["qualification"]["verdict"] for i in body["feed"]} == {"NEEDS_PROFILE"}

    token, _ = await _make_user(with_vault=True)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        res = await c.get("/api/discovery/feed?q=road", headers={"Authorization": f"Bearer {token}"})
        only = await c.get("/api/discovery/feed?q=road&qualified_only=true", headers={"Authorization": f"Bearer {token}"})
    verdicts = {i["external_id"]: i["qualification"]["verdict"] for i in res.json()["feed"]}
    # avg turnover 90L >= 30% of 2Cr (60L); 1.8Cr project >= 80% of 2Cr (1.6Cr)
    assert verdicts["TFBC02998D0BE"] == "QUALIFIED"
    assert verdicts["TBAC752AED2FA"] == "DISQUALIFIED"
    assert [i["external_id"] for i in only.json()["feed"]] == ["TFBC02998D0BE"]


@pytest.mark.asyncio
async def test_import_creates_tender_once(monkeypatch):
    from app.models import Job

    calls: list[str] = []
    monkeypatch.setattr(discovery, "get_tender_feed", lambda: _mock_itr(calls))
    token, tenant_id = await _make_user(with_vault=False)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        first = await c.post("/api/discovery/TFBC02998D0BE/import", headers={"Authorization": f"Bearer {token}"})
        again = await c.post("/api/discovery/TFBC02998D0BE/import", headers={"Authorization": f"Bearer {token}"})
        missing = await c.post("/api/discovery/TMISSING00000/import", headers={"Authorization": f"Bearer {token}"})
    assert first.status_code == 202 and first.json()["documents_queued"] == 1  # drawing skipped
    assert again.json()["tender_id"] == first.json()["tender_id"]
    assert missing.status_code == 404
    async with db_session() as db:
        tenders = (await db.execute(select(Tender).where(Tender.tenant_id == tenant_id))).scalars().all()
        jobs = (await db.execute(select(Job).where(Job.dedupe_key == first.json()["tender_id"]))).scalars().all()
    assert len(tenders) == 1 and tenders[0].reference_no == "NER-IZN-2026-125"
    # The import is a durable job committed with the tender and its charge.
    assert len(jobs) == 1 and jobs[0].kind == "discovery_import" and jobs[0].status == "queued"
    assert [d["kind"] for d in jobs[0].payload["docs"]] == ["nit"]
    async with db_session() as db:  # do not leave a runnable job in the shared dev database
        await db.delete(await db.get(Job, jobs[0].id))
        await db.commit()


@pytest.mark.asyncio
async def test_feed_needs_a_registered_account(monkeypatch):
    """A guest token must not be able to spend the paid ITR wallet."""
    monkeypatch.setattr(discovery, "get_tender_feed", lambda: _mock_itr([]))
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Anonymous", plan_tier="free", credit_balance=0))
        await db.flush()
        db.add(User(id=user_id, tenant_id=tenant_id, role="owner", is_anonymous=True, anon_session_id="s" * 48))
        await db.commit()
    guest = create_access_token(user_id, tenant_id, "owner", is_anonymous=True)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/api/discovery/feed", headers={"Authorization": f"Bearer {guest}"})
    assert r.status_code in (401, 403)


@pytest.mark.asyncio
async def test_import_job_downloads_with_the_live_api_shape(monkeypatch):
    """ITR names the signed link `url`; the job must store the file and queue its ingestion."""
    from app.models import Job, Tender, TenderDocument

    def handler(req: httpx.Request):
        if req.url.path.endswith("/account"):
            return httpx.Response(200, json={"balance_inr": 50})
        return httpx.Response(200, json={"status": "ready", "url": "https://blob.example/n.pdf",
                                         "charged_inr": 0.5, "document": {"id": 11, "name": "nit.pdf"}})

    feed = ITRClient("k", transport=httpx.MockTransport(handler))

    async def fake_fetch(url: str) -> bytes:
        assert url == "https://blob.example/n.pdf"
        return b"%PDF-1.4 fake"

    monkeypatch.setattr(feed, "fetch_file", fake_fetch)
    monkeypatch.setattr(discovery, "get_tender_feed", lambda: feed)
    _, tenant_id = await _make_user(with_vault=False)
    tid = uuid.uuid4()
    async with db_session() as db:
        db.add(Tender(id=tid, tenant_id=tenant_id, title="Road", status="processing"))
        await db.commit()
    await discovery.import_documents_job({"tenant_id": str(tenant_id), "tender_id": str(tid),
                                          "irn": "T1", "docs": [{"id": 11, "name": "nit.pdf", "kind": "nit"}]})
    async with db_session() as db:
        docs = (await db.execute(select(TenderDocument).where(TenderDocument.tender_id == tid))).scalars().all()
        jobs = (await db.execute(select(Job).where(Job.payload["tender_id"].astext == str(tid)))).scalars().all()
        assert len(docs) == 1 and docs[0].doc_category == "nit" and docs[0].processing_status == "queued"
        assert len(jobs) == 1 and jobs[0].kind == "ingest_document"
        for j in jobs:  # keep the shared dev database free of runnable jobs
            await db.delete(j)
        await db.commit()
