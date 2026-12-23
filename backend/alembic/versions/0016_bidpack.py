"""Bid pack: one pack per tender, the user's final files, and the stored file of a company document.

Revision ID: 0016_bidpack
Revises: 0013_model_index_parity
"""
from alembic import op

revision = "0016_bidpack"
down_revision = "0013_model_index_parity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE IF NOT EXISTS bid_packs (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        tender_id UUID NOT NULL UNIQUE REFERENCES tenders(id) ON DELETE CASCADE,
        sources_jsonb JSONB, answers_jsonb JSONB, options_jsonb JSONB, pricing_jsonb JSONB,
        compiled_at TIMESTAMP,
        created_at TIMESTAMP NOT NULL DEFAULT now(),
        updated_at TIMESTAMP NOT NULL DEFAULT now())""")
    op.execute("""CREATE TABLE IF NOT EXISTS bid_pack_files (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        tender_id UUID NOT NULL REFERENCES tenders(id) ON DELETE CASCADE,
        item_id VARCHAR(80), cover_no INTEGER,
        filename VARCHAR(255) NOT NULL, mime_type VARCHAR(128),
        size_bytes INTEGER NOT NULL, page_count INTEGER,
        storage_key VARCHAR(1024) NOT NULL, text_content TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT now())""")
    op.execute("CREATE INDEX IF NOT EXISTS ix_bid_packs_tenant_id ON bid_packs (tenant_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_bid_pack_files_tenant_id ON bid_pack_files (tenant_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_bid_pack_files_tender_id ON bid_pack_files (tender_id)")
    op.execute("ALTER TABLE company_documents ADD COLUMN IF NOT EXISTS storage_key VARCHAR(1024)")


def downgrade() -> None:
    op.execute("ALTER TABLE company_documents DROP COLUMN IF EXISTS storage_key")
    op.execute("DROP TABLE IF EXISTS bid_pack_files")
    op.execute("DROP TABLE IF EXISTS bid_packs")
