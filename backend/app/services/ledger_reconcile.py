"""
BidBharo — Nightly ledger reconciliation (job kind `ledger_reconcile`, scheduled after 02:30 IST).

Compares every wallet (`tenants.credit_balance`) with the sum of its ledger rows and counts ledger rows whose
tenant no longer exists. Report only: it never fixes anything. A mismatch is logged at error level
(`ledger_mismatch`); an admin repairs it on purpose through credits.repair_ledger.
"""
from __future__ import annotations

import uuid
from typing import Any

import structlog
from sqlalchemy import func, text

from app.models import LedgerReconciliationRun

logger = structlog.get_logger(__name__)

KIND_LEDGER_RECONCILE = "ledger_reconcile"

_MISMATCH_SQL = """
SELECT t.id, t.credit_balance, COALESCE(SUM(l.credits_delta), 0) AS ledger_sum
FROM tenants t LEFT JOIN credit_ledger_and_ai_runs l ON l.tenant_id = t.id
{where}
GROUP BY t.id HAVING t.credit_balance <> COALESCE(SUM(l.credits_delta), 0)
ORDER BY t.id
"""


async def run_ledger_reconcile(payload: dict[str, Any], ctx) -> uuid.UUID:
    """Write one ledger_reconciliation_runs row and return its id. payload.tenant_ids limits the check (tests)."""
    from app.services.jobs import _session

    ids = [uuid.UUID(str(t)) for t in (payload or {}).get("tenant_ids") or []]
    where, params = ("WHERE t.id = ANY(:ids)", {"ids": ids}) if ids else ("", {})
    async with _session() as db:
        run = LedgerReconciliationRun(id=uuid.uuid4())
        db.add(run)
        await db.flush()
        rows = (await db.execute(text(_MISMATCH_SQL.format(where=where)), params)).all()
        checked = (await db.execute(text(f"SELECT count(*) FROM tenants t {where}"), params)).scalar_one()
        orphans = (await db.execute(text(
            "SELECT count(*) FROM credit_ledger_and_ai_runs l "
            "WHERE NOT EXISTS (SELECT 1 FROM tenants t WHERE t.id = l.tenant_id)"))).scalar_one()
        run.details_jsonb = [
            {"tenant_id": str(tid), "balance": int(bal), "ledger_sum": int(total), "diff": int(bal) - int(total)}
            for tid, bal, total in rows
        ]
        run.tenants_checked, run.mismatches, run.orphan_rows = int(checked), len(rows), int(orphans)
        run.finished_at = func.now()
        await db.commit()
        run_id = run.id

    if rows or orphans:
        logger.error("ledger_mismatch", run_id=str(run_id), mismatches=len(rows), orphan_rows=int(orphans),
                     sample=[str(r[0]) for r in rows[:10]])
    else:
        logger.info("ledger_reconciled", run_id=str(run_id), tenants_checked=int(checked))
    return run_id
