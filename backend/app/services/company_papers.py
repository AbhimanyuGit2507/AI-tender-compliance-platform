"""
Company papers: the text of a file, what kind of paper it is, and the details waiting to be confirmed.

Scans and photos are read from their picture, on this server first and by the vision model when that is not clear. This can
take a minute on a small server, so it runs as a job: the paper shows as "processing" until its details are ready.
"""
from __future__ import annotations

import asyncio
import io
import json
import re
import uuid
from datetime import datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CompanyDocument
from app.services import company_facts, document_classifier, page_reader
from app.services.company_profile import PENDING
from app.services.llm_router import LLMTier, get_llm_router, with_less_text
from app.services.office_files import open_docx
from app.services.storage import get_storage_backend

logger = structlog.get_logger(__name__)

AUTO = "auto"                 # the user did not say what the paper is
IMAGES = ("png", "jpg", "jpeg", "webp")
PDF_PAGES, PICTURE_PAGES = 15, 4
READABLE = 30                 # letters; fewer say nothing
_ASK_VISION = "Extract all text, registration numbers (GSTIN/PAN/Udyam), rupee amounts, dates, and company details from this document."


def extension(filename: str | None) -> str:
    name = (filename or "").lower()
    return name.rsplit(".", 1)[-1] if "." in name else ""


# ── The text of a file ───────────────────────────────────────────────

def plain_text(content: bytes, filename: str) -> str:
    """The text a PDF, Word or text file holds; empty for a scan, a picture or a file that cannot be opened."""
    ext = extension(filename)
    if ext == "pdf" or content[:4] == b"%PDF":
        import pymupdf
        try:
            with pymupdf.open(stream=content, filetype="pdf") as doc:
                return "\n".join(page.get_text("text") for page in list(doc)[:PDF_PAGES]).replace("\x00", "")
        except Exception:
            return ""
    if ext == "docx":
        try:
            doc = open_docx(content)
            cells = [" | ".join(c.text.strip() for c in row.cells) for table in doc.tables for row in table.rows]
            return "\n".join(t for t in [*(p.text for p in doc.paragraphs), *cells] if t.strip()).replace("\x00", "")
        except Exception:
            return ""
    if ext in IMAGES or content[:4] == b"PK\x03\x04" or b"\x00" in content[:2000]:
        return ""
    return content[:50000].decode("utf-8", errors="ignore")


def is_readable(text: str | None) -> bool:
    return len((text or "").strip()) > READABLE


def _pictures(content: bytes) -> list[bytes]:
    if content[:4] == b"%PDF":
        import pymupdf
        with pymupdf.open(stream=content, filetype="pdf") as doc:
            return [page_reader.picture(page) for page in list(doc)[:PICTURE_PAGES]]
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(content))).convert("L")  # phones store the turn beside the picture
    im.thumbnail((3000, 3000))
    out = io.BytesIO()
    im.save(out, "PNG")
    return [out.getvalue()]


def has_picture(content: bytes) -> bool:
    try:
        return bool(_pictures(content))
    except Exception:
        return False


async def _read_picture(png: bytes, tenant_id: uuid.UUID) -> str:
    here = await page_reader.read_plain(png)
    if here is not None and here.clear:
        return here.text
    try:
        seen = await asyncio.wait_for(get_llm_router().ocr_page(png, prompt=_ASK_VISION, tenant_id=tenant_id), timeout=90)
    except Exception as exc:
        logger.warning("company_paper_vision_failed", error=str(exc)[:200])
        seen = ""
    return seen if is_readable(seen) else (here.text if here is not None else "")


async def picture_text(content: bytes, tenant_id: uuid.UUID) -> str:
    try:
        pages = await asyncio.to_thread(_pictures, content)
    except Exception as exc:
        logger.warning("company_paper_not_opened", error=str(exc)[:200])
        return ""
    return "\n".join([await _read_picture(p, tenant_id) for p in pages]).replace("\x00", "")


# ── What kind of paper it is ─────────────────────────────────────────

