"""Operations snapshot for admins: process memory, job queue depth and age, recent failures."""
from __future__ import annotations

from typing import Any

import structlog
from sqlalchemy import func, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.services import memory

logger = structlog.get_logger(__name__)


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


async def tell_admins(title: str, body: str, link: str, key: str) -> None:
    """In the app at once, by email with the next morning's reminders. Once for each `key`. Never raises."""
    import uuid

    from sqlalchemy import or_, select
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from app.core.database import get_session_factory
    from app.models import Notification, User
    try:
        listed = [e.strip().lower() for e in (get_settings().admin_emails or "").split(",") if e.strip()]
        async with get_session_factory()() as db:
            admins = (await db.execute(select(User.id, User.tenant_id).where(or_(
                User.role.in_(("admin", "superadmin")), User.email_verified.is_(True) & func.lower(User.email).in_(listed))))).all()
            for user_id, tenant_id in admins:
                await db.execute(pg_insert(Notification).values(
                    id=uuid.uuid4(), tenant_id=tenant_id, user_id=user_id, kind="admin_notice", title=title[:255], body=body, link=link,
                    dedupe_key=f"{key}:{user_id}").on_conflict_do_nothing(constraint="uq_notifications_tenant_dedupe"))
            await db.commit()
    except Exception as exc:
        logger.error("admin_notice_failed", key=key, error=str(exc)[:200])
