"""BidBharo — Can this server do its work? Used by GET /api/health/ready; answers name the part, never the error text."""
from __future__ import annotations

import asyncio
import uuid
from typing import Any

import structlog
from sqlalchemy import text

from app.core.database import get_session_factory
from app.services.storage import get_storage_backend

logger = structlog.get_logger(__name__)

CHECK_SECONDS = 5
MAX_QUEUE_WAIT_SECONDS = 15 * 60  # a job that could have started this long ago means the workers are stuck


async def _database() -> dict[str, Any]:
    async with get_session_factory()() as db:
        await db.execute(text("SELECT 1"))
    return {}


async def _storage() -> dict[str, Any]:
    """Write, read back and remove a tiny file."""
    storage, key = get_storage_backend(), f"health/{uuid.uuid4().hex}"
    await storage.put(key, b"ok", "text/plain")
    try:
        if await storage.get(key) != b"ok":
            raise RuntimeError("storage returned other bytes")
    finally:
        await storage.delete(key)
    return {}


async def _queue() -> dict[str, Any]:
    async with get_session_factory()() as db:
        waiting, oldest = (await db.execute(text(
            "SELECT count(*), coalesce(extract(epoch FROM now() - min(greatest(run_after, created_at))), 0) "
            "FROM jobs WHERE status = 'queued' AND run_after <= now()"))).one()
    if float(oldest) > MAX_QUEUE_WAIT_SECONDS:
        raise RuntimeError(f"oldest runnable job has waited {int(oldest)}s")
    return {"waiting": int(waiting), "oldest_seconds": max(0, int(oldest))}


async def check_readiness() -> tuple[bool, dict[str, Any]]:
    async def run(name: str, check) -> tuple[str, dict[str, Any]]:
        try:
            return name, {"ok": True, **await asyncio.wait_for(check(), CHECK_SECONDS)}
        except Exception as exc:
            logger.error("readiness_failed", check=name, error=str(exc)[:200])
            return name, {"ok": False}

    checks = dict(await asyncio.gather(run("database", _database), run("storage", _storage), run("queue", _queue)))
    return all(c["ok"] for c in checks.values()), checks
