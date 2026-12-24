"""
Find the forms a tender prescribes (Annexure-I, Form T-1, Appendix B, "Proforma of ...", प्रपत्र, परिशिष्ट) and copy
them, word for word, out of the tender. No AI: headings, their body and where they end are found by rules, and the
copy is checked against the page text; a copy that does not match is flagged for the user to compare.
"""
from __future__ import annotations

import re
from collections import Counter
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import Any

from app.services.office_files import open_docx
from app.services.bidpack.blocks import blocks_text, calm, para, run, table
from app.services.citations import normalize
from app.services.layout_model import tables_model

MAX_FORM_PAGES = 12

_KW = r"annexures?|annex|appendix|form(?:at)?|pro-?\s?forma|exhibit|enclosure"
_HI_KW = "प्रपत्र|परिशिष्ट|अनुलग्नक|संलग्नक|अनुबंध"
_NUM = (r"(?:[A-Z]{1,3}\s?[-–/.]?\s?\d{1,3}(?:\.\d{1,2})?[A-Za-z]?|\d{1,3}(?:\.\d{1,2})?(?:\s?[-(]?\s?[A-Za-z]\)?)?"
        r"|[IVXLC]{1,6}(?:\s?[-(]\s?[A-Za-z0-9]{1,2}\)?)?|[A-Z](?:\s?[-(]?\s?\d{1,2}\)?)?|[०-९]{1,3}|[अ-ह])(?![A-Za-z0-9])")
_LABELLED = re.compile(
    rf"^[\s\"'“(\[*]*(?P<kw>(?i:{_KW})|{_HI_KW})\s*(?i:no\.?|number|क्रमांक|संख्या|सं\.?)?\s*[-–—:.]?\s*[\"'“”‘’(\[]?\s*(?P<num>{_NUM})"
    rf"[\"'“”‘’)\]]*(?P<rest>.*)$")
# "SCHEDULE – E", also typed "SC H EDU LE-A": a form only when its name says so, for a contract has schedules of its own.
_SCHEDULE = re.compile(r"^\W*(?:S\s?C\s?H\s?E\s?D\s?U\s?L\s?E|SCHEUDLE|Schedule)\s*[-–—:.]*\s*[\"'“”‘’(]?\s*(?P<num>[A-Z])\b[\"'“”‘’)]*(?P<rest>.*)$")
_SCHEDULE_FORM = re.compile(r"certificate|affidavit|declaration|under\s?taking|information\s+(?:regarding|on|about)|statement|\blist\s+of|\bdetails?\s+of|sample\s+format", re.I)
# "(Proforma –V)." on a line of its own closes a clause; it heads nothing.
_IN_BRACKETS = re.compile(r"^\([^()]*\)?\s*\.$")
_NO_FORM = re.compile(r"^\W*(?:general\s+)?(?:instructions?|guidelines?|guidance|procedure)\b", re.I)
_DELETED = re.compile(r"^\W*(?:deleted|not\s+(?:applicable|used)|omitted|void|हटाया\s+गया)\W*$", re.I | re.M)
# A form to fill in by hand when we cannot copy it: a table or questions about the bidder, not a list, a rule or a schedule of the contract.
_ABOUT_BIDDER = re.compile(r"\bdetails?\s+(?:of|about)|experience|turn\s*-?over|personnel|\bstaff\b|\bequipment|\bmachinery|\bplant\b|similar|works?\s+(?:in\s+hand|executed|completed|done)|commitments?|financial|\bnet\s*-?\s*worth|\bstatement\b|(?:bidder|tenderer|applicant|firm|party|contractor|company)'?s?\s+(?:\w+\s+)?(?:information|profile|particulars|name)|"
                           r"general\s+information|capabilit|certificate|affidavit|declaration|undertaking|\bletter\b|\bresume|bio-?\s?data|\bCV\b|bid\s+details|bank\s+account|electronic\s+transfer|NEFT|RTGS|litigation|non[\s-]*performance|saleable\s+form|check\s*-?\s*list|organi[sz]ation|service\s+cent|शपथ|घोषणा|प्रमाण|विवरण|अनुभव", re.I)
_NOT_ABOUT_BIDDER = re.compile(r"\bapproved\b|\bmakes?\s+of\b|abbreviat|terms\b|conditions|introduction|technical\s+param|spares?\b|accessor|labou?r\s+(?:camp|regulation|and\b)|regulations|rules\b|break\s*-?\s*up|schedule\s+for\s+pay|complaint|installation|progress|to\s+be\s+(?:filled\s+up\s+by\s+(?:the\s+)?(?:tender|depart|office)|executed\s+by\s+the\s+contractor)|"
                               r"tender\s+issuing|instructions|works\s+and\s+prices|bill\s+of\s+quantit|price\s+schedule|cost\b|charges|recover|arbitrat|fitness|villages|removal\s+of\s+defects|disqualification|payment\s+disburs|evaluation\s+of|assessment|specification|drawings|data\s+by\s+purchaser|INR|agreement\s+to\s+be|water\s+demand|\bpumps?\b|treatment\s+plant|pro-?rata|equipments?\s+to\s+be\s+deployed|project\s+(?:capacity|location)", re.I)
