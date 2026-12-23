"""
Deterministic eligibility rules (no LLM decides a verdict).

Similar work (A4):
- Thresholds come from the NIT requirement (counts, % of estimated cost, or rupee amounts it states).
- Only when the NIT is silent are authority defaults used, and the result is marked `assumed`:
  DoE Works Manual 2025 = 3 works x 40% / 2 x 50% / 1 x 80%;  CPWD = 3 x 40% / 2 x 60% / 1 x 80%.
- Completed-work values are escalated at 7% SIMPLE per year from completion to bid opening (unless the NIT
  states another rate), over a 7-year window ending on the last day of the month before bid opening.

MSE EMD / tender-fee exemption (A5): micro and small enterprises only (never medium). Automatic for goods and
services; for works only when the NIT clause grants it, else "not_stated".
"""
from __future__ import annotations

import calendar
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Literal

from app.services.clause_text import sentences, window_years
from app.services.money_parse import find_amounts

DEFAULT_ESCALATION_PCT = 7.0
DEFAULT_WINDOW_YEARS = 7

# A fact in one of these states is never used as proof until the user confirms it.
UNCONFIRMED = ("unverified", "needs_confirmation", "rejected")


# ── Similar work ─────────────────────────────────────────────────────

@dataclass
class WorkRecord:
    value_inr: int
    completed_on: date | None
    name: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex)


@dataclass
class SimilarWorkOption:
    count: int
    pct: float | None = None
    # A rupee amount the NIT states for this option; wins over pct x base.
    amount_inr: int | None = None
    # Set only when the clause gives two different figures for the same option.
    low_pct: float | None = None
    low_inr: int | None = None

    def threshold(self, base_inr: int) -> int:
        if self.amount_inr:
            return int(self.amount_inr)
        return int(round(base_inr * (self.pct or 0) / 100))

    def low_threshold(self, base_inr: int) -> int:
        if self.amount_inr:
            return int(self.low_inr or self.amount_inr)
        return int(round(base_inr * (self.low_pct or self.pct or 0) / 100))

    @property
    def label(self) -> str:
        return f"{self.count}x{self.pct:g}" if self.pct is not None and not self.amount_inr else (
            f"{self.count}x₹{(self.amount_inr or 0) / 1e7:.2f} Cr")


@dataclass
class SimilarWorkSpec:
    options: list[SimilarWorkOption]
    window_years: int = DEFAULT_WINDOW_YEARS
    escalation_pct: float = DEFAULT_ESCALATION_PCT
    escalation_kind: Literal["simple", "compound"] = "simple"
    base_inr: int = 0
    assumed: bool = False
    # Whether the clause itself states these; an unstated one is a usual practice, not a rule of this tender.
    window_stated: bool = False
    escalation_stated: bool = False


@dataclass
class SimilarWorkOutcome:
    outcome: Literal["meets", "fails", "needs_review"]
    matched: list[WorkRecord]
    escalated: dict[str, int]
    option_used: SimilarWorkOption | None
    spec: SimilarWorkSpec
    reason: str = ""

    @property
    def threshold_inr(self) -> int:
        opt = self.option_used or (self.spec.options[0] if self.spec.options else None)
        return opt.threshold(self.spec.base_inr) if opt else 0

    @property
    def best_escalated_inr(self) -> int:
        return max(self.escalated.values(), default=0)


def default_similar_work_spec(authority: str | None, base_inr: int) -> SimilarWorkSpec:
    """Authority default, used only when the NIT states no threshold. Always `assumed=True`."""
    a = (authority or "").lower()
    cpwd = "cpwd" in a or "central public works" in a
    options = [SimilarWorkOption(3, 40), SimilarWorkOption(2, 60 if cpwd else 50), SimilarWorkOption(1, 80)]
    return SimilarWorkSpec(options=options, base_inr=int(base_inr or 0), assumed=True)


_COUNT_WORDS = {"one": 1, "single": 1, "two": 2, "three": 3, "four": 4, "1": 1, "2": 2, "3": 3, "4": 4,
                "एक": 1, "दो": 2, "तीन": 3}
