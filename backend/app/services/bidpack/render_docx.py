"""Blocks → a Word file a department will accept: real styles, tables, letterhead, page numbers, no markup residue."""
from __future__ import annotations

import base64
import io
import re
from dataclasses import dataclass, field
from typing import Any

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

LATIN_FONT = "Times New Roman"
INDIC_FONT = "Nirmala UI"  # on every Windows since 8; Word uses it for the Devanagari runs only
INK = RGBColor(0, 0, 0)
GREY = RGBColor(0x55, 0x55, 0x55)
_ALIGN = {"c": WD_ALIGN_PARAGRAPH.CENTER, "r": WD_ALIGN_PARAGRAPH.RIGHT, "j": WD_ALIGN_PARAGRAPH.JUSTIFY}
TEXT_WIDTH_MM = 210 - 22 - 20


@dataclass
class Paper:
    """What a renderer needs to know about one paper."""
    title: str
    blocks: list[dict]
    tender_ref: str = ""
    company: str = ""
    # The company letterhead config, or None for papers that go on stamp paper or someone else's letterhead.
    letterhead: dict[str, Any] | None = field(default=None)


def letterhead_parts(cfg: dict[str, Any] | None) -> dict[str, Any]:
    """The usable parts of a saved letterhead: header/footer image bytes or text. Empty when switched off."""
    if not cfg or not cfg.get("enabled"):
        return {}
    out: dict[str, Any] = {}
    for pos in ("header", "footer"):
        url = cfg.get(f"{pos}_image_data_url")
        if cfg.get(f"{pos}_mode") == "image" and url:
            try:
                out[f"{pos}_image"] = base64.b64decode(str(url).split(",", 1)[-1])
            except ValueError:
                pass
        elif (cfg.get(f"{pos}_text") or "").strip():
            out[f"{pos}_text"] = str(cfg[f"{pos}_text"]).strip()
    if "header_text" in out and (cfg.get("header_subtext") or "").strip():
        out["header_subtext"] = str(cfg["header_subtext"]).strip()
    return out


def _fonts(rpr) -> None:
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.insert(0, fonts)
    for a in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        if fonts.get(qn(a)) is not None:
            del fonts.attrib[qn(a)]
    for a, name in (("w:ascii", LATIN_FONT), ("w:hAnsi", LATIN_FONT), ("w:eastAsia", INDIC_FONT), ("w:cs", INDIC_FONT)):
        fonts.set(qn(a), name)


def _styles(doc) -> None:
    normal = doc.styles["Normal"]
    normal.font.size = Pt(11.5)
    _fonts(normal.element.get_or_add_rPr())
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.12
    lang = OxmlElement("w:lang")
    lang.set(qn("w:val"), "en-IN")
    lang.set(qn("w:bidi"), "hi-IN")
    normal.element.get_or_add_rPr().append(lang)
    for level, size in ((1, 14), (2, 12.5), (3, 11.5), (4, 11.5)):
        st = doc.styles[f"Heading {level}"]
        _fonts(st.element.get_or_add_rPr())
        st.font.size, st.font.bold, st.font.italic, st.font.color.rgb = Pt(size), True, level == 4, INK
        st.paragraph_format.space_before = Pt(4 if level == 1 else 10)
        st.paragraph_format.space_after = Pt(6)
        st.paragraph_format.keep_with_next = True


def _add_runs(p, runs: list[dict], size: float | None = None) -> None:
    for r in runs:
        w = p.add_run(r["x"])
        w.bold, w.italic, w.underline = r.get("b") or None, r.get("i") or None, r.get("u") or None
        if size:
            w.font.size = Pt(size)
        if r.get("k") == "blank":
            w.font.highlight_color = WD_COLOR_INDEX.YELLOW


