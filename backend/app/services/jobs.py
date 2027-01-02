"""
BidBharo — Durable Postgres-backed job queue (no Redis/Celery needed).

  enqueue(db, kind, payload, dedupe_key)  insert a job in the caller's transaction (commit, then wake())
  JobWorker                               N in-process loops started by the FastAPI lifespan
  run_one() / drain()                     claim + run one job / run every runnable job (tests, scripts)

Claiming uses `SELECT ... FOR UPDATE SKIP LOCKED`, so several loops or processes never take the same job.
A failed attempt is retried after job_backoff_base_seconds * 2 ** (attempt - 1). After the last attempt the
job is `failed` and its kind's on_failure hook runs (for ingestion: tender -> error + "read" refund).
Running jobs heartbeat `locked_at`; a job whose lock is older than STALE_RUNNING_SECONDS belonged to a
process that died (Render restarts) and is re-queued, or failed if it has no attempts left.

Dedupe: (kind, dedupe_key) is unique. Enqueueing while that job is queued/running is a no-op; enqueueing
after it is done/failed re-queues the same row with a fresh attempt budget.
"""
from __future__ import annotations

import asyncio
import contextlib
import random
import os
import socket
import uuid
import weakref
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Awaitable, Callable

import structlog
from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Job

logger = structlog.get_logger(__name__)

KIND_INGEST_DOCUMENT = "ingest_document"
KIND_DISCOVERY_IMPORT = "discovery_import"
KIND_COMPANY_PAPER = "company_paper"

STALE_RUNNING_SECONDS = 90  # a live job refreshes its lock every HEARTBEAT_SECONDS
HEARTBEAT_SECONDS = 20
MAINTENANCE_SECONDS = 30
FINISH_RETRY_SECONDS = (1, 5, 15)  # the heartbeat keeps the lock for STALE_RUNNING_SECONDS meanwhile
DEFAULT_MAX_ATTEMPTS = 3
MAX_RETRY_WAIT_SECONDS = 900
MAX_RUN_SECONDS = 3600  # a job that hangs must not hold its worker for ever; a long read on a small AI account stays well below
BACKGROUND_KINDS = ("daily_digest", "daily_reminders", "daily_lifecycle", "ledger_reconcile", "guest_cleanup", "verdict_refresh",
                    "weekly_summary", "monthly_report", "campaign_run", "open_orders")  # nobody is waiting for these


class JobYield(Exception):
    """Raised by long work that can wait: back in the queue without spending an attempt, behind what is waiting."""


class JobHandledFailure(Exception):
    """Raised by a handler that already recorded a permanent failure: mark the job failed, no retry, no hook."""


@dataclass
class JobContext:
    id: uuid.UUID
    kind: str
    attempt: int
    max_attempts: int

    @property
    def is_last_attempt(self) -> bool:
        return self.attempt >= self.max_attempts


RunFn = Callable[[dict[str, Any], JobContext], Awaitable[Any]]
FailFn = Callable[[dict[str, Any], str], Awaitable[Any]]


@dataclass
class _Handler:
    run: RunFn
    on_failure: FailFn | None = None


_handlers: dict[str, _Handler] = {}


def register(kind: str, run: RunFn, on_failure: FailFn | None = None) -> None:
    _handlers[kind] = _Handler(run, on_failure)


# ── Enqueue ─────────────────────────────────────────────────────────

async def enqueue(
    db: AsyncSession,
    kind: str,
    payload: dict[str, Any],
    dedupe_key: str | None = None,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    delay_seconds: float = 0,
) -> uuid.UUID:
    """Add a job in the caller's transaction (does NOT commit). Returns the job id (existing one if deduped)."""
    run_after = func.now() + timedelta(seconds=delay_seconds) if delay_seconds else func.now()
    stmt = pg_insert(Job).values(
        id=uuid.uuid4(), kind=kind, payload=payload, dedupe_key=dedupe_key,
        max_attempts=max_attempts, run_after=run_after, status="queued", attempts=0,
    )
    stmt = stmt.on_conflict_do_update(
        constraint="uq_jobs_kind_dedupe",
        set_={
            "status": "queued", "attempts": 0, "payload": stmt.excluded.payload,
            "max_attempts": stmt.excluded.max_attempts, "run_after": stmt.excluded.run_after,
            "last_error": None, "locked_at": None, "locked_by": None, "updated_at": func.now(),
        },
        where=Job.status.in_(("done", "failed")),
    ).returning(Job.id)
    row = (await db.execute(stmt)).first()
    if row is not None:
        return row[0]
    # In flight already: dedupe.
    existing = await db.execute(select(Job.id).where(Job.kind == kind, Job.dedupe_key == dedupe_key))
    job_id = existing.scalar_one()
    logger.info("job_deduped", kind=kind, dedupe_key=dedupe_key, job_id=str(job_id))
    return job_id