_COUNT = r"(?<!\w)(?<!\d\.)0?(one|single|two|three|four|[1-4]|एक|दो|तीन)(?!\w)(?!\s*(?:crores?|cr|lakhs?|lacs?|करोड़|लाख)\b)(?:\s*\(\s*\w+\s*\))?"
# "during the last 3 financial years minimum - one work order": the 3 counts years
_COUNT_RE = re.compile(_COUNT + r"(?!\s+(?:[a-z]+\s+){0,2}years?\b)\s+(?:nos?\.?\s+)?(?:of\s+)?(?:[a-z&,/-]+\s+){0,5}?(?:works?|jobs?|contracts?|projects?|orders?|services?)\b"
                       r"|(?<!\w)(एक|दो|तीन)\s+(?:\S+\s+){0,3}?(?:कार्य|काम)", re.I)
# "one work of 80% / two of 60% / three >= 40%": later options drop the word "work".
_COUNT_ELIDED_RE = re.compile(_COUNT + r"\s*(?:nos?\.?\s*)?(?=>=|≥|>|\(|@|each\b|costing\b|valu|not\s+less|of\s+(?:rs|₹|inr|\d|at\s*least|"
                              r"not\s+less|value|minimum|each)|(?:rs|₹)|\d{2}\s*%)", re.I)
_RULE_RE = re.compile(r"(?<![\w.])([1-4])\s*[x×]\s*(\d{2,3})\b", re.I)   # "1x80", "2 x 50"
_PCT_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*(?:%|per\s*cent\b|percent\b|प्रतिशत)"
                     r"(?!\s*(?:\(?\s*(?:simple|compound|per\s+annum|p\.?\s*a\b|per\s+year|annual|yearly|escalat|(?:for\s+)?every\s+year|(?:for\s+)?each\s+year)))", re.I)
_ESC_RE = re.compile(r"(\d{1,2}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)\s*(?:\(?\s*(?:simple|compound(?:ed)?)\s*\)?\s*)?(?:(?:interest|rate|increase)\s+)?"
                     r"(?:per\s+annum|p\.?\s*a\b|per\s+year|annual|yearly|(?:for\s+|in\s+)?(?:every|each)\s+(?:completed\s+)?year)", re.I)
_NON_MONEY_UNITS = ("percent", "%", "count", "nos", "number", "year", "month", "day")


# "Rs. 6 crore in a single order or Rs. 4.5 crore for two orders": the figure stands before the count.
_VALUE_FIRST_RE = re.compile(r"\b(?:in|for|by|through|against)\s+(?:an?\s+|the\s+)?(single|one|two|three|four)\s+(?:\w+\s+)?(?:works?|jobs?|contracts?|orders?)\b", re.I)


def _value_first(text: str) -> list[SimilarWorkOption]:
    """The options of a clause that gives two or more of them figure first; empty when one of them is not plain."""
    marks = list(_VALUE_FIRST_RE.finditer(text))
    if len(marks) < 2 or find_amounts(text[marks[-1].end():]):
        return []
    out, start = [], 0
    for m in marks:
        amounts = [a for a in find_amounts(text[start:m.start()]) if a >= 1000]
        if len(amounts) != 1 or start and not re.search(r"\bor\b", text[start:m.start()], re.I):
            return []
        word = m.group(1).lower()
        out.append(SimilarWorkOption(count=1 if word == "single" else _COUNT_WORDS[word], pct=None, amount_inr=amounts[0], low_pct=None, low_inr=None))
        start = m.end()
    return out


def _parse_options(text: str, estimated_inr: int = 0) -> list[SimilarWorkOption]:
    """
    One option per "N works of ..." phrase; its figures are the ones up to the next such phrase. An option that states
    two different figures keeps the higher as the bar and the lower in `low_inr` / `low_pct` (never the easy one).
    """
    if value_first := _value_first(text):
        return value_first
    main = [m for rx in (_RULE_RE, _COUNT_RE) for m in rx.finditer(text)]
    if not main:
        return []
    first = min(m.start() for m in main)
    extra = [m for m in _COUNT_ELIDED_RE.finditer(text) if m.start() > first
             and not any(a.start() <= m.start() < a.end() for a in main)]
    anchors = sorted(main + extra, key=lambda m: m.start())
    options: list[SimilarWorkOption] = []
    for m, nxt in zip(anchors, [*anchors[1:], None]):
        seg = text[m.start():nxt.start() if nxt else len(text)]
        is_rule = m.re is _RULE_RE
        word = next(g for g in m.groups() if g).lower()
        pcts = [float(p) for p in _PCT_RE.findall(seg)]
        pcts = [p for p in pcts if 10 <= p <= 200] or ([float(m.group(2))] if is_rule else [])
        amounts = [a for a in find_amounts(seg) if a >= 1000]
        if estimated_inr and pcts:   # "80% of the estimated cost of Rs. 45 Cr": the base is not the bar
            amounts = [a for a in amounts if abs(a - estimated_inr) > estimated_inr * 0.01]
        if not pcts and not amounts:
            continue
        options.append(SimilarWorkOption(
            count=_COUNT_WORDS[word],
            pct=max(pcts) if pcts else None,
            amount_inr=max(amounts) if amounts else None,
            low_pct=min(pcts) if pcts and min(pcts) != max(pcts) else None,
            low_inr=min(amounts) if amounts and min(amounts) != max(amounts) else None,
        ))
    return options


