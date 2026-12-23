"""
BidKaro — Document Classification & Ingestion Triage Service
Keeps personal IDs and company papers (Aadhaar, PAN, GST certificates, resumes) out of the tender pipeline and
routes them to the Company Vault.

Every NIT asks for a PAN, a GST number or a licence, so a mention proves nothing. Tender evidence is weighed first;
only a short document that really is an ID card, or a certificate with no tender evidence, is refused.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional


@dataclass
class DocumentClassification:
    is_tender: bool
    doc_type: str                     # "tender_nit" | "tender_corrigendum" | "tender_boq" | "identity_aadhaar" | "identity_pan" | "company_statutory" | "invalid_other"
    human_readable_type: str         # e.g. "Personal Identity Document (Aadhaar Card)"
    issuing_entity: str              # e.g. "Unique Identification Authority of India (UIDAI)"
    identified_subject: Optional[str] # e.g. "Abhimanyu Negi"
    reason: str
    suggested_action: str            # "transfer_to_vault" | "upload_tender" | "none"


SAMPLE_CHARS = 30_000
ID_CARD_MAX_WORDS = 400  # an e-Aadhaar letter with its printed instructions; a PAN card is about 30 words


def _rx(*patterns: str) -> list[re.Pattern]:
    return [re.compile(p, re.IGNORECASE) for p in patterns]


AADHAAR_PATTERNS = _rx(
    r"unique\s*identification\s*authority\s*of\s*india|भारतीय\s*विशिष्ट\s*पहचान", r"uidai", r"(?:mera|मेरा)\s*(?:aadhaar|आधार)",
    r"aadhaa?r\s*(?:number|no\b)", r"enrolment\s*no|नामांकन\s*क्रम", r"vid\s*:\s*\d{4}\s*\d{4}\s*\d{4}\s*\d{4}",
    r"(?<!\d)\d{4}\s+\d{4}\s+\d{4}(?!\d)",
)
PAN_PATTERNS = _rx(
    r"income\s*tax\s*department|आयकर\s*विभाग", r"permanent\s*account\s*number|स्थायी\s*लेखा",
    r"govt\.\s*of\s*india\s*income\s*tax", r"(?-i:\b[A-Z]{5}[0-9]{4}[A-Z]\b)",
)
OTHER_ID_PATTERNS = _rx(
    r"republic\s*of\s*india", r"\bpassport\b", r"election\s*commission\s*of\s*india", r"elector'?s?\s*photo\s*identity",
    r"driving\s*licen[sc]e", r"date\s*of\s*birth|\bdob\b", r"\b(?:son|daughter|wife)\s*of\b|\b[sdw]/o\b", r"valid\s*(?:till|upto|up\s*to)",
    r"transport\s*department",
)
OTHER_ID_TITLES = _rx(r"republic\s*of\s*india\s*passport|passport\s*no", r"election\s*commission\s*of\s*india",
                      r"elector'?s?\s*photo\s*identity", r"driving\s*licen[sc]e")
COMPANY_STATUTORY_PATTERNS = _rx(
    r"goods\s*and\s*services\s*tax", r"form\s*gst\s*reg-?\s*06", r"certificate\s*of\s*incorporation",
    r"ministry\s*of\s*corporate\s*affairs", r"udyam\s*registration", r"memorandum\s*of\s*association",
    r"articles\s*of\s*association",
)

# One of these names the document itself.
TENDER_TITLE_PATTERNS = _rx(
    r"notice\s*(?:for\s*)?inviting\s*(?:e-?\s*)?(?:tender|bid|quotation|offer)", r"\b(?:e-?\s*)?tender\s*(?:notice|document|enquiry|schedule)\b",
    r"\binvitation\s*(?:for|to)\s*(?:e-?\s*)?(?:bid|tender)", r"\bbid\s*(?:number|document)\b", r"\bgem/20\d\d/",
    r"request\s*for\s*(?:proposal|quotation|qualification|bids?)", r"expression\s*of\s*interest", r"standard\s*bidding\s*document",
    r"\bnit\s*(?:no|ref|reference|details|notice)\b", r"(?:sealed|online|percentage\s*rate|item\s*rate)[^.\n]{0,40}\b(?:tenders?|bids?|quotations?)\b",
    r"निविदा\s*(?:आमंत्रण|आमंत्रित|सूचना|प्रपत्र|प्रारूप)", r"(?:ई|ऑनलाइन|ऑन\s*लाइन)[-\s]*निविदा", r"निविदाएं|निविदाएँ|निविदायें|निविदाऐं",
    r"निविदा\s*(?:क्रमांक|संख्या)",
)
TENDER_TERM_PATTERNS = _rx(
    r"\brfp\b|\brfq\b", r"earnest\s*money|\bemd\b|bid\s*security|बयाना|धरोहर\s*राशि|अमानत\s*राशि", r"schedule\s*of\s*quantities|bill\s*of\s*quantit|\bboq\b",
    r"pre-?\s*qualification", r"eligibility\s*criteria|पात्रता", r"name\s*of\s*(?:the\s*)?work|कार्य\s*का\s*नाम",
    r"estimated\s*(?:cost|value|amount|contract)|अनुमानित\s*(?:लागत|राशि|मूल्य)|प्राक्कलित",
    r"\bbids?\s*(?:submission|validity|capacity|opening|due|end)", r"defects?\s*liability", r"liquidated\s*damages",
    r"performance\s*(?:bank\s*)?(?:guarantee|security)|\bpbg\b|निष्पादन\s*(?:गारंटी|प्रतिभूति)", r"\b(?:bidder|tenderer)s?\b|निविदाकार|निविदादाता|ठेकेदार",
    r"technical\s*(?:bid|cover)|financial\s*(?:bid|cover)|price\s*bid|तकनीकी\s*निविदा|वित्तीय\s*निविदा",
    r"\btenders?\b|निविदा", r"similar\s*(?:nature|works?)|समान\s*प्रकृति",
)
CORRIGENDUM_TITLE = re.compile(r"\b(?:corrigend(?:um|a)|addend(?:um|a)|amendment)\b(?!\s*(?:if\s*any|will|shall|/|or\b|,))|शुद्धि\s*पत्र|संशोधन\s*(?:सूचना|पत्र)", re.I)
_BOUNDARY = r"(?<![a-z]){}(?![a-z])"


def _hits(patterns: list[re.Pattern], sample: str) -> int:
    return sum(1 for p in patterns if p.search(sample))


def _named(fname: str, *words: str) -> bool:
    return any(re.search(_BOUNDARY.format(w), fname) for w in words)


def tender_evidence(text: str) -> int:
    """How strongly the text reads as a procurement document: a title counts 2, every distinct term 1."""
    return 2 * _hits(TENDER_TITLE_PATTERNS, text) + _hits(TENDER_TERM_PATTERNS, text)


def _aadhaar_name(sample: str) -> str | None:
    m = re.search(r"To\s+(.+?)(?:\s+C/O|\s+S/O|\s+D/O|\s+W/O|\n)", sample)
    parts = re.findall(r"[A-Za-z]+", m.group(1)) if m else []
    if parts:
        return " ".join(parts)
    m = re.search(r"\b([A-Z][a-z]+\s+[A-Z][a-z]+)\b", sample)
    return m.group(1) if m and "Unique" not in m.group(1) and "India" not in m.group(1) else None


def classify_document(text: str, filename: str = "") -> DocumentClassification:
    """
    Classify an uploaded document to ensure only legitimate procurement / tender
    documents enter the tender compliance pipeline.
    """
    sample = text[:SAMPLE_CHARS].strip()
    fname = filename.lower()
    words = len(sample.split())
    evidence = tender_evidence(sample)

    # ── 1. Personal ID: short, looks like the card, and shows (almost) no tender evidence ──
    if words <= ID_CARD_MAX_WORDS and evidence < 2:
        aadhaar = _hits(AADHAAR_PATTERNS, sample)
        if aadhaar >= 2 or (aadhaar and _named(fname, "aadhaar", "aadhar", "adhar")):
            return DocumentClassification(
                is_tender=False,
                doc_type="identity_aadhaar",
                human_readable_type="Personal Identity Document (Aadhaar Card)",
                issuing_entity="Unique Identification Authority of India (UIDAI)",
                identified_subject=_aadhaar_name(sample) or "Authorized Signatory",
                reason="Uploaded file is an Indian Resident Identity Document (Aadhaar Card), not an official Notice Inviting Tender (NIT), RFP, or Bid Document.",
                suggested_action="transfer_to_vault",
            )
        pan = _hits(PAN_PATTERNS, sample)
        if pan >= 2 or (pan and _named(fname, "pan")):
            number = re.search(r"\b([A-Z]{5}[0-9]{4}[A-Z])\b", sample)
            return DocumentClassification(
                is_tender=False,
                doc_type="identity_pan",
                human_readable_type="Statutory Tax Document (PAN Card)",
                issuing_entity="Income Tax Department, Government of India",
                identified_subject=number.group(1) if number else None,
                reason="Uploaded file is a Permanent Account Number (PAN) Card, not a Notice Inviting Tender (NIT).",
                suggested_action="transfer_to_vault",
            )
        if _hits(OTHER_ID_TITLES, sample) and (_hits(OTHER_ID_PATTERNS, sample) >= 2
                                              or _named(fname, "passport", "voter", "licence", "license")):
            return DocumentClassification(
                is_tender=False,
                doc_type="identity_other",
                human_readable_type="Personal Identity Document (Passport / Voter ID / Licence)",
                issuing_entity="Government of India",
                identified_subject=None,
                reason="Uploaded file is a personal identification document, not a Notice Inviting Tender (NIT).",
                suggested_action="transfer_to_vault",
            )

    # ── 2. Company statutory documents (GST, MoA, Udyam) with no tender evidence ──
    if evidence < 2 and _hits(COMPANY_STATUTORY_PATTERNS, sample) >= 2:
        return DocumentClassification(
            is_tender=False,
            doc_type="company_statutory",
            human_readable_type="Company Statutory / Registration Certificate",
            issuing_entity="Government Authority / Registrar of Companies",
            identified_subject=None,
            reason="Uploaded file is a company statutory registration document (GST/MoA/Udyam), which belongs in your Company Vault.",
            suggested_action="transfer_to_vault",
        )

    # ── 3. Corrigendum / addendum: named so in the heading or the file name ──
    if _named(fname, "corrigendum", "addendum", "amendment") or CORRIGENDUM_TITLE.search(sample[:600]):
        return DocumentClassification(
            is_tender=True,
            doc_type="tender_corrigendum",
            human_readable_type="Tender Corrigendum / Amendment",
            issuing_entity="Procurement Authority",
            identified_subject=None,
            reason="Document is a tender amendment / corrigendum.",
            suggested_action="none",
        )

    # ── 4. Tender NIT / RFP ──
    if evidence >= 2 or _named(fname, "nit", "tender", "rfp", "rfq", "निविदा"):
        return DocumentClassification(
            is_tender=True,
            doc_type="tender_nit",
            human_readable_type="Notice Inviting Tender (NIT) / RFP",
            issuing_entity="Procurement Authority",
            identified_subject=None,
            reason="Legitimate procurement document containing tender clauses and qualification criteria.",
            suggested_action="none",
        )

    # ── 5. Nothing that says tender ──
    if words < 40:
        return DocumentClassification(
            is_tender=False,
            doc_type="invalid_empty",
            human_readable_type="Empty or Low-Text Document",
            issuing_entity="Unknown",
            identified_subject=None,
            reason="Uploaded file contains almost no extractable text. Please upload a clear digital PDF.",
            suggested_action="upload_tender",
        )
    if evidence == 0:
        return DocumentClassification(
            is_tender=False,
            doc_type="invalid_other",
            human_readable_type="Non-Procurement Document",
            issuing_entity="Unknown",
            identified_subject=None,
            reason="Document contains no tender, RFP, or procurement clauses. Notice Inviting Tender (NIT) analysis cannot be performed.",
            suggested_action="upload_tender",
        )
    return DocumentClassification(  # weak but real signals: read it rather than refuse a tender
        is_tender=True,
        doc_type="tender_nit",
        human_readable_type="Tender Document",
        issuing_entity="Procurement Authority",
        identified_subject=None,
        reason="Standard tender document.",
        suggested_action="none",
    )
