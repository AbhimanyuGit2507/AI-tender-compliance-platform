"""
How long the bid and the EMD must stay valid, as the tender states it.

Tenders put several periods side by side ("bid validity is 120 days and the EMD 45 days beyond it; EMD refunded within
30 days"). A period counts only when it is tied to its own subject by a word of validity with nothing else in between.
What cannot be tied is left out, and the caller says that it must be checked.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.services.clause_text import find_dates
from app.services.money_parse import _SMALL, _hi, fold_digits

_WORD = "|".join(sorted((re.escape(w) for w in _SMALL if len(w) > 1), key=len, reverse=True))
_NUMBER = rf"(?:\d{{1,3}}|(?:one\s+)?hundred(?:\s+and)?(?:[\s-]+(?:{_WORD}))*|(?:{_WORD})(?:[\s-]+(?:{_WORD}))*(?:\s+hundred(?:\s+and)?(?:[\s-]+(?:{_WORD}))*)?)"
_PERIOD = re.compile(rf"(?<![\w.,/])(?P<n>{_NUMBER})(?:\s*[/(\[]+\s*[\w\s-]{{1,40}}?[)\]]+)?\s*[(\[]?\s*(?:calendar\s+|clear\s+|consecutive\s+)?(?P<u>days?|weeks?|months?|years?|दिनो?ं?|दिवस|माह|महीने|वर्ष)(?![\w])", re.I)
_EMD = r"\bE\.?M\.?D\b\.?|earnest\s+money(?:\s+deposit)?|bid[\s-]*(?:security|guarantee|bond)|tender\s+(?:security|guarantee)|बयाना|धरोहर|अमानत"
_OTHER = (r"performance\s+(?:\w+\s+)?(?:security|guarantee|bond)|\be?PBG\b|security\s+deposit|defects?\s+liability|warranty|guarantee\s+period|\bDLP\b|insurance|solvency|certificates?|licen[cs]es?|"
          r"digital\s+signature|\bDSC\b|agreement|contract\s+period|retention|registration|rate\s+contract|निष्पादन")
_BID = r"(?:bids?|tenders?|offers?|quotations?|proposals?|(?:quoted\s+)?(?:rates?|prices?)|निविदा|दरें|प्रस्ताव)"
_SUBJECT = re.compile(rf"(?P<emd>{_EMD})|(?P<other>{_OTHER})|(?P<bid>(?<!\w){_BID}(?!\w))", re.I)
_VALID = re.compile(r"\bvalid(?:ity)?\b|\bopen\s+for\s+acceptance\b|\bin\s+force\b|\bhold\s+good\b|\bheld\s+firm\b|\bremain\s+(?:firm|open|binding)\b|\bexpir\w+|\bkept\s+open\b|वैध\w*|मान्य", re.I)
_BREAK = re.compile(r"\b(?:paid|pay|payment|bills?|sign(?:ed)?|complet\w+|refund\w*|return\w*|releas\w+|discharg\w+|within|commenc\w+|notice|exten[ds]\w*|extension|deposit(?:ed)?\s+within|issued?|"
                    r"not\s+(?:older|earlier)|forfeit\w*|withdraw\w*|debarr\w*)\b|वापस|भुगतान", re.I)
_ENDS = r"(?:the\s+)?(?:date\s+of\s+)?(?:the\s+)?(?:end|expiry|expiration|lapse|completion|last\s+date|last\s+day|final\s+day|close)?\s*(?:of\s+)?(?:the\s+)?(?:original\s+|initial\s+|stipulated\s+|final\s+|above\s+|said\s+|prescribed\s+|required\s+|extended\s+)*"
_BID_VALIDITY = rf"(?:{_BID}(?:'?s'?)?\s+(?:offer\s+)?validity|validity(?:\s+period)?\s+(?:of|for)\s+(?:the\s+)?(?:\w+\s+)?{_BID}|validity(?:\s+period)?\b|period\s+of\s+(?:{_BID}\s+)?validity|निविदा\s+(?:की\s+)?वैधता)"
_BEYOND_AFTER = re.compile(rf"^[\s,)]*(?:(?:or\s+more|at\s+least|more|further|additional|extra)\s+)?(?:beyond|after|past|from|over(?:\s+and\s+above)?|in\s+addition\s+to|in\s+excess\s+of|longer\s+than|more\s+than|exceeding|counted\s+from)\s+{_ENDS}{_BID_VALIDITY}", re.I)
_BEYOND_BEFORE = re.compile(rf"(?:{_BID_VALIDITY}\s*(?:period\s*)?(?:\+|plus|and\s+a\s+further|with\s+a\s+further)\s*(?:a\s+period\s+of\s+)?|(?:beyond|exceed(?:ing|s)?|outlast|past|after|longer\s+than)\s+{_ENDS}{_BID_VALIDITY}[^.;]{{0,40}}?\b(?:by|for)\s+(?:a\s+)?(?:(?:further|minimum|period|at\s+least|not\s+less\s+than|another|of)\s+)*)$", re.I)
_LATER = re.compile(r"^[\s,)]*(?:or\s+more\s+)?(?:beyond|after|past|over\s+and\s+above|in\s+addition)", re.I)  # beyond something we could not name
_OPENING = re.compile(r"^[^.;]{0,40}?\b(?:from|after|of|beyond)\b[^.;]{0,50}?\b(?:opening|submission|receipt|due\s+date|closing|last\s+date|tender\s+date|bid\s+date|NIT)|^[^.;]{0,30}(?:खुलने|खोलने|अंतिम)", re.I)

# Periods of something else inside a sentence on validity, and the drafting notes printed under a form.
_ASIDE = re.compile(r"\b(?:expiry|expiration|lapse)\s+of\s*$|\bwithin\s+(?:a\s+period\s+of\s+)?$|shortfall|claim\s+period|grace|\bafter\s+(?:expiry\s+of\s+)?$", re.I)
_GUIDANCE = re.compile(r"to\s+be\s+worked\s+out|strike\s+out", re.I)
_DATE_BEFORE = re.compile(r"\b(?:opening|submission|receipt|receiving|closing|due\s+date|last\s+date|deadline|acceptance|award|value|amount|%|cent)\s+(?:of|for)\s+(?:the\s+)?(?:\w+\s+)?$", re.I)
_DATE_AFTER = re.compile(r"\s*(?:opening|due|closing|end\s+date|submission|documents?|fee|notice|inviting|amount|value|cost|capacity|number|evaluation|processing|खुल|खोल|प्रपत्र|शुल्क)", re.I)


def count_of(text: str) -> int | None:
    text = text.strip().lower()
    if text.isdigit():
        return int(text)
    total = 0
    for w in re.findall(r"[a-z]+|[\u0900-\u097f]+", text):
        w = _hi(w)
        if w in ("hundred", "सौ"):
            total = max(total, 1) * 100
        elif w in _SMALL:
            total += _SMALL[w]
    return total or None


@dataclass
class Period:
    days: int           # the shortest it can mean: a month is at least 30 days here
    days_max: int       # the longest: a month is at most 31 days
    start: int
    end: int
    text: str
    months: bool = False


def periods(text: str) -> list[Period]:
    out: list[Period] = []
    for m in _PERIOD.finditer(text):
        # "one eighty (180) days": the figure in brackets is surer than the words before it.
        figure = None if m["n"].strip().isdigit() else re.search(r"[(\[]\s*(\d{1,3})\s*[)\]]", m.group())
        n = int(figure[1]) if figure else count_of(m["n"])
        if not n:
            continue
        u = m["u"].lower()
        low, high = (7, 7) if u.startswith("week") else (30, 31) if u.startswith("month") or u in ("माह", "महीने") else (365, 366) if u.startswith("year") or u == "वर्ष" else (1, 1)
        out.append(Period(n * low, n * high, m.start(), m.end(), m.group(), high == 31))
    # "6 months (180 days)": the days in brackets say it exactly.
    exact = [p for i, p in enumerate(out) if i and re.fullmatch(r"[\s(\[,]*(?:i\.e\.?|or|say)?[\s(,]*", text[out[i - 1].end:p.start]) and out[i - 1].days_max > out[i - 1].days]
    return [p for i, p in enumerate(out) if not (i + 1 < len(out) and out[i + 1] in exact)]


def _tied(text: str, a: int, b: int) -> bool:
    """A word of validity links the subject at `a` with the period ending at `b`, and nothing else comes between."""
    span = text[a:b]
    last = None
    for last in _VALID.finditer(span):
        pass
    if last is None:
        return False
    return len(span) - last.end() <= 110 and not _BREAK.search(span[max(0, last.start() - 45):])


_SINCE = [(re.compile(p, re.I), says) for p, says in (
    (r"(?:last\s+date|due\s+date|closing|deadline|end\s+date|final\s+date|अंतिम\s+(?:तिथि|दिनांक))", "the last date of submission of bids"),
    (r"opening\s+of\s+(?:the\s+)?(?:price|financial|commercial)|(?:price|financial|commercial)\s+(?:bids?\s+)?opening", "the date of opening of price bids"),
    (r"opening\s+of\s+(?:the\s+)?(?:technical|techno|qualification|pre-?qualification)|technical\s+(?:bids?\s+)?opening", "the date of opening of technical bids"),
    (r"opening|\bopened\b|खुलने|खोलने|खोले", "the date of opening of bids"),
    (r"date\s+of\s+(?:\w+\s+)?(?:submission|receipt)|submission\s+date|bid\s+date", "the date of submission of the bid"),
    (r"date\s+of\s+(?:the\s+)?(?:issue\s+of\s+)?(?:NIT|tender\s+notice|notice|publication)", "the date of the tender notice"))]


def _since(text: str, subject: int, p: Period) -> str | None:
    """From when the tender counts the period: the words after it, else those between the subject and the period, else those before."""
    after = re.match(r"[^.;।]{0,30}?\b(?:from|after|since|reckoned|counted|beyond|following|of)\b(?P<x>[^.;।]{0,90})", text[p.end:], re.I)
    tail = re.split(r"\band\b|\bor\b|,", after["x"])[0] if after else ""
    middle = text[subject:p.start]
    ahead = re.search(r"\bfrom\b(?P<x>[^.;।]{0,90})$", text[max(0, subject - 120):subject], re.I)
    for place in (tail, middle if re.search(r"\bfrom\b|\bafter\b|से", middle, re.I) else "", ahead["x"] if ahead else ""):
        for rx, says in _SINCE if place else ():
            if rx.search(place):
                return says
    return None


def _read(items: list[Any]) -> list[tuple[str, dict]]:
    """[("emd" | "bid", {"days", "days_max", "from", ...cite})] in reading order."""
    out: list[tuple[str, dict]] = []
    doc, before = None, None
    for s in items:
        text = fold_digits(s.text)
        # "from the date of opening of tender" names a date, not the thing that is valid.
        subjects = [(m.lastgroup, m.start(), m.end()) for m in _SUBJECT.finditer(text) if m.lastgroup != "bid" or not (
            _DATE_BEFORE.search(text[:m.start()]) or _DATE_AFTER.match(text[m.end():]))]
        carried = before if doc == s.doc_id and re.match(r"\s*(?:it|the\s+same|this|such|which|its|the\s+(?:BG|bank\s+guarantee|instrument|FDR|validity)|validity|BG)\b", text, re.I) else None
        found = periods(text)
        for p in found:
            beyond = bool(_BEYOND_AFTER.search(text[p.end:]) or _BEYOND_BEFORE.search(text[:p.start]))
            ahead = [x for x in subjects if x[2] <= p.start]
            if beyond and (emd := [x for x in subjects if x[0] in ("emd", "other") and x[1] < p.start]):
                # "beyond the bid validity by 45 days": the bid named last is the yardstick, not the subject.
                ahead = emd
            kind, a = (ahead[-1][0], ahead[-1][1]) if ahead else (carried, 0) if carried else (None, 0)
            ok = kind is not None and _tied(text, a, p.start)
            if kind and not ok and ahead and re.search(r"valid|वैध", text[max(0, ahead[-1][1] - 60):ahead[-1][1]], re.I):
                # "validity of tender 90 days", "validity period of the bid security: 180 days"
                gap = text[ahead[-1][2]:p.start]
                ok = len(gap) <= 60 and not _BREAK.search(gap)
            if kind and not ok and re.match(r"[^.;।]{0,25}(?:वैध|मान्य)", text[p.end:]) and not _BREAK.search(text[a:p.start]):
                ok = True  # Hindi puts the verb last
            if not ok and not ahead:
                after = next((x for x in subjects if x[1] >= p.end), None)
                near = text[p.end:after[1] if after else p.end]
                if after and len(near) < 60 and _VALID.search(text[max(0, p.start - 50):after[2] + 12]) and not _BREAK.search(text[max(0, p.start - 40):after[2]]):
                    kind, ok = after[0], True
            if kind == "bid" and any(x[0] == "emd" and x[1] < p.start for x in subjects) and re.search(r"(?:=|\bi\.?\s?e\b\.?|\btotal(?:ling)?|\bsay)\W*$", text[:p.start], re.I):
                continue  # "60 days more than the validity of the offer (90 + 60 = 150 days)" sums up the EMD, not the bid
            if not ok or kind not in ("emd", "bid") or not 7 <= p.days <= 1100:
                continue
            rest = text[p.end:]
            if _ASIDE.search(text[max(0, p.start - 60):p.start]) or _GUIDANCE.search(text[:p.start]):
                continue
            if re.match(r"\W*(?:calculated\s+|counted\s+)?(?:from|after)\s+(?:the\s+|his\s+)?(?:date\s+of\s+)?(?:the\s+|his\s+)?(?:issue\s+of\s+)?(?:rate\s+contract|last\s+payment|defect|BG\b|PBG|agreement|award|contract|work\s+order|sign|completion|LOA)", rest, re.I):
                continue  # how long a rate contract or an awarded work runs, not how long the bid is open
            if beyond:
                start = "bid_validity" if kind == "emd" else None
            elif _OPENING.search(rest) or re.search(r"(?:खुलने|खोलने|अंतिम)[^.;।]{0,30}से\s*$", text[:p.start]):
                start = "opening"
            elif _LATER.search(rest):
                start = "unclear"
            else:
                start = "opening" if kind == "bid" or p.days >= 90 else "unclear"
            if start:
                out.append((kind, {"days": p.days, "days_max": p.days_max, "months": re.sub(r"\s+", " ", p.text).strip() if p.months else None, "from": start, "since": _since(text, a, p) if kind == "bid" else None, "weak": kind == "bid" and bool(ahead) and bool(re.search(r"rate|price|दर", text[ahead[-1][1]:ahead[-1][2]], re.I)), **s.cite()}))
        for m in re.finditer(r"valid[^.;]{0,30}?\b(?:up\s*to|till|until|through)\b", text, re.I):
            ahead = [x for x in subjects if x[1] <= m.start()]
            on = find_dates(text[m.end():m.end() + 30])
            if ahead and ahead[-1][0] == "emd" and on:
                out.append(("emd", {"days": 0, "days_max": 0, "from": "date", "until": on[0].date().isoformat(), **s.cite()}))
        if subjects:
            doc, before = s.doc_id, next((x[0] for x in subjects if x[0] != "bid"), "bid")
    return out


def bid_validity(items: list[Any]) -> dict | None:
    """The period bids must stay open. The longest one stated; `conflict` when the tender states different ones."""
    found = [x for k, x in _read(items) if k == "bid"]
    # "Prices shall be valid for a period of one year" is about the contract when the bid has a period of its own.
    found = [x for x in found if not x["weak"]] or found
    if not found:
        return None
    best = max(found, key=lambda x: x["days"])
    out = {k: v for k, v in best.items() if k not in ("from", "since", "weak") and v is not None}
    # The starting point is repeated in our letters only when every place in the tender agrees on it.
    since = {x["since"] for x in found if x.get("since") and x["days"] == best["days"]}
    if len(since) == 1:
        out["since"] = since.pop()
    if len({x["days"] for x in found}) > 1:
        out["conflict"] = sorted({x["days"] for x in found})
    return out


_READ_AS = re.compile(r"(?:\bfor\b.{0,160}?[\"”“'’]\s*,?\s*(?:please\s+)?read\s*(?:as)?|\b(?:may|shall|should|to)\s+be\s+read\s+as|\b(?:amended|revised|changed|modified|extended|increased|reduced)\s+(?:from\b.{0,80}?\bto|to|as))\b(?P<new>.{0,120})", re.I | re.S)
_BID_VALIDITY_WORDS = re.compile(rf"{_BID}(?:'?s'?)?\s+(?:offer\s+)?validity|validity(?:\s+period)?\s+(?:of|for)\s+(?:the\s+)?(?:\w+\s+)?{_BID}", re.I)


def amended(per_document: list[list[Any]]) -> dict | None:
    """The period of bid validity the corrigenda give, one list of sentences for each. `conflict` when they differ: we do not know which came last."""
    found: list[dict] = []
    for items in per_document:
        said = None
        for s in items:
            text = fold_digits(s.text)
            if not _BID_VALIDITY_WORDS.search(text) or re.search(_EMD, text, re.I):
                continue
            m = _READ_AS.search(text)
            # "120 days instead of 90 days"
            new = m["new"] if m else re.split(r"\b(?:instead|in\s+place|in\s+lieu)\s+of\b", text)[0]
            if (ps := periods(new)) and 7 <= ps[0].days <= 1100:
                p = ps[0]
                said = {"days": p.days, "days_max": p.days_max, **s.cite()} | ({"months": re.sub(r"\s+", " ", p.text).strip()} if p.months else {})
        said = said or bid_validity(items)
        if said:
            found.append(said)
    if not found:
        return None
    out = {**found[-1], "changed": True}
    if len({x["days"] for x in found}) > 1:
        out["conflict"] = sorted({x["days"] for x in found})
    return out


def emd_validity(items: list[Any]) -> list[dict]:
    """Every period the tender states for the EMD, strictest anchors first."""
    found = [x for k, x in _read(items) if k == "emd"]
    order = {"bid_validity": 0, "date": 1, "opening": 2, "unclear": 3}
    return sorted(found, key=lambda x: (order[x["from"]], -x["days"]))
