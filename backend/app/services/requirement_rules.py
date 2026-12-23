"""
Typed eligibility rules. Each tender requirement (text + clause + page) becomes one of the kinds below and is
evaluated by code against the company's confirmed facts.

A row is COMPLIANT only when the clause's own figure, period and scope are read and the company's facts cover them, and
nothing else in the clause is left over (services/clause_residue.py).
Anything the text or the papers leave open is NEEDS_REVIEW or MISSING, with what would settle it. An unknown kind of
requirement is never passed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from app.services import clause_residue as residue
from app.services import compliance_rules as rules
from app.services import credentials as creds
from app.services import work_nature
from app.services.clause_text import (
    WORD_NUM,
    find_dates,
    first_date,
    fmt_inr,
    fy_label,
    last_completed_fy,
    money_threshold,
    named_financial_years,
    req_money,
    req_text,
    sentences,
    squash,
    turnover_years,
    window_years,
)
from app.services.company_profile import CompanyProfile, CompanyWork
from app.services.money_parse import header_scale

KIND_LABEL = {
    "turnover": "Turnover", "similar_work": "Similar work", "certificate": "Certificate", "registration": "Registration",
    "bid_capacity": "Bid capacity", "solvency": "Solvency", "net_worth": "Net worth", "working_capital": "Working capital",
    "profit": "Profit record", "emd": "EMD", "tender_fee": "Tender fee", "experience_years": "Years of experience",
    "oem_authorisation": "OEM authorisation", "manpower": "Staff", "equipment": "Machinery", "declaration": "Declaration",
    "local_content": "Local content", "jv_terms": "Joint venture terms", "mse_relief": "MSE or startup relief",
    "location": "Local presence", "other": "Other condition",
}
RESOLVED = ("COMPLIANT", "EXEMPTION_AVAILABLE", "PREFERENCE_AVAILABLE", "NOT_APPLICABLE")
_SEVERITY = {"NON_COMPLIANT": 5, "MISSING": 4, "NEEDS_REVIEW": 3, "UNVERIFIED": 3, "CONFLICTING": 3,
             "EXEMPTION_AVAILABLE": 2, "PREFERENCE_AVAILABLE": 2, "COMPLIANT": 1, "NOT_APPLICABLE": 0}


@dataclass
class Evaluation:
    status: str
    kind: str = "other"
    need: str | None = None
    have: str | None = None
    rationale: str = ""
    how_to_fix: str | None = None
    # {"text": "Short by ₹1.4 Cr", "amount_inr": 14000000} when a number can be put on it
    shortfall: dict | None = None
    evidence: list[dict] = field(default_factory=list)
    disqualifier: str | None = None
    # The user can settle this row by reading the clause ("we meet this" / "we don't").
    confirmable: bool = False
    # The tender's own wording is what is open, so a pre-bid question makes sense.
    clause_unclear: bool = False
    # Only facts the user has not confirmed yet stand between this row and a pass.
    awaiting_confirmation: bool = False
    citation: dict | None = None
    user_answer: dict | None = None
    # The clause's own words this rule used, and words that are answered by the evidence. For the leftover check only.
    read: list[Any] = field(default_factory=list)
    words: set[str] = field(default_factory=set)
    unread: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool | None:
        if self.status in ("COMPLIANT", "EXEMPTION_AVAILABLE", "PREFERENCE_AVAILABLE"):
            return True
        return False if self.status in ("NON_COMPLIANT", "MISSING") else None

    @property
    def display(self) -> str | None:
        return self.have

    def details(self) -> dict:
        return {"kind": self.kind, "kind_label": KIND_LABEL.get(self.kind, "Other condition"), "need": self.need,
                "have": self.have, "shortfall": self.shortfall, "how_to_fix": self.how_to_fix, "basis": self.evidence,
                "confirmable": self.confirmable, "clause_unclear": self.clause_unclear,
                "awaiting_confirmation": self.awaiting_confirmation, "citation": self.citation}


@dataclass
class Passage:
    """A piece of tender text that mentions JV, MSE relief, similar work and the like, with its page."""
    text: str
    page: int | None = None


@dataclass
class TenderView:
    title: str = ""
    authority: str | None = None
    estimated_inr: float | None = None
    emd_inr: float | None = None
    contract_years: float | None = None
    bid_date: date | None = None
    invited_on: date | None = None
    pre_bid_on: date | None = None
    kind: str | None = None             # works | goods | services
    scope: str | None = None
    summary: dict = field(default_factory=dict)
    pbg_percent: float | None = None

    @classmethod
    def of(cls, tender: Any) -> "TenderView":
        s = getattr(tender, "summary_jsonb", None) or {}
        closing = getattr(tender, "closing_at", None)
        num = lambda k: float(v) if (v := getattr(tender, k, None)) else None  # noqa: E731
        return cls(title=getattr(tender, "title", None) or "", authority=getattr(tender, "authority", None),
                   estimated_inr=num("estimated_value_inr"), emd_inr=num("emd_inr"),
                   contract_years=num("contract_period_years"), pbg_percent=num("pbg_percent"),
                   bid_date=closing.date() if isinstance(closing, datetime) else closing,
                   invited_on=first_date(s.get("publish_date")), pre_bid_on=first_date(s.get("pre_bid_meeting_date")),
                   kind=rules.tender_procurement_kind(tender), scope=s.get("detailed_scope") or s.get("summary"), summary=s)


@dataclass
class Context:
    tender: TenderView
    company: CompanyProfile
    requirements: list[Any] = field(default_factory=list)
    passages: list[Passage] = field(default_factory=list)

    def texts(self) -> list[str]:
        return [req_text(r) for r in self.requirements] + [p.text for p in self.passages]


# ── Classification ───────────────────────────────────────────────────

_BLACKLIST = (r"\bblack\s*-?\s*list\w*|\bdebar\w*|\bbanned\b|\bbankrupt\w*|\binsolven\w*|\bwinding\s+up\b|\blitigation\b|"
              r"\bconvict\w*|\babandon\w*|\bterminated\b")
_KINDS: tuple[tuple[str, re.Pattern], ...] = tuple((k, re.compile(p, re.I)) for k, p in (
    ("jv_terms", r"\bjoint\s+ventures?\b|\bconsorti(?:um|a)\b|\bjv\b"),
    ("local_content", r"\blocal\s+content\b|\bmake\s+in\s+india\b|\bclass\s*-?\s*(?:i|ii|1|2)\s+local\s+supplier|\bland\s+border\b"),
    ("oem_authorisation", r"\boem\b|\bmanufacturer['’]?s?\s+authori[sz]ation|\bmaf\b|\bauthori[sz]ed\s+(?:dealer|distributor|reseller)"),
    ("working_capital", r"\bworking\s+capital\b|\bcredit\s+(?:line|facilit\w+)\b|\bliquid\s+assets?\b"),
    ("profit", r"\bprofit(?:able|s|ability)?\b(?!\s*(?:and|&)\s*loss\s+(?:account|statement))|\bincurred\s+(?:any\s+)?loss|\bloss\s+in\b"),
    ("declaration", _BLACKLIST),
))
_FEE_RE = re.compile(r"\btender\s+(?:document\s+|processing\s+)?fees?\b|\bcost\s+of\s+(?:the\s+)?(?:tender|bid)\s+document|\bprocessing\s+fees?\b", re.I)
_DECL_RE = re.compile(r"\baffidavit\b|\bundertaking\b|\bdeclaration\b|\bintegrity\s+pact\b|\bpower\s+of\s+attorney\b|"
                      r"\bself\s*-?\s*certif\w+|शपथ\s*पत्र|घोषणा", re.I)
_EXP_YEARS_RE = re.compile(rf"\b(\d{{1,2}}|{'|'.join(k for k in WORD_NUM if k.isascii())})\s*(?:\(\s*\w+\s*\)\s*)?\+?\s*(?:years?|yrs?)['’]?\s*(?:of\s+)?"
                           r"(?:\w+\s+){0,3}?experience|experience\s+(?:of\s+)?(?:at\s*least\s+|minimum\s+|not\s+less\s+than\s+)?"
                           r"(\d{1,2})\s*(?:\(\s*\w+\s*\)\s*)?(?:years?|yrs?)", re.I)
_LOCATION_RE = re.compile(r"\b(?:local|registered|branch|project|service)\s+office\b|\boffice\s+(?:in|at|within)\b|\bdomicile\b|"
                          r"\bservice\s+cent(?:re|er)\b", re.I)
_RELIEF_TITLE_RE = re.compile(r"\b(?:mses?|msmes?|start\s*-?\s*ups?)\b.*\b(?:relax|exempt|prefer|benefit|reserv|purchase)|"
                              r"\b(?:relax|exempt|prefer|benefit)\w*.*\b(?:mses?|msmes?|start\s*-?\s*ups?)\b", re.I)
_MSE_WORDS = r"(?:mses?|msmes?|micro\s*(?:,|and|&|/)?\s*(?:and\s+)?small(?:\s*(?:,|and|&)?\s*medium)?(?:\s+(?:scale\s+)?(?:enterprises?|units?|industries))?)"
# A tender only micro and small enterprises may enter: a condition, not a benefit.
_RESERVED_RE = re.compile(rf"\b(?:tender|bid|procurement|participation|work|contract|nit|it)\b[^.;]{{0,40}}?\b(?:reserved|restricted|limited|open|set\s+aside|earmarked|meant)\b[^.;]{{0,40}}?\b{_MSE_WORDS}|"
                          rf"\bonly\s+(?:the\s+)?(?:registered\s+|eligible\s+)?{_MSE_WORDS}\b[^.;]{{0,60}}?\b(?:participate|eligible|bid|quote|apply|allowed|permitted)", re.I)
_SIMILAR_RE = re.compile(r"\bsimilar\b|\bcompleted\s+works?\b|समान\s+कार्य", re.I)
_HINDI_KINDS = (("turnover", "टर्नओवर|वार्षिक कारोबार"), ("net_worth", "नेट वर्थ|शुद्ध संपत्ति"), ("solvency", "सॉल्वेंसी|हैसियत प्रमाण"),
                ("similar_work", "समान कार्य|कार्य अनुभव"), ("emd", "धरोहर राशि|बयाना"))
_FROM_ROUTE = {"personnel": "manpower"}


def classify(req: Any) -> str:
    """The kind of rule that decides a requirement: from its title, then (when the title says nothing) its quote."""
    title = squash(getattr(req, "title", ""))
    snippet = squash(getattr(req, "exact_snippet", ""))
    for text in (title, snippet):
        if not text:
            continue
        if _FEE_RE.search(text) and not re.search(r"\bemd\b|earnest|bid\s+security", text, re.I):
            return "tender_fee"
        if _RESERVED_RE.search(text):
            return "mse_relief"
        if text is title and _RELIEF_TITLE_RE.search(text) and not rules._EMD_RE.search(text) and not rules._TENDER_FEE_RE.search(text):
            return "mse_relief"
        for kind, rx in _KINDS:
            if rx.search(text):
                return kind
        for kind, words in _HINDI_KINDS:
            if re.search(words, text):
                return kind
        route = rules.route_requirement(SimpleNamespace(category=getattr(req, "category", ""), title=text))
        if route == "similar_work" and _EXP_YEARS_RE.search(text) and not _SIMILAR_RE.search(text):
            return "experience_years"
        if route in ("certificate", "registration"):
            if creds.parse(text):
                return route
            if _DECL_RE.search(text):
                return "declaration"
            if _LOCATION_RE.search(text):
                return "location"
            if text is title and snippet and snippet != title and not _DECL_RE.search(title):
                continue
            return route
        if route == "similar_work" and text is title and not _SIMILAR_RE.search(title) and snippet:
            probe = rules.route_requirement(SimpleNamespace(category="legal", title=snippet))
            if probe in ("turnover", "net_worth", "solvency", "bid_capacity"):
                return probe
        if route != "other":
            return _FROM_ROUTE.get(route, route)
        if _EXP_YEARS_RE.search(text):
            return "experience_years"
        if _DECL_RE.search(text):
            return "declaration"
        if _LOCATION_RE.search(text):
            return "location"
        if creds.parse(text):
            return "registration"
    return "other"


# ── Helpers ──────────────────────────────────────────────────────────

_JV_SENT_RE = re.compile(r"\bjoint\s+venture|\bconsorti|\bjv\b|\blead\s+(?:partner|member)|\beach\s+partner", re.I)
_WORDS = {
    "turnover": r"turn\s*-?\s*over|टर्नओवर|कारोबार", "net_worth": r"net\s*-?\s*worth|नेट वर्थ|शुद्ध संपत्ति", "solvency": r"solven|सॉल्वेंसी|हैसियत",
    "working_capital": r"working\s+capital|credit\s+(?:line|facilit)|liquid\s+asset", "profit": r"profit|\bloss",
}


def _about(text: str, kind: str) -> str:
    """The sentences of a clause that are about `kind`, leaving out what only applies to a joint venture."""
    parts = sentences(text)
    own = [s for s in parts if not _JV_SENT_RE.search(s)] or parts
    picked = [s for s in own if re.search(_WORDS[kind], s, re.I)]
    return " ; ".join(picked or own)


def _short(have: float, need: float, what: str = "") -> dict:
    gap = need - have
    return {"amount_inr": int(round(gap)), "text": f"Short by {fmt_inr(gap)}{f' {what}' if what else ''}"}


def _ev(kind: str, label: str) -> list[dict]:
    return [{"kind": kind, "label": label[:200]}]


_AS_ON_RE = re.compile(r"\b(?:as\s+(?:on|at|of)|ending|ended)\s+(?:the\s+)?(?:31(?:st)?\s*(?:of\s+)?march,?\s*(20\d\d)|31[./-]0?3[./-](20\d\d))", re.I)


def _own_words(text: str, figure: float | None, ctx: Context) -> tuple[list[str], set[str]]:
    """Words of a money clause that need no check: its figure under a "Rs. in lakhs" heading, the latest balance sheet date, the authority's name."""
    read = [m.group(0) for m in _AS_ON_RE.finditer(text) if ctx.tender.bid_date and int(m.group(1) or m.group(2)) == last_completed_fy(ctx.tender.bid_date)]
    if figure:
        scale = header_scale(text)
        read += [m.group(0) for m in re.finditer(r"(?<![\d.,/])\d[\d,]*(?:\.\d+)?(?![\d%])", text)
                 if any(abs(float(m.group(0).rstrip(",").replace(",", "")) * k - figure) < 1 for k in {1, scale})]
    return read, {w.lower() for w in re.findall(r"[A-Za-z]{2,}", ctx.tender.authority or "")}


