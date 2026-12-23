"""
Reading tender clause text deterministically: sentences, thresholds, financial years, look-back windows, dates.

Nothing here guesses. A figure the text does not state comes back as None, and a clause that states more than one
possible figure comes back as a range, so the caller can say "cannot tell yet" instead of picking one.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time
from functools import lru_cache
from typing import Any

from app.services.money_parse import bounded, find_amounts

NON_MONEY_UNITS = ("percent", "%", "count", "nos", "number", "year", "month", "day")

WORD_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
            "ten": 10, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "सात": 7, "दस": 10}
_NUM_WORDS = "|".join(sorted(WORD_NUM, key=len, reverse=True))

_ABBREV = re.compile(r"(?:\b(?:rs|no|nos|cl|sr|sl|viz|ltd|pvt|dr|mr|st|govt|dept|approx|min|max|i\.e|e\.g|m/s|para|"
                     r"art|sec|cr|lac|dt|dtd)|(?<!&)(?<!& )\b[a-z]|(?<!\w)(?:रु|रू|सं|क्र|नं))$", re.I)


def fmt_inr(v: float | int | None) -> str:
    """₹38.88 Cr / ₹31 lakh / ₹45,000. Never rounds a shortfall away to zero."""
    if v is None:
        return "not known"
    v = float(v)
    sign, a = ("-" if v < 0 else ""), abs(v)
    if a >= 1e7:
        s = f"{a / 1e7:.2f}".rstrip("0").rstrip(".") + " Cr"
    elif a >= 1e5:
        s = f"{a / 1e5:.2f}".rstrip("0").rstrip(".") + " lakh"
    else:
        s = f"{a:,.0f}"
    return f"{sign}₹{s}"


def squash(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def sentences(text: str | None) -> list[str]:
    """Split on ; and full stops, but not after Rs. / No. / Cl. or inside 10.00."""
    return list(_sentences(text or ""))


@lru_cache(maxsize=4096)
def _sentences(text: str) -> list[str]:
    t = squash(text)
    out, start = [], 0
    for m in re.finditer(r"[.;।](?=\s|$)", t):
        if m.group() == "." and _ABBREV.search(t[start:m.start()]):
            continue
        piece = t[start:m.end()].strip(" ;")
        if piece:
            out.append(piece)
        start = m.end()
    tail = t[start:].strip()
    if tail:
        out.append(tail)
    return out


# "3/2/1 Similar Work", "1x80% / 2x50% / 3x40%": shorthand in the title we gave the clause, never the tender's own condition.
_TITLE_SHORTHAND_RE = re.compile(r"\(?\b\d{1,2}(?:\s*[/x×]\s*\d{1,3}\s*%?)+(?![\d/])\)?\s*[,&/]?\s*")


def req_text(req: Any) -> str:
    """Title and verbatim quote as one text; the title ends as its own sentence."""
    return _req_text(getattr(req, "title", "") or "", getattr(req, "exact_snippet", "") or "")


@lru_cache(maxsize=4096)
def _req_text(title: str, snippet: str) -> str:
    title, snip = squash(title), squash(snippet)
    if not snip or snip == title:
        return title
    title = squash(_TITLE_SHORTHAND_RE.sub("", title))
    return f"{title}; {snip}" if title else snip


# ── Money thresholds ─────────────────────────────────────────────────

PCT_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*(?:%|per\s*cent\b|percent\b|प्रतिशत)", re.I)
_PCT_BASE_RE = re.compile(r"estimated|\bE\b|\becv\b|\becpt\b|tender(?:ed)?\s+(?:value|cost|amount)|put\s+to\s+tender|"
                          r"advertised|probable\s+amount|\bPAC\b|nit\s+(?:cost|value|amount)|cost\s+of\s+(?:the\s+)?work|contract\s+(?:value|cost)|"
                          r"value\s+of\s+(?:the\s+)?(?:work|contract|tender)|project\s+cost|bid\s+value|"
                          r"अनुमानित|निविदा", re.I)
# "a solvency equal to the estimated cost"
WHOLE_COST_RE = re.compile(r"\b(?:equal|equivalent)\s+to\s+(?:the\s+)?(?:full\s+)?estimated\s+cost\b(?:\s+of\s+(?:the\s+)?works?(?:\s+for\s+which\s+(?:the\s+)?(?:bids?|tenders?)\s+(?:has|have|is|are)\s+(?:been\s+)?invited)?)?|अनुमानित\s+लागत\s+के\s+बराबर", re.I)
# "at least twice the estimated cost", "two times the amount put to tender"
TIMES_RE = re.compile(r"(?:\b(?:at\s*least|a?\s*minimum\s+of|not\s+less\s+than)\s+)?\b(?:(twice|thrice|double)|(two|three|four|five|[2-5](?:\.\d+)?)\s*(?:times|x))\s+(?:of\s+)?(?:the\s+|that\s+of\s+the\s+)?(?=(?:estimated|tender|advertised|amount\s+put|value\s+of\s+the\s+(?:work|tender)|cost\s+of\s+the\s+work|nit|bid\s+value))", re.I)
_STRICT_RE = re.compile(r"(?<!not\s)(?<!no\s)\b(?:more\s+than|exceed\w*|greater\s+than|in\s+excess\s+of)\b", re.I)
_AT_LEAST_RE = re.compile(r"not\s+(?:be\s+)?less\s+than|at\s*least|minimum|equal\s+to\s+or|or\s+(?:more|above)|"
                          r"no\s+less\s+than|>=|≥|न्यूनतम|कम\s+से\s+कम", re.I)


@dataclass
class Threshold:
    """The rupee bar a clause sets. low == high when the clause states one figure."""
    low: int | None = None
    high: int | None = None
    strict: bool = False
    problem: str | None = None      # why no figure could be taken from the clause
    pct: float | None = None

    @property
    def known(self) -> bool:
        return self.high is not None

    def text(self) -> str:
        if not self.known:
            return "See clause"
        one = fmt_inr(self.high) if self.low == self.high else f"{fmt_inr(self.low)} to {fmt_inr(self.high)}"
        return f"More than {one}" if self.strict else f"{one} or more"

    @property
    def phrase(self) -> str:
        """The bar inside a sentence: "The tender asks for ..."."""
        t = self.text()
        return "more than" + t[9:] if self.strict and self.known else t

    def check(self, have: float) -> bool | None:
        """True met, False short, None when the clause's own figures disagree about it."""
        if not self.known:
            return None
        if have > self.high or (have == self.high and not self.strict):
            return True
        if have < self.low or self.low == self.high:      # equal to a bar that must be passed
            return False
        return None


