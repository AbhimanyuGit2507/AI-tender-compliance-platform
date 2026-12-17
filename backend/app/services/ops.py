"""Operations snapshot for admins: process memory, job queue depth and age, recent failures."""
from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.services import memory


async def ops_snapshot(db: AsyncSession) -> dict[str, Any]:
    settings = get_settings()
    counts = {s: int(n) for s, n in (await db.execute(text("SELECT status, count(*) FROM jobs GROUP BY status"))).all()}
    oldest_q = (await db.execute(text(
        "SELECT extract(epoch FROM now() - min(run_after)) FROM jobs WHERE status='queued'"))).scalar()
    oldest_r = (await db.execute(text(
        "SELECT extract(epoch FROM now() - min(locked_at)) FROM jobs WHERE status='running'"))).scalar()
    failures = (await db.execute(text(
        "SELECT id, kind, attempts, left(coalesce(last_error,''), 300), updated_at FROM jobs "
        "WHERE status='failed' ORDER BY updated_at DESC LIMIT 20"))).all()
    return {
        "rss_mb": round(memory.rss_mb()),
        "storage_backend": settings.storage_backend,
        "ingest_concurrency": settings.ingest_concurrency,
        "jobs": {s: counts.get(s, 0) for s in ("queued", "running", "done", "failed")},
        "oldest_queued_seconds": None if oldest_q is None else round(float(oldest_q)),
        "oldest_running_seconds": None if oldest_r is None else round(float(oldest_r)),
        "recent_failures": [
            {"job_id": str(i), "kind": k, "attempts": a, "last_error": e, "at": u.isoformat()}
            for i, k, a, e, u in failures
        ],
    }
