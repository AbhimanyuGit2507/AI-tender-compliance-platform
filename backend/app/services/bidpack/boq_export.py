"""The priced BOQ as Excel: the user's own sheet with the rates put in, or a clean schedule when there is no sheet to fill."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from typing import Any

import openpyxl
import structlog
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from app.services.office_files import open_xlsx
from app.services.bidpack.boq_pricing import is_heading, line_amount, rate_per
from app.services.bidpack.money import dec

logger = structlog.get_logger(__name__)
_QUOTED = re.compile(r"(?:quoted?|offer(?:ed)?|tendered|bidder|contractor|to\s+be\s+(?:entered|filled|quoted))", re.I)
_NOT_QUOTED = re.compile(r"estimat|\bSOR\b|\bDSR\b|schedule\s+rate|departmental|\bNIT\b\s+rate", re.I)
_RATE = re.compile(r"\brate|\bprice\b|दर", re.I)
_AMOUNT = re.compile(r"\bamount|\btotal\b|राशि", re.I)
_DESC = re.compile(r"description|particular|item\s+of\s+work|nature\s+of\s+work|\bwork\b|विवरण", re.I)
_QTY = re.compile(r"\bq(?:uanti)?ty\b|मात्रा", re.I)


@dataclass
class Filled:
    content: bytes
    filled: int
    not_found: list[str]   # item numbers whose row was not in the sheet
    converted: bool        # an old .xls was rewritten as .xlsx


def _norm(v: Any) -> str:
    return re.sub(r"\W+", "", str(v or ""), flags=re.U).lower()


def _open(filename: str, content: bytes) -> tuple[Any, bool]:
    if content[:4] == b"PK\x03\x04":
        return open_xlsx(content, keep_vba=filename.lower().endswith(".xlsm")), False
    import xlrd

    old = xlrd.open_workbook(file_contents=content)
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for sh in old.sheets():
        ws = wb.create_sheet(sh.name[:31])
        for r in range(sh.nrows):
            for c in range(sh.ncols):
                v = sh.cell_value(r, c)
                if v != "":
                    ws.cell(r + 1, c + 1, v)
                    if isinstance(v, str):
                        ws.cell(r + 1, c + 1).data_type = "s"  # text that starts with "=" stays text, never a live formula
                    if isinstance(v, str) and len(v) > 40:
                        ws.cell(r + 1, c + 1).alignment = Alignment(wrap_text=True, vertical="top")
        for r1, r2, c1, c2 in getattr(sh, "merged_cells", []):
            ws.merge_cells(start_row=r1 + 1, end_row=r2, start_column=c1 + 1, end_column=c2)
    return wb, True


def _columns(ws: Any) -> tuple[int, dict[str, int]] | None:
    """(header row, {"desc", "qty", "rate", "amount"}) of a BOQ sheet that has a column for the bidder's rate."""
    for r in range(1, min(ws.max_row, 40) + 1):
        heads = {c: str(ws.cell(r, c).value or "") for c in range(1, min(ws.max_column, 60) + 1)}
        cols: dict[str, int] = {}
        for c, h in heads.items():
            if not h or len(h) > 200:
                continue
            if "desc" not in cols and _DESC.search(h) and not _RATE.search(h) and not _AMOUNT.search(h):
                cols["desc"] = c
            elif "qty" not in cols and _QTY.search(h):
                cols["qty"] = c
        rates = [c for c, h in heads.items() if _RATE.search(h) and not _NOT_QUOTED.search(h) and not (_AMOUNT.search(h) and not _QUOTED.search(h)) and not re.search(r"words", h, re.I)]
        rates.sort(key=lambda c: (not _QUOTED.search(heads[c]), c))
        if "desc" in cols and "qty" in cols and rates:
            cols["rate"] = rates[0]
            amount = [c for c, h in heads.items() if _AMOUNT.search(h) and c != rates[0] and not _NOT_QUOTED.search(h) and not re.search(r"words", h, re.I) and c > rates[0]]
            if amount:
                cols["amount"] = amount[0]
            return r, cols
    return None


def _is_formula(cell: Any) -> bool:
    return isinstance(cell.value, str) and cell.value.startswith("=")


def fill_original(filename: str, content: bytes, items: list[Any]) -> Filled | None:
    """The user's workbook with their rates written in the bidder's column. Nothing else is changed. None if it cannot be done."""
    priced = [i for i in items if not is_heading(i) and dec(i.quoted_rate) is not None]
    if not priced:
        return None
    try:
        wb, converted = _open(filename, content)
    except Exception as exc:
        logger.info("boq_original_unreadable", filename=filename[:80], error=str(exc)[:120])
        return None
    waiting: dict[str, list[Any]] = {}
    for i in priced:
        waiting.setdefault(_norm(i.description), []).append(i)
    filled = 0
    for ws in wb.worksheets:
        found = _columns(ws)
        if not found:
            continue
        head, cols = found
        for r in range(head + 1, ws.max_row + 1):
            queue = waiting.get(_norm(ws.cell(r, cols["desc"]).value))
            if not queue:
                continue
            qty = dec(ws.cell(r, cols["qty"]).value)
            item = next((i for i in queue if dec(i.quantity) == qty or (qty is not None and dec(i.quantity) is not None and abs(dec(i.quantity) - qty) < dec("0.001"))), None)
            cell = ws.cell(r, cols["rate"])
            if item is None or _is_formula(cell) or type(cell).__name__ == "MergedCell":
                continue
            cell.value = float(item.quoted_rate)
            if "amount" in cols:
                out = ws.cell(r, cols["amount"])
                if not _is_formula(out) and type(out).__name__ != "MergedCell":
                    amount = line_amount(item.quoted_rate, item.quantity, rate_per(item))
                    out.value = float(amount) if amount is not None else None
            queue.remove(item)
            filled += 1
    if not filled:
        return None
    buf = io.BytesIO()
    wb.save(buf)
    return Filled(buf.getvalue(), filled, [str(i.item_no or i.description[:30]) for q in waiting.values() for i in q], converted)


