"""stored_files: uploaded and cached tender files kept in Postgres (they survive restarts). Idempotent.

Revision ID: 0008_stored_files
Revises: 0007_feed_tenders
"""
from alembic import op

revision = "0008_stored_files"
down_revision = "0007_feed_tenders"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TABLE IF NOT EXISTS stored_files (key VARCHAR(512) PRIMARY KEY, data BYTEA NOT NULL, "
               "content_type VARCHAR(128) NOT NULL DEFAULT 'application/octet-stream', size_bytes INTEGER NOT NULL, "
               "created_at TIMESTAMP NOT NULL DEFAULT now())")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS stored_files")