def _money_rule(kind: str, have: float | None, text: str, req: Any, ctx: Context, *, primary: bool, missing: str,
                fix: str) -> Evaluation:
    label = KIND_LABEL[kind]
    th = money_threshold(_about(text, kind), extracted=req_money(req) if primary else None,
                         estimated_inr=ctx.tender.estimated_inr)
    if have is None:
        return Evaluation("MISSING", kind, need=th.text() if th.known else None, rationale=f"{label} is not in your papers.",
                          how_to_fix=missing)
    row = Evaluation("NEEDS_REVIEW", kind, need=th.text(), have=fmt_inr(have))
    row.read, row.words = _own_words(text, th.high, ctx)
    if not th.known:
        if kind == "net_worth" and (m := re.search(r"\bpositive\b|\bnot\s+(?:be\s+)?negative\b", text, re.I)):
            row.need = "Positive net worth"
            return replace(row, read=[*row.read, m.group(0)], status="COMPLIANT" if have > 0 else "NON_COMPLIANT",
                           rationale=f"The tender asks for a positive net worth. Yours is {fmt_inr(have)}.",
                           evidence=_ev("finance", f"Net worth in Company › Finances ({fmt_inr(have)})"),
                           disqualifier=None if have > 0 else "Net worth is not positive")
        return replace(row, rationale=f"{th.problem} Yours is {fmt_inr(have)}.", confirmable=True, clause_unclear=True,
                       how_to_fix="Read the clause and compare it with your figure.")
    met = th.check(have)
    row.rationale = f"The tender asks for {th.phrase}. Yours is {fmt_inr(have)}."
    if met is None:
        return replace(row, confirmable=True, clause_unclear=True, how_to_fix="Read the clause to see which figure applies to you.",
                       rationale=row.rationale + " Your figure falls between the figures the clause mentions.")
    if met and kind in ("net_worth", "working_capital") and re.search(r"\b(?:each|every|all)\s+(?:of\s+)?(?:the\s+)?(?:last|preceding|year)|"
                                                                      r"\bpositive\b[^;]{0,60}\byears?\b|\berod", text, re.I):
        return replace(row, confirmable=True, how_to_fix="Check your balance sheets for each year the clause names.",
                       rationale=row.rationale + " The clause also speaks of earlier years, and your papers show only the latest figure.")
    row.evidence = _ev("finance", f"{label} in Company › Finances ({fmt_inr(have)})")
    if met:
        return replace(row, status="COMPLIANT")
    row.shortfall = _short(have, th.high)
    return replace(row, status="NON_COMPLIANT", how_to_fix=fix, disqualifier=f"{label}: {row.shortfall['text'].lower()}")


# ── Turnover, profit ─────────────────────────────────────────────────

_ANY_N_RE = re.compile(r"\b(?:any|best)\s+(\d|one|two|three|four|five)\s*(?:\(\s*\w+\s*\)\s*)?(?:years?\s+)?(?:out\s+)?of\b", re.I)
_SEGMENT_RE = re.compile(r"turn\s*-?\s*over\s+(?:\w+\s+){0,3}?(?:from|in|of|for)\s+(?:the\s+)?(?:execution\s+of\s+)?(?:similar|civil|"
                         r"construction|relevant|related|electrical|road|building|such|engineering|same)\b", re.I)


