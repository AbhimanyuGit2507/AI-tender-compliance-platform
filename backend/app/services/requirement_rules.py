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
from functools import lru_cache
from typing import Any, Callable

from app.services import clause_residue as residue
from app.services import clause_roles as roles
from app.services import clause_weight
from app.services import compliance_rules as rules
from app.services import credentials as creds
from app.services import clause_cases, clause_company, clause_repair, relief_fields, relief_sentences, work_client, work_nature, work_size
from app.services.clause_text import (
    FY_RE,
    TIMES_RE,
    WHOLE_COST_RE,
    WORD_NUM,
    YEARS_PRIOR_RE,
    Threshold,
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
from app.services.money_parse import bounded, header_scale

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
    group: str = "condition"    # or a paper to make with the bid, a term, a repeat (services/clause_terms.py)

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
                "awaiting_confirmation": self.awaiting_confirmation, "citation": self.citation, "group": self.group}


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
    # What was already looked up in the tender's text. Copies made with `replace` share it, so a clause read again in
    # another form does not read the whole tender again. Only answers that depend on the text and the key are kept here.
    memo: dict = field(default_factory=dict, repr=False, compare=False)

    def scan(self, key: Any, find: Callable[[str], list]) -> list:
        """What `find` picks from each text of the tender, in order. Each text is read once for a `key`."""
        seen = self.memo.setdefault(("scan", key), {})
        out = []
        for t in (req_text(r) for r in self.requirements):
            if t not in seen:
                seen[t] = find(t)
            out += seen[t]
        if ("scan", key, "passages") not in self.memo:
            self.memo["scan", key, "passages"] = [x for p in self.passages for x in find(p.text)]
        return out + self.memo["scan", key, "passages"]

    def emd_relief(self, about: str, who: re.Pattern | None = None) -> rules.Relaxation | None:
        texts = self.texts()
        key = ("emd", about, who, tuple(texts))
        if key not in self.memo:
            self.memo[key] = rules.nit_mse_emd_relaxation(texts, about, who) if who else rules.nit_mse_emd_relaxation(texts, about)
        return self.memo[key]

    def texts(self) -> list[str]:
        return [req_text(r) for r in self.requirements] + [p.text for p in self.passages]


# ── Classification ───────────────────────────────────────────────────

_BLACKLIST = (r"\bblack\s*-?\s*list\w*|\bdebar\w*|\bbanned\b|\bbankrupt\w*|\binsolven\w*|\bwinding\s+up\b|\blitigation\b|"
              r"\bconvict\w*|\babandon\w*|\bterminated\b")
_KINDS: tuple[tuple[str, re.Pattern], ...] = tuple((k, re.compile(p, re.I)) for k, p in (
    ("jv_terms", r"\bjoint\s*[-–]?\s*ventures?\b|\bconsorti(?:um|a)\b|\bjv\b"),
    ("local_content", r"\blocal\s+content\b|\bmake\s+in\s+india\b|\bclass\s*-?\s*(?:i|ii|1|2)\s+local\s+supplier|\bland\s+border\b"),
    ("oem_authorisation", r"\boem\b|\bmanufacturer['’]?s?\s+authori[sz]ation|\bmaf\b|\bauthori[sz]ed\s+(?:dealer|distributor|reseller)"),
    ("working_capital", r"\bworking\s+capital\b|\bcredit\s+(?:line|facilit\w+)\b|\bliquid\s+assets?\b"),
    ("profit", r"\bprofit(?:able|s|ability)?\b(?!\s*(?:and|&)\s*loss\s+(?:account|statement))|\bincurred\s+(?:any\s+)?loss|\bloss\s+in\b"),
    ("turnover", r"\bcontractual\s+payments?\b|\bannual\s*turn\s*-?\s*overs?\b"),
    ("declaration", _BLACKLIST),
))
_FEE_RE = re.compile(r"\btender\s+(?:document\s+|processing\s+)?fees?\b|\bcost\s+of\s+(?:the\s+)?(?:tender|bid)\s+document|\bprocessing\s+fees?\b", re.I)
_DECL_RE = re.compile(r"\baffidavit\b|\bundertaking\b|\bdeclaration\b|\bintegrity\s+pact\b|\bpower\s+of\s+attorney\b|"
                      r"\bself\s*-?\s*certif\w+|शपथ\s*पत्र|घोषणा", re.I)
_EXP_YEARS_RE = re.compile(rf"\b(\d{{1,2}}|{'|'.join(k for k in WORD_NUM if k.isascii())})\s*(?:\(\s*\w+\s*\)\s*)?\+?\s*(?:years?|yrs?)['’]?\s*(?:of\s+)?"
                           r"(?:\w+\s+){0,3}?experience|experience\s+(?:of\s+)?(?:at\s*least\s+|minimum\s+|not\s+less\s+than\s+)?"
                           rf"(\d{{1,2}}|{'|'.join(k for k in WORD_NUM if k.isascii())})\s*(?:\(\s*\w+\s*\)\s*)?(?:years?|yrs?)", re.I)
_LOCATION_RE = re.compile(r"\b(?:local|registered|branch|project|service|regional|zonal|head)\s+offices?\b|\bhead\s*quarters?\b|\boffice\s+(?:in|at|within)\b|\bdomicile\b|"
                          r"\bservice\s+cent(?:re|er)\b", re.I)
_RELIEF_TITLE_RE = re.compile(r"\b(?:mses?|msmes?|start\s*-?\s*ups?)\b.*\b(?:relax|exempt|prefer|benefit|reserv|purchase)|"
                              r"\b(?:relax|exempt|prefer|benefit)\w*.*\b(?:mses?|msmes?|start\s*-?\s*ups?)\b", re.I)
_MSE_WORDS = r"(?:mses?|msmes?|micro\s*(?:,|and|&|/)?\s*(?:and\s+)?small(?:\s*(?:,|and|&)?\s*medium)?(?:\s+(?:scale\s+)?(?:enterprises?|units?|industries))?)"
# A tender only micro and small enterprises may enter: a condition, not a benefit.
_RESERVED_RE = re.compile(rf"\b(?:tender|bid|procurement|participation|work|contract|nit|it)\b[^.;]{{0,40}}?\b(?:reserved|restricted|limited|open|set\s+aside|earmarked|meant)\b[^.;]{{0,40}}?\b{_MSE_WORDS}|"
                          rf"\bonly\s+(?:the\s+)?(?:registered\s+|eligible\s+)?{_MSE_WORDS}\b[^.;]{{0,60}}?\b(?:participate|eligible|bid|quote|apply|allowed|permitted)", re.I)
_SIMILAR_RE = re.compile(r"\bsimilar\b|\bcompleted\s+works?\b|समान\s+कार्य", re.I)
_HINDI_KINDS = (("turnover", "टर्न\\s*-?\\s*ओवर|वार्षिक कारोबार"), ("net_worth", "नेट वर्थ|शुद्ध संपत्ति"), ("solvency", "सॉल्वेंसी|सॉलवेंसी|साल्वेंसी|शोधन\\s*क्षमता|हैसियत प्रमाण|ऋणशोधन"),
                ("similar_work", "समान कार्य|कार्य अनुभव"), ("emd", "धरोहर राशि|बयाना"), ("registration", "पंजीयन|पंजीकृत|पंजीकरण"), ("profit", "हानि|घाटा"))
_FROM_ROUTE = {"personnel": "manpower"}


# "Contractors other than those registered in PWD", "(PWD/Non PWD)": this names the bidders, it asks for no paper.
_WHO_BIDS_RE = bounded(r"(?:/|,|\bor\b)?\s*[\"“”]?\s*\b(?:nse|bse)\b[\w\s/&]{0,20}?\b(?:en)?listed\s+compan(?:y|ies)[\"“”]?|\bother\s+than\s+(?:those\s+)?(?:registered|enlisted|empanelled)\s+(?:in|with|by|under)\s+(?:the\s+)?[\w. ]{2,30}?(?:,\s*[A-Z][\w ]{2,24}?)?(?=\s+(?:should|shall|must|who|having|are|may|can|will)\b)|\(\s*\w+\s*/\s*non\s*-?\s*\w+\s*\)", re.I)


def classify(req: Any) -> str:
    """The kind of rule that decides a requirement: from its title, then (when the title says nothing) its quote."""
    return _classify(getattr(req, "title", "") or "", getattr(req, "exact_snippet", "") or "", getattr(req, "category", "") or "")


@lru_cache(maxsize=4096)
def _classify(title: str, snippet: str, category: str) -> str:
    title, snippet = squash(title), squash(snippet)
    # "Joint ventures are not permitted. The firm must have an office in Odisha": the second sentence is the condition.
    parts = sentences(snippet)
    if _JV_SENT_RE.search(snippet) and not _JV_SENT_RE.search(title) and (own := [s for s in parts if not _JV_SENT_RE.search(s)]) and _JV_SENT_RE.search(parts[0]):
        snippet = " ".join(own)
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
        route = rules.route_requirement(SimpleNamespace(category=category, title=text))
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

_JV_SENT_RE = re.compile(r"\bjoint\s*[-–]?\s*venture|\bconsorti|\bjv\b|\blead\s+(?:partner|member)|\beach\s+partner", re.I)
_WORDS = {
    "turnover": r"turn\s*-?\s*over|टर्न\s*-?\s*ओवर|कारोबार", "net_worth": r"net\s*-?\s*worth|नेट वर्थ|शुद्ध संपत्ति", "solvency": r"solven|सॉल्वेंसी|सॉलवेंसी|साल्वेंसी|शोधन\s*क्षमता|हैसियत|ऋणशोधन",
    "working_capital": r"working\s+capital|credit\s+(?:line|facilit)|liquid\s+asset", "profit": r"profit|\bloss",
}


# "a company, firm or agency": names for the bidder, not a choice.
_BIDDER_NOUN = r"(?:compan(?:y|ies)|firms?|agenc(?:y|ies)|contractors?|bidders?|tenderers?|suppliers?|vendors?|societ(?:y|ies)|organi[sz]ations?|individuals?)"
_NOUN_OR_RE = re.compile(rf"\b{_BIDDER_NOUN}\s*(?:,\s*)?(?:/|\bor\b)\s*(?:an?\s+)?{_BIDDER_NOUN}\b", re.I)
_PL_PAPER_RE = re.compile(r"\bprofit\s*(?:&|and)\s*loss\s+(?:accounts?|statements?)", re.I)


# "Foreign companies bidding directly must show Rs. 25 crore": not for a company registered in India, which is what this check is for.
_FOREIGN_BIDDER_RE = re.compile(r"\b(?:foreign|overseas|international|global|non\s*-?\s*indian)\s+(?:\w+\s+)?(?:compan(?:y|ies)|bidders?|firms?|tenderers?|suppliers?|vendors?|entit(?:y|ies)|manufacturers?|oems?)\b", re.I)
_INDIAN_BIDDER_RE = re.compile(r"\b(?:indian|domestic|indigenous|local)\s+(?:\w+\s+)?(?:compan(?:y|ies)|bidders?|firms?|tenderers?|suppliers?|vendors?|entit(?:y|ies)|manufacturers?)\b", re.I)
# "For proprietorship firms the figure is Rs. 2 crore", "in case of new vendors Rs. 50 lakh"
_BIDDER_TYPE_RE = re.compile(r"\b(?:for|in\s+(?:the\s+)?case\s+of|from)\s+(?:an?\s+|the\s+|all\s+|any\s+)?(?:[\w/&-]+\s+){0,3}?(?:compan(?:y|ies)|bidders?|firms?|tenderers?|suppliers?|vendors?|contractors?|agenc(?:y|ies)|entit(?:y|ies)|manufacturers?|oems?|dealers?|traders?|proprietors?|individuals?|societies)\b", re.I)


def _for_others(s: str) -> bool:
    """The sentence sets a figure for foreign bidders alone."""
    return bool(_FOREIGN_BIDDER_RE.search(s)) and not _INDIAN_BIDDER_RE.search(s)


def _about(text: str, kind: str, papers_years: bool = False) -> str:
    """
    The sentences of a clause that are about `kind`, leaving out what only applies to a joint venture or a foreign bidder.
    `papers_years` reads the years named for the papers to be uploaded as the years of the condition.
    """
    parts = sentences(text)
    own = [s for s in parts if not _JV_SENT_RE.search(s)] or parts
    own = [s for s in own if not _for_others(s)] or own
    picked = [s for s in own if re.search(_WORDS[kind], s, re.I)]
    others = [rx for k, rx in _WORDS.items() if k != kind]
    foreign = lambda s: any(re.search(rx, _PL_PAPER_RE.sub(" ", s), re.I) for rx in others)  # noqa: E731
    if picked and not any(rules.find_amounts(s) or re.search(r"\d\s*%", s) for s in picked) and any(rules.find_amounts(s) for s in own):
        picked = [s for s in own if s in picked or not foreign(s)]      # the heading names it and the next sentence gives the figure
    if picked:      # "For Indian bidders the figure is Rs. 2 crore", beside the figure for somebody else
        picked += [s for s in own if s not in picked and rules.find_amounts(s) and not foreign(s) and (_INDIAN_BIDDER_RE.search(s) or _BIDDER_TYPE_RE.search(s))]
    if picked and kind in ("turnover", "profit") and not any(named_financial_years(s) for s in picked):
        n = next((w for s in picked if (w := window_years(s))), None)
        for s in own:
            named = named_financial_years(s)
            if s in picked or len(named) < 2 or rules.find_amounts(s) or foreign(s):
                continue
            # "Submit audited statements for the last 3 years, 2021-22, 2022-23 and 2023-24" says which three years are meant.
            # Years that are only named for the papers never replace the period the condition states for itself.
            if n is None or papers_years and len(named) == n or window_years(s) == len(named) == n:
                picked.append(s)
    if kind in ("turnover", "net_worth", "solvency", "working_capital"):
        picked = [_own_part(s, kind) for s in picked]
    return " ; ".join(picked or own)


_PART_SPLIT_RE = bounded(r"(,?\s+(?:and|along\s+with|as\s+well\s+as|besides|having)\s+)", re.I)
_WORK_COUNT_RE = re.compile(r"\b(?:one|two|three|four|single|[1-4])\s+(?:\w+\s+){0,3}?(?:works?|contracts?|orders?|projects?|assignments?)\b", re.I)


_LIST_SPLIT_RE = bounded(r"(\s*(?:;|,(?!\d))\s*(?:and\s+)?|\s+(?:and|along\s+with|as\s+well\s+as|besides|having|with|plus)\s+|\s+&\s+)", re.I)
_BAR_RE = re.compile(r"\bpositive\b|\bnegative\b|\d\s*(?:%|per\s*cent\b)", re.I)


def _part_alone(s: str, kind: str) -> str | None:
    """
    "Net worth must be positive and turnover should be Rs. 5 crore": the parts on `kind`, when they set a bar of their own
    and another condition of the sentence sets the other. None when a figure may belong to both.
    """
    if re.search(r"\brespectively\b|\bboth\b|\beach\s+of\s+(?:these|them)\b", s, re.I):
        return None
    bits = _LIST_SPLIT_RE.split(_PL_PAPER_RE.sub(lambda m: m.group(0).replace(" and ", " & ").replace(" & ", "&"), s))
    parts = [bits[0], *(a + b for a, b in zip(bits[1::2], bits[2::2]))]
    others = [rx for k, rx in _WORDS.items() if k != kind]
    mine, now = [], None
    for p in parts:
        if re.search(_WORDS[kind], p, re.I):
            now = True
        elif any(re.search(rx, p, re.I) for rx in others) or _WORK_COUNT_RE.search(p) or re.search(r"\bsimilar\s+(?:\w+\s+)?works?\b", p, re.I):
            now = False
        mine.append(now)
    if False not in mine or True not in mine:
        return None
    bar = lambda p: bool(rules.find_amounts(p) or _BAR_RE.search(p))  # noqa: E731
    own = "".join(p for p, m in zip(parts, mine) if m is not False)
    # Every part that names a condition must carry its own bar, or the one bar may be meant for two of them.
    runs: list[list] = []
    for p, m in zip(parts, mine):
        if runs and m in (None, runs[-1][0]):
            runs[-1][1] += p
        elif m is not None:
            runs.append([m, p])
    if not all(bar(t) for m, t in runs if m) or not any(bar(t) for m, t in runs if not m):
        return None
    return own.strip(" ,;&")


def _own_part(s: str, kind: str) -> str:
    """"Turnover of Rs. 2 crore and one completed contract of Rs. 1 crore in the last five years": the part on turnover, for its own figure and years."""
    if re.search(r"\b(?:or|either|whichever)\b(?!\s+(?:more|above))", _NOUN_OR_RE.sub(" ", s), re.I):
        return s
    if (alone := _part_alone(s, kind)) is not None:
        return alone
    if len(rules.find_amounts(s)) < 2:
        return s
    bits = _PART_SPLIT_RE.split(s)
    parts, own = [bits[0], *(a + b for a, b in zip(bits[1::2], bits[2::2]))], re.compile(_WORDS[kind], re.I)
    if not any(own.search(p) and rules.find_amounts(p) for p in parts):
        return s
    return "".join(p for p in parts if own.search(p) or not (rules.find_amounts(p) and _WORK_COUNT_RE.search(p))).strip()


def _short(have: float, need: float, what: str = "") -> dict:
    gap = need - have
    return {"amount_inr": int(round(gap)), "text": f"Short by {fmt_inr(gap)}{f' {what}' if what else ''}"}


def _ev(kind: str, label: str) -> list[dict]:
    return [{"kind": kind, "label": label[:200]}]


_AS_ON_RE = re.compile(r"\b(?:i\.?\s*e\.?,?|as\s+(?:on|at|of)|ending|ended)\s+(?:the\s+)?(?:31(?:st)?\s*(?:of\s+)?march,?\s*(20\d\d)|31[./-]0?3[./-](20\d\d))", re.I)


def _own_words(text: str, figure: float | None, ctx: Context) -> tuple[list[str], set[str]]:
    """Words of a money clause that need no check: its figure under a "Rs. in lakhs" heading, the latest balance sheet date, the authority's name."""
    read = [m.group(0) for m in _AS_ON_RE.finditer(text) if ctx.tender.bid_date and int(m.group(1) or m.group(2)) == last_completed_fy(ctx.tender.bid_date)]
    if figure:
        read += [TIMES_RE, WHOLE_COST_RE]
        scale = header_scale(text)
        read += [m.group(0) for m in re.finditer(r"(?<![\d.,/])\d[\d,]*(?:\.\d+)?(?![\d%])", text)
                 if any(abs(float(m.group(0).rstrip(",").replace(",", "")) * k - figure) < 1 for k in {1, scale})]
    return read, {w.lower() for w in re.findall(r"[A-Za-z]{2,}", ctx.tender.authority or "")}


_OTHER_PROOF_RE = re.compile(r"\b(?:turn\s*-?\s*over|net\s*-?\s*worth|solvency|banker['’]?s?\s+certificate|working\s+capital|credit\s+(?:line|facility)|fixed\s+deposit|bank\s+guarantee)\b", re.I)


def _own_way(text: str, kind: str) -> tuple[str, list[str]]:
    """"Either a banker's certificate of Rs. X or net worth of Rs. Y": the part on `kind`, and the other ways. Empty when the clause is not of that plain shape."""
    parts = bounded(r"\s*\bor\b\s*", re.I).split(text)
    mine = [p for p in parts if re.search(_WORDS.get(kind, r"(?!)"), p, re.I)]
    rest = [p for p in parts if p not in mine]
    if len(mine) != 1 or not rest or len(rules.find_amounts(mine[0])) != 1 or re.search(r"\bwhichever\b|\band\b|;|%", text, re.I):
        return "", []
    if not all(len(rules.find_amounts(p)) == 1 and _OTHER_PROOF_RE.search(p) for p in rest):
        return "", []
    return mine[0], [re.sub(r"^.*?\b(?=either\b)", "", p, flags=re.I) for p in rest]


# "positive and not less than 20 per cent of the bid cost": more than being positive
_SHARE_WANTED_RE = re.compile(r"(?<!\bby\s)(?<!\bnot\s)\b(?:not\s+(?:be\s+)?less\s+than|at\s*least|minimum(?:\s+of)?|equal\s+to|more\s+than|exceed\w*)\s+(?:\w+\s+){0,2}?\d{1,3}(?:\.\d+)?\s*(?:%|per\s*cent)", re.I)


def _money_rule(kind: str, have: float | None, text: str, req: Any, ctx: Context, *, primary: bool, missing: str,
                fix: str) -> Evaluation:
    label = KIND_LABEL[kind]
    snippet = squash(getattr(req, "exact_snippet", "") or "")
    # The heading "Net worth and turnover" stands before every sentence, so it must not make the turnover sentence speak of net worth.
    said = _about(snippet if re.search(_WORDS.get(kind, r"(?!)"), snippet, re.I) else text, kind)
    mine, rest = _own_way(_about(snippet, kind), kind)
    given = req_money(req) if primary else None
    # The one figure kept for the clause may belong to its other condition: "turnover of Rs. 2 crore. Net worth should be positive."
    if given and given in rules.find_amounts(text) and given not in rules.find_amounts(said) and (rules.find_amounts(said) or re.search(r"\bpositive\b|\bnegative\b", said, re.I)):
        given = None
    th = money_threshold(mine or said, extracted=given,
                         estimated_inr=ctx.tender.estimated_inr)
    if have is None:
        return Evaluation("MISSING", kind, need=th.text() if th.known else None, rationale=f"{label} is not in your papers.",
                          how_to_fix=missing)
    row = Evaluation("NEEDS_REVIEW", kind, need=th.text(), have=fmt_inr(have))
    row.read, row.words = _own_words(text, th.high, ctx)
    if not th.known:
        if kind == "net_worth" and not _SHARE_WANTED_RE.search(said) and (m := re.search(r"\bpositive\b|\bnot\s+(?:be\s+)?negative\b", text, re.I)):
            row.need = "Positive net worth"
            return replace(row, read=[*row.read, m.group(0)], status="COMPLIANT" if have > 0 else "NON_COMPLIANT",
                           rationale=f"The tender asks for a positive net worth. Yours is {fmt_inr(have)}.",
                           evidence=_ev("finance", f"Net worth in Company › Finances ({fmt_inr(have)})"),
                           disqualifier=None if have > 0 else "Net worth is not positive")
        return replace(row, rationale=f"{th.problem} Yours is {fmt_inr(have)}.", confirmable=True, clause_unclear=True,
                       how_to_fix="Read the clause and compare it with your figure.")
    met = th.check(have)
    row.rationale = f"The tender asks for {th.phrase}. Yours is {fmt_inr(have)}."
    if mine and met is not None:
        if not met:
            return replace(row, confirmable=True, how_to_fix=f"Check if you can use the other way the clause gives: {rest[0][:160]}", rationale=f"{row.rationale} The clause gives another way to qualify.")
        row.read += rest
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
    if ctx.tender.bid_date and any(d.date() < date(last_completed_fy(ctx.tender.bid_date), 3, 31) for d in find_dates(said)):
        return replace(row, confirmable=True, shortfall=None, how_to_fix="Compare the balance sheet of the date in the clause.", rationale=row.rationale + " The clause asks for the figure on an earlier date, and your papers show only the latest one.")
    return replace(row, status="NON_COMPLIANT", how_to_fix=fix, disqualifier=f"{label}: {row.shortfall['text'].lower()}")


# ── Turnover, profit ─────────────────────────────────────────────────

# "best three financial years out of the last five", "any three FYs within the preceding five"
_ANY_N_RE = re.compile(r"\b(?:(?:taken|worked\s+out|calculated|computed|reckoned)\s+)?(?:(?:over|on|for|from)\s+)?(?:the\s+)?(?:any|best|top|highest)\s+(\d|one|two|three|four|five)\s*(?:\(\s*\w+\s*\)\s*)?(?:(?:best|financial|fiscal|accounting|consecutive)\s+)?(?:(?:years?|yrs?|fys?)\b\s*)?(?:turn\s*-?\s*overs?\s+)?(?:out\s+of|of|within|from|in|during|among)\b(?!\s+(?:rs|inr|₹))", re.I)
_SEGMENT_RE = re.compile(r"turn\s*-?\s*over\s+(?:\w+\s+){0,3}?(?:from|in|of|for)\s+(?:the\s+)?(?:execution\s+of\s+)?(?:similar|civil|"
                         r"construction|relevant|related|electrical|road|building|such|engineering|same)\b", re.I)


