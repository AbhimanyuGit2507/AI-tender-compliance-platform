"""What the tender text says, found by rule and always with the page and the exact sentence it came from."""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Iterable

from app.services.bidpack import validity
from app.services.bidpack.annexures import LIGATURES, DocPages
from app.services.bidpack.validity import count_of
from app.services.bidpack.works import last_years
from app.services.money_parse import fold_digits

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


_EMD_WORD = r"\bE\.?M\.?D\b|earnest\s+money|bid[\s-]*security|बयाना|धरोहर|अमानत"


def _hundreds(text: str) -> str:
    """Percentages in one form: "ten per cent", "10 (ten) per cent" and "10%" all read "10%"."""
    t = re.sub(r"(\d)\s*\([^)\d]{2,30}\)\s*(?=%|per\s*cent)", r"\1", fold_digits(text), flags=re.I)
    t = re.sub(r"(\d(?:\.\d+)?)\s*(?:%|per\s*cent(?:age)?\b|प्रतिशत)(?:\s*\([^)\d]{2,40}\))?", r"\1%", t, flags=re.I)

    def words(m: re.Match) -> str:
        first, last = count_of(m["a"] or ""), count_of(m["b"])
        if not last:
            return m[0]
        return f"{first + last}%" if first and first >= 20 > last else f"{m['a'] or ''} {last}%"
    return re.sub(r"\b(?:(?P<a>[a-z]+)[\s-]+)?(?P<b>[a-z]+)\s+per\s*cent\b", words, t, flags=re.I)


def emd_rules(c: Corpus) -> dict[str, Any]:
    """
    {"validity": {"days", "days_max", "from": "bid_validity" | "opening" | "date" | "unclear", ...cite}, "validities": [every period stated],
     "validity_unread": cite of a validity sentence we could not read, "beneficiary": {"name", ...cite}}
    """
    out: dict[str, Any] = {}
    if stated := validity.emd_validity(c.items):
        out["validity"], out["validities"] = stated[0], stated[:6]
    elif s := c.find(_EMD_WORD, r"valid|वैध"):
        out["validity_unread"] = s.cite()
    rx = re.compile(r"in\s+favou?r\s+of\s+(?:the\s+)?[\"'“]?(?P<n>[A-Z][^;\"”]{4,140}?)[\"'”]?(?=\s*(?:,?\s*payable|\bpayable\b|;|(?<!\bNo)\.\s|\.$|\"|”|$|,?\s+(?:from|issued|valid|drawn|and\s+shall|as\s+per)\b))")
    for s in c.items:
        if re.search(_EMD_WORD + r"|demand\s+draft|\bDD\b|\bFDR\b", s.text, re.I) and not re.search(r"performance", s.text, re.I) and (m := rx.search(s.text)):
            out["beneficiary"] = {"name": m["n"].strip(" ,."), **s.cite()}
            break
    return out


_SIZE = re.compile(r"(?<![\w.])(?P<n>\d+(?:\.\d+)?)\s*(?P<u>MB|KB|GB|(?:mega|kilo|giga)\s*bytes?)\b", re.I)
_WHOLE = re.compile(r"\btotal\b|\baggregate\b|\boverall\b|\bcombined\b|\btogether\b|\bentire\b|\bcumulative\b|\ball\s+(?:the\s+)?(?:files|documents|uploads)|(?:each|per|a|one|single|whole|complete)\s+(?:cover|packet|envelope|bid)\b", re.I)
_EACH = re.compile(r"\b(?:each|every|per|single|individual|any|one|a)\s+(?:\w+\s+){0,2}?(?:file|document|pdf|scan|upload|attachment)|\beach\b|\bindividual", re.I)
_FORMAT = re.compile(r"\b(?:jpe?g|png|tiff?|gif|xlsx?|excel|docx?|ms[\s-]*word|rar|zip|dwfx?|dwg|autocad)\b", re.I)
_PRICE_PART = re.compile(r"\bBOQ\b|bill\s+of\s+quantit|\bprice\b|financial|commercial|rate\s+sheet", re.I)


