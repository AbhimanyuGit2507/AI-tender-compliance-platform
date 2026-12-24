"""
Does a clause ask the bidder for a paper with the bid? A mention is not enough: tenders also name EPF in payment clauses,
machinery in site clauses and methods in quality clauses. Three answers:
"asked"  a clause, or the opening line of its list, tells the bidder to give it with the bid
"maybe"  a condition the bidder must meet, with no word on which paper proves it: shown as "Check if this is needed"
None     something else: work after the award, a payment, a definition, a form's own words
"""
from __future__ import annotations

import re

from app.services.bidpack.rules import Corpus, Sentence

ASKED, MAYBE = "asked", "maybe"

_GIVE = re.compile(r"\b(?:submit\w*|submission|upload\w*|furnish\w*|enclos\w*|attach\w*|append\w*|annex(?:ed)?|produce[ds]?|accompan\w*|provide[ds]?|scan(?:ned)?|self[\s-]*(?:attested|certif\w+)|photo\s*cop(?:y|ies)|cop(?:y|ies)\s+of|documentary\s+(?:proof|evidence)|supported\s+by|statement\s+showing|give|as\s+per\s+(?:form|annexure|appendix|proforma|format)|shall\s+contain)\b|"
                   r"प्रस्तुत|संलग्न|अपलोड|जमा\s+कर", re.I)
_TOLD = re.compile(r"^\W*(?:upload|submit|enclose|attach|furnish)\b|\b(?:shall|must|should|will|has\s+to|have\s+to|needs?\s+to|(?:is|are|be)\s+(?:also\s+)?(?:required|requested|mandatory|compulsory)|required|mandatory|(?:is|are)?\s*to\s+be|may|please|kindly|along\s*with|compulsor\w+)\b|करना|करें|अनिवार्य|आवश्यक|होगा|होंगे", re.I)
_BID = r"(?:bids?|tenders?|offers?|proposals?|quotations?|applications?|rfp|rfs)"
_WITH_BID = re.compile(rf"\b(?:along\s*with|with|at\s+the\s+time\s+of|as\s+(?:a\s+)?part\s+of|accompan\w+|period\s+of)\s+(?:submission\s+of\s+|submitting\s+|uploading\s+)?(?:the\s+|their\s+|his\s+|its\s+|this\s+|each\s+)?(?:/\s*their\s+)?(?:e-?\s*)?(?:(?:technical|online|price|first)[\s-]*)?{_BID}\b|"
                       rf"\b(?:technical|techno[\s-]*commercial|pre[\s-]*qualification|eligibility)\s+(?:e-?)?{_BID}\b|\bbid\s+submission|\b(?:cover|envelope|packet)\s*[-–]?\s*['‘’\"“]?(?:[A-C1-3]|I{{1,3}}|one|two)\b|\bcheck\s*-?\s*list|\bfor\s+(?:evaluation|eligibility|qualif\w+)|निविदा\s+के\s+साथ", re.I)
_BIDDER = re.compile(r"\b(?:bidders?(?:\(s\))?|tenderers?(?:\(s\))?|applicants?|participants?|offerors?|intending\s+(?:contractor|agency)|firms?|JV|joint\s+venture)\b|निविदाकार|बोलीदाता|निविदादाता", re.I)
# Work under the contract, not the bid.
_CONTRACT = re.compile(r"\b(?:the\s+)?(?:main\s+)?contractor\s*(?:\(s\)\s*)?(?:shall|will|has|have|must|should|fails?)\b|engineer[\s-]*in[\s-]*charge|contract\s+manager|\bthe\s+engineer\b|(?:running|final|monthly)\s+(?:account\s+)?bills?|\bRA\s+bills?|\bper\s+month|\b(?:every|each)\s+month|monthly|fortnight|wages|workers?\s+(?:or|and|/)\s+labou?r\s+employed|salar(?:y|ies)|labou?r\s+licen[cs]e|BOCW|"
                       r"\b(?:at|to)\s+(?:the\s+)?site\b|\bsite\s+lab|deployed\s+(?:personnel|staff|workers)|by\s+the\s+contractor|before\s+(?:the\s+)?(?:start|commencement|commencing|signing)|start\s+of\s+(?:the\s+)?work|letter\s+of\s+acceptance|\bLOA\b|performance\s+(?:guarantee|security)|programme\s+chart|"
                       r"specialized\s+agenc|associated?\s+(?:contractor|agency)|electrical\s+contractor|completion\s+(?:of\s+(?:the\s+)?work|plan)|taking[\s-]*over|defects?\s+liability|payment\s+(?:shall|will|of|is|done)|claim\s+payment|neighbouring\s+countr|\bthe\s+lab(?:oratory)?\s+(?:shall|will|must)|gate\s+pass|genuineness|reimburs|inspected|recovery\s+of", re.I)
