"""
Has the bidder's price slipped into a paper that is opened before the price cover?

An amount is only a leak when the words nearest to it say it is the bidder's own price, when it is a rate per unit
the bidder offers, or when it is exactly the total the user has quoted. EMD, fees, turnover, estimated cost and the
value of past works belong in a technical bid and are never flagged.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Iterable

from app.services.bidpack.money import dec, paise

_AMOUNT = re.compile(r"(?:₹|\bINR\b|\bRs\.?|\bRupees)\s*(?P<n>\d[\d,]*(?:\.\d+)?)\s*(?P<u>crores?|cr\b|lakhs?|lacs?)?(?P<slash>\s*/-)?", re.I)
_UNIT = re.compile(r"^\s*(?:only\s*)?(?:/|per\s+)\s*(?:cum|cu\.?\s?m|sqm|sq\.?\s?m|sq\.?\s?ft|m3|m2|rmt|r\.?\s?m\.?t|metre|meter|mtr|kg|quintal|mt\b|tonne|nos?\b|each|unit|litre|km|bag|set|hour|day|month)\b", re.I)
_QUOTE = re.compile(
    r"\b(?:we|our|i|bidder)\b[^.;₹]{0,40}\b(?:quote[ds]?|offer(?:ed|ing)?|bid(?:ding)?\s+(?:price|amount|value))|\bquoted?\b|\bquoting\b|quotation|"
    r"\b(?:our|total|net|final|financial|commercial|lump\s*-?\s*sum)\s+(?:financial\s+|commercial\s+|bid\s+|offer(?:ed)?\s+|tendered\s+)*(?:bid|offer|price|rate|quote)|"
    r"\b(?:bid|offer(?:ed)?|tendered)\s+(?:price|amount|value|rate|sum)|\bL-?1\s+price|price\s+offered|rate\s+offered|हमारी\s+दर|उद्धृत", re.I)
# "Our total price ... is Rs. X": nothing in between can change what X is.
_OUR_PRICE_IS = re.compile(r"\bour\s+(?:\w+\s+){0,3}(?:price|quote|rate|offer)\b[^.;₹]{0,50}\b(?:is|of|=|:)\s*$", re.I)
_BENIGN = re.compile(
    r"\bEMD\b|earnest|bid\s+security|security\s+deposit|performance\s+(?:security|guarantee)|bank\s+guarantee|\bfees?\b|turn\s*-?over|net\s*-?\s*worth|"
    r"solvency|credit\s+(?:line|limit|facility)|working\s+capital|estimated?|departmental|project\s+cost|cost\s+of\s+(?:the\s+)?(?:work|project|tender)|value\s+of\s+(?:the\s+)?(?:work|contract|project)s?|"
    r"work\s+orders?|contract\s+(?:value|amount|price\s+of\s+completed)|completed|executed|similar|experience|agreement|commitment|works?\s+in\s+hand|"
    r"bid(?:ding)?\s+capacity|stamp|insurance|penalt|damages|compensation|paid[\s-]*up|authori[sz]ed\s+capital|\bcapital\b|wages?|income|assets?|profit|loan|overdraft|"
    r"limit|invest|purchase|threshold|minimum|at\s+least|not\s+less|\bNIT\b|tender\s+value|बयाना|टर्नओवर|अनुमानित", re.I)
_PERCENT = re.compile(r"(?P<n>\d+(?:\.\d+)?)\s*(?:%|per\s*cent|percent)\s*(?:\([^)]{0,50}\)\s*)?(?P<w>above|below|less|discount|rebate|at\s+par)\b", re.I)
_REBATE = re.compile(r"\b(?:discount|rebate)\s+of\s+\d+(?:\.\d+)?\s*(?:%|per\s*cent)", re.I)
_OWN_PRICE = re.compile(r"\b(?:we|our|i)\b[^.;]{0,60}\b(?:quote|offer|bid|rate|price)|\bquoted?\b|(?:above|below|discount|rebate)[^.;]{0,50}(?:estimat|schedule|\bS\.?O\.?R\b|\bD\.?S\.?R\b|\brates?\b|\bcost|\bamount|\bBOQ\b|\btender)", re.I)
# The tender's own rule about percentages, repeated in a form, is not an offer.
_CONDITION = re.compile(r"\bif\b|\bwhere\b|\bwhen\b|in\s+case|more\s+than|shall\s+(?:deposit|be|furnish)|exceed", re.I)
_BARE_NUMBER = re.compile(r"(?<![\d,.])\d[\d,]{4,}(?:\.\d{1,2})?(?![\d,])")


@dataclass
class Leak:
    snippet: str
    why: str
    certain: bool = False  # the amount equals the user's own quoted total


def quoted_amounts(totals: Iterable[Any]) -> set[Decimal]:
    """The user's price in the forms it may be written: exact, and rounded to the rupee."""
    out: set[Decimal] = set()
    for t in totals:
        d = dec(t)
        if d and d >= 10_000:
            out |= {paise(d), d.quantize(Decimal(1))}
    return out


def _nearest(rx: re.Pattern, before: str, after: str) -> int | None:
    """How many characters away the closest match is. Words before an amount describe it better than words after."""
    ends = [len(before) - m.end() for m in rx.finditer(before)]
    starts = [m.start() + 25 for m in rx.finditer(after)]
    return min(ends + starts, default=None)


def find_leaks(text: str, totals: Iterable[Any] = ()) -> list[Leak]:
    prices = quoted_amounts(totals)
    out: list[Leak] = []
    seen: set[str] = set()

    def add(line: str, a: int, b: int, why: str, certain: bool = False) -> None:
        snippet = re.sub(r"\s+", " ", line[max(0, a - 60):b + 40]).strip()
        if snippet not in seen:
            seen.add(snippet)
            out.append(Leak(snippet, why, certain))

    for line in re.sub(r"[ \t]+", " ", text or "").splitlines():
        taken: list[tuple[int, int]] = []
        for m in _BARE_NUMBER.finditer(line) if prices else ():
            if dec(m.group()) in prices:
                add(line, m.start(), m.end(), "This is your quoted total.", True)
                taken.append(m.span())
        for m in _AMOUNT.finditer(line):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            # Only words of the same sentence describe the amount.
            before = re.split(r"(?<!Rs)(?<!No)[.;।]\s", line[max(0, m.start() - 110):m.start()])[-1]
            after = re.split(r"[.;।](?:\s|$)", line[m.end():m.end() + 60])[0]
            quote, benign = _nearest(_QUOTE, before, after), _nearest(_BENIGN, before, after)
            if _OUR_PRICE_IS.search(before) or (quote is not None and (benign is None or quote <= benign)):
                add(line, m.start(), m.end(), "An amount described as your price.")
            elif benign is None and _UNIT.match(line[m.end():]):
                add(line, m.start(), m.end(), "A rate per unit.")
        for m in _PERCENT.finditer(line):
            around = line[max(0, m.start() - 80):m.end() + 60]
            if _OWN_PRICE.search(around) and not _CONDITION.search(line[max(0, m.start() - 90):m.start()]):
                add(line, m.start(), m.end(), "A percentage above or below the estimate.")
        for m in _REBATE.finditer(line):
            if not _CONDITION.search(line[max(0, m.start() - 90):m.start()]):
                add(line, m.start(), m.end(), "A discount on the price.")
    return out


def leaks_added(filled: str, original: str, totals: Iterable[Any] = ()) -> list[Leak]:
    """Leaks in a filled form that the tender's own printed text does not already contain."""
    printed = {leak.snippet for leak in find_leaks(original)}
    return [x for x in find_leaks(filled, totals) if x.certain or x.snippet not in printed]


