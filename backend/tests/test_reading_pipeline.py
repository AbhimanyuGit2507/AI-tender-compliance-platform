"""The whole read of one or more files, with the AI faked at the router: nothing lost, nothing invented, nothing leaked."""
import io
import json
import re
import uuid
from datetime import datetime

import fitz
import pytest
from sqlalchemy import func, select, update

from app.core.database import db_session
from app.models import BOQItem, KnowledgeChunk, ParsedArtifact, Tenant, Tender, TenderDocument, TenderRequirement
from app.services import credits, ingestion
from app.services.ingestion import IngestionEngine, TenderFacts, dedupe_requirements, page_needs_ocr, sha256_file, split_text
from app.services.llm_router import LLMResponse, LLMRouter
from app.services.storage import get_storage_backend, make_storage_key

NIT_TEXT = """PUBLIC WORKS DEPARTMENT
NOTICE INVITING TENDER
NIT No. 11/2026-27
Name of Work: Construction of rural road
Estimated Cost: Rs. 83.20 Lakh
Earnest Money: Rs. 1,66,400/-
Last date of submission of tender: 15.02.2027 at 15:00 Hrs
The bidder shall upload Permanent Account Number issued by the Income Tax Department."""
RESUME = "Curriculum vitae of Ravi Kumar, site engineer. " + "Supervised concrete pours and kept the daily diary. " * 10


@pytest.fixture(autouse=True)
def _cheap_vectors(monkeypatch):
    """The vectors themselves do not matter here, and a 200-page file takes the real model a minute."""
    async def embed(self, texts):
        return [[0.1] * 384 for _ in texts]
    monkeypatch.setattr("app.services.embeddings.EmbeddingService.embed_texts", embed)


class AI:
    """Answers both prompts; one requirement for every "must have X" sentence it is shown."""

    def __init__(self, header=None):
        self.header = header or {"title": "Construction of rural road", "authority": "PWD"}
        self.prompts: list[str] = []
        self.ocr_text: dict[int, str] = {}
        self.ocr_calls = 0

    def install(self, monkeypatch):
        ai = self

        async def complete(router, tier, messages, **kw):
            prompt = messages[-1]["content"]
            ai.prompts.append(prompt)
            if "raw_requirements" in prompt:
                rows, page = [], None
                for line in prompt.split("TEXT:", 1)[1].split("JSON STRUCTURE", 1)[0].splitlines():
                    if m := re.match(r"\[Page (\d+)\]", line):
                        page = int(m.group(1))
                    elif "must have" in line:
                        rows.append({"category": "technical", "title": line[:60], "exact_snippet": line.strip(), "page_number": page})
                content = json.dumps({"raw_requirements": rows})
            else:
                content = json.dumps(ai.header)
            return LLMResponse(content=content, model_id="fake", tier=tier, input_tokens=1, output_tokens=1, latency_ms=1,
                               cost_inr=0.0, provider="fake", finish_reason="stop")

        async def ocr(router, image, prompt="", **kw):
            ai.ocr_calls += 1
            return ai.ocr_text.get(kw.get("ocr_page_index"), "")

        monkeypatch.setattr(LLMRouter, "complete", complete)
        monkeypatch.setattr(LLMRouter, "ocr_page", ocr)
        monkeypatch.setattr("app.services.redis_events.is_redis_available", lambda: False)
        return self


def pdf(pages: list[str], pictures: set[int] = frozenset(), unique: bool = True) -> bytes:
    doc = fitz.open()
    picture = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 40), False)
    picture.clear_with(200)
    for i, text in enumerate(pages, start=1):
        page = doc.new_page()
        if i in pictures:
            page.insert_image(fitz.Rect(20, 20, 575, 820), pixmap=picture)
        else:
            page.insert_textbox((40, 40, 560, 820), text, fontsize=9)
    out = doc.tobytes()
    doc.close()
    return out + (b"\n%" + uuid.uuid4().hex.encode() if unique else b"")


async def tender(status="processing") -> tuple[uuid.UUID, uuid.UUID]:
    tenant, tid = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant, name="Read Co", credit_balance=100))
        await db.flush()
        db.add(Tender(id=tid, tenant_id=tenant, title="pending", status=status))
        await db.flush()
        await credits.charge(db, tenant, uuid.uuid4(), "read", tid, use_daily_pass=False)
    return tenant, tid


