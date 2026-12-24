"""Tenders in Indian languages: the language a tender is read in, clauses in English, and saved translations.

Revision ID: 0019_languages
Revises: 0018_answer_confidence
"""
from alembic import op

revision = "0019_languages"
down_revision = "0018_answer_confidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE tenders ADD COLUMN IF NOT EXISTS language_jsonb JSONB NULL")
    op.execute("ALTER TABLE tender_requirements ADD COLUMN IF NOT EXISTS meaning_en TEXT NULL")
    op.execute("CREATE TABLE IF NOT EXISTS text_translations ("
               "tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE, text_hash VARCHAR(64) NOT NULL, language VARCHAR(12) NOT NULL, "
               "text TEXT NOT NULL, created_at TIMESTAMP NOT NULL DEFAULT now(), PRIMARY KEY (tenant_id, text_hash, language))")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS text_translations")
    op.execute("ALTER TABLE tender_requirements DROP COLUMN IF EXISTS meaning_en")
    op.execute("ALTER TABLE tenders DROP COLUMN IF EXISTS language_jsonb")
