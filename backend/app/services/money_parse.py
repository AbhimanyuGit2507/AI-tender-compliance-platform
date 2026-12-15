"""
Deterministic Indian-rupee amount parser (shared by extraction, eligibility, BOQ and corrigendum diffs).

Every amount is returned as an integer number of rupees. Handles ₹ / Rs / Rs. / INR / Rupees prefixes,
Indian digit grouping (2,08,000 / 10,40,00,000), crore / cr / करोड़, lakh / lac / L / लाख, thousand,
and amounts in words ("Rupees Two Lakh Eight Thousand Only"). A bare number is never guessed to be crores.
"""
from __future__ import annotations

import re

_SCALES = {
    "crore": 10_000_000, "crores": 10_000_000, "cr": 10_000_000, "cr.": 10_000_000,
    "करोड़": 10_000_000, "करोड़": 10_000_000, "करोड": 10_000_000,
    "lakh": 100_000, "lakhs": 100_000, "lac": 100_000, "lacs": 100_000, "l": 100_000,
    "लाख": 100_000,
    "thousand": 1_000,
}
_UNIT = r"crores?|cr\.?|करोड़|करोड़|करोड|lakhs?|lacs?|लाख|l|thousand"
_CUR = r"₹|\brs\.?|\binr\b|\brupees?\b"
_NUM = r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_AMOUNT_RE = re.compile(
    rf"(?P<cur>{_CUR})?\s*(?<![\w.,])(?P<num>{_NUM})(?![\d,])(?:\s*(?P<unit>{_UNIT})(?![a-z]))?",
    re.IGNORECASE,
)
_BARE_RE = re.compile(rf"\s*(?:{_CUR})?\s*(?P<num>{_NUM})\s*(?:/-)?\s*", re.IGNORECASE)

_SMALL = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_WORD_SCALES = {"crore": 10_000_000, "crores": 10_000_000, "lakh": 100_000, "lakhs": 100_000,
                "lac": 100_000, "lacs": 100_000, "thousand": 1_000}


def _to_int(num: str, unit: str | None) -> int:
    value = float(num.replace(",", ""))
    scale = _SCALES.get(unit.lower(), 1) if unit else 1
    return int(round(value * scale))


def find_amounts(text: str | None) -> list[int]:
    """Every rupee amount in `text` that carries a currency marker or a scale word, in order of appearance."""
    if not text:
        return []
    out: list[int] = []
    for m in _AMOUNT_RE.finditer(text):
        if m.group("cur") or m.group("unit"):
            out.append(_to_int(m.group("num"), m.group("unit")))
    return out


def _parse_words(text: str) -> int | None:
    total, current, seen = 0, 0, False
    for word in re.findall(r"[a-z]+", text.lower()):
        if word in _SMALL:
            current += _SMALL[word]
            seen = True
        elif word == "hundred":
            current = (current or 1) * 100
            seen = True
        elif word in _WORD_SCALES:
            total += (current or 1) * _WORD_SCALES[word]
            current = 0
            seen = True
    return total + current if seen else None


def parse_inr(text: str | None) -> int | None:
    """The first rupee amount stated in `text` (digits with marker/scale, a bare number, or words), else None."""
    if text is None:
        return None
    text = str(text)
    if not text.strip():
        return None
    amounts = find_amounts(text)
    if amounts:
        return amounts[0]
    bare = _BARE_RE.fullmatch(text)
    if bare:
        return _to_int(bare.group("num"), None)
    if re.search(r"\d", text):
        return None
    return _parse_words(text)
