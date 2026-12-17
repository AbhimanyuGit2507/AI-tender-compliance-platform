"""A retry after a transient failure resumes from the saved page text instead of re-reading (and re-paying OCR for) the PDF."""
import uuid

import pytest
from sqlalchemy import select

from app.core.database import db_session
from app.models import Tenant, Tender, TenderDocument
from app.services import credits, ingestion
from app.services.ingestion import IngestionEngine
from app.services.llm_router import LLMRouter
from app.services.storage import get_storage_backend, make_storage_key
from tests.test_extraction_truncation import FakeLLM


def _pdf() -> bytes:
    import fitz
    doc = fitz.open()
    body = ("NOTICE INVITING TENDER. Name of Work: Construction of Rural Road. The bidder shall have an average annual "
            "turnover of not less than Rs. 1 Crore in the last three financial years and must furnish an earnest money "
            "deposit. Bids are valid for ninety days from the date of opening of the technical bid. ") * 6
    for i in range(3):
        page = doc.new_page()
        page.insert_textbox((40, 40, 550, 800), f"Page {i + 1}. " + body, fontsize=9)
    out = doc.tobytes()
    doc.close()
    return out


@pytest.mark.asyncio
async def test_retry_resumes_from_checkpoint_and_clears_it(monkeypatch):
    fake = FakeLLM()
    state = {"fail": True, "extracts": 0}

    async def complete(self, tier, messages, **kw):
        if state["fail"]:
            raise RuntimeError("provider timeout")
        return await fake.complete(tier, messages, **kw)

    async def no_ocr(self, image_bytes, prompt=""):
        return ""

    real_extract = IngestionEngine._extract_pdf

    def counting_extract(self, content):
        state["extracts"] += 1
        return real_extract(self, content)

    monkeypatch.setattr(LLMRouter, "complete", complete)
    monkeypatch.setattr(LLMRouter, "ocr_page", no_ocr)
    monkeypatch.setattr(IngestionEngine, "_extract_pdf", counting_extract)
    monkeypatch.setattr("app.services.redis_events.is_redis_available", lambda: False)

    tenant_id, user_id, tid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Checkpoint Infra", credit_balance=100))
        await db.flush()
        db.add(Tender(id=tid, tenant_id=tenant_id, title="pending", status="processing"))
        await db.flush()
        await credits.charge(db, tenant_id, user_id, "read", tid, use_daily_pass=False)
        await db.commit()
    key = make_storage_key(tenant_id, tid, f"nit_{uuid.uuid4().hex[:6]}.pdf")
    pdf = _pdf() + b"\n%" + uuid.uuid4().hex.encode()  # unique bytes: no global artifact cache hit
    await get_storage_backend().put(key, pdf, "application/pdf")
    async with db_session() as db:
        doc = TenderDocument(tenant_id=tenant_id, tender_id=tid, filename="nit.pdf", doc_category="nit",
                             storage_key=key, processing_status="queued")
        db.add(doc)
        await db.commit()
    args = dict(tenant_id=str(tenant_id), tender_id=str(tid), doc_id=str(doc.id), storage_key=key,
                filename="nit.pdf", doc_category="nit", final_attempt=False)

    with pytest.raises(RuntimeError):  # transient: the job queue would retry
        await ingestion.run_direct_ingestion(**args)
    assert state["extracts"] == 1

    state["fail"] = False
    assert await ingestion.run_direct_ingestion(**args) is not None
    assert state["extracts"] == 1  # resumed: the PDF was not read again
    async with db_session() as db:
        assert (await db.get(TenderDocument, doc.id)).processing_status == "done"
    with pytest.raises(FileNotFoundError):  # the checkpoint is gone once the document is done
        await get_storage_backend().get(ingestion.checkpoint_key(ingestion.sha256_file(pdf)))
