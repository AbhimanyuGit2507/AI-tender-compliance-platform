"""
BidBharo — Server-side credit metering (app/services/credits.py) and its HTTP surface.
Real local Postgres; no LLM or network calls.
"""
from __future__ import annotations

import asyncio
import io
import uuid

import fitz
import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.services import jobs as jobs_svc
from app.api import tenders as tenders_api
from app.core.database import get_session_factory
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.models import CreditLedgerEntry, Tenant, Tender, User
from app.services import credits

app = create_app()
db_session = get_session_factory()


async def _tenant(balance: int, anonymous: bool = False) -> tuple[uuid.UUID, uuid.UUID, str]:
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Meter Infra", plan_tier="free", credit_balance=balance))
        await db.flush()
        db.add(User(id=user_id, tenant_id=tenant_id, is_anonymous=anonymous, role="owner",
                    email=None if anonymous else f"meter_{uuid.uuid4().hex[:8]}@example.in",
                    password_hash=None if anonymous else hash_password("Password123!")))
        await db.commit()
    return tenant_id, user_id, create_access_token(user_id, tenant_id, "owner", is_anonymous=anonymous)


async def _tender(tenant_id: uuid.UUID, status: str = "ready") -> uuid.UUID:
    tid = uuid.uuid4()
    async with db_session() as db:
        db.add(Tender(id=tid, tenant_id=tenant_id, title="Metered tender", status=status))
        await db.commit()
    return tid


async def _balance(tenant_id: uuid.UUID) -> int:
    async with db_session() as db:
        return (await db.execute(select(Tenant.credit_balance).where(Tenant.id == tenant_id))).scalar_one()


async def _charge(tenant_id, user_id, stage, tender_id):
    async with db_session() as db:
        res = await credits.charge(db, tenant_id, user_id, stage, tender_id)
        await db.commit()
        return res


@pytest.mark.asyncio
async def test_charge_debits_atomically_and_is_idempotent_per_tender():
    tenant_id, user_id, _ = await _tenant(100)
    tender_id = await _tender(tenant_id)

    first = await _charge(tenant_id, user_id, "eligibility", tender_id)
    assert (first.cost, first.balance, first.idempotent) == (25, 75, False)

    again = await _charge(tenant_id, user_id, "eligibility", tender_id)
    assert (again.cost, again.balance, again.idempotent) == (0, 75, True)
    assert await _balance(tenant_id) == 75

    async with db_session() as db:
        row = (await db.execute(select(CreditLedgerEntry).where(
            CreditLedgerEntry.idempotency_key == f"debit:{tenant_id}:{tender_id}:stage2_eligibility"))).scalar_one()
        assert row.credits_delta == -25
        unlocked = await credits.unlocked_stages(db, tenant_id, [tender_id])
    assert unlocked[tender_id] == ["eligibility"]


@pytest.mark.asyncio
async def test_insufficient_credits_raises_structured_402_and_keeps_balance():
    tenant_id, user_id, _ = await _tenant(10)
    tender_id = await _tender(tenant_id)
    with pytest.raises(HTTPException) as exc:
        await _charge(tenant_id, user_id, "bid_file", tender_id)
    assert exc.value.status_code == 402
    assert exc.value.detail == {
        "code": "insufficient_credits",
        "message": exc.value.detail["message"],
        "required": 60,
        "available": 10,
        "stage": "stage3_compile",
    }
    assert await _balance(tenant_id) == 10


@pytest.mark.asyncio
async def test_concurrent_charges_never_overdraw():
    tenant_id, user_id, _ = await _tenant(60)
    tender_ids = [await _tender(tenant_id) for _ in range(5)]
    results = await asyncio.gather(
        *[_charge(tenant_id, user_id, "eligibility", t) for t in tender_ids], return_exceptions=True
    )
    ok = [r for r in results if isinstance(r, credits.ChargeResult)]
    rejected = [r for r in results if isinstance(r, HTTPException) and r.status_code == 402]
    assert len(ok) == 2 and len(rejected) == 3
    assert await _balance(tenant_id) == 10


