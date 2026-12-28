"""
What a list of "conditions" holds besides conditions: terms for whoever wins, advice, and the same paper asked for again.

A notice of 25 pages gives about a hundred lines with "shall". A contractor who has to settle each of them before the
answer is clear stops reading. Lines that nobody can meet or miss before bidding are set aside, and a repeated line points
to the first one. A line that names anything a bidder must have, show or be stays a condition: when in doubt, it stays.
"""
from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from app.services.clause_text import req_text, sentences

CONDITION, PAPER, TERM, REPEAT = "condition", "paper", "term", "repeat"

# Kinds a term is never made of: they are weighed against the company's figures.
_WEIGHED = {"turnover", "similar_work", "net_worth", "solvency", "bid_capacity", "working_capital", "profit", "experience_years",
            "jv_terms", "local_content", "oem_authorisation", "mse_relief", "location"}
_AFTER_RE = re.compile(
    r"\bsuccessful\s+(?:bidder|tenderer|contractor|agency|firm)s?\b|\bafter\s+(?:the\s+)?(?:award|issue\s+of\s+(?:the\s+)?(?:work\s+order|LOA|letter\s+of\s+(?:award|acceptance)))\b"
    r"|\bon\s+acceptance\s+of\s+(?:the\s+|his\s+|their\s+)?(?:tender|bid|offer)\b|\brunning\s+(?:account\s+)?bills?\b|\bdefect\s+liability\s+period\b"
    r"|\b(?:performance\s+(?:guarantee|security)|security\s+deposit)\s+(?:shall|will)\s+be\b|\bprevention\s+of\s+(?:child|sexual)\b", re.I)
_ADVICE_RE = re.compile(
    r"\b(?:bidder|tenderer|contractor|agenc|applicant)\w*\s+(?:is|are)\s+(?:hereby\s+)?(?:advised|requested|cautioned)\s+(?:to|that|not)\b"
    r"|\b(?:must|shall|should)\s+(?:carefully\s+)?(?:read|study|acquaint|familiari[sz]e)\b|\bcanvassing\b|\bexercise\s+influence\b|\bpressuri[sz]e\b"
    r"|\bno\s+claim\s+(?:will|shall)\s+be\s+entertained\b|\bincomplete\s+(?:bid|tender)s?\b[^.]{0,40}\b(?:liable|reject)", re.I)
# A line with any of these may ask for something the bidder must have or be, or must hand in, before the bid is opened.
_ASKS_RE = re.compile(
    r"\b(?:have|has|having|had|possess\w*|hold(?:s|ing)?|own(?:s|ing)?|experienc\w*|similar|licen[cs]\w*|regist\w*|enlist\w*|empanel\w*|turn\s*-?\s*over|eligib\w*|qualif\w*|solven\w*|net\s*worth"
    r"|class\s*-?\s*[IVX\dA-D]\b|certificat\w*|minimum|at\s*least|not\s+less\s+than|blacklist\w*|debar\w*|manufactur\w*|authori[sz]\w*|office\s+(?:in|at)|upload\w*|enclos\w*|affidavit|undertaking"
    r"|declar\w*|relative\w*|criminal|litigation|along\s*with\s+(?:the\s+)?(?:bid|tender|offer)|technical\s+bid)\b", re.I)


# Handed in with the bid or before it is opened, or shuts somebody out: never a term, whoever the sentence speaks of.
_BARS_RE = re.compile(
    r"\b(?:only|alone|compulsor\w*|mandator\w*|disqualif\w*|ineligib\w*|reserved|restricted|co-?operatives?|terminated|participat\w*|take\s+part|qualified|certified"
    r"|unsuccessful|refundable|demand\s+draft|(?:cover|envelope)\s*-?\s*(?:no\b|[\dIVX]))\b"
    r"|(?<!connection )\bwith\s+(?:(?:the|his|their|its)\s+)?(?:(?:price|financial|online|e-?|sealed)\s*-?\s*)?(?:bid|tender|offer|quotation)\b(?!\s+(?:conditions?|documents?|notice|terms?))"
    r"|\b(?:before|prior\s+to|at\s+the\s+time\s+of)\s+(?:the\s+)?(?:(?:last|due|closing|opening|submi\w+|bid|tender)\s+){1,2}"
    r"|\b(?:bid|tender|offer|quotation|firm|bidder|contractor|tenderer|applicant|agenc|compan)\w*\b[^.]{0,120}\b(?:not|never)\s+(?:be\s+)?(?:allow|permit|consider|entertain|accept|open|tak)", re.I)
