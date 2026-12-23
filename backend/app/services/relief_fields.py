"""
The GeM bid form's own answer fields: "MSE Exemption for Years of Experience and Turnover: Yes / No / Partial".

A field answers for one group of bidders. "Yes" frees a micro or small enterprise that makes the goods or gives the
service itself, never a trader (GeM terms; Public Procurement Policy for MSEs). "Partial" sets lower figures.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_FIELD_RE = re.compile(
    r"(?P<who>\bmses?|\bmsmes?|\bstart\s*-?\s*ups?)\s+(?:exemption|relaxation)\s+(?:for|in|of)\s+(?:years?\s+of\s+)?(?:past\s+)?(?:experience|turn\s*-?\s*over)(?:\s*(?:and|&|/|,)\s*(?:years?\s+of\s+)?(?:experience|turn\s*-?\s*over))?"
    r"(?:\s+(?:allowed|applicable|available|provided))?\s*[:|?=–-]*\s*(?P<ans>yes|no|not\s+(?:applicable|allowed)|n\.?a\.?|(?=partial))\b(?P<part>\s*[|,;(–-]*\s*partial\b[^.;]*)?[.)]?", re.I)
_YEARS_RE = re.compile(r"experience\s*[:|–-]*\s*(\d{1,2})\s*year", re.I)
_TURNOVER_RE = re.compile(r"turn\s*-?\s*over(?:\s+value)?\s*[:|–-]*\s*(?:rs\.?\s*|₹\s*)?(\d+(?:\.\d+)?)\s*\(?\s*(?:in\s+)?(lakh|lac|crore|cr)", re.I)
# The form's fixed notes on who may claim it; the company's category and activity answer them.
_NOTE_RE = re.compile(r"\b(?:under\s+mse\s+category\b[^.;]*\b(?:manufacturers?|service\s+providers?)\b[^.;]*|traders?\s+(?:are\s+|is\s+)?(?:excluded|not\s+eligible)\b[^.;]*|the\s+bidder\s+seeking\s+(?:emd\s+)?exemption\b[^.;]*\bsubmit\b[^.;]*)[.;]?", re.I)


@dataclass(frozen=True)
class Field:
    who: str                    # mse | startup
    answer: str                 # yes | no | partial
    years: int | None = None
    turnover_inr: int | None = None


def fields(text: str | None) -> list[Field]:
    out = []
    for m in _FIELD_RE.finditer(text or ""):
        who = "startup" if m.group("who").lower().startswith("start") else "mse"
        if m.group("ans") and not m.group("ans").lower().startswith("y"):
            out.append(Field(who, "no"))
            continue
        part = m.group("part") or ""
        years, money = _YEARS_RE.search(part), _TURNOVER_RE.search(part)
        out.append(Field(who, "partial" if part else "yes", int(years.group(1)) if years else None,
                         int(float(money.group(1)) * (1e7 if money.group(2).lower().startswith("cr") else 1e5)) if money else None))
    return out


def without_fields(text: str | None) -> str:
    """The clause itself, without the answer fields and the form's note on who may claim them."""
    t = _FIELD_RE.sub(" ", text or "")
    return re.sub(r"\s+", " ", _NOTE_RE.sub(" ", t) if t != (text or "") else t).strip(" |")


def is_field(sentence: str) -> bool:
    return bool(_FIELD_RE.search(sentence))


def may_claim(kind: str | None, category: str | None, activity: str | None) -> bool | None:
    """Whether an MSE may use a relief in a tender of this kind. None when the papers do not settle it."""
    if category not in ("micro", "small"):
        return None if category == "unknown" else False
    if activity == "trading":
        return False
    if activity is None or kind not in ("goods", "services"):
        return None
    return activity == ("manufacturing" if kind == "goods" else "services") or None
