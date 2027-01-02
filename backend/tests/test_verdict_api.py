"""Eligibility endpoints: live matrix, go / no-go, path, what-if, the user's own answer and the pre-bid letter."""
from __future__ import annotations

import io
import json
import uuid
from datetime import datetime

import pytest
from docx import Document
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import db_session
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models import CompanyFact, ComplianceResult, KnowledgeChunk, Tenant, Tender, TenderRequirement, User
from app.services import credits

CR = 1_00_00_000


async def setup(pay=True, facts=(), reqs=None, chunks=(), **tender):
    tenant, user, tid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    closing = datetime(2027, 1, 15, 15, 0)
    reqs = reqs if reqs is not None else [
        dict(category="financial", title="Average annual turnover", numeric_value=5 * CR, page_number=12, clause_ref="3.1",
             exact_snippet="Average annual turnover of Rs. 5 Crore in the last three financial years."),
        dict(category="legal", title="Not blacklisted", page_number=14, clause_ref="3.4",
             exact_snippet="Bidder should not have been blacklisted by any department."),
    ]
    async with db_session() as db:
        db.add(Tenant(id=tenant, name="Sahyadri Infra", credit_balance=100))
        await db.flush()
        db.add(User(id=user, tenant_id=tenant, role="owner", email=f"v_{uuid.uuid4().hex[:8]}@example.in", password_hash=hash_password("Password123!")))
        db.add(Tender(id=tid, tenant_id=tenant, title="Construction of cement concrete road", status="ready", reference_no="PWD/12", authority="PWD Pune",
                      estimated_value_inr=10 * CR, emd_inr=10_00_000, closing_at=closing, summary_jsonb={"procurement_kind": "works", **tender}))
        await db.flush()
        for r in reqs:
            db.add(TenderRequirement(tenant_id=tenant, tender_id=tid, citation_status="verified", **r))
        for i, (page, text) in enumerate(chunks):
            db.add(KnowledgeChunk(tenant_id=tenant, tender_id=tid, chunk_index=i, page_number=page, content=text))
        for f in facts:
            db.add(CompanyFact(tenant_id=tenant, verification_status="verified", **f))
        await db.flush()
        if pay:
            await credits.charge(db, tenant, user, "eligibility", tid)
        await db.commit()
    return tenant, tid, {"Authorization": f"Bearer {create_access_token(user, tenant, 'owner')}"}


def turnover(v, years=(2024, 2025, 2026)):
    return [dict(fact_category="turnover", fact_key=f"turnover_fy{y}", numeric_value=v, json_payload={"year": y}) for y in years]


def client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


@pytest.mark.asyncio
async def test_matrix_shows_decision_path_and_routes():
    _, tid, h = await setup(facts=turnover(3.6 * CR), chunks=[(21, "Joint venture of up to two partners is allowed. The lead partner shall hold 51%.")],
                            pre_bid_meeting_date="2099-01-10", tender_fee_inr=5000)
    async with client() as c:
        await c.post(f"/api/compliance/{tid}/check", headers=h)
        m = (await c.get(f"/api/compliance/{tid}", headers=h)).json()
    assert m["eligibility_verdict"] == "NOT_ELIGIBLE" and m["needs_recheck"] is False
    d = m["decision"]
    assert (d["failed_count"], d["open_count"]) == (1, 1)
    assert d["money"]["emd_inr"] == 10_00_000 and d["money"]["tender_fee_inr"] == 5000
    first = m["path"][0]
    assert first["shortfall"]["amount_inr"] == int(1.4 * CR) and "₹1.4 Cr" in first["shortfall"]["text"]
    assert first["citation"]["page"] == 12 and first["routes"] == ["jv", "prebid"]
    jv = next(r for r in m["routes"] if r["key"] == "jv")
    assert jv["available"] == "yes" and jv["page"] == 21


@pytest.mark.asyncio
async def test_page_follows_the_papers_without_a_recheck():
    tenant, tid, h = await setup(facts=turnover(3 * CR))
    async with client() as c:
        await c.post(f"/api/compliance/{tid}/check", headers=h)
        async with db_session() as db:
            for f in (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == tenant))).scalars():
                f.numeric_value = 6 * CR
            await db.commit()
        m = (await c.get(f"/api/compliance/{tid}", headers=h)).json()
    assert m["items"][0]["status"] == "COMPLIANT" and m["needs_recheck"] is True