def req_money(req: Any) -> int | None:
    """The requirement's extracted rupee threshold. The value is already in rupees; `unit` never rescales it."""
    val = float(getattr(req, "numeric_value", None) or 0)
    unit = (getattr(req, "unit", None) or "").lower()
    return None if val <= 0 or any(u in unit for u in NON_MONEY_UNITS) else int(round(val))


def money_threshold(text: str, *, extracted: int | None, estimated_inr: float | None) -> Threshold:
    """
    Threshold from the clause's own words. Every distinct figure is kept: a clause (or an extraction) that gives two
    different figures yields a range and is never resolved by choosing the convenient one.
    """
    est = int(estimated_inr or 0)
    near = lambda a, b: b > 0 and abs(a - b) <= max(1, b * 0.01)  # noqa: E731
    pcts = [float(p) for p in PCT_RE.findall(text) if 0 < float(p) <= 200] if _PCT_BASE_RE.search(text) else []
    figures = [a for a in find_amounts(text) if a >= 1000]
    if not pcts and (m := TIMES_RE.search(text)):
        word = (m.group(1) or m.group(2)).lower()
        pcts = [100 * float({"twice": 2, "double": 2, "thrice": 3}.get(word) or WORD_NUM.get(word) or word)]
    if not pcts and not figures and WHOLE_COST_RE.search(text):
        pcts = [100.0]
    if extracted and not any(near(extracted, f) for f in figures):
        figures.append(extracted)
    if pcts and est:
        # The estimated cost quoted as the base of the percentage is not itself the bar.
        rest = [f for f in figures if not near(f, est)]
        figures = rest if rest or len(figures) else figures
    strict = bool(_STRICT_RE.search(text)) and not _AT_LEAST_RE.search(text)
    if pcts and re.search(r"annuali[sz]ed|divided\s+by|pro\s*-?\s*rata", text, re.I):
        return Threshold(strict=strict, problem="The clause sets the figure by a formula. Work it out from the clause.")
    if pcts:
        if est:
            calc = [int(round(est * p / 100)) for p in pcts]
            figures += [c for c in calc if not any(near(c, f) for f in figures)]
        elif not figures:
            return Threshold(strict=strict, pct=max(pcts), problem=f"The clause asks for {max(pcts):g}% of the "
                             "estimated cost, and the estimated cost was not found in the tender.")
    if not figures:
        return Threshold(strict=strict, problem="The clause we read does not state a figure.")
    return Threshold(low=min(figures), high=max(figures), strict=strict, pct=pcts[0] if pcts else None)


