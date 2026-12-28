"""The free read returns facts and page-numbered requirements, and stores them for the brief."""
from __future__ import annotations

import json
import types

import fitz
import pytest
from httpx import ASGITransport, AsyncClient

from app.main import create_app

app = create_app()
MODEL_ANSWER = {
    "summary": "Construction of a 30-bed hospital block.",
    "authority": "PWD Bihar", "tender_ref": "PWD/2026/114", "closing_date": "2026-12-30",
    "estimated_value": "Rs 4,25,00,000", "emd_amount": 850000,
    "requirements": [{"text": "Average turnover of Rs 8 crore in the last 3 years", "page": 1, "quote": "average turnover of Rs 8 crore"},
                     {"text": "One similar work of Rs 17 crore", "page": 2}, "Valid GST registration"],
    "key_risks": ["Liquidated damages at 10 percent"], "compliance_score": 55, "readiness_label": "Conditional",
}


def _pdf() -> bytes:
    d = fitz.open()
    d.new_page().insert_text((50, 100), [
        "NOTICE INVITING TENDER PWD Bihar", "NIT No. PWD/2026/114", "Estimated cost of the work: Rs. 4,25,00,000",
        "Earnest Money Deposit: Rs. 8,50,000", "Last date for submission of bid: 30/12/2026 up to 15:00 hrs"])
    d.new_page().insert_text((50, 100), ["Eligibility: average turnover of Rs 8 crore in the last three years",
                                         "The bidder shall have completed one similar work of Rs 17 crore"])
    return d.tobytes()


class _Router:
    seen = ""

    async def generate(self, **kw):
        _Router.seen = kw["prompt"]
        return types.SimpleNamespace(content=json.dumps(MODEL_ANSWER))


@pytest.mark.asyncio
async def test_guest_read_returns_facts_pages_and_keeps_them_on_the_tender(monkeypatch):
    monkeypatch.setattr("app.services.llm_router.get_llm_router", lambda: _Router())
    monkeypatch.setattr("app.api.trial._check_and_consume_trial", lambda *a, **k: _ok())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post("/api/trial/analyze", files={"file": ("nit.pdf", _pdf(), "application/pdf")})
    assert r.status_code == 200, r.text
    b = r.json()
    assert "[p.2]" in _Router.seen and "[p.1]" in _Router.seen
    assert b["authority"] == "PWD Bihar" and b["closing_date"] == "2026-12-30T15:00+05:30"
    assert b["estimated_value"] == 42500000 and b["emd_amount"] == 850000
    assert b["requirements"][0] == {"text": "Average turnover of Rs 8 crore in the last 3 years", "page": 2}
    assert b["requirements"][2]["page"] is None
    assert b["key_requirements"][2] == "Valid GST registration"

    from sqlalchemy import select
    from app.core.database import get_session_factory
    from app.models import Tender
    import uuid
    async with get_session_factory()() as db:
        t = (await db.execute(select(Tender).where(Tender.id == uuid.UUID(b["tender_id"])))).scalar_one()
    assert t.summary_jsonb["facts"]["tender_ref"] == "PWD/2026/114"
    assert t.summary_jsonb["requirements"][0]["page"] == 2


class _Says:
    """Answers in turn; remembers which model it was told to avoid."""

    def __init__(self, *answers):
        self.answers, self.avoided = list(answers), []

    async def generate(self, **kw):
        from app.services import llm_router
        self.avoided.append(llm_router._avoided.get())
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return types.SimpleNamespace(content=a, model_id="first")


async def _read(monkeypatch, *answers, pdf=None):
    from app.services import guest_read
    ai = _Says(*answers)
    monkeypatch.setattr("app.services.llm_router.get_llm_router", lambda: ai)
    return await guest_read.read(pdf or _pdf()), ai


@pytest.mark.asyncio
async def test_one_broken_answer_is_asked_again_of_another_model(monkeypatch):
    read, ai = await _read(monkeypatch, '{"summary": "cut o', json.dumps(MODEL_ANSWER))
    assert read.summary == MODEL_ANSWER["summary"] and not read.partial
    assert ai.avoided == [None, "first"]


@pytest.mark.asyncio
async def test_without_the_ai_the_visitor_still_gets_the_dates_and_amounts(monkeypatch):
    from app.services.llm_router import LLMUnavailableError
    read, _ = await _read(monkeypatch, LLMUnavailableError("t", "down"))
    assert read.partial and "try again" in read.summary
    assert read.facts["emd_amount"] == 850000 and read.facts["estimated_value"] == 42500000 and read.facts["closing_date"] == "2026-12-30"
    assert read.requirements and read.requirements[0]["page"] == 2


@pytest.mark.asyncio
async def test_a_visitor_does_not_wait_for_a_slow_ai(monkeypatch):
    import asyncio
    from app.services import guest_read

    async def never(excerpt):
        await asyncio.sleep(30)
    monkeypatch.setattr(guest_read, "PATIENCE", 0.05)
    monkeypatch.setattr(guest_read, "_ask", never)
    read = await guest_read.read(_pdf())
    assert read.partial and read.facts["emd_amount"] == 850000


@pytest.mark.asyncio
async def test_nothing_found_at_all_is_reported_as_unavailable(monkeypatch):
    from app.services.llm_router import LLMUnavailableError
    d = fitz.open()
    d.new_page().insert_text((50, 100), "Notice inviting tender for the supply of hoses")
    with pytest.raises(LLMUnavailableError):
        await _read(monkeypatch, "no json", pdf=d.tobytes())


