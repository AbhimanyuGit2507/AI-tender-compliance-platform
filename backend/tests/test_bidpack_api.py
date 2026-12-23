"""The bid file over HTTP: paid once, made from the tender's own forms, filled, uploaded to, checked and downloaded."""
import io
import threading
import unicodedata
import uuid
import zipfile
from datetime import datetime, timedelta
from types import SimpleNamespace

import openpyxl
import pymupdf
import pytest
from docx import Document
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.api import generation
from app.core.database import get_session_factory
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.models.models import BidPack
from app.models import BOQItem, CompanyFact, CreditLedgerEntry, ParsedArtifact, Tenant, Tender, TenderDocument, User
from app.services.bidpack import service
from app.services.storage import get_storage_backend
from tests.bidpack_fixtures import TENDER_NO, WORK, page_texts, tender_pdf

app = create_app()
db_session = get_session_factory()
DRAFT = "## 1.0 Order of work\nEarthwork first. " + "The road stays open to traffic on one lane at all times. " * 5 + "\n\nSite engineer: [[ACTION REQUIRED: Name of the site engineer]]"


class Router:
    def __init__(self, text=DRAFT, fail=False):
        self.text, self.fail, self.calls, self.prompts = text, fail, 0, []

    async def generate(self, prompt="", **kw):
        self.calls += 1
        self.prompts.append(prompt)
        if self.fail:
            raise RuntimeError("busy")
        return SimpleNamespace(text=self.text)


@pytest.fixture
def router(monkeypatch):
    r = Router()
    monkeypatch.setattr(generation, "get_llm_router", lambda: r)
    return r


async def setup(balance=200, texts=None):
    tenant, user, tid, doc = (uuid.uuid4() for _ in range(4))
    pdf = tender_pdf()
    texts = page_texts(pdf) if texts is None else texts
    sha = uuid.uuid4().hex * 2
    key = await get_storage_backend().put(f"{tenant}/{tid}/nit.pdf", pdf, "application/pdf")
    async with db_session() as db:
        db.add(Tenant(id=tenant, name="Shree Balaji Infra Pvt Ltd", credit_balance=balance))
        db.add(ParsedArtifact(file_sha256=sha, mime_type="application/pdf", page_count=len(texts),
                              document_ir_jsonb=[{"page_number": n, "text": t, "extraction_method": "pymupdf"} for n, t in enumerate(texts, 1)]))
        await db.flush()
        db.add(User(id=user, tenant_id=tenant, role="owner", email=f"bp_{uuid.uuid4().hex[:8]}@example.in", password_hash=hash_password("Password123!")))
        db.add(Tender(id=tid, tenant_id=tenant, title=WORK, reference_no=TENDER_NO, authority="PWD Nagpur", status="ready", closing_at=datetime.utcnow() + timedelta(days=20),
                      estimated_value_inr=124000000, emd_inr=1240000, summary_jsonb={"bid_validity_days": 120}))
        await db.flush()
        db.add(TenderDocument(id=doc, tenant_id=tenant, tender_id=tid, file_sha256=sha, filename="nit.pdf", doc_category="nit", storage_key=key, processing_status="done"))
        for cat, k, v in (("registration", "pan", "AAPFU0939F"), ("registration", "gstin", "27AAPFU0939F1ZV"), ("contact", "signatory_name", "Ramesh Patil")):
            db.add(CompanyFact(tenant_id=tenant, fact_category=cat, fact_key=k, raw_value=v, verification_status="verified"))
        for n, (d, q, e) in enumerate((("Earthwork", 1000, 200), ("Bitumen", 50, 60000)), 1):
            db.add(BOQItem(tenant_id=tenant, tender_id=tid, item_no=str(n), description=d, unit="cum", quantity=q, estimated_rate=e, amount=q * e))
        await db.commit()
    return tenant, tid, {"Authorization": f"Bearer {create_access_token(user, tenant, 'owner')}"}


def client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


async def spent(tenant):
    async with db_session() as db:
        return sorted(x.credits_delta for x in (await db.execute(select(CreditLedgerEntry).where(CreditLedgerEntry.tenant_id == tenant, CreditLedgerEntry.credits_delta != 0))).scalars())