def _turnover(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    c, clause = ctx.company, _about(text, "turnover")
    th = money_threshold(clause, extracted=req_money(req) if primary else None, estimated_inr=ctx.tender.estimated_inr)
    row = Evaluation("NEEDS_REVIEW", "turnover", need=th.text() if th.known else None)
    if not c.turnover and not c.undated_turnover:
        return replace(row, status="MISSING", rationale="Your yearly turnover is not in your papers.",
                       how_to_fix="Add turnover for each year in Company › Finances, or upload your CA turnover certificate.")
    if not th.known:
        return replace(row, need="See clause", have=_years_text(c.turnover), confirmable=True, clause_unclear=True,
                       rationale=f"{th.problem} Compare the clause with your turnover.",
                       how_to_fix="Read the clause and compare it with your yearly turnover.")
    span = turnover_years(clause, ctx.tender.bid_date)
    if span is None:
        return replace(row, have=_years_text(c.turnover), confirmable=True,
                       rationale="The closing date was not found, so we cannot tell which years count.",
                       how_to_fix="Check the closing date in the tender, then compare the right years.")
    known = {y: c.turnover[y] for y in span.years if y in c.turnover}
    missing = [y for y in span.years if y not in c.turnover]
    own, row.words = _own_words(clause, th.high, ctx)
    row.read = own + _period_words(text, span)
    any_n = _ANY_N_RE.search(clause)
    average_word = re.search(r"\baverage\b|\bavg\b|औसत", clause + " " + (req.title or "" if primary else ""), re.I)
    each = re.search(r"\b(?:in\s+)?each\s+(?:of|year|financial)|\bevery\s+year|\ball\s+(?:the\s+)?(?:last\s+)?(?:three|3|five|5)\s+years", clause, re.I)
    best = re.search(r"\b(?:any\s+one|at\s*least\s+one|any\s+of\s+the)\b", clause, re.I)
    total = _TOTAL_RE.search(clause)
    years = ", ".join(fy_label(y) for y in span.years)
    if any_n and len(known) >= (n := WORD_NUM.get(any_n.group(1).lower()) or int(any_n.group(1))):
        row.read.append(any_n.group(0))
        top = sorted(known.values(), reverse=True)[:n]
        have, label, missing_ok = sum(top) / n, f"Average of your best {n} years" if n > 1 else "Best year", True
        readings = [have]
    elif best and known:
        row.read.append(re.compile(re.escape(best.group(0)) + r"(?:\s+(?:financial\s+)?years?)?", re.I))
        have, label, missing_ok = max(known.values()), "Best year", True
        readings = [have]
    elif missing:
        need_years = " and ".join(fy_label(y) for y in missing)
        return replace(row, status="MISSING", have=_years_text(known) if known else _years_text(c.turnover),
                       rationale=f"The tender looks at {years}. Your turnover for {need_years} is not in your papers"
                                 + (". A yearly figure without its year cannot be used." if c.undated_turnover and not known else ".")
                                 + (f" {span.note}" if span.note else ""),
                       shortfall={"text": f"Turnover for {need_years} not added"},
                       how_to_fix=f"Add turnover for {need_years} in Company › Finances.")
    else:
        missing_ok = False
        mean = sum(known.values()) / len(span.years)
        if total:
            have, label, readings = sum(known.values()), "Total", [sum(known.values())]
            row.read.append(total.group(0))
            if re.search(r"\baverage\b|\bannual|\byearly|औसत|वार्षिक", _about(getattr(req, "exact_snippet", None) or clause, "turnover"), re.I):     # a total of yearly turnover, or of one year
                readings += [mean, min(known.values())]
        elif each:
            row.read.append(re.compile(r"\b(?:in\s+)?(?:each|every)\s+(?:of\s+)?(?:the\s+)?(?:last\s+)?(?:financial\s+)?(?:years?)?|\ball\b", re.I))
            have, label, readings = min(known.values()), "Lowest year", [min(known.values())]
        else:
            have, label, readings = mean, "Average", [mean]
            if not average_word or not span.stated:     # wording leaves room: the worst and best reading must agree
                readings += [min(known.values()), max(known.values())]
        if average_word and th.low != th.high:           # e.g. an average and a separate bar for a single year
            readings.append(min(known.values()) if min(known.values()) < th.low else have)
    verdicts = {th.check(v) for v in readings}
    row.have = f"{label} {fmt_inr(have)}"
    row.evidence = _ev("finance", f"{label} turnover {fmt_inr(have)} over {years} (Company › Finances)")
    row.rationale = f"The tender asks for {th.phrase} over {years}. {label}: {fmt_inr(have)}."
    if span.note:
        row.rationale += f" {span.note}"
    if verdicts == {True}:
        if _SEGMENT_RE.search(clause):
            return replace(row, confirmable=True, rationale=row.rationale + " The clause counts only turnover from a particular kind of "
                           "work; your papers show total turnover.", how_to_fix="Check how much of your turnover is from that kind of work.")
        return replace(row, status="COMPLIANT")
    if verdicts == {False}:
        if missing_ok and missing:
            return replace(row, status="MISSING", shortfall=_short(have, th.high), rationale=row.rationale + " Some years are not added yet.",
                           how_to_fix="Add the missing years: " + ", ".join(fy_label(y) for y in missing) + ".")
        row.shortfall = _short(have, th.high, "average turnover" if label == "Average" else "turnover")
        return replace(row, status="NON_COMPLIANT", disqualifier=f"Turnover: {row.shortfall['text'][0].lower()}{row.shortfall['text'][1:]}",
                       how_to_fix="Turnover of past years cannot be changed. A joint venture partner is the usual route, if this tender allows one.")
    return replace(row, confirmable=True, clause_unclear=True, how_to_fix="Read the clause to see which years and which figure it uses.",
                   rationale=row.rationale + " The wording can be read in more than one way, and the answer changes with it.")


_TOTAL_RE = re.compile(r"\b(?:in\s+)?(?:cumulative(?:ly)?|aggregate|total(?!\s+(?:estimated|project|contract|tender|bid|cost|value\s+of))|combined|taken\s+together|put\s+together|altogether|sum\s+total)\b", re.I)
_PERIOD_RE = re.compile(r"\b(?:(?:during|within|in|over|for|of)\s+)?(?:the\s+)?(?:immediate(?:ly)?\s+)?(?:last|previous|preceding|past|पिछले|विगत|गत)\s+(?:immediate(?:ly)?\s+)?(?:preceding\s+)?"
                        r"(?:(\d{1,2}|[a-z]+|एक|दो|तीन|चार|पांच|पाँच|सात|दस)(?:\s*\(\s*[\w ]+\s*\))?\s+)?(?:(?:consecutive|completed|financial|audited|accounting|वित्तीय)\s+){0,3}(?:years?|yrs?|fys?|वर्षों|वर्ष|साल)(?:\s+में)?", re.I)
_YEAR_END_WORDS_RE = re.compile(r"\b(?:ending|ended|as\s+on|upto|up\s+to|till)\s+(?:on\s+)?(?:the\s+)?(?:31(?:st)?\s*(?:of\s+)?march,?\s*20\d\d|31[./-]0?3[./-]20\d\d)", re.I)


def _period_words(clause: str, span: Any) -> list[Any]:
    """The words that name the period, when the period they name is the one that was tested."""
    out: list[Any] = [_YEAR_END_WORDS_RE] if len({m.group(0)[-4:] for m in _YEAR_END_WORDS_RE.finditer(clause)}) == 1 else []
    n = len(span.years)
    for m in _PERIOD_RE.finditer(clause):
        if (window_years(m.group(0)) or 1) == n:
            out.append(m.group(0))
    out += [m.group(0) for m in re.finditer(rf"\(?\b(?:for|in|of)\s+(?:the\s+)?0?{n}\s+(?:financial\s+)?years?\b\)?", clause, re.I)]
    if fys := named_financial_years(clause):
        if set(fys) == set(span.years):
            out.append(re.compile(r"\b(?:(?:in|for|during)\s+)?(?:the\s+)?(?:financial\s+years?|fy|years?)?\s*(?<!\d)20\d\d\s*[-–/]\s*(?:20\d\d|\d\d)(?!\d)(?:\s*(?:to|till|upto|up\s+to)(?=\s))?", re.I))
    return out


def _years_text(t: dict[int, float]) -> str | None:
    return ", ".join(f"{fy_label(y)}: {fmt_inr(v)}" for y, v in sorted(t.items(), reverse=True)[:5]) or None


_SHEETS_RE = re.compile(r"\b(?:during\s+|in\s+)?(?:the\s+)?(?:available\s+)?last\s+(\w+)\s*(?:\(\s*\w+\s*\)\s*)?(?:consecutive\s+)?(?:audited\s+)?balance\s+sheets?\b", re.I)


def _profit(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    clause = _about(text, "profit")
    span = turnover_years(clause, ctx.tender.bid_date, default_n=5)
    row = Evaluation("NEEDS_REVIEW", "profit", need=squash(clause)[:160], confirmable=True,
                     how_to_fix="Mark profit or loss for each year in Company › Finances.")
    if span is None:
        return replace(row, rationale="The closing date was not found, so we cannot tell which years count.")
    row.read = _period_words(clause, span) + [m.group(0) for m in _SHEETS_RE.finditer(clause) if (WORD_NUM.get(m.group(1).lower()) or m.group(1)) in (len(span.years), str(len(span.years)))]
    p = ctx.company.profit
    missing = [y for y in span.years if y not in p]
    row.have = ", ".join(f"{fy_label(y)}: {'profit' if p[y] else 'loss'}" for y in span.years if y in p) or None
    if missing:
        return replace(row, status="MISSING", confirmable=False,
                       shortfall={"text": f"Profit or loss for {', '.join(fy_label(y) for y in missing)} not added"},
                       rationale=f"The tender looks at {', '.join(fy_label(y) for y in span.years)}. Some years are not marked as profit or loss.")
    losses = [y for y in span.years if not p[y]]
    allowed = re.search(r"\bloss\w*\s*(?:\([^()]{0,80}\)\s*)?(?:in|for|during)\s+(?:not\s+)?more\s+than\s+(\w+)", clause, re.I)
    if not losses:
        return replace(row, status="COMPLIANT", confirmable=False, rationale="You made a profit in every year the tender looks at.",
                       evidence=_ev("finance", f"Profit in {', '.join(fy_label(y) for y in span.years)}"), how_to_fix=None)
    if allowed:
        w = allowed.group(1).lower()
        row.read.append(allowed.group(0))
        n = int(w) if w.isdigit() else WORD_NUM.get(w)
        if n is not None:
            ok = len(losses) <= n
            return replace(row, status="COMPLIANT" if ok else "NON_COMPLIANT", confirmable=False,
                           evidence=_ev("finance", f"Loss in {len(losses)} of {len(span.years)} years") if ok else [],
                           rationale=f"The tender allows a loss in up to {n} years. You had {len(losses)}.",
                           disqualifier=None if ok else f"Profit record: loss in {len(losses)} years, {n} allowed")
    return replace(row, rationale=f"You had a loss in {', '.join(fy_label(y) for y in losses)}. Read the clause to see if that is allowed.",
                   clause_unclear=True)


def _solvency(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    c = ctx.company
    row = _money_rule("solvency", c.solvency, text, req, ctx, primary=primary,
                      missing="Add the amount and date of your bank solvency certificate in Company › Finances.",
                      fix="Ask your bank for a solvency certificate of the higher amount.")
    if row.status != "COMPLIANT":
        return row
    rule = issue_limit(text, ctx.tender)
    if rule is None:
        return row
    row.read = [*row.read, rule.quote]
    if c.solvency_issued is None or rule.sure is None:
        return replace(row, status="NEEDS_REVIEW", evidence=[], confirmable=False,
                       rationale=row.rationale + f" The certificate must be {rule.label}, and " +
                       ("its date is not in your papers." if c.solvency_issued is None else "the closing date was not found."),
                       how_to_fix="Add the date on your solvency certificate in Company › Finances." if c.solvency_issued is None else
                       "Check the closing date in the tender.")
    if c.solvency_issued >= rule.sure:
        return row
    dated = f"Your certificate is dated {c.solvency_issued:%d %b %Y}. The tender wants one {rule.label}."
    fresh = "Ask your bank for a fresh solvency certificate before the closing date."
    if c.solvency_issued >= rule.failed_before:
        return replace(row, status="NEEDS_REVIEW", evidence=[], confirmable=True, rationale=dated + " It is at the edge of that period.", how_to_fix=fresh)
    return replace(row, status="NON_COMPLIANT", evidence=[], disqualifier=f"Solvency certificate is not {rule.label}", rationale=dated, how_to_fix=fresh)


@dataclass
class IssueLimit:
    label: str
    quote: str
    sure: date | None = None             # issued on or after this day: fresh enough
    failed_before: date | None = None    # issued before this day: too old


_AGE_N = r"(\d{1,2}|one|two|three|four|five|six|nine|twelve|एक|दो|तीन|छह|छः)\s*(?:\(\s*\w+\s*\)\s*)?"
_AGE_UNIT = r"(months?|years?|yrs?|माह|महीने|महीनों|वर्ष|साल)"
_AGE_FROM = (r"(?:\s+(?:old|earlier))?(?:\s*,?\s*(?:prior\s+to|before|from|as\s+on|on|of|preceding|reckoned\s+from|counted\s+from)\s+(?:the\s+)?(?:original\s+)?(?:last\s+|due\s+|closing\s+)?"
             r"(?:date|day)\s*(?:of\s+)?(?:the\s+)?(?:(?:issue|publication|submission|opening|receipt|closing|nit|notice|bids?|tenders?|of|inviting|the)\b\s*)*)?")
_AGE_RES = tuple(re.compile(p, re.I) for p in (
    rf"\b(?:which\s+)?(?:shall|should|must)?\s*not\s+(?:be\s+)?(?:(?:older|earlier|more|prior|before)\s*(?:than)?|exceed(?:ing)?)\s+(?:the\s+)?(?:last\s+|past\s+)?{_AGE_N}{_AGE_UNIT}{_AGE_FROM}",
    rf"\b(?:issued\s+|obtained\s+|dated\s+)?(?:within|during|in)\s+(?:the\s+)?(?:last\s+|past\s+|preceding\s+|previous\s+)?{_AGE_N}{_AGE_UNIT}{_AGE_FROM}",
    rf"\bless\s+than\s+{_AGE_N}{_AGE_UNIT}\s+old{_AGE_FROM}",
    rf"{_AGE_N}{_AGE_UNIT}\s+(?:से\s+)?(?:अधिक\s+|ज्यादा\s+)?(?:पुराना|पुरानी|पुराने|पूर्व)\s+(?:का\s+|की\s+)?(?:न|नहीं|ना)\s+(?:हो\w*)(?:\s+चाहिए)?"))
_ISSUED_AFTER_RE = re.compile(r"\b(?:dated|issued|obtained)?\s*(?:on\s+or\s+after|not\s+(?:be\s+)?(?:before|earlier\s+than|prior\s+to|older\s+than)|after)\s+(?:the\s+)?(?:date\s+)?(?:dated\s+)?(?=\d)[^;]{6,22}", re.I)
_THIS_FY_RE = re.compile(r"\b(?:issued\s+|obtained\s+)?(?:in|during|within|of|for)\s+(?:the\s+)?(?:current|same|running|present)\s+(?:financial\s+)?year(?:\s+only)?\b", re.I)


def issue_limit(text: str, tender: TenderView) -> IssueLimit | None:
    """How recent a clause wants a paper to be. None when it does not say, or says it in a way that was not read."""
    bid = tender.bid_date
    if (m := _ISSUED_AFTER_RE.search(text)) and (day := first_date(m.group(0))):
        return IssueLimit(f"dated on or after {day:%d %b %Y}", re.match(r".*?\d[\w ./,-]*?(?:19|20)\d\d|.*", m.group(0)).group(0), day, day)
    if m := _THIS_FY_RE.search(text):
        start = date(last_completed_fy(bid), 4, 1) if bid else None
        return IssueLimit("from the current financial year", m.group(0), start, date.min)
    m = next((m for rx in _AGE_RES if (m := rx.search(text))), None)
    if not m:
        return None
    w, unit = m.group(1).lower(), m.group(2).lower()
    n = int(w) if w.isdigit() else {**WORD_NUM, "twelve": 12, "छह": 6, "छः": 6}[w]
    days = n * (365.25 if unit[0] in "yवस" else 30.5) + 1
    limit = f"not older than {n} {'year' if unit[0] in 'yवस' else 'month'}{'s' if n > 1 else ''}"
    if bid is None:
        return IssueLimit(limit, m.group(0))
    sure = bid - timedelta(days=days)
    early = re.search(r"\bnit\b|\bnotice\b|\bpublication\b|\binvit\w+|\bissue\s+of\b", m.group(0), re.I)
    return IssueLimit(limit, m.group(0), sure, (tender.invited_on or bid - timedelta(days=92)) - timedelta(days=days) if early else sure)


# ── Bid capacity ─────────────────────────────────────────────────────

_N = r"(\d(?:\.\d+)?)"
_M_RES = (re.compile(rf"{_N}\s*[x×*]?\s*\(?\s*A\s*[x×*.]?\s*N\b"), re.compile(rf"\bA\s*[x×*]?\s*N\s*\)?\s*[x×*]\s*{_N}", re.I),
          re.compile(rf"\bA\s*[x×*]\s*{_N}\s*[x×*]\s*N\b", re.I), re.compile(rf"\bM\s*(?:=|is|shall\s+be|:)\s*{_N}", re.I))
_UPDATED_RE = re.compile(r"(?:updat\w+|escalat\w+|enhanc\w+|current\s+price\s+level)[^.;]{0,120}?(\d{1,2}(?:\.\d+)?)\s*%", re.I)


# "minimum required 50% of the bid value"
_CAP_SHARE_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)\s*(?:of\s+)?(?:the\s+)?(?:total\s+)?(?:bid\s+value|estimated\s+(?:cost|value)|tender(?:ed)?\s+(?:value|cost|amount)|"
                           r"amount\s+put\s+to\s+tender|cost\s+of\s+(?:the\s+)?work|value\s+of\s+(?:the\s+)?(?:work|bid|tender))", re.I)
_CAP_WINDOW_RE = re.compile(r"\b(?:in\s+any\s+(?:one\s+)?(?:financial\s+)?year\s+)?(?:during|in|over|of)\s+(?:the\s+)?(?:immediate(?:ly)?\s+)?(?:last|previous|preceding|past)\s+\w+\s*(?:\(\s*\w+\s*\)\s*)?"
                            r"(?:\w+\s+){0,2}?years?\b", re.I)


def capacity_multiplier(text: str) -> float | None:
    """M in the tender's own formula (A x N x M - B); None when the text does not give it."""
    for rx in _M_RES:
        m = rx.search(text)
        if m and 0 < float(m.group(1)) <= 5:
            return float(m.group(1))
    return None


def capacity_inputs(text: str, ctx: Context) -> dict:
    mult = next((m for t in [text, *ctx.texts()] if (t is text or re.search(r"bid(?:ding)?\s+capacity", t, re.I))
                 and (m := capacity_multiplier(t))), None)
    win = window_years(text) or 5
    last = last_completed_fy(ctx.tender.bid_date) if ctx.tender.bid_date else None
    return {"multiplier": mult, "window": win, "last_fy": last}


def _bid_capacity(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    c, t = ctx.company, ctx.tender
    inp = capacity_inputs(text, ctx)
    mult, win, last = inp["multiplier"], inp["window"], inp["last_fy"]
    row = Evaluation("NEEDS_REVIEW", "bid_capacity",
                     need=f"{fmt_inr(t.estimated_inr)} or more" if t.estimated_inr else "See clause")
    if not c.turnover and not c.max_turnover:
        return replace(row, status="MISSING", rationale="Bid capacity needs your highest yearly turnover, which is not in your papers.",
                       how_to_fix="Add turnover by year and works in hand in Company › Finances.")
    if mult is None:
        return replace(row, confirmable=True, clause_unclear=True,
                       rationale="The formula for bid capacity could not be read from the clause.",
                       how_to_fix="Read the formula in the clause and work out your capacity from it.")
    for gone, what, fix in ((t.contract_years, "the completion period", "Read the completion period in the tender."),
                            (t.estimated_inr, "the estimated cost", "Read the estimated cost in the tender."),
                            (last, "the closing date", "Read the closing date in the tender.")):
        if not gone:
            return replace(row, confirmable=True, rationale=f"Bid capacity cannot be worked out: {what} was not found in the tender.",
                           how_to_fix=fix)
    span = [last - i for i in range(win)]
    up = _UPDATED_RE.search(text)
    rate = float(up.group(1)) / 100 if up else 0.0
    vals = {y: c.turnover[y] * (1 + rate * (last - y)) for y in span if y in c.turnover}
    if not vals:
        return replace(row, status="MISSING", rationale=f"None of your turnover figures is from the last {win} years.",
                       how_to_fix="Add recent yearly turnover in Company › Finances.")
    if not c.commitments_known:
        return replace(row, status="MISSING", rationale="Bid capacity subtracts the works you have in hand, and that is not in your papers.",
                       how_to_fix="Enter the value of works in hand in Company › Finances. Enter 0 if you have none.")
    a = max(vals.values())
    cap = a * t.contract_years * mult - (c.commitments or 0)
    share = _CAP_SHARE_RE.search(text)
    bar = t.estimated_inr * float(share.group(1)) / 100 if share else t.estimated_inr
    row.need, row.have = f"{fmt_inr(bar)} or more", fmt_inr(cap)
    row.read = [rx for rx in _M_RES] + [_CAP_WINDOW_RE] + ([up.group(0)] if up else []) + ([share.group(0)] if share else [])
    if any(window_years(m.group(0)) != win for m in _CAP_WINDOW_RE.finditer(text)):
        row.read.remove(_CAP_WINDOW_RE)
    row.rationale = (f"By the tender's formula: highest turnover {fmt_inr(a)} x {t.contract_years:g} years x {mult:g}, less works in hand "
                     f"{fmt_inr(c.commitments or 0)} = {fmt_inr(cap)}. The work is {fmt_inr(t.estimated_inr)}"
                     + (f", and the tender asks for {float(share.group(1)):g}% of it." if share else "."))
    if cap >= bar:
        return replace(row, status="COMPLIANT", evidence=_ev("finance", "Highest yearly turnover and works in hand in Company › Finances"))
    row.shortfall = _short(cap, bar, "bid capacity")
    missing = [y for y in span if y not in c.turnover]
    if missing:
        return replace(row, status="MISSING", rationale=row.rationale + " Some years are not added, and a higher year would raise this.",
                       how_to_fix="Add turnover for " + ", ".join(fy_label(y) for y in missing) + ".")
    return replace(row, status="NON_COMPLIANT", disqualifier=f"Bid capacity: {row.shortfall['text'][0].lower()}{row.shortfall['text'][1:]}",
                   how_to_fix="Capacity rises as works in hand finish. Update works in hand if some are already complete.")


# ── Similar work ─────────────────────────────────────────────────────

_QTY_RE = re.compile(r"\b\d[\d,.]*\s*(?:km|kms|kilomet\w+|mld|kld|kva|mva|kw|kwp|mw|sq\.?\s*m\w*|sqm|cum|cu\.?\s*m|mtr?s?|met(?:re|er)s?|tpd|tph|"
                     r"kl|lakh\s+lit\w+|stor(?:ey|ied|y)\w*|nos?\.?\s+of\s+beds|beds|kv)\b", re.I)
_AGG_RE = re.compile(r"\b(?:aggregate|cumulative|combined|together|sum\s+of|total(?:ling)?\s+(?:value|cost|amount))\b", re.I)
_SUBSTANTIAL_RE = re.compile(r"substantial\w*\s+complet\w+", re.I)
_SUB_RE = re.compile(r"sub\s*-?\s*contract\w*|sub\s*-?\s*let", re.I)
_SUB_NO_RE = re.compile(r"(?:not|never)\s+(?:be\s+)?(?:consider\w*|accept\w*|count\w*|eligible|qualify|valid|allowed)|no\s+sub|excluding\s+sub", re.I)
_SUB_YES_RE = re.compile(r"(?:shall|will|may|can|also|is|are)\s+(?:also\s+)?(?:be\s+)?(?:consider\w*|accept\w*|count\w*|eligible|acceptable)|"
                         r"approved\s+sub", re.I)
_GOVT_ONLY_RE = re.compile(r"\b(?:works?|contracts?|experience)\b[^;]{0,120}?\b(?:for|in|with|under|of|from)\s+(?:any\s+)?(?:the\s+)?(?:central|state|"
                           r"govt|government|psu|public\s+sector|semi\s*-?\s*gov)", re.I)
_PRIVATE_NO_RE = re.compile(r"\b(?:not|never|no|non|neither|nor|excluding|except|other\s+than|exclud\w*|disregard\w*|ignor\w*|reject\w*|inadmissible|unacceptable|ineligible)\b", re.I)
_PRIVATE_OK_RE = re.compile(r"\bprivate\b[^.;]{0,80}?\b(?:tds|26\s*as|consider|accept|also)", re.I)
_GOVT_CLIENT_RE = re.compile(r"\b(?:pwd|cpwd|nhai|mes|railways?|municipal\w*|corporation|nigam|board|department|dept|govt|government|authority|"
                             r"parishad|panchayat|palika|ministry|zila|zilla|council|mandal|vibhag|psu|ntpc|ongc|bhel|iocl|sail|water\s+resources|"
                             r"p\.w\.d|pmc|bmc|nmc|mcd|dda|jal|irrigation|university|police|smart\s+city|discom)\b", re.I)


# "ending previous day of last date of submission of tender"
_ENDS_AT_BID_RE = re.compile(r"\b(?:ending|ended|as\s+on|upto|up\s+to|till|reckoned\s+from|prior\s+to|before)\s+(?:on\s+)?(?:the\s+)?(?P<before>(?:previous\s+day|day\s+(?:before|prior\s+to|preceding))\s+(?:of\s+|to\s+)?(?:the\s+)?)?"
                             r"(?:original\s+)?(?:last\s+|closing\s+|due\s+)?(?:date|day)\s+(?:of|for)\s+(?:the\s+)?(?:(?:bid|tender|offer)s?\s+)?(?:submission|receipt|closing|opening)(?:\s+of\s+(?:the\s+)?(?:bid|tender|offer)s?)?", re.I)
_ENDS_LAST_MONTH_RE = re.compile(r"\b(?:ending|ended|upto|up\s+to|till)\s+(?:on\s+)?(?:the\s+)?last\s+day\s+of\s+(?:the\s+)?month\s+(?:immediately\s+)?(?:previous|preceding|prior)\s+(?:to\s+)?(?:the\s+)?(?:one\s+|month\s+)?"
                                 r"(?:in\s+which\s+)?(?:the\s+)?(?:(?:bids?|tenders?|applications?|offers?)\s+(?:is|are|were|was|has\s+been|have\s+been)\s+invited|(?:of\s+)?(?:invitation|publication)(?:\s+of\s+(?:the\s+)?(?:bids?|tenders?|nit))?)", re.I)


def _windows(text: str, ctx: Context, years: int) -> list[tuple[date, date]]:
    """
    The look-back period(s) to test. The period ends on the date the clause gives, or on the last day of the month
    before bids are invited. When the invitation date is unknown the period is tested for a tender invited in the
    closing month and up to three months earlier: a work must fall in both to count.
    """
    m = re.search(r"\bending\b[^.;]{0,60}", text, re.I)
    dates = find_dates(m.group(0)) if m else []
    if not dates and ctx.tender.bid_date and (day := _ENDS_AT_BID_RE.search(text)):
        end = ctx.tender.bid_date - timedelta(days=1 if day.group("before") else 0)
        return [(date(end.year - years, end.month, min(end.day, 28)) + timedelta(days=1), end)]
    if dates:
        end = dates[0].date()
        start = date(end.year - years, end.month, min(end.day, 28)) + timedelta(days=1)
        return [(start, end)]
    if ctx.tender.bid_date is None:
        return []
    if ctx.tender.invited_on and ctx.tender.invited_on <= ctx.tender.bid_date and re.search(r"\binvit", text, re.I):
        return [rules._window(ctx.tender.invited_on, years)]
    return [rules._window(ctx.tender.bid_date, years), rules._window(ctx.tender.bid_date - timedelta(days=92), years)]


# A clause that names one of these wants that very thing, not only the same broad kind of work.
_SPECIAL = tuple(re.compile(p, re.I) for p in (
    r"\bpqc\b|pavement\s+quality", r"pre\s*-?\s*stress\w*|\bpsc\b", r"\bpil(?:e|es|ing)\b", r"\btunnel\w*", r"\bhdd\b|horizontal\s+direction\w*|trench\s*less",
    r"micro\s*-?\s*tunnel\w*", r"\bscada\b", r"\bsteel\s+(?:structure|bridge|girder)", r"pre\s*-?\s*(?:cast|engineered)|\bpeb\b", r"\bdi\s+pipe|ductile", r"\bbitumin\w*|\basphalt\w*|\bdbm\b",
    r"\bmulti\s*-?\s*stor\w+", r"\b(?:operation|o\s*&\s*m)\b", r"\bepc\b|turn\s*-?\s*key", r"\bgas\s+insulated|\bgis\b", r"\bmodular\s+(?:ot|operation)"))


def _missing_special(clause: str, work_name: str) -> str | None:
    for rx in _SPECIAL:
        m = rx.search(clause)
        if m and not rx.search(work_name):
            return m.group(0)
    return None


@dataclass
class _Counted:
    work: CompanyWork
    sure: int | None        # value that certainly counts; None when something is open
    possible: int           # value if every open point goes the company's way
    why: list[str]


def _count_work(w: CompanyWork, text: str, spec: Any, windows: list[tuple[date, date]], need: work_nature.Nature,
                ctx: Context, sub_rule: str) -> _Counted | None:
    """None when the work can never count (still running, or outside a period the clause itself states)."""
    why: list[str] = []
    if w.status == "ongoing":
        return None
    if w.status == "substantial" and not _SUBSTANTIAL_RE.search(text):
        why.append("it is substantially complete, not complete")
    value = full = float(w.value_inr)
    if w.role == "jv":
        if w.share_pct and 0 < w.share_pct <= 100:
            value = full * w.share_pct / 100
        else:
            why.append("it was done in a joint venture and your share is not entered")
    elif w.role == "subcontract":
        if sub_rule == "no":
            return None
        if sub_rule != "yes":
            why.append("it was done as a subcontractor and the tender does not say if that counts")
    if w.latest is None:
        why.append("its completion date is not entered")
    elif not windows:
        why.append("the closing date was not found, so the period cannot be checked")
    else:
        inside = [s <= d <= e for s, e in windows for d in (w.earliest, w.latest)]
        if not any(inside) and not any(w.earliest < s and w.latest > e for s, e in windows):
            if spec.window_stated:
                return None
            why.append(f"it was completed more than {spec.window_years} years ago")
        elif not all(inside):
            why.append("its completion is close to the edge of the period; add the exact date")
    similar, reason = work_nature.compare(w.name, w.category, need)
    if not similar and not w.hypothetical:
        why.append(reason)
    elif not w.hypothetical and (word := _missing_special(text, w.name)):
        why.append(f"the clause asks for “{word}” and the name of this work does not show it")
    private = " ; ".join(s for s in sentences(text) if re.search(r"\bprivate\b", s, re.I))
    refused = bool(private) and bool(_PRIVATE_NO_RE.search(private))
    if not w.hypothetical and not _GOVT_CLIENT_RE.search(w.client or ""):
        if refused or (_GOVT_ONLY_RE.search(text) and not _PRIVATE_OK_RE.search(text)):
            why.append("the clause counts government work and the client does not look like a government body")
        elif private:
            why.append("the clause sets terms for private works, such as tax papers, and the client does not look like a government body")
    sure, possible = value, full
    if w.latest and ctx.tender.bid_date:
        if spec.escalation_stated:
            sure = rules.escalate(int(value), w.latest, ctx.tender.bid_date, spec.escalation_pct, spec.escalation_kind)
        possible = rules.escalate(int(full), w.earliest or w.latest, ctx.tender.bid_date, spec.escalation_pct, spec.escalation_kind)
    return _Counted(w, None if why else int(round(sure)), int(round(max(possible, full))), why)


_AND_RE = r"\b(?:and(?!\s*/\s*or)|as\s+well\s+as|plus|along\s+with|together\s+with|in\s+addition\s+to|besides|coupled\s+with|both)\b|&"
_OR_RE = re.compile(r"\bor\b|/|\beither\b|\bany\s+(?:one\s+)?of\b|\bone\s+of\s+the\b|\balternativ", re.I)


def _joined(text: str, spec: Any) -> bool:
    """The clause wants every listed option, or may want it: "one work of 80% AND at least two works of 40%"."""
    if spec.assumed or len(spec.options) < 2:
        return False
    if re.search(rf"(?:{_AND_RE})[\s,]*(?:\(?[ivxa-d\d]{{1,3}}\)\s*)?(?:[a-z]+\s+){{0,6}}?(?:one|two|three|four|single|[1-4])\b(?!\s*\)?\s*(?:of\s+the|years?|months?))", text, re.I):
        return True
    # The usual ladder (three smaller, two middling, one large) is a choice even when the word "or" is missing.
    ladder = sorted(spec.options, key=lambda o: o.count)
    bars = [o.threshold(spec.base_inr) for o in ladder]
    return not _OR_RE.search(text) and not (len({o.count for o in ladder}) == len(ladder) and bars == sorted(bars, reverse=True))


def _every_option(values: list[tuple[CompanyWork, int]], spec: Any, strict: int) -> list[list[tuple[CompanyWork, int]]]:
    """The works that cover each option, no work used twice; an empty list for an option that is not covered."""
    left, out = sorted(values, key=lambda v: -v[1]), []
    for o in sorted(spec.options, key=lambda o: -o.threshold(spec.base_inr)):
        bar = o.threshold(spec.base_inr) + strict
        ok = [v for v in left if v[1] >= bar][:o.count] if bar > strict else []
        out.append(ok if len(ok) == o.count else [])
        left = [v for v in left if not any(v is x for x in ok)]
    return out


_GENERIC = {"road": "road roads", "bridge": "bridge bridges", "building": "building buildings", "water_supply": "water supply", "sewerage": "sewer sewerage drainage",
            "irrigation": "irrigation", "electrical": "electrical electrification electric", "solar": "solar", "railway": "railway track", "hvac_mechanical": "", "it": "",
            "facility_services": "", "horticulture": "horticulture", "supply": "supply supplies supplied", "consultancy": "consultancy", "transport": "transport transportation", "civil": ""}
_SIMILAR_WORDS = {"construction"}
_KIND_WORDS = "|".join(sorted({x for v in _GENERIC.values() for x in v.split()} | {"civil", "highway", "highways", "culvert", "culverts", "flyover", "flyovers"}, key=len, reverse=True))
_ANY_KIND_RE = re.compile(rf"\b(?:{_KIND_WORDS})\b(?:\s+works?)?(?:\s*(?:,|/|\bor\b|,\s*or\b)\s*(?:{_KIND_WORDS})\b(?:\s+works?)?)+(?!\s*(?:,\s*)?(?:and\b|&))", re.I)
_GOVT_WORDS_RE = re.compile(r"\b(?:for|in|with|under|of|from|by)\s+(?:any\s+)?(?:the\s+)?(?:(?:central|state|semi|local|public|sector|govt|government|governments|psus?|undertakings?|autonomous|departments?|bod(?:y|ies)|"
                            r"organi[sz]ations?)\b[\s,./&-]*(?:(?:or|and)\s+)?(?!of\b)){1,14}", re.I)
_BARE_COUNT_RE = re.compile(r"\b(?:one|two|three|four|five|1|2|3|4|5)\b", re.I)


def _name_words(w: CompanyWork) -> set[str]:
    """What the name and the kind of a work show about it."""
    kinds = work_nature.nature_of(w.name).kinds or work_nature.nature_of(w.category).kinds
    if w.hypothetical:
        return {x for v in _GENERIC.values() for x in v.split()} | {"civil"}
    words = {x.lower() for x in re.findall(r"[a-z]{2,}|[ऀ-ॣ]{2,}", w.name, re.I)}
    words |= {x for k in kinds for x in _GENERIC.get(k, "").split()}
    if kinds & work_nature.CIVIL:
        words.add("civil")
    return {residue.singular(x) for x in words} | words


def _definition_left(text: str, words: set[str]) -> list[str]:
    """What a definition of similar work asks for that the matched works do not show. One item of an "or" list is enough."""
    # The object of the definition only: what follows the first full stop is another sentence.
    first = re.sub(r"\b(?:any|all)\s+(?:(?:type|kind)s?\s+of\s+)?(?=\w+\s+works?\b)", "", (sentences(text) or [text])[0], flags=re.I)
    parts = re.split(r"\b(?:including|along\s+with|together\s+with|with|having)\b", first, maxsplit=1, flags=re.I)
    head = parts[0]
    left = lambda s: residue.leftover(s, ["similar_work"], words=words | _SIMILAR_WORDS)  # noqa: E731
    items = [i for i in re.split(r",|/|\bor\b|\band/or\b", head, flags=re.I) if i.strip()]
    if len(items) > 1:
        items = [j for i in items for j in re.split(r"\band\b|&", i, flags=re.I) if j.strip()]
    shown = {residue.singular(x) for x in words}
    out = [] if any(not left(i) and any(residue.singular(x) in shown for x in re.findall(r"[a-zऀ-ॣ]{2,}", i.lower())) for i in items) else (left(head) or [squash(head)[:120]])
    if len(parts) > 1:
        out += residue.leftover(first[len(head):], ["similar_work"], words=words | _SIMILAR_WORDS)
    return out


# "Works of similar nature shall be understood as ...": a definition in other words than the usual "similar work means".
_DEFINES_RE = re.compile(r"\bsimilar\b[^.;]{0,50}?\b(?:means?|meant|mean|defin\w*|denot\w*|refers?|includes?|compris\w*|constru\w*(?!ction)|impl(?:y|ies)|signif\w*|understood|interpret\w*|covers?|consists?|"
                         r"are\s+those|i\.?\s?e|viz|shall\s+be\s+(?:taken|treated|deemed|considered\s+(?:as|to))|only\s+those)\b", re.I)


def _answered(row: Evaluation, solo: str, own: str, texts: list[str], spec: Any, sub_text: list[str], works: list[CompanyWork]) -> None:
    """Tell the leftover check what the matched works answer, and add what a definition elsewhere in the tender still asks."""
    row.words, row.unread = set.intersection(*(_name_words(w) for w in works)) if works else set(), []
    row.read = [_ENDS_AT_BID_RE, _ENDS_LAST_MONTH_RE, re.compile(r"\bending\s+(?:on\s+)?(?:the\s+)?\d{1,2}[./-]\d{1,2}[./-]20\d\d", re.I), _ANY_KIND_RE if any(
        x in row.words for m in _ANY_KIND_RE.finditer(solo) for x in re.findall(r"[a-z]+", m.group(0).lower()) if x not in ("work", "works", "or")) else ""]
    for m in _PERIOD_RE.finditer(solo):
        if window_years(m.group(0)) == spec.window_years:
            row.read.append(m.group(0))
    for s in sentences(own):
        if rules._ESC_RE.search(s) and spec.escalation_stated:
            row.read.append(s)
        elif re.search(r"\bprivate\b", s, re.I) and not _BARE_COUNT_RE.search(s):
            row.read.append(s)              # a government client answers any term for private works
        elif s in sub_text and all(w.role not in ("subcontract", "jv") for w in works) and not _BARE_COUNT_RE.search(s):
            row.read.append(s)
    if all(_GOVT_CLIENT_RE.search(w.client or "") for w in works):
        row.read.append(_GOVT_WORDS_RE)
    # The counts that carry a figure were tested. A further count without one ("and one flyover work") was not.
    counted, bare = rules.count_phrases(solo)
    row.read += [re.compile(rf"\b0?(?:{'|'.join(re.escape(c) for c in counted)})(?![\w.])(?!\s+of\s+the\b)(?:\s*\(\s*\w+\s*\))?", re.I)] if counted and not bare else []
    row.unread += bare
    row.read.append(rules._RULE_RE)
    if not works:       # a definition only narrows what counts, so it cannot undo a failure
        row.read += [s for s in sentences(own) if work_nature.similar_work_definition(s) and not rules.find_amounts(s)]
        return
    definitions = []
    for t in texts:
        for s in sentences(t):
            d = work_nature.similar_work_definition(s)
            if d and s in own and (rules.find_amounts(d) or re.search(r"\d\s*%", d)):
                continue        # "Similar work: 1 x 80% ..." states the figures; the whole sentence is checked as a clause
            if d:
                definitions.append(d)
                if s in own:
                    row.read.append(d)
            elif s not in own and _DEFINES_RE.search(s) and not rules.find_amounts(s) and not re.search(r"\d\s*%", s):
                row.unread += residue.leftover(s, ["similar_work"], words=row.words | _SIMILAR_WORDS)
    for d in dict.fromkeys(definitions):
        row.unread += _definition_left(d, row.words)
        row.read.append(re.compile(r"\bsimilar\s+(?:nature\s+(?:of\s+)?)?(?:completed\s+)?works?\b[^.;]{0,40}?\b(?:means?|shall\s+mean|(?:is|are)\s+defined\s+as|refers?\s+to|includes?|:)", re.I))
    row.words |= _SIMILAR_WORDS


def _similar_work(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    own = " ; ".join(s for s in sentences(text) if not re.search(r"turn\s*-?\s*over|net\s*-?\s*worth|solvency", s, re.I)) or text
    solo = " ; ".join(s for s in sentences(own) if not _JV_SENT_RE.search(s)) or own
    pseudo = SimpleNamespace(title="", exact_snippet=solo, numeric_value=getattr(req, "numeric_value", None) if primary else None,
                             unit=getattr(req, "unit", None))
    spec = rules.similar_work_spec_from_requirement(pseudo, estimated_inr=ctx.tender.estimated_inr, authority=ctx.tender.authority)
    texts = ctx.texts()
    definitions = [d for t in texts if (d := work_nature.similar_work_definition(t))]
    need = work_nature.required_nature(solo, definitions, ctx.tender.title, ctx.tender.scope)
    row = Evaluation("NEEDS_REVIEW", "similar_work", confirmable=True)
    if spec is not None and not spec.assumed:
        row.need = "; or ".join(f"{o.count} work{'s' if o.count > 1 else ''} of {fmt_inr(o.threshold(spec.base_inr))}"
                                f"{' each' if o.count > 1 else ''}" for o in sorted(spec.options, key=lambda o: o.count)
                                if o.threshold(spec.base_inr))
    if not ctx.company.works:
        return replace(row, status="MISSING", confirmable=False, rationale="No completed works are in your papers.",
                       how_to_fix="Add your completed works in Company › Completed works.")
    if spec is None:
        return replace(row, clause_unclear=True, how_to_fix="Read the clause and compare it with your completed works.",
                       rationale="The clause gives no value we could use, and the estimated cost was not found.")
    sub_text = [s for t in [own, *texts] for s in sentences(t) if _SUB_RE.search(s) and re.search(r"experience|work", s, re.I)]
    sub_rule = "no" if any(_SUB_NO_RE.search(s) for s in sub_text) else "yes" if any(_SUB_YES_RE.search(s) for s in sub_text) else "?"
    windows = _windows(solo, ctx, spec.window_years)
    _answered(row, solo, own, texts, spec, sub_text, [])
    counted = [k for w in ctx.company.works if (k := _count_work(w, solo, spec, windows, need, ctx, sub_rule))]
    joined = _joined(solo, spec)
    strict = 1 if re.search(r"\b(?:more\s+than|exceeding)\b", solo, re.I) and not re.search(r"not\s+less|at\s*least|minimum|or\s+more", solo, re.I) else 0

    def meets(values: list[tuple[CompanyWork, int]], low: bool):
        for o in sorted(spec.options, key=lambda o: o.count):
            bar = o.low_threshold(spec.base_inr) if low else o.threshold(spec.base_inr) + strict
            ok = sorted((v for v in values if v[1] >= bar), key=lambda v: -v[1])
            if bar > strict and len(ok) >= o.count:
                return o, ok[:o.count]
        return None, []

    sure = [(k.work, k.sure) for k in counted if k.sure is not None]
    maybe = [(k.work, k.possible) for k in counted]
    best = max(sure, key=lambda v: v[1], default=None) or max(maybe, key=lambda v: v[1], default=None)
    row.have = f"Best: {fmt_inr(best[1] if sure else best[0].value_inr)}" if best else "No work in the period"
    rule_text = row.need or "the usual rule"
    period = f"completed in the last {spec.window_years} years"

    if spec.assumed:
        opt, _ = meets(maybe, True)
        has_figures = bool(rules.find_amounts(solo) or re.search(r"\d\s*%", solo))
        first = ("The clause has figures we could not match to a number of works." if has_figures
                 else "The clause does not state a value.")
        usual = "; or ".join(f"{o.count} of {fmt_inr(o.threshold(spec.base_inr))}" for o in sorted(spec.options, key=lambda o: o.count))
        return replace(row, need="See clause", clause_unclear=True, how_to_fix="Read the clause for the value it needs, or ask in the pre-bid meeting.",
                       rationale=f"{first} The usual rule (assumed, not from this tender) is {usual}. By that rule you would "
                                 f"{'have enough' if opt else 'fall short'}.")
    unresolved = [o for o in spec.options if not o.threshold(spec.base_inr)]
    opt, matched = meets(sure, False)
    if joined and spec.options:
        opt = None
        each = _every_option(sure, spec, strict)
        if not all(each):
            return replace(row, clause_unclear=True, how_to_fix="Read the clause and check that you have every work it asks for.",
                           rationale=f"The clause seems to ask for all of these together, not any one: {rule_text.replace('; or ', '; and ')}. "
                                     "Your listed works do not clearly cover all of them.")
        opt, matched = max(spec.options, key=lambda o: o.count), [w for ws in each for w in ws]
    if opt:
        row.rationale = f"The tender asks for {rule_text}, {period}. You have {opt.count}."
        row.evidence = [{"kind": "work", "label": f"{w.name} ({fmt_inr(w.value_inr)}, completed {w.latest:%Y})"[:200]} for w, _ in matched]
        _answered(row, solo, own, texts, spec, sub_text, [w for w, _ in matched])
        extra = _QTY_RE.search(solo)
        if extra or _AGG_RE.search(solo):
            what = f"a size ({extra.group(0)})" if extra else "a combined value"
            return replace(row, evidence=[], rationale=row.rationale + f" The clause also mentions {what}, which your papers do not show.",
                           how_to_fix="Check the size or quantity on your completion certificate against the clause.")
        return replace(row, status="COMPLIANT", confirmable=False)

    opt, matched = meets(maybe, True)
    if opt or unresolved:
        reasons = []
        for k in counted:
            if any(k.work is w for w, _ in matched):
                reasons += [f"“{k.work.name}”: {r}" for r in k.why]
        if not reasons and opt:
            if not spec.escalation_stated and not meets([(w, int(w.value_inr)) for w, _ in maybe], False)[0]:
                reasons.append(f"it is enough only if old work values are raised to today's prices ({spec.escalation_pct:g}% a year), "
                               "and this clause does not say so")
            else:
                reasons.append("the clause gives more than one figure, or your work is right at the limit")
        fix = "Open the clause and your completion certificate, then confirm."
        if any("date" in r for r in reasons):
            fix = "Add the exact completion date in Company › Completed works."
        elif any("share" in r for r in reasons):
            fix = "Add your share in the joint venture in Company › Completed works."
        return replace(row, how_to_fix=fix, clause_unclear=not any("not entered" in r or "exact date" in r for r in reasons),
                       rationale=f"The tender asks for {rule_text}, {period}. You may meet it, but " + "; ".join(reasons[:3] or ["part of the clause could not be read"]) + ".")
    gaps = []
    for o in spec.options:
        bar = o.threshold(spec.base_inr) + strict
        gaps.append((o.count - sum(1 for _, v in sure if v >= bar), bar, o))
    short, bar, o = min(gaps, key=lambda g: (g[0], g[1]))
    # The works that fall under the bar: name the best of them, so the size of the gap is plain.
    under = max((v for _, v in (sure or maybe) if v < bar), default=0)
    more = f"{short} more work{'s' if short > 1 else ''}" if short < o.count else f"{short} work{'s' if short > 1 else ''}"
    txt = f"{more} of {fmt_inr(bar)} or above needed" + (f"; your best below that is {fmt_inr(under)}" if under and short < o.count else
                                                          f"; your best is {fmt_inr(under)}" if under else "")
    return replace(row, status="NON_COMPLIANT", confirmable=False, disqualifier=f"Similar work: {txt}",
                   shortfall={"text": txt[0].upper() + txt[1:], "amount_inr": int(bar - under) if under and short == 1 else None, "works_needed": short,
                              "work_value_inr": int(bar)},
                   rationale=f"The tender asks for {rule_text}, {period}. {txt[0].upper() + txt[1:]}.",
                   how_to_fix="If you have finished a larger work that is not listed, add it. Otherwise a joint venture partner with that work is the "
                              "usual route, if this tender allows one.")


# ── Registrations and certificates ───────────────────────────────────

_IF_APPLICABLE_RE = re.compile(r"\bif\s+(?:applicable|any|claim\w*|registered)|\bwherever\s+applicable|\bfor\s+(?:claiming|availing)|"
                               r"\bin\s+case\s+(?:of\s+)?(?:mse|claim)", re.I)
# Conditions that a certificate alone does not prove, often tucked into the same sentence.
_LEFTOVER = tuple((re.compile(p, re.I), label) for p, label in (
    (r"\b(?:must|shall|should)\s+be\s+(?:an?\s+|the\s+)?(?:\w+\s+){0,2}?(?:manufacturer|oem|dealer|distributor)|\bmanufacturer\s+of\b", "being a manufacturer or dealer"),
    (r"\bincome\s*-?\s*tax\s+returns?|\bitrs?\b", "income tax returns"),
    (r"\breturns?\s+(?:for|of)\b|\bchallans?\b|\bno\s+dues?\b|\bclearance\s+certificate", "returns, challans or a clearance certificate"),
    (r"\b(?:for|since)\s+(?:at\s*least\s+|the\s+last\s+|a\s+minimum\s+(?:period\s+)?of\s+|last\s+|minimum\s+)?(?:\d{1,2}|three|five|two|seven|ten)\s*(?:\(\s*\w+\s*\)\s*)?years?|"
     r"\b(?:\d{1,2}|three|five|two|seven|ten)\s+years?\s+(?:old|of\s+existence|in\s+(?:business|operation))", "a number of years"),
    (r"\bfor\s+(?:\w+\s+){0,3}?testing\b|\bscope\b", "a particular scope"),
    (r"\bbalance\s+sheets?\b|\bbank\s+(?:details|statement)|\bcancelled\s+cheque", "other financial papers"),
    (r"\bin\s+the\s+name\s+of\b|\bfull\s*-?\s*time\b", "who holds it"),
))
_DOC_KINDS = {"gst_cert": ("gst",), "pan_card": ("pan",), "msme_udyam": ("udyam",), "epf_esic": ("epf", "esic", "labour"),
              "incorporation_cert": ("incorporation", "partnership"), "iso_cert": ("iso",),
              "contractor_license": ("contractor", "electrical")}


def _credentials(req: Any, text: str, ctx: Context, primary: bool, kind: str) -> Evaluation:
    groups = creds.parse(text)
    row = Evaluation("NEEDS_REVIEW", kind, need=" and ".join(" or ".join(dict.fromkeys(c.label for c in g)) for g in groups)[:240] or None,
                     read=creds.understood(text))
    if not groups:
        return replace(row, confirmable=True, clause_unclear=False,
                       rationale="This asks for a paper we do not check automatically.",
                       how_to_fix="Read the clause and confirm that you have this paper ready.")
    on = ctx.tender.bid_date
    ref = "the closing date"
    m = re.search(r"valid\w*[^.;]{0,80}", text, re.I)
    beyond = re.search(r"(\d{2,3})\s*days", m.group(0), re.I) if m else None
    asked = find_dates(m.group(0)) if m else []
    if asked:
        on, ref = asked[0].date(), "the date in the clause"
        row.read.append(re.compile(r"\bvalid(?:ity)?\b[^.;]{0,40}?20\d\d", re.I))
    elif beyond and on:
        on, ref = on + timedelta(days=int(beyond.group(1))), f"{beyond.group(1)} days after closing"
        row.read.append(re.compile(r"\bvalid(?:ity)?\s+(?:for|up\s*to|till)?\s*(?:at\s*least\s+|a\s+(?:minimum\s+)?period\s+of\s+)?\d{2,3}\s*days\s+(?:from|after|beyond)\s+(?:the\s+)?(?:last\s+|closing\s+|due\s+)?date"
                                   r"(?:\s+of\s+(?:bid\s+|tender\s+)?(?:submission|opening|closing|receipt))?", re.I))
    # "valid throughout the contract": the leftover check asks about it when the certificate itself does not run long enough to notice here.
    long_term = bool(m and re.search(r"bid\s+validity|contract|completion|currency|entire|throughout|execution|duration", m.group(0), re.I))
    worst, haves, whys, fixes, evidence, dq = "COMPLIANT", [], [], [], [], None
    for g in groups:
        label = " or ".join(dict.fromkeys(c.label for c in g))
        got = creds.match(g, ctx.company.held, on)
        if got.result == "held" and long_term and got.held.valid_until and on and got.held.valid_until < on + timedelta(days=365):
            got = creds.Match("unsure", got.held, f"“{got.held.name}” is valid till {got.held.valid_until:%d %b %Y} and the clause wants it valid for a longer period")
        if got.result == "held":
            till = f", valid till {got.held.valid_until:%d %b %Y}" if got.held.valid_until else ""
            haves.append(got.held.name)
            evidence.append({"kind": "certificate" if till else "registration", "label": f"{got.held.name}{till}"[:200]})
            st = "COMPLIANT"
        elif got.result == "absent":
            if all(c.kind in ("udyam", "startup", "nsic") for c in g) and _IF_APPLICABLE_RE.search(text):
                st = "NOT_APPLICABLE"
                whys.append(f"{label} is needed only to claim a benefit.")
            elif any(c.kind in _DOC_KINDS.get(d, ()) for d in ctx.company.doc_types for c in g):
                st = "NEEDS_REVIEW"
                whys.append(f"You uploaded a paper of this type, but {label} could not be read from it.")
                fixes.append("Open Company › Documents and add the details of this paper.")
            elif _IF_APPLICABLE_RE.search(text):
                st = "NEEDS_REVIEW"
                row.confirmable = True
                whys.append(f"{label} is asked only where it applies.")
                fixes.append("Check if it applies to you. If it does, add it to your papers.")
            else:
                st = "MISSING"
                whys.append(f"{label} is not in your papers.")
                fixes.append(f"Add {label} in Company › Documents.")
        elif got.result == "unsure":
            st = "NEEDS_REVIEW"
            row.confirmable = True
            haves.append(got.held.name)
            whys.append(f"{label}: {got.why}.")
            fixes.append("Add the missing detail in Company › Documents, or read the clause and confirm.")
        else:
            st = "NON_COMPLIANT"
            haves.append(got.held.name)
            whys.append(f"{label}: {got.why}.")
            dq = f"{label}: {got.why}"
            fixes.append(f"Renew it so that it is valid on {ref}." if got.result == "expired" else
                         "Check if a higher class or level is possible before the closing date.")
        if _SEVERITY[st] > _SEVERITY[worst]:
            worst = st
    if evidence and not whys:
        whys.append(f"You have {', '.join(haves)}." + (f" Valid on {ref} ({on:%d %b %Y})." if on and any(e["kind"] == "certificate" for e in evidence) else ""))
    rest = [label for rx, label in _LEFTOVER if rx.search(text)]
    if worst == "COMPLIANT" and rest:
        worst, row.confirmable = "NEEDS_REVIEW", True
        whys.append(f"The clause also mentions {' and '.join(rest[:2])}, which we did not check.")
        fixes.append("Read the clause. If the rest of it is also true for you, confirm it.")
    return replace(row, status=worst, have=", ".join(dict.fromkeys(haves))[:240] or None, rationale=" ".join(whys),
                   how_to_fix=" ".join(dict.fromkeys(fixes)) or None, evidence=evidence if worst == "COMPLIANT" else [],
                   disqualifier=dq, confirmable=row.confirmable and worst == "NEEDS_REVIEW")


# ── EMD, fee, relief ─────────────────────────────────────────────────

def emd_position(ctx: Context, about: str = "emd") -> dict:
    """{"outcome", "clause", "why"}: whether this company is spared the EMD (or the tender fee) in this tender."""
    c = ctx.company
    nit = rules.nit_mse_emd_relaxation(ctx.texts(), about)
    out = rules.mse_emd_outcome(ctx.tender.kind, c.msme_category, nit, c.msme_activity)
    clause = nit.snippet if nit else None
    if out == "unknown" and nit is not None and nit.value == "unclear" and c.msme_category in ("micro", "small"):
        return {"outcome": "unknown", "clause": clause, "why": f"The tender's line on relief for micro and small enterprises is partial or has its own conditions: “{clause[:200]}”"}
    if out == "exempt" and not c.udyam:
        return {"outcome": "unknown", "clause": clause, "why": "Your Udyam number is not in your papers."}
    if out == "exempt" and ctx.tender.kind in ("goods", "services") and c.msme_activity is None:
        return {"outcome": "unknown", "clause": clause,
                "why": "Traders do not get this exemption, and the main activity on your Udyam certificate is not in your papers."}
    why = {
        "exempt": "The tender exempts micro and small enterprises." if nit else
                  "Micro and small enterprises are exempt in goods and services tenders (Public Procurement Policy for MSEs).",
        "not_stated": "This is a works tender and we found no line that exempts micro and small enterprises. The government's MSE "
                      "purchase policy covers goods and services, not works.",
        "unknown": "Your Udyam certificate must show micro or small. The category is not in your papers.",
        "not_exempt": "The tender says MSEs are not exempt." if nit and nit.value == "no" and c.msme_category else
                      "Traders do not get the MSE exemption." if c.msme_activity == "trading" else
                      "Udyog Aadhaar numbers stopped being valid on 30 June 2022. Register on Udyam to claim MSE benefits." if c.udyam_old else
                      "Your company is not a micro or small enterprise in your papers.",
    }[out]
    return {"outcome": out, "clause": clause, "why": why}


def _emd(req: Any, text: str, ctx: Context, primary: bool, kind: str = "emd") -> Evaluation:
    amt = float((req_money(req) if primary else None) or (ctx.tender.emd_inr if kind == "emd" else ctx.tender.summary.get("tender_fee_inr")) or 0)
    name = KIND_LABEL[kind]
    row = Evaluation("COMPLIANT", kind, need=f"{fmt_inr(amt)} with the bid" if amt else f"{name} as stated in the tender")
    pos = emd_position(ctx, kind)
    if pos["outcome"] == "not_exempt":       # who else is spared does not matter to a company that pays
        row.read = [s for s in sentences(text) if re.search(rules._RELIEF, s, re.I) and (rules._MSE_RE.search(s) or re.search(r"\bstart\s*-?\s*ups?\b", s, re.I))]
    pay = f"Keep {fmt_inr(amt) if amt else f'the {name}'} ready before the closing date."
    if pos["outcome"] == "exempt":
        return replace(row, status="EXEMPTION_AVAILABLE", have="Exempt as a micro or small enterprise", rationale=pos["why"],
                       how_to_fix="Attach your Udyam certificate to claim it.", evidence=_ev("registration", f"Udyam {ctx.company.udyam}"))
    startup = rules.nit_mse_emd_relaxation(ctx.texts(), kind, re.compile(r"\bstart\s*-?\s*ups?\b", re.I)) if ctx.company.is_startup else None
    if startup is not None and startup.value == "yes":
        return replace(row, status="EXEMPTION_AVAILABLE", have="Exempt as a recognised startup", how_to_fix="Attach your DPIIT certificate to claim it.",
                       rationale="The tender exempts startups recognised by DPIIT.", evidence=_ev("registration", "DPIIT startup recognition"))
    if pos["outcome"] == "not_stated":
        return replace(row, status="NEEDS_REVIEW", have="Plan to pay it", rationale=pos["why"], confirmable=True, clause_unclear=True,
                       how_to_fix=f"{pay} You can ask in the pre-bid meeting whether MSEs are exempt.")
    if pos["outcome"] == "unknown":
        known = ctx.company.udyam and ctx.company.msme_category in ("micro", "small")
        return replace(row, status="NEEDS_REVIEW", have="May be exempt", rationale=pos["why"], confirmable=True, how_to_fix=(
            f"Read the clause to see what it gives you. If you are not sure, pay in full. {pay}" if known and pos["clause"] else
            "Add your Udyam number, category and main activity in Company › Details, or plan to pay."))
    return replace(row, have="To be paid", rationale=f"{pos['why'] if ctx.company.msme_category or ctx.company.udyam_old else ''} You will pay this with the bid. It does not "
                   "decide eligibility.".strip(), how_to_fix=pay)


_RELAX_RE = re.compile(r"\brelax\w*|\bexempt\w*", re.I)
_PRIOR_RE = re.compile(r"\bprior\s+(?:turnover|experience)|\bexperience\b|\bturnover\b", re.I)


def experience_relief(ctx: Context) -> str | None:
    """The tender's own line relaxing turnover / experience for MSEs or startups, when this company is one."""
    c = ctx.company
    for t in ctx.texts():
        for s in sentences(t):
            who = (c.is_mse and c.msme_activity != "trading" and rules._MSE_RE.search(s)) or (
                c.is_startup and re.search(r"\bstart\s*-?\s*ups?\b", s, re.I))
            if who and _RELAX_RE.search(s) and _PRIOR_RE.search(s) and not rules._denies(s) and not re.search(r"[:|\-–]\s*no\b", s, re.I):
                return s[:300]
    return None


# "Reserved", "only women entrepreneurs", "others are not eligible": such a line decides who may bid at all.
_SHUTS_OUT_RE = re.compile(r"(?<!\bbe )\breserved\s+(?:only\s+|exclusively\s+)?for\b|\brestricted\s+to\b|\bset\s+aside\b|\bearmarked\b|\bexclusiv\w*|\bmeant\s+(?:only\s+)?for\b|\blimited\s+to\b|\bopen\s+(?:only\s+)?to\b|"
                           r"\bonly\b[^.;]{0,120}\b(?:participat\w*|eligible|bid|quote|apply|allowed|permitted|considered)\b|\b(?:others?|other\s+\w+)\b[^.;]{0,60}\bnot\b", re.I)
_PORTION_RE = re.compile(r"\d\s*%|\bper\s*cent|\bportion\b|\bpart\s+of\b|\bquantity\b", re.I)


def reserved_for_mse(text: str) -> str | None:
    """The line that keeps this tender for micro and small enterprises. A reserved share of the quantity is not that."""
    for s in sentences(text):
        if (m := _RESERVED_RE.search(s)) and not _PORTION_RE.search(s) and not re.search(r"\bnot\b", m.group(0), re.I):
            return m.group(0)
    return None


def _relief(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    c = ctx.company
    row = Evaluation("NOT_APPLICABLE", "mse_relief", need="Optional benefit")
    if m := reserved_for_mse(text):
        row = replace(row, need="A micro or small enterprise", read=[m])
        if c.msme_category in ("micro", "small") and c.udyam and c.msme_activity not in ("trading",):
            return replace(row, status="COMPLIANT", have=f"{c.msme_category.title()} enterprise, Udyam {c.udyam}", evidence=_ev("registration", f"Udyam {c.udyam}"),
                           rationale="This tender is open only to micro and small enterprises, and your Udyam registration shows you are one.")
        return replace(row, status="NEEDS_REVIEW" if c.msme_category or c.udyam else "MISSING", confirmable=bool(c.msme_category or c.udyam),
                       rationale="This tender is open only to micro and small enterprises. Your papers do not show clearly that you are one.",
                       how_to_fix="Add your Udyam number, category and main activity in Company › Details. If you are not a micro or small enterprise, you cannot bid.")
    limits = [s for s in sentences(text) if _SHUTS_OUT_RE.search(s)]
    if limits:
        return replace(row, status="NEEDS_REVIEW", need="See clause", confirmable=True, rationale=f"This may limit who can bid: “{limits[0][:200]}”",
                       how_to_fix="Read the clause to see if your company may take part.")
    if not (c.is_mse or c.is_startup):
        return replace(row, rationale="This benefit is for micro and small enterprises or startups. It is not a condition to bid.")
    if any(rules._denies(s) for s in sentences(text)):
        return replace(row, rationale="The tender says this benefit does not apply.")
    if c.msme_activity == "trading" and not c.is_startup:
        return replace(row, rationale="Traders do not get this benefit. It is not a condition to bid.")
    return replace(row, status="PREFERENCE_AVAILABLE", have="You may claim this", rationale="The tender gives this benefit to companies like yours. "
                   "It is not a condition to bid.", how_to_fix="Attach your Udyam or DPIIT certificate to claim it.",
                   evidence=_ev("registration", f"Udyam {c.udyam}" if c.udyam else "MSE or startup status in Company › Details"))


# ── Rows only a person can settle ────────────────────────────────────

_ASK = {
    "oem_authorisation": ("This needs a letter from the manufacturer for this tender.", "Ask the manufacturer for an authorisation letter that names this tender."),
    "manpower": ("Your staff are not in your papers, so this cannot be checked.", "Compare the staff list in the clause with your team."),
    "equipment": ("Your machinery is not in your papers, so this cannot be checked.", "Compare the machinery list in the clause with what you own or can hire."),
    "local_content": ("Local content depends on the items you will supply.", "Work out your local content. Class I needs 50% or more and Class II needs 20% or more, unless the tender says otherwise."),
    "location": ("Offices are not checked automatically.", "Check if you have the office or service centre the clause asks for."),
    "declaration": ("Only you can declare this.", "Read what you will be declaring. Confirm if it is true for your company."),
    "other": ("We do not check this kind of condition automatically.", "Read the clause and confirm if you meet it."),
}


def _ask(kind: str, text: str, ctx: Context) -> Evaluation:
    why, fix = _ASK.get(kind, _ASK["other"])
    row = Evaluation("NEEDS_REVIEW", kind, need="See clause", rationale=why, how_to_fix=fix, confirmable=True)
    if kind == "location" and ctx.company.location:
        row.have = ctx.company.location[:120]
    return row


def _experience_years(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    m = _EXP_YEARS_RE.search(text)
    raw = next((g for g in m.groups() if g), "") if m else ""
    n = int(raw) if raw.isdigit() else WORD_NUM.get(raw.lower())
    row = Evaluation("NEEDS_REVIEW", "experience_years", need=f"{n} years of experience" if n else "See clause", confirmable=True,
                     how_to_fix="Check that your oldest work order or completion certificate covers this period.")
    dated = [w.earliest for w in ctx.company.works if w.earliest]
    if not (n and dated and ctx.tender.bid_date):
        return replace(row, rationale="Your papers do not show how long you have done this kind of work.")
    span = (ctx.tender.bid_date - min(dated)).days / 365.25
    return replace(row, have=f"Oldest listed work: {min(dated).year}",
                   rationale=f"Your oldest listed work is about {span:.0f} years old. " + ("That suggests you meet this; confirm that the work is of the kind "
                             "the clause asks for." if span >= n + 1 else "Older work, if you have it, is not listed."))


def _jv(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    return Evaluation("NOT_APPLICABLE", "jv_terms", need="Only for joint ventures", rationale="These terms apply only if you bid with a partner. "
                      "This check is for your company alone.")


_EVAL = {"turnover": _turnover, "profit": _profit, "solvency": _solvency, "bid_capacity": _bid_capacity, "similar_work": _similar_work,
         "emd": _emd, "tender_fee": lambda r, t, c, p: _emd(r, t, c, p, "tender_fee"), "mse_relief": _relief, "experience_years": _experience_years,
         "jv_terms": _jv,
         "net_worth": lambda r, t, c, p: _money_rule("net_worth", c.company.net_worth, t, r, c, primary=p,
                                                     missing="Add your net worth in Company › Finances, or upload the CA certificate.",
                                                     fix="Net worth is taken from audited accounts. A joint venture partner is the usual route, if this tender allows one."),
         "working_capital": lambda r, t, c, p: _money_rule("working_capital", c.company.working_capital, t, r, c, primary=p,
                                                           missing="Add your working capital in Company › Finances.",
                                                           fix="A bank credit line certificate can cover this if the clause allows it."),
         "certificate": lambda r, t, c, p: _credentials(r, t, c, p, "certificate"),
         "registration": lambda r, t, c, p: _credentials(r, t, c, p, "registration")}

# A quote often carries more conditions than its title ("Financial capacity": turnover AND net worth AND solvency).
_SECOND = (("turnover", re.compile(r"\bturn\s*-?\s*over\b", re.I)), ("net_worth", re.compile(r"\bnet\s*-?\s*worth\b", re.I)),
           ("solvency", re.compile(r"\bsolvency\b", re.I)), ("working_capital", re.compile(r"\bworking\s+capital\b", re.I)),
           ("bid_capacity", re.compile(r"\bbid(?:ding)?\s+capacity\b", re.I)),
           ("similar_work", re.compile(r"\bsimilar\s+(?:\w+\s+){0,3}?works?\b", re.I)),
           ("profit", re.compile(r"\bincurred\s+(?:any\s+)?loss|\bprofit[- ]making\b", re.I)),
           ("declaration", re.compile(_BLACKLIST, re.I)),
           ("experience_years", _EXP_YEARS_RE),
           ("equipment", re.compile(r"\b(?:own|possess|have)\b[^.;]{0,60}\b(?:plants?|machinery|equipment|excavators?|batching|pavers?)\b", re.I)),
           ("oem_authorisation", re.compile(r"\bmanufacturer['’]?s?\s+authori[sz]ation|\bmaf\b", re.I)))
_MUST_HOLD_RE = re.compile(r"\b(?:must|shall|should)\s+(?:also\s+)?(?:\w+\s+)?(?:have|hold|possess|be\s+(?:registered|enlisted|certified|licen[cs]ed))|\bvalid\b", re.I)
_WEAK_CREDS = ("udyam", "startup", "nsic", "gem", "dsc")


def _evaluate_kind(kind: str, req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    fn = _EVAL.get(kind)
    return fn(req, text, ctx, primary) if fn else _ask(kind, text, ctx)


def _secondary_kinds(primary: str, req: Any, ctx: Context) -> list[tuple[str, str]]:
    """Other conditions inside the quote that no other mandatory row already covers."""
    if primary in ("jv_terms", "mse_relief"):
        parts = [s for s in sentences(getattr(req, "exact_snippet", "")) if not _JV_SENT_RE.search(s)]
        if primary == "mse_relief" or not parts:
            return []
    else:
        parts = [s for s in sentences(getattr(req, "exact_snippet", "")) if not _JV_SENT_RE.search(s)]
    if primary == "bid_capacity":     # "A = maximum turnover in any one year" is part of the formula, not a condition
        parts = [s for s in parts if not re.search(r"\bturn\s*-?\s*over\b", s, re.I) or not re.search(r"\bA\s*(?:=|:|is)|\bmaximum\b|\bhighest\b", s)]
    covered = {classify(r) for r in ctx.requirements if r is not req and getattr(r, "is_mandatory", True)} | {primary}
    out = []
    for kind, rx in _SECOND:
        if kind in covered:
            continue
        hit = [s for s in parts if rx.search(s) and not (_RELAX_RE.search(s) and rules._MSE_RE.search(s))]
        if hit:
            out.append((kind, " ; ".join(hit)))
    if primary not in ("certificate", "registration"):
        for s in parts:
            if _MUST_HOLD_RE.search(s) and (named := [g for g in creds.parse(s) if g[0].kind not in _WEAK_CREDS]):
                if primary in ("turnover", "similar_work", "emd", "net_worth", "solvency", "profit"):
                    named = [g for g in named if g[0].kind not in ("gst", "pan", "tan")]
                if named and not any(r is not req and creds.parse(req_text(r)) == creds.parse(s) for r in ctx.requirements):
                    out.append(("certificate", s))
    return out


def _combine(rows: list[Evaluation]) -> Evaluation:
    first = rows[0]
    worst = max(rows, key=lambda r: _SEVERITY[r.status])
    if len(rows) == 1 or _SEVERITY[worst.status] <= 1 and all(r.status in ("COMPLIANT", "NOT_APPLICABLE") for r in rows) and len(
            [r for r in rows if r.status == "COMPLIANT"]) <= 1:
        return next((r for r in rows if r.status == "COMPLIANT"), first)
    lab = lambda r: KIND_LABEL.get(r.kind, "Other")  # noqa: E731
    join = lambda attr: "; ".join(f"{lab(r)}: {v}" for r in rows if (v := getattr(r, attr))) or None  # noqa: E731
    open_rows = [r for r in rows if r.status not in RESOLVED]
    return replace(first, status=worst.status, need=join("need"), have=join("have"), rationale=" ".join(f"{lab(r)}: {r.rationale}" for r in rows),
                   how_to_fix=" ".join(dict.fromkeys(r.how_to_fix for r in open_rows if r.how_to_fix)) or None,
                   shortfall=next((r.shortfall for r in sorted(rows, key=lambda r: -_SEVERITY[r.status]) if r.shortfall), None),
                   evidence=[e for r in rows for e in r.evidence] if not open_rows else [],
                   disqualifier="; ".join(r.disqualifier for r in rows if r.disqualifier) or None,
                   confirmable=worst.status == "NEEDS_REVIEW" and all(r.confirmable for r in open_rows),
                   clause_unclear=any(r.clause_unclear for r in rows))


# Kinds whose rule never looks at a rupee figure: a further figure beside them was not compared with anything.
_NO_FIGURE = {"profit", "certificate", "registration", "jv_terms", "mse_relief"}


def _leftover(text: str, rows: list[Evaluation], kinds: list[str]) -> list[str]:
    left = residue.leftover(text, kinds, read=[p for r in rows for p in r.read], words=set().union(*(r.words for r in rows)))
    left += [p for r in rows for p in r.unread]
    money = [k for k in kinds if k in residue.MONEY_KINDS]
    if money and _NO_FIGURE & set(kinds) and "similar_work" not in kinds:
        figures = {a for a in rules.find_amounts(text) if a >= 1000}
        if len(figures) > len(set(money)):
            left.append("a second amount in the clause")
    # The title is our own short name for the clause, so a piece found in both is quoted once.
    return [p for i, p in enumerate(left) if p.lower() not in (q.lower() for q in left[:i])]


def _whole_clause(row: Evaluation, text: str, rows: list[Evaluation], kinds: list[str]) -> Evaluation:
    """Met only when the whole clause was understood; failed only when nothing left over could change that."""
    if row.status not in (*RESOLVED, "NON_COMPLIANT"):
        return row
    left = _leftover(text, rows, kinds)
    if row.status == "NON_COMPLIANT":
        failed = [r for r in rows if r.status == "NON_COMPLIANT"]
        choice = len(failed) < len(rows) and _CHOICE_RE.search(text)
        if not choice and not any(residue.may_undo_failure(left, r.kind) for r in failed):
            return row
        quote = "; ".join(f"“{p[:120]}”" for p in left[:2]) or "“or”"
        return replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, clause_unclear=True, unread=left,
                       rationale=f"{row.rationale} But the clause also says {quote}, which may change this.",
                       how_to_fix="Read the clause to see if it gives you another way to meet it.")
    if not left:
        return row
    quote = "; ".join(f"“{p[:120]}”" for p in left[:3])
    done = "" if row.status == "NOT_APPLICABLE" else "The part we could check is met. "
    return replace(row, status="NEEDS_REVIEW", evidence=[], confirmable=True, unread=left,
                   rationale=f"{row.rationale} {done}The clause also says {quote}, which we did not check.".strip(),
                   how_to_fix="Read the clause. If the rest of it is also true for you, confirm it.")


# "turnover of Rs. 3 crore or net worth of Rs. 1 crore": one of the two may be enough.
_CHOICE_RE = re.compile(r"\bor\b(?!\s+(?:more|above|higher|equal|equivalent|its|part|any\s+other))|\beither\b|\balternativ", re.I)


def evaluate_with(req: Any, ctx: Context) -> Evaluation:
    kind = classify(req)
    text = req_text(req)
    rows = [_evaluate_kind(kind, req, text, ctx, True)]
    second = _secondary_kinds(kind, req, ctx)
    rows += [_evaluate_kind(k, req, t, ctx, False) for k, t in second]
    kinds = [kind, *(k for k, _ in second)]
    return _whole_clause(_combine(rows), text, rows, kinds + ["emd_relief"] * (kind in ("emd", "tender_fee")))


def evaluate(req: Any, ctx: Context, all_facts: CompanyProfile | None = None) -> Evaluation:
    """
    One requirement's verdict on confirmed facts. `all_facts` is the same company with its unconfirmed values included:
    when those would change a failing answer, the row asks for the confirmation instead of failing.
    """
    row = evaluate_with(req, ctx)
    if row.status in ("NON_COMPLIANT", "MISSING") and all_facts is not None:
        alt = evaluate_with(req, replace(ctx, company=all_facts))
        if _SEVERITY[alt.status] < _SEVERITY[row.status] or (alt.have and not row.have):
            row = replace(row, status="NEEDS_REVIEW", have="Confirm your details", shortfall=None, disqualifier=None, confirmable=False,
                          awaiting_confirmation=True, clause_unclear=False,
                          rationale="We read a value for this from your documents. Confirm it and we will use it here.",
                          how_to_fix="Open Company and confirm the details waiting there.")
    if row.status == "NON_COMPLIANT" and row.kind in ("turnover", "similar_work", "experience_years") and (line := experience_relief(ctx)):
        row = replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, clause_unclear=True,
                      rationale=row.rationale + f" But the tender relaxes this for companies like yours: “{line[:160]}”",
                      how_to_fix="Read how far the relaxation goes, and attach your Udyam or DPIIT certificate to claim it.")
    # A requirement whose quote was not found in the tender is not a basis for a verdict.
    if getattr(req, "citation_status", None) == "unverified" and row.status not in ("NOT_APPLICABLE", "NEEDS_REVIEW"):
        # A pass can be settled by reading the clause; a failure on doubtful text cannot be waved through.
        row = replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=row.status in RESOLVED, evidence=[],
                      how_to_fix="Open the tender and find this clause. " + (row.how_to_fix or ""),
                      rationale="The tender text quoted for this could not be found word for word in the document, so check the clause first. "
                                + row.rationale)
    row.citation = {"page": getattr(req, "page_number", None), "clause": getattr(req, "clause_ref", None),
                    "snippet": getattr(req, "exact_snippet", None), "status": getattr(req, "citation_status", None)}
    if row.disqualifier and not getattr(req, "is_mandatory", True):
        row.disqualifier = None
    return row