def _field(p, code: str, size: float) -> None:
    """A PAGE / NUMPAGES field: Word works out the number."""
    for kind, text in (("begin", None), (None, code), ("separate", None), ("txt", "1"), ("end", None)):
        r = p.add_run()
        r.font.size = Pt(size)
        r.font.color.rgb = GREY
        if kind == "txt":
            r.text = text
        elif kind is None:
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = f" {text} "
            r._r.append(el)
        else:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), kind)
            r._r.append(el)


def _rule(p, side: str) -> None:
    """A hairline above or below a paragraph."""
    ppr = p._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    el = OxmlElement(f"w:{side}")
    for a, v in (("val", "single"), ("sz", "6"), ("space", "3"), ("color", "808080")):
        el.set(qn(f"w:{a}"), v)
    borders.append(el)
    # Schema order: pBdr comes before tabs / spacing / jc.
    anchor = next((c for c in ppr if c.tag in {qn("w:shd"), qn("w:tabs"), qn("w:spacing"), qn("w:ind"), qn("w:jc")}), None)
    if anchor is not None:
        anchor.addprevious(borders)
    else:
        ppr.append(borders)


def _header_footer(section, paper: Paper) -> None:
    lh = letterhead_parts(paper.letterhead)
    header, footer = section.header, section.footer
    hp = header.paragraphs[0]
    width = Mm(TEXT_WIDTH_MM)
    if lh.get("header_image"):
        try:
            hp.add_run().add_picture(io.BytesIO(lh["header_image"]), width=width)
        except Exception:  # an unreadable image must not stop the bid file
            lh.pop("header_image")
        hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if lh.get("header_text"):
        hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = hp.add_run(lh["header_text"])
        r.bold, r.font.size = True, Pt(15)
        if lh.get("header_subtext"):
            sp = header.add_paragraph()
            sp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            sp.add_run(lh["header_subtext"]).font.size = Pt(9)
            _rule(sp, "bottom")
        else:
            _rule(hp, "bottom")
    if paper.tender_ref:
        p = header.add_paragraph() if hp.runs else hp
        p.paragraph_format.space_after = Pt(6)
        r = p.add_run(f"Tender No.: {paper.tender_ref}")
        r.font.size, r.font.color.rgb = Pt(9), GREY

    fp = footer.paragraphs[0]
    if lh.get("footer_image"):
        try:
            fp.add_run().add_picture(io.BytesIO(lh["footer_image"]), width=width)
        except Exception:
            lh.pop("footer_image")
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fp = footer.add_paragraph()
    elif lh.get("footer_text"):
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fp.add_run(lh["footer_text"]).font.size = Pt(8.5)
        _rule(fp, "top")
        fp = footer.add_paragraph()
    fp.style = "Normal"  # the Footer style has a centre tab of its own
    fp.paragraph_format.tab_stops.add_tab_stop(width, WD_TAB_ALIGNMENT.RIGHT)
    r = fp.add_run(f"{paper.company}\tPage " if paper.company else "\tPage ")
    r.font.size, r.font.color.rgb = Pt(9), GREY
    _field(fp, "PAGE", 9)
    r = fp.add_run(" of ")
    r.font.size, r.font.color.rgb = Pt(9), GREY
    _field(fp, "NUMPAGES", 9)


def _shade(cell, color: str) -> None:
    shd = OxmlElement("w:shd")
    for a, v in (("val", "clear"), ("color", "auto"), ("fill", color)):
        shd.set(qn(f"w:{a}"), v)
    cell._tc.get_or_add_tcPr().append(shd)


def _row_flag(row, name: str) -> None:
    el = OxmlElement(f"w:{name}")
    row._tr.get_or_add_trPr().append(el)


def cell_runs(runs: list[dict], cols: int) -> list[dict]:
    """In a table of several columns the heading already says what is missing: a short mark keeps the row readable."""
    if cols < 4:
        return runs
    return [{**r, "x": re.sub(r"_+ \[fill:.*\]", "______ [fill]", r["x"], flags=re.S)} if r.get("k") == "blank" else r for r in runs]


