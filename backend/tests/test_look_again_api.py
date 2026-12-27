"""Over HTTP: the free second look at a tender that was already read, and the free word search in its pages."""
from __future__ import annotations

import json
import uuid

import pytest

from app.core.database import db_session
from app.models import KnowledgeChunk, Tenant, Tender, TenderDocument, User
from app.services import credits, second_look
from tests.test_verdict_api import client, setup

PAGES = ["NOTICE INVITING TENDER. Construction of cement concrete road. EMD Rs. 10,00,000.",
         "The bid shall remain valid for a period of 75 days from the last date.\nPerformance Guarantee: 5% of the contract value.",
         "Defect liability period: 24 months."]
SAID = json.dumps({"facts": [
    {"key": "bid_validity_days", "page": 2, "quote": "remain valid for a period of 75 days from the last date", "answer": "75 days"},
    {"key": "pbg_percent", "page": 2, "quote": "Performance Guarantee: 5% of the contract value", "answer": "5% of the contract value"},
    {"key": "defect_liability_months", "page": 3, "quote": "Defect liability period: 24 months", "answer": "24 months"}]})


async def read_tender():
    tenant, tid, h = await setup(pay=False)
    doc = uuid.uuid4()
    async with db_session() as db:
        db.add(TenderDocument(id=doc, tenant_id=tenant, tender_id=tid, filename="nit.pdf", doc_category="nit", storage_key="x", processing_status="done"))
        for i, p in enumerate(PAGES):
            db.add(KnowledgeChunk(tenant_id=tenant, tender_id=tid, doc_id=doc, chunk_index=i, page_number=i + 1, content=p))
        await db.flush()
        user = (await db.execute(User.__table__.select().where(User.tenant_id == tenant))).first()
        await credits.charge(db, tenant, user.id, "read", tid)
        await db.commit()
    return tenant, tid, h


@pytest.mark.asyncio
async def test_an_older_read_gets_its_missing_facts_free_and_once(fake_llm):
    tenant, tid, h = await read_tender()
    fake_llm.content = SAID
    async with db_session() as db:
        before = (await db.get(Tenant, tenant)).credit_balance
    async with client() as c:
        r = await c.post(f"/api/tenders/{tid}/look-again", headers=h)
        assert r.status_code == 200 and set(r.json()["filled"]) == {"bid_validity_days", "pbg_percent", "defect_liability_months"}
        t = (await c.get(f"/api/tenders/{tid}", headers=h)).json()
        assert (t["pbg_percent"], t["summary"]["bid_validity_days"], t["summary"]["defect_liability_months"]) == (5.0, 75, 24)
        assert t["summary"]["citations"]["bid_validity"]["page_number"] == 2 and t["summary"]["looked"] == second_look.VERSION
        assert t["emd_inr"] == 1_000_000 and t["title"].startswith("Construction")  # what was known stays
        assert (await c.post(f"/api/tenders/{tid}/look-again", headers=h)).json() == {"filled": []}
    assert len(fake_llm.prompts) == 1
    async with db_session() as db:
        assert (await db.get(Tenant, tenant)).credit_balance == before


@pytest.mark.asyncio
async def test_a_busy_ai_leaves_it_to_be_tried_again(fake_llm):
    _, tid, h = await read_tender()
    fake_llm.content = "sorry"
    async with client() as c:
        assert (await c.post(f"/api/tenders/{tid}/look-again", headers=h)).status_code == 503
        fake_llm.content = SAID
        assert len((await c.post(f"/api/tenders/{tid}/look-again", headers=h)).json()["filled"]) == 3


@pytest.mark.asyncio
async def test_words_are_found_with_their_page_for_nothing(fake_llm):
    tenant, tid, h = await read_tender()
    _, _, other = await setup(pay=False)
    async with client() as c:
        found = (await c.get(f"/api/rag/{tid}/find", params={"q": "performance guarant"}, headers=h)).json()
        assert [i["page_number"] for i in found["items"]] == [2] and "Performance Guarantee: 5%" in found["items"][0]["snippet"]
        assert (await c.get(f"/api/rag/{tid}/find", params={"q": "helicopter"}, headers=h)).json()["items"] == []
        assert (await c.get(f"/api/rag/{tid}/find", params={"q": "'); drop & |"}, headers=h)).status_code == 200
        assert (await c.get(f"/api/rag/{tid}/find", params={"q": "road"}, headers=other)).status_code == 404
    assert fake_llm.prompts == []
