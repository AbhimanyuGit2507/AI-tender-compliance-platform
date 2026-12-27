"""The way of a tender from upload to deletion, over the API and the job queue: the gaps the December 2026 audit found."""
import json
import re
import uuid

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.api import discovery
from app.api.tenders import _categorise
from app.core.database import db_session
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.models import CreditLedgerEntry, Job, Tenant, Tender, TenderDocument, TenderRequirement, User
from app.services import credits, ingestion, jobs
from app.services.llm_router import LLMResponse, LLMRouter, LLMUnavailableError
from app.services.storage import LocalStorageBackend, make_storage_key
from app.services.tender_feed import ITRClient
from tests.test_reading_pipeline import AI, NIT_TEXT, _cheap_vectors, pdf  # noqa: F401  (the fixture is used by every test here)

pytestmark = pytest.mark.asyncio
app = create_app()
NIT = NIT_TEXT + "\n4.2 Average annual turnover of last three financial years shall be at least Rs. 5 crore."
CORRIGENDUM = """PUBLIC WORKS DEPARTMENT
CORRIGENDUM No. 1 to NIT No. 11/2026-27
Average annual turnover of last three financial years shall be at least Rs. 2 crore."""
PDF = "application/pdf"


class Shop:
    """A company with 200 credits whose free read of the day is used, and its owner's requests."""

    async def open(self):
        self.tenant, self.user = uuid.uuid4(), uuid.uuid4()
        async with db_session() as db:
            db.add(Tenant(id=self.tenant, name="Audit Infra", credit_balance=200))
            await db.flush()
            db.add(User(id=self.user, tenant_id=self.tenant, role="owner", email=f"a_{uuid.uuid4().hex[:8]}@example.in",
                        password_hash=hash_password("Password123!")))
            db.add(CreditLedgerEntry(tenant_id=self.tenant, operation_type="daily_free_screening", credits_delta=0,
                                     idempotency_key=credits._daily_key(self.tenant)))
        self.http = AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t", timeout=60,
                                headers={"Authorization": f"Bearer {create_access_token(self.user, self.tenant, 'owner')}"})
        return self

    async def upload(self, *files: tuple[str, bytes], title="Road"):
        return await self.http.post("/api/tenders/upload", files=[("files", (n, b, PDF)) for n, b in files], data={"tender_title": title})

    async def read(self, *files: tuple[str, bytes]) -> str:
        res = await self.upload(*files)
        assert res.status_code == 202, res.text
        await drain(res.json()["tender_id"])
        return res.json()["tender_id"]

    async def tender(self, tid) -> dict:
        return (await self.http.get(f"/api/tenders/{tid}")).json()

    async def balance(self) -> int:
        async with db_session() as db:
            return (await db.get(Tenant, self.tenant)).credit_balance


@pytest_asyncio.fixture
async def shop():
    s = await Shop().open()
    yield s
    await s.http.aclose()
    async with db_session() as db:  # a file left in the queue would hold up the reads of other tests
        await db.execute(text("DELETE FROM jobs WHERE payload->>'tenant_id' = :t"), {"t": str(s.tenant)})


async def drain(tid) -> int:
    """Run every job of this tender, also the ones waiting for another try."""
    ran = 0
    while ran < 40:
        async with db_session() as db:
            await db.execute(text("UPDATE jobs SET run_after = now() WHERE status = 'queued' AND payload->>'tender_id' = :t"), {"t": str(tid)})
        if not await jobs.run_one("audit", uuid.UUID(str(tid))):
            return ran
        ran += 1
    raise AssertionError("jobs of this tender never end")


