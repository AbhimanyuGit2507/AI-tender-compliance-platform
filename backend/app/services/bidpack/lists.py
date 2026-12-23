"""
The tender's own lists of papers for the bid: "The bidder shall upload the following documents:", "Packet A shall
contain", a checklist table. Every item counts. One we know becomes our paper; one we do not know is still shown, in the
tender's own words. The packet the list belongs to decides the cover.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from app.services.bidpack import asking
from app.services.bidpack.rules import Corpus, Listed, ends_in_abbreviation

_NOT_A_LIST = re.compile(r"\binvalid\b|forfeit|non[\s-]*submission|shortfall|refunded|\bfor\s+(?:\w+\s+)?approval|(?:bid(?:ding)?|tender)\s+documents?\s+(?:will\s+|shall\s+)?(?:\w+\s+)?(?:include|consist|compris)|before\s+(?:commencement|start)|"
                         r"\bmeant\s+to\b|general\s+(?:terms|conditions)|rejected\s+(?:if|on)|disqualif|\bpayments?\b|\bbills?\b|evaluat\w+\s+(?:process|criteria)|\bportal\s*:?$|completion\s+of\s+(?:the\s+)?work\b|the\s+(?:following\s+)?(?:definitions|terms)|\bdispatch|\bdelivery\b|"
                         r"\binspection\s+(?:certificate|report)|as\s+per\s+the\s+matrix|\bprior\s+to\b|approval\s+(?:of|procedure)|following\s+(?:undertaking|affidavit|declaration|certificate)\b", re.I)
_PAPERS = re.compile(r"\bcontents?\s*of\s*(?:the\s+)?(?:technical\s+)?(?:proposal|bid|offer)\W*$|\bsubmitting\s+(?:(?:an?|the|their)\s+)?(?:offers?|bids?|tenders?)\s+(?:which|that)\s+(?:is|are)\s+complete|\bwhether\s+(?:attached|enclosed|submitted|uploaded)|\bdocuments?\b|\bcertificates?\b|\bpapers\b|\benclosures?\b|\battachments?\b|check\s*-?\s*list|qualification\s+information|\bannexures?\b|दस्तावे|अभिलेख|प्रमाण\s*-?\s*पत्र", re.I)
_FOLLOWING = re.compile(r"\b(?:bidders?|tenderers?|applicants?)(?:\s*\(s\))?\s+(?:shall|should|must|has\s+to|have\s+to|(?:is|are)\s+required\s+to)\s+(?:submit|furnish|upload|enclose|attach)\s+(?:the\s+)?followings?\W*$", re.I)
_PART_HOLDS = re.compile(r"\b(?:cover|envelope|packet|technical\s+bid|techno[\s-]*commercial\s+bid|technical\s+proposal|\bbid)\b[^.;]{0,80}\b(?:contain|compris|includ|consist)\w*", re.I)
# The lead itself speaks of the bidder, the bid or an upload. A bare "Check list:" or "Certificates required:" can belong to a machine.
_OF_THE_BID = re.compile(r"\bcontents?\s*of\s*(?:the\s+)?(?:technical\s+)?(?:proposal|bid|offer)\W*$|\bwhether\s+(?:attached|enclosed|submitted|uploaded)|\bpacket\b|\benvelope\b|\bcover\b|bidder|tenderer|applicant|upload|scanned|check\s*-?\s*list\s+(?:of|for)\s+(?:\w+\s+){0,2}documents|qualification|submi|निविदा|with\s+(?:the\s+|their\s+|your\s+)?(?:bid|tender|offer|quotation)", re.I)
_PAPER = re.compile(r"certificat|\border\s+of\b|\bcard\b|\battorney\b|\bcop(?:y|ies)\b|\bproof|evidence|\bletters?\b|undertak|affidavit|declarat|licen[cs]e|registration|\blists?\b|\bdetails?\b|\bstatement|\bforms?\b|drawing|catalog|brochure|leaflet|literature|data\s*-?\s*sheet|\breports?\b|\bplans?\b|\bcharts?\b|programme|\bprogram\b|"
                    r"\bdocuments?\b|\binformation|\bstructure\s+(?:of|and)\b|\bownership\s+of\b|\borgani[sz]ation|\bagreement|\bdeed\b|\bpact\b|\bbonds?\b|\breturns?\b|acknowledge?ment|\breceipt|profile|\bCVs?\b|bio-?\s?data|resume|qualifications?\s+and\s+experience|access\s+to|photograph|\bminutes\b|approvals?\b|authori[sz]ation|approach|"
                    r"presentation|\bscans?\b|specifications?\b|acceptance\s+(?:on|of)|\bCPWD\s*-?\s*\d|प्रमाण|पत्र|प्रति|विवरण|सूची|शपथ|लाइसेंस|पंजी", re.I)
_MODAL = re.compile(r"\b(?:shall|should|must|will|has|have|is|are|may|was|were|can(?:not)?)\b", re.I)
_NO_PAPER = re.compile(r"\bhereinafter\b|^\W*[a-z]+ed\s+to\b|^\W*(?:any\s+other\b|other\s+(?:relevant\s+|important\s+)?(?:documents?|papers?|information)|(?:forms?|annexures?)\s*(?:/|and|&)\s*(?:forms?|annexures?)\W*$|(?:the\s+)?(?:bidders?\s+)?(?:shall\s+)?(?:upload\s+)?all\s+(?:the\s+)?(?:other\s+)?(?:relevant\s+)?(?:documents|papers)\b|deleted|nil\b|(?:in\s+case|if(?!\s+applicable)|where|when|has|have|had|receipt\s+by|names?\s+(?:and|&)\s+(?:\w+\s+){0,2}address|location\s+of|status\s+of\s+the|nature\s+of\s+(?:the\s+)?business|year\s+of|sign\s+the\s+(?:agreement|contract)|name\s+of\s+(?:the\s+)?(?:work|firm|bidder)|(?:estimated|tendered)\s+cost|important)\b|(?:list\s+of\s+)?all\s+(?:the\s+)?(?:supporting\s+)?documents|n\.?a\.?\W*$|not\s+(?:applicable|used)|note\b|"
                       r"(?:two|three)\s+separate\s+(?:bids|covers|envelopes)|one\W+(?:original|copy)|envelope|cover\s*-?\s*\d|packet|part\b|(?:technical|financial|price)\s+(?:bid|proposal)\W*$|application\s+form\s+along)", re.I)
# "Eligibility details - Includes copies of required documents": a folder of the portal, not a paper.
FOLDER = re.compile(r"^\W*(?:fee|eligibility|qualification|financial|technical(?:\s+evaluation)?)\s+(?:details?\s*)?[-–:]|^\W*(?:technical|financial|price)\s+e-?\s?(?:bid|proposal)\W*$", re.I)
# "Each partner shall submit it separately", "failure to produce...": a rule about the papers, not one of them.
RULE = re.compile(r"\bsummary\s+list\s+of\b|\bcommittee\s+(?:may|will|shall)\b|^\W*(?:tender|bid)\s+documents?\s+(?:cost|fees?)\b|\bcontaining\s+the\s+following\s+documents\W*$|\bfrom\s+original\s+cop(?:y|ies)\b|^\W*([a-z()]+)\s+\1\W*$|^\W*(?:note\b\W*)?(?:in\s+(?:the\s+)?case\s+of\s+(?:a\s+)?(?:JV|joint\s+venture)\b[^.;]{0,40}\b(?:each|every|all|combined)|failure\s+to\b|(?:the\s+)?(?:bidders?|tenderers?)\s+(?:must|shall|should)\s+ensure\b)|\bshall\s+be\s+(?:uploaded|submitted)\s+by\s+each\s+partner|\b(?:must|should|shall)\s+match\b", re.I)
_MONEY = re.compile(r"\b(?:towards|against)\s+(?:the\s+)?(?:EMD|earnest)|^\W*(?:required\s+)?E\.?M\.?D\b|^\W*(?:submission\s+of\s+)?(?:original\s+)?bid\s+security\b(?!\s+(?:form|declar))|^\W*(?:PDF\s+)?(?:insurance\s+surety|surety\s+insurance|demand\s+draft|treasury\s+challan|bank\s+guarantee|receipt\s*/\s*FDR)|\b(?:receipt|proof|details?)\b[^.;]{0,40}\b(?:EMD|earnest\s+money|bid\s+security|fee|cost\s+of\s+(?:bid|tender|rfs))\b|^\W*(?:(?:scan(?:ned)?\s+)?cop(?:y|ies)\s+of\s+|proof\s+of\s+(?:payment\s+of\s+)?|details\s+of\s+|(?:payment|receipt)\s+(?:receipt\s+)?of\s+|original\s+)*(?:the\s+)?(?:e-?\s?challan|EMD\b|E\.M\.D|earnest|bid\s+security|tender\s+(?:document\s+)?(?:fee|cost)|cost\s+of\s+(?:tender|bid)|(?:document|processing|bid)\s+fee|बयाना|धरोहर)", re.I)
_PRICE = re.compile(r"\bBOQ\b|price\s+bid|financial\s+bid|bill\s+of\s+quantit(?!\w*\s+with)|schedule\s+of\s+(?:rates|prices|quantit)|priced\s+", re.I)
# Needed by some firms only: the user must say so.
DEPENDS = re.compile(r"\bif\s+(?:any|applicable)\b|\bin\s+case\s+of\b|\bLLP\b|\bsociety\b|\btrust\b|\bHUF\b|joint\s+venture|\bJV\b|proprietary\s+concern|partners\b|higher\s+class|resolutions?\s+of\s+(?:the\s+)?directors", re.I)
_UNPRICED = re.compile(r"\bun\s*-?\s*price", re.I)
RATE_ANALYSIS = re.compile(r"\b(?:rate|price|cost)\s+(?:analysis|break\s*-?\s*(?:up|down))|(?:analysis|break\s*-?\s*up)\s+of\s+(?:the\s+)?(?:\w+\s+)?(?:rates?|prices?|costs?)\b", re.I)
_ASKS = re.compile(r"^\W*(?:all\s+)?(?:the\s+)?(?:intending\s+)?(?:bidders?(?:\s*\(s\))?|tenderers?(?:\s*\(s\))?|contractors?|applicants?|agency|firms?)\s+(?:shall|should|must|will|has\s+to|have\s+to|is\s+required\s+to|are\s+required\s+to)\s+(?:also\s+|compulsorily\s+|mandatorily\s+)?"
                   r"(?:submit|upload|furnish|enclose|provide|attach|give|produce|disclose)\s+(?:the\s+|an?\s+|his\s+|their\s+|its\s+)?", re.I)
_LABEL = re.compile(r"\b(?P<w>forms?|annexures?|appendix|pro\s?-?forma|profoma|schedule)\s*[-–:]?\s*(?:no\.?\s*)?[\"'‘’“”(]?\s*(?P<n>[IVX]{1,5}(?:\s*[-–]?\s*[A-Z])?|[A-Z]\s?\d{1,2}\s?[A-Z]?|[A-Z]|\d{1,2})\b[\"'‘’“”)]?", re.I)
_STATED = re.compile(r"\b(?:cover|envelope|packet)\s*[-–:]?\s*(?:no\.?\s*)?[\"'“”‘’(]?\s*(\d|I{1,3}|IV|[A-D])\b[\"'“”‘’)]*(?P<holds>\s*[^.;]{0,60}?\b(?:contain|compris|includ|consist)\w*)?", re.I)
_NUMBER = {"I": "1", "II": "2", "III": "3", "IV": "4", "A": "1", "B": "2", "C": "3", "D": "4"}
_COMMON = {"copy", "copies", "certificate", "certificates", "certified", "certifie", "document", "document", "valid", "proof", "with", "from", "details", "letter", "bidder", "tender", "shall", "firm", "attested", "self", "scanned", "submit", "upload", "same", "along", "under", "latest", "format", "attached", "prescribed",
           "form", "list", "that", "this", "their", "company", "agency", "declaration", "duly", "signed", "annexure"}


@dataclass
class ListItem:
    title: str                      # the tender's words, cleaned for a heading
    said: str
    cite: dict
    lead: str
    cover: str | None               # "1" when the list belongs to the first cover, envelope or packet
    sure: bool                      # the list asks for papers, and this reads like one
    financial: bool = False
    asks: bool = True               # the list is one of papers, not of conditions to meet
    own_line: bool = True           # the item stands for a paper, even when we cannot name it


def stated_cover(text: str) -> str | None:
    """The packet a list or a clause speaks of. "In addition to Packet A, Packet B shall contain": B."""
    found = list(_STATED.finditer(text))
    if not found:
        return None
    v = next((m for m in reversed(found) if m["holds"]), found[-1])[1].upper()
    return _NUMBER.get(v, v)


def for_the_bid(lead: str) -> bool:
    """The opening line asks for papers with the bid: not for bills, drawings for approval, or reasons to reject."""
    # A paragraph can run into the opening line; only the line itself counts.
    ends = [m.end() for m in re.finditer(r"[a-z)]{2}[.;]\s+(?=[A-Z])|[\uf000-\uf0ff•]\s*|(?=\bPART\s*[-–]?\s*[A-C1-3]\b)", lead) if len(lead) - m.end() > 25 and _PAPERS.search(lead[m.end():] + " ") or _PART_HOLDS.search(lead[m.end():])]
    lead = lead[max(ends, default=0):]
    if _NOT_A_LIST.search(lead) or asking.not_now(lead) or not (_PAPERS.search(lead) or _PART_HOLDS.search(lead) or _FOLLOWING.search(lead)):
        return False
    return not asking.under_contract(lead)


# The words of a sentence that name the part of the bid a paper goes with. "Techno-commercial" is technical.
_PART = r"(?:cover|envelope|packet|folder|bid|offer|proposal|part)\b"
_WITH_PART = re.compile(rf"\b(?P<no>not\s+(?:\w+\s+){{0,3}})?(?:with|in|into|inside|within|under|to|of|the)\s+(?:the\s+|an?\s+|their\s+|his\s+|its\s+)?(?:\w+\s+)?(?:(?P<early>technical|techno[\s-]*commercial|pre-?qualification|eligibility|qualification)|(?P<price>financial|price|commercial|priced))[\s-]+(?:e-?\s?)?{_PART}", re.I)
_PRICED = re.compile(r"\b(?:schedule|statement|list|sheet|table|details|break\s*-?\s*up)\s+of\s+(?:the\s+)?(?:\w+\s+){0,2}(?:rates?|prices?)\b|\b(?:rates?|price|cost)\s+(?:schedule|sheet|list|statement|quotation|justification)\b|\bjustification\s+of\s+(?:the\s+)?(?:\w+\s+)?rates\b|"
                     r"\b(?:priced|quoted|offered)\s+(?:\w+\s+)?(?:BOQ|bill|schedule|rates?|prices?|amounts?|copy)|^\W*(?:(?:the\s+)?(?:filled|completed|signed)\s+(?:in\s+)?)?(?:BOQ|bill\s+of\s+quantities)\b|\bitem\s*-?\s*wise\s+(?:\w+\s+)?(?:rates?|prices?|costs?)\b", re.I)
_NO_PRICE = re.compile(r"\bun\s*-?\s*priced?\b|\bblank\b|\bwithout\s+(?:\w+\s+){0,2}(?:price|rate|cost)s?|\bno\s+(?:price|rate)s?\b|\bnot\s+(?:\w+\s+){0,3}(?:price|rate)s?\b", re.I)


# "A certificate that the quoted prices are the lowest", "drawings of the items in the BOQ": about prices, without showing one.
_ABOUT_IT = re.compile(r"\b(?:certif\w+|undertak\w+|declar\w+|affidavit|drawings?|specifications?|catalogues?|brochures?|literature|samples?)\b", re.I)


def shows_price(text: str) -> bool:
    """The paper itself would show the bidder's price: a rate break-up, a priced BOQ."""
    return bool((RATE_ANALYSIS.search(text) or _PRICED.search(text)) and not _NO_PRICE.search(text) and not _ABOUT_IT.search(text))


