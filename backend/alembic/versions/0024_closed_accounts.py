"""Accounts deleted by their owner: a code made from the email, so the welcome credits are given once.

Revision ID: 0024_closed_accounts
Revises: 0023_lookup_indexes
"""
from alembic import op

revision = "0024_closed_accounts"
down_revision = "0023_lookup_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TABLE IF NOT EXISTS closed_accounts (email_hash VARCHAR(64) PRIMARY KEY, closed_at TIMESTAMP NOT NULL DEFAULT now())")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS closed_accounts")
