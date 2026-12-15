"""
BidBharo — Newsletter (PLAN-4 A6): double opt-in, rate limit, token-only unsubscribe, signed tokens.
Brevo is mocked with respx; each test uses its own client IP (X-Forwarded-For) for the rate limit.
"""
from __future__ import annotations

import json
import time
import uuid

import httpx
import pytest
import respx
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.main import create_app
from app.models import NewsletterSubscriber
from app.services.email import tokens
from app.services.email.tokens import InvalidToken, make_token, read_token

BREVO_SEND = "https://api.brevo.com/v3/smtp/email"
app = create_app()
db_session = get_session_factory()


@pytest.fixture
def captured_brevo(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "brevo_api_key", "test-brevo-key")
    monkeypatch.setattr(s, "app_env", "development")
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(BREVO_SEND).mock(return_value=httpx.Response(201, json={"messageId": "<m@x>"}))
        mock.post("https://api.brevo.com/v3/contacts").mock(return_value=httpx.Response(201, json={"id": 7}))
        route.last_json = lambda: json.loads(route.calls[-1].request.content)
        yield route


def _client():
    ip = f"10.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}"
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers={"X-Forwarded-For": ip})


def _email() -> str:
    return f"nl_{uuid.uuid4().hex[:10]}@y.in"


async def _subscriber(email: str) -> NewsletterSubscriber | None:
    async with db_session() as db:
        return (await db.execute(select(NewsletterSubscriber).where(NewsletterSubscriber.email == email))
                ).scalar_one_or_none()


def test_token_round_trip_and_tamper():
    t = make_token("a@b.in", "newsletter_confirm")
    assert read_token(t, "newsletter_confirm", lambda s: "") == "a@b.in"
    with pytest.raises(InvalidToken):
        read_token(t, "newsletter_unsubscribe", lambda s: "")
    with pytest.raises(InvalidToken):
        read_token(t[:-2] + ("AA" if not t.endswith("AA") else "BB"), "newsletter_confirm", lambda s: "")
    with pytest.raises(InvalidToken):
        read_token(make_token("a@b.in", "p", salt="v1"), "p", lambda s: "v2")


def test_token_expires(monkeypatch):
    t = make_token("a@b.in", "p", ttl_days=1)
    later = time.time() + 2 * 86_400
    monkeypatch.setattr(tokens.time, "time", lambda: later)
    with pytest.raises(InvalidToken):
        read_token(t, "p", lambda s: "")


@pytest.mark.asyncio
async def test_subscribe_sends_confirmation_not_subscription(captured_brevo):
    email = _email()
    async with _client() as c:
        r = await c.post("/api/newsletter/subscribe", json={"email": email, "name": "<b>X</b>"})
    assert r.status_code == 202 and r.json()["status"] == "pending_confirmation"
    body = captured_brevo.last_json()
    assert "&lt;b&gt;X&lt;/b&gt;" in body["htmlContent"]
    assert "/api/newsletter/confirm?token=" in body["htmlContent"]
    assert (await _subscriber(email)).is_active is False


@pytest.mark.asyncio
async def test_confirm_activates_subscription(captured_brevo):
    email = _email()
    async with _client() as c:
        await c.post("/api/newsletter/subscribe", json={"email": email})
        bad = await c.get("/api/newsletter/confirm", params={"token": "nope"})
        ok = await c.get("/api/newsletter/confirm", params={"token": make_token(email, "newsletter_confirm")})
    assert bad.status_code == 400 and ok.status_code == 200
    assert (await _subscriber(email)).is_active is True


@pytest.mark.asyncio
async def test_unsubscribe_requires_valid_token(captured_brevo):
    email = _email()
    async with _client() as c:
        await c.post("/api/newsletter/subscribe", json={"email": email})
        await c.get("/api/newsletter/confirm", params={"token": make_token(email, "newsletter_confirm")})
        assert (await c.post("/api/newsletter/unsubscribe", json={"email": email})).status_code == 400
        assert (await c.post("/api/newsletter/unsubscribe", json={"token": "forged"})).status_code == 400
        assert (await _subscriber(email)).is_active is True
        r = await c.post("/api/newsletter/unsubscribe",
                         json={"token": make_token(email, "newsletter_unsubscribe")})
    assert r.status_code == 200
    assert (await _subscriber(email)).is_active is False


@pytest.mark.asyncio
async def test_subscribe_rate_limited(captured_brevo, monkeypatch):
    # The shared limiter is switched off under pytest; count with a stand-in that sees the route's real limits.
    from app.core import rate_limiter as rl
    seen: dict[str, int] = {}

    async def counting(key, max_requests, window_seconds):
        seen[key] = seen.get(key, 0) + 1
        assert (max_requests, window_seconds) == (3, 3600)
        return seen[key] <= max_requests, max(0, max_requests - seen[key]), 0 if seen[key] <= max_requests else 60

    monkeypatch.setattr(rl, "check_rate_limit", counting)
    async with _client() as c:
        for n in range(3):
            assert (await c.post("/api/newsletter/subscribe", json={"email": f"{n}_{_email()}"})).status_code == 202
        assert (await c.post("/api/newsletter/subscribe", json={"email": _email()})).status_code == 429
