"""Team and client companies, pass entitlements, payment reversals, EMD follow-up, verdict feedback.

Existing people become members of their own company, and annual passes already paid for get their entitlement.

Revision ID: 0017_platform
Revises: 0013_model_index_parity
"""
from alembic import op

revision = "0017_platform"
down_revision = "0013_model_index_parity"
branch_labels = None
depends_on = None

STATEMENTS = [
    "ALTER TABLE tenants ADD COLUMN IF NOT EXISTS allowance_tenant_id UUID NULL "
    "REFERENCES tenants(id) ON DELETE SET NULL",
    "CREATE INDEX IF NOT EXISTS ix_tenants_allowance_tenant_id ON tenants (allowance_tenant_id)",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS weekly_summary_opt_in BOOLEAN NOT NULL DEFAULT true",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_tenant_id UUID NULL",
    "ALTER TABLE instruments ADD COLUMN IF NOT EXISTS refund_due_on DATE NULL",
    "ALTER TABLE instruments ADD COLUMN IF NOT EXISTS refund_rule VARCHAR(500) NULL",
    "ALTER TABLE email_campaigns ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(64) NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS ix_email_campaigns_idempotency_key ON email_campaigns (idempotency_key)",
    "CREATE TABLE IF NOT EXISTS tenant_memberships ("
    "id UUID PRIMARY KEY, user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
    "tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE, role VARCHAR(16) NOT NULL, "
    "created_at TIMESTAMP NOT NULL DEFAULT now(), "
    "CONSTRAINT uq_tenant_memberships_user_tenant UNIQUE (user_id, tenant_id), "
    "CONSTRAINT ck_tenant_memberships_role CHECK (role IN ('owner','admin','member','viewer')))",
    "CREATE INDEX IF NOT EXISTS ix_tenant_memberships_tenant_id ON tenant_memberships (tenant_id)",
    "INSERT INTO tenant_memberships (id, user_id, tenant_id, role) "
    "SELECT gen_random_uuid(), u.id, u.tenant_id, "
    "CASE WHEN u.role IN ('member','viewer') THEN u.role ELSE 'owner' END "
    "FROM users u WHERE NOT u.is_anonymous ON CONFLICT (user_id, tenant_id) DO NOTHING",
    "CREATE TABLE IF NOT EXISTS tenant_invites ("
    "id UUID PRIMARY KEY, tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE, "
    "email VARCHAR(320) NOT NULL, role VARCHAR(16) NOT NULL, token_hash VARCHAR(64) NOT NULL UNIQUE, "
    "invited_by UUID NULL REFERENCES users(id) ON DELETE SET NULL, expires_at TIMESTAMP NOT NULL, "
    "sent_at TIMESTAMP NOT NULL DEFAULT now(), accepted_at TIMESTAMP NULL, revoked_at TIMESTAMP NULL, "
    "created_at TIMESTAMP NOT NULL DEFAULT now(), "
    "CONSTRAINT ck_tenant_invites_role CHECK (role IN ('admin','member','viewer')))",
    "CREATE INDEX IF NOT EXISTS ix_tenant_invites_tenant_id ON tenant_invites (tenant_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_tenant_invites_open ON tenant_invites (tenant_id, email) "
    "WHERE accepted_at IS NULL AND revoked_at IS NULL",
    "CREATE TABLE IF NOT EXISTS tenant_entitlements ("
    "id UUID PRIMARY KEY, tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE, "
    "kind VARCHAR(32) NOT NULL, order_id VARCHAR(128) NOT NULL UNIQUE, starts_at TIMESTAMP NOT NULL, "
    "expires_at TIMESTAMP NOT NULL, revoked_at TIMESTAMP NULL, created_at TIMESTAMP NOT NULL DEFAULT now())",
    "CREATE INDEX IF NOT EXISTS ix_tenant_entitlements_tenant_id ON tenant_entitlements (tenant_id)",
    "INSERT INTO tenant_entitlements (id, tenant_id, kind, order_id, starts_at, expires_at) "
    "SELECT gen_random_uuid(), o.tenant_id, 'unlimited_alerts', o.order_id, o.paid_at, "
    "o.paid_at + make_interval(days => o.validity_days) "
    "FROM payment_orders o JOIN tenants t ON t.id = o.tenant_id "
    "WHERE o.plan_id = 'annual_alerts' AND o.status = 'paid' AND o.paid_at IS NOT NULL "
    "ON CONFLICT (order_id) DO NOTHING",
    "CREATE TABLE IF NOT EXISTS payment_reversals ("
    "id UUID PRIMARY KEY, provider_ref VARCHAR(128) NOT NULL UNIQUE, kind VARCHAR(16) NOT NULL, "
    "payment_id VARCHAR(128) NOT NULL, tenant_id UUID NULL, amount_paise INTEGER NOT NULL, "
    "status VARCHAR(16) NOT NULL, credits_taken INTEGER NOT NULL DEFAULT 0, credits_owed INTEGER NOT NULL DEFAULT 0, "
    "created_at TIMESTAMP NOT NULL DEFAULT now(), updated_at TIMESTAMP NOT NULL DEFAULT now(), "
    "CONSTRAINT ck_payment_reversals_kind CHECK (kind IN ('refund','dispute')), "
    "CONSTRAINT ck_payment_reversals_status CHECK (status IN ('pending','applied','restored')))",
    "CREATE INDEX IF NOT EXISTS ix_payment_reversals_payment_id ON payment_reversals (payment_id)",
    "CREATE INDEX IF NOT EXISTS ix_payment_reversals_tenant_id ON payment_reversals (tenant_id)",
    "CREATE TABLE IF NOT EXISTS webhook_receipts ("
    "provider VARCHAR(32) NOT NULL, event_id VARCHAR(190) NOT NULL, received_at TIMESTAMP NOT NULL DEFAULT now(), "
    "PRIMARY KEY (provider, event_id))",
    "CREATE TABLE IF NOT EXISTS instrument_events ("
    "id UUID PRIMARY KEY, tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE, "
    "instrument_id UUID NOT NULL REFERENCES instruments(id) ON DELETE CASCADE, kind VARCHAR(24) NOT NULL, "
    "detail VARCHAR(64) NOT NULL, user_id UUID NULL REFERENCES users(id) ON DELETE SET NULL, "
    "created_at TIMESTAMP NOT NULL DEFAULT now())",
    "CREATE INDEX IF NOT EXISTS ix_instrument_events_instrument ON instrument_events (instrument_id, created_at)",
    "CREATE TABLE IF NOT EXISTS verdict_feedback ("
    "id UUID PRIMARY KEY, tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE, "
    "tender_id UUID NOT NULL UNIQUE REFERENCES tenders(id) ON DELETE CASCADE, "
    "user_id UUID NULL REFERENCES users(id) ON DELETE SET NULL, was_right BOOLEAN NOT NULL, "
    "reason VARCHAR(1000) NULL, clauses_jsonb JSONB NOT NULL DEFAULT '[]', "
    "created_at TIMESTAMP NOT NULL DEFAULT now(), updated_at TIMESTAMP NOT NULL DEFAULT now())",
    "CREATE INDEX IF NOT EXISTS ix_verdict_feedback_tenant_id ON verdict_feedback (tenant_id)",
]


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for table in ("verdict_feedback", "instrument_events", "webhook_receipts", "payment_reversals", "tenant_entitlements", "tenant_invites", "tenant_memberships"):
        op.execute(f"DROP TABLE IF EXISTS {table}")
    op.execute("DROP INDEX IF EXISTS ix_email_campaigns_idempotency_key")
    op.execute("ALTER TABLE email_campaigns DROP COLUMN IF EXISTS idempotency_key")
    op.execute("ALTER TABLE instruments DROP COLUMN IF EXISTS refund_rule, DROP COLUMN IF EXISTS refund_due_on")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS last_tenant_id, DROP COLUMN IF EXISTS weekly_summary_opt_in")
    op.execute("ALTER TABLE tenants DROP COLUMN IF EXISTS allowance_tenant_id")