def count_phrases(text: str) -> tuple[list[str], list[str]]:
    """(counts that carry a figure, phrases with a count and no figure) in a similar-work clause."""
    if _value_first(text):
        return [m.group(1) for m in _VALUE_FIRST_RE.finditer(text)], []
    text = re.sub(r"\b(?:any\s+)?one\s+of\s+the\b|\b(?:in|under|through|against|by)\s+(?:a\s+|one\s+)?single\s+(?:contract|work\s*order|order|agreement)\b|(?<=\bone )single\b", lambda m: " " * len(m.group(0)), text, flags=re.I)
    main = [m for rx in (_RULE_RE, _COUNT_RE) for m in rx.finditer(text)]
    if not main:
        return [], []
    first = min(m.start() for m in main)
    anchors = sorted(main + [m for m in _COUNT_ELIDED_RE.finditer(text) if m.start() > first and not any(a.start() <= m.start() < a.end() for a in main)],
                     key=lambda m: m.start())
    counted, bare = [], []
    for m, nxt in zip(anchors, [*anchors[1:], None]):
        seg = text[m.start():nxt.start() if nxt else len(text)]
        figure = m.re is _RULE_RE or _PCT_RE.search(seg) or find_amounts(seg)
        word = next(g for g in m.groups() if g)
        (counted if figure else bare).append(word if figure else m.group(0).strip())
    return list(dict.fromkeys(counted)), bare


def similar_work_spec_from_requirement(
    req: Any, *, estimated_inr: float | None = None, authority: str | None = None,
) -> SimilarWorkSpec | None:
    """
    The similar-work rule the NIT states (title + verbatim snippet + extracted threshold). Falls back to the
    authority default (assumed=True) only when the NIT states no threshold. None when no base value is known.
    """
    text = f"{getattr(req, 'title', '') or ''}\n{getattr(req, 'exact_snippet', '') or ''}"
    stated_window = window_years(text)
    window = stated_window or DEFAULT_WINDOW_YEARS
    esc = _ESC_RE.search(text)
    esc_pct = float(esc.group(1)) if esc else DEFAULT_ESCALATION_PCT
    esc_kind = "compound" if esc and re.search(r"compound", text, re.I) else "simple"
    base = int(estimated_inr or 0)

    stated = {"window_stated": stated_window is not None, "escalation_stated": esc is not None}
    options = _parse_options(text, base)
    unit = (getattr(req, "unit", None) or "").lower()
    value = float(getattr(req, "numeric_value", None) or 0)
    if not options and value > 0:
        if "percent" in unit or "%" in unit:
            options = [SimilarWorkOption(1, value)]
        elif not any(u in unit for u in _NON_MONEY_UNITS):
            # One rupee threshold stated by the NIT: that value is the bar (and the base).
            base = int(value)
            options = [SimilarWorkOption(1, 100.0, amount_inr=int(value))]
    if options:
        if all(o.amount_inr for o in options):
            # Rupee bars stated by the NIT: the extracted threshold (else the largest bar) is the base.
            money_value = value if value > 0 and not any(u in unit for u in _NON_MONEY_UNITS) else 0
            base = int(money_value or max(o.amount_inr for o in options))
        elif base <= 0:
            return None
        return SimilarWorkSpec(options=options, window_years=window, escalation_pct=esc_pct,
                               escalation_kind=esc_kind, base_inr=base, assumed=False, **stated)
    if base <= 0:
        return None
    spec = default_similar_work_spec(authority, base)
    spec.window_years, spec.escalation_pct, spec.escalation_kind = window, esc_pct, esc_kind
    spec.window_stated, spec.escalation_stated = stated["window_stated"], stated["escalation_stated"]
    return spec


def _window(bid_opening: date, years: int) -> tuple[date, date]:
    """(start, end): end is the last day of the month before the bid-opening month."""
    end = bid_opening.replace(day=1) - timedelta(days=1)
    y = end.year - years
    start_anchor = date(y, end.month, min(end.day, calendar.monthrange(y, end.month)[1]))
    return start_anchor + timedelta(days=1), end