# ── Years ────────────────────────────────────────────────────────────

_WINDOW_RE = re.compile(
    rf"(?:last|previous|preceding|past|immediate(?:ly)?|पिछले|विगत|गत)\s+(?:[a-zऀ-ॿ]+\s+){{0,2}}?"
    rf"(\d{{1,2}}|{_NUM_WORDS})(?:\s*\(\s*[\w ]+\s*\))?(?:\s+|-)(?:[a-zऀ-ॿ]+\s+){{0,3}}?(?:years?|yrs?|वर्ष|वर्षों|साल)", re.I)
# "during 5 (five) years prior to the date of issue of the notice"
YEARS_PRIOR_RE = re.compile(rf"\b(?:during|within|in)\s+(?:the\s+)?(\d{{1,2}}|{_NUM_WORDS})(?:\s*\(\s*[\w ]+\s*\))?\s+(?:years?|yrs?)\s+(?:immediately\s+)?(?:prior\s+to|preceding|before|ending|ended)\b", re.I)
FY_RE = re.compile(r"(?<!\d)(20\d\d)\s*[-–/]\s*(20\d\d|\d\d)(?!\d)")
_YEAR_END_RE = re.compile(r"(?:31(?:st)?\s*(?:of\s+)?mar(?:ch)?[\s.,'’-]*|31\s*मार्च,?\s*|31\s*[./-]\s*0?3\s*[./-]\s*)(20\d\d)", re.I)


def window_years(text: str) -> int | None:
    """"last 7 years" / "previous three financial years" -> 7 / 3; None when the text names no period."""
    m = _WINDOW_RE.search(text or "") or YEARS_PRIOR_RE.search(text or "")
    if not m:
        return None
    g = m.group(1).lower()
    n = int(g) if g.isdigit() else WORD_NUM[g]
    return n or None


def last_completed_fy(on: date) -> int:
    """Financial years are named by the year they end in: 2024-25 is 2025."""
    return on.year if on.month >= 4 else on.year - 1


def fy_label(end_year: int) -> str:
    return f"{end_year - 1}-{str(end_year)[-2:]}"


