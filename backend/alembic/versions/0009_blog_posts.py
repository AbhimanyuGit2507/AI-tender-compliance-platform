"""blog_posts: public blog articles authored and published from the Admin panel. Idempotent.

Revision ID: 0009_blog_posts
Revises: 0008_stored_files
"""
from alembic import op

revision = "0009_blog_posts"
down_revision = "0008_stored_files"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS blog_posts (
            id                UUID PRIMARY KEY,
            slug              VARCHAR(180) NOT NULL UNIQUE,
            title             VARCHAR(255) NOT NULL,
            excerpt           TEXT NULL,
            content           TEXT NOT NULL,
            category          VARCHAR(64) NOT NULL DEFAULT 'Tender Guides',
            cover_image_url   VARCHAR(512) NULL,
            author_name       VARCHAR(120) NOT NULL DEFAULT 'BidBharo Team',
            read_time_minutes INTEGER NOT NULL DEFAULT 3,
            status            VARCHAR(16) NOT NULL DEFAULT 'draft'
                              CHECK (status IN ('draft', 'published')),
            published_at      TIMESTAMP NULL,
            created_by        UUID NULL REFERENCES users(id) ON DELETE SET NULL,
            created_at        TIMESTAMP NOT NULL DEFAULT now(),
            updated_at        TIMESTAMP NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_blog_posts_status_published ON blog_posts (status, published_at)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS blog_posts")