_BLANK_TABLE = re.compile(r"\bS(?:r|l)?\W{0,3}\s*N\W?\s*o?\b|name\s+(?:of|and|&)|\[\s*insert|signature|\bsign\b|\bseal\b|yes\s*/\s*no|_{4,}|\.{6,}|…{2,}", re.I)
_UNLABELLED = re.compile(
    r"^\W*(?:(?:draft|model|sample|standard|specimen|prescribed)\s+)?(?:"
    r"(?:pro-?\s?forma|format|form|specimen|draft)\s+(?:of|for)\s+\w.*"
    r"|affidavit\b.*|(?:self[\s-]*)?(?:undertaking|declaration)\b.*|integrity\s+(?:pact|agreement)\b.*"
    r"|(?:pre[\s-]*contract\s+)?integrity\s+pact\b.*|tender\s+acceptance\s+letter.*|(?:bid|tender)\s+(?:form|submission\s+(?:form|letter))\b.*"
    r"|letter\s+of\s+(?:transmittal|bid|tender|submission|authori[sz]ation|authority|undertaking)\b.*"
    r"|(?:bid|tender)[\s-]+secur\w+\s+declaration\b.*|(?:format\s+of\s+)?power\s+of\s+attorney\b.*"
    r"|(?:price|financial|commercial|technical)\s+bid(?:\s+(?:form|format|letter|undertaking))?|price\s+schedule\s+form|technical\s+compliance\s+(?:of|by|statement|sheet)\b.*|(?:\w+\s+){1,5}format|bank\s+guarantee\s+(?:form|format|pro-?forma)\b.*"
    r"|(?:शपथ\s*पत्र|घोषणा\s*पत्र|वचन\s*पत्र).*)$", re.I)
# Words after the number that make the line a sentence about the form, not its heading.
_REFERENCE = re.compile(r"^\s*(?:,|;|\)|and\b|or\b|&|to\s+(?:this|the)\b|of\s+(?:the|this)\b|shall\b|should\b|is\b|are\b|must\b|may\b|will\b|in\s+(?:the|this|cover|a)\b|"
                        r"as\b|above\b|below\b|enclosed\b|attached\b|given\b|which\b|with\b|duly\b|has\b|have\b|for\s+(?:details|reference)\b|"
                        r"के\s+अनुसार|में\b|पर\b)", re.I)
_DANGLING = re.compile(r"(?:\b(?:in|per|at|vide|see|the|and|with|to|of|as|or|by|under|refer|enclosed|prescribed|given|format|proforma|for|on)|,|के|में)\s*$", re.I)
# A chapter number alone on its line: the name of the chapter stands below it, in any type.
_CHAPTER = re.compile(r"^\W*(?:chapter|section)\s*[-–—:.]?\s*(?:\d{1,2}|[IVXL]{1,6})\W*$", re.I)
_SECTION = re.compile(r"^\W*(?:(?:SECTION|CHAPTER|VOLUME|PART)\s*[-–—:.]?\s*(?:[IVXL]{1,6}|\d{1,2}|[A-Z])\b(?!\s*[a-z])|"
                      r"(?:GENERAL|SPECIAL|PARTICULAR|ADDITIONAL)\s+(?:TERMS\s+(?:AND|&)\s+)?CONDITIONS\b|TECHNICAL\s+SPECIFICATIONS?\b|"
                      r"(?:SCHEDULE|BILL)\s+OF\s+QUANTIT|SCOPE\s+OF\s+WORK\b|अध्याय|खण्ड\s*[-–]?\s*\S{1,3}\s*$)")
_TOC_LINE = re.compile(r"(?:\.{3}|…|\s{3}|\t|--|:)\s{0,40}(?:page\s{0,9})?\d{1,3}(?:\s{0,9}(?:[-–]|to)\s{0,9}\d{1,3})?\s{0,40}$|\S\s{1,40}\d{1,3}\s{0,9}[-–]\s{0,9}\d{1,3}\s{0,40}$", re.I)
# "(On non-judicial stamp paper of Rs. 500/-)" says how the form is made, not what it is.
_ON_PAPER = re.compile(r"^\W*(?:to\s+be\s+(?:\w+\s+){0,3})?on\s+(?:\w+\W+){0,3}?(?:non|rs|stamp|₹)[^)]{0,60}(?:paper|/-)[^)]{0,20}\)?\W*$", re.I)
_CONTD = re.compile(r"cont(?:d|inued)\b", re.I)

_SIGNALS = [re.compile(p, re.I) for p in (
    r"_{4,}|\.{8,}|…{3,}", r"signature|हस्ताक्षर", r"\b(?:company|office|rubber)?\s*seal\b|stamp|मुहर", r"\bI\s*/\s*we\b|मैं\s*/\s*हम",
    r"\b(?:hereby|solemnly)\b|एतद्", r"undertake|certif(?:y|ied)|प्रमाणित", r"^\s*to\s*,?\s*$|सेवा\s+में",
    r"name\s+of\s+(?:the\s+)?(?:bidder|tenderer|firm|company|contractor|agency|applicant)|निविदाकार", r"deponent|yours\s+(?:faithfully|sincerely)|भवदीय",
    r"designation|authori[sz]ed\s+signatory", r"for\s+and\s+on\s+behalf\s+of", r"\[\s*insert|<\s*(?:name|insert)|\(\s*name\s+of")]

_AFTER_AWARD = re.compile(
    r"performance\s+(?:bank\s+)?(?:guarantee|security)|(?:additional|contract)\s+performance|(?:advance|mobili[sz]ation)\s+(?:payment|advance)|"
    r"\bagreement\b|contract\s+form|letter\s+of\s+(?:acceptance|award|intent)|notice\s+to\s+proceed|work\s+order\s+form|completion\s+certificate\s+(?:form|format)|"
    r"indemnity\s+bond|running\s+(?:account\s+)?bill|secured\s+advance|retention\s+money|measurement|extension\s+of\s+time|handing\s+over|"
    r"withholding|no\s+demand\s+certificate|warranty\W{0,3}(?:guarantee\s+)?cert|letter\s+of\s+indemnity|security\s+deposit\s+(?:release|refund)|guarantee\s+(?:for|towards|against)\s+(?:the\s+)?security\s+deposit|\bregister\W*$", re.I)
_NOT_AFTER_AWARD = re.compile(r"form\s+of\s+(?:tender|bid)|integrity|joint\s+venture|\bJV\b|consorti|non[\s-]*disclosure|earnest|bid\s+security|\bEMD\b|undertak|declar|willing", re.I)
_FINANCIAL = re.compile(r"(?:price|financial|commercial)\s+(?:bid|offer|proposal|schedule|part)|schedule\s+of\s+(?:rates|prices)|\bBOQ\b|bill\s+of\s+quantit|"
                        r"(?:rate|price)\s+(?:quoted|quotation)|quoted\s+(?:rate|price|percentage)|\b(?:rate|price|cost)\s+(?:analysis|break\s*-?\s*(?:up|down))|analysis\s+of\s+rates?|वित्तीय\s+(?:बोली|निविदा)", re.I)
