"""
Shared test setup: make sure the local test DB has every table and every schema patch
(httpx.ASGITransport does not run the FastAPI lifespan, which normally does this).
"""
from __future__ import annotations

import asyncio
import os
import socket

import pytest

RUN_LIVE_TESTS = os.environ.get("RUN_LIVE_TESTS") == "1"
if not RUN_LIVE_TESTS:
    os.environ.setdefault("HF_HUB_OFFLINE", "1")  # embedding/reranker models come from the local cache
    os.environ["BREVO_API_KEY"] = ""  # email is "simulated": a developer's .env key must never send mail from a test


async def _ensure_schema() -> None:
    import app.models  # noqa: F401
    from app.core.database import Base, get_engine
    from app.core.schema_patches import apply_schema_patches, ensure_extensions

    engine = get_engine()
    await ensure_extensions(engine)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await apply_schema_patches(conn)
    await engine.dispose()


async def _db_now():
    from sqlalchemy import text
    from app.core.database import get_engine
    engine = get_engine()
    async with engine.connect() as conn:
        now = (await conn.execute(text("SELECT now()"))).scalar()
    await engine.dispose()
    return now


async def _drop_session_jobs(since) -> None:
    """Tests that only check an upload's response leave ingestion jobs queued; never leave them runnable."""
    from sqlalchemy import text
    from app.core.database import get_engine
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM jobs WHERE created_at >= :t"), {"t": since})
    await engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def _db_schema():
    asyncio.run(_ensure_schema())
    started = asyncio.run(_db_now())
    yield
    asyncio.run(_drop_session_jobs(started))


@pytest.fixture(autouse=True)
def _fresh_llm_router():
    """The LLM router caches httpx clients; a client bound to a previous test's (closed) event loop
    fails with 'Event loop is closed'. Give every test a fresh router."""
    from app.services import llm_router, pace
    llm_router._router = None
    pace.reset()  # limits learned from another test's provider
    yield
    llm_router._router = None


@pytest.fixture(autouse=True)
def _google_client_id(monkeypatch):
    """Google sign-in is refused without a client id; tests must not depend on a developer's .env for it."""
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "google_client_id",
                        "726323238381-3l99pmukh4034pr50b5d17pnfj56157q.apps.googleusercontent.com")


@pytest.fixture
def fake_llm(monkeypatch):
    """Stub the LLM boundary: every LLMRouter call answers with `.content` and records its prompt."""
    from app.services.llm_router import LLMResponse, LLMRouter

    class Fake:
        content = "{}"

        def __init__(self):
            self.prompts: list[str] = []

    fake = Fake()

    async def complete(self, tier, messages, **kw):
        fake.prompts.append(messages[-1]["content"])
        return LLMResponse(content=fake.content, model_id="fake", tier=tier, input_tokens=1, output_tokens=1,
                           latency_ms=1, cost_inr=0.0, provider="fake", finish_reason="stop")

    async def stream(self, messages, **kw):
        resp = await complete(self, None, messages, **kw)
        yield resp.content
        yield resp

    monkeypatch.setattr(LLMRouter, "complete", complete)
    monkeypatch.setattr(LLMRouter, "stream", stream)
    return fake


@pytest.fixture(autouse=True)
def _no_live_calls(monkeypatch):
    """Fail any test that reaches a real service (LLM, ITR, email, payments). Only this machine's database and
    Redis are reachable. The router swallows provider errors, so each attempt is recorded and checked at teardown.
    Mock the boundary (httpx.MockTransport, a fake router method) or run with RUN_LIVE_TESTS=1."""
    blocked: list[str] = []
    if RUN_LIVE_TESTS:
        yield blocked
        return

    from urllib.parse import urlsplit
    from app.core.config import get_settings

    settings = get_settings()
    local = {"localhost", "127.0.0.1", "::1", "0.0.0.0", None, ""}
    local |= {urlsplit(u).hostname for u in (settings.database_url, settings.redis_url) if u}

    def check(host, port, error):
        host = host.decode() if isinstance(host, bytes) else host
        if host in local and str(port) != "11434":  # 11434: a local Ollama is still a live model
            return
        blocked.append(f"{host}:{port}")
        raise error(f"live network call blocked in tests: {host}:{port}")

    real_getaddrinfo, real_connect, real_connect_ex = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex

    def getaddrinfo(host, port, *args, **kwargs):
        check(host, port, socket.gaierror)
        return real_getaddrinfo(host, port, *args, **kwargs)

    def connect(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            check(address[0], address[1], ConnectionRefusedError)
        return real_connect(sock, address)

    def connect_ex(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            check(address[0], address[1], ConnectionRefusedError)
        return real_connect_ex(sock, address)

    def gemini(*args, **kwargs):  # the Gemini SDK talks gRPC, which never touches Python sockets
        blocked.append("gemini sdk")
        raise ConnectionError("live Gemini call blocked in tests")

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    try:
        import google.generativeai as genai
    except ImportError:  # not installed: nothing can call it
        pass
    else:
        monkeypatch.setattr(genai.GenerativeModel, "generate_content", gemini)
        monkeypatch.setattr(genai, "embed_content", gemini)
    yield blocked
    if blocked:
        pytest.fail(f"test made live network calls (mock them): {sorted(set(blocked))}", pytrace=False)