# "The previous years shall be given weightage of 10% per year to bring them to the current price level."
_RAISED_RE = re.compile(r"\b(?:brought|bring\w*|increas\w+|updat\w+|enhanc\w+|escalat\w+|weight\s*-?\s*ages?|index\w+)\b", re.I)
_PRICE_LEVEL_RE = bounded(r"\([^()]*\bprice\s+level\b[^()]*\)|[(,]?\s*\b(?:(?:after\s+being\s+|duly\s+)?updated\s+to|(?:at|brought\s+to)\s+(?:the\s+)?(?:current|present))\s+(?:the\s+)?(?:(?:current|present)\s+)?(?:price|cost(?:ing)?)\s+level\b[^().;]{0,120}?(?:below|table|\)|(?=[.;,]|$|\s+(?:shall|should|of|and)\b))\)?", re.I)
_PER_YEAR_RE = re.compile(r"(\d{1,2}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)[^.;]{0,30}?(?:per\s+annum|p\.?\s*a\b|per\s+year|annual|yearly|(?:every|each)\s+year)", re.I)


_RAISING_WORDS = set("""values figures brought bring bringing current present price prices level levels costing cost enhancing enhanced enhancement escalating escalated escalation updating updated update updation indexed index weightage given
simple compound compounded rate rates per annum p a year yearly every each calculated from date completion executed actual upto up to till previous day last tenders receipt submission factor factors table based worked multiplying multiplied adding added
increased increase increasing arrive arrived arriving present day add percent percentage cent weight age ages them given giving completed older earlier past base indicated considered inflation raised raise raising interest closing""".split())


def _raising_left(sentence: str) -> list[str]:
    """What a sentence on raising old figures to today's prices says beyond the rate and the dates."""
    text = _PER_YEAR_RE.sub(" ", re.sub(r"\d{1,2}(?:\.\d+)?\s*(?:%|per\s*cent|percent)", " ", sentence))
    return residue.leftover(re.sub(r"\b[\d.]+\b", " ", text), ["turnover", "bid_capacity", "similar_work"], words=_RAISING_WORDS)


def _surely(row: Evaluation, other: Evaluation | None) -> Evaluation:
    """The answer stands only when the clause read with the years it names for the papers gives the same answer."""
    if other is None or row.status not in ("COMPLIANT", "NON_COMPLIANT") or other.status == row.status:
        return row
    return replace(row, status="NEEDS_REVIEW", disqualifier=None, shortfall=None, evidence=[], confirmable=True, clause_unclear=True, how_to_fix="Read the clause to see which years it counts.",
                   rationale=f"{row.rationale} But the years it names for the papers are not these, and the answer changes with them.")


_TOTAL_RE = re.compile(r"\b(?:in\s+)?(?:cumulative(?:ly)?|aggregate|total(?!\s+(?:estimated|project|contract|tender|bid|cost|value\s+of))|combined|taken\s+together|put\s+together|altogether|sum\s+total)\b", re.I)
_MEASURES = {"total": _TOTAL_RE, "each": re.compile(r"\b(?:each|every)\b|\bper\s+(?:annum|year)\b", re.I), "average": re.compile(r"\baverage\b", re.I), "one": re.compile(r"\b(?:any\s+one|any\s+single|at\s*least\s+one|highest|peak)\b", re.I)}
_BAR_SPLIT_RE = bounded(r",?\s*\bout\s+of\s+which\b,?|,?\s*\b(?:and|with)\s+(?=(?:an?\s+|the\s+|its\s+|minimum\s+|at\s*least\s+)*(?:average|total|cumulative|aggregate|annual|turnover|not\s+less|rs\b))", re.I)


def _separate_bars(text: str) -> list[str]:
    """
    "Total turnover of three years Rs. 32 crore, out of which Rs. 10 crore in each year": one text for each figure, each
    with its own way of measuring. Empty when the clause is not of that plain shape.
    """
    if len(rules.find_amounts(text)) < 2 or re.search(r"\b(?:or|either|whichever|alternativ\w*)\b|/\s*or\b|%", text, re.I):
        return []
    parts, period = [p for s in sentences(text) for p in _BAR_SPLIT_RE.split(s) if p and p.strip()], ""
    with_figure = [p for p in parts if rules.find_amounts(p)]
    if any(len(rules.find_amounts(p)) != 1 for p in with_figure) or not all(re.search(_WORDS["turnover"], p, re.I) for p in with_figure):
        return []
    measures = [[k for k, rx in _MEASURES.items() if rx.search(p)] for p in with_figure]
    if any(len(m) != 1 for m in measures) or len({m[0] for m in measures}) != len(measures):
        return []
    if m := _PERIOD_RE.search(text):
        period = m.group(0)
    elif fys := named_financial_years(text):
        period = "during " + ", ".join(fy_label(y) for y in fys)
    return [p if window_years(p) or named_financial_years(p) or _MEASURES["one"].search(p) else f"{p.strip()} {period}" for p in with_figure] if period else []


def _all_bars(req: Any, bars: list[str], text: str, ctx: Context) -> Evaluation:
    """Every figure of the clause has to be met; one that is missed decides it."""
    rows = []
    for said in bars:
        own = _stand_in(req, said)
        own.title, own.numeric_value = "", None
        rows.append(_turnover(own, said, ctx, True))
    order = {"NON_COMPLIANT": 0, "MISSING": 1, "NEEDS_REVIEW": 2, "COMPLIANT": 3}
    worst = min(rows, key=lambda r: order.get(r.status, 2))
    return replace(worst, need="; and ".join(r.need for r in rows if r.need), read=[*(p for r in rows for p in r.read), *_MEASURES.values(), re.compile(r"\bout\s+of\s+which\b|\bthus\b|\brespectively\b", re.I)],
                   unread=[p for r in rows for p in r.unread], rationale=" ".join(r.rationale for r in rows), evidence=[e for r in rows for e in r.evidence] if worst.status == "COMPLIANT" else [])


# Not the financial years the papers are kept by; "assessment year 2024-25" is the financial year before it.
_OTHER_YEARS_RE = re.compile(r"\b(?:calendar|assessment|english|crop|academic)\s+years?\b", re.I)


def _with_other_years(text: str, kind: str, ctx: Context) -> str | None:
    """The clause as it reads with the other years it names: those of its papers, or its own period without the years listed beside it."""
    clause, named = _about(text, kind), _about(text, kind, True)
    if named != clause:
        years = ", ".join(fy_label(y) for y in named_financial_years(named))
        return f"{_YEARS_OF_RE.sub(' ', clause).rstrip(' .;')} during {years}"
    span = turnover_years(clause, ctx.tender.bid_date)
    return FY_RE.sub(" ", clause) if span and span.clash else None


