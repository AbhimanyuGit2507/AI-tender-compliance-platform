"""
Dates and times as Indian notices write them: 15.03.2027, 15/03/27, 15-Mar-2027, 15th March, 2027, 2027-03-15,
१५.०३.२०२७, 15 मार्च 2027; "15:00 Hrs", "3.00 PM", "1500 hrs", "अपराह्न 3:00 बजे". Day always comes before month.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from app.services.money_parse import fold_digits

_MONTHS: dict[str, int] = {}
for _i, _names in enumerate((
    "january jan जनवरी", "february feb फरवरी फ़रवरी", "march mar मार्च", "april apr अप्रैल", "may मई", "june jun जून",
    "july jul जुलाई", "august aug अगस्त", "september sept sep सितंबर सितम्बर", "october oct अक्टूबर अक्तूबर",
    "november nov नवंबर नवम्बर", "december dec दिसंबर दिसम्बर"), start=1):
    _MONTHS.update({n: _i for n in _names.split()})
_MON = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATE_RE = re.compile(
    rf"(?<![\d./-])(?:(?P<y1>20\d\d)-(?P<m1>\d{{1,2}})-(?P<d1>\d{{1,2}})(?=T|\b)"
    rf"|(?P<d2>\d{{1,2}})\s?[./-]\s?(?P<m2>\d{{1,2}})\s?[./-]\s?(?P<y2>20\d\d|\d\d)(?![\d])(?![./-]\d)"
    rf"|(?P<d3>\d{{1,2}})\s*(?:st|nd|rd|th)?[\s.,/-]*(?:day\s*of\s*)?(?P<m3>{_MON})[\s.,/'-]*(?P<y3>20\d\d|\d\d(?!\d|:))"
    rf"|(?P<m4>{_MON})\s*(?P<d4>\d{{1,2}})(?:st|nd|rd|th)?\s*,\s*(?P<y4>20\d\d))", re.I)
_TIME_RE = re.compile(
    r"(?<![\d./-])(?:(?P<pre>पूर्वाह्न|अपराह्न|अपराह्न|सायं|प्रातः|दोपहर)\s*)?(?P<h>\d{1,2})\s?[:.]\s?(?P<m>[0-5]\d)(?::[0-5]\d)?(?![\d])(?![./-]\d)"
    r"\s*(?P<ap>a\.?\s?m\b\.?|p\.?\s?m\b\.?|noon)?(?P<hrs>\s*(?:hrs?\b|hours\b|बजे|ist\b))?"
    r"|(?<![\d./-])(?P<mil>[01]\d[0-5]\d|2[0-3][0-5]\d)\s*(?:hrs?\b|hours\b)"
    r"|(?<![\d./-])(?:(?P<pre2>पूर्वाह्न|अपराह्न|अपराह्न|सायं|प्रातः|दोपहर)\s*)?(?P<h2>\d{1,2})\s*(?:(?P<ap2>a\.?\s?m\b\.?|p\.?\s?m\b\.?|noon)|(?P<baje>बजे))", re.I)
_OTHER_EVENT = re.compile(r"\b(?:open|start|commenc|meeting|pre-?bid)|खुल|खोल|बैठक|[.;।]\s+[A-Z]", re.I)
_MORNING = re.compile(r"a\.?\s?m\b|पूर्वाह्न|प्रातः", re.I)
_PM_WORDS = ("अपराह्न", "अपराह्न", "सायं", "दोपहर")


@dataclass(frozen=True)
class When:
    value: datetime
    has_time: bool
    start: int
    end: int
    afternoon: bool = False  # "3:00" with neither am nor pm: no bid closes or opens at three in the night


def _hour(h: int, minute: int, ap: str | None, pre: str | None) -> tuple[int, int] | None:
    ap = (ap or "").lower().replace(".", "").replace(" ", "")
    if (ap in ("pm",) or (pre in _PM_WORDS)) and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    return (h, minute) if h < 24 else None


def _time_near(t: str, start: int, end: int) -> tuple[tuple[int, int], int, int] | None:
    """The clock time written right after the date, or just before it ("upto 15:00 hrs on 12.03.2027")."""
    after = t[end:end + 45]
    m = _TIME_RE.search(after)
    # "due date 15-01-2027, opening time 3.00 PM": that time belongs to another event
    if m and not _DATE_RE.search(after[:m.start()]) and not _OTHER_EVENT.search(after[:m.start()]):
        ok = _clock(m, strict=m.start() > 25)
        if ok:
            return ok, end + m.start(), end + m.end()
    before_at = max(0, start - 40)
    best = None
    for m in _TIME_RE.finditer(t[before_at:start]):
        if not _DATE_RE.search(t[before_at + m.end():start]) and re.fullmatch(
                r"[\s,.)]*(?:hrs?|hours|ist|बजे)?[\s,.)]*(?:on|of|dated?|dt\.?|दिनांक|तक|को|the|\s)*[\s,:(]*", t[before_at + m.end():start], re.I):
            best = m
    if best and (ok := _clock(best, strict=True)):
        return ok, before_at + best.start(), before_at + best.end()
    return None


def _clock(m: re.Match, strict: bool) -> tuple[int, int] | None:
    if m.group("mil"):
        return int(m.group("mil")[:2]), int(m.group("mil")[2:])
    if m.group("h2"):
        return _hour(int(m.group("h2")), 0, m.group("ap2"), m.group("pre2"))
    marked = m.group("ap") or m.group("hrs") or m.group("pre") or ":" in m.group()
    if strict and not marked:
        return None
    return _hour(int(m.group("h")), int(m.group("m")), m.group("ap"), m.group("pre")) if marked else None


# "5.1.10. Overwriting should be avoided": a clause number at the start of its line, not 5 January 2010
_CLAUSE_LIKE = re.compile(r"\d{1,2}\.\d{1,2}\.\d\d")
_CLAUSE_TEXT = re.compile(r"\.?[ \t)]{0,200}(?:\n[ \t]{0,200})?(?!(?:at|up\s*to|by|till|to|on|hrs?|hours|from|and|noon|or)\b)[A-Za-z(]", re.I)


def _is_clause_number(t: str, m: re.Match) -> bool:
    return bool(_CLAUSE_LIKE.fullmatch(m.group()) and not re.search(r"(?:^|\.)0", m.group()[:5]) and not t[t.rfind("\n", 0, m.start()) + 1:m.start()].strip()
                and _CLAUSE_TEXT.match(t, m.end()))


def find_dates(text: str | None) -> list[When]:
    """Every calendar date in `text`, with the time written beside it when there is one."""
    if not text:
        return []
    t = fold_digits(text)
    out = []
    for m in _DATE_RE.finditer(t):
        if _is_clause_number(t, m):
            continue
        g = m.groupdict()
        i = next(n for n in "1234" if g[f"d{n}"])
        month = g[f"m{i}"]
        year = int(g[f"y{i}"])
        try:
            value = datetime(year + 2000 if year < 100 else year, int(month) if month.isdigit() else _MONTHS[month.lower()],
                             int(g[f"d{i}"]))
        except (ValueError, KeyError):
            continue
        if not 2000 <= value.year <= 2060:
            continue
        near, afternoon = _time_near(t, m.start(), m.end()), False
        start, end = m.start(), m.end()
        if near:
            (h, mi), ts, te = near
            # a date written 2027-03-15 comes from a computer, whose clock has 24 hours
            afternoon = 1 <= h <= 6 and i != "1" and not _MORNING.search(t[ts:te])
            value = value.replace(hour=h + 12 if afternoon else h, minute=mi)
            start, end = min(start, ts), max(end, te)
        out.append(When(value, near is not None, start, end, afternoon))
    return out
