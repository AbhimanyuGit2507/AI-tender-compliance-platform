"""
BidBharo — Admin credit adjustments (credits.admin_adjust + POST /api/admin/tenants/{id}/credits):
reject (never clamp) over-deduction, applied delta + reason + actor in the ledger, client idempotency key,
concurrency with customer charges. Real local Postgres.
"""
from __future__ import annotations

import asyncio
import uuid

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.database import get_session_factory
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.models import CreditLedgerEntry, Tenant, User
from app.services import credits

app = create_app()
db_session = get_session_factory()


async def _tenant(balance: int) -> uuid.UUID:
    """Tenant whose ledger already sums to its balance (one seed row)."""
    tenant_id = uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Adjust Infra", plan_tier="free", credit_balance=balance))
        await db.flush()
        db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type="signup_bonus", credits_delta=balance))
        await db.commit()
    return tenant_id


async def _admin() -> tuple[uuid.UUID, str]:
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Ops", plan_tier="free", credit_balance=0))
        await db.flush()
        db.add(User(id=user_id, tenant_id=tenant_id, role="admin", email=f"adm_{uuid.uuid4().hex[:8]}@example.in",
                    email_verified=True, password_hash=hash_password("Password123!")))
        await db.commit()
    return user_id, create_access_token(user_id, tenant_id, "admin")


async def _state(tenant_id) -> tuple[int, int, int]:
    async with db_session() as db:
        bal = (await db.execute(select(Tenant.credit_balance).where(Tenant.id == tenant_id))).scalar_one()
        total, n = (await db.execute(select(func.coalesce(func.sum(CreditLedgerEntry.credits_delta), 0),
                                            func.count()).where(CreditLedgerEntry.tenant_id == tenant_id))).one()
    return int(bal), int(total), int(n)


async def _post(token, tenant_id, body):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.post(f"/api/admin/tenants/{tenant_id}/credits", json=body,
                                 headers={"Authorization": f"Bearer {token}"})


def _key() -> str:
    return uuid.uuid4().hex[:16]


@pytest.mark.asyncio
async def test_admin_deduct_more_than_balance_is_rejected_not_clamped():
    tenant_id = await _tenant(30)
    _, token = await _admin()
    r = await _post(token, tenant_id, {"delta": -100, "reason": "Duplicate payment reversal", "idempotency_key": _key()})
    assert r.status_code == 409
    assert r.json()["detail"] == {"code": "insufficient_balance", "available": 30, "requested": -100}
    assert await _state(tenant_id) == (30, 30, 1)


@pytest.mark.asyncio
async def test_admin_adjust_writes_applied_delta_and_reason():
    tenant_id = await _tenant(30)
    admin_id, token = await _admin()
    reason = "Refund for failed tender read"
    r = await _post(token, tenant_id, {"delta": -30, "reason": reason, "idempotency_key": _key()})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["old_balance"], body["new_balance"], body["replayed"]) == (30, 0, False)
    assert body["tenant_id"] == str(tenant_id)
    async with db_session() as db:
        row = (await db.execute(select(CreditLedgerEntry).where(
            CreditLedgerEntry.id == uuid.UUID(body["ledger_id"])))).scalar_one()
    assert (row.credits_delta, row.reason, row.actor_user_id) == (-30, reason, admin_id)
    assert row.operation_type == "admin_deduct"
    assert await _state(tenant_id) == (0, 0, 2)


@pytest.mark.asyncio
async def test_admin_adjust_replay_with_same_key_returns_original():
    tenant_id = await _tenant(30)
    _, token = await _admin()
    body = {"delta": 50, "reason": "Goodwill for outage", "idempotency_key": _key()}
    first, second = await _post(token, tenant_id, body), await _post(token, tenant_id, body)
    assert (first.status_code, second.status_code) == (200, 200)
    assert first.json()["replayed"] is False and second.json()["replayed"] is True
    assert second.json()["ledger_id"] == first.json()["ledger_id"]
    assert second.json()["new_balance"] == 80
    assert await _state(tenant_id) == (80, 80, 2)


@pytest.mark.asyncio
async def test_admin_adjust_concurrent_with_charge_keeps_ledger_equal_to_balance():
    tenant_id = await _tenant(30)
    admin_id, _ = await _admin()

    async def charge():
        async with db_session() as db:
            await credits.charge(db, tenant_id, None, "eligibility", uuid.uuid4())
            await db.commit()

    async def adjust():
        async with db_session() as db:
            await credits.admin_adjust(db, tenant_id, admin_id, 50, "Concurrent top-up", _key())
            await db.commit()

    for _ in range(20):
        results = await asyncio.gather(charge(), adjust(), return_exceptions=True)
        for res in results:
            assert res is None or (isinstance(res, HTTPException) and res.status_code == 402), res
        bal, total, _n = await _state(tenant_id)
        assert bal == total


@pytest.mark.asyncio
async def test_admin_adjust_rejects_zero_and_huge_delta():
    tenant_id = await _tenant(30)
    _, token = await _admin()
    for delta in (0, 100001, -100001):
        r = await _post(token, tenant_id, {"delta": delta, "reason": "Out of range test", "idempotency_key": _key()})
        assert r.status_code == 422, delta
    r = await _post(token, tenant_id, {"delta": 5, "reason": "short", "idempotency_key": _key()})
    assert r.status_code == 422
    r = await _post(token, tenant_id, {"delta": 5, "reason": "Long enough reason", "idempotency_key": "bad key!"})
    assert r.status_code == 422
    assert await _state(tenant_id) == (30, 30, 1)


@pytest.mark.asyncio
async def test_admin_adjust_unknown_tenant_is_404():
    _, token = await _admin()
    r = await _post(token, uuid.uuid4(), {"delta": 5, "reason": "Long enough reason", "idempotency_key": _key()})
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_plans_top_up_is_gone():
    _, token = await _admin()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r = await client.post("/api/plans/top-up", json={"credits": 100},
                              headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 410
    assert r.json()["detail"]["code"] == "use_admin_credits"
