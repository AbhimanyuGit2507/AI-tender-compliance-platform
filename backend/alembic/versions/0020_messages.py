"""Messages: consent record, choices per person, delivery results, alert settings, followed tenders, campaigns.

Marketing needs a clear yes. Accounts from before 15 December 2026 were on by default (newsletter too, which signup has
never switched on since); where the person never made a choice, both are switched off. Those who ticked the box at
signup stay on, and their yes is written to the consent record. Alerts and reminders keep going.

Revision ID: 0020_messages
Revises: 0019_languages
"""
from alembic import op

revision = "0020_messages"
down_revision = "0019_languages"
branch_labels = None
depends_on = None

STATEMENTS = (
    "ALTER TABLE users ALTER COLUMN marketing_opt_in SET DEFAULT false",
    "ALTER TABLE users ALTER COLUMN newsletter_opt_in SET DEFAULT false",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS whatsapp_verified_at TIMESTAMP NULL",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS message_prefs JSONB NOT NULL DEFAULT '{}'",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMP NULL",
    "ALTER TABLE email_logs ADD COLUMN IF NOT EXISTS delivered_at TIMESTAMP NULL",
    "ALTER TABLE email_logs ADD COLUMN IF NOT EXISTS opened_at TIMESTAMP NULL",
    "ALTER TABLE email_logs ADD COLUMN IF NOT EXISTS clicked_at TIMESTAMP NULL",
    "CREATE INDEX IF NOT EXISTS ix_email_logs_message_id ON email_logs (brevo_message_id)",
    "ALTER TABLE saved_searches ADD COLUMN IF NOT EXISTS whatsapp BOOLEAN NOT NULL DEFAULT false",
    "ALTER TABLE saved_searches ADD COLUMN IF NOT EXISTS frequency VARCHAR(8) NOT NULL DEFAULT 'daily'",
    "ALTER TABLE saved_searches ADD COLUMN IF NOT EXISTS last_match_at TIMESTAMP NULL",
    "ALTER TABLE whatsapp_logs ADD COLUMN IF NOT EXISTS delivered_at TIMESTAMP NULL",
    "ALTER TABLE whatsapp_logs ADD COLUMN IF NOT EXISTS read_at TIMESTAMP NULL",
    "CREATE INDEX IF NOT EXISTS ix_whatsapp_logs_message_id ON whatsapp_logs (provider_message_id)",
    "ALTER TABLE email_campaigns ADD COLUMN IF NOT EXISTS channel VARCHAR(12) NOT NULL DEFAULT 'email'",
    "ALTER TABLE email_campaigns ADD COLUMN IF NOT EXISTS badge VARCHAR(40) NOT NULL DEFAULT 'Announcement'",
    "ALTER TABLE email_campaigns ADD COLUMN IF NOT EXISTS cta_label VARCHAR(60) NULL",
    "ALTER TABLE email_campaigns ADD COLUMN IF NOT EXISTS cta_path VARCHAR(300) NULL",
    "ALTER TABLE email_campaigns ADD COLUMN IF NOT EXISTS audience JSONB NOT NULL DEFAULT '{}'",
    "ALTER TABLE email_campaigns ADD COLUMN IF NOT EXISTS holdout_pct INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE email_campaigns ADD COLUMN IF NOT EXISTS scheduled_at TIMESTAMP NULL",
    "ALTER TABLE email_campaigns ADD COLUMN IF NOT EXISTS finished_at TIMESTAMP NULL",
    "CREATE TABLE IF NOT EXISTS campaign_members (campaign_id UUID NOT NULL REFERENCES email_campaigns(id) ON "
    "DELETE CASCADE, address VARCHAR(320) NOT NULL, user_id UUID NULL, tenant_id UUID NULL, status VARCHAR(16) NOT "
    "NULL DEFAULT 'waiting', sent_at TIMESTAMP NULL, PRIMARY KEY (campaign_id, address))",
    "CREATE TABLE IF NOT EXISTS email_suppressions (email VARCHAR(320) PRIMARY KEY, reason VARCHAR(24) NOT NULL, "
    "created_at TIMESTAMP NOT NULL DEFAULT now())",
    "CREATE TABLE IF NOT EXISTS consent_events (id UUID PRIMARY KEY, user_id UUID NULL, address VARCHAR(320) NULL, "
    "purpose VARCHAR(24) NOT NULL, channel VARCHAR(12) NOT NULL, granted BOOLEAN NOT NULL, source VARCHAR(40) NOT "
    "NULL, wording VARCHAR(300) NULL, created_at TIMESTAMP NOT NULL DEFAULT now())",
    "CREATE INDEX IF NOT EXISTS ix_consent_events_user_id ON consent_events (user_id)",
    "CREATE INDEX IF NOT EXISTS ix_consent_events_address ON consent_events (address)",
    "CREATE TABLE IF NOT EXISTS tender_watches (id UUID PRIMARY KEY, tenant_id UUID NOT NULL REFERENCES tenants(id)"
    " ON DELETE CASCADE, user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE, irn VARCHAR(40) NOT NULL, "
    "title VARCHAR(512) NOT NULL, buyer VARCHAR(300) NULL, value_inr NUMERIC(18,2) NULL, emd_inr NUMERIC(18,2) "
    "NULL, closing_at TIMESTAMP NULL, prebid_at TIMESTAMP NULL, created_at TIMESTAMP NOT NULL DEFAULT now(), "
    "CONSTRAINT uq_tender_watch UNIQUE (user_id, tenant_id, irn))",
    "CREATE INDEX IF NOT EXISTS ix_tender_watches_closing ON tender_watches (closing_at)",
    "CREATE INDEX IF NOT EXISTS ix_tender_watches_tenant ON tender_watches (tenant_id)",
    "UPDATE users SET marketing_opt_in = false, newsletter_opt_in = false WHERE opt_in_updated_at IS NULL AND newsletter_opt_in",
    "INSERT INTO consent_events (id, user_id, address, purpose, channel, granted, source, wording, created_at) "
    "SELECT gen_random_uuid(), id, email, 'tips', 'email', true, 'signup', 'Ticked at signup, before this record began', created_at "
    "FROM users WHERE marketing_opt_in AND email IS NOT NULL",
)


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for table in ("tender_watches", "consent_events", "email_suppressions", "campaign_members"):
        op.execute(f"DROP TABLE IF EXISTS {table}")
    for table, columns in (
        ("email_campaigns", ("channel", "badge", "cta_label", "cta_path", "audience", "holdout_pct", "scheduled_at", "finished_at")),
        ("whatsapp_logs", ("delivered_at", "read_at")),
        ("saved_searches", ("whatsapp", "frequency", "last_match_at")),
        ("email_logs", ("delivered_at", "opened_at", "clicked_at")),
        ("users", ("whatsapp_verified_at", "message_prefs", "last_seen_at")),
    ):
        for column in columns:
            op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS {column}")
