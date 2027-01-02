"""
BidBharo — Durable Postgres job queue (app/services/jobs.py): dedupe, retries with refund on the last
failure, crash recovery on startup, and the in-process worker loop. Real local Postgres; no LLM calls.
"""
from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import select, text, update

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.models import Job, Tenant, Tender, TenderDocument, User
from app.services import credits, ingestion
from app.services import jobs as jobs_svc
from app.services.storage import get_storage_backend, make_storage_key

db_session = get_session_factory()


async def _paid_tender(balance: int = 100) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, dict]:
    """Tenant with a tender whose "read" was charged (15, no daily pass) and one stored, queued NIT document."""
    tenant_id, user_id, tid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    key = make_storage_key(tenant_id, tid, "nit.pdf")
    await get_storage_backend().put(key, b"%PDF-1.4 job test", "application/pdf")
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Jobs Infra", credit_balance=balance))
        await db.flush()
        db.add(User(id=user_id, tenant_id=tenant_id, role="owner", email=f"job_{uuid.uuid4().hex[:8]}@example.in"))
        db.add(Tender(id=tid, tenant_id=tenant_id, title="Job tender", status="pending"))
        await db.flush()
        doc = TenderDocument(tenant_id=tenant_id, tender_id=tid, filename="nit.pdf", doc_category="nit",
                             storage_key=key, processing_status="queued")
        db.add(doc)
        await credits.charge(db, tenant_id, user_id, "read", tid, use_daily_pass=False)
        await db.commit()
    payload = {"tenant_id": str(tenant_id), "tender_id": str(tid), "doc_id": str(doc.id), "storage_key": key,
               "filename": "nit.pdf", "doc_category": "nit", "is_corrigendum": False}
    return tenant_id, tid, doc.id, payload


async def _enqueue(kind, payload, dedupe_key=None, **kw) -> uuid.UUID:
    async with db_session() as db:
        job_id = await jobs_svc.enqueue(db, kind, payload, dedupe_key=dedupe_key, **kw)
        await db.commit()
    return job_id


async def _job(job_id) -> Job:
    async with db_session() as db:
        return await db.get(Job, job_id)


@pytest.mark.asyncio
async def test_enqueue_dedupes_in_flight_and_requeues_finished():
    key = f"dedupe-{uuid.uuid4().hex}"
    first = await _enqueue("test_noop", {"n": 1}, key)
    second = await _enqueue("test_noop", {"n": 2}, key)
    assert first == second
    async with db_session() as db:
        rows = (await db.execute(select(Job).where(Job.dedupe_key == key))).scalars().all()
        assert len(rows) == 1 and rows[0].payload == {"n": 1}
        await db.execute(update(Job).where(Job.id == first).values(status="done", attempts=2))
        await db.commit()
    third = await _enqueue("test_noop", {"n": 3}, key)
    job = await _job(third)
    assert third == first and job.status == "queued" and job.attempts == 0 and job.payload == {"n": 3}
    async with db_session() as db:
        await db.execute(text("DELETE FROM jobs WHERE id = :id"), {"id": first})
        await db.commit()


@pytest.mark.asyncio
async def test_ingestion_retries_then_fails_tender_and_refunds(monkeypatch):
    monkeypatch.setattr(get_settings(), "job_backoff_base_seconds", 0)
    attempts: list[int] = []

    async def flaky(self, **kwargs):
        attempts.append(1)
        raise RuntimeError("transient parser crash")

    monkeypatch.setattr(ingestion.IngestionEngine, "ingest_document", flaky)
    tenant_id, tid, doc_id, payload = await _paid_tender()
    async with db_session() as db:
        assert (await db.get(Tenant, tenant_id)).credit_balance == 85
    job_id = await _enqueue(jobs_svc.KIND_INGEST_DOCUMENT, payload, payload["doc_id"])

    # Attempt 1 fails: the job is re-queued and the document is back to `queued`; nothing is refunded yet.
    assert await jobs_svc.run_one("t", tid) is True
    job = await _job(job_id)
    assert job.status == "queued" and job.attempts == 1 and "transient parser crash" in job.last_error
    async with db_session() as db:
        assert (await db.get(TenderDocument, doc_id)).processing_status == "queued"
        assert (await db.get(Tenant, tenant_id)).credit_balance == 85

    assert await jobs_svc.drain(tid) == 2
    assert len(attempts) == 3
    job = await _job(job_id)
    assert job.status == "failed" and job.attempts == 3
    async with db_session() as db:
        tender = await db.get(Tender, tid)
        assert tender.status == "error"
        assert tender.summary_jsonb["error"] == "Processing failed. Please re-upload the document."
        assert tender.summary_jsonb["credits_refunded"] == 15
        assert (await db.get(Tenant, tenant_id)).credit_balance == 100
        assert (await db.get(TenderDocument, doc_id)).processing_status == "error"
        assert "read" not in (await credits.unlocked_stages(db, tenant_id, [tid]))[tid]