def place_said(text: str, title: str = "") -> tuple[str, str | None]:
    """(kind, cover number) for a paper only a sentence of the tender names. A price is never sent where it is opened early."""
    part = next((m for m in _WITH_PART.finditer(text) if not m["no"]), None)
    if shows_price(title) or shows_price(text) and not (part and part["early"]):
        return "financial", stated_cover(text)
    if len({_NUMBER.get(m[1].upper(), m[1]) for m in _STATED.finditer(text)}) == 1:
        return "technical", stated_cover(text)
    if part:
        return ("financial" if part["price"] else "technical"), None
    return ("fee" if _MONEY.search(text) or is_fee(text) else "technical"), None


def is_fee(text: str) -> bool:
    """The line asks for proof that the tender fee was paid."""
    return bool(re.search(r"(?:tender|bid|rfs|rfp)\s+(?:documents?\s+)?(?:fees?|cost)\b|cost\s+of\s+(?:the\s+)?(?:tender|bid|rfs|rfp)|(?:document|processing)\s+fee|e-?\s?challan", text, re.I)
                and not re.search(r"exempt|(?<!non-)(?<!non )refund", text, re.I))


def heading(said: str) -> str:
    """The tender's words as a heading: without "The bidder shall submit", and without the second column of a table."""
    text = _ASKS.sub("", re.sub(r"^\W*PDF\s+", "", re.sub(r"\s+", " ", said))).strip(" .:;,-–*•\uf0b7")
    text = re.sub(r"\s+and\s+original\s+(?:\w+\s+)?at\s+the\s+time\s+of\s+agreement\b", "", text, flags=re.I)
    text = re.sub(r"\W+Deleted\W*$", "", text)     # the next row of the list, struck out
    text = re.sub(r"\s+Yes\s*/\s*No\W*$", "", text)
    for stop in re.finditer(r"(?<=[a-z)\d]{3})[.;:]\s+(?=[A-Z(])|\s+[\uf000-\uf0ff•]\s|\s+\*\*|(?<=[\w)])\s+(?=(?:Bidders?|Tenderers?)\s+(?:shall|should|must)\b)|(?<=[\w)])\s+(?=Duly\s+[Ss]igned\s+[A-Z])|\s+(?=[Ii]n\s+(?:the\s+)?prescribed\b)|\s+(?=Note\s*[-–:]|Comment\s*\[)", text):
        if stop.start() > 5 and not ("." in stop.group() and ends_in_abbreviation(text[:stop.start() + 1], text[stop.end():])):
            text = text[:stop.start()]
            break
    text = re.sub(r"\W*\b(?:as\s+per|refer|see)\s+(?:para\s+|clause\s+)?\d+(?:\.\d+)+\W*$", "", text, flags=re.I)
    if len(text) > 110:
        text = text[:110].rsplit(" ", 1)[0].rstrip(" ,;:-([") + " …"
    return text[:1].upper() + text[1:]


