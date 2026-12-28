"""One ingestion at a time per instance: two PDFs at once ran the 512 MB container out of memory."""
import asyncio
import uuid

import pytest
from sqlalchemy import text

from app.core.database import get_session_factory
from app.services import jobs as jobs_svc
from tests.test_jobs import _enqueue


@pytest.mark.asyncio
async def test_ingest_jobs_never_overlap_but_other_jobs_do(monkeypatch):
    running = {"ingest": 0, "peak": 0, "other": 0}

    async def ingest(payload, ctx):
        running["ingest"] += 1
        running["peak"] = max(running["peak"], running["ingest"])
        await asyncio.sleep(0.15)
        running["ingest"] -= 1

    async def other(payload, ctx):
        running["other"] += 1
        await asyncio.sleep(0.15)

    monkeypatch.setitem(jobs_svc._handlers, jobs_svc.KIND_INGEST_DOCUMENT, jobs_svc._Handler(ingest))
    monkeypatch.setitem(jobs_svc._handlers, "test_other", jobs_svc._Handler(other))
    async with get_session_factory()() as db:  # the workers take the oldest job first: none may wait here from another test
        await db.execute(text("DELETE FROM jobs WHERE status = 'queued'"))
        await db.commit()
    for _ in range(3):
        await _enqueue(jobs_svc.KIND_INGEST_DOCUMENT, {"tender_id": str(uuid.uuid4())}, str(uuid.uuid4()))
    await _enqueue("test_other", {"tender_id": str(uuid.uuid4())})

    async def worker(name: str) -> int:
        n = 0
        while await jobs_svc.run_one(name):
            n += 1
        return n

    ran = await asyncio.gather(*(worker(f"w{i}") for i in range(4)))

    assert sum(ran) == 4 and running["other"] == 1  # a worker with no place to read leaves the read in the queue
    assert running["peak"] == 1