@pytest.mark.asyncio
async def test_user_error_is_not_retried(monkeypatch):
    async def scanned(self, **kwargs):
        raise ingestion.IngestionUserError(ingestion.NO_READABLE_TEXT_MSG)

    monkeypatch.setattr(ingestion.IngestionEngine, "ingest_document", scanned)
    tenant_id, tid, _, payload = await _paid_tender()
    job_id = await _enqueue(jobs_svc.KIND_INGEST_DOCUMENT, payload, payload["doc_id"])
    assert await jobs_svc.drain(tid) == 1
    job = await _job(job_id)
    assert job.status == "failed" and job.attempts == 1
    async with db_session() as db:
        assert (await db.get(Tender, tid)).status == "error"
        assert (await db.get(Tenant, tenant_id)).credit_balance == 100


@pytest.mark.asyncio
async def test_restart_recovery_requeues_or_fails_orphaned_jobs():
    # Orphan with attempts left -> queued again; orphan on its last attempt -> failed + tender refunded.
    tenant_id, tid, _, payload = await _paid_tender()
    live = await _enqueue("test_noop", {"tender_id": str(uuid.uuid4())})
    orphan = await _enqueue("test_noop", {"tender_id": str(uuid.uuid4())})
    dead = await _enqueue(jobs_svc.KIND_INGEST_DOCUMENT, payload, payload["doc_id"])
    async with db_session() as db:
        await db.execute(text(
            "UPDATE jobs SET status='running', attempts=1, locked_by='old', locked_at=now() - interval '3 minutes' "
            "WHERE id = :id"), {"id": orphan})
        await db.execute(text(
            "UPDATE jobs SET status='running', attempts=3, locked_by='old', locked_at=now() - interval '3 minutes' "
            "WHERE id = :id"), {"id": dead})
        await db.execute(text(  # still heart-beating: must not be touched
            "UPDATE jobs SET status='running', attempts=1, locked_by='alive', locked_at=now() - interval '30 seconds' "
            "WHERE id = :id"), {"id": live})
        await db.commit()

    assert await jobs_svc.recover_stale_jobs() >= 2
    assert (await _job(orphan)).status == "queued"
    assert (await _job(live)).status == "running"
    assert (await _job(dead)).status == "failed"
    async with db_session() as db:
        tender = await db.get(Tender, tid)
        assert tender.status == "error" and tender.summary_jsonb["credits_refunded"] == 15
        assert (await db.get(Tenant, tenant_id)).credit_balance == 100
        await db.execute(text("DELETE FROM jobs WHERE id IN (:a, :b)"), {"a": orphan, "b": live})
        await db.commit()


