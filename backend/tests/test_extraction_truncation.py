"""A1: truncated LLM output (finish_reason == "length") is detected, split once, then fails the read and refunds it."""
from __future__ import annotations

import json
import re
import uuid

import fitz
import httpx
import pytest
from sqlalchemy import func, select

from app.core.database import db_session
from app.models import CreditLedgerEntry, Tenant, Tender, TenderDocument, TenderRequirement
from app.services import credits, ingestion
from app.services import llm_router as llm_mod
from app.services.ingestion import IngestionEngine
from app.services.llm_router import LLMResponse, LLMRouter, LLMTier, LLMTruncatedError

HEADER = {"title": "Construction of Rural Road", "authority": "PWD", "closing_at": "2027-01-15T15:00:00"}


def _req(title: str, page: int) -> dict:
    return {"category": "financial", "title": title, "exact_snippet": f"{title} as per clause", "page_number": page,
            "comparator": ">=", "numeric_value_inr": 10_000_000, "is_mandatory": True}


class FakeLLM:
    """Answers by prompt kind; `script` maps kind -> list of finish_reasons consumed per call."""

    def __init__(self, script: dict[str, list[str]] | None = None, always: str | None = None):
        self.calls: list[str] = []
        self.script = script or {}
        self.always = always

    async def complete(self, tier, messages, **kw):
        prompt = messages[-1]["content"]
        self.calls.append(prompt)
        kind = "requirements" if "raw_requirements" in prompt else "header"
        if self.always:
            finish = self.always
        elif self.script.get(kind):
            finish = self.script[kind].pop(0)
        else:
            finish = "stop"
        pages = [int(p) for p in re.findall(r"\[Page (\d+)\]", prompt)]
        if finish == "length":
            content = '{"raw_requirements": [{"title": "cut'
        elif kind == "requirements":
            content = json.dumps({"raw_requirements": [_req(f"Req p{p}", p) for p in pages]})
        else:
            content = json.dumps(HEADER)
        return LLMResponse(content=content, model_id="fake", tier=tier, input_tokens=1, output_tokens=1,
                           latency_ms=1, cost_inr=0.0, provider="fake", finish_reason=finish)

    def count(self, needle: str) -> int:
        return sum(needle in c for c in self.calls)


def _engine(fake: FakeLLM) -> IngestionEngine:
    eng = IngestionEngine.__new__(IngestionEngine)
    from app.core.config import get_settings
    eng.settings = get_settings()
    eng.llm = fake
    return eng


PAGES = [(n, f"Page {n} text about eligibility") for n in range(1, 5)]


@pytest.mark.asyncio
async def test_groq_cap_removed_and_finish_reason_exposed():
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}, "finish_reason": "length"}],
                                         "usage": {"prompt_tokens": 1, "completion_tokens": 1}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://groq.test")
    resp = await LLMRouter()._call_openai_compatible(
        client=client, model="openai/gpt-oss-120b", messages=[{"role": "user", "content": "x"}], max_tokens=6144,
        temperature=0.0, tier=LLMTier.FAST_TEXT, provider_name="groq")
    assert sent[0]["max_tokens"] == 6144
    assert resp.finish_reason == "length"


@pytest.mark.asyncio
async def test_rate_limit_retry_does_not_shrink_max_tokens(monkeypatch):
    sent: list[dict] = []

    async def no_sleep(_):
        return None

    monkeypatch.setattr(llm_mod.asyncio, "sleep", no_sleep)

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        if len(sent) == 1:
            return httpx.Response(429, headers={"retry-after": "0"}, json={})
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://groq.test")
    resp = await LLMRouter()._call_openai_compatible(
        client=client, model="m", messages=[{"role": "user", "content": "x"}], max_tokens=6144,
        temperature=0.0, tier=LLMTier.FAST_TEXT, provider_name="groq")
    assert [p["max_tokens"] for p in sent] == [6144, 6144]
    assert resp.finish_reason == "stop"


@pytest.mark.asyncio
async def test_requirements_extracted_in_separate_call():
    fake = FakeLLM()
    facts = await _engine(fake)._extract_tender_facts(PAGES)
    assert fake.count("raw_requirements") == 1
    assert fake.count("closing_at") == 1
    assert not any("raw_requirements" in c and "closing_at" in c for c in fake.calls)
    assert facts.title == "Construction of Rural Road"
    assert [r["title"] for r in facts.raw_requirements] == ["Req p1", "Req p2", "Req p3", "Req p4"]


