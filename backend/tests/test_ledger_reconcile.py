"""
BidBharo — Nightly wallet-vs-ledger reconciliation (report only, never auto-fix), its scheduler entry and the
admin repair endpoint. Real local Postgres. Runs are scoped to this test's tenants (payload tenant_ids) because
the shared test database holds many unrelated tenants.
"""
from __future__ import annotations

import uuid
from datetime import datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select

from app.core.database import get_session_factory
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.models import CreditLedgerEntry, Job, LedgerReconciliationRun, Tenant, User
from app.services import scheduler
from app.services.jobs import JobContext
from app.services.ledger_reconcile import KIND_LEDGER_RECONCILE, run_ledger_reconcile

app = create_app()
db_session = get_session_factory()
CTX = JobContext(id=uuid.uuid4(), kind=KIND_LEDGER_RECONCILE, attempt=1, max_attempts=3)


async def _tenant(balance: int, stray: int = 0) -> uuid.UUID:
    tenant_id = uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Recon Infra", plan_tier="free", credit_balance=balance))
        await db.flush()
        db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type="signup_bonus", credits_delta=balance))
        if stray:
            db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type="stray", credits_delta=stray))
        await db.commit()
    return tenant_id


async def _run(*tenant_ids) -> LedgerReconciliationRun:
    run_id = await run_ledger_reconcile({"tenant_ids": [str(t) for t in tenant_ids]}, CTX)
    async with db_session() as db:
        return await db.get(LedgerReconciliationRun, run_id)


async def _admin_token() -> str:
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Ops", plan_tier="free", credit_balance=0))
        await db.flush()
        db.add(User(id=user_id, tenant_id=tenant_id, role="admin", email=f"adm_{uuid.uuid4().hex[:8]}@example.in",
                    email_verified=True, password_hash=hash_password("Password123!")))
        await db.commit()
    return create_access_token(user_id, tenant_id, "admin")


def _client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
async def test_reconcile_reports_mismatch_without_fixing():
    bad, good = await _tenant(30, stray=-70), await _tenant(10)
    run = await _run(bad, good)
    assert (run.tenants_checked, run.mismatches) == (2, 1)
    assert run.finished_at is not None
    d = run.details_jsonb[0]
    assert (d["tenant_id"], d["balance"], d["ledger_sum"], d["diff"]) == (str(bad), 30, -40, 70)
    async with db_session() as db:
        assert (await db.get(Tenant, bad)).credit_balance == 30
        n = (await db.execute(select(func.count()).select_from(CreditLedgerEntry)
                              .where(CreditLedgerEntry.tenant_id == bad))).scalar_one()
    assert n == 2


@pytest.mark.asyncio
async def test_reconcile_clean_db_reports_zero():
    run = await _run(await _tenant(30), await _tenant(0))
    assert (run.tenants_checked, run.mismatches, run.details_jsonb) == (2, 0, [])
    assert run.orphan_rows >= 0


@pytest.mark.asyncio
async def test_scheduler_enqueues_reconcile_once_per_ist_day():
    day = datetime(2098, 3, 1, tzinfo=scheduler.IST)
    try:
        assert "ledger-reconcile:2098-03-01" not in await scheduler.tick(day.replace(hour=2, minute=0))
        assert "ledger-reconcile:2098-03-01" in await scheduler.tick(day.replace(hour=2, minute=31))
        assert "ledger-reconcile:2098-03-01" not in await scheduler.tick(day.replace(hour=2, minute=32))
        async with db_session() as db:
            rows = (await db.execute(select(Job.kind).where(Job.dedupe_key == "ledger-reconcile:2098-03-01"))).all()
        assert [r.kind for r in rows] == [KIND_LEDGER_RECONCILE]
    finally:
        async with db_session() as db:
            await db.execute(delete(Job).where(Job.dedupe_key.like("%:2098-03-01")))
            await db.commit()


@pytest.mark.asyncio
async def test_admin_reconciliation_endpoints():
    token = await _admin_token()
    await _run(await _tenant(5))
    async with _client() as c:
        last = await c.get("/api/admin/ledger/reconciliation", headers={"Authorization": f"Bearer {token}"})
        queued = await c.post("/api/admin/ledger/reconciliation/run", headers={"Authorization": f"Bearer {token}"})
    assert last.status_code == 200 and last.json()["last_run"]["finished_at"]
    assert queued.status_code == 202
    async with db_session() as db:
        job = await db.get(Job, uuid.UUID(queued.json()["job_id"]))
        assert job.kind == KIND_LEDGER_RECONCILE
        await db.delete(job)
        await db.commit()


@pytest.mark.asyncio
async def test_ledger_repair_aligns_ledger_with_wallet():
    token = await _admin_token()
    bad = await _tenant(30, stray=-70)
    async with _client() as c:
        r = await c.post(f"/api/admin/tenants/{bad}/ledger-repair", headers={"Authorization": f"Bearer {token}"},
                         json={"reason": "Stray row from support script", "expected_diff": 70})
    assert r.status_code == 200, r.text
    assert r.json()["credits_delta"] == 70
    run = await _run(bad)
    assert run.mismatches == 0


@pytest.mark.asyncio
async def test_ledger_repair_refuses_when_diff_changed():
    token = await _admin_token()
    bad = await _tenant(30, stray=-70)
    async with _client() as c:
        r = await c.post(f"/api/admin/tenants/{bad}/ledger-repair", headers={"Authorization": f"Bearer {token}"},
                         json={"reason": "Stray row from support script", "expected_diff": 60})
    assert r.status_code == 409
    assert r.json()["detail"] == {"code": "diff_changed", "diff": 70}
    assert (await _run(bad)).mismatches == 1
