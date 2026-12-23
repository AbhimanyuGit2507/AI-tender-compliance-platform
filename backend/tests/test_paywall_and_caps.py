"""
BidBharo — Server-side paywall (eligibility / bid_file results), experimental-AI gate and the
company-document daily cap. Real local Postgres; no LLM or network calls.
"""
from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.models import (ComplianceResult, CreditLedgerEntry, GeneratedDocument, Tenant, Tender, TenderDocument,
                        TenderRequirement, User)
from app.services import credits
from app.services import ingestion

app = create_app()
db_session = get_session_factory()

VERDICT_SUMMARY = {"summary": "Road works", "eligibility_verdict": "ELIGIBLE", "credit_guard_active": False,
                   "disqualification_reasons": ["Bid Capacity Shortfall"], "profile_completeness_pct": 80}


async def _setup(balance: int = 200) -> tuple[uuid.UUID, uuid.UUID, dict, uuid.UUID]:
    """Tenant + user + a ready tender that already has eligibility output stored (as an old free run left)."""
    tenant_id, user_id, tid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Paywall Infra", credit_balance=balance))
        await db.flush()
        db.add(User(id=user_id, tenant_id=tenant_id, role="owner", email=f"pw_{uuid.uuid4().hex[:8]}@example.in",
                    password_hash=hash_password("Password123!")))
        db.add(Tender(id=tid, tenant_id=tenant_id, title="Paywalled tender", status="ready", readiness_score=82,
                      summary_jsonb=dict(VERDICT_SUMMARY)))
        await db.flush()
        req = TenderRequirement(tenant_id=tenant_id, tender_id=tid, category="financial", title="Turnover >= 2 Cr")
        db.add(req)
        await db.flush()
        db.add(ComplianceResult(tenant_id=tenant_id, tender_id=tid, requirement_id=req.id, status="NON_COMPLIANT",
                                rationale="Turnover below threshold"))
        db.add(GeneratedDocument(tenant_id=tenant_id, tender_id=tid, doc_type="cover_letter", status="draft",
                                 sections_jsonb={"cover_letter": "x"}))
        await db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(user_id, tenant_id, 'owner')}"}
    return tenant_id, user_id, headers, tid


async def _charge(tenant_id, user_id, stage, tid):
    async with db_session() as db:
        await credits.charge(db, tenant_id, user_id, stage, tid)
        await db.commit()


def _assert_locked(res, stage: str, cost: int):
    assert res.status_code == 402, res.text
    assert res.json()["detail"] == {"code": "stage_locked", "stage": stage, "required": cost,
                                    "message": credits.STAGE_LOCKED_MESSAGES[stage]}


@pytest.mark.asyncio
async def test_eligibility_results_locked_until_paid():
    tenant_id, user_id, headers, tid = await _setup()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        _assert_locked(await c.get(f"/api/compliance/{tid}", headers=headers), "eligibility", 25)
        _assert_locked(await c.get(f"/api/compliance/{tid}/pre-bid-queries", headers=headers), "eligibility", 25)
        assert (await c.get(f"/api/compliance/{uuid.uuid4()}", headers=headers)).status_code == 404

        item = next(t for t in (await c.get("/api/tenders", headers=headers)).json() if t["id"] == str(tid))
        detail = (await c.get(f"/api/tenders/{tid}", headers=headers)).json()
        for t in (item, detail):
            assert t["readiness_score"] is None
            assert t["summary"] == {"summary": "Road works"}
            assert t["unlocked_stages"] == []
        assert detail["compliance_results"] == [] and detail["generated_documents"] == []

        await _charge(tenant_id, user_id, "eligibility", tid)
        checked = await c.get(f"/api/compliance/{tid}", headers=headers)
        assert checked.status_code == 200
        pre_bid = await c.get(f"/api/compliance/{tid}/pre-bid-queries", headers=headers)
        assert pre_bid.status_code == 200 and pre_bid.json()["total_queries"] == 1
        detail = (await c.get(f"/api/tenders/{tid}", headers=headers)).json()
        # Now shown, and worked out again: the saved "ELIGIBLE, 82" of the old run has no turnover behind it.
        for key in ("eligibility_verdict", "disqualification_reasons"):
            assert detail["summary"][key] == checked.json()[key]
        assert detail["readiness_score"] == checked.json()["readiness_score"]
        assert detail["summary"]["eligibility_verdict"] != "ELIGIBLE"
        assert len(detail["compliance_results"]) == 1
        assert detail["generated_documents"] == []  # bid_file still locked