def _sizes(c: Corpus) -> list[tuple[str, float, Sentence]]:
    """("file" | "total", MB, sentence) for each upload limit; each size is read with the words around it only."""
    out: list[tuple[str, float, Sentence]] = []
    for s in c.items:
        text = fold_digits(s.text)
        found = list(_SIZE.finditer(text))
        if not found or not re.search(r"file|document|upload|pdf|scan|size|attachment|cover|फाइल", text, re.I):
            continue
        for n, m in enumerate(found):
            before = text[found[n - 1].end() if n else 0:m.start()]
            after = re.split(r"[,;.]|\band\b", text[m.end():found[n + 1].start() if n + 1 < len(found) else len(text)])[0]
            if re.search(r"\b(?:minimum|at\s+least|not\s+(?:be\s+)?less\s+than|between|from)\s*$|\bminimum\b[^,;.]{0,25}$|photo(?:graph)?s?\b|signature|bandwidth|\bRAM\b|speed|browser|\bJRE\b|version", before[-70:], re.I):
                continue
            if not re.search(r"size|exceed|more\s+than|maximum|\bmax\b|up\s*to|less\s+than|limit|within|below|under|above|beyond|larger|bigger|\btotal\b|aggregate|overall|combined|\beach\b|\bper\b|अधिक", before + after, re.I):
                continue
            unit = m["u"][0].upper()
            mb = float(m["n"]) * (1024 if unit == "G" else 1) / (1024 if unit == "K" else 1)
            each = _EACH.search(after) or _EACH.search(before)
            whole = _WHOLE.search(after) or _WHOLE.search(before)
            # Words after the size decide first: "5 MB each and 20 MB in total".
            scope = "file" if _EACH.search(after) and not _WHOLE.search(after) else "total" if _WHOLE.search(after) else "total" if whole and not each else "file" if each and not whole else \
                    ("total" if whole.start() > each.start() else "file") if whole and each else "file"
            out.append((scope, round(mb, 3), s))
    return out


def file_rules(c: Corpus) -> dict[str, Any]:
    """
    The upload limits the tender states: {"max_mb": 5, "scope": "file" | "total", "cite", "total_mb", "total_cite", "strict_mb", "strict_cite",
    "pdf_only": bool, "pdf_cite", "formats": [other types it names]}. `strict_mb`: a smaller limit stated somewhere else.
    """
    out: dict[str, Any] = {}
    sizes = _sizes(c)
    for scope, key, cite in (("total", "total_mb", "total_cite"), ("file", "max_mb", "cite")):
        rows = [(mb, s) for k, mb, s in sizes if k == scope]
        if rows:
            mb, s = max(rows, key=lambda x: x[0])
            out[key], out[cite] = mb, s.cite()
            low, at = min(rows, key=lambda x: x[0])
            if scope == "file" and low < mb:
                out["strict_mb"], out["strict_cite"] = low, at.cite()
    if "max_mb" in out:
        out["scope"] = "file"
    elif "total_mb" in out:
        out["max_mb"], out["cite"], out["scope"] = out.pop("total_mb"), out.pop("total_cite"), "total"

    formats: set[str] = set()
    only = named = None
    for s in c.items:
        t = s.text
        if not re.search(r"\bPDF\b|format|upload|scan|file", t, re.I):
            continue
        for part in re.split(r"[;,]|\band\b|\bwhile\b|\bwhereas\b|\bbut\b", t):
            if not _PRICE_PART.search(part):
                formats |= {x.lower() for x in _FORMAT.findall(part)}
        if re.search(r"\bPDF\b", t, re.I) and re.search(r"format|only|shall|should|must|may\b|upload|scan|convert|accept|allow|reject|\bin\s+\.?PDF", t, re.I):
            named = named or s
            # "only" must belong to PDF: "only in PDF", "PDF format only", "no other format", "other than PDF ... rejected".
            tied = re.search(r"\b(?:only|exclusively|solely)\b(?:(?!\b(?:xlsx?|excel|BOQ|jpe?g|docx?)\b)[^;.,]){0,35}?\bPDF\b|\bPDF\b(?:(?!\b(?:xlsx?|excel|BOQ|jpe?g|docx?|price)\b)[^;.,]){0,30}?\b(?:only|alone|exclusively)\b|"
                             r"\b(?:other\s+than|except)\s+(?:in\s+)?PDF\b|\bPDF\b[^;]{0,60}\bno\s+other\s+format", t, re.I)
            if tied and not re.search(r"not\s+(?:necessarily\s+)?(?:only|limited)", t, re.I):
                only = only or s
    if named:
        out["pdf_only"], out["pdf_cite"], out["formats"] = bool(only) and not formats, (only or named).cite(), sorted(formats)
    return out


def validity_days(c: Corpus) -> dict | None:
    """{"days", "days_max", "conflict"?, ...cite}: how long the bid must stay open."""
    return validity.bid_validity(c.items)


