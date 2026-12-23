"""
Bill of quantities from a spreadsheet, whatever the layout: CPPP / GePNIC "BoQ1" sheets (title rows, a two-line
header, a row of column numbers, "RATE In Figures To be entered by the Bidder", amounts in words), state portals,
and plain department sheets. The header row is found by its words; columns are never assumed by position unless
the sheet has no header at all.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.services.money_parse import fold_digits

ITEM_RATE, PERCENTAGE, ITEM_WISE = "item_rate", "percentage", "item_wise"
_LIMIT = 10 ** 13  # NUMERIC(18,4)


@dataclass
class BoqRow:
    item_no: str | None
    description: str
    unit: str | None = None
    quantity: float | None = None
    estimated_rate: float | None = None
    amount: float | None = None
    sheet: str = ""


@dataclass
class BoqSheet:
    items: list[BoqRow] = field(default_factory=list)
    style: str | None = None  # "item_rate" | "percentage" | "item_wise"; None when the sheet does not say


_KINDS: list[tuple[str, re.Pattern]] = [(k, re.compile(p, re.I)) for k, p in (
    # Order matters: the first kind that matches a header cell wins.
    ("skip", r"in\s*words|शब्दों|item\s*code|\bmake\b|remarks?|hsn|\bgst\b|tax|currency|conversion|dsr\s*(?:code|item)|sor\s*(?:code|item)|less\s*/?\s*excess|excess"),
    ("quantity", r"quantit|\bqty|मात्रा|परिमाण"),
    ("amount", r"\bamount|\btotal|राशि|\bvalue"),
    ("rate", r"\brate|\bprice|दर\b"),
    ("unit", r"\bunits?\b|\buom\b|इकाई|यूनिट|^\s*per\s*$"),
    ("description", r"descri|particular|item\s*of\s*work|name\s*of\s*(?:the\s*)?(?:item|work)|nomenclature|specification|विवरण|कार्य\s*का|मद\s*का"),
    ("item_no", r"^\s*(?:s\.?|sl\.?|sr\.?|ser(?:ial)?\.?|item|क्र\.?|क्रम|मद)\s*(?:/|\.)?\s*(?:no|nos|number|#|सं|संख्या|क्रमांक)?\.?\s*$|\bs\.?\s*no\b|\bsl\.?\s*no|\bsr\.?\s*no|item\s*no|क्रमांक"),
)]
_BIDDER_RATE = re.compile(r"entered|bidder|quoted|to\s*be\s*(?:filled|quoted)|contractor", re.I)
_TOTAL = re.compile(r"^\s*(?:(?:grand|sub|net|gross|over\s*all)[\s-]*)?total\b|^\s*total\s*in\s*(?:figures|words)|^\s*quoted\s*rate\s*in|^\s*(?:कुल|योग|महायोग)"
                    r"|^\s*(?:amount|rate)\s*in\s*(?:words|figures)|^\s*(?:carried|brought)\s*(?:over|forward)|^\s*(?:add|less)\s*:?\s*(?:gst|cess|labour|contingenc|\d|discount)"
                    r"|^\s*say\b|^\s*c/[of]\b|^\s*b/f\b", re.I)
_STYLE = ((PERCENTAGE, re.compile(r"percentage\s*(?:rate\s*)?(?:boq|bid|tender)|percentage\s*rate|excess\s*\(\+\)|प्रतिशत\s*दर", re.I)),
          (ITEM_WISE, re.compile(r"item\s*wise\s*boq", re.I)),
          (ITEM_RATE, re.compile(r"item\s*rate\s*(?:boq|bid|tender)?", re.I)))


def _text(v: Any) -> str:
    if v is None or isinstance(v, bool):
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return " ".join(str(v).split())


def number(v: Any) -> float | None:
    """The number in a cell ("1,250.50", "100 cum", "१०० नग"); None for words, dates and blanks."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        n = float(v)
    else:
        m = re.match(r"\s*(?:rs\.?|₹|inr)?\s*(\d[\d,]*(?:\.\d+)?|\.\d+)(?![\d/.\-]*\d)", fold_digits(str(v)), re.I)
        if not m:
            return None
        n = float(m.group(1).replace(",", ""))
    return n if n == n and abs(n) < _LIMIT else None