_MONEY_HEAD = re.compile(r"^\W*(?:PRICE|FINANCIAL|COMMERCIAL|Price|Financial|Commercial)\s+(?:BID|Bid|PART|Part|OFFER|Offer|PROPOSAL|Proposal)\b[^\n.]{0,30}$", re.M)
_FEE = re.compile(r"earnest\s+money|bid[\s-]*secur|\bEMD\b|tender\s+fee|cost\s+of\s+tender|बयाना", re.I)

# What a form is about. Used to avoid making our own version of a form the tender already prescribes.
TOPICS: dict[str, re.Pattern] = {k: re.compile(v, re.I) for k, v in {
    "cover_letter": r"letter\s+of\s+(?:transmittal|bid|tender|submission)|bid\s+submission|covering\s+letter|(?:bid|tender)\s+form\b|form\s+of\s+(?:bid|tender)\b",
    "non_blacklisting": r"black\s*-?\s*list|debar|ब्लैक\s*लिस्ट|काली\s+सूची",
    "no_deviation": r"tender\s+acceptance|deviation|unconditional\s+acceptance|acceptance\s+of\s+(?:all\s+)?(?:tender\s+)?(?:terms|conditions)",
    "turnover": r"turn\s*-?over|financial\s+(?:information|capacity|capability|standing|data|statement)|टर्नओवर",
    "similar_works": r"similar\s+(?:nature|works?)|works?\s+(?:completed|executed|experience)|completed\s+(?:\w+\s+){0,2}works?|experience\s+(?:of|record|certificate|statement|details)|past\s+performance|अनुभव",
    "works_in_hand": r"works?\s+in\s+hand|on-?\s?going\s+works?|existing\s+commitment|current\s+commitment|bid(?:ding)?\s+capacity",
    "machinery": r"machinery|plant\s+(?:and|&)|equipment|tools\s+(?:and|&)\s+plant",
    "performance_report": r"performance\s+(?:report|certificate)\s+(?:of|from|for)",
    "authorisation": r"power\s+of\s+attorney|authori[sz]ation|letter\s+of\s+authority|board\s+resolution",
    "integrity_pact": r"integrity\s+(?:pact|agreement)",
    "jv": r"joint\s+venture|\bJV\b|consorti",
    "mse_claim": r"\bMSEs?\b|MSME|udyam|micro\s+(?:and|&)\s+small",
    "emd_declaration": r"(?:bid|tender)[\s-]+secur\w+\s+declaration",
    "emd_guarantee": r"(?:bank\s+)?guarantee\s+(?:\w+\s+){0,3}(?:bid\s+security|earnest|EMD)|(?:EMD|earnest\s+money|bid\s+security)\s+(?:\w+\s+){0,3}(?:bank\s+)?guarantee",
    "compliance_sheet": r"technical\s+compliance|compliance\s+(?:sheet|statement|matrix)|schedule\s+of\s+(?:technical\s+)?deviation",
    "solvency": r"solvency",
    "net_worth": r"net\s*-?\s*worth",
    "mii": r"local\s+content|make\s+in\s+india",
    "land_border": r"land\s+border",
}.items()}


_QUESTIONS = re.compile(r"\byes\s*/\s*no\b|give\s+(?:the\s+)?details|legal\s+status", re.I)
_SIGNED = re.compile(r"signature", re.I)
_BIDDER_SIGNS = re.compile(r"signature\s+of\s+(?:the\s+)?(?:applicant|tenderer|bidder)", re.I)
_TABLES = ("turnover", "similar_works", "works_in_hand", "machinery", "performance_report")
_KEEP_CAPS = {"EMD", "JV", "GST", "GSTIN", "PAN", "BOQ", "MSE", "MSME", "UDIN", "CA", "NIT", "CV", "OEM", "RFP", "MII", "EPF", "ESI", "ESIC", "ITR", "PWD", "CPWD"}
_SMALL = {"of", "the", "and", "for", "to", "in", "on", "by", "or", "with", "a", "an", "as", "at", "from"}


def _readable(text: str) -> str:
    """ANNEXURE-III -> Annexure-III; DETAILS OF WORKS -> Details of Works. Only for names on screen and in the index."""
    if not text.isupper():
        return text

    def word(m: re.Match) -> str:
        w = m.group()
        if w in _KEEP_CAPS or len(w) == 1 or re.fullmatch(r"[IVXLC]+", w):
            return w
        return w.lower() if w.lower() in _SMALL and m.start() else w.capitalize()

    return re.sub(r"[A-Z]+", word, text)


@dataclass
class DocPages:
    """One tender file as the reader stored it: page texts, and the original bytes when we still have them."""
    doc_id: str
    filename: str
    texts: list[str]
    content: bytes | None = None
    is_corrigendum: bool = False
    ocr_pages: set[int] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.texts = [calm(t or "") for t in self.texts]

    @property
    def is_pdf(self) -> bool:
        return bool(self.content) and b"%PDF" in self.content[:1024]

    @property
    def is_docx(self) -> bool:
        return bool(self.content) and self.content[:4] == b"PK\x03\x04" and self.filename.lower().endswith((".docx", ".docm"))


@dataclass
class Annexure:
    id: str
    label: str            # "Annexure-I", or "" for a form with only a title
    title: str
    doc_id: str
    filename: str
    page_start: int
    page_end: int
    text: str
    fillable: bool
    is_corrigendum: bool = False
    blocks: list[dict] = field(default_factory=list)
    check_original: bool = False  # the copy may differ from the page: the user should compare
    start_line: str = ""
    stop_line: str = ""
    top: bool = False             # its heading opens a page

    @property
    def name(self) -> str:
        return " – ".join(_readable(x) for x in (self.label, self.title) if x)[:200]