def _years_between(start: date, end: date) -> float:
    months = (end.year - start.year) * 12 + (end.month - start.month)
    return max(0.0, (months + (end.day - start.day) / 30.4375) / 12)


def escalate(value_inr: int, completed_on: date, bid_opening: date, pct: float = DEFAULT_ESCALATION_PCT,
             kind: str = "simple") -> int:
    years = _years_between(completed_on, bid_opening)
    if kind == "compound":
        return int(round(value_inr * (1 + pct / 100) ** years))
    return int(round(value_inr + value_inr * pct / 100 * years))


def _meets(values: list[tuple[WorkRecord, int]], spec: SimilarWorkSpec):
    for opt in spec.options:
        bar = opt.threshold(spec.base_inr)
        ok = sorted((wv for wv in values if wv[1] >= bar), key=lambda wv: -wv[1])
        if bar > 0 and len(ok) >= opt.count:
            return opt, [w for w, _ in ok[:opt.count]]
    return None, []


def evaluate_similar_work(works: list[WorkRecord], spec: SimilarWorkSpec, bid_opening: date) -> SimilarWorkOutcome:
    start, end = _window(bid_opening, spec.window_years)
    escalated: dict[str, int] = {}
    dated: list[tuple[WorkRecord, int]] = []
    undated: list[tuple[WorkRecord, int]] = []
    for w in works:
        if w.completed_on is None:
            undated.append((w, int(w.value_inr)))
            continue
        if not (start <= w.completed_on <= end):
            continue
        v = escalate(int(w.value_inr), w.completed_on, bid_opening, spec.escalation_pct, spec.escalation_kind)
        escalated[w.id] = v
        dated.append((w, v))

    opt, matched = _meets(dated, spec)
    if opt:
        return SimilarWorkOutcome("meets", matched, escalated, opt, spec,
                                  f"Meets {opt.count} work(s) of ₹{opt.threshold(spec.base_inr) / 1e7:.2f} Cr each.")
    if undated:
        opt, matched = _meets(dated + undated, spec)
        if opt:
            return SimilarWorkOutcome("needs_review", matched, escalated, opt, spec,
                                      "A completion date is missing; confirm it is within the "
                                      f"{spec.window_years}-year window.")
    return SimilarWorkOutcome("fails", [], escalated, None, spec,
                              f"No combination of works completed between {start:%d-%b-%Y} and {end:%d-%b-%Y} "
                              "meets the threshold.")


# ── Requirement routing (by category + anchored words, never loose substrings) ──

Route = Literal["similar_work", "turnover", "net_worth", "solvency", "bid_capacity", "emd", "registration",
                "certificate", "personnel", "equipment", "other"]

_ROUTE_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("emd", re.compile(r"\bemd\b|\bearnest\s+money\b|\bbid\s+security\b", re.I)),
    ("bid_capacity", re.compile(r"\bbid(?:ding)?\s+capacity\b|\b2an\b|\ba\s*[x×]\s*n\s*[x×]\s*2\b", re.I)),
    ("net_worth", re.compile(r"\bnet\s*-?\s*worth\b", re.I)),
    ("solvency", re.compile(r"\bsolvency\b", re.I)),
    ("turnover", re.compile(r"\bturn\s*-?\s*over\b", re.I)),
    ("personnel", re.compile(r"\b(?:engineers?|graduates?|diploma|personnel|staff|manpower|supervisors?|"
                             r"project\s+managers?|chemists?|surveyors?|foreman|qualified)\b", re.I)),
    ("equipment", re.compile(r"\b(?:machinery|machines?|equipment|plants?|cranes?|excavators?|rollers?|pavers?|"
                             r"batching|tippers?|dumpers?)\b", re.I)),
    ("similar_work", re.compile(r"\bsimilar\s+(?:nature\s+(?:of\s+)?)?works?\b|\bwork\s+experience\b|"
                                r"\bcompleted\s+works?\b|\bexperience\s+of\s+similar\b", re.I)),
    ("registration", re.compile(r"\b(?:registration|registered|enlist(?:ment|ed)?|gstin?|pan|udyam|"
                                r"incorporat\w*|class\s+(?:[ivx]+|[1-5]|[a-e])\b)", re.I)),
    ("certificate", re.compile(r"\b(?:certificates?|certification|certified|iso|licen[cs]es?|epf|esic|nabl|bis|"
                               r"affidavit|undertaking)\b", re.I)),
]