def named_financial_years(text: str) -> list[int]:
    """Financial years the clause lists, by ending year. "2021-22 to 2023-24" fills the gap."""
    found: list[tuple[int, int, int]] = []
    for m in FY_RE.finditer(text or ""):
        a, b = int(m.group(1)), m.group(2)
        end = int(b) if len(b) == 4 else (a // 100) * 100 + int(b)
        if end == a + 1:
            found.append((m.start(), m.end(), end))
    years = {e for *_, e in found}
    for (_, e1, y1), (s2, _, y2) in zip(found, found[1:]):
        if y2 > y1 and bounded(r"\s*(?:to|till|upto|up\s+to|-|–)\s*(?:fy)?\s*", re.I).fullmatch(text[e1:s2]):
            years.update(range(y1, y2 + 1))
    return sorted(years, reverse=True)


# "during the last financial year" is one year; "ending 31st March of the previous financial year" only says where a period ends.
_LAST_YEAR_RE = re.compile(r"\b(?:last|previous|preceding)\s+(?:completed\s+|audited\s+)?(?:financial\s+)?year\b", re.I)
_YEAR_END_PHRASE_RE = re.compile(r"\b(?:ending|ended|as\s+on|as\s+at|upto|up\s+to|march)\b[^.;]{0,40}?\byear\b", re.I)


@dataclass
class YearSpan:
    years: list[int]
    stated: bool          # the clause names the years or how many of them
    note: str = ""
    clash: bool = False   # the clause names other years than its own period has: no answer can rest on them


def turnover_years(text: str, bid_date: date | None, default_n: int = 3) -> YearSpan | None:
    """Which financial years a turnover / profit clause is about. None when the bid date is needed but not known."""
    named, n = named_financial_years(text), window_years(text)
    if len(named) == 1 and (n or 0) > 1:       # "last three years ending 2023-24"
        return YearSpan([named[0] - i for i in range(n)], True, clash=True)
    if named:
        return YearSpan(named, True, clash=n not in (None, len(named)))
    if n is None and _LAST_YEAR_RE.search(_YEAR_END_PHRASE_RE.sub(" ", text or "")):
        n = 1
    end = _YEAR_END_RE.search(text or "")
    if end:
        last = int(end.group(1))
    elif bid_date is not None:
        last = last_completed_fy(bid_date)
    else:
        return None
    count = n or default_n
    return YearSpan([last - i for i in range(count)], n is not None,
                    "" if n else f"The clause does not say which years. We used the last {count}.")


# ── Dates ────────────────────────────────────────────────────────────

_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                       "dec"), start=1)}
_HI_MONTHS = {"जनवरी": "jan", "फरवरी": "feb", "मार्च": "mar", "अप्रैल": "apr", "मई": "may", "जून": "jun", "जुलाई": "jul", "अगस्त": "aug", "सितंबर": "sep", "सितम्बर": "sep",
              "अक्टूबर": "oct", "अक्तूबर": "oct", "नवंबर": "nov", "नवम्बर": "nov", "दिसंबर": "dec", "दिसम्बर": "dec"}
_HI_MONTH_RE = re.compile("|".join(_HI_MONTHS))
_DATE_RES = (
    re.compile(r"(?<!\d)(?P<y>20\d\d)-(?P<m>\d{1,2})-(?P<d>\d{1,2})(?!\d)"),
    re.compile(r"(?<!\d)(?P<d>\d{1,2})\s*[./-]\s*(?P<m>\d{1,2})\s*[./-]\s*(?P<y>20\d\d)(?!\d)"),
    re.compile(r"(?<!\d)(?P<d>\d{1,2})(?:st|nd|rd|th)?[\s./-]*(?:of\s+)?(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|"
               r"nov|dec)[a-z]*[\s.,/-]*(?P<y>20\d\d)(?!\d)", re.I),
    re.compile(r"\b(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?,?"
               r"\s+(?P<y>20\d\d)(?!\d)", re.I),
)
_TIME_RE = re.compile(r"^[\s,()]*(?:(?:at|upto|up\s+to|till|by|before|time)\b[\s:]*)*(\d{1,2})[:.](\d{2})(?::\d{2})?\s*"
                      r"(am|pm|a\.m|p\.m|hrs|hours)?", re.I)


def find_dates(text: str | None) -> list[datetime]:
    """Indian-format dates (day first) in the order they appear, with the time when one follows the date."""
    t = _HI_MONTH_RE.sub(lambda m: _HI_MONTHS[m.group(0)], squash(text))
    hits: dict[int, tuple[int, datetime]] = {}
    for rx in _DATE_RES:
        for m in rx.finditer(t):
            g = m.groupdict()
            month = _MONTHS[g["mon"].lower()] if g.get("mon") else int(g["m"])
            try:
                d = date(int(g["y"]), month, int(g["d"]))
            except ValueError:
                continue
            at = time(0, 0)
            tm = _TIME_RE.match(t[m.end():])
            if tm:
                h, mi, ap = int(tm.group(1)), int(tm.group(2)), (tm.group(3) or "").lower().replace(".", "")
                if ap == "pm" and h < 12:
                    h += 12
                elif ap == "am" and h == 12:
                    h = 0
                if h < 24 and mi < 60:
                    at = time(h, mi)
            hits.setdefault(m.start(), (m.end(), datetime.combine(d, at)))
    out, last_end = [], -1
    for start in sorted(hits):
        end, dt = hits[start]
        if start >= last_end:
            out.append(dt)
            last_end = end
    return out


def first_date(text: str | None) -> date | None:
    found = find_dates(text)
    return found[0].date() if found else None