def read_docx_lines(content: bytes) -> list[str]:
    """Paragraph and table text of a Word file in document order."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = open_docx(content)
    lines: list[str] = []
    for el in doc.element.body.iterchildren():
        if el.tag.endswith("}p"):
            lines.extend(Paragraph(el, doc).text.split("\n"))
        elif el.tag.endswith("}tbl"):
            for row in Table(el, doc).rows:
                lines.append("\t".join(c.text.replace("\n", " ") for c in row.cells))
    return [calm(x) for x in lines]


# ── Finding ──────────────────────────────────────────────────────────

def page_furniture(texts: list[str]) -> set[str]:
    """Running headers and footers (digits ignored): lines repeated at the edge of many pages."""
    if len(texts) < 4:
        return set()
    seen: Counter = Counter()
    for t in texts:
        lines = [x for x in (t or "").splitlines() if x.strip()]
        for x in {_furniture_key(x) for x in lines[:4] + lines[-4:]}:
            seen[x] += 1
    return {k for k, n in seen.items() if k and n >= max(3, len(texts) * 0.4)}


def _furniture_key(line: str) -> str:
    key = re.sub(r"\d+", "#", normalize(line))
    return key or "#"


def _title_like(line: str) -> bool:
    s = line.strip(" \t:-–*\"'“”")
    letters = [c for c in s if c.isalpha()]
    if not 4 <= len(s) <= 140 or len(letters) < 4 or re.match(r"^(?:to|date|ref|sub|dear|from|place)\b\s*[,:.]?", s, re.I):
        return False
    if re.search(r"_{3,}|\.{4,}", s) or re.match(r"^\(?\d{1,2}[.)]", s):
        return False
    cased = [c for c in letters if c.isupper() or c.islower()]
    if not cased:  # Devanagari has no case: a short line without a full stop
        return len(s) <= 80 and not s.endswith("।")
    if sum(c.isupper() for c in cased) / len(cased) > 0.65:
        return True
    words = [w for w in re.findall(r"[A-Za-z]+", s) if len(w) > 3]
    return bool(words) and len(s) <= 90 and not s.endswith(".") and sum(w[0].isupper() for w in words) / len(words) >= 0.75


def _caps(line: str) -> bool:
    cased = [c for c in line if c.isupper() or c.islower()]
    return not cased or sum(c.isupper() for c in cased) / len(cased) > 0.65


_HI_LATIN = {"प्रपत्र": "prapatra", "परिशिष्ट": "parishisht", "अनुलग्नक": "anulagnak", "संलग्नक": "sanlagnak", "अनुबंध": "anubandh"}


def _form_key(keyword: str, num: str) -> str:
    """'Annexure – III' and 'ANNEXURE III' are the same form: annexure-iii. Latin letters only (used in file names)."""
    word = _HI_LATIN.get(keyword) or re.sub(r"[^a-z]", "", keyword.lower())
    word = {"annex": "annexure", "annexures": "annexure", "format": "form"}.get(word, word)
    digits = "".join(str("०१२३४५६७८९".index(c)) if c in "०१२३४५६७८९" else c if c.isascii() else f"{ord(c) - 0x904:x}h" for c in num)
    return f"{word}-{re.sub(r'[^a-z0-9.]+', '', digits.lower())}"


@dataclass
class _Mark:
    page: int
    line: int
    label: str
    key: str
    title: str
    raw: str
    top: bool = False


def _schedule(lines: list[str], real: list[int], pos: int) -> tuple[int, str, str, str] | None:
    """(line, label, key, title) of a lettered schedule that is a form to fill. Its name stands below it, or above."""
    if not (m := _SCHEDULE.match(lines[real[pos]].strip())) or m["rest"].strip(" .:-–—"):
        return None
    if pos and _LABELLED.match(lines[real[pos - 1]].strip()):
        return None  # "ANNEXURE-I / SCHEDULE - C": the form already has its number
    label, key = f"Schedule {m['num']}", f"schedule-{m['num'].lower()}"
    below = []
    for i in real[pos + 1:pos + 4]:
        line = lines[i].strip()
        if not _title_like(line) or not _caps(line) or _SCHEDULE.match(line):
            break
        below.append(line)
    title = re.sub(r"\s+", " ", " ".join(below))
    if _SCHEDULE_FORM.search(title):
        return real[pos], label, key, title[:140]
    above = lines[real[pos - 1]].strip() if pos else ""
    if _SCHEDULE_FORM.search(above) and _title_like(above) and _caps(above):
        return real[pos], label, key, re.sub(r"\s+", " ", above)
    return None


# "(To be submitted for EMD exemption)" under a title makes it the title of a form.
_FORM_NOTE = re.compile(r"\(\s*to\s+be\s+(?:submitted|furnished|given|filled|executed|typed)\b[^)]{3,90}\)?\s*$", re.I)


def _marks(texts: list[str], furniture: set[str]) -> tuple[list[_Mark], list[tuple[int, int, str]]]:
    """Heading marks and hard stops (a new section of the tender), in reading order."""
    marks: list[_Mark] = []
    stops: list[tuple[int, int, str]] = []
    for pno, text in enumerate(texts, 1):
        lines = (text or "").splitlines()
        real = [i for i, x in enumerate(lines) if x.strip() and _furniture_key(x) not in furniture]
        page_marks: list[_Mark] = []
        for pos, i in enumerate(real):
            s = lines[i].strip()
            if len(s) > 170:
                continue
            prev = lines[real[pos - 1]].strip() if pos else ""
            m = _LABELLED.match(s)
            if mark := _schedule(lines, real, pos):
                page_marks.append(_Mark(pno, *mark, s))
                continue
            if _IN_BRACKETS.match(s):
                continue
            if m and not _TOC_LINE.search(s) and not _REFERENCE.match(m["rest"]) and not (prev and _DANGLING.search(prev)):
                rest = m["rest"].strip(" \t:-–—.\"'“”)]")
                keyword = m["kw"]
                # "Form A" inside a sentence starts with a lower-case keyword; a heading never does.
                if keyword[:1].islower() or (len(rest) > 70 and not _caps(rest) and rest.endswith(".")):
                    continue
                label = re.sub(r"[\"“”‘’]|(?<=\s)'|\s+(?=\s)", "", s[: m.end("num")]).strip(" \"'“([*")
                key = _form_key(keyword, m["num"])
                title = "" if _CONTD.search(rest) else rest
                j = pos + 1
                while not _CONTD.search(rest) and j < len(real) and j <= pos + 3 and len(title) < 110:
                    nxt = re.sub(r"^\d{1,2}(?:\.\d{1,2})+\.?(?:\s+|$)", "", lines[real[j]].strip())   # "9.10. ARTICLES OF AGREEMENT"
                    if not nxt or _ON_PAPER.match(nxt) or _SCHEDULE.match(nxt):
                        j += 1
                        continue
                    if not _title_like(nxt) or _LABELLED.match(nxt) or (title and not _caps(nxt)):
                        break
                    title = f"{title} {nxt}".strip()
                    j += 1
                if not title:
                    title = next((x for k in real[pos + 1:pos + 6] if (x := lines[k].strip()) and _SCHEDULE_FORM.search(x) and _title_like(x) and _caps(x) and not _LABELLED.match(x)), "")
                # "TECHNICAL BID" above "Annexure-I" is the name of the form.
                if re.fullmatch(r"\W*(?:technical|financial|price|commercial)\s+bid\W*", prev, re.I) and _caps(prev):
                    title = f"{prev.strip(' :-–')} {title}".strip()
                page_marks.append(_Mark(pno, i, label, key, re.sub(r"\s+", " ", title).strip(" :-–"), s, pos <= 2))
                continue
            if _CHAPTER.match(s):
                stops.append((pno, i, s))
                continue
            if pos <= 4 and _UNLABELLED.match(s) and (_caps(s) or _FORM_NOTE.match(lines[real[pos + 1]].strip() if pos + 1 < len(real) else "") and _title_like(s) or _CHAPTER.match(prev) or re.match(r"(?i)\W*(?:pro-?\s?forma|format|form)\s+(?:of|for)", s)) \
                    and not s.endswith((".", ",", ";")) and len(s) <= 120 and not _TOC_LINE.search(s) and not (prev and _DANGLING.search(prev)):
                if not (page_marks and page_marks[-1].page == pno):
                    # "AFFIDAVIT", "UNDERTAKING": what it is about stands in brackets below.
                    below = lines[real[pos + 1]].strip() if pos + 1 < len(real) else ""
                    about = f" {below}" if re.fullmatch(r"\W*(?:affidavit|undertaking|declaration)\W*", s, re.I) and re.fullmatch(r"\([^()]{5,80}\)", below) and not _ON_PAPER.match(below) and not re.search(r"letter\s*-?\s*head|stamp", below, re.I) else ""
                    page_marks.append(_Mark(pno, i, "", "", re.sub(r"\s+", " ", s + about).strip(" :-–*"), s, pos <= 2))
                continue
            if _SECTION.match(s) and _caps(s) and len(s) < 110 and not _TOC_LINE.search(s):
                stops.append((pno, i, s))
        # A page that lists many forms and shows none is a contents page.
        if len(page_marks) >= 3 and len(real) < len(page_marks) * 5:
            # Unless its own heading comes back in the list: "Form 15: Bid Details" names Forms 1 to 15.
            if not (page_marks[0].top and sum(x.key == page_marks[0].key for x in page_marks) > 1):
                continue
            page_marks = page_marks[:1]
        marks.extend(page_marks)
    return marks, stops


def find_annexures(docs: list[DocPages]) -> list[Annexure]:
    """Every prescribed form in the tender files, in order. A corrigendum's version replaces the original."""
    found: dict[str, Annexure] = {}
    for d in docs:
        texts = d.texts
        furniture = page_furniture(texts)
        marks, stops = _marks(texts, furniture)
        merged: list[_Mark] = []
        for m in marks:  # the same label again on the next page is the running title of one form
            if merged and m.key and m.key == merged[-1].key and (_CONTD.search(m.raw) or not m.title or m.title == merged[-1].title):
                continue
            if merged and not m.key and merged[-1].key and merged[-1].page == m.page:
                continue
            merged.append(m)
        for n, m in enumerate(merged):
            ends = [(x.page, x.line, x.raw) for x in merged[n + 1:n + 2]] + [s for s in stops if s[:2] > (m.page, m.line)][:1]
            end = min(ends, default=None, key=lambda x: x[:2])
            last = min(end[0] if end else len(texts), m.page + MAX_FORM_PAGES - 1)
            body: list[str] = []
            page_end = m.page
            for p in range(m.page, last + 1):
                lines = (texts[p - 1] or "").splitlines()
                a = m.line if p == m.page else 0
                b = end[1] if end and p == end[0] else len(lines)
                part = [x for x in lines[a:b] if _furniture_key(x) not in furniture]
                if any(x.strip() for x in part):
                    page_end = p
                body.extend(part)
            text = "\n".join(body).strip()
            rest = text[len(m.raw):].strip()
            if _DELETED.match(m.title) or _DELETED.search(rest[:200]) and len(rest) < 1500 or re.search(r"\bdeleted\b", m.title, re.I):
                continue
            if len(rest) < 60:
                continue
            hits = sum(bool(rx.search(line)) for rx in _SIGNALS for line in [text])
            blanks = len(re.findall(r"_{4,}|\.{8,}|…{3,}", text))
            fillable = hits >= 3 or blanks >= 3 or (hits >= 2 and blanks >= 1)
            # A named table or a set of questions, with little text of its own: "FORM 'D' PERFORMANCE REPORT" and a line for the signature.
            if m.key.startswith(("form-", "proforma-", "schedule-")) and (any(TOPICS[k].search(m.title) for k in _TABLES) and _SIGNED.search(text)
                                                                          or _QUESTIONS.search(text) and (_BIDDER_SIGNS if m.key[0] != "s" else _SIGNED).search(text)):
                fillable = True
            if not m.key and not fillable:
                continue
            title = m.title or next((x.strip() for x in body[1:6] if _title_like(x)), "")
            key = m.key or (re.sub(r"[^a-z0-9]+", "-", m.title.lower()).strip("-")[:40].strip("-") or f"form-p{m.page}")
            if _NO_FORM.search(title):
                continue
            a = Annexure(id=key, label=m.label, title=title[:180], doc_id=d.doc_id, filename=d.filename, page_start=m.page,
                         page_end=page_end, text=text, fillable=fillable, is_corrigendum=d.is_corrigendum,
                         start_line=m.raw, stop_line=end[2] if end and end[0] <= last else "", top=m.top)
            old = found.get(key)
            if old and not d.is_corrigendum:
                if old.doc_id == d.doc_id and old.title and a.title and normalize(old.title) != normalize(a.title) and a.fillable and old.fillable:
                    a.id = key = f"{key}-p{m.page}"  # two different forms with the same number: keep both
                elif (old.fillable, old.top, len(old.text)) >= (a.fillable, a.top, len(a.text)):
                    continue
            elif old:
                a.fillable = a.fillable or old.fillable
            found[key] = a
    return list(found.values())


