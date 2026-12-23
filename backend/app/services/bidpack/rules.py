"""What the tender text says, found by rule and always with the page and the exact sentence it came from."""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Iterable

from app.services.bidpack.annexures import LIGATURES, DocPages

_SPLIT = re.compile(r"(?<=[.;।])\s+(?=[A-Z0-9(\"'“\u0900-\u097f])|(?<!\bNo\.)\s(?=\d{1,2}(?:\.\d{1,2})?[.)]\s+[A-Z])")
_ABBREV = re.compile(r"\b(?:No|Nos|Rs|Sr|Dr|Mr|Ms|Smt|viz|i\.e|e\.g|etc|dt|Ltd|Pvt|Co|vs|approx|Cl|Fig|Regd|Govt)\.$", re.I)
_SUBMIT = re.compile(r"submit|upload|furnish|enclos|attach|scanned|cop(?:y|ies)\b|produce|self[\s-]*attest|documentary|shall\s+(?:have|be|possess)|should\s+(?:have|be|possess)|"
                     r"must\s+(?:have|be|possess)|required|mandatory|प्रस्तुत|संलग्न|अपलोड", re.I)


@dataclass
class Sentence:
    doc_id: str
    page: int
    text: str

    def cite(self) -> dict:
        return {"doc_id": self.doc_id, "page": self.page, "quote": self.text[:400]}


class Corpus:
    """The tender's sentences in reading order."""

    def __init__(self, docs: Iterable[DocPages]):
        self.items: list[Sentence] = []
        for d in docs:
            for pno, text in enumerate(d.texts, 1):
                flat = re.sub(r"\n(?=\s*(?:\(?\d{1,2}(?:\.\d{1,2}){0,2}[.)]?\s|\(?[a-z]\)\s|[•●▪-]\s))", " \u2029", (text or "").translate(LIGATURES))
                for chunk in re.sub(r"[ \t\n]+", " ", flat).split("\u2029"):
                    buf = ""
                    for part in _SPLIT.split(chunk):
                        buf = f"{buf} {part}".strip()
                        if not _ABBREV.search(buf):
                            if len(buf) > 3:
                                self.items.append(Sentence(d.doc_id, pno, buf))
                            buf = ""
                    if len(buf) > 3:
                        self.items.append(Sentence(d.doc_id, pno, buf))

    def find(self, pattern: str | re.Pattern, also: str | re.Pattern | None = None, *, asked: bool = False) -> Sentence | None:
        """The first sentence matching both patterns; with `asked`, one that tells the bidder to give something."""
        rx = re.compile(pattern, re.I) if isinstance(pattern, str) else pattern
        rx2 = re.compile(also, re.I) if isinstance(also, str) else also
        for s in self.items:
            if rx.search(s.text) and (rx2 is None or rx2.search(s.text)) and (not asked or _SUBMIT.search(s.text)):
                return s
        return None

    def text(self) -> str:
        return "\n".join(s.text for s in self.items)


def _days(text: str) -> int | None:
    m = re.search(r"\b(\d{2,3})\s*(?:\([^)]{0,30}\)\s*)?(?:calendar\s+)?days\b", text, re.I)
    return int(m.group(1)) if m else None


def emd_rules(c: Corpus) -> dict[str, Any]:
    """{"validity": {"days", "from": "bid_validity" | "opening", ...cite}, "beneficiary": {"name", ...cite}}"""
    out: dict[str, Any] = {}
    emd = r"\bEMD\b|earnest\s+money|bid\s+security"
    s = c.find(emd, r"valid(?:ity)?\b[^.]{0,120}\b\d{2,3}\s*(?:\([^)]{0,30}\)\s*)?(?:calendar\s+)?days")
    if s and (days := _days(s.text)):
        beyond = re.search(r"beyond|after\s+the\s+(?:expiry|end|validity|bid\s+validity|final)|over\s+and\s+above", s.text, re.I)
        out["validity"] = {"days": days, "from": "bid_validity" if beyond else "opening", **s.cite()}
    rx = re.compile(r"in\s+favou?r\s+of\s+(?:the\s+)?[\"'“]?(?P<n>[A-Z][^;\"”]{4,140}?)[\"'”]?(?=\s*(?:,?\s*payable|\bpayable\b|;|(?<!\bNo)\.\s|\.$|\"|”|$|,?\s+(?:from|issued|valid|drawn|and\s+shall|as\s+per)\b))")
    for s in c.items:
        if re.search(emd + r"|demand\s+draft|\bDD\b|\bFDR\b", s.text, re.I) and not re.search(r"performance", s.text, re.I) and (m := rx.search(s.text)):
            out["beneficiary"] = {"name": m["n"].strip(" ,."), **s.cite()}
            break
    return out


def file_rules(c: Corpus) -> dict[str, Any]:
    """The upload limits the tender states: {"max_mb": 5, "cite": {...}, "pdf_only": bool, "pdf_cite"}."""
    out: dict[str, Any] = {}
    s = c.find(r"\b(?:file|document|upload|pdf|scan)", r"(?:size|not\s+(?:exceed|more\s+than)|maximum|max\.?|up\s*to|less\s+than|limit)[^.]{0,80}?\b\d+(?:\.\d+)?\s*(?:MB|KB|megabytes?)\b")
    if s and (m := re.search(r"\b(\d+(?:\.\d+)?)\s*(MB|KB|megabyte)", s.text, re.I)):
        mb = float(m.group(1)) / (1024 if m.group(2).upper() == "KB" else 1)
        out["max_mb"], out["cite"] = round(mb, 3), s.cite()
        out["scope"] = "total" if re.search(r"\btotal\b|all\s+(?:files|documents)|each\s+cover|per\s+cover|in\s+(?:a|one)\s+cover", s.text, re.I) else "file"
    s = c.find(r"\bPDF\b", r"only|format|shall\s+be\s+in|should\s+be\s+in")
    if s:
        out["pdf_only"], out["pdf_cite"] = bool(re.search(r"only", s.text, re.I)), s.cite()
    return out


