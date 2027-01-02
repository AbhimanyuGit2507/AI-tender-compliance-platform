"""
BidKaro — Document Ingestion Service (Phase 1: PDF/DOCX/XLSX)
Implements the complete pipeline:
  1. SHA-256 global cache check (complete reads made by the same prompts only)
  2. Page text of every page (PyMuPDF, Word with tables, OCR for scanned pages)
  3. Is this a tender? (after OCR, so a scanned notice counts)
  4. LLM extraction: header facts from the key pages, requirements from ALL pages in batches
  5. Every fact checked against the pages; rules fill what the AI missed
  6. Clause-aware chunks, embeddings and full-text index
  7. XLSX BOQ parsing
"""
from __future__ import annotations

import asyncio
import gc
import hashlib
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.services.boq_parse import BoqSheet, may_start_schedule, parse_schedule, parse_workbook, schedule_rows
from app.services.citations import RELOCATED, VERIFIED, PageIndex, verify, verify_fact_citations
from app.models import KnowledgeChunk, ParsedArtifact, Tender, TenderDocument
from app.services.document_classifier import classify_document
from app.services.embeddings import get_embedding_service
from app.services.layout_model import tables_model
from app.services.lexical_sieve import sieve_pages
from app.services.money_parse import format_inr
from app.services.dates_parse import find_dates
from app.services.nit_facts import find_facts, pages_worth_tables
from app.services.extraction.schemas import ExtractionSchemaError
from app.services import clause_choice, language_pages, language_read, progress, second_look, tender_language
from app.services.jobs import JobYield, let_others_first
from app.services.progress import Progress
from app.services.llm_router import LLMRequestTooLargeError, LLMResponse, LLMTier, LLMTruncatedError, LLMUnavailableError, get_llm_router, without_model
from app.services.ingest_facts import FactReading, asks_something
from app.services.ingest_language import LanguageChoice
from app.services.ingest_outcome import detect_pending_corrigenda, fail_tender_and_refund, _notice_to_come, _notify_tender_ready_safe
from app.services.ingest_pages import (
    PageReading, apply_external_pages, clean_text, load_external_pages, page_needs_ocr, read_coverage, sha256_file, sniff_format,
)
from app.services.ingest_prompts import _COMPACT
from app.services.ingest_resume import ReadProgress
from app.services.ingest_store import ReadStorage, hold_tender, _is_primary_doc
from app.services.ingest_types import (
    AI_BUSY_MSG, AI_INCOMPLETE_MSG, AI_UNAVAILABLE_MSG, BOQ_EMPTY_MSG, BOQ_NAME, BOQ_SHORT_MSG, CORRIGENDUM_PENDING_MSG, IngestionUserError,
    NO_READABLE_TEXT_MSG, PageIR, PDF_DAMAGED_MSG, PDF_LOCKED_MSG, PRIMARY_DOC_CATEGORIES, TenderFacts,
)
# Kept here for the modules and tests that import them from this one.
from app.services.ingest_facts import dedupe_requirements, drop_borrowed_security, split_text  # noqa: F401
from app.services.ingest_outcome import analysis_succeeded, _run_corrigendum_detection  # noqa: F401
from app.services.ingest_pages import EXTERNAL_PAGES_SUFFIX  # noqa: F401
from app.services.ingest_prompts import build_header_prompt, build_requirements_prompt, reader_version  # noqa: F401
from app.services.ingest_resume import checkpoint_key  # noqa: F401
from app.services.ingest_store import normalize_emd_to_inr, normalize_tender_value_to_inr, _primary_doc_id, procurement_kind  # noqa: F401


logger = structlog.get_logger(__name__)

TABLE_SECONDS = 180        # looking for tables in one notice; the text is read either way
BOQ_TABLE_SECONDS = 600    # a bill of quantities is nothing but tables
MAX_DRAWN_LINES = 5_000    # lines on one page


def _says_nothing(raw: str) -> bool:
    """An answer without a single fact or clause: {} or {"raw_requirements": []}."""
    data = IngestionEngine._repair_and_parse_json(raw or "")
    return isinstance(data, dict) and not any(v not in (None, "", [], {}) for v in data.values())