@pytest.mark.asyncio
async def test_what_the_notice_does_not_say_is_not_shown(monkeypatch):
    """The AI's own amounts, dates, authority and requirements were shown to visitors without a look at the page."""
    made_up = {**MODEL_ANSWER, "authority": "NHAI Mumbai", "tender_ref": "X/99/2020", "closing_date": "2027-01-15", "estimated_value": "Rs 9 crore",
               "emd_amount": 100, "requirements": [{"text": "Net worth of Rs 3 crore", "page": 2}, {"text": "GST registration", "page": 1}]}
    read, _ = await _read(monkeypatch, json.dumps(made_up))
    assert read.facts == {"closing_date": "2026-12-30", "closing_at": "2026-12-30T15:00+05:30", "estimated_value": 42500000, "emd_amount": 850000}
    assert read.requirements == [{"text": "GST registration", "page": None}]


@pytest.mark.asyncio
async def test_another_kind_of_file_does_not_use_up_the_free_read(monkeypatch):
    """A saved "file not found" page came back as a finished tender read."""
    import uuid
    monkeypatch.setattr("app.services.llm_router.get_llm_router", lambda: _Says('{"summary": "The document was not found on the server.", "requirements": []}'))
    d = fitz.open()
    d.new_page().insert_text((50, 100), "The requested file was not found on this server.")
    device = {"User-Agent": f"pytest-{uuid.uuid4().hex}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post("/api/trial/analyze", headers=device, files={"file": ("nit.pdf", d.tobytes(), "application/pdf")})
        assert (r.status_code, r.json()["detail"]["code"]) == (422, "not_a_tender")
        assert (await c.get("/api/trial/status", headers=device)).json()["available"]


def test_an_amount_of_another_name_is_not_the_value_of_the_work():
    from app.services.guest_read import settle
    facts, _ = settle({"estimated_value": "Rs. 12,609", "authority": None}, ["Supply of hoses. Earnest Money Deposit of Rs. 12,609/- by demand draft."])
    assert facts == {"emd_amount": 12609}


def test_the_pages_that_speak_of_conditions_are_read_even_when_they_come_late():
    from app.services.guest_read import MAX_CHARS, chosen_pages
    pages = ["Notice"] + ["General words about the site. " * 120] * 20 + ["Eligibility: average turnover, similar work, EMD and solvency"]
    text = chosen_pages(pages)
    assert "[p.22] Eligibility" in text and text.index("[p.1]") < text.index("[p.22]") and len(text) < MAX_CHARS + 500


async def _ok():
    return True, 0


async def _bring_in(monkeypatch, *, free_read_used: bool):
    """A visitor's tender carried into an account of 100 credits. Returns (tender, jobs, credits spent, auth)."""
    import uuid
    from sqlalchemy import func, select
    from app.core.database import get_session_factory
    from app.models import CreditLedgerEntry, Job, Tender
    from app.services import credits
    from tests.test_tenant_isolation import _user
    db_session = get_session_factory()

    monkeypatch.setattr("app.services.llm_router.get_llm_router", lambda: _Says(json.dumps(MODEL_ANSWER)))
    tenant_id, auth = await _user()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        guest = (await c.post("/api/trial/analyze", headers={"User-Agent": f"pytest-{uuid.uuid4().hex}"},
                              files={"file": ("nit.pdf", _pdf(), "application/pdf")})).json()
        if free_read_used:
            async with db_session() as db:
                db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type="daily_free_screening", credits_delta=0,
                                         idempotency_key=credits._daily_key(await credits.allowance_scope(db, tenant_id))))
                await db.commit()
        for _ in range(2):  # the second sign-in brings nothing more
            await c.post("/api/auth/migrate", headers=auth, json={"guest_tender_id": guest["tender_id"], "anon_session_id": guest["anon_session_id"]})
    tid = uuid.UUID(guest["tender_id"])

    async def now():
        async with db_session() as db:
            return (await db.get(Tender, tid),
                    (await db.execute(select(func.count()).select_from(Job).where(Job.payload["tender_id"].astext == str(tid)))).scalar_one(),
                    100 - await credits._balance(db, tenant_id))
    return now, auth, guest["tender_id"]


@pytest.mark.asyncio
async def test_a_visitors_tender_is_read_in_full_once_they_have_an_account(monkeypatch):
    """It stayed on "Starting to read" for ever: no job was ever made, and nothing on the page could start one."""
    now, _, _ = await _bring_in(monkeypatch, free_read_used=False)
    tender, jobs, spent = await now()
    assert (tender.status, jobs, spent) == ("pending", 1, 0)
    assert float(tender.emd_inr) == 850000 and tender.closing_at.isoformat() == "2026-12-30T15:00:00"


@pytest.mark.asyncio
async def test_without_a_free_read_the_visitors_tender_waits_for_a_yes(monkeypatch):
    now, auth, tid = await _bring_in(monkeypatch, free_read_used=True)
    tender, jobs, spent = await now()
    assert (tender.status, jobs, spent) == ("trial", 0, 0)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.post(f"/api/tenders/{tid}/process", headers=auth)).json()["credits_charged"] == 15
    tender, jobs, spent = await now()
    assert (tender.status, jobs, spent) == ("pending", 1, 15)
