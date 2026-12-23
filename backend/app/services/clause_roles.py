"""
What part a piece of a clause plays: how to prove or submit something, or when a period starts and ends.

Such words set no eligibility condition of their own, whatever vocabulary they use, so they are found by their place in
the sentence ("certified by ...", "as per ...", "ending last day of ...") and not by a list of every word they may hold.
A piece that names a further condition, a count or a limit is not taken as proof.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

from app.services.clause_text import sentences

# In these kinds the certificate itself is what is asked for, so who issued it matters.
ISSUER_MATTERS = {"certificate", "registration", "solvency"}
_CREDENTIAL = {"certificate", "registration"}

_SUBMIT = r"(?:submit\w*|upload\w*|enclos\w*|attach\w*|furnish\w*|produc(?:e|ed|ing)|provid(?:e|ed|ing)|append\w*|annex(?:ed)?|accompan\w*|scann?ed|to\s+be\s+given|shall\s+be\s+given|required|needed)"
_DOC = (r"(?:cop(?:y|ies)|certificates?|documents?|proofs?|evidences?|details|statements?|balance\s+sheets?|reports?|letters?|proforma|formats?|annexures?|forms?|orders?|agreements?|"
        r"26\s*as|tds|loas?|bills?|invoices?|returns|accounts|boq|schedules?|particulars|information|records?)")
_SUBMIT_RE = re.compile(rf"\b{_SUBMIT}\b", re.I)
_DOC_RE = re.compile(rf"\b{_DOC}\b", re.I)

# Words that bring in a condition of another kind, or narrow what counts. A piece with one of these is not mere proof.
_CONDITION_RE = re.compile(
    r"\b(?:only|except|excluding|unless|other\s+than|not\s+older|not\s+below|own(?:s|ed|ership)?|lease\w*|machin\w+|plants?|equipment|engineers?(?!\s*-?\s*in\s*-?\s*charge)|staff|personnel|employees|office|"
    r"itrs?|income\s*-?\s*tax\s+returns?|tax\s+audit|litigation|arbitration|black\s*-?\s*list\w*|debar\w*|undertaking|affidavit|declaration|authori[sz]ation|licen[cs]es?|solvency|iso|"
    r"insurance|third\s+party|collector|treasury|district|branch|quantit\w+|capacity|sample|demo\w*|presentation|agreement\s+with|mou|manufactur\w+|oem|make\s+in\s+india|holding|subsidiar\w*|parent|"
    r"lender|credit|satisfactory\s+performance|months?|weeks?|days|years?\s+old|at\s*least|minimum|maximum|less\s+than|more\s+than|exceed\w*|each|every|all\s+the)\b|\d\s*%", re.I)
_YEARS_OF_PAPERS_RE = re.compile(r"\b(?:for|of|in)\s+(?:the\s+)?(?:said\s+|above\s+|respective\s+|relevant\s+)?(?:(?:each|every|all)\s+(?:of\s+)?(?:the\s+)?)?(?:last|previous|preceding|past|above|said)?\s*(?:\w+\s*(?:\(\s*\w+\s*\)\s*)?)?(?:financial\s+)?years?\b", re.I)
_NOT_BELOW_EE_RE = re.compile(r"\b(?:an?\s+)?(?:officer\s+|authority\s+)?(?:of\s+)?not\s+below\s+(?:the\s+)?(?:rank|level|grade|post)?\s*(?:of\s+)?(?:an?\s+|the\s+)?(?:executive\s+engineer|assistant\s+engineer|deputy\s+\w+|under\s+secretary|project\s+(?:director|manager)|"
                              r"superintending\s+engineer|divisional\s+\w+|manager)(?:\s*/\s*[\w ]{3,40}?)?(?:\s+or\s+(?:equivalent|above|its\s+equivalent)(?:\s+(?:rank|officer|authority))*)?", re.I)
_NUMBER_RE = re.compile(r"(?<![\w.])\d{1,3}(?:\.\d+)?(?![\w.]*\d)(?!\s*(?:as\b|/|-))|\b(?:two|three|four|five|six|seven|eight|nine|ten)\b", re.I)
# "as per Form 4", "Annexure-III", "Section V", "Section 133 of the Companies Act, 2013": names of places in a document.
_REF_RE = re.compile(r"\b(?:annexures?|annex|appendix|form(?:at)?s?|schedules?|sections?|clauses?|paras?|chapter|volume|part|table|item|serial|sl|sr)\b\s*[-–:.]*\s*(?:no\.?\s*)?[-–'\"“(]*(?:\d[\d.]*[a-z]?|[ivxlc]+|[a-z](?:-?\d+)?)\b[)'\"”]*"
                     r"|\b(?:act|rules?|order|code),?\s*(?:\(\w+\)\s*)?(?:19|20)\d\d\b|\bfin\s*-?\s*\d+\b", re.I)


def _is_proof(piece: str) -> bool:
    text = _REF_RE.sub(" ", _NOT_BELOW_EE_RE.sub(" ", _YEARS_OF_PAPERS_RE.sub(" ", piece)))
    return not (_CONDITION_RE.search(text) or _NUMBER_RE.search(re.sub(r"\b(?:19|20)\d\d(?:\s*[-–/]\s*\d{2,4})?\b|\b26\s*as\b", " ", text, flags=re.I)))


# "certified by a Chartered Accountant with UDIN", "as per audited balance sheet", "supported by work orders"
_BY = (r"(?:(?:which\s+)?(?:shall|should|must|to|and|is|are)\s+(?:be\s+)?)?(?:as\s+|duly\s+|and\s+|to\s+be\s+)*(?:certified|audited|attested|counter\s*-?\s*signed|signed|verified|authenticated|issued|confirmed|vetted|assessed)"
       r"(?:\s*(?:,|and|&|/)\s*(?:certified|audited|attested|signed|issued|sealed|stamped))*\s+(?:by|from|through)")
_AS_PER = (r"(?:(?:which\s+)?(?:shall|should|must|to|is|are)\s+(?:be\s+)?)?(?:duly\s+)?(?:as\s+per|as\s+(?:incorporated|reflected|reported|shown|stated|disclosed|mentioned|available|evidenced|seen)\s+(?:in|from|by)|based\s+(?:up)?on|on\s+the\s+basis\s+of|"
           r"in\s+accordance\s+with|(?:duly\s+)?(?:supported|evidenced|substantiated|accompanied|backed)\s+(?:by|with)|in\s+support\s+of|in\s+proof\s+of|as\s+(?:a\s+)?(?:proof|evidence)\s+of|in\s+the\s+form\s+of|"
           r"assessed\s+(?:on|from)|calculated\s+(?:as\s+per|from|on\s+the\s+basis\s+of))")
_WITH = r"(?:along\s*with|together\s+with|with)\s+(?:the\s+|a\s+|its\s+|their\s+|necessary\s+|supporting\s+|relevant\s+|documentary\s+|self\s*-?\s*attested\s+|certified\s+|valid\s+|unique\s+)*(?:proofs?|evidences?|cop(?:y|ies)|documents?|documentary|udin|seal|signature|membership)"
_TAIL = r"(?P<np>(?:(?!\s*[.;:](?:\s|$)|\s*[()]|\s+\b(?:shall|should|must|will|having|whose|which|provided|but|however|during|equal\s+to|costing|valu(?:e|ing)|or\s+(?:net|solvency|turn)|and\s+(?:should|shall|must|has|have|net|solvency|the\s+bidder))\b).){0,160})"
_BY_RE = re.compile(rf"\b{_BY}\b{_TAIL}", re.I | re.S)
_AS_PER_RE = re.compile(rf"\b{_AS_PER}\b{_TAIL}", re.I | re.S)
_WITH_RE = re.compile(rf"\b{_WITH}\b{_TAIL}", re.I | re.S)
_AS_PER_HEAD_RE = re.compile(rf"\b(?:{_DOC}|audited|act|rules?|guidelines?|standards?|ca|chartered|accountant|auditors?|udin|manual|finance|financials?|books?|p\s*&\s*l|profit)\b", re.I)
_BRACKET_RE = re.compile(r"\((?P<in>[^()]{3,300})\)|\[(?P<in2>[^\[\]]{3,300})\]")
# "(MAAT)", "(the “Financial Capacity”)", "(hereinafter called the Bidder)"
_NAME_RE = re.compile(r"\(\s*(?:[“\"‘'][A-Z][\w &/-]{1,40}[”\"’']|[A-Z][A-Z&]{1,9}s?|(?:hereinafter|hereafter|herein)\b[^()]{0,80}|the\s+[“\"‘'][^()“”\"]{1,60}[”\"’'])\s*\)")
_RESULT_RE = re.compile(r"\b(?:reject\w*|disqualif\w*|non\s*-?\s*responsive|summarily|not\s+be\s+(?:considered|opened|evaluated|entertained)|liable\s+(?:to|for))\b", re.I)
_RESULT_HEAD_RE = re.compile(r"^\W*(?:any\s+|all\s+)?(?:bids?|tenders?|offers?|bidders?|tenderers?|failure|failing|non\s*-?\s*(?:submission|compliance|furnishing)|in\s+(?:the\s+)?absence|in\s+case\s+of\s+(?:non|failure)|otherwise|incomplete)\b", re.I)

_HEAD = (r"(?:and\s+)?(?:ending|ended|ends|as\s+(?:on|at|of)|on\s+or\s+before|upto|up\s*to|till|until|before|prior\s+to|preceding|previous\s+to|(?:reckoned|counted|calculated|considered)\s+(?:from|as\s+on|upto)|from|to|"
         r"at\s+the\s+(?:close|end)\s+of|at|on|by|excluding)")
_TIME = (r"(?:the|last|previous|preceding|prior|immediate|immediately|day|date|dates|month|year|financial|fy|of|to|in|which|that|one|this|for|on|and|time|bids?|tenders?|nit|rfp|offers?|applications?|proposals?|technical|"
         r"price|submission|submitting|opening|receipt|receiving|closing|due|issue|publication|publishing|published|invitation|inviting|invited|uploading|floating|floated|is|are|were|was|has|have|had|been|being|"
         r"completion|original|originally|stipulated|scheduled|fixed|deadline|techno\s*-?\s*commercial|pre\s*-?\s*qualification|completed|relevant|respective|e|current\s+tender|present\s+tender|their|its|when|on\s+which|called|under\s+consideration|notice|online)")
_ANCHOR_RE = re.compile(rf"\b{_HEAD}\s+{_TIME}\b(?:[\s,/()-]+{_TIME}\b)*", re.I)
_ANCHOR_POINT_RE = re.compile(r"\b(?:submission|submitting|opening|receipt|receiving|closing|due\s+date|issue|publication|publishing|published|invit\w+|deadline|floating|floated|close|(?:last|previous|preceding)\s+(?:day|date|month|financial|year|fy)|(?:month|year)\s+(?:previous|preceding|prior))\b", re.I)
_HI_ANCHOR_RE = re.compile(r"(?:निविदा\s+)?(?:आमंत्रण|आमंत्रित|प्रकाशन|प्रस्तुत|जमा|खुलने|खोलने)\s+(?:\S+\s+){0,3}?(?:तिथि|दिनांक|माह|वर्ष)(?:\s+(?:के|से|की|तक|को|पूर्व|पहले|ठीक))*", re.I)


def anchors(text: str) -> list[tuple[int, int]]:
    """Where a period is said to start or end by the tender's own dates. A date that is written out is not one of these."""
    return [m.span() for m in _ANCHOR_RE.finditer(text) if _ANCHOR_POINT_RE.search(m.group(0))] + [m.span() for m in _HI_ANCHOR_RE.finditer(text)]