# ── What kind of paper it is ─────────────────────────────────────────

def by_hand(a: Annexure) -> bool:
    """A form for the bidder that we cannot fill or copy safely, but which still belongs in the bid."""
    if a.fillable or cover_kind(a) != "technical" or a.page_end - a.page_start > 4:
        return False
    head = f"{a.title} {a.text[len(a.start_line):][:160]}"
    if _NOT_ABOUT_BIDDER.search(a.title) or _NOT_ABOUT_BIDDER.search(head) and not _ABOUT_BIDDER.search(a.title):
        return False
    form = a.id.startswith(("form-", "proforma-"))
    return bool((_ABOUT_BIDDER.search(head) or form and re.search(r"\bT-?\d", a.label)) and _BLANK_TABLE.search(a.text) or form and re.search(r"-{12,}", a.text))


def topics(a: Annexure) -> list[str]:
    """What the form is about: from its title, else from the first lines of its text."""
    by_title = [k for k, rx in TOPICS.items() if rx.search(a.title)]
    # A technical bid form asks for many papers in rows; its first row is not what it is about.
    if not by_title and re.search(r"technical\s+bid", a.title, re.I):
        return []
    return by_title or [k for k, rx in TOPICS.items() if k != "jv" and rx.search(a.text[:600])][:2]   # any form may say "in case of a JV"


