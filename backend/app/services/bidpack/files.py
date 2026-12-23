"""The pack as files: one PDF per cover with an index, and a ZIP with a folder per cover, ready for the portal."""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass

import pymupdf
import structlog

from app.services.bidpack import render_docx, render_pdf
from app.services.bidpack.blocks import heading, para, run, table
from app.services.bidpack.pack import AFTER_AWARD, LEFT_OUT, NEEDS_OTHER, NEEDS_YOU, Item
from app.services.bidpack.render_docx import Paper
from app.services.bidpack.shield import BLOCKER, OK, Check

logger = structlog.get_logger(__name__)
IMAGES = (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp")


@dataclass
class Part:
    """One paper on its way into the pack. Uploaded files win over our draft."""
    item: Item
    paper: Paper | None
    files: list[tuple[str, bytes]]   # (file name, content)


def safe_name(text: str, limit: int = 40) -> str:
    """Letters, digits and underscores only: government portals refuse the rest."""
    s = re.sub(r"[^A-Za-z0-9]+", "_", re.sub(r"['’]", "", text)).strip("_")
    return s[:limit].rstrip("_") or "Paper"


def split_name(filename: str) -> tuple[str, str]:
    stem, dot, ext = filename.rpartition(".")
    return (stem, ext.lower()) if dot and re.fullmatch(r"[A-Za-z0-9]{1,5}", ext) else (filename, "")


def as_pdf(filename: str, content: bytes) -> pymupdf.Document | None:
    """The file as PDF pages, or None when it is not a page document (Excel, ZIP) or cannot be opened."""
    try:
        if b"%PDF" in content[:1024]:
            doc = pymupdf.open(stream=content, filetype="pdf")
            return None if doc.needs_pass or not len(doc) else doc
        if filename.lower().endswith(IMAGES):
            pix = pymupdf.Pixmap(content)
            doc = pymupdf.open()
            wide = pix.width > pix.height
            page = doc.new_page(width=842 if wide else 595, height=595 if wide else 842)
            page.insert_image(page.rect + (28, 28, -28, -28), stream=content, keep_proportion=True)
            return doc
    except Exception as exc:
        logger.info("bid_pack_file_not_merged", filename=filename[:80], error=str(exc)[:120])
    return None


def _status(it: Item) -> str:
    if it.files or it.signed_off:
        return "Final"
    if it.state == NEEDS_YOU:
        return "Not complete"
    if it.state == NEEDS_OTHER:
        return f"Draft for {it.who}"
    return "Enclosed" if it.kind in ("paper", "extra", "fee") else "Sign and stamp"


def index_paper(cover_name: str, rows: list[tuple[str, str]], ref: str, company: str, work: str) -> Paper:
    body: list[list] = [["No.", "Document", "Page"]] + [[str(n), title, page] for n, (title, page) in enumerate(rows, 1)]
    blocks = [heading("INDEX OF DOCUMENTS", 1, "c"), para(run(cover_name, b=True), align="c"), para([run("Name of work: ", b=True), run(work)]),
              para([run("Bidder: ", b=True), run(company)]), table(body, widths=[9, 73, 18])]
    return Paper("Index", blocks, ref, company)


def unfinished(parts: list[Part]) -> bool:
    return any(p.item.state in (NEEDS_YOU, NEEDS_OTHER) for p in parts)


def cover_pdf(cover: dict, parts: list[Part], ref: str, company: str, work: str) -> bytes | None:
    """All papers of one cover in order, behind an index with page numbers. None when there is nothing to put in."""
    docs: list[tuple[str, pymupdf.Document | None]] = []
    for p in parts:
        if p.files:
            opened = [as_pdf(n, c) for n, c in p.files]
            pages = [d for d in opened if d is not None]
            if pages:
                merged = pages[0]
                for extra in pages[1:]:
                    merged.insert_pdf(extra)
                docs.append((p.item.title, merged))
            if len(pages) < len(opened):
                names = ", ".join(n for (n, _), d in zip(p.files, opened) if d is None)
                docs.append((f"{p.item.title}: {names}", None))
        elif p.paper is not None:
            docs.append((p.item.title, pymupdf.open(stream=render_pdf.render(p.paper), filetype="pdf")))
    if not docs:
        return None
    front = 1
    index = b""
    for _ in range(2):  # the index knows its own length only after the first try
        rows, at = [], front + 1
        for title, d in docs:
            rows.append((title, str(at) if d is not None else "Separate file"))
            at += len(d) if d is not None else 0
        index = render_pdf.render(index_paper(cover["name"], rows, ref, company, work))
        with pymupdf.open(stream=index, filetype="pdf") as x:
            if len(x) == front:
                break
            front = len(x)
    out = pymupdf.open(stream=index, filetype="pdf")
    toc = [[1, "Index", 1]]
    for title, d in docs:
        if d is not None:
            toc.append([1, title, len(out) + 1])
            out.insert_pdf(d)
            d.close()
    for n, page in enumerate(out, 1):
        # Placed in the page as seen, whatever its rotation.
        page.insert_text(pymupdf.Point(page.rect.width - 92, 16) * page.derotation_matrix, f"Bid file page {n}", fontsize=7.5, color=(0.35, 0.35, 0.35), rotate=page.rotation)
    out.set_toc(toc)
    out.set_metadata({"title": cover["name"], "author": company})
    data = out.tobytes(garbage=3, deflate=True)
    out.close()
    return data


def todo_paper(items: list[Item], checks: list[Check], ref: str, company: str) -> Paper:
    """What is still open, for the person finishing the bid."""
    blocks = [heading("STILL TO DO", 1, "c"), para(run("For your own use. Do not upload this page.", i=True), align="c")]
    open_checks = [c for c in checks if c.severity != OK]
    if open_checks:
        rows: list[list] = [["", "What", "How to fix"]]
        rows += [["Must fix" if c.severity == BLOCKER else "Check", f"{c.title}. {c.detail}".strip(), c.how_to_fix] for c in open_checks]
        blocks.append(table(rows, widths=[12, 48, 40]))
    blanks = [(it.title, f["label"]) for it in items if it.state not in (AFTER_AWARD, LEFT_OUT) and not it.files for f in it.blanks]
    if blanks:
        blocks += [heading("Still to fill", 2), table([["Paper", "Blank"], *[list(b) for b in blanks]], widths=[45, 55])]
    if not open_checks and not blanks:
        blocks.append(para("Nothing. Upload the folders to the portal."))
    return Paper("Still to do", blocks, ref, company)


def build_zip(covers: list[dict], parts: list[Part], later: list[Part], todo: Paper, ref: str, company: str, work: str, price_file: tuple[str, bytes] | None = None) -> bytes:
    """
    01_Fee_EMD/ 02_Technical/ ...  the PDFs to sign and upload, and the user's final files
    One_PDF_per_cover/             the same papers merged, with an index and page numbers
    Word_files/                    our drafts in Word, for changes
    After_award/                   forms needed only if the work is won
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Still_to_do.pdf", render_pdf.render(todo))
        for c in covers:
            mine = [p for p in parts if p.item.cover == c["no"]]
            if whole := cover_pdf(c, mine, ref, company, work):
                z.writestr(f"One_PDF_per_cover/{c['folder']}{'_NOT_COMPLETE' if unfinished(mine) else ''}.pdf", whole)
            n = 0
            for p in mine:
                if not p.files and p.paper is None:
                    continue
                n += 1
                base = f"{n:02d}_{safe_name(p.item.title)}"
                if p.files:
                    for k, (name, content) in enumerate(p.files, 1):
                        ext = split_name(name)[1]
                        z.writestr(f"{c['folder']}/{base}{f'_{k}' if len(p.files) > 1 else ''}{'.' + ext if ext else ''}", content)
                    continue
                draft = "_DRAFT" if p.item.state in (NEEDS_YOU, NEEDS_OTHER) else ""
                z.writestr(f"{c['folder']}/{base}{draft}.pdf", render_pdf.render(p.paper))
                z.writestr(f"Word_files/{c['folder']}/{base}{draft}.docx", render_docx.render([p.paper]))
            if price_file and "financial" in c["kinds"] and not any(p.files for p in mine if p.item.kind == "price"):
                z.writestr(f"{c['folder']}/{price_file[0]}", price_file[1])
        for n, p in enumerate(later, 1):
            if p.paper:
                z.writestr(f"After_award/{n:02d}_{safe_name(p.item.title)}.docx", render_docx.render([p.paper]))
    return buf.getvalue()


