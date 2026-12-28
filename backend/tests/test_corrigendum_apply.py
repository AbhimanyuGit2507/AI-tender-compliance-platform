"""An accepted corrigendum change reaches the tender's dates and amounts, its conditions, the bid file and the verdict."""
from __future__ import annotations

import json
import uuid
from datetime import datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import db_session
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models import (
    CompanyFact,
    CorrigendumChange,
    CreditLedgerEntry,
    GeneratedDocument,
    KnowledgeChunk,
    Notification,
    Tenant,
    Tender,
    TenderDocument,
    TenderRequirement,
    User,
)
from app.services import corrigendum_apply as ca
from app.services import credits as credits_svc
from app.services.corrigendum_detector import detect_corrigendum_changes
from app.services.llm_router import LLMResponse, LLMRouter

TURNOVER_OLD = "Average annual turnover of last three financial years shall be at least Rs. 5 crore."
TURNOVER_NEW = "Average annual turnover of last three financial years shall be at least Rs. 2 crore."
TEXT = ("CORRIGENDUM No. 1\nThe last date of bid submission is extended to 15-12-2030 15:00 hrs\n"
        "Earnest Money Deposit shall be read as Rs. 4,50,000\n" + TURNOVER_NEW)


async def setup(monkeypatch, changes, *, paid=True, text=TEXT):
    async def complete(self, tier, messages, **kw):
        return LLMResponse(content=json.dumps({"changes": changes}), model_id="fake", tier=tier, input_tokens=1, output_tokens=1, latency_ms=1,
                           cost_inr=0.0)
    monkeypatch.setattr(LLMRouter, "complete", complete)
    tenant, user, tid, doc, nit = (uuid.uuid4() for _ in range(5))
    async with db_session() as db:
        db.add(Tenant(id=tenant, name="Corr Infra", credit_balance=100))
        await db.flush()
        db.add(User(id=user, tenant_id=tenant, role="owner", email=f"c_{uuid.uuid4().hex[:8]}@example.in", password_hash=hash_password("Password123!")))
        db.add(Tender(id=tid, tenant_id=tenant, title="Road work", status="ready", closing_at=datetime(2030, 11, 30, 15, 0), emd_inr=900000,
                      estimated_value_inr=45000000, summary_jsonb={}))
        await db.flush()
        for d, cat in ((nit, "nit"), (doc, "corrigendum")):
            db.add(TenderDocument(id=d, tenant_id=tenant, tender_id=tid, filename=f"{cat}.pdf", storage_key=f"x/{d}", doc_category=cat))
        await db.flush()
        req = TenderRequirement(id=uuid.uuid4(), tenant_id=tenant, tender_id=tid, category="financial", title="Average annual turnover",
                                exact_snippet=TURNOVER_OLD, is_mandatory=True, clause_ref="4.2", page_number=3, citation_status="verified",
                                source_doc_id=nit)
        db.add(req)
        db.add(KnowledgeChunk(tenant_id=tenant, tender_id=tid, doc_id=nit, chunk_index=0, page_number=3, clause_ref="4.2", content="Eligibility\n" + TURNOVER_OLD))
        # The same words under another clause number, and a second clause in the same piece of text
        db.add(KnowledgeChunk(tenant_id=tenant, tender_id=tid, doc_id=nit, chunk_index=1, page_number=9, clause_ref="14.2", content=TURNOVER_OLD))
        db.add(KnowledgeChunk(tenant_id=tenant, tender_id=tid, doc_id=nit, chunk_index=2, page_number=4, clause_ref="4.2(b)",
                              content=TURNOVER_OLD + "\n4.3 Joint venture is not allowed for this work under any condition."))
        db.add(KnowledgeChunk(tenant_id=tenant, tender_id=tid, doc_id=doc, chunk_index=0, page_number=1, content=text))
        for y in (2028, 2029, 2030):
            db.add(CompanyFact(tenant_id=tenant, fact_category="financial", fact_key=f"turnover_fy{y}", numeric_value=30000000, source_type="manual",
                               verification_status="verified", json_payload={"year": y}))
        if paid:
            await credits_svc.charge(db, tenant, user, "eligibility", tid)
        await db.commit()
        rid = req.id
    async with db_session() as db:
        n = await detect_corrigendum_changes(db, tenant, tid, doc, text)
        await db.commit()
    return tenant, {"Authorization": f"Bearer {create_access_token(user, tenant, 'owner')}"}, tid, doc, rid, n


