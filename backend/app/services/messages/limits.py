"""
The rules every tip or offer passes before it goes out, automatic or campaign:
  marketing not paused, inside the hours, the person said yes on that channel, at most one a day and N a week
  (campaigns included), and not one of the people kept back to compare.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta

from sqlalchemy import func, select

from app.models import EmailLog, WhatsAppLog
from app.services.messages.catalog import MARKETING_KEYS
from app.services.messages.control import Control
from app.services.scheduler import now_ist

WHATSAPP_MARKETING = ("offer_update",)


def lock_key(address: str) -> str:
    """Held while a tip or campaign goes to this person, so two jobs cannot both find room for theirs."""
    return f"marketing:{address}"


def in_hours(control: Control, now: datetime | None = None) -> bool:
    return control.marketing_from <= now_ist(now).strftime("%H:%M") < control.marketing_to


def held_back(address: str, pct: int, salt: str = "") -> bool:
    """The same people every time, chosen by their address and not by us."""
    return int(hashlib.sha256(f"{salt}|{address.lower()}".encode()).hexdigest()[:8], 16) % 100 < pct


async def recent_marketing(db, emails: list[str], phones: list[str]) -> dict[str, tuple[int, int]]:
    """address -> (last 20 hours, last 7 days) of tips and offers sent. Email address or phone."""
    now = datetime.utcnow()
    week, day = now - timedelta(days=7), now - timedelta(hours=20)
    out: dict[str, tuple[int, int]] = {}
    if emails:
        rows = await db.execute(select(EmailLog.recipient_email, func.count().filter(EmailLog.created_at >= day), func.count()).where(
            EmailLog.recipient_email.in_(emails), EmailLog.template_type.in_(MARKETING_KEYS), EmailLog.created_at >= week,
            EmailLog.status.notin_(("failed", "held_out"))).group_by(EmailLog.recipient_email))
        out.update({a: (int(d), int(w)) for a, d, w in rows.all()})
    if phones:
        rows = await db.execute(select(WhatsAppLog.recipient_phone, func.count().filter(WhatsAppLog.created_at >= day), func.count()).where(
            WhatsAppLog.recipient_phone.in_(phones), WhatsAppLog.template_name.in_(WHATSAPP_MARKETING), WhatsAppLog.created_at >= week,
            WhatsAppLog.status != "failed").group_by(WhatsAppLog.recipient_phone))
        out.update({a: (int(d), int(w)) for a, d, w in rows.all()})
    return out


def room(counts: tuple[int, int] | None, control: Control) -> bool:
    today, week = counts or (0, 0)
    return today < 1 and week < control.marketing_per_week