def bid_capacity_formula(c: Corpus) -> dict | None:
    """{"multiplier": "2", ...cite} for a formula of the shape multiplier x A x N - B."""
    x = r"\s*[x×*X.]?\s*"
    s = c.find(rf"(?:\d(?:\.\d+)?{x}\(?\s*A{x}N|A{x}N{x}\d(?:\.\d+)?)[\s)\]]*[-–−]\s*B")
    if not s:
        return None
    m = re.search(rf"(\d(?:\.\d+)?){x}\(?\s*A{x}N|A{x}N{x}(\d(?:\.\d+)?)", s.text, re.I)
    if not m:
        return None
    a = c.find(r"\bA\s*[=:–-]|(?:maximum|highest|max\.?)\s+(?:annual\s+)?(?:value|turn)", r"(?:last|past|previous|preceding)\s+\S+")
    return {"multiplier": m.group(1) or m.group(2), "years": last_years(a.text) if a else None, **s.cite()}


_GST = r"(?:\bGST\b|goods\s+(?:and|&)\s+services?\s+tax|जीएसटी)"
_NOT_THE_RATE = re.compile(r"\bTDS\b|\bTCS\b|deduct|withh[eo]ld|at\s+source|\bcess\b|recover|penalt|interest|works\s+contract\s+tax|income\s+tax", re.I)
_ABOUT_PRICE = re.compile(r"\brates?\b|\bpric(?:e|es|ing)\b|quot|\boffer|(?:bid|tendered|contract)\s+(?:amount|value|sum)|\bcost\b|\bamount\b|\bbids?\b|दर", re.I)
_OTHER_SUM = re.compile(r"turn\s*-?over|(?:tender|document|processing|bid)\s+(?:document\s+)?fee|cost\s+of\s+(?:tender|bid|document)|similar\s+works?|work\s+done|completed|experience|estimated\s+cost|\bPAC\b|put\s+to\s+tender", re.I)
_SLABS = {"3", "5", "12", "18", "28", "40"}


def _gst_mode(text: str) -> str | None:
    out = re.search(rf"(?:exclu(?:ding|sive\s+of|des?)|except(?:ing)?|without|other\s+than|\bplus|not\s+(?:be\s+)?includ(?:e|ing|ed)|net\s+of)\s+(?:the\s+)?(?:applicable\s+)?{_GST}|"
                    rf"{_GST}[^.;]{{0,60}}?(?:\bextra\b|separately|in\s+addition|over\s+and\s+above|reimburs|not\s+(?:be\s+)?includ|\bexclu)", text, re.I)
    inside = re.search(rf"(?<!not )(?<!not be )\binclu(?:ding|sive\s+of|de[sd]?)\b[^.;]{{0,80}}?(?:{_GST}|all\s+(?:\w+\s+)?taxes)|{_GST}[^.;]{{0,40}}?(?:is|are|shall\s+be|be|deemed)\s+(?:deemed\s+)?(?:to\s+be\s+)?(?:included|inclusive)|"
                       rf"{_GST}[^.;]{{0,60}}?\b(?:no(?:t|thing)?|never)\b[^.;]{{0,25}}?(?:\bextra\b|separately|in\s+addition|over\s+and\s+above|reimburs)|\bno(?:thing)?\s+(?:extra|separate|additional)\b[^.;]{{0,40}}?{_GST}|"
                       rf"{_GST}[^.;]{{0,40}}?borne\s+by\s+the\s+(?:contractor|bidder|tenderer|agency)", text, re.I)
    if out and re.search(r"\b(?:no|not|nothing|never)\b(?!\s+(?:be\s+)?inclu)[^.;]{0,25}(?:\bextra\b|separately|in\s+addition|over\s+and\s+above|reimburs)", out.group(), re.I):
        out = None
    return "extra" if out else "included" if inside else None


def _gst_percent(items: list[Sentence]) -> str | None:
    """The rate of GST itself, when the page gives one and only one. The 2% deducted at source is not it."""
    found: set[str] = set()
    for s in items:
        for part in re.split(r"[;,](?!\d)|\.\s", _hundreds(s.text)):
            for m in re.finditer(rf"{_GST}[^%\d]{{0,40}}?(\d{{1,2}}(?:\.\d+)?)%|(\d{{1,2}}(?:\.\d+)?)%\s*(?:of\s+|as\s+|towards\s+)?{_GST}", part, re.I):
                n = (m[1] or m[2])
                if n in _SLABS and not _NOT_THE_RATE.search(part):
                    found.add(n)
                    found |= set(re.findall(r"(\d{1,2})%", part)) & _SLABS  # "12% or 18% as the case may be"
    return found.pop() if len(found) == 1 else None


