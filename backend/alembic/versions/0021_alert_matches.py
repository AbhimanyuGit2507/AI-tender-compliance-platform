"""Tender alerts keep their last matches, so NEW on WhatsApp can be answered without a paid search.

Revision ID: 0021_alert_matches
Revises: 0020_messages
"""
from alembic import op

revision = "0021_alert_matches"
down_revision = "0020_messages"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE saved_searches ADD COLUMN IF NOT EXISTS last_matches JSONB NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE saved_searches DROP COLUMN IF EXISTS last_matches")