async def add_doc(tenant, tid, content: bytes, name="nit.pdf", category="nit") -> dict:
    key = make_storage_key(tenant, tid, f"{uuid.uuid4().hex[:6]}_{name}")
    await get_storage_backend().put(key, content, "application/octet-stream")
    async with db_session() as db:
        doc = TenderDocument(tenant_id=tenant, tender_id=tid, filename=name, doc_category=category, storage_key=key,
                             processing_status="queued")
        db.add(doc)
        await db.flush()
        return dict(tenant_id=str(tenant), tender_id=str(tid), doc_id=str(doc.id), storage_key=key, filename=name, doc_category=category)


async def read(tenant, tid, content: bytes, name="nit.pdf", category="nit"):
    return await ingestion.run_direct_ingestion(**await add_doc(tenant, tid, content, name, category))


async def load(tid) -> Tender:
    async with db_session() as db:
        return await db.get(Tender, tid)


async def balance(tenant) -> int:
    async with db_session() as db:
        return (await db.get(Tenant, tenant)).credit_balance


@pytest.mark.asyncio
async def test_facts_are_quoted_and_filled_from_the_page(monkeypatch):
    """The AI missed the EMD and the deadline and invented an estimate that is nowhere in the notice."""
    AI({"title": "Construction of rural road", "authority": "PWD", "estimated_value_inr": 99_00_000}).install(monkeypatch)
    tenant, tid = await tender()
    assert await read(tenant, tid, pdf([NIT_TEXT]))
    t = await load(tid)
    assert float(t.estimated_value_inr) == 83_20_000 and float(t.emd_inr) == 1_66_400
    assert t.closing_at.isoformat() == "2027-02-15T15:00:00"
    cites = t.summary_jsonb["citations"]
    for key in ("estimated_value", "emd", "closing_at"):
        assert cites[key]["page_number"] == 1 and cites[key]["status"] == "verified" and cites[key]["source_snippet"]
    assert t.summary_jsonb["unverified_facts"] == ["estimated_value_inr"]
    assert t.summary_jsonb["read_coverage"] == {"pages_total": 1, "pages_read": 1, "pages_scanned": 0, "pages_unreadable": []}


def test_an_invented_amount_with_nothing_on_the_page_becomes_unknown():
    facts = TenderFacts(title="T", emd_inr=5_00_000, closing_at="2027-05-01T15:00:00",
                        citations={"emd": {"page_number": 1, "source_snippet": "EMD of Rs. 5,00,000 is payable"}})
    IngestionEngine.reconcile_facts(None, facts, ["Tender for road work. EMD as per rules."])
    assert facts.emd_inr is None and facts.closing_at is None
    assert set(facts.unverified_facts) == {"emd_inr", "closing_at"} and "emd" not in facts.citations


def test_the_opening_date_is_not_taken_for_the_deadline():
    page = "Bid submission end date: 10.02.2027 17:00\nBid opening date: 12.02.2027 11:00"
    facts = TenderFacts(title="T", closing_at="2027-02-12T11:00:00", citations={
        "closing_at": {"page_number": 1, "source_snippet": "Bid opening date: 12.02.2027 11:00"}})
    IngestionEngine.reconcile_facts(None, facts, [page])
    assert facts.closing_at == "2027-02-10T17:00:00"


@pytest.mark.asyncio
async def test_a_second_file_that_is_not_a_tender_never_erases_the_read(monkeypatch):
    AI().install(monkeypatch)
    tenant, tid = await tender()
    await read(tenant, tid, pdf([NIT_TEXT]))
    before = await load(tid)
    paid = await balance(tenant)
    result = await read(tenant, tid, pdf([RESUME]), name="scan.pdf")
    after = await load(tid)
    assert result["is_invalid_doc"] and result["tender_kept"]
    assert (after.status, after.title, float(after.emd_inr)) == ("ready", before.title, float(before.emd_inr))
    assert after.summary_jsonb.get("citations") == before.summary_jsonb["citations"] and "is_invalid_doc" not in after.summary_jsonb
    assert await balance(tenant) == paid  # the good read stays paid


@pytest.mark.asyncio
async def test_a_refused_first_file_does_not_stop_the_notice_after_it(monkeypatch):
    AI().install(monkeypatch)
    tenant, tid = await tender()
    first = await add_doc(tenant, tid, pdf([RESUME]), "cv.pdf")
    second = await add_doc(tenant, tid, pdf([NIT_TEXT]))
    paid = await balance(tenant)
    await ingestion.run_direct_ingestion(**first)
    await ingestion.run_direct_ingestion(**second)
    t = await load(tid)
    assert t.status == "ready" and t.title == "Construction of rural road" and "reason" not in t.summary_jsonb
    assert await balance(tenant) == paid
    async with db_session() as db:
        assert await ingestion.analysis_succeeded(db, tid)