def _header_kinds(cells: list[str]) -> dict[str, list[int]]:
    kinds: dict[str, list[int]] = {}
    for i, cell in enumerate(cells):
        if not cell or len(cell) > 160:
            continue
        for kind, pattern in _KINDS:
            if pattern.search(cell):
                kinds.setdefault(kind, []).append(i)
                break
    return kinds


def _is_header(kinds: dict[str, list[int]]) -> bool:
    return "description" in kinds and any(k in kinds for k in ("quantity", "unit", "rate", "amount"))


def _merge_header(top: list[str], below: list[str]) -> list[str]:
    """A two-line header: "Rate" over "In Figures" / "In Words". The upper label spreads over its merged columns."""
    out, last = [], ""
    for i in range(max(len(top), len(below))):
        a, b = (top[i] if i < len(top) else ""), (below[i] if i < len(below) else "")
        last = a or (last if b else "")
        out.append(f"{a or last} {b}".strip() if b else a)
    return out


def _is_sub_header(cells: list[str]) -> bool:
    filled = [c for c in cells if c]
    return bool(filled) and all(not re.search(r"\d{2,}", c) and len(c) < 80 for c in filled) and bool(
        re.search(r"figures|words|\brs\b|₹|\brate|\bamount|to be entered|अंकों|शब्दों|\bp\b", " ".join(filled), re.I))


def _is_column_numbers(cells: list[str]) -> bool:
    nums = [c for c in cells if c]
    return len(nums) >= 3 and all(re.fullmatch(r"\(?\d{1,3}\)?|[a-z]", c, re.I) for c in nums) and [
        int(re.sub(r"\D", "", c)) for c in nums if re.search(r"\d", c)] == sorted(int(re.sub(r"\D", "", c)) for c in nums if re.search(r"\d", c)) and (
        re.sub(r"\D", "", nums[0]) == "1" and re.sub(r"\D", "", nums[1]) == "2")


def _pick(columns: list[int], header: list[str], prefer) -> int | None:
    good = [c for c in columns if prefer(header[c])]
    return (good or [None])[0]


def _columns(header: list[str]) -> dict[str, int | None]:
    kinds = _header_kinds(header)
    rates = kinds.get("rate", [])
    amounts = kinds.get("amount", [])
    return {
        "item_no": (kinds.get("item_no") or [None])[0],
        "description": kinds["description"][0],
        "unit": (kinds.get("unit") or [None])[0],
        "quantity": (kinds.get("quantity") or [None])[0],
        # what the department estimates, never the blank column the bidder fills in
        "rate": _pick(rates, header, lambda h: not _BIDDER_RATE.search(h)),
        "amount": _pick(amounts, header, lambda h: not _BIDDER_RATE.search(h)),
    }


def _guess_columns(rows: list[list[Any]]) -> dict[str, int | None] | None:
    """A sheet with no header: the description is the wordiest column, then unit and numbers follow it."""
    body = [r for r in rows if sum(1 for c in r if _text(c)) >= 3]
    if len(body) < 1:
        return None
    width = max(len(r) for r in body)
    col = lambda i: [r[i] for r in body if i < len(r) and _text(r[i])]  # noqa: E731
    lengths = [sum(len(_text(c)) for c in col(i) if number(c) is None) / len(body) for i in range(width)]
    desc = max(range(width), key=lambda i: lengths[i])
    if lengths[desc] < 3:
        return None
    out: dict[str, int | None] = {"item_no": desc - 1 if desc else None, "description": desc, "unit": None,
                                  "quantity": None, "rate": None, "amount": None}
    numeric = []
    for i in range(desc + 1, width):
        cells = col(i)
        if not cells:
            continue
        if sum(number(c) is not None for c in cells) > len(cells) / 2:
            numeric.append(i)
        elif out["unit"] is None:
            out["unit"] = i
    for key, i in zip(("quantity", "rate", "amount"), numeric):
        out[key] = i
    return out if numeric else None


def _child_of(item: str | None, parent: str | None) -> bool:
    """"1.1", "1.a", "1(a)", "a)" or no number at all below "1"."""
    if not item:
        return True
    if re.fullmatch(r"\(?[a-z]{1,4}[).]?", item, re.I):
        return True
    return bool(parent) and item != parent and re.match(re.escape(parent.rstrip(".)")) + r"\s*[.(\-/]?\s*[\da-z]", item, re.I) is not None \
        and not item[len(parent.rstrip('.)')):][:1].isdigit()


