"""A2: extraction output is validated with Pydantic; no invented defaults (120 days / 12 months / Works / India)."""
from __future__ import annotations

import json
import uuid

import pytest

from app.core.database import db_session
from app.models import Tenant, Tender, TenderDocument
from app.services.extraction.schemas import ExtractionSchemaError, parse_extraction, parse_requirements
from app.services.ingestion import IngestionEngine, TenderFacts, build_header_prompt, build_requirements_prompt
from app.services.llm_router import LLMResponse


def test_string_numbers_are_coerced_or_rejected():
    hdr, _ = parse_extraction('{"red_flag_count": "3", "tender_fee_inr": "Rs. 1,000", "emd_inr": "not applicable",'
                              ' "pbg_percent": "5%", "bid_validity_days": "90 days"}')
    assert hdr.red_flag_count == 3
    assert hdr.tender_fee_inr == 1000          # a rupee string is read, never crashes
    assert hdr.emd_inr is None                 # non-numeric string -> None
    assert hdr.pbg_percent == 5.0
    assert hdr.bid_validity_days == 90


def test_missing_bid_validity_stays_none():
    hdr, _ = parse_extraction('{"title": "X"}')
    assert hdr.bid_validity_days is None
    assert hdr.defect_liability_months is None
    assert hdr.category is None and hdr.location is None


def test_not_found_strings_become_none():
    hdr, _ = parse_extraction('{"title": "X", "location": "Not found", "tender_category": "N/A"}')
    assert hdr.location is None and hdr.category is None


def test_requirements_are_normalised():
    reqs = parse_requirements(json.dumps({"raw_requirements": [
        {"category": "certificate", "title": "ISO 9001", "exact_snippet": "ISO 9001 certificate", "comparator": "exists"},
        {"category": "financial", "title": "Turnover", "exact_snippet": "not less than Rs. 15 Crore",
         "comparator": "gte", "numeric_value_inr": "1,50,00,000", "page_number": "2"},
        {"category": "financial", "title": "No snippet"},
    ]}))
    assert [r.title for r in reqs] == ["ISO 9001", "Turnover"]          # an item without a quote is dropped
    assert reqs[0].category == "document" and reqs[0].comparator == "exists"
    assert reqs[1].comparator == ">=" and reqs[1].numeric_value_inr == 15_000_000 and reqs[1].page_number == 2


def test_requirements_payload_must_be_a_list():
    with pytest.raises(ExtractionSchemaError):
        parse_requirements('{"raw_requirements": "none"}')
    with pytest.raises(ExtractionSchemaError):
        parse_extraction("{bad")


def test_prompt_has_no_default_values():
    for prompt in (build_header_prompt([]), build_requirements_prompt([])):
        assert "default 120" not in prompt and "default 12" not in prompt and "(default" not in prompt


def test_dataclass_has_no_invented_defaults():
    f = TenderFacts()
    assert f.bid_validity_days is None and f.defect_liability_months is None
    assert f.location is None and f.tender_category is None


class _SeqLLM:
    def __init__(self, contents: list[str]):
        self.contents = list(contents)
        self.prompts: list[str] = []

    async def complete(self, tier, messages, **kw):
        self.prompts.append(messages[-1]["content"])
        return LLMResponse(content=self.contents.pop(0), model_id="fake", tier=tier, input_tokens=1, output_tokens=1,
                           latency_ms=1, cost_inr=0.0, provider="fake", finish_reason="stop")


def _engine(llm) -> IngestionEngine:
    from app.core.config import get_settings
    eng = IngestionEngine.__new__(IngestionEngine)
    eng.settings, eng.llm = get_settings(), llm
    return eng


@pytest.mark.asyncio
async def test_schema_error_is_repaired_then_asked_anew_then_raises():
    llm = _SeqLLM(["{bad", "{still bad", "{worse"])
    with pytest.raises(ExtractionSchemaError):
        await _engine(llm)._extract_tender_facts([(1, "NIT page")])
    assert sum("could not be parsed" in p for p in llm.prompts) == 1 and llm.prompts[2] == llm.prompts[0]


@pytest.mark.asyncio
async def test_a_part_two_models_garble_is_read_anew_by_another():
    """One broken answer of a small helper model failed a whole 25-page works tender (27 Dec 2026)."""
    from app.services.llm_router import _avoided
    models = iter(["small", "small-2", "big", "big"])
    llm, avoided = _SeqLLM(["{bad", "{still bad", json.dumps({"title": "Road"}), json.dumps({"raw_requirements": []})]), []

    async def complete(*a, **k):
        avoided.append(_avoided.get())
        r = await _SeqLLM.complete(llm, *a, **k)
        r.model_id = next(models)
        return r
    llm.complete = complete
    facts = await _engine(llm)._extract_tender_facts([(1, "NIT page")])
    assert facts.title == "Road" and avoided[:3] == [None, "small", "small-2"]


