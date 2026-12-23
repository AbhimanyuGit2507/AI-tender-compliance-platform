"""Blocks → PDF without an office suite on the server. The PDF library shapes Devanagari itself."""
from __future__ import annotations

import html
import io

import pymupdf

from app.services.bidpack.render_docx import Paper, cell_runs, column_widths, letterhead_parts

A4 = pymupdf.paper_rect("a4")
LEFT, RIGHT, TOP, BOTTOM = 62, 57, 62, 56
_CSS = """
body{margin:0;font-family:serif;font-size:11pt;line-height:1.3;color:#000}
h1{font-size:13.5pt;margin:4pt 0 7pt 0} h2{font-size:12pt;margin:9pt 0 5pt 0}
h3{font-size:11pt;margin:8pt 0 4pt 0} h4{font-size:11pt;font-style:italic;margin:8pt 0 4pt 0}
p{margin:0 0 6pt 0} table{border-collapse:collapse;width:100%;margin:4pt 0 8pt 0}
.g td,.g th{border:0.7px solid #333;padding:3pt 5pt;vertical-align:top}
.n td{padding:2pt 5pt;vertical-align:top}
"""
_ALIGN = {"c": "center", "r": "right", "j": "justify"}


def _runs(runs: list[dict]) -> str:
    out = []
    for r in runs:
        t = html.escape(r["x"]).replace("\n", "<br/>").replace("  ", "&nbsp; ")
        if r.get("k") == "blank":
            t = f'<span style="background-color:#fff176">{t}</span>'
        for flag, tag in (("b", "b"), ("i", "i"), ("u", "u")):
            if r.get(flag):
                t = f"<{tag}>{t}</{tag}>"
        out.append(t)
    return "".join(out) or "&nbsp;"


def _table(b: dict) -> str:
    rows, shares = b["rows"], column_widths(b)
    cols = len(shares)
    size = 11 if b["t"] == "sign" else 9.5 if cols <= 5 else 8.5 if cols <= 8 else 7.5
    points = A4.width - LEFT - RIGHT - 4
    out = [f'<table class="{"g" if b.get("borders", True) else "n"}" style="font-size:{size}pt">']
    for i, row in enumerate(rows):
        head = i == 0 and b.get("header")
        out.append("<tr>")
        for c in range(cols):
            cell = _runs(cell_runs(row[c], cols)) if c < len(row) and row[c] else "&nbsp;"
            style = f"width:{points * shares[c] / 100 - 11:.0f}pt" + (";background-color:#e9edf2;text-align:center" if head else "")
            out.append(f'<td style="{style}">{"<b>" + cell + "</b>" if head else cell}</td>')
        out.append("</tr>")
    return "".join(out) + "</table>"


def to_html(blocks: list[dict]) -> str:
    out: list[str] = []
    for b in blocks:
        kind = b["t"]
        align = f"text-align:{_ALIGN[b['align']]}" if b.get("align") in _ALIGN else ""
        if kind == "break":
            out.append('<p style="page-break-before:always;margin:0"></p>')
        elif kind in ("table", "sign"):
            out.append(_table(b))
        elif kind == "h":
            level = min(b.get("level", 1), 4)
            out.append(f'<h{level} style="{align}">{_runs(b["runs"])}</h{level}>')
        else:
            indent = 16 * b.get("indent", 0)
            text = _runs(b.get("runs", []))
            if b.get("list") == "bullet":
                indent, text = indent + 16, "•&nbsp; " + text
            out.append(f'<p style="margin-left:{indent}pt;{align}">{text}</p>')
    return f"<html><head><style>{_CSS}</style></head><body>{''.join(out)}</body></html>"


def _fit_image(page, data: bytes, rect: pymupdf.Rect) -> None:
    page.insert_image(rect, stream=data, keep_proportion=True)


def _image_height(data: bytes, width: float, limit: float) -> float:
    pix = pymupdf.Pixmap(data)
    return min(limit, width * pix.height / max(pix.width, 1))


def render(paper: Paper) -> bytes:
    lh = letterhead_parts(paper.letterhead)
    width = A4.width - LEFT - RIGHT
    top, bottom = TOP, BOTTOM
    try:
        if lh.get("header_image"):
            head_h = _image_height(lh["header_image"], width, 130)
            top = 24 + head_h + 26
        if lh.get("footer_image"):
            foot_h = _image_height(lh["footer_image"], width, 80)
            bottom = 34 + foot_h + 8
    except Exception:  # unreadable letterhead image: print without it
        lh.pop("header_image", None)
        lh.pop("footer_image", None)
        top, bottom = TOP, BOTTOM
    if lh.get("header_text"):
        top = 92
    if lh.get("footer_text"):
        bottom = 70

    story = pymupdf.Story(to_html(paper.blocks))
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    where = pymupdf.Rect(LEFT, top, A4.width - RIGHT, A4.height - bottom)
    more = 1
    while more:
        dev = writer.begin_page(A4)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()

    doc = pymupdf.open(stream=buf.getvalue(), filetype="pdf")
    grey = (0.35, 0.35, 0.35)
    for i, page in enumerate(doc, 1):
        y = 40.0
        if lh.get("header_image"):
            _fit_image(page, lh["header_image"], pymupdf.Rect(LEFT, 24, A4.width - RIGHT, 24 + head_h))
            y = 24 + head_h + 14
        elif lh.get("header_text"):
            _text(page, pymupdf.Rect(LEFT, 22, A4.width - RIGHT, 46), lh["header_text"], 15, "center", bold=True)
            if lh.get("header_subtext"):
                _text(page, pymupdf.Rect(LEFT, 44, A4.width - RIGHT, 60), lh["header_subtext"], 9, "center")
            page.draw_line((LEFT, 63), (A4.width - RIGHT, 63), color=grey, width=0.6)
            y = 76
        if paper.tender_ref:
            _text(page, pymupdf.Rect(LEFT, y - 10, A4.width - RIGHT, y + 6), f"Tender No.: {paper.tender_ref}", 8.5, color="#555")
        fy = A4.height - 30
        if lh.get("footer_image"):
            _fit_image(page, lh["footer_image"], pymupdf.Rect(LEFT, fy - 6 - foot_h, A4.width - RIGHT, fy - 6))
        elif lh.get("footer_text"):
            page.draw_line((LEFT, fy - 26), (A4.width - RIGHT, fy - 26), color=grey, width=0.6)
            _text(page, pymupdf.Rect(LEFT, fy - 24, A4.width - RIGHT, fy - 6), lh["footer_text"], 8.5, "center")
        _text(page, pymupdf.Rect(LEFT, fy - 4, A4.width - RIGHT - 90, fy + 12), paper.company, 8.5, color="#555")
        _text(page, pymupdf.Rect(A4.width - RIGHT - 90, fy - 4, A4.width - RIGHT, fy + 12), f"Page {i} of {len(doc)}", 8.5, "right", color="#555")
    doc.set_metadata({"title": paper.title, "author": paper.company, "producer": "", "creator": ""})
    out = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return out


def _text(page, rect, text: str, size: float, align: str = "left", bold: bool = False, color: str = "#000") -> None:
    if text:
        body = html.escape(text).replace("\n", " · ")
        page.insert_htmlbox(rect, f'<div style="font-family:serif;font-size:{size}pt;text-align:{align};color:{color};'
                                  f'font-weight:{"bold" if bold else "normal"}">{body}</div>', scale_low=0.4)
