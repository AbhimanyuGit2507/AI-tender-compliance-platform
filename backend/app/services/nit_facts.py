"""
Header facts of an NIT found by rules, each with the page and the words it was read from. No AI.

Used three ways: to fill a fact the AI missed, to check a fact the AI stated, and as the scored baseline of the
golden set. A fact is only returned when its label and its value stand together on a page; otherwise it is absent.
When the notice gives several different values for one fact and does not say which applies, the fact stays absent and
`several` lists them: a blank that says "check" is better than a wrong figure stated as found.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Iterable

from app.services.citations import normalize
from app.services.clause_split import ClauseTracker
from app.services.dates_parse import When, find_dates
from app.services.money_parse import Money, find_money, fold_digits, format_inr, header_scale, scaled
from app.services.nit_tables import Cell, Rows, cells_of, column_text, spaced_cells

WINDOW = 260


@dataclass
class Fact:
    value: Any
    page_number: int
    snippet: str
    clause_ref: str | None = None
    note: str | None = None  # how the value is made up: "₹2,000 + 18% GST"

    def citation(self) -> dict:
        return {"page_number": self.page_number, "clause_ref": self.clause_ref, "source_snippet": self.snippet}


@dataclass
class NitFacts:
    estimated_value_inr: Fact | None = None
    emd_inr: Fact | None = None
    tender_fee_inr: Fact | None = None
    closing_at: Fact | None = None          # bid submission deadline
    opening_at: Fact | None = None          # technical bid opening
    pre_bid_at: Fact | None = None
    turnover_inr: Fact | None = None
    turnover_percent: Fact | None = None    # percent of the estimated cost
    similar_work: Fact | None = None        # value: [(count, percent), ...], possibly empty
    clause_refs: list[str] = field(default_factory=list)
    several: dict[str, list] = field(default_factory=dict)   # "emd" | "estimated" | "fee" | "closing" -> the rival values
    not_this: dict[str, set] = field(default_factory=dict)   # amounts that belong to a general rule, not to this tender
    chosen: dict[str, str] = field(default_factory=dict)     # why one of several values was taken, in words for the reader
    unreadable: list[int] = field(default_factory=list)      # pages whose Hindi letters came out of the file damaged
    closing_times: list[datetime] = field(default_factory=list)  # different times the notice gives for the closing day


def _rx(*parts: str) -> re.Pattern:
    return re.compile("|".join(parts), re.I)


_BID = r"(?:e-?\s*)?(?:bids?|tenders?|offers?|quotations?|proposals?|rfp|निविदा\w*)"
LABELS: dict[str, re.Pattern] = {
    "estimated": _rx(
        r"estimated\s*(?:contract\s*|tender(?:ed)?\s*|project\s*|bid\s*)?(?:cost|value|amount|price)(?:\s*(?:put\s*to\s*tender|of\s*(?:the\s*)?(?:work|project|contract|tender|services?|supply)))?",
        r"\b(?:ecpt|ecv|nit\s*amount|adv(?:ertised|t)?\.?\s*(?:cost|value|amount))\b", r"(?:approx(?:imate|\.)?|probable|tentative)\s*(?:cost|value|amount)(?:\s*of\s*(?:the\s*)?(?:work|contract|project|tender))?",
        r"\btender\s*value\b", r"estimated\s*to\s*cost", r"amount\s*put\s*to\s*(?:tender|bid)",
        r"^(?:cost|amount)\s*\((?:in\b|rs|₹)[^)]*\)$",  # a whole table heading: "Cost (Rs. in Lacs)"
        r"(?:cost|value)\s*of\s*(?:the\s*)?(?:work|project)(?=\s*(?:\(|:|₹|rs|is\b))", r"probable\s*amount\s*of\s*contract",
        r"(?:अनुमानित|प्राक्कलित|आगणित)\s*(?:लागत|राशि|मूल्य|कीमत)"),
    "emd": _rx(r"earnest\s*money(?:\s*deposit)?(?:\s*\(\s*e\.?m\.?d\.?\s*\))?", r"\be\.?m\.?d\b\.?", r"\bbid\s*security\b", r"(?:धरोहर|अमानत|बयाना|अग्रिम)\s*(?:राशि|धन)", r"अर्नेस्ट\s*मनी"),
    "fee": _rx(r"(?:cost|price|fee)\s*of\s*(?:the\s*)?(?:(?:tender|bid)\s*(?:document|form|paper)s?|t\s*/\s*doc\w*\.?|(?:tender|bid)(?=\s*(?:rs|₹|inr)))", r"\bscrutiny\s*fees?\b", r"(?:tender|bid|document|e-?tender(?:ing)?)\s*(?:document\s*|form\s*|processing\s*)?(?:fees?|cost)\b",
               r"निविदा\s*(?:प्रपत्र\s*(?:का\s*)?)?(?:शुल्क|मूल्य)"),
    "closing": _rx(
        rf"(?:last|due|closing|end)\s*(?:date|day)(?:\s*(?:and|&|/)\s*time)?\s*(?:and\s*time\s*)?(?:for|of)?\s*(?:the\s*)?(?:online\s*|on-line\s*|physical\s*)?(?:submission|receipt|submitting|receiving|uploading|closing)\s*(?:of)?\s*(?:the\s*)?(?:online\s*)?(?:technical\s*|e-)?(?:{_BID})?",
        rf"{_BID}\s*(?:submission|receipt)\s*(?:end|closing|due|last)\s*(?:date|time)(?:\s*(?:and|&|/)\s*time)?", rf"{_BID}\s*(?:closing|due|end)\s*date(?:\s*(?:and|&|/)\s*time)?",
        rf"(?:date\s*(?:and|&|/)\s*time\s*of\s*)?closing\s*(?:date|time)?\s*(?:(?:and|&|/)\s*time\s*)?of\s*(?:the\s*)?{_BID}", r"\btender\s*closing\b", r"submission\s*(?:closing|end)\s*date", r"\bdue\s*date\b(?:\s*(?:and|&|/)\s*time)?",
        rf"{_BID}\s*(?:shall|will|must|should|are\s*to|can|may)\s*be\s*(?:received|submitted|uploaded|accepted)[^.\n]{{0,60}}?(?:up\s*to|till|until|by|before|not\s*later\s*than)",
        rf"{_BID}\s*(?:must|should|shall)\s*reach[^.\n]{{0,80}}?(?:up\s*to|till|until|by|before)", rf"{_BID}\s*are\s*(?:hereby\s*)?invited[^.]{{0,200}}?(?:up\s*to|till|on\s*or\s*before)",
        r"निविदा\w*\s*(?:ऑनलाइन\s*)?(?:जमा|प्रस्तुत|प्राप्त|अपलोड)?\s*(?:करने|होने)?\s*की\s*अंतिम\s*(?:तिथि|तारीख|दिनांक)", r"अंतिम\s*(?:तिथि|तारीख|दिनांक)", r"(?:जमा|प्रस्तुत|प्राप्त)\s*(?:करने|होने)\s*की\s*(?:तिथि|तारीख)"),
    "opening": _rx(
        rf"(?:date\s*(?:(?:and|&|/)\s*time\s*)?(?:of|for)\s*)?(?:the\s*)?(?:online\s*)?opening\s*(?:date\s*(?:(?:and|&|/)\s*time\s*)?)?of\s*(?:the\s*)?(?:technical|technical\s*cum\s*commercial|pre-?qualification|cover[\s-]*(?:i|1)\b|part[\s-]*(?:i|1)\b)?\s*(?:{_BID}|bid|cover)?",
        rf"{_BID}\s*opening\s*(?:date)?(?:\s*(?:and|&|/)\s*time)?", r"(?:technical|tech\.?)\s*(?:bid|cover|offer)\s*opening(?:\s*date)?", rf"{_BID}\s*(?:shall|will)\s*be\s*opened",
        r"निविदा\w*\s*(?:खोलने|खुलने)\s*की\s*(?:तिथि|तारीख|दिनांक)", r"(?:will|shall)\s*be\s*opened\s*(?:online\s*)?on"),
    "pre_bid": _rx(r"pre[\s-]*bid\s*(?:meeting|conference)?", r"निविदा\s*पूर्व\s*बैठक", r"प्री[\s-]*बिड"),
    "other_date": _rx(
        r"(?:document|tender|bid|form)s?\s*(?:download|sale)", r"sale\s*of", r"download", r"publish(?:ed|ing)?\s*date|date\s*of\s*(?:publication|issue|publishing|nit)", r"clarification", r"(?:start|commencement|starting)\s*date",
        r"(?:financial|price)\s*(?:bid|cover|offer)s?\s*(?:opening|shall|will)|opening\s*of\s*(?:the\s*)?(?:financial|price)", r"\bdated\b", r"validity", r"प्रकाशन", r"डाउनलोड", r"विक्रय"),
    "other_money": _rx(r"performance\s*(?:security|guarantee)", r"security\s*deposit", r"solvency", r"net\s*worth", r"turn\s*-?\s*over", r"(?:validity|period)\s*of", r"similar", r"टर्नओवर", r"working\s*capital", r"bid\s*capacity",
                       r"completion\s*(?:period|time)", r"time\s*(?:allowed|limit|for\s*completion)"),
}
_MONEY_KEYS = ("estimated", "emd", "fee", "other_money")
_DATE_KEYS = ("closing", "opening", "pre_bid", "other_date")
_SHARE_BEFORE = re.compile(r"(?:%|per\s*cent|percent|प्रतिशत|times|fraction)\)?\s*(?:of|का|की)?\s*(?:the\s*|total\s*|nit\s*)*$", re.I)
_NIL = re.compile(r"^[\s:|\-–.()]*(?:(?:amount|राशि|rs|₹)[\s:|\-–.]*)*(?:nil\b|not\s*(?:required|applicable)|exempt(?:ed)?\s*for\s*all|शून्य)", re.I)
_THRESHOLD = re.compile(r"\b(?:less|more|greater|higher|lower)\s*than|\b(?:above|below|exceed\w*|beyond|up\s*to|between)\b", re.I)
_BARE = re.compile(r"(?<![\w.,/:\-])(\d{1,3}(?:,\s?\d{2})*,\s?\d{3}(?:\.\d+)?|\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d{4,11}(?:\.\d{1,2})?|\d{1,6}\.\d{1,2})(?!\d|,\d|[./:\-]\d|\s*%)")
_REVISED = re.compile(r"(?:extended|revised|postponed|rescheduled|read\s*as|be\s*read|may\s*be\s*read|now\s*read|\bread\b|amended|संशोधित|बढ़ाकर|बढ़ाई)", re.I)


def _squash(text: str) -> str:
    return " ".join(text.split())


def _snippet(page: str, start: int, end: int) -> str:
    """The words from the label to the end of the value, widened to whole lines, at most 300 characters."""
    left = page.rfind("\n", 0, start) + 1
    right = page.find("\n", end)
    right = len(page) if right == -1 else right
    if right - left > 300:
        left, right = max(left, start - 20), min(right, max(end + 20, start + 60))
        while left > 0 and left < start and page[left - 1].isalnum():
            left += 1
        while right < len(page) and right > end and page[right - 1].isalnum() and page[right].isalnum():
            right -= 1
    if len(_squash(page[left:right])) < 12:  # "EMD: NIL" proves little alone: quote the next line with it
        nl = page.find("\n", right + 1)
        right = len(page) if nl == -1 else nl
    return _squash(page[left:right])[:400]


def _labels(page: str, keys: Iterable[str]) -> list[tuple[int, int, str]]:
    """Label hits in order; where two overlap, the longer one stands."""
    hits = [(m.start(), m.end(), k) for k in keys for m in LABELS[k].finditer(page)]
    hits.sort(key=lambda h: (h[0], -(h[1] - h[0])))
    out: list[tuple[int, int, str]] = []
    for h in hits:
        if out and h[0] < out[-1][1]:
            if h[1] - h[0] > out[-1][1] - out[-1][0]:
                out[-1] = h
            continue
        out.append(h)
    return out


def _pipe_table(page: str) -> list[tuple[str, str, int, int]]:
    """(header, value, start, end) for every row written "a | b | c" under a header row."""
    out, header, offset = [], None, 0
    for line in page.split("\n"):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3:
            header = None
        elif header is None or len(header) != len(cells):
            header = cells
        else:
            for h, v in zip(header, cells):
                if h and v:
                    out.append((h, v, offset, offset + len(line)))
        offset += len(line) + 1
    return out


def _revised_cells(page: str) -> list[tuple[str, str, int, int]]:
    """(row label, new value, start, end) from a corrigendum table with an "Existing | Revised" header."""
    out, new_at, offset = [], None, 0
    for line in page.split("\n"):
        cells = [c.strip() for c in line.split("|")]
        if len(cells) < 3:
            new_at = None
        elif new_at is None:
            at = [i for i, c in enumerate(cells) if re.search(r"revised|amended|to\s*be\s*read|संशोधित", c, re.I)]
            new_at = at[-1] if at else None
        elif new_at < len(cells):
            out.append((" ".join(cells[:new_at]), cells[new_at], offset, offset + len(line)))
        offset += len(line) + 1
    return out


_FORM_GAP = re.compile(r"_{3,}|\.{5,}|…{2,}|-{6,}")
_COUNTED = re.compile(r"[ \t]{0,200}(?:nos?\b|numbers?\b|days?\b|months?\b|years?\b|दिन|माह|वर्ष|km\b|mtrs?\b|met(?:re|er)s?\b|cum\b|sqm\b|sq\.|kg\b|mt\b|sets?\b|units?\b|copies\b|kva\b|kw\b|hp\b|mm\b)", re.I)
# Less than this is a serial number, a rate or a slip of the reader, whatever stands before it.
_LEAST = {"estimated": 5_000, "emd": 100, "fee": 10}


def _paid(window: str) -> list[Money]:
    """The rupee amounts of a window, without the serial, clause and item numbers that follow a bare "Rs." on the next line."""
    out = []
    for m in find_money(window):
        said = window[m.start:m.end]
        digits = re.search(r"\d", said)
        if digits and m.value < 1000 and not re.search(r"/-|lakh|lac|crore|\bcr\b", said, re.I):
            if "\n" in said[:digits.start()] or re.match(r"[ \t]*[.)]?[ \t]+[A-Zऀ-ॿ]", window[m.end:]):
                continue  # "Total Amount Rs. / 1 Civil Work"
        if _COUNTED.match(window[m.end:]) or _FORM_GAP.search(window[:m.start]):
            continue  # "Rs. ______ (in words) 5. The bidder"
        out.append(m)
    return out


def _figure(text: str) -> float:
    return float(re.sub(r"[,\s]", "", text))


def _money_in(window: str, label: str) -> tuple[int, int, int] | None:
    """(rupees, start, end) of the amount a label introduces: a marked amount, or a bare figure right after it."""
    scale = header_scale(label + " " + window[:60])
    bare = next((m for m in _BARE.finditer(window) if not re.fullmatch(r"(?:19|20)\d\d", m.group(1))
                 and not re.match(r"\s*(?:days?|months?|years?|दिन|माह|km|nos)", window[m.end():], re.I)), None)
    if bare and _FORM_GAP.search(window[:bare.start()]):
        bare = None
    marked = next(iter(_paid(window)), None)
    if scale > 1 and bare and (marked is None or bare.start() <= marked.start + 4):
        m2 = marked and marked.start <= bare.start() and marked.value > 100_000  # "Rs. 83.20 Lakh" under "(in Lakh)"
        if not m2:
            return scaled(_figure(bare.group(1)), scale), bare.start(), bare.end()
    if bare and ("," in bare.group(1) or re.match(r"\d{4}", bare.group(1))) and bare.start() < 70 and (marked is None or bare.start() < marked.start):
        return int(round(_figure(bare.group(1)))), bare.start(), bare.end()
    return (marked.value, marked.start, marked.end) if marked else None


# ── Which of several amounts is this tender's ───────────────────────

_THIS = re.compile(r"\b(?:this|present|instant|subject|said|captioned|above(?:\s*said|\s*mentioned)?)\s+(?:\w+\s+)?(?:work|tender|package|contract|nit|bid|project|job)\b|(?:इस|उक्त|प्रस्तुत)\s*(?:कार्य|निविदा)", re.I)
_TOTAL = re.compile(r"\b(?:total|aggregate|overall|combined|in\s*all|altogether|grand|all\s+(?:the\s+)?(?:\w+\s+)?(?:lots?|groups?|packages?|schedules?|items?|works?|parts?))\b|कुल|समस्त", re.I)
_LOT = re.compile(r"\b(?:group|lot|package|pkg|schedule|zone|cluster|phase|reach|category|class|circle|division|part|item|sl\.?|sr\.?)\s*(?:no\.?\s*)?[-–:(]?\s*(?:[A-Z]|\d{1,3}|[IVX]+)\b|ग्रुप|समूह|लॉट|भाग\s*[-–]?\s*\w", re.I)
_PER_LOT = re.compile(r"^\W{0,3}(?:\w+\s+)?(?:for\s*)?(?:each|every|per)\b|^\W{0,3}प्रति", re.I)
_CONCESSION = re.compile(r"\bsc\b|\bst\b|\bobc\b|\bmses?\b|msme|micro|start-?\s*ups?|women|nsic|udyam|reserved|labour\s*co|local\s*bidder|अनुसूचित|महिला|सूक्ष्म", re.I)
# "Nil for MSEs", "Rs. 50,000 for MSE": said of some bidders only
_NOT_ALL = r"(?![^.;।]{0,40}\b(?:non|except|others?|exempt\w*|exclud\w*|all)\b)"
_ONLY_SOME = re.compile(rf"^[ \t]{{0,20}}(?:/-[ \t]{{0,20}})?(?:only\b[ \t]{{0,20}})?[(\-–,:]{{0,2}}[ \t]{{0,20}}(?:(?:only[ \t]{{1,20}})?(?:for|to|in\s{{1,20}}(?:the\s{{1,20}})?case\s{{1,20}}of|if)\b{_NOT_ALL}[^.;।|\d]{{0,40}}?)(?:{_CONCESSION.pattern})"
                        rf"|^[ \t]{{0,20}}(?:/-[ \t]{{0,20}})?[(\-–]{{1,2}}[ \t]{{0,20}}(?:{_CONCESSION.pattern})", re.I)
_PART = re.compile(r"\b(?:out\s*of|of)\s*(?:which|this|the\s*above)\b|\bwhichever\b|\bmax(?:imum|\.)?\b|\bmin(?:imum|\.)?\b|\bsubject\s*to\b|\bcap(?:ped)?\b|\bbalance\b|\b(?:gst|taxe?s?|cess)\b\s*(?:of|@|:|is)?\W*$|\bplus\b|\+\s*$|\brefund|\bin\s*lieu\b", re.I)
_EXCLUDING = re.compile(r"^\W{0,4}(?:excl|without|before\s*tax|net\s*of|बिना)", re.I)
_RULE = re.compile(r"\b(?:works?|tenders?|bids?|contracts?|projects?|cost(?:s|ing)?|value[ds]?|amount(?:s|ing)?)\b[^.;\n]{0,50}\b(?:up\s*to|upto|above|below|exceed\w*|between|beyond|(?:less|more|greater|higher|lower)\s*than|over)\b"
                   r"|(?:तक|से\s*अधिक|से\s*कम)\s*(?:की|के|लागत)", re.I)


_PLUS_GST = re.compile(r"^\W{0,6}(?:\+|plus|and|with|along\s*with)\W{0,3}(?:(?:applicable\s*)?(?:gst|igst)\W{0,3}(\d{1,2})\s*%|(\d{1,2})\s*%\s*(?:gst|igst))(?:[^\d\n.;]{0,25}(?:=|total|i\.\s*e\.|:)\W{0,6}(?:rs\.?\s*|inr\s*)?(\d[\d,]*(?:\.\d+)?))?", re.I)


def _with_gst(window: str, first: tuple[int, int, int]) -> tuple[int, int, str] | None:
    """"2,000 + 18% GST = 2,360" -> (what must be paid, where it ends, how it is made up). The sum must come out right."""
    m = _PLUS_GST.match(window[first[2]:].replace("/-", "  "))
    if not m:
        return None
    rate = int(m.group(1) or m.group(2))
    made_of = f"{format_inr(first[0])} + {rate}% GST"
    if m.group(3) is None:
        return first[0], first[2] + m.end(), made_of
    total = float(m.group(3).replace(",", ""))
    return (round(total), first[2] + m.end(), made_of) if abs(total - first[0] * (1 + rate / 100)) <= 1 else None


def same_amount(a: float, b: float) -> bool:
    """Equal, or one is the other rounded ("Rs. 3.46 crore" for Rs. 3,45,67,890)."""
    return abs(a - b) <= max(1, 0.005 * max(a, b))


def _distinct(values: Iterable[int]) -> list[int]:
    out: list[int] = []
    for v in values:
        if not any(same_amount(v, o) for o in out):
            out.append(v)
    return out


@dataclass
class _Candidate:
    fact: Fact
    rank: int
    scope: str | None = None  # "this" | "total" | "lot" | "rule"
    aside: str | None = None  # why it is hardly this tender's own value: "an example", "a form", "an older value"


def _statement_end(window: str, after: int) -> int:
    """Where the statement that holds the first amount ends: a full stop, a blank line, or a line that is not a list row."""
    for m in re.finditer(r"[.;।](?=\s+[A-Zऀ-ॿ])|\n", window[after:]):
        at = after + m.start()
        if m.group() != "\n":
            if _LOT.match(window[at + 1:].lstrip()) or re.search(r"\b(?:rs|no|nos|m/s)$", window[:at], re.I):
                continue
            return at
        rest = window[at + 1:]
        said = window[:at]
        if said.count("(") > said.count(")") and "/-" in window[after:at + 200] or re.search(r"(?:rs\.?|₹|&)\s*$", said, re.I):
            continue  # "(Rs. 19,890/- to be paid online & Rs. / 1,79,010/- by DD)"
        if not (_LOT.match(rest.lstrip()) or _TOTAL.match(rest.lstrip()) or re.match(r"\s*(?:and|or|plus|\(|\+|तथा|और)", rest, re.I)):
            return at
    return len(window)


def _in_words(window: str, m: Money) -> bool:
    """"Rs. 1,98,900/- (Rs. One Lakh ...": the same amount said again in words, however the page breaks them."""
    return not re.search(r"\d", window[m.start:m.end]) and bool(re.search(r"\d[\d,.]{0,30}\s{0,20}(?:/-)?\s{0,20}\([^()\d]{0,60}$", window[:m.start]))


def _amounts(window: str, first: tuple[int, int, int]) -> tuple[list[tuple[int, str]], str | None]:
    """The rival amounts of one statement as [(rupees, "lot" | "")], or one amount with the reason it stands for all."""
    end = _statement_end(window, first[2])
    spans = [first] + [(m.value, m.start, m.end) for m in _paid(window[:end]) if m.start >= first[2] and not _in_words(window, m)]
    if len(spans) == 1:
        return [(first[0], "lot" if _PER_LOT.search(window[first[2]:first[2] + 30]) else "")], None
    values = [v for v, _, _ in spans]
    if len(values) > 2 and same_amount(values[-1], sum(values[:-1])):
        return [(values[-1], "")], "total"
    if len(values) > 2 and any(same_amount(values[0], sum(values[1:i])) for i in range(3, len(values) + 1)):
        return [(values[0], "")], None
    kept: list[tuple[int, str]] = []
    without_tax: list[tuple[int, str]] = []
    prev = 0
    for i, (value, start, stop) in enumerate(spans):
        lead = window[prev:start]
        trail = window[stop:spans[i + 1][1] if i + 1 < len(spans) else end]
        some = _ONLY_SOME.search(trail)
        prev = stop + (some.end() if some else 0)  # those words belong to this amount, not to the next
        near = re.split(r"[;,(]", lead)[-1] if i else lead
        if _TOTAL.search(lead):
            return [(value, "")], "total"
        if _CONCESSION.search(near) or (i and _PART.search(lead)) or some:
            continue
        if _EXCLUDING.search(trail):
            without_tax.append((value, ""))
            continue
        kept.append((value, "lot" if _LOT.search(lead) or _PER_LOT.search(trail) else ""))
    return kept or without_tax, None


_EXAMPLE = re.compile(r"\be\.\s?g\.|\bfor\s*(?:example|instance)|\billustrat|\bsuppose\b|\bspecimen\b|\bassum(?:e|ing)\b|\bhypothetical|उदाहरण", re.I)
_OLDER = re.compile(r"\b(?:instead\s*of|in\s*(?:place|lieu)\s*of|earlier|original(?:ly)?|previous(?:ly)?|existing|old|superseded)\b|\bपूर्व\s*में", re.I)
_FORM_SIGNS = tuple(re.compile(rx, re.I | re.M) for rx in (
    r"\bdear\s*sir|\bto,?\s*$|yours\s*(?:faithfully|sincerely)", r"\bI\s*/\s*we\b|\bwe,?\s*the\s*undersigned|\bmy\s*/\s*our\b", r"_{5,}|\.{8,}|…{3,}|<[^>\n]{3,60}>",
    r"^\W{0,200}(?:form|annexure|appendix|proforma|performa|format|exhibit)\b", r"\bspecimen\b|\b(?:proforma|format)\s*(?:for|of)\b|on\s*(?:the\s*)?letter\s*-?\s*head|stamp\s*paper",
    r"signature\s*(?:of|and|with)|\bsigned\s*and\s*sealed"))


def _is_form(page: str) -> bool:
    """A page the bidder fills in: a letter, an undertaking, a guarantee. What it repeats was stated elsewhere."""
    return sum(bool(rx.search(page)) for rx in _FORM_SIGNS) >= 3


def _aside(page: str, start: int) -> str | None:
    before = re.split(r"\n\s*\n|[.;।]\s+(?=[A-Zऀ-ॿ])", page[max(0, start - 200):start])[-1]
    return "an example" if _EXAMPLE.search(before) else "an older value" if _OLDER.search(before[-60:]) else "a form to fill in" if _is_form(page) else None


def _place(page: str, words: str) -> tuple[int, int] | None:
    m = re.search(r"\s*".join(map(re.escape, words.split())), page) if words.split() else None
    return m.span() if m else None


def _quote(page: str, cell: Cell) -> str:
    """The line of the page that holds a table's value, with its label when they stand together."""
    at = _place(page, f"{cell.label} {cell.value}") or _place(page, cell.value)
    return _snippet(page, *at) if at else _squash(f"{cell.label} {cell.value}")[:400]


