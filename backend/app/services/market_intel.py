"""
BidBharo — L1 / AOC Market Intelligence Service.

Wraps India Tenders Register API award endpoints (`/stats/awards`, `/winner/{slug}`, `/tender/{irn}/history`)
with a 24-hour Postgres cache (`market_intel_cache`) and a dedicated daily call cap (`itr_intel_daily_calls=40`).
Gracefully returns `available=False` when upstream keys are missing or return 404/unsupported (never fabricates data).
"""
from __future__ import annotations

import re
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


def _not_billed() -> None:
    """Only an answer (HTTP 200) costs money: a lookup that found nothing does not use up the day's lookups."""
    k = _today_key()
    _daily_intel_calls[k] = max(0, _daily_intel_calls.get(k, 0) - 1)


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
        return {"available": False, "cached": False, "code": "not_connected", "reason": "Awards data API key is not configured.", "data": None}
    if not _consume_intel_budget():
        return {"available": False, "cached": False, "code": "daily_limit", "reason": "Daily market intelligence lookup cap reached.", "data": None}

    url = f"{s.itr_base_url.rstrip('/')}{path}"
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            res = await client.get(url, params=params or {}, headers={"X-API-Key": s.itr_api_key})
        if res.status_code != 200:
            _not_billed()
        if res.status_code == 404:
            return {"available": False, "cached": False, "code": "not_found", "reason": "Award history unavailable for this record.", "data": None}
        if res.status_code != 200:
            logger.warning("itr_intel_http_error", path=path, status=res.status_code)
            return {"available": False, "cached": False, "code": "provider_error", "reason": f"Upstream awards API returned HTTP {res.status_code}.", "data": None}
        payload = res.json()
        await record_cost_event(
            operation_type="itr_market_intel",
            tier="external_api",
            provider="itr_awards",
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
        return {"available": False, "cached": False, "code": "provider_error", "reason": "Could not reach awards data provider.", "data": None}


def _number(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def normalise_awards(payload: Any) -> dict[str, Any]:
    """
    Provider's AwardStats {group_by, total, groups: [{key, name, contracts, tenders, value_inr, share_of_value_pct,
    url}], note} in our field names. A row without a name is dropped; a number that is not stated stays null.
    """
    payload = payload if isinstance(payload, dict) else {}
    total = payload.get("total") if isinstance(payload.get("total"), dict) else {}
    groups = payload.get("groups") if isinstance(payload.get("groups"), list) else []
    return {
        "items": [{"name": str(g.get("name") or g.get("key")), "contracts": _number(g.get("contracts")),
                   "total_value_inr": _number(g.get("value_inr")), "share_pct": _number(g.get("share_of_value_pct")),
                   "url": g.get("url") if str(g.get("url") or "").startswith("https://") else None}
                  for g in groups if isinstance(g, dict) and (g.get("name") or g.get("key"))],
        "total": {"contracts": _number(total.get("contracts")), "winners": _number(total.get("winners")),
                  "value_inr": _number(total.get("value_inr"))},
        "note": payload.get("note") if isinstance(payload.get("note"), str) else None,
    }


async def get_awards_stats(
    db: AsyncSession,
    *,
    group_by: str = "winner",
    state: str | None = None,
    category: str | None = None,
) -> dict[str, Any]:
    g = group_by if group_by in ("winner", "dept", "cat") else "winner"
    params: dict[str, Any] = {"group_by": g}
    state = "-".join(re.findall(r"[a-z0-9]+", (state or "").lower().replace("&", " and ")))  # the feed knows "tamil-nadu"
    if state:
        params["state"] = state
    if category:
        params["cat"] = category
    key = f"awards:{g}:{state or 'all'}:{category or 'all'}"
    res = await _fetch_cached(db, key, "/stats/awards", params=params)
    return {**res, "data": normalise_awards(res["data"]) if res["available"] else None}


async def get_winner_profile(db: AsyncSession, slug: str) -> dict[str, Any]:
    safe_slug = slug.strip().lower()[:160]
    return await _fetch_cached(db, f"winner:{safe_slug}", f"/winner/{safe_slug}")


async def get_tender_history(db: AsyncSession, irn: str) -> dict[str, Any]:
    safe_irn = irn.strip()[:64]
    return await _fetch_cached(db, f"history:{safe_irn}", f"/tender/{safe_irn}/history")