async def look_again(db: AsyncSession, tender: Tender) -> list[str]:
    """
    Look for the facts a tender still lacks on every page of its notice (services/second_look.py), for a tender read before
    that existed or while the AI was busy. Fills only what is blank, asks the AI at most once, and costs the user nothing.
    """
    doc = (await db.execute(
        select(TenderDocument).where(TenderDocument.tender_id == tender.id, TenderDocument.processing_status == "done",
                                     TenderDocument.doc_category.in_(PRIMARY_DOC_CATEGORIES))
        .order_by((TenderDocument.doc_category == "nit").desc(), TenderDocument.created_at).limit(1))).scalar_one_or_none()
    if doc is None:
        return []
    artifact = await db.get(ParsedArtifact, doc.file_sha256) if doc.file_sha256 else None
    if artifact is not None and artifact.document_ir_jsonb:
        pages = [p.get("text") or "" for p in artifact.document_ir_jsonb]
    else:  # a read that was not complete is kept as its passages only
        rows = (await db.execute(select(KnowledgeChunk.page_number, KnowledgeChunk.content).where(
            KnowledgeChunk.tender_id == tender.id, KnowledgeChunk.doc_id == doc.id).order_by(KnowledgeChunk.chunk_index))).all()
        by_page: dict[int, list[str]] = {}
        for n, content in rows:
            by_page.setdefault(n or 1, []).append(content)
        pages = ["\n".join(by_page.get(n, [])) for n in range(1, max(by_page, default=0) + 1)]
    if not pages:
        return []

    summary = dict(tender.summary_jsonb or {})
    columns = {c.name for c in Tender.__table__.columns}
    known = {w.key: getattr(tender, w.key) if w.key in columns else summary.get(w.key) for w in second_look.WANTED}
    facts = TenderFacts(title=tender.title or "", fact_notes=dict(summary.get("fact_notes") or {}), stated=dict(summary.get("stated") or {}))
    for k, v in known.items():
        if v not in (None, ""):
            setattr(facts, k, v.isoformat() if isinstance(v, datetime) else v)
    engine = IngestionEngine(db)
    lang = tender_language.state_of(tender)
    engine.language = lang.get("read_as") if lang.get("support") else None
    await engine._look_again(facts, pages, tender.tenant_id, tender.id)
    if not facts.looked:
        raise LLMUnavailableError("second look")
    if not engine.language:
        engine.reconcile_facts(facts, pages)

    await hold_tender(db, tender)
    summary = dict(tender.summary_jsonb or {})
    known = {w.key: getattr(tender, w.key) if w.key in columns else summary.get(w.key) for w in second_look.WANTED}
    amended = set(summary.get("corrigendum_values") or {})
    new_cites = verify_fact_citations(facts.citations, PageIndex(pages))
    cites, filled = dict(summary.get("citations") or {}), []
    for w in second_look.WANTED:
        value, said = getattr(facts, w.key), facts.stated.get(w.key)
        if known[w.key] not in (None, "") or w.key in amended or (value in (None, "") and not said):
            continue
        if value not in (None, ""):
            if w.key == "closing_at":
                value = datetime.fromisoformat(value).replace(tzinfo=None)
            if w.key in columns:
                setattr(tender, w.key, value)
            else:
                summary[w.key] = value
        if w.cite in new_cites:
            cites[w.cite] = new_cites[w.cite]
        filled.append(w.key)
    summary |= {"stated": facts.stated or None, "looked": facts.looked, "citations": cites or None,
                "fact_notes": {**facts.fact_notes, **(summary.get("fact_notes") or {})}}
    tender.summary_jsonb = summary
    await db.flush()
    logger.info("tender_looked_again", tender_id=str(tender.id), filled=filled)
    return filled


# ── Main Ingestion Engine ────────────────────────────────────────────

