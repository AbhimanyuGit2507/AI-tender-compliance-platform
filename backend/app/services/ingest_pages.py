"""From a file to pages of text: format, Word files, scanned pages, and page text supplied by the listing provider."""
from __future__ import annotations

import asyncio
import hashlib
import io
import re
import uuid
from typing import Any

import structlog

from app.core.safe_input import draw_page
from app.services.embeddings import get_embedding_service
from app.services.docx_text import read_docx
from app.services.office_files import OfficeFileTooLarge
from app.services import language_pages
from app.services.llm_router import LLMTier, LLMUnavailableError
from app.services.ingest_types import IngestionUserError, NO_READABLE_TEXT_MSG, PageIR

logger = structlog.get_logger(__name__)


def sniff_format(content: bytes, filename: str = "") -> str:
    """
    Detect the real container format from magic bytes (extensions lie: portals ship BIFF .xls as .xls
    and sometimes xlsx as .xls). Returns "pdf" | "zip" (xlsx/docx) | "ole" (xls/doc) | "unknown".
    """
    head = content[:8]
    if head.startswith(b"%PDF") or b"%PDF" in content[:1024]:
        return "pdf"
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    if head.startswith(b"\xD0\xCF\x11\xE0"):
        return "ole"
    return "unknown"


def clean_text(text: str | None) -> str:
    """Page text Postgres can store: some PDFs carry NUL and other control characters."""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", text or "")


# Fonts that draw Hindi with Latin letters: their extracted text is gibberish, so the page is read as a picture.
_LEGACY_HINDI_FONT = re.compile(r"kruti\s*dev|krutidev|devlys|chanakya|walkman|shusha|aps-?dv|agra(?:thin|bold)|shreedev|shree-?dev", re.I)


def page_needs_ocr(page: Any, text: str) -> bool:
    """A page whose words are pixels, outlines or an old Hindi font. An empty page needs nothing."""
    try:
        if any(_LEGACY_HINDI_FONT.search(str(f[3])) for f in page.get_fonts()) and not re.search(r"[\u0900-\u097f]", text):
            return True
        stripped = text.strip()
        if len(stripped) >= 100 and stripped.count("\ufffd") < len(stripped) / 20:
            return False
        if page.get_images():
            return True
        return len(stripped) < 100 and len(page.get_cdrawings()) > 200  # text exported as outlines
    except Exception:
        return False


# ── SHA-256 hash ─────────────────────────────────────────────────────