def route_requirement(req: Any) -> Route:
    """Which deterministic rule evaluates this requirement. Category decides first, title words refine."""
    cat = (getattr(req, "category", "") or "").lower()
    title = getattr(req, "title", "") or ""
    matched = [name for name, pat in _ROUTE_PATTERNS if pat.search(title)]
    first = matched[0] if matched else None
    if cat == "experience":
        return first if first in ("personnel", "equipment") else "similar_work"
    if cat == "financial":
        return first if first in ("emd", "bid_capacity", "net_worth", "solvency", "turnover") else "other"
    if cat == "technical":
        return first if first in ("personnel", "equipment", "similar_work", "certificate") else "other"
    if cat == "legal":
        return first or "other"
    if cat in ("document", "certificate"):
        return "registration" if first == "registration" else "certificate"
    return first or "other"


# ── MSE EMD / tender-fee exemption ─────────────────────────────────

@dataclass
class Relaxation:
    kind: str            # "mse_emd"
    value: str           # "yes" | "no" | "unclear"
    snippet: str | None = None


_MSE_RE = re.compile(r"\b(?:mses?|msmes?|micro|small\s+(?:scale\s+)?(?:enterprises?|industr\w+|units?)|ssi|udyam|nsic)\b|लघु|सूक्ष्म|उद्यम", re.I)
_EMD_RE = re.compile(r"\b(?:emd|earnest\s+money|bid\s+security|e\.?m\.?d)\b|धरोहर|बयाना", re.I)
# The tender fee is another payment: relief from one says nothing about the other.
_TENDER_FEE_RE = re.compile(r"\b(?:tender|bid|processing)\s+(?:document\s+|processing\s+)?(?:fees?|cost)\b|\bcost\s+of\s+(?:the\s+)?(?:tender|bid)\b|निविदा\s+शुल्क", re.I)
_RELIEF = r"(?:exempt\w*|relax\w*|waive\w*|concessions?|preferences?|benefits?|छूट)"
_GRANT_RE = re.compile(
    r"\bexempt(?:ed)?\s+from\b|\b(?:are|is|be|been|stand)\s+(?:\w+\s+)?(?:exempt(?:ed)?|waived)\b|"
    rf"\b{_RELIEF}\b[^.;]{{0,80}}?\b(?:is|are|will\s+be|shall\s+be|may\s+be)\s+(?:\w+\s+)?(?:given|granted|allowed|available|"
    r"applicable|admissible|provided|extended|permitted)\b|\b(?:claim|avail|seek)\w*\s+(?:\w+\s+){0,3}?exemption|"
    r"\bexemption\b[^.;]{0,30}?[:\-–]\s*yes\b|\bnot\s+(?:be\s+)?required\s+to\s+(?:pay|submit|deposit|furnish)|"
    r"\bneed\s+not\s+(?:pay|submit|deposit|furnish)|छूट", re.I)
_DENY_RE = re.compile(
    # not exempt / no exemption / exemption ... not applicable / nobody is exempt
    rf"\b(?:not|never)\s+(?:be\s+)?(?:\w+\s+){{0,2}}?{_RELIEF}|"
    rf"\b(?:no|without(?:\s+any)?|nor)\s+(?:\w+\s+){{0,3}}?{_RELIEF}|"
    rf"\b{_RELIEF}\b[^.;]{{0,120}}?\b(?:not|never|no)\s+(?:be\s+)?(?:\w+\s+)?(?:applicable|allow\w*|available|admissible|"
    rf"grant\w*|permit\w*|eligible|given|consider\w*|extend\w*|entertain\w*|provided|accept\w*|valid|appl\w+)|"
    rf"\b(?:not|never)\s+(?:be\s+)?(?:eligible|entitled|applicable|allowed|admissible)\b[^.;]{{0,60}}?{_RELIEF}|"
    rf"\b{_RELIEF}\b\s*(?:for\s+(?:mses?|msmes?|startups?))?\s*(?:for\s+[\w\s]{{0,50}}?)?(?:[:|\-–]\s*)?(?:no|nil|n\.?a\.?|not\s+applicable|none)\b|"
    r"\b(?:mses?|msmes?|udyam|nsic)\b[^.;]{0,80}?\b(?:shall|must|will|have\s+to|are\s+required\s+to|should)\s+(?:also\s+)?"
    r"(?:pay|submit|deposit|furnish)\s+(?:\w+\s+){0,3}?(?:emd|earnest|bid\s+security|tender\s+fee)|"
    r"\b(?:all|every)\s+(?:the\s+)?bidders?\b[^.;]{0,40}?\bincluding\b[^.;]{0,40}?\b(?:mses?|msmes?|nsic)\b|"
    r"छूट\s+(?:\S+\s+){0,4}?नहीं", re.I)
