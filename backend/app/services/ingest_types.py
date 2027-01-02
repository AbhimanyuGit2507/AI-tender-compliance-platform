"""What the steps of reading a tender file hand to each other: pages, facts, and the messages shown when a read fails."""
from __future__ import annotations

import re
from dataclasses import dataclass, field


# ── Intermediate Representation ─────────────────────────────────────

@dataclass
class PageIR:
    """Canonical representation of a single parsed page."""
    page_number: int
    text: str
    char_count: int
    tables: list[dict] = field(default_factory=list)   # extracted table cells
    images: list[dict] = field(default_factory=list)   # image metadata
    extraction_method: str = "pymupdf"                  # "pymupdf" | "gemini_ocr"
    bboxes: list[dict] = field(default_factory=list)   # word-level bounding boxes
    needs_ocr: bool = False                             # a picture of text: unreadable until OCR replaces it


@dataclass
class TenderFacts:
    """Structured facts extracted from the NIT/high-signal pages."""
    title: str = ""
    authority: str = ""
    reference_no: str = ""
    location: str | None = None
    tender_category: str | None = None
    closing_at: str | None = None
    publish_date: str | None = None
    pre_bid_meeting_date: str | None = None
    bid_opening_date: str | None = None  # technical bids
    estimated_value_inr: float | None = None
    emd_inr: float | None = None
    tender_fee_inr: float | None = None
    tender_fee_display: str | None = None
    pbg_percent: float | None = None
    contract_period_years: float | None = None
    bid_validity_days: int | None = None
    defect_liability_months: int | None = None
    evaluation_type: str | None = None
    red_flag_count: int = 0
    summary: str = ""
    detailed_scope: str = ""
    key_documents_required: list[str] = field(default_factory=list)
    red_flags: list[str] = field(default_factory=list)
    raw_requirements: list[dict] = field(default_factory=list)
    # {fact: {page_number, clause_ref, source_snippet}}; verified against page text before it is stored
    citations: dict = field(default_factory=dict)
    # Facts the AI stated that are written nowhere in the document; their values were discarded
    unverified_facts: list[str] = field(default_factory=list)
    fact_notes: dict[str, str] = field(default_factory=dict)  # "emd" | "closing_at" ... -> what the reader must check
    # True when AI extraction failed; requirements were NOT extracted (never invented)
    extraction_failed: bool = False
    stated: dict[str, str] = field(default_factory=dict)  # the notice's own words where a fact does not fit its column (second_look)
    looked: int = 0  # the version of second_look that went through every page for what was blank


NO_READABLE_TEXT_MSG = "It looks like a scanned copy, so there is no text to read. Upload the PDF or Word file downloaded from the tender portal."
PDF_LOCKED_MSG = "This PDF is locked with a password. Save a copy without the password and upload that."
PDF_DAMAGED_MSG = "This PDF is damaged and can't be opened. Download it again from the tender portal and upload the new copy."
CORRIGENDUM_PENDING_MSG = "We are looking for what this corrigendum changes."  # also marks the file until that is done
BOQ_EMPTY_MSG = "No bill of quantities was found in this file. Check that it is the BOQ sheet from the tender portal."
# Only these categories describe the tender itself; BOQ/corrigendum/annexure files are never
# run through the "is this a tender?" classifier (it would mark the whole tender invalid).
BOQ_SHORT_MSG = "Items were read from pages 1 to {read} of {total} only, so the total is short. Upload the remaining pages, or the Excel file, as another BOQ."
PRIMARY_DOC_CATEGORIES = ("nit", "tender", "technical", "financial")
BOQ_NAME = re.compile(r"boq|bill", re.I)

AI_UNAVAILABLE_MSG = "AI service unavailable while analysing this document. Your credits were refunded; please retry later."
AI_BUSY_MSG = ("Our AI service has reached its limit for the moment, so this tender could not be read. "
               "Your credits were refunded. Press Read again in a while: we continue from where it stopped.")
AI_INCOMPLETE_MSG = ("The AI could not read this document completely, so nothing was saved. "
                     "Your credits were refunded; please retry later.")


class IngestionUserError(Exception):
    """A failure whose message is safe and useful to show to the user."""
