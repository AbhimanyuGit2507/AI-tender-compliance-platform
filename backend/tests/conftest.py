"""
Shared test setup: make sure the local test DB has every table and every schema patch
(httpx.ASGITransport does not run the FastAPI lifespan, which normally does this).
"""
from __future__ import annotations

import asyncio

import pytest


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
    from app.services import llm_router
    llm_router._router = None
    yield
    llm_router._router = None