# Said to every bidder, not to the winner, these are something to do before the bid is opened.
_HANDS_IN_RE = re.compile(
    r"\b(?:submit|submitted|furnish\w*|attach\w*|produce|produced|pay|paid|remit\w*|send|sent|deposited|earnest|EMD|bid\s+security|(?:tender|bid|processing)\s+(?:fee|cost)s?|bank\s+guarantee"
    r"|plants?|machiner\w*|equipments?|pre-?\s*bid|attend\w*)\b|\b(?:to|shall|must|should)\s+deposit\b|\bcost\s+of\s+(?:the\s+)?(?:tender|bid)|\bwithin\s+\d+\s*(?:km|kilomet)", re.I)
_BINDS_RE = re.compile(r"\b(?:shall|must|should|will|need\w*|require\w*|essential|necessary|reject\w*|cannot|not\s+(?:be\s+)?\w+ed)\b", re.I)
# "Canvassing ... and the tenders of contractors who resort to it will be rejected": a warning, whatever follows in the sentence.
_CONDUCT_RE = re.compile(r"\bcanvassing\b|\bexercise\s+influence\b|\bpressuri[sz]e\b", re.I)


# "Performance Guarantee: 5% of tendered value": only the title says what it is.
_SECURITY_TITLE_RE = re.compile(r"^\s*(?:(?:performance|bank|additional)\s+){0,2}(?:guarantee|security)(?:\s+(?:deposit|rate|amount|deduction))*\s*$|^\s*security\s+deposit\b[\w\s]{0,30}$|^\s*TDS\b", re.I)


def weight(ev: Any) -> int:
    """What decides a bid comes first: papers and figures to add, then figures to check, then the rest."""
    return (0 if ev.status == "MISSING" else 2) + (0 if ev.kind in _WEIGHED else 1)


def is_term(text: str) -> bool:
    """Every sentence that binds anybody is about what follows the award, or is advice; and nothing in it must be there before."""
    if _ASKS_RE.search(text):
        return False
    found = False
    for s in sentences(text):
        after = _AFTER_RE.search(s)
        if after or _ADVICE_RE.search(s):
            if not _CONDUCT_RE.search(s) and (_BARS_RE.search(s) or (not after and _HANDS_IN_RE.search(s))):
                return False
            found = True
        elif _BINDS_RE.search(s) or _BARS_RE.search(s) or _HANDS_IN_RE.search(s):
            return False
    return found


def _is_security(req: Any) -> bool:
    text = req_text(req)
    return bool(_SECURITY_TITLE_RE.search(str(getattr(req, "title", "") or "")) and not _ASKS_RE.search(text) and not _BARS_RE.search(text)
                and not re.search(r"\b(?:earnest|EMD|bid\s+security)\b", text, re.I))


def sort_out(reqs: list[Any], evs: list[Any], answered: set[Any] = frozenset()) -> list[Any]:
    """The same answers, each with its group. Terms and repeats no longer count; nothing that fails is ever set aside."""
    first: dict[tuple, Any] = {}
    out = []
    for req, ev in zip(reqs, evs):
        rid = getattr(req, "id", None)
        if rid in answered or ev.disqualifier or ev.status == "NON_COMPLIANT":
            out.append(ev)
            continue
        if ev.status == "NEEDS_REVIEW" and ev.kind not in _WEIGHED and (is_term(req_text(req)) or _is_security(req)):
            out.append(replace(ev, status="NOT_APPLICABLE", group=TERM, confirmable=False, clause_unclear=False, how_to_fix=None,
                               rationale="This is about what follows the award, or advice. It does not decide whether you can bid. Read it before you sign."))
            continue
        same = (ev.kind, ev.need, ev.status)
        if ev.kind in ("certificate", "registration") and ev.need and ev.need != "See clause" and ev.status in ("MISSING", "COMPLIANT"):
            if (one := first.get(same)) is not None and bool(getattr(one, "is_mandatory", True)) >= bool(getattr(req, "is_mandatory", True)):
                page = getattr(one, "page_number", None)
                out.append(replace(ev, status="NOT_APPLICABLE", group=REPEAT, confirmable=False, shortfall=None, how_to_fix=None,
                                   rationale=f"The tender asks for this more than once. See “{getattr(one, 'title', '')}”{f' on page {page}' if page else ''}."))
                continue
            first.setdefault(same, req)
        if ev.status == "NEEDS_REVIEW" and ev.kind in ("certificate", "declaration", "registration", "other") and getattr(req, "category", None) == "document":
            ev = replace(ev, group=PAPER)
        out.append(ev)
    return out
