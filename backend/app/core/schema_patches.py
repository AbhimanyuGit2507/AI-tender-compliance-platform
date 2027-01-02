"""
BidBharo — Idempotent schema patches for dev/test (create_all path) and for bringing a
pre-Alembic production database up to the Alembic baseline before it is stamped
(see app/core/migrations.py). Production schema changes go through Alembic revisions.

`Base.metadata.create_all` creates missing tables but never adds columns to existing
ones. Every statement here must be safe to run on every boot.
"""
from __future__ import annotations

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

logger = structlog.get_logger(__name__)

SCHEMA_PATCHES: list[str] = [
    # Bid pipeline
    "ALTER TABLE tenders ADD COLUMN IF NOT EXISTS bid_stage VARCHAR(32) NOT NULL DEFAULT 'new'",
    "ALTER TABLE tenders ADD COLUMN IF NOT EXISTS bid_stage_updated_at TIMESTAMP NULL",
    "ALTER TABLE tenders ADD COLUMN IF NOT EXISTS notes TEXT NULL",
    "ALTER TABLE tenders ADD COLUMN IF NOT EXISTS submitted_at TIMESTAMP NULL",
    "ALTER TABLE tenders ADD COLUMN IF NOT EXISTS outcome_jsonb JSONB NULL",
    "CREATE INDEX IF NOT EXISTS ix_tenders_tenant_stage ON tenders (tenant_id, bid_stage)",
    # Verified email gate for admin-by-email
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified BOOLEAN NOT NULL DEFAULT false",
    # Credit metering lookups (unlocked_stages)
    "CREATE INDEX IF NOT EXISTS ix_ledger_tenant_tender ON credit_ledger_and_ai_runs (tenant_id, tender_id)",
]

