"""Golden-set check of the real AI reading. Skipped unless RUN_LIVE_TESTS=1 and tests/golden holds documents."""
import json
import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.core.database import db_session
from app.models import Tenant, Tender, TenderDocument, TenderRequirement
from app.services import credits, ingestion
from app.services.storage import get_storage_backend, make_storage_key

GOLDEN = sorted(Path(__file__).parent.joinpath("golden").glob("*.pdf"))

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_TESTS") != "1" or not GOLDEN,
    reason="needs RUN_LIVE_TESTS=1 and PDFs in tests/golden (see its README)",
)


@pytest.mark.asyncio
@pytest.mark.parametrize("pdf", GOLDEN, ids=lambda p: p.stem)
async def test_the_reading_matches_what_a_person_read(pdf):
    expected = json.loads(pdf.with_suffix(".expected.json").read_text())
    tenant_id, user_id, tid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Golden", credit_balance=100))
        await db.flush()
        db.add(Tender(id=tid, tenant_id=tenant_id, title="pending", status="processing"))
        await db.flush()
        await credits.charge(db, tenant_id, user_id, "read", tid, use_daily_pass=False)
        await db.commit()
    key = make_storage_key(tenant_id, tid, pdf.name)
    await get_storage_backend().put(key, pdf.read_bytes(), "application/pdf")
    async with db_session() as db:
        doc = TenderDocument(tenant_id=tenant_id, tender_id=tid, filename=pdf.name, doc_category="nit",
                             storage_key=key, processing_status="queued")
        db.add(doc)
        await db.commit()
    assert await ingestion.run_direct_ingestion(tenant_id=str(tenant_id), tender_id=str(tid), doc_id=str(doc.id),
                                                storage_key=key, filename=pdf.name, doc_category="nit",
                                                final_attempt=True) is not None
    async with db_session() as db:
        tender = await db.get(Tender, tid)
        reqs = (await db.execute(select(func.count()).select_from(TenderRequirement)
                                 .where(TenderRequirement.tender_id == tid))).scalar_one()
    assert expected["title_contains"].lower() in (tender.title or "").lower()
    assert reqs >= expected["min_requirements"]
    if "closing_year" in expected:
        assert tender.closing_at and tender.closing_at.year == expected["closing_year"]
