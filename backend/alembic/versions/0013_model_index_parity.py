"""Bring blog_posts.slug and tender_comments indexes in line with the models.

Revision ID: 0013_model_index_parity
Revises: 0012_market_intel_boq_team
"""
from alembic import op

revision = "0013_model_index_parity"
down_revision = "0012_market_intel_boq_team"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_blog_posts_slug ON blog_posts (slug)")
    op.execute("ALTER TABLE blog_posts DROP CONSTRAINT IF EXISTS blog_posts_slug_key")
    op.execute("CREATE INDEX IF NOT EXISTS ix_tender_comments_tender_id ON tender_comments (tender_id)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_tender_comments_tender_id")
    op.execute("ALTER TABLE blog_posts ADD CONSTRAINT blog_posts_slug_key UNIQUE (slug)")
    op.execute("DROP INDEX IF EXISTS ix_blog_posts_slug")
