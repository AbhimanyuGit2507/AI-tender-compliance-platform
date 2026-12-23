"""
Fill the blanks of a tender's own form, touching nothing else.

The tender's wording is copied as it is. Only blank marks (____, ....., [insert name], an empty table cell) are
replaced: by a confirmed value, or by a highlighted "[fill: ...]" mark the user can answer. Blanks meant for the
signing hand (date, signature, seal) or for a third party (CA, notary, bank) are left as they are.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.services.bidpack.blocks import BLANK_TEXT, run, runs_text, slug
from app.services.bidpack.fields import FIELDS, Profile, fy_label, ist_today, match_cue
from app.services.bidpack.money import dec, group
from app.services.bidpack.works import last_completed_fy, own_value, shown_name, sort_works

_BLANK = re.compile(
    r"_{3,}(?:\s?_{3,})*|(?:\.\s?){6,}|…(?:\s?…)+|-{6,}"
    r"|\[\s*(?:insert|name|address|amount|date|number|fill|mention|state|enter|specify|to\s+be\s+filled)[^\]]{0,80}\]"
    r"|<\s*(?:insert|name|address|amount|date|number|fill|mention|state|enter|specify)[^<>]{0,80}>", re.I)
_LABEL_END = re.compile(r":[-–]?(?=\s*$|\t|\s{4,})")
_HINT = re.compile(r"^\s*[(\[]\s*([^)\]]{3,90})[)\]]")
_EMPTY_CELL = re.compile(r"^[\s_.…\-–:]*$")
_SERIAL = re.compile(r"^\s*\(?[\dA-Za-z]{1,3}[.)]?\s*$")
_FY = re.compile(r"(20\d{2})\s*[-–/]\s*(?:20)?(\d{2})\b")
_ONGOING = re.compile(r"in\s+hand|on-?\s?going|(?:existing|current|present)\s+(?:commitment|work|contract|order)|in\s+progress|under\s+(?:execution|progress|construction|way)|balance|remaining|"
                      r"yet\s+to\s+be|still\s+to\s+be|to\s+be\s+completed|(?:expected|anticipated|likely|scheduled)\s+(?:date\s+of\s+)?completion|(?:%|percent\w*)\s*(?:of\s+)?(?:work\s+)?(?:completed|progress)|"
                      r"commit(?:ted|ments)\b|चालू|प्रगति|शेष", re.I)
_COMPLETED = re.compile(r"(?<!to be )\b(?:completed|executed)\b|\bsimilar\b|past\s+performance|\bexperience\b|पूर्ण|अनुभव", re.I)
# Columns of a list of running works: (attribute, header pattern), first match wins. None = only the bidder knows it.
_ONGOING_COLUMNS = [
    (None, r"balance|remaining|still\s+to|yet\s+to|outstanding|pending|left\b|%|percent|progress|paid|billed|so\s+far|up\s*to\s+date|done\b|executed|शेष"),
    ("stipulated_completion", r"stipulated|due\b|(?:date|period|time)\s+(?:of|for)\s+(?:\w+\s+)?completion|completion\s+(?:date|period)"),
]
_OPTIONAL_COLUMN = re.compile(r"^\s*(?:remarks?|if\s+any|page\s*(?:no|number)?\.?|टिप्पणी)", re.I)
# Work columns, first match wins: (attribute, header pattern)
_WORK_COLUMNS = [
    ("agreement_no", r"agreement|work\s+order|contract\s+no|loa\b|order\s+no"),
    ("start_date", r"commence|start"),
    ("stipulated_completion", r"stipulated"),
    ("completed_on", r"actual|(?:date|month|year)\s+of\s+(?:\w+\s+)?completion|completed\s+on|completion\s+date"),
    ("year", r"\byear\b"),
    ("client", r"client|employer|agency|owner|department|organi[sz]ation|authority"),
    ("value", r"value|cost|amount|\brs\b|₹"),
    ("nature", r"nature|type\s+of\s+work"),
    ("name", r"name|work|project|description|particular"),
]
_WORK_LABEL = {"agreement_no": "agreement or work order no.", "start_date": "date of start", "client": "client",
               "stipulated_completion": "stipulated date of completion", "completed_on": "actual date of completion",
               "year": "year of completion", "nature": "nature of work", "value": "value in rupees", "name": "name of work"}


def _scale(header: str) -> tuple[int, int]:
    """(divisor, decimals) for a money column headed 'Rs. in Lakh' or 'in Crore'."""
    if re.search(r"crore|\bcr\b", header, re.I):
        return 10_000_000, 2
    if re.search(r"lakh|lac\b|lacs", header, re.I):
        return 100_000, 2
    return 1, 0


def money_in(value: Any, header: str) -> str:
    div, places = _scale(header)
    return group((dec(value) or 0) / div, places)


class Filler:
    """
    Resolves blanks for one paper. `values`: field key -> text. `answers`: everything the user typed, by blank key.
    `third`: who fills the paper when it is not the bidder ("ca" | "bank" | "client" | "oem"), else None.
    `price`: the bidder's price, given only for papers in the price cover.
    """

    def __init__(self, item_id: str, values: dict[str, str], answers: dict[str, Any], profile: Profile,
                 third: str | None = None, price: dict[str, str] | None = None, due: datetime | None = None, work_years: int | None = None):
        self.item, self.values, self.answers, self.profile = item_id, values, answers, profile
        self.third, self.price = third, price or {}
        self.due = due or ist_today()
        self.works = sort_works(profile.projects, self.due, work_years)
        self.n = 0

    # ── single values ──
    def value(self, key: str) -> str:
        v = self.answers.get(key)
        return str(v).strip() if isinstance(v, str) and v.strip() else str(self.values.get(key) or "").strip()

    def get(self, key: str, label: str = "", *, multiline: bool = False, ctx: str = "", mark: str = BLANK_TEXT, **style: Any) -> dict:
        """A filled run when the value is known, else a marked blank carrying its key."""
        v = self.value(key)
        text = label or (FIELDS[key].label if key in FIELDS else "Fill this in")
        if v:
            return run(v if multiline else re.sub(r"\s*\n\s*", ", ", v), k="fill", key=key, label=text, ctx=ctx, **style)
        return run(f"{mark} [fill: {text}]", k="blank", key=key, label=text, ctx=ctx, **style)

    def amount(self, key: str, known: Any, label: str, header: str = "") -> dict:
        """An amount kept in rupees and printed in the unit the column asks for."""
        v = dec(self.answers.get(key)) if self.answers.get(key) not in (None, "") else dec(known)
        return run(money_in(v, header), k="fill", key=key, label=label) if v is not None else self.get(key, label)

    def next_key(self) -> str:
        self.n += 1
        return f"{self.item}.b{self.n}"

    # ── paragraphs ──
    def _resolve(self, before: str, after: str, mark: str, alone: bool, style: dict) -> dict | None:
        """The run that replaces one blank mark; None leaves the mark exactly as the tender printed it."""
        inner = mark.strip("[]<> ") if mark[:1] in "[<" else ""
        hint_m = _HINT.match(after)
        hint = hint_m.group(1) if hint_m else ""
        key = match_cue(inner) or match_cue(hint) or match_cue(before)
        tail = re.sub(r"[\s:.\-–(]+$", "", before)
        if key is None and re.search(r"(?:^|[\s(|])(?:name|नाम)$", tail, re.I):
            key = "signatory_name"
        if key is None and re.match(r"\s*(?:days|दिन)", after, re.I) and re.search(r"valid", before, re.I):
            key = "bid_validity_days"
        if key in ("@hand", "@third") or (key is None and alone and not inner):
            return None
        if self.price and key in (None, "emd_amount"):
            scope = f"{before[-80:]} {hint}"
            if re.search(r"\bwords\b", scope, re.I) and self.price.get("words"):
                return run(self.price["words"], k="fill", **style)
            if re.search(r"figures?|rs\.?\s*$|₹\s*$", scope, re.I) and re.search(r"total|quote|bid|offer|tender|sum|price", scope, re.I) \
                    and self.price.get("figures"):
                return run(self.price["figures"], k="fill", **style)
            if re.search(r"%|percent|above|below", scope + after[:20], re.I) and self.price.get("percent"):
                return run(self.price["percent"], k="fill", **style)
        ctx = re.sub(r"\s+", " ", f"{before[-90:]}____{after[:50]}").strip()
        if self.third and key not in ("company_name", "registered_address", "pan", "gstin", "tender_ref", "tender_title",
                                      "authority", "emd_amount", "tender_date"):
            return None
        keep = mark if inner else BLANK_TEXT
        if key:
            r = self.get(key, ctx=ctx, mark=keep, **style)
            if r.get("k") == "blank" and self.third:
                return None
            if key == "company_name" and re.search(r"M\s*/\s*s\.?\s*$", before, re.I):
                r["x"] = re.sub(r"^M\s*/\s*s\.?\s*", "", r["x"], flags=re.I)
            return r
        label = inner or hint or " ".join(re.sub(r"[_.…]{2,}|\[fill:[^\]]*\]", " ", before).split()[-7:]) or " ".join(after.split()[:6])
        label = label.strip(" ,;:-–()")[:90] or "Fill this blank"
        return self.get(self.next_key(), label, ctx=ctx, mark=keep, **style)

    def paragraph(self, runs: list[dict], next_text: str = "", cell: bool = False) -> list[dict]:
        text = runs_text(runs)
        spans = [(m.start(), m.end()) for m in _BLANK.finditer(text)]
        for m in _LABEL_END.finditer(text):
            if not any(s <= m.end() + 3 and m.end() <= e for s, e in spans) and not re.match(r"\s*[_.…\[<]", text[m.end():]):
                spans.append((m.end(), m.end()))
        if not spans:
            return runs
        styles: list[dict] = []
        for r in runs:
            styles += [{k: r[k] for k in ("b", "i", "u") if r.get(k)}] * len(r["x"])
        alone = bool(_EMPTY_CELL.match(text)) and not cell

        out: list[dict] = []

        def copy(a: int, b: int) -> None:
            while a < b:  # keep bold / italic exactly where the tender has them
                e = a
                while e < b and styles[e] == styles[a]:
                    e += 1
                out.append(run(text[a:e], **styles[a]))
                a = e

        pos = 0
        for start, end in sorted(spans):
            if start < pos:
                continue
            copy(pos, start)
            style = styles[start - 1] if start else (styles[0] if styles else {})
            before = runs_text(out)
            after = text[end:] or (f" {next_text}" if alone or next_text.lstrip()[:1] == "(" else "")
            mark = text[start:end]
            if mark:
                r = self._resolve(before, after, mark, alone, style)
                out.append(r if r else run(mark, **style))
            else:  # "PAN No.:" with nothing after it: only a fact we recognise is written there
                key = match_cue(before) or ("signatory_name" if re.search(r"(?:^|\s)(?:name|नाम)\s*:\W*$", before, re.I) else None)
                if key and key[0] != "@" and not (self.third and key not in ("company_name", "tender_ref", "tender_title")):
                    out += [run(" "), self.get(key, ctx=before[-90:], **style)]
            pos = end
        copy(pos, len(text))
        return out

    # ── tables ──
    def _works_table(self, rows: list[list[list[dict]]], header: list[str], projects: list[dict], ongoing: bool = False) -> bool:
        cols: dict[int, str] = {}
        for c, h in enumerate(header):
            if re.match(r"\s*(?:s\.?\s*(?:no|l)|sr|no\.?\s*$|#|क्र)", h, re.I):
                cols[c] = "sl"
                continue
            attr = next((a for a, rx in [*(_ONGOING_COLUMNS if ongoing else ()), *_WORK_COLUMNS] if re.search(rx, h, re.I)), None)
            if attr and attr not in cols.values():
                cols[c] = attr
        if "name" not in cols.values() or not {"client", "value"} & set(cols.values()):
            return False
        empty = [i for i in range(1, len(rows)) if all(_EMPTY_CELL.match(runs_text(c)) or _SERIAL.match(runs_text(c)) for c in rows[i])]
        # A row that only numbers the columns (1 2 3 4 ...) belongs to the printed form.
        empty = [i for i in empty if not (sum(bool(runs_text(c).strip()) for c in rows[i]) >= max(3, len(header) - 1))]
        if not empty or not projects:
            return False
        while len(empty) < len(projects):
            rows.append([[] for _ in header])
            empty.append(len(rows) - 1)
        for n, (i, p) in enumerate(zip(empty, projects), 1):
            rows[i] = [self._work_cell(p, cols.get(c), header[c], n, rows[i][c] if c < len(rows[i]) else [])
                       for c in range(len(header))]
        return True

    def _work_cell(self, p: dict, attr: str | None, header: str, n: int, old: list[dict]) -> list[dict]:
        if attr == "sl":
            return old if runs_text(old).strip() else [run(str(n))]
        if attr is None:
            return old if _OPTIONAL_COLUMN.match(header) else [self.get(f"works.{p['id']}.{slug(header, 24)}", f"{header.strip()} for {p['name'][:50]}")]
        return [self.work_value(p, attr, header)]

    def work_value(self, p: dict, attr: str, header: str = "") -> dict:
        """One fact of one completed work, or a blank that is remembered for the next bid."""
        v = p.get(attr) or (p.get("completion_date") if attr == "completed_on" else None)
        if attr == "value":
            key, own, what = own_value(p)
            cell = self.amount(key, own, f"{what} for {p['name'][:50]}", header)
            return {**cell, "x": f"{cell['x']} (our share)"} if p.get("role") == "jv" and cell.get("k") == "fill" else cell
        if attr == "name":
            return run(shown_name(p), k="fill")
        if v:
            return run(str(v), k="fill")
        return self.get(f"works.{p['id']}.{attr}", f"{_WORK_LABEL[attr].capitalize()} for {p['name'][:50]}")

    def _turnover_table(self, rows: list[list[list[dict]]], header: list[str]) -> bool:
        year_c = next((i for i, h in enumerate(header) if re.search(r"year|वर्ष", h, re.I)), None)
        amt_c = next((i for i, h in enumerate(header) if i != year_c and re.search(r"turn\s*-?over|receipts|टर्नओवर|कारोबार", h, re.I)), None)
        if year_c is None or amt_c is None:
            return False
        by_year = {int(t["year"]): t["value"] for t in self.profile.turnovers}
        # A row with no year printed takes the last completed years in order, whether or not we know the turnover.
        spare = [last_completed_fy(self.due) - n for n in range(len(rows))] if by_year else []
        done = False
        for row in rows[1:]:
            if len(row) <= max(year_c, amt_c) or not _EMPTY_CELL.match(runs_text(row[amt_c])):
                continue
            label = runs_text(row[year_c])
            m = _FY.search(label)
            if m:
                year = int(m.group(1)) + 1
            elif _EMPTY_CELL.match(label) and spare:
                year = int(spare.pop(0))
                row[year_c] = [run(fy_label(year), k="fill")]
            else:
                continue
            row[amt_c] = [self.amount(f"turnover.fy{year}", by_year.get(year), f"Turnover for {fy_label(year)}, in rupees", header[amt_c])]
            done = True
        return done

    def table(self, b: dict, context: str = "") -> dict:
        rows = [[list(c) for c in r] for r in b["rows"]]
        cols = max((len(r) for r in rows), default=0)
        rows = [r + [[] for _ in range(cols - len(r))] for r in rows]
        header = [runs_text(c).replace("\n", " ") for c in rows[0]] if rows else []
        out = {**b, "rows": rows}
        filled_header = sum(1 for h in header if h.strip()) >= max(2, cols - 1)
        if filled_header and len(rows) > 1 and cols >= 2:
            if self._turnover_table(rows, header):
                self._cells(rows, header, cols)
                return out
            heads = " ".join(header)
            ongoing, done = _ONGOING.search(heads) or _ONGOING.search(context), _COMPLETED.search(context)
            typed = isinstance(self.answers.get(f"{self.item}.t{self.n + 1}"), (list, str))
            if not ongoing:
                if self._works_table(rows, header, self.works.completed):
                    return out
            elif not typed and (_ONGOING.search(heads) or not done) and self._works_table(rows, header, self.works.in_hand, ongoing=True):
                self.n += 1
                return out
        if self.third:
            return out
        # A list the bidder writes: a header and rows that are all empty.
        empty = [i for i in range(1, len(rows)) if all(
            _EMPTY_CELL.match(runs_text(c)) or (j == 0 and _SERIAL.match(runs_text(c))) for j, c in enumerate(rows[i]))]
        if filled_header and cols >= 3 and empty and len(empty) >= len(rows) - 2:
            self._grid(rows, header, empty)
            return out
        self._cells(rows, header if filled_header else [], cols)
        return out

    def _grid(self, rows: list, header: list[str], empty: list[int]) -> None:
        names = [h.strip() for h in header]
        numbered = bool(re.match(r"\s*(?:s\.?\s*(?:no|l)|sr|no\.?\s*$|#|क्र)", names[0], re.I))
        want = names[1:] if numbered else names
        self.n += 1
        key = f"{self.item}.t{self.n}"
        given = self.answers.get(key)
        label = "List: " + ", ".join(w[:30] for w in want[:4])
        mark = {"key": key, "label": label, "columns": [w[:60] for w in want]}
        if isinstance(given, list) and given:
            while len(empty) < len(given):
                rows.append([[] for _ in names])
                empty.append(len(rows) - 1)
            for n, (i, vals) in enumerate(zip(empty, given), 1):
                cells = [[run(str(v), k="fill", **mark)] if str(v or "").strip() else [] for v in list(vals)[:len(want)]]
                cells += [[] for _ in range(len(want) - len(cells))]
                rows[i] = ([[run(str(n))]] if numbered else []) + cells
            return
        if isinstance(given, str) and given.strip():
            rows[empty[0]][1 if numbered else 0] = [run(given.strip(), k="fill", **mark)]
            return
        rows[empty[0]][1 if numbered else 0] = [
            run(f"{BLANK_TEXT} [fill: {label}]", k="blank", **mark)]

    def _cells(self, rows: list, header: list[str], cols: int) -> None:
        for i, row in enumerate(rows):
            texts = [runs_text(c) for c in row]
            for c in range(cols):
                if any(r.get("k") for r in row[c]):
                    continue  # already filled or marked
                if texts[c].strip() and not _EMPTY_CELL.match(texts[c]):
                    row[c] = self.paragraph(row[c], cell=True)
                    continue
                if (header and i == 0) or c == 0:
                    continue
                left = next((texts[j] for j in range(c - 1, -1, -1)
                             if not _EMPTY_CELL.match(texts[j]) and not _SERIAL.match(texts[j])), "")
                if not left or (header and _OPTIONAL_COLUMN.match(header[c])):
                    continue
                key = match_cue(left)
                if key in ("@hand", "@third") or self.third:
                    if self.third and key in ("company_name", "tender_ref", "tender_title") and self.value(key):
                        row[c] = [self.get(key)]
                    continue
                if key is None and re.fullmatch(r"\W*(?:\d+\W+)?name\W*", left, re.I):
                    key = "signatory_name"
                label = re.sub(r"\s+", " ", left).strip(" :-–")[:90]
                if header and cols > 2 and header[c].strip():
                    label = f"{header[c].strip()[:40]}: {label[:60]}"
                    key = None if key and not re.search(r"detail|particular|information", header[c], re.I) else key
                row[c] = [self.get(key, ctx=label) if key else self.get(self.next_key(), label)]

    # ── whole paper ──
    def fill(self, blocks: list[dict], context: str = "") -> list[dict]:
        out = []
        for i, b in enumerate(blocks):
            if b["t"] == "table":
                # The heading just above a list says what goes in it better than the title of the whole paper.
                above = " ".join(runs_text(x["runs"]) for x in blocks[max(0, i - 2):i] if x["t"] in ("p", "h"))
                out.append(self.table(b, above if _ONGOING.search(above) or _COMPLETED.search(above) else f"{context} {above}"))
            elif b["t"] in ("p", "h"):
                nxt = next((runs_text(x["runs"]) for x in blocks[i + 1:i + 2] if x["t"] in ("p", "h")), "")
                out.append({**b, "runs": self.paragraph(b["runs"], nxt)})
            else:
                out.append(b)
        return out