def shown_name(a: Annexure) -> str:
    """The name of a form we could not copy. Its heading is often only half there: "Proforma I – Name"."""
    if _ABOUT_BIDDER.search(a.title):
        return a.name
    lines = [re.sub(r"\s+", " ", x).strip(" ()\t") for x in a.text[len(a.start_line):].splitlines()[:8]]
    said = next((x for x in lines if 12 < len(x) < 140 and _ABOUT_BIDDER.search(x)), None)
    return f"{_readable(a.label)} – {said[:120]}" if said else a.name


def only_for(a: Annexure) -> str | None:
    """Who needs the form at all: "bg" (EMD by bank guarantee), "jv", or "query" (questions put before the bid)."""
    if re.search(r"clarification|pre-?\s?bid\s+(?:quer|question|meeting)|\bquer(?:y|ies)\b", a.title, re.I):
        return "query"
    if TOPICS["jv"].search(a.title):
        return "jv"
    guarantee = re.search(r"guarantee", a.title, re.I) or re.search(r"\bbank\s+guarantee|\bguarantee\s+bond", a.text[:300], re.I)
    return "bg" if guarantee and cover_kind(a) == "fee" else None


def cover_kind(a: Annexure) -> str:
    """'fee' | 'technical' | 'financial' | 'after_award'."""
    head = f"{a.title} {a.text[:250]}" if not a.title else a.title
    # "Form of Bid for Part II" and below it "Financial Part II of Bid": the line under the heading names the cover.
    if _MONEY_HEAD.search("\n".join(x.strip() for x in a.text.splitlines()[:6] if x.strip())) and not re.search(r"technical|turn\s*-?over|capacity|information|standing", a.title, re.I):
        return "financial"
    if _AFTER_AWARD.search(head) and not _NOT_AFTER_AWARD.search(head):
        return "after_award"
    # A bank guarantee "for compliance of his obligations under the agreement" is the performance guarantee.
    if re.search(r"guarantee", head, re.I) and not _FEE.search(f"{a.title} {a.text[:1200]}") and re.search(r"contractor|supplier", a.text[:1200], re.I) and re.search(r"said\s+(?:agreement|contract)|obligations", a.text[:1200], re.I):
        return "after_award"
    if _FINANCIAL.search(head) and not re.search(r"turn\s*-?over|capacity|information|standing", a.title, re.I):
        return "financial"
    return "fee" if _FEE.search(head) and not re.search(r"undertak|letter\s+of", a.title, re.I) else "technical"


def third_party(a: Annexure) -> str | None:
    """Who signs the paper when it is not the bidder: "ca" | "bank" | "client" | "oem"."""
    t = f"{a.title}\n{a.text}"
    if re.search(r"bank\s+guarantee|solvency|banker'?s?\s+certificate", a.title, re.I) or re.search(r"\bwe\s*,?[^.]{0,60}\bbank\b[^.]{0,80}\bguarantee", t, re.I):
        return "bank"
    if re.search(r"manufacturer'?s?\s+authori[sz]ation", a.title, re.I):
        return "oem"
    if re.search(r"(?:signed|issued|certified|given)\s+by\s+(?:the\s+)?(?:client|employer|officer|executive\s+engineer|engineer)|not\s+below\s+the\s+rank\s+of", t, re.I) \
            and re.search(r"performance|completion|client", a.title, re.I):
        return "client"
    if re.search(r"(?:certificate|certified)\s+(?:\w+\s+){0,4}(?:chartered\s+accountant|\bCA\b)|\bUDIN\b|statutory\s+auditor|signature\s+of\s+(?:the\s+)?(?:chartered|CA\b|auditor)", t, re.I):
        return "ca"
    return None


