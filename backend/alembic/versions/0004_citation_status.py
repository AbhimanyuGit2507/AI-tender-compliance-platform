"""tender_requirements.citation_status: result of the deterministic snippet-on-page check.

verified | relocated | unverified; NULL = legacy row never checked. Idempotent (IF NOT EXISTS).

Revision ID: 0004_citation_status
Revises: 0003_phase2_alerts
"""
from alembic import op

revision = "0004_citation_status"
down_revision = "0003_phase2_alerts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE tender_requirements ADD COLUMN IF NOT EXISTS citation_status VARCHAR(16) NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE tender_requirements DROP COLUMN IF EXISTS citation_status")
