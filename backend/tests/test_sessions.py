"""
BidBharo — Server-side logout and token revocation (users.token_version, JWT claim `tv`) and
suspended-tenant enforcement in get_current_user. Real local Postgres.
"""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update

from app.core.database import get_session_factory
from app.core.security import create_access_token, decode_token
from app.main import create_app
from app.models import Tenant, User

app = create_app()
db_session = get_session_factory()

SESSION_EXPIRED = {"code": "session_expired", "message": "Your session has ended. Please sign in again."}


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


async def _register(c: AsyncClient) -> tuple[str, str]:
    email = f"sess_{uuid.uuid4().hex[:8]}@example.in"
    res = await c.post("/api/auth/register",
                       json={"email": email, "password": "OldPassword123!", "company_name": "Session Infra"})
    assert res.status_code == 201, res.text
    return email, res.json()["access_token"]


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_logout_revokes_every_device():
    async with _client() as c:
        email, phone = await _register(c)
        assert decode_token(phone).tv == 0
        login = await c.post("/api/auth/login", json={"email": email, "password": "OldPassword123!"})
        laptop = login.json()["access_token"]
        assert (await c.get("/api/auth/me", headers=_auth(laptop))).status_code == 200

        out = await c.post("/api/auth/logout", headers=_auth(laptop))
        assert out.status_code == 200 and out.json()["success"] is True

        for token in (laptop, phone):
            res = await c.get("/api/auth/me", headers=_auth(token))
            assert res.status_code == 401 and res.json()["detail"] == SESSION_EXPIRED
        assert (await c.post("/api/auth/logout", headers=_auth(laptop))).status_code == 401

        fresh = (await c.post("/api/auth/login", json={"email": email, "password": "OldPassword123!"})).json()
        assert decode_token(fresh["access_token"]).tv == 1
        assert (await c.get("/api/auth/me", headers=_auth(fresh["access_token"]))).status_code == 200


@pytest.mark.asyncio
async def test_password_reset_revokes_tokens():
    async with _client() as c:
        email, token = await _register(c)
        with patch("app.services.email_service.EmailService.verify_otp", new_callable=AsyncMock) as verify:
            verify.return_value = (True, "Valid OTP")
            res = await c.post("/api/auth/reset-password",
                               json={"email": email, "otp": "123456", "new_password": "NewPassword888!"})
        assert res.status_code == 200
        res = await c.get("/api/auth/me", headers=_auth(token))
        assert res.status_code == 401 and res.json()["detail"]["code"] == "session_expired"
        login = await c.post("/api/auth/login", json={"email": email, "password": "NewPassword888!"})
        assert (await c.get("/api/auth/me", headers=_auth(login.json()["access_token"]))).status_code == 200


@pytest.mark.asyncio
async def test_suspended_tenant_and_deleted_user():
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Suspend Infra"))
        await db.flush()
        db.add(User(id=user_id, tenant_id=tenant_id, role="owner", email=f"susp_{uuid.uuid4().hex[:8]}@example.in"))
        await db.commit()
    token = create_access_token(user_id, tenant_id, "owner")
    async with _client() as c:
        assert (await c.get("/api/tenders", headers=_auth(token))).status_code == 200
        async with db_session() as db:
            await db.execute(update(Tenant).where(Tenant.id == tenant_id).values(is_active=False))
            await db.commit()
        res = await c.get("/api/tenders", headers=_auth(token))
        assert res.status_code == 403 and res.json()["detail"]["code"] == "account_suspended"

        # A token for a user that does not exist (deleted) or with a forged tenant is a dead session.
        ghost = create_access_token(uuid.uuid4(), tenant_id, "owner")
        forged = create_access_token(user_id, uuid.uuid4(), "owner")
        for t in (ghost, forged):
            res = await c.get("/api/tenders", headers=_auth(t))
            assert res.status_code == 401 and res.json()["detail"]["code"] == "session_expired"
