"""
The safety net under the paper list: every line of the tender that asks for something to be handed in and is linked to
no paper of the pack. The user reads each one and says "Add as a paper" or "Not needed". No AI, and nothing is dropped
because we do not know the paper: a line is left out only when it is for later, for the department, or already covered.
Pages whose text is a scan or is damaged are named, for a line there can be missed.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from typing import Any

from app.services.bidpack import asking, lists
from app.services.bidpack.annexures import DocPages, _caps, _title_like
from app.services.bidpack.rules import Corpus, Sentence

_PROVIDE = r"(?:bidders?|tenderers?|applicants?|firms?)\s*(?:\(s\)\s*)?(?:shall|should|must|has\s+to|have\s+to|will|are\s+required\s+to|is\s+required\s+to)\s+(?:also\s+)?provide\b"
_GIVE = re.compile(_PROVIDE + r"|\b(?:shall|should|must|will)\s+(?:also\s+)?give\s+(?:an?|the)\s+(?:\w+\s+)?(?:certificate|undertaking|declaration|affidavit)|\bincluded\s+(?:with|in)\s+(?:the\s+|their\s+)?(?:technical\s+)?(?:bid|offer|tender)\b|\b(?:submit(?:ted|ting|s)?|submission\s+of|upload(?:ed|ing|s)?|furnish(?:ed|ing)?|enclos(?:e|ed|ing)|attach(?:ed|ing)?|append(?:ed)?|produc(?:e|ed|ing)|accompanied|"
                   r"(?:scan(?:ned)?|photo|self[\s-]*attested|attested|certified|notari[sz]ed)\s*cop(?:y|ies)|supported\s+(?:by|with))\b|प्रस्तुत|संलग्न|अपलोड|जमा\s+(?:कर|कि)", re.I)
_TOLD = re.compile(r"^\W*(?:upload|submit|enclose|attach|furnish|provide|scan(?:ned)?\s+cop|(?:self[\s-]*)?attested\s+cop|cop(?:y|ies)\s+of)|\((?:please\s+)?(?:self[\s-]*)?attach|\b(?:shall|must|should|will|has\s+to|have\s+to|needs?\s+to|required|requested|mandatory|compulsor\w+|to\s+be|may|please|kindly|along\s*with|together\s+with)\b|करना|करें|करनी|अनिवार्य|आवश्यक|होगा|होगी|होंगे|जाये|जाए", re.I)
# What a hand can put in a cover. "Documents" and "bid" alone name nothing.
_THING = re.compile(r"\bcertificates?\b|\bcards?\b|\battorney\b|\bcop(?:y|ies)\b|\bproofs?\b|\bevidences?\b|\bletters?\b|\bunder\s?takings?\b|\baffidavits?\b|\bdeclarations?\b|\blicen[cs]es?\b|\bregistrations?\b|\blists?\b|\bdetails\b|\bstatements?\b|\bcatalog\w*|\bbrochures?\b|\bleaflets?\b|\bliterature\b|\bdata\s*-?\s*sheets?\b|"
                    r"\breports?\b|\bplans?\b|\bprogrammes?\b|\bcharts?\b|\bdrawings?\b|\bdeeds?\b|\bpacts?\b|\bbonds?\b|\breturns?\b|\backnowledge?ments?\b|\breceipts?\b|\bprofiles?\b|\bCVs?\b|\bbio-?\s?data\b|\bresumes?\b|\bphotographs?\b|\bminutes\b|\bapprovals?\b|\bauthori[sz]ations?\b|\bsamples?\b|\bpresentations?\b|\bresolutions?\b|\baccounts?\b|"
                    r"\bprofit\s+loss\b|\benvelopes?\b(?=[^.;]{0,60}\b(?:address|refund|return))|\bannexures?\b|\bpro-?\s?formas?\b|\bforms?\b(?!\s+of\s+(?:DD|demand|bank|FDR|cheque))|\bschedules?\b|\bchecklists?\b|\bmethodology\b|\bcertifications?\b|\bwork\s+orders?\b|\bparticulars\b|\bmanuals?\b|\bspecifications?\b|\bagreements?\b|\bspecimens?\b|\bquotations?\b|प्रमाण\s*-?\s*पत्र|शपथ\s*-?\s*पत्र|घोषणा|प्रति\b|प्रतियां|प्रतियाँ|सूची|विवरण|लाइसेंस|पंजीयन|पंजीकरण|अनुबंध\s*पत्र|रसीद|प्रपत्र", re.I)
# Enough by themselves to be a paper; the rest ("copy", "form", "details") need the clause to speak of the bid.
_STRONG = re.compile(r"certificat|\bstamped\s+envelope|\bcards?\b|\battorney\b|\bletters?\b|\bunder\s?takings?\b|\baffidavits?\b|\bdeclarations?\b|\blicen[cs]es?\b|\blists?\b|\bstatements?\b|\bcatalog|\bbrochure|\bleaflet|\bliterature\b|\bdata\s*-?\s*sheet|\breports?\b|\bdeeds?\b|\bpacts?\b|\bbonds?\b|\bprofiles?\b|\bCVs?\b|\bbio-?\s?data\b|\bphotograph|"
                     r"\bminutes\b|\bpresentation|\bresolution|\bsamples?\b|\bmethodology\b|\bwork\s+orders?\b|\bparticulars\b|\bdrawings?\b|\bprogrammes?\b|\bplans?\b|\bcharts?\b|\bprofit\b|\bproofs?\b|\bevidences?\b|प्रमाण\s*-?\s*पत्र|शपथ|घोषणा|सूची|लाइसेंस|विवरण|प्रति", re.I)
_MONEY = re.compile(r"\bE\.?M\.?D\b|earnest|bid[\s-]*secur|बयाना|धरोहर|अमानत|(?:tender|bid|document|processing)\s+(?:\w+\s+)?(?:fee|cost)|cost\s+of\s+(?:the\s+)?(?:tender|bid)|\bdemand\s+draft|\bUTR\b|\bchallan|\bBOQ\b|bill\s+of\s+quantit|(?:price|financial)\s+(?:bid|part|proposal|schedule)|"
                    r"performance\s+(?:bank\s+)?(?:guarantee|security)|security\s+deposit|\bbank\s+guarantee|\bPBG\b|\brates?\s+(?:quoted|in\s+figures)", re.I)
# "Earnest money in the form of a demand draft..." is the fee, and the fee has its own item.
_INSTRUMENT = re.compile(r"in\s+the\s+(?:form|shape|amount)\s+(?:of|specified)|demand\s+draft|pay\s+order|\bFDR\b|fixed\s+deposit|surety\s+bond", re.I)
_CHECKLIST = re.compile(r"check\s*-?\s*list|whether\s+(?:attached|enclosed)", re.I)
_MUST_HAVE = re.compile(r"\b(?:must|should|shall)\s+have\b", re.I)
_LATER = re.compile(r"running\s+(?:account\s+)?bill|\bbills?\b|\binvoice|\bweekly\b|\bper\s+month|\bmonthly\b|\b(?:every|each)\s+(?:month|day|week|fortnight)|fortnight|\bdaily\b|engineer[\s-]*in[\s-]*charge|\bsite\s+(?:engineer|office|register)|before\s+(?:the\s+)?(?:start|commenc|payment|releas|signing)|(?:start|commencement)\s+of\s+(?:the\s+)?work|"
                    r"\bpayments?\b|\brelease\b|\breimburs|\bLOA\b|letter\s+of\s+(?:acceptance|award|intent)|work\s+order\s+is|\bL-?1\b|lowest\s+(?:bidder|tenderer|evaluated)|successful|selected\s+(?:bidder|agency|firm|contractor)|awarded|after\s+(?:the\s+)?(?:award|completion)|on\s+completion|handing\s+over|as[\s-]*built|"
                    r"defects?\s+liability|warranty\s+(?:period|card|certificate)|\bextension\s+of\s+time|\bEOT\b|\barbitrat|\bdispute|\bworkmen|\blabou?rers?\b|\baccident|\binsurance\s+polic|\bsub-?\s?contract|test\s+(?:certificates?|results?|reports?)\s+(?:of|for|from)\s+(?:the\s+)?(?:material|cement|steel)|\bdispatch|\bconsign|\bdeliver(?:y|ed)\b|सफल|मासिक|देयक|भुगतान", re.I)
_OTHERS = re.compile(r"\bVolume\s+(?:No\b|[IVX]+\b)|^\W*drawings?\W*[IVX]*\W*$|\bfully\s+comply\s+with\s+the\s+requirements|\b(?:employer|(?<!signing\s)(?<!sanctioning\s)(?<!issuing\s)(?<!competent\s)authority|department|client|institute|university|corporation|owner|purchaser|buyer|bureau|company|committee|GeM|NIC|bank)\s+(?:shall|will|may|reserves|has\s+the\s+right)\b(?!\s+not\s+(?:accept|consider))|\bprovided\s+by\s+the\s+(?:department|employer|client|owner)|\bdigital\s+signature|\bDSC\b|"
                     r"false|forged|fabricat|misrepresent|\bforfeit|\bblacklisted\s+(?:for|if)|\bpenal|\bwithdraw|\brevised\s+bid|help\s*desk|\bmy\s+space\b|\bpassword\b|\bcorrigend|\bwill\s+be\s+(?:rejected|evaluated|opened|examined|scrutin)|\bclarification|\bcanvass|\bimplies\s+that|\bdeemed\b|\bany\s+deviation|\bscrutiny\b|\bbid\s+summary\b|\backnowledge?ment\s+(?:number|of\s+the\s+submission)|\btender\s+folder|\binstructions?\s+(?:provided|for\s+online)|\b(?:other|another|any\s+other)\s+language|\bqueries\b|\bthe\s+documents\s+as\s+(?:asked|per)|"
                     r"\ball\s+information\s+called|\bcomplete\s+details\s+called|\bread\s+(?:all|the|this)\b|\b(?:must|should|shall)\s+(?:go\s+through|ensure\s+to|not\b)|\bget\s+ready\b|\bin\s+advance\b|\bforming\s+part\b|\blowest\s+(?:two|three|bidder)|\bon\s+demand\b|\bmeans?\b|\bshall\s+mean\b|\bsecurity\s+staff|\bsign\s+the\s+agreement|seal\s*(?:&|and)\s*signature|\bdiscrepanc|\bfill\s+in\s+all|\bshould\s+tally|\bcan\s+be\s+(?:seen|downloaded|obtained)|\bquote\s+(?:his|their|the)\b|\bclaims?\s+submitted|\bactual\s+progress|\brevised\s+programme|\bfollow\s+the\s+check|\bhelp\s+page\b|\bBidders\s+Address\s+Format|\bdoes\s+not\s+upload|\bonly\s+be\s+submitted\s+after|^\W*(?:Mandating|Seeking)\b|\bbuyer\s+added\b|\bbid\s+due\s+date\s+falls|\bshould\s+be\s+valid\s+at\s+the\s+time|\bdetails\s+have\s+been\s+completed|\bNon\s*-?submission\b|\b(?:totally|fully)\s+enclosed|\bshall\s+be\s+considered\s+as\s+incomplete|\bminimum\s+50\s?%", re.I)
_FORM_TALK = re.compile(r"\bI\s*/\s*we\b|\bwe\s+(?:hereby|have|are|understand|agree|undertake|confirm|declare)\b|\bI\s+(?:hereby|have|am|undertake|declare)\b|\b(?:my|our)\s+(?:firm|company|knowledge|bid)\b|hereinafter|_{5,}|\.{6,}|…{3,}", re.I)
_BID_ONLY = re.compile(r"\b(?:the\s+)?(?:e-?\s?)?(?:bids?|tenders?|offers?|proposals?)\s+(?:documents?\s+)?(?:shall|should|must|are|is|has|have|will|may|can)\s+(?:only\s+)?(?:to\s+)?(?:be\s+)?(?:submitted|uploaded)\b", re.I)
_BIDDER = re.compile(asking._BIDDER.pattern + r"|\bquoting\s+part(?:y|ies)\b|\bcontractors?\b|\bvendors?\b|\bagenc(?:y|ies)\b|\bsuppliers?\b|ठेकेदार|संविदाकार", re.I)
_GENERIC = {"requir", "releva", "suppor", "necess", "essent", "mentio", "follow", "above", "below", "other", "such", "said", "any", "all", "docume", "separa", "sheet", "enclos", "furnis", "upload", "submit", "attach", "produc", "provid", "bidder", "tender", "bids", "bid", "contra", "agency", "along", "technic", "techni", "origin", "scanne", "shall",
            "should", "must", "will", "may", "not", "are", "has", "have", "been", "same", "also", "the", "and", "for", "with", "online", "portal", "cover", "envelo", "packet", "each", "every", "page", "pages", "signed", "seal", "sealed", "stampe", "self", "attest", "prescr", "given", "per", "clause", "sectio", "annexu", "form", "forms",
            "format", "profor", "append", "schedu", "copy", "copies", "proof", "eviden", "detail", "list", "statem", "certif", "certi", "duly", "filled", "fill", "date", "time", "last", "before", "eligib", "criter", "qualif", "condit", "terms", "inform", "indica", "specif", "state", "case", "only", "their", "his", "its", "which", "that", "from", "being", "well", "note", "please", "bidders", "biddin", "hard", "soft", "physic", "mandat", "compul", "receip", "file", "pdf", "wise", "these", "this", "there", "etc", "name", "number", "valid", "issued", "issue", "submis", "comple", "import", "combin", "whose", "than", "more", "both", "part", "parts", "data"}
_SENTENCE = re.compile(r"\b(?:shall|will|should|must|may|can|cannot|is|are|was|were|has|have|had|Mfg|manufacturer\s+to)\b|है|हैं|होगा|होगी", re.I)
_CUT = re.compile(r"\s*(?:\b\d{0,2}\s?\([a-z]\)\s|[;,]|\band\b|\balong\s*with\b|\btogether\s+with\b|\bas\s+well\s+as\b|&|\bor\b|\s/\s|तथा|एवं|और)\s*", re.I)


# A page that lists papers: every row on it that names one counts, with or without "shall submit".
_PAPER_PAGE = re.compile(r"check\s*-?\s*list|cover\s+details|(?:list\s+of|following|required|necessary|mandatory)\s+(?:\w+\s+){0,2}documents|documents?\s+(?:to\s+be\s+|required\s+|for\s+)(?:submitted|uploaded|furnished|enclosed|attached|with|qualif|eligib)|\(\s*(?:self[\s-]*attested\s+)?(?:please\s+)?(?:attach|enclose)|technical\s+bid\s+document|"
                         r"use\s+separate\s+sheet|आवश्यक\s+(?:दस्तावे|प्रपत्र|अभिलेख)|संलग्न\s+(?:करें|किये|दस्तावे)|दस्तावेजों\s+की\s+सूची", re.I)
_COPY_ROW = re.compile(r"^[ \t]*\(?\w{1,4}[.)][ \t]*(?:(?:self[\s-]*)?attested[ \t]+|scanned[ \t]+)?(?:photo[\s-]*)?cop(?:y|ies)[ \t]+of\b", re.I | re.M)
# The papers a specification asks for come with the goods.
_SPEC_PAGE = re.compile(r"TECHNICAL\s+SPECIFICATIONS?\s+(?:FOR|OF)\b")
# The heading of a form printed in the tender, and what makes the page a form.
_FORM_NAME = re.compile(r"certificate|affidavit|declaration|under\s?taking|information\s+(?:regarding|on|about)|statement|\blist\s+of|\bdetails\s+of|particulars\s+of|pro-?\s?forma|\bform\b|\bformat\b|\bbond\b|\bpact\b|\bletter\b|\bmandate\b|\bcurriculum|शपथ|घोषणा|प्रपत्र|प्रमाण\s*-?\s*पत्र|प्रारूप", re.I)
_TO_SIGN = re.compile(r"signature|\bsigned\b|\bseal\b|name\s+of\s+(?:the\s+)?(?:bidder|tenderer|firm|contractor|applicant|agency)|हस्ताक्षर", re.I)
_NOT_WITH_BID = re.compile(r"agreement|performance|security\s+deposit|mobili[sz]ation|advance|\bbill\b|measurement|\bregister\b|\bwork\s+order\b|letter\s+of\s+(?:award|acceptance|intent)|completion\s+certificate|extension|warranty|hindrance|gate\s+pass|wage|muster|employment\s+card|instruction|guideline|quantit|\brates?\b|\bprice\b|financial\s+bid|specification|check\s*-?list|"
                           r"list\s+of\s+(?:approved|makes?|vendors?|preferred|annex|material|drawing|abbrev|codes|tests?|holidays|banks|documents|works?\s+to)|contents|scope|conditions|notice\s+inviting|identity|service\s+certificate|form\s*[-–]?\s*(?:X{1,3}|XI?V|XI{1,2})\b", re.I)


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9\u0900-\u097f]+", "", text.lower())


def _same(a: str, b: str) -> bool:
    """The same ask said twice. Rows of one table share many words, so nearly all of them must agree."""
    x, y = lists.words(a), lists.words(b)
    return _plain(a) == _plain(b) or len(x & y) > 1 and len(x & y) >= 0.8 * max(len(x), len(y))


def key(text: str) -> str:
    """The same words have the same key, wherever the page or the spacing moved."""
    return hashlib.sha256(_plain(text).encode()).hexdigest()[:12]


def _uncovered(text: str, covered: Callable[[str], bool], of_bid: bool) -> bool:
    """A thing named in the line has no paper. "PAN card, GST certificate and an indemnity bond": the bond."""
    for part in _CUT.split(re.sub(r"\b(profit)\s*(?:&|and)\s*(loss)", r"\1 \2", text, flags=re.I)):
        if part and re.search(r"\bstamped\s+envelope", part, re.I):
            return True
        if not part or not (_THING if of_bid else _STRONG).search(part) or covered(part) or _MONEY.search(part) and not lists.RATE_ANALYSIS.search(part):
            continue
        if {w for w in lists.words(part)} - _GENERIC:
            return True
    return False


def _is_row(text: str) -> bool:
    """A row of a table or list that names a paper, not a sentence about something."""
    plain = re.sub(r"\([^)]*\)", " ", text)
    named = _STRONG.match(plain.lstrip(" .:-*•")) and not re.search(r"\b(?:shall|will|should|must)\b", plain)
    return len(text) < 330 and (named or not _SENTENCE.search(plain)) and not re.search(r"\?\s*$|[a-z]\s+\d{1,3}$|^No\s", text) and bool(_STRONG.search(text) or _GIVE.search(text) or re.search(r"\bregistration|\bprofile|\bform\b|\bcheck\s*-?list", text, re.I))


def _asks(s: Sentence, text: str, near: bool, listed: bool) -> bool:
    # "Submit an affidavit: I/We undertake that..." asks; the words of a form alone do not.
    if (words := _FORM_TALK.search(text)) and _GIVE.search(text[:words.start()]) and _STRONG.search(text[:words.start()]):
        text = text[:words.start()]
    if len(text) < 6 or _BROKEN_HINDI.search(text) or _MONEY.search(text[:110]) and _INSTRUMENT.search(text) or _FORM_TALK.search(text) or _OTHERS.search(text) or lists.FOLDER.search(text) or lists.RULE.search(text) or asking.not_now(text):
        return False
    if s.lead and lists.for_the_bid(s.lead) and not asking.of_conditions(s.lead) and (_is_row(text) or _GIVE.search(text) or _CHECKLIST.search(s.lead) and _MUST_HAVE.search(text) or not _SENTENCE.search(text[:80])):
        return not _LATER.search(text[:160])
    if s.lead and (asking.not_now(s.lead) or asking.under_contract(s.lead) or _LATER.search(s.lead)):
        return False
    if listed and _is_row(text) and not _LATER.search(text):
        return True
    with_bid = bool(asking._WITH_BID.search(text))
    if not _GIVE.search(text) or not _TOLD.search(text) or _BID_ONLY.search(text) and not with_bid:
        return False
    if _LATER.search(text) or asking.under_contract(text):
        return False
    if with_bid or asking._BIDDER.search(text) or re.search(r"\bquoting\s+part", text, re.I):
        return True
    # No word on who gives it, or the contractor does. Where the tender lists its papers that is the bidder; in the specifications it is the supplier.
    return near and (len(text) < 160 or bool(_BIDDER.search(text)))


def _spans(pages: list[int]) -> str:
    """1, 2, 3, 7 -> "1–3, 7"."""
    out: list[list[int]] = []
    for p in sorted(set(pages)):
        if out and p == out[-1][1] + 1:
            out[-1][1] = p
        else:
            out.append([p, p])
    return ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in out)


# Hindi typed in a font without a usable character table comes out mixed with letters of other scripts.
_BROKEN_HINDI = re.compile(r"[\u0900-\u097f][\u0160-\u02af\u1b00-\u1cff\ue000-\uf8ff]|[\u0160-\u02af\u1b00-\u1cff\ue000-\uf8ff][\u0900-\u097f]")


def damaged(text: str, hindi: bool = True) -> bool:
    """The words of the page are not words: a poor scan, or a font without a usable character table."""
    words = re.findall(r"\S+", text)
    if len(words) < 25:
        return False
    # A page in two languages says it again in English; a page in Hindi alone does not.
    if hindi and len(_BROKEN_HINDI.findall(text)) > 5 and sum(bool(re.search(r"[A-Za-z]{2}", w)) for w in words) < 0.4 * len(words):
        return True
    odd = sum(bool(re.search(r"\ufffd|\(cid:|[\ue000-\uefff]{2}|[a-z][A-Z](?![a-z]*[a-z]{3})|[A-Za-z][;\[\]{}|~^<>][A-Za-z]|[a-z]\d[a-z]", w)) and not re.search(r"://|@|www\.", w) for w in words)
    return odd / len(words) > 0.06


_RUN_TOGETHER = re.compile(r"^[A-Za-z,.'/()-]{26,}$|[A-Za-z][!;:]+[A-Za-z]|[A-Za-z]['\"][A-Za-z]{3,}|[a-z]\.[a-z]{2,}[a-z.]*$|[a-z][\"'][,;.]|[;:]{2,}")


def _hard_to_read(text: str) -> bool:
    """Words run together or broken by stray marks: most of the page can be read, but a line on it can be missed."""
    words = re.findall(r"\S+", text)
    odd = sum(bool(_RUN_TOGETHER.search(w)) and not re.search(r"://|@|www|\.(?:gov|in|com|nic|co|org)\b|_|\.\.", w) for w in words)
    return len(words) >= 60 and odd / len(words) > 0.025


def _unread(docs: list[DocPages]) -> list[dict]:
    """[{"doc_id", "filename", "pages": "3–5, 9"}]: scans, damaged text, and pages with a picture and no text."""
    out = []
    for d in docs:
        if d.is_docx:
            continue
        bad = {n for n, t in enumerate(d.texts, 1) if n in d.ocr_pages or damaged(t or "") or _hard_to_read(t or "")}
        empty = [n for n, t in enumerate(d.texts, 1) if len(re.sub(r"[\W\d_]", "", t or "")) < 15]
        bad |= _pictures(d, empty)
        if bad:
            out.append({"doc_id": d.doc_id, "filename": d.filename, "pages": _spans(list(bad)), "count": len(bad)})
    return out


def _pictures(d: DocPages, pages: list[int]) -> set[int]:
    """Pages without text that show something. Without the file we cannot tell, so all of them count."""
    if not pages or not d.is_pdf:
        return set(pages)
    import pymupdf

    try:
        with pymupdf.open(stream=d.content, filetype="pdf") as pdf:
            return {n for n in pages if n > len(pdf) or pdf[n - 1].get_images() or len(pdf[n - 1].get_drawings()) > 12}
    except Exception:
        return set(pages)


def find(corpus: Corpus, docs: list[DocPages], forms: list[dict], titles: list[str], known: list[re.Pattern], quotes: list[dict], own: list[dict]) -> dict[str, Any]:
    """
    {"lines": [{"id", "text", "title", "doc_id", "page"}] in reading order, "unread": [...]}.
    `known`: what the papers of the pack are called in tenders. `titles`: their names. `quotes`: the lines they were read from;
    `own`: those of the papers named in the tender's own words, where the paper is the whole line.
    """
    form_pages = [(f["source"]["doc_id"], f["source"]["page"], f["source"]["page_end"] or f["source"]["page"]) for f in forms]
    form_labels = set().union(*(lists.labels(f["title"]) for f in forms)) if forms else set()
    # A page whose Hindi alone is broken still says its English lines.
    bad_pages = {(d.doc_id, n) for d in docs for n, t in enumerate(d.texts, 1) if damaged(t or "", hindi=False)}
    linked = [_plain(q["quote"]) for q in own]

    asked_on = {(q["doc_id"], q["page"] + n) for q in quotes if q and q.get("page") and not q.get("unsure") for n in (0, 1)}
    opening = {_plain(x.lead)[-60:] for x in corpus.listed}

    def covered(part: str) -> bool:
        return any(rx.search(part) for rx in known) or bool(lists.labels(part) & form_labels) or any(lists.alike(t, part) for t in titles)

    out: list[dict] = []
    seen: list[str] = []
    pages = {(d.doc_id, n): t or "" for d in docs for n, t in enumerate(d.texts, 1)}
    listing = {at for at, t in pages.items() if (_PAPER_PAGE.search(t) or len(_COPY_ROW.findall(t)) > 2) and not _SPEC_PAGE.search(t[:500])}

    def keep(doc_id: str, page: int, text: str) -> None:
        plain = _plain(text[:390])
        if len(plain) > 8 and any(plain in q for q in linked) or any(_same(x, text) or plain in _plain(x) for x in seen):
            return
        seen.append(text)
        out.append({"id": key(text), "text": text[:400], "title": lists.heading(text), "doc_id": doc_id, "page": page})

    for s in corpus.items:
        at = (s.doc_id, s.page)
        on_form = any(d == s.doc_id and a <= s.page <= b for d, a, b in form_pages)
        asks_on_form = asking._WITH_BID.search(s.text) and asking._BIDDER.search(s.text)
        if on_form and not s.lead and not asks_on_form and at not in listing or at in bad_pages or _plain(s.text)[-60:] in opening:
            continue
        for text in _rows(s.text):
            wanted = _asks(s, text, at in asked_on, at in listing)
            # A row of a checklist that names no paper still wants a proof: "Bidder must have its own office in Mumbai".
            if wanted and s.lead and _CHECKLIST.search(s.lead) and not s.detail and _MUST_HAVE.search(text) and not covered(text) and not _MONEY.search(text):
                keep(s.doc_id, s.page, text)
            elif wanted and _uncovered(text, covered, bool(at in listing or s.lead and lists.for_the_bid(s.lead) or asking._WITH_BID.search(text))):
                keep(s.doc_id, s.page, text)
    for (doc_id, page), text in pages.items():
        if (doc_id, page) not in bad_pages and _TO_SIGN.search(text):
            for name in _form_names(text):
                if not covered(name) and not _MONEY.search(name):
                    keep(doc_id, page, name)
    out.sort(key=lambda x: ([d.doc_id for d in docs].index(x["doc_id"]), x["page"]))
    return {"lines": out, "unread": _unread(docs)}


def _rows(text: str) -> list[str]:
    """A table read as one long sentence, cut back into its rows."""
    if len(text) < 300 and not re.search(r"\s\.(?:pdf|xlsx?)\b", text, re.I):
        return [text]
    return [x.strip() for x in re.split(r"\s\.(?:pdf|xlsx?|docx?|rar|zip|jpe?g)\b|\s(?=\d{1,2}\s+(?:Certificate|Details|Copy|Copies|Scanned|List|Attested)\b)|[\u2022\uf000-\uf0ff]", text, flags=re.I) if x.strip()]


def _form_names(text: str) -> list[str]:
    """The headings on a page that name a paper to fill in: "CERTIFICATE OF NO RELATIONSHIP"."""
    lines = [re.sub(r"\s+", " ", x).strip() for x in text.splitlines() if x.strip()]
    out = []
    for n, x in enumerate(lines):
        after = lines[n + 1] if n + 1 < len(lines) else ""
        # "FORM 'E'" stands above "STRUCTURE AND ORGANISATION".
        if len(x) < 24 and lists.labels(x) and _caps(x) and _title_like(after) and _caps(after):
            if not _NOT_WITH_BID.search(after):
                out.append(f"{x} {after}")
            continue
        if not _FORM_NAME.search(x) or not _title_like(x) or not _caps(x) or len(x) < 12 or n and out and (x in out[-1] or lines[n - 1] in out[-1] and _caps(lines[n - 1])):
            continue
        if n + 1 < len(lines) and _caps(lines[n + 1]) and _title_like(lines[n + 1]) and len(x) > 40:
            x = f"{x} {lines[n + 1]}"
        if not _NOT_WITH_BID.search(x):
            out.append(x)
    return out
