"""
Clauses that ask different things of tenders of different size: "needed only where the estimated cost is above Rs. 50
lakh", "30 per cent for tenders up to Rs. 5 crore, and 50 per cent for tenders above that". The estimated cost of this
tender picks the part that applies. Anything less plain is left as it stands.
"""
from __future__ import annotations

import re

from app.services.clause_text import sentences
from app.services.money_parse import find_amounts

_COST = r"(?:estimated\s+(?:cost|value)|tender(?:ed)?\s+(?:value|cost|amount)|value\s+of\s+(?:the\s+)?(?:work|tender)|cost\s+of\s+(?:the\s+)?work|(?:tenders?|works?|contracts?|bids?)(?:\s+(?:costing|valued|of\s+value))?)"
_OVER = r"(?:above|over|exceed\w*|more\s+than|beyond|greater\s+than)"
_UNDER = r"(?:up\s*to|not\s+(?:above|exceeding|more\s+than)|less\s+than|below|under|within)"
_FIGURE = r"(?:rs\.?|₹|inr)?\s*[\d.,]*\d\s*(?:lakhs?|lacs?|crores?|cr)\b\.?"
_ONLY_OVER_RE = re.compile(rf"\b(?:need(?:ed)?|required|applicable|applies|apply|asked|insisted(?:\s+(?:upon|on))?|necessary)\s+only\s+(?:where|when|if|for|in\s+(?:the\s+)?case\s+of)\s+(?:the\s+)?{_COST}\s+(?:is\s+|are\s+)?{_OVER}\s+(?P<bar>{_FIGURE})", re.I)
_BAND_LOW_RE = re.compile(rf"(?P<said>[^,;]*?)\s+(?:for|where|when|if|in\s+(?:the\s+)?case\s+of)\s+(?:the\s+)?{_COST}\s+(?:is\s+|are\s+)?{_UNDER}\s+(?P<bar>{_FIGURE})", re.I)
_BAND_HIGH_RE = re.compile(rf"^\s*[,;]?\s*(?:and\s+|but\s+)?(?P<said>[^,;]*?)\s+(?:for|where|when|if|in\s+(?:the\s+)?case\s+of)\s+(?:the\s+)?{_COST}\s+(?:is\s+|are\s+)?{_OVER}\s+(?P<bar>that(?:\s+(?:amount|limit|value))?|this|it|{_FIGURE})\s*[.;]?\s*$", re.I)


def not_needed(text: str, estimated_inr: float | None) -> str | None:
    """The words that make the whole clause apply to bigger tenders only, when this tender is not one of them."""
    parts = sentences(text)
    if not estimated_inr or not parts or not (m := _ONLY_OVER_RE.search(parts[0])):
        return None
    bar = find_amounts(m.group("bar"))
    # A further sentence with a figure or a duty of its own may bind small tenders as well.
    rest = [s for s in parts[1:] if not re.search(r"^\s*no\s+\w+(?:\s+\w+){0,3}\s+is\s+(?:asked|required|needed|insisted)\b", s, re.I)]
    if re.search(r"\b(?:or|and|but|also)\b", parts[0][m.end():], re.I):
        return None
    return m.group(0) if len(bar) == 1 and estimated_inr <= bar[0] and not rest else None


def own_band(text: str, estimated_inr: float | None) -> str | None:
    """The clause with only the band this tender falls in; None when it has no two plain bands that meet at one figure."""
    if not estimated_inr:
        return None
    parts = sentences(text)
    for i, s in enumerate(parts):
        low = _BAND_LOW_RE.search(s)
        high = _BAND_HIGH_RE.match(s[low.end():]) if low else None
        if not high or not re.search(r"\d", low.group("said")) or not re.search(r"\d", high.group("said")):
            continue
        bar, other = find_amounts(low.group("bar")), find_amounts(high.group("bar"))
        if len(bar) != 1 or other and other != bar:
            continue
        figure = re.compile(r"(?:(?:rs\.?|₹|inr)\s*)?[\d.,]*\d\s*(?:%|per\s*cent|percent|lakhs?|lacs?|crores?|cr)\b.*$|(?:(?:rs\.?|₹|inr)\s*)?[\d.,]*\d\s*%.*$", re.I)
        first, second = figure.search(low.group("said")), figure.search(high.group("said"))
        if not first or not second:
            continue
        said = first.group(0) if estimated_inr <= bar[0] else second.group(0)
        return " ".join([*(f"{p.rstrip(' .;')}." for p in parts[:i]), f"{s[:low.start('said') + first.start()]}{said}.", *(f"{p.rstrip(' .;')}." for p in parts[i + 1:])])
    return None