# "Exemption is available only to MSEs that ...; bidders without a certificate are not exempt" is still a grant.
_CONDITION_RE = re.compile(r"\b(?:if|unless|provided|otherwise|failing\s+which|without|in\s+case|in\s+absence|those\s+who|not\s+(?:submitting|"
                           r"having|registered)|other\s+than|except)\b", re.I)


def _denies(sentence: str) -> bool:
    m = _DENY_RE.search(sentence)
    if not m:
        return False
    grant = _GRANT_RE.search(sentence)
    if grant is None or re.search(r"\b(?:not|no|never|nor)\s+(?:\w+\s+){0,2}$", sentence[:grant.start()], re.I):
        return True
    # "MSEs are exempted from EMD provided ..., otherwise no exemption": the denial only covers those who fail the condition.
    return not _CONDITION_RE.search(sentence[grant.end():max(m.end(), grant.end())])


# Everybody pays: "EMD must be paid by all", "irrespective of MSE status", "but not from EMD".
_ALL_PAY_RE = re.compile(r"\b(?:by|from|for|to|upon|on)\s+(?:all|every|each)\b(?!\s+(?:the\s+)?(?:other|non|remaining))|\b(?:all|every|each)\s+(?:the\s+)?(?:bidders?|tenderers?|contractors?|participants?|firms?|agenc\w+)\b"
                         r"(?![^.;]{0,20}\b(?:other\s+than|except|excluding)\b)[^.;]{0,60}\b(?:must|shall|should|will|have\s+to|required|need)\b|\birrespective\b|\bregardless\b|\bnotwithstanding\b|"
                         r"\b(?:no|without(?:\s+any)?)\s+exceptions?\b|\bwhether\s+or\s+not\b|\beven\s+if\b", re.I)
_BUT_NOT_RE = re.compile(r"\b(?:but|and|though|however)\s+(?:\w+\s+){0,2}?not\b|\bnot\s+(?:from|for|the|in\s+respect\s+of)\b|\bexcept(?:ing)?\b|\bother\s+than\b", re.I)


# A portal field answers with one word: "MSE Exemption for EMD: No", "EMD exemption for MSEs | Not Applicable".
_FIELD_NO_RE = re.compile(rf"{_RELIEF}[^.;]*?(?:[:|=?\-–]\s*|\s)(?:no|nil|none|n\.?\s?a\.?|n/a|false|not\s+\w+)\s*[.)]*$|{_RELIEF}[^.;]*?[:|=?]\s*(?:no|nil|none|n\.?a\.?|n/a|n|false|0)\b", re.I)
_FIELD_YES_RE = re.compile(rf"{_RELIEF}[^.;]*?(?:[:|=?\-–]\s*|\s)yes\s*[.)]*$", re.I)
# Relief once given and taken back, here or in a later corrigendum.
_TAKEN_BACK_RE = re.compile(r"\b(?:withdr\w+|revok\w*|rescind\w*|cancel\w*|discontinu\w*|delet\w*|omit\w*|remov\w*|dispens\w*|suspend\w*|abolish\w*|supersed\w*|scrap\w*|void|nullif\w*|annul\w*|"
                            r"cease\w*|laps\w*|expired|no\s+longer|no\s+more|struck\s+(?:off|out|down)|done\s+away)\b|वापस|निरस्त|समाप्त", re.I)
_OTHER_RELIEF_RE = re.compile(r"\bexperience\b|\bturn\s*-?\s*over\b|\bperformance\s+(?:security|guarantee)|\bsecurity\s+deposit\b|\bpurchase\s+preference\b|\bprice\s+preference\b|\bgst\b|\btax", re.I)


# The standard GeM paragraph: relief by what the enterprise does, for goods and for services.
_GEM_POLICY_RE = re.compile(r"\bonly\s+manufacturers?\s+(?:for|of)\s+goods\s+and\s+service\s+providers?\s+for\s+services?\s+are\s+eligible\s+for\s+(?:the\s+)?exemption\s+from\s+(?:the\s+)?(?:emd|bid\s+security|earnest\s+money)", re.I)
_GEM_TAIL_RE = re.compile(r"\btraders?\s+(?:are|is)\s+excluded\s+from\s+the\s+purview\b|\bseeking\s+(?:\w+\s+)?(?:emd|bid\s+security)\s+exemption\b[^.;]{0,20}\bmust\s+submit\b[^.;]*\b(?:document|certificate)s?\b", re.I)