def _turnover(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    if len(bars := _separate_bars(squash(getattr(req, "exact_snippet", "") or ""))) > 1:
        return _all_bars(req, bars, text, ctx)
    row = _turnover_raised(req, text, ctx, primary)
    other = _with_other_years(text, "turnover", ctx) if row.status in ("COMPLIANT", "NON_COMPLIANT") else None
    row = _surely(row, other and _turnover_raised(req, other, ctx, primary))
    if row.status in ("COMPLIANT", "NON_COMPLIANT") and (odd := _OTHER_YEARS_RE.search(_about(text, "turnover"))):
        return replace(row, status="NEEDS_REVIEW", disqualifier=None, shortfall=None, evidence=[], confirmable=True, clause_unclear=True, how_to_fix=f"Work out your figure for the {odd.group(0)} the clause names.",
                       rationale=f"{row.rationale} But the clause counts {odd.group(0)}, and your papers show financial years.")
    return row


def _turnover_raised(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    """Turnover, with older years raised to today's prices when the clause itself says so."""
    raising = [s for s in sentences(text) if _RAISED_RE.search(s) and _PER_YEAR_RE.search(s)]
    rate = float(_PER_YEAR_RE.search(raising[0]).group(1)) if raising else None
    table = None if raising else _PRICE_LEVEL_RE.search(text) if re.search(r"\bupdated\s+to\b|\bfactors?\b", text, re.I) else None
    span = turnover_years(_about(text, "turnover"), ctx.tender.bid_date)
    if (rate is None or rate > 20) and table is None or span is None or not ctx.company.turnover:
        return _turnover_at(req, text, ctx, primary)
    plain = " ; ".join(s for s in sentences(text) if s not in raising)
    plain = _PRICE_LEVEL_RE.sub(" ", plain)
    top, k = span.years[0], (rate or 10) / 100
    at = lambda extra: replace(ctx, company=ctx.company.copy(turnover={  # noqa: E731
        y: v * (1 + k * max(0, top - y + extra)) if rate is not None or extra else v for y, v in ctx.company.turnover.items()}))
    low, high = _turnover_at(req, plain, at(0), primary), _turnover_at(req, plain, at(1), primary)
    if low.status == high.status or low.status == "COMPLIANT":
        row = low if rate is not None or low.status == "COMPLIANT" else _turnover_at(req, plain, ctx, primary)
    else:
        row = replace(low, status="NEEDS_REVIEW", disqualifier=None, shortfall=None, confirmable=True, clause_unclear=True,
                      how_to_fix="Work out each year's turnover at current prices by the clause, then compare.",
                      rationale=low.rationale + " Raising older years to current prices decides this one, so work it out by the clause.")
    row.read = [*row.read, *raising, _PRICE_LEVEL_RE]
    row.unread = [*row.unread, *(p for s in raising or [m.group(0) for m in _PRICE_LEVEL_RE.finditer(text)] for p in _raising_left(s))]
    if rate is not None and row.status in ("COMPLIANT", "NON_COMPLIANT"):
        row.rationale += f" Older years are raised by {rate:g}% a year, as the clause says."
    return row


# "V/N or V whichever is less; V = advertised value, N = years for completion"
_VN_RE = re.compile(r"\bV\s*/\s*N\b['‘’\"“”]*(?:\s*(?:or|and|,)\s*['‘’\"“”]*V\b['‘’\"“”]*)?(?:\s*,?\s*which\s*ever\s+is\s+(?:less|lower))?")
_VN_MEANS_RE = re.compile(r"(?:\bwhere\b[\s,:]*)?(?<![\w/])['‘’\"“”]*[VN]['‘’\"“”]*\s*[=:-]\s*(?:the\s+)?(?:(?:advertised|estimated|tender(?:ed)?)\s+(?:value|cost)|number\s+of\s+years?|period\s+of\s+(?:completion|contract)|completion\s+period)"
                          r"(?:\s+(?:of|the|tender|bid|work|works|in|crores?|lakhs?|rupees|rs|prescribed|for|completion|contract|which|bids?|tenders?|have|has|been|are|is|invited|years?)\b)*", re.I)
_PAYMENTS_RE = re.compile(r"\bcontractual\s+payments?\b", re.I)


def _payments(text: str, ctx: Context, th: Threshold) -> Evaluation:
    """Railway rule: payments received over the past years plus this year so far, taken together."""
    c, bid = ctx.company, ctx.tender.bid_date
    row = Evaluation("NEEDS_REVIEW", "turnover", need=f"{th.text()} received in all" if th.known else "See clause", confirmable=True, clause_unclear=not th.known,
                     how_to_fix="Add up the payments in your TDS statement (Form 26AS) for the years the clause names.")
    n = window_years(text)
    if not (th.known and bid and n):
        return replace(row, rationale="The clause adds up contract payments over a period, and part of it could not be read.")
    this_year = last_completed_fy(bid) + 1 if re.search(r"\bcurrent\s+(?:financial\s+)?year\b", text, re.I) else None
    years = [last_completed_fy(bid) - i for i in range(n)]
    known = {y: c.turnover[y] for y in [*years, *([this_year] if this_year else [])] if y in c.turnover}
    total = sum(known.values())
    row.have = f"{fmt_inr(total)} in all" if known else None
    row.rationale = f"The tender asks for {th.phrase} of contract payments in all over {', '.join(fy_label(y) for y in reversed(years))}{' and this year so far' if this_year else ''}. Your turnover for these years adds up to {fmt_inr(total)}."
    row.read = [*_period_words(text, SimpleNamespace(years=years)), residue.PCT_OF_BASE_RE,
                re.compile(r"\b(?:must\s+have\s+)?received\b|\bcontractual\s+payments?\b|\band\s+(?:in\s+)?(?:the\s+)?current\s+financial\s+year\b(?:\s+up\s*to\s+(?:the\s+)?(?:end\s+of\s+the\s+previous\s+month\b[^.;,]{0,40}?invited|date\s+of\s+(?:\w+\s+){1,5}))?|\b(?:advertised|total|sum)\b", re.I)]
    if th.check(total):
        return replace(row, status="COMPLIANT", confirmable=False, how_to_fix=None, evidence=_ev("finance", f"Turnover adds up to {fmt_inr(total)} (Company › Finances)"))
    if gone := [y for y in years if y not in c.turnover]:
        return replace(row, status="MISSING", confirmable=False, shortfall=_short(total, th.high), how_to_fix="Add turnover for " + ", ".join(fy_label(y) for y in gone) + " in Company › Finances.")
    if this_year and this_year not in c.turnover:
        return replace(row, rationale=row.rationale + " Payments received this year are not in your papers and may cover the rest.")
    gap = _short(total, th.high)
    return replace(row, status="NON_COMPLIANT", confirmable=False, shortfall=gap, disqualifier=f"Contract payments: {gap['text'].lower()}",
                   how_to_fix="Payments of past years cannot be changed. A joint venture partner is the usual route, if this tender allows one.")


# "achieved in at least two financial years, in the last five years, a minimum annual turnover of ..."
_SOME_YEARS_RE = re.compile(r"\bin\s+(?:at\s*least|any|a\s+minimum\s+of)\s+(two|three|2|3)\s*(?:\(\s*\w+\s*\)\s*)?(?:financial\s+)?years\s*,?\s*(?:out\s+of|of|in|during|within)\s+(?=(?:the\s+)?(?:last|preceding|previous|past)\b)", re.I)


# The bid form's own line: "Minimum Average Annual Turnover of the bidder (For 3 Years) 8 Lakh (s)": the last three years.
_FORM_YEARS_RE = re.compile(r"\(\s*for\s+(?:the\s+)?\d\s+years?\s*\)", re.I)


def _number_word(n: int) -> str:
    return next((w for w, v in WORD_NUM.items() if v == n and w.isascii()), str(n))


def _some_years(clause: str, ctx: Context, th: Threshold, some: re.Match) -> Evaluation:
    """So many years of the period must each reach the figure."""
    n, span, t = WORD_NUM.get(some.group(1).lower()) or int(some.group(1)), turnover_years(clause, ctx.tender.bid_date), ctx.company.turnover
    row = Evaluation("NEEDS_REVIEW", "turnover", need=f"{th.text()} in {n} years", have=_years_text(t), confirmable=True)
    if span is None or len(span.years) <= n:
        return replace(row, clause_unclear=True, rationale="We could not tell which years count. Compare the clause with your turnover.")
    good, unknown = [y for y in span.years if y in t and th.check(t[y])], [y for y in span.years if y not in t]
    row.read = [*_period_words(clause, span), some.group(0), re.compile(r"\bachieved\b|\bannual\s+financial\b", re.I)]
    row.rationale = f"The tender asks for {th.phrase} in at least {n} of the last {len(span.years)} years. You reached it in {len(good)}."
    if len(good) >= n:
        return replace(row, status="COMPLIANT", confirmable=False, evidence=_ev("finance", f"Turnover in {', '.join(fy_label(y) for y in good)} (Company › Finances)"))
    if len(good) + len(unknown) >= n:
        return replace(row, status="MISSING", confirmable=False, how_to_fix="Add turnover for " + ", ".join(fy_label(y) for y in unknown) + " in Company › Finances.")
    if any(t.get(y, 0) >= th.low for y in span.years if y not in good):
        return replace(row, clause_unclear=True, rationale=row.rationale + " Some years are at the edge of the figure.")
    return replace(row, status="NON_COMPLIANT", confirmable=False, disqualifier=f"Turnover: {th.text()} reached in {len(good)} years, {n} needed",
                   how_to_fix="Turnover of past years cannot be changed. A joint venture partner is the usual route, if this tender allows one.")


# "Where the firm was formed less than three years ago, the average shall be taken only over the financial years completed since its formation"
_YOUNG_FIRM_RE = re.compile(r"\b(?:formed|incorporated|established|registered|started|constituted|set\s+up|founded)\b[^.;]{0,30}?\bless\s+than\b[^.;]{0,30}?\byears?\b[^.;]{0,60}?\baverage\b[^.;]{0,60}?\b(?:(?:completed\s+)?since\s+(?:its|their|the)\s+(?:formation|incorporation|inception|establishment)|years?\s+(?:that\s+)?(?:it|they|the\s+firm|the\s+company)\s+(?:has|have)\s+(?:completed|been\s+in\s+existence))", re.I)
_YEARS_OF_RE = re.compile(r"\b(?:during|for|in|of|over)\s+(?:the\s+)?(?:last|previous|preceding|past)\s+\w+\s+(?:consecutive\s+)?(?:financial\s+)?years?\b(?:\s+(?:ending|ended)\s+(?:on\s+)?[\d./-]{8,10})?", re.I)


def _turnover_at(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    c, clause = ctx.company, _about(text, "turnover") if not _PAYMENTS_RE.search(text) or re.search(_WORDS["turnover"], text, re.I) else text
    th = money_threshold(clause, extracted=req_money(req) if primary else None, estimated_inr=ctx.tender.estimated_inr)
    by_years = _VN_RE.search(text) if not th.known else None
    if by_years and ctx.tender.estimated_inr and ctx.tender.contract_years:
        v, n = ctx.tender.estimated_inr, ctx.tender.contract_years
        bar = int(round(min(v, v / n) if re.search(r"which", by_years.group(0), re.I) else v / n))
        th = Threshold(low=bar, high=bar)
    row = Evaluation("NEEDS_REVIEW", "turnover", need=th.text() if th.known else None)
    if (some := _SOME_YEARS_RE.search(clause)) and th.known and c.turnover and not re.search(r"\baverage\b", clause, re.I):
        return _some_years(clause, ctx, th, some)
    if _PAYMENTS_RE.search(clause) and not re.search(_WORDS["turnover"], clause, re.I) and c.turnover:
        return _payments(clause, ctx, th)
    if not c.turnover and not c.undated_turnover:
        return replace(row, status="MISSING", rationale="Your yearly turnover is not in your papers.",
                       how_to_fix="Add turnover for each year in Company › Finances, or upload your CA turnover certificate.")
    if not th.known:
        return replace(row, need="See clause", have=_years_text(c.turnover), confirmable=True, clause_unclear=True,
                       rationale=f"{th.problem} Compare the clause with your turnover.",
                       how_to_fix="Read the clause and compare it with your yearly turnover.")
    span = turnover_years(clause, ctx.tender.bid_date)
    if span is not None and c.registration_year and (young := _YOUNG_FIRM_RE.search(text)) and (lived := [y for y in span.years if y > c.registration_year]) and len(lived) < len(span.years) and all(y in c.turnover for y in lived):
        # The clause itself averages a new firm over the years it has completed.
        plain = " ; ".join(s for s in sentences(text) if young.group(0) not in s)
        shown = " and ".join(fy_label(y) for y in lived)
        row = _turnover_at(req, f"{_YEARS_OF_RE.sub(' ', plain)} during {', '.join(f'{y - 1}-{y % 100:02d}' for y in lived)}", ctx, primary)
        return replace(row, read=[*row.read, *_period_words(text, span), re.compile(rf"(?:\b(?:if|where|when|in\s+case)\s+)?(?:the\s+|a\s+)?(?:(?:firm|company|bidder|agency)\s+)?(?:(?:is|was|has\s+been|were)\s+)?{re.escape(young.group(0))}", re.I)], rationale=f"{row.rationale} Your company started in {c.registration_year}, so the clause counts only {shown}.")
    if span is None:
        return replace(row, have=_years_text(c.turnover), confirmable=True,
                       rationale="The closing date was not found, so we cannot tell which years count.",
                       how_to_fix="Check the closing date in the tender, then compare the right years.")
    known = {y: c.turnover[y] for y in span.years if y in c.turnover}
    missing = [y for y in span.years if y not in c.turnover]
    own, row.words = _own_words(clause, th.high, ctx)
    row.read = own + _period_words(text, span) + ([_VN_RE, _VN_MEANS_RE] if by_years else [])
    any_n = _ANY_N_RE.search(clause)
    average_word = re.search(r"\baverage\b|\bavg\b|औसत", clause + " " + (req.title or "" if primary else ""), re.I)
    each = re.search(r"\b(?:in\s+)?each\s+(?:of|year|financial)|\bevery\s+year|प्रत्येक\s+(?:वित्तीय\s+)?वर्ष|\ball\s+(?:the\s+)?(?:last\s+)?(?:three|3|five|5)\s+years", clause, re.I)
    if not each and not average_word and window_years(clause):       # "in the last 3 years ... minimum of Rs. 500 lakhs p.a."
        each = re.search(r"\b(?:lakhs?|lacs?|crores?|cr|/-)\.?\s*(?:p\.?\s*a\b|per\s+(?:annum|year)|every\s+year|each\s+year|annually)", clause, re.I)
        if each:
            row.read.append(re.compile(r"\bp\.?\s*a\b\.?|\bper\s+(?:annum|year)\b|\bannually\b", re.I))
    if both := bounded(r",?\s*\bboth\s+(?=(?:over|for|during|in)\s+the\s+(?:last|past|previous|preceding)\b)", re.I).search(clause):
        row.read.append(both.group(0))
    best = re.search(r"\b(?:any\s+one|at\s*least\s+one|any\s+of\s+the|(?:the\s+)?(?:highest|peak)\s+(?:(?:annual|yearly|financial)\s+)*turn\s*-?\s*over(?:\s+(?:reached|achieved|attained))?)\b", clause, re.I)
    total = _TOTAL_RE.search(clause)
    years = ", ".join(fy_label(y) for y in span.years)
    if any_n and len(known) >= (n := WORD_NUM.get(any_n.group(1).lower()) or int(any_n.group(1))):
        # "the best three years out of the last five financial years ending 31.03.2026"
        k = len(span.years)
        for said in _ANY_N_RE.finditer(text):        # the title and the clause may both say it
            if said.group(1).lower() in (str(n), _number_word(n)):
                row.read += [said.group(0), re.compile(re.escape(said.group(0)) + rf"\s*(?:the\s+)?(?:(?:last|past|previous|preceding|immediate|following)\s+)*(?:{k}|{_number_word(k)})\s*(?:\(\s*\w+\s*\)\s*)?(?:consecutive\s+)?(?:financial\s+)?years?\b", re.I)]
        top = sorted(known.values(), reverse=True)[:n]
        have, label, missing_ok = sum(top) / n, f"Average of your best {n} years" if n > 1 else "Best year", True
        readings = [have]
    elif best and known:
        row.read += [re.compile(r"\bin\s+at\s*least\s+one\s+(?=of\s+(?:the\s+)?(?:last|past|preceding|previous))", re.I), re.compile(re.escape(best.group(0)) + r"(?:\s+(?:financial\s+)?years?)?", re.I)]
        if not re.search(r"\bnot\b|\bnever\b|\bno\b", clause, re.I):
            row.read.append(re.compile(r"\b(?:should|must|shall)\s+have\s+(?:crossed|reached|touched|recorded)\b", re.I))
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
            row.read.append(_TOTAL_RE)
            if re.search(r"\baverage\b|\bannual|\byearly|औसत|वार्षिक", _about(getattr(req, "exact_snippet", None) or clause, "turnover"), re.I):     # a total of yearly turnover, or of one year
                readings += [mean, min(known.values())]
        elif each:
            row.read.append(re.compile(r"\b(?:in\s+)?(?:each|every)\s+(?:of\s+)?(?:the\s+)?(?:last\s+)?(?:financial\s+)?(?:years?)?|\ball\b|प्रत्येक\s+(?:वित्तीय\s+)?वर्ष", re.I))
            have, label, readings = min(known.values()), "Lowest year", [min(known.values())]
        else:
            have, label, readings = mean, "Average", [mean]
            if not average_word or not span.stated and not _FORM_YEARS_RE.search(clause):     # wording leaves room: the worst and best reading must agree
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


_PERIOD_RE = re.compile(r"\b(?:(?:during|within|in|over|for|of)\s+)?(?:the\s+)?(?:immediate(?:ly)?\s+)?(?:last|previous|preceding|past|पिछले|विगत|गत)\s+(?:immediate(?:ly)?\s+|लगातार\s+)?(?:preceding\s+)?"
                        r"(?:(\d{1,2}|[a-z]+|एक|दो|तीन|चार|पांच|पाँच|सात|दस)(?:\s*\(\s*[\w ]+\s*\))?(?:\s+|-))?(?:(?:consecutive|completed|financial|audited|accounting|वित्तीय)\s+){0,3}(?:years?|yrs?|fys?|वर्षों|वर्ष|साल)(?:\s+में)?", re.I)
_YEAR_END_WORDS_RE = re.compile(r"\b(?:ending|ended|as\s+on|upto|up\s+to|till)\s+(?:on\s+)?(?:the\s+)?(?:31(?:st)?\s*(?:of\s+)?mar(?:ch)?,?\s*20\d\d|31[./-]0?3[./-](20\d\d))(?:\s+of\s+the\s+(?:previous|preceding|last)\s+financial\s+year\b)?", re.I)


def _period_words(clause: str, span: Any) -> list[Any]:
    """The words that name the period, when the period they name is the one that was tested."""
    out: list[Any] = [_YEAR_END_WORDS_RE] if len({re.findall(r"20\d\d", m.group(0))[0] for m in _YEAR_END_WORDS_RE.finditer(clause)}) == 1 else []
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


# "in each of the last three years", "for the last three consecutive years": a single loss fails it.
_EVERY_YEAR_RE = re.compile(r"\b(?:in|for|during)\s+(?:each|every|all)\s+(?:of\s+)?(?:the\s+)?(?:last|past|preceding|previous|year)|\b(?:last|past|preceding|previous)\s+\w+\s*(?:\(\s*\w+\s*\)\s*)?consecutive\b", re.I)
_SHEETS_RE = re.compile(r"\b(?:during\s+|in\s+)?(?:the\s+)?(?:available\s+)?last\s+(\w+)\s*(?:\(\s*\w+\s*\)\s*)?(?:consecutive\s+)?(?:audited\s+)?balance\s+sheets?\b", re.I)


_ONE_YEAR_PROFIT_RE = re.compile(r"\b(?:earned|made|shown|recorded|have|had)\s+(?:a\s+)?(?:net\s+)?profits?\s+(?:at\s*least\s+in\s+(?:any\s+)?one|in\s+at\s*least\s+(?:any\s+)?one|in\s+any\s+one)\s+(?:financial\s+)?year\b(?:\s+out)?", re.I)


# "no loss for any consecutive two years during the last three", "loss in any two consecutive years"
_LOSS_RUN_RE = re.compile(r"\b(?:(?:for|in|during)\s+)?(?:any\s+)?(?:consecutive(?:ly)?\s+(two|three|2|3)|(?<!last\s)(?<!preceding\s)(?<!previous\s)(?<!past\s)(?<!immediate\s)\b(two|three|2|3)\s*(?:\(\s*\w+\s*\)\s*)?consecutive)\s+(?:financial\s+)?years\b", re.I)


# "in two consecutive financial years out of the last five"
_RUN_OF_RE = re.compile(r"\bconsecutive\s+(?:financial\s+)?years\s+out\s+of\b", re.I)


# "लगातार लाभ में रही हो", "किसी भी वर्ष में हानि न हो", "किसी एक वर्ष में हानि होने पर निविदा अमान्य"
_HI_NO_LOSS_RE = re.compile(r"(?:लगातार|प्रत्येक\s+(?:वित्तीय\s+)?वर्ष|सभी\s+वर्षों?)\s+(?:में\s+)?(?:शुद्ध\s+)?लाभ|किसी\s+(?:भी\s+)?(?:एक\s+)?(?:वित्तीय\s+)?वर्ष\s+(?:में\s+)?(?:भी\s+)?(?:हानि|घाटा)(?:\s+(?:नहीं|न(?=\s)|होने\s+पर))")


def _count_of(word: str) -> int:
    return WORD_NUM.get(word.lower()) or (int(word) if word.isdigit() else 0)


_N_WORD = r"(one|two|three|four|five|[1-5])\s*(?:\(\s*\w+\s*\)\s*)?"
# "a profit in at least three of the last five years, and the latest of the five must be one of them"
_PROFIT_YEARS_RE = re.compile(rf"\bprofits?\s+(?:in|for|during)\s+(?:at\s*least|a\s+minimum\s+of|minimum|any)\s+{_N_WORD}(?:years?\s+)?(?:out\s+)?of\b", re.I)
_NEWEST_TOO_RE = bounded(r",?\s*\band\s+(?:in\s+)?the\s+(?:latest|last|most\s+recent)\s+(?:(?:year\s+)?of\s+(?:the|these|those)\s+\w+|(?:financial\s+)?year)(?:\s+(?:must|should|shall)\s+be\s+(?:one\s+of\s+them|among\s+them|a\s+profit\w*|in\s+profit))", re.I)
# "a firm that has closed its books in loss in two or more of the last five years will not be considered"
_LOSS_YEARS_OUT_RE = re.compile(rf"\bloss(?:es)?\s+(?:in|for|during)\s+{_N_WORD}or\s+more\b(?:\s+(?:years?\s+)?(?:out\s+)?of\b)?", re.I)
_LOSS_SHUTS_RE = re.compile(r"\b(?:(?:shall|will|is|are|would|must)\s+not\s+(?:be\s+)?(?:considered|eligible|allowed|accepted|qualify|qualified|entertained)|(?:shall|will|is|are|stands?)\s+(?:be\s+)?(?:rejected|disqualified|ineligible|not\s+eligible))\b", re.I)
_ANY_ORDER_RE = bounded(r",?\s*\bwhether\s+or\s+not\s+(?:\w+\s+){1,4}(?:follow\s+one\s+another|consecutive|in\s+a\s+row)\b|\bclosed\s+(?:its|their)\s+books\s+in\b", re.I)
_OVERLOOKED_RE = re.compile(r"\b(?:will|shall|may)\s+be\s+(?:overlooked|ignored|condoned|excused|allowed|permitted)\b(?=[^;]*$)|\b(?:a\s+firm\s+with\s+)?loss(?:es)?\s+in\s+more\s+years\s+than\s+(?:that|this)\s+(?:is|will\s+be|shall\s+be)\s+(?:disqualified|rejected|not\s+eligible)", re.I)


def _profit(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    other = _with_other_years(text, "profit", ctx)
    return _surely(_profit_at(_about(text, "profit"), ctx), other and _profit_at(other, ctx))


def _profit_at(clause: str, ctx: Context) -> Evaluation:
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
    if hi := re.search(r"(एक|दो|तीन)\s+(?:(?:वित्तीय\s+)?(?:वर्ष(?:ों)?|साल)\s+)?से\s+अधिक\s+(?:(?:वित्तीय\s+)?(?:वर्ष(?:ों)?|साल)\s+)?(?:में\s+|के\s+लिए\s+)?(?:कोई\s+)?(?:की\s+)?(?:हानि|घाटा)\s+(?:नहीं|न(?=\s))", clause):
        n = {"एक": 1, "दो": 2, "तीन": 3}[hi.group(1)]
        row.read.append(hi.group(0))
        return replace(row, status="COMPLIANT" if len(losses) <= n else "NON_COMPLIANT", confirmable=False, how_to_fix=None,
                       evidence=_ev("finance", f"Loss in {len(losses)} of {len(span.years)} years") if len(losses) <= n else [],
                       rationale=f"The tender allows a loss in up to {n} years. You had {len(losses)}.",
                       disqualifier=None if len(losses) <= n else f"Profit record: loss in {len(losses)} years, {n} allowed")
    if at_least := _PROFIT_YEARS_RE.search(clause):
        n, good = _count_of(at_least.group(1)), [y for y in span.years if p[y]]
        newest = _NEWEST_TOO_RE.search(clause)
        row.read += [at_least.group(0), *([newest.group(0)] if newest else [])]
        ok = len(good) >= n and (not newest or p[span.years[0]])
        if 0 < n < len(span.years):
            return replace(row, status="COMPLIANT" if ok else "NON_COMPLIANT", confirmable=False, how_to_fix=None if ok else "Past accounts cannot be changed. A joint venture partner is the usual route, if this tender allows one.",
                           evidence=_ev("finance", f"Profit in {', '.join(fy_label(y) for y in good)}") if ok else [],
                           rationale=f"The tender asks for a profit in at least {n} of these {len(span.years)} years{' and in the latest one' if newest else ''}. You made a profit in {', '.join(fy_label(y) for y in good) or 'none of them'}.",
                           disqualifier=None if ok else f"Profit record: profit in {len(good)} of {len(span.years)} years" + (", and a loss in the latest one" if newest and not p[span.years[0]] else ""))
    if (out := _LOSS_YEARS_OUT_RE.search(clause)) and _LOSS_SHUTS_RE.search(clause):
        n = _count_of(out.group(1))
        row.read += [out.group(0), _LOSS_SHUTS_RE, _ANY_ORDER_RE]
        ok = len(losses) < n
        return replace(row, status="COMPLIANT" if ok else "NON_COMPLIANT", confirmable=False, how_to_fix=None, evidence=_ev("finance", f"Loss in {len(losses)} of {len(span.years)} years") if ok else [],
                       rationale=f"The tender shuts out a firm with a loss in {n} or more of these years. You had {len(losses)}.", disqualifier=None if ok else f"Profit record: loss in {len(losses)} years")
    row.read.append(_OVERLOOKED_RE)
    allowed = re.search(r"\bloss\w*\s*(?:\([^()]{0,80}\)\s*)?(?:in|for|during)\s+(?:not\s+)?more\s+than\s+(\w+)", clause, re.I)
    if losses and (every := _HI_NO_LOSS_RE.search(clause)):
        return replace(row, status="NON_COMPLIANT", confirmable=False, read=[*row.read, every.group(0)], disqualifier=f"Profit record: loss in {', '.join(fy_label(y) for y in losses)}",
                       rationale=f"The tender allows no loss in these years. You had a loss in {', '.join(fy_label(y) for y in losses)}.",
                       how_to_fix="Past accounts cannot be changed. A joint venture partner is the usual route, if this tender allows one.")
    if losses and (run := _LOSS_RUN_RE.search(clause)):
        n = WORD_NUM.get((run.group(1) or run.group(2)).lower()) or int(run.group(1) or run.group(2))
        if 1 < n < len(span.years):
            streak = max((k for y in losses for k in range(1, len(span.years) + 1) if all(y - i in losses for i in range(k))), default=0)
            row.read += [run.group(0), *([re.compile(r"\bout\s+of\s+(?:the\s+)?(?:last|past|preceding|previous)\s+\w+\b(?:\s+(?:financial\s+)?years?)?", re.I)] if window_years(clause) in (None, len(span.years)) and _RUN_OF_RE.search(clause) else [])]
            ok = streak < n
            return replace(row, status="COMPLIANT" if ok else "NON_COMPLIANT", confirmable=False, how_to_fix=None if ok else "Past accounts cannot be changed. A joint venture partner is the usual route, if this tender allows one.",
                           evidence=_ev("finance", f"No {n} loss years in a row in {', '.join(fy_label(y) for y in reversed(span.years))}") if ok else [],
                           rationale=f"The tender does not allow a loss in {n} years in a row. You had a loss in {', '.join(fy_label(y) for y in losses)}.",
                           disqualifier=None if ok else f"Profit record: loss in {streak} years in a row")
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
    if re.search(r"\b(?:before|prior\s+to)\s+(?:\w+\s+)?(?:tax\w*|depreciation|interest)\b|\b(?:cash|operating|gross)\s+(?:profits?|loss\w*)|\bebitda\b|\bpbt\b", clause, re.I):
        return replace(row, clause_unclear=True, rationale=f"You had a loss in {', '.join(fy_label(y) for y in losses)}. The clause counts profit in another way than your papers do.")
    if re.search(r"\b(?:earned|made|have|having|show\w*|recorded)\s+(?:a\s+)?(?:net\s+)?profits?\b|\bprofit\s*-?\s*making\b|\b(?:profitable|positive)\b", clause, re.I) and _EVERY_YEAR_RE.search(clause):
        return replace(row, status="NON_COMPLIANT", confirmable=False, disqualifier=f"Profit record: loss in {', '.join(fy_label(y) for y in losses)}",
                       rationale=f"The tender asks for a profit in every year. You had a loss in {', '.join(fy_label(y) for y in losses)}.",
                       how_to_fix="Past accounts cannot be changed. A joint venture partner is the usual route, if this tender allows one.")
    if once := _ONE_YEAR_PROFIT_RE.search(clause):
        good = [y for y in span.years if p[y]]
        row.read.append(once.group(0))
        return replace(row, status="COMPLIANT" if good else "NON_COMPLIANT", confirmable=False, how_to_fix=None if good else "Past accounts cannot be changed. A joint venture partner is the usual route, if this tender allows one.",
                       rationale=f"The tender asks for a profit in at least one of these years. You made a profit in {', '.join(fy_label(y) for y in good) or 'none of them'}.",
                       evidence=_ev("finance", f"Profit in {', '.join(fy_label(y) for y in good)}") if good else [], disqualifier=None if good else "Profit record: no profit in any of the years asked for")
    if re.search(r"\b(?:no|not|never)\b[^.;]{0,40}?\bloss(?:es)?\s+(?:in|during|for)\s+(?:any|either|each|the\s+last|last|the\s+preceding|the\s+previous)\b", clause, re.I) and not re.search(r"\bout\s+of\b|\bmore\s+than\b|\bcash\s+loss", clause, re.I):
        return replace(row, status="NON_COMPLIANT", confirmable=False, disqualifier=f"Profit record: loss in {', '.join(fy_label(y) for y in losses)}",
                       rationale=f"The tender allows no loss in these years. You had a loss in {', '.join(fy_label(y) for y in losses)}.",
                       how_to_fix="Past accounts cannot be changed. A joint venture partner is the usual route, if this tender allows one.")
    return replace(row, rationale=f"You had a loss in {', '.join(fy_label(y) for y in losses)}. Read the clause to see if that is allowed.",
                   clause_unclear=True)


def _yearly_cost(text: str, ctx: Context) -> tuple[str, Context]:
    """"100% of the annualised tender value": the estimated cost of one year of the contract."""
    t, est, n = _ANNUALISED_RE.sub(" ", text), ctx.tender.estimated_inr, ctx.tender.contract_years
    if t == text or not est or not n:
        return text, ctx
    return t, replace(ctx, tender=replace(ctx.tender, estimated_inr=est / max(n, 1)))


_ANNUALISED_RE = re.compile(r"\bannuali[sz]ed\s+(?=(?:estimated\s+)?(?:tender|contract|bid|cost|value|estimated))", re.I)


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
_AFTER_NOTICE_RE = re.compile(r"\b(?:in\s+original\s+)?(?:issued|obtained|dated)\s+(?:on\s+or\s+)?after\s+(?:the\s+)?(?:date\s+of\s+)?(?:publi\w+|issue|floating)(?:\s+(?:date|of|the|this|nit|tender|bid|notice|document)\b)*", re.I)
_THIS_FY_RE = re.compile(r"\b(?:issued\s+|obtained\s+)?(?:in|during|within|of|for)\s+(?:the\s+)?(?:current|same|running|present)\s+(?:financial\s+)?year(?:\s+only)?\b", re.I)


def issue_limit(text: str, tender: TenderView) -> IssueLimit | None:
    """How recent a clause wants a paper to be. None when it does not say, or says it in a way that was not read."""
    bid = tender.bid_date
    if (m := _ISSUED_AFTER_RE.search(text)) and (day := first_date(m.group(0))):
        return IssueLimit(f"dated on or after {day:%d %b %Y}", re.match(r".*?\d[\w ./,-]{0,200}?(?:19|20)\d\d|.*", m.group(0)).group(0), day, day)
    if tender.invited_on and (m := _AFTER_NOTICE_RE.search(text)):
        return IssueLimit("issued after the tender was published", m.group(0), tender.invited_on, tender.invited_on)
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
_M_RES = (re.compile(rf"{_N}\s*[x×*]?\s*\(?\s*A\s*[x×*.]?\s*N\b"), bounded(rf"\bA\s*[x×*]?\s*N\s*\)?\s*[x×*]\s*{_N}", re.I),
          re.compile(rf"\bA\s*[x×*]\s*{_N}\s*[x×*]\s*N\b", re.I), re.compile(rf"\bM\s*(?:=|is|shall\s+be|:)\s*{_N}", re.I))
_UPDATED_RE = re.compile(r"(?:updat\w+|escalat\w+|enhanc\w+|current\s+price\s+level)[^.;]{0,120}?(\d{1,2}(?:\.\d+)?)\s*%", re.I)


# "minimum required 50% of the bid value"
_CAP_SHARE_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)\s*(?:of\s+)?(?:the\s+)?(?:total\s+)?(?:bid\s+value|estimated\s+(?:cost|value)|tender(?:ed)?\s+(?:value|cost|amount)|"
                           r"amount\s+put\s+to\s+tender|cost\s+of\s+(?:the\s+)?work|value\s+of\s+(?:the\s+)?(?:work|bid|tender))", re.I)
_CAP_WINDOW_RE = re.compile(r"\b(?:in\s+any\s+(?:one\s+)?(?:financial\s+)?year\s+)?(?:during|in|over|of)\s+(?:the\s+)?(?:immediate(?:ly)?\s+)?(?:last|previous|preceding|past)\s+\w+\s*(?:\(\s*\w+\s*\)\s*)?"
                            r"(?:\w+\s+){0,2}?years?\b", re.I)


# "qualified only if their capacity is more than the total bid value": equal is not enough.
_CAP_MORE_RE = re.compile(r"(?<!equal to or )\b(?:more|greater|higher)\s+than\s+(?!or\b)|\bexceeds?\b", re.I)
# What A, B and C stand for in the usual formula. The inputs are the company's own figures for these.
_CAP_TERMS = tuple(re.compile(p, re.I) for p in (
    r"\bequal\s+to\s+or\s+more\s+than\b", r"\bA\s*(?:=|:|is)\s*(?:the\s+)?(?:maximum|highest)\s+(?:annual\s+)?(?:turn\s*-?\s*over|value)\b[^.;=]{0,220}?(?=\bexecuted\b|\bin\s+any\s+one\b|\bduring\b|[.;=])",
    r"\bexcluding\s+(?:the\s+)?(?:amount\s+of\s+)?bonus\b[^.;,]{0,40}(?:,?\s*if\s+any,?)?(?:\s*in\s+(?:respect\s+of\s+)?epc\s+projects?)?", r"\bC\s*=\s*(?:the\s+)?(?:amount\s+of\s+)?bonus\b[^.;]{0,140}", r"\+\s*C\b",
    r"\bB\s*(?:=|:|is)\s*[^.;=]{0,240}?\b(?:commitments?|works?|bidder)\b(?:[^.;=]{0,160}?\b(?:years?|period\s+of\s+completion|completed)\b)?", r"\bN\s*(?:=|:|is)\s*[^.;=]{0,60}?\byears?\b[^.;=]{0,120}?\b(?:invited|completion|works?)\b",
    r"\bpayments?\s+received\b|\bcurrent\s+financial\s+year(?:\s*(?:&|and)\s*(?=during|the|last))?|\bqualif\w+\s+only\s+if\b|\bonly\s+if\b|\bminimum\s+qualification\s+criteria\b"))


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
    more = bool(_CAP_MORE_RE.search(text))
    row.need, row.have = f"More than {fmt_inr(bar)}" if more else f"{fmt_inr(bar)} or more", fmt_inr(cap)
    row.read = [rx for rx in _M_RES] + [_CAP_WINDOW_RE, *_CAP_TERMS] + ([up.group(0)] if up else []) + ([share.group(0)] if share else [])
    if any(window_years(m.group(0)) != win for m in _CAP_WINDOW_RE.finditer(text)):
        row.read.remove(_CAP_WINDOW_RE)
    row.rationale = (f"By the tender's formula: highest turnover {fmt_inr(a)} x {t.contract_years:g} years x {mult:g}, less works in hand "
                     f"{fmt_inr(c.commitments or 0)} = {fmt_inr(cap)}. The work is {fmt_inr(t.estimated_inr)}"
                     + (f", and the tender asks for {float(share.group(1)):g}% of it." if share else "."))
    if cap > bar or cap == bar and not more:
        return replace(row, status="COMPLIANT", evidence=_ev("finance", "Highest yearly turnover and works in hand in Company › Finances"))
    row.shortfall = _short(cap, bar, "bid capacity") if cap < bar else {"amount_inr": 1, "text": "Equal to the work's value, and the clause wants more than that"}
    missing = [y for y in span if y not in c.turnover]
    if missing:
        return replace(row, status="MISSING", rationale=row.rationale + " Some years are not added, and a higher year would raise this.",
                       how_to_fix="Add turnover for " + ", ".join(fy_label(y) for y in missing) + ".")
    return replace(row, status="NON_COMPLIANT", disqualifier=f"Bid capacity: {row.shortfall['text'][0].lower()}{row.shortfall['text'][1:]}",
                   how_to_fix="Capacity rises as works in hand finish. Update works in hand if some are already complete.")


# ── Similar work ─────────────────────────────────────────────────────

_QTY_RE = bounded(r"\b\d[\d,.]*\s*(?:km|kms|kilomet\w+|mld|kld|kva|mva|kw|kwp|mw|sq\.?\s*m\w*|sqm|cum|cu\.?\s*m|mtr?s?|met(?:re|er)s?|tpd|tph|"
                     r"kl|lakh\s+lit\w+|stor(?:ey|ied|y)\w*|nos?\.?\s+of\s+beds|beds|kv)\b", re.I)
_AGG_RE = re.compile(r"\b(?<!work of )(?<!works of )(?:aggregate|cumulative|combined|together|sum\s+of|total(?:ling)?\s+(?:value|cost|amount))\b", re.I)
_SUBSTANTIAL_RE = re.compile(r"substantial\w*\s+complet\w+", re.I)
_SUB_RE = re.compile(r"sub\s*-?\s*contract\w*|sub\s*-?\s*let|\bback\s*-?\s*to\s*-?\s*back\b|\bthrough\s+another\s+contractor\b", re.I)
_SUB_NO_RE = re.compile(r"(?:not|never)\s+(?:be\s+)?(?:merit\w*|recogni\w*|entertain\w*|taken|reckon\w*|consider\w*|accept\w*|count\w*|eligible|qualify|valid|allowed)|no\s+sub|excluding\s+sub|not\s+(?:have\s+)?(?:been\s+)?(?:got\s+)?executed\s+through\s+another", re.I)
_SUB_YES_RE = re.compile(r"\b(?:whether|either)\s+as\s+(?:an?\s+)?(?:main|prime|principal)\s+contractors?\s+or\s+(?:as\s+)?(?:an?\s+)?sub\s*-?\s*contractors?\b|(?:shall|will|may|can|also|is|are)\s+(?:also\s+)?(?:be\s+)?(?:consider\w*|accept\w*|count\w*|eligible|acceptable)|"
                         r"approved\s+sub", re.I)
_JV_WORK_RE = re.compile(r"\bjoint\s*[-–]?\s*venture|\bconsorti|\bjv\b", re.I)
_SHARE_ONLY_RE = re.compile(r"\b(?:extent|proportion\w*|share|percentage)\b", re.I)
_GOVT_ONLY_RE = re.compile(r"\b(?:works?|contracts?|experience)\b[^;]{0,120}?\b(?:for|in|with|under|of|from)\s+(?:any\s+)?(?:the\s+)?(?:central|state|"
                           r"govt|government|psu|public\s+sector|semi\s*-?\s*gov)", re.I)
_GOVT_RULE_RE = re.compile(r"\bonly\b[^.;]{0,60}\b(?:govt|government|psus?|public\s+sector)|\b(?:govt|government|psus?|public\s+sector\w*|autonomous)\b[^.;]{0,120}\bonly\b", re.I)
_GOVT_TERMS = set("""only work works means mean done under executed experience shall considered central state govt government governments psu psus public sector undertaking undertakings autonomous bodies body semi local city urban
development authority authorities municipal municipality municipalities corporation corporations cooperation of formed any act by department departments ministry organisation organisations organization organizations board boards
similar nature in for the be is are will with from company companies statutory institution institutions improvement trust trusts""".split())
_PRIVATE_NO_RE = re.compile(r"\b(?:not|never|no|non|neither|nor|excluding|except|other\s+than|exclud\w*|disregard\w*|ignor\w*|reject\w*|inadmissible|unacceptable|ineligible)\b", re.I)
_PRIVATE_OK_RE = re.compile(r"\bprivate\b[^.;]{0,80}?\b(?:tds|26\s*as|consider|accept|also)", re.I)


# "for any Central Govt. / State Govt. / PSU": a list of public bodies and nobody else.
_GOVT_LIST_RE = re.compile(r"\b(?:for|with|in|under|of|from)\s+(?:any\s+)?(?:the\s+)?(?:(?:(?:central|state|union)\s+)?(?:semi\s*-?\s*)?(?:govt|government)\.?\s*(?:/|,|or|and)\s*){1,3}(?:\w+\s+){0,2}?(?:psus?|public\s+sector|(?:govt|government)\b)", re.I)


# "ending previous day of last date of submission of tender"
_ENDS_AT_BID_RE = re.compile(r"\b(?:ending|ended|as\s+on|upto|up\s+to|till|reckoned\s+from|prior\s+to|before)\s+(?:on\s+)?(?:the\s+)?(?P<before>(?:previous\s+day|day\s+(?:before|prior\s+to|preceding))\s+(?:of\s+|to\s+)?(?:the\s+)?)?"
                             r"(?:original\s+)?(?:last\s+|closing\s+|due\s+)?(?:date|day)\s+(?:of|for)\s+(?:the\s+)?(?:(?:bid|tender|offer)s?\s+)?(?:submission|receipt|closing|opening)(?:\s+of\s+(?:the\s+)?(?:bid|tender|offer)s?)?", re.I)
_ENDS_LAST_MONTH_RE = re.compile(r"\b(?:ending|ended|upto|up\s+to|till)\s+(?:on\s+)?(?:the\s+)?last\s+day\s+of\s+(?:the\s+)?month\s+(?:immediately\s+)?(?:previous|preceding|prior)\s+(?:to\s+)?(?:the\s+)?(?:one\s+|month\s+)?"
                                 r"(?:in\s+which\s+)?(?:the\s+)?(?:(?:bids?|tenders?|applications?|offers?)\s+(?:is|are|were|was|has\s+been|have\s+been)\s+invited|(?:of\s+)?(?:invitation|publication)(?:\s+of\s+(?:the\s+)?(?:bids?|tenders?|nit))?)", re.I)


_FY_LIST = r"(?:f\.?\s*/?\s*y\.?\s*)?20\d\d\s*[-–/]\s*(?:20)?\d\d(?:\s*(?:to|till|upto|,|&|and|-|–)\s*(?:f\.?\s*/?\s*y\.?\s*)?20\d\d\s*[-–/]\s*(?:20)?\d\d)*"
# "in the last 7 financial years (2015-16 to 2021-22)", "during financial year F.Y. 2023-24"
_IN_YEARS_RE = re.compile(rf"(?:\byears?\s*[,:(\[]*\s*(?:i\.?\s*e\.?\s*[,:(\[-]*\s*)?|\b(?:in|during)\s+(?:the\s+)?(?:financial\s+)?(?:years?\s+)?){_FY_LIST}", re.I)
_THIS_YEAR_TOO_RE = re.compile(r"\bcurrent\s+(?:f\.?\s*y\b|financial\s+year)", re.I)
# "ending last day of the month of December 2020"
_MONTH_END_RE = re.compile(r"\b(?:ending|ended|upto|up\s+to|till)\s+(?:on\s+)?(?:the\s+)?last\s+day\s+of\s+(?:the\s+)?(?:month\s+of\s+)?(?P<m>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s*(?P<y>20\d\d)", re.I)


# "/the works completed up to previous day of the last date of submission of tenders shall also be considered": a later end, nothing else.
_LATE_WORKS_RE = bounded(r"/?\s*\b(?:the\s+)?works?\s+completed\s+(?:up\s*to|till)\s+(?:the\s+)?(?:previous\s+day\s+of\s+)?(?:the\s+)?last\s+date\s+(?:of|for)\s+(?:the\s+)?(?:submission|receipt)\s*(?:\([^()]*\)\s*)?(?:of\s+(?:the\s+)?(?:tenders?|bids?|applications?)\s*)?(?:shall|will)\s+also\s+be\s+considered\b", re.I)


# "completed after 01.04.2024": the period starts on a written date.
_DONE_AFTER_RE = re.compile(r"\bcomplet\w+\s+(?P<how>on\s+or\s+after|after|since)\s+(?:the\s+)?(?P<day>\d{1,2}[./-]\d{1,2}[./-]20\d\d|\d{1,2}(?:st|nd|rd|th)?\s+[a-z]{3,9}\.?,?\s+20\d\d)", re.I)


_DAY = r"(?:\d{1,2}[./-]\d{1,2}[./-]20\d\d|\d{1,2}(?:st|nd|rd|th)?\s+[a-z]{3,9}\.?,?\s+20\d\d)"
_BETWEEN_RE = re.compile(rf"\b(?:complet\w+(?:\s+works?)?|(?<=years)\s*,?|period\s+(?:shall|will|is\s+to)\s+be|works?\(?s?\)?\s+(?:shall|will)\s+be)\s+(?:between|from|during|commencing\s+(?:on|from)|starting\s+(?:on|from))\s+{_DAY}\s+(?:and|to|till|upto)\s+(?:ending\s+(?:on\s+)?)?{_DAY}(?:\s+(?:shall|will)\s+only\s+be\s+considered\b)?", re.I)
# "during the last 7 years as on November 30, 2025"
_YEARS_AS_ON_RE = re.compile(rf"\byears?\s*,?\s*(?:as\s+on|as\s+of|upto|up\s+to|till)\s+(?:the\s+)?(?P<day>{_DAY}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+20\d\d)", re.I)


# "Only road works finished on or before 31 October 2026 will be considered."
_CUTOFF_RE = re.compile(r"\b(?:works?|contracts?|projects?|orders?)\s+(?:finished|completed|done|executed)\s+(?:on\s+or\s+before|not\s+later\s+than|by|up\s*to|till|before)\s+(?:the\s+)?(?P<day>[\w.,/ -]{4,20}?20\d\d)", re.I)


_CUTOFF_SAID_RE = re.compile(r"\b(?:only\s+)?(?:\w+\s+){0,2}" + _CUTOFF_RE.pattern + r"(?:\s+(?:will|shall)\s+(?:only\s+)?be\s+(?:considered|counted|accepted|eligible))?", re.I)


def _windows(text: str, ctx: Context, years: int) -> list[tuple[date, date]]:
    """The look-back period(s), none of which runs past a last day the clause sets for the works themselves."""
    spans = _look_back(text, ctx, years)
    if not (cut := _CUTOFF_RE.search(text)) or not (day := find_dates(cut.group("day"))):
        return spans
    return [(start, min(end, day[0].date())) for start, end in spans]


def _look_back(text: str, ctx: Context, years: int) -> list[tuple[date, date]]:
    """
    The look-back period(s) to test. The period ends on the date the clause gives, or on the last day of the month
    before bids are invited. When the invitation date is unknown the period is tested for a tender invited in the
    closing month and up to three months earlier: a work must fall in both to count.
    """
    m = re.search(r"\bending\b[^;]{0,60}", text, re.I)
    dates = find_dates(m.group(0)) if m else []
    if not dates and (on := _YEARS_AS_ON_RE.search(text)):
        dates = find_dates(on.group("day"))
    if (after := _DONE_AFTER_RE.search(text)) and ctx.tender.bid_date and (day := find_dates(after.group("day"))):
        return [(day[0].date() + timedelta(days=1 if after.group("how").lower() == "after" else 0), ctx.tender.bid_date)]
    if (span := _BETWEEN_RE.search(text)) and len(ends := find_dates(span.group(0))) == 2 and ends[0] < ends[1]:
        return [(ends[0].date(), ends[1].date())]
    if not dates and ctx.tender.bid_date and (day := _ENDS_AT_BID_RE.search(text)):
        end = ctx.tender.bid_date - timedelta(days=1 if day.group("before") else 0)
        return [(date(end.year - years, end.month, min(end.day, 28)) + timedelta(days=1), end)]
    if (fys := named_financial_years(text)) and _IN_YEARS_RE.search(text) and (len(fys) == years or len(fys) == 1):
        return [(date(min(fys) - 1, 4, 1), ctx.tender.bid_date if ctx.tender.bid_date and _THIS_YEAR_TOO_RE.search(text) else date(max(fys), 3, 31))]
    if (month := _MONTH_END_RE.search(text)):
        first = datetime.strptime(f"1 {month.group('m')[:3]} {month.group('y')}", "%d %b %Y").date()
        return [rules._window(first + timedelta(days=32), years)]
    if ctx.tender.bid_date and _LATE_WORKS_RE.search(text):
        ends = [w[1] for w in _look_back(_LATE_WORKS_RE.sub(" ", text), ctx, years)]
        return [(rules._window(e, years)[0], ctx.tender.bid_date) for e in ends]
    if dates:
        end = dates[0].date()
        after = end + timedelta(days=1)
        return [(date(after.year - years, after.month, min(after.day, 28) if after.month == 2 else after.day), end)]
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


# "Cement concrete roads will not be considered", "Experience of water treatment plants shall not be counted"
_BARRED_RE = re.compile(r"^(?:the\s+)?(?:experience\s+(?:of|in)\s+|works?\s+(?:of|like|such\s+as)\s+)?(?P<x>[\w\s/&()-]{3,90}?)\s+(?:works?\s+|experience\s+)?(?:shall|will|are|is)\s+not\s+(?:be\s+)?(?:considered|accepted|counted|eligible|treated|similar|covered|included|allowed)\b(?:\s+(?:as|for|towards)\s+[^.;]{0,60})?\W*$", re.I)
_BARRED_PLAIN = set("the of and or for in works work experience construction any only similar completed executed projects project such all a an type nature laying".split())
_ACRONYMS = (("wtp", "water treatment plant"), ("stp", "sewage treatment plant"), ("etp", "effluent treatment plant"), ("rob", "road over bridge"), ("rub", "road under bridge"), ("cc", "cement concrete"), ("rcc", "reinforced cement concrete"),
             ("di", "ductile iron"), ("esr", "elevated service reservoir"), ("gsr", "ground service reservoir"), ("oht", "over head tank"), ("dg", "diesel generator"), ("sitc", "supply installation testing commissioning"),
             ("vup", "vehicular underpass"), ("led", "light emitting diode"), ("o&m", "operation maintenance"), ("bt", "bituminous"))


def _spelled(text: str) -> set[str]:
    """The words of a work's name, with the usual short forms written out and the written-out ones shortened."""
    t = " ".join(re.findall(r"o&m|[a-z]{2,}|[ऀ-ॣ]{2,}", text.lower()))
    words = set(t.split())
    for short, full in _ACRONYMS:
        if short in words:
            words |= set(full.split())
        elif all(residue.singular(x) in t or x in words for x in full.split()) and full.split()[0] in words:
            words.add(short)
    return words | {residue.singular(x) for x in words}


_UNITS = frozenset("mld mw kw kva kv km kms lane tph tpd tph mtr mm cum sqm nos no".split())


def _mainly(name: str, words: list[str]) -> bool:
    """The name opens with one of the words: "Repair of road" is repair, "Construction of road with repair of drains" is not."""
    first = next((x for x in re.findall(r"[a-z]{2,}", name.lower()) if x not in _BARRED_PLAIN and x not in _UNITS), "")
    spelled = {first, *next((full.split() for short, full in _ACRONYMS if short == first), ())}
    return bool({residue.singular(x) for x in spelled} & {residue.singular(w) for w in words})


def _barred(text: str, name: str) -> bool:
    """The clause says that works of this very kind do not count."""
    mine = _spelled(name)
    for s in sentences(text):
        if (m := _BARRED_RE.match(s)) and (named := [x for x in re.findall(r"[a-z]{2,}", m.group("x").lower()) if x not in _BARRED_PLAIN]):
            if all(x in mine or residue.singular(x) in mine for x in named) and _mainly(name, named):
                return True
            # "cement concrete roads and paver block works are not similar": each of the two is shut out
            for kind in re.split(r",|\band\b", m.group("x"), flags=re.I):
                own = [x for x in re.findall(r"[a-z]{2,}", kind.lower()) if x not in _BARRED_PLAIN]
                if len(own) > 1 and "/" not in kind and all(x in mine or residue.singular(x) in mine for x in own) and _mainly(name, own):
                    return True
    return False


def _maybe_barred(text: str, name: str) -> str | None:
    """The clause leaves out several kinds ("temporary / semi permanent works") and the name shows one of them."""
    mine = _spelled(name)
    for s in sentences(text):
        if m := _BARRED_RE.match(s):
            for kind in re.split(r"/|,|&|\band\b|\bor\b", m.group("x"), flags=re.I):
                named = [x for x in re.findall(r"[a-z]{2,}", kind.lower()) if x not in _BARRED_PLAIN]
                if named and all(x in mine or residue.singular(x) in mine for x in named):
                    return squash(kind)
    return None


def _count_work(w: CompanyWork, text: str, spec: Any, windows: list[tuple[date, date]], need: work_nature.Nature,
                ctx: Context, sub_rule: str, definitions: list[str], sizes: work_size.Needed, jv_rule: str) -> _Counted | None:
    """None when the work can never count: still running, outside a stated period, too small, or of a kind the clause shuts out."""
    why: list[str] = []
    if w.status == "ongoing":
        return None
    if not w.hypothetical and (_barred(text, w.name) or work_nature.outside(w.name, w.category, definitions)):
        return None
    if sizes.sizes and not sizes.unclear and not w.hypothetical:
        big, reason = work_size.compare(sizes.sizes, w.name)
        if big is False:
            return None
        if big is None:
            why.append(reason)
    if not w.hypothetical and (word := _maybe_barred(text, w.name)):
        why.append(f"the clause does not count “{word}” works and the name of this work mentions it")
    if w.status == "substantial" and not _SUBSTANTIAL_RE.search(text):
        why.append("it is substantially complete, not complete")
    value = full = float(w.value_inr)
    if w.role == "jv":
        if jv_rule == "no":
            return None
        if w.share_pct and 0 < w.share_pct <= 100:
            value = full * w.share_pct / 100
        else:
            why.append("it was done in a joint venture and your share is not entered")
        if jv_rule == "stated":
            why.append("it was done in a joint venture and the clause has its own terms for such works")
        if jv_rule == "share" and w.share_pct:
            full = value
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
            if spec.window_stated or _DONE_AFTER_RE.search(text) or _BETWEEN_RE.search(text):
                return None
            why.append(f"it was completed more than {spec.window_years} years ago")
        elif not all(inside):
            why.append("its completion is close to the edge of the period; add the exact date")
    similar, reason = work_nature.compare(w.name, w.category, need, bool(work_nature.nature_of(ctx.tender.title).repair) and not re.search(r"\bnew\b", " ".join(definitions), re.I))
    if not similar and (not need.kinds or not work_nature.nature_of(w.name).kinds - {"civil"}) and work_nature.same_words(w.name, definitions[0] if definitions else ctx.tender.title):
        similar = True
    if not similar and work_nature.same_thing(w.name, definitions[0] if definitions else ctx.tender.title, ctx.tender.title):
        similar = True
    if not similar and not w.hypothetical:
        why.append(reason)
    elif not w.hypothetical and (word := _missing_special(text, w.name)):
        why.append(f"the clause asks for “{word}” and the name of this work does not show it")
    if not w.hypothetical and (asked := work_client.kind_asked(text)) and not asked[1].search(w.client or ""):
        why.append(f"the clause counts work done for {asked[0]} and the client's name does not show that")
    if not w.hypothetical and (place := clause_company.work_place(text)) is not None:
        inside_it = place.takes(clause_company.known_place(w.name, w.client))
        if inside_it is False:
            return None
        if inside_it is None:
            named = " or ".join(p.title() for p in sorted(place.states or place.near))
            why.append(f"the clause counts works done in {named}{'' if place.whole else ' and other places it names'}, and we cannot tell that this work was done there")
    private = " ; ".join(s for s in sentences(text) if re.search(r"\bprivate\b", s, re.I))
    refused = bool(private) and bool(_PRIVATE_NO_RE.search(private)) and not _PRIVATE_OK_RE.search(re.sub(r"\bnot\s+(?:be\s+)?\w+", " ", private))
    if not w.hypothetical and not work_client.is_public(w.client):
        listed = any(_GOVT_LIST_RE.search(s) for s in sentences(text)) and not re.search(r"\bprivate|\bcompan|\breputed|\bprefer|\blimited\b|\borgani[sz]ation|\binstitution", text, re.I)
        if (refused or listed or _GOVT_RULE_RE.search(text)) and (refused or not _PRIVATE_OK_RE.search(text)) and work_client.is_private(w.client):
            return None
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


_NUMBER = r"(?:0?(\d)(?:\s*\(\s*\w+\s*\))?|(one|two|three|four|five))"


# "and, besides that, one more road work of Rs. 4 crore": both are wanted, beyond doubt
_ONE_MORE_RE = re.compile(r"\band\b[\s,]*(?:(?:besides|in\s+addition(?:\s+to)?|over\s+and\s+above|apart\s+from)\s*(?:that|this|it)?[\s,]*)?(?:at\s*least\s+)?(?:one|another|a)\s+(?:more|other|further|separate|second)\b", re.I)
_OR_NEXT_RE = re.compile(r"\bor\b[\s,:;)\]-]*(?:\(?[ivxa-d\d]{1,3}[.)]\s*)?(?:at\s*least\s+)?(?:one|two|three|four|[1-4])\b(?!\s*(?:years?|months?|days?|%))", re.I)


def _joined(text: str, spec: Any) -> bool:
    """The clause wants every listed option, or may want it: "one work of 80% AND at least two works of 40%"."""
    if spec.assumed or len(spec.options) < 2:
        return False
    if len(_OR_NEXT_RE.findall(text)) >= len(spec.options) - 1:       # "a. One order ... OR b. Two orders ... OR c. Three orders"
        return False
    text = re.sub(r"\(\s*(?:rs\.?|rupees|inr|indian)[^()]*\)", " ", text, flags=re.I)       # "(Rupees three crore and four lakh only)"
    if re.search(rf"(?:{_AND_RE})[\s,]*(?:\(?[ivxa-d\d]{{1,3}}\)\s*)?(?:[a-z]+\s+){{0,6}}?(?:one|two|three|four|single|[1-4])\b(?!\s*\)?\s*(?:of\s+the|(?:[a-z]+\s+){{0,2}}years?|months?))", text, re.I):
        return True
    # The usual ladder (three smaller, two middling, one large) is a choice even when the word "or" is missing.
    ladder = sorted(spec.options, key=lambda o: o.count)
    bars = [o.threshold(spec.base_inr) for o in ladder]
    return not _OR_RE.search(text) and not (len({o.count for o in ladder}) == len(ladder) and bars == sorted(bars, reverse=True))


_ALONE_RE = re.compile(rf"\b(?:at\s*least|minimum(?:\s+of)?|not\s+less\s+than)\s+{_NUMBER}\s+(?:separate|different|distinct|such|similar|nos?\.?|numbers?\s+of)?\s*(?:similar\s+)?(?:works?|contracts?|orders?|projects?|assignments?)\b(?!\s+(?:each|of\s+(?:value|rs)|costing|valu))", re.I)


def _count_alone(solo: str, own: str, texts: list[str]) -> int | None:
    """"At least 3 separate works for ...", with no value here or in any other line on past works: the count is the condition."""
    m = _ALONE_RE.search(solo)
    others = [s for t in texts for s in sentences(t) if s not in own and re.search(r"\bsimilar\b|\bworks?\s+experience\b", s, re.I)]
    if not m or rules.find_amounts(own) or re.search(r"\d\s*%|per\s*cent", own, re.I) or any(rules.find_amounts(s) or re.search(r"\d\s*%", s) for s in others):
        return None
    return clause_company.number(m.group(1) or m.group(2))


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
_SIMILAR_WORDS = {"construction", "testing", "laid", "constructed", "providing", "laying", "execution", "new", "sitc", "treated"}
_KIND_WORDS = "|".join(sorted({x for v in _GENERIC.values() for x in v.split()} | {"civil", "highway", "highways", "culvert", "culverts", "flyover", "flyovers"}, key=len, reverse=True))
_ANY_KIND_RE = re.compile(rf"\b(?:{_KIND_WORDS})\b(?:\s+works?)?(?:\s*(?:,|/|\bor\b|,\s*or\b)\s*(?:{_KIND_WORDS})\b(?:\s+works?)?)+(?!\s*(?:,\s*)?(?:and\b|&))", re.I)
_GOVT_WORDS_RE = re.compile(r"\b(?:for|in|with|under|of|from|by)\s+(?:any\s+)?(?:the\s+)?(?:(?:central|state|semi|local|public|sector|govt|government|governments|psus?|undertakings?|autonomous|departments?|bod(?:y|ies)|"
                            r"organi[sz]ations?|authorit(?:y|ies))\b[\s,./&()-]*(?:(?:or|and)\s+)?(?:any\s+(?:other\s+)?(?=govt|government|public))?(?!of\b)){1,14}", re.I)
# "in MCGM / Semi Govt. / Govt.": the buyer's own name at the head of such a list.
_NAMED_GOVT_RE = re.compile(r"\b(?:in|with|for|under|of)\s+(?-i:[A-Z]{3,8})\s*[/,]\s*(?=(?:semi|govt|government|public|central|state|psu))", re.I)
_NAMED_GOVT_LIST_RE = re.compile(_NAMED_GOVT_RE.pattern + r"(?:(?:central|state|semi|local|public|sector|govt|government|psus?|undertakings?|departments?|bod(?:y|ies)|organi[sz]ations?)\b[\s,./&()-]*(?:or\s+)?)+", re.I)
_CLIENT_OF = r"any|other|central|state|semi|public|sector|local|autonomous|reputed|leading|premier|national|educational|research|academic|technical|scientific|govt\.?|government"
_CLIENT = (rf"(?:(?:{_CLIENT_OF})(?:\s*[-/]\s*|\s+))*(?:(?:govt|government)s?\b\.?(?:\s+of\s+(?:india|nct\s+of\s+delhi)\b)?|municipalit(?:y|ies)\b|psus?\b|sebs?\b|undertakings?\b|sectors?\b|bod(?:y|ies)\b|departments?\b|organi[sz]ations?\b|institut(?:e|ion)s?\b|universit(?:y|ies)\b|colleges?\b|private\s+(?:sector\s+)?compan(?:y|ies)\b|public\s+sector\s+(?:compan(?:y|ies)|enterprises?|units?|corporations?)\b|banks?\b|(?-i:[A-Z]{{3,8}}[a-z]?)\b)"
           r"(?:\s+of\s+repute\b)?(?:\s+of\s+(?:the\s+)?(?:govt|government)s?\b\.?(?:\s+of\s+(?:india|nct\s+of\s+delhi)\b)?)?"
           r"(?:\s+(?:departments?|bod(?:y|ies)|organi[sz]ations?|undertakings?|institutions?)\b)*")
# "for any project/station of NTPC/SEBs/Govt./Semi-Govt./PSU", "BMC /Semi Govt. /Govt. & Public Sector Organizations"
_CLIENT_LIST_RE = re.compile(rf"(?:\b(?:for|in|to|with|of|at|under)\s+)?(?:any\s+)?(?:(?:project|station|unit|site)s?(?:\s*/\s*(?:project|station|unit|site)s?)*\s+(?:of|in)\s+)?{_CLIENT}(?:(?:\s*(?:/|,|&|\band\b|\bor\b|\b(?:like|such\s+as|viz\.?|namely)\b))+\s*(?:{_CLIENT}|(?:any\s+)?(?:(?:large|big|reputed)\s+)?hospitals?\b|R\s*&\s*D\s+organi[sz]ations?\b))+(?<=[a-zA-Z.])(?:\s*,?\s*etc\b\.?)?", re.I)
_INSTITUTE = r"(?:(?:large|reputed|big|size|sized|educational|research|academic|autonomous|residential|technical|medical|central|state|government|govt)\s+)*(?:institut(?:e|ion)s?|universit(?:y|ies)|colleges?|schools?|autonomous\s+bod(?:y|ies))"
_INSTITUTES_RE = re.compile(rf"\b(?:at|in|for|with|of)\s+(?:an?\s+|any\s+)?{_INSTITUTE}(?:\s*(?:/|,|\bor\b|\band\b|&)\s*{_INSTITUTE})*", re.I)
_ANY_PUBLIC_RE = re.compile(r"\b(?:govt|government|psus?|sebs?|undertakings?|public\s+sector|departments?|bod(?:y|ies))\b", re.I)


def _client_lists(text: str, works: list[CompanyWork]) -> list[str]:
    """
    Lists of clients that every counted work answers. A list that takes any public body is answered by a public client; one
    that holds teaching and research institutes only is answered by such an institute. Capital letters alone ("STP, ETP")
    are no client.
    """
    out = []
    for m in _CLIENT_LIST_RE.finditer(text):
        said = m.group(0)
        if _ANY_PUBLIC_RE.search(said) or work_client.is_institute(said) and all(work_client.is_institute(w.client) for w in works):
            out.append(said)
    return out


_BARE_COUNT_RE = re.compile(r"\b(?:one|two|three|four|five|1|2|3|4|5)\b", re.I)


def _name_words(w: CompanyWork) -> set[str]:
    """What the name and the kind of a work show about it."""
    kinds = work_nature.nature_of(w.name).kinds or work_nature.nature_of(w.category).kinds
    if w.hypothetical:
        return {x for v in _GENERIC.values() for x in v.split()} | {"civil"}
    words = _spelled(w.name)
    words |= {x for k in kinds for x in _GENERIC.get(k, "").split()}
    if kinds & work_nature.CIVIL:
        words.add("civil")
    return {residue.singular(x) for x in words} | words


# "(including Earthwork of Canals and structures such as CD works, Falls, etc.)": an open list of examples widens a definition.
_EXAMPLES_RE = re.compile(r"\((?:including|such\s+as|like|e\.?\s*g\.?|viz\.?)\b(?:[^()]|\([^()]*\))*\betc\b[^()]*\)|\b(?:such\s+as|like)\b[^().;]*\betc\b\.?", re.I)


_E_AND_M_RE = re.compile(r"\b(?:and\s+|&\s*)?(?:e\s*&\s*m|electrical\s*(?:&|and)\s*mechanical)\b", re.I)


def _definition_left(text: str, words: set[str]) -> list[str]:
    """What a definition of similar work asks for that the matched works do not show. One item of an "or" list is enough."""
    text = _EXAMPLES_RE.sub(" ", text)
    # The object of the definition only: what follows the first full stop is another sentence.
    text = bounded(r"\s+(?:shall|will)\s+(?:only\s+)?be\s+(?:treated|considered|taken|deemed)\s+as\s+similar\s+works?\b", re.I).sub("", text)
    first = re.sub(r"\b(?:any|all)\s+(?:(?:type|kind)s?\s+of\s+)?(?=\w+\s+works?\b)", "", (sentences(text) or [text])[0], flags=re.I)
    # “Security audit of websites / mobile applications” in coastal areas: what follows the quoted kind goes with all of it.
    first, _, after = first.partition("”") if "”" in first else (first, "", "")
    parts = re.split(r"\b(?:including|along\s+with|together\s+with|with|having)\b", first, maxsplit=1, flags=re.I)
    head = parts[0]
    left = lambda s: residue.leftover(s, ["similar_work"], words=words | _SIMILAR_WORDS)  # noqa: E731
    items = [i for i in re.split(r",|/|\bor\b|\band/or\b", head, flags=re.I) if i.strip()]
    # "roads / drains / culverts works in this district": what trails the list goes with every item of it.
    trail = re.search(r"\bworks?\s+((?:in|for|from|under|using|through|against|on|to|exclusively|at|by|after|with|as|of\s+(?:an?\s+)?\w+\s+nature)\b.*)$", items[-1], re.I) or re.search(r"\w[”\"’']?\s+((?:in|at|under|using|through|exclusively|from|done|executed)\b.*)$", items[-1], re.I) if len(items) > 1 else None
    if trail:
        items[-1] = items[-1][:trail.start(1)]
    if len(items) > 1:
        items = [j for i in items for j in re.split(r"\band\b|&", i, flags=re.I) if j.strip()]
    shown = {residue.singular(x) for x in words}
    out = [] if any(not left(i) and any(residue.singular(x) in shown for x in re.findall(r"[a-zऀ-ॣ]{2,}", i.lower())) for i in items) else (left(head) or [squash(head)[:120]])
    if trail:
        out += left(trail.group(1))
    if after.strip(" .,;:)"):
        out += left(after)
    if len(parts) > 1:
        out += residue.leftover(first[len(head):], ["similar_work"], words=words | _SIMILAR_WORDS)
    return out


# "Works of similar nature shall be understood as ...": a definition in other words than the usual "similar work means".
_DEFINES_RE = re.compile(r"\bsimilar\b[^.;]{0,50}?\b(?:means?|meant|mean|defin\w*|denot\w*|refers?|includes?|compris\w*|constru\w*(?!ction)|impl(?:y|ies)|signif\w*|understood|interpret\w*|covers?|consists?|"
                         r"are\s+those|i\.?\s?e|viz|shall\s+be\s+(?:taken|treated|deemed|considered\s+(?:as|to))|only\s+those)\b", re.I)


def _size_words(text: str, s: work_size.Size) -> re.Pattern:
    """The words around a size the matched works were compared with: "having capacity of not less than 160 KVA"."""
    quote = r"\s+".join(re.escape(x) for x in text[s.start:s.end].split()) if text[s.start:s.end].strip() else r"(?!)"
    return re.compile(rf"(?:\b(?:of|with|having|a|an|the|and|for|in|total|minimum|min|at\s*least|not\s+less\s+than|no\s+less\s+than|capacity|span|length|dia|diameter|size|area|built\s*-?\s*up|plinth|rated|rating)\b[\s.]*)*{quote}"
                      r"(?:[\s,]*\b(?:or\s+(?:above|more|higher)|and\s+(?:above|more)|dia(?:meter)?|span|length|long|capacity|in\s+length|size|each)\b)*", re.I)


_ONE_GOVT_RE = bounded(r",?\s*\b(?:(?:out\s+)?of\s+which|and|both|them)?\s*,?\s*(?:at\s*least\s+)?one\s+(?:work\s+)?(?:must|should|shall)\s+(?:be|have\s+been)\s+(?:for|with|in)\s+(?:a\s+|any\s+)?(?:government|govt\.?)(?:\s+(?:department|body|organi[sz]ation|client))?", re.I)
# "no enhancement for later years is allowed"
_NO_RAISE_RE = re.compile(r"\b(?:and\s+)?no\s+(?:enhancement|escalation|updation|indexation)\b[^.;]*", re.I)


_PERIOD_OF_RE = re.compile(rf"\b(?:the\s+)?(?:said\s+)?period\s+of\s+{clause_company._N}\s*years\b", re.I)
_AND_THIS_YEAR_RE = re.compile(r"(?:\bi\.?\s*e\.?,?\s*)?\bthe\s+current\s+(?:financial\s+)?year\s+and\s+(?:the\s+)?(?:last|previous|preceding)\s+(?P<n>\d|one|two|three|four|five|six|seven)\s+(?:financial\s+)?years?(?:\s*\(\s*ending\s+(?:month\s+of\s+)?march(?:\s+prior\s+to\s+(?:the\s+)?(?:bid|tender)\s+opening)?\s*\))?", re.I)


def _client_words(text: str, works: list[CompanyWork]) -> list[Any]:
    """What a clause says of the clients the works were done for, as far as every one of these works answers it."""
    out: list[Any] = []
    if works and all(work_client.is_public(w.client) for w in works):
        out += [re.compile(r"(?:शासकीय|सरकारी)(?:\s*/\s*अर्[धद्]*\s*-?\s*(?:शासकीय|सरकारी))?\s+विभाग(?:ों)?(?:\s+में)?"), _GOVT_WORDS_RE, _NAMED_GOVT_LIST_RE, *_client_lists(text, works), _OR_PRIVATE_RE]
    if works and all(work_client.is_institute(w.client) for w in works):
        out.append(_INSTITUTES_RE)
    return out


_OR_PRIVATE_RE = re.compile(r"\b(?:or|/|and/or)\s*(?:any\s+|for\s+|in\s+)?(?:reputed\s+)?private\s+(?:limited\s+|ltd\s+)?(?:organi[sz]ations?|compan(?:y|ies)|sector|firms?|bod(?:y|ies)|clients?|parties)\b", re.I)


def _answered(row: Evaluation, solo: str, own: str, texts: list[str], spec: Any, sub_text: list[str], works: list[CompanyWork], sizes: work_size.Needed) -> None:
    """Tell the leftover check what the matched works answer, and add what a definition elsewhere in the tender still asks."""
    row.words, row.unread = set.intersection(*(_name_words(w) for w in works)) if works else set(), []
    row.read = [_CUTOFF_SAID_RE, _MONTH_END_RE, _LATE_WORKS_RE, _WHO_BIDS_RE, _ENDS_AT_BID_RE, _ENDS_LAST_MONTH_RE, _BETWEEN_RE, _NO_RAISE_RE, _DONE_AFTER_RE, re.compile(r"\bending\s+(?:on\s+)?(?:the\s+)?\d{1,2}(?:[./-]\d{1,2}[./-]|(?:st|nd|rd|th)?\s*(?:of\s+)?(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[\s.,]*)20\d\d", re.I), _ANY_KIND_RE if any(
        x in row.words for m in _ANY_KIND_RE.finditer(solo) for x in re.findall(r"[a-z]+", m.group(0).lower()) if x not in ("work", "works", "or")) else ""]
    for m in _PERIOD_RE.finditer(solo):
        if window_years(m.group(0)) == spec.window_years:
            row.read.append(m.group(0))
    row.read += [m.group(0) for m in _PERIOD_OF_RE.finditer(solo) if clause_company.number(m.group(1)) == spec.window_years]
    row.read += [re.sub(r"^\w+\s*,?\s*", "", m.group(0)) for m in _YEARS_AS_ON_RE.finditer(solo)]
    if (fys := named_financial_years(solo)) and _IN_YEARS_RE.search(solo) and (len(fys) == spec.window_years or len(fys) == 1):
        row.read += [re.compile(r"\b(?:in|during)\s+(?:the\s+)?financial\s+years?\s+(?=f\.?\s*y|20)", re.I), bounded(rf"(?:\bi\.?\s*e\.?\s*,?\s*)?[(\[]?\s*{_FY_LIST}", re.I)]
    # "over the last three years i.e. the current financial year and the last three financial years"
    row.read += [m.group(0) for m in _AND_THIS_YEAR_RE.finditer(solo) if clause_company.number(m.group("n")) == spec.window_years]
    row.read += [bounded(r"\s+\S+$").sub("", m.group(0)) for m in YEARS_PRIOR_RE.finditer(solo) if window_years(m.group(0)) == spec.window_years]
    for s in sentences(own):
        if rules._ESC_RE.search(s) and spec.escalation_stated:
            row.read.append(s)
            row.unread += _raising_left(s) if not rules.find_amounts(s) else []
        elif re.search(r"\bprivate\b", s, re.I) and not _BARE_COUNT_RE.search(s) and not rules.find_amounts(s) and len(sentences(own)) > 1:
            row.read.append(s)              # a government client answers any term for private works
        elif s in sub_text and all(w.role == "prime" or w.role == "jv" and w.share_pct for w in works) and not _BARE_COUNT_RE.search(s):
            row.read.append(s)
        elif works and _BARRED_RE.match(s):
            row.read.append(s)              # none of the counted works is of the kind it shuts out
        elif _GOVT_RULE_RE.search(s) and set(re.findall(r"[a-z]+", s.lower())) <= _GOVT_TERMS and all(work_client.is_public(w.client) for w in works):
            row.read.append(s)
    row.read.append(bounded(r",?\s*\b(?:whether|either)\s+as\s+(?:an?\s+)?(?:main|prime|principal)\s+contractors?\s+or\s+(?:as\s+)?(?:an?\s+)?sub\s*-?\s*contractors?\b", re.I))       # lets more works in
    if any(work_client.is_public(w.client) for w in works):
        row.read.append(_ONE_GOVT_RE)
    if works and not sizes.unclear:
        row.read += [_size_words(solo, s) for s in sizes.sizes]
    if not works:       # a list of clients only narrows what counts, so it cannot undo a failure
        row.read += [_GOVT_WORDS_RE, _NAMED_GOVT_LIST_RE, *_client_lists(solo, works)]
    row.read += _client_words(solo, works)
    if works and all(work_client.is_public(w.client) for w in works):
        blank_govt = lambda d: _GOVT_WORDS_RE.sub(" ", _NAMED_GOVT_LIST_RE.sub(" ", d))  # noqa: E731
    else:
        blank_govt = lambda d: d  # noqa: E731
    # The counts that carry a figure were tested. A further count without one ("and one flyover work") was not.
    counted, bare = rules.count_phrases(solo)
    row.read += [re.compile(rf"\b0?(?:{'|'.join(re.escape(c) for c in counted)})(?![\w.])(?!\s+of\s+the\b)(?:\s*\(\s*\w+\s*\))?", re.I)] if counted and not bare else []
    row.unread += bare
    row.read.append(rules._RULE_RE)
    if not works:       # a definition only narrows what counts, so it cannot undo a failure
        row.read += [s for s in sentences(own) if work_nature.similar_work_definition(s) and not rules.find_amounts(s)]
        return
    definitions = []
    blank = lambda d: re.sub("|".join(_size_words(d, s).pattern for s in work_size.sizes(d)) or r"(?!)", " ", d, flags=re.I) if not sizes.unclear else d  # noqa: E731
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
        for w in works:         # one work may show one item of an "or" list and the next work another
            row.unread += _definition_left(blank_govt(blank(_E_AND_M_RE.sub(" ", d) if _E_AND_M_RE.search(w.name) else d)), _name_words(w))
        row.read.append(re.compile(r"\bsimilar\s+(?:nature\s+(?:of\s+)?)?(?:completed\s+)?works?\b[^.;]{0,40}?\b(?:means?|shall\s+mean|(?:is|are)\s+defined\s+as|refers?\s+to|includes?|:)", re.I))
    row.words |= _SIMILAR_WORDS


# "80% capacity (MLD)", "60% of the length": a share of the size of this work.
_SIZE_SHARE_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)\s*(?:of\s+)?(?:the\s+)?(?:(?:plant|design|designed|installed|total|proposed|tendered|required)\s+){0,2}(capacity|length|quantity|area|size)\b", re.I)


def _by_size(req: Any, solo: str, own: str, ctx: Context, spec: Any, unit: work_size.Size, texts: list[str], definitions: list[str]) -> Evaluation:
    """Similar work measured by size: the same options and period, with each work's size in the place of its value."""
    k = 1000        # whole numbers: litres of an MLD, watts of a KW
    works = [replace(w, value_inr=max((s.value for s in work_size.sizes(w.name) if s.what == unit.what), default=0) * k) for w in ctx.company.works]
    options = [rules.SimilarWorkOption(o.count, amount_inr=int(round(unit.value * k * o.pct / 100))) for o in spec.options if o.pct]
    size = lambda v: work_size.Size(unit.what, v / k).label  # noqa: E731
    row = Evaluation("NEEDS_REVIEW", "similar_work", confirmable=True, need="; or ".join(
        f"{o.count} work{'s' if o.count > 1 else ''} of {size(o.amount_inr)}{' each' if o.count > 1 else ''}" for o in sorted(options, key=lambda o: o.count)))
    if not ctx.company.works:
        return replace(row, status="MISSING", confirmable=False, rationale="No completed works are in your papers.", how_to_fix="Add your completed works in Company › Completed works.")
    if not options or spec.assumed:
        return replace(row, need="See clause", clause_unclear=True, rationale="The clause compares sizes in a way we could not read.", how_to_fix="Compare the size on your completion certificates with the clause.")
    at = rules.SimilarWorkSpec(options, window_years=spec.window_years, base_inr=1, window_stated=spec.window_stated)
    need = work_nature.required_nature(solo, definitions, ctx.tender.title, ctx.tender.scope)
    none = work_size.Needed([])
    counted = [c for w in works if (c := _count_work(w, solo, at, _windows(solo, ctx, at.window_years), need, ctx, "?", definitions, none, "?"))]
    row.have = f"Largest: {size(max((c.work.value_inr for c in counted), default=0))}" if any(c.work.value_inr for c in counted) else "No size shown"
    row.rationale = f"The tender asks for {row.need}, completed in the last {at.window_years} years. This work is {unit.label}."
    for o in sorted(options, key=lambda o: o.count):
        ok = [c for c in counted if c.sure is not None and c.work.value_inr >= o.amount_inr]
        if len(ok) >= o.count:
            _answered(row, solo, own, texts, at, [], [c.work for c in ok[:o.count]], none)
            row.read = [*row.read, _SIZE_SHARE_RE, re.compile(r"\(\s*(?:mld|kva|kw|mw|km|tph|tpd)\s*\)", re.I)]
            return replace(row, status="COMPLIANT", confirmable=False, rationale=f"{row.rationale} You have {o.count}.",
                           evidence=[{"kind": "work", "label": f"{c.work.name} ({size(c.work.value_inr)}, completed {c.work.latest:%Y})"[:200]} for c in ok[:o.count]])
    for o in options:
        if sum(1 for c in counted if c.work.value_inr >= o.amount_inr or not c.work.value_inr) >= o.count:
            why = next((f"“{c.work.name}”: {c.why[0]}" for c in counted if c.why and c.work.value_inr >= o.amount_inr), "the names of your works do not show their size")
            return replace(row, rationale=f"{row.rationale} You may meet it, but {why}.", how_to_fix="Compare the size on your completion certificates with the clause.")
    _answered(row, solo, own, texts, at, [], [], none)
    row.read = [*row.read, _SIZE_SHARE_RE]
    return replace(row, status="NON_COMPLIANT", confirmable=False, disqualifier=f"Similar work: {row.need} needed", shortfall={"text": f"{row.need} needed"},
                   rationale=f"{row.rationale} Your listed works are smaller or of another kind.",
                   how_to_fix="If you have finished a larger work that is not listed, add it. Otherwise a joint venture partner with that work is the usual route, if this tender allows one.")


_ADD_UP_RE = re.compile(r"\b(?:cumulative|aggregate|combined|total)\s+(?:value|cost|amount|worth)\b", re.I)


def _cumulative(text: str, spec: Any) -> int | None:
    """The bar when a clause adds the values of all works up and names no number of works."""
    figures = set(rules.find_amounts(text))
    if not (spec.assumed and _ADD_UP_RE.search(text) and len(figures) == 1 and not re.search(r"\d\s*%", text)) or rules._COUNT_RE.search(text):
        return None
    return figures.pop()


def _added_up(row: Evaluation, counted: list[_Counted], bar: int, spec: Any, solo: str, own: str, texts: list[str], sub_text: list[str], limits: work_size.Needed) -> Evaluation:
    sure, most = sum(k.sure or 0 for k in counted), sum(k.possible for k in counted)
    row.need, row.have = f"Works adding up to {fmt_inr(bar)}", f"{fmt_inr(sure)} in all"
    row.rationale = f"The tender asks for works adding up to {fmt_inr(bar)} in the last {spec.window_years} years. Yours add up to {fmt_inr(sure)}."
    works = [k.work for k in counted if k.sure is not None]
    _answered(row, solo, own, texts, spec, sub_text, works if sure >= bar else [], limits)
    row.read.append(re.compile(rf"\bof\s+{_ADD_UP_RE.pattern}|{_ADD_UP_RE.pattern}", re.I))
    if sure >= bar:
        return replace(row, status="COMPLIANT", confirmable=False, evidence=[{"kind": "work", "label": f"{w.name} ({fmt_inr(w.value_inr)}, completed {w.latest:%Y})"[:200]} for w in works[:8]])
    if most >= bar:
        why = next((f"“{k.work.name}”: {k.why[0]}" for k in counted if k.why), "one of your works is right at the limit")
        return replace(row, rationale=f"{row.rationale} You may meet it, but {why}.", how_to_fix="Open the clause and your completion certificates, then confirm.")
    gap = _short(sure, bar)
    return replace(row, status="NON_COMPLIANT", confirmable=False, shortfall=gap, disqualifier=f"Similar work: {gap['text'].lower()}",
                   how_to_fix="If you have finished other works in this period that are not listed, add them.")


# "6 करोड़ रुपये का एक समान कार्य"
_HI_MONEY_FIRST_RE = bounded(r"((?:(?:न्यूनतम|कम\s+से\s+कम)\s+)?(?:रु\.?\s*|₹\s*)?\d+(?:\.\d+)?\s*(?:करोड़|लाख)\s+(?:रुपये|रुपए|रु\.?)?\s*(?:मूल्य\s+|लागत\s+)?का)\s+((?:एक|1)\s+समान\s+(?:प्रकृति\s+का\s+)?कार्य)")
_HI_VALUE_FIRST_RE = re.compile(r"((?:अनुमानित|प्राक्कलित)\s+लागत\s+(?:का|के|की)\s+\d{1,3}\s*(?:%|प्रतिशत))\s+(?:मूल्य\s+|राशि\s+)?(?:का|के)\s+((?:एक|दो|तीन)\s+(?:समान\s+)?(?:प्रकृति\s+(?:का|के)\s+)?कार्य)")


_QUOTED_KIND_RE = re.compile(r"\b(?:works?|contracts?|jobs?|orders?|experience)\s+(?:of|in|for)\s+[“\"”](?P<d>[^“”\"]{5,200})[”\"“]", re.I)


# "similar services of providing Manpower (Sanitation/ Housekeeping) services, over the last three years"
_SIMILAR_OF_RE = re.compile(r"\bsimilar\s+(?:completed\s+)?(?:works?|services?)\s+of\s+(?P<d>(?:providing|construction|supply|supplying|laying|execution|installation)\b[^.;,]{5,120}?)(?=,|;|\.\s|\s+(?:of\s+value|costing|worth|valu\w+|during|within|in\s+the\s+last|over\s+the)\b)", re.I)


def _on_similar_works(text: str) -> list[str]:
    """The sentences that say what a similar work is, or ask for some: all that the count and the leftover check look at."""
    return [s for s in sentences(text) if re.search(r"\bsimilar\b|\bworks?\s+experience\b", s, re.I) or _DEFINES_RE.search(s) or work_nature.similar_work_definition(s)]


def _works_raised(text: str) -> list[re.Match]:
    return [m for s in sentences(text) if _RAISED_RE.search(s) and re.search(r"\bworks?\b", s, re.I) and not re.search(r"turn\s*-?\s*over", s, re.I) and (m := rules._ESC_RE.search(s))]


def _on_sub_contracts(text: str) -> list[str]:
    return [s for s in sentences(text) if _SUB_RE.search(s) and re.search(r"experience|work", s, re.I)]


def _on_jv_works(text: str) -> list[str]:
    return [s for s in sentences(text) if _JV_WORK_RE.search(s) and re.search(r"\b(?:experience|works?)\b", s, re.I) and re.search(r"\b(?:executed|done|completed|experience|earlier|past|previous)\b", s, re.I)]


def _similar_work(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    own = " ; ".join(s for s in sentences(text) if not re.search(r"turn\s*-?\s*over|net\s*-?\s*worth|solvency", s, re.I)) or text
    solo = " ; ".join(s for s in sentences(own) if not _JV_SENT_RE.search(s)) or own
    # "credentials of a similar nature of completed work of the minimum value of 40%": one work
    solo = re.sub(r"\b(?:a|any)\s+(?=(?:similar\s+nature\s+of\s+(?:completed\s+)?|similar\s+(?:completed\s+)?)works?\s+of\b)", "one ", solo, flags=re.I)
    # "road work of Rs. 8 Crore under one single agreement": one work
    if re.search(r"\b(?:under|in|through)\s+(?:one\s+|a\s+)?single\s+(?:agreement|contract|work\s*order|order)\b", solo, re.I) and not rules.count_phrases(solo)[0]:
        solo = re.sub(r"\b(completed|executed)\s+(?=(?:[a-z]+\s+){0,3}work\s+(?:of|costing)\b)", r"\1 one ", solo, count=1, flags=re.I)
    # "अनुमानित लागत के 50 प्रतिशत मूल्य का एक समान कार्य": the count is written after its figure
    solo = _HI_MONEY_FIRST_RE.sub(r"\2 \1", solo)
    solo = _HI_VALUE_FIRST_RE.sub(r"\2 \1", solo)
    pseudo = SimpleNamespace(title="", exact_snippet=solo, numeric_value=getattr(req, "numeric_value", None) if primary else None,
                             unit=getattr(req, "unit", None))
    spec = rules.similar_work_spec_from_requirement(pseudo, estimated_inr=ctx.tender.estimated_inr, authority=ctx.tender.authority)
    texts = ctx.scan("kinds", _on_similar_works)
    definitions = ctx.scan("defines", lambda t: [d] if (d := work_nature.similar_work_definition(t)) else [])
    # “the work of "Supply, Installation and Commissioning of High Mast Lighting system"”: the quoted words are the kind asked for.
    if not definitions and (quoted := _QUOTED_KIND_RE.search(own) or _SIMILAR_OF_RE.search(own)):
        definitions = [quoted.group("d").strip(" .,")]
    if spec is not None and not spec.escalation_stated and (raised := next(iter(ctx.scan("raised", _works_raised)), None)):
        spec.escalation_stated, spec.escalation_pct = True, float(raised.group(1))
    plain = _SIZE_SHARE_RE.sub(" ", solo)
    limits = work_size.needed(" ; ".join([plain, *(d for d in definitions if d not in solo)]))
    show = fmt_inr
    if spec is not None and (share := _SIZE_SHARE_RE.search(solo)):
        # "one work of 80% capacity (MLD)": the share is of the size of this work, not of its cost.
        unit = next((s for s in work_size.sizes(ctx.tender.title) if s.what in ("mld", "kva", "kw", "km", "tph", "tpd", "beds")), None)
        if unit is None or rules.find_amounts(solo):
            return replace(Evaluation("NEEDS_REVIEW", "similar_work", confirmable=True, clause_unclear=True), need="See clause",
                           rationale=f"The clause compares the {share.group(2).lower()} of your past work with this work, and we could not read the size of this work.",
                           how_to_fix="Compare the size on your completion certificates with the clause.")
        return _by_size(req, solo, own, ctx, spec, unit, texts, definitions)
    if limits.sizes and (spec is None or spec.assumed) and not limits.unclear and not re.search(r"\d\s*%", solo) and not rules.find_amounts(solo) and not _AGG_RE.search(solo):
        # Only a size is asked: every work that shows it counts, whatever it cost.
        one = rules._COUNT_RE.search(re.sub(r"\b(?:in|under|through)\s+(?:a\s+|one\s+)?single\s+\w+", " ", plain, flags=re.I))
        n = rules._COUNT_WORDS[next(g for g in one.groups() if g).lower()] if one else 1
        window = window_years(solo)
        spec = rules.SimilarWorkSpec([rules.SimilarWorkOption(n, amount_inr=1)], window_years=window or rules.DEFAULT_WINDOW_YEARS, base_inr=1, window_stated=window is not None)
        show = lambda v: ", ".join(s.label for s in limits.sizes)  # noqa: E731
    need = work_nature.required_nature(solo, definitions, ctx.tender.title, ctx.tender.scope)
    row = Evaluation("NEEDS_REVIEW", "similar_work", confirmable=True)
    if spec is not None and not spec.assumed:
        row.need = "; or ".join(f"{o.count} work{'s' if o.count > 1 else ''} of {show(o.threshold(spec.base_inr))}"
                                f"{' each' if o.count > 1 else ''}" for o in sorted(spec.options, key=lambda o: o.count)
                                if o.threshold(spec.base_inr))
    if not ctx.company.works:
        return replace(row, status="MISSING", confirmable=False, rationale="No completed works are in your papers.",
                       how_to_fix="Add your completed works in Company › Completed works.")
    if spec is None:
        return replace(row, clause_unclear=True, how_to_fix="Read the clause and compare it with your completed works.",
                       rationale="The clause gives no value we could use, and the estimated cost was not found.")
    sub_text = [*_on_sub_contracts(own), *ctx.scan("sub", _on_sub_contracts)]
    sub_rule = "no" if any(_SUB_NO_RE.search(s) for s in sub_text) else "yes" if any(_SUB_YES_RE.search(s) for s in sub_text) else "?"
    jv_text = [*_on_jv_works(own), *ctx.scan("jv works", _on_jv_works)]
    jv_rule = "no" if any(_SUB_NO_RE.search(s) for s in jv_text) else "share" if any(_SHARE_ONLY_RE.search(s) for s in jv_text) else "stated" if jv_text else "?"
    # A sentence with a second "shall" may ask for something else as well.
    sub_text = [s for s in [*sub_text, *jv_text] if len(re.findall(r"\b(?:shall|should|must|will|(?:are|is)\s+to)\b", s, re.I)) < 2]
    windows = _windows(solo, ctx, spec.window_years)
    _answered(row, solo, own, texts, spec, sub_text, [], limits)
    counted = [k for w in ctx.company.works if (k := _count_work(w, solo, spec, windows, need, ctx, sub_rule, definitions, limits, jv_rule))]
    if (bar := _cumulative(solo, spec)) is not None:
        return _added_up(row, counted, bar, spec, solo, own, texts, sub_text, limits)
    joined = _joined(solo, spec)
    strict = 1 if re.search(r"\b(?:more\s+than|exceeding)\b", solo, re.I) and not re.search(r"not\s+less|at\s*least|minimum|or\s+more", solo, re.I) else 0

    def meets(values: list[tuple[CompanyWork, int]], low: bool):
        for o in sorted(spec.options, key=lambda o: o.count):
            bar = o.low_threshold(spec.base_inr) if low and o.low_threshold(spec.base_inr) != o.threshold(spec.base_inr) else o.threshold(spec.base_inr) + strict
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

    if spec.assumed and (n := _count_alone(solo, own, texts)):
        spec, period = rules.SimilarWorkSpec([rules.SimilarWorkOption(n, amount_inr=1)], window_years=spec.window_years, base_inr=1, window_stated=spec.window_stated), period
        rule_text = row.need = f"{n} work{'s' if n > 1 else ''} of any value"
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
        if not all(each) and _ONE_MORE_RE.search(solo) and not _OR_RE.search(solo) and not all(_every_option(maybe, spec, strict)):
            o = next(o for o, got in zip(sorted(spec.options, key=lambda o: -o.threshold(spec.base_inr)), _every_option(maybe, spec, strict)) if not got)
            txt = f"{o.count} more work{'s' if o.count > 1 else ''} of {fmt_inr(o.threshold(spec.base_inr))} or above needed"
            return replace(row, status="NON_COMPLIANT", confirmable=False, disqualifier=f"Similar work: {txt}", shortfall={"text": txt[0].upper() + txt[1:], "works_needed": o.count}, read=[*row.read, _ONE_MORE_RE],
                           rationale=f"The tender asks for all of these: {rule_text.replace('; or ', '; and ')}, {period}. {txt[0].upper() + txt[1:]}.", how_to_fix="If you have finished more works of this kind in the period, add them in Company › Completed works.")
        if not all(each):
            return replace(row, clause_unclear=True, how_to_fix="Read the clause and check that you have every work it asks for.",
                           rationale=f"The clause seems to ask for all of these together, not any one: {rule_text.replace('; or ', '; and ')}. "
                                     "Your listed works do not clearly cover all of them.")
        opt, matched = max(spec.options, key=lambda o: o.count), [w for ws in each for w in ws]
    if (wants := _ONE_GOVT_RE.search(solo)) and (opt or meets(maybe, True)[0]) and counted and not any(work_client.is_public(k.work.client) or not k.work.client or k.work.hypothetical for k in counted) and all(work_client.is_private(k.work.client) for k in counted):
        return replace(row, status="NON_COMPLIANT", confirmable=False, disqualifier="Similar work: none is for a government client", shortfall={"text": "One work for a government client needed", "works_needed": 1}, read=[*row.read, wants.group(0)],
                       rationale=f"The tender asks for {rule_text}, {period}, and at least one of them for a government client. Your works of this size are all for private clients.",
                       how_to_fix="If you have finished such a work for a government client that is not listed, add it.")
    if opt:
        row.rationale = f"The tender asks for {rule_text}, {period}. You have {opt.count}."
        row.evidence = [{"kind": "work", "label": f"{w.name} ({fmt_inr(w.value_inr)}, completed {w.latest:%Y})"[:200]} for w, _ in matched]
        _answered(row, solo, own, texts, spec, sub_text, [w for w, _ in matched], limits)
        extra = _QTY_RE.search(solo) if limits.unclear or not limits.sizes else None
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
    if show is not fmt_inr:
        txt = f"{short} work{'s' if short > 1 else ''} of {show(bar)} or above needed, and your listed works do not show it"
        return replace(row, status="NON_COMPLIANT", have=row.have, confirmable=False, disqualifier=f"Similar work: {txt}", shortfall={"text": txt[0].upper() + txt[1:], "works_needed": short},
                       rationale=f"The tender asks for {rule_text}, {period}. {txt[0].upper() + txt[1:]}.",
                       how_to_fix="If you have finished a work of this size that is not listed, or its name leaves the size out, add it. Otherwise a joint venture partner is the usual route.")
    under = max((v for _, v in (sure or maybe) if v < bar), default=0)
    if spec.base_inr == 1:      # only a number of works is asked
        txt = f"{short} more work{'s' if short > 1 else ''} needed"
        return replace(row, status="NON_COMPLIANT", have=f"{o.count - short} works in the period", confirmable=False, disqualifier=f"Similar work: {txt}", shortfall={"text": txt[0].upper() + txt[1:], "works_needed": short},
                       rationale=f"The tender asks for {rule_text}, {period}. {txt[0].upper() + txt[1:]}.", how_to_fix="If you have finished more works of this kind in the period, add them in Company › Completed works.")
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


# "Civil enlistment will not be accepted", "contractors of higher class are not permitted"
_NOT_TAKEN_RE = re.compile(r"\b(?:shall|will|are|is|must)\s+not\s+(?:be\s+)?(?:accepted|considered|acceptable|permitted|allowed|eligible|entertained|valid)\b", re.I)
# "with CPWD / PWD (NCTD) / CCU of Ministry of ...": a list of departments, any of which will do once one was matched.
_DEPARTMENTS_RE = re.compile(r"\b(?-i:CPWD|PWD|MES|NHAI|PHED|WRD|CIDCO|BRO)\b(?:\s*\([A-Z ]{2,12}\))?(?:\s*/\s*(?-i:[A-Z])[\w&.()]*(?:\s+(?:of|and|the|&|\(?(?-i:[A-Z])[\w&.()]*))*)+", re.I)


def _shut_out(group: list[creds.Credential], barred: list[str], held: list[creds.HeldCredential]) -> tuple[creds.HeldCredential, str] | None:
    """The company's own paper of this kind, when the clause says that very paper will not do and it holds no other."""
    need, mine = group[0], [h for h in held if any(h.cred.kind == c.kind for c in group)]
    if not mine:
        return None
    for s in barred:
        gone = [c for c in creds.flat(s)]
        trade = creds.trade_in(s)
        if re.search(r"\bhigher\s+(?:class|category|grade)", s, re.I) and need.klass:
            if all(creds.compare_class(need.klass, h.cred.klass) == "higher" for h in mine):
                return mine[0], f"yours is Class {mine[0].cred.klass}, and the clause does not take a higher class than {need.klass}"
        elif trade and all(h.cred.trade == trade for h in mine) and need.trade != trade:
            return mine[0], f"yours is a {trade} registration, which the clause does not accept"
        elif gone and need.kind in ("iso", "bis") and all(any(h.cred.code == c.code for c in gone) for h in mine):
            return mine[0], f"the clause does not accept “{mine[0].name}”"
    return None


# The state itself is matched by the credential; the office that signs for it is not a further condition.
_LICENSING_BOARD_RE = re.compile(r"\bissued\s+by\s+(?:the\s+)?(?:industries\s*,?\s*energy\s+(?:and|&)\s+labou?r\s+department\s*,?\s*)(?:the\s+)?(?:govt|government)\.?\s+of\s+maharashtra(?:\s*,\s*licensing\s+board)?", re.I)
_EPF_ESI_RE = re.compile(r"\bemployees?['’]?s?\s+(?:provident\s+fund|state\s+insurance)\s*(?:\(\s*(?:epfo?|esic?)\s*\)\s*)?(?:organi[sz]ation|corporation)?", re.I)
_FOR_STATE_RE = re.compile(r"\b(?:for|in|of)\s+the\s+state\s+of\s+([A-Z][a-z]+(?:\s+(?:&\s+|and\s+)?[A-Z][a-z]+)*)", re.I)


# "in the appropriate class": the class whose limit covers this tender. Only the highest class surely does.
_FIT_CLASS_RE = re.compile(r"\b(?:appropriate|suitable|requisite|relevant|respective|corresponding|eligible|proper|commensurate|concerned|applicable)\s+(?:class|category|grade)\b|\b(?:class|category|grade)\s+(?:suited|suitable|appropriate|commensurate|fit|eligible)\b", re.I)
_TOP_CLASSES = ("ss", "s", "super", "special", "aa", "a", "i", "1")
_LIST_OF_RE = re.compile(r"\b(?:on|in)\s+the\s+(?:approved|current|standing)\s+(?:list|panel)\s+of\b|\bany\s+(?:one\s+)?of\b(?=[^.;]{0,120}\bor\b)|\bthe\s+State(?=\s+(?:PWD|public\s+works))", re.I)
_OR_CLASS_RE = re.compile(r"\bor\s+(?:in\s+)?(?:an?\s+|any\s+|the\s+)?(?:other\s+)?(?:\w+\s+)?(?:class|category|grade)\s+(?!or\s+(?:above|higher))(?:suited|suitable|appropriate|commensurate|fit|eligible|covering|with|which|that|whose)\b|\bor\s+(?:in\s+)?(?:an?\s+|the\s+)?(?:appropriate|suitable|requisite|eligible|equal|equivalent|lower)\s+(?:class|category|grade)\b", re.I)


def _credentials(req: Any, text: str, ctx: Context, primary: bool, kind: str) -> Evaluation:
    whole, barred = text, [s for s in sentences(text) if _NOT_TAKEN_RE.search(s)]
    if barred and len(barred) < len(sentences(text)):
        text = " ; ".join(s for s in sentences(text) if s not in barred)
    groups = creds.parse(text)
    row = Evaluation("NEEDS_REVIEW", kind, need=" and ".join(" or ".join(dict.fromkeys(c.label for c in g)) for g in groups)[:240] or None,
                     read=[*creds.understood(text), _DEPARTMENTS_RE, _LICENSING_BOARD_RE, _EPF_ESI_RE, *([_LIST_OF_RE] if len(groups) == 1 else []), *([one.group(0)] if len(groups) == 1 and (one := creds.any_of(text)) else [])])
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
        if barred and got.result in ("absent", "unsure", "held") and (out := _shut_out(g, barred, ctx.company.held)):
            got = creds.Match("barred", *out)
        own = got.held.cred.klass if got.held else ""
        if got.result == "held" and not any(c.klass for c in g) and _FIT_CLASS_RE.search(text) and own.lower() not in _TOP_CLASSES:
            got = creds.Match("unsure", got.held, f"the clause wants the class that fits this tender, and yours is {f'Class {own}' if own else 'not shown'}")
        elif got.result == "lower_class" and _OR_CLASS_RE.search(text):
            got = creds.Match("unsure", got.held, f"{got.why}, but the clause also takes another class")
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
            fixes.append("Get the paper the clause names. The one you have is not accepted here." if got.result == "barred" else
                         f"Renew it so that it is valid on {ref}." if got.result == "expired" else
                         "Check if a higher class or level is possible before the closing date.")
        if _SEVERITY[st] > _SEVERITY[worst]:
            worst = st
    if evidence and not whys:
        whys.append(f"You have {', '.join(haves)}." + (f" Valid on {ref} ({on:%d %b %Y})." if on and any(e["kind"] == "certificate" for e in evidence) else ""))
    if worst == "COMPLIANT":
        row.read += barred
        # The board of the very State whose licence matched: "as per the norms of Telangana State Electricity Board".
        row.read += [re.compile(rf"\b(?:(?:as\s+)?per\s+(?:the\s+)?norms\s+of|issued\s+by)\s+(?:the\s+)?{c.state}(?:\s+(?:state|electricity|electrical|board|inspectorate|inspector|licensing|department|government|govt))+\b", re.I)
                     for g in groups for c in g if c.kind == "electrical" and c.state]
        row.read += [m.group(0) for m in _FOR_STATE_RE.finditer(text) if all(m.group(1).lower() in h.lower() for h in haves)]
    mine = re.sub(r"\bin\s+the\s+name\s+of\s+(?:the\s+)?(?:bidder|tenderer|contractor|firm|agency|company|applicant)\b", " ", whole, flags=re.I)
    rest = [label for rx, label in _LEFTOVER if rx.search(mine)]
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
    nit = ctx.emd_relief(about)
    out = rules.mse_emd_outcome(ctx.tender.kind, c.msme_category, nit, c.msme_activity)
    clause = nit.snippet if nit else None
    if out == "unknown" and nit is not None and nit.value == "unclear" and c.msme_category in ("micro", "small"):
        return {"outcome": "unknown", "clause": clause, "why": f"The tender's line on relief for micro and small enterprises is partial or has its own conditions: “{clause[:200]}”"}
    if out == "exempt" and not c.udyam:
        return {"outcome": "unknown", "clause": clause, "why": "Your Udyam number is not in your papers."}
    if out == "exempt" and ctx.tender.kind in ("goods", "services") and c.msme_activity is None:
        return {"outcome": "unknown", "clause": clause,
                "why": "Traders do not get this exemption, and the main activity on your Udyam certificate is not in your papers."}
    if out == "unknown" and c.msme_category in ("micro", "small"):
        return {"outcome": "unknown", "clause": clause, "why": f"This exemption is for {'makers of the goods' if ctx.tender.kind == 'goods' else 'providers of the service'}. Your Udyam activity is {c.msme_activity}."}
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
    startup = ctx.emd_relief(kind, _STARTUP_WORD_RE) if ctx.company.is_startup else None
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


_STARTUP_WORD_RE = re.compile(r"\bstart\s*-?\s*ups?\b", re.I)


def experience_relief(ctx: Context) -> str | None:
    """The tender's own line relaxing turnover / experience for MSEs or startups, when this company is one."""
    c = ctx.company
    for s in ctx.scan("relaxed", _relaxed_for_some):
        who = (c.is_mse and c.msme_activity != "trading" and rules._MSE_RE.search(s)) or (c.is_startup and _STARTUP_WORD_RE.search(s))
        if who and not ((r := relief_sentences.settle(s, c)) and r.effect in ("none", "share")):
            return s[:300]
    return None


def _relaxed_for_some(text: str) -> list[str]:
    return [s for s in sentences(text) if _RELAX_RE.search(s) and _PRIOR_RE.search(s) and not relief_fields.is_field(s) and not rules._denies(s) and not re.search(r"[:|\-–]\s*no\b", s, re.I)]


# "Reserved", "only women entrepreneurs", "others are not eligible": such a line decides who may bid at all.
_SHUTS_OUT_RE = re.compile(r"(?<!\bbe )\breserved\s+(?:only\s+|exclusively\s+)?for\b|\brestricted\s+to\b|\bset\s+aside\b|\bearmarked\b|\bexclusiv\w*|\bmeant\s+(?:only\s+)?for\b|\blimited\s+to\b|\bopen\s+(?:only\s+)?to\b|"
                           r"\bonly\b[^.;]{0,120}\b(?:participat\w*|eligible|bid|quote|apply|allowed|permitted|considered)\b|\b(?:others?|other\s+\w+)\b[^.;]{0,60}\bnot\b", re.I)
_PORTION_RE = re.compile(r"\d\s*%|\bper\s*cent|\bportion\b|\bpart\s+of\b|\bquantity\b", re.I)


# "The bid security exemption is limited to MSEs", "Only MSEs are eligible to claim exemption": a benefit is kept for some bidders, not the tender.
_BENEFIT = r"(?:exempt\w*|preferen\w*|relax\w*|benefits?|waive\w*|concession\w*|rebates?|price\s+match\w*|matching)"
_BENEFIT_KEPT_RE = re.compile(rf"\b{_BENEFIT}\b[^.;]{{0,80}}?\b(?:reserved|restricted|limited|open|set\s+aside|earmarked|meant|available|applicable|only)\b|"
                              rf"\b(?:eligible|allowed|permitted|entitled)\s+(?:to\s+(?:claim|get|avail|seek|have)|for)\s+[^.;]{{0,60}}?\b{_BENEFIT}\b", re.I)
_OPEN_TO_ALL_RE = re.compile(r"\bopen\s+to\s+(?:all|every|any)\b(?!\s+(?:registered\s+|eligible\s+)?(?:mse|msme|micro|small))", re.I)
# Words that leave a doubt whether anybody is kept out.
_DOUBT_RE = re.compile(rf"\b{_BENEFIT}\b|\b(?:all|others?|including|includes|large|alike|as\s+well|also|both|if|unless|except|not|emd|security|fees?|start\s*-?\s*ups?)\b", re.I)
_WITH_MEDIUM_RE = re.compile(r"\bmsmes?\b|\bmedium\b", re.I)


def _keeps_nobody_out(s: str) -> bool:
    return bool(_OPEN_TO_ALL_RE.search(s) or _BENEFIT_KEPT_RE.search(s)) and not re.search(rf"\bonly\b[^.;]{{0,80}}\b(?:participate|bid|quote|apply)\b|\b(?:tender|bid|procurement|participation|work|contract|nit)\s+(?:is|are|shall\s+be|will\s+be)\s+(?:reserved|restricted|limited|set\s+aside|earmarked|meant)\b", s, re.I)


def reserved_for_mse(text: str) -> str | None:
    """The line that keeps this tender for micro and small enterprises. A reserved share of the quantity is not that."""
    for s in sentences(text):
        if (m := _RESERVED_RE.search(s)) and not _PORTION_RE.search(s) and not re.search(r"\bnot\b", m.group(0), re.I) and not _keeps_nobody_out(s):
            return m.group(0)
    return None


def _relief(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    c = ctx.company
    row = Evaluation("NOT_APPLICABLE", "mse_relief", need="Optional benefit")
    if m := reserved_for_mse(text):
        row = replace(row, need="A micro or small enterprise", read=[re.compile(rf"{re.escape(m)}(?:\s+only)?", re.I)])
        if c.msme_category in ("micro", "small") and c.udyam and c.msme_activity not in ("trading",):
            return replace(row, status="COMPLIANT", have=f"{c.msme_category.title()} enterprise, Udyam {c.udyam}", evidence=_ev("registration", f"Udyam {c.udyam}"),
                           rationale="This tender is open only to micro and small enterprises, and your Udyam registration shows you are one.")
        line = next(s for s in sentences(text) if m in s)
        # MSME takes in medium enterprises, and a line that also speaks of others or of a benefit may keep nobody out.
        unsure = bool(_WITH_MEDIUM_RE.search(line) or _DOUBT_RE.search(line))
        if unsure and (c.msme_category == "medium" or c.msme_activity == "trading"):
            return replace(row, status="NEEDS_REVIEW", confirmable=True, clause_unclear=True, have=f"{c.msme_category.title()} enterprise in your Udyam registration" if c.msme_category else None,
                           rationale=f"This may limit who can bid: “{line[:200]}”. Your Udyam registration shows a {'medium enterprise' if c.msme_category == 'medium' else 'trader'}.", how_to_fix="Read the clause to see if your company may take part, or ask the department.")
        if c.msme_category == "medium" or c.msme_activity == "trading" and c.msme_category:
            what = "medium enterprise" if c.msme_category == "medium" else "trader"
            return replace(row, status="NON_COMPLIANT", have=f"A {what} in your Udyam registration", disqualifier=f"Open only to micro and small enterprises; you are a {what}",
                           rationale=f"This tender is open only to micro and small enterprises, and your Udyam registration shows a {what}.", how_to_fix="You cannot bid here unless your Udyam registration changes.")
        return replace(row, status="NEEDS_REVIEW" if c.msme_category or c.udyam else "MISSING", confirmable=bool(c.msme_category or c.udyam),
                       rationale="This tender is open only to micro and small enterprises. Your papers do not show clearly that you are one.",
                       how_to_fix="Add your Udyam number, category and main activity in Company › Details. If you are not a micro or small enterprise, you cannot bid.")
    limits = [s for s in sentences(text) if _SHUTS_OUT_RE.search(s) and not _keeps_nobody_out(s)]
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


_IN_BUSINESS_RE = re.compile(rf"\b(?:in\s+existence|in\s+(?:the\s+)?business|in\s+operation|established|incorporated|existence)\b[^.;]{{0,80}}?\b(?:for|since|before|of|last|least|minimum)\s+(?:a\s+)?(?:at\s*least\s+|the\s+last\s+|minimum\s+(?:of\s+)?|period\s+of\s+|last\s+|not\s+less\s+than\s+)*(\d{{1,2}}|{'|'.join(k for k in WORD_NUM if k.isascii())})\s*(?:\(\s*\w+\s*\)\s*)?(?:years?|yrs?)\b", re.I)


def _in_business(text: str, ctx: Context) -> Evaluation:
    """How long the company has existed, from its registration year. Fails when too young; the kind of business is for the user to confirm."""
    raw = _IN_BUSINESS_RE.search(text).group(1).lower()
    n, since, bid = int(raw) if raw.isdigit() else WORD_NUM[raw], ctx.company.registration_year, ctx.tender.bid_date
    row = Evaluation("NEEDS_REVIEW", "experience_years", need=f"{n} years in business", confirmable=True, how_to_fix="Check the date on your registration or incorporation certificate.")
    if not since or not bid:
        return replace(row, rationale="The year your company was registered is not in your papers.")
    row.have = f"Registered in {since}"
    if bid.year - since < n:
        return replace(row, status="NON_COMPLIANT", confirmable=False, disqualifier=f"In business since {since}; {n} years needed",
                       rationale=f"The tender asks for {n} years in business. Your company was registered in {since}.", how_to_fix="The age of a company cannot be changed. A joint venture partner may help, if this tender allows one.")
    return replace(row, rationale=f"The tender asks for {n} years in business. Your company was registered in {since}. Confirm that you did this kind of business through these years.")


def _experience_years(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    m = _EXP_YEARS_RE.search(text)
    raw = next((g for g in m.groups() if g), "") if m else ""
    n = int(raw) if raw.isdigit() else WORD_NUM.get(raw.lower())
    row = Evaluation("NEEDS_REVIEW", "experience_years", need=f"{n} years of experience" if n else "See clause", confirmable=True,
                     how_to_fix="Check that your oldest work order or completion certificate covers this period.")
    # The registration year and the works of this kind answer it just as when the clause asks for nothing else.
    said = [s for s in sentences(clause_company.without_maker_words(text)) if clause_company.years_asked(s) == n]
    if n and len(said) == 1 and (row_now := _age(said[0], n, ctx)):
        return row_now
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
           ("similar_work", re.compile(r"\bsimilar\s+(?:\w+\s+){0,3}?works?\b|\b(?:one|two|three|single)\s+(?:\w+\s+){0,3}?(?:works?|contracts?|orders?|projects?)\s+(?:\w+\s+){0,4}?(?:of|worth|valu\w+|costing)\b[^.;]{0,30}(?:rs|₹|lakh|crore)", re.I)),
           ("profit", re.compile(r"\bincurred\s+(?:any\s+)?loss|\bprofit[- ]making\b", re.I)),
           ("declaration", re.compile(_BLACKLIST, re.I)),
           ("experience_years", _EXP_YEARS_RE),
           ("equipment", re.compile(r"\b(?:own|possess|have)\b(?:(?!\bexperience|\bsuppl)[^.;]){0,60}\b(?:plants?|machinery|equipment|excavators?|batching|pavers?)\b", re.I)),
           ("oem_authorisation", re.compile(r"\bmanufacturer['’]?s?\s+authori[sz]ation|\bmaf\b", re.I)))
_MUST_HOLD_RE = re.compile(r"\b(?:must|shall|should)\s+(?:also\s+)?(?:\w+\s+)?(?:have|hold|possess|be\s+(?:registered|enlisted|certified|licen[cs]ed))|\bvalid\b", re.I)
_WEAK_CREDS = ("udyam", "startup", "nsic", "gem", "dsc")


def _from_answer(kind: str, a: clause_company.Answer, text: str) -> Evaluation:
    return Evaluation(a.status, kind, need=a.need, have=a.have, rationale=a.why, how_to_fix=a.fix or None, confirmable=a.status == "NEEDS_REVIEW", evidence=_ev("company", a.proof) if a.proof else [],
                      disqualifier=f"{a.need}: {a.have}" if a.status == "NON_COMPLIANT" else None)


def _about_company(kind: str, text: str, ctx: Context) -> Evaluation | None:
    """Conditions on the company itself, whatever heading they stand under. None when the clause has none of them."""
    if kind in ("other", "similar_work", "bid_capacity", "declaration") and (a := clause_company.works_in_hand(text, ctx.company)):
        return _from_answer("other", a, text)
    if kind in ("location", "other") and (a := clause_company.office(text, ctx.company)):
        return replace(_from_answer("location", a, text), read=[clause_company._OFFICE_RE, clause_company._LIMITS_RE, *([a.read] if a.read else [])])
    if kind == "oem_authorisation" and (n := clause_company.years_asked(clause_company.without_maker_words(text))) and not rules.find_amounts(text):
        row = _age(text, n, ctx)        # a letter from the maker does not make the firm older
        if row and row.status == "NON_COMPLIANT":
            return replace(row, read=[*row.read, clause_company.MAKER_WORDS_RE])
    if kind in ("other", "oem_authorisation", "registration", "certificate") and not creds.parse(text) and (a := clause_company.maker(text, ctx.company)):
        return _from_answer("other", a, text)
    if (kind in ("other", "similar_work", "experience_years") or kind == "registration" and clause_company.only_age(text)) and not rules.find_amounts(text) and not re.search(r"\d\s*%", text) and (n := clause_company.years_asked(text)) and not rules.count_phrases(text)[1]:
        return _age(text, n, ctx)
    return None


# "experience in supplying taxies"
_EXPERIENCE_IN_RE = re.compile(r"\bexperience\b.{0,140}?\b(?:in|of)\s+((?:suppl|provid|construct|maint|install|execut|operat|manufactur|print|clean)\w+\s+(?:of\s+)?[a-z]+(?:\s+[a-z]+)?)", re.I)


def _doing(words: set[str]) -> set[str]:
    """"supply" in a work's name answers "supplying" in the clause."""
    return words | {f"{w}ing" for w in words} | {"experience", "market", "business", "field"}


def _age(text: str, n: int, ctx: Context) -> Evaluation | None:
    """Years of experience or of business: the registration year sets the most it can be, the oldest work of the kind shows what it is."""
    since, bid, stated = ctx.company.registration_year, ctx.tender.bid_date, ""
    if (on := re.search(r"\b(?:before|as\s+on|prior\s+to|till|upto)\b[^.;]{0,20}?(?=\d)(.{8,14})", text, re.I)) and (day := find_dates(on.group(1))) and bid and day[0].date() <= bid:
        bid, stated = day[0].date(), on.group(0)
    row = Evaluation("NEEDS_REVIEW", "experience_years", need=f"{n} years of experience", confirmable=True, how_to_fix="Check that your oldest work order or completion certificate covers this period.",
                     read=[*clause_company._AGE_RES, clause_company._ONLY_AGE_RE, stated])
    if not bid:
        return None
    if since and bid.year - since < n:
        return replace(row, status="NON_COMPLIANT", confirmable=False, have=f"Registered in {since}", disqualifier=f"In business since {since}; {n} years needed",
                       rationale=f"The tender asks for {n} years. Your company was registered in {since}.", how_to_fix="The age of a company cannot be changed. A joint venture partner may help, if this tender allows one.")
    if since and clause_company.only_age(text):
        row = replace(row, have=f"Registered in {since}", rationale=f"The tender asks for {n} years. Your company was registered in {since}, counted from that year.")
        return replace(row, status="COMPLIANT", confirmable=False, how_to_fix=None, evidence=_ev("registration", f"Registered in {since}")) if bid.year - since > n else row
    need, what = work_nature.required_nature(text, [], ctx.tender.title, ctx.tender.scope), _EXPERIENCE_IN_RE.search(text)
    of_kind = lambda w: work_nature.compare(w.name, w.category, need)[0] or work_nature.same_thing(w.name, ctx.tender.title) or bool(what) and work_nature.same_thing(w.name, what.group(1))  # noqa: E731
    done = [w for w in ctx.company.works if w.status != "ongoing" and w.latest and w.latest <= bid and of_kind(w)]
    old = [w for w in done if (bid - w.latest).days >= n * 365.25]
    # One finished work of the kind in each of the last N financial years shows the same.
    fy = lambda d: d.year + (d.month > 3)  # noqa: E731
    recent = {fy(w.latest): w for w in done}
    row.read += [*_client_words(text, done), *_period_words(text, SimpleNamespace(years=range(window_years(text) or 0)))]
    if len(named_financial_years(text)) == window_years(text):
        row.read += [bounded(rf"(?:\bi\.?\s*e\.?\s*,?\s*)?[(\[]?\s*{_FY_LIST}", re.I), re.compile(r"\bout\s+of\b(?=[^.;]{0,40}\byears?\b)", re.I)]
    if not old and any(all(last - i in recent for i in range(n)) for last in (fy(bid), fy(bid) - 1)):
        return replace(row, status="COMPLIANT", confirmable=False, how_to_fix=None, have=f"Works in {n} years running", evidence=[{"kind": "work", "label": f"{w.name}, completed {w.latest:%Y}"[:200]} for w in recent.values()][:n],
                       words=_doing(set.union(*(_name_words(w) for w in recent.values()))), rationale=f"The tender asks for {n} years. You finished works of this kind in each of the last {n} financial years.")
    if old:
        w = min(old, key=lambda w: w.latest)
        return replace(row, status="COMPLIANT", confirmable=False, how_to_fix=None, have=f"Oldest work: {w.latest.year}", words=_doing(_name_words(w)), evidence=[{"kind": "work", "label": f"{w.name}, completed {w.latest:%Y}"[:200]}],
                       rationale=f"The tender asks for {n} years. Your work “{w.name}” was completed in {w.latest.year}, so your experience goes back at least that far.")
    return None


def _evaluate_kind(kind: str, req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    if primary and (row := _about_company(kind, text, ctx)) is not None:
        return row
    if kind == "other" and _IN_BUSINESS_RE.search(text):
        return _in_business(text, ctx)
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
            if primary == "location":       # "registered office in Mumbai / Mira Bhayander Municipal Corporation": places, no enlistment
                s = re.sub(r"\bregistered\s+(?=(?:\w+\s+)?offices?\b)", " ", s, flags=re.I)
            if _MUST_HOLD_RE.search(s) and (named := [g for g in creds.parse(_WHO_BIDS_RE.sub(" ", s)) if g[0].kind not in _WEAK_CREDS]):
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


def _used_dates(text: str, kinds: list[str], ctx: Context) -> set[date]:
    """Dates that say nothing new: the closing date, and the first and last day of the years a money rule worked with."""
    used = {ctx.tender.bid_date} if ctx.tender.bid_date else set()
    if {"turnover", "profit"} & set(kinds) and (span := turnover_years(text, ctx.tender.bid_date)):
        used |= {date(max(span.years), 3, 31), date(min(span.years) - 1, 4, 1)}
    return used


def _leftover(text: str, rows: list[Evaluation], kinds: list[str], used: set[date] = frozenset()) -> list[str]:
    left = residue.leftover(text, kinds, read=[p for r in rows for p in r.read], words=set().union(*(r.words for r in rows)), used=used)
    left += [p for r in rows for p in r.unread]
    left = [p for p in left if clause_weight.carries(p, used)]
    money = [k for k in kinds if k in residue.MONEY_KINDS]
    if money and _NO_FIGURE & set(kinds) and "similar_work" not in kinds:
        figures = {a for a in rules.find_amounts(text) if a >= 1000}
        if len(figures) > len(set(money)):
            left.append("a second amount in the clause")
    # The title is our own short name for the clause, so a piece found in both is quoted once.
    return [p for i, p in enumerate(left) if p.lower() not in (q.lower() for q in left[:i])]


def _attach(row: Evaluation, text: str, kinds: list[str]) -> Evaluation:
    """A met row still says which proof the clause wants with the bid."""
    if row.status != "COMPLIANT" or {"emd", "tender_fee"} & set(kinds):
        return row
    wanted = [p for p in roles.proof_words(text, kinds) if len(p) > 14]
    return replace(row, rationale=f"{row.rationale} Attach what the clause asks for: " + "; ".join(f"“{p[:140]}”" for p in wanted[:2]) + ".") if wanted else row


def _whole_clause(row: Evaluation, text: str, rows: list[Evaluation], kinds: list[str], ctx: Context, said: str | None = None) -> Evaluation:
    """
    Met only when the whole clause was understood; failed only when nothing left over could change that. `said` is the
    tender's own wording: the title is our name for the clause, so words found only there ask for nothing.
    """
    if row.status not in (*RESOLVED, "NON_COMPLIANT"):
        return row
    left = _leftover(said or text, rows, kinds, _used_dates(text, kinds, ctx))
    if said and said != text:
        title = text[:len(text) - len(said)].lower()
        left = [p for p in left if p.lower() in said.lower() or p.lower() not in title]
    if row.status == "NON_COMPLIANT":
        # "No relaxation will be given to any bidder" takes nothing away from a failure.
        left = [p for p in left if not any(p in s and relief_sentences.refuses(s) for s in sentences(squash(text)))]
        failed = [r for r in rows if r.status == "NON_COMPLIANT"]
        plain = _NOUN_OR_RE.sub(" ", text)
        choice = any(r.kind != "similar_work" for r in failed) and _OTHER_WAY_RE.search(text) or _HI_RELIEF_RE.search(text) or len(failed) < len(rows) and _CHOICE_RE.search(plain) or any(r.kind != "similar_work" for r in failed) and _ONE_OF_RE.search(text)
        opens = residue.lets_in(text, kinds, read=[p for r in rows for p in r.read], words=set().union(*(r.words for r in rows)))
        opens += [s for s in relief_sentences.lets_others_in(said or text) if s not in opens and not any(isinstance(p, str) and squash(p).strip(" .;") == s.strip(" .;") for r in rows for p in r.read)]
        left = [*opens, *(p for p in left if not any(p.lower() in o.lower() for o in opens))]
        if not choice and not opens and not any(residue.may_undo_failure(left, r.kind) for r in failed):
            return row
        quote = "; ".join(f"“{p[:120]}”" for p in left[:2]) or "“or”"
        return replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, clause_unclear=True, unread=left,
                       rationale=f"{row.rationale} But the clause also says {quote}, which may change this.",
                       how_to_fix="Read the clause to see if it gives you another way to meet it.")
    if not left:
        return _attach(row, text, kinds)
    quote = "; ".join(f"“{p[:120]}”" for p in left[:3])
    done = "" if row.status == "NOT_APPLICABLE" else "The part we could check is met. "
    return replace(row, status="NEEDS_REVIEW", evidence=[], confirmable=True, unread=left,
                   rationale=f"{row.rationale} {done}The clause also says {quote}, which we did not check.".strip(),
                   how_to_fix="Read the clause. If the rest of it is also true for you, confirm it.")


# "or the turnover of its parent company": words that open another way to meet a money condition.
_OTHER_WAY_RE = re.compile(r"\bor\b(?!\s+more)[^.;]{0,60}?\b(?:partners?|parent|holding|promoters?|jv|joint\s*[-–]?\s*venture|consorti\w+|net\s*-?\s*worth|line\s+of\s+credit)\b|अथवा|(?<![ऀ-ॿ])या(?![ऀ-ॿ])", re.I)
_HI_RELIEF_RE = re.compile("छूट|शिथिल|संयुक्त\\s+(?:उपक्रम|उद्यम)|भागीदार")
# "demonstrate at least one of the following parameters": falling short of one of them settles nothing.
_ONE_OF_RE = re.compile(r"\b(?:any\s+(?:one\s+)?|either\s+|one\s+)of\s+the\s+(?:following|below|above)\b", re.I)
# "turnover of Rs. 3 crore or net worth of Rs. 1 crore": one of the two may be enough.
_CHOICE_RE = re.compile(r"\bor\b(?!\s+(?:more|above|higher|equal|equivalent|its|part|any\s+other))|\beither\b|\balternativ", re.I)


# Two different kinds of proof with "or" between them: "banker's certificate of Rs. X or net worth certificate of Rs. Y",
# "enlisted in Class IV, or: unenlisted contractors with three similar works ...".
_ROUTE_KINDS: tuple[tuple[str, re.Pattern], ...] = (
    ("solvency", re.compile(r"\bsolvency\b|\bbanker['’]?s?['’]?\s+certificate", re.I)), ("net_worth", re.compile(r"\bnet\s*-?\s*worth\b", re.I)), ("turnover", re.compile(r"\bturn\s*-?\s*over\b", re.I)),
    ("working_capital", re.compile(r"\bworking\s+capital\b|\bline\s+of\s+credit\b", re.I)), ("similar_work", re.compile(r"\bsimilar\s+(?:\w+\s+){0,3}?works?\b|\bcompleted\s+works?\b", re.I)),
    ("registration", re.compile(r"\b(?:enlist\w*|registration|registered)\b", re.I)))
_OR_SPLIT_RE = bounded(r"[,;.]?\s*(?:\bor\b|/\s*or\b)\s*[:,]?\s+(?:in\s+(?:place|lieu)\s+(?:of\s+(?:it|this|that|the\s+same)|thereof)\s*,?\s*|alternatively\s*,?\s*)?", re.I)


# "... or Net Worth Certificate from a Chartered Accountant": the other way starts right after the "or"
_OR_PAPER_RE = bounded(r"(?:an?\s+|the\s+|valid\s+|latest\s+|bank\s+){0,5}(?:net\s*-?\s*worth|solvency|line\s+of\s+credit)\s+certificates?\b", re.I)


# "A registered company, firm or agency": what the bidder is, not a registration that lets it in.
_REGISTERED_BODY_RE = re.compile(r"\bregistered\s+(?:(?:private|public|limited|partnership|proprietorship)\s+)*(?:compan(?:y|ies)|firms?|agenc(?:y|ies)|societ(?:y|ies)|trusts?|partnerships?|bod(?:y|ies)|entit(?:y|ies)|organi[sz]ations?)\b", re.I)


def _routes_in(part: str) -> list[str]:
    part = _REGISTERED_BODY_RE.sub(" ", part)
    hits = [(m.start(), k) for k, rx in _ROUTE_KINDS if (m := rx.search(part))]
    kinds = [k for _, k in sorted(hits)]
    # "Non-CPWD registered contractors shall have executed ...": the word names the bidder, the works are the condition.
    return [k for k in kinds if k != "registration"] if "similar_work" in kinds and "registration" in kinds and not creds.class_in(part) else kinds


def _choice(text: str) -> list[tuple[str, str]]:
    """[(kind, words), ...] when the clause offers two different ways to qualify; empty when it does not plainly do so."""
    if re.search(r"\b(?:and/or|both|all\s+of)\b", text, re.I):
        return []
    found = []
    splits = list(_OR_SPLIT_RE.finditer(text))
    if len(splits) > 40:        # a page of lists, or a broken scan: nothing here is plainly one of two ways
        return []
    for m in splits:
        left, right = text[:m.start()], text[m.end():]
        a, b = _routes_in(left), _routes_in(right)
        if len(a) == 1 and len(b) == 1 and a != b:
            stated = [k in ("registration",) or bool(rules.find_amounts(p) or re.search(r"\d\s*%", p)) or k == "net_worth" and bool(re.search(r"\bpositive\b", p, re.I)) for k, p in ((a[0], left), (b[0], right))]
            if all(stated) or any(stated) and _OR_PAPER_RE.match(right):
                found.append([(a[0], left), (b[0], right)])
    # Where several places fit, the second way starts right after the "or".
    near = lambda p: min(m.start() for k, rx in _ROUTE_KINDS if k == p[1][0] and (m := rx.search(p[1][1])))  # noqa: E731
    return min(found, key=near, default=[])


# "Either will do."
_EITHER_DOES_RE = bounded(r"\s*[.;,]\s*(?:either|any\s+one)(?:\s+(?:one|of\s+(?:them|these|the\s+two|the\s+above)))?\s+(?:will|shall|would|is)\s+(?:do|suffice|be\s+(?:accepted|acceptable|sufficient|enough)|sufficient|enough|acceptable)\s*\.?\s*$", re.I)


def _either(req: Any, parts: list[tuple[str, str]], ctx: Context) -> Evaluation:
    """Met by any one of the ways the clause offers; failed only when every one of them fails."""
    rows = []
    parts = [(kind, _EITHER_DOES_RE.sub(".", part)) for kind, part in parts]
    for kind, part in parts:
        own = SimpleNamespace(**{**{k: getattr(req, k, None) for k in ("id", "category", "is_mandatory", "clause_ref", "page_number", "citation_status")},
                                 "title": "", "exact_snippet": part, "numeric_value": None, "unit": None})
        row = _evaluate_kind(kind, own, part, ctx, True)
        rows.append(_whole_clause(row, part, [row], [kind], ctx))
    lab = lambda r: KIND_LABEL.get(r.kind, "Other")  # noqa: E731
    met = next((r for r in rows if r.status == "COMPLIANT"), None)
    need = "; or ".join(f"{lab(r)}: {r.need}" for r in rows if r.need)
    if met:
        # What the last way ends with may bind everybody ("..., and own a crane").
        kind, part = parts[-1]
        tail = [] if met is rows[-1] else residue.leftover(part, [kind, "registration"], read=[*rows[-1].read, residue.PCT_OF_BASE_RE])
        met = replace(met, need=need, rationale=f"The clause accepts either of two. {lab(met)}: {met.rationale}")
        if not tail:
            return met
        return replace(met, status="NEEDS_REVIEW", evidence=[], confirmable=True, unread=tail, how_to_fix="Read the clause. If the rest of it is also true for you, confirm it.",
                       rationale=f"{met.rationale} The clause also says “{tail[0][:120]}”, which we did not check.")
    text = "The clause accepts either of two. " + " ".join(f"{lab(r)}: {r.rationale}" for r in rows)
    if all(r.status == "NON_COMPLIANT" for r in rows):
        return replace(rows[0], need=need, rationale=text, have="; ".join(f"{lab(r)}: {r.have}" for r in rows if r.have) or None, disqualifier="; ".join(r.disqualifier for r in rows if r.disqualifier))
    best = min(rows, key=lambda r: {"NEEDS_REVIEW": 0, "MISSING": 1}.get(r.status, 2))
    return replace(best, need=need, rationale=text, have="; ".join(f"{lab(r)}: {r.have}" for r in rows if r.have) or None, disqualifier=None, evidence=[])


def _field_relief(row: Evaluation, kind: str, req: Any, text: str, ctx: Context) -> Evaluation:
    """The GeM form's own Yes / No / Partial answer on relief from experience and turnover."""
    if kind not in ("turnover", "similar_work", "experience_years", "other") or row.status in ("COMPLIANT", "NOT_APPLICABLE"):
        return row
    c, answers = ctx.company, relief_fields.fields(text)
    for f in answers:
        may = relief_fields.may_claim(ctx.tender.kind, c.msme_category, c.msme_activity) if f.who == "mse" else c.is_startup
        if f.answer == "no" or may is False:
            continue
        who = "startups recognised by DPIIT" if f.who == "startup" else "micro and small enterprises"
        if may is None:
            return replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, rationale=f"{row.rationale} The tender relaxes this for {who} who make the goods or give the service themselves.",
                           how_to_fix="Add your Udyam category and main activity in Company › Details, then check again.")
        proof = _ev("registration", "DPIIT startup recognition" if f.who == "startup" else f"Udyam {c.udyam or 'registration'}")
        free = replace(row, status="EXEMPTION_AVAILABLE", have=f"Relaxed for {who}", rationale=f"The bid form says {who} need not meet this. {row.rationale}", disqualifier=None, shortfall=None,
                       confirmable=False, clause_unclear=False, unread=[], evidence=proof, how_to_fix="Attach your DPIIT certificate to claim it." if f.who == "startup" else "Attach your Udyam certificate to claim it.")
        if f.answer == "yes":
            others = [s for s in sentences(relief_fields.without_fields(text))[1:] if not re.search(r"turn\s*-?\s*over|\bexperience\b", s, re.I)]
            if rest := [p for s in others for p in residue.leftover(s, [kind])]:
                return replace(free, status="NEEDS_REVIEW", confirmable=True, unread=rest, evidence=[], how_to_fix="Read the clause. If the rest of it is also true for you, confirm it.",
                               rationale=f"{free.rationale} The clause also says {'; '.join(f'“{p[:120]}”' for p in rest[:3])}, which we did not check.")
            return free
        if kind == "turnover" and f.turnover_inr:
            lower = SimpleNamespace(title="", exact_snippet=f"Average annual turnover of last 3 financial years not less than Rs. {f.turnover_inr}", numeric_value=f.turnover_inr, unit="INR")
            again = _turnover_at(lower, lower.exact_snippet, ctx, True)
            note = f"The bid form lowers this to {fmt_inr(f.turnover_inr)} for {who}. "
            return replace(free, need=again.need, have=again.have, rationale=note + again.rationale) if again.status == "COMPLIANT" else replace(again, rationale=note + again.rationale)
        return replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, rationale=f"{row.rationale} The bid form lowers this for {who}" + (f" to {f.years} years" if f.years else "") + ".",
                       how_to_fix="Compare the lower figure in the bid form with your papers.")
    return row


def _stand_in(req: Any, snippet: str) -> SimpleNamespace:
    """The same requirement with other words."""
    return SimpleNamespace(**{**{k: getattr(req, k, None) for k in ("id", "title", "category", "is_mandatory", "numeric_value", "unit", "clause_ref", "page_number", "citation_status")}, "exact_snippet": snippet})


_MEASURED = ("turnover", "net_worth", "solvency", "working_capital", "similar_work", "profit", "experience_years", "bid_capacity")
_KIND_WORDS = {**_WORDS, "similar_work": r"\bworks?\s+experience|\bexperience|\bsimilar\s+(?:\w+\s+){0,2}works?|अनुभव|समान\s+कार्य", "experience_years": r"\bexperience|अनुभव", "bid_capacity": r"\bbid(?:ding)?\s+capacity"}


def _speaks_of_other(sentence: str, kind: str) -> bool:
    """"exempt from the turnover condition" inside a clause on past works."""
    return not re.search(_KIND_WORDS[kind], sentence, re.I) and any(re.search(rx, sentence, re.I) for k, rx in _KIND_WORDS.items() if k != kind)


# "Rs. 38 lakh (Rs. 28.50 lakh for MSMEs)" and "For MSE & Start-ups: average turnover ... Rs. 50 crore"
_GROUP_WORDS = r"(?:micro\s*(?:,|&|and)?\s*(?:and\s+)?small\s+enterprises?|ms(?:m)?es?|start\s*-?\s*ups?)(?:\s*(?:&|and|/|,)\s*(?:ms(?:m)?es?|start\s*-?\s*ups?))*"
_GROUP_ASIDE_RE = re.compile(rf"\(\s*(?P<bar>(?:rs\.?|₹|inr)?\s*[\d.,]+\s*(?:%|(?:lakhs?|lacs?|crores?|cr)\b)?[^()]{{0,25}}?)\s*(?:for|in\s+case\s+of)\s+(?:the\s+)?{_GROUP_WORDS}\s*\)", re.I)
_GROUP_LINE_RE = re.compile(rf"^(?:for|in\s+(?:the\s+)?case\s+of)\s+(?:the\s+)?{_GROUP_WORDS}\s*[:,-]", re.I)
_BAR_BEFORE_RE = bounded(r"(?:(?:rs\.?|₹|inr)\s*)?[\d.,]*\d\s*(?:%|(?:lakhs?|lacs?|crores?|cr)\b)?[^\d(]{0,45}$", re.I)


# "Rs. 25 crore for foreign bidders and Rs. 2 crore for Indian bidders"
_FOREIGN_BAR_RE = bounded(r"(?:(?:rs\.?|₹|inr|usd|us\s*\$|\$|euro?s?)\s*)?[\d.,]*\d\s*(?:%|(?:lakhs?|lacs?|crores?|cr|millions?|mn)\b)?\s*(?:for|in\s+(?:the\s+)?case\s+of)\s+(?:the\s+)?(?:foreign|overseas|international)\s+(?:compan(?:y|ies)|bidders?|firms?|tenderers?|suppliers?|vendors?)\s*(?:,|/|;|\band\b|\bor\b)?\s*", re.I)
_INDIAN_SAID_RE = re.compile(r"(?:\b(?:for|in\s+(?:the\s+)?case\s+of)\s+)?(?:the\s+)?(?:indian|domestic|indigenous)\s+(?:compan(?:y|ies)|bidders?|firms?|tenderers?|suppliers?|vendors?)\b", re.I)


def _under_its_own_kind(req: Any) -> SimpleNamespace | None:
    """A clause headed "Turnover with MSE exemption" or "Work in joint venture" that sets a condition for everybody in its first sentence."""
    parts = sentences(squash(getattr(req, "exact_snippet", "") or ""))
    if classify(req) not in ("mse_relief", "jv_terms") or len(parts) < 2 or _JV_SENT_RE.search(parts[0]) or relief_sentences.names_group(parts[0]) or not (rules.find_amounts(parts[0]) or re.search(r"\d\s*(?:%|per\s*cent)", parts[0], re.I)):
        return None
    kind = classify(SimpleNamespace(title="", exact_snippet=parts[0], category=getattr(req, "category", "")))
    if kind not in ("turnover", "net_worth", "solvency", "working_capital", "similar_work"):
        return None
    own = _stand_in(req, " ".join(f"{s.rstrip(' .;')}." for s in parts))
    own.title = KIND_LABEL[kind]
    return own


def _without_foreign(req: Any) -> SimpleNamespace | None:
    """The clause without what it asks of foreign bidders. None when it says nothing to them, or when nothing else is left."""
    parts = sentences(squash(getattr(req, "exact_snippet", "") or ""))
    kind = classify(req)
    if kind not in _MEASURED or not any(_FOREIGN_BIDDER_RE.search(s) for s in parts):
        return None
    kept = [_INDIAN_SAID_RE.sub("the bidder", _FOREIGN_BAR_RE.sub(" ", s)) for s in parts if not _for_others(s)]
    if not kept or any(_FOREIGN_BIDDER_RE.search(s) for s in kept) or not any(rules.find_amounts(s) or re.search(r"\d", s) for s in kept):
        return None
    text = ". ".join(s.strip(" .;") for s in kept) + "."
    if not re.search(_KIND_WORDS[kind], text, re.I):       # the sentence for foreign bidders named what is asked
        text = f"{KIND_LABEL[kind]}: {text}"
        if any(re.search(r"\baverage\b", s, re.I) for s in parts):
            text = f"Average annual {text[0].lower()}{text[1:]}"
    own = _stand_in(req, text)
    own.title, own.numeric_value = KIND_LABEL[kind], None
    return own


def _by_group(req: Any, ctx: Context) -> Evaluation | None:
    """A clause with one bar for everybody and a lower one for small enterprises or startups: the company's own bar decides."""
    text = squash(getattr(req, "exact_snippet", "") or "")
    parts = sentences(text)
    lines = [s for s in parts if _GROUP_LINE_RE.search(s) and (rules.find_amounts(s) or re.search(r"\d\s*%", s))]
    asides = list(_GROUP_ASIDE_RE.finditer(text))
    if classify(req) not in _MEASURED or not asides and (not lines or len(lines) == len(parts)):
        return None
    if asides:
        words = " ".join(m.group(0) for m in asides)
        usual, lower, last = _GROUP_ASIDE_RE.sub(" ", text), "", 0
        for m in asides:
            head = text[last:m.start()].rstrip()
            lower += _BAR_BEFORE_RE.sub(" ", head) + " " + m.group("bar")
            last = m.end()
        lower += text[last:]
    else:
        words = " ".join(lines)
        usual, lower = " ".join(f"{s.rstrip(' .;')}." for s in parts if s not in lines), " ".join(
            f"{_GROUP_LINE_RE.sub('', s).strip(' .;')}." for s in parts if s in lines or not rules.find_amounts(s) and not re.search(r"\d\s*%", s))
    c = ctx.company
    names_mse, names_new = bool(relief_sentences._MSE_RE.search(words)), bool(relief_sentences._STARTUP_RE.search(words))
    member = True if names_mse and c.is_mse or names_new and c.is_startup else None if names_mse and c.msme_category is None or names_new and not c.is_startup and c.registration_year is None else False

    def read(snippet: str) -> Evaluation:
        own = _stand_in(req, snippet)
        own.numeric_value = None        # the extracted figure may be either of the two
        return evaluate_with(own, replace(ctx, requirements=[own if r is req else r for r in ctx.requirements]))

    plain = read(usual)
    if member is False or plain.status in RESOLVED:
        return plain
    low = read(lower)
    if member:
        return replace(low, rationale=f"The tender has a lower figure for small enterprises and startups, and it applies to you. {low.rationale}")
    if plain.status == "NON_COMPLIANT" and low.status != "NON_COMPLIANT":
        missing = " or ".join(x for x in ("your Udyam number and category" if names_mse and c.msme_category is None else "", "whether you are a startup recognised by DPIIT" if names_new else "") if x)
        return replace(plain, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, clause_unclear=True, unread=[words[:200]], how_to_fix=f"Add {missing} in Company › Details, then check again.",
                       rationale=f"{plain.rationale} The tender has a lower figure for some bidders. Your papers do not show {missing}.")
    return plain


def _spared(req: Any, ctx: Context) -> Evaluation | None:
    """A condition with a sentence that spares some bidders it: worked out for this company. None when there is none that can be settled."""
    kind, parts = classify(req), sentences(squash(getattr(req, "exact_snippet", "") or ""))
    if kind not in _MEASURED:
        return None
    settled = {s: r for s in parts if not _JV_SENT_RE.search(s) and (r := relief_sentences.settle(s, ctx.company))}
    if not settled or len(settled) == len(parts):
        return None
    bare = _stand_in(req, ". ".join(s.rstrip(" .;") for s in parts if s not in settled) + ".")
    ctx = replace(ctx, requirements=[bare if r is req else r for r in ctx.requirements])
    row = evaluate_with(bare, ctx)
    reliefs = [(s, r) for s, r in settled.items() if r.effect != "none" and not _speaks_of_other(s, kind)]
    if row.status in RESOLVED or not reliefs:
        return row
    said, best = min(reliefs, key=lambda x: ("full", "share", "unknown").index(x[1].effect))
    quote = f"“{said[:200].rstrip(' .;')}”"
    proof, attach = (("DPIIT startup recognition", "Attach your DPIIT certificate to claim it.") if best.who == "startups"
                     else (f"Udyam {ctx.company.udyam or 'registration'}", "Attach your Udyam certificate to claim it."))
    free = replace(row, status="EXEMPTION_AVAILABLE", disqualifier=None, shortfall=None, confirmable=False, clause_unclear=False, unread=[], evidence=_ev("registration", proof), how_to_fix=attach)
    if best.effect == "full":
        # The relief covers this condition only. Any other sentence of the clause still binds.
        others = [s for s in parts if s not in settled and not re.search(_KIND_WORDS[kind], s, re.I)]
        if rest := [p for s in others for p in residue.leftover(s, [kind]) if clause_weight.carries(p)]:
            return replace(free, status="NEEDS_REVIEW", confirmable=True, unread=rest, evidence=[], how_to_fix="Read the clause. If the rest of it is also true for you, confirm it.",
                           rationale=f"The tender spares {best.who} this condition: {quote}. The clause also says {'; '.join(f'“{p[:120]}”' for p in rest[:3])}, which we did not check.")
        return replace(free, have=f"Relaxed for {best.who}", rationale=f"The tender spares {best.who} this condition: {quote}. {row.rationale}")
    if best.effect == "share" and kind in ("turnover", "net_worth", "solvency", "working_capital"):
        c, k = ctx.company, 1 / best.share
        up = lambda v: v * k if v is not None and v > 0 else v  # noqa: E731
        less = evaluate_with(bare, replace(ctx, company=c.copy(turnover={y: v * k for y, v in c.turnover.items()}, net_worth=up(c.net_worth), solvency=up(c.solvency), working_capital=up(c.working_capital))))
        if less.status == "COMPLIANT":
            return replace(free, status="COMPLIANT", have=row.have, evidence=[*less.evidence[:0], *_ev("registration", proof)], rationale=f"{row.rationale} But the tender asks {best.who} for only {best.share * 100:g}% of this figure, and you have that.")
        if less.status == "NON_COMPLIANT" and row.status == "NON_COMPLIANT":
            return replace(row, rationale=f"{row.rationale} Even the {best.share * 100:g}% the tender asks of {best.who} is not met.")
    if row.status != "NON_COMPLIANT":
        return row
    fix = f"Add {best.missing} in Company › Details, then check again. If this sentence does not cover you, you do not meet the condition." if best.missing else "Read the sentence and work out the lower figure for your company."
    return replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, clause_unclear=True, unread=[said], how_to_fix=fix,
                   rationale=f"{row.rationale} But the tender also says {quote}." + (f" Your papers do not show {best.missing}." if best.missing else ""))


def _met_without_help(req: Any, ctx: Context) -> Evaluation | None:
    """The clause read without the sentences that can only let more bidders in, when the company meets even that stricter reading."""
    parts = sentences(squash(getattr(req, "exact_snippet", "") or ""))
    kept = [s for s in parts if not relief_sentences.only_helps(s)]
    if classify(req) not in _MEASURED or not kept or len(kept) == len(parts):
        return None
    bare = _stand_in(req, ". ".join(s.rstrip(" .;(") for s in kept) + ".")
    row = evaluate_with(bare, replace(ctx, requirements=[bare if r is req else r for r in ctx.requirements]))
    return row if row.status == "COMPLIANT" else None


def _let_in_elsewhere(req: Any, row: Evaluation, ctx: Context) -> str | None:
    """A sentence outside this clause that speaks of the same condition, or names this clause, and may let the bidder in."""
    if row.kind not in _KIND_WORDS:
        return None
    own, ref = squash(req_text(req)).lower(), str(getattr(req, "clause_ref", None) or "").strip(" .")
    named = re.compile(rf"\bclause\s*(?:no\.?\s*)?{re.escape(re.sub(r'^clause\s*', '', ref, flags=re.I))}(?![\d.]*\d)", re.I) if re.search(r"\d\.\d", ref) else None
    others = replace(ctx, requirements=[r for r in ctx.requirements if r is not req])
    for s in others.scan("spares", _sparing):
        if squash(s).lower() not in own and (re.search(_KIND_WORDS[row.kind], s, re.I) or named and named.search(s)):
            r = relief_sentences.settle(s, ctx.company)
            if not (r and r.effect == "none"):
                return s[:300]
    return None


def _sparing(text: str) -> list[str]:
    return [s for s in sentences(text) if (m := _SPARES_RE.search(s)) and not re.search(r"\b(?:not|no|never)\s+(?:be\s+)?$", s[:m.start()], re.I) and not _JV_SENT_RE.search(s) and not relief_fields.is_field(s) and not relief_sentences.refuses(s)]


_SPARES_RE = re.compile(r"\brelax\w*|\bexempt\w*|\bwaive\w*|\bexcus\w*|\bneed(?:s)?\s+not\s+(?:meet|satisfy|fulfil+|comply|have|possess)|\balso\s+(?:be\s+)?(?:accept\w*|consider\w*|count\w*|eligible)|\bnot\s+(?:be\s+)?(?:applicable|insisted)\b|"
                        r"\b(?:holding|parent)\s+company\b|\bin\s+lieu\s+of\b|\bbest\s+(?:two|three|2|3)\b|छूट|शिथिल|लागू\s+नहीं", re.I)


def _only_years(text: str) -> bool:
    """"Three years' experience in supplying taxies": a time is asked, and neither a value, a share nor a number of works."""
    return bool(_EXP_YEARS_RE.search(text)) and not rules.find_amounts(text) and not re.search(r"\d\s*(?:%|per\s*cent)", text, re.I) and not any(rules.count_phrases(text))


def evaluate_with(req: Any, ctx: Context) -> Evaluation:
    full = req_text(req)
    if classify(req) in ("turnover", "solvency", "net_worth", "working_capital", "similar_work") and (yearly := _yearly_cost(full, ctx))[0] != full:
        own = _stand_in(req, _ANNUALISED_RE.sub("", squash(getattr(req, "exact_snippet", "") or "")))
        own.title = _ANNUALISED_RE.sub("", own.title or "")
        return evaluate_with(own, replace(yearly[1], requirements=[own if r is req else r for r in ctx.requirements]))
    if (indian := _without_foreign(req)) is not None:
        return evaluate_with(indian, replace(ctx, requirements=[indian if r is req else r for r in ctx.requirements]))
    said_here = squash(getattr(req, "exact_snippet", "") or "")
    if classify(req) in _MEASURED and (only := clause_cases.not_needed(said_here, ctx.tender.estimated_inr)):
        return Evaluation("NOT_APPLICABLE", classify(req), need="Only for bigger tenders", rationale=f"The clause says this is “{only}”. This tender is estimated at {fmt_inr(ctx.tender.estimated_inr)}.")
    plainer = clause_cases.office_in_english(said_here)
    if classify(req) in _MEASURED:
        cost = ctx.tender.estimated_inr
        plainer = clause_cases.own_band(said_here, cost) or clause_cases.one_of_two(said_here, cost) or clause_cases.own_size(said_here, ctx.company.msme_category) or clause_cases.never_below(said_here)
    other = _under_its_own_kind(req)
    if other is None and plainer:
        other = _stand_in(req, plainer)
        other.title = "" if clause_cases.office_in_english(said_here) else other.title
        if getattr(other, "numeric_value", None):
            other.numeric_value = None        # the extracted figure may be any of those the clause gives
    if other is not None:
        return evaluate_with(other, replace(ctx, requirements=[other if r is req else r for r in ctx.requirements]))
    if (own_bar := _by_group(req, ctx)) is not None:
        return own_bar
    if (spared := _spared(req, ctx)) is not None:
        return spared
    if relief_fields.fields(full):
        bare = SimpleNamespace(**{**{k: getattr(req, k, None) for k in ("id", "category", "is_mandatory", "numeric_value", "unit", "clause_ref", "page_number", "citation_status")},
                                  "title": relief_fields.without_fields(getattr(req, "title", "")), "exact_snippet": relief_fields.without_fields(getattr(req, "exact_snippet", ""))})
        row = evaluate_with(bare, replace(ctx, requirements=[bare if r is req else r for r in ctx.requirements]))
        return _field_relief(row, row.kind, req, full, ctx)
    if parts := _choice(squash(getattr(req, "exact_snippet", "")) or full):
        return _either(req, parts, ctx)
    kind = classify(req)
    if kind == "similar_work" and _only_years(full):
        kind = "experience_years"
    text = full
    said = squash(getattr(req, "exact_snippet", "") or "") or full
    rows = [_evaluate_kind(kind, req, text, ctx, True)]
    second = _secondary_kinds(kind, req, ctx)
    rows += [_evaluate_kind(k, req, t, ctx, False) for k, t in second]
    kinds = [kind, *(k for k, _ in second)]
    return _whole_clause(_combine(rows), text, rows, kinds + ["emd_relief"] * (kind in ("emd", "tender_fee")), ctx, said)


_SCORING_RE = re.compile(r"\b(?:marks|marking\s+(?:scheme|criteria|system))\b(?!\s*(?:and|&|/|or)\s*(?:seals?|sign\w*|stamps?|labels?)\b)|\b\d+\s*(?:points?|marks?)\b|\b(?:points?|marks?)\s+(?:will|shall|are|is|to|awarded|given|allotted|for)\b|\b(?:scor(?:e|es|ed|ing)|weight\s*-?\s*ages?|weights?\s*[:=])\b|\bqcbs\b|\bअंक\b", re.I)
_SCORE_TITLE_RE = re.compile(rf"{_SCORING_RE.pattern}|\b(?:technical|bid|comparative)\s+evaluation\b|\bevaluation\s+(?:criteria|matrix|sheet|parameters?)\b", re.I)
_TO_QUALIFY_RE = re.compile(r"\b(?:must|shall|should|minimum|at\s*least|required|mandatory|essential|not\s+(?:be\s+)?less\s+than|qualify|reject\w*|disqualif\w*|ineligible)\b", re.I)


def _is_scoring(s: str) -> bool:
    """The sentence gives marks for reaching a figure. Weightage that raises old figures to today's prices is not that."""
    return bool(_SCORING_RE.search(s)) and not (_RAISED_RE.search(s) and _PER_YEAR_RE.search(s))


def _only_scored(req: Any, row: Evaluation, ctx: Context) -> Evaluation:
    """Falling short in a clause that gives marks costs marks, not the bid, unless another sentence of it sets a minimum that is missed."""
    parts, title = sentences(squash(getattr(req, "exact_snippet", "") or "") or req_text(req)), getattr(req, "title", "") or ""
    kept = [s for s in parts if not _is_scoring(s)]
    if row.status != "NON_COMPLIANT" or len(kept) == len(parts) and not _SCORE_TITLE_RE.search(title):
        return row
    if bars := [s for s in kept if _TO_QUALIFY_RE.search(s)]:
        own = _stand_in(req, ". ".join(s.rstrip(" .;") for s in bars) + ".")
        own.title, own.numeric_value = "", None
        if len(kept) == len(parts) and not re.search(r"\bqualify\b|\breject|\bineligible\b|\bdisqualif|\bminimum\b|\bmandatory\b", " ".join(bars), re.I):
            pass            # under a heading on marks, "should have" may still only describe what earns them
        elif evaluate_with(own, replace(ctx, requirements=[own if r is req else r for r in ctx.requirements])).status == "NON_COMPLIANT":
            return row
    return replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, clause_unclear=True, how_to_fix="Work out your marks, and check if the tender sets a minimum score.",
                   rationale=f"{row.rationale} But this clause gives marks, so falling short may cost marks and not the bid.")