def _text(v: Any) -> Any:
    """Text from a tender file must never run as a formula in the user's Excel."""
    return "'" + v if isinstance(v, str) and v[:1] in "=+-@" and dec(v) is None else v


def new_workbook(tender: Any, items: list[Any], c: dict) -> bytes:
    """Our own layout, with live formulas. A missing rate stays an empty, highlighted cell."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Schedule of Rates (BOQ)"
    dark, head_font = PatternFill("solid", fgColor="0B1F33"), Font(name="Arial", size=10, bold=True, color="FFFFFF")
    side = Side(style="thin", color="CBD5E1")
    box, missing, changed = Border(left=side, right=side, top=side, bottom=side), PatternFill("solid", fgColor="FFF176"), PatternFill("solid", fgColor="FEF3C7")
    ws["A1"], ws["A2"] = _text(f"Bill of Quantities: {tender.title}"), _text(f"Tender No.: {tender.reference_no or 'not stated'}    {tender.authority or ''}")
    ws["A1"].font, ws["A2"].font = Font(name="Arial", size=13, bold=True), Font(name="Arial", size=10, color="64748B")
    ws.append([])
    ws.append(["Item No.", "Description", "Unit", "Quantity", "Estimated Rate (Rs.)", "Estimated Amount (Rs.)", "Your Rate (Rs.)", "Your Amount (Rs.)", "Remarks"])
    for cell in ws[4]:
        cell.font, cell.fill, cell.border = head_font, dark, box
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    n = lambda v: float(v) if dec(v) is not None else None  # noqa: E731
    by_item = c["basis"] == "item"
    for r, it in enumerate(items, 5):
        head = is_heading(it)
        est = n(it.amount) if dec(it.amount) is not None else (f"=D{r}*E{r}" if n(it.estimated_rate) is not None and n(it.quantity) is not None else None)
        rate = n(it.quoted_rate) if by_item else None
        yours = None if head or not by_item else f'=IF(G{r}="","",ROUND(D{r}*G{r}{f"/{per}" if (per := rate_per(it)) > 1 else ""},2))' if n(it.quantity) is not None else rate
        row = [it.item_no, it.description, it.unit, n(it.quantity), n(it.estimated_rate), est, rate, yours, it.remarks or ("Changed by corrigendum" if it.is_modified_by_corrigendum else None)]
        for k, v in enumerate(row, 1):
            cell = ws.cell(r, k, v if k == 8 or k == 6 else _text(v))
            cell.border, cell.font = box, Font(name="Arial", size=10, bold=head)
            cell.alignment = Alignment(vertical="top", wrap_text=k in (2, 9))
            if 4 <= k <= 8:
                cell.number_format = "#,##0.00"
            if it.is_modified_by_corrigendum:
                cell.fill = changed
        if by_item and not head and rate is None:
            ws.cell(r, 7).fill = missing
    last = 4 + len(items)
    if items:
        ws.cell(last + 1, 2, "Total")
        ws.cell(last + 1, 6, f"=SUM(F5:F{last})")
        if by_item:
            ws.cell(last + 1, 8, f"=SUM(H5:H{last})")
        for k in (2, 6, 8):
            ws.cell(last + 1, k).font, ws.cell(last + 1, k).number_format = Font(name="Arial", size=10, bold=True), "#,##0.00"
    if c["quoted_words"] and c["complete"]:
        ws.cell(last + 3, 2, c["quoted_words"]).alignment = Alignment(wrap_text=True)
    for col, width in zip("ABCDEFGHI", (10, 60, 10, 12, 16, 18, 16, 18, 24)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "C5"
    ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 1, 0
    ws.sheet_properties.pageSetUpPr = openpyxl.worksheet.properties.PageSetupProperties(fitToPage=True)
    ws.print_title_rows = "4:4"

    s = wb.create_sheet("Margin Summary")
    s.append(["For your own use. Do not upload this sheet.", None])
    label = {"item": "Item rate", "percentage": "Percentage rate", "lump_sum": "Lump sum"}[c["basis"]]
    rows: list[tuple[str, Any]] = [("Way of quoting", label), ("Estimate (Rs.)", n(c["estimate"])), ("Your price (Rs.)", n(c["quoted"])),
                                   ("Above / below the estimate (%)", n(c["percent"])), ("Items without a rate", len(c["missing"])), ("In words", c["quoted_words"])]
    g = c["gst"]
    if g["amount"]:
        rows += [(f"GST at {g['percent']}% ({'extra' if g['mode'] == 'extra' else 'already in your price'}) (Rs.)", n(g["amount"])), ("Price with GST (Rs.)", n(g["total"]))]
    if b := c["break_even"]:
        rows += [("Your direct cost (Rs.)", n(b["direct"])), ("Overhead (Rs.)", n(b["overhead"])), ("Break-even price (Rs.)", n(b["break_even"])), ("Price with your margin (Rs.)", n(b["target"]))]
        if "profit" in b:
            rows.append(("Left after cost at your price (Rs.)", n(b["profit"])))
    for a, v in rows:
        s.append([a, v])
        s.cell(s.max_row, 2).number_format = "#,##0.00" if isinstance(v, float) else "General"
        s.cell(s.max_row, 2).alignment = Alignment(wrap_text=True, horizontal="left")
    s["A1"].font = Font(bold=True)
    s.column_dimensions["A"].width, s.column_dimensions["B"].width = 44, 60
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
