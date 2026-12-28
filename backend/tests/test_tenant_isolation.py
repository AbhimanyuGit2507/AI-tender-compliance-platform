"""
BidBharo — Tenant isolation (IDOR) tests, bid pipeline PATCH, and attaching documents.
Real local Postgres; no LLM or network calls.
"""
from __future__ import annotations

import asyncio
import io
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from openpyxl import Workbook
from sqlalchemy import select

from app.services import jobs as jobs_svc
from app.api import tenders as tenders_api
from app.core.database import get_session_factory
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.models import BOQItem, Tenant, Tender, TenderDocument, User

app = create_app()
db_session = get_session_factory()


async def _user(balance: int = 100) -> tuple[uuid.UUID, dict]:
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Iso Infra", plan_tier="free", credit_balance=balance))
        await db.flush()
        db.add(User(id=user_id, tenant_id=tenant_id, email=f"iso_{uuid.uuid4().hex[:8]}@example.in",
                    password_hash=hash_password("Password123!"), role="owner", is_anonymous=False))
        await db.commit()
    return tenant_id, {"Authorization": f"Bearer {create_access_token(user_id, tenant_id, 'owner')}"}


async def _tender(tenant_id: uuid.UUID) -> uuid.UUID:
    tid = uuid.uuid4()
    async with db_session() as db:
        db.add(Tender(id=tid, tenant_id=tenant_id, title="A's private tender", status="ready"))
        await db.flush()
        db.add(TenderDocument(tenant_id=tenant_id, tender_id=tid, filename="nit.pdf", doc_category="nit",
                              storage_key=f"{tenant_id}/{tid}/nit.pdf", processing_status="done"))
        await db.commit()
    return tid


async def _pay_read(tenant_id: uuid.UUID, tid: uuid.UUID) -> None:
    """Pay the tender's read stage the normal way (ledger debit), as an upload would have."""
    from app.services import credits as credits_svc
    async with db_session() as db:
        user_id = (await db.execute(select(User.id).where(User.tenant_id == tenant_id))).scalars().first()
        await credits_svc.charge(db, tenant_id, user_id, "read", tender_id=tid, use_daily_pass=False)
        await db.commit()


@pytest.mark.asyncio
async def test_user_b_cannot_read_change_or_delete_user_a_tender():
    a_tenant, a_auth = await _user()
    _, b_auth = await _user()
    tid = await _tender(a_tenant)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.get(f"/api/tenders/{tid}")).status_code == 401  # no token: no unscoped read
        assert (await c.get(f"/api/tenders/{tid}", headers=b_auth)).status_code == 404
        assert (await c.patch(f"/api/tenders/{tid}", headers=b_auth, json={"bid_stage": "dropped"})).status_code == 404
        assert (await c.delete(f"/api/tenders/{tid}", headers=b_auth)).status_code == 404
        assert (await c.get(f"/api/tenders/{tid}/pages/1/image", headers=b_auth)).status_code == 404
        assert (await c.get(f"/api/tenders/{tid}/pages/1/image")).status_code == 401
        token = a_auth["Authorization"].split()[1]
        # query-string tokens are not accepted
        assert (await c.get(f"/api/tenders/{tid}/pages/1/image?token={token}")).status_code == 401
        assert (await c.get(f"/api/tenders/{tid}/status", headers=b_auth)).status_code == 404
        assert (await c.post(f"/api/tenders/{tid}/documents", headers=b_auth,
                             files={"files": ("boq.xlsx", b"PK", "application/octet-stream")})).status_code == 404
        assert (await c.get(f"/api/tenders/{tid}", headers=a_auth)).status_code == 200

    async with db_session() as db:
        t = await db.get(Tender, tid)
        assert t is not None and t.tenant_id == a_tenant and t.bid_stage == "new"


@pytest.mark.asyncio
async def test_user_b_cannot_migrate_user_a_tenders():
    a_tenant, _ = await _user()
    _, b_auth = await _user()
    tid = await _tender(a_tenant)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        res = await c.post("/api/auth/migrate", headers=b_auth, json={"guest_tender_id": str(tid)})
    assert res.status_code == 200 and res.json()["success"] is False
    async with db_session() as db:
        assert (await db.get(Tender, tid)).tenant_id == a_tenant