def _table_cells(page: str, tables: list[Rows]) -> list[Cell]:
    return [c for rows in tables for c in cells_of(rows)] or spaced_cells(page)


_TOWARDS = re.compile(r"\b(?:towards|as|being|against)\s+(?:the\s+|an?\s+)?$", re.I)


def _money_before(page: str, start: int) -> tuple[int, int, int] | None:
    """"a DD of Rs. 1,49,000/- ... towards Earnest Money": the one amount of the sentence that ends in the label."""
    left = max(0, start - 320)
    said = re.split(r"[.;।]\s+(?=[A-Zऀ-ॿ(])|\n\s*\n", page[left:start])[-1]
    if not _TOWARDS.search(said) or re.search(r"\bif\b|forfeit|penalt|recover|deduct|refund|adjust|\blimit", said, re.I) or _THRESHOLD.search(said):
        return None
    found = [m for m in _paid(said) if not _in_words(said, m)]
    return (found[0].value, start - len(said) + found[0].start, start - len(said) + found[0].end) if len(found) == 1 else None


def _money_candidates(pages: list[str], key: str, tables: list[list[Rows]] | None = None) -> list[_Candidate]:
    out = [c for c in _all_money(pages, key, tables) if c.fact.value == 0 or c.fact.value >= _LEAST[key]]
    return out


