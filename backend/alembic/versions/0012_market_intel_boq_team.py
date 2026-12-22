"""market_intel_boq_team: market_intel_cache, boq_items.quoted_rate, tender_comments, tender review columns.

Revision ID: 0012_market_intel_boq_team
Revises: 0011_comms_whatsapp_lifecycle
"""
from alembic import op

revision = "0012_market_intel_boq_team"
down_revision = "0011_comms_whatsapp_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE boq_items ADD COLUMN IF NOT EXISTS quoted_rate NUMERIC(18, 4) NULL")
    op.execute("ALTER TABLE tenders ADD COLUMN IF NOT EXISTS assigned_to_user_id UUID NULL")
    op.execute("ALTER TABLE tenders ADD COLUMN IF NOT EXISTS review_status VARCHAR(24) NOT NULL DEFAULT 'draft'")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS market_intel_cache (
            cache_key     VARCHAR(255) PRIMARY KEY,
            payload_jsonb JSONB NOT NULL,
            fetched_at    TIMESTAMP NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_market_intel_cache_fetched_at ON market_intel_cache (fetched_at)")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS tender_comments (
            id          UUID PRIMARY KEY,
            tenant_id   UUID NOT NULL,
            tender_id   UUID NOT NULL REFERENCES tenders(id) ON DELETE CASCADE,
            user_id     UUID NULL REFERENCES users(id) ON DELETE SET NULL,
            author_name VARCHAR(128) NOT NULL DEFAULT 'Team Member',
            clause_ref  VARCHAR(80) NULL,
            body        TEXT NOT NULL,
            created_at  TIMESTAMP NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_tender_comments_tenant_id ON tender_comments (tenant_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_tender_comments_tender_created ON tender_comments (tender_id, created_at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS tender_comments")
    op.execute("DROP TABLE IF EXISTS market_intel_cache")
    op.execute("ALTER TABLE tenders DROP COLUMN IF EXISTS review_status")
    op.execute("ALTER TABLE tenders DROP COLUMN IF EXISTS assigned_to_user_id")
    op.execute("ALTER TABLE boq_items DROP COLUMN IF EXISTS quoted_rate")

