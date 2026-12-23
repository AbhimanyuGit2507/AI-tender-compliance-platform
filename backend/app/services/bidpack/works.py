"""
Which of the company's works may be printed under "completed", and which belong in "works in hand".

A work is printed as completed only when it was finished before the bid is due and inside the years the tender asks for.
Work done in a joint venture is shown at our share, and work done as a subcontractor says so. What is left out, and
why, is told to the user by the final check.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from app.services.bidpack.money import dec, paise
from app.services.company_profile import work_from_payload
from app.services.money_parse import fold_digits

DEFAULT_YEARS = 7   # the usual look-back for similar works when the tender states none
_EDGE = timedelta(days=92)  # the period often ends on the last day of an earlier month, so the first months are a grey zone
_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
        "तीन": 3, "पांच": 5, "पाँच": 5, "सात": 7, "दस": 10}
_LAST_YEARS = re.compile(rf"(?:last|past|previous|preceding|immediately\s+preceding|पिछले|विगत|गत)\s+(?:(?:consecutive|completed|financial)\s+)*(?P<n>\d{{1,2}}|{'|'.join(_NUM)})\s*(?:[(\[][^)\]]{{1,20}}[)\]]\s*)?"
                         r"(?:(?:consecutive|completed|financial|accounting)\s+)*(?:years?|yrs?\b|f\.?y|वर्ष|साल)", re.I)


def last_years(text: str) -> int | None:
    """7 for "during the last seven (7) years". None when no such period is stated."""
    m = _LAST_YEARS.search(fold_digits(text or ""))
    if not m:
        return None
    n = m["n"].lower()
    years = int(n) if n.isdigit() else _NUM[n]
    return years if 1 <= years <= 25 else None


def last_completed_fy(due: datetime | date) -> int:
    """The year in which the last financial year completed before this day ended."""
    return due.year if due.month >= 4 else due.year - 1


def record(name: str, value: Any, payload: dict, fact_id: str) -> dict:
    """How a work was done, read by the same rule as the eligibility check. JSON-ready."""
    w = work_from_payload(name, float(value), payload, fact_id)
    known = bool(payload.get("completion_status"))
    return {"status": w.status if known or w.latest else "unknown", "role": w.role,
            "share_pct": str(w.share_pct) if w.share_pct is not None and 0 < w.share_pct <= 100 else None,
            "done_from": w.earliest.isoformat() if w.earliest else None, "done_to": w.latest.isoformat() if w.latest else None}


@dataclass
class Works:
    completed: list[dict] = field(default_factory=list)
    in_hand: list[dict] = field(default_factory=list)
    left_out: list[tuple[dict, str]] = field(default_factory=list)
    unsure: list[tuple[dict, str]] = field(default_factory=list)  # printed, but the user must look


def _subtract(d: date, years: int) -> date:
    return d.replace(year=d.year - years, day=min(d.day, 28))


def sort_works(projects: list[dict], due: datetime | date | None, years: int | None) -> Works:
    from app.services.bidpack.fields import ist_today

    day = due or ist_today()
    day = day.date() if isinstance(day, datetime) else day
    start = _subtract(day, years or DEFAULT_YEARS)
    out = Works()
    for p in projects:
        status = p.get("status") or "completed"
        first, last = (date.fromisoformat(p[k]) if p.get(k) else None for k in ("done_from", "done_to"))
        if first is None and str(p.get("year") or "").isdigit():
            first, last = date(int(p["year"]), 1, 1), date(int(p["year"]), 12, 31)
        if status == "ongoing":
            out.in_hand.append(p)
            continue
        if first and first > day:
            out.in_hand.append(p)
            out.left_out.append((p, "its completion date is after the last date of this tender"))
            continue
        if last and last < start - _EDGE:
            out.left_out.append((p, f"completed in {last.year}, before the last {years or DEFAULT_YEARS} years"))
            continue
        out.completed.append(p)
        if status == "substantial":
            out.in_hand.append(p)
            out.unsure.append((p, "is only substantially completed"))
        elif last is None:
            out.unsure.append((p, "has no completion date in your profile"))
        elif first < start:
            out.unsure.append((p, f"was completed close to the start of the last {years or DEFAULT_YEARS} years"))
        elif last > day:
            out.unsure.append((p, "has only a year of completion; make sure it was finished before the last date"))
        if p.get("role") == "jv" and not p.get("share_pct"):
            out.unsure.append((p, "was done in a joint venture and your share is not entered"))
        elif p.get("role") == "subcontract":
            out.unsure.append((p, "was done as a subcontractor; many tenders do not count such work"))
    return out


def shown_name(p: dict) -> str:
    """The name with what a reader must know about how we did it."""
    notes = []
    if p.get("role") == "jv":
        notes.append(f"in a joint venture, our share {dec(p['share_pct']).normalize():f}%" if p.get("share_pct") else "in a joint venture")
    elif p.get("role") == "subcontract":
        notes.append("as a subcontractor")
    if p.get("status") == "substantial":
        notes.append("substantially completed")
    return p["name"] + (f" ({'; '.join(notes)})" if notes else "")


def own_value(p: dict) -> tuple[str, Decimal | None, str]:
    """(answer key, the value of our own part or None, what the figure is)."""
    value = dec(p.get("value"))
    if p.get("role") != "jv":
        return f"works.{p['id']}.value", value, "Value in rupees"
    share = dec(p.get("share_pct"))
    return f"works.{p['id']}.share_value", paise(value * share / 100) if value is not None and share else None, "Value of your own share in rupees"