@pytest.mark.asyncio
async def test_bid_file_outputs_and_final_check_locked_until_paid(monkeypatch):
    from app.services.bid_compiler import BidCompilerService

    async def no_llm_audit(self, **kwargs):
        return []

    monkeypatch.setattr(BidCompilerService, "run_two_layer_audit", no_llm_audit)
    tenant_id, user_id, headers, tid = await _setup()
    async with db_session() as db:
        gen_id = (await db.execute(select(GeneratedDocument.id).where(GeneratedDocument.tender_id == tid))).scalar_one()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        _assert_locked(await c.get(f"/api/generation/{tid}/documents", headers=headers), "bid_file", 60)
        _assert_locked(await c.get(f"/api/generation/{tid}/download/{gen_id}", headers=headers), "bid_file", 60)
        _assert_locked(await c.post(f"/api/generation/{tid}/audit", headers=headers), "bid_file", 60)

        await _charge(tenant_id, user_id, "bid_file", tid)
        balance_before = await _balance(tenant_id)
        assert len((await c.get(f"/api/generation/{tid}/documents", headers=headers)).json()) == 1
        audit = await c.post(f"/api/generation/{tid}/audit", headers=headers)
        again = await c.post(f"/api/generation/{tid}/audit", headers=headers)
        assert audit.status_code == 200 and again.status_code == 200
        assert await _balance(tenant_id) == balance_before  # the final check is included in bid_file
        detail = (await c.get(f"/api/tenders/{tid}", headers=headers)).json()
        assert len(detail["generated_documents"]) == 1


async def _balance(tenant_id) -> int:
    async with db_session() as db:
        return (await db.execute(select(Tenant.credit_balance).where(Tenant.id == tenant_id))).scalar_one()


@pytest.mark.asyncio
async def test_ingestion_never_runs_eligibility_for_free(monkeypatch):
    """Eligibility runs after ingestion only when it is already paid (a free re-run of a paid stage)."""
    tenant_id, user_id, headers, tid = await _setup()
    calls: list[uuid.UUID] = []

    async def fake_ingest(self, **kwargs):
        return {"pages": 1, "chunks": 1}

    async def fake_eval(db, tender_id, tenant_id):
        calls.append(tender_id)
        return {}

    from app.api import compliance
    from app.services.storage import get_storage_backend, make_storage_key

    monkeypatch.setattr(ingestion.IngestionEngine, "ingest_document", fake_ingest)
    monkeypatch.setattr(compliance, "evaluate_compliance_for_tenant", fake_eval)
    key = make_storage_key(tenant_id, tid, "nit.pdf")
    await get_storage_backend().put(key, b"%PDF-1.4 test", "application/pdf")
    async with db_session() as db:
        doc = TenderDocument(tenant_id=tenant_id, tender_id=tid, filename="nit.pdf", doc_category="nit",
                             storage_key=key, processing_status="queued")
        db.add(doc)
        await db.commit()
    kwargs = dict(tenant_id=str(tenant_id), tender_id=str(tid), doc_id=str(doc.id), storage_key=key,
                  filename="nit.pdf", doc_category="nit")

    await ingestion.run_direct_ingestion(**kwargs)
    assert calls == []
    await _charge(tenant_id, user_id, "eligibility", tid)
    await ingestion.run_direct_ingestion(**kwargs)
    assert calls == [tid]


@pytest.mark.asyncio
async def test_company_document_reads_are_free_but_capped(monkeypatch):
    monkeypatch.setattr(get_settings(), "company_doc_reads_per_day", 2)
    tenant_id, _, headers, _ = await _setup(balance=0)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        codes = []
        for i in range(3):
            res = await c.post("/api/company/documents", headers=headers, data={"category": "financial"},
                               files={"file": (f"note_{i}.txt", b"GST", "text/plain")})
            codes.append(res.status_code)
    assert codes == [201, 201, 429]
    assert res.json()["detail"] == {"code": "daily_limit",
                                    "message": "You can add up to 2 documents a day. Try again tomorrow."}
    async with db_session() as db:
        rows = (await db.execute(select(CreditLedgerEntry).where(
            CreditLedgerEntry.tenant_id == tenant_id, CreditLedgerEntry.operation_type == "company_doc_read"
        ))).scalars().all()
    assert len(rows) == 2 and all(r.credits_delta == 0 for r in rows)
    assert await _balance(tenant_id) == 0  # free


@pytest.mark.asyncio
async def test_company_doc_cap_is_race_safe():
    import asyncio

    tenant_id, _, _, _ = await _setup()

    async def one():
        async with db_session() as db:
            try:
                return await credits.record_company_doc_read(db, tenant_id, 3)
            except Exception as exc:  # HTTPException 429
                return getattr(exc, "status_code", exc)

    results = await asyncio.gather(*[one() for _ in range(6)])
    assert sorted(r for r in results if isinstance(r, int) and r < 100) == [1, 2, 3]
    assert results.count(429) == 3