@pytest.mark.asyncio
async def test_own_answer_settles_only_what_a_person_must_settle():
    _, tid, h = await setup(facts=turnover(6 * CR))
    async with client() as c:
        await c.post(f"/api/compliance/{tid}/check", headers=h)
        m = (await c.get(f"/api/compliance/{tid}", headers=h)).json()
        assert m["eligibility_verdict"] == "CONDITIONALLY_ELIGIBLE"
        turn, black = (next(i for i in m["items"] if k in i["requirement"]["title"]) for k in ("turnover", "blacklisted"))
        url = f"/api/compliance/{tid}/requirements/{{}}/confirm"
        assert (await c.post(url.format(turn["requirement_id"]), json={"answer": "meets"}, headers=h)).status_code == 409
        m = (await c.post(url.format(black["requirement_id"]), json={"answer": "meets"}, headers=h)).json()
        assert m["eligibility_verdict"] == "ELIGIBLE" and m["decision"]["self_confirmed_count"] == 1
        m = (await c.post(url.format(black["requirement_id"]), json={"answer": "does_not_meet"}, headers=h)).json()
        assert m["eligibility_verdict"] == "NOT_ELIGIBLE"
        m = (await c.post(url.format(black["requirement_id"]), json={"answer": "clear"}, headers=h)).json()
        assert m["eligibility_verdict"] == "CONDITIONALLY_ELIGIBLE"


@pytest.mark.asyncio
async def test_what_if_saves_nothing_and_is_locked_until_paid():
    _, tid, h = await setup(pay=False)
    async with client() as c:
        locked = await c.post(f"/api/compliance/{tid}/what-if", json={"average_turnover_inr": CR}, headers=h)
    assert locked.status_code == 402 and locked.json()["detail"]["code"] == "stage_locked"

    tenant, tid, h = await setup(facts=turnover(3 * CR), chunks=[(9, "Joint venture is not allowed in this tender.")])
    async with client() as c:
        await c.post(f"/api/compliance/{tid}/check", headers=h)
        before = (await c.get(f"/api/compliance/{tid}", headers=h)).json()
        up = (await c.post(f"/api/compliance/{tid}/what-if", json={"average_turnover_inr": 5 * CR}, headers=h)).json()
        jv = (await c.post(f"/api/compliance/{tid}/what-if", json={"partner_turnover_inr": 9 * CR}, headers=h)).json()
        after = (await c.get(f"/api/compliance/{tid}", headers=h)).json()
        assert (await c.post(f"/api/compliance/{tid}/what-if", json={"average_turnover_inr": -1}, headers=h)).status_code == 422
    assert up["verdict_now"] == "NOT_ELIGIBLE" and up["verdict"] == "CONDITIONALLY_ELIGIBLE"
    assert [(x["before"], x["after"]) for x in up["changed"]] == [("NON_COMPLIANT", "COMPLIANT")]
    assert jv["verdict"] == "NOT_ELIGIBLE" and "does not allow a joint venture" in jv["notes"][0]
    assert before == after
    async with db_session() as db:
        assert (await db.get(Tenant, tenant)).credit_balance == 75       # the stage only; what-if is free


@pytest.mark.asyncio
async def test_joint_venture_what_if_is_never_plain_eligible():
    _, tid, h = await setup(facts=turnover(3 * CR), reqs=[dict(category="financial", title="Average annual turnover", numeric_value=5 * CR,
                            exact_snippet="Average annual turnover of Rs. 5 Crore in the last three financial years.")],
                            chunks=[(9, "Joint venture of two partners is permitted.")])
    async with client() as c:
        r = (await c.post(f"/api/compliance/{tid}/what-if", json={"partner_turnover_inr": 9 * CR}, headers=h)).json()
    assert r["verdict"] == "CONDITIONALLY_ELIGIBLE" and r["still_open"] == []


@pytest.mark.asyncio
async def test_pre_bid_letter_never_reveals_the_bidder():
    tenant, tid, h = await setup(facts=turnover(3.6 * CR))
    async with client() as c:
        await c.post(f"/api/compliance/{tid}/check", headers=h)
        # A draft stored by an older version, with the shortfall in it, must not reach the letter either.
        async with db_session() as db:
            for r in (await db.execute(select(ComplianceResult).where(ComplianceResult.tender_id == tid))).scalars():
                r.pre_bid_query_draft = json.dumps({"clause_ref": "x", "existing_provision": "y", "requested_relaxation": "z",
                                                    "justification": "Our turnover is only Rs 3.6 Crore"})
            await db.commit()
        q = (await c.get(f"/api/compliance/{tid}/pre-bid-queries", headers=h)).json()
        res = await c.get(f"/api/compliance/{tid}/pre-bid-queries/export", headers=h)
    assert q["total_queries"] == 1       # the blacklisting declaration is not something to ask about
    doc = Document(io.BytesIO(res.content))
    text = "\n".join([p.text for p in doc.paragraphs] + [cell.text for t in doc.tables for row in t.rows for cell in row.cells])
    assert [c.text for c in doc.tables[0].rows[0].cells] == ["Sl.", "Clause and page", "Existing provision", "Query"]
    assert "3.1" in text and "Page 12" in text and "Rs. 5 Crore" in text
    for leak in ("3.6", "1.4", "short", "our turnover", "we do not", "blacklist", "{"):
        assert leak not in text.lower(), leak


