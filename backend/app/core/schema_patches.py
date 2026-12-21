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