# Not an ask at all: refusals, contents pages, a form's own first-person text, the department's own acts, what happens on a breach.
_NOT_ASK = re.compile(r"^\W*(?:[a-z]\.\s+)?(?:Have|Has|Do|Does|Did|Were|Was)\s+(?:not|never|no)\b|\bno\s+need\s+to\b|\b[Nn]o\b[^.;]{0,60}\bneed\s+be\b|need\s+not\b|not\s+(?:be\s+)?(?:required|necessary)|\b[Ii]\s*/\s*[Ww]e\b|\bWe\s+(?:hereby|have|give|confirm|enclose)|(?i:\bprovision\s+of\s+uploading|\bif\s+awarded|if\s+work\s+is\s+awarded|right\s+to\s+verify|(?:employer|(?<!signing )authority(?!\s+to\s+(?:seek|sign|obtain))|department|procuring\s+entity|bureau|buyer)\s+(?:shall|will|may|has|to)\s|"
                      r"deemed\s+to|(?<!financial )\bmeans\b(?!\s+(?:of|to)\b)|\bis\s+a\s+new\s+method)|(?i:\bseeking\s+(?:the\s+)?exemption)")
_DOTS = re.compile(r"\.{6,}|…{3,}|_{5,}")
_CONDITION = re.compile(r"\b(?:shall|should|must|is\s+required\s+to|are\s+required\s+to|has\s+to|having)\s+(?:also\s+|not\s+)?(?:have|be|possess|hold|meet|completed|successfully|satisfactorily)|\bminimum\b|\brequired\b|\bvalid\b|successfully\s+completed|न्यूनतम|होना\s+चाहिए|अनिवार्य", re.I)
_ONE_CASE = re.compile(r"^\W*(?:in\s+case\s+(?:the\s+)?(?:work|financial|firm|bidder\s+is|tenderer\s+is|of\s+(?:a\s+)?(?:JV|joint|partner|propriet|private|company|firm))|if\s+the\s+(?:work|bidder\s+is|tenderer\s+is|firm\s+is))\b", re.I)
# A line that only names a paper: an item of a list whose opening line could not be read.
_NAMES_ONE = re.compile(r"^\W*(?:(?:self[\s-]*|duly\s+)?(?:certified|attested|notari[sz]ed|scan(?:ned)?|registered|valid|latest|audited)\s+){0,3}(?:true\s+)?(?:photo\s*)?(?:cop(?:y|ies)\b|certificate\s+(?:of|for|from)|(?:\w+\s+){0,3}certificate\b|affidavit|undertaking|declaration)|"
                        r"\bcertificates?\s+issued\s+by\b", re.I)
_MUST_HAVE = re.compile(_BIDDER.pattern.split("|निविदा")[0] + r"\s+(?:\w+\s+){0,3}(?:shall|should|must|is\s+required\s+to)\s+(?:also\s+|not\s+)?(?:have|possess|be\s+(?:registered|enlisted|holding))\b", re.I)
# "PAN card issued by the Income Tax Department. Mandatory": the paper's own name is the whole line.
_OWN_LINE = re.compile(r"\b(?:certificate|card|cop(?:y|ies)|order|affidavit|undertaking|deed|mandatory|licen[cs]e)\b", re.I)
_WORKS_WANTED = re.compile(r"(?:complet|execut)\w*[^.;]{0,120}(?:costing|value)\s+(?:\w+\s+){0,3}(?:not\s+less|at\s+least|equal)|successfully\s+completed\s+at\s+least", re.I)
_NOT_NOW = re.compile(r"\b(?:successful|selected|awarded)\s+(?:bidder|tenderer|contractor|agency|firm|vendor)|after\s+(?:the\s+)?(?:award|issue\s+of\s+(?:LOA|work\s+order)|acceptance\s+of\s+(?:the\s+|his\s+)?(?:bid|tender)|work\s+is\s+awarded)|"
                      r"whose\s+(?:bid|tender)\s+(?:is|has\s+been)\s+accepted|(?:weeks?|days?|months?)\s+(?:of|from)\s+(?:the\s+)?(?:date\s+of\s+)?(?:award|issue\s+of\s+(?:LOA|work\s+order))|(?:are|is)\s+not\s+to\s+be\s+(?:submit\w*|upload\w*)|"
                      r"shall\s+not\s+(?:be\s+)?(?:submit|upload|furnish)|during\s+(?:the\s+)?(?:execution|currency)|with\s+(?:each|every|the)\s+(?:\w+\s+)?bills?|सफल\s+(?:निविदाकार|बोलीदाता)", re.I)
