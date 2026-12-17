"""Billing under crashes: a charge is all-or-nothing, and concurrent duplicates cost once."""
import asyncio
import uuid

import pytest
from sqlalchemy import func, select

from app.core.database import get_session_factory
from app.models import CreditLedgerEntry, Tenant
from app.services import credits

db_session = get_session_factory()


async def _tenant(balance=100) -> uuid.UUID:
    tid = uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tid, name="Crash Infra", credit_balance=balance))
        await db.commit()
    return tid


async def _state(tid):
    async with db_session() as db:
        bal = (await db.get(Tenant, tid)).credit_balance
        rows = (await db.execute(select(func.count()).select_from(CreditLedgerEntry)
                                 .where(CreditLedgerEntry.tenant_id == tid))).scalar_one()
    return bal, rows


@pytest.mark.asyncio
async def test_a_crash_after_the_debit_but_before_commit_charges_nothing():
    tid, tender = await _tenant(), uuid.uuid4()
    with pytest.raises(RuntimeError):
        async with db_session() as db:
            await credits.charge(db, tid, None, "eligibility", tender)
            raise RuntimeError("process killed before commit")
    assert await _state(tid) == (100, 0)


@pytest.mark.asyncio
async def test_the_same_stage_requested_at_once_is_charged_once():
    tid, tender = await _tenant(), uuid.uuid4()

    async def go():
        async with db_session() as db:
            res = await credits.charge(db, tid, None, "eligibility", tender)
            await db.commit()
            return res

    await asyncio.gather(*(go() for _ in range(5)), return_exceptions=True)
    bal, rows = await _state(tid)
    assert bal == 75 and rows == 1


@pytest.mark.asyncio
async def test_a_refund_racing_itself_returns_credits_once():
    tid, tender = await _tenant(), uuid.uuid4()
    async with db_session() as db:
        await credits.charge(db, tid, None, "bid_file", tender)
        await db.commit()

    async def back():
        async with db_session() as db:
            n = await credits.refund(db, tid, tender, "bid_file", "crash")
            await db.commit()
            return n

    got = await asyncio.gather(*(back() for _ in range(4)), return_exceptions=True)
    assert sorted(g for g in got if isinstance(g, int)) .count(60) == 1
    assert (await _state(tid))[0] == 100