def change(name, text, idx=None):
    return {"field_name": name, "original_text": "", "updated_text": text, "impact_type": "major", "impact_summary": "x", "requirement_index": idx}


ALL = [change("Bid submission end date", "The last date of bid submission is extended to 15-12-2030 15:00 hrs"),
       change("EMD", "Earnest Money Deposit shall be read as Rs. 4,50,000"), change("Turnover", TURNOVER_NEW, 0)]


def client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


@pytest.mark.asyncio
async def test_accepting_updates_values_conditions_bid_file_and_verdict_for_free(monkeypatch):
    tenant, h, tid, doc, rid, n = await setup(monkeypatch, ALL)
    assert n == 3
    async with db_session() as db:
        db.add(GeneratedDocument(tenant_id=tenant, tender_id=tid, doc_type="all", status="ready"))
        await db.commit()
        spent = len((await db.execute(select(CreditLedgerEntry).where(CreditLedgerEntry.tenant_id == tenant))).scalars().all())
    async with client() as c:
        rows = (await c.get(f"/api/corrigendum/{tid}", headers=h)).json()
        by = {r["field_name"]: r for r in rows}
        assert by["EMD"]["old_display"] == "₹9 lakh" and by["EMD"]["new_display"] == "₹4.5 lakh" and by["EMD"]["page_number"] == 1
        assert by["Bid submission end date"]["new_display"] == "15 Dec 2030, 15:00"
        assert by["Turnover"]["target_req_id"] == str(rid)
        before = (await c.get(f"/api/compliance/{tid}", headers=h)).json()
        assert before["eligibility_verdict"] != "ELIGIBLE"
        res = await c.post(f"/api/corrigendum/{tid}/apply", headers=h, json={"change_ids": [r["id"] for r in rows]})
        assert res.status_code == 200, res.text
        out = res.json()
        assert out["applied"] == 3 and out["bid_file_stale"] and out["superseded_requirements"] == 1 and out["superseded_chunks"] == 2
        after = (await c.get(f"/api/compliance/{tid}", headers=h)).json()
        again = await c.post(f"/api/corrigendum/{tid}/apply", headers=h, json={"change_ids": [rows[0]["id"]]})
        assert again.status_code == 409
    [row] = [i for i in after["items"] if i["requirement"]["title"] == "Average annual turnover"]
    assert row["status"] == "COMPLIANT" and row["requirement"]["exact_snippet"] == TURNOVER_NEW
    async with db_session() as db:
        t = await db.get(Tender, tid)
        assert t.closing_at == datetime(2030, 12, 15, 15, 0) and float(t.emd_inr) == 450000
        assert t.summary_jsonb["citations"]["emd"]["page_number"] == 1 and t.summary_jsonb["corrigendum_values"]["emd_inr"]["old"] == 900000
        assert t.summary_jsonb["bid_file_stale"]["since"]
        live = (await db.execute(select(KnowledgeChunk).where(
            KnowledgeChunk.tender_id == tid, KnowledgeChunk.doc_id != doc, KnowledgeChunk.is_superseded.is_(False)))).scalars().all()
        assert sorted((k.clause_ref, "Joint venture is not allowed" in k.content, TURNOVER_OLD in k.content) for k in live) == [
            ("14.2", False, True), ("4.2(b)", True, False)]
        old = await db.get(TenderRequirement, rid)
        assert old.is_superseded and old.superseded_by_id
        notes = (await db.execute(select(Notification).where(Notification.tenant_id == tenant))).scalars().all()
        assert {x.dedupe_key.split(":")[0] for x in notes} == {"corr-found", "corr-applied"}
        assert len((await db.execute(select(CreditLedgerEntry).where(CreditLedgerEntry.tenant_id == tenant))).scalars().all()) == spent


@pytest.mark.asyncio
async def test_value_that_cannot_be_read_is_asked_and_nothing_is_half_applied(monkeypatch):
    text = "CORRIGENDUM\nLast date of bid submission is changed to 10-12-2030 or 12-12-2030 as notified on the portal"
    _, h, tid, *_ = await setup(monkeypatch, [change("Last date", text.split("\n")[1])], text=text)
    async with client() as c:
        [r] = (await c.get(f"/api/corrigendum/{tid}", headers=h)).json()
        assert r["needs_value"] and r["new_display"] is None
        assert (await c.post(f"/api/corrigendum/{tid}/apply", headers=h, json={"change_ids": [r["id"]]})).status_code == 422
        async with db_session() as db:
            assert (await db.get(Tender, tid)).closing_at == datetime(2030, 11, 30, 15, 0)
        ok = await c.post(f"/api/corrigendum/{tid}/apply", headers=h, json={"change_ids": [r["id"]], "values": {r["id"]: "2030-12-12T17:00"}})
        assert ok.status_code == 200
    async with db_session() as db:
        assert (await db.get(Tender, tid)).closing_at == datetime(2030, 12, 12, 17, 0)


