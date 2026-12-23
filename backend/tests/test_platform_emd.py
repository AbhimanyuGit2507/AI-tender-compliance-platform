"""EMD recovery: what is stuck, when it is due by the tender's own clause, and letters that state only facts."""
from __future__ import annotations

import io
import uuid

import docx
import pytest
from sqlalchemy import select

from app.models import CompanyFact, Instrument, KnowledgeChunk, Tender
from app.services.emd_recovery import find_refund_rule
from tests.platform_helpers import auth, client, company, db_session

RULE = "The Earnest Money Deposit of unsuccessful bidders shall be refunded within 30 (thirty) days of award of contract."
PAGE = f"12.3 Refund.\n\n{RULE} No interest is payable."


def test_the_rule_is_a_verbatim_quote_with_its_days():
    r = find_refund_rule([("EMD of Rs 5,00,000 shall be paid online.", "4", 3), (PAGE, "12.3", 9)])
    assert (r["quote"], r["clause"], r["page"], r["days"]) == (RULE, "12.3", 9, 30)
    assert r["quote"] in PAGE


@pytest.mark.parametrize("text", [
    "Bid security must be valid for 180 days from bid submission.",
    "EMD of the successful bidder will be returned after submission of the performance guarantee within 14 days.",
    "Earnest money will be forfeited if the bidder withdraws within 90 days.",
])
def test_other_emd_clauses_are_not_taken_for_a_refund_rule(text):
    assert find_refund_rule([(text, None, 1)]) is None


async def _case(rule: bool = True, **emd):
    tenant_id, user_id, token = await company(name="Shree Buildcon")
    tid = uuid.uuid4()
    async with db_session() as db:
        db.add(Tender(id=tid, tenant_id=tenant_id, title="Widening of NH-48", reference_no="NHAI/2026/17",
                      authority="NHAI, PIU Surat", status="ready", bid_stage="submitted"))
        await db.flush()
        if rule:
            db.add(KnowledgeChunk(tenant_id=tenant_id, tender_id=tid, chunk_index=0, clause_ref="12.3", page_number=9, content=PAGE))
        db.add(CompanyFact(tenant_id=tenant_id, fact_category="profile", fact_key="signatory_name", raw_value="Meena Shah"))
        i = Instrument(id=uuid.uuid4(), tenant_id=tenant_id, tender_id=tid, **{
            "kind": "emd", "mode": "dd", "amount_inr": 1234567, "reference_no": "DD-009", "bank": "SBI", **emd})
        db.add(i)
        await db.commit()
    return tid, str(i.id), auth(token)


def _text(blob: bytes) -> str:
    return "\n".join(p.text for p in docx.Document(io.BytesIO(blob)).paragraphs)


async def _letter(c, iid, h, kind):
    return await c.post(f"/api/instruments/{iid}/letter", json={"letter": kind}, headers=h)


@pytest.mark.asyncio
async def test_a_lost_tender_makes_the_emd_due_and_the_letters_follow_in_order():
    tid, iid, h = await _case()
    async with client() as c:
        assert (await c.get("/api/instruments/summary", headers=h)).json()["stuck"]["total_inr"] == 0
        await c.patch(f"/api/tenders/{tid}", json={"bid_stage": "lost"}, headers=h)
        stuck = (await c.get("/api/instruments/summary", headers=h)).json()["stuck"]
        assert (stuck["total_inr"], stuck["count"], stuck["items"][0]["next_letter"]) == (1234567.0, 1, "first_request")
        assert stuck["items"][0]["due_on"] is not None and stuck["items"][0]["overdue"] is False
        item = (await c.get("/api/instruments", headers=h)).json()[0]
        assert item["status"] == "refund_due" and RULE in item["refund_rule"] and "clause 12.3, page 9" in item["refund_rule"]

        early = await _letter(c, iid, h, "reminder")
        assert (early.status_code, early.json()["detail"]["code"]) == (409, "earlier_letter_needed")
        first = await _letter(c, iid, h, "first_request")
        assert first.status_code == 200, first.text
        text = _text(first.content)
        for fact in ("Rs. 12,34,567", "NHAI/2026/17", "NHAI, PIU Surat", "DD-009", "SBI", RULE, "Meena Shah", "Shree Buildcon"):
            assert fact in text, fact
        assert "ACTION REQUIRED: Account number" in text
        assert "our letter dated" in _text((await _letter(c, iid, h, "reminder")).content)
        last = _text((await _letter(c, iid, h, "escalation")).content)
        assert "our letter dated" in last and "our reminder dated" in last and "The Head of Office" in last
        t = (await c.get(f"/api/instruments/{iid}/timeline", headers=h)).json()
        assert [e["detail"] for e in t["events"]] == ["refund_due", "first_request", "reminder", "escalation"]
        assert t["next_letter"] is None
        await c.patch(f"/api/instruments/{iid}", json={"status": "refunded"}, headers=h)
        assert (await c.get("/api/instruments/summary", headers=h)).json()["stuck"]["count"] == 0
        done = await _letter(c, iid, h, "first_request")
        assert (done.status_code, done.json()["detail"]["code"]) == (409, "already_settled")


@pytest.mark.asyncio
async def test_no_refund_clause_means_not_stated_and_the_letter_claims_no_rule():
    tid, iid, h = await _case(rule=False)
    async with client() as c:
        await c.patch(f"/api/tenders/{tid}", json={"bid_stage": "cancelled"}, headers=h)
        item = (await c.get("/api/instruments", headers=h)).json()[0]
        assert (item["status"], item["refund_due_on"], item["refund_rule"]) == ("refund_due", None, None)
        text = _text((await _letter(c, iid, h, "first_request")).content)
    assert "This tender has been cancelled." in text and "The tender document states" not in text


@pytest.mark.asyncio
async def test_a_bank_guarantee_gets_a_return_and_cancel_letter():
    tid, iid, h = await _case(mode="bg", reference_no="BG-77")
    async with client() as c:
        await c.patch(f"/api/tenders/{tid}", json={"bid_stage": "lost"}, headers=h)
        text = _text((await _letter(c, iid, h, "bg_return")).content)
    assert "cancellation to the issuing bank" in text and "BG-77" in text and "Account number" not in text


@pytest.mark.asyncio
async def test_another_company_cannot_see_or_write_letters_for_it():
    _, iid, _ = await _case()
    _, _, other = await company()
    async with client() as c:
        assert (await c.get(f"/api/instruments/{iid}/timeline", headers=auth(other))).status_code == 404
        assert (await _letter(c, iid, auth(other), "first_request")).status_code == 404
    async with db_session() as db:
        assert (await db.execute(select(Instrument.status).where(Instrument.id == uuid.UUID(iid)))).scalar_one() == "active"