@pytest.mark.asyncio
async def test_locked_then_made_then_free_again(router):
    tenant, tid, h = await setup()
    base = f"/api/generation/{tid}"
    async with client() as c:
        for r in (await c.get(f"{base}/pack", headers=h), await c.put(f"{base}/pack", json={}, headers=h), await c.get(f"{base}/pack/download", headers=h),
                  await c.get(f"{base}/pack/items/cover_letter/file", headers=h), await c.post(f"{base}/pack/files", files={"file": ("a.pdf", b"x")}, headers=h)):
            assert r.status_code == 402
        made = await c.post(f"{base}/compile", json={"doc_type": "all"}, headers=h)
        assert made.status_code == 200, made.text
        assert "annexure-iv" in made.json()["sections"] and "turnover" not in made.json()["sections"]
        assert await spent(tenant) == [-60]
        again = await c.post(f"{base}/compile", json={"doc_type": "all"}, headers=h)
        assert again.json()["version"] == 2 and await spent(tenant) == [-60]
        assert router.calls == 1, "an unchanged tender keeps its draft"
        assert "12,40,00,000" not in router.prompts[0] and "124000000" not in router.prompts[0], "the estimate never reaches the technical draft"


@pytest.mark.asyncio
async def test_fill_once_used_everywhere_and_remembered(router):
    tenant, tid, h = await setup()
    base = f"/api/generation/{tid}"
    async with client() as c:
        await c.post(f"{base}/compile", json={"doc_type": "all"}, headers=h)
        before = (await c.get(f"{base}/pack", headers=h)).json()
        p = (await c.put(f"{base}/pack", json={"answers": {"place": "Nagpur", "turnover.fy2026": "Rs. 9,80,00,000", "annexure-ii.b9": None}}, headers=h))
        assert p.status_code == 422, "an unknown blank is refused"
        p = (await c.put(f"{base}/pack", json={"answers": {"place": "Nagpur", "turnover.fy2026": "Rs. 9,80,00,000"}}, headers=h)).json()
        assert p["blank_count"] == before["blank_count"] - 2
        bad = await c.put(f"{base}/pack", json={"answers": {"turnover.fy2026": "nine crore"}}, headers=h)
        assert bad.status_code == 422 and bad.json()["detail"]["key"] == "turnover.fy2026"
        docx = await c.get(f"{base}/pack/items/annexure-ii/file?format=docx", headers=h)
        cells = [x.text for r in Document(io.BytesIO(docx.content)).tables[0].rows for x in r.cells]
        assert "980.00" in cells
        pictures = (await c.get(f"{base}/pack/items/annexure-ii/preview", headers=h)).json()
        assert pictures["total"] == 1 and pictures["pages"][0].startswith("data:image/png;base64,iVBOR")
        form = next(x for x in p["items"] if x["id"] == "annexure-ii")
        assert form["source"]["openable"] is True and form["source"]["page"] == 5
        # Filling blanks never makes the pack look out of date, and survives making it again.
        assert p["stale"] == []
        await c.post(f"{base}/compile", json={"doc_type": "all"}, headers=h)
        assert (await c.get(f"{base}/pack", headers=h)).json()["blank_count"] == p["blank_count"]
    async with db_session() as db:
        saved = (await db.execute(select(CompanyFact.json_payload).where(CompanyFact.tenant_id == tenant, CompanyFact.fact_key == "bid_pack_answers"))).scalar_one()
    assert saved == {"place": "Nagpur", "turnover.fy2026": "98000000"}


@pytest.mark.asyncio
async def test_the_user_can_say_a_paper_is_needed(router):
    _, tid, h = await setup()
    base = f"/api/generation/{tid}"
    async with client() as c:
        await c.post(f"{base}/compile", json={"doc_type": "all"}, headers=h)
        first = (await c.get(f"{base}/pack", headers=h)).json()["items"][0]["id"]
        assert (await c.put(f"{base}/pack", json={"needed": {"no-such-paper": True}}, headers=h)).status_code == 404
        for wanted in (True, False):
            assert (await c.put(f"{base}/pack", json={"needed": {first: wanted}}, headers=h)).status_code == 200
            async with db_session() as db:
                saved = (await db.execute(select(BidPack.options_jsonb).where(BidPack.tender_id == tid))).scalar_one()
            assert (first in saved["needed"]) is wanted