def _all_money(pages: list[str], key: str, tables: list[list[Rows]] | None) -> list[_Candidate]:
    out: list[_Candidate] = []
    for n, page in enumerate(pages, start=1):
        read: list[tuple[int, int]] = []  # headings whose column was read as a table
        for cell in _table_cells(page, tables[n - 1] if tables and n <= len(tables) else []):
            named = _labels(cell.label, _MONEY_KEYS)
            if len({k for _, _, k in named}) != 1 or named[0][2] != key or _SHARE_BEFORE.search(cell.label[:named[0][0]]):
                continue
            hit = _money_in(cell.value, cell.label)
            if not hit or _THRESHOLD.search(cell.value) or re.search(r"%|per\s*cent", cell.value, re.I):
                continue
            amounts, why = _amounts(cell.value, hit)
            if at := _place(page, cell.label):
                read.append(at)
            for value, scope in amounts:
                out.append(_Candidate(Fact(value, n, _quote(page, cell)), 0, why or scope or ("total" if _TOTAL.search(cell.row) else "lot" if cell.rows > 1 else None),
                                      "a form to fill in" if _is_form(page) else None))
        for label, value, s, e in _revised_cells(page):
            if LABELS[key].search(label) and (hit := _money_in(value, "")):
                out.append(_Candidate(Fact(hit[0], n, _squash(page[s:e])[:400]), 0, "this"))
        for head, value, s, e in _pipe_table(page):
            m = LABELS[key].search(head)
            if m and not _SHARE_BEFORE.search(head[:m.start()]) and (hit := _money_in(value, head)):
                out.append(_Candidate(Fact(hit[0], n, _squash(page[s:e])[:400]), 0, "total" if _TOTAL.search(page[s:e]) else "lot"))
        labels = _labels(page, _MONEY_KEYS)
        headings = [(m.start(), m.end(1)) for m in re.finditer(r"^(.*\|.*\|.*)\n(?=.*\|.*\|)", page, re.M)]
        for i, (s, e, k) in enumerate(labels):
            if k != key or _SHARE_BEFORE.search(_squash(page[max(0, s - 160):s])):
                continue
            limit = min(e + WINDOW, labels[i + 1][0] if i + 1 < len(labels) else len(page))
            window = page[e:limit]
            line_before = page[page.rfind("\n", 0, s) + 1:s]
            if any(a <= s < b for a, b in (*headings, *read)):
                continue  # a column heading: its column was read above
            if hit := _money_before(page, s):
                out.append(_Candidate(Fact(hit[0], n, _snippet(page, hit[1], e)), 2, None, _aside(page, hit[1])))
                continue
            sentence = re.split(r"[.;।]\s+(?=[A-Zऀ-ॿ])", page[max(0, s - 300):s].split("\n\n")[-1])[-1]
            note = None
            nil = _NIL.match(window) if key in ("emd", "fee") else None
            if nil and not _ONLY_SOME.search(window[nil.end():]):
                nl = window.find("\n", 3)
                ve = nl if 0 < nl < 40 else min(len(window), 30)
                amounts, why, vs = [(0, "")], None, 0
            else:
                hit = _money_in(window, page[s:e])
                if not hit:
                    continue
                vs, ve = hit[1], hit[2]
                between = window[:vs]
                if re.search(r"(?:%|per\s*cent|percent|प्रतिशत)\s*(?:of|का|की)\b", between, re.I):
                    continue  # "2% of ...": a share, the figure belongs to something else
                if _THRESHOLD.search(between):
                    continue  # "bids of estimated value less than Rs. 5 lakh": a rule, not this tender's value
                amounts, why = _amounts(window, hit)
                if key == "fee" and (gst := _with_gst(window, hit)):
                    amounts, ve, note = [(gst[0], "")], gst[1], gst[2]
                if _TOTAL.search(line_before[-30:]) or _TOTAL.search(between):
                    amounts, why = amounts[:1], "total"
            # nearest value wins; a label that starts its line beats one inside a sentence
            rank = (1 if not re.search(r"\w{3,}", line_before) and vs < 90 else 2 if vs < 90 else 3)
            own = _THIS.search(sentence) or _THIS.search(window[:vs])
            # "works costing up to Rs. 50 lakh carry an EMD of ...": a general rule names its own money limit
            rule = not own and any(find_money(sentence[r.end():r.end() + 45]) for r in _RULE.finditer(sentence))
            for value, scope in amounts:
                lot = scope or ("lot" if _LOT.search(line_before[-60:]) else None)
                out.append(_Candidate(Fact(value, n, _snippet(page, s, e + ve), note=note), rank, "this" if own else "rule" if rule else why or lot,
                                      _aside(page, s)))
    return out


