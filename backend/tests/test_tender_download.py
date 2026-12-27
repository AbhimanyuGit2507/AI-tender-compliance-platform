"""View a live tender free, pay to download its documents, pay the difference to analyse it."""
from __future__ import annotations

import asyncio
import io
import uuid
import zipfile
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.api import discovery
from app.core.config import get_settings
from app.core.database import get_session_factory
from app.main import create_app
from app.models import CreditLedgerEntry, Job, Tenant, TenderDocument
from app.services import credits as credits_svc
from app.services import tender_library
from app.services.storage import LocalStorageBackend
from app.services.tender_feed import ITRClient, TenderFeedError
from tests.test_phase2 import _make_user

app = create_app()
db_session = get_session_factory()


class Portal:
    """A fake India Tenders Register: one tender shape for every IRN, with a call log."""

    def __init__(self, docs: int = 2):
        self.calls: list[str] = []
        self.state = "ready"  # ready | waiting | gone
        self.gone: set[int] = set()  # documents the portal will not release
        self.docs = [{"id": 1000 + n, "name": f"Doc {n}.pdf", "kind": "nit" if n == 0 else "boq",
                      "size_bytes": 10, "has_text": False} for n in range(docs)]

        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path.removeprefix("/api/v1")
            if path == "/account":
                return httpx.Response(200, json={"balance_inr": 500})
            self.calls.append(path)
            if path.startswith("/tender/"):
                irn = path.rsplit("/", 1)[-1]
                return httpx.Response(200, json={"irn": irn, "title": f"Road works {irn}",
                                                 "description": "Resurfacing of 4 km road.",
                                                 "value_inr": 2_000_000, "documents": self.docs})
            doc_id = int(path.split("/")[2])
            if self.state == "waiting":
                return httpx.Response(202, json={"status": "waiting", "retry_after": 1})
            if self.state == "gone" or doc_id in self.gone:
                return httpx.Response(410, json={"error": "gone"})
            return httpx.Response(200, json={"status": "ready", "url": f"https://files.test/{doc_id}"})

        self.feed = ITRClient(api_key="test-key", transport=httpx.MockTransport(handler))

        async def fetch_file(url: str) -> bytes:
            await asyncio.sleep(0.05)
            return f"bytes of {url}".encode()

        self.feed.fetch_file = fetch_file

    def downloads(self) -> int:
        return sum(p.startswith("/documents/") for p in self.calls)


@pytest.fixture
def portal(monkeypatch):
    p = Portal()
    monkeypatch.setattr(discovery, "get_tender_feed", lambda: p.feed)
    return p


@pytest_asyncio.fixture(autouse=True)
async def _no_leftover_jobs():
    yield
    async with db_session() as db:  # never leave a runnable import job in the shared dev database
        await db.execute(delete(Job).where(Job.kind == "discovery_import", Job.status == "queued"))
        await db.commit()


async def _user(credits: int = 100, daily_pass_used: bool = True) -> tuple[dict, uuid.UUID]:
    headers, tenant_id, _, _ = await _make_user()
    async with db_session() as db:
        (await db.get(Tenant, tenant_id)).credit_balance = credits
        if daily_pass_used:
            db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type="daily_free_screening", credits_delta=0,
                                     idempotency_key=credits_svc._daily_key(tenant_id)))
        await db.commit()
    return headers, tenant_id


async def _balance(tenant_id: uuid.UUID) -> int:
    async with db_session() as db:
        return (await db.get(Tenant, tenant_id)).credit_balance


def _irn() -> str:
    return f"T{uuid.uuid4().hex[:12].upper()}"


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


async def _finish_analysis(tenant_id, tender_id):
    """What a successful ingestion leaves behind."""
    async with db_session() as db:
        await db.execute(delete(Job).where(Job.payload["tender_id"].astext == tender_id))
        db.add(TenderDocument(tenant_id=tenant_id, tender_id=uuid.UUID(tender_id), filename="nit.pdf",
                              doc_category="nit", storage_key="x", processing_status="done"))
        await db.commit()