def needs(text: str) -> list[str]:
    """Formalities the form itself mentions. Never a claim that they are done."""
    out = []
    if re.search(r"stamp\s*-?\s*paper|non-?\s*judicial|स्टाम्प\s*(?:पेपर|पत्र)", text, re.I):
        out.append("stamp_paper")
    if re.search(r"\bnotar(?:y|i[sz]ed|ial)|oath\s+commissioner|(?:first\s+class|executive)\s+magistrate|नोटरी", text, re.I):
        out.append("notary")
    if re.search(r"chartered\s+accountant|statutory\s+auditor|\bUDIN\b", text, re.I):
        out.append("ca")
    if re.search(r"\bwitness(?:es)?\b|साक्षी", text, re.I):
        out.append("witness")
    return out


def stated_cover(text: str) -> str | None:
    """'2' when the form says it goes in Cover-2 / Envelope B / Packet II."""
    m = re.search(r"\b(?:cover|envelope|packet)\s*[-–:]?\s*(?:no\.?\s*)?[\"'“(]?(\d|I{1,3}|IV|[A-D])\b", text[:900], re.I)
    if not m:
        return None
    v = m.group(1).upper()
    return {"I": "1", "II": "2", "III": "3", "IV": "4", "A": "1", "B": "2", "C": "3", "D": "4"}.get(v, v)


# ── Copying the form with its layout ─────────────────────────────────

_ITEM = re.compile(r"^\s*(?:\(?(?:\d{1,2}|[a-z]|[ivx]{1,4})[.)]|\d{1,2}\.\d{1,2}|[•●▪○\-–])\s+", re.I)


def _pdf_lines(page, table_boxes: list) -> list[dict]:
    """Text lines outside tables, left-to-right pieces on one baseline joined with tabs."""
    import pymupdf

    raw = []
    for blk in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_IMAGES)["blocks"]:
        for ln in blk.get("lines", []):
            if abs(ln["dir"][1]) > 0.1:
                continue
            x0, y0, x1, y1 = ln["bbox"]
            mid = pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2)
            if any(mid in b for b in table_boxes):
                continue
            runs = [run(s["text"], b=bool(s["flags"] & 16 or "bold" in s["font"].lower()), i=bool(s["flags"] & 2)) for s in ln["spans"] if s["text"]]
            if "".join(r["x"] for r in runs).strip():
                raw.append({"x0": x0, "x1": x1, "y0": y0, "y1": y1, "runs": runs})
    raw.sort(key=lambda r: (round((r["y0"] + r["y1"]) / 2 / 4), r["x0"]))
    out: list[dict] = []
    for r in raw:
        p = out[-1] if out else None
        if p and abs((r["y0"] + r["y1"]) - (p["y0"] + p["y1"])) / 2 < 3.5 and r["x0"] >= p["x1"] - 2:
            p["runs"] += [run("\t" if r["x0"] - p["x1"] > 14 else " " if r["x0"] - p["x1"] > 1 else ""), *r["runs"]]
            p["runs"] = [x for x in p["runs"] if x["x"]]
            p["x1"], p["y1"], p["y0"] = max(p["x1"], r["x1"]), max(p["y1"], r["y1"]), min(p["y0"], r["y0"])
        else:
            out.append(dict(r))
    return out


# Printing ligatures (one glyph for "fi") become plain letters: same words, searchable and safe in any font.
LIGATURES = str.maketrans({"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl", "\u00a0": " ", "\u00ad": ""})
# Letters that only appear when a PDF's Hindi font has no proper text behind it.
_GARBLED = re.compile(r"[\u0180-\u02af\ufffd]|[\u0100-\u017f](?=[^\x00-\x7f])")


def _tidy(runs: list[dict]) -> list[dict]:
    """Join neighbours of the same style; trim the ends."""
    out: list[dict] = []
    for r in ({**r, "x": calm(r["x"].translate(LIGATURES))} for r in runs):
        same = out and {k: v for k, v in out[-1].items() if k != "x"} == {k: v for k, v in r.items() if k != "x"}
        if same or (out and not r["x"].strip()):
            out[-1] = {**out[-1], "x": out[-1]["x"] + r["x"]}
        else:
            out.append(dict(r))
    if out:
        out[0]["x"], out[-1]["x"] = out[0]["x"].lstrip(), out[-1]["x"].rstrip()
    return [r for r in out if r["x"]]


def _same_line(a: str, b: str) -> bool:
    x, y = re.sub(r"\s+", "", normalize(a)), re.sub(r"\s+", "", normalize(b))
    return bool(x and y) and (x == y or (len(y) > 8 and x.startswith(y[:40])) or (len(x) > 8 and y.startswith(x[:40])))