@pytest.fixture
def ai(monkeypatch):
    """One turnover condition per notice, and a corrigendum that changes it, when it is shown that condition."""
    fake = AI().install(monkeypatch)
    inner = LLMRouter.complete
    fake.down = False

    async def complete(self, tier, messages, **kw):
        prompt = messages[-1]["content"]
        if kw.get("operation_type") == "corrigendum_detection":
            if fake.down:
                raise LLMUnavailableError(tier, "down")
            target = re.search(r"\[(\d+)\][^\n]*turnover", prompt)
            answer = {"changes": [{"field_name": "Average annual turnover", "updated_text": CORRIGENDUM.splitlines()[-1], "impact_type": "financial_criteria",
                                   "requirement_index": int(target.group(1)) if target else None}]}
        elif "raw_requirements" in prompt:
            answer = {"raw_requirements": [{"category": "financial", "title": "Average annual turnover", "page_number": 1,
                                            "exact_snippet": NIT.splitlines()[-1]}] if "Rs. 5 crore" in prompt else []}
        else:
            return await inner(self, tier, messages, **kw)
        return LLMResponse(content=json.dumps(answer), model_id="fake", tier=tier, input_tokens=1, output_tokens=1, latency_ms=1,
                           cost_inr=0.0, provider="fake", finish_reason="stop")

    monkeypatch.setattr(LLMRouter, "complete", complete)
    return fake


# ── Which file is the notice ────────────────────────────────────────

@pytest.mark.parametrize("name,category", [
    ("NIT.pdf", "nit"), ("NIT_and_BOQ.pdf", "nit"), ("Tender_Document_with_Bill_of_Quantities.pdf", "tender"), ("Furniture_BOQ.pdf", "boq"),
    ("BOQ.pdf", "boq"), ("NIT 12 BOQ.xlsx", "boq"), ("Corrigendum_NIT.pdf", "corrigendum"), ("Drawings.pdf", "tender")])
async def test_category_from_the_name(name, category):
    assert _categorise(name, "." + name.rsplit(".", 1)[1]) == category


@pytest.mark.parametrize("name", ["NIT_and_BOQ.pdf", "Corrigendum_NIT.pdf", "Bill of work.pdf"])
async def test_a_single_file_is_read_as_the_notice(shop, ai, name):
    tender = await shop.tender(await shop.read((name, pdf([NIT]))))
    assert (tender["status"], tender["emd_inr"], tender["estimated_value_inr"]) == ("ready", 166400, 8320000)
    assert len(tender["requirements"]) == 1
    assert tender["requirements"][0]["source_doc_id"] == tender["documents"][0]["id"]


async def test_long_and_odd_file_names(shop, ai, monkeypatch, tmp_path):
    assert (await shop.upload(("N" * 600 + ".pdf", pdf([NIT])))).status_code == 202
    disk = LocalStorageBackend(str(tmp_path))
    await disk.put(make_storage_key(uuid.uuid4(), uuid.uuid4(), "निविदा" * 40 + ".pdf"), b"x")


@pytest.mark.parametrize("damage,message", [("lock", ingestion.PDF_LOCKED_MSG), ("cut", ingestion.PDF_DAMAGED_MSG)])
async def test_a_pdf_that_does_not_open_says_why_at_once(shop, ai, damage, message):
    import fitz
    content = pdf([NIT], unique=False)
    if damage == "lock":
        with fitz.open(stream=content, filetype="pdf") as doc:
            content = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="secret")
    else:
        content = b"%PDF-1.7\n" + uuid.uuid4().bytes * 20
    res = await shop.upload(("NIT.pdf", content))
    assert await drain(res.json()["tender_id"]) == 1  # another try would end the same way
    tender = await shop.tender(res.json()["tender_id"])
    assert tender["status"] == "error" and tender["documents"][0]["processing_error"] == message
    assert await shop.balance() == 200


# ── Corrigenda ──────────────────────────────────────────────────────

