"""
What part a piece of a clause plays: how to prove or submit something, or when a period starts and ends.

Such words set no eligibility condition of their own, whatever vocabulary they use, so they are found by their place in
the sentence ("certified by ...", "as per ...", "ending last day of ...") and not by a list of every word they may hold.
A piece that names a further condition, a count or a limit is not taken as proof.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

from app.services import work_nature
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
    r"\b(?:(?:no|without|any|nil)\s+(?:\w+\s+)?loss(?:es)?|positive|only|alone|solely|exclusively|purely|entirely|except|excluding|unless|other\s+than|not\s+older|not\s+below|own(?:s|ed|ership)?|lease\w*|machin\w+|plants?|equipment|engineers?(?!\s*-?\s*in\s*-?\s*charge)|staff|personnel|employees|office|"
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


def _names_other_work(piece: str, text: str) -> bool:
    """"The certificate shall show turnover from irrigation works": a kind of work the rest of the clause does not name."""
    return bool(work_nature.nature_of(piece).kinds - work_nature.nature_of(text.replace(piece, " ")).kinds - {"civil", "supply"})


# What papers, those who sign them and the act of submitting them are called. A proof sentence with any other word is
# read like the rest of the clause, so "the statement should show export income" is not mistaken for paperwork.
_PAPER_WORDS = frozenset("""
certificate certificates certified certify certifying certification copy copies document documents documentary proof proofs evidence evidences detail details statement statements balance sheet sheets report reports
letter letters letterhead head proforma format formats annexure annexures annex form forms order orders agreement agreements tds loa loas bill bills invoice invoices return returns account accounts boq schedule schedules
particulars information record records undertaking declaration affidavit online offline portal website scan scanned scanning self attested attestation attest notarised notarized notary original originals photocopy hard soft legible
readable signed sign signature signatory signing seal sealed stamp stamped countersigned counter audited audit auditor auditors auditing unaudited chartered charted accountant accountants statutory ca cas udin membership frn icai registered practicing practising
financial finance finances annual annually yearly year years last previous preceding respective relevant concerned competent authority authorities officer officers official officials engineer engineers charge executive superintending assistant junior chief project manager
director department departments government govt central state public sector undertaking undertakings psu psus client clients employer employers owner owners organisation organization organisations organizations body bodies agency issuing issued issue issues date dates dated
completion completed complete work works experience performance satisfactory satisfactorily executed execution commencement start started actual cost value amount amounts contract contracts name nature number no time submission submit submitted submitting upload uploaded uploading
enclose enclosed attach attached furnish furnished produce produced provide provided append appended annexed accompany accompanied supported support supporting along together with without technical commercial bid bids tender tenders tenderer tenderers bidder bidders
contractor contractors offer offers application applications firm company firm's company's bidder's claim claims claimed eligibility criteria criterion requirement requirements qualification qualifying meeting turnover turn over average net worth solvency profit loss a an the of in on at to for by from as is are be been
shall should must will may can and or if any all such said same this that these those it its their his which who whose where when also only clearly duly properly mention mentioned mentioning mentions showing show shown shows indicating indicate indicated containing contain contains stating state stated bear bearing
carry not less than valid latest recent current considered acceptable accepted evaluation evaluated examination verified verification scrutiny consideration purpose otherwise rejected reject rejection rejecting summarily liable ignored disqualified disqualification non responsive failing failure absence incomplete bank banks
scheduled nationalised nationalized commercial banker banker's account book books act companies income tax department 26as form16 fy ay per given specified prescribed described under following below above herein section clause para volume part page envelope cover packet
similar completed order purchase unique identification seven three five two four six ten one need needs technically technical-bid award letter's work's documentation support invited inviting invitation nit notice sub clause required necessary requisite needed mandatory compulsory compulsorily essential please kindly
has have having had not further more other additional equivalent rank below grade level post concerned incharge cum
""".split())
_PREP_RE = re.compile(r"\b(?:in|from|for|under|against|through|using|after|as|on|to|of|with|showing|covering|within|at|via|by)\b", re.I)


def _paper_only(piece: str) -> bool:
    words = re.findall(r"[a-z]+(?:['’][a-z]+)?|\d+as\b", _REF_RE.sub(" ", piece).lower())
    return all(w.replace("’", "'") in _PAPER_WORDS or len(w) < 2 for w in words) and not re.search("[ऀ-ॣ]", piece)


def _paper_end(np: str) -> int:
    """How far "certified by <someone>" or "as per <a paper>" reaches: the first phrase is free, a later one must be about papers."""
    cuts = [m.start() for m in _PREP_RE.finditer(np) if m.start() > 0] + [len(np)]
    end = cuts[0]
    for a, b in zip(cuts, cuts[1:]):
        if not _paper_only(np[a:b]) and not any(x <= a and b <= y + 1 for x, y in anchors(np)):
            break
        end = b
    return end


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
_AS_PER_HEAD_RE = re.compile(rf"\b(?:{_DOC}|audited|act|rules?|guidelines?|standards?|ca|chartered|accountant|auditors?|udin|certification|performance|manual|finance|financials?|books?|p\s*&\s*l|profit)\b", re.I)
_BRACKET_RE = re.compile(r"\((?P<in>[^()]{3,300})\)|\[(?P<in2>[^\[\]]{3,300})\]")
# "(MAAT)", "(the “Financial Capacity”)", "(hereinafter called the Bidder)"
_NAME_RE = re.compile(r"\(\s*(?:[“\"‘'][A-Z][\w &/-]{1,40}[”\"’']|[A-Z][A-Z&]{1,9}s?|(?:hereinafter|hereafter|herein)\b[^()]{0,80}|the\s+[“\"‘'][^()“”\"]{1,60}[”\"’'])\s*\)")
_RESULT_RE = re.compile(r"\b(?:reject\w*|disqualif\w*|non\s*-?\s*responsive|summarily|not\s+be\s+(?:considered|opened|evaluated|entertained)|liable\s+(?:to|for))\b", re.I)
# "The certificate issued by the CA should clearly mention ...": the sentence is about a paper, not about the bidder.
_ABOUT_PAPER_RE = re.compile(r"^\W*(?:\w+\s*[.)]\s+)?(?:the\s+|such\s+|a\s+|an\s+|all\s+|any\s+|this\s+)?(?:(?:audited|certified|attested|completion|experience|turnover|supporting|relevant|necessary|profit|loss|balance|financial|work|&|and)\s+){0,4}"
                             r"(?:certificates?|statements?|cop(?:y|ies)|documents?|proofs?|details|sheets?|reports?|papers)\b[^.;]*\b(?:shall|should|must|to\s+be|will)\b|^\W*(?:this|these|it|the\s+same)\s+(?:shall|should|must|will|is\s+to)\s+(?:also\s+)?(?:be\s+)?(?:duly\s+)?(?:audited|certified|attested|signed|supported|enclosed|uploaded|submitted|accompanied)\b", re.I)
_CA_ONLY_RE = re.compile(r"\b(?:chartered\s+accountants?|ca|statutory\s+auditors?)\s+only\b", re.I)
_RESULT_HEAD_RE = re.compile(r"^\W*(?:any\s+|all\s+)?(?:applications?|bids?|tenders?|offers?|bidders?|tenderers?|failure|failing|non\s*-?\s*(?:submission|compliance|furnishing)|in\s+(?:the\s+)?absence|in\s+case\s+of\s+(?:non|failure)|otherwise|incomplete)\b", re.I)

_HEAD = (r"(?:and\s+)?(?:ending|ended|ends|as\s+(?:on|at|of)|on\s+or\s+before|upto|up\s*to|till|until|before|prior\s+to|preceding|previous\s+to|(?:reckoned|counted|calculated|considered)\s+(?:from|as\s+on|upto)|from|to|"
         r"at\s+the\s+(?:close|end)\s+of|at|on|by|excluding)")
_TIME = (r"(?:the|last|previous|preceding|prior|immediate|immediately|day|date|dates|month|year|financial|fy|of|to|in|which|that|one|this|for|on|and|time|bids?|tenders?|nit|rfp|offers?|applications?|proposals?|technical|"
         r"price|submission|submitting|opening|receipt|receiving|closing|due|issue|publication|publishing|published|invitation|inviting|invited|uploading|floating|floated|is|are|were|was|has|have|had|been|being|"
         r"completion|original|originally|stipulated|scheduled|fixed|deadline|techno\s*-?\s*commercial|pre\s*-?\s*qualification|completed|relevant|respective|e|current\s+tender|present\s+tender|their|its|when|on\s+which|called|under\s+consideration|notice|online)")
_ANCHOR_RE = re.compile(rf"\b{_HEAD}\s+{_TIME}\b(?:[\s,/()-]+{_TIME}\b)*", re.I)
_ANCHOR_POINT_RE = re.compile(r"\b(?:submission|submitting|opening|receipt|receiving|closing|due\s+date|issue|publication|publishing|published|invit\w+|deadline|floating|floated|close|(?:last|previous|preceding)\s+(?:day|date|month|financial|year|fy)|(?:month|year)\s+(?:previous|preceding|prior)|(?:month|year)\s+of\s+(?:this\s+|the\s+)?(?:notice|tender|nit|bid))\b", re.I)
_HI_ANCHOR_RE = re.compile(r"(?:निविदा\s+)?(?:आमंत्रण|आमंत्रित|प्रकाशन|प्रस्तुत|जमा|खुलने|खोलने)\s+(?:\S+\s+){0,3}?(?:तिथि|दिनांक|माह|वर्ष)(?:\s+(?:के|से|की|तक|को|पूर्व|पहले|ठीक))*", re.I)


def anchors(text: str) -> list[tuple[int, int]]:
    """Where a period is said to start or end by the tender's own dates. A date that is written out is not one of these."""
    return [m.span() for m in _ANCHOR_RE.finditer(text) if _ANCHOR_POINT_RE.search(m.group(0))] + [m.span() for m in _HI_ANCHOR_RE.finditer(text)]


