"""
Page texts of a file, for finding its language and for reading it in that language.

  sample()  the words of the first pages in their real script, old Hindi fonts converted, to find the language
  read()    every page as text one can quote from: old fonts converted; pages that are pictures, or whose letters came out
            of the file in the wrong order, read from their picture (Sarvam when its key is set, else on this server, else
            by the AI that reads ordinary scans)
"""
from __future__ import annotations

import asyncio
import re
from typing import TYPE_CHECKING, Any, Awaitable, Callable

import structlog

from app.services import legacy_fonts, page_reader, sarvam
from app.services.languages import ENGLISH, LANGUAGES, SAMPLE_PAGES, Written, fold_digits, reads_as_english, scrambled, written_in

if TYPE_CHECKING:
    from app.services.ingestion import PageIR

logger = structlog.get_logger(__name__)

CONVERTED = "old_font"
FROM_PICTURE = ("local_ocr", "sarvam_ocr")
WHOLE_NOTICE = 6     # pages; a shorter file is not taken for a notice printed twice
ENOUGH_PAGES = 0.5  # of the file must have text before its language is judged without reading the pictures


def _open(content: bytes):
    import pymupdf
    return pymupdf.open(stream=content, filetype="pdf")


def _words(pages: list["PageIR"], content: bytes, is_pdf: bool, limit: int | None) -> list[str | None]:
    """Text per page in its real script; None for a picture nobody has read."""
    out: list[str | None] = []
    doc = _open(content) if is_pdf else None
    try:
        for p in pages[:limit]:
            text = p.text or ""
            if p.extraction_method in ("multimodal_ocr", "itr_ocr", *FROM_PICTURE):
                out.append(text)
                continue
            fixed = legacy_fonts.convert_page(doc[p.page_number - 1], text) if doc is not None else (
                legacy_fonts.to_unicode(text) if legacy_fonts.is_legacy(text) else None)
            out.append(fixed if fixed is not None else None if p.needs_ocr else text)
    finally:
        if doc is not None:
            doc.close()
    return out


def convert_old_fonts(pages: list["PageIR"], content: bytes) -> list["PageIR"]:
    """An English notice with a few pages typed in an old Hindi font: those pages in real Hindi, free of charge. Often it
    is the first page, with the name of the work, its value and the dates."""
    from app.services.ingestion import PageIR, clean_text

    out = list(pages)
    with _open(content) as doc:
        for i, p in enumerate(pages):
            if p.extraction_method == "pymupdf" and not p.needs_ocr and (text := legacy_fonts.convert_page(doc[p.page_number - 1], p.text or "")):
                out[i] = PageIR(page_number=p.page_number, text=clean_text(text), char_count=len(text), extraction_method=CONVERTED, bboxes=[])
    return out


def sample(pages: list["PageIR"], content: bytes, is_pdf: bool) -> Written | None:
    """The language of the file; None while too much of it is still a picture."""
    texts = _words(pages, content, is_pdf, SAMPLE_PAGES)
    known = [t for t in texts if t is not None]
    if len(known) < ENOUGH_PAGES * len(texts):
        return None
    found = written_in(known)
    if found.code not in (None, ENGLISH) and _has_english_version(pages, len(pages)):
        return Written(ENGLISH, found.share)
    return found


def _has_english_version(pages: list["PageIR"], total: int) -> bool:
    """
    Central offices print the whole notice in Hindi and then again in English: the English half says everything.
    In a file of a few pages the English page is as likely a table of dates beside conditions in Hindi, so we ask.
    """
    if total < WHOLE_NOTICE:
        return False
    english = sum(1 for p in pages if written_in([p.text or ""]).code == ENGLISH and reads_as_english(p.text))
    return english >= 0.35 * total


def looks_like(content: bytes, pages: list["PageIR"]) -> str | None:
    """The language family of a scanned file from the shape of its letters. A Devanagari page counts as Hindi."""
    with _open(content) as doc:
        for p in [p for p in pages if p.needs_ocr][:3]:
            script = page_reader.script_of(page_reader.picture(doc[p.page_number - 1]))
            if script:
                return ENGLISH if script == "Latin" else next((x.code for x in LANGUAGES.values() if x.script == script), None)
    return None


def same_script(a: str | None, b: str | None) -> bool:
    return a in LANGUAGES and b in LANGUAGES and LANGUAGES[a].base == LANGUAGES[b].base