@pytest.mark.asyncio
async def test_refund_happens_once_and_reopens_the_stage():
    tenant_id, user_id, _ = await _tenant(100)
    tender_id = await _tender(tenant_id)
    await _charge(tenant_id, user_id, "bid_file", tender_id)
    assert await _balance(tenant_id) == 40

    async with db_session() as db:
        assert await credits.refund(db, tenant_id, tender_id, "bid_file", "test") == 60
        await db.commit()
    async with db_session() as db:
        assert await credits.refund(db, tenant_id, tender_id, "bid_file", "test") == 0
        await db.commit()
        assert (await credits.unlocked_stages(db, tenant_id, [tender_id]))[tender_id] == []
    assert await _balance(tenant_id) == 100

    again = await _charge(tenant_id, user_id, "bid_file", tender_id)  # re-locked, so charged again
    assert (again.cost, again.balance) == (60, 40)


@pytest.mark.asyncio
async def test_daily_free_pass_covers_first_read_and_is_returned_on_refund():
    tenant_id, user_id, _ = await _tenant(100)
    t1, t2 = await _tender(tenant_id), await _tender(tenant_id)

    first = await _charge(tenant_id, user_id, "read", t1)
    assert (first.cost, first.daily_pass_used) == (0, True)
    second = await _charge(tenant_id, user_id, "read", t2)
    assert (second.cost, second.daily_pass_used, second.balance) == (15, False, 85)

    async with db_session() as db:
        assert not await credits.daily_free_available(db, tenant_id)
        assert await credits.refund(db, tenant_id, t1, "read", "test") == 0
        await db.commit()
        assert await credits.daily_free_available(db, tenant_id)
        unlocked = await credits.unlocked_stages(db, tenant_id, [t1, t2])
    assert unlocked == {t1: [], t2: ["read"]}