async def _delete(headers, tender_id):
    async with _client() as c:
        return await c.delete(f"/api/tenders/{tender_id}", headers=headers)


async def _view(headers, irn):
    async with _client() as c:
        return await c.get(f"/api/discovery/tender/{irn}", headers=headers)


async def _download(headers, irn, doc=1000):
    async with _client() as c:
        return await c.post(f"/api/discovery/tender/{irn}/documents/{doc}/download", headers=headers)


async def _zip(headers, irn, partial=False):
    async with _client() as c:
        return await c.post(f"/api/discovery/tender/{irn}/documents/zip", headers=headers,
                            params={"partial": "true"} if partial else {})


async def _analyse(headers, irn):
    async with _client() as c:
        return await c.post(f"/api/discovery/{irn}/import", headers=headers)


@pytest.mark.asyncio
async def test_viewing_a_tender_is_free_and_shows_description_documents_and_prices(portal):
    headers, tenant_id = await _user()
    irn = _irn()

    res = await _view(headers, irn)

    body = res.json()
    assert res.status_code == 200
    assert body["description"] == "Resurfacing of 4 km road." and len(body["documents"]) == 2
    assert (body["documents_unlocked"], body["documents_cost"], body["read_cost"], body["tender_id"]) == (False, 10, 15, None)
    assert body["qualification"]["verdict"] == "NEEDS_PROFILE"
    assert await _balance(tenant_id) == 100


@pytest.mark.asyncio
async def test_tender_detail_is_billed_once_for_all_users(portal):
    irn = _irn()
    first, _ = await _user()
    second, _ = await _user()
    await _view(first, irn)

    other = Portal()  # a restarted process: empty in-memory cache
    discovery.get_tender_feed = lambda: other.feed  # restored by the portal fixture's monkeypatch
    assert (await _view(second, irn)).status_code == 200
    assert other.calls == []


@pytest.mark.asyncio
async def test_documents_cost_10_credits_once_per_tender(portal):
    headers, tenant_id = await _user()
    irn = _irn()

    one = await _download(headers, irn, 1000)
    two = await _download(headers, irn, 1001)
    again = await _download(headers, irn, 1000)

    assert [r.status_code for r in (one, two, again)] == [200, 200, 200]
    assert one.content == b"bytes of https://files.test/1000" == again.content
    assert "attachment" in one.headers["content-disposition"] and "Doc%200.pdf" in one.headers["content-disposition"]
    assert await _balance(tenant_id) == 90
    assert portal.downloads() == 2  # the repeat came from our cache
    assert (await _view(headers, irn)).json()["documents_unlocked"] is True


@pytest.mark.asyncio
async def test_no_credits_means_no_provider_call(portal):
    headers, tenant_id = await _user(credits=9)

    res = await _download(headers, _irn())

    assert res.status_code == 402 and res.json()["detail"]["code"] == "insufficient_credits"
    assert portal.downloads() == 0 and await _balance(tenant_id) == 9


@pytest.mark.asyncio
@pytest.mark.parametrize("state,status", [("waiting", 202), ("gone", 404)])
async def test_nothing_is_charged_until_a_file_is_delivered(portal, state, status):
    headers, tenant_id = await _user()
    portal.state = state

    res = await _download(headers, _irn())

    assert res.status_code == status
    assert await _balance(tenant_id) == 100


@pytest.mark.asyncio
async def test_a_document_of_another_tender_is_not_served(portal):
    headers, tenant_id = await _user()

    res = await _download(headers, _irn(), 999999)

    assert res.status_code == 404 and portal.downloads() == 0 and await _balance(tenant_id) == 100


@pytest.mark.asyncio
@pytest.mark.parametrize("irn", ["..", "%2e%2e", "T1%3Fx%3D1", "a" * 41])
async def test_a_malformed_tender_id_never_reaches_the_provider(portal, irn):
    headers, _ = await _user()

    assert (await _view(headers, irn)).status_code in (404, 422)
    assert portal.calls == []


