"""Reading: search index for old chunks, versioned read cache, saved Ask conversation.

Revision ID: 0014_reading
Revises: 0013_model_index_parity
"""
from alembic import op

revision = "0014_reading"
down_revision = "0013_model_index_parity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Reads cached before this revision may be partial: they keep is_complete = false and are never reused.
    op.execute("ALTER TABLE parsed_artifacts ADD COLUMN IF NOT EXISTS reader_version VARCHAR(32) NULL")
    op.execute("ALTER TABLE parsed_artifacts ADD COLUMN IF NOT EXISTS is_complete BOOLEAN NOT NULL DEFAULT false")
    op.execute("ALTER TABLE conversations_and_messages ADD COLUMN IF NOT EXISTS language VARCHAR(16) NULL")
    op.execute("ALTER TABLE conversations_and_messages ADD COLUMN IF NOT EXISTS answered BOOLEAN NULL")
    # New chunks get their lexemes from services/search_text.py; 'simple' keeps Hindi words in the old ones.
    op.execute("UPDATE knowledge_chunks SET search_vector = to_tsvector('simple', "
               "coalesce(clause_ref, '') || ' ' || content) WHERE search_vector IS NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE conversations_and_messages DROP COLUMN IF EXISTS answered")
    op.execute("ALTER TABLE conversations_and_messages DROP COLUMN IF EXISTS language")
    op.execute("ALTER TABLE parsed_artifacts DROP COLUMN IF EXISTS is_complete")
    op.execute("ALTER TABLE parsed_artifacts DROP COLUMN IF EXISTS reader_version")
