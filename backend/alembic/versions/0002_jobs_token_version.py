"""Durable job queue (`jobs`) and users.token_version (server-side logout / token revocation).

Idempotent (IF NOT EXISTS), so it is also a no-op on a dev database that create_all already built.

Revision ID: 0002_jobs_token_version
Revises: 0001_baseline
"""
from alembic import op

revision = "0002_jobs_token_version"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 0")
    op.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            id UUID PRIMARY KEY,
            kind VARCHAR(64) NOT NULL,
            payload JSONB NOT NULL DEFAULT '{}'::jsonb,
            status VARCHAR(16) NOT NULL DEFAULT 'queued',
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 3,
            run_after TIMESTAMPTZ NOT NULL DEFAULT now(),
            locked_at TIMESTAMPTZ NULL,
            locked_by VARCHAR(128) NULL,
            last_error TEXT NULL,
            dedupe_key VARCHAR(255) NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_jobs_kind_dedupe UNIQUE (kind, dedupe_key)
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_jobs_status_run_after ON jobs (status, run_after)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS jobs")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS token_version")