@pytest.mark.asyncio
async def test_zip_has_every_document_and_charges_once(portal):
    headers, tenant_id = await _user()
    irn = _irn()

    res = await _zip(headers, irn)

    assert res.status_code == 200
    with zipfile.ZipFile(io.BytesIO(res.content)) as z:
        assert sorted(z.namelist()) == ["Doc 0.pdf", "Doc 1.pdf"]
    assert (await _zip(headers, irn)).status_code == 200
    assert await _balance(tenant_id) == 90 and portal.downloads() == 2


@pytest.mark.asyncio
async def test_zip_names_cannot_escape_the_folder(portal):
    headers, _ = await _user()
    portal.docs[0]["name"] = "../../etc/passwd"
    portal.docs[1]["name"] = "..\\..\\evil.exe"

    res = await _zip(headers, _irn())

    with zipfile.ZipFile(io.BytesIO(res.content)) as z:
        assert not [n for n in z.namelist() if "/" in n or "\\" in n or n.startswith(".")]


@pytest.mark.asyncio
async def test_analysis_after_download_costs_only_the_difference_and_reuses_the_files(portal):
    headers, tenant_id = await _user()
    irn = _irn()
    await _zip(headers, irn)
    assert (await _view(headers, irn)).json()["read_cost"] == 5

    res = await _analyse(headers, irn)

    assert res.status_code == 202 and res.json()["credits_charged"] == 5
    assert await _balance(tenant_id) == 85
    before = portal.downloads()
    await discovery.import_documents_job({"tenant_id": str(tenant_id), "tender_id": res.json()["tender_id"],
                                          "irn": irn, "docs": portal.docs})
    assert portal.downloads() == before
    async with db_session() as db:
        docs = (await db.execute(select(TenderDocument).where(TenderDocument.tenant_id == tenant_id))).scalars().all()
        assert len(docs) == 2
        await db.execute(delete(Job).where(Job.payload["tender_id"].astext == res.json()["tender_id"]))
        await db.commit()


@pytest.mark.asyncio
async def test_a_paid_read_includes_the_downloads_once_analysis_succeeds(portal):
    headers, tenant_id = await _user()
    irn = _irn()
    res = await _analyse(headers, irn)
    assert res.json()["credits_charged"] == 15

    early = await _download(headers, irn)
    assert early.status_code == 409 and early.json()["detail"]["code"] == "analysing"
    view = (await _view(headers, irn)).json()
    assert view["documents_unlocked"] is False and view["documents_analysing"] is True

    await _finish_analysis(tenant_id, res.json()["tender_id"])
    view = (await _view(headers, irn)).json()
    assert view["documents_unlocked"] is True and view["tender_id"]
    assert (await _download(headers, irn)).status_code == 200
    assert await _balance(tenant_id) == 85


@pytest.mark.asyncio
async def test_a_refunded_read_does_not_leave_the_files_free(portal):
    headers, tenant_id = await _user()
    irn = _irn()
    tender_id = (await _analyse(headers, irn)).json()["tender_id"]
    async with db_session() as db:
        await credits_svc.refund(db, tenant_id, uuid.UUID(tender_id), "read", "ingestion_error")
        await db.commit()

    assert (await _download(headers, irn)).status_code == 200
    assert await _balance(tenant_id) == 90


@pytest.mark.asyncio
async def test_the_document_discount_is_used_once(portal):
    headers, tenant_id = await _user()
    irn = _irn()
    await _download(headers, irn)
    first = (await _analyse(headers, irn)).json()
    await _finish_analysis(tenant_id, first["tender_id"])  # deleted before that, the read and its discount come back
    await _delete(headers, first["tender_id"])

    assert (await _view(headers, irn)).json()["read_cost"] == 15
    assert (await _analyse(headers, irn)).json()["credits_charged"] == 15
    assert await _balance(tenant_id) == 70


