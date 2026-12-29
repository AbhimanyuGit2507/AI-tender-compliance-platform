"""
BidBharo — Lightweight daily scheduler on top of the Postgres job queue.

Every job-worker process calls `tick()` once a minute. Once the India-time clock passes a configured
"HH:MM", it inserts that day's job with a dated dedupe key (`digest:2026-12-16`). The insert is
ON CONFLICT DO NOTHING on (kind, dedupe_key), so a day's job is created once across all instances and is
never re-queued after it has run (unlike jobs.enqueue, which re-queues done rows).
"""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

import structlog
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import get_settings
from app.models import Job

logger = structlog.get_logger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))
KIND_DAILY_DIGEST = "daily_digest"
KIND_DAILY_REMINDERS = "daily_reminders"
KIND_LEDGER_RECONCILE = "ledger_reconcile"
KIND_DAILY_LIFECYCLE = "daily_lifecycle"
KIND_GUEST_CLEANUP = "guest_cleanup"
KIND_VERDICT_REFRESH = "verdict_refresh"
KIND_WEEKLY_SUMMARY = "weekly_summary"
KIND_MONTHLY_REPORT = "monthly_report"


def now_ist(now: datetime | None = None) -> datetime:
    """`now` is an aware datetime or a naive UTC one."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(IST)


def today_ist(now: datetime | None = None) -> date:
    return now_ist(now).date()


def ist_date(dt: datetime | None) -> date | None:
    """IST calendar day of a naive-UTC (or aware) timestamp."""
    return now_ist(dt).date() if dt else None


@lru_cache
def hhmm(name: str, value: str) -> str:
    """The time in this setting as "HH:MM". One that is no time becomes our default, said once in the log."""
    if found := re.fullmatch(r"([01]?\d|2[0-3])(?::([0-5]\d))?", (value or "").strip()):
        return f"{int(found[1]):02d}:{found[2] or '00'}"
    ours = type(get_settings()).model_fields[name].default
    logger.warning("setting_is_not_a_time", setting=name, value=value, used=ours)
    return ours


async def enqueue_daily(db, kind: str, prefix: str, day: date) -> bool:
    """Create the job for `day` once. True if it was created now."""
    stmt = pg_insert(Job).values(
        id=uuid.uuid4(), kind=kind, payload={"date": day.isoformat(), **({"slot": "afternoon"} if prefix == "digest-2" else {})}, dedupe_key=f"{prefix}:{day.isoformat()}",
        status="queued", attempts=0, max_attempts=2,
    ).on_conflict_do_nothing(constraint="uq_jobs_kind_dedupe").returning(Job.id)
    return (await db.execute(stmt)).first() is not None


async def tick(now: datetime | None = None) -> list[str]:
    """Enqueue today's scheduled jobs whose time has passed. Returns the dedupe keys created."""
    settings = get_settings()
    if not settings.scheduler_enabled:
        return []
    local = now_ist(now)
    from app.services import open_orders
    from app.services.messages import campaigns, links
    from app.services.messages.control import get_control
    try:
        await links.check_site()
    except Exception as exc:
        logger.error("schedule_entry_failed", entry="site", error=str(exc)[:300])
    control = await get_control()  # the hours are the admin's (Admin > Messages)
    nightly = hhmm("reconcile_hour_ist", settings.reconcile_hour_ist)
    schedule = (
        (KIND_DAILY_DIGEST, "digest", control.digest_hour),
        (KIND_DAILY_DIGEST, "digest-2", control.second_digest_hour),
        (KIND_DAILY_REMINDERS, "reminders", control.reminder_hour),
        (KIND_LEDGER_RECONCILE, "ledger-reconcile", nightly),
        (KIND_DAILY_LIFECYCLE, "lifecycle", control.lifecycle_hour),
        (KIND_GUEST_CLEANUP, "guest-cleanup", nightly),
        (KIND_VERDICT_REFRESH, "verdict-refresh", nightly),
    )
    if local.weekday() == 0:  # Mondays
        schedule += ((KIND_WEEKLY_SUMMARY, "weekly", control.weekly_hour),)
    from app.services.jobs import _session, wake
    created: list[str] = []
    async with _session() as db:
        async def daily(kind: str, prefix: str) -> None:
            if await enqueue_daily(db, kind, prefix, local.date()):
                created.append(f"{prefix}:{local.date().isoformat()}")
        steps = []
        if local.day <= 3 and f"{local:%H:%M}" >= control.weekly_hour:  # once a month; a server that slept on the 1st catches up
            async def monthly() -> None:
                first = local.date().replace(day=1)
                if await enqueue_daily(db, KIND_MONTHLY_REPORT, "monthly", first):
                    created.append(f"monthly:{first.isoformat()}")
            steps.append(("monthly", monthly))
        steps += [(prefix, lambda kind=kind, prefix=prefix: daily(kind, prefix)) for kind, prefix, at in schedule if f"{local:%H:%M}" >= at]
        steps += [("campaigns", lambda: campaigns.start_due(db, now)), ("open_orders", lambda: open_orders.queue_check(db))]
        for name, step in steps:
            try:
                async with db.begin_nested():
                    await step()
            except Exception as exc:  # one entry that fails must not hold up the others
                logger.error("schedule_entry_failed", entry=name, error=str(exc)[:300])
        await db.commit()
    if created:
        logger.info("scheduled_jobs_enqueued", keys=created)
        wake()
    return created