@pytest.mark.parametrize("order", [("Corrigendum_1.pdf", "NIT.pdf"), ("NIT.pdf", "Corrigendum_1.pdf")])
async def test_a_corrigendum_is_compared_with_the_notice_in_any_order(shop, ai, order):
    content = {"NIT.pdf": pdf([NIT]), "Corrigendum_1.pdf": pdf([CORRIGENDUM])}
    tid = (await shop.upload(*[(n, content[n]) for n in order])).json()["tender_id"]
    async with db_session() as db:  # read in exactly this order
        for i, name in enumerate(order):
            await db.execute(text("UPDATE jobs SET created_at = now() + make_interval(secs => :i) WHERE payload->>'tender_id' = :t AND payload->>'filename' = :n"),
                             {"i": i, "t": tid, "n": name})
    await jobs.run_one("audit", uuid.UUID(tid))
    if order[0].startswith("Corr"):
        first = next(d for d in (await shop.tender(tid))["documents"] if d["is_corrigendum"])
        assert first["status"] == "processing"  # still to be compared: the page keeps asking
    await drain(tid)
    changes = (await shop.http.get(f"/api/corrigendum/{tid}")).json()
    assert len(changes) == 1
    res = await shop.http.post(f"/api/corrigendum/{tid}/apply", json={"change_ids": [changes[0]["id"]]})
    assert res.status_code == 200, res.text
    tender = await shop.tender(tid)
    assert [r["is_superseded"] for r in tender["requirements"] if "5 crore" in r["exact_snippet"]] == [True]
    assert all(d["status"] == "done" and d["processing_error"] is None for d in tender["documents"])


async def test_a_corrigendum_whose_changes_are_not_found_says_so(shop, ai):
    tid = await shop.read(("NIT.pdf", pdf([NIT])))
    ai.down = True
    await shop.http.post(f"/api/tenders/{tid}/documents", files=[("files", ("c.pdf", pdf([CORRIGENDUM]), PDF))], data={"category": "corrigendum"})
    await drain(tid)
    doc = next(d for d in (await shop.tender(tid))["documents"] if d["is_corrigendum"])
    assert doc["status"] == "done" and "could not be detected" in doc["processing_error"]


# ── Result, title, list ─────────────────────────────────────────────

@pytest.mark.parametrize("sent,stored", [(1, 1), ("2", 2), ("L3", 3), ("l-4", 4)])
async def test_rank_is_stored_as_a_number(shop, sent, stored):
    tid = await plain_tender(shop)
    res = await shop.http.patch(f"/api/tenders/{tid}", json={"bid_stage": "lost", "outcome": {"rank": sent, "our_quote_inr": 5}})
    assert res.status_code == 200, res.text
    assert res.json()["outcome"] == {"rank": stored, "our_quote_inr": 5}


async def test_what_the_database_cannot_hold_is_refused_plainly(shop):
    tid = await plain_tender(shop)
    for body in ({"title": "a\x00b"}, {"notes": "a\x00b"}, {"outcome": {"remarks": "a\x00b"}}):
        res = await shop.http.patch(f"/api/tenders/{tid}", json=body)
        assert (res.status_code, res.json()["detail"]["code"]) == (422, "value_refused"), body
    assert (await shop.http.patch(f"/api/tenders/{tid}", json={"title": "   "})).status_code == 422
    assert (await shop.tender(tid))["title"] == "Road"


async def test_every_tender_is_listed(shop):
    async with db_session() as db:
        db.add_all([Tender(tenant_id=shop.tenant, title=f"T{i}", status="ready") for i in range(60)])
    assert len((await shop.http.get("/api/tenders")).json()) == 60


async def plain_tender(shop, status="ready", conditions=0) -> uuid.UUID:
    tid = uuid.uuid4()
    async with db_session() as db:
        db.add(Tender(id=tid, tenant_id=shop.tenant, title="Road", status=status))
        await db.flush()
        db.add_all([TenderRequirement(tenant_id=shop.tenant, tender_id=tid, category="financial", title="Turnover",
                                      exact_snippet="Turnover of Rs. 5 crore", is_superseded=i > 0) for i in range(conditions)])
    return tid


