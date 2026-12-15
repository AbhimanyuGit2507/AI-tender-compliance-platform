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
    "requirements": [{"text": "Average turnover of Rs 8 crore in the last 3 years", "page": 2},
                     {"text": "One similar work of Rs 17 crore", "page": 2}, "Valid GST registration"],
    "key_risks": ["Liquidated damages at 10 percent"], "compliance_score": 55, "readiness_label": "Conditional",
}


def _pdf() -> bytes:
    d = fitz.open()
    d.new_page().insert_text((50, 100), "NOTICE INVITING TENDER PWD Bihar")
    d.new_page().insert_text((50, 100), "Eligibility: average turnover of Rs 8 crore")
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
    assert b["authority"] == "PWD Bihar" and b["closing_date"] == "2026-12-30"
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


async def _ok():
    return True, 0