@pytest.mark.asyncio
async def test_a_number_the_corrigendum_does_not_have_is_dropped(monkeypatch):
    """The file says 15-12, not 25-12. The invented line goes; what the file does say is found by rule."""
    _, h, tid, *_ = await setup(monkeypatch, [change("Bid submission end date", "The last date of bid submission is extended to 25-12-2030 15:00 hrs")])
    async with client() as c:
        rows = (await c.get(f"/api/corrigendum/{tid}", headers=h)).json()
    assert sorted(r["new_value_jsonb"] for r in rows if r["field_key"] == "closing_at") == ["2030-12-15T15:00"] and not any("25-12" in r["updated_text"] for r in rows)


@pytest.mark.asyncio
async def test_dismissing_keeps_the_tender_and_reading_again_keeps_the_decision(monkeypatch):
    tenant, h, tid, doc, rid, _ = await setup(monkeypatch, ALL)
    async with client() as c:
        rows = (await c.get(f"/api/corrigendum/{tid}", headers=h)).json()
        assert (await c.post(f"/api/corrigendum/{tid}/apply", headers=h, json={"dismiss": [r["id"] for r in rows]})).json()["dismissed"] == 3
    async with db_session() as db:
        assert float((await db.get(Tender, tid)).emd_inr) == 900000 and not (await db.get(TenderRequirement, rid)).is_superseded
        assert await detect_corrigendum_changes(db, tenant, tid, doc, TEXT) == 0
        await db.commit()
        assert {s for s in (await db.execute(select(CorrigendumChange.status).where(CorrigendumChange.tender_id == tid))).scalars()} == {"dismissed"}


@pytest.mark.asyncio
async def test_other_company_cannot_apply_and_unpaid_check_is_not_run(monkeypatch):
    _, _, tid, *_ = await setup(monkeypatch, ALL, paid=False)
    _, other, *_ = await setup(monkeypatch, [])
    async with client() as c:
        assert (await c.post(f"/api/corrigendum/{tid}/apply", headers=other, json={"change_ids": [str(uuid.uuid4())]})).status_code == 404
    async with db_session() as db:
        assert "eligibility_verdict" not in ((await db.get(Tender, tid)).summary_jsonb or {})


@pytest.mark.parametrize("text,gone", [
    ("Clause 4.5 regarding JV experience stands deleted", True), ("Clause 4.5 is deleted and replaced with ISO 9001 certificate", False),
    ("Clause 4.5 is deleted. Turnover of Rs. 5 crore is needed", False), ("Clause 4.5 is revised", False),
])
def test_deletion_needs_nothing_in_its_place(text, gone):
    assert ca.is_deletion(text) is gone


@pytest.mark.parametrize("name,text,old,key,new", [
    ("Pre-bid meeting date", "Pre-bid meeting will be held on 05/12/2030", None, "pre_bid_meeting_date", "2030-12-05"),
    ("Pre-bid meeting", "Pre-bid meeting is shifted to 05/12/2030 at 11:30 hrs", "01 Dec 2030, 15:00", "pre_bid_meeting_date", "2030-12-05T11:30"),
    ("Pre-bid meeting", "Pre-bid meeting is shifted to 05/12/2030", "01 Dec 2030, 15:00", "pre_bid_meeting_date", "2030-12-05T15:00"),
    ("Pre-bid meeting", "Pre-bid meeting on 01/12/2030 will be at 4 PM instead of 3 PM", "01 Dec 2030, 15:00", "pre_bid_meeting_date", "2030-12-01T16:00"),
    ("Closing date", "Date of submission 10/12/2030 instead of 30/11/2030", "2030-11-30T15:00", "closing_at", "2030-12-10T15:00"),
    ("EMD", "EMD Rs. 9,00,000 is revised to Rs. 4,50,000", 900000, "emd_inr", 450000), ("EMD", "EMD Rs. 1 lakh or Rs. 2 lakh", None, "emd_inr", None),
    ("Completion period", "Time of completion is 18 months", 1.0, "contract_period_years", 1.5), ("Opening date", "Technical bid opening on 10/12/2030", None, "bid_opening_date", "2030-12-10"),
])
def test_field_and_value_are_read_by_rule(name, text, old, key, new):
    f = ca.field_of(name, text)
    assert (f.key if f else None) == key
    if f:
        assert ca.read_value(f, text, old) == new


