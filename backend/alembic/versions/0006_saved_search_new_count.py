"""saved_searches.new_count: matches found by the last digest, served as the "N new" badge. Idempotent.

Revision ID: 0006_saved_search_new_count
Revises: 0005_ledger_integrity
"""
from alembic import op

revision = "0006_saved_search_new_count"
down_revision = "0005_ledger_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE saved_searches ADD COLUMN IF NOT EXISTS new_count INTEGER NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE saved_searches DROP COLUMN IF EXISTS new_count")
