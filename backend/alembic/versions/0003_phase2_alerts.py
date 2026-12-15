"""Phase 2: saved searches (daily digest), EMD/BG instruments ledger, in-app notifications.

Idempotent (IF NOT EXISTS): a pre-Alembic database is adopted with create_all before `upgrade head`,
which may already have built these tables.

Revision ID: 0003_phase2_alerts
Revises: 0002_jobs_token_version
"""
from alembic import op

revision = "0003_phase2_alerts"
down_revision = "0002_jobs_token_version"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS saved_searches (
            id UUID PRIMARY KEY,
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name VARCHAR(80) NOT NULL,
            filters JSONB NOT NULL DEFAULT '{}'::jsonb,
            email_digest BOOLEAN NOT NULL DEFAULT true,
            last_run_at TIMESTAMP WITHOUT TIME ZONE NULL,
            seen_irns JSONB NOT NULL DEFAULT '[]'::jsonb,
            created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT now(),
            updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_saved_searches_tenant ON saved_searches (tenant_id)")

    op.execute("""
        CREATE TABLE IF NOT EXISTS instruments (
            id UUID PRIMARY KEY,
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            tender_id UUID NULL REFERENCES tenders(id) ON DELETE SET NULL,
            kind VARCHAR(8) NOT NULL,
            mode VARCHAR(8) NOT NULL,
            amount_inr NUMERIC(14, 2) NOT NULL,
            reference_no VARCHAR(128) NULL,
            bank VARCHAR(128) NULL,
            issued_on DATE NULL,
            expires_on DATE NULL,
            status VARCHAR(16) NOT NULL DEFAULT 'active',
            status_changed_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT now(),
            notes TEXT NULL,
            created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT now(),
            updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT now(),
            CONSTRAINT ck_instruments_kind CHECK (kind IN ('emd','bg','pbg','bsd')),
            CONSTRAINT ck_instruments_mode CHECK (mode IN ('online','dd','bg','fdr','exempt')),
            CONSTRAINT ck_instruments_status CHECK (status IN ('active','refund_due','refunded','forfeited','released')),
            CONSTRAINT ck_instruments_amount CHECK (amount_inr >= 0)
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_instruments_tenant_status ON instruments (tenant_id, status)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_instruments_tender ON instruments (tender_id)")

    op.execute("""
        CREATE TABLE IF NOT EXISTS notifications (
            id UUID PRIMARY KEY,
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            user_id UUID NULL REFERENCES users(id) ON DELETE CASCADE,
            kind VARCHAR(32) NOT NULL,
            title VARCHAR(255) NOT NULL,
            body TEXT NOT NULL,
            link VARCHAR(255) NOT NULL,
            dedupe_key VARCHAR(255) NOT NULL,
            read_at TIMESTAMP WITHOUT TIME ZONE NULL,
            created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT now(),
            CONSTRAINT uq_notifications_tenant_dedupe UNIQUE (tenant_id, dedupe_key)
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_notifications_tenant_created ON notifications (tenant_id, created_at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS notifications")
    op.execute("DROP TABLE IF EXISTS instruments")
    op.execute("DROP TABLE IF EXISTS saved_searches")
