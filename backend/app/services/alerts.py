"""
BidBharo — Saved searches: Find-page filters -> ITR feed params, and the daily digest job (which also stores
each search's `new_count`: listing searches never calls the billed feed).

Filters are the Find page's URL keys (all strings): q, state, category, closing (days), value ("min-max",
either side optional), fit ("1" = qualified only), sort. They map to the same feed params the Find page
sends to GET /api/discovery/feed.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime
from typing import Any
from urllib.parse import quote

import structlog
from sqlalchemy import select

from app.core.config import get_settings
from app.models import SavedSearch, User
from app.services import credits as credits_svc
from app.services.memberships import role_in
from app.services.scheduler import now_ist
from app.services.tender_feed import ITRClient, TenderFeedError, get_tender_feed

logger = structlog.get_logger(__name__)

FILTER_KEYS = ("q", "state", "category", "closing", "value", "fit", "sort")
SEEN_CAP = 500
DIGEST_MAX_PER_SEARCH = 10


def _num(v: str) -> float | None:
    v = (v or "").strip()
    return float(v) if v else None


def feed_params(filters: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """(ITR search params, qualified_only). Mirrors src/services/api.js getDiscoveryFeed."""
    f = {k: str(v).strip() for k, v in (filters or {}).items() if k in FILTER_KEYS and v not in (None, "")}
    params: dict[str, Any] = {}
    if f.get("q"):
        params["q"] = f["q"]
    for k in ("state", "category"):
        if f.get(k) and f[k] != "all":
            params[k] = f[k]
    if f.get("closing"):
        params["closing_within_days"] = int(f["closing"])
    if f.get("value"):
        lo, _, hi = f["value"].partition("-")
        params["min_value"], params["max_value"] = _num(lo), _num(hi)
    if f.get("sort"):
        params["sort"] = f["sort"]
    return {k: v for k, v in params.items() if v is not None}, f.get("fit") == "1"


def validate_filters(filters: dict[str, Any]) -> dict[str, str]:
    """Keep known keys as strings; raise ValueError on a malformed closing/value/sort."""
    clean = {k: str(v).strip()[:200] for k, v in (filters or {}).items()
             if k in FILTER_KEYS and v is not None and str(v).strip() != ""}
    if "closing" in clean and not (clean["closing"].isdigit() and 1 <= int(clean["closing"]) <= 365):
        raise ValueError("closing must be a number of days between 1 and 365")
    if "value" in clean:
        lo, sep, hi = clean["value"].partition("-")
        try:
            vals = [_num(lo), _num(hi)]
        except ValueError:
            raise ValueError("value must look like 'min-max' in rupees") from None
        if not sep or any(v is not None and v < 0 for v in vals):
            raise ValueError("value must look like 'min-max' in rupees")
    if "sort" in clean and clean["sort"] not in ("relevance", "closing", "newest", "value", "value_asc"):
        raise ValueError("unknown sort")
    return clean


def _parse_dt(value: str | None) -> datetime | None:
    from app.api.discovery import _parse_dt as parse
    return parse(value)


async def _search_newest(feed: ITRClient, filters: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    params, qualified_only = feed_params(filters)
    params.update(sort="newest", status="active")
    return await feed.search(**params), qualified_only


# ── Daily digest job ────────────────────────────────────────────────

def _fmt_inr(v: float | None) -> str:
    if not v:
        return "not published"
    if v >= 1_00_00_000:
        return f"₹{v / 1_00_00_000:.2f} Cr"
    if v >= 1_00_000:
        return f"₹{v / 1_00_000:.2f} L"
    return f"₹{v:,.0f}"


def _fmt_closing(value: str | None) -> str:
    dt = _parse_dt(value)
    return now_ist(dt).strftime("%d %b %Y, %H:%M IST") if dt else "not published"


async def select_new_matches(feed: ITRClient, search: SavedSearch, profile) -> list[dict[str, Any]]:
    """Newest first, closing in the future, not in seen_irns, at most 10. Raises TenderFeedError."""
    from app.api.discovery import _prequalify
    data, qualified_only = await _search_newest(feed, search.filters)
    seen = set(search.seen_irns or [])
    now = datetime.utcnow()
    base = get_settings().public_app_url.rstrip("/")
    picked: list[dict[str, Any]] = []
    for t in data.get("tenders", []):
        irn = t.get("irn")
        closing = _parse_dt(t.get("closing_at"))
        if not irn or irn in seen or (closing is not None and closing <= now):
            continue
        qual = _prequalify(profile, t.get("value_inr"), t.get("emd_inr"), t.get("category"))
        if qualified_only and qual.verdict != "QUALIFIED":
            continue
        portal_id = (t.get("source") or {}).get("tender_id") or irn
        picked.append({
            "irn": irn,
            "title": t.get("title") or "Untitled tender",
            "authority": t.get("buyer") if isinstance(t.get("buyer"), str) else None,
            "state": t.get("state"),
            "value": _fmt_inr(t.get("value_inr")),
            "closing": _fmt_closing(t.get("closing_at")),
            "verdict": qual.verdict,
            "basis": qual.basis,
            "link": f"{base}/find?q={quote(str(portal_id))}",
        })
        if len(picked) >= DIGEST_MAX_PER_SEARCH:
            break
    return picked


async def run_daily_digest(payload: dict[str, Any] | None = None, ctx=None) -> dict[str, int]:
    """For every user of a paying tenant with digest searches: one email listing all new matches, then mark
    them seen. Each search is a billed ITR call, so tenants that never bought credits are skipped."""
    from app.api.discovery import _load_vault_profile
    from app.services.email_service import get_email_service
    from app.services.jobs import _session

    feed = get_tender_feed()
    if feed is None:
        logger.info("digest_skipped_feed_not_configured")
        return {"users": 0, "emails": 0}

    async with _session() as db:
        rows = (await db.execute(
            select(SavedSearch.id, SavedSearch.user_id, SavedSearch.tenant_id)
            .join(User, User.id == SavedSearch.user_id)
            .where(SavedSearch.email_digest.is_(True), User.email.is_not(None), User.is_anonymous.is_(False),
                   User.tender_alerts_opt_in.is_(True),
                   SavedSearch.tenant_id.in_(credits_svc.customer_tenant_ids()))
            .order_by(SavedSearch.created_at)
        )).all()
    by_user: dict[tuple[uuid.UUID, uuid.UUID], list[uuid.UUID]] = defaultdict(list)
    for sid, uid, tid in rows:
        by_user[(uid, tid)].append(sid)

    emails = 0
    for (user_id, tenant_id), search_ids in by_user.items():
        try:
            emails += await _digest_for_user(feed, user_id, tenant_id, search_ids, _load_vault_profile, get_email_service())
        except Exception as exc:  # one user's failure must not stop the others
            logger.error("digest_user_failed", user_id=str(user_id), error=str(exc)[:300])
    logger.info("digest_done", users=len(by_user), emails=emails)
    return {"users": len(by_user), "emails": emails}


async def _digest_for_user(feed, user_id, tenant_id, search_ids, load_profile, email_svc) -> int:
    from app.services.jobs import _session
    async with _session() as db:
        user = await db.get(User, user_id)
        if await role_in(db, user_id, tenant_id) is None:  # left this company
            return 0
        searches = (await db.execute(select(SavedSearch).where(SavedSearch.id.in_(search_ids))
                                     .order_by(SavedSearch.created_at))).scalars().all()
        profile = await load_profile(db, tenant_id)
        ran: list[tuple[SavedSearch, list[dict[str, Any]]]] = []
        for s in searches:
            try:
                ran.append((s, await select_new_matches(feed, s, profile)))
            except (TenderFeedError, ValueError) as exc:
                logger.warning("digest_search_failed", search_id=str(s.id), error=str(exc)[:200])
        sections = [{"name": s.name, "items": items} for s, items in ran if items]
        sent = 0
        if sections:
            try:
                res = await email_svc.send_tender_digest(user.email, sections, tenant_id=tenant_id)
            except Exception as exc:
                res = {"success": False, "error": str(exc)}
            if not res.get("success"):
                # Leave seen_irns/last_run_at alone so tomorrow's digest retries these matches.
                logger.error("digest_email_failed", user_id=str(user_id), error=str(res.get("error"))[:300])
                return 0
            try:
                from app.services.whatsapp_service import notify_user_whatsapp
                total_matches = sum(len(sec["items"]) for sec in sections)
                first_item = sections[0]["items"][0]
                await notify_user_whatsapp(
                    user,
                    "tender_digest_alert",
                    [str(total_matches), first_item["title"][:80], first_item["link"]],
                    related_id=f"digest:{user_id}:{datetime.utcnow().date().isoformat()}",
                )
            except Exception as exc:
                logger.warning("digest_whatsapp_failed", user_id=str(user_id), error=str(exc)[:200])
            sent = 1
        now = datetime.utcnow()
        for s, items in ran:
            s.new_count = len(items)
            if items:
                s.seen_irns = ((s.seen_irns or []) + [i["irn"] for i in items])[-SEEN_CAP:]
            s.last_run_at = now
        await db.commit()
        return sent