CATEGORY = {
    "incorporation_cert": "registration_identity", "pan_card": "registration_identity", "gst_cert": "registration_identity",
    "msme_udyam": "registration_identity", "audited_balance_sheet": "financial", "ca_turnover_cert": "financial",
    "net_worth_cert": "financial", "solvency_cert": "financial", "work_order": "work_experience", "completion_cert": "work_experience",
    "similar_work_summary": "work_experience", "iso_cert": "certifications_licenses", "contractor_license": "certifications_licenses",
    "epf_esic": "certifications_licenses", "custom": "other",
}
# What a paper calls itself, the most telling first. Only its beginning is looked at: a work order mentions a GSTIN and a PAN too.
_KINDS = [(kind, re.compile(rx, re.I)) for kind, rx in (
    ("gst_cert", r"form\s*gst\s*reg|gst\s*registration\s*certificate|goods\s*and\s*services\s*tax.{0,80}registration"),
    ("msme_udyam", r"udyam\s*registration|udyog\s*aadhaar"),
    ("completion_cert", r"(?:completion|performance|experience|work\s*done)\s*certificate|certificate\s*(?:of|for)\s*(?:work\s*)?(?:completion|performance|experience)"
                        r"|काम\s*पूर्ण|(?:कार्य\s*)?(?:पूर्णता|समापन|अनुभव)\s*प्रमाण|પૂર્ણતા\s*પ્રમાણ"),
    ("solvency_cert", r"solvency\s*certificate|certificate\s*of\s*solvency|treated\s*as\s*good\s*for\s*any\s*engagement"),
    ("net_worth_cert", r"net\s*worth\s*certificate|certificate\s*(?:of|for)\s*net\s*worth"),
    ("ca_turnover_cert", r"turnover\s*certificate|certificate\s*(?:of|for)\s*(?:annual\s*)?turnover|certify\s*that.{0,200}turnover"),
    ("audited_balance_sheet", r"balance\s*sheet|profit\s*(?:and|&)\s*loss|independent\s*auditor|income\s*tax\s*return|indian\s*income\s*tax|itr-?\s*[v\d]\b"),
    ("work_order", r"work\s*order|letter\s*of\s*(?:award|acceptance|intent)|कार्यादेश|कार्यारंभ\s*आदेश|વર્ક\s*ઓર્ડર"),
    ("similar_work_summary", r"works?\s*in\s*hand|on-?\s*going\s*works?|existing\s*commitments"),
    ("iso_cert", r"\biso\s*(?:/iec\s*)?\d{4,5}"),
    ("contractor_license", r"contractor.{0,40}(?:registration|enlist|licen[sc]e|class)|(?:registration|enlist\w*|licen[sc]e)\s*(?:as|of)\s*(?:a\s*)?contractor"
                           r"|electrical\s*contractor|नोंदणी\s*प्रमाण|पंजीयन\s*प्रमाण"),
    ("epf_esic", r"employees.{0,3}\s*provident\s*fund|employees.{0,3}\s*state\s*insurance|\bepfo\b|\besic\b|labour\s*licen[sc]e|contract\s*labour"),
    ("incorporation_cert", r"certificate\s*of\s*incorporation|partnership\s*deed|deed\s*of\s*partnership|memorandum\s*of\s*association|registrar\s*of\s*(?:companies|firms)"),
    ("pan_card", r"permanent\s*account\s*number|income\s*tax\s*department|आयकर\s*विभाग"),
)]
_KIND_ANSWER = ('\nAlso return "paper_kind": the kind of paper, one of ' + ", ".join(k for k in CATEGORY if k != "custom")
                + ', or "tender" when it is a notice asking for bids, or null when none fits.')


def kind_of(text: str, filename: str = "") -> str | None:
    """The kind of paper: the first title in it, else what the file is called."""
    head = re.sub(r"\s+", " ", text[:1500])
    found = [(m.start(), i, kind) for i, (kind, rx) in enumerate(_KINDS) if (m := rx.search(head))]
    if found:
        # A letterhead ("Income Tax Department") comes before the title, so an early title wins only among equals.
        return min(found, key=lambda f: (f[1] if f[2] in ("gst_cert", "msme_udyam", "completion_cert") else 5, f[0]))[2]
    name = re.sub(r"[\W_]+", " ", filename)
    return next((kind for kind, rx in _KINDS if rx.search(name)), None)


# ── Reading ──────────────────────────────────────────────────────────

async def ask_model(text: str, doc_type: str, tenant_id: uuid.UUID) -> dict[str, Any]:
    """The model's reading of a company document. Its values are checked against the text before they are proposed."""
    known = "kind not known" if doc_type == AUTO else doc_type.replace("_", " ")

    def prompt(share: float) -> str:
        return company_facts.DOC_PROMPT.format(doc_type=known, text=text[:int(len(text) * share)]) + (_KIND_ANSWER if doc_type == AUTO else "")

    resp = await with_less_text(lambda share: get_llm_router().complete(
        tier=LLMTier.FAST_TEXT, messages=[{"role": "user", "content": prompt(share)}],
        tenant_id=tenant_id, operation_type="company_doc_extraction", max_tokens=1500, temperature=0.0))
    raw = (resp.content or "").strip()
    parsed = json.loads(raw[raw.find("{"):raw.rfind("}") + 1])
    return parsed if isinstance(parsed, dict) else {}


