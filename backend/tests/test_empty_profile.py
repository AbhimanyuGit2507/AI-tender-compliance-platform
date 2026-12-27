"""A paid stage that works from the company's papers asks first when there are none, and charges nothing for the question."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.database import db_session
from app.models import CompanyFact, CreditLedgerEntry, Tenant
from tests.test_verdict_api import CR, client, setup, turnover

GST = dict(fact_category="registration", fact_key="gstin", raw_value="27AAPFU0939F1ZV")


async def wallet(tenant):
    async with db_session() as db:
        spent = [e.operation_type for e in (await db.execute(select(CreditLedgerEntry).where(CreditLedgerEntry.tenant_id == tenant))).scalars()]
        return (await db.get(Tenant, tenant)).credit_balance, spent


@pytest.mark.asyncio
async def test_an_empty_company_is_warned_before_the_check_is_charged():
    tenant, tid, h = await setup(pay=False)
    async with client() as c:
        r = await c.post(f"/api/compliance/{tid}/check", headers=h)
        d = r.json()["detail"]
        assert (r.status_code, d["code"], d["required"]) == (409, "no_company_papers", 25)
        assert d["missing"] == ["turnover", "works", "net_worth"] and "Nothing was charged" in d["message"]
        assert await wallet(tenant) == (100, [])
        assert (await c.post(f"/api/compliance/{tid}/check?without_papers=true", headers=h)).status_code == 200
        assert (await wallet(tenant))[0] == 75
        # paid for by now: checking again never asks and never charges
        assert (await c.post(f"/api/compliance/{tid}/check", headers=h)).status_code == 200
        assert (await wallet(tenant))[0] == 75


@pytest.mark.asyncio
async def test_registration_alone_does_not_settle_eligibility_but_one_figure_does():
    _, tid, h = await setup(pay=False, facts=[GST])
    async with client() as c:
        assert (await c.post(f"/api/compliance/{tid}/check", headers=h)).status_code == 409
        papers = (await c.get("/api/company/papers-for-stages", headers=h)).json()
    assert papers["eligibility"]["ready"] is False and papers["bid_file"]["ready"] is True
    _, tid, h = await setup(pay=False, facts=turnover(3 * CR))
    async with client() as c:
        assert (await c.post(f"/api/compliance/{tid}/check", headers=h)).status_code == 200
        papers = (await c.get("/api/company/papers-for-stages", headers=h)).json()
    assert papers["eligibility"] == {"ready": True, "missing": ["works", "net_worth"], "waiting": []}


@pytest.mark.asyncio
async def test_the_bid_file_asks_too():
    tenant, tid, h = await setup(pay=False)
    async with client() as c:
        r = await c.post(f"/api/generation/{tid}/compile", json={"doc_type": "all"}, headers=h)
    assert (r.status_code, r.json()["detail"]["code"], r.json()["detail"]["required"]) == (409, "no_company_papers", 60)
    assert await wallet(tenant) == (100, [])


@pytest.mark.asyncio
async def test_details_waiting_for_a_yes_are_named_as_waiting():
    tenant, _, h = await setup(pay=False)
    async with db_session() as db:
        db.add(CompanyFact(tenant_id=tenant, fact_category="pending", fact_key="pending:1", verification_status="needs_confirmation",
                           json_payload={"target": {"category": "turnover", "key": "turnover_fy2026", "num": 3 * CR, "payload": {"year": 2026}}}))
        await db.commit()
    async with client() as c:
        papers = (await c.get("/api/company/papers-for-stages", headers=h)).json()["eligibility"]
    assert papers["ready"] is False and papers["missing"] == ["turnover", "works", "net_worth"] and papers["waiting"] == ["turnover"]


@pytest.mark.asyncio
async def test_another_company_cannot_ask_about_this_tender():
    _, tid, _ = await setup(pay=False)
    _, _, other = await setup(pay=False)
    async with client() as c:
        assert (await c.post(f"/api/compliance/{tid}/check?without_papers=true", headers=other)).status_code == 404