@pytest.mark.asyncio
async def test_lines_without_a_paper_are_settled_by_the_user_and_stay_settled(router):
    texts = page_texts(tender_pdf()) + ["Bidder shall enclose photographs of its office with the technical bid. The tenderer must submit an undertaking along with the bid about night pumping."]
    _, tid, h = await setup(texts=texts)
    base = f"/api/generation/{tid}"
    async with client() as c:
        await c.post(f"{base}/compile", json={"doc_type": "all"}, headers=h)
        p = (await c.get(f"{base}/pack", headers=h)).json()
        photo, local = (next(x for x in p["lines"] if w in x["text"]) for w in ("photographs", "night pumping"))
        assert photo["choice"] is None and photo["source"]["page"] == len(texts) and photo["source"]["filename"] == "nit.pdf" and p["reviewed"] is False
        assert (await c.put(f"{base}/pack", json={"lines": {"nope": "paper"}}, headers=h)).status_code == 404
        assert (await c.put(f"{base}/pack", json={"lines": {photo["id"]: "whatever"}}, headers=h)).status_code == 422
        assert (await c.put(f"{base}/pack", json={"lines": {photo["id"]: "read"}}, headers=h)).status_code == 422, "read is for pages"
        p = (await c.put(f"{base}/pack", json={"lines": {photo["id"]: "paper", local["id"]: "not_needed"}}, headers=h)).json()
        assert p["reviewed"] is True
        await c.post(f"{base}/compile", json={"doc_type": "all"}, headers=h)
        p = (await c.get(f"{base}/pack", headers=h)).json()
        assert {x["id"]: x["choice"] for x in p["lines"]} == {photo["id"]: "paper", local["id"]: "not_needed"}
        item = next(x for x in p["items"] if x["id"] == f"line-{photo['id']}")
        up = await c.post(f"{base}/pack/files", files={"file": ("office.pdf", tender_pdf(), "application/pdf")}, data={"item_id": item["id"]}, headers=h)
        assert next(x for x in up.json()["items"] if x["id"] == item["id"])["state"] == "ready"
        p = (await c.put(f"{base}/pack", json={"lines": {photo["id"]: None}}, headers=h)).json()
        assert p["reviewed"] is False and all(x["id"] != item["id"] for x in p["items"])
        assert any(x["title"] == "office.pdf" for x in p["items"]), "the upload is kept"


@pytest.mark.asyncio
async def test_changes_after_making_are_noticed(router):
    tenant, tid, h = await setup()
    async with client() as c:
        await c.post(f"/api/generation/{tid}/compile", json={"doc_type": "all"}, headers=h)
        async with db_session() as db:
            (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == tenant, CompanyFact.fact_key == "signatory_name"))).scalar_one().raw_value = "Sunita Patil"
            await db.commit()
        p = (await c.get(f"/api/generation/{tid}/pack", headers=h)).json()
        assert p["stale"] == ["Your company details changed"] and any(x["id"] == "stale" and x["severity"] == "blocker" for x in p["checks"])
        await c.post(f"/api/generation/{tid}/compile", json={"doc_type": "all"}, headers=h)
        assert (await c.get(f"/api/generation/{tid}/pack", headers=h)).json()["stale"] == []


