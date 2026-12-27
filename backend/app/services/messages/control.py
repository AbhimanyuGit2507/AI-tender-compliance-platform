"""
What the admin decided about messages, kept in system_settings:
  messages.control     hours, limits and the pause switch
  messages.overrides   per message: {"tender_digest": {"email": true, "whatsapp": false, "text": {...}}}
Anything not saved keeps the default below.
"""
from __future__ import annotations

import re
import time
from datetime import datetime
from functools import lru_cache
from typing import Any

import structlog
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import get_settings
from app.models import SystemSetting
from app.services.messages.catalog import BY_KEY
from app.services.scheduler import hhmm

logger = structlog.get_logger(__name__)

CONTROL_KEY, OVERRIDES_KEY = "messages.control", "messages.overrides"
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
TEXT_LIMITS = {"subject": 150, "heading": 150, "body": 3000, "button": 40}
# Meta counts "a new match for your saved search" as marketing (about Rs 1.02 with GST, against Rs 0.14 for a deadline),
# so it stays off on WhatsApp until the admin decides the cost is worth it.
WHATSAPP_OFF_BY_DEFAULT = ("tender_digest", "broadcast")
# Tips nobody has approved yet: the admin reads them, sends a test and switches them on.
EMAIL_OFF_BY_DEFAULT = ("no_alert", "read_no_check", "win_back")


def _default(name: str):
    return lambda: hhmm(name, getattr(get_settings(), name))


class Control(BaseModel):
    marketing_paused: bool = False
    marketing_per_week: int = Field(2, ge=0, le=7)          # per person, campaigns included
    marketing_from: str = "09:30"                           # India time
    marketing_to: str = "19:30"
    holdout_pct: int = Field(0, ge=0, le=50)                # people kept back from marketing, to compare
    digest_hour: str = Field(default_factory=_default("digest_hour_ist"))
    second_digest_hour: str = "15:30"                       # alerts set to twice a day
    reminder_hour: str = Field(default_factory=_default("reminder_hour_ist"))
    weekly_hour: str = Field(default_factory=_default("weekly_summary_hour_ist"))
    lifecycle_hour: str = Field(default_factory=_default("lifecycle_hour_ist"))
    free_alert_calls: int = Field(10, ge=0, le=500)         # paid searches a day (Rs 0.50 each) for companies that never bought
    whatsapp_number: str = ""                               # the business number people write to
    whatsapp_monthly_inr: int = Field(500, ge=0, le=1_000_000)

    @field_validator("marketing_from", "marketing_to", "digest_hour", "second_digest_hour", "reminder_hour",
                     "weekly_hour", "lifecycle_hour")
    @classmethod
    def _time(cls, v: str) -> str:
        if not _HHMM.match(v or ""):
            raise ValueError("Use a time like 09:30")
        return v

    @field_validator("whatsapp_number")
    @classmethod
    def _number(cls, v: str) -> str:
        from app.services.whatsapp_service import normalize_indian_phone
        v = (v or "").strip()
        if not v:
            return ""
        clean = normalize_indian_phone(v)
        if not clean:
            raise ValueError("Enter the number with its country code, like +919876543210")
        return clean

    def problem(self) -> str | None:
        """Checked when the admin saves. What is already saved is put right instead (get_control): a wrong hour must never stop the scheduler."""
        if self.marketing_from >= self.marketing_to:
            return "The hours for tips and offers must start before they end"
        if not self.marketing_from <= self.lifecycle_hour < self.marketing_to:
            return "The daily tips must go out inside the hours for tips and offers"
        return None


_cache: tuple[float, dict[str, Any]] | None = None
CACHE_SECONDS = 20


def forget() -> None:
    global _cache
    _cache = None


async def _load(db=None) -> dict[str, Any]:
    global _cache
    if _cache and time.monotonic() - _cache[0] < CACHE_SECONDS:
        return _cache[1]
    query = select(SystemSetting.key, SystemSetting.value_json).where(SystemSetting.key.in_((CONTROL_KEY, OVERRIDES_KEY)))
    if db is None:
        from app.core.database import get_session_factory
        async with get_session_factory()() as session:
            rows = (await session.execute(query)).all()
    else:
        rows = (await db.execute(query)).all()
    _cache = (time.monotonic(), {k: v or {} for k, v in rows})
    return _cache[1]