def _left_out(kept: Fact, others: list[tuple[Fact, str]], shown: Callable[[Any], str]) -> str:
    """Why one value was taken: which others the notice shows, where, and what they are."""
    said = dict.fromkeys(f"{shown(f.value)} on page {f.page_number} ({why})" for f, why in others)
    return f"The notice also shows {', '.join(list(said)[:3])}. We used {shown(kept.value)} from page {kept.page_number}."


def _find_money_fact(pages: list[str], key: str, found: NitFacts, tables: list[list[Rows]] | None = None) -> Fact | None:
    """The one amount the notice gives for `key`; None, with the rivals in `found.several`, when it gives several."""
    cands = _money_candidates(pages, key, tables)
    pool = [c for c in cands if c.scope != "rule"]
    found.not_this[key] = {c.fact.value for c in cands if c.scope == "rule"} - {c.fact.value for c in pool}
    for scope in ("this", "total"):
        if chosen := [c for c in pool if c.scope == scope]:
            pool = chosen
            break
    near = [c for c in pool if c.rank < 3] or pool
    values = _distinct(c.fact.value for c in sorted(near, key=lambda c: c.rank))
    if len(values) > 1:
        own = [c for c in near if not c.aside]
        if len(_distinct(c.fact.value for c in own)) == 1 and not any(c.scope == "lot" for c in own):
            near, others = own, [(c.fact, c.aside or "") for c in near if c.aside and not same_amount(c.fact.value, own[0].fact.value)]
            found.chosen[key] = _left_out(own[0].fact, others, format_inr)
            values = values[:1]
    if len(values) > 1:
        found.several[key] = values
        return None
    # of "1.73 lakh" and "1,72,846" the exact one
    return min(near, key=lambda c: (len(str(c.fact.value)) - len(str(c.fact.value).rstrip("0")) if len(near) > 1 else 0, c.rank)).fact if near else None


