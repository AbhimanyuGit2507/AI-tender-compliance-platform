"""The record of every yes and no: who, for what, on which channel, from where, and the words they saw."""
from __future__ import annotations

from typing import Any, Iterable

from sqlalchemy import func, select, update

from app.models import ConsentEvent, NewsletterSubscriber

WORDING = {
    "tips": "Tips and offers from BidBharo",
    "newsletter": "BidBharo newsletter",
    "tender_alerts": "New tenders for my alerts",
    "deadlines": "Deadlines, papers and guarantees",
    "updates": "Progress of my tenders",
    "weekly_summary": "Reports: week ahead and month in numbers",
    "whatsapp": "Get messages from BidBharo on WhatsApp. Reply STOP to stop.",
}


def record(db, *, user_id: Any = None, address: str | None = None, changes: Iterable[tuple[str, str, bool]], source: str,
           wording: str | None = None) -> None:
    """Adds one row per change to the caller's transaction."""
    for purpose, channel, granted in changes:
        db.add(ConsentEvent(user_id=user_id, address=(address or "")[:320] or None, purpose=purpose, channel=channel,
                            granted=granted, source=source[:40], wording=(wording or WORDING.get(purpose) or purpose)[:300]))


async def set_subscriber(db, email: str, on: bool) -> bool:
    """The footer's sign-up list knows the address too: a yes or no given anywhere else counts there. True if it changed."""
    return bool((await db.execute(update(NewsletterSubscriber).where(
        func.lower(NewsletterSubscriber.email) == email.strip().lower(), NewsletterSubscriber.is_active.is_not(on)).values(is_active=on))).rowcount)


async def newsletter_readers(db, address: str | None = None) -> dict[str, str]:
    """address -> name of the confirmed footer sign-ups whose latest word on the newsletter is not a no. All, or one address."""
    email, said = func.lower(NewsletterSubscriber.email), func.lower(ConsentEvent.address)
    query = select(email, NewsletterSubscriber.name).where(NewsletterSubscriber.is_active.is_(True))
    last = select(said, ConsentEvent.granted).where(ConsentEvent.purpose == "newsletter", ConsentEvent.channel == "email", said.is_not(None))
    if address is not None:
        query, last = query.where(email == address), last.where(said == address)
    refused = {a.strip() for a, yes in (await db.execute(last.distinct(said).order_by(said, ConsentEvent.created_at.desc()))).all() if not yes}
    return {a.strip(): name or "" for a, name in (await db.execute(query)).all() if a.strip() not in refused}
