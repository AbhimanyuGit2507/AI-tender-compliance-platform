"""A pack gives a number of tender alert searches; each run is written down.

Revision ID: 0022_alert_uses
Revises: 0021_alert_matches
"""
from alembic import op

revision = "0022_alert_uses"
down_revision = "0021_alert_matches"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TABLE IF NOT EXISTS alert_uses (id UUID PRIMARY KEY, tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE, "
               "searches INTEGER NOT NULL, created_at TIMESTAMP NOT NULL DEFAULT now())")
    op.execute("CREATE INDEX IF NOT EXISTS ix_alert_uses_tenant ON alert_uses (tenant_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS alert_uses")
