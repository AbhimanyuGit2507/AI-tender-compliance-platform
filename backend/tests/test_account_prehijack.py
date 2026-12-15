"""Pre-hijack: someone registers a victim's email with their own password; when the real owner later proves
the mailbox (OTP or Google), the attacker's password and tokens must not survive."""
from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import create_app
from app.services.email_service import get_email_service

app = create_app()


def _client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _prehijacked(c):
    email = f"victim_{uuid.uuid4().hex[:8]}@example.in"
    r = await c.post("/api/auth/register", json={"email": email, "password": "AttackerPass123!", "company_name": "Victim Infra"})
    assert r.status_code == 201, r.text
    return email, r.json()


@pytest.mark.asyncio
async def test_otp_verification_clears_attacker_password_and_tokens():
    async with _client() as c:
        email, reg = await _prehijacked(c)
        attacker_token = reg.get("access_token")
        await get_email_service().save_otp(email, "135790", purpose="login")
        ok = await c.post("/api/auth/otp/verify", json={"email": email, "otp": "135790"})
        assert ok.status_code == 200, ok.text
        login = await c.post("/api/auth/login", json={"email": email, "password": "AttackerPass123!"})
        assert login.status_code in (400, 401), login.text
        if attacker_token:
            me = await c.get("/api/auth/me", headers={"Authorization": f"Bearer {attacker_token}"})
            assert me.status_code == 401
        # the real owner's fresh token works
        me2 = await c.get("/api/auth/me", headers={"Authorization": f"Bearer {ok.json()['access_token']}"})
        assert me2.status_code == 200


@pytest.mark.asyncio
async def test_verified_user_keeps_password_on_otp_login():
    async with _client() as c:
        email, _ = await _prehijacked(c)
        await get_email_service().save_otp(email, "111222", purpose="login")
        assert (await c.post("/api/auth/otp/verify", json={"email": email, "otp": "111222"})).status_code == 200
        # a second OTP login on the now-verified account must not touch credentials again (no password to lose)
        await get_email_service().save_otp(email, "333444", purpose="login")
        assert (await c.post("/api/auth/otp/verify", json={"email": email, "otp": "333444"})).status_code == 200
