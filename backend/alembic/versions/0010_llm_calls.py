"""llm_calls: live per-call AI & external API cost telemetry for deep analytics and dynamic budget routing.

Revision ID: 0010_llm_calls
Revises: 0009_blog_posts
"""
from alembic import op

revision = "0010_llm_calls"
down_revision = "0009_blog_posts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS llm_calls (
            id                UUID PRIMARY KEY,
            tenant_id         UUID NULL,
            tender_id         UUID NULL,
            operation_type    VARCHAR(64) NOT NULL DEFAULT 'unknown',
            tier              VARCHAR(24) NOT NULL DEFAULT 'tier1',
            provider          VARCHAR(48) NOT NULL DEFAULT 'unknown',
            model_id          VARCHAR(128) NOT NULL DEFAULT 'unknown',
            input_tokens      INTEGER NOT NULL DEFAULT 0,
            cached_tokens     INTEGER NOT NULL DEFAULT 0,
            output_tokens     INTEGER NOT NULL DEFAULT 0,
            cost_inr          DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            baseline_cost_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            downgraded        BOOLEAN NOT NULL DEFAULT false,
            downgrade_reason  VARCHAR(64) NULL,
            latency_ms        INTEGER NOT NULL DEFAULT 0,
            created_at        TIMESTAMP NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_llm_calls_created_at ON llm_calls (created_at)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_llm_calls_tenant_id ON llm_calls (tenant_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_llm_calls_tender_id ON llm_calls (tender_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_llm_calls_tender_created ON llm_calls (tender_id, created_at)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_llm_calls_op_created ON llm_calls (operation_type, created_at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS llm_calls")