@pytest.mark.asyncio
async def test_credits_endpoint_exposes_costs_and_daily_pass():
    _, _, token = await _tenant(42)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        res = await client.get("/api/plans/credits", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    body = res.json()
    assert body["available_credits"] == 42
    assert body["costs"] == {"read": 15, "eligibility": 25, "bid_file": 60, "question": 1, "documents": 10}
    assert body["daily_free_available"] is True


@pytest.mark.asyncio
async def test_question_endpoint_returns_402_detail_before_any_ai_call():
    tenant_id, _, token = await _tenant(0)
    tender_id = await _tender(tenant_id)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        res = await client.post(f"/api/rag/{tender_id}/query", headers={"Authorization": f"Bearer {token}"},
                                json={"question": "What is the EMD?"})
    assert res.status_code == 402
    assert res.json()["detail"]["code"] == "insufficient_credits"
    assert res.json()["detail"]["stage"] == "rag_query"


@pytest.mark.asyncio
async def test_upload_requires_registered_user():
    _, _, anon_token = await _tenant(100, anonymous=True)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        anon = await client.post("/api/tenders/upload", headers={"Authorization": f"Bearer {anon_token}"},
                                 files={"files": ("nit.pdf", b"%PDF-1.4", "application/pdf")})
        none = await client.post("/api/tenders/upload", files={"files": ("nit.pdf", b"%PDF-1.4", "application/pdf")})
    assert anon.status_code == 401 and none.status_code == 401


@pytest.mark.asyncio
async def test_scanned_pdf_upload_errors_and_refunds_read(monkeypatch):
    monkeypatch.setattr("app.services.redis_events.is_redis_available", lambda: False)
    tenant_id, user_id, token = await _tenant(100)
    await _charge(tenant_id, user_id, "read", await _tender(tenant_id))  # use up today's free pass

    doc = fitz.open()
    doc.new_page()  # image-only / blank page: no extractable text
    pdf = doc.tobytes()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        res = await client.post("/api/tenders/upload", headers={"Authorization": f"Bearer {token}"},
                                files={"files": ("scan_nit.pdf", io.BytesIO(pdf), "application/pdf")})
        assert res.status_code == 202
        assert res.json()["credits_charged"] == 15
        await jobs_svc.drain(uuid.UUID(res.json()["tender_id"]))
        detail = (await client.get(f"/api/tenders/{res.json()['tender_id']}",
                                   headers={"Authorization": f"Bearer {token}"})).json()

    assert detail["status"] == "error"
    assert detail["summary"]["credits_refunded"] == 15
    assert "scanned copy" in detail["documents"][0]["processing_error"]
    assert detail["unlocked_stages"] == []
    assert await _balance(tenant_id) == 100


# ── Transparency: ledger, per-stage billing, company doc counter ──

@pytest.mark.asyncio
async def test_ledger_page_kinds_and_balance_after():
    tenant_id, user_id, token = await _tenant(100)
    tender_id = await _tender(tenant_id)
    await _charge(tenant_id, user_id, "read", tender_id)          # daily free: 0
    await _charge(tenant_id, user_id, "eligibility", tender_id)   # -25 -> 75
    await _charge(tenant_id, user_id, "bid_file", tender_id)      # -60 -> 15
    async with db_session() as db:
        assert await credits.refund(db, tenant_id, tender_id, "bid_file", "compile_failed:X") == 60  # -> 75
        await db.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        res = await client.get("/api/plans/credits/ledger?page=1&page_size=2", headers={"Authorization": f"Bearer {token}"})
        res2 = await client.get("/api/plans/credits/ledger?page=2&page_size=2", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 4  # the daily-free marker row is hidden
    items = body["items"] + res2.json()["items"]
    assert [i["balance_after"] for i in items][0] == 75 == await _balance(tenant_id)
    # Walking newest -> oldest, each row's balance_after minus its delta is the next row's balance_after.
    for newer, older in zip(items, items[1:]):
        assert newer["balance_after"] - newer["delta"] == older["balance_after"]
    assert items[-1]["balance_after"] - items[-1]["delta"] == 100
    by_op = {i["operation_type"]: i for i in items}
    assert by_op["refund_stage3_compile"]["kind"] == "refund"
    assert by_op["refund_stage3_compile"]["reason"] == "compile_failed:X"
    assert by_op["stage2_eligibility"]["kind"] == "charge"
    assert by_op["stage2_eligibility"]["stage"] == "eligibility"
    assert by_op["stage2_eligibility"]["tender_title"] == "Metered tender"
    assert by_op["stage1_screening"]["kind"] == "free"


@pytest.mark.asyncio
async def test_ledger_balance_after_with_same_timestamp_rows():
    tenant_id, user_id, _ = await _tenant(50)
    tender_id = await _tender(tenant_id)
    async with db_session() as db:  # charge + refund in one transaction share created_at
        await credits.charge(db, tenant_id, user_id, "eligibility", tender_id)
        await credits.refund(db, tenant_id, tender_id, "eligibility", "eligibility_failed:X")
        await db.commit()
    async with db_session() as db:
        page = await credits.ledger_page(db, tenant_id, 1, 10)
    items = page["items"]
    assert len(items) == 2 and items[0]["created_at"] == items[1]["created_at"]
    assert items[0]["balance_after"] == 50
    assert items[1]["balance_after"] == 50 - items[0]["delta"]
    assert items[1]["balance_after"] - items[1]["delta"] == 50


@pytest.mark.asyncio
async def test_stage_billing_matches_unlocked_stages_and_ignores_refunds():
    tenant_id, user_id, _ = await _tenant(200)
    tender_id = await _tender(tenant_id)
    await _charge(tenant_id, user_id, "read", tender_id)          # daily free
    await _charge(tenant_id, user_id, "eligibility", tender_id)
    await _charge(tenant_id, user_id, "bid_file", tender_id)
    async with db_session() as db:
        await credits.refund(db, tenant_id, tender_id, "bid_file", "compile_failed:X")
        await db.commit()
        billing = await credits.stage_billing(db, tenant_id, tender_id)
        unlocked = (await credits.unlocked_stages(db, tenant_id, [tender_id]))[tender_id]
    assert billing["read"] == {"paid": True, "credits": 0, "daily_free": True}
    assert billing["eligibility"] == {"paid": True, "credits": 25, "daily_free": False}
    assert billing["bid_file"] == {"paid": False, "credits": 0, "daily_free": False}
    assert [k for k, v in billing.items() if v["paid"]] == unlocked


@pytest.mark.asyncio
async def test_company_doc_reads_used_counts_todays_slots():
    tenant_id, _, token = await _tenant(0)
    async with db_session() as db:
        await credits.record_company_doc_read(db, tenant_id, 30)
        await credits.record_company_doc_read(db, tenant_id, 30)
        assert await credits.company_doc_reads_used(db, tenant_id) == 2
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        res = await client.get("/api/plans/credits", headers={"Authorization": f"Bearer {token}"})
    assert (res.json()["company_doc_reads_used"], res.json()["company_doc_reads_limit"]) == (2, 30)
