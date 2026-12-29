"""
"Remind me": tenders someone follows from the live list without buying anything. Reminders come in the daily
reminders mail (services/reminders.py) on the days the person chose, and the day before a pre-bid meeting.

Following is free. The listing is read again before a reminder, so an extended date moves the reminder and the person
is told. The daily number of such reads is capped (REFRESH_PER_DAY, shared by everyone; copies less than 12 hours old
cost nothing).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.deadlines import closing_text, parse_closing, still_open
from app.models import Tenant, Tender, TenderWatch
from app.services import tender_library
from app.services.tender_feed import TenderFeedError, get_tender_feed

logger = structlog.get_logger(__name__)

MAX_WATCHES = 50  # per person and company
REFRESH_BUCKET, REFRESH_PER_DAY = "tender-watches", 40
OWN_DAYS = (3, 1)  # a company's own live tender is read again this many days before it closes


def facts(t: dict[str, Any]) -> dict[str, Any]:
    dates = t.get("dates") if isinstance(t.get("dates"), dict) else {}
    buyer = t.get("buyer")
    if isinstance(buyer, dict):
        chain = buyer.get("chain")
        buyer = buyer.get("name") or (chain[-1] if isinstance(chain, list) and chain else None)
    closing = dates.get("bid_submission_end") or t.get("closing_at")
    return {
        "title": str(t.get("title") or "Untitled tender")[:512],
        "buyer": str(buyer)[:300] if buyer else None,
        "value_inr": t.get("value_inr"), "emd_inr": t.get("emd_inr"),
        "closing_at": parse_closing(closing) if isinstance(closing, str) else None,
        "prebid_at": parse_closing(dates["prebid_meeting"]) if isinstance(dates.get("prebid_meeting"), str) else None,
    }


async def follow(db, user_id, tenant_id, irn: str, listing: dict[str, Any]) -> TenderWatch:
    values = facts(listing)
    stmt = pg_insert(TenderWatch).values(user_id=user_id, tenant_id=tenant_id, irn=irn, **values)
    await db.execute(stmt.on_conflict_do_update(constraint="uq_tender_watch", set_=values))
    await db.commit()
    return (await db.execute(select(TenderWatch).where(
        TenderWatch.user_id == user_id, TenderWatch.tenant_id == tenant_id, TenderWatch.irn == irn))).scalar_one()


async def refresh_due(db, today: date) -> list[dict[str, Any]]:
    """
    Read again the listings of followed tenders whose reminder is due today or tomorrow, and of the company's own
    live tenders 3 days and 1 day before they close. Returns a reminder row for each closing date that moved; the
    caller commits, so a moved date and its message are saved together.
    """
    feed = get_tender_feed()
    if feed is None:
        return []
    moved: list[dict[str, Any]] = []
    soon = {today + timedelta(days=n) for n in (0, 1, 3, 7)}
    rows = (await db.execute(select(TenderWatch).join(Tenant, Tenant.id == TenderWatch.tenant_id).where(
        still_open(TenderWatch.closing_at), Tenant.is_active.is_(True)))).scalars().all()
    due: dict[str, list[TenderWatch | Tender]] = {}
    for t in (await db.execute(select(Tender).join(Tenant, Tenant.id == Tender.tenant_id).where(
            Tender.summary_jsonb["itr_irn"].astext.is_not(None), Tender.bid_stage.in_(("new", "reviewing", "preparing")),
            still_open(Tender.closing_at), Tenant.is_active.is_(True)))).scalars():
        if (t.closing_at.date() - today).days in OWN_DAYS:
            due.setdefault(t.summary_jsonb["itr_irn"], []).append(t)
    for w in rows:
        if w.closing_at.date() in soon or (w.prebid_at and w.prebid_at.date() in soon):
            due.setdefault(w.irn, []).append(w)
    own = {(t.tenant_id, irn) for irn, found in due.items() for t in found if isinstance(t, Tender)}
    for irn, watches in due.items():
        try:
            new = facts(await tender_library.get_tender(feed, irn, REFRESH_BUCKET, REFRESH_PER_DAY))
        except TenderFeedError as exc:
            logger.warning("watch_refresh_failed", irn=irn, error=str(exc)[:200])
            if exc.status_code == 429:
                break
            continue
        for w in watches:
            at = new["closing_at"]
            changed = at is not None and w.closing_at is not None and at.date() != w.closing_at.date()
            if isinstance(w, Tender):  # theirs may have been put right by hand or by a corrigendum: we tell, and change nothing
                if changed:
                    moved.append(dict(tenant_id=w.tenant_id, user_id=None, kind="closing_changed", link=f"/tenders/{w.id}/changes",
                                      dedupe_key=f"tender-moved:{w.id}:{at:%Y%m%d}", title=f"Closing date may have changed: {w.title[:200]}",
                                      body=f"The live listing says {closing_text(at)}. Your tender here says {closing_text(w.closing_at)}. "
                                           "Look for a corrigendum on the portal and add it here."))
                continue
            if changed and (w.tenant_id, irn) not in own:
                moved.append(dict(tenant_id=w.tenant_id, user_id=w.user_id, kind="closing_changed", link=f"/find/{w.irn}",
                                  dedupe_key=f"watch-moved:{w.user_id}:{w.irn}:{at:%Y%m%d}", title=f"Closing date changed: {w.title[:200]}",
                                  body=f"It now closes {closing_text(at)}. Before, it was {closing_text(w.closing_at)}. You follow this tender."))
            w.closing_at, w.prebid_at = at or w.closing_at, new["prebid_at"] or w.prebid_at
    return moved


async def due_reminders(db, today: date, threshold) -> list[dict[str, Any]]:
    """Reminder rows for one person each. A tender the company has already brought in is reminded as its own."""
    own = {(t, irn) for t, irn in (await db.execute(select(Tender.tenant_id, Tender.summary_jsonb["itr_irn"].astext).where(
        Tender.summary_jsonb["itr_irn"].astext.is_not(None)))).all()}
    out: list[dict[str, Any]] = []
    for w in (await db.execute(select(TenderWatch).where(still_open(TenderWatch.closing_at)))).scalars():
        if (w.tenant_id, w.irn) in own:
            continue
        base = dict(tenant_id=w.tenant_id, user_id=w.user_id, link=f"/find/{w.irn}")
        left = (w.closing_at.date() - today).days
        if (n := threshold(left)) is not None:
            emd = f" EMD {_inr(w.emd_inr)}." if w.emd_inr else ""
            out.append({**base, "kind": "watch_closing",
                        "dedupe_key": f"watch-close:{w.user_id}:{w.irn}:{w.closing_at:%Y%m%d}:{n}",
                        "title": f"{w.title[:200]} closes {_when(left)}",
                        "body": f"You follow this tender. Bids close {closing_text(w.closing_at)}.{emd} Check your eligibility before you prepare the EMD."})
        if w.prebid_at and (w.prebid_at.date() - today).days in (0, 1):
            out.append({**base, "kind": "watch_prebid", "dedupe_key": f"watch-prebid:{w.user_id}:{w.irn}:{w.prebid_at:%Y%m%d}",
                        "title": f"Pre-bid meeting {_when((w.prebid_at.date() - today).days)}: {w.title[:180]}",
                        "body": f"{closing_text(w.prebid_at)}. Send your questions before it."})
    return out


def _when(n: int) -> str:
    return "today" if n == 0 else "tomorrow" if n == 1 else f"in {n} days"


def _inr(v) -> str:
    return f"₹{float(v):,.0f}"


def as_item(w: TenderWatch) -> dict[str, Any]:
    from app.core.deadlines import closing_iso
    return {"irn": w.irn, "title": w.title, "buyer": w.buyer, "value_inr": float(w.value_inr) if w.value_inr else None,
            "emd_inr": float(w.emd_inr) if w.emd_inr else None, "closing_at": closing_iso(w.closing_at),
            "prebid_at": closing_iso(w.prebid_at)}
