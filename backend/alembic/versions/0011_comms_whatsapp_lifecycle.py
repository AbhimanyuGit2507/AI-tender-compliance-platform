"""comms_whatsapp_lifecycle: User WhatsApp/language prefs, whatsapp_logs, and email_campaigns tables.

Revision ID: 0011_comms_whatsapp_lifecycle
Revises: 0010_llm_calls
"""
from alembic import op

revision = "0011_comms_whatsapp_lifecycle"
down_revision = "0010_llm_calls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS whatsapp_phone VARCHAR(24) NULL")
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS whatsapp_opt_in BOOLEAN NOT NULL DEFAULT false")
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS preferred_language VARCHAR(16) NOT NULL DEFAULT 'en'")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS whatsapp_logs (
            id                  UUID PRIMARY KEY,
            tenant_id           UUID NULL,
            user_id             UUID NULL,
            recipient_phone     VARCHAR(24) NOT NULL,
            provider            VARCHAR(32) NOT NULL DEFAULT 'disabled',
            template_name       VARCHAR(80) NOT NULL,
            language            VARCHAR(16) NOT NULL DEFAULT 'en',
            params_jsonb        JSONB NULL,
            status              VARCHAR(24) NOT NULL DEFAULT 'simulated',
            provider_message_id VARCHAR(128) NULL,
            error_message       TEXT NULL,
            related_id          VARCHAR(128) NULL,
            created_at          TIMESTAMP NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_whatsapp_logs_tenant_id ON whatsapp_logs (tenant_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_whatsapp_logs_user_id ON whatsapp_logs (user_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_whatsapp_logs_created_at ON whatsapp_logs (created_at)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_whatsapp_logs_template_created ON whatsapp_logs (template_name, created_at)")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS email_campaigns (
            id                UUID PRIMARY KEY,
            subject           VARCHAR(255) NOT NULL,
            body_markdown     TEXT NOT NULL,
            segment           VARCHAR(64) NOT NULL DEFAULT 'newsletter',
            total_recipients  INTEGER NOT NULL DEFAULT 0,
            sent_count        INTEGER NOT NULL DEFAULT 0,
            failed_count      INTEGER NOT NULL DEFAULT 0,
            status            VARCHAR(24) NOT NULL DEFAULT 'sent',
            created_by        UUID NULL REFERENCES users(id) ON DELETE SET NULL,
            created_at        TIMESTAMP NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_email_campaigns_created_at ON email_campaigns (created_at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS email_campaigns")
    op.execute("DROP TABLE IF EXISTS whatsapp_logs")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS preferred_language")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS whatsapp_opt_in")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS whatsapp_phone")