@pytest.mark.asyncio
async def test_upload_replaces_the_draft_in_the_zip(router):
    _, tid, h = await setup()
    base = f"/api/generation/{tid}"
    signed = pymupdf.open()
    signed.new_page().insert_text((72, 72), "SIGNED AFFIDAVIT")
    async with client() as c:
        await c.post(f"{base}/compile", json={"doc_type": "all"}, headers=h)
        r = await c.post(f"{base}/pack/files", files={"file": ("aff.pdf", signed.tobytes(), "application/pdf")}, data={"item_id": "annexure-iv"}, headers=h)
        assert r.status_code == 201, r.text
        item = next(x for x in r.json()["items"] if x["id"] == "annexure-iv")
        assert item["state"] == "ready" and item["files"][0]["pages"] == 1
        z = zipfile.ZipFile(io.BytesIO((await c.get(f"{base}/pack/download", headers=h)).content))
        names = z.namelist()
        assert "Still_to_do.pdf" in names and "One_PDF_per_cover/02_Technical_NOT_COMPLETE.pdf" in names
        assert any(n.startswith("After_award/") for n in names) and not any("Annexure_V_" in n and n.startswith("02_") for n in names)
        aff = next(n for n in names if n.startswith("02_Technical/") and "Affidavit" in n)
        assert "DRAFT" not in aff and z.read(aff) == signed.tobytes() or pymupdf.open(stream=z.read(aff), filetype="pdf")[0].get_text().strip() == "SIGNED AFFIDAVIT"
        assert not any(n.startswith("Word_files") and "Affidavit" in n for n in names)
        assert not any(n.startswith("One_PDF_per_cover/01") for n in names), "an empty cover gives no PDF"
        assert (await c.get(f"{base}/pack/download?format=pdf&cover=1", headers=h)).status_code == 422
        merged = (await c.get(f"{base}/pack/download?format=pdf&cover=2", headers=h)).content
        with pymupdf.open(stream=merged, filetype="pdf") as doc:
            index = unicodedata.normalize("NFKC", doc[0].get_text())  # the font joins "ffi"
            page = next(n for n, x in enumerate(doc, 1) if "SIGNED AFFIDAVIT" in x.get_text())
            assert "INDEX OF DOCUMENTS" in index and f"Affidavit\n{page}\n" in index
        fid = item["files"][0]["id"]
        after = (await c.delete(f"{base}/pack/files/{fid}", headers=h)).json()
        assert next(x for x in after["items"] if x["id"] == "annexure-iv")["state"] == "needs_you"


@pytest.mark.asyncio
async def test_bad_uploads_are_refused(router):
    _, tid, h = await setup()
    base = f"/api/generation/{tid}"
    async with client() as c:
        await c.post(f"{base}/compile", json={"doc_type": "all"}, headers=h)
        for name, data, code in (("a.exe", b"x", 422), ("a.pdf", b"", 422)):
            assert (await c.post(f"{base}/pack/files", files={"file": (name, data)}, headers=h)).status_code == code
        assert (await c.post(f"{base}/pack/files", files={"file": ("a.pdf", b"x")}, data={"item_id": "nope"}, headers=h)).status_code == 404


@pytest.mark.asyncio
async def test_other_tenants_cannot_see_the_pack(router):
    _, tid, h = await setup()
    _, _, other = await setup()
    async with client() as c:
        await c.post(f"/api/generation/{tid}/compile", json={"doc_type": "all"}, headers=h)
        assert (await c.get(f"/api/generation/{tid}/pack", headers=other)).status_code in (402, 404)
        assert (await c.post(f"/api/generation/{tid}/compile", json={"doc_type": "all"}, headers=other)).status_code == 404


@pytest.mark.asyncio
async def test_a_busy_ai_costs_nothing_extra_and_leaves_the_rest_good(router):
    router.fail = True
    tenant, tid, h = await setup()
    async with client() as c:
        r = await c.post(f"/api/generation/{tid}/compile", json={"doc_type": "all"}, headers=h)
        assert r.status_code == 200 and r.json()["drafts_failed"] == 1
        p = (await c.get(f"/api/generation/{tid}/pack", headers=h)).json()
        m = next(x for x in p["items"] if x["id"] == "methodology")
        assert m["state"] == "needs_you" and not m["has_document"]
        router.fail = False
        assert (await c.post(f"/api/generation/{tid}/compile", json={"doc_type": "all"}, headers=h)).json()["drafts_failed"] == 0
        assert await spent(tenant) == [-60]


@pytest.mark.asyncio
async def test_an_unreadable_tender_is_refunded(router):
    tenant, tid, h = await setup(texts=["", ""])
    async with client() as c:
        r = await c.post(f"/api/generation/{tid}/compile", json={"doc_type": "all"}, headers=h)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "tender_unreadable"
    assert sum(await spent(tenant)) == 0