@pytest.mark.asyncio
async def test_worker_loop_recovers_on_startup_and_runs_jobs():
    seen: list[dict] = []

    async def echo(payload, ctx):
        seen.append(payload)

    jobs_svc.register("test_echo", echo)
    crashed = await _enqueue("test_echo", {"n": "crashed"})
    async with db_session() as db:  # left `running` by a process that died mid-job
        await db.execute(text("UPDATE jobs SET status='running', attempts=1, locked_at=now() - interval '15 minutes' "
                              "WHERE id = :id"), {"id": crashed})
        await db.commit()
    fresh = await _enqueue("test_echo", {"n": "fresh"})

    worker = jobs_svc.JobWorker(concurrency=2, poll_seconds=0.05, kinds=("test_echo",))
    await worker.start()
    try:
        for _ in range(100):
            if (await _job(crashed)).status == "done" and (await _job(fresh)).status == "done":
                break
            await asyncio.sleep(0.05)
    finally:
        await worker.stop()
    assert sorted(p["n"] for p in seen) == ["crashed", "fresh"]
    assert (await _job(crashed)).attempts == 2
    async with db_session() as db:
        await db.execute(text("DELETE FROM jobs WHERE id IN (:a, :b)"), {"a": crashed, "b": fresh})
        await db.commit()


@pytest.mark.asyncio
async def test_a_stale_run_cannot_overwrite_the_job_another_worker_now_owns():
    jid = await _enqueue("test_slow", {"tender_id": str(uuid.uuid4())})
    gate = asyncio.Event()

    async def slow(payload, ctx):
        await gate.wait()

    jobs_svc._handlers["test_slow"] = jobs_svc._Handler(slow)
    first = asyncio.create_task(jobs_svc.run_one("worker-a", kinds=("test_slow",)))
    await asyncio.sleep(0.2)
    async with db_session() as db:  # recovery re-queued it and worker-b took it
        await db.execute(text("UPDATE jobs SET locked_by='worker-b', attempts=2 WHERE id=:i"), {"i": jid})
        await db.commit()
    gate.set()
    await first
    job = await _job(jid)
    assert job.status == "running" and job.locked_by == "worker-b"  # worker-a's "done" was ignored
    async with db_session() as db:
        await db.execute(text("DELETE FROM jobs WHERE id=:i"), {"i": jid})
        await db.commit()


@pytest.mark.asyncio
async def test_a_job_that_hangs_gives_its_worker_back(monkeypatch):
    monkeypatch.setattr(jobs_svc, "MAX_RUN_SECONDS", 0.2)

    async def hang(payload, ctx):
        await asyncio.sleep(60)
    jobs_svc.register("test_hang", hang)
    job_id = await _enqueue("test_hang", {}, max_attempts=1)
    assert await asyncio.wait_for(jobs_svc.run_one("t", kinds=("test_hang",)), 10)
    job = await _job(job_id)
    assert job.status == "failed" and "Timeout" in job.last_error and not jobs_svc._active


@pytest.mark.asyncio
async def test_recovery_leaves_a_job_that_runs_here_alone_and_background_work_leaves_a_worker_free():
    started, go_on = asyncio.Event(), asyncio.Event()

    async def slow(payload, ctx):
        started.set()
        await go_on.wait()
    kept = jobs_svc._handlers["open_orders"]
    jobs_svc.register("open_orders", slow)
    try:
        kinds = ("open_orders", "test_noop")
        first = await _enqueue("open_orders", {"n": 1}, f"bg:{uuid.uuid4()}")
        second = await _enqueue("open_orders", {"n": 2}, f"bg:{uuid.uuid4()}")
        running = asyncio.create_task(jobs_svc.run_one("a", kinds=kinds))
        await asyncio.wait_for(started.wait(), 10)
        assert not await jobs_svc.run_one("b", kinds=("open_orders",))  # the second one waits: one background job at a time
        async with db_session() as db:
            await db.execute(text("UPDATE jobs SET locked_at = now() - interval '1 hour' WHERE id IN (:a, :b) AND status = 'running'"), {"a": first, "b": second})
            await db.commit()
        await jobs_svc.recover_stale_jobs()
        assert {(await _job(j)).status for j in (first, second)} == {"running", "queued"}
        go_on.set()
        await running
        assert await jobs_svc.run_one("b", kinds=("open_orders",))
        assert {(await _job(j)).status for j in (first, second)} == {"done"}
    finally:
        jobs_svc._handlers["open_orders"] = kept