def _taken_back(sentence: str, mine: re.Pattern, other: re.Pattern) -> bool:
    """"The exemption stands withdrawn", with or without the EMD being named again, unless it speaks of some other relief."""
    if not (re.search(_RELIEF, sentence, re.I) and _TAKEN_BACK_RE.search(sentence)):
        return False
    return bool(mine.search(sentence)) or not (other.search(sentence) or _OTHER_RELIEF_RE.search(sentence))


# The words of a plain Hindi grant. "केवल" (only), a State or a share is not among them, so it stays unclear.
_HINDI_PLAIN = frozenset("""सूक्ष्म लघु एवं एवम् और तथा व या उद्योग उद्योगों उद्यम उद्यमों इकाई इकाइयों इकाईयों निविदाकार निविदाकारों बोलीदाता बोलीदाताओं
फर्म फर्मों पंजीकृत को के की का से में हेतु बयाना धरोहर राशि राशी धनराशि जमा करने छूट मुक्त है हैं रहेगी होगी प्राप्त दी जाएगी जायेगी जाती उद्यम उपलब्ध अनुमन्य देय""".split())


def relief_left(sentence: str) -> list[str]:
    """What a sentence granting relief says beyond the plain grant: a share, a cap, a State, a trade."""
    from app.services.clause_residue import leftover
    hindi = [w for w in re.findall(r"[\u0900-\u0963\u0966-\u097F]+", sentence) if w not in _HINDI_PLAIN]
    return hindi + leftover(re.sub(r"[\u0900-\u0965]+", " ", sentence).strip(" ।."), ["emd_relief"])


def nit_mse_emd_relaxation(texts: list[str | None], about: Literal["emd", "tender_fee"] = "emd", who: re.Pattern = _MSE_RE) -> Relaxation | None:
    """
    Whether the NIT itself frees `who` from the EMD (or the tender fee): "yes", "no", or "unclear" when the relief is
    partial, limited or not fully understood. The least favourable line wins: a bid without EMD is rejected at opening,
    an EMD paid without need is only refunded.
    """
    mine, other = (_EMD_RE, _TENDER_FEE_RE) if about == "emd" else (_TENDER_FEE_RE, _EMD_RE)
    grant: Relaxation | None = None
    unclear: Relaxation | None = None
    for text in texts:
        for sentence in sentences(text):
            quote = sentence.strip()[:300]
            if about == "emd" and who is _MSE_RE and _GEM_POLICY_RE.search(sentence):
                grant = grant or Relaxation("mse_emd", "yes", quote)
                continue
            if _GEM_TAIL_RE.search(sentence):
                continue
            if _taken_back(sentence, mine, other):
                return Relaxation("mse_emd", "no", quote)
            if not (at := mine.search(sentence)):
                continue
            named, relief = who.search(sentence), re.search(_RELIEF, sentence, re.I)
            if _FIELD_NO_RE.search(sentence):
                return Relaxation("mse_emd", "no", quote)
            if _ALL_PAY_RE.search(sentence) and not (named and _GRANT_RE.search(sentence)) or _denies(sentence) and (named or relief):
                return Relaxation("mse_emd", "no", quote)
            if not named or not (relief or _GRANT_RE.search(sentence)):
                continue
            # "exempted from the tender fee but not from EMD"
            if other.search(sentence) and (no := _BUT_NOT_RE.search(sentence)) and no.start() < at.start():
                return Relaxation("mse_emd", "no", quote)
            if relief_left(sentence) or _ALL_PAY_RE.search(sentence) or _BUT_NOT_RE.search(sentence):
                unclear = unclear or Relaxation("mse_emd", "unclear", quote)
            elif _GRANT_RE.search(sentence) or _FIELD_YES_RE.search(sentence):
                grant = grant or Relaxation("mse_emd", "yes", quote)
    return unclear or grant


MseOutcome = Literal["exempt", "not_exempt", "not_stated", "unknown"]


