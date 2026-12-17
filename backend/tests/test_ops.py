"""Operations visibility and the auth rate limit when Redis is down."""
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.database import get_session_factory
from app.main import create_app
from app.services import jobs as jobs_svc
from app.services.ops import ops_snapshot
from tests.test_jobs import _enqueue

app = create_app()
db_session = get_session_factory()


@pytest.mark.asyncio
async def test_ops_snapshot_reports_memory_queue_and_failures():
    queued = await _enqueue("test_noop", {"tender_id": str(uuid.uuid4())})
    failed = await _enqueue("test_noop", {"tender_id": str(uuid.uuid4())})
    async with db_session() as db:
        await db.execute(text("UPDATE jobs SET status='failed', last_error='boom' WHERE id=:i"), {"i": failed})
        await db.commit()
        snap = await ops_snapshot(db)
        await db.execute(text("DELETE FROM jobs WHERE id IN (:a,:b)"), {"a": queued, "b": failed})
        await db.commit()
    assert snap["rss_mb"] > 20
    assert snap["jobs"]["queued"] >= 1 and snap["jobs"]["failed"] >= 1
    assert snap["oldest_queued_seconds"] is not None
    assert any(f["last_error"] == "boom" for f in snap["recent_failures"])
    assert snap["storage_backend"] and snap["ingest_concurrency"] == 1


@pytest.mark.asyncio
async def test_login_attempts_are_still_limited_without_redis(monkeypatch):
    import app.main as main_mod

    def no_redis(*a, **k):
        raise ConnectionError("redis down")

    monkeypatch.setattr(main_mod.aioredis, "from_url", no_redis)
    main_mod._memory_hits.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        codes = [(await c.post("/api/auth/login", json={"email": "nobody@example.in", "password": "x" * 10},
                               headers={"X-Forwarded-For": "203.0.113.77"})).status_code for _ in range(22)]
    assert codes[-1] == 429 and 429 not in codes[:20]
    main_mod._memory_hits.clear()