OLD = "2027-01-15T15:00"


@pytest.mark.parametrize("name,text,old,new", [
    ("Closing date","Last date of submission of bids is extended to 25.01.2027 (3 PM)", OLD, "2027-01-25T15:00"),
    ("Closing date","Bid submission end date: 25.01.2027 1700 hrs", OLD, "2027-01-25T17:00"),
    ("Closing date","Last date of submission of tender revised to 25.01.2027 at 11.30 AM", OLD, "2027-01-25T11:30"),
    ("Closing date","The due date is extended from 15.01.2027 to 29.01.2027", OLD, "2027-01-29T15:00"),
    ("Closing date","The due date is extended from 15.01.2027 15:00 to 29.01.2027 upto 17:00 hrs", OLD, "2027-01-29T17:00"),
    ("Closing date","Last date of submission of bids: 25.01.2027, time half past two in the hours of afternoon", OLD, None),
    ("Closing date","Last date for submission 25.01.2027. Time: 5 o'clock", OLD, None),
    ("Last date","Last date for download of tender documents is 20.01.2027", OLD, None),
    ("Last date","Last date for queries is 20.01.2027", OLD, None),("Last date","Last date of seeking clarification 20.01.2027", OLD, None),
    ("Last date","Last date for hard copy submission 27.01.2027 at 5 PM", OLD, None),("Closing date","Last date of physical submission of EMD is 27.01.2027", OLD, None),
    ("Closing date","Last date of submission of samples is 27.01.2027", OLD, None),("Last date","Last date for payment of tender fee is 27.01.2027", OLD, None),
    ("Closing date","Bids can now be submitted upto 15.01.2027 18:00 hrs", OLD, "2027-01-15T18:00"),
    ("Closing date","निविदा जमा करने की अंतिम तिथि 25.01.2027 सायं 5:30 बजे", OLD, "2027-01-25T17:30"),
    ("Closing date","Last date of submission is 25-Jan-2027 upto 12 noon", OLD, "2027-01-25T12:00"),
    ("Closing date","Original last date of submission 15.01.2027 now extended to 22.01.2027", OLD, "2027-01-22T15:00"),
    ("Closing date","Closing date 22.01.2027 at 15.00 Hrs and opening on 23.01.2027", OLD, None),
    ("EMD","EMD in the form of BG not less than Rs. 5,00,000 and balance in DD",10**6,None),("EMD","EMD is revised to Rs. 8,00,000",10**6,8e5),("EMD","EMD reduced by Rs. 2,00,000",10**6,None),
    ("EMD","EMD shall be Rs. 8,00,000 (2% of estimated cost)",10**6,8e5),("EMD","At least Rs 3 lakh of the EMD by DD",10**6,None),("EMD","EMD Rs. 9,00,000 is revised to Rs. 4,50,000",9e5,450000),
])
def test_a_doubtful_date_or_amount_is_left_to_the_user(name, text, old, new):
    f = ca.field_of(name, text)
    assert (ca.read_value(f, text, old) if f else None) == new


@pytest.mark.parametrize("a,b,same", [
    ("4.2", "Clause 4.2", True), ("4.2", "4.2(b)", True), ("4.2(b)", "4.2", True), ("4.2", "4.2.1", True), ("4.2", "14.2", False), ("4.2", "4.20", False),
    ("4.2(b)", "4.2(c)", False), (None, "4.2", True),
])
def test_clause_numbers_match_whole(a, b, same):
    assert ca.same_clause(a, b) is same


def test_restart_patches_do_not_touch_company_facts():
    """The dev patch list runs on every start, so a one-time data fix there would undo the user's confirmations."""
    from app.core.schema_patches import DEV_SCHEMA_PATCHES, SCHEMA_PATCHES
    assert not [s for s in SCHEMA_PATCHES + DEV_SCHEMA_PATCHES if "UPDATE company_facts" in s]


def test_the_hour_of_a_moved_meeting_is_shown():
    f = ca.BY_KEY["pre_bid_meeting_date"]
    assert ca.show(f, "2030-12-05T11:30") == "05 Dec 2030, 11:30" and ca.show(f, "2030-12-05") == "05 Dec 2030"
    assert ca.clean_value(f, "2030-12-05") == "2030-12-05" and ca.clean_value(f, "2030-12-05T11:30") == "2030-12-05T11:30"