@pytest.mark.asyncio
async def test_deleting_an_analysed_tender_keeps_its_files(portal):
    headers, tenant_id = await _user()
    irn = _irn()
    tender_id = (await _analyse(headers, irn)).json()["tender_id"]
    await _finish_analysis(tenant_id, tender_id)
    await _delete(headers, tender_id)

    assert (await _download(headers, irn)).status_code == 200
    assert await _balance(tenant_id) == 85


@pytest.mark.asyncio
async def test_a_partial_set_is_charged_only_after_the_user_agrees(portal):
    headers, tenant_id = await _user()
    irn = _irn()
    portal.gone = {1001}

    res = await _zip(headers, irn)

    detail = res.json()["detail"]
    assert res.status_code == 409 and detail["code"] == "partial_documents"
    assert (detail["available"], detail["total"], detail["missing"]) == (1, 2, ["Doc 1.pdf"])
    assert await _balance(tenant_id) == 100

    res = await _zip(headers, irn, partial=True)
    with zipfile.ZipFile(io.BytesIO(res.content)) as z:
        assert sorted(z.namelist()) == ["Doc 0.pdf", "MISSING.txt"]
    assert await _balance(tenant_id) == 90 and portal.downloads() == 3  # the good file was fetched once
    one = await _download(headers, irn, 1001)
    assert one.status_code == 404 and "portal has not released" in one.json()["detail"]


@pytest.mark.asyncio
async def test_an_oversize_document_is_refused_before_the_provider_bills_it(portal):
    headers, tenant_id = await _user()
    portal.docs[0]["size_bytes"] = 60 * 1024 * 1024

    res = await _download(headers, _irn())

    assert res.status_code == 413 and portal.downloads() == 0 and await _balance(tenant_id) == 100


@pytest.mark.asyncio
async def test_unpaid_tenants_downloads_use_the_small_daily_allowance(portal, monkeypatch):
    monkeypatch.setattr(get_settings(), "itr_free_tenant_daily_calls", 1)
    headers, tenant_id = await _user()

    res = await _download(headers, _irn())  # the listing is call 1, the file would be call 2

    assert res.status_code == 429 and portal.downloads() == 0 and await _balance(tenant_id) == 100


@pytest.mark.asyncio
async def test_a_failed_cache_write_leaves_no_partial_file(monkeypatch, tmp_path):
    storage = LocalStorageBackend(str(tmp_path))

    def half_then_fail(self, data):
        with open(self, "wb") as f:
            f.write(data[:2])
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_bytes", half_then_fail)
    with pytest.raises(OSError):
        await storage.put("itr-cache/T1/1", b"abcdef")

    assert not [p for p in tmp_path.rglob("*") if p.is_file()]


@pytest.mark.asyncio
async def test_unpaid_tenants_get_three_feed_tenders_for_download_and_analysis_together(portal):
    headers, _ = await _user(credits=1000)
    irns = [_irn() for _ in range(4)]

    assert [(await _download(headers, i)).status_code for i in irns[:2]] == [200, 200]
    assert (await _analyse(headers, irns[0])).status_code == 202  # same tender: no extra slot
    assert (await _analyse(headers, irns[2])).status_code == 202
    res = await _download(headers, irns[3])

    assert res.status_code == 402 and res.json()["detail"]["code"] == "import_trial_used"
    assert (await _analyse(headers, irns[1])).status_code == 202  # downloaded earlier, still analysable


@pytest.mark.asyncio
async def test_a_failed_read_keeps_the_slot_of_a_downloaded_tender(portal):
    headers, tenant_id = await _user(credits=1000)
    irns = [_irn() for _ in range(4)]
    for i in irns[:3]:
        await _download(headers, i)
    tender_id = (await _analyse(headers, irns[0])).json()["tender_id"]

    async with db_session() as db:
        await credits_svc.refund(db, tenant_id, uuid.UUID(tender_id), "read", "ingestion_error")
        await db.commit()

    assert (await _download(headers, irns[3])).status_code == 402


