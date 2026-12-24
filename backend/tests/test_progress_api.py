"""The tender page is told what a read is doing, how much is left and whether it waits behind other files."""
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.api.auth import get_current_user
from app.core.database import db_session
from app.main import app
from app.models import Job, Tenant, Tender
from app.services import jobs, progress


@pytest.mark.asyncio
async def test_progress_and_queue_position():
    from app.core.security import CurrentUser
    tenant, tender, other = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant, name="Progress Co"))
        await db.flush()
        db.add(Tender(id=tender, tenant_id=tenant, title="Road", status="pending"))
    async with db_session() as db:
        await db.execute(delete(Job).where(Job.kind == jobs.KIND_INGEST_DOCUMENT))
        await jobs.enqueue(db, jobs.KIND_INGEST_DOCUMENT, {"tender_id": str(other)})
    async with db_session() as db:
        await jobs.enqueue(db, jobs.KIND_INGEST_DOCUMENT, {"tender_id": str(tender)})
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(user_id=uuid.uuid4(), tenant_id=tenant, role="owner", is_anonymous=False)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            body = (await c.get(f"/api/tenders/{tender}")).json()
            assert body["progress"] is None and body["reads_ahead"] == 1
            live = progress.begin("read", tender)
            live.plan(pages=4, facts=2)
            live.start("pages")
            live.step("pages")
            body = (await c.get(f"/api/tenders/{tender}")).json()
            assert body["progress"]["stage"] == "pages" and body["progress"]["done"] == 1 and body["reads_ahead"] == 0
            assert (await c.get("/api/tenders")).json()[0]["progress"]["total"] == 4
            work = (await c.get(f"/api/tenders/{tender}/work")).json()
            assert work["read"]["eta_seconds"] > 0 and work["bid_file"] is None
            assert (await c.get(f"/api/tenders/{uuid.uuid4()}/work")).status_code == 404
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        progress.end("read", tender)
        async with db_session() as db:
            await db.execute(delete(Job).where(Job.kind == jobs.KIND_INGEST_DOCUMENT))
