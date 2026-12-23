"""Sliding sessions: a signed-in user is not logged out mid-week; an old or revoked token says why."""
from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
import jwt

from app.core.config import get_settings
from app.core.security import ALGORITHM, create_access_token, decode_token
from app.main import create_app

app = create_app()


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


async def _register(c):
    res = await c.post("/api/auth/register", json={
        "email": f"slide_{uuid.uuid4().hex[:8]}@example.in", "password": "OldPassword123!", "company_name": "Slide Infra"})
    assert res.status_code == 201, res.text
    return res.json()["access_token"], res.json()


def _claims(token: str) -> dict:
    return jwt.decode(token, options={"verify_signature": False})


def _aged(token: str, *, left: timedelta, started_ago: timedelta) -> str:
    """The same token with its expiry and session start moved, as if time had passed."""
    claims = _claims(token)
    claims["exp"] = datetime.now(UTC) + left
    claims["auth_at"] = int(time.time() - started_ago.total_seconds())
    return jwt.encode(claims, get_settings().app_secret_key, algorithm=ALGORITHM)


def _auth(t): return {"Authorization": f"Bearer {t}"}


@pytest.mark.asyncio
async def test_a_fresh_token_is_not_renewed_and_lasts_a_week():
    async with _client() as c:
        token, _ = await _register(c)
        claims = _claims(token)
        assert 6.9 < (claims["exp"] - time.time()) / 86400 <= 7.0
        res = await c.get("/api/auth/me", headers=_auth(token))
        assert res.status_code == 200 and "x-renewed-token" not in res.headers


@pytest.mark.asyncio
async def test_a_token_past_half_its_life_is_renewed_with_the_same_session_start():
    async with _client() as c:
        token, _ = await _register(c)
        old = _aged(token, left=timedelta(days=2), started_ago=timedelta(days=5))
        res = await c.get("/api/auth/me", headers=_auth(old))
        renewed = res.headers["x-renewed-token"]
        new = decode_token(renewed)
        assert (new.exp - datetime.now(UTC)).days >= 6
        assert abs(new.auth_at - _claims(old)["auth_at"]) <= 1  # the 30-day clock is not reset
        assert (await c.get("/api/auth/me", headers=_auth(renewed))).status_code == 200


@pytest.mark.asyncio
async def test_an_expired_token_says_so():
    async with _client() as c:
        token, _ = await _register(c)
        res = await c.get("/api/auth/me", headers=_auth(_aged(token, left=timedelta(seconds=-5), started_ago=timedelta(days=8))))
        assert res.status_code == 401 and res.json()["detail"]["code"] == "token_expired"
        res = await c.get("/api/auth/me", headers=_auth("garbage.token.value"))
        assert res.status_code == 401 and res.json()["detail"]["code"] == "token_invalid"


@pytest.mark.asyncio
async def test_cors_lets_the_browser_read_the_renewed_token():
    async with _client() as c:
        res = await c.options("/api/auth/me", headers={"Origin": "https://bidbharo.vercel.app",
                                                       "Access-Control-Request-Method": "GET"})
        token, _ = await _register(c)
        old = _aged(token, left=timedelta(days=1), started_ago=timedelta(days=6))
        res = await c.get("/api/auth/me", headers={**_auth(old), "Origin": "https://bidbharo.vercel.app"})
        assert "x-renewed-token" in res.headers.get("access-control-expose-headers", "").lower()


@pytest.mark.asyncio
async def test_the_thirty_day_limit_is_a_hard_stop_and_renewals_never_pass_it():
    async with _client() as c:
        token, _ = await _register(c)
        res = await c.get("/api/auth/me", headers=_auth(_aged(token, left=timedelta(days=5), started_ago=timedelta(days=31))))
        assert res.status_code == 401 and res.json()["detail"]["code"] == "session_expired"
        near = _aged(token, left=timedelta(days=1), started_ago=timedelta(days=29, hours=20))
        res = await c.get("/api/auth/me", headers=_auth(near))
        new = decode_token(res.headers["x-renewed-token"])
        assert new.exp <= datetime.fromtimestamp(new.auth_at, UTC) + timedelta(days=30, seconds=5)


@pytest.mark.asyncio
async def test_a_token_without_a_session_start_is_not_renewed():
    async with _client() as c:
        token, _ = await _register(c)
        claims = _claims(token)
        claims.pop("auth_at"); claims["exp"] = datetime.now(UTC) + timedelta(hours=1)
        old = jwt.encode(claims, get_settings().app_secret_key, algorithm=ALGORITHM)
        res = await c.get("/api/auth/me", headers=_auth(old))
        assert res.status_code == 200 and "x-renewed-token" not in res.headers


@pytest.mark.asyncio
async def test_the_role_comes_from_the_database_and_a_renewal_responses_are_not_cacheable():
    from sqlalchemy import update
    from app.core.database import get_session_factory
    from app.models import TenantMembership
    async with _client() as c:
        token, body = await _register(c)
        uid = _claims(token)["sub"]
        async with get_session_factory()() as db:
            await db.execute(update(TenantMembership).where(TenantMembership.user_id == uuid.UUID(uid)).values(role="viewer"))
            await db.commit()
        old = _aged(token, left=timedelta(days=1), started_ago=timedelta(days=6))
        res = await c.get("/api/auth/me", headers=_auth(old))
        assert decode_token(res.headers["x-renewed-token"]).role == "viewer"
        assert "no-store" in res.headers["cache-control"]