# ── Eligibility ─────────────────────────────────────────────────────

@pytest.mark.parametrize("status,code", [("pending", "tender_not_ready"), ("error", "tender_not_ready"), ("ready", "no_conditions")])
async def test_nothing_to_check_is_not_charged(shop, status, code):
    tid = await plain_tender(shop, status)
    res = await shop.http.post(f"/api/compliance/{tid}/check?without_papers=true")
    assert (res.status_code, res.json()["detail"]["code"]) == (409, code)
    assert await shop.balance() == 200


async def test_a_paid_check_can_always_be_repeated(shop):
    tid = await plain_tender(shop, conditions=1)
    url = f"/api/compliance/{tid}/check?without_papers=true"
    assert (await shop.http.post(url)).status_code == 200
    assert await shop.balance() == 175
    async with db_session() as db:
        (await db.get(Tender, tid)).status = "pending"
    assert (await shop.http.post(url)).status_code == 200
    assert await shop.balance() == 175


# ── Credits that come back ──────────────────────────────────────────

async def test_deleting_a_tender_before_it_is_read(shop, ai):
    tid = (await shop.upload(("NIT.pdf", pdf([NIT])))).json()["tender_id"]
    assert await shop.balance() == 185
    res = await shop.http.delete(f"/api/tenders/{tid}")
    assert (res.status_code, res.json()["credits_refunded"]) == (200, 15)
    assert await shop.balance() == 200
    assert await drain(tid) == 0  # its files are not read any more


async def test_a_read_that_loses_its_tender_ends_quietly(shop, ai):
    tid = (await shop.upload(("NIT.pdf", pdf([NIT])))).json()["tender_id"]
    async with db_session() as db:
        payload = (await db.execute(select(Job.payload).where(Job.payload["tender_id"].astext == tid))).scalar_one()
    await shop.http.delete(f"/api/tenders/{tid}")
    assert await ingestion.run_direct_ingestion(**payload, final_attempt=False) is None  # no other try


async def test_deleting_a_tender_that_was_read_returns_nothing(shop, ai):
    tid = await shop.read(("NIT.pdf", pdf([NIT])))
    async with db_session() as db:  # and is being read again
        (await db.execute(select(TenderDocument).where(TenderDocument.tender_id == uuid.UUID(tid)))).scalar_one().processing_status = "queued"
    assert (await shop.http.delete(f"/api/tenders/{tid}")).json()["credits_refunded"] == 0
    assert await shop.balance() == 185


async def test_the_refund_shown_is_the_one_of_the_last_read(shop, ai):
    tid = await shop.read(("NIT.pdf", b"%PDF-1.7\n" + uuid.uuid4().bytes))
    for _ in range(2):
        assert (await shop.tender(tid))["summary"]["credits_refunded"] == 15
        await shop.http.post(f"/api/tenders/{tid}/process")
        await drain(tid)
    assert await shop.balance() == 200


# ── Price ───────────────────────────────────────────────────────────

async def test_a_price_nobody_quotes_is_refused(shop):
    tid = await plain_tender(shop)
    for body in ({"lump_sum": "1e999999"}, {"estimate": "9" * 32}, {"percent": "1e400"}, {"costs": {"labour": "1e400"}}):
        res = await shop.http.put(f"/api/boq/{tid}/pricing", json=body)
        assert (res.status_code, res.json()["detail"]) == (422, "This number is too large."), body
    assert (await shop.http.put(f"/api/boq/{tid}/pricing", json={"basis": "lump_sum", "lump_sum": "8320000"})).status_code == 200


# ── Import from the live listing ────────────────────────────────────