@pytest.mark.asyncio
async def test_length_once_splits_pages_and_merges():
    fake = FakeLLM(script={"requirements": ["length", "stop", "stop"]})
    facts = await _engine(fake)._extract_tender_facts(PAGES)
    assert fake.count("raw_requirements") == 3          # full, then two halves
    assert [r["title"] for r in facts.raw_requirements] == ["Req p1", "Req p2", "Req p3", "Req p4"]


@pytest.mark.asyncio
async def test_length_twice_raises_truncated():
    fake = FakeLLM(script={"requirements": ["length", "length", "stop"]})
    with pytest.raises(LLMTruncatedError):
        await _engine(fake)._extract_tender_facts(PAGES)


def test_repair_never_accepts_truncated_array():
    assert IngestionEngine._repair_and_parse_json('{"raw_requirements": [{"title": "a"}, {"title": "b') is None
    assert IngestionEngine._repair_and_parse_json('```json\n{"a": 1,}\n```') == {"a": 1}


def _pdf() -> bytes:
    doc = fitz.open()
    for body in ("NOTICE INVITING TENDER\nName of Work: Construction of Rural Road\nPublic Works Department",
                 "Eligibility: average annual turnover not less than Rs. 1 Crore",
                 "Earnest Money Deposit Rs. 2,00,000. Bid validity 90 days."):
        doc.new_page().insert_text((50, 100), body, fontsize=11)
    out = doc.tobytes()
    doc.close()
    return out


async def run_failing_ingestion(monkeypatch, complete_fn, final_attempt=False):
    """Run the real job entry point for one NIT with a fake LLM; returns (tender, refund_rows, requirement_rows)."""
    from app.services.storage import get_storage_backend, make_storage_key

    async def _complete(self, tier, messages, **kw):
        return await complete_fn(tier, messages, **kw)

    async def _no_ocr(self, image_bytes, prompt=""):
        return ""  # the test PDF's pages are short enough to be treated as scans

    monkeypatch.setattr(LLMRouter, "complete", _complete)
    monkeypatch.setattr(LLMRouter, "ocr_page", _no_ocr)
    monkeypatch.setattr("app.services.redis_events.is_redis_available", lambda: False)

    tenant_id, user_id, tid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Truncation Infra", credit_balance=100))
        await db.flush()
        db.add(Tender(id=tid, tenant_id=tenant_id, title="pending", status="processing"))
        await db.flush()
        await credits.charge(db, tenant_id, user_id, "read", tid, use_daily_pass=False)
        await db.commit()
    key = make_storage_key(tenant_id, tid, f"nit_{uuid.uuid4().hex[:6]}.pdf")
    await get_storage_backend().put(key, _pdf(), "application/pdf")
    async with db_session() as db:
        doc = TenderDocument(tenant_id=tenant_id, tender_id=tid, filename="nit.pdf", doc_category="nit",
                             storage_key=key, processing_status="queued")
        db.add(doc)
        await db.commit()

    # final_attempt=False: a truncated answer is not retried by the job queue; it fails now.
    await ingestion.run_direct_ingestion(tenant_id=str(tenant_id), tender_id=str(tid), doc_id=str(doc.id),
                                         storage_key=key, filename="nit.pdf", doc_category="nit",
                                         final_attempt=final_attempt)

    async with db_session() as db:
        tender = await db.get(Tender, tid)
        refunds = (await db.execute(select(func.count()).select_from(CreditLedgerEntry).where(
            CreditLedgerEntry.tender_id == tid,
            CreditLedgerEntry.operation_type == "refund_stage1_screening"))).scalar_one()
        reqs = (await db.execute(select(func.count()).select_from(TenderRequirement).where(
            TenderRequirement.tender_id == tid))).scalar_one()
    return tender, refunds, reqs


@pytest.mark.asyncio
async def test_length_finish_splits_then_fails_and_refunds(monkeypatch):
    fake = FakeLLM(always="length")
    tender, refunds, reqs = await run_failing_ingestion(monkeypatch, fake.complete)
    assert tender.status == "error"
    assert refunds == 1
    assert reqs == 0
    assert fake.count("[Page") >= 2          # split once before giving up
