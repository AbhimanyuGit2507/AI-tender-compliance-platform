"""A user waiting on a read goes ahead of the daily digest; retry delays are spread so retries do not arrive together."""
import uuid

import pytest
from sqlalchemy import text

from app.core.database import get_session_factory
from app.services import jobs as jobs_svc
from tests.test_jobs import _enqueue

db_session = get_session_factory()


@pytest.mark.asyncio
async def test_user_jobs_run_before_scheduled_jobs_even_when_older():
    async with db_session() as db:  # nothing else may be queued while this runs
        await db.execute(text("UPDATE jobs SET status='done' WHERE status='queued'"))
        await db.commit()
    digest = await _enqueue("daily_digest", {"day": "x"}, f"digest:{uuid.uuid4()}")
    user = await _enqueue(jobs_svc.KIND_DISCOVERY_IMPORT, {"tender_id": str(uuid.uuid4())}, str(uuid.uuid4()))
    async with db_session() as db:  # make the digest the older job
        await db.execute(text("UPDATE jobs SET run_after = now() - interval '1 hour' WHERE id=:i"), {"i": digest})
        await db.commit()
    row = await jobs_svc._claim("prio")
    assert row[0] == user
    async with db_session() as db:
        await db.execute(text("UPDATE jobs SET status='done' WHERE id IN (:a,:b)"), {"a": digest, "b": user})
        await db.commit()


def test_retry_delay_is_jittered_but_grows():
    base = [jobs_svc.retry_delay(1, 10.0) for _ in range(50)]
    assert min(base) >= 8.0 and max(base) <= 12.0 and len(set(base)) > 1
    assert min(jobs_svc.retry_delay(3, 10.0) for _ in range(50)) >= 32.0
