"""How sure an Ask answer is, kept with the message so that it still says "compare" when the chat is opened again.

Revision ID: 0018_answer_confidence
Revises: 0017_platform
"""
from alembic import op

revision = "0018_answer_confidence"
down_revision = "0017_platform"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE conversations_and_messages ADD COLUMN IF NOT EXISTS confidence VARCHAR(8) NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE conversations_and_messages DROP COLUMN IF EXISTS confidence")