_NEAR = 260
# "Bidder should meet the following eligibility criteria": the items are conditions, not papers.
_CRITERIA_LEAD = re.compile(r"criteri|\bconditions\b", re.I)
_LIST_WANTS = re.compile(r"following\s+(?:\w+\s+){0,4}(?:documents|certificates|papers|information)|\battach|check\s*-?\s*list|documents\s*:?\W*$|\b(?:submit|upload|furnish|enclose)\b", re.I)


def of_conditions(lead: str) -> bool:
    """The list is one of conditions to meet; its items are not papers by themselves."""
    return bool(_CRITERIA_LEAD.search(lead) and not _LIST_WANTS.search(lead))


def not_now(text: str) -> bool:
    return bool(_NOT_NOW.search(text) or _NOT_ASK.search(text))


def under_contract(text: str) -> bool:
    return bool(_CONTRACT.search(text) and not _WITH_BID.search(text))


def gives(text: str) -> bool:
    return bool(_GIVE.search(text))


def strength(s: Sentence, at: tuple[int, int]) -> str | None:
    """`at` is where the paper is named in the sentence. Long sentences are judged by the words around it."""
    near = s.text[max(0, at[0] - _NEAR):at[1] + _NEAR]
    if _DOTS.search(s.text[max(0, at[0] - 40):at[1] + 40]) and not re.search(r"to\s+be\s+submitted\s*:", near, re.I):
        return None  # a contents page, or a line to fill in a form
    if _NOT_NOW.search(s.lead) or _NOT_NOW.search(near) or _NOT_ASK.search(near):
        return None
    if re.search(r"\bfail(?:s|ure)?\s+(?:to|of|in)\s+(?:\w+\s+)?(?:submit|submission|furnish|upload|produc|comply)|will\s+also\s+be\s+considered", s.text[max(0, at[0] - _NEAR):at[1] + 120], re.I) and not re.search(r"\b(?:shall|must|should)\s+(?:also\s+)?(?:submit|furnish|upload|enclose|attach)", s.text[:at[0]], re.I):
        return None  # what follows when a paper is missing
    with_bid = bool(_WITH_BID.search(near))
    if s.lead and not of_conditions(s.lead):
        if _CONTRACT.search(near) and not with_bid and not (len(s.text) < 60 and _WITH_BID.search(s.lead)):
            return None
        if not (_CONTRACT.search(s.lead) and not _WITH_BID.search(s.lead)):
            return ASKED
    gives = bool(_GIVE.search(near))
    if gives and with_bid and _TOLD.search(near if at[0] > _NEAR else s.text[:at[1] + _NEAR]):
        return ASKED
    if _MUST_HAVE.search(near):
        return MAYBE if not (gives and _TOLD.search(near)) or _CONTRACT.search(near) else ASKED
    if _CONTRACT.search(near):
        return None
    if gives and _TOLD.search(near):
        return ASKED
    if _BIDDER.search(near) and _CONDITION.search(near) or re.search(r"minimum\s+(?:average\s+)?annual|(?:should|must)\s+have\s+(?:\w+ly\s+)?(?:complet|execut|a\s+valid)", near, re.I):
        return MAYBE
    if _WORKS_WANTED.search(near) or (len(s.text) < 400 and _NAMES_ONE.search(s.text)) or (at[0] <= 3 and len(s.text) < 140 and _OWN_LINE.search(s.text)):
        return MAYBE
    return None


def _cite(s: Sentence, at: tuple[int, int]) -> dict:
    """The clause as evidence. A long one is quoted from near the paper's name, so that the reader sees it."""
    if s.original:
        return s.cite()
    start = 0 if at[1] <= 380 else s.text.rfind(" ", 0, max(1, at[0] - 160)) + 1
    return {"doc_id": s.doc_id, "page": s.page, "quote": s.text[start:start + 400]}


def find(corpus: Corpus, pattern: str, strict: bool = False, unless: re.Pattern | None = None) -> tuple[dict, bool] | None:
    """
    (the clause as a citation, whether it is only a maybe): the first clause that asks, else the first that may.
    `strict` is for things a contract speaks of all the time (method, quality, machinery, staff): there "shall be
    furnished" asks for the bid only when the clause names the bidder or the bid, or it is on a list of papers.
    `unless` skips a list item that is about something else after all.
    """
    rx, maybe = re.compile(pattern, re.I), None
    for s in corpus.items:
        for m in rx.finditer(s.text):
            how = strength(s, m.span())
            if how == ASKED and not s.lead and _ONE_CASE.match(s.text) and m.start() > 30:
                how = MAYBE
            if how and unless is not None and s.lead and unless.search(s.text):
                continue
            if strict and how == ASKED and not s.lead and not _WITH_BID.search(s.text) and not (_BIDDER.search(s.text) and _GIVE.search(s.text)):
                how = MAYBE
            if how == ASKED:
                return _cite(s, m.span()), False
            if how == MAYBE and maybe is None:
                maybe = _cite(s, m.span())
    return (maybe, True) if maybe else None