def column_widths(b: dict) -> list[float]:
    """Column shares in percent: the ones given, else by the longest word and the amount of text in each column."""
    rows = b["rows"]
    n = max(len(r) for r in rows)
    if b.get("widths") and len(b["widths"]) == n:
        total = sum(b["widths"])
        return [w * 100 / total for w in b["widths"]]
    weights = []
    for c in range(n):
        texts = ["".join(x["x"] for x in cell_runs(r[c], n)) for r in rows if c < len(r)]
        longest_word = max((len(w) for t in texts for w in t.split()), default=1)
        typical = max((min(len(t), 60) for t in texts), default=1)
        weights.append(max(4.0 if c == 0 else 9.0, longest_word * 1.1, typical * 0.75))
    total = sum(weights)
    return [w * 100 / total for w in weights]


def _add_table(doc, b: dict) -> None:
    rows = b["rows"]
    if not rows:
        return
    cols = max(len(r) for r in rows)
    t = doc.add_table(rows=0, cols=cols)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    if b.get("borders", True):
        t.style = "Table Grid"
    shares = column_widths(b)
    for col, share in zip(t.columns, shares):  # Word needs the grid as well as the cells
        col.width = Mm(TEXT_WIDTH_MM * share / 100)
    size = 10 if cols <= 5 else 9 if cols <= 8 else 8
    for i, row in enumerate(rows):
        tr = t.add_row()
        _row_flag(tr, "cantSplit")
        if i == 0 and b.get("header"):
            _row_flag(tr, "tblHeader")
        for c in range(cols):
            cell = tr.cells[c]
            cell.width = Mm(TEXT_WIDTH_MM * shares[c] / 100)
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.line_spacing = 1.0
            if b["t"] == "sign" and i < len(rows) - 1:
                p.paragraph_format.keep_with_next = True
            runs = cell_runs(row[c], cols) if c < len(row) else []
            if i == 0 and b.get("header"):
                runs = [{**r, "b": True} for r in runs]
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                _shade(cell, "E9EDF2")
            _add_runs(p, runs, None if b["t"] == "sign" else size)
    gap = doc.add_paragraph()
    gap.paragraph_format.space_after = Pt(4)
    gap.paragraph_format.line_spacing = 0.7


def add_blocks(doc, blocks: list[dict]) -> None:
    for b in blocks:
        kind = b["t"]
        if kind == "break":
            doc.add_page_break()
        elif kind in ("table", "sign"):
            _add_table(doc, b)
        elif kind == "h":
            p = doc.add_heading(level=min(b.get("level", 1), 4))
            if b.get("align") in _ALIGN:
                p.alignment = _ALIGN[b["align"]]
            _add_runs(p, b["runs"])
        else:
            p = doc.add_paragraph(style="List Bullet" if b.get("list") == "bullet" else None)
            if b.get("align") in _ALIGN:
                p.alignment = _ALIGN[b["align"]]
            if b.get("indent"):
                p.paragraph_format.left_indent = Mm(7 * (b["indent"] + (1 if b.get("list") else 0)))
            if b.get("keep"):
                p.paragraph_format.keep_with_next = True
            _add_runs(p, b.get("runs", []))


def render(papers: list[Paper]) -> bytes:
    """One Word file; each paper starts a new section with its own header, letterhead and page numbers."""
    doc = Document()
    _styles(doc)
    doc.core_properties.author = papers[0].company if papers else ""
    doc.core_properties.title = papers[0].title if len(papers) == 1 else "Bid file"
    doc.core_properties.comments = ""
    for i, paper in enumerate(papers):
        section = doc.sections[0] if i == 0 else doc.add_section()
        section.page_width, section.page_height = Mm(210), Mm(297)
        section.left_margin, section.right_margin = Mm(22), Mm(20)
        section.top_margin, section.bottom_margin = Mm(20), Mm(18)
        section.header_distance, section.footer_distance = Mm(9), Mm(8)
        section.header.is_linked_to_previous = section.footer.is_linked_to_previous = False
        _header_footer(section, paper)
        add_blocks(doc, paper.blocks)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