def proof(text: str, kinds: Iterable[str]) -> list[tuple[int, int]]:
    """Where the clause only says how to prove or submit what it asks for."""
    kinds = set(kinds)
    reach = lambda m: (m.start(), m.start("np") + _paper_end(m.group("np")))  # noqa: E731
    out: list[tuple[int, int]] = []
    holds = [s for s in sentences(text) if not _RESULT_RE.search(s)]
    pos = 0
    for s in sentences(text):
        at = text.find(s, pos)
        if at < 0:
            continue
        pos = at + len(s)
        if not _paper_only(s) and not _paper_only(_NAME_RE.sub(" ", _BY_RE.sub(" ", s))):
            continue
        if _RESULT_RE.search(s) and _RESULT_HEAD_RE.search(s) and _is_proof(_RESULT_RE.sub(" ", s)):
            out.append((at, pos))
        elif holds and s is not holds[0] and not kinds & ISSUER_MATTERS and _ABOUT_PAPER_RE.search(s) and _is_proof(_CA_ONLY_RE.sub(" ", s)):
            out.append((at, pos))
        elif len(holds) > 1 and _SUBMIT_RE.search(s) and _DOC_RE.search(s) and _is_proof(s) and not (kinds & _CREDENTIAL and s is holds[0]):
            out.append((at, pos))
    for m in _BRACKET_RE.finditer(text):
        inner = m.group("in") or m.group("in2")
        if _SUBMIT_RE.search(inner) and _DOC_RE.search(inner) and _is_proof(inner) and (_paper_only(inner) or _paper_only(_BY_RE.sub(" ", inner))):
            out.append(m.span())
    for m in _NAME_RE.finditer(text):
        out.append(m.span())
    if not kinds & ISSUER_MATTERS:
        out += [reach(m) for m in _BY_RE.finditer(text) if m.group("np").strip() and _is_proof(m.group("np")[:_paper_end(m.group("np"))])]
    out += [reach(m) for m in _AS_PER_RE.finditer(text) if _AS_PER_HEAD_RE.search(m.group(0)[:m.start("np") - m.start() + _paper_end(m.group("np"))]) and _is_proof(m.group("np")[:_paper_end(m.group("np"))])]
    out += [reach(m) for m in _WITH_RE.finditer(text) if _is_proof(m.group(0)[:m.start("np") - m.start() + _paper_end(m.group("np"))])]
    return [(a, b) for a, b in out if not _names_other_work(text[a:b], text)]


def proof_words(text: str, kinds: Iterable[str]) -> list[str]:
    """The proof wording as it stands in the clause, longest pieces only, to show as what to attach."""
    spans = sorted((s for s in proof(text, kinds) if s[1] - s[0] > 12), key=lambda s: s[0] - s[1])
    kept: list[tuple[int, int]] = []
    for a, b in spans:
        piece = text[a:b]
        if not any(x <= a and b <= y for x, y in kept) and not _RESULT_RE.search(piece) and (_DOC_RE.search(piece) or re.search(r"accountant|\bca\b|auditor|udin", piece, re.I)):
            kept.append((a, b))
    return [text[a:b].strip(" .;,()[]") for a, b in sorted(kept)]