@pytest.mark.asyncio
async def test_patch_bid_pipeline_fields():
    a_tenant, a_auth = await _user()
    tid = await _tender(a_tenant)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        bad = await c.patch(f"/api/tenders/{tid}", headers=a_auth, json={"bid_stage": "maybe"})
        assert bad.status_code == 422
        res = await c.patch(f"/api/tenders/{tid}", headers=a_auth, json={
            "bid_stage": "submitted", "notes": "EMD BG sent", "title": "Renamed",
            "outcome": {"rank": "L2", "our_quote_inr": 1000.0, "winning_quote_inr": 950.0},
        })
        assert res.status_code == 200
        body = res.json()
        assert body["bid_stage"] == "submitted" and body["submitted_at"] and body["bid_stage_updated_at"]
        assert body["notes"] == "EMD BG sent" and body["title"] == "Renamed"
        assert body["outcome"] == {"rank": 2, "our_quote_inr": 1000.0, "winning_quote_inr": 950.0}
        assert body["unlocked_stages"] == []
        listed = (await c.get("/api/tenders", headers=a_auth)).json()
    item = next(t for t in listed if t["id"] == str(tid))
    assert item["bid_stage"] == "submitted" and item["notes"] == "EMD BG sent" and "unlocked_stages" in item


@pytest.mark.asyncio
async def test_attach_boq_to_existing_tender_is_free_and_ingests_only_new_doc(monkeypatch):
    monkeypatch.setattr("app.services.redis_events.is_redis_available", lambda: False)
    a_tenant, a_auth = await _user(balance=40)
    tid = await _tender(a_tenant)
    await _pay_read(a_tenant, tid)

    wb = Workbook()
    ws = wb.active
    ws.append(["Item", "Description", "Unit", "Qty", "Rate", "Amount"])
    ws.append(["1.1", "Earthwork in excavation", "cum", 120, 250, 30000])
    buf = io.BytesIO()
    wb.save(buf)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        bad = await c.post(f"/api/tenders/{tid}/documents", headers=a_auth,
                           files={"files": ("notes.txt", b"hello", "text/plain")})
        assert bad.status_code == 400
        res = await c.post(f"/api/tenders/{tid}/documents", headers=a_auth, data={"category": "boq"},
                           files={"files": ("schedule.xlsx", buf.getvalue(), "application/octet-stream")})
        assert res.status_code == 202
        body = res.json()
        assert body["tender_id"] == str(tid) and body["status"] == "processing"
        assert [d["category"] for d in body["documents"]] == ["boq"]
        await jobs_svc.drain(tid)

    async with db_session() as db:
        items = (await db.execute(select(BOQItem).where(BOQItem.tender_id == tid))).scalars().all()
        tenant = await db.get(Tenant, a_tenant)
        tender = await db.get(Tender, tid)
    assert [i.description for i in items] == ["Earthwork in excavation"]
    assert tenant.credit_balance == 25  # 40 - 15 for the read; attaching charged nothing
    assert tender.status == "ready"


@pytest.mark.asyncio
async def test_guest_trial_tender_is_claimable_only_with_its_session_secret(monkeypatch):
    import fitz
    from app.services.llm_router import LLMResponse, LLMRouter

    async def _generate(self, tier, prompt=None, **kw):
        return LLMResponse(content='{"summary": "Road works NIT", "key_requirements": ["Turnover 5 Cr"], '
                                   '"key_risks": [], "compliance_score": 70, "readiness_label": "Strong"}',
                           model_id="fake", tier=tier, input_tokens=1, output_tokens=1, latency_ms=1, cost_inr=0.0)
    monkeypatch.setattr(LLMRouter, "generate", _generate)

    doc = fitz.open()
    doc.new_page().insert_text((50, 100), "NOTICE INVITING TENDER for road works")
    pdf = doc.tobytes()
    a_tenant, a_auth = await _user()
    _, b_auth = await _user()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        trial = await c.post("/api/trial/analyze", headers={"User-Agent": f"pytest-{uuid.uuid4().hex}"},
                             files={"file": ("guest_nit.pdf", io.BytesIO(pdf), "application/pdf")})
        assert trial.status_code == 200, trial.text
        body = trial.json()
        tid, secret = body["tender_id"], body["anon_session_id"]
        assert uuid.UUID(tid) and len(secret) >= 32

        # A bare tender id, or a wrong secret, claims nothing
        r1 = await c.post("/api/auth/migrate", headers=b_auth, json={"guest_tender_id": tid})
        r2 = await c.post("/api/auth/migrate", headers=b_auth,
                          json={"guest_tender_id": tid, "anon_session_id": "0" * 48})
        assert r1.json()["success"] is False and r2.json()["success"] is False

        ok = await c.post("/api/auth/migrate", headers=a_auth, json={"guest_tender_id": tid, "anon_session_id": secret})
        assert ok.status_code == 200 and ok.json()["success"] is True
        assert ok.json()["primary_tender_id"] == tid

    async with db_session() as db:
        t = await db.get(Tender, uuid.UUID(tid))
        assert t.tenant_id == a_tenant and t.status == "pending"  # its full read starts with the free one of the day
        docs = (await db.execute(select(TenderDocument).where(TenderDocument.tender_id == t.id))).scalars().all()
        assert [d.tenant_id for d in docs] == [a_tenant]