_WINNER_RE = re.compile(r"\b(?:successful|selected|winning|awarded)\s+(?:bidder|tenderer|contractor|agency|firm|vendor|supplier)s?\b[^.;]{0,40}\b(?:shall|will|must|should|has\s+to|is\s+required\s+to)\b", re.I)


def _only_after_award(req: Any, row: Evaluation, ctx: Context) -> Evaluation:
    """A duty of the bidder who wins is no condition to bid. What the other sentences ask still counts."""
    parts = sentences(squash(getattr(req, "exact_snippet", "") or "") or req_text(req))
    kept = [s for s in parts if not _WINNER_RE.search(s)]
    if row.status != "NON_COMPLIANT" or len(kept) == len(parts):
        return row
    if kept:
        own = _stand_in(req, ". ".join(s.rstrip(" .;") for s in kept) + ".")
        own.numeric_value = None
        if evaluate_with(own, replace(ctx, requirements=[own if r is req else r for r in ctx.requirements])).status == "NON_COMPLIANT":
            return row
    return replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, clause_unclear=True, how_to_fix="Check that you can do this if you win.",
                   rationale=f"{row.rationale} But this is asked of the bidder who wins, not to take part.")


def evaluate(req: Any, ctx: Context, all_facts: CompanyProfile | None = None) -> Evaluation:
    """
    One requirement's verdict on confirmed facts. `all_facts` is the same company with its unconfirmed values included:
    when those would change a failing answer, the row asks for the confirmation instead of failing.
    """
    snippet = squash(getattr(req, "exact_snippet", "") or "")
    if (whole := clause_repair.repair(snippet)) != snippet:      # words the PDF broke apart; the quote shown stays as it stands in the tender
        mended = _stand_in(req, whole)
        row = evaluate(mended, replace(ctx, requirements=[mended if r is req else r for r in ctx.requirements]), all_facts)
        row.citation = {**row.citation, "snippet": getattr(req, "exact_snippet", None)}
        return row
    row = evaluate_with(req, ctx)
    if row.status == "NEEDS_REVIEW" and (half := clause_repair.without_hindi_half(snippet)):
        english = _stand_in(req, half)
        alone = evaluate_with(english, replace(ctx, requirements=[english if r is req else r for r in ctx.requirements]))
        row = alone if alone.status in ("COMPLIANT", "NON_COMPLIANT") else row
    if row.status in ("NEEDS_REVIEW", "MISSING") and (sure := _met_without_help(req, ctx)):
        row = sure
    row = _only_after_award(req, _only_scored(req, row, ctx), ctx)
    if row.status in ("NON_COMPLIANT", "MISSING") and all_facts is not None:
        alt = evaluate_with(req, replace(ctx, company=all_facts))
        if _SEVERITY[alt.status] < _SEVERITY[row.status] or (alt.have and not row.have):
            row = replace(row, status="NEEDS_REVIEW", have="Confirm your details", shortfall=None, disqualifier=None, confirmable=False,
                          awaiting_confirmation=True, clause_unclear=False,
                          rationale="We read a value for this from your documents. Confirm it and we will use it here.",
                          how_to_fix="Open Company and confirm the details waiting there.")
    if row.status == "NON_COMPLIANT" and (line := _let_in_elsewhere(req, row, ctx)):
        row = replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, clause_unclear=True, unread=[line[:300]],
                      rationale=row.rationale + f" But another part of the tender says “{line[:200]}”, which may change this.", how_to_fix="Read that line to see if it lets you in another way.")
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
                    "snippet": getattr(req, "exact_snippet", None), "status": getattr(req, "citation_status", None),
                    "doc_id": str(doc) if (doc := getattr(req, "source_doc_id", None)) else None}
    if row.disqualifier and not getattr(req, "is_mandatory", True):
        row.disqualifier = None
    return row