_LONG_FIGURE = re.compile(r"\d[\d,./-]*\d")


def _figures(text: str) -> set[str]:
    return {re.sub(r"\D", "", f) for f in _LONG_FIGURE.findall(fold_digits(text))}


def _against_layer(read: page_reader.ReadPage, layer: str) -> list[str]:
    """A scrambled page still has its figures right: only what they do not confirm stays in doubt."""
    known = _figures(layer)
    return sorted({f for f in _LONG_FIGURE.findall(fold_digits(read.text)) if re.sub(r"\D", "", f) not in known})


async def read(pages: list["PageIR"], content: bytes, is_pdf: bool, language: str, *,
               ask_ai: Callable[[list["PageIR"], list[int]], Awaitable[list["PageIR"]]],
               save: Callable[[list["PageIR"]], Awaitable[None]], between: Callable[[], Awaitable[None]],
               start: Callable[[int], None], did: Callable[[int], None],
               paid_reader: bool = False, bill: dict[str, Any] | None = None, local_limit: int = 40) -> list["PageIR"]:
    """
    Every page as text in `language`. `save` keeps what is read so far, so a stopped read goes on from there; `between`
    runs before each page read on this server and may raise to let other work go first.
    """
    from app.services.ingestion import PageIR, clean_text

    texts = await asyncio.to_thread(_words, pages, content, is_pdf, None)
    pages = list(pages)
    layers: dict[int, str] = {}
    pictures: list[int] = []
    for i, (p, text) in enumerate(zip(pages, texts)):
        if p.extraction_method in FROM_PICTURE:
            continue
        broken = is_pdf and text is not None and scrambled(text)
        if text is None or broken or (is_pdf and p.extraction_method == "multimodal_ocr"):
            pictures.append(p.page_number)
            if broken and p.extraction_method != "multimodal_ocr":
                layers[p.page_number] = text
        elif text != p.text or p.needs_ocr:
            pages[i] = PageIR(page_number=p.page_number, text=clean_text(text), char_count=len(text), extraction_method=CONVERTED, bboxes=[])
    if not pictures:
        return pages

    start(len(pictures))

    def put(n: int, read_page: page_reader.ReadPage, how: str) -> None:
        doubt = _against_layer(read_page, layers[n]) if n in layers else read_page.doubtful
        pages[n - 1] = PageIR(page_number=n, text=clean_text(read_page.text), char_count=len(read_page.text), extraction_method=how,
                              images=[{"doubtful": doubt}] if doubt else [])

    if paid_reader and sarvam.available() and len(pictures) <= sarvam.page_limit():
        try:
            for n, text in (await sarvam.read_pages(content, pictures, language, **(bill or {}))).items():
                if text.strip():
                    put(n, page_reader.ReadPage(text), "sarvam_ocr")
                    pictures.remove(n)
                    did(1)
            await save(pages)
        except Exception as exc:  # the pages are read on this server instead
            logger.warning("sarvam_read_failed", error=f"{type(exc).__name__}: {exc}"[:200], pages=len(pictures))

    if pictures and await asyncio.to_thread(page_reader.can_read, language):
        for n in list(pictures)[:local_limit]:
            await between()
            png = await asyncio.to_thread(_picture, content, n)
            read_page = await page_reader.read_page(png, language)
            if read_page and read_page.text.strip():
                put(n, read_page, "local_ocr")
                pictures.remove(n)
                await save(pages)
            did(1)

    left = [n for n in pictures if pages[n - 1].extraction_method != "multimodal_ocr"]  # those the AI already read stay
    if left:
        for n in left:
            pages[n - 1].needs_ocr = True
        pages = await ask_ai(pages, left)
        for n in left:
            if pages[n - 1].needs_ocr and n in layers:  # nobody could read it: its scrambled text is better than nothing
                pages[n - 1] = PageIR(page_number=n, text=layers[n], char_count=len(layers[n]), extraction_method="pymupdf", needs_ocr=True)
    return pages


def _picture(content: bytes, number: int) -> bytes:
    with _open(content) as doc:
        return page_reader.picture(doc[number - 1])


def doubtful_figures(pages: list["PageIR"]) -> dict[int, list[str]]:
    return {p.page_number: i["doubtful"] for p in pages for i in p.images if isinstance(i, dict) and i.get("doubtful")}