class IngestionEngine(PageReading, LanguageChoice, FactReading, ReadStorage, ReadProgress):
    """
    Called by Celery worker-fast after upload. Fully async except PyMuPDF
    page extraction which runs in a thread pool.
    """

    BATCH_CHARS = 40_000       # page text per requirements call (about 10,000 tokens, 12-20 pages)
    BATCH_OVERLAP_CHARS = 700  # end of the previous batch repeated, so a clause cut by a page break is still whole
    BATCH_CONCURRENCY = 3
    MAX_BATCHES = 40           # about 1.6 million characters; beyond it the least relevant pages are left out and listed
    MAX_SMALL_BATCHES = 24     # on an AI account with a small per-minute limit, so one long file ends within minutes
    HEADER_BATCHES = 3         # the same account: the pages most likely to state dates and amounts
    MAX_EMBEDDED_CHUNKS = 600  # the rest stay searchable by words (embedding is slow on a small server)

    progress: Progress | None = None       # set by the caller that shows it to the user
    _asked: dict[str, tuple[str, str]] | None = None  # answer -> (the question, the model that wrote it)
    _answers: dict[str, list] | None = None  # AI answers of this file so far; a retry does not ask for them again
    _answers_for: str | None = None
    language: str | None = None            # set when this file is read in an Indian language; None = the ordinary read

    def __init__(self, db: AsyncSession):
        self.db = db
        self.last_text = ""  # full text of the last ingested PDF/DOCX (used for corrigendum detection)
        self._views: dict[tuple[str, str], str] = {}  # pages with their tender words in English, by language
        self.settings = get_settings()
        self.llm = get_llm_router()
        self.embedder = get_embedding_service()

    # ── Entry point ──────────────────────────────────────────────────

    async def ingest_document(
        self,
        *,
        tenant_id: uuid.UUID,
        tender_id: uuid.UUID,
        doc_id: uuid.UUID,
        file_content: bytes,
        filename: str,
        doc_category: str,
        is_corrigendum: bool = False,
        on_progress: Any = None,
        external_pages: list[str] | None = None,
        replace_boq: bool = False,
    ) -> dict[str, Any]:
        """
        Full ingestion pipeline for one uploaded document.
        `replace_boq`: the user chose "Replace BOQ", so the lines of every BOQ uploaded before this file go.
        `external_pages`: per-page OCR text from the listing provider; fills scanned pages that have no text.
        Returns a summary dict suitable for the API response.
        Publishes real-time progress callbacks at 10%, 30%, 50%, 75%, 100%.
        """
        def _report(step: str, pct: int, extra: dict | None = None):
            if on_progress:
                try:
                    on_progress(step, pct, extra)
                except Exception as e:
                    logger.warning("progress_callback_failed", error=str(e))

        t_start = time.monotonic()
        _report("Document validation & SHA-256 hash check", 10)
        file_sha256 = sha256_file(file_content)

        logger.info("ingestion_start", doc_id=str(doc_id), sha256=file_sha256,
                    filename=filename, category=doc_category)

        # ── Step 1: Global SHA-256 cache check ──────────────────────
        wants_facts = doc_category in PRIMARY_DOC_CATEGORIES
        tender_row = await self.db.get(Tender, tender_id)
        if tender_row is not None:
            await self.db.refresh(tender_row, ["language_jsonb"])
        self.language, language_known = None, False
        self._views.clear()
        cached = await self._get_cached_read(file_sha256, wants_facts)
        cache_used = cached is not None
        tender_facts: TenderFacts | None = None
        if cached:
            logger.info("cache_hit", sha256=file_sha256)
            page_irs, tender_facts = cached
            _report("Reusing cached document IR & embeddings", 50)
        else:
            # A retry after a transient failure resumes from the page text saved after extraction and OCR.
            page_irs = await self._load_checkpoint(file_sha256)
            # ── Step 2: page text ────────────────────────────────────
            _report("PyMuPDF text & page geometry extraction", 30)
            self._answers, self._answers_for = await self._load_answers(file_sha256), file_sha256
            ext = Path(filename).suffix.lower()
            fmt = sniff_format(file_content, filename)
            zip_kind = self._zip_kind(file_content) if fmt == "zip" else None
            if page_irs is not None:
                logger.info("ingest_resumed_from_checkpoint", doc_id=str(doc_id), pages=len(page_irs))
            elif fmt == "pdf":
                page_irs = await asyncio.to_thread(self._extract_pdf, file_content)
                page_irs = apply_external_pages(page_irs, external_pages)
            elif zip_kind == "docx":
                page_irs = await asyncio.to_thread(self._extract_docx, file_content)
            elif zip_kind == "xlsx" or (fmt == "ole" and ext != ".doc"):
                # BOQ path (xlsx or legacy BIFF .xls): extract + store boq_items, then short-circuit
                boq_count = await self._ingest_boq(
                    file_content, tenant_id, tender_id, doc_id, legacy_xls=(fmt == "ole"), replace=replace_boq
                )
                await self._update_doc_status(doc_id, "done", None if boq_count else BOQ_EMPTY_MSG)
                _report("Analysis ready & readiness score calculation", 100)
                return {"cache_used": False, "boq_items": boq_count}
            else:
                raise IngestionUserError(
                    "Unsupported file format. Upload a PDF, DOCX, XLSX or XLS file"
                    + (" (legacy .doc: save it as .docx or PDF)." if fmt == "ole" else ".")
                )

            # A notice in an Indian language is found before anything is paid for reading its pictures.
            written = await asyncio.to_thread(language_pages.sample, page_irs, file_content, fmt == "pdf")
            chosen_scan = written is None and wants_facts and tender_language.state_of(tender_row).get("support")
            if written is not None or chosen_scan:
                found = written.code if written else await asyncio.to_thread(language_pages.looks_like, file_content, page_irs)
                if chosen_scan and language_pages.same_script(found, tender_language.state_of(tender_row).get("read_as")):
                    found = None  # Hindi and Marathi look alike; the words will tell
                if not await self._settle_language(tender_row, doc_id, found, wants_facts):
                    await self._save_checkpoint(file_sha256, page_irs)
                    return {"waiting": True, "pages": len(page_irs)}
                language_known = True

            if fmt == "pdf" and not self.language:
                # Scanned pages are read first: only then can they be classified, chosen and quoted.
                # After a retry only the pages still unread are tried again.
                scanned = [p.page_number for p in page_irs if p.needs_ocr and p.extraction_method != "ocr_not_tried"]
                if scanned:
                    _report("Reading scanned pages", 40)
                    self._enter("scans", min(len(scanned), self.settings.ocr_max_pages))
                    page_irs = await self._ocr_scanned_pages(
                        page_irs, scanned, file_content, tenant_id=tenant_id, tender_id=tender_id,
                    )
                    self._require_mostly_read(page_irs, scanned)
                await self._save_checkpoint(file_sha256, page_irs)

        is_pdf = sniff_format(file_content, filename) == "pdf"
        if not language_known:  # a scan, readable now; or a file read before
            written = await asyncio.to_thread(language_pages.sample, page_irs, file_content, is_pdf)
            if not await self._settle_language(tender_row, doc_id, written.code if written else None, wants_facts):
                return {"waiting": True, "pages": len(page_irs)}
        if is_pdf and not self.language:
            page_irs = await asyncio.to_thread(language_pages.convert_old_fonts, page_irs, file_content)
        read_key = language_read.artifact_key(file_sha256, self.language)
        if self.language:
            _report("Reading the notice in its language", 40)
            tender_facts = None
            cached = await self._get_cached_read(read_key, wants_facts)
            cache_used = cached is not None
            if cached:
                page_irs, tender_facts = cached
            else:
                self._answers, self._answers_for = await self._load_answers(read_key), read_key
                page_irs = await self._read_in_language(read_key, page_irs, file_content, is_pdf, tenant_id, tender_id)
                written = await asyncio.to_thread(language_pages.sample, page_irs, file_content, False)
                if wants_facts and written and written.code != self.language:  # a scan of another language than the chosen one
                    wanted = self.language
                    if not await self._settle_language(tender_row, doc_id, written.code, wants_facts):
                        return {"waiting": True, "pages": len(page_irs)}
                    if self.language != wanted:
                        raise IngestionUserError("The language of this file could not be settled. Upload it again and choose its language.")

        t_extracted = time.monotonic()
        # Zero-text guard (blank document, or a scan that OCR could not read)
        if sum(len((p.text or "").strip()) for p in page_irs) < 50:
            raise IngestionUserError(NO_READABLE_TEXT_MSG)
        self.last_text = "\n".join(p.text for p in page_irs)

        # ── Step 3: is this a tender at all? ─────────────────────────
        if wants_facts:
            classification = classify_document("\n".join(await self._all_in_english([p.text for p in page_irs[:10]])), filename=filename)
            if not classification.is_tender:
                return await self._reject_document(classification, tenant_id, tender_id, doc_id, filename, page_irs, _report)

        coverage = read_coverage(page_irs)
        page_texts = [p.text for p in page_irs]
        # ── Step 4: LLM extraction ───────────────────────────────────
        if wants_facts and tender_facts is None:
            _report("Lexical Sieve scoring & requirement extraction", 50)
            readable = [(p.page_number, p.text) for p in page_irs if (p.text or "").strip()]
            key_pages, page_scores = sieve_pages(await self._all_in_english(page_texts), top_n=24, always_include_first_n=5)
            scores = {s.page_number: s.score for s in page_scores}
            header_pages = [(n, page_texts[n - 1]) for n in key_pages if page_texts[n - 1].strip()]
            for again in (False, True):
                chosen, left_out = self._fit_budget(readable, scores)
                try:
                    tender_facts = await self._extract_tender_facts(chosen, tenant_id, tender_id, header_pages=header_pages)
                    break
                except LLMRequestTooLargeError:
                    if again or not self._small_limit():
                        raise
                    logger.info("extraction_in_smaller_parts", doc_id=str(doc_id), tokens_per_minute=self._small_limit())
            if left_out:
                coverage["pages_not_analysed"] = left_out
                coverage["pages_read"] -= len(left_out)
            await self._look_again(tender_facts, page_texts, tenant_id, tender_id)
            if self.language:
                await asyncio.to_thread(language_read.settle, tender_facts, page_texts, self.language, language_pages.doubtful_figures(page_irs))
            else:
                await asyncio.to_thread(self.reconcile_facts, tender_facts, page_texts, [[t.get("rows") or [] for t in p.tables] for p in page_irs])
        elif not cached:
            _, page_scores = sieve_pages(page_texts)

        if not cached:
            logger.info("ingest_stage_ms", doc_id=str(doc_id), extract_ms=int((t_extracted - t_start) * 1000),
                        ocr_and_llm_ms=int((time.monotonic() - t_extracted) * 1000), pages=len(page_irs))
            # Only a complete read is reusable. A partial one is stored as a page count, never as content.
            complete = coverage["pages_read"] == coverage["pages_total"] and not (
                tender_facts and (tender_facts.extraction_failed or not tender_facts.title
                                  or (not tender_facts.raw_requirements and asks_something(await self._all_in_english(page_texts)))))
            await self._save_artifact(
                file_sha256=read_key,
                mime_type=self._mime(filename),
                page_irs=page_irs,
                tender_facts=tender_facts,
                page_scores=page_scores,
                complete=complete,
            )

        # ── Step 7: Link artifact to this tenant's tender_document ───
        await self._link_artifact(doc_id, read_key)

        # ── Step 8: Update tender metadata from extracted facts ───────
        page_index = PageIndex(page_texts)
        if tender_facts:
            tender_facts.citations = {k: {**c, "doc_id": str(doc_id)} for k, c in verify_fact_citations(tender_facts.citations, page_index).items()}
        if tender_facts and tender_facts.title:
            await self._update_tender_from_facts(tender_id, tender_facts, doc_category=doc_category, doc_id=doc_id)
        else:  # nothing new to say about the tender: whatever an earlier file established stays
            await self.db.execute(update(Tender).where(Tender.id == tender_id, Tender.status != tender_language.NEEDS_LANGUAGE)
                                  .values(status="ready"))
        await self._record_coverage(tender_id, doc_id, filename, coverage)

        # ── Step 9: Chunk + embed + upsert knowledge_chunks ──────────
        _report("FastEmbed embedding generation & PostgreSQL pgvector insertion", 75)
        t_embed = time.monotonic()
        self._enter("index")
        await self._clear_earlier_attempt(doc_id)
        chunk_count = await self._chunk_and_embed(
            page_irs=page_irs,
            tenant_id=tenant_id,
            tender_id=tender_id,
            doc_id=doc_id,
            is_corrigendum=is_corrigendum,
        )
        logger.info("ingest_stage_ms", doc_id=str(doc_id), embed_and_store_ms=int((time.monotonic() - t_embed) * 1000),
                    chunks=chunk_count)
        if chunk_count == 0:
            raise IngestionUserError(NO_READABLE_TEXT_MSG)
        file_note: str | None = None
        if doc_category == "boq" or (wants_facts and BOQ_NAME.search(filename)):  # a BOQ sent as a PDF or Word file, or inside the notice
            page_tables, pages_total = [p.tables for p in page_irs], len(page_irs)
            if sniff_format(file_content, filename) == "pdf":  # reading the text looked for tables on a few pages only
                page_tables, pages_total = await asyncio.to_thread(self._pdf_tables, file_content)
            tables = [(f"Page {n}", t.get("rows") or []) for n, found in enumerate(page_tables, start=1) for t in found]
            found = await self._store_boq(parse_workbook(tables), tenant_id, tender_id, doc_id, replace=replace_boq)
            if len(page_tables) < pages_total:  # a total that is short must say so
                file_note = BOQ_SHORT_MSG.format(read=len(page_tables), total=pages_total)
            elif doc_category == "boq" and not found:
                file_note = BOQ_EMPTY_MSG
        elif wants_facts:  # many notices print the schedule of quantities on their last pages
            inside = await asyncio.to_thread(self._schedule_inside, file_content if sniff_format(file_content, filename) == "pdf" else None, page_irs)
            if inside.items:
                await self._store_boq(inside, tenant_id, tender_id, doc_id, inside=True)

        # ── Step 10: Persist requirements ────────────────────────────
        req_count = 0
        if tender_facts and tender_facts.raw_requirements:
            req_count = await self._persist_requirements(
                clause_choice.join([dict(r) for r in tender_facts.raw_requirements if isinstance(r, dict)], page_texts),
                tenant_id=tenant_id,
                tender_id=tender_id,
                doc_id=doc_id,
                pages=page_index,
            )

        elapsed = int((time.monotonic() - t_start) * 1000)
        await self._update_doc_status(doc_id, "done", file_note)
        await self._drop_checkpoint(file_sha256)
        if self.language:
            await self._drop_checkpoint(read_key)

        _report("Analysis ready & readiness score calculation", 100, {
            "chunks": chunk_count,
            "requirements": req_count,
            "pages": len(page_irs),
        })

        logger.info("ingestion_complete", doc_id=str(doc_id),
                    chunk_count=chunk_count, req_count=req_count,
                    elapsed_ms=elapsed, cache_used=cache_used)

        return {
            "cache_used": cache_used,
            "language": self.language if wants_facts else None,
            "pages": len(page_irs),
            "chunks": chunk_count,
            "requirements": req_count,
            "elapsed_ms": elapsed,
        }

    async def _read_in_language(self, key: str, page_irs: list[PageIR], content: bytes, is_pdf: bool,
                                tenant_id: uuid.UUID, tender_id: uuid.UUID) -> list[PageIR]:
        from app.services import credits as credits_svc

        saved = await self._load_checkpoint(key)
        if saved and len(saved) == len(page_irs):
            page_irs = saved
        self.embedder.release()  # reading pictures on this server needs its memory
        billing = await credits_svc.stage_billing(self.db, tenant_id, tender_id)

        async def ask_ai(pages: list[PageIR], numbers: list[int]) -> list[PageIR]:
            pages = await self._ocr_scanned_pages(pages, numbers, content, tenant_id=tenant_id, tender_id=tender_id)
            self._require_mostly_read(pages, numbers)
            return pages

        async def save(pages: list[PageIR]) -> None:
            await self._save_checkpoint(key, pages)

        pages = await language_pages.read(
            page_irs, content, is_pdf, self.language, ask_ai=ask_ai, save=save, between=let_others_first,
            start=lambda n: self._enter("scans", n), did=lambda n: self._did("scans", n),
            paid_reader=not billing["read"]["daily_free"], bill={"tenant_id": tenant_id, "tender_id": tender_id},
            local_limit=self.settings.language_local_pages)
        await save(pages)
        return pages

    def _extract_pdf(self, content: bytes) -> list[PageIR]:
        try:
            import pymupdf as fitz  # PyMuPDF modern import
        except ImportError:
            import fitz

        try:
            doc = fitz.open(stream=content, filetype="pdf")
        except fitz.FileDataError as exc:
            raise IngestionUserError(PDF_DAMAGED_MSG) from exc
        if doc.needs_pass:
            raise IngestionUserError(PDF_LOCKED_MSG)
        total_pages = len(doc)
        extract_bboxes_limit = 300
        self._plan(pages=total_pages, tables=min(4, total_pages), scans=0, facts=max(2, total_pages // 6), index=max(1, total_pages // 6))
        self._enter("pages", total_pages)

        pages: list[PageIR] = []
        for page in doc:
            text = clean_text(page.get_text("text"))
            w = page.rect.width or 595.0
            h = page.rect.height or 842.0
            # Extract normalized bounding boxes [x0, y0, x1, y1] (0.0 to 1.0)
            bboxes = []
            if page.number < extract_bboxes_limit:
                try:
                    for blk in page.get_text("blocks"):
                        if len(blk) >= 5 and blk[4].strip():
                            bboxes.append({
                                "bbox": [
                                    max(0.0, min(1.0, round(blk[0] / w, 4))),
                                    max(0.0, min(1.0, round(blk[1] / h, 4))),
                                    max(0.0, min(1.0, round(blk[2] / w, 4))),
                                    max(0.0, min(1.0, round(blk[3] / h, 4))),
                                ],
                                "text": clean_text(blk[4]).strip()[:180],
                            })
                except Exception:
                    pass

            pages.append(PageIR(
                page_number=page.number + 1,
                text=text,
                char_count=len(text),
                extraction_method="pymupdf",
                bboxes=bboxes,
                needs_ocr=page_needs_ocr(page, text),
            ))
            self._did("pages")
        wanted = sorted(pages_worth_tables([p.text for p in pages]) & set(range(self._table_pages(total_pages))))
        self._plan(scans=sum(p.needs_ocr for p in pages))
        self._enter("tables", len(wanted))
        if wanted:
            stop_at = time.monotonic() + TABLE_SECONDS
            with tables_model():
                for i in wanted:
                    if time.monotonic() > stop_at:
                        logger.warning("tables_out_of_time", pages=len(wanted), left_from=i + 1)
                        break
                    pages[i].tables = self._tables_of(doc[i])
                    fitz.TOOLS.store_shrink(100)
                    self._did("tables")
        doc.close()
        gc.collect()
        return pages

    @staticmethod
    def _table_pages(total: int) -> int:
        """Keeps time and memory bounded on a 512 MB server when the file is a large tender pack."""
        return 15 if total > 25 else total

    @staticmethod
    def _tables_of(page) -> list[dict]:
        try:
            if len(page.get_cdrawings()) > MAX_DRAWN_LINES:  # a plan or a map: looking for a table in it takes minutes
                return []
            return [{"rows": [[clean_text(c) if c else None for c in row] for row in t.extract()]} for t in page.find_tables()]
        except Exception:
            return []

    def _pdf_tables(self, content: bytes) -> tuple[list[list[dict]], int]:
        """The tables of a bill of quantities sent as a PDF, page by page, and how many pages the file has."""
        import pymupdf
        out: list[list[dict]] = []
        stop_at = time.monotonic() + BOQ_TABLE_SECONDS
        with pymupdf.open(stream=content, filetype="pdf") as doc, tables_model():
            for page in doc:
                if time.monotonic() > stop_at:
                    break
                out.append(self._tables_of(page))
                pymupdf.TOOLS.store_shrink(100)
            return out, len(doc)

    def _schedule_inside(self, pdf: bytes | None, page_irs: list[PageIR]) -> BoqSheet:
        """The bill of quantities printed in the notice itself. Pages are searched from its head to where its table ends."""
        import pymupdf
        starts = [i for i, p in enumerate(page_irs) if may_start_schedule(p.text)]
        if not starts:
            return BoqSheet()
        pages: list[tuple[int, list[list]]] = []
        stop_at = time.monotonic() + TABLE_SECONDS
        doc = pymupdf.open(stream=pdf, filetype="pdf") if pdf else None
        try:
            with tables_model():
                n, width = 0, None
                while n < len(page_irs) and time.monotonic() < stop_at:
                    if width is None and n not in starts:
                        n += 1
                        continue
                    tables = self._tables_of(doc[n]) if doc is not None and n < len(doc) else page_irs[n].tables or []
                    pymupdf.TOOLS.store_shrink(100)
                    rows, width = schedule_rows(tables, width)
                    if rows:
                        pages.append((n + 1, rows))
                    else:
                        width = None
                    n += 1
        finally:
            if doc is not None:
                doc.close()
        return parse_schedule(pages)

    def reconcile_facts(self, facts: TenderFacts, page_texts: list[str], page_tables: list | None = None) -> None:
        """
        Check the AI's header facts against the pages, in place. An amount or date stands only when the notice states it
        AND calls it by the right name; otherwise the value the rules found (with its quote) takes its place. Where the
        notice gives rival values the fact is left blank and `fact_notes` says what to check; where only one of them can be
        this tender's own, that one is taken and the note says why.
        """
        found = find_facts(page_texts, page_tables)
        index = PageIndex(page_texts)
        cites = facts.citations if isinstance(facts.citations, dict) else {}
        facts.citations = cites

        def quote_of(key: str) -> str | None:
            c = cites.get(key)
            if isinstance(c, dict) and verify(c.get("source_snippet"), c.get("page_number"), index).status in (VERIFIED, RELOCATED):
                return c["source_snippet"]
            return None

        for name, key, label, rule, title in (
                ("estimated_value_inr", "estimated_value", "estimated", found.estimated_value_inr, "estimated cost"),
                ("emd_inr", "emd", "emd", found.emd_inr, "EMD"),
                ("tender_fee_inr", "tender_fee", "fee", found.tender_fee_inr, "tender fee")):
            value = getattr(facts, name)
            kept = IngestionEngine._settle_amount(facts, name, key, label, title, rule, found, value, quote_of(key), page_texts)
            if name == "tender_fee_inr" and kept != value:
                facts.tender_fee_display = None  # it described the dropped value
            if name == "tender_fee_inr" and kept is not None and rule and rule.note and rule.value == kept:
                made_of = rule.note  # "₹2,360 (₹2,000 + 18% GST)", or without a stated total just how it is made up
                facts.tender_fee_display = made_of if made_of.startswith(f"{format_inr(kept)} ") else f"{format_inr(kept)} ({made_of})"
            setattr(facts, name, kept)
            if kept is not None and rule and kept == rule.value and label in found.chosen:
                facts.fact_notes.setdefault(key, found.chosen[label])
            IngestionEngine._say_unreadable(facts, key, title, kept, found)

        closing = None
        if facts.closing_at:
            try:
                closing = datetime.fromisoformat(facts.closing_at).replace(tzinfo=None)
            except ValueError:
                pass
        kept_at = IngestionEngine._settle_closing(facts, found, closing, quote_of("closing_at"), page_texts)
        facts.closing_at = kept_at.isoformat() if kept_at else None
        if kept_at and found.closing_at and kept_at.date() == found.closing_at.value.date() and "closing" in found.chosen:
            facts.fact_notes.setdefault("closing_at", found.chosen["closing"])
        if kept_at and isinstance(cited := cites.get("closing_at"), dict) and any(d.afternoon and d.value == kept_at for d in find_dates(cited.get("source_snippet"))):
            facts.fact_notes.setdefault("closing_at", f"The notice does not say am or pm. We took {kept_at:%I:%M} PM. Check it.")
        IngestionEngine._say_unreadable(facts, "closing_at", "last date to submit the bid", kept_at, found)
        if not facts.pre_bid_meeting_date and found.pre_bid_at:
            facts.pre_bid_meeting_date = found.pre_bid_at.value.strftime("%d %b %Y, %H:%M" if found.pre_bid_at.value.hour else "%d %b %Y")
            cites["pre_bid_meeting"] = found.pre_bid_at.citation()
        if found.opening_at:
            facts.bid_opening_date = found.opening_at.value.isoformat(timespec="minutes")
            cites.setdefault("bid_opening", found.opening_at.citation())

    async def _llm_json(self, prompt: str, tenant_id, tender_id):
        key = hashlib.sha256(prompt.encode()).hexdigest()
        if self._answers and key in self._answers:
            content, finish = self._answers[key]
            return LLMResponse(content=content, model_id="saved", tier=LLMTier.FAST_TEXT, input_tokens=0, output_tokens=0,
                               latency_ms=0, cost_inr=0.0, provider="saved", finish_reason=finish)
        question = prompt
        if self._small_limit():
            prompt += _COMPACT

        async def ask():
            return await self.llm.complete(
                tier=LLMTier.FAST_TEXT,
                messages=[{"role": "user", "content": prompt}],
                tenant_id=tenant_id,
                tender_id=tender_id,
                operation_type="extraction",
                max_tokens=8192,
                temperature=0.0,
            )

        resp = await ask()
        if resp.provider in ("groq_overflow", "groq_qwen_fallback") and resp.finish_reason != "length" and _says_nothing(resp.content):
            # The models that help out when the main one is busy often answer "nothing" for pages full of facts and clauses.
            logger.info("extraction_empty_asking_another_model", model=resp.model_id)
            try:
                with without_model(resp.model_id):
                    resp = await ask()
            except LLMUnavailableError:
                logger.warning("extraction_empty_not_confirmed", model=resp.model_id)
        if resp.finish_reason != "length":
            await self._keep_answer(key, resp)
            self._asked = {**(self._asked or {}), resp.content: (question, resp.model_id)}
        return resp


async def fail_document(tenant_id: uuid.UUID, tender_id: uuid.UUID, doc_id: uuid.UUID, message: str,
                        reason: str) -> None:
    """
    Mark one document errored. The tender fails and its read is refunded only when no other notice was read or still
    waits: a broken file beside a good one neither makes the read free nor hides it.
    """
    from app.core.database import db_session

    async with db_session() as db:
        # Two files failing at once must not each count on the other.
        await db.execute(select(Tender.id).where(Tender.id == tender_id).with_for_update(key_share=True))
        category = (await db.execute(
            update(TenderDocument).where(TenderDocument.id == doc_id)
            .values(processing_status="error", processing_error=message[:500]).returning(TenderDocument.doc_category)
        )).scalar_one_or_none()
        stands_alone = category in PRIMARY_DOC_CATEGORIES or await _is_primary_doc(db, tender_id, doc_id)
        failed = stands_alone and not await _notice_to_come(db, tender_id, doc_id) and not (
            await IngestionEngine(db)._other_primary_doc(tender_id, doc_id))
        if not failed:
            await tender_language.settle(db, tender_id)
            left = (await db.execute(select(TenderDocument.id).where(
                TenderDocument.tender_id == tender_id,
                TenderDocument.processing_status.in_(("queued", "processing", tender_language.WAITING))).limit(1))).first()
            if stands_alone and left is None:  # nothing else will say so: the tender is what its other notice made it
                await db.execute(update(Tender).where(Tender.id == tender_id, Tender.status.in_(("pending", "processing"))).values(status="ready"))
    if failed:
        await fail_tender_and_refund(tenant_id, tender_id, message, reason)
    else:
        await detect_pending_corrigenda(tenant_id, tender_id, besides=doc_id)


async def run_direct_ingestion(
    tenant_id: str,
    tender_id: str,
    doc_id: str,
    storage_key: str,
    filename: str,
    doc_category: str,
    is_corrigendum: bool = False,
    final_attempt: bool = True,
    language: bool = False,
    replace_boq: bool = False,
) -> dict[str, Any] | None:
    """
    Ingest one document (from the job queue, or from the Celery task).
    On failure of the tender's primary document the tender becomes `error` and the "read" charge is refunded.
    With final_attempt=False (job queue, attempts left) a transient failure resets the document to `queued`
    and re-raises so the job is retried; user errors (no text, unsupported file) never retry.
    `language` marks a read in an Indian language for the queue, which runs ordinary reads first.
    """
    from app.core.database import db_session
    from app.services.redis_events import publish_tender_progress_sync
    from app.services.storage import get_storage_backend

    logger.info("direct_ingestion_start", doc_id=doc_id, tender_id=tender_id, filename=filename)
    t_uuid, d_uuid, tenant_uuid = uuid.UUID(tender_id), uuid.UUID(doc_id), uuid.UUID(tenant_id)

    def _progress_cb(step: str, percent: int, extra: dict | None = None):
        publish_tender_progress_sync(
            tender_id=tender_id,
            step=step,
            percent=percent,
            extra=extra,
        )

    # Mark as processing so the UI reflects active status (never downgrade a finished tender)
    live = progress.begin("read", tender_id)
    try:
        async with db_session() as db:
            statuses = (await db.execute(select(TenderDocument.processing_status).where(
                TenderDocument.tender_id == t_uuid, TenderDocument.id != d_uuid))).scalars().all()
            waiting = sum(s in ("queued", "processing") for s in statuses)
            live = progress.begin("read", tender_id, files_done=len(statuses) - waiting, files_total=len(statuses) + 1)
            await db.execute(
                update(TenderDocument)
                .where(TenderDocument.id == d_uuid)
                .values(processing_status="processing")
            )
            await db.execute(
                update(Tender)
                .where(Tender.id == t_uuid, Tender.status == "pending")
                .values(status="processing")
            )
    except Exception as stat_err:
        logger.warning("direct_ingestion_status_init_warn", error=str(stat_err))

    try:
        storage = get_storage_backend()
        file_content = await storage.get(storage_key)
        external_pages = await load_external_pages(storage, storage_key)

        async with db_session() as db:
            engine = IngestionEngine(db)
            engine.progress = live
            result = await engine.ingest_document(
                tenant_id=tenant_uuid,
                tender_id=t_uuid,
                doc_id=d_uuid,
                file_content=file_content,
                filename=filename,
                doc_category=doc_category,
                is_corrigendum=is_corrigendum,
                on_progress=_progress_cb,
                external_pages=external_pages,
                replace_boq=replace_boq,
            )

            if result.get("waiting"):  # the file is in another language and the user is asked first: nothing was read or paid
                progress.end("read", tender_id)
                publish_tender_progress_sync(tender_id=tender_id, step="needs_language", percent=100, extra={"done": True})
                return result

            if is_corrigendum and not result.get("is_invalid_doc"):
                await engine._update_doc_status(d_uuid, "done", CORRIGENDUM_PENDING_MSG)

            # Eligibility is a paid stage: it runs only via POST /api/compliance/{id}/check. A new document
            # on a tender whose eligibility is already paid re-runs it for free (re-running a paid stage is free).
            if not result.get("is_invalid_doc"):
                from app.services import credits as credits_svc
                unlocked = await credits_svc.unlocked_stages(db, tenant_uuid, [t_uuid])
                if "eligibility" in unlocked.get(t_uuid, []):
                    try:
                        from app.api.compliance import evaluate_compliance_for_tenant
                        await evaluate_compliance_for_tenant(db=db, tender_id=t_uuid, tenant_id=tenant_uuid)
                    except Exception as comp_err:
                        logger.warning("eligibility_rerun_skipped", tender_id=tender_id, error=str(comp_err))

            primary = await _is_primary_doc(db, t_uuid, d_uuid)
            if primary and doc_category not in PRIMARY_DOC_CATEGORIES:  # a BOQ alone makes the tender only when no notice follows
                primary = not await _notice_to_come(db, t_uuid, d_uuid)
            if primary and not result.get("is_invalid_doc"):
                # e.g. a BOQ-only upload never sets the tender status itself
                await db.execute(
                    update(Tender)
                    .where(Tender.id == t_uuid, Tender.status.in_(("pending", "processing")))
                    .values(status="ready")
                )

        if result.get("is_invalid_doc") and not result.get("tender_kept"):
            # Primary document is not a tender: nothing useful was read, so give the credits back.
            from app.services import credits as credits_svc
            async with db_session() as db:
                refunded = await credits_svc.refund(db, tenant_uuid, t_uuid, "read", "invalid_document")
                tender = await db.get(Tender, t_uuid)
                if tender is not None:
                    tender.summary_jsonb = {**(tender.summary_jsonb or {}), "credits_refunded": int(refunded)}

        if not result.get("is_invalid_doc") or result.get("tender_kept"):
            async with db_session() as db:
                await tender_language.settle(db, t_uuid, result.get("language"))

        await detect_pending_corrigenda(tenant_uuid, t_uuid, besides=d_uuid, texts={d_uuid: engine.last_text})

        if live.files_done + 1 >= live.files_total:
            progress.end("read", tender_id)

        # Broadcast final completion if not invalid doc
        if not result.get("is_invalid_doc"):
            if primary:
                await _notify_tender_ready_safe(tenant_uuid, t_uuid)
            publish_tender_progress_sync(
                tender_id=tender_id,
                step="Analysis ready & readiness score calculation",
                percent=100,
                extra={"all_complete": True, "done": True},
            )
        logger.info("direct_ingestion_success", doc_id=doc_id, tender_id=tender_id)
        return result
    except JobYield:  # an ordinary read goes first; this one continues from the pages already read
        async with db_session() as db:
            await db.execute(update(TenderDocument).where(TenderDocument.id == d_uuid).values(processing_status="queued"))
        raise
    except Exception as exc:
        import traceback
        async with db_session() as db:
            if await db.get(Tender, t_uuid) is None:  # deleted while it was being read: nothing to try again
                progress.end("read", tender_id)
                return None
        if isinstance(exc, IngestionUserError):
            user_msg, reason = str(exc), "ingestion_no_text" if str(exc) == NO_READABLE_TEXT_MSG else "ingestion_unsupported"
        elif isinstance(exc, LLMUnavailableError):
            user_msg, reason = AI_BUSY_MSG if exc.retry_after else AI_UNAVAILABLE_MSG, "ai_unavailable"
        elif isinstance(exc, LLMTruncatedError):
            user_msg, reason = AI_INCOMPLETE_MSG, "ai_truncated"
        elif isinstance(exc, ExtractionSchemaError):
            user_msg, reason = AI_INCOMPLETE_MSG, "ai_schema_error"
        else:
            user_msg, reason = "Processing failed. Please re-upload the document.", "ingestion_error"
        logger.error("direct_ingestion_failed", doc_id=doc_id, tender_id=tender_id, error=str(exc),
                     traceback=traceback.format_exc(), final_attempt=final_attempt)
        # A truncated answer is the same for this input every time. A malformed one is not: another model may answer, and
        # only that part is asked again (the good answers are kept).
        if not final_attempt and not isinstance(exc, (IngestionUserError, LLMTruncatedError)):
            async with db_session() as db:
                await db.execute(
                    update(TenderDocument).where(TenderDocument.id == d_uuid)
                    .values(processing_status="queued", processing_error=None)
                )
            live.start("retry", 0)
            raise
        progress.end("read", tender_id)
        publish_tender_progress_sync(
            tender_id=tender_id,
            step="failed",
            percent=0,
            error=user_msg,
        )
        try:
            await fail_document(tenant_uuid, t_uuid, d_uuid, user_msg, reason)
        except Exception as cleanup_err:
            logger.error("direct_ingestion_cleanup_failed", tender_id=tender_id, error=str(cleanup_err))
        return None