class Portal:
    """One listed tender with a notice and a BOQ; `late` files are not released yet."""

    def __init__(self, monkeypatch):
        from io import BytesIO

        from openpyxl import Workbook
        book = Workbook()
        for row in (["Item No", "Description", "Unit", "Quantity", "Rate"], ["1", "Earth work in excavation", "cum", 120, 250]):
            book.active.append(row)
        out = BytesIO()
        book.save(out)
        self.irn = f"T{uuid.uuid4().hex[:12].upper()}"
        self.files = {11: pdf([NIT]), 12: out.getvalue()}
        self.late = set(self.files)
        feed = ITRClient("k", transport=httpx.MockTransport(self.answer))

        async def fetch(url):
            return self.files[int(url.rsplit("/", 1)[1])]

        async def no_wait(_):
            return None

        monkeypatch.setattr(feed, "fetch_file", fetch)
        monkeypatch.setattr(discovery, "get_tender_feed", lambda: feed)
        monkeypatch.setattr("app.services.tender_library.asyncio.sleep", no_wait)
        monkeypatch.setattr("app.services.tender_library.get_storage_backend", lambda: Nothing())

    def answer(self, req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/account"):
            return httpx.Response(200, json={"balance_inr": 500})
        if m := re.search(r"/documents?/(\d+)", req.url.path):
            n = int(m.group(1))
            if n in self.late:
                return httpx.Response(202, json={"status": "waiting", "retry_after": 1})
            return httpx.Response(200, json={"status": "ready", "url": f"https://blob.example/{n}"})
        return httpx.Response(200, json={"id": self.irn, "title": "Rural road", "documents": [
            {"id": 12, "name": "BOQ.xlsx", "kind": "boq"}, {"id": 11, "name": "NIT.pdf", "kind": "nit"}]})


class Nothing:
    async def get(self, key):
        raise FileNotFoundError(key)

    async def put(self, *a):
        return None


async def test_import_waits_for_the_notice(shop, ai, monkeypatch):
    portal = Portal(monkeypatch)
    portal.late = {11}
    res = await shop.http.post(f"/api/discovery/{portal.irn}/import")
    assert res.status_code == 202, res.text
    tid = res.json()["tender_id"]
    while (await job_of(tid)).attempts < 1:
        await jobs.run_one("audit", uuid.UUID(tid))
    while await jobs.run_one("audit", uuid.UUID(tid)):  # the BOQ that did arrive
        pass
    assert (await job_of(tid)).status == "queued"
    assert (await shop.tender(tid))["status"] == "processing"  # a BOQ alone is no read tender
    portal.late = set()
    await drain(tid)
    tender = await shop.tender(tid)
    assert (tender["status"], tender["emd_inr"], len(tender["documents"])) == ("ready", 166400, 2)
    assert await shop.balance() == 185


async def test_import_without_a_notice_is_refunded_and_can_be_repeated(shop, ai, monkeypatch):
    portal = Portal(monkeypatch)
    portal.late = {11}
    tid = (await shop.http.post(f"/api/discovery/{portal.irn}/import")).json()["tender_id"]
    await drain(tid)
    tender = await shop.tender(tid)
    assert tender["status"] == "error" and "did not give us the tender notice" in tender["summary"]["error"]
    assert await shop.balance() == 200
    assert (await shop.http.get(f"/api/discovery/tender/{portal.irn}")).json()["tender_id"] is None

    portal.late = set()
    again = await shop.http.post(f"/api/discovery/{portal.irn}/import")
    assert (again.status_code, again.json()["tender_id"], again.json()["credits_charged"]) == (202, tid, 15)
    await drain(tid)
    tender = await shop.tender(tid)
    assert (tender["status"], tender["emd_inr"], len(tender["documents"])) == ("ready", 166400, 2)
    assert "error" not in tender["summary"]
    assert await shop.balance() == 185
    assert (await shop.http.post(f"/api/discovery/{portal.irn}/import")).json()["message"] == "Tender already in your workspace."


async def job_of(tid) -> Job:
    async with db_session() as db:
        return (await db.execute(select(Job).where(Job.kind == "discovery_import", Job.payload["tender_id"].astext == str(tid)))).scalar_one()