@pytest.mark.asyncio
async def test_attach_corrigendum_detects_grounded_changes(monkeypatch):
    import json as _json

    import fitz
    from app.services.llm_router import LLMResponse, LLMRouter

    monkeypatch.setattr("app.services.redis_events.is_redis_available", lambda: False)
    changes = {"changes": [
        {"field_name": "Bid submission end date", "original_text": "30-Nov-2026",
         "updated_text": "The last date of bid submission is extended to 15-Dec-2026 15:00 hrs",
         "impact_type": "deadline_extension", "impact_summary": "Two more weeks to bid.", "requirement_index": None},
        {"field_name": "Invented", "original_text": "", "updated_text": "Turnover requirement waived entirely for all",
         "impact_type": "major", "impact_summary": "hallucinated", "requirement_index": None},
    ]}

    async def _complete(self, tier, messages, **kw):
        return LLMResponse(content=_json.dumps(changes), model_id="fake", tier=tier, input_tokens=1,
                           output_tokens=1, latency_ms=1, cost_inr=0.0)
    monkeypatch.setattr(LLMRouter, "complete", _complete)

    a_tenant, a_auth = await _user()
    tid = await _tender(a_tenant)
    await _pay_read(a_tenant, tid)
    doc = fitz.open()
    doc.new_page().insert_text((50, 100), "CORRIGENDUM No. 1\nThe last date of bid submission is extended to "
                                          "15-Dec-2026 15:00 hrs.\nAll other terms and conditions of the NIT remain "
                                          "unchanged and bidders are requested to note the revised schedule carefully.")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        res = await c.post(f"/api/tenders/{tid}/documents", headers=a_auth, data={"category": "corrigendum"},
                           files={"files": ("addendum_1.pdf", doc.tobytes(), "application/pdf")})
        assert res.status_code == 202 and res.json()["documents"][0]["category"] == "corrigendum"
        await jobs_svc.drain(tid)
        diffs = (await c.get(f"/api/corrigendum/{tid}", headers=a_auth)).json()

    assert [d["field_name"] for d in diffs] == ["Bid submission end date"]  # ungrounded change dropped
    assert diffs[0]["impact_type"] == "deadline_extension"


@pytest.mark.asyncio
async def test_attach_requires_the_read_stage_to_be_paid(monkeypatch):
    """A tender whose read was refunded (or never paid) must not ingest new files for free."""
    monkeypatch.setattr("app.services.redis_events.is_redis_available", lambda: False)
    a_tenant, a_auth = await _user(balance=40)
    tid = await _tender(a_tenant)
    import fitz
    doc = fitz.open()
    doc.new_page().insert_text((50, 100), "Addendum text for the tender.")
    files = {"files": ("addendum.pdf", doc.tobytes(), "application/pdf")}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        locked = await c.post(f"/api/tenders/{tid}/documents", headers=a_auth, data={"category": "corrigendum"}, files=files)
        assert locked.status_code == 402 and locked.json()["detail"]["code"] == "stage_locked"
        assert locked.json()["detail"]["stage"] == "read"
        await _pay_read(a_tenant, tid)
        ok = await c.post(f"/api/tenders/{tid}/documents", headers=a_auth, data={"category": "corrigendum"}, files=files)
        assert ok.status_code == 202
        await jobs_svc.drain(tid)