def _pdf_blocks(a: Annexure, pdf, furniture: set[str]) -> list[dict]:
    blocks: list[dict] = []
    started, prev = False, None
    for pno in range(a.page_start, min(a.page_end, len(pdf)) + 1):
        page = pdf[pno - 1]
        try:
            tabs = [t for t in page.find_tables().tables if t.col_count > 1 and t.row_count > 0]
        except Exception:
            tabs = []
        import pymupdf
        boxes = [pymupdf.Rect(t.bbox) for t in tabs]
        items = [("line", ln["y0"], ln) for ln in _pdf_lines(page, boxes)] + [("table", b.y0, t) for b, t in zip(boxes, tabs)]
        items.sort(key=lambda x: x[1])
        rights = [ln["x1"] for k, _, ln in items if k == "line"] or [page.rect.width - 60]
        lefts = [ln["x0"] for k, _, ln in items if k == "line"] or [60]
        right, left, mid = max(rights), min(lefts), page.rect.width / 2
        ys = [ln for k, _, ln in items if k == "line"]
        gaps = sorted(g for a_, b_ in zip(ys, ys[1:]) if (g := b_["y0"] - a_["y1"]) > -6)
        line_gap = gaps[len(gaps) // 10] if gaps else 0  # spacing inside a paragraph on this page
        prev = None
        for kind, _, it in items:
            if kind == "table":
                if started:
                    rows = [[(c or "").strip() for c in r] for r in it.extract()]
                    if blocks and blocks[-1]["t"] == "table" and prev is None and len(rows[0]) == len(blocks[-1]["rows"][0]):
                        blocks[-1]["rows"] += table(rows)["rows"]  # a table running over the page break
                    else:
                        blocks.append(table(rows, header=len(rows[0]) > 2))
                prev = None
                continue
            text = "".join(r["x"] for r in it["runs"])
            if _furniture_key(text) in furniture:
                continue
            if not started:
                if not _same_line(text, a.start_line):
                    continue
                started = True
            elif pno == a.page_end and a.stop_line and _same_line(text, a.stop_line):
                return blocks
            centred = abs((it["x0"] + it["x1"]) / 2 - mid) < 16 and it["x0"] > left + 24 and it["x1"] < right - 10
            on_right = it["x0"] > mid and not centred
            height = max(it["y1"] - it["y0"], 8)
            wraps = (prev is not None and not centred and not prev["centred"] and prev["x1"] > right - (right - left) * 0.14
                     and it["y0"] - prev["y1"] < min(height * 0.9, line_gap + 2.5) and not _ITEM.match(text) and abs(it["x0"] - prev["x0"]) < 60
                     and "\t" not in text and not on_right)
            if wraps:
                blocks[-1]["runs"] = _tidy([*blocks[-1]["runs"], run(" "), *it["runs"]])
            else:
                indent = 0 if centred or on_right else min(4, int((it["x0"] - left) // 20))
                blocks.append(para(_tidy(it["runs"]), align="c" if centred else "r" if on_right else "", indent=indent))
            prev = {**it, "centred": centred}
    return blocks


def _docx_blocks(a: Annexure, content: bytes) -> list[dict]:
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = open_docx(content)
    out: list[dict] = []
    started = False
    for el in doc.element.body.iterchildren():
        if el.tag.endswith("}p"):
            p = Paragraph(el, doc)
            if not p.text.strip():
                continue
            if not started:
                if not _same_line(p.text.split("\n")[0], a.start_line):
                    continue
                started = True
            elif a.stop_line and _same_line(p.text.split("\n")[0], a.stop_line):
                break
            align = {1: "c", 2: "r", 3: "j"}.get(int(p.alignment) if p.alignment is not None else 0, "")
            out.append(para(_tidy([run(r.text, b=bool(r.bold), i=bool(r.italic), u=bool(r.underline)) for r in p.runs if r.text]) or p.text, align=align))
        elif el.tag.endswith("}tbl") and started:
            rows = [[calm(c.text.strip()) for c in row.cells] for row in Table(el, doc).rows]
            if rows:
                out.append(table(rows, header=len(rows[0]) > 2))
    return out


def _text_blocks(a: Annexure) -> list[dict]:
    """No layout to read (a scan, or the file is gone): the stored text line by line."""
    out = []
    for i, line in enumerate(x.rstrip() for x in a.text.splitlines()):
        if line.strip():
            out.append(para(run(line.strip(), b=i == 0), align="c" if i < 3 and _title_like(line) else ""))
    return out


def _words(text: str) -> Counter:
    return Counter(re.findall(r"\w+", re.sub(r"_+", " ", normalize(text)), flags=re.U))


def fidelity(copy: str, original: str) -> float:
    """Share of the original's words present in the copy, and of the copy's words present in the original."""
    a, b = _words(copy), _words(original)
    if not b:
        return 1.0
    common = sum((a & b).values())
    return min(common / sum(b.values()), common / max(sum(a.values()), 1))


def copy_forms(annexures: list[Annexure], docs: list[DocPages]) -> None:
    """Fill `blocks` for every fillable form from the original file; mark copies that need comparing."""
    pdfs = {d.doc_id for d in docs if d.is_pdf}
    with tables_model() if any(a.fillable and a.doc_id in pdfs for a in annexures) else nullcontext():
        _copy_forms(annexures, docs)


def _copy_forms(annexures: list[Annexure], docs: list[DocPages]) -> None:
    by_id = {d.doc_id: d for d in docs}
    for doc_id in {a.doc_id for a in annexures}:
        d = by_id[doc_id]
        furniture = page_furniture(d.texts)
        pdf: Any = None
        if d.is_pdf:
            import pymupdf
            try:
                pdf = pymupdf.open(stream=d.content, filetype="pdf")
            except Exception:
                pdf = None
        for a in (x for x in annexures if x.doc_id == doc_id and x.fillable):
            scanned = any(p in d.ocr_pages for p in range(a.page_start, a.page_end + 1))
            blocks: list[dict] = []
            try:
                if pdf is not None and not scanned:
                    blocks = _pdf_blocks(a, pdf, furniture)
                elif d.is_docx:
                    blocks = _docx_blocks(a, d.content or b"")
            except Exception:  # an odd page must not lose the form: fall back to its text
                blocks = []
            if not blocks or fidelity(blocks_text(blocks), a.text) < 0.9:
                blocks = _text_blocks(a)
                a.check_original = True
            a.check_original = a.check_original or scanned or bool(_GARBLED.search(a.text))
            for b in blocks[:3]:  # the form's own heading lines
                if b["t"] == "p" and _caps(t := blocks_text([b])) and _title_like(t):
                    b["align"], b["runs"] = "c", [{**r, "b": True} for r in b["runs"]]
                    b.pop("indent", None)
            a.blocks = blocks
        if pdf is not None:
            pdf.close()