def sha256_file(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


# ── Page text supplied by the tender listing provider (scanned PDFs) ─────────
EXTERNAL_PAGES_SUFFIX = ".pagetext.json"
_EMPTY_PAGE_CHARS = 30


def apply_external_pages(page_irs: list["PageIR"], pages: list[str] | None) -> list["PageIR"]:
    """Fill pages with (almost) no text from per-page provider OCR text.

    Only used when the provider's page count equals ours: a mismatch would put text on the wrong page
    and break every citation, so it is ignored instead.
    """
    if not pages or len(pages) != len(page_irs):
        if pages:
            logger.warning("external_pages_count_mismatch", ours=len(page_irs), theirs=len(pages))
        return page_irs
    for i, ir in enumerate(page_irs):
        text = (pages[i] or "").strip()
        if len((ir.text or "").strip()) < _EMPTY_PAGE_CHARS and text:
            page_irs[i] = PageIR(page_number=ir.page_number, text=clean_text(text), char_count=len(text), tables=ir.tables,
                                 images=ir.images, extraction_method="itr_ocr")
    return page_irs


async def load_external_pages(storage, storage_key: str) -> list[str] | None:
    """The sidecar written at import time, or None (a plain upload has none)."""
    import json as _json
    try:
        raw = await storage.get(storage_key + EXTERNAL_PAGES_SUFFIX)
        pages = _json.loads(raw).get("pages")
        return [str(p) for p in pages] if isinstance(pages, list) else None
    except Exception:
        return None


def read_coverage(page_irs: list["PageIR"]) -> dict[str, Any]:
    """How much of the file was read. A blank page counts as read; a picture nobody could read does not."""
    unreadable = [p.page_number for p in page_irs if p.needs_ocr]
    return {
        "pages_total": len(page_irs),
        "pages_read": len(page_irs) - len(unreadable),
        "pages_scanned": sum(1 for p in page_irs if p.needs_ocr or p.extraction_method in ("multimodal_ocr", "itr_ocr", *language_pages.FROM_PICTURE)),
        "pages_unreadable": unreadable,
    }


class PageReading:
    """The part of IngestionEngine that turns Word files and scanned pages into text."""

    def _require_mostly_read(self, page_irs: list[PageIR], scanned: list[int]) -> None:
        """OCR was needed and mostly failed: a read of the few typed pages would look complete and be wrong."""
        failed = [n for n in scanned if page_irs[n - 1].needs_ocr and page_irs[n - 1].extraction_method != "ocr_not_tried"]
        if len(failed) <= len(page_irs) / 2 or len(failed) <= len(scanned) / 2:
            return
        if self._has_ocr_key():
            raise LLMUnavailableError(LLMTier.MULTIMODAL_OCR, "scanned pages could not be read")  # retried, then refunded
        raise IngestionUserError(NO_READABLE_TEXT_MSG)

    def _has_ocr_key(self) -> bool:
        return bool(self.settings.openrouter_api_key or self.settings.gemini_api_key or self.settings.groq_api_key)

    # ── DOCX extraction ───────────────────────────────────────────────

    def _extract_docx(self, content: bytes) -> list[PageIR]:
        try:
            pages = read_docx(content)
        except OfficeFileTooLarge as exc:
            raise IngestionUserError(str(exc)) from exc
        return [PageIR(page_number=i, text=clean_text(text), char_count=len(text), tables=tables, extraction_method="docx")
                for i, (text, tables) in enumerate(pages, start=1)]

    @staticmethod
    def _zip_kind(content: bytes) -> str | None:
        import zipfile
        try:
            names = set(zipfile.ZipFile(io.BytesIO(content)).namelist())
        except zipfile.BadZipFile:
            return None
        if "word/document.xml" in names:
            return "docx"
        if "xl/workbook.xml" in names:
            return "xlsx"
        return None

    # ── Multimodal OCR for scanned pages ─────────────────────────────

    async def _ocr_scanned_pages(
        self,
        page_irs: list[PageIR],
        scanned_page_numbers: list[int],
        raw_pdf_bytes: bytes,
        *,
        tenant_id: uuid.UUID | None = None,
        tender_id: uuid.UUID | None = None,
    ) -> list[PageIR]:
        """Replace scanned pages with multimodal OCR text via LLM router."""
        if not self._has_ocr_key():
            logger.warning("ocr_skipped_no_key")
            return page_irs
        cap = self.settings.ocr_max_pages
        if len(scanned_page_numbers) > cap:
            logger.warning("ocr_page_cap", scanned=len(scanned_page_numbers), cap=cap)
            for pn in scanned_page_numbers[cap:]:
                page_irs[pn - 1].extraction_method = "ocr_not_tried"
            scanned_page_numbers = scanned_page_numbers[:cap]

        import fitz
        doc = fitz.open(stream=raw_pdf_bytes, filetype="pdf")

        get_embedding_service().release()  # pictures of pages need the memory; the model loads again when the pages are indexed
        gate = asyncio.Semaphore(4)  # four pages at a time: faster, and only four images in memory at once
        drawing = asyncio.Lock()     # the PDF reader serves one thread at a time

        def picture(pn: int) -> bytes:
            drawn = draw_page(doc[pn - 1]).tobytes("png")
            fitz.TOOLS.store_shrink(100)  # it keeps every scan it has opened otherwise
            return drawn

        done = 0

        async def read_page(idx: int, pn: int) -> None:
            nonlocal done
            async with gate:
                try:
                    saved = (self._answers or {}).get(f"ocr:{pn}")  # read before the server was restarted
                    if saved:
                        extracted = saved[0]
                    else:
                        async with drawing:
                            img_bytes = await asyncio.to_thread(picture, pn)
                        extracted = await self.llm.ocr_page(
                            img_bytes,
                            prompt="Extract all text from this tender document page. Preserve table structure with | separators.",
                            tenant_id=tenant_id,
                            tender_id=tender_id,
                            ocr_page_index=idx,
                        )
                        if self._answers is not None and extracted and extracted.strip():
                            self._answers[f"ocr:{pn}"] = [extracted, "stop"]
                            done += 1
                            if done % 4 == 0:
                                await self._save_answers()
                    if extracted and extracted.strip():
                        page_irs[pn - 1] = PageIR(
                            page_number=pn,
                            text=clean_text(extracted),
                            char_count=len(extracted),
                            extraction_method="multimodal_ocr",
                        )
                except Exception as e:
                    logger.warning("ocr_failed", page=pn, error=str(e))
                self._did("scans")

        await asyncio.gather(*(read_page(i, pn) for i, pn in enumerate(scanned_page_numbers, start=1)))
        doc.close()
        return page_irs
