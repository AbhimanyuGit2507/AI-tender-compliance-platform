"""feed_tenders: live tender detail cached and shared by all tenants. Idempotent.

Revision ID: 0007_feed_tenders
Revises: 0006_saved_search_new_count
"""
from alembic import op

revision = "0007_feed_tenders"
down_revision = "0006_saved_search_new_count"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TABLE IF NOT EXISTS feed_tenders (irn VARCHAR(40) PRIMARY KEY, payload JSONB NOT NULL, "
               "fetched_at TIMESTAMP NOT NULL DEFAULT now())")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS feed_tenders")