@pytest.mark.asyncio
async def test_a_single_file_that_is_not_a_tender_is_refunded(monkeypatch):
    AI().install(monkeypatch)
    tenant, tid = await tender()
    await read(tenant, tid, pdf([RESUME]), "cv.pdf")
    assert (await load(tid)).status == "invalid_document" and await balance(tenant) == 100


@pytest.mark.asyncio
async def test_a_second_notice_or_annexure_only_fills_gaps(monkeypatch):
    ai = AI().install(monkeypatch)
    tenant, tid = await tender()
    await read(tenant, tid, pdf([NIT_TEXT]))
    score = (await load(tid)).readiness_score
    ai.header = {"title": "Some other title", "authority": "Other dept", "tender_fee_inr": 590}
    await read(tenant, tid, pdf(["NOTICE INVITING TENDER for bidders. EMD Rs. 9,00,000. Tender fee Rs. 590. " * 2]))
    await read(tenant, tid, pdf(["General conditions of contract. The contractor shall keep the site clean at all times. " * 3]), "gcc.pdf", "annexure")
    t = await load(tid)
    assert t.title == "Construction of rural road" and float(t.emd_inr) == 1_66_400
    assert t.summary_jsonb["tender_fee_inr"] == 590 and t.readiness_score == score
    assert len(t.summary_jsonb["read_coverage_by_doc"]) == 3 and t.summary_jsonb["read_coverage"]["pages_total"] == 1


@pytest.mark.asyncio
async def test_scanned_notice_is_read_before_it_is_judged(monkeypatch):
    ai = AI().install(monkeypatch)
    ai.ocr_text = {1: NIT_TEXT, 2: "The bidder must have a hot mix plant within 60 km of the site, owned or leased by him."}
    monkeypatch.setattr(IngestionEngine, "_has_ocr_key", lambda self: True)
    tenant, tid = await tender()
    typed = "General conditions. The contractor shall follow the directions of the engineer in charge at all times. " * 2
    content = pdf(["", "", typed, "", typed], pictures={1, 2, 4})
    assert await read(tenant, tid, content)
    t = await load(tid)
    assert t.status == "ready" and float(t.emd_inr) == 1_66_400
    assert t.summary_jsonb["read_coverage"] == {"pages_total": 5, "pages_read": 4, "pages_scanned": 3, "pages_unreadable": [4]}
    async with db_session() as db:
        titles = (await db.execute(select(TenderRequirement.exact_snippet, TenderRequirement.page_number)
                                   .where(TenderRequirement.tender_id == tid))).all()
        assert [p for _, p in titles] == [2]
        art = await db.get(ParsedArtifact, sha256_file(content))
        assert art.page_count == 5 and not art.is_complete and art.document_ir_jsonb is None  # partial: never reused


@pytest.mark.asyncio
async def test_mostly_unread_scan_fails_and_is_refunded(monkeypatch):
    AI().install(monkeypatch)  # OCR answers nothing
    monkeypatch.setattr(IngestionEngine, "_has_ocr_key", lambda self: True)
    tenant, tid = await tender()
    assert await read(tenant, tid, pdf([NIT_TEXT, "", "", ""], pictures={2, 3, 4})) is None
    assert (await load(tid)).status == "error" and await balance(tenant) == 100


def test_blank_and_typed_pages_need_no_ocr():
    doc = fitz.open(stream=pdf(["", "short stamp", ""], pictures={3}), filetype="pdf")
    assert [page_needs_ocr(p, p.get_text()) for p in doc] == [False, False, True]