def validity_days(c: Corpus) -> dict | None:
    valid = re.compile(r"\b(?:bids?|tenders?|offers?|quotations?|rates?)\b[^.]{0,80}\b(?:valid|open\s+for\s+acceptance)|validity\s+(?:period\s+)?of\s+(?:the\s+)?(?:bid|tender|offer)|(?:bid|tender|offer)\s+validity",
                       re.I)
    for s in c.items:
        if valid.search(s.text) and not re.search(r"\bEMD\b|earnest|bid\s+security|guarantee", s.text, re.I) and (d := _days(s.text)):
            return {"days": d, **s.cite()}
    return None


def bid_capacity_formula(c: Corpus) -> dict | None:
    """{"multiplier": "2", ...cite} for a formula of the shape multiplier x A x N - B."""
    x = r"\s*[x×*X.]?\s*"
    s = c.find(rf"(?:\d(?:\.\d+)?{x}\(?\s*A{x}N|A{x}N{x}\d(?:\.\d+)?)[\s)\]]*[-–−]\s*B")
    if not s:
        return None
    m = re.search(rf"(\d(?:\.\d+)?){x}\(?\s*A{x}N|A{x}N{x}(\d(?:\.\d+)?)", s.text, re.I)
    return {"multiplier": m.group(1) or m.group(2), **s.cite()} if m else None


def price_rules(c: Corpus) -> dict[str, Any]:
    """How the price is asked for: basis (percentage / item / lump sum), GST wording and the low-bid rule."""
    out: dict[str, Any] = {}
    for basis, rx in (("percentage", r"percentage\s+rate|percent(?:age)?\s+(?:above|below)|above\s*/\s*below|\bat\s+par\b"),
                      ("item", r"\bitem\s+(?:wise\s+)?rate\b|item-?\s?wise\s+rate"), ("lump_sum", r"lump\s*-?\s*sum\s+(?:tender|bid|contract|basis|price|quote|offer)")):
        if s := c.find(rx):
            out["basis"] = {"value": basis, **s.cite()}
            break
    for s in c.items:
        if not re.search(r"\bGST\b|goods\s+(?:and|&)\s+services?\s+tax|\btax(?:es)?\b", s.text, re.I) or not re.search(r"\brates?\b|price|quote|amount|cost|bid", s.text, re.I):
            continue
        gst = r"(?:\bGST\b|goods\s+(?:and|&)\s+services?\s+tax)"
        extra = re.search(rf"(?:exclu(?:ding|sive\s+of)|except(?:ing)?|without|other\s+than)\s+(?:the\s+)?{gst}|{gst}[^.]{{0,40}}(?:\bextra\b|separately|in\s+addition|over\s+and\s+above|not\s+(?:be\s+)?includ)", s.text, re.I)
        incl = re.search(rf"inclu(?:ding|sive\s+of|de)[^.]{{0,60}}(?:{gst}|all\s+taxes)|{gst}[^.]{{0,30}}(?:is|are|shall\s+be)\s+(?:deemed\s+)?(?:included|inclusive)", s.text, re.I)
        if extra or incl:
            near = [x for x in c.items if x.doc_id == s.doc_id and x.page == s.page]
            pct = next((m for x in [s, *near] if (m := re.search(rf"{gst}[^.%]{{0,40}}?(\d{{1,2}}(?:\.\d+)?)\s*%|(\d{{1,2}}(?:\.\d+)?)\s*%\s*{gst}", x.text, re.I))), None)
            out["gst"] = {"mode": "extra" if extra else "included", "percent": (pct.group(1) or pct.group(2)) if pct else None, **s.cite()}
            break
    low = (r"abnormally\s+low|unbalanced\s+(?:bid|tender|rate)|(?:additional|extra|differential)\s+(?:performance\s+)?(?:security|guarantee)|"
           r"(?:below|less\s+than)\s+[^.]{0,40}estimated|\d+\s*%\s*(?:or\s+more\s+)?below")
    s = c.find(low, r"\d+(?:\.\d+)?\s*%|abnormally")
    if s:
        rule: dict[str, Any] = {**s.cite()}
        t = s.text
        if m := re.search(r"(?:more\s+than\s+)?(\d{1,2}(?:\.\d+)?)\s*%\s*(?:or\s+more\s+)?(?:below|less\s+than|lower)", t, re.I) or \
                re.search(r"(?:below|less|lower)\s+(?:by\s+)?(?:more\s+than\s+)?(\d{1,2}(?:\.\d+)?)\s*%(?!\s+of)", t, re.I):
            rule["below_percent"] = m.group(1)
        elif m := re.search(r"(?:below|less\s+than)\s+(\d{2}(?:\.\d+)?)\s*%\s+of\s+(?:the\s+)?(?:estimated|project|tender|departmental)", t, re.I):
            rule["below_percent"] = str(Decimal(100) - Decimal(m.group(1)))
        if re.search(r"(?:additional|extra|differential)\s+(?:performance\s+)?(?:security|guarantee)", t, re.I) and (
                m := re.search(r"difference\s+between\s+(?:the\s+)?(\d{2}(?:\.\d+)?)\s*%\s+of\s+(?:the\s+)?(?:estimated|project|tender|departmental)[^.]{0,60}\band\s+(?:the\s+)?(?:quoted|tendered|bid|offered|contract)", t, re.I)):
            rule["security_from_percent"] = m.group(1)
        out["low_bid"] = rule
    return out
