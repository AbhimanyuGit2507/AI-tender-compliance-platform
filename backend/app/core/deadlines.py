"""
When a tender closes. `tenders.closing_at` holds Indian time without a zone, exactly as the notice prints it; midnight
means the notice gave only a date, and then the tender is open the whole of that day. Every other timestamp in the
database is UTC, so compare and print a closing time only with these functions.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import or_

IST = timezone(timedelta(hours=5, minutes=30))
END_OF_DAY = timedelta(hours=23, minutes=59, seconds=59)


def now_india() -> datetime:
    return datetime.now(IST).replace(tzinfo=None)


def date_only(closing: datetime) -> bool:
    return (closing.hour, closing.minute) == (0, 0)


def closes(closing: datetime) -> datetime:
    """The last moment a bid can be sent."""
    return closing + END_OF_DAY if date_only(closing) else closing


def closing_iso(closing: datetime | None) -> str | None:
    """For the API: a time with its zone, or just the date when no time was given."""
    if closing is None:
        return None
    return closing.date().isoformat() if date_only(closing) else closing.isoformat(timespec="seconds") + "+05:30"


def closing_text(closing: datetime | None) -> str | None:
    """For letters, mails and answers."""
    if closing is None:
        return None
    return f"{closing:%d %b %Y}" if date_only(closing) else f"{closing:%d %b %Y, %H:%M} IST"


def parse_closing(value: str | None) -> datetime | None:
    """A closing time from the tender feed, as Indian time."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.astimezone(IST).replace(tzinfo=None) if dt.tzinfo else dt


def still_open(column):
    """SQL condition: the tender has not closed yet."""
    now = now_india()
    today = datetime.combine(now.date(), datetime.min.time())
    return or_(column >= now, column == today)