# ── What a date is for ───────────────────────────────────────────────

_NOUN = r"(?:bids?|tenders?|offers?|quotations?|proposals?|rfp|eoi|applications?|निविदा\w*|बोली|बोलियां)"
_HAND_IN = (r"(?:submi\w+|receipt|receiv\w*|clos(?:e|es|ed|ing|ure)|due|accept(?:ed|ance)|reach\w*|deposit(?:ed)?|dropp?\w*|deliver\w*|lodg\w+|last\s*date|end\s*date|invited"
            r"|जमा|प्रस्तुत|प्राप्त|अपलोड|अंतिम|स्वीकार)")
_STRONG = re.compile(rf"\b(?:bids?|offers?|quotations?|proposals?)\b.{{0,60}}?upload|upload\w*.{{0,40}}?\b(?:bids?|offers?|quotations?|proposals?)\b|\b{_NOUN}(?![\w]).{{0,60}}?{_HAND_IN}|{_HAND_IN}.{{0,40}}?\b{_NOUN}|निविदा.{{0,40}}?{_HAND_IN}", re.I | re.S)
_WEAK = re.compile(r"\b(?:last|due|closing|end|final)\s*(?:date|day|time)|deadline|submission|latest\s*by|clos(?:es|ing)|अंतिम\s*(?:तिथि|तारीख|दिनांक)|जमा\s*कर", re.I)
_OPENS = re.compile(r"\bopen(?:ed|ing|s)?\b|खुल|खोल", re.I)
# always about something else than handing in the bid
_ASIDE = re.compile(r"hard\s*cop|physical|original|offline|quer(?:y|ies)|clarif|pre-?\s*bid|meeting|conference|sample|withdraw|modif|site\s*visit|inspection|demonstrat|purchase\s*order|agreement|completion|refund|reply|response|\bvalid|\bstart|commenc|begin"
                    r"|हार्ड\s*कॉपी|वैध|प्रारंभ|मूल\s*(?:प्रति|दस्तावेज)|बैठक|पूछताछ|स्पष्टीकरण", re.I)