def parse_sheet(rows: list[list[Any]], name: str = "") -> BoqSheet:
    """Every priced or measurable line of one sheet. Headings lend their words to the sub-items below them."""
    out = BoqSheet()
    texts = [[_text(c) for c in r] for r in rows]
    for cells in texts[:15]:
        line = " ".join(c for c in cells if c)
        out.style = out.style or next((s for s, p in _STYLE if p.search(line)), None)

    cols, start = None, 0
    for i, cells in enumerate(texts[:60]):
        if _is_header(_header_kinds(cells)):
            header = cells
            start = i + 1
            if start < len(texts) and _is_sub_header(texts[start]):
                header = _merge_header(cells, texts[start])
                start += 1
            cols = _columns(header)
            break
    if cols is None:
        cols = _guess_columns(rows)
        if cols is None:
            return out

    def at(r: int, key: str) -> Any:
        i = cols[key]
        return rows[r][i] if i is not None and 0 <= i < len(rows[r]) else None

    lines: list[tuple[BoqRow, bool]] = []  # (row, has a quantity / rate / unit of its own)
    for r in range(start, len(rows)):
        cells = texts[r]
        if not any(cells) or _is_column_numbers(cells) or _is_header(_header_kinds(cells)):
            continue
        desc, item = _text(at(r, "description")), _text(at(r, "item_no")) or None
        first = next(c for c in cells if c)
        if _TOTAL.search(desc) or _TOTAL.search(first) or not re.search(r"[^\W\d_]", desc):
            continue
        qty, rate, amount = number(at(r, "quantity")), number(at(r, "rate")), number(at(r, "amount"))
        unit = _text(at(r, "unit"))
        if cols["unit"] is None and qty is not None:  # "100 cum" in one cell
            m = re.match(r"\s*[\d,.]+\s*([^\d\s(].*)", _text(at(r, "quantity")))
            unit = m.group(1) if m else ""
        if not re.search(r"[^\W\d_]", unit):
            unit = ""
        row = BoqRow(item_no=item[:64] if item else None, description=desc, unit=unit[:64] or None, quantity=qty,
                     estimated_rate=rate or None, amount=amount or None, sheet=name)
        lines.append((row, qty is not None or bool(rate) or bool(unit)))

    headings: list[tuple[str | None, str]] = []  # (item number, words) in force
    for i, (row, measured) in enumerate(lines):
        while headings and not _child_of(row.item_no, headings[-1][0]):
            headings.pop()
        if not measured:
            below = lines[i + 1][0] if i + 1 < len(lines) else None
            if row.item_no and below is not None and _child_of(below.item_no, row.item_no):
                headings.append((row.item_no, row.description))
                continue
            if row.item_no is None:
                if row.description[:1].islower() and out.items:  # the line above, wrapped
                    out.items[-1].description += " " + row.description
                    continue
                if not row.amount:
                    continue  # a section title ("CIVIL WORKS")
        row.description = " - ".join([words for _, words in headings] + [row.description])
        out.items.append(row)
    return out


def parse_workbook(sheets: list[tuple[str, list[list[Any]]]]) -> BoqSheet:
    out = BoqSheet()
    for name, rows in sheets:
        s = parse_sheet(rows, name)
        out.items += s.items
        out.style = out.style or s.style
    return out


def read_workbook(content: bytes, legacy_xls: bool) -> list[tuple[str, list[list[Any]]]]:
    """(sheet name, rows) for every visible sheet, all rows included."""
    import io
    if legacy_xls:
        import xlrd
        book = xlrd.open_workbook(file_contents=content, on_demand=True)
        return [(sh.name, [[v if v != "" else None for v in sh.row_values(r)] for r in range(sh.nrows)])
                for sh in book.sheets() if not getattr(sh, "visibility", 0)]
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    try:
        return [(ws.title, [list(row) for row in ws.iter_rows(values_only=True)])
                for ws in wb.worksheets if ws.sheet_state == "visible"]
    finally:
        wb.close()
