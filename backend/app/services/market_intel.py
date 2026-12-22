"""
BidBharo — L1 / AOC Market Intelligence Service.

Wraps India Tenders Register API award endpoints (`/stats/awards`, `/winner/{slug}`, `/tender/{irn}/history`)
with a 24-hour Postgres cache (`market_intel_cache`) and a dedicated daily call cap (`itr_intel_daily_calls=40`).
Gracefully returns `available=False` when upstream keys are missing or return 404/unsupported (never fabricates data).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import MarketIntelCache
from app.services.cost_governor import record_cost_event

logger = structlog.get_logger(__name__)

_daily_intel_calls: dict[str, int] = {}


def _today_key() -> str:
    return datetime.utcnow().strftime("%Y-%m-%d")


def _consume_intel_budget() -> bool:
    cap = int(get_settings().itr_intel_daily_calls or 40)
    k = _today_key()
    used = _daily_intel_calls.get(k, 0)
    if used >= cap:
        return False
    _daily_intel_calls[k] = used + 1
    return True


async def _fetch_cached(
    db: AsyncSession,
    cache_key: str,
    path: str,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    s = get_settings()
    ttl = int(s.itr_intel_cache_ttl_seconds or 86400)
    row = await db.get(MarketIntelCache, cache_key)
    if row and row.fetched_at and (datetime.utcnow() - row.fetched_at) < timedelta(seconds=ttl):
        return {"available": True, "cached": True, "data": row.payload_jsonb}

    if not (s.itr_api_key or "").strip():
        return {"available": False, "cached": False, "reason": "Awards data API key is not configured.", "data": None}
    if not _consume_intel_budget():
        return {"available": False, "cached": False, "reason": "Daily market intelligence lookup cap reached.", "data": None}

    url = f"{s.itr_base_url.rstrip('/')}{path}"
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            res = await client.get(url, params=params or {}, headers={"X-API-Key": s.itr_api_key})
        if res.status_code == 404:
            return {"available": False, "cached": False, "reason": "Award history unavailable for this record.", "data": None}
        if res.status_code != 200:
            logger.warning("itr_intel_http_error", path=path, status=res.status_code)
            return {"available": False, "cached": False, "reason": f"Upstream awards API returned HTTP {res.status_code}.", "data": None}
        payload = res.json()
        await record_cost_event(
            operation_type="itr_market_intel",
            tier="external_api",
            provider="itr",
            model_id=path,
            cost_inr=0.50,
            baseline_cost_inr=0.50,
        )
        stmt = pg_insert(MarketIntelCache).values(
            cache_key=cache_key,
            payload_jsonb=payload,
            fetched_at=datetime.utcnow(),
        ).on_conflict_do_update(
            index_elements=["cache_key"],
            set_={"payload_jsonb": payload, "fetched_at": datetime.utcnow()},
        )
        await db.execute(stmt)
        await db.commit()
        return {"available": True, "cached": False, "data": payload}
    except Exception as exc:
        logger.warning("itr_intel_fetch_failed", path=path, error=str(exc)[:200])
        return {"available": False, "cached": False, "reason": "Could not reach awards data provider.", "data": None}


async def get_awards_stats(
    db: AsyncSession,
    *,
    group_by: str = "winner",
    state: str | None = None,
    category: str | None = None,
) -> dict[str, Any]:
    g = group_by if group_by in ("winner", "dept", "cat") else "winner"
    params: dict[str, Any] = {"group_by": g}
    if state:
        params["state"] = state
    if category:
        params["category"] = category
    key = f"awards:{g}:{state or 'all'}:{category or 'all'}"
    return await _fetch_cached(db, key, "/stats/awards", params=params)


async def get_winner_profile(db: AsyncSession, slug: str) -> dict[str, Any]:
    safe_slug = slug.strip().lower()[:160]
    return await _fetch_cached(db, f"winner:{safe_slug}", f"/winner/{safe_slug}")


async def get_tender_history(db: AsyncSession, irn: str) -> dict[str, Any]:
    safe_irn = irn.strip()[:64]
    return await _fetch_cached(db, f"history:{safe_irn}", f"/tender/{safe_irn}/history")