@pytest.mark.asyncio
async def test_downloaded_tenders_are_listed_and_in_the_credit_history(portal):
    headers, tenant_id = await _user()
    irn = _irn()
    await _download(headers, irn)

    async with _client() as c:
        mine = (await c.get("/api/discovery/unlocked", headers=headers)).json()
    async with db_session() as db:
        ledger = await credits_svc.ledger_page(db, tenant_id)

    assert [(t["irn"], t["title"]) for t in mine["tenders"]] == [(irn, f"Road works {irn}")]
    row = next(r for r in ledger["items"] if r["operation_type"] == "documents_unlock")
    assert (row["delta"], row["kind"], row["reason"]) == (-10, "charge", f"Road works {irn}")


@pytest.mark.asyncio
async def test_simultaneous_downloads_of_one_tender_take_one_slot_and_one_charge(portal):
    headers, tenant_id = await _user(credits=1000)
    irn = _irn()

    res = await asyncio.gather(*[_download(headers, irn, d) for d in (1000, 1001, 1000, 1001)])

    assert [r.status_code for r in res] == [200] * 4 and await _balance(tenant_id) == 990
    assert portal.downloads() == 2  # each file bought from the provider once
    async with db_session() as db:
        assert len(await credits_svc._trial_slots_taken(db, tenant_id)) == 1


@pytest.mark.asyncio
async def test_a_broken_file_host_is_reported_and_not_charged(portal):
    headers, tenant_id = await _user()

    async def broken(url: str) -> bytes:
        raise httpx.ConnectError("boom")

    portal.feed.fetch_file = broken

    assert (await _download(headers, _irn())).status_code == 502
    assert (await _zip(headers, _irn())).status_code == 502
    assert await _balance(tenant_id) == 100


async def _add_doc(tenant_id, tender_id, category, status):
    async with db_session() as db:
        db.add(TenderDocument(tenant_id=tenant_id, tender_id=uuid.UUID(tender_id), filename=f"{category}.pdf",
                              doc_category=category, storage_key="x", processing_status=status))
        await db.commit()


@pytest.mark.asyncio
@pytest.mark.parametrize("jobs_left,nit_status", [(True, "done"), (False, "processing"), (False, "error")])
async def test_a_finished_boq_alone_does_not_open_the_downloads(portal, jobs_left, nit_status):
    headers, tenant_id = await _user()
    irn = _irn()
    tender_id = (await _analyse(headers, irn)).json()["tender_id"]
    if not jobs_left:
        async with db_session() as db:
            await db.execute(delete(Job).where(Job.payload["tender_id"].astext == tender_id))
            await db.commit()
    await _add_doc(tenant_id, tender_id, "boq", "done")
    await _add_doc(tenant_id, tender_id, "nit", nit_status)

    res = await _download(headers, irn)
    await _delete(headers, tender_id)

    assert res.status_code == 409 and portal.downloads() == 0
    assert (await _download(headers, irn)).status_code == 200  # no analysis, so it was not included
    assert await _balance(tenant_id) == 75


@pytest.mark.asyncio
async def test_a_file_is_never_bought_twice_at_once_even_after_a_failed_fetch(portal):
    running, peak, calls = 0, 0, 0
    real = portal.feed.download

    async def slow(*args, **kwargs):
        nonlocal running, peak, calls
        calls += 1
        running += 1
        peak = max(peak, running)
        try:
            await asyncio.sleep(0.1)
            if calls == 1:
                raise TenderFeedError(502, "boom", "boom")
            return await real(*args, **kwargs)
        finally:
            running -= 1

    portal.feed.download = slow
    irn = _irn()

    async def get(delay):
        await asyncio.sleep(delay)
        return await tender_library.fetch_document(portal.feed, irn, 1000)

    await asyncio.gather(get(0), get(0.01), get(0.15), return_exceptions=True)

    assert peak == 1
