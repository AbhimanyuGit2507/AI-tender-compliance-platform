"""Which kind of condition a clause is, and which of its sentences speak of that kind."""
from __future__ import annotations

import re
from types import SimpleNamespace
from functools import lru_cache
from typing import Any

from app.services import compliance_rules as rules
from app.services import credentials as creds
from app.services.clause_text import WORD_NUM, named_financial_years, sentences, squash, window_years
from app.services.money_parse import bounded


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
