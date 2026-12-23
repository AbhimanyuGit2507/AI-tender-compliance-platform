"""
Header facts of an NIT found by rules, each with the page and the words it was read from. No AI.

Used three ways: to fill a fact the AI missed, to check a fact the AI stated, and as the scored baseline of the
golden set. A fact is only returned when its label and its value stand together on a page; otherwise it is absent.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable

from app.services.citations import normalize
from app.services.clause_split import ClauseTracker
from app.services.dates_parse import find_dates
from app.services.money_parse import find_money, fold_digits, header_scale

WINDOW = 260


@dataclass
class Fact:
    value: Any
    page_number: int
    snippet: str
    clause_ref: str | None = None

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


def _rx(*parts: str) -> re.Pattern:
    return re.compile("|".join(parts), re.I)


_BID = r"(?:e-?\s*)?(?:bids?|tenders?|offers?|quotations?|proposals?|rfp|निविदा\w*)"
LABELS: dict[str, re.Pattern] = {
    "estimated": _rx(
        r"estimated\s*(?:contract\s*|tender(?:ed)?\s*|project\s*|bid\s*)?(?:cost|value|amount|price)(?:\s*(?:put\s*to\s*tender|of\s*(?:the\s*)?(?:work|project|contract|tender|services?|supply)))?",
        r"\b(?:ecpt|ecv|nit\s*amount|advertised\s*(?:cost|value))\b", r"(?:approx(?:imate|\.)?|probable|tentative)\s*(?:cost|value|amount)(?:\s*of\s*(?:the\s*)?(?:work|contract|project|tender))?",
        r"\btender\s*value\b", r"estimated\s*to\s*cost",
        r"^(?:cost|amount)\s*\((?:in\b|rs|₹)[^)]*\)$",  # a whole table heading: "Cost (Rs. in Lacs)"
        r"(?:cost|value)\s*of\s*(?:the\s*)?(?:work|project)(?=\s*(?:\(|:|₹|rs|is\b))", r"probable\s*amount\s*of\s*contract",
        r"(?:अनुमानित|प्राक्कलित|आगणित)\s*(?:लागत|राशि|मूल्य|कीमत)"),
    "emd": _rx(r"earnest\s*money(?:\s*deposit)?(?:\s*\(\s*e\.?m\.?d\.?\s*\))?", r"\be\.?m\.?d\b\.?", r"\bbid\s*security\b", r"(?:धरोहर|अमानत|बयाना|अग्रिम)\s*(?:राशि|धन)", r"अर्नेस्ट\s*मनी"),
    "fee": _rx(r"(?:cost|price|fee)\s*of\s*(?:the\s*)?(?:tender|bid)\s*(?:document|form|paper)s?", r"(?:tender|bid|document|e-?tender(?:ing)?)\s*(?:document\s*|form\s*|processing\s*)?(?:fees?|cost)\b",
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
_SHARE_BEFORE = re.compile(r"(?:%|per\s*cent|percent|प्रतिशत|times|fraction)\)?\s*(?:of|का)?\s*(?:the\s*)?(?:total\s*)?$", re.I)
_NIL = re.compile(r"^[\s:|\-–.()]*(?:(?:amount|राशि|rs\.?|₹)[\s:|\-–.]*)*(?:nil\b|not\s*(?:required|applicable)|exempt(?:ed)?\s*for\s*all|शून्य)", re.I)
_THRESHOLD = re.compile(r"\b(?:less|more|greater|higher|lower)\s*than|\b(?:above|below|exceed\w*|beyond|up\s*to|between)\b", re.I)
_BARE = re.compile(r"(?<![\w.,/:\-])(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d{4,11}(?:\.\d{1,2})?|\d{1,6}\.\d{1,2})(?!\d|,\d|[./:\-]\d|\s*%)")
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
    """(header, value, start, end) for rows written "a | b | c" under a header row, first data row only."""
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


def _money_in(window: str, label: str) -> tuple[int, int, int] | None:
    """(rupees, start, end) of the amount a label introduces: a marked amount, or a bare figure right after it."""
    scale = header_scale(label + " " + window[:60])
    bare = next((m for m in _BARE.finditer(window) if not re.fullmatch(r"(?:19|20)\d\d", m.group(1))
                 and not re.match(r"\s*(?:days?|months?|years?|दिन|माह|km|nos)", window[m.end():], re.I)), None)
    marked = next(iter(find_money(window)), None)
    if scale > 1 and bare and (marked is None or bare.start() <= marked.start + 4):
        m2 = marked and marked.start <= bare.start() and marked.value > 100_000  # "Rs. 83.20 Lakh" under "(in Lakh)"
        if not m2:
            return int(round(float(bare.group(1).replace(",", "")) * scale)), bare.start(), bare.end()
    if bare and ("," in bare.group(1) or re.match(r"\d{4}", bare.group(1))) and bare.start() < 70 and (marked is None or bare.start() < marked.start):
        return int(round(float(bare.group(1).replace(",", "")))), bare.start(), bare.end()
    return (marked.value, marked.start, marked.end) if marked else None


def _find_money_fact(pages: list[str], key: str) -> Fact | None:
    best: tuple[tuple, Fact] | None = None
    for n, page in enumerate(pages, start=1):
        for label, value, s, e in _revised_cells(page):
            if LABELS[key].search(label) and (hit := _money_in(value, "")):
                return Fact(hit[0], n, _squash(page[s:e])[:400])
        for head, value, s, e in _pipe_table(page):
            m = LABELS[key].search(head)
            if m and not _SHARE_BEFORE.search(head[:m.start()]) and (hit := _money_in(value, head)):
                cand = ((0, n), Fact(hit[0], n, _squash(page[s:e])[:400]))
                best = cand if best is None or cand[0] < best[0] else best
        labels = _labels(page, _MONEY_KEYS)
        for i, (s, e, k) in enumerate(labels):
            if k != key or _SHARE_BEFORE.search(page[max(0, s - 40):s]):
                continue
            limit = min(e + WINDOW, labels[i + 1][0] if i + 1 < len(labels) else len(page))
            window = page[e:limit]
            if key in ("emd", "fee") and _NIL.match(window):
                return_value, vs, ve = 0, 0, min(len(window), 30)
                nl = window.find("\n", 3)
                ve = nl if 0 < nl < 40 else ve
            else:
                hit = _money_in(window, page[s:e])
                if not hit:
                    continue
                return_value, vs, ve = hit
                between = window[:vs]
                if re.search(r"(?:%|per\s*cent|percent|प्रतिशत)\s*(?:of|का|की)\b", between, re.I):
                    continue  # "2% of ...": a share, the figure belongs to something else
                if _THRESHOLD.search(between):
                    continue  # "bids of estimated value less than Rs. 5 lakh": a rule, not this tender's value
            # nearest value wins; a label that starts its line beats one inside a sentence
            at_line_start = not re.search(r"\w{3,}", page[page.rfind("\n", 0, s) + 1:s])
            rank = (1 if at_line_start and vs < 90 else 2 if vs < 90 else 3, n)
            cand = (rank, Fact(return_value, n, _snippet(page, s, e + ve)))
            best = cand if best is None or cand[0] < best[0] else best
    return best[1] if best else None


def _find_date_fact(pages: list[str], key: str) -> Fact | None:
    best: tuple[tuple, Fact] | None = None
    for n, page in enumerate(pages, start=1):
        for label, value, s, e in _revised_cells(page):
            if LABELS[key].search(label) and (dates := find_dates(value)):
                return Fact(dates[0].value, n, _squash(page[s:e])[:400])
        for head, value, s, e in _pipe_table(page):
            if LABELS[key].search(head) and (dates := find_dates(value)):
                cand = ((1, n), Fact(dates[0].value, n, _squash(page[s:e])[:400]))
                best = cand if best is None or cand[0] < best[0] else best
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
            cand = ((rank, n), Fact(chosen.value, n, _snippet(page, s, e + chosen.end)))
            best = cand if best is None or cand[0] < best[0] else best
    return best[1] if best else None


_TURNOVER = re.compile(r"turn\s*-?\s*over|टर्न\s*ओवर|कारोबार|आवर्त", re.I)
_PERCENT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*(?:\([^)]{0,30}\)\s*)?(?:%|per\s*cent|percent|प्रतिशत)", re.I)


def _sentence_around(page: str, start: int, end: int, reach: int = 420) -> tuple[int, int]:
    """The clause that holds [start, end): bounded by blank lines, numbered lines and full stops before a new line."""
    breaks = [m.end() for m in re.finditer(r"\n\s*\n|[.;।]\s*\n|\n(?=\s*(?:\(?[a-z]\)|\(?[ivx]+\)|\d+(?:\.\d+)*[.)]?\s))|(?<=[a-z)\d]{2}[.;])\s+(?=[A-Z])|।", page)]
    left = max([b for b in breaks if b <= start] + [0, start - reach])
    right = min([b for b in breaks if b >= end] + [len(page), end + reach])
    return left, right


def _find_turnover(pages: list[str]) -> tuple[Fact | None, Fact | None]:
    amount: Fact | None = None
    percent: Fact | None = None
    for n, page in enumerate(pages, start=1):
        for m in _TURNOVER.finditer(page):
            left, right = _sentence_around(page, m.start(), m.end())
            text = page[left:right]
            at = m.end() - left
            if amount is None:
                found = [a for a in find_money(text) if a.value >= 10_000]
                after = [a for a in found if a.start >= at]
                pick = (after or found or [None])[0]
                if pick:
                    amount = Fact(pick.value, n, _squash(text)[:400])
                elif (s := header_scale(text[at:at + 60])) > 1 and (b := _BARE.search(text, at)):
                    amount = Fact(int(round(float(b.group(1).replace(",", "")) * s)), n, _squash(text)[:400])
            if percent is None:
                for p in _PERCENT.finditer(text):
                    if re.match(r"[\s)]*(?:of|का|की)", text[p.end():p.end() + 8], re.I) or re.search(r"estimated|अनुमानित|tender\s*value", text[p.end():], re.I):
                        percent = Fact(float(p.group(1)), n, _squash(text)[:400])
                        break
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


def find_facts(pages: list[str]) -> NitFacts:
    """Facts of a document given its page texts (index 0 = page 1)."""
    pages = [fold_digits(p or "") for p in pages]
    amount, percent = _find_turnover(pages)
    out = NitFacts(
        estimated_value_inr=_find_money_fact(pages, "estimated"), emd_inr=_find_money_fact(pages, "emd"),
        tender_fee_inr=_find_money_fact(pages, "fee"), closing_at=_find_date_fact(pages, "closing"),
        opening_at=_find_date_fact(pages, "opening"), pre_bid_at=_find_date_fact(pages, "pre_bid"),
        turnover_inr=amount, turnover_percent=percent, similar_work=_find_similar(pages),
    )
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