async def take_in(db: AsyncSession, doc: CompanyDocument, text: str) -> int:
    """Read `text` into `doc` (added to the session, not committed). Returns how many details wait for a yes."""
    auto = doc.doc_type == AUTO
    text = (text or "").replace("\x00", "")
    doc.extracted_text, doc.extracted_facts_jsonb = text[:20000], {}
    if not is_readable(text):
        if auto:
            _set_kind(doc, kind_of("", doc.filename))
        doc.analysis_status, doc.analysis_summary = "failed", "Stored. We could not read the text in this file."
        await db.flush()
        return 0
    kind = kind_of(text, doc.filename) if auto else doc.doc_type
    if auto and kind is None and document_classifier.tender_evidence(text[:document_classifier.SAMPLE_CHARS]) >= 2:
        return await _not_a_paper(db, doc)
    found = company_facts.read_plain(text, kind or "custom")
    summary = "Stored and read."
    try:
        parsed = await ask_model(text[:10000], kind or doc.doc_type, doc.tenant_id)
        said = parsed.pop("paper_kind", None)
        if auto and kind is None:
            if said == "tender":
                return await _not_a_paper(db, doc)
            kind = said if said in CATEGORY else None
        found.update({k: v for k, v in parsed.items() if v not in (None, "", [])})
        summary = str(parsed.get("summary") or summary)[:1000]
    except Exception as exc:
        logger.warning("company_doc_llm_failed", error=str(exc)[:200])
    if auto:
        _set_kind(doc, kind)
    doc.extracted_facts_jsonb, doc.analysis_status, doc.analysis_summary = found, "analyzed", summary
    if expiry := company_facts.grounded_day(found.get("valid_until"), text):
        doc.expiry_date = datetime.combine(expiry, datetime.min.time())
    await db.flush()
    items = company_facts.proposals(found, text, category=doc.category, doc_type=doc.doc_type)
    # A paper we sorted ourselves may be a client's, so even its GSTIN is asked first.
    queued = await company_facts.save_proposals(db, doc.tenant_id, items, doc=doc, filename=doc.filename,
                                                source_type="document_ai_extracted", ask_all=auto)
    return sum(f.fact_category == PENDING for f in queued)


async def ask_again(db: AsyncSession, tenant_id: uuid.UUID, targets: list[dict[str, Any]]) -> None:
    """Details whose paper was removed, looked for in what the company's other papers said. Not committed."""
    docs = (await db.execute(select(CompanyDocument).where(CompanyDocument.tenant_id == tenant_id, CompanyDocument.analysis_status == "analyzed")
                             .order_by(CompanyDocument.created_at.desc()))).scalars().all()
    for doc in docs:
        found = company_facts.proposals(doc.extracted_facts_jsonb or {}, doc.extracted_text or "", category=doc.category, doc_type=doc.doc_type)
        await company_facts.save_proposals(db, tenant_id, company_facts.among(found, targets), doc=doc, filename=doc.filename,
                                           source_type="document_ai_extracted", ask_all=True)


def _set_kind(doc: CompanyDocument, kind: str | None) -> None:
    doc.doc_type = kind or "custom"
    doc.category = CATEGORY[doc.doc_type]


async def _not_a_paper(db: AsyncSession, doc: CompanyDocument) -> int:
    _set_kind(doc, None)
    doc.analysis_status, doc.analysis_summary = "tender", "This looks like a tender notice, not a paper of your company."
    await db.flush()
    return 0


# ── The job ──────────────────────────────────────────────────────────

async def run(payload: dict[str, Any]) -> None:
    from app.services.jobs import _session
    doc_id, auto = uuid.UUID(payload["doc_id"]), bool(payload.get("auto"))
    async with _session() as db:
        doc = await db.get(CompanyDocument, doc_id)
        if doc is None or doc.analysis_status != "processing":
            return
        key, name, tenant_id = doc.storage_key, doc.filename, doc.tenant_id
    content = await get_storage_backend().get(key)
    text = await asyncio.to_thread(plain_text, content, name)
    if not is_readable(text):
        text = await picture_text(content, tenant_id)
    async with _session() as db:
        doc = (await db.execute(select(CompanyDocument).where(CompanyDocument.id == doc_id))).scalar_one_or_none()
        if doc is None or doc.analysis_status != "processing":
            return  # deleted while it was being read
        if auto:
            doc.doc_type = AUTO
        await take_in(db, doc, text)
        await db.commit()


async def fail(payload: dict[str, Any]) -> None:
    from app.services.jobs import _session
    async with _session() as db:
        doc = await db.get(CompanyDocument, uuid.UUID(payload["doc_id"]))
        if doc is not None and doc.analysis_status == "processing":
            if payload.get("auto"):
                _set_kind(doc, kind_of("", doc.filename))
            doc.analysis_status, doc.analysis_summary = "failed", "Stored. We could not read the text in this file."
            await db.commit()