def _low_threshold(text: str) -> str | None:
    """How far below the estimate the tender's rule starts, in percent. "Below 80% of the estimate" is 20; "below 10% of the estimate" is 10."""
    t = _hundreds(text)
    est = r"(?:the\s+)?(?:\w+\s+){0,3}?(?:estimat\w*|project|tender\w*|departmental|\bPAC\b|\bNIT\b|put\s+to|amount|cost|schedule|value)"
    n = r"(\d{1,2}(?:\.\d+)?)%"
    found: list[Decimal] = []
    for m in re.finditer(rf"\b(?:below|less\s+than|lower\s+than|under|up\s*to|less|lower)\s+(?:by\s+)?(?:more\s+than\s+)?{n}\s*(?:of|from)?\s*{est}|{n}\s+or\s+(?:less|lower)\s+(?:of|than)\s+{est}", t, re.I):
        v = Decimal(m[1] or m[2])
        # A share of the estimate from 60% up can only be the price itself; up to 40% it can only be the gap.
        if v >= 60:
            found.append(100 - v)
        elif v <= 40 and not re.match(r"up\s*to", m.group(), re.I):
            found.append(v)
    for m in re.finditer(rf"{n}(?:\s+or\s+more)?\s*(?:and\s+(?:up\s*to|above)\s+[\d.]+%\s*)?(?:below|less\b|lower\b)|\b(?:below|less|lower)\b[^.;%\d]{{0,60}}?\b(?:by|beyond|exceeding|over)\s+(?:more\s+than\s+|over\s+)?{n}|\b(?:below|less|lower)\s+(?:by\s+)?(?:more\s+than\s+|over\s+)?{n}(?!\s*(?:of|from)\b)", t, re.I):
        v = Decimal(next(x for x in m.groups() if x))
        if v <= 40:
            found.append(v)
    return f"{min(found).normalize():f}" if found else None


def price_rules(c: Corpus) -> dict[str, Any]:
    """How the price is asked for: basis (percentage / item / lump sum), GST wording and the low-bid rule."""
    out: dict[str, Any] = {}
    for basis, rx in (("percentage", r"percentage\s+rate|percent(?:age)?\s+(?:above|below)|above\s*/\s*below|\bat\s+par\b"),
                      ("item", r"\bitem\s+(?:wise\s+)?rate\b|item-?\s?wise\s+rate"), ("lump_sum", r"lump\s*-?\s*sum\s+(?:tender|bid|contract|basis|price|quote|offer)")):
        if s := c.find(rx):
            out["basis"] = {"value": basis, **s.cite()}
            break
    modes: list[tuple[str, Sentence]] = []
    for s in c.items:
        if _ABOUT_PRICE.search(s.text) and (mode := _gst_mode(s.text)) and (not _OTHER_SUM.search(s.text) or re.search(r"\bquot|\brates?\b", s.text, re.I)):
            modes.append((mode, s))
    if modes and len({m for m, _ in modes}) == 1:
        mode, s = modes[0]
        near = [x for x in c.items if x.doc_id == s.doc_id and x.page == s.page]
        out["gst"] = {"mode": mode, "percent": _gst_percent(near), **s.cite()}
    elif modes:
        out["gst_unclear"] = next(s for m, s in modes if m != modes[0][0]).cite()  # the tender says both
    low = (r"abnormally\s+low|unbalanced\s+(?:bid|tender|rate)|(?:additional|extra|differential)\s+(?:performance\s+)?(?:security|guarantee)|"
           r"(?:below|less\s+than|lower\s+than)\s+[^.]{0,40}(?:estimat|tender|departmental)|\d+\s*(?:%|per\s*cent)\s*(?:or\s+more\s+)?(?:below|less|lower)")
    rows = [s for s in c.items if re.search(low, s.text, re.I) and re.search(r"%|per\s*cent|abnormally", s.text, re.I)]
    if rows:
        s, limit = next(((x, v) for x in rows if (v := _low_threshold(x.text))), (rows[0], None))
        rule: dict[str, Any] = {**s.cite()}
        t = _hundreds(s.text)
        if limit:
            rule["below_percent"] = limit
        if re.search(r"(?:additional|extra|differential)\s+(?:performance\s+)?(?:security|guarantee)", t, re.I) and (
                m := re.search(r"difference\s+between\s+(?:the\s+)?(\d{2}(?:\.\d+)?)\s*%\s+of\s+(?:the\s+)?(?:estimated|project|tender|departmental)[^.]{0,60}\band\s+(?:the\s+)?(?:quoted|tendered|bid|offered|contract)", t, re.I)):
            rule["security_from_percent"] = m.group(1)
        out["low_bid"] = rule
    return out