def read(corpus: Corpus, is_known: Callable[[str], bool]) -> list[ListItem]:
    """Every item of every list of papers for the bid, in reading order."""
    hindi = re.compile(r"[\u0900-\u097f]")
    lists: dict[tuple[str, str], list[Listed]] = {}
    for x in corpus.listed:
        lists.setdefault((x.doc_id, x.lead), []).append(x)
    out: list[ListItem] = []
    for (_, lead), items in lists.items():
        if not for_the_bid(lead) or not _OF_THE_BID.search(lead) and sum(is_known(x.text) for x in items) < 2:
            continue
        english = any(re.search(r"[A-Za-z]{4}", x.text) and not hindi.search(x.text) for x in items)
        for x in items:
            # A list printed in both languages is read once, in English.
            if not asking.not_now(x.text[:160]) and not (english and hindi.search(x.text)) and (item := _item(x)):
                out.append(item)
    return out


def _item(x: Listed) -> ListItem | None:
    title = heading(x.text)
    if len(re.sub(r"[\W\d_]", "", title)) < 3 or _NO_PAPER.search(title) or RULE.search(x.text) or FOLDER.search(title) or _MONEY.search(title) or re.search(r"\b(?:like|of|following|namely)\W*$", title, re.I):
        return None
    financial = bool(RATE_ANALYSIS.search(title))
    if not financial and _PRICE.search(title) and not _UNPRICED.search(title):
        return None
    criteria = asking.of_conditions(x.lead)
    if re.search(r"\.{6,}|…{3,}|_{5,}", x.text) or "hereinafter" in x.text:
        return None  # a line to fill in, or the tender speaking of itself
    headed = re.search(r":\W*$", x.text) and len(x.text) < 120 and not _PAPER.search(title) and not _UNPRICED.search(title)
    if headed or re.search(r"\[\d+\]", title):
        return None  # "HUF:", "Sole proprietorship firm:", a line of the contents
    head = re.split(r"\b(?:that|which|who|as)\b", title)[0]
    paper, told, modal = bool(_PAPER.search(head)), bool(_ASKS.search(x.text) or asking.gives(x.text)), bool(_MODAL.search(head))
    if criteria:
        own = paper and told and not x.detail
    elif x.detail or modal:
        # "Tipper 02", "The bidder should not have a loss": a row or a condition, no paper of its own.
        own = paper and (not modal or told) and not re.search(r"\s\d+$", title)
    else:
        own = True
    return ListItem(title, x.text, _cite(x), x.lead, stated_cover(x.lead), own and paper and not criteria and not DEPENDS.search(title),
                    financial, not criteria, own)