# about something else unless the hand-in words come after it
_BESIDE = re.compile(r"download|\bsales?\b|\bsold\b|\bsell|\bissue|purchas|collect|obtain|availab|publi(?:sh|c)|(?<![a-z])(?:dated|dt)\.?\s*[:.\-_]?\s*$|\bfrom\b|e\.?m\.?d\b|earnest|\bfees?\b|guarantee|regist|request\s*for|auction|डाउनलोड|विक्रय|बिक्री|प्रकाशन", re.I)
_WITH = re.compile(r"(?:along\s*with|together\s*with|accompanied\s*by|including|with|के\s*साथ)\s+(?:the\s*|requisite\s*|prescribed\s*)*(?:emd|earnest\s*money(?:\s*deposit)?|bid\s*security|tender\s*fees?|fees?)", re.I)


def _phrase_kind(phrase: str) -> str | None:
    """"strong" | "weak" (hand in the bid), "opening", "other", or None when the words say nothing about it."""
    t = _WITH.sub(" ", phrase)
    strong, weak, opens = [list(rx.finditer(t)) for rx in (_STRONG, _WEAK, _OPENS)]
    if _ASIDE.search(t):
        return "other"
    beside = [m.start() for m in _BESIDE.finditer(t)]
    if opens and (not strong or opens[-1].end() > strong[-1].end()):
        return "opening"
    if beside and not (strong and strong[-1].start() > beside[-1]):
        return "other"
    return "strong" if strong else "weak" if weak else None


def _kind_of(page: str, when: When, floor: int) -> str | None:
    """What the words that introduce a date (or, failing those, the words after it) say it is for."""
    text = page[max(floor, when.start - 240):when.start].split("\n\n")[-1]
    line = text[text.rfind("\n") + 1:]
    above = "\n".join(text.split("\n")[-2:])
    for piece in (re.split(r"[.;।]\s+(?=[A-Zऀ-ॿ(])", line)[-1], line, above, text):
        if kind := _phrase_kind(piece):
            return kind
    after = re.split(r"[.;।\n]", page[when.end:when.end + 90])[0]
    if re.match(r"\s*(?:\(\w+\)\s*)?(?:(?:is|will\s*be|shall\s*be|being|for)\b|को|तक|है)", after, re.I):
        return _phrase_kind(f"{line} {after}")
    return None


def _legible(page: str) -> str:
    """The page with damaged Hindi blanked out, letter for letter: only its other words can say what a date is for."""
    return _HINDI_WORD.sub(lambda m: " " * len(m.group()), page) if damaged_hindi(page) else page


def date_uses(pages: list[str]) -> list[tuple[When, int, str | None]]:
    """(date, page number, what it is for) for every date written in the document."""
    out = []
    for n, page in enumerate(pages, start=1):
        floor, said = 0, _legible(page)
        for d in find_dates(page):
            out.append((d, n, _kind_of(said, d, floor)))
            floor = d.end
    return out


def _date_candidates(pages: list[str], key: str) -> list[tuple[int, Fact]]:
    out: list[tuple[int, Fact]] = []
    for n, page in enumerate(pages, start=1):
        for label, value, s, e in _revised_cells(page):
            if LABELS[key].search(label) and (dates := find_dates(value)):
                out.append((0, Fact(dates[0].value, n, _squash(page[s:e])[:400])))
        for head, value, s, e in _pipe_table(page):
            if LABELS[key].search(head) and (dates := find_dates(value)):
                out.append((1, Fact(dates[0].value, n, _squash(page[s:e])[:400])))
        labels = _labels(page, _DATE_KEYS)
        for i, (s, e, k) in enumerate(labels):
            if k != key:
                continue
            limit = min(e + WINDOW, len(page))
            for s2, _, k2 in labels[i + 1:]:
                if s2 >= limit:
                    break
                if k2 != key:
                    limit = s2
                    break
            window = page[e:limit]
            dates = find_dates(window)
            if not dates:
                continue
            chosen = dates[0]
            if len(dates) > 1 and (r := list(_REVISED.finditer(window))):
                later = [d for d in dates if d.start >= r[-1].start()]
                chosen = later[-1] if later else dates[-1]
                rank = 0
            elif chosen.start > 140:
                rank = 4
            else:
                rank = 1 if chosen.has_time else 2
            if chosen.start > 140 and rank == 4 and "\n\n" in window[:chosen.start]:
                continue
            out.append((rank, Fact(chosen.value, n, _snippet(page, s, e + chosen.end))))
    return out


def _find_date_fact(pages: list[str], key: str, tables: list[list[Rows]] | None = None) -> Fact | None:
    """A pre-bid meeting or the opening of the technical bids. A table of dates says it best."""
    cands = _date_candidates(pages, key)
    for n, page in enumerate(pages, start=1):
        for cell in cells_of_page(tables, n):
            if (named := _labels(cell.label, _DATE_KEYS)) and {k for _, _, k in named} == {key} and (dates := find_dates(cell.value)):
                cands.append((1 if dates[0].has_time else 2, Fact(dates[0].value, n, _quote(page, cell))))
    best = min((rank for rank, _ in cands), default=0)
    if len({f.value.date() for rank, f in cands if rank == best and not _is_form(pages[f.page_number - 1])}) > 1:
        return None  # two days with equal standing
    return min(cands, key=lambda c: c[0], default=(0, None))[1]


_OLD_DAY = re.compile(r"\b(?:instead\s*of|in\s*place\s*of|earlier|original(?:ly)?|previous(?:ly)?|existing)\b", re.I)


def cells_of_page(tables: list[list[Rows]] | None, n: int) -> list[Cell]:
    return [c for rows in (tables[n - 1] if tables and n <= len(tables) else []) for c in cells_of(rows)]


