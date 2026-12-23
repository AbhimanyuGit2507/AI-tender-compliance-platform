"""
The physical size a clause asks of a past work (km, MLD, KVA, span, diameter, storeys) and the size a work's name shows.

A size that is not shown stays unknown: the caller asks for the completion certificate instead of guessing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12}
_NUM = r"(?P<n>\d[\d,]*(?:\.\d+)?|" + "|".join(_WORDS) + r")\s*(?:\(\s*\w+\s*\)\s*)?-?\s*"
# unit in the text -> (what is measured, factor)
_UNITS: tuple[tuple[str, str, float], ...] = (
    (r"mld|m\.l\.d", "mld", 1), (r"kld", "mld", 0.001), (r"mva", "kva", 1000), (r"kva", "kva", 1), (r"mwp?", "kw", 1000), (r"kwp?", "kw", 1), (r"kv", "kv", 1),
    (r"kms?|kilomet(?:re|er)s?|r\.?\s*kms?", "km", 1), (r"mm", "mm", 1), (r"tph", "tph", 1), (r"tpd", "tpd", 1),
    (r"sq\.?\s*(?:m(?:tr|t|et(?:re|er))?s?|mts?)|sqm|square\s+met(?:re|er)s?|m2", "sqm", 1), (r"cu\.?\s*(?:m(?:tr|t)?s?)|cum|cubic\s+met(?:re|er)s?|m3", "cum", 1),
    (r"m(?:tr|t|et(?:re|er))?s?", "m", 1), (r"stor(?:ey|ied|eyed|y|ies|eys)s?|floors?|floored", "storey", 1), (r"beds|bedded", "beds", 1), (r"kl", "kl", 1),
)
_SIZE_RE = re.compile(rf"(?<![\w.,+]){_NUM}(?P<u>" + "|".join(p for p, *_ in _UNITS) + r")(?![\w])\.?", re.I)
_G_PLUS_RE = re.compile(r"\b(?:G|ground)\s*(?:\+|plus)\s*(\d{1,2})\b", re.I)
_SPAN_RE = re.compile(r"\bspan\b", re.I)
# Not a size of the work: a distance, a height above sea, a rate, or an upper limit.
_NOT_SIZE_RE = re.compile(r"\b(?:within|radius|distance|altitude|above\s+(?:mean\s+)?sea|from\s+the|away|per\s+(?:day|month|hour|year)|in\s+a\s+(?:day|month)|maximum|up\s*to|upto|not\s+(?:more|exceeding)|(?<!not\s)(?<!no\s)less\s+than|lane\w*|width|wide|depth|deep|height|high|thick\w*)\b", re.I)
_MEASURE = {"mld": "MLD", "kva": "KVA", "kw": "KW", "kv": "KV", "km": "km", "mm": "mm", "m": "m", "m span": "m span", "storey": "storeys", "beds": "beds", "sqm": "sq m", "cum": "cum", "tph": "TPH", "tpd": "TPD", "kl": "KL"}


@dataclass(frozen=True)
class Size:
    what: str
    value: float
    start: int = 0
    end: int = 0

    @property
    def label(self) -> str:
        return f"{self.value:g} {_MEASURE.get(self.what, self.what)}"


def sizes(text: str | None) -> list[Size]:
    return list(_sizes(text)) if text else []


@lru_cache(maxsize=2048)
def _sizes(t: str) -> tuple[Size, ...]:
    out = [Size("storey", int(m.group(1)) + 1, *m.span()) for m in _G_PLUS_RE.finditer(t)]
    for m in _SIZE_RE.finditer(t):
        n = m.group("n").lower()
        value = float(_WORDS[n]) if n in _WORDS else float(n.replace(",", ""))
        what, k = next((w, k) for p, w, k in _UNITS if re.fullmatch(p, m.group("u"), re.I))
        if what == "m" and _SPAN_RE.search(t[max(0, m.start() - 40):m.end() + 12]):
            what = "m span"
        out.append(Size(what, value * k, *m.span()))
    return tuple(sorted(out, key=lambda s: s.start))


@dataclass
class Needed:
    sizes: list[Size]           # every one of these, as a minimum
    unclear: bool = False       # a size is stated in a way that was not read (a limit, a rate, a distance)


def needed(text: str | None) -> Needed:
    found = sizes(text)
    unclear = any(_NOT_SIZE_RE.search((text or "")[max(0, s.start - 45):s.end + 25]) for s in found)
    best: dict[str, Size] = {}
    for s in found:
        if s.what in best and best[s.what].value != s.value:
            unclear = True
        best.setdefault(s.what, s)
    return Needed(list(best.values()), unclear)


def compare(need: list[Size], name: str | None) -> tuple[bool | None, str]:
    """True: the work's name shows every size. False: it shows one that is too small. None: a size is not shown."""
    shown: dict[str, float] = {}
    for s in sizes(name):
        shown[s.what] = max(s.value, shown.get(s.what, 0))
    for s in need:
        if s.what in shown and shown[s.what] < s.value:
            return False, f"it shows {Size(s.what, shown[s.what]).label} and the clause asks for {s.label}"
    if missing := [s for s in need if s.what not in shown]:
        return None, f"the clause asks for {missing[0].label} and the name of this work does not show it"
    return True, ""