def _cite(x: Listed) -> dict:
    return {"doc_id": x.doc_id, "page": x.page, "quote": x.text[:400]}


def words(text: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[a-z\u0900-\u097f]{3,}", text.lower()) if w not in _COMMON and w not in {"the", "and", "for", "per", "any", "all", "not", "being", "been", "has"}}


def alike(a: str, b: str) -> bool:
    """Two names for one paper: "Declaration about Site Inspection" and "Site inspection declaration as per 5.6"."""
    x, y = words(a), words(b)
    return bool(x and y) and len(x & y) >= max(1, 0.67 * min(len(x), len(y))) and (len(x & y) > 1 or min(len(x), len(y)) == 1 and x & y != {"agreem"})


def labels(text: str) -> set[tuple[str, str]]:
    """The tender's own forms an item points at: {("form", "A")}. "Annexure B & C" gives both."""
    out = set()
    for m in _LABEL.finditer(text):
        kind = {"f": "form", "a": "annexure" if m["w"].lower().startswith("annex") else "appendix", "p": "proforma", "s": "schedule"}[m["w"][0].lower()]
        out.add((kind, re.sub(r"[\s–-]", "", m["n"]).upper()))
        for more in re.finditer(r"\s*(?:,|&|and|to)\s*(?:VI\s*[-–]\s*)?([A-Z]\d{1,2}[A-Z]?|[A-Z]|[IVX]{1,5}|\d{1,2})\b", text[m.end():m.end() + 14]):
            out.add((kind, more[1].upper()))
    return out
