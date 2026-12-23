"""
What is left of a clause once everything a rule understood is taken out of it.

A rule reads a figure, a period, a count. Whatever else the clause says (a place, a size, "in any one year", a second
condition) is a condition nobody checked. So a requirement is met only when nothing is left here: every word must
belong to a phrase the rule used, or to the plain words such clauses are written with. The lists say what is
understood, never what is dangerous, so a wording nobody thought of stays open instead of passing.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

from app.services.clause_text import sentences, squash
from app.services.money_parse import find_money, fold_digits

BLANK = "\x01"
MONEY_KINDS = {"turnover", "net_worth", "solvency", "working_capital", "similar_work", "emd", "tender_fee", "bid_capacity"}


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


# Words that carry no condition of their own in any clause.
_COMMON = _words("""
a an the of in on at to for by with from as is are be been being was were has have having had shall should must will would can could may
that which who whose whom it its their his her this these those such and or also then there here so s es i e etc namely
bidder bidders tenderer tenderers contractor contractors applicant applicants firm firms company companies agency agencies participant
participants party intending prospective interested offeror
bid bids bidding tender tenders tendering tendered nit rfp offer offers quotation proposal notice invitation document documents
submit submits submitted submitting submission furnish furnished furnishing provide provided produce produced enclose enclosed enclosing
attach attached attaching upload uploaded uploading accompanied accompany supported supporting support show showing shown proof evidence documentary
copy copies scanned self attested legible photocopy format proforma prescribed requisite relevant necessary letterhead original online
eligibility eligible criteria criterion requirement requirements required require requires requiring qualification qualifications qualify
qualified qualifying technical financial general particulars details detail description condition conditions mandatory compulsory compulsorily
essential essentially minimum least please note following under per regarding respect towards wherever
rejected rejection reject summarily liable otherwise disqualified disqualification considered responsive failing evaluation evaluated
meet meets meeting fulfil fulfill fulfils fulfilling satisfy satisfying satisfied possess possesses possessing hold holds holding held
rs inr rupees amount amounts value figure figures sum
निविदाकार निविदा का की के को में से है हैं हो होना होनी होने चाहिए चाहिये एवं और तथा द्वारा पर ठेकेदार फर्म प्रमाण पत्र प्रति संलग्न करना करें जिसकी जिसका जो ही पात्र होंगे होगा
जिसमें न्यूनतम अनिवार्य आवश्यक रु रू रुपये राशि
""")

# Condition words are understood only inside these phrases.
_COMMON_PHRASES = tuple(re.compile(p, re.I) for p in (
    r"\b(?:shall|should|must|will)?\s*not\s+(?:be\s+)?(?:less(?:er)?|lower|below)\b(?:\s+than)?|\bno(?:t)?\s+less\s+than\b|(?:से\s+)?कम\s+(?:न|नहीं)\s+(?:हो\w*)|कम\s+से\s+कम",
    r"\bequal\s+to\s+or\s+(?:more|greater|higher)\s+than\b|\b(?:more|greater|higher)\s+than\s+or\s+equal\s+to\b|\bequal\s+to\b",
    r"\b(?:clause|section|para(?:graph)?|annexure|annex|appendix|form|schedule|item|table|chapter|volume|page|sl|sr|s)\b\s*[-–:.]*\s*(?:no\.?\s*)?"
    r"[-–'\"“]?(?:\d[\d.]*(?:\s*\([a-z0-9]{1,4}\))*(?:[-/]?(?-i:[A-Z]))?|(?-i:[IVX]+(?:-[A-Z])?|[A-Z](?:-?\d+)?))(?![\w])['\"”]?",
    r"\bas\s+(?:given|mentioned|specified|stated|detailed|described|indicated|required|prescribed)\s+(?:above|below|under|herein)?\b",
    r"\bgiven\s+(?:above|below)\b|\bas\s+(?:under|below|follows)\b|\bfollowing\b",
    r"\bwithout(?=[^.;]{0,120}\b(?:reject|disqualif|non\s*-?\s*responsive))",
    r"\bnot(?=\s+(?:accompanied|submitting|submitted|enclos|supported|meeting|fulfil|satisfy|having|possessing|holding)[^.;]{0,120}\b(?:reject|disqualif|not\s+be\s+consider))",
))
_MARKER_RE = re.compile(rf"\((?:[ivx]{{1,4}}|[a-hA-H]|\d{{1,2}})\)|(?:(?<=^)|(?<=[;:.,]\s)|(?<=\sor\s)|(?<=/\s)|(?<={BLANK}\s))(?:[ivx]{{1,4}}|[a-hA-H]|\d{{1,2}})[.)](?=\s)")
# "4.2.1 The Bidder shall ...": the clause's own number.
_CLAUSE_NO_RE = re.compile(r"(?:(?<=^)|(?<=;\s)|(?<=\.\s))\d{1,2}(?:\.\d{1,2}){1,4}\.?(?=\s+(?!(?:Crores?|Cr|Lakhs?|Lacs?|MW|MLD|KLD|KM|Km|MT|Mtrs?|M|KV|kV|KVA|MVA|Nos?|Ha|Sqm|Cum)\b)[A-Z])")
_WORD_FIGURE_RE = re.compile(r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|twelve)\s*\(\s*\d{1,2}\s*\)|\b\d{1,2}\s*\(\s*(?:one|two|three|four|five|six|seven|eight|nine|ten|twelve)\s*\)", re.I)
_MONEY_TAIL_RE = re.compile(r"\s*(?:\(s\)\s*)?(?:/-|/=)?\s*(?:\)\s*)?(?:only\b)?\s*(?:\(\s*(?:rupees|rs)?[^()0-9]{0,90}\bonly\s*\)?)?\s*(?:(?:or|and)\s+(?:more|above|higher)\b)?|\s*मात्र", re.I)
_MONEY_HEAD_RE = re.compile(r"(?:\b(?:more|greater|higher)\s+than|\bexceed(?:s|ing)?|\bin\s+excess\s+of|>\s*=?|≥)\s*$", re.I)
_PCT = r"\d{1,3}(?:\.\d+)?\s*(?:%|per\s*cent\b|percent\b|प्रतिशत)"
_BASE = (r"(?:total\s+)?(?:estimated|advertised|tendered|approximate|probable|nit|bid|tender|contract|project)?\s*(?:cost|value|amount|price)\s*(?:of\s+(?:the\s+)?(?:work|works|"
         r"tender|contract|project|bid|nit|package)s?|put\s+to\s+(?:tender|bid))*|\becv\b|\becpt\b|\bpac\b|अनुमानित\s+(?:लागत|राशि)")
PCT_OF_BASE_RE = re.compile(rf"{_PCT}\s*(?:\([\w\s%-]{{0,30}}\)\s*)?(?:of\s+|का\s+|की\s+|के\s+)?(?:the\s+|a\s+)?(?:{_BASE})", re.I)

_CERTIFIED = _words("""audited balance sheet sheets profit loss account accounts statement statements chartered accountant accountants ca udin certified duly certificate
certificates statutory auditor auditors signed issued seal books finance annual report""")
_VOCAB: dict[str, frozenset[str]] = {
    "turnover": _CERTIFIED | _words("""turnover turn over average avg annual annually yearly gross achieved achieve attained during financially capability capacity standing contractual period number
        औसत वार्षिक टर्नओवर कारोबार वित्तीय"""),
    "net_worth": _CERTIFIED | _words("net worth networth financially capability capacity standing"),
    "solvency": _words("""solvency solvent certificate certificates bank banks banker bankers bankers' issued certified amounting worth financially capability capacity standing
        हैसियत सॉल्वेंसी बैंक"""),
    "working_capital": _CERTIFIED | _words("""working capital liquid asset assets credit line lines facility facilities access availability available bank banks financially capability
        capacity funds"""),
    "profit": _CERTIFIED | _words("incurred incur profit profits profitable profitability loss losses net after tax record during positive making earned financially"),
    "bid_capacity": _CERTIFIED | _words("""bidding available assessed capacity calculated calculation computed worked out formula where x n b c m number years prescribed completion works
        work civil engineering execution executed maximum taking into account completed progress price prices level current updated existing commitments commitment going ongoing on
        invited estimated cost total expected inter alia equal exceed exceeds put period multiplying factor hand balance"""),
    "similar_work": _words("""similar nature type category class kind work works job jobs contract contracts project projects order orders experience experienced executed executing execution
        completed complete completes completing completion period successful successfully satisfactory satisfactorily past performance certificate certificates cost costing costs valued valuing worth
        amounting equal estimated advertised put issued engineering estimate definition respective successfully
        विगत पिछले समान कार्य कार्यों अनुभव लागत पूर्ण किया किये अनुमानित मूल्य"""),
    "certificate": _words("""valid validity certificate certificates certification certified registration registrations registered register licence licences license licenses licensed number no code issued
        issuing issue authority concerned competent department departments government enlisted enlistment empanelled empanelment enrolled enrolment class category grade act mp miscellaneous
        provisions statutory card duly holder accreditation accredited standard standards management system quality iso level maturity compliance legal legally active existing विभाग श्रेणी लोक निर्माण पंजीकरण पंजीकृत पंजीयन"""),
    "emd": _words("""emd earnest money deposit deposited bid security tender fee fees processing cost paid pay payable payment payments mode through via neft rtgs imps upi net banking netbanking gateway
        portal e demand draft drafts dd bank banks banker's bankers guarantee bg bgs fixed fd fdr receipt receipts term insurance surety bond pledged scheduled nationalised nationalized commercial
        drawn cheque cheques payee crossed electronic electronically mstc gem treasury challan account ifsc remitted remit separately along either non refundable nonrefundable gst inclusive including plus transaction
        charges declaration lieu exact interest धरोहर बयाना जमा"""),
    "jv_terms": _words("""joint venture ventures jv jvs consortium consortia partner partners member members lead allowed permitted accepted acceptable applicable agreement mou jointly severally
        share maximum number participation participate formed association individual sole"""),
    "mse_relief": _words("""mse mses msme msmes micro small enterprise enterprises startup startups udyam nsic registered registration certificate valid exemption exempted relaxation relaxed relax
        exempt preference purchase benefit benefits policy public procurement order granted given allowed available applicable prior turnover experience years past emd avail availing claim claiming
        dpiit recognised recognized government india goi"""),
}
_VOCAB["registration"], _VOCAB["tender_fee"] = _VOCAB["certificate"], _VOCAB["emd"]

_AUDIT_DAY = (r"(?:\b(?:for\s+the\s+(?:year|period)\s+)?(?:ending|ended|as\s+on|as\s+at|as\s+of|upto|up\s+to)\s+)?(?:the\s+)?31(?:st)?\s*(?:of\s+)?march,?\s+of\s+(?:the\s+)?"
              r"(?:(?:immediate(?:ly)?|last)\s+)?(?:previous|preceding|last)\s+(?:financial\s+)?year")
_LAST_AUDIT = (r"\b(?:as\s+per\s+|as\s+on\s+|in\s+|from\s+)?(?:the\s+)?(?:date\s+of\s+)?(?:the\s+)?(?:last|latest|preceding)\s+audited\s+(?:balance\s+sheets?|accounts?|financial\s+statements?)")
_BID_DAY = (r"\b(?:as\s+)?(?:on|at|upto|up\s+to|till|as\s+on|as\s+of)\s+(?:the\s+)?(?:last\s+|due\s+|closing\s+)?(?:date|day|time)(?:\s+and\s+time)?(?:\s+of)?(?:\s+(?:the\s+)?(?:bid|tender|offer)s?)?\s+"
            r"(?:submission|opening|closing|receipt)(?:\s+of\s+(?:the\s+)?(?:bid|tender|offer)s?)?")
_PHRASES: dict[str, tuple[re.Pattern, ...]] = {k: tuple(re.compile(p, re.I) for p in v) for k, v in {
    "turnover": (_AUDIT_DAY, _LAST_AUDIT, r"\(?\s*(?:excluding|exclusive\s+of|net\s+of)\s+gst\s*\)?", r"\bon\s+construction\s+works?\b", r"\byears?\s+in\s+which\s+no\s+turn\s*-?\s*over\s+is\s+shown\s+(?:would|will|shall)\s+also\s+be\s+considered\s+for\s+working\s+out\s+the\s+average", PCT_OF_BASE_RE.pattern,
                 r"\(\s*(?:rs\.?|₹|inr)?\s*in\s+(?:lakhs?|lacs?|crores?)\s*\)"),
    "net_worth": (_AUDIT_DAY, _LAST_AUDIT, _BID_DAY, PCT_OF_BASE_RE.pattern, r"\bas\s+on\s+(?:the\s+)?last\s+day\s+of\s+(?:the\s+)?(?:previous|preceding|last)\s+(?:financial\s+)?year"),
    "solvency": (r"\bfrom\s+any\b|\bany\s+(?=(?:nationali|schedul|commerc|bank))", r"\b(?:nationali[sz]ed|scheduled|commercial)\b(?=[\s/,]*(?:or\b|and\b|/|,|nationali|schedul|commerc|bank|\s)*)",
                 PCT_OF_BASE_RE.pattern),
    "working_capital": (_AUDIT_DAY, _LAST_AUDIT, r"\b(?:nationali[sz]ed|scheduled|commercial)\s+banks?", PCT_OF_BASE_RE.pattern),
    "profit": (_AUDIT_DAY, _LAST_AUDIT, r"\bnot\s+(?:have\s+)?(?:incurred|incur)\s+(?:any\s+)?(?:loss\w*)?", r"\bconsecutive\b", r"\bin\s+(?:not\s+)?more\s+than\s+(?:one|two|three|\d)\s*(?:\(\s*\w+\s*\)\s*)?years?"),
    "bid_capacity": (r"\bat\s+(?:the\s+)?current\s+price\s+level", r"\bmore\s+than\s+(?=(?:the\s+)?(?:total\s+)?(?:bid|estimated|tender|amount|value))", r"\bin\s+any\s+one\s+(?:financial\s+)?year\b",
                     r"\bduring\s+(?:the\s+)?(?:next\s+)?n\s+years?|\bduring\s+(?:the\s+)?(?:completion\s+)?period\s+of\s+completion\b|\bfor\s+(?:which\s+)?(?:the\s+)?(?:bids?|tenders?)\s+(?:is|are|has\s+been)?\s*invited",
                     r"\bas\s+well\s+as\b", r"\bonly\s+if\b", r"\bnext\b(?=[^.;]{0,20}\byears?)"),
    "similar_work": (r"\b(?:any\s+(?:one\s+)?|either\s+(?:one\s+)?|one\s+)of\s+the\s+(?:following|above|below)(?:\s+(?:criteria|conditions|options))?|\beither\b", r"\bcompleted\s+or\s+substantially\s+completed\b",
                     r"\beach\b(?=\s*(?:\(|of\b|cost|valu|work|contract|not\b|at\s*least|having|worth|with\b|amount|minimum|equal|\x01|rs|₹|inr|,|;|\.|or\b|$|\d|in\s+(?:the\s+)?last|during|completed))",
                     r"\b(?:from|by)\s+(?:the\s+)?(?:client|employer|owner)s?\b", r"\b(?:ongoing|on\s*-?\s*going|incomplete|running)\s+works?\s+(?:shall|will|are|is)\s+not\s+(?:be\s+)?(?:considered|counted|accepted|eligible)", _PCT,
                     r"\b(?:in|under|through|by|against)\s+(?:a\s+|one\s+)?single\s+(?:contract|work\s*order|order|agreement)\b", r"\bas\s+(?:a\s+)?(?:prime|main|sole)\s+contractor\b",
                     r"\b(?:the\s+)?(?:(?:work|completion|experience|performance)\s+)*certificates?\s+(?:to\s+be\s+|shall\s+be\s+|should\s+be\s+|must\s+be\s+|duly\s+)*(?:signed|issued|certified|countersigned)\s+by\s+"
                     r"(?:an?\s+|the\s+)?(?:officer|authority)?\s*(?:not\s+below|of|in)?\s*(?:the\s+)?(?:rank\s+of\s+)?(?:an?\s+|the\s+)?(?:executive\s+engineer|competent\s+authority|engineer\s*-?\s*in\s*-?\s*charge|client|employer)"
                     r"(?:\s+or\s+(?:equivalent|above|its\s+equivalent))?", r"\b(?:signed|issued)\s+by\s+(?:an?\s+)?officer\s+not\s+below\s+(?:the\s+)?(?:rank\s+of\s+)?executive\s+engineer"),
    "certificate": (_BID_DAY, r"\(\s*regulation\s+(?:and|&)\s+abolition\s*\)", r"\b(?:or|and)\s+(?:above|higher)(?:\s+(?:class|category|grade))?\b", r"\bif\s+(?:applicable|any)\b|\bwherever\s+applicable\b", r"\bact,?\s*(?:19|20)\d\d\b",
                    r"\bor\s+(?:its\s+)?equivalent\b", r"\b(?:any\s+)?(?:(?:central|state)\s*(?:/|or|and)?\s*){0,2}(?:government|govt)\s+(?:departments?|organi[sz]ations?|bod(?:y|ies))",
                    r"\bany\s+(?=state\s)|\bstate\b(?=\s+(?:pwd|public|government|govt))"),
    "emd": (r"\bin\s+favou?r\s+of\s+[^.;]{0,120}", r"\bpayable\s+at\s+[^.;,]{0,60}", r"\b(?:valid(?:ity)?|beyond)\b[^.;]{0,40}?\d{2,3}\s*(?:\(\s*[\w ]+\s*\)\s*)?days(?:\s+(?:beyond|from|after)\s+[^.;]{0,70})?",
            r"[^.;]*\b(?:refund|return|forfeit|releas)\w*\b[^.;]*", r"\bno\s+interest\b|\b(?:mode|portal|gateway|online|transfer)\s+only\b", r"\bin\s+(?:the\s+)?(?:form|shape)\s+of\b|\bany\s+(?=(?:nationali|schedul|commerc|bank|of\s+the\s+follow))|\bin\s+lieu\s+of\b", PCT_OF_BASE_RE.pattern,
            _PCT + r"\s*gst"),
    "jv_terms": (r"\bincluding\s+(?=(?:joint|jv|consort))", r"\bmaximum\s+(?:of\s+)?(?:\d|two|three|four|five)\s*(?:\(\s*\w+\s*\)\s*)?(?:partners?|members?)", r"\b(?:not\s+(?:be\s+)?(?:more\s+than|exceed(?:ing)?)|up\s*to)\s+(?:\d|two|three|four|five)\s*(?:\(\s*\w+\s*\)\s*)?(?:partners?|members?)"),
    "mse_relief": (r"\bstart\s*-?\s*ups?\b", r"\bsubject\s+to\s+(?:meeting|their\s+meeting|fulfil\w*)\s+[^.;]{0,30}?quality\s+(?:and|&)\s+technical\s+specifications?",),
}.items()}
_PHRASES["registration"], _PHRASES["tender_fee"] = _PHRASES["certificate"], _PHRASES["emd"]
# Money and "at the closing date" mean nothing special here; the row's own rule looks at the figures.
_PHRASES["emd_relief"] = (re.compile(r"\bstart\s*-\s*ups?\b|\bstart\s+ups?\b", re.I), re.compile(r"\b100\s*%|\bfully\b|\bcompletely\b", re.I), re.compile(r"\b(?:rule|gfr)\s*[-–]?\s*170\b(?:\s*\(\w+\))*|\bgfr[\s,-]*(?:19|20)\d\d\b|\border,?\s*(?:19|20)\d\d\b", re.I),
                          re.compile(r"\bnot\s+(?:be\s+)?required\s+to\b|\bneed\s+not\b|\bsubject\s+to\s+(?:the\s+)?(?:submission|production)\s+of\b|\bon\s+(?:the\s+)?(?:submission|production)\s+of\b", re.I))
_VOCAB["emd_relief"] = _VOCAB["mse_relief"] | _VOCAB["emd"] - _words("plus non interest") | _words(
    "bidder mse units unit industries industry ssi dic kvic from under scheme payment submission deposit waived waiver waive stand stands seek sought having valid yes ministry msme")

_JV = r"(?:joint\s+ventures?|consorti(?:um|a)|jvs?)"
_JV_RE = re.compile(rf"\b{_JV}\b|\b(?:lead|each|other)\s+(?:partner|member)", re.I)
_JV_RULE_RE = re.compile(rf"(?:\b(?:the\s+)?(?:formation\s+of\s+|participation\s+(?:by|of|through|in)\s+|bids?\s+(?:by|from)\s+)?\(?{_JV}\)?(?:\s*(?:/|or|and|,)\s*\(?{_JV}\)?)*\s*(?:/\s*\w+\s+)?(?:bids?\s+)?"
                         r"(?::|-|–|(?:is|are|shall|will|may|can)\s+)?\s*(?:not\s+|also\s+|be\s+)*(?:allowed|permitted|accepted|acceptable|considered|entertained|eligible|applicable|permissible)"
                         rf"|\bno\s+{_JV}\b(?:\s*(?:/|or)\s*{_JV})*(?:\s+(?:is|are|shall\s+be|will\s+be)\s+(?:allowed|permitted|accepted|considered|entertained))?)", re.I)
# From here on the sentence speaks to a joint venture only.
_JV_SCOPE_RE = re.compile(rf"\b(?:in\s+(?:the\s+)?case\s+of|in\s+case|if|for|where)\b[^.;]{{0,40}}?\b{_JV}\b|\b(?:the\s+)?(?:lead|each|every|all|other)\s+(?:the\s+)?(?:partner|member)s?\b|\b(?:partner|member)s?\s+of\s+(?:the\s+)?{_JV}\b|"
                          rf"\b(?:the\s+)?{_JV}\s+(?:shall|must|should|may|can|agreement|partners?|members?|mou|has|have|to)\b|\ba\s+{_JV}\s+(?:shall|must|should)\b", re.I)
_SOLO_AGAIN_RE = re.compile(r"[,;:]?\s*\b(?:and|but|while|whereas|however|further|also)\b,?\s+(?:that\s+)?(?:the\s+|a\s+|every\s+|any\s+)?(?:sole\s+|single\s+|individual\s+)?(?:bidder|tenderer|contractor|applicant|firm|company)s?\s+"
                            r"(?:must|shall|should|has|have|is|are|will|also)\b", re.I)
_TOKEN_RE = re.compile(r"[a-z]+(?:['’][a-z]+)?|\d+(?:[.,]\d+)*\s*%?|[ऀ-ॣ]+", re.I)


# Plain words that still make a condition when they stand together: what the bidder must be, or whose figure is meant.
_HIDDEN_RE = re.compile(r"\b(?:be|is|are|being)\s+(?:an?\s+)?(?:\w+\s+){0,3}?(?:company|firm|agency)\b|\bholding\s+(?:company|firm)\b|\b(?:its|their|his)\s+(?:contractors?|clients?|company|firm)\b", re.I)


def singular(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _cut(shown: list[str], start: int, end: int) -> None:
    for i in range(start, end):
        shown[i] = BLANK


def _cut_jv(text: str, shown: list[str]) -> None:
    """A sole bidder is not bound by what the clause asks of a joint venture. What it asks of the bidder stays."""
    pos = 0
    for s in sentences(text):
        at = text.find(s, pos)
        if at < 0:
            continue
        pos = at + len(s)
        if not _JV_RE.search(s):
            continue
        for m in _JV_RULE_RE.finditer(s):
            _cut(shown, at + m.start(), at + m.end())
        rest = "".join(shown[at:at + len(s)])
        if m := _JV_SCOPE_RE.search(rest):
            # "Bidders in case of JV ..." binds from the scope words on; what stands before them is read normally.
            again = _SOLO_AGAIN_RE.search(rest, m.end())
            _cut(shown, at + m.start(), at + (again.start() if again else len(s)))


def leftover(text: str | None, kinds: Iterable[str], read: Iterable[str | re.Pattern] = (), words: Iterable[str] = ()) -> list[str]:
    """
    The pieces of `text` no rule understood, as they stand in the clause. `kinds` are the rules that read it, `read` the
    exact phrases those rules used, `words` further words that are answered (the name of the matching work).
    """
    kinds = list(kinds)
    t = fold_digits(squash(text))
    shown = list(t)
    known = _COMMON.union(*(_VOCAB.get(k, frozenset()) for k in kinds)) | {w.lower() for w in words}
    known = known | {singular(w) for w in known}
    for item in read:
        if not item:
            continue
        rx = item if isinstance(item, re.Pattern) else re.compile(re.escape(fold_digits(squash(item))), re.I)
        for m in rx.finditer(t):
            _cut(shown, m.start(), m.end())
    if "jv_only" not in kinds:
        _cut_jv(t, shown)
    for rx in (*(p for k in kinds for p in _PHRASES.get(k, ())), *_COMMON_PHRASES):
        for m in rx.finditer("".join(shown)):
            _cut(shown, m.start(), m.end())
    if MONEY_KINDS & set(kinds):
        for a in find_money(t):
            head = _MONEY_HEAD_RE.search(t[:a.start])
            tail = _MONEY_TAIL_RE.match(t, a.end)
            _cut(shown, head.start() if head else a.start, tail.end() if tail else a.end)
    for rx in (_WORD_FIGURE_RE,):
        now = "".join(shown)
        for m in rx.finditer(now):       # "seven (7)": one figure, still a figure
            inner = m.group().index("(")
            _cut(shown, m.start() + inner, m.end())
    for rx in (_MARKER_RE, _CLAUSE_NO_RE):
        for m in rx.finditer("".join(shown)):
            _cut(shown, m.start(), m.end())
    now = "".join(shown)
    return _pieces(t, now, known) + [t[m.start():m.end()] for m in _HIDDEN_RE.finditer(now)]


def _pieces(original: str, shown: str, known: frozenset[str] | set[str]) -> list[str]:
    out: list[str] = []
    start = end = gap = None
    before: list[int] = []

    def close() -> None:
        nonlocal start
        if start is not None:
            piece = original[start:end].strip(" ,;:.()-–")
            if piece and piece not in out:
                out.append(piece)
        start = None

    last = 0
    for m in _TOKEN_RE.finditer(shown):
        word = m.group().lower().replace("’", "'")
        plain = word in known or singular(word) in known or singular(word.split("'")[0]) in known
        if re.search(r"[.;]\s|\x01", shown[last:m.start()]):
            if re.search(r"[.;]\s", original[last:m.start()]):
                close()
            before = []
        last = m.end()
        if plain:
            before.append(m.start())
            gap = (gap or 0) + 1
            if gap > 4:
                close()
            continue
        if start is None:
            start = before[-2] if len(before) >= 2 else before[-1] if before else m.start()
        end, gap, before = m.end(), 0, []
    close()
    return out


_LOOSENS_RE = re.compile(r"\b(?:or|either|alternativ\w*|relax\w*|exempt\w*|waive\w*|unless|except\w*|if|lower|lesser|less|aggregate\w*|cumulativ\w*|total\w*|sum|combined|together|taken|altogether|"
                         r"holding|parent|subsidiar\w*|group|sister|associates?|affiliat\w*|promoters?|oem|manufacturer\w*|prefer\w*|desir\w*|optional|provided|whichever|pro\s*-?\s*rata|partners?|"
                         r"not\s+(?:applicable|mandatory|required|necessary|essential)|or\s+so|between|across|all\s+years)\b", re.I)
_NARROWS_RE = re.compile(r"^(?:and|also|including|with|within|from|only|having|in\s+(?:the\s+)?state|located|situated|excluding|other\s+than)\b", re.I)


def may_undo_failure(pieces: list[str], kind: str) -> bool:
    """
    Whether what was not understood could turn a failure into a pass. A further condition cannot. Another way of adding
    up, an alternative or a relaxation can, and so can an unknown word around the figure itself.
    """
    if any(_LOOSENS_RE.search(p) for p in pieces):
        return True
    return kind in ("turnover", "net_worth", "solvency", "working_capital", "bid_capacity", "profit") and any(not _NARROWS_RE.search(p) for p in pieces)
