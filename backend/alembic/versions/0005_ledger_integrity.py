"""Ledger integrity: reason/actor columns, repair rows, non-negative wallet, ledger FK, reconciliation runs.
Also carries two small PLAN-4 S0 columns: email_logs.related_id (+ unique receipt index) and
notifications.emailed_at.

Order matters: diverged tenants are repaired (a `ledger_repair` row aligns the ledger with the wallet, which is
what was enforced) BEFORE the CHECK is added. A negative wallet (never expected) is set to 0 first so the CHECK
cannot fail at boot; the repair row then aligns the ledger with 0. The FK is NOT VALID: new rows are checked,
legacy orphans are reported by the nightly reconciliation. Idempotent. Take a pg_dump before running in production.

Revision ID: 0005_ledger_integrity
Revises: 0004_citation_status
"""
from alembic import op

revision = "0005_ledger_integrity"
down_revision = "0004_citation_status"
branch_labels = None
depends_on = None

UPGRADE = [
    "ALTER TABLE credit_ledger_and_ai_runs ADD COLUMN IF NOT EXISTS reason TEXT NULL",
    "ALTER TABLE credit_ledger_and_ai_runs ADD COLUMN IF NOT EXISTS actor_user_id UUID NULL",
    "UPDATE tenants SET credit_balance = 0 WHERE credit_balance < 0",
    """
    INSERT INTO credit_ledger_and_ai_runs (id, tenant_id, operation_type, credits_delta, idempotency_key, reason, created_at)
    SELECT gen_random_uuid(), t.id, 'ledger_repair',
           t.credit_balance - COALESCE(s.total, 0),
           'repair:0005:' || t.id::text,
           'Migration 0005: align ledger with wallet after admin clamp bug', now()
    FROM tenants t
    LEFT JOIN (SELECT tenant_id, SUM(credits_delta) AS total FROM credit_ledger_and_ai_runs GROUP BY tenant_id) s
           ON s.tenant_id = t.id
    WHERE t.credit_balance <> COALESCE(s.total, 0)
    ON CONFLICT (idempotency_key) DO NOTHING
    """,
    """
    DO $$ BEGIN
      ALTER TABLE tenants ADD CONSTRAINT ck_tenants_balance_nonneg CHECK (credit_balance >= 0);
    EXCEPTION WHEN duplicate_object THEN NULL; END $$
    """,
    """
    DO $$ BEGIN
      ALTER TABLE credit_ledger_and_ai_runs
        ADD CONSTRAINT fk_ledger_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(id) ON DELETE RESTRICT NOT VALID;
    EXCEPTION WHEN duplicate_object THEN NULL; END $$
    """,
    """
    CREATE TABLE IF NOT EXISTS ledger_reconciliation_runs (
      id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      started_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
      finished_at     TIMESTAMPTZ NULL,
      tenants_checked INTEGER NOT NULL DEFAULT 0,
      mismatches      INTEGER NOT NULL DEFAULT 0,
      orphan_rows     INTEGER NOT NULL DEFAULT 0,
      details_jsonb   JSONB NOT NULL DEFAULT '[]'::jsonb
    )
    """,
    # PLAN-4 S0 (A8 receipts once, A9 reminder email retry), shipped in 0005 so production matches the models.
    "ALTER TABLE email_logs ADD COLUMN IF NOT EXISTS related_id TEXT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_email_logs_receipt_order ON email_logs (template_type, related_id) "
    "WHERE related_id IS NOT NULL",
    "ALTER TABLE notifications ADD COLUMN IF NOT EXISTS emailed_at TIMESTAMPTZ NULL",
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    # Repair rows stay: they are real history and keep SUM(ledger) == wallet.
    op.execute("ALTER TABLE notifications DROP COLUMN IF EXISTS emailed_at")
    op.execute("DROP INDEX IF EXISTS uq_email_logs_receipt_order")
    op.execute("ALTER TABLE email_logs DROP COLUMN IF EXISTS related_id")
    op.execute("DROP TABLE IF EXISTS ledger_reconciliation_runs")
    op.execute("ALTER TABLE credit_ledger_and_ai_runs DROP CONSTRAINT IF EXISTS fk_ledger_tenant")
    op.execute("ALTER TABLE tenants DROP CONSTRAINT IF EXISTS ck_tenants_balance_nonneg")
    op.execute("ALTER TABLE credit_ledger_and_ai_runs DROP COLUMN IF EXISTS actor_user_id")
    op.execute("ALTER TABLE credit_ledger_and_ai_runs DROP COLUMN IF EXISTS reason")