@pytest.mark.asyncio
async def test_a_200_page_tender_is_read_to_the_last_page(monkeypatch):
    ai = AI().install(monkeypatch)
    filler = "The contractor shall maintain registers and submit returns to the engineer as directed from time to time. " * 22
    pages = [NIT_TEXT] + [f"{n}.1 Conditions\n{filler}" for n in range(2, 201)]
    pages[186] += "\nThe bidder must have an NABL accredited laboratory at site."
    tenant, tid = await tender()
    assert await read(tenant, tid, pdf(pages))
    asked = [p for p in ai.prompts if "raw_requirements" in p]
    seen = {int(n) for p in asked for n in re.findall(r"\[Page (\d+)\]", p)}
    assert seen == set(range(1, 201)) and 5 <= len(asked) <= 20
    async with db_session() as db:
        req = (await db.execute(select(TenderRequirement).where(TenderRequirement.tender_id == tid))).scalars().all()
        assert [(r.page_number, r.citation_status) for r in req] == [(187, "verified")]
        chunks, top, unindexed = (await db.execute(select(
            func.count(), func.max(KnowledgeChunk.page_number), func.count().filter(KnowledgeChunk.search_vector.is_(None)))
            .where(KnowledgeChunk.tender_id == tid))).one()
    assert chunks > 280 and top == 200 and unindexed == 0
    assert (await load(tid)).summary_jsonb["read_coverage"]["pages_read"] == 200


def test_beyond_the_budget_the_least_relevant_pages_are_left_out_and_named(monkeypatch):
    engine = IngestionEngine.__new__(IngestionEngine)
    monkeypatch.setattr(IngestionEngine, "MAX_BATCHES", 1)
    pages = [(n, "x" * 15_000) for n in range(1, 5)]
    kept, left_out = engine._fit_budget(pages, {1: 9, 2: 1, 3: 5, 4: 2})
    assert [n for n, _ in kept] == [1, 3] and left_out == [2, 4]


def test_batches_lose_nothing_and_overlap():
    engine = IngestionEngine.__new__(IngestionEngine)
    pages = [(n, f"start{n} " + "word " * 3000 + f"end{n}") for n in range(1, 9)]
    batches = engine._batches(pages)
    joined = " ".join(t for b in batches for _, t in b)
    assert all(f"start{n}" in joined and f"end{n}" in joined for n in range(1, 9))
    assert "end2" in batches[1][0][1] and batches[1][0][0] == 2  # the end of the last page is repeated, with its number
    assert "".join(split_text("a b\n" * 5000, 700)).replace("\n", "") == ("a b" * 5000)


def test_repeated_requirements_are_one():
    row = {"title": "Turnover", "exact_snippet": "Average annual turnover shall be Rs. 5 crore or more", "numeric_value": 5e7}
    cut = {**row, "exact_snippet": "annual turnover shall be Rs. 5 crore or more", "title": "Annual turnover"}
    other = {**row, "exact_snippet": "Net worth shall be positive"}
    assert len(dedupe_requirements([row, dict(row), cut, other])) == 2


# ── the shared cache ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_complete_read_is_reused_and_an_annexure_read_never_stands_in_for_it(monkeypatch):
    ai = AI().install(monkeypatch)
    content = pdf([NIT_TEXT])
    tenant, tid = await tender()
    await read(tenant, tid, content, "a.pdf", "annexure")           # cached without facts
    assert ai.prompts == []
    tenant2, tid2 = await tender()
    await read(tenant2, tid2, content)                              # a notice needs facts: the AI is asked
    asked = len(ai.prompts)
    assert asked == 3 and float((await load(tid2)).emd_inr) == 1_66_400
    tenant3, tid3 = await tender()
    result = await read(tenant3, tid3, content)
    assert result["cache_used"] and len(ai.prompts) == asked and float((await load(tid3)).emd_inr) == 1_66_400
    # an annexure upload of the same file does not wipe the facts out of the cache
    await read(tenant, tid, content, "a.pdf", "annexure")
    async with db_session() as db:
        assert (await db.get(ParsedArtifact, sha256_file(content))).extracted_metadata_jsonb["title"]


@pytest.mark.asyncio
@pytest.mark.parametrize("poison", [{"is_complete": False}, {"reader_version": "older"}])
async def test_partial_or_outdated_reads_are_never_reused(monkeypatch, poison):
    ai = AI().install(monkeypatch)
    content = pdf([NIT_TEXT])
    tenant, tid = await tender()
    await read(tenant, tid, content)
    async with db_session() as db:
        await db.execute(update(ParsedArtifact).where(ParsedArtifact.file_sha256 == sha256_file(content)).values(**poison))
    asked = len(ai.prompts)
    tenant2, tid2 = await tender()
    assert not (await read(tenant2, tid2, content))["cache_used"]
    assert len(ai.prompts) == asked + 3  # facts, clauses, second look
    async with db_session() as db:  # and the good read replaces the bad row
        row = await db.get(ParsedArtifact, sha256_file(content))
        assert row.is_complete and row.reader_version == ingestion.reader_version()