def mse_emd_outcome(procurement_kind: str | None, msme_category: str | None,
                    nit_relaxation: Relaxation | None, activity: str | None = None) -> MseOutcome:
    """
    Micro and small enterprises only, never traders. What the NIT says decides first, and a denial always wins.
    Silent NIT: goods / services are exempt under the public procurement policy for MSEs (GFR 2017 r.170); works are
    outside that policy, so the outcome is "not_stated".
    """
    if msme_category is None or msme_category == "medium" or activity == "trading":
        return "not_exempt"
    if nit_relaxation is not None and nit_relaxation.value == "no":
        return "not_exempt"
    if msme_category not in ("micro", "small"):
        return "unknown"  # registered, enterprise category not known
    if nit_relaxation is not None and nit_relaxation.value == "unclear":
        return "unknown"  # partial or limited relief: never counted as an exemption
    kind = (procurement_kind or "").lower() or None
    if activity and (kind, activity) in (("goods", "services"), ("services", "manufacturing")):
        return "unknown"        # the relief is for makers of the goods and providers of the service asked for
    if kind == "works" and nit_relaxation is not None and _GEM_POLICY_RE.search(nit_relaxation.snippet or ""):
        return "not_stated"
    if kind in ("goods", "services") or nit_relaxation is not None:
        return "exempt"
    return "not_stated"


_MSME_KEYS = ("msme", "udyam")


def company_msme_category(facts: list[Any]) -> str | None:
    """"micro" | "small" | "medium" from the Udyam / MSME fact; "unknown" when registered but the category is not
    stated; None when there is no confirmed MSME fact (unverified AI-autofill facts are not proof)."""
    found = None
    for f in facts:
        key, cat = (getattr(f, "fact_key", "") or "").lower(), (getattr(f, "fact_category", "") or "").lower()
        if not any(k in key or k in cat for k in _MSME_KEYS):
            continue
        if (getattr(f, "verification_status", None) or "verified") in UNCONFIRMED:
            continue
        payload = getattr(f, "json_payload", None) or {}
        text = " ".join(str(x) for x in (
            payload.get("msme_category"), payload.get("category"), payload.get("enterprise_type"),
            getattr(f, "raw_value", None)) if x)
        m = re.search(r"\b(micro|small|medium)\b", text, re.I)
        if m:
            return m.group(1).lower()
        found = "unknown"
    return found


def company_msme_activity(facts: list[Any]) -> str | None:
    """"manufacturing" | "services" | "trading" as confirmed by the user; None when not known."""
    for f in facts:
        if (getattr(f, "fact_key", "") or "").lower() not in _MSME_KEYS:
            continue
        a = str((getattr(f, "json_payload", None) or {}).get("activity") or "").lower()
        if a in ("manufacturing", "services", "trading"):
            return a
    return None


_STARTUP_RE = re.compile(r"\bstart\s*-?\s*ups?\b|स्टार्ट\s*-?\s*अप", re.I)


def company_is_startup(facts: list[Any]) -> bool:
    """A DPIIT recognition number the user has confirmed."""
    return any((getattr(f, "fact_key", "") or "").lower() in ("startup", "dpiit") and (getattr(f, "verification_status", None) or "verified") not in UNCONFIRMED
               and (raw := str(getattr(f, "raw_value", None) or "").strip()) and raw.upper() != "DPIIT-VERIFIED" for f in facts)


def tender_procurement_kind(tender: Any) -> str | None:
    """"works" | "goods" | "services" from the extracted facts in summary_jsonb (Tender has no category column)."""
    from app.services.ingestion import procurement_kind
    summary = getattr(tender, "summary_jsonb", None) or {}
    kind = summary.get("procurement_kind")
    return kind if kind in ("works", "goods", "services") else procurement_kind(summary.get("tender_category"))


def emd_exemption_outcome(tender: Any, facts: list[Any], requirements: list[Any], extra_texts: list[str] | None = None) -> MseOutcome:
    """
    The one EMD relief rule shared by the eligibility matrix and the final check: micro and small enterprises, and
    recognised startups when the tender's own words exempt them. `extra_texts`: further tender text to read for it.
    """
    texts = [getattr(r, "exact_snippet", None) for r in requirements] + [getattr(r, "title", None) for r in requirements] + list(extra_texts or [])
    out = mse_emd_outcome(tender_procurement_kind(tender), company_msme_category(facts), nit_mse_emd_relaxation(texts), company_msme_activity(facts))
    if out != "exempt" and company_is_startup(facts) and (own := nit_mse_emd_relaxation(texts, who=_STARTUP_RE)) and own.value == "yes":
        return "exempt"
    return out