@pytest.mark.asyncio
async def test_schema_error_repaired_on_second_try():
    llm = _SeqLLM(["{bad", json.dumps({"title": "Road"}), json.dumps({"raw_requirements": []})])
    facts = await _engine(llm)._extract_tender_facts([(1, "NIT page")])
    assert facts.title == "Road" and facts.raw_requirements == []


@pytest.mark.asyncio
async def test_schema_error_fails_read_and_refunds(monkeypatch):
    from tests.test_extraction_truncation import run_failing_ingestion

    with pytest.raises(ExtractionSchemaError):  # the job is tried again first: another model may answer then
        await run_failing_ingestion(monkeypatch, _SeqLLM(["{bad", "{still bad", "{worse"]).complete)
    llm = _SeqLLM(["{bad", "{still bad", "{worse"])
    tender, refunds, reqs = await run_failing_ingestion(monkeypatch, llm.complete, final_attempt=True)
    assert tender.status == "error" and refunds == 1 and reqs == 0


async def _tender(summary: dict | None = None, **cols) -> tuple[uuid.UUID, uuid.UUID]:
    tenant_id, tid = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Validation Infra", credit_balance=0))
        await db.flush()
        db.add(Tender(id=tid, tenant_id=tenant_id, title="Upload title", status="processing",
                      summary_jsonb=summary, **cols))
        await db.commit()
    return tenant_id, tid


@pytest.mark.asyncio
async def test_update_tender_writes_no_invented_defaults():
    tenant_id, tid = await _tender()
    async with db_session() as db:
        eng = IngestionEngine.__new__(IngestionEngine)
        eng.db = db
        await eng._update_tender_from_facts(tid, TenderFacts(title="Road"), doc_category="nit")
        await db.commit()
        t = await db.get(Tender, tid)
    s = t.summary_jsonb
    assert s["bid_validity_days"] is None and s["defect_liability_months"] is None
    assert s["location"] is None and s["tender_category"] is None and s["procurement_kind"] is None


@pytest.mark.asyncio
async def test_non_nit_document_never_overwrites_nit_values():
    tenant_id, tid = await _tender(summary={"bid_validity_days": 90, "tender_category": "Works"}, authority="CPWD")
    async with db_session() as db:
        db.add(TenderDocument(tenant_id=tenant_id, tender_id=tid, filename="nit.pdf", doc_category="nit",
                              storage_key="k", processing_status="done"))
        await db.commit()
    async with db_session() as db:
        eng = IngestionEngine.__new__(IngestionEngine)
        eng.db = db
        await eng._update_tender_from_facts(
            tid, TenderFacts(title="Annexure", authority="Other", bid_validity_days=180, location="Pune"),
            doc_category="technical")
        await db.commit()
        t = await db.get(Tender, tid)
    assert t.authority == "CPWD" and t.title == "Upload title"
    assert t.summary_jsonb["bid_validity_days"] == 90 and t.summary_jsonb["location"] == "Pune"
    assert t.summary_jsonb["tender_category"] == "Works"


_ASKING = "The bidder shall submit the PAN card.\nAverage annual turnover of the last three years shall be at least Rs. 5 crore."


@pytest.mark.asyncio
@pytest.mark.parametrize("first", ['{"raw_requirements": []}', '{"raw_requirements": [{"title": "PAN" "x"'])
async def test_pages_that_ask_something_are_read_again_when_no_condition_came_back(first):
    """A repair that loses the list answers just as emptily as a lazy model. The tender then showed "no conditions"."""
    good = json.dumps({"raw_requirements": [{"category": "document", "title": "PAN card", "exact_snippet": "The bidder shall submit the PAN card.", "page_number": 1}]})
    answers = [first, *(['{"raw_requirements": []}'] if "x" in first else []), good]
    llm = _SeqLLM(answers)
    rows = await _engine(llm)._extract_requirements([(1, _ASKING)])
    assert [r["title"] for r in rows] == ["PAN card"] and not llm.contents


@pytest.mark.asyncio
async def test_pages_without_conditions_are_not_read_twice():
    llm = _SeqLLM(['{"raw_requirements": []}'])
    assert await _engine(llm)._extract_requirements([(1, "Name of work: road. General conditions of the contract apply.")]) == []
    llm = _SeqLLM(['{"raw_requirements": []}'] * 2)
    assert await _engine(llm)._extract_requirements([(1, _ASKING)]) == [] and not llm.contents  # asked once more, then believed