def proof(text: str, kinds: Iterable[str]) -> list[tuple[int, int]]:
    """Where the clause only says how to prove or submit what it asks for."""
    kinds = set(kinds)
    out: list[tuple[int, int]] = []
    holds = [s for s in sentences(text) if not _RESULT_RE.search(s)]
    pos = 0
    for s in sentences(text):
        at = text.find(s, pos)
        if at < 0:
            continue
        pos = at + len(s)
        if _RESULT_RE.search(s) and _RESULT_HEAD_RE.search(s) and _is_proof(_RESULT_RE.sub(" ", s)):
            out.append((at, pos))
        elif len(holds) > 1 and _SUBMIT_RE.search(s) and _DOC_RE.search(s) and _is_proof(s) and not (kinds & _CREDENTIAL and s is holds[0]):
            out.append((at, pos))
    for m in _BRACKET_RE.finditer(text):
        inner = m.group("in") or m.group("in2")
        if _SUBMIT_RE.search(inner) and _DOC_RE.search(inner) and _is_proof(inner):
            out.append(m.span())
    for m in _NAME_RE.finditer(text):
        out.append(m.span())
    if not kinds & ISSUER_MATTERS:
        out += [m.span() for m in _BY_RE.finditer(text) if m.group("np").strip() and _is_proof(m.group("np"))]
    out += [m.span() for m in _AS_PER_RE.finditer(text) if _AS_PER_HEAD_RE.search(m.group(0)) and _is_proof(m.group("np"))]
    out += [m.span() for m in _WITH_RE.finditer(text) if _is_proof(m.group(0))]
    return out


def proof_words(text: str, kinds: Iterable[str]) -> list[str]:
    """The proof wording as it stands in the clause, longest pieces only, to show as what to attach."""
    spans = sorted((s for s in proof(text, kinds) if s[1] - s[0] > 12), key=lambda s: s[0] - s[1])
    kept: list[tuple[int, int]] = []
    for a, b in spans:
        piece = text[a:b]
        if not any(x <= a and b <= y for x, y in kept) and not _RESULT_RE.search(piece) and (_DOC_RE.search(piece) or re.search(r"accountant|\bca\b|auditor|udin", piece, re.I)):
            kept.append((a, b))
    return [text[a:b].strip(" .;,()[]") for a, b in sorted(kept)]