@pytest.mark.asyncio
async def test_unread_pages_hold_back_eligible():
    _, tid, h = await setup(facts=turnover(6 * CR), reqs=[dict(category="financial", title="Average annual turnover", numeric_value=5 * CR,
                            exact_snippet="Average annual turnover of Rs. 5 Crore in the last three financial years.")],
                            read_coverage={"pages_total": 40, "pages_read": 37, "pages_scanned": 0, "pages_unreadable": 3})
    async with client() as c:
        m = (await c.get(f"/api/compliance/{tid}", headers=h)).json()
    assert m["eligibility_verdict"] == "CONDITIONALLY_ELIGIBLE"
    assert m["decision"]["confidence"]["level"] == "low" and "3 pages" in m["decision"]["reasons"][0]["text"]


async def _saved(tid):
    async with db_session() as db:
        return (await db.get(Tender, tid)).summary_jsonb


async def _raise_turnover(tenant):
    async with db_session() as db:
        for f in (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == tenant))).scalars():
            f.numeric_value = 6 * CR
        await db.commit()


@pytest.mark.asyncio
async def test_opening_the_tender_saves_a_verdict_that_went_stale():
    tenant, tid, h = await setup(facts=turnover(3 * CR))
    async with client() as c:
        await c.post(f"/api/compliance/{tid}/check", headers=h)
        await _raise_turnover(tenant)
        t = (await c.get(f"/api/tenders/{tid}", headers=h)).json()
        assert "CONDITIONALLY_ELIGIBLE" in json.dumps(t)  # what the header stamp shows
        assert (await _saved(tid))["eligibility_verdict"] == "CONDITIONALLY_ELIGIBLE"
        assert (await c.get(f"/api/compliance/{tid}", headers=h)).json()["needs_recheck"] is False


@pytest.mark.asyncio
async def test_a_verdict_is_not_rewritten_after_the_bid_was_sent():
    """"Was our verdict right?" is asked about what we said then."""
    tenant, tid, h = await setup(facts=turnover(3 * CR))
    async with client() as c:
        await c.post(f"/api/compliance/{tid}/check", headers=h)
        async with db_session() as db:
            (await db.get(Tender, tid)).bid_stage = "submitted"
            await db.commit()
        await _raise_turnover(tenant)
        assert (await c.get(f"/api/tenders/{tid}", headers=h)).status_code == 200
    assert (await _saved(tid))["eligibility_verdict"] == "NOT_ELIGIBLE"


@pytest.mark.asyncio
async def test_nothing_is_worked_out_for_a_check_that_was_not_paid():
    _, tid, h = await setup(pay=False, facts=turnover(6 * CR))
    async with client() as c:
        assert (await c.get(f"/api/tenders/{tid}", headers=h)).status_code == 200
    assert "eligibility_verdict" not in await _saved(tid)


@pytest.mark.asyncio
async def test_nightly_refresh_saves_open_tenders(monkeypatch):
    from app.services import eligibility
    tenant, tid, h = await setup(facts=turnover(3 * CR))
    async with client() as c:
        await c.post(f"/api/compliance/{tid}/check", headers=h)
    await _raise_turnover(tenant)
    assert await eligibility.refresh_open_verdicts() >= 1
    assert (await _saved(tid))["eligibility_verdict"] == "CONDITIONALLY_ELIGIBLE"


def test_a_changed_rule_changes_the_engine_version(monkeypatch, tmp_path):
    """Every module that decides a verdict is part of the version, so a rule change is never missed."""
    import re
    import shutil
    from pathlib import Path

    from app.services import verdict
    for f in Path(verdict.__file__).parent.glob("*.py"):
        shutil.copy(f, tmp_path / f.name)
    monkeypatch.setattr(verdict, "__file__", str(tmp_path / "verdict.py"))
    assert verdict._engine_version() == verdict.ENGINE_VERSION
    used, todo = set(), ["verdict"]
    while todo:  # what the rules import from each other, at the top of each file
        path = tmp_path / f"{todo.pop()}.py"
        if path.stem in used or not path.exists():
            continue
        used.add(path.stem)
        source = path.read_text()
        todo += re.findall(r"^from app\.services\.(\w+) import", source, re.M)
        for names in re.findall(r"^from app\.services import (.+)$", source, re.M):
            todo += [n.split(" as ")[0].strip() for n in names.split(",")]
    assert {"requirement_rules", "rule_money", "rule_similar_work", "clause_residue", "work_size"} <= used
    for name in used:
        path = tmp_path / f"{name}.py"
        before = path.read_bytes()
        path.write_bytes(before + b"\n# changed\n")
        assert verdict._engine_version() != verdict.ENGINE_VERSION, name
        path.write_bytes(before)
