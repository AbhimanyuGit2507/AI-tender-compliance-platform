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

from app.services.money_parse import find_amounts

DEFAULT_ESCALATION_PCT = 7.0
DEFAULT_WINDOW_YEARS = 7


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

    def threshold(self, base_inr: int) -> int:
        if self.amount_inr:
            return int(self.amount_inr)
        return int(round(base_inr * (self.pct or 0) / 100))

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


_COUNT_WORDS = {"one": 1, "single": 1, "two": 2, "three": 3, "four": 4, "1": 1, "2": 2, "3": 3, "4": 4}
_COUNT_RE = re.compile(r"(?<![\w.])(one|single|two|three|four|[1-4])\b\s+(?:nos?\.?\s+)?(?:[a-z]+\s+){0,3}?works?\b", re.I)
_RULE_RE = re.compile(r"(?<![\w.])([1-4])\s*[x×]\s*(\d{2,3})\b", re.I)   # "1x80", "2 x 50"
_PCT_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%(?!\s*(?:per\s+annum|p\.?\s*a\b|per\s+year|annual|escalat))", re.I)
_WINDOW_RE = re.compile(r"(?:last|preceding|past)\s+(\d{1,2}|three|five|seven|ten)\s+years", re.I)
_ESC_RE = re.compile(r"(\d{1,2}(?:\.\d+)?)\s*%\s*(?:per\s+annum|p\.?\s*a\b|per\s+year|annual|yearly)", re.I)
_WORD_NUM = {"three": 3, "five": 5, "seven": 7, "ten": 10}
_NON_MONEY_UNITS = ("percent", "%", "count", "nos", "number", "year", "month", "day")


def _parse_options(text: str) -> list[SimilarWorkOption]:
    options: list[SimilarWorkOption] = []
    for seg in re.split(r"\bOR\b|;|\n|\(\s*[a-c]\s*\)|\b(?:i|ii|iii)\)", text, flags=re.I):
        rule = _RULE_RE.search(seg)
        m = _COUNT_RE.search(seg)
        if not rule and not m:
            continue
        pct_m = _PCT_RE.search(seg)
        pct = float(pct_m.group(1)) if pct_m else (float(rule.group(2)) if rule else None)
        amounts = find_amounts(seg)
        if pct is None and not amounts:
            continue
        options.append(SimilarWorkOption(
            count=int(rule.group(1)) if rule else _COUNT_WORDS[m.group(1).lower()],
            pct=pct,
            amount_inr=amounts[0] if amounts else None,
        ))
    return options


def similar_work_spec_from_requirement(
    req: Any, *, estimated_inr: float | None = None, authority: str | None = None,
) -> SimilarWorkSpec | None:
    """
    The similar-work rule the NIT states (title + verbatim snippet + extracted threshold). Falls back to the
    authority default (assumed=True) only when the NIT states no threshold. None when no base value is known.
    """
    text = f"{getattr(req, 'title', '') or ''}\n{getattr(req, 'exact_snippet', '') or ''}"
    win = _WINDOW_RE.search(text)
    window = (int(win.group(1)) if win.group(1).isdigit() else _WORD_NUM[win.group(1).lower()]) if win else DEFAULT_WINDOW_YEARS
    esc = _ESC_RE.search(text)
    esc_pct = float(esc.group(1)) if esc else DEFAULT_ESCALATION_PCT
    esc_kind = "compound" if esc and re.search(r"compound", text, re.I) else "simple"
    base = int(estimated_inr or 0)

    options = _parse_options(text)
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
                               escalation_kind=esc_kind, base_inr=base, assumed=False)
    if base <= 0:
        return None
    spec = default_similar_work_spec(authority, base)
    spec.window_years, spec.escalation_pct, spec.escalation_kind = window, esc_pct, esc_kind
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
    value: str           # "yes" | "no"
    snippet: str | None = None


_MSE_RE = re.compile(r"\b(?:mses?|msmes?|micro|small\s+(?:scale\s+)?enterprises?|udyam|nsic)\b", re.I)
_EMD_RE = re.compile(r"\b(?:emd|earnest\s+money|bid\s+security|tender\s+fee|cost\s+of\s+tender)\b", re.I)
_EXEMPT_RE = re.compile(r"\bexempt\w*|\bwaive\w*|\bnot\s+required\s+to\s+(?:pay|submit|deposit)", re.I)
_DENY_RE = re.compile(r"\b(?:not|never)\s+(?:be\s+)?(?:exempt\w*|eligible|applicable|allowed|waived)|"
                      r"\bno\s+exemption", re.I)


def nit_mse_emd_relaxation(texts: list[str | None]) -> Relaxation | None:
    """Whether the NIT itself grants (or denies) MSE EMD exemption, read from its clause text."""
    for text in texts:
        for sentence in re.split(r"(?<=[.;])\s+|\n", text or ""):
            if _MSE_RE.search(sentence) and _EMD_RE.search(sentence) and (
                    _EXEMPT_RE.search(sentence) or _DENY_RE.search(sentence)):
                return Relaxation("mse_emd", "no" if _DENY_RE.search(sentence) else "yes", sentence.strip()[:300])
    return None


MseOutcome = Literal["exempt", "not_exempt", "not_stated", "unknown"]


def mse_emd_outcome(procurement_kind: str | None, msme_category: str | None,
                    nit_relaxation: Relaxation | None) -> MseOutcome:
    """
    Micro and small enterprises only. Goods / services: exempt (GFR 2017 r.170, Public Procurement Policy for MSEs).
    Works: only when the NIT grants it; a silent NIT is "not_stated". Kind unknown: the NIT clause decides.
    """
    if msme_category is None or msme_category == "medium":
        return "not_exempt"
    if msme_category not in ("micro", "small"):
        return "unknown"  # registered, enterprise category not known
    kind = (procurement_kind or "").lower() or None
    if kind in ("goods", "services"):
        return "exempt"
    if nit_relaxation is not None:
        return "exempt" if nit_relaxation.value == "yes" else "not_exempt"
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
        if (getattr(f, "verification_status", None) or "verified") in ("unverified", "rejected"):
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


def tender_procurement_kind(tender: Any) -> str | None:
    """"works" | "goods" | "services" from the extracted facts in summary_jsonb (Tender has no category column)."""
    from app.services.ingestion import procurement_kind
    summary = getattr(tender, "summary_jsonb", None) or {}
    kind = summary.get("procurement_kind")
    return kind if kind in ("works", "goods", "services") else procurement_kind(summary.get("tender_category"))


def emd_exemption_outcome(tender: Any, facts: list[Any], requirements: list[Any]) -> MseOutcome:
    """The one MSE EMD rule shared by the eligibility matrix and the final check."""
    texts = [getattr(r, "exact_snippet", None) for r in requirements] + [getattr(r, "title", None) for r in requirements]
    return mse_emd_outcome(tender_procurement_kind(tender), company_msme_category(facts), nit_mse_emd_relaxation(texts))
