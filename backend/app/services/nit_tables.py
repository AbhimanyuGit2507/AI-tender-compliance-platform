"""
Tables of a notice as (heading, value) pairs. No AI. From the cells the PDF reader found, or, when a page keeps its
columns only by spaces, from what stands above a value in the same column.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

Rows = list[list[str | None]]


@dataclass(frozen=True)
class Cell:
    label: str
    value: str
    row: str           # the other words of the row: "Total", "Lot 2", the name of the work
    rows: int = 1      # how many rows of the table have a value in this column


def _tidy(cell: str | None) -> str:
    return " ".join((cell or "").split())


def _is_count(cells: list[str]) -> bool:
    """The row that only numbers the columns: 1. 2 3 4."""
    nums = [int(m.group(1)) for c in cells if c and (m := re.fullmatch(r"\(?(\d{1,2})[.)]?", c))]
    return len(nums) >= 3 and nums == list(range(nums[0], nums[0] + len(nums))) and len(nums) >= len([c for c in cells if c])


def cells_of(rows: Rows) -> list[Cell]:
    """Every value of a table with what heads its column; a table of two columns is read as label and value."""
    table = [cells for row in rows if any(cells := [_tidy(c) for c in row]) and not _is_count(cells)]
    out: list[Cell] = []
    for cells in table:  # "3 | Tender submission due date | : | 21/11/2023 @ 15:00"
        filled = [c for c in cells if c and c not in (":", "-", ":-")]
        if filled and re.fullmatch(r"\(?(?:\d{1,2}|[ivx]+|[a-z])[.)]*", filled[0], re.I):
            filled = filled[1:]
        if len(filled) == 2:
            out.append(Cell(filled[0], filled[1], ""))
    if len(table) < 2:
        return out
    head, body = table[0], table[1:]
    if any(re.search(r"\d[\d,]{3,}|\d\.\d\d\b", c) for c in head):
        return out  # the first row already holds values: no heading
    for i, label in enumerate(head):
        values = [(row[i], row) for row in body if i < len(row) and row[i]]
        if label:
            out += [Cell(label, v, " ".join(c for j, c in enumerate(row) if j != i and c), len(values)) for v, row in values]
    return out


# ── Columns kept by spaces ───────────────────────────────────────────

_SEGMENT = re.compile(r"\S+(?: \S+)*")
Segment = tuple[int, int, str]


def _segments(line: str) -> list[Segment]:
    return [(m.start(), m.end(), m.group()) for m in _SEGMENT.finditer(line)]


def _meets(a: Segment, b: Segment, slack: int = 2) -> bool:
    return a[0] < b[1] + slack and b[0] < a[1] + slack


def spaced_cells(page: str, reach: int = 14) -> list[Cell]:
    """A figure of a spaced table with the words above it in its own column ("Earnest / Money / (in Rs.)" over 10,75,400/-)."""
    lines = [_segments(ln.expandtabs()) for ln in page.split("\n")]
    out: list[Cell] = []
    for i, line in enumerate(lines):
        if len(line) < 2:
            continue
        for seg in line:
            if not re.fullmatch(r"(?:rs\.?|₹|inr)?\s*\d[\d,]*(?:\.\d+)?\s*(?:/-)?(?:\s*(?:lakhs?|lacs?|crores?|cr\.?))?", seg[2], re.I) or not re.search(r"\d{3}|rs|₹|\d\.\d", seg[2], re.I):
                continue
            head: list[str] = []
            blank = 0
            for above in reversed(lines[max(0, i - reach):i]):
                if not above:
                    blank += 1
                    if blank > 2:
                        break
                    continue
                blank = 0
                if len(above) == 1 and above[0][1] - above[0][0] > 70:
                    break  # running text: the table starts below it
                over = [s for s in above if _meets(s, seg)]
                if len(over) == 1 and not re.fullmatch(r"\(?\d{1,2}[.)]?", over[0][2]):
                    head.insert(0, over[0][2])
            value = seg[2]
            if i + 1 < len(lines) and (unit := [s[2] for s in lines[i + 1] if _meets(s, seg) and re.fullmatch(r"(?:lakhs?|lacs?|crores?)\.?", s[2], re.I)]):
                value += f" {unit[0]}"
            if head:
                out.append(Cell(" ".join(head), value, " ".join(s[2] for s in line if s is not seg)))
    return out


def column_text(page: str, at: int, reach: int = 12) -> str | None:
    """The words of the column that holds position `at`, above and below it. None when its line is not split in columns."""
    lines = page.split("\n")
    n = page.count("\n", 0, at)
    own = _segments(lines[n])
    col = at - (page.rfind("\n", 0, at) + 1)
    seg = next((s for s in own if s[0] <= col < s[1]), None)
    if seg is None or len(own) < 2:
        return None
    words = [seg[2]]
    for step in (-1, 1):
        lo, hi, blank = seg[0], seg[1], 0
        for k in range(1, reach + 1):
            if not 0 <= n + step * k < len(lines):
                break
            line = _segments(lines[n + step * k])
            hits = [s for s in line if _meets(s, (lo, hi, ""), 0)]
            if not hits:
                blank += 1
                if blank > 2:
                    break
                continue
            blank = 0
            if len(hits) > 1 or hits[0][1] - hits[0][0] > 3 * (seg[1] - seg[0]) + 20:
                break
            words = [hits[0][2], *words] if step < 0 else [*words, hits[0][2]]
    return " ".join(words)
