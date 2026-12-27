"""The record of every yes and no: who, for what, on which channel, from where, and the words they saw."""
from __future__ import annotations

from typing import Any, Iterable

from app.models import ConsentEvent

WORDING = {
    "tips": "Tips and offers from BidBharo",
    "newsletter": "BidBharo newsletter",
    "tender_alerts": "New tenders for my alerts",
    "deadlines": "Deadlines, papers and guarantees",
    "updates": "Progress of my tenders",
    "weekly_summary": "Week ahead, on Mondays",
    "whatsapp": "Get messages from BidBharo on WhatsApp. Reply STOP to stop.",
}


def record(db, *, user_id: Any = None, address: str | None = None, changes: Iterable[tuple[str, str, bool]], source: str,
           wording: str | None = None) -> None:
    """Adds one row per change to the caller's transaction."""
    for purpose, channel, granted in changes:
        db.add(ConsentEvent(user_id=user_id, address=(address or "")[:320] or None, purpose=purpose, channel=channel,
                            granted=granted, source=source[:40], wording=(wording or WORDING.get(purpose) or purpose)[:300]))