async def has_pending_jobs(db: AsyncSession, tender_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """Tender ids that still have a queued or running job."""
    if not tender_ids:
        return set()
    res = await db.execute(
        select(Job.payload["tender_id"].astext).where(
            Job.status.in_(("queued", "running")),
            Job.payload["tender_id"].astext.in_([str(t) for t in tender_ids]),
        )
    )
    return {uuid.UUID(v) for v in res.scalars().all() if v}


async def notice_to_come(db: AsyncSession, tender_id: uuid.UUID, categories: tuple[str, ...], besides: uuid.UUID) -> bool:
    """A notice of this tender (a file of these categories) still waits to be downloaded or read. `besides`: the caller's own job."""
    return (await db.execute(select(Job.id).where(
        Job.status.in_(("queued", "running")), Job.payload["tender_id"].astext == str(tender_id), Job.dedupe_key != str(besides),
        (Job.kind == KIND_DISCOVERY_IMPORT) | ((Job.kind == KIND_INGEST_DOCUMENT) & Job.payload["doc_category"].astext.in_(categories)),
    ).limit(1))).first() is not None


async def cancel_queued(db: AsyncSession, tender_id: uuid.UUID) -> None:
    """Drop the work that waits for a tender that is being deleted. Does NOT commit."""
    await db.execute(delete(Job).where(Job.status == "queued", Job.kind.in_((KIND_INGEST_DOCUMENT, KIND_DISCOVERY_IMPORT)),
                                       Job.payload["tender_id"].astext == str(tender_id)))


async def running(db: AsyncSession, dedupe_keys: list[str]) -> bool:
    """Is one of these files being worked on right now? Queueing it again would be lost."""
    return (await db.execute(select(Job.id).where(
        Job.kind == KIND_INGEST_DOCUMENT, Job.status == "running", Job.dedupe_key.in_(dedupe_keys)).limit(1))).first() is not None


async def let_others_first() -> None:
    """
    Called between pages by a read in an Indian language, which may take many minutes on this server: when an ordinary
    read is waiting for the only place, that one goes first.
    """
    async with _session() as db:
        waiting = (await db.execute(select(func.count(Job.id)).where(
            Job.kind == KIND_INGEST_DOCUMENT, func.coalesce(Job.payload["language"].astext, "false") != "true",
            (Job.status == "running") | ((Job.status == "queued") & (Job.run_after <= func.now()))))).scalar() or 0
    if waiting >= max(1, get_settings().ingest_concurrency):
        raise JobYield()


async def reads_ahead(db: AsyncSession, tender_id: uuid.UUID) -> int:
    """Files of other tenders that will be read before this one's first file (one is read at a time)."""
    mine = select(func.min(Job.created_at)).where(
        Job.kind == KIND_INGEST_DOCUMENT, Job.status == "queued", Job.payload["tender_id"].astext == str(tender_id)).scalar_subquery()
    return (await db.execute(select(func.count(Job.id)).where(
        Job.kind == KIND_INGEST_DOCUMENT, Job.payload["tender_id"].astext != str(tender_id),
        (Job.status == "running") | ((Job.status == "queued") & (Job.run_after <= func.now()) & (Job.created_at < mine))))).scalar() or 0


# ── Claim / run ─────────────────────────────────────────────────────

_CLAIM_SQL = """
UPDATE jobs SET status = 'running', attempts = attempts + 1, locked_at = now(), locked_by = :worker,
                updated_at = now()
WHERE id = (
    SELECT id FROM jobs
    WHERE status = 'queued' AND run_after <= now() {extra}
    ORDER BY CASE WHEN payload->>'language' = 'true' THEN 1 WHEN kind = ANY(:background) THEN 1 ELSE 0 END,
             run_after, created_at
    FOR UPDATE SKIP LOCKED
    LIMIT 1
)
RETURNING id, kind, payload, attempts, max_attempts
"""


_active: dict[uuid.UUID, str] = {}  # jobs running in this process -> their kind
_gates: dict[tuple[int, str], asyncio.Semaphore] = {}
_claim_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = weakref.WeakKeyDictionary()


def _gate(kind: str):
    """Ingestion is memory-heavy: at most `ingest_concurrency` at once per instance. Company papers, which may be read
    from their picture, go one at a time. Other kinds are not limited."""
    if kind not in (KIND_INGEST_DOCUMENT, KIND_COMPANY_PAPER):
        return contextlib.nullcontext()
    key = (id(asyncio.get_running_loop()), kind)
    if key not in _gates:
        _gates[key] = asyncio.Semaphore(max(1, get_settings().ingest_concurrency) if kind == KIND_INGEST_DOCUMENT else 1)
    return _gates[key]


def _session():
    from app.core.database import get_session_factory
    return get_session_factory()()


async def _claim(worker_id: str, tender_id: uuid.UUID | None = None, kinds: tuple[str, ...] | None = None):
    extra, params = "", {"worker": worker_id, "background": list(BACKGROUND_KINDS)}
    if tender_id is not None:
        extra, params["tid"] = "AND payload->>'tender_id' = :tid", str(tender_id)
    if kinds:
        extra += " AND kind = ANY(:kinds)"
        params["kinds"] = list(kinds)
    for limited in (KIND_INGEST_DOCUMENT, KIND_COMPANY_PAPER):
        if _gate(limited).locked():  # one more would only hold a worker while it waits its turn; other work can use it
            extra += f" AND kind <> '{limited}'"
    if any(kind in BACKGROUND_KINDS for kind in _active.values()):  # one at a time, so the other worker is free for users
        extra += " AND NOT kind = ANY(:background)"
    async with _session() as db:
        row = (await db.execute(text(_CLAIM_SQL.format(extra=extra)), params)).first()
        await db.commit()
    return row


async def _heartbeat(job_id: uuid.UUID, worker_id: str) -> None:
    while True:
        await asyncio.sleep(HEARTBEAT_SECONDS)
        try:
            async with _session() as db:
                await db.execute(
                    text("UPDATE jobs SET locked_at = now() WHERE id = :id AND locked_by = :w AND status = 'running'"),
                    {"id": job_id, "w": worker_id},
                )
                await db.commit()
        except Exception as exc:  # pragma: no cover - best effort
            logger.warning("job_heartbeat_failed", job_id=str(job_id), error=str(exc)[:200])


async def _finish(job_id: uuid.UUID, worker_id: str, sql: str, **params) -> None:
    """Update the job only while this worker still owns it (recovery may have handed it to another)."""
    for wait in (*FINISH_RETRY_SECONDS, None):
        try:
            async with _session() as db:
                await db.execute(text(sql), {"id": job_id, "w": worker_id, **params})
                await db.commit()
            return
        except Exception as exc:  # the database is restarting: finished work must not be taken for a dead worker's
            if wait is None:
                raise
            logger.warning("job_finish_retry", job_id=str(job_id), error=str(exc)[:200])
            await asyncio.sleep(wait)


async def _run_failure_hook(kind: str, payload: dict[str, Any], error: str) -> None:
    handler = _handlers.get(kind)
    if handler is None or handler.on_failure is None:
        return
    try:
        await handler.on_failure(payload, error)
    except Exception as exc:
        logger.error("job_failure_hook_failed", kind=kind, error=str(exc)[:500])


def retry_delay(attempt: int, base_seconds: float) -> float:
    """Exponential backoff with +-20% jitter, so jobs that failed together do not retry together."""
    return base_seconds * (2 ** (attempt - 1)) * random.uniform(0.8, 1.2)


async def run_one(worker_id: str = "inline", tender_id: uuid.UUID | None = None,
                  kinds: tuple[str, ...] | None = None) -> bool:
    """Claim and run one runnable job (optionally only one tender's, or only some kinds). False if none."""
    # Claiming and taking the place at the gate are one step, so two workers cannot both take the last place.
    async with _claim_locks.setdefault(asyncio.get_running_loop(), asyncio.Lock()):
        row = await _claim(worker_id, tender_id, kinds)
        if row is None:
            return False
        _active[row[0]] = row[1]
        gate = _gate(row[1])
        await gate.__aenter__()
    try:
        return await _run_claimed(worker_id, row)
    finally:
        _active.pop(row[0], None)
        await gate.__aexit__(None, None, None)


async def _run_claimed(worker_id: str, row) -> bool:
    job_id, kind, payload, attempt, max_attempts = row
    ctx = JobContext(job_id, kind, attempt, max_attempts)
    log = logger.bind(job_id=str(job_id), kind=kind, attempt=attempt, max_attempts=max_attempts)
    handler = _handlers.get(kind)
    hb = asyncio.create_task(_heartbeat(job_id, worker_id))
    try:
        if handler is None:
            raise RuntimeError(f"No handler registered for job kind '{kind}'")
        await asyncio.wait_for(handler.run(payload, ctx), MAX_RUN_SECONDS)
    except asyncio.CancelledError:
        # Shutdown mid-run: hand the job back without spending the attempt.
        await asyncio.shield(_finish(
            job_id, worker_id, "UPDATE jobs SET status='queued', attempts=GREATEST(attempts-1,0), locked_at=NULL, "
                    "locked_by=NULL, updated_at=now() WHERE id=:id AND locked_by=:w"))
        raise
    except JobYield:
        # Marked as a read in a language, whoever queued it: it must not count as the ordinary read others wait for, or it
        # would keep giving way to itself.
        await _finish(job_id, worker_id, "UPDATE jobs SET status='queued', attempts=GREATEST(attempts-1,0), run_after=now(), "
                              "payload = payload || '{\"language\": true}'::jsonb, "
                              "locked_at=NULL, locked_by=NULL, updated_at=now() WHERE id=:id AND locked_by=:w")
        log.info("job_yielded")
    except JobHandledFailure as exc:
        await _finish(job_id, worker_id, "UPDATE jobs SET status='failed', last_error=:err, locked_at=NULL, "
                              "updated_at=now() WHERE id=:id AND locked_by=:w", err=str(exc)[:2000] or "failed")
        log.warning("job_failed_handled", error=str(exc)[:300])
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"[:2000]
        if attempt < max_attempts:
            delay = retry_delay(attempt, get_settings().job_backoff_base_seconds)
            if wait := getattr(exc, "retry_after", None):  # the AI provider said when it will answer again
                delay = max(delay, min(float(wait), MAX_RETRY_WAIT_SECONDS) + 5)
            await _finish(
                job_id, worker_id,
                "UPDATE jobs SET status='queued', run_after=now() + make_interval(secs => :delay), "
                "last_error=:err, locked_at=NULL, locked_by=NULL, updated_at=now() WHERE id=:id AND locked_by=:w",
                delay=float(delay), err=error,
            )
            log.warning("job_retry_scheduled", error=error, delay_seconds=delay)
        else:
            await _finish(job_id, worker_id, "UPDATE jobs SET status='failed', last_error=:err, locked_at=NULL, "
                                  "updated_at=now() WHERE id=:id AND locked_by=:w", err=error)
            log.error("job_failed", error=error)
            await _run_failure_hook(kind, payload, error)
    else:
        await _finish(job_id, worker_id, "UPDATE jobs SET status='done', last_error=NULL, locked_at=NULL, "
                              "updated_at=now() WHERE id=:id AND locked_by=:w")
        log.info("job_done")
    finally:
        hb.cancel()
    return True


async def drain(tender_id: uuid.UUID | None = None, max_jobs: int = 200) -> int:
    """Run runnable jobs inline until none is left (optionally only one tender's). Returns jobs run."""
    ran = 0
    while ran < max_jobs and await run_one("drain", tender_id):
        ran += 1
    return ran


async def recover_stale_jobs() -> int:
    """Re-queue jobs whose worker died (lock older than STALE_RUNNING_SECONDS); fail those out of attempts.
    One that runs in this process may only have missed a heartbeat, so it is left alone."""
    async with _session() as db:
        rows = (await db.execute(text(
            "UPDATE jobs SET status = CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'queued' END, "
            "last_error = COALESCE(last_error || ' | ', '') || 'worker stopped while running (restart)', "
            "locked_at = NULL, locked_by = NULL, run_after = now(), updated_at = now() "
            "WHERE status = 'running' AND locked_at < now() - make_interval(secs => :secs) AND NOT id = ANY(:mine) "
            "RETURNING id, kind, payload, status"
        ), {"secs": STALE_RUNNING_SECONDS, "mine": list(_active)})).all()
        await db.commit()
    for job_id, kind, payload, new_status in rows:
        logger.warning("job_recovered", job_id=str(job_id), kind=kind, status=new_status)
        if new_status == "failed":
            await _run_failure_hook(kind, payload, "The worker stopped while processing (restart).")
    return len(rows)


# ── Worker loops ────────────────────────────────────────────────────

_wake: asyncio.Event | None = None  # created by JobWorker.start() inside the serving event loop


def wake() -> None:
    """Nudge idle in-process workers after committing new jobs (they also poll)."""
    if _wake is not None:
        _wake.set()


class JobWorker:
    def __init__(self, concurrency: int, poll_seconds: float, kinds: tuple[str, ...] | None = None):
        self.concurrency = concurrency
        self.kinds = kinds
        self.poll_seconds = poll_seconds
        self._tasks: list[asyncio.Task] = []
        self._stopping = False
        self._prefix = f"{socket.gethostname()}:{os.getpid()}"

    async def start(self) -> None:
        global _wake
        _wake = asyncio.Event()
        try:
            await recover_stale_jobs()
        except Exception as exc:
            logger.warning("job_recovery_failed", error=str(exc)[:300])
        self._tasks = [asyncio.create_task(self._loop(f"{self._prefix}:{i}")) for i in range(self.concurrency)]
        self._tasks.append(asyncio.create_task(self._maintenance()))
        logger.info("job_workers_started", concurrency=self.concurrency)

    async def stop(self) -> None:
        self._stopping = True
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        logger.info("job_workers_stopped")

    async def _loop(self, worker_id: str) -> None:
        while not self._stopping:
            try:
                ran = await run_one(worker_id, kinds=self.kinds)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("job_loop_error", worker=worker_id, error=str(exc)[:300])
                ran = False
            if not ran and _wake is not None:
                try:
                    await asyncio.wait_for(_wake.wait(), timeout=self.poll_seconds)
                except asyncio.TimeoutError:
                    pass
                _wake.clear()

    @staticmethod
    def _ingest_running() -> bool:
        return any(g.locked() for (_, kind), g in _gates.items() if kind == KIND_INGEST_DOCUMENT)

    async def _maintenance(self) -> None:
        from app.services import scheduler
        while not self._stopping:
            await asyncio.sleep(MAINTENANCE_SECONDS)
            try:
                await recover_stale_jobs()
            except Exception as exc:
                logger.warning("job_recovery_failed", error=str(exc)[:300])
            try:
                from app.services.embeddings import get_embedding_service
                if not self._ingest_running():
                    get_embedding_service().release_if_idle(300)
            except Exception as exc:
                logger.warning("embedding_release_failed", error=str(exc)[:200])
            try:
                await scheduler.tick()  # daily digest / reminders (dated dedupe keys: once per day)
            except Exception as exc:
                logger.warning("scheduler_tick_failed", error=str(exc)[:300])


# ── Handlers ────────────────────────────────────────────────────────

async def _run_ingest(payload: dict[str, Any], ctx: JobContext) -> None:
    from app.services import memory
    from app.services.ingestion import run_direct_ingestion
    logger.info("ingest_memory", phase="start", rss_mb=round(memory.rss_mb()), job_id=str(ctx.id))
    try:
        # Transient errors raise (and are retried); a final or user error is recorded on the tender and returns None.
        if await run_direct_ingestion(**payload, final_attempt=ctx.is_last_attempt) is None:
            raise JobHandledFailure("Ingestion failed; the document/tender was marked errored and refunded.")
    finally:
        logger.info("ingest_memory", phase="end", rss_mb=round(memory.release()), job_id=str(ctx.id))


async def _fail_ingest(payload: dict[str, Any], error: str) -> None:
    from app.services.ingestion import fail_document
    await fail_document(
        uuid.UUID(payload["tenant_id"]), uuid.UUID(payload["tender_id"]), uuid.UUID(payload["doc_id"]),
        "Processing failed. Please re-upload the document.", "job_failed",
    )


async def _run_discovery_import(payload: dict[str, Any], ctx: JobContext) -> None:
    from app.api.discovery import import_documents_job
    await import_documents_job(payload, last_attempt=ctx.is_last_attempt)


async def _fail_discovery_import(payload: dict[str, Any], error: str) -> None:
    from app.services.ingestion import fail_tender_and_refund
    await fail_tender_and_refund(
        uuid.UUID(payload["tenant_id"]), uuid.UUID(payload["tender_id"]),
        "Documents could not be imported from the portal. Upload them manually.", "import_failed",
    )


register(KIND_INGEST_DOCUMENT, _run_ingest, _fail_ingest)
register(KIND_DISCOVERY_IMPORT, _run_discovery_import, _fail_discovery_import)


async def _run_daily_digest(payload: dict[str, Any], ctx: JobContext) -> None:
    from app.services.alerts import run_daily_digest
    await run_daily_digest(payload, ctx)


async def _run_daily_reminders(payload: dict[str, Any], ctx: JobContext) -> None:
    from app.services.reminders import run_daily_reminders
    await run_daily_reminders(payload, ctx)


register("daily_digest", _run_daily_digest)
register("daily_reminders", _run_daily_reminders)


async def _run_ledger_reconcile(payload: dict[str, Any], ctx: JobContext) -> None:
    from app.services.ledger_reconcile import run_ledger_reconcile
    await run_ledger_reconcile(payload, ctx)


async def _run_daily_lifecycle(payload: dict[str, Any], ctx: JobContext) -> None:
    from app.services.lifecycle_emails import run_lifecycle_emails
    await run_lifecycle_emails(payload, ctx)


register("ledger_reconcile", _run_ledger_reconcile)
register("daily_lifecycle", _run_daily_lifecycle)


async def _run_guest_cleanup(payload: dict[str, Any], ctx: JobContext) -> None:
    from app.services.guest_cleanup import remove_empty_guests, remove_old_work, remove_unclaimed_uploads
    await remove_unclaimed_uploads()
    await remove_empty_guests()
    await remove_old_work()


async def _run_monthly_report(payload: dict[str, Any], ctx: JobContext) -> None:
    from app.services.monthly_report import run_monthly_report
    await run_monthly_report(payload, ctx)


async def _run_weekly_summary(payload: dict[str, Any], ctx: JobContext) -> None:
    from app.services.weekly_summary import run_weekly_summary
    await run_weekly_summary(payload, ctx)


register("guest_cleanup", _run_guest_cleanup)


async def _run_verdict_refresh(payload: dict[str, Any], ctx: JobContext) -> None:
    from app.services.eligibility import refresh_open_verdicts
    await refresh_open_verdicts()


async def _run_campaign(payload: dict[str, Any], ctx: JobContext) -> None:
    from app.services.messages.campaigns import run_campaign
    await run_campaign(payload, ctx)


async def _run_account_files(payload: dict[str, Any], ctx: JobContext) -> None:
    from app.services.account_close import remove_files
    await remove_files(payload)


async def _run_open_orders(payload: dict[str, Any], ctx: JobContext) -> None:
    from app.services.open_orders import settle_open_orders
    await settle_open_orders()


register("open_orders", _run_open_orders)


async def _run_company_paper(payload: dict[str, Any], ctx: JobContext) -> None:
    from app.services import company_papers
    await company_papers.run(payload)


async def _fail_company_paper(payload: dict[str, Any], error: str) -> None:
    from app.services import company_papers
    await company_papers.fail(payload)


register(KIND_COMPANY_PAPER, _run_company_paper, _fail_company_paper)
register("campaign_run", _run_campaign)
register("account_files", _run_account_files)
register("verdict_refresh", _run_verdict_refresh)
register("weekly_summary", _run_weekly_summary)
register("monthly_report", _run_monthly_report)
