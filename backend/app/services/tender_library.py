"""
Live tender detail and document files, cached so the provider bills each one once.

Detail: Postgres (`feed_tenders`), shared by all tenants, refreshed after `itr_detail_db_ttl_seconds`.
Files: the storage backend, keyed by tender and provider document id.
"""
from __future__ import annotations

import asyncio
import weakref
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import structlog
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.models import FeedTender
from app.services.storage import get_storage_backend
from app.services.tender_feed import MAX_FILE_BYTES, ITRClient, TenderFeedError

logger = structlog.get_logger(__name__)

# One provider fetch per file at a time. A lock lives as long as anyone holds or waits for it.
_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()
_too_large: set[str] = set()          # billed once, refused afterwards


def _oversize() -> TenderFeedError:
    return TenderFeedError(413, "file_too_large", "This file is over 50 MB. Get it from the tender portal.")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def get_tender(feed: ITRClient, irn: str, tenant: str, tenant_cap: int) -> dict[str, Any]:
    """The provider's tender record. A stale copy is served when the provider is busy or down."""
    async with get_session_factory()() as db:
        row = await db.get(FeedTender, irn)
        cached = (row.payload, row.fetched_at) if row else None
    if cached and _utcnow() - cached[1] < timedelta(seconds=get_settings().itr_detail_db_ttl_seconds):
        return cached[0]
    try:
        data = await feed.tender(irn, tenant=tenant, tenant_cap=tenant_cap)
    except TenderFeedError as exc:
        if cached and exc.status_code != 404:
            return cached[0]
        raise
    stmt = pg_insert(FeedTender).values(irn=irn, payload=data, fetched_at=_utcnow())
    async with get_session_factory()() as db:
        await db.execute(stmt.on_conflict_do_update(
            index_elements=[FeedTender.irn],
            set_={"payload": stmt.excluded.payload, "fetched_at": stmt.excluded.fetched_at}))
        await db.commit()
    return data


async def fetch_document(feed: ITRClient, irn: str, doc_id: int, tenant: str | None = None,
                         tenant_cap: int | None = None, size: int | None = None) -> bytes | None:
    """One document's bytes, from our cache or the provider. None while the provider is still fetching it."""
    key = f"itr-cache/{irn}/{int(doc_id)}"
    if key in _too_large or (size or 0) > MAX_FILE_BYTES:
        raise _oversize()
    lock = _locks.get(key)
    if lock is None:
        lock = _locks[key] = asyncio.Lock()
    async with lock:
        return await _fetch(feed, key, int(doc_id), tenant, tenant_cap)


async def _fetch(feed: ITRClient, key: str, doc_id: int, tenant: str | None, tenant_cap: int | None) -> bytes | None:
    storage = get_storage_backend()
    try:
        return await storage.get(key)
    except Exception:  # not cached yet (or the disk was wiped by a redeploy)
        pass
    dl = await feed.download(doc_id, tenant=tenant, tenant_cap=tenant_cap)
    for _ in range(3):  # ITR returns 202 "waiting" while it fetches from the portal
        if dl.get("status") == "ready":
            break
        await asyncio.sleep(min(int(dl.get("retry_after") or 5), 5))
        dl = await feed.download(doc_id, tenant=tenant, tenant_cap=tenant_cap)
    if dl.get("status") != "ready":
        return None
    try:
        content = await feed.fetch_file(dl["download_url"])
    except httpx.HTTPError as exc:
        raise TenderFeedError(502, "download_failed", "The document could not be downloaded. Try again shortly.") from exc
    except TenderFeedError as exc:
        if exc.status_code == 413:
            _too_large.add(key)
        raise
    try:
        await storage.put(key, content, "application/octet-stream")
    except Exception as exc:  # the cache only saves money; a full disk must not break a download
        logger.warning("tender_library_cache_failed", key=key, error=str(exc))
    return content