@pytest.mark.asyncio
async def test_a_read_without_a_title_is_not_cached(monkeypatch):
    AI({"authority": "PWD"}).install(monkeypatch)
    content = pdf([NIT_TEXT])
    tenant, tid = await tender()
    await read(tenant, tid, content)
    async with db_session() as db:
        assert not (await db.get(ParsedArtifact, sha256_file(content))).is_complete


# ── other file types ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_word_notice_with_its_facts_in_a_table(monkeypatch):
    from docx import Document
    AI().install(monkeypatch)
    doc = Document()
    doc.add_paragraph("NOTICE INVITING TENDER for construction of rural road by Public Works Department")
    t = doc.add_table(rows=2, cols=3)
    for i, (h, v) in enumerate((("Estimated Cost (Rs. in Lakh)", "83.20"), ("Earnest Money (Rs.)", "1,66,400"), ("Period", "6 months"))):
        t.cell(0, i).text, t.cell(1, i).text = h, v
    doc.add_paragraph(uuid.uuid4().hex)
    buf = io.BytesIO()
    doc.save(buf)
    tenant, tid = await tender()
    assert await read(tenant, tid, buf.getvalue(), "nit.docx")
    got = await load(tid)
    assert float(got.estimated_value_inr) == 83_20_000 and float(got.emd_inr) == 1_66_400


@pytest.mark.asyncio
async def test_reading_a_file_again_does_not_duplicate_it(monkeypatch):
    AI().install(monkeypatch)
    tenant, tid = await tender()
    args = await add_doc(tenant, tid, pdf([NIT_TEXT + "\nThe bidder must have a valid registration in class B or above."]))
    await ingestion.run_direct_ingestion(**args)
    await ingestion.run_direct_ingestion(**args)
    async with db_session() as db:
        for model in (KnowledgeChunk, TenderRequirement):
            assert (await db.execute(select(func.count()).select_from(model).where(model.tender_id == tid))).scalar_one() == 1


@pytest.mark.asyncio
async def test_a_spreadsheet_without_a_boq_says_so():
    from openpyxl import Workbook
    wb = Workbook()
    wb.active.append(["Contact list"])
    buf = io.BytesIO()
    wb.save(buf)
    tenant, tid = await tender("ready")
    args = await add_doc(tenant, tid, buf.getvalue(), "x.xlsx", "boq")
    await ingestion.run_direct_ingestion(**args)
    async with db_session() as db:
        doc = await db.get(TenderDocument, uuid.UUID(args["doc_id"]))
        assert doc.processing_status == "done" and "No bill of quantities" in doc.processing_error
        assert (await db.execute(select(func.count()).select_from(BOQItem).where(BOQItem.tender_id == tid))).scalar_one() == 0


@pytest.mark.asyncio
async def test_reading_the_notice_again_never_undoes_an_accepted_corrigendum(monkeypatch):
    tenant, tid = await tender()
    cite = {"closing_at": {"page_number": 1, "source_snippet": "extended to 20.01.2027 17:00", "status": "verified", "source": "corrigendum"}}
    async with db_session() as db:
        t = await db.get(Tender, tid)
        t.closing_at = datetime(2027, 1, 20, 17, 0)
        t.summary_jsonb = {"closing_date_text": "2027-01-20T17:00", "bid_validity_days": 180, "citations": cite,
                           "corrigendum_values": {"closing_at": {"new": "2027-01-20T17:00"}, "bid_validity_days": {"new": 180}}}
        await db.commit()
        old = TenderFacts(title="Road work", closing_at="2027-01-05T17:00", bid_validity_days=90, emd_inr=200000,
                          citations={"closing_at": {"page_number": 9, "source_snippet": "05.01.2027", "status": "verified"},
                                     "emd": {"page_number": 2, "source_snippet": "EMD Rs. 2,00,000", "status": "verified"}})
        await IngestionEngine(db)._update_tender_from_facts(tid, old)
        await db.commit()
    t = await load(tid)
    assert t.closing_at == datetime(2027, 1, 20, 17, 0) and t.summary_jsonb["closing_date_text"] == "2027-01-20T17:00"
    assert t.summary_jsonb["bid_validity_days"] == 180
    assert t.summary_jsonb["citations"]["closing_at"]["source"] == "corrigendum"
    assert t.emd_inr == 200000 and t.summary_jsonb["citations"]["emd"]["page_number"] == 2  # the rest is still read
