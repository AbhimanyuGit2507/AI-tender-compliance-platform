"""
What each person chose. Two columns of choices per kind of message: email and WhatsApp.

The four *_opt_in columns on users stay the email switch for their kind; everything else is in users.message_prefs.
"Deadlines" and "updates" follow the tender-alerts switch until the person sets them apart: that switch was
labelled "Tender alerts and deadline reminders", so someone who turned it off has said no to all three.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.models import User

EMAIL_COLUMN = {"tender_alerts": "tender_alerts_opt_in", "weekly_summary": "weekly_summary_opt_in",
                "tips": "marketing_opt_in", "newsletter": "newsletter_opt_in"}
STREAMS = ("tender_alerts", "deadlines", "updates", "weekly_summary", "tips", "newsletter")
WHATSAPP_STREAMS = ("tender_alerts", "deadlines", "updates", "tips")
CLOSING_DAYS = (7, 3, 1, 0)
DEFAULT_CLOSING_DAYS = [7, 3, 1, 0]


def _saved(user: Any) -> dict[str, Any]:
    return getattr(user, "message_prefs", None) or {}


def wants_email(user: Any, stream: str) -> bool:
    if stream == "news":  # a campaign: its recipients were chosen by the segment
        return True
    if stream in EMAIL_COLUMN:
        return bool(getattr(user, EMAIL_COLUMN[stream]))
    choice = (_saved(user).get(stream) or {}).get("email")
    return bool(user.tender_alerts_opt_in) if choice is None else bool(choice)


def wants_whatsapp(user: Any, stream: str | None) -> bool:
    """Needs the number and the yes to WhatsApp; tips and offers need their own yes."""
    if not getattr(user, "whatsapp_opt_in", False) or not getattr(user, "whatsapp_phone", None):
        return False
    stream = "tips" if stream == "news" else stream
    choice = (_saved(user).get(stream or "") or {}).get("whatsapp")
    return stream != "tips" if choice is None else bool(choice)


def closing_days(user: Any) -> list[int]:
    chosen = _saved(user).get("closing_days")
    return [d for d in CLOSING_DAYS if d in chosen] if isinstance(chosen, list) else list(DEFAULT_CLOSING_DAYS)


def as_dict(user: User) -> dict[str, Any]:
    return {
        "streams": {s: {"email": wants_email(user, s),
                        **({"whatsapp": wants_whatsapp_choice(user, s)} if s in WHATSAPP_STREAMS else {})} for s in STREAMS},
        "closing_days": closing_days(user),
    }


def wants_whatsapp_choice(user: Any, stream: str) -> bool:
    """The tick beside a kind of message, whether or not WhatsApp itself is on."""
    choice = (_saved(user).get(stream) or {}).get("whatsapp")
    return stream != "tips" if choice is None else bool(choice)


def apply(user: User, changes: dict[str, Any]) -> list[tuple[str, str, bool]]:
    """Set choices. Returns what really changed, as (kind, channel, yes) for the consent record."""
    changed: list[tuple[str, str, bool]] = []
    prefs = {k: (dict(v) if isinstance(v, dict) else v) for k, v in _saved(user).items()}
    before = {s: wants_email(user, s) for s in STREAMS}  # deadlines and updates may follow a switch that changes below
    for stream, channels in (changes.get("streams") or {}).items():
        if stream not in STREAMS:
            raise ValueError(f"Unknown kind of message: {stream}")
        for channel, value in channels.items():
            if channel == "email":
                if before[stream] != bool(value):
                    changed.append((stream, "email", bool(value)))
                if stream in EMAIL_COLUMN:
                    # Deadlines and updates that still follow this switch keep what they have now.
                    if stream == "tender_alerts" and user.tender_alerts_opt_in != bool(value):
                        for follower in ("deadlines", "updates"):
                            prefs.setdefault(follower, {}).setdefault("email", before[follower])
                    setattr(user, EMAIL_COLUMN[stream], bool(value))
                else:
                    prefs.setdefault(stream, {})["email"] = bool(value)
            elif channel == "whatsapp" and stream in WHATSAPP_STREAMS:
                if wants_whatsapp_choice(user, stream) != bool(value):
                    changed.append((stream, "whatsapp", bool(value)))
                prefs.setdefault(stream, {})["whatsapp"] = bool(value)
    if changes.get("closing_days") is not None:
        prefs["closing_days"] = [d for d in CLOSING_DAYS if d in changes["closing_days"]]
    user.message_prefs = prefs
    if changed:
        user.opt_in_updated_at = datetime.utcnow()
    return changed