@pytest.mark.asyncio
async def test_price_reaches_the_pack_only_in_the_price_cover(router):
    _, tid, h = await setup()
    base = f"/api/generation/{tid}"
    async with client() as c:
        await c.post(f"{base}/compile", json={"doc_type": "all"}, headers=h)
        boq = (await c.get(f"/api/boq/{tid}", headers=h)).json()
        assert boq["price"]["basis"] == "percentage" and boq["price"]["gst"]["percent"] == "18" and boq["price"]["quoted"] is None
        assert boq["price"]["basis_stated"]["openable"] is True and boq["price"]["gst"]["stated"]["openable"] is True
        assert (await c.put(f"/api/boq/{tid}/pricing", json={"percent": "abc"}, headers=h)).status_code == 422
        boq = (await c.put(f"/api/boq/{tid}/pricing", json={"percent": "20", "direction": "below"}, headers=h)).json()
        assert boq["price"]["quoted"] == "2560000.00" and boq["price"]["low_bid"]["level"] == "tender_rule" and boq["price"]["low_bid"]["additional_security"] == "160000.00"
        p = (await c.get(f"{base}/pack", headers=h)).json()
        assert next(x for x in p["items"] if x["id"] == "price-bid")["state"] == "ready"
        z = zipfile.ZipFile(io.BytesIO((await c.get(f"{base}/pack/download", headers=h)).content))
        assert [n for n in z.namelist() if n.endswith(".xlsx")] == ["03_Financial/Price_schedule_for_your_reference.xlsx"]
        audit = (await c.post(f"{base}/audit", headers=h)).json()
        assert audit["is_submission_ready"] is False and audit["checks"]


@pytest.mark.asyncio
async def test_item_rates_and_export_with_a_missing_rate(router):
    _, tid, h = await setup()
    async with client() as c:
        items = (await c.get(f"/api/boq/{tid}", headers=h)).json()["items"]
        await c.put(f"/api/boq/{tid}/pricing", json={"basis": "item"}, headers=h)
        b = (await c.put(f"/api/boq/{tid}/rates", json={"rates": [{"item_id": items[0]["id"], "quoted_rate": "210.55"}]}, headers=h)).json()
        assert b["price"]["missing"] == [items[1]["id"]] and b["price"]["quoted"] == "210550.00" and not b["price"]["complete"]
        x = await c.get(f"/api/boq/{tid}/export", headers=h)
        assert x.headers["x-boq-file"] == "new"
        ws = openpyxl.load_workbook(io.BytesIO(x.content))["Schedule of Rates (BOQ)"]
        assert ws["G5"].value == 210.55 and ws["G6"].value is None


@pytest.mark.asyncio
async def test_the_user_settles_a_warning_and_only_for_what_it_said(router, monkeypatch):
    _, tid, h = await setup()
    base = f"/api/generation/{tid}"
    threads, real = set(), service.shield.run_checks
    monkeypatch.setattr(service.shield, "run_checks", lambda *a, **k: threads.add(threading.current_thread()) or real(*a, **k))
    async with client() as c:
        await c.post(f"{base}/compile", json={"doc_type": "all"}, headers=h)
        p = (await c.get(f"{base}/pack", headers=h)).json()
        letter = min((x for x in p["items"] if x["has_document"] and x["state"] == "needs_you" and x["blank_count"] and not x["needs"]), key=lambda x: x["blank_count"])
        p = (await c.put(f"{base}/pack", json={"answers": {f["key"]: "12" for f in letter["fields"] if f["blank"]}}, headers=h)).json()
        checks = {x["id"]: x for x in p["checks"]}
        assert threading.current_thread() not in threads, "the checks read every upload, so they never run on the event loop"
        dsc = checks["dsc"]
        assert dsc["holds"] and dsc["settle"] and "basis" not in dsc
        assert (await c.put(f"{base}/pack", json={"checked": {"dsc": "other"}}, headers=h)).status_code == 409
        assert (await c.put(f"{base}/pack", json={"checked": {"emd": "x"}}, headers=h)).status_code == 422, "a blocker is fixed, not confirmed"
        p = (await c.put(f"{base}/pack", json={"checked": {"dsc": dsc["mark"], "sign": checks["sign"]["mark"]}}, headers=h)).json()
        after = {x["id"]: x for x in p["checks"]}
        assert after["dsc"]["settled"] and not after["dsc"]["holds"] and "sign" not in after
        assert all(next(x for x in p["items"] if x["id"] == k)["signed_off"] for k in checks["sign"]["item_ids"])
        p = (await c.put(f"{base}/pack", json={"checked": {"dsc": None}}, headers=h)).json()
        assert next(x for x in p["checks"] if x["id"] == "dsc")["holds"]