# Dev/test only (create_all path). Production applies these through Alembic revisions 0002, 0004, 0005, 0006 and 0007.
DEV_SCHEMA_PATCHES: list[str] = [
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE tender_requirements ADD COLUMN IF NOT EXISTS citation_status VARCHAR(16) NULL",
    "ALTER TABLE saved_searches ADD COLUMN IF NOT EXISTS new_count INTEGER NULL",  # 0006
    "CREATE TABLE IF NOT EXISTS feed_tenders (irn VARCHAR(40) PRIMARY KEY, payload JSONB NOT NULL, "
    "fetched_at TIMESTAMP NOT NULL DEFAULT now())",  # 0007
    "CREATE TABLE IF NOT EXISTS stored_files (key VARCHAR(512) PRIMARY KEY, data BYTEA NOT NULL, "
    "content_type VARCHAR(128) NOT NULL DEFAULT 'application/octet-stream', size_bytes INTEGER NOT NULL, "
    "created_at TIMESTAMP NOT NULL DEFAULT now())",  # 0008
    # 0005_ledger_integrity. The repair runs once, together with adding the CHECK (repair BEFORE the CHECK),
    # so a dev boot never writes repair rows for tenants other code is mid-way through creating.
    "ALTER TABLE credit_ledger_and_ai_runs ADD COLUMN IF NOT EXISTS reason TEXT NULL",
    "ALTER TABLE credit_ledger_and_ai_runs ADD COLUMN IF NOT EXISTS actor_user_id UUID NULL",
    """
    DO $$ BEGIN
      IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_tenants_balance_nonneg') THEN
        UPDATE tenants SET credit_balance = 0 WHERE credit_balance < 0;
        INSERT INTO credit_ledger_and_ai_runs (id, tenant_id, operation_type, credits_delta, idempotency_key,
                                               reason, created_at)
        SELECT gen_random_uuid(), t.id, 'ledger_repair', t.credit_balance - COALESCE(s.total, 0),
               'repair:0005:' || t.id::text, 'Migration 0005: align ledger with wallet after admin clamp bug', now()
        FROM tenants t
        LEFT JOIN (SELECT tenant_id, SUM(credits_delta) AS total FROM credit_ledger_and_ai_runs GROUP BY tenant_id) s
               ON s.tenant_id = t.id
        WHERE t.credit_balance <> COALESCE(s.total, 0)
        ON CONFLICT (idempotency_key) DO NOTHING;
        ALTER TABLE tenants ADD CONSTRAINT ck_tenants_balance_nonneg CHECK (credit_balance >= 0);
      END IF;
    END $$
    """,
    """
    DO $$ BEGIN
      ALTER TABLE credit_ledger_and_ai_runs
        ADD CONSTRAINT fk_ledger_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(id) ON DELETE RESTRICT NOT VALID;
    EXCEPTION WHEN duplicate_object THEN NULL; END $$
    """,
    """
    CREATE TABLE IF NOT EXISTS ledger_reconciliation_runs (
      id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      started_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
      finished_at     TIMESTAMPTZ NULL,
      tenants_checked INTEGER NOT NULL DEFAULT 0,
      mismatches      INTEGER NOT NULL DEFAULT 0,
      orphan_rows     INTEGER NOT NULL DEFAULT 0,
      details_jsonb   JSONB NOT NULL DEFAULT '[]'::jsonb
    )
    """,
    # PLAN-4 S0 (A8 receipts once, A9 reminder email retry), shipped in 0005 so production matches the models.
    "ALTER TABLE email_logs ADD COLUMN IF NOT EXISTS related_id TEXT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_email_logs_receipt_order ON email_logs (template_type, related_id) "
    "WHERE related_id IS NOT NULL",
    "ALTER TABLE notifications ADD COLUMN IF NOT EXISTS emailed_at TIMESTAMPTZ NULL",
    # PLAN-4 A3: OTP codes never stay in stored subjects (production: backend/scripts/scrub_otp_subjects.py).
    "UPDATE email_logs SET subject = 'Your BidBharo sign-in code' "
    "WHERE template_type = 'otp' AND subject <> 'Your BidBharo sign-in code'",
    # 0009_blog_posts
    "CREATE TABLE IF NOT EXISTS blog_posts ("
    "id UUID PRIMARY KEY, slug VARCHAR(180) NOT NULL UNIQUE, title VARCHAR(255) NOT NULL, "
    "excerpt TEXT NULL, content TEXT NOT NULL, category VARCHAR(64) NOT NULL DEFAULT 'Tender Guides', "
    "cover_image_url VARCHAR(512) NULL, author_name VARCHAR(120) NOT NULL DEFAULT 'BidBharo Team', "
    "read_time_minutes INTEGER NOT NULL DEFAULT 3, "
    "status VARCHAR(16) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published')), "
    "published_at TIMESTAMP NULL, created_by UUID NULL REFERENCES users(id) ON DELETE SET NULL, "
    "created_at TIMESTAMP NOT NULL DEFAULT now(), updated_at TIMESTAMP NOT NULL DEFAULT now())",
    "CREATE INDEX IF NOT EXISTS ix_blog_posts_status_published ON blog_posts (status, published_at)",
    # 0010_llm_calls
    "CREATE TABLE IF NOT EXISTS llm_calls ("
    "id UUID PRIMARY KEY, tenant_id UUID NULL, tender_id UUID NULL, "
    "operation_type VARCHAR(64) NOT NULL DEFAULT 'unknown', tier VARCHAR(24) NOT NULL DEFAULT 'tier1', "
    "provider VARCHAR(48) NOT NULL DEFAULT 'unknown', model_id VARCHAR(128) NOT NULL DEFAULT 'unknown', "
    "input_tokens INTEGER NOT NULL DEFAULT 0, cached_tokens INTEGER NOT NULL DEFAULT 0, "
    "output_tokens INTEGER NOT NULL DEFAULT 0, cost_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0, "
    "baseline_cost_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0, downgraded BOOLEAN NOT NULL DEFAULT false, "
    "downgrade_reason VARCHAR(64) NULL, latency_ms INTEGER NOT NULL DEFAULT 0, "
    "created_at TIMESTAMP NOT NULL DEFAULT now())",
    "CREATE INDEX IF NOT EXISTS ix_llm_calls_created_at ON llm_calls (created_at)",
    "CREATE INDEX IF NOT EXISTS ix_llm_calls_tenant_id ON llm_calls (tenant_id)",
    "CREATE INDEX IF NOT EXISTS ix_llm_calls_tender_id ON llm_calls (tender_id)",
    "CREATE INDEX IF NOT EXISTS ix_llm_calls_tender_created ON llm_calls (tender_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_llm_calls_op_created ON llm_calls (operation_type, created_at)",
    # 0011_comms_whatsapp_lifecycle
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS whatsapp_phone VARCHAR(24) NULL",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS whatsapp_opt_in BOOLEAN NOT NULL DEFAULT false",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS preferred_language VARCHAR(16) NOT NULL DEFAULT 'en'",
    "CREATE TABLE IF NOT EXISTS whatsapp_logs ("
    "id UUID PRIMARY KEY, tenant_id UUID NULL, user_id UUID NULL, "
    "recipient_phone VARCHAR(24) NOT NULL, provider VARCHAR(32) NOT NULL DEFAULT 'disabled', "
    "template_name VARCHAR(80) NOT NULL, language VARCHAR(16) NOT NULL DEFAULT 'en', "
    "params_jsonb JSONB NULL, status VARCHAR(24) NOT NULL DEFAULT 'simulated', "
    "provider_message_id VARCHAR(128) NULL, error_message TEXT NULL, related_id VARCHAR(128) NULL, "
    "created_at TIMESTAMP NOT NULL DEFAULT now())",
    "CREATE INDEX IF NOT EXISTS ix_whatsapp_logs_tenant_id ON whatsapp_logs (tenant_id)",
    "CREATE INDEX IF NOT EXISTS ix_whatsapp_logs_user_id ON whatsapp_logs (user_id)",
    "CREATE INDEX IF NOT EXISTS ix_whatsapp_logs_created_at ON whatsapp_logs (created_at)",
    "CREATE INDEX IF NOT EXISTS ix_whatsapp_logs_template_created ON whatsapp_logs (template_name, created_at)",
    "CREATE TABLE IF NOT EXISTS email_campaigns ("
    "id UUID PRIMARY KEY, subject VARCHAR(255) NOT NULL, body_markdown TEXT NOT NULL, "
    "segment VARCHAR(64) NOT NULL DEFAULT 'newsletter', total_recipients INTEGER NOT NULL DEFAULT 0, "
    "sent_count INTEGER NOT NULL DEFAULT 0, failed_count INTEGER NOT NULL DEFAULT 0, "
    "status VARCHAR(24) NOT NULL DEFAULT 'sent', created_by UUID NULL REFERENCES users(id) ON DELETE SET NULL, "
    "created_at TIMESTAMP NOT NULL DEFAULT now())",
    "CREATE INDEX IF NOT EXISTS ix_email_campaigns_created_at ON email_campaigns (created_at)",
    # 0012_market_intel_boq_team
    "ALTER TABLE boq_items ADD COLUMN IF NOT EXISTS quoted_rate NUMERIC(18, 4) NULL",
    "ALTER TABLE tenders ADD COLUMN IF NOT EXISTS assigned_to_user_id UUID NULL",
    "ALTER TABLE tenders ADD COLUMN IF NOT EXISTS review_status VARCHAR(24) NOT NULL DEFAULT 'draft'",
    "CREATE TABLE IF NOT EXISTS market_intel_cache ("
    "cache_key VARCHAR(255) PRIMARY KEY, payload_jsonb JSONB NOT NULL, fetched_at TIMESTAMP NOT NULL DEFAULT now())",
    "CREATE INDEX IF NOT EXISTS ix_market_intel_cache_fetched_at ON market_intel_cache (fetched_at)",
    "CREATE TABLE IF NOT EXISTS tender_comments ("
    "id UUID PRIMARY KEY, tenant_id UUID NOT NULL, "
    "tender_id UUID NOT NULL REFERENCES tenders(id) ON DELETE CASCADE, "
    "user_id UUID NULL REFERENCES users(id) ON DELETE SET NULL, "
    "author_name VARCHAR(128) NOT NULL DEFAULT 'Team Member', "
    "clause_ref VARCHAR(80) NULL, body TEXT NOT NULL, created_at TIMESTAMP NOT NULL DEFAULT now())",
    "CREATE INDEX IF NOT EXISTS ix_tender_comments_tenant_id ON tender_comments (tenant_id)",
    "CREATE INDEX IF NOT EXISTS ix_tender_comments_tender_created ON tender_comments (tender_id, created_at)",
    # 0013_model_index_parity
    "CREATE UNIQUE INDEX IF NOT EXISTS ix_blog_posts_slug ON blog_posts (slug)",
    "ALTER TABLE blog_posts DROP CONSTRAINT IF EXISTS blog_posts_slug_key",
    "CREATE INDEX IF NOT EXISTS ix_tender_comments_tender_id ON tender_comments (tender_id)",
    # 0014_reading
    "ALTER TABLE parsed_artifacts ADD COLUMN IF NOT EXISTS reader_version VARCHAR(32) NULL",
    "ALTER TABLE parsed_artifacts ADD COLUMN IF NOT EXISTS is_complete BOOLEAN NOT NULL DEFAULT false",
    "ALTER TABLE conversations_and_messages ADD COLUMN IF NOT EXISTS language VARCHAR(16) NULL",
    "ALTER TABLE conversations_and_messages ADD COLUMN IF NOT EXISTS answered BOOLEAN NULL",
    "UPDATE knowledge_chunks SET search_vector = to_tsvector('simple', coalesce(clause_ref, '') || ' ' || content) "
    "WHERE search_vector IS NULL",
    # 0015_verdict
    "ALTER TABLE compliance_results ADD COLUMN IF NOT EXISTS details_jsonb JSONB NULL",
    "ALTER TABLE compliance_results ADD COLUMN IF NOT EXISTS user_answer_jsonb JSONB NULL",
    "ALTER TABLE corrigendum_changes ADD COLUMN IF NOT EXISTS page_number INTEGER NULL",
    "ALTER TABLE corrigendum_changes ADD COLUMN IF NOT EXISTS citation_status VARCHAR(16) NULL",
    "ALTER TABLE corrigendum_changes ADD COLUMN IF NOT EXISTS field_key VARCHAR(48) NULL",
    "ALTER TABLE corrigendum_changes ADD COLUMN IF NOT EXISTS old_value_jsonb JSONB NULL",
    "ALTER TABLE corrigendum_changes ADD COLUMN IF NOT EXISTS new_value_jsonb JSONB NULL",
    "ALTER TABLE corrigendum_changes ADD COLUMN IF NOT EXISTS status VARCHAR(16) NOT NULL DEFAULT 'pending'",
    "ALTER TABLE corrigendum_changes ADD COLUMN IF NOT EXISTS applied_at TIMESTAMP NULL",
    # The migration also sends old auto-saved papers back for confirmation. That is a one-time step: here it would run
    # on every start and undo what the user has confirmed since.
    # 0017_platform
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
    # 0016_bidpack
    """CREATE TABLE IF NOT EXISTS bid_packs (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        tender_id UUID NOT NULL UNIQUE REFERENCES tenders(id) ON DELETE CASCADE,
        sources_jsonb JSONB, answers_jsonb JSONB, options_jsonb JSONB, pricing_jsonb JSONB,
        compiled_at TIMESTAMP,
        created_at TIMESTAMP NOT NULL DEFAULT now(),
        updated_at TIMESTAMP NOT NULL DEFAULT now())""",
    """CREATE TABLE IF NOT EXISTS bid_pack_files (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        tender_id UUID NOT NULL REFERENCES tenders(id) ON DELETE CASCADE,
        item_id VARCHAR(80), cover_no INTEGER,
        filename VARCHAR(255) NOT NULL, mime_type VARCHAR(128),
        size_bytes INTEGER NOT NULL, page_count INTEGER,
        storage_key VARCHAR(1024) NOT NULL, text_content TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT now())""",
    "CREATE INDEX IF NOT EXISTS ix_bid_packs_tenant_id ON bid_packs (tenant_id)",
    "CREATE INDEX IF NOT EXISTS ix_bid_pack_files_tenant_id ON bid_pack_files (tenant_id)",
    "CREATE INDEX IF NOT EXISTS ix_bid_pack_files_tender_id ON bid_pack_files (tender_id)",
    "ALTER TABLE company_documents ADD COLUMN IF NOT EXISTS storage_key VARCHAR(1024)",
    "ALTER TABLE conversations_and_messages ADD COLUMN IF NOT EXISTS confidence VARCHAR(8)",
    "ALTER TABLE tenders ADD COLUMN IF NOT EXISTS language_jsonb JSONB",  # 0019
    "ALTER TABLE tender_requirements ADD COLUMN IF NOT EXISTS meaning_en TEXT",
    "CREATE TABLE IF NOT EXISTS text_translations (tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE, "
    "text_hash VARCHAR(64) NOT NULL, language VARCHAR(12) NOT NULL, text TEXT NOT NULL, created_at TIMESTAMP NOT NULL DEFAULT now(), "
    "PRIMARY KEY (tenant_id, text_hash, language))",
    # 0020_messages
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
    # 0021_alert_matches
    "ALTER TABLE saved_searches ADD COLUMN IF NOT EXISTS last_matches JSONB NULL",
    # 0022_alert_uses
    "CREATE TABLE IF NOT EXISTS alert_uses (id UUID PRIMARY KEY, tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE, "
    "searches INTEGER NOT NULL, created_at TIMESTAMP NOT NULL DEFAULT now())",
    "CREATE INDEX IF NOT EXISTS ix_alert_uses_tenant ON alert_uses (tenant_id)",
    # 0023_lookup_indexes
    "CREATE INDEX IF NOT EXISTS ix_knowledge_chunks_doc ON knowledge_chunks (doc_id)",
    "CREATE INDEX IF NOT EXISTS ix_tender_requirements_doc ON tender_requirements (source_doc_id)",
    "CREATE INDEX IF NOT EXISTS ix_compliance_results_requirement ON compliance_results (requirement_id)",
    # 0024_closed_accounts
    "CREATE TABLE IF NOT EXISTS closed_accounts (email_hash VARCHAR(64) PRIMARY KEY, closed_at TIMESTAMP NOT NULL DEFAULT now())",
]


async def apply_schema_patches(conn: AsyncConnection, include_dev: bool = True) -> None:
    """Legacy patch list. Alembic baseline 0001 equals the models plus SCHEMA_PATCHES."""
    stmts = SCHEMA_PATCHES + (DEV_SCHEMA_PATCHES if include_dev else [])
    for stmt in stmts:
        await conn.execute(text(stmt))
    logger.info("db_schema_patches_applied", count=len(stmts))


EXTENSIONS = ("vector", "pg_trgm", "uuid-ossp")


async def ensure_extensions(engine) -> None:
    """Create required Postgres extensions (each in its own transaction; may need superuser)."""
    for ext in EXTENSIONS:
        try:
            async with engine.begin() as conn:
                await conn.execute(text(f'CREATE EXTENSION IF NOT EXISTS "{ext}"'))
        except Exception as exc:  # already present or insufficient privilege
            logger.warning("db_extension_skipped", extension=ext, error=str(exc)[:200])
