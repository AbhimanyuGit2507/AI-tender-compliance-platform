"""Who a campaign can go to. Every group holds only people who said yes to tips and offers (or the newsletter) on that channel."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, NamedTuple

from sqlalchemy import func, select

from app.models import CreditLedgerEntry, NewsletterSubscriber, PaymentOrder, SavedSearch, Tenant, Tender, User
from app.services.messages.prefs import wants_email, wants_whatsapp

SEGMENTS: dict[str, str] = {
    "newsletter": "Newsletter readers",
    "all_users": "Everyone who said yes to tips",
    "no_tender": "Joined, no tender yet",
    "no_alert": "No tender alert set",
    "read_not_checked": "Read a tender, never checked eligibility",
    "checked_no_file": "Checked eligibility, never made a bid file",
    "free_unused": "Never paid, credits left",
    "paying": "Paying customers",
    "quiet_30": "Not seen for 30 days",
}


class Person(NamedTuple):
    address: str
    user_id: uuid.UUID | None
    tenant_id: uuid.UUID | None
    name: str


async def people(db, segment: str, channel: str = "email", audience: dict[str, Any] | None = None) -> list[Person]:
    """ValueError for an unknown group."""
    if segment not in SEGMENTS:
        raise ValueError(f"Unknown segment: {segment}")
    rows = (await db.execute(select(User, Tenant).join(Tenant, Tenant.id == User.tenant_id).where(
        User.email.is_not(None), User.is_anonymous.is_(False), Tenant.is_active.is_(True)))).all()

    async def tenants(query) -> set:
        return set((await db.execute(query)).scalars())

    def stage(name: str):
        return select(CreditLedgerEntry.tenant_id).where(CreditLedgerEntry.idempotency_key.like(f"%:{name}")).distinct()

    keep = None
    if segment == "no_tender":
        have = await tenants(select(Tender.tenant_id).distinct())
        keep = lambda u, t: t.id not in have  # noqa: E731
    elif segment == "no_alert":
        have = await tenants(select(SavedSearch.tenant_id).distinct())
        keep = lambda u, t: t.id not in have  # noqa: E731
    elif segment == "read_not_checked":
        read, checked = await tenants(stage("stage1_screening")), await tenants(stage("stage2_eligibility"))
        keep = lambda u, t: t.id in read and t.id not in checked  # noqa: E731
    elif segment == "checked_no_file":
        checked, made = await tenants(stage("stage2_eligibility")), await tenants(stage("stage3_compile"))
        keep = lambda u, t: t.id in checked and t.id not in made  # noqa: E731
    elif segment in ("free_unused", "paying"):
        paid = await tenants(select(PaymentOrder.tenant_id).where(PaymentOrder.status == "paid").distinct())
        keep = (lambda u, t: t.id in paid) if segment == "paying" else (lambda u, t: t.id not in paid and int(t.credit_balance or 0) >= 25)
    elif segment == "quiet_30":
        since = datetime.utcnow() - timedelta(days=30)
        keep = lambda u, t: u.last_seen_at is not None and u.last_seen_at < since  # noqa: E731

    stream = "newsletter" if segment == "newsletter" else "tips"
    out: dict[str, Person] = {}
    for u, t in rows:
        if keep is not None and not keep(u, t):
            continue
        if channel == "whatsapp":
            if wants_whatsapp(u, "tips") and u.whatsapp_verified_at is not None:
                out.setdefault(u.whatsapp_phone, Person(u.whatsapp_phone, u.id, t.id, u.display_name or t.name))
        elif wants_email(u, stream):
            address = u.email.strip().lower()
            out.setdefault(address, Person(address, u.id, t.id, u.display_name or t.name))
    if segment == "newsletter" and channel == "email":
        for address, name in (await db.execute(select(func.lower(NewsletterSubscriber.email), NewsletterSubscriber.name).where(
                NewsletterSubscriber.is_active.is_(True)))).all():
            out.setdefault(address.strip(), Person(address.strip(), None, None, name or ""))

    state, work = (audience or {}).get("state"), (audience or {}).get("work")
    chosen = list(out.values())
    if state or work:
        from app.services.alert_ideas import traits
        known = await traits(db, {p.tenant_id for p in chosen if p.tenant_id})
        chosen = [p for p in chosen if p.tenant_id in known and (not state or known[p.tenant_id].state == state)
                  and (not work or work in known[p.tenant_id].kinds)]
    return sorted(chosen, key=lambda p: p.address)
