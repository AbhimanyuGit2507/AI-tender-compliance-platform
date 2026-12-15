"""
BidBharo — Schema migrations at startup (production): `alembic upgrade head`.

A database created before Alembic (create_all + schema_patches; it has `tenants` but no known
alembic revision) is adopted once:
  1. missing tables are created and the idempotent schema patches run, so it matches 0001_baseline;
  2. it is stamped at 0001_baseline (any stale alembic_version row is replaced);
  3. later revisions are applied by `upgrade head`.
Everything runs in one transaction under a Postgres advisory lock, so concurrent instances wait.
"""
from __future__ import annotations

from pathlib import Path

import structlog
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = structlog.get_logger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
BASELINE_REVISION = "0001_baseline"
_LOCK_KEY = 815_224_001  # arbitrary, constant advisory-lock key for migrations


def alembic_config(database_url: str | None = None) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["configure_logger"] = False  # keep the app's logging setup
    if database_url:
        cfg.attributes["database_url"] = database_url
    return cfg


def _migrate_sync(connection, cfg: Config) -> dict:
    from app.core.database import Base
    from app.core.schema_patches import SCHEMA_PATCHES
    import app.models  # noqa: F401

    known = {s.revision for s in ScriptDirectory.from_config(cfg).walk_revisions()}
    current = MigrationContext.configure(connection).get_current_revision()
    has_schema = inspect(connection).has_table("tenants")
    adopted = False

    cfg.attributes["connection"] = connection
    if has_schema and current not in known:
        # Pre-Alembic database: bring it to the baseline, then stamp (no DDL from 0001 runs).
        Base.metadata.create_all(connection, checkfirst=True)
        for stmt in SCHEMA_PATCHES:
            connection.execute(text(stmt))
        command.stamp(cfg, BASELINE_REVISION, purge=True)
        adopted = True
    command.upgrade(cfg, "head")
    head = MigrationContext.configure(connection).get_current_revision()
    return {"previous": current, "head": head, "adopted_legacy_schema": adopted}


async def migrate_database(engine: AsyncEngine) -> dict:
    """Run `alembic upgrade head` (adopting a pre-Alembic schema first). Raises on failure."""
    cfg = alembic_config()
    async with engine.connect() as conn:
        await conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _LOCK_KEY})
        try:
            result = await conn.run_sync(_migrate_sync, cfg)
            await conn.commit()
        except BaseException:
            await conn.rollback()
            raise
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _LOCK_KEY})
            await conn.commit()
    logger.info("db_migrated", **result)
    return result
