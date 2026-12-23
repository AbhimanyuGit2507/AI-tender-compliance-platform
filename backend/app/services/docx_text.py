"""
Text of a Word tender in reading order: paragraphs (with their automatic clause numbers) and tables as rows.

Page numbers are only used when Word recorded where its pages break; otherwise the file is one page, because an
invented page number would be shown to the bidder as a citation.
"""
from __future__ import annotations

import re

from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.services.office_files import open_docx


def _roman(n: int) -> str:
    out = ""
    for value, sym in ((50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        while n >= value:
            out, n = out + sym, n - value
    return out


def _letter(n: int) -> str:
    return chr(96 + (n - 1) % 26 + 1) * ((n - 1) // 26 + 1)


_FORMATS = {
    "decimal": str, "decimalZero": lambda n: f"{n:02d}", "lowerLetter": _letter, "upperLetter": lambda n: _letter(n).upper(),
    "lowerRoman": _roman, "upperRoman": lambda n: _roman(n).upper(),
}


class _Numbering:
    """Word stores "4.2" as list settings, not text. Rebuild the label each numbered paragraph shows."""

    def __init__(self, doc) -> None:
        self.levels: dict[str, dict[int, tuple[str, str, int]]] = {}
        self.counts: dict[str, dict[int, int]] = {}
        try:
            root = doc.part.numbering_part.element
        except (KeyError, NotImplementedError, AttributeError):
            return
        abstract = {}
        for a in root.findall(qn("w:abstractNum")):
            levels = {}
            for lvl in a.findall(qn("w:lvl")):
                def val(tag, default):
                    el = lvl.find(qn(tag))
                    return el.get(qn("w:val")) if el is not None else default
                levels[int(lvl.get(qn("w:ilvl")))] = (val("w:numFmt", "decimal"), val("w:lvlText", ""), int(val("w:start", "1") or 1))
            abstract[a.get(qn("w:abstractNumId"))] = levels
        for n in root.findall(qn("w:num")):
            ref = n.find(qn("w:abstractNumId"))
            if ref is not None:
                self.levels[n.get(qn("w:numId"))] = abstract.get(ref.get(qn("w:val")), {})

    def label(self, p: Paragraph) -> str:
        pr, style = p._p.pPr, p.style
        num = pr.numPr if pr is not None else None
        while num is None and style is not None:
            spr = style.element.pPr if hasattr(style.element, "pPr") else None
            num = spr.numPr if spr is not None else None
            style = style.base_style
        if num is None or num.numId is None:
            return ""
        num_id, level = str(num.numId.val), int(num.ilvl.val) if num.ilvl is not None else 0
        levels = self.levels.get(num_id)
        if not levels or level not in levels:
            return ""
        counts = self.counts.setdefault(num_id, {})
        counts[level] = counts.get(level, levels[level][2] - 1) + 1
        for deeper in [k for k in counts if k > level]:
            del counts[deeper]
        if levels[level][0] not in _FORMATS:
            return ""  # bullets

        def part(m: re.Match) -> str:
            i = int(m.group(1)) - 1
            fmt, _, start = levels.get(i, ("decimal", "", 1))
            # inside "4.2" every part is shown in its own level's format
            return _FORMATS.get(fmt, str)(counts.get(i, start))

        return re.sub(r"%(\d)", part, levels[level][1]).strip()


def _cell_text(cell) -> str:
    parts = [p.text.strip() for p in cell.paragraphs if p.text.strip()]
    for inner in cell.tables:
        parts += [" / ".join(c for c in row if c) for row in _table_rows(inner)]
    return " ".join(" ".join(parts).split())


def _table_rows(table: Table) -> list[list[str]]:
    return [cells for _, cells in _rows_with_breaks(table)]


def _rows_with_breaks(table: Table) -> list[tuple[int, list[str]]]:
    """(page breaks Word recorded in the row, cell texts) for every row that has text."""
    rows = []
    for row in table.rows:
        cells, seen = [], None
        for cell in row.cells:
            if cell._tc is seen:  # a merged cell is listed once per column it spans
                continue
            seen = cell._tc
            cells.append(_cell_text(cell))
        breaks = _page_breaks(row._tr)
        if any(cells) or breaks:
            rows.append((min(breaks, 1), cells))
    return rows


def _page_breaks(element) -> int:
    return len(element.findall(f".//{qn('w:lastRenderedPageBreak')}"))


def read_docx(content: bytes) -> list[tuple[str, list[dict]]]:
    """[(page text, tables)] for each page Word recorded, or a single page. Table rows read "a | b | c"."""
    doc = open_docx(content)
    numbering = _Numbering(doc)
    pages: list[tuple[list[str], list[dict]]] = [([], [])]
    for block in doc.element.body.iterchildren():
        if block.tag == qn("w:p"):
            p = Paragraph(block, doc)
            for _ in range(_page_breaks(block)):
                pages.append(([], []))
            text = p.text.strip()
            if text:
                label = numbering.label(p)
                pages[-1][0].append(f"{label} {text}" if label else text)
        elif block.tag == qn("w:tbl"):
            on_page: list[list[str]] = []
            for breaks, cells in _rows_with_breaks(Table(block, doc)):
                if breaks:
                    if on_page:
                        pages[-1][1].append({"rows": on_page})
                    pages.append(([], []))
                    on_page = []
                if any(cells):
                    on_page.append(cells)
                    pages[-1][0].append(" | ".join(cells))
            if on_page:
                pages[-1][1].append({"rows": on_page})
    out = [("\n".join(lines), tables) for lines, tables in pages]
    return out