def _day_aside(pages: list[str], fact: Fact, opens: Fact | None) -> str | None:
    """Why a rival day is hardly the deadline of this tender."""
    page = pages[fact.page_number - 1]
    if opens and fact.value.date() > opens.value.date():
        return "after the bids are opened"
    at = _place(page, fact.snippet) or (0, 0)
    before = page[max(0, at[0] - 160):at[1]].split("\n\n")[-1]
    return "an example" if _EXAMPLE.search(before) else "an older date" if _OLD_DAY.search(before) else "a form to fill in" if _is_form(page) else None


def _find_closing(pages: list[str], found: NitFacts, tables: list[list[Rows]] | None = None) -> Fact | None:
    """The bid deadline. Two different days with equal standing leave it blank; two times on one day keep the earlier."""
    uses = date_uses(pages)
    said: dict[tuple, set] = {}
    for d, n, kind in uses:
        said.setdefault((n, d.value), set()).add(kind)
    # "last date for submission of hard copies" matches a deadline label, but its own words say otherwise
    cands = [(rank, f) for rank, f in _date_candidates(pages, "closing")
             if rank == 0 or not said.get((f.page_number, f.value), {None}) <= {"other", "opening"}]
    for n, page in enumerate(pages, start=1):
        damaged = damaged_hindi(page)
        for cell in cells_of_page(tables, n):
            if _phrase_kind(_HINDI_WORD.sub(" ", cell.label) if damaged else cell.label) in ("strong", "weak") and (dates := find_dates(cell.value)) and len({d.value.date() for d in dates}) == 1:
                cands.append((1, Fact(max(dates, key=lambda d: d.has_time).value, n, _quote(page, cell))))
    for d, n, kind in uses:
        if kind in ("strong", "weak"):
            page = pages[n - 1]
            start = max(page.rfind("\n", 0, d.start) + 1, d.start - 200)
            cands.append((2 if kind == "strong" else 5, Fact(d.value, n, _snippet(page, start, d.end))))
    if not cands:
        return None
    best = min(rank for rank, _ in cands)
    peers = [f for rank, f in cands if rank == 0] if best == 0 else [f for rank, f in cands if rank <= 2] or [f for _, f in cands]
    days = sorted({f.value.date() for f in peers})
    if len(days) > 1:
        why = [(f, _day_aside(pages, f, found.opening_at)) for f in peers]
        own = [f for f, w in why if not w]
        if len({f.value.date() for f in own}) == 1:
            others = [(f, w) for f, w in why if w and f.value.date() != own[0].value.date()]
            found.chosen["closing"] = _left_out(own[0], others, lambda d: f"{d:%d %b %Y}")
            peers, days = own, days[:1]
    if len(days) > 1:
        found.several["closing"] = days
        return None
    timed = sorted((f for f in peers if f.value.hour or f.value.minute), key=lambda f: f.value)
    found.closing_times = sorted({f.value for f in timed})
    return timed[0] if timed else peers[0]


_TURNOVER = re.compile(r"turn\s*-?\s*over|टर्न\s*ओवर|कारोबार|आवर्त", re.I)
_PERCENT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*(?:\([^)]{0,30}\)\s*)?(?:%|per\s*cent|percent|प्रतिशत)", re.I)


def _sentence_around(page: str, start: int, end: int, reach: int = 420) -> tuple[int, int]:
    """The clause that holds [start, end): bounded by blank lines, numbered lines and full stops before a new line."""
    breaks = [m.end() for m in re.finditer(r"\n\s*\n|[.;।]\s*\n|\n(?=\s*(?:\(?[a-z]\)|\(?[ivx]+\)|\d+(?:\.\d+)*[.)]?\s))|(?<=[a-z)\d]{2}[.;])\s+(?=[A-Z])|।", page)]
    left = max([b for b in breaks if b <= start] + [0, start - reach])
    right = min([b for b in breaks if b >= end] + [len(page), end + reach])
    return left, right


def _share_of(text: str, at: int) -> float | None:
    """The percentage asked as turnover. Not certain, so None, when words about similar works stand before it."""
    for p in _PERCENT.finditer(text):
        if re.match(r"[\s)]*(?:of|का|की)", text[p.end():p.end() + 8], re.I) or re.search(r"estimated|अनुमानित|tender\s*value", text[p.end():], re.I):
            return None if p.start() > at and _SIMILAR.search(text[at:p.start()]) else float(p.group(1))
    return None


def _find_turnover(pages: list[str], tables: list[list[Rows]] | None = None) -> tuple[Fact | None, Fact | None]:
    amount: Fact | None = None
    percent: Fact | None = None
    for n, page in enumerate(pages, start=1):
        for cell in cells_of_page(tables, n):
            if percent is None and (t := _TURNOVER.search(cell.value)) and (share := _share_of(cell.value, t.end())):
                percent = Fact(share, n, _quote(page, Cell("", cell.value, "")))
        for m in _TURNOVER.finditer(page):
            left, right = _sentence_around(page, m.start(), m.end())
            text = page[left:right]
            at = m.end() - left
            column = column_text(page, m.start())
            if amount is None:
                found = [a for a in find_money(text) if a.value >= 10_000]
                after = [a for a in found if a.start >= at]
                pick = (after or found or [None])[0]
                if pick:
                    amount = Fact(pick.value, n, _squash(text)[:400])
                elif (s := header_scale(text[at:at + 60])) > 1 and (b := _BARE.search(text, at)):
                    amount = Fact(scaled(_figure(b.group(1)), s), n, _squash(text)[:400])
            if percent is None:
                said, start = (column, column.find(m.group().split()[0])) if column and _PERCENT.search(column) else (text, at)
                # two columns run through each other on this line: a percentage of the next column proves nothing
                if (said is column or not column) and (share := _share_of(said, start)):
                    percent = Fact(share, n, _squash(text)[:400])
    return amount, percent


_SIMILAR = re.compile(
    r"similar\s*(?:nature|completed|type|kind|works?|contracts?|suppl(?:y|ies)|services?|jobs?|projects?|assignments?|orders?|items?|goods|categor)"
    r"|(?:suppl|execut|complet|provid|undertak|manufactur)\w*\s+(?:\w+\s+){0,4}similar\b|(?:works?|contracts?|services?|orders?)\s*of\s*(?:a\s*)?similar|(?:समान|समरूप|सदृश|इसी)\s*(?:प्रकृति|प्रकार|कार्य)", re.I)
_DONE = re.compile(r"complet|execut|experience|carried\s*out|supplied|awarded|अनुभव|पूर्ण|संपादित|सम्पादित|किया\s*हो", re.I)
_COUNTS = {"one": 1, "single": 1, "two": 2, "three": 3, "1": 1, "2": 2, "3": 3, "01": 1, "02": 2, "03": 3,
           "एक": 1, "दो": 2, "तीन": 3, "०१": 1}
_LEVEL = re.compile(
    r"(?<![\w.])(one|single|two|three|0?[123]|एक|दो|तीन)(?![\w.%])(?:\s*\(\s*\w+\s*\))?\s*(?:nos?\.?\s*)?(?:similar|समान|समरूप|completed|works?|contracts?|orders?|कार्य|services?|suppl\w+|projects?)"
    r"[^;।]{0,200}?(\d{2,3})\s*(?:\([^)]{0,30}\)\s*)?(?:%|per\s*cent|percent|प्रतिशत)", re.I)