async def get_control(db=None) -> Control:
    saved = (await _load(db)).get(CONTROL_KEY, {})
    try:
        control = Control(**saved)
    except ValueError:  # a value saved by an older version: keep what is still valid
        control = Control(**{k: v for k, v in saved.items() if _valid(k, v)})
    if (problem := control.problem()) is None:
        return control
    _say_once(problem)
    if control.marketing_from >= control.marketing_to:
        control = control.model_copy(update={k: Control.model_fields[k].default for k in ("marketing_from", "marketing_to")})
    if not control.marketing_from <= control.lifecycle_hour < control.marketing_to:
        control = control.model_copy(update={"lifecycle_hour": control.marketing_from})
    return control


@lru_cache
def _say_once(problem: str) -> None:
    logger.warning("message_hours_corrected", problem=problem)


def _valid(k: str, v: Any) -> bool:
    try:
        Control(**{k: v})
        return True
    except ValueError:
        return False


async def _save(db, key: str, value: dict[str, Any], admin_id) -> None:
    stmt = pg_insert(SystemSetting).values(key=key, value_json=value, category="messages", updated_by=admin_id)
    await db.execute(stmt.on_conflict_do_update(index_elements=["key"], set_={
        "value_json": value, "updated_by": admin_id, "updated_at": datetime.utcnow()}))
    await db.commit()
    forget()


async def save_control(db, changes: dict[str, Any], admin_id) -> Control:
    forget()
    new = Control(**{**(await get_control(db)).model_dump(), **changes})
    if problem := new.problem():
        raise ValueError(problem)
    await _save(db, CONTROL_KEY, new.model_dump(), admin_id)
    return new


async def overrides(db=None) -> dict[str, dict[str, Any]]:
    return (await _load(db)).get(OVERRIDES_KEY, {})


async def is_on(key: str, channel: str, db=None) -> bool:
    m = BY_KEY.get(key)
    if m is None or m.purpose == "account":
        return True
    saved = (await overrides(db)).get(key, {})
    return bool(saved.get(channel, key not in (WHATSAPP_OFF_BY_DEFAULT if channel == "whatsapp" else EMAIL_OFF_BY_DEFAULT)))


async def text_of(key: str, db=None) -> dict[str, str]:
    """The words of an editable message: the admin's, or ours."""
    m = BY_KEY[key]
    return {**(m.text or {}), **((await overrides(db)).get(key, {}).get("text") or {})}


def check_text(key: str, text: dict[str, str]) -> dict[str, str]:
    """Clean words for one message; ValueError when a {word} is unknown or something is missing."""
    m = BY_KEY[key]
    if m.text is None:
        raise ValueError("The words of this message come from the tender itself and cannot be edited.")
    clean: dict[str, str] = {}
    for part, limit in TEXT_LIMITS.items():
        value = str(text.get(part) or "").strip()
        if not value:
            raise ValueError(f"The {part} is empty.")
        if len(value) > limit:
            raise ValueError(f"The {part} is longer than {limit} characters.")
        unknown = set(re.findall(r"\{(\w*)\}", value)) - set(m.variables)
        if unknown or value.count("{") != value.count("}"):
            raise ValueError(f"Only these can go in curly brackets: {', '.join('{' + v + '}' for v in m.variables) or 'none'}.")
        clean[part] = value
    return clean


async def save_override(db, key: str, changes: dict[str, Any], admin_id) -> None:
    forget()
    every = {k: dict(v) for k, v in (await overrides(db)).items()}
    mine = every.setdefault(key, {})
    for channel in ("email", "whatsapp"):
        if changes.get(channel) is not None:
            mine[channel] = bool(changes[channel])
    if "text" in changes:
        if changes["text"] is None:
            mine.pop("text", None)
        else:
            mine["text"] = check_text(key, changes["text"])
    await _save(db, OVERRIDES_KEY, every, admin_id)


def fill(text: str, values: dict[str, Any]) -> str:
    """Nothing in place of a word that is missing or None; a 0 is written as 0."""
    return re.sub(r"\{(\w+)\}", lambda m: "" if values.get(m.group(1)) is None else str(values[m.group(1)]), text)
