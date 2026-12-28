"""
The changes of a corrigendum that lose a bid when they are missed (dates, EMD, estimate, tender fee), found by rule in its own
words. They stand beside the AI's list (services/corrigendum_detector.py). A line that leaves any doubt which value is new
gives nothing: a wrong date is worse than none.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.services.corrigendum_apply import BY_KEY, FIELDS, Field, current_value, field_of, read_value
from app.services.dates_parse import find_dates as find_times
from app.services.dates_parse import fold_digits
from app.services.money_parse import find_amounts
from app.services.nit_facts import _CONCESSION, LABELS, _labels

FIELD_OF_LABEL = {"closing": "closing_at", "opening": "bid_opening_date", "emd": "emd_inr", "estimated": "estimated_value_inr", "fee": "tender_fee_inr"}
_CHANGED_RE = re.compile(
    r"\b(?:extend|revis|postpon|preponed|reschedul|amend|chang|modif|correct|enhanc|increas|reduc|decreas|substitut|replac)\w*|\bread\b|\bin\s+(?:place|lieu)\s+of\b|\binstead\s+of\b|"
    r"संशोधित|बढ़ा|बढा|परिवर्तित|के\s+स्थान\s+पर|वाढव|सुधारित|ऐवजी|લંબાવ|સુધાર|ને\s+બદલે", re.I)
_DOUBT_RE = re.compile(r"\b(?:not|never|no\s+(?:further|change)|unchanged|if|unless|may\s+be\s+extended|request(?:s|ed)?\s+(?:for|to)|in\s+case|proposed|likely)\b|नहीं|नाही|નહીં|यदि", re.I)
_STARTS_RE = re.compile(r"^\W*(?:\(?(?:\d{1,2}|[ivx]{1,4}|[a-z])[.)]\s|[•▪*-]\s)", re.I)
_HEADING_RE = re.compile(r"^\W*(?:corrigend\w+|addend\w+|amendment|notice|शुद्धि\s*-?\s*पत्र|शुद्धिपत्रक|સુધારા\w*)\b.{0,40}$", re.I)
_REFERENCE_RE = re.compile(r"\b(?:dated|dt|date)\b\W{0,4}$|दिनांक\W{0,3}$", re.I)


@dataclass(frozen=True)
class RuleChange:
    field: Field
    old: Any
    new: Any
    quote: str


def _pieces(text: str) -> list[str]:
    """One statement each: up to a full stop, an empty line, a numbered line, or a line that names another detail."""
    out: list[list[str]] = [[]]
    for line in text.split("\n"):
        line = line.strip()
        names = [a for a, _, _ in _labels(line, LABELS)] + [m.start() for f in FIELDS if (m := f.pattern.search(line))]
        starts = bool(_STARTS_RE.match(line) or out[-1] and _HEADING_RE.match(out[-1][-1])) or bool(line[:1].isupper() or not line[:1].isascii()) and min(names, default=99) < 25
        if (not line or starts) and out[-1]:
            out.append([])
        if line:
            out[-1].append(line)
    pieces = []
    for lines in out:
        joined = " ".join(lines)
        pieces += [p.strip() for p in re.split(r"(?<!\bNo\.)(?<!\bRs\.)(?<!\bdt\.)(?<!\bhrs\.)(?<=[a-zA-Z)\u0900-\u0aff0-9][.;।])\s+(?=[A-Z\u0900-\u0aff(\"“])", joined) if p.strip()]
    return pieces


def _parts(piece: str) -> list[str]:
    """"... submission is extended to 28.02.2027 and the bids will be opened on 01.03.2027": each date with its own words."""
    at = [a for a, _, k in _labels(piece, ("closing", "opening")) if k == "opening"]
    if not at or not _labels(piece[:at[0]], ("closing",)):
        return [piece]
    return [piece[:at[0]], piece[at[0]:]]


def _without_references(text: str) -> str:
    """Without the date of the notice itself: "NIT No. 5 dated 05.01.2027"."""
    t = fold_digits(text)
    for w in find_times(t):
        if _REFERENCE_RE.search(t[:w.start]) and re.search(r"\b(?:nit|tender|notice|no|number|corrigend\w*|letter|memo)\b[^,;]{0,40}$|\bdt\W{0,3}$", t[:w.start], re.I):
            t = t[:w.start] + " " * (w.end - w.start) + t[w.end:]
    return re.sub(r"\b(?:dated|dt)\b\.?(?=\s{6,})", lambda m: " " * len(m.group()), t)


def _current_first(field: Field, part: str, old: Any) -> bool:
    """A table row "detail | value now | new value" without a word of change: the value now must stand before the other one."""
    if old is None:
        return False
    if field.kind == "date":
        days = [w.value.date().isoformat() for w in find_times(part)]
        return len(set(days)) == 2 and days[0] == str(old)[:10]
    amounts = [float(a) for a in find_amounts(part)]
    return len(set(amounts)) == 2 and abs(amounts[0] - float(old)) < 1


def _field(part: str) -> Field | None:
    named = {k for _, _, k in _labels(part, LABELS)}
    if len(named) == 1 and (key := FIELD_OF_LABEL.get(next(iter(named)))):
        return BY_KEY[key]
    if named:
        return None
    field = field_of("", part)
    return field if field is not None and field.key in FIELD_OF_LABEL.values() else None


def find_changes(text: str, tender: Any) -> list[RuleChange]:
    found: dict[str, list[RuleChange]] = {}
    for piece in _pieces(text or ""):
        if len(piece) > 1500 or _DOUBT_RE.search(piece):
            continue
        changed = bool(_CHANGED_RE.search(piece))
        for part in _parts(piece):
            part = _without_references(part)
            field = _field(part)
            if field is None or field.kind == "money" and _CONCESSION.search(part):  # "EMD for MSEs": not everybody's amount
                continue
            old = current_value(tender, field)
            if not changed and not _current_first(field, part, old):
                continue
            new = read_value(field, part, old)
            if new is not None and new != old:
                found.setdefault(field.key, []).append(RuleChange(field, old, new, piece[:600]))
    return [rows[0] for rows in found.values() if len({r.new for r in rows}) == 1]