def _find_similar(pages: list[str]) -> Fact | None:
    best: Fact | None = None
    for n, page in enumerate(pages, start=1):
        for m in _SIMILAR.finditer(page):
            left, right = max(0, m.start() - 250), min(len(page), m.end() + 700)
            near = page[left:right]
            if not _DONE.search(near):
                continue
            levels = []
            for lv in _LEVEL.finditer(near):
                pair = (_COUNTS[lv.group(1).lower()], int(lv.group(2)))
                if pair not in levels and 10 <= pair[1] <= 100:
                    levels.append(pair)
            s, e = _sentence_around(page, m.start(), m.end())
            fact = Fact(sorted(levels, reverse=True), n, _squash(page[s:e])[:400])
            if best is None or len(fact.value) > len(best.value):
                best = fact
    return best


def _with_clause(fact: Fact | None, pages: list[str]) -> Fact | None:
    """The numbered clause the quoted words fall under, when the page has one."""
    if fact is None or fact.clause_ref:
        return fact
    needle = normalize(fact.snippet)[:60]
    tracker, seen = ClauseTracker(), ""
    ref = None
    for line in pages[fact.page_number - 1].splitlines():
        opened = tracker.feed(line)
        ref = opened or ref
        seen = normalize(seen + " " + line)
        if needle and needle in seen:
            fact.clause_ref = ref
            break
        seen = seen[-400:]
    return fact


_HINDI_WORD = re.compile(r"[\u0900-\u097f\u0180-\u02ff\u1e00-\u1eff\ufffd]*[\u0900-\u097f][\u0900-\u097f\u0180-\u02ff\u1e00-\u1eff\ufffd]*")
# A vowel sign with no letter to stand on, or a stray sign of another alphabet inside a Hindi word.
_DAMAGED = re.compile(r"^[\u093e-\u094d]|[\u093e-\u094c][\u093e-\u094c]|[\u0180-\u02ff\u1e00-\u1eff\ufffd]")


def damaged_hindi(page: str) -> bool:
    """A Hindi page whose letters came out of the PDF in the wrong order or as other signs. Its words cannot be trusted."""
    words = _HINDI_WORD.findall(page)
    return len(words) >= 40 and len(re.findall(r"[\u0900-\u097f]", page)) > len(re.findall(r"[A-Za-z]", page)) and sum(bool(_DAMAGED.search(w)) for w in words) >= 0.1 * len(words)


def pages_worth_tables(pages: list[str]) -> set[int]:
    """
    Indexes of pages where a table could still settle a fact the plain text leaves open. Finding tables is by far the
    slowest part of reading a page, and most pages of a tender have nothing left to settle.
    """
    found = find_facts(pages)
    missing = {key for key, fact in (("estimated", found.estimated_value_inr), ("emd", found.emd_inr), ("fee", found.tender_fee_inr)) if fact is None}
    missing |= {key for key, fact in (("closing", found.closing_at), ("opening", found.opening_at), ("pre_bid", found.pre_bid_at))
                if fact is None or not (fact.value.hour or fact.value.minute)}
    turnover = found.turnover_inr is None and found.turnover_percent is None
    out = set()
    for i, page in enumerate(pages):
        text = fold_digits(page or "")
        if {k for _, _, k in _labels(text, (*_MONEY_KEYS, *_DATE_KEYS))} & missing or (turnover and _TURNOVER.search(text)):
            out.add(i)
    return out


def find_facts(pages: list[str], tables: list[list[Rows]] | None = None) -> NitFacts:
    """Facts of a document given its page texts (index 0 = page 1) and, when the reader found them, the tables of each page."""
    pages = [fold_digits(p or "") for p in pages]
    tables = [[[[fold_digits(c) if c else c for c in row] for row in rows] for rows in page] for page in tables or []]
    amount, percent = _find_turnover(pages, tables)
    out = NitFacts(
        opening_at=_find_date_fact(pages, "opening", tables), pre_bid_at=_find_date_fact(pages, "pre_bid", tables),
        turnover_inr=amount, turnover_percent=percent, similar_work=_find_similar(pages),
    )
    out.estimated_value_inr = _find_money_fact(pages, "estimated", out, tables)
    out.emd_inr = _find_money_fact(pages, "emd", out, tables)
    out.tender_fee_inr = _find_money_fact(pages, "fee", out, tables)
    out.closing_at = _find_closing(pages, out, tables)
    out.unreadable = [n for n, page in enumerate(pages, start=1) if damaged_hindi(page)]
    if out.estimated_value_inr and out.emd_inr and out.emd_inr.value * 4 > out.estimated_value_inr.value:
        out.several["estimated"] = [out.estimated_value_inr.value]  # a deposit is a few percent of the cost: one of the two was misread
        out.estimated_value_inr = None
    for name in ("estimated_value_inr", "emd_inr", "tender_fee_inr", "closing_at", "opening_at", "pre_bid_at",
                 "turnover_inr", "turnover_percent", "similar_work"):
        _with_clause(getattr(out, name), pages)
    tracker = ClauseTracker()
    for page in pages:
        for line in page.splitlines():
            if (ref := tracker.feed(line)) and ref not in out.clause_refs:
                out.clause_refs.append(ref)
    return out


def amount_on_pages(value: float, pages: list[str]) -> bool:
    """Whether some page states this many rupees, in any format (also a bare figure or a "(Rs. in Lakh)" column)."""
    target = int(round(value))
    if target == 0:
        return any(re.search(r"\bnil\b|exempt|not\s*required|not\s*applicable|शून्य|(?<!\d)0(?:\.0+)?(?!\d)", p, re.I) for p in pages)
    tolerance = max(1, target // 100_000)
    for page in pages:
        t = fold_digits(page)
        if any(abs(m.value - target) <= tolerance for m in find_money(t)):
            return True
        scales = {1} | ({100_000} if re.search(r"lakh|lac|लाख", t, re.I) else set()) | ({10_000_000} if re.search(r"crore|\bcr\b|करोड", t, re.I) else set())
        for raw in re.findall(r"(?<![\w.,])\d[\d,]*(?:\.\d+)?(?!\d)", t):
            n = float(raw.replace(",", "") or 0)
            if any(abs(n * s - target) <= tolerance for s in scales):
                return True
    return False


def date_on_pages(value: datetime, pages: list[str]) -> bool:
    return any(d.value.date() == value.date() for p in pages for d in find_dates(p))


def labels_of_amount(value: float, pages: list[str]) -> set[str | None]:
    """What the notice calls this amount wherever it states it: "emd", "fee", "estimated", "other_money" or None."""
    out: set[str | None] = set()
    for page in (fold_digits(p or "") for p in pages):
        labels = _labels(page, _MONEY_KEYS)
        for m in find_money(page):
            if same_amount(m.value, value):
                before = [k for s, e, k in labels if e <= m.start and m.start - e < WINDOW]
                out.add(before[-1] if before else None)
    return out
