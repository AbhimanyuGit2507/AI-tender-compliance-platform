"""
BidBharo — Alembic: `upgrade head` on an empty database, adoption (stamp) of a pre-Alembic database,
and no drift between the migrated schema and the models. Uses throwaway databases on the local server.
"""
from __future__ import annotations

import uuid

import asyncpg
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

import app.models  # noqa: F401
from app.core.config import get_settings
from app.core.database import Base
from app.core.migrations import alembic_config, migrate_database
from app.core.schema_patches import ensure_extensions

HEAD = ScriptDirectory.from_config(alembic_config()).get_current_head()


async def _admin(sql: str) -> None:
    u = make_url(get_settings().database_url)
    conn = await asyncpg.connect(user=u.username, password=u.password, host=u.host, port=u.port or 5432,
                                 database=u.database)
    try:
        await conn.execute(sql)
    finally:
        await conn.close()


async def _scratch_db():
    name = f"bidkaro_mig_{uuid.uuid4().hex[:10]}"
    try:
        await _admin(f'CREATE DATABASE "{name}"')
    except asyncpg.InsufficientPrivilegeError:
        pytest.skip("database user cannot CREATE DATABASE")
    url = make_url(get_settings().database_url).set(database=name).render_as_string(hide_password=False)
    return name, create_async_engine(url)


async def _drift(engine) -> list:
    async with engine.connect() as conn:
        return await conn.run_sync(lambda c: compare_metadata(MigrationContext.configure(c), Base.metadata))


@pytest.mark.asyncio
async def test_upgrade_head_on_empty_database():
    name, engine = await _scratch_db()
    try:
        first = await migrate_database(engine)
        again = await migrate_database(engine)
        assert first == {"previous": None, "head": HEAD, "adopted_legacy_schema": False}
        assert again["previous"] == HEAD and again["adopted_legacy_schema"] is False
        assert await _drift(engine) == []
        async with engine.connect() as conn:  # the first articles are added once, ready to read
            posts = (await conn.execute(text("SELECT status, content, excerpt FROM blog_posts"))).all()
        assert len(posts) == 3 and all(p.status == "published" and p.excerpt and len(p.content.split()) > 300 for p in posts)
        assert not any(mark in p.content for p in posts for mark in ("**", "](", "|", "—"))  # the blog page shows these as plain marks
    finally:
        await engine.dispose()
        await _admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.mark.asyncio
async def test_pre_alembic_database_is_stamped_not_recreated():
    name, engine = await _scratch_db()
    try:
        # A production-like DB from create_all on older models: no jobs, no token_version, no patch columns,
        # an existing row, and a stale alembic_version from the old empty revision.
        await ensure_extensions(engine)
        tables = [t for n, t in Base.metadata.tables.items() if n != "jobs"]
        async with engine.begin() as conn:
            await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=tables))
            await conn.execute(text("ALTER TABLE users DROP COLUMN token_version"))
            await conn.execute(text("ALTER TABLE tenders DROP COLUMN outcome_jsonb"))
            await conn.execute(text("DROP INDEX ix_tenders_tenant_stage"))
            await conn.execute(text("INSERT INTO tenants (id, name) VALUES (gen_random_uuid(), 'Existing Co')"))
            await conn.execute(text("CREATE TABLE alembic_version (version_num varchar(32) PRIMARY KEY)"))
            await conn.execute(text("INSERT INTO alembic_version VALUES ('0001_initial_schema')"))

        result = await migrate_database(engine)
        assert result == {"previous": "0001_initial_schema", "head": HEAD, "adopted_legacy_schema": True}
        async with engine.connect() as conn:
            assert (await conn.execute(text("SELECT name FROM tenants"))).scalars().all() == ["Existing Co"]
            assert (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalars().all() == [HEAD]
            assert (await conn.execute(text("SELECT to_regclass('jobs') IS NOT NULL"))).scalar() is True
        assert await _drift(engine) == []
        assert (await migrate_database(engine))["adopted_legacy_schema"] is False
    finally:
        await engine.dispose()
        await _admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
