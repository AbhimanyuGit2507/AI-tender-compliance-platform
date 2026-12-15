"""
BidBharo — Migration 0005_ledger_integrity: non-negative wallet, ledger reason/actor columns, repair rows,
FK (NOT VALID) and the ledger_reconciliation_runs table. Real local Postgres; the migration round trip runs
on a throwaway database.
"""
from __future__ import annotations

import uuid

import pytest
from alembic import command
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.core.database import get_session_factory
from app.core.migrations import alembic_config
from app.models import CreditLedgerEntry, LedgerReconciliationRun, Tenant
from tests.test_migrations import _admin, _scratch_db

db_session = get_session_factory()


async def _tenant(balance: int) -> uuid.UUID:
    tenant_id = uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Ledger Infra", plan_tier="free", credit_balance=balance))
        await db.commit()
    return tenant_id


@pytest.mark.asyncio
async def test_balance_cannot_go_negative():
    tenant_id = await _tenant(5)
    async with db_session() as db:
        with pytest.raises(IntegrityError):
            await db.execute(text("UPDATE tenants SET credit_balance = -1 WHERE id = :id"), {"id": tenant_id})
            await db.commit()


@pytest.mark.asyncio
async def test_ledger_row_accepts_reason_and_actor():
    tenant_id, actor = await _tenant(0), uuid.uuid4()
    async with db_session() as db:
        row = CreditLedgerEntry(tenant_id=tenant_id, operation_type="admin_grant", credits_delta=0,
                                reason="x" * 12, actor_user_id=actor)
        db.add(row)
        await db.commit()
        rid = row.id
    async with db_session() as db:
        back = (await db.execute(select(CreditLedgerEntry).where(CreditLedgerEntry.id == rid))).scalar_one()
    assert (back.reason, back.actor_user_id) == ("x" * 12, actor)


@pytest.mark.asyncio
async def test_ledger_row_for_unknown_tenant_is_rejected():
    async with db_session() as db:
        with pytest.raises(IntegrityError):
            db.add(CreditLedgerEntry(tenant_id=uuid.uuid4(), operation_type="admin_grant", credits_delta=1))
            await db.commit()


@pytest.mark.asyncio
async def test_reconciliation_runs_table_defaults():
    async with db_session() as db:
        run = LedgerReconciliationRun()
        db.add(run)
        await db.commit()
        await db.refresh(run)
        assert (run.tenants_checked, run.mismatches, run.orphan_rows, run.details_jsonb) == (0, 0, 0, [])
        assert run.started_at is not None and run.finished_at is None
        await db.delete(run)
        await db.commit()


def _run(connection, target: str, down: bool = False) -> None:
    cfg = alembic_config()
    cfg.attributes["connection"] = connection
    (command.downgrade if down else command.upgrade)(cfg, target)


@pytest.mark.asyncio
async def test_0005_repairs_before_check_and_round_trips():
    name, engine = await _scratch_db()
    drifted, negative = uuid.uuid4(), uuid.uuid4()
    try:
        async with engine.begin() as conn:
            await conn.run_sync(_run, "0004_citation_status")
            await conn.execute(text("INSERT INTO tenants (id, name, credit_balance) VALUES (:a, 'Drift', 30), "
                                    "(:b, 'Negative', -5)"), {"a": drifted, "b": negative})
            await conn.execute(text(
                "INSERT INTO credit_ledger_and_ai_runs (id, tenant_id, operation_type, credits_delta, idempotency_key) "
                "VALUES (gen_random_uuid(), :a, 'plan_purchase', 100, 'k1')"), {"a": drifted})

        async def state(conn):
            rows = (await conn.execute(text(
                "SELECT tenant_id, credits_delta, reason FROM credit_ledger_and_ai_runs "
                "WHERE operation_type = 'ledger_repair' ORDER BY credits_delta"))).all()
            sums = dict((await conn.execute(text(
                "SELECT t.id, t.credit_balance - COALESCE(SUM(l.credits_delta), 0) FROM tenants t "
                "LEFT JOIN credit_ledger_and_ai_runs l ON l.tenant_id = t.id GROUP BY t.id"))).all())
            return rows, sums

        async with engine.begin() as conn:
            await conn.run_sync(_run, "0005_ledger_integrity")
            rows, sums = await state(conn)
            assert [(r[0], r[1]) for r in rows] == [(drifted, -70)]
            assert rows[0][2].startswith("Migration 0005")
            assert sums == {drifted: 0, negative: 0}
            assert (await conn.execute(text("SELECT credit_balance FROM tenants WHERE id = :b"),
                                       {"b": negative})).scalar() == 0
            assert (await conn.execute(text(
                "SELECT count(*) FROM pg_constraint WHERE conname IN ('ck_tenants_balance_nonneg', "
                "'fk_ledger_tenant')"))).scalar() == 2

        async with engine.begin() as conn:
            await conn.run_sync(_run, "0004_citation_status", True)
            assert (await conn.execute(text("SELECT to_regclass('ledger_reconciliation_runs')"))).scalar() is None
            assert (await conn.execute(text(
                "SELECT count(*) FROM information_schema.columns WHERE table_name = 'credit_ledger_and_ai_runs' "
                "AND column_name IN ('reason', 'actor_user_id')"))).scalar() == 0
            assert (await conn.execute(text("SELECT count(*) FROM credit_ledger_and_ai_runs "
                                            "WHERE operation_type = 'ledger_repair'"))).scalar() == 1

        async with engine.begin() as conn:
            await conn.run_sync(_run, "0005_ledger_integrity")
            assert (await conn.execute(text("SELECT count(*) FROM credit_ledger_and_ai_runs "
                                            "WHERE operation_type = 'ledger_repair'"))).scalar() == 1
            assert (await conn.execute(text("SELECT to_regclass('ledger_reconciliation_runs') IS NOT NULL"))
                    ).scalar() is True
    finally:
        await engine.dispose()
        await _admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
