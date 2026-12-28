"""
"(a) One work of Rs. 19 lakh (or) (b) Two of Rs. 14 lakh (or) (c) Three of Rs. 9 lakh": one condition, met by any one of its ways.

The reader sometimes lists the ways as separate conditions and leaves the "or" out. Judged one by one, they turn a company
away that meets the condition. `join` puts them together again when the page itself says "or" between them; `settle` keeps
a usual ladder of similar works that is still split from counting as three conditions.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from types import SimpleNamespace
from typing import Any

from app.services import compliance_rules as rules
from app.services.clause_text import req_text
from app.services.requirement_rules import classify as rule_kind

_OR = r"(?:or|अथवा|या|किंवा|અથવા)"
_LABEL = r"(?:[(\[]?\s*(?:[ivx]{1,4}|[a-h]|\d{1,2})\s*[.)\]]\s*)?"
_NUMBER_RE = re.compile(r"([(\[]?)\s*([ivx]{1,4}|[a-h]|\d{1,2})\s*[.)\]](?!\d)", re.I)
_BETWEEN_RE = re.compile(rf"[\s.;:,–-]*(?P<or>[(\[/]?\s*{_OR}\s*[)\]/]?[\s.;:,–-]*)?{_LABEL}", re.I)
_ENDS_RE = re.compile(rf"(?<!/)(?<!/ )(?:^|[\s(\[/]){_OR}\s*[)\]/]?[\s.;:,–-]*$", re.I)
_BEGINS_RE = re.compile(rf"^{_LABEL}[(\[/]?\s*{_OR}(?:[\s)\]/:]|$)", re.I)
# "... should have completed any one of the following: (a) ... (b) ..."
_ANY_ONE_RE = re.compile(rf"\b(?:any\s+one|either|one)\s+of\s+the\s+(?:following|below)\b[^.]{{0,120}}[:.–-]\s*{_LABEL}$", re.I)
_TITLE_LABEL_RE = re.compile(r"[(\[](?:[ivx]{1,4}|[a-h]|\d{1,2})[)\]]\s*$", re.I)
_ALSO_RE = re.compile(r"\b(?:in\s+addition|besides|as\s+well\s+as|along\s+with|together\s+with)\b|\band\s*[;,.]?\s*$|^\s*(?:\(?\w{1,3}[).]\s*)?and\b", re.I)
_MOST = 2000  # letters of one quote


@dataclass
class _Placed:
    row: dict
    page: int
    start: int
    end: int
    ways: int = 1
    label: tuple[str, str] | None = None  # "(b)" of the last way: its bracket and its letter
    kind: str = ""


def _place(row: dict, pages: list[tuple[str, list[int]]]) -> _Placed | None:
    """Where the quoted words stand. Spaces do not count."""
    words = re.sub(r"\s+", "", str(row.get("exact_snippet") or "")).lower()
    if len(words) < 12:
        return None
    try:
        cited = int(row.get("page_number") or 0)
    except (TypeError, ValueError):
        cited = 0
    for n in sorted(range(1, len(pages) + 1), key=lambda n: n != cited):
        bare, at = pages[n - 1]
        if (i := bare.find(words)) >= 0:
            return _Placed(row, n, at[i], at[i + len(words) - 1] + 1)
    return None


def _label(before: str, quote: str) -> tuple[str, str] | None:
    """The "(b)" or "2." a quote stands under: its own first letters, or what stands right before it."""
    m = _NUMBER_RE.match(quote.lstrip()) or next((m for m in _NUMBER_RE.finditer(before) if not before[m.end():].strip()), None)
    return (m.group(1), m.group(2).lower()) if m else None


def _follows(a: tuple[str, str] | None, b: tuple[str, str] | None) -> bool:
    """(a) then (b), (i) then (ii), 1. then 2.: the same list goes on."""
    if not a or not b or a[0] != b[0]:
        return False
    if a[1].isdigit() and b[1].isdigit():
        return int(b[1]) == int(a[1]) + 1
    roman = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"]
    return any(x in row and b[1] in row and row.index(b[1]) == row.index(x) + 1 for x in (a[1],) for row in (roman, list("abcdefgh")))


def _is_choice(before: str, first: str, between: str, then: str) -> str | None:
    before, first, between, then = (" ".join(x.split()) for x in (before, first, between, then))  # a run of spaces costs nothing
    if not (m := _BETWEEN_RE.fullmatch(between)):
        return None
    if m.group("or") or _ENDS_RE.search(first) or _BEGINS_RE.match(then):
        return "or"
    return "list" if _ANY_ONE_RE.search(before) else None


def _one_choice(last: _Placed, p: _Placed, text: str) -> bool:
    """
    "or" between two quotes joins them. Under "any one of the following:" the list ends somewhere, and the clause after it is
    a condition of its own: only the next number of the same list goes on, and not one of another kind after two of one kind.
    """
    if last.page != p.page or p.start < last.end or p.end - last.start > _MOST:
        return False
    how = _is_choice(text[max(0, last.start - 240):last.start], text[last.start:last.end], text[last.end:p.start], text[p.start:p.end])
    return how == "or" or bool(how == "list" and _follows(last.label, p.label) and (last.ways < 2 or not last.kind or p.kind == last.kind))


def _joined(a: dict, b: dict, quote: str) -> dict:
    out = {**a, "exact_snippet": quote}
    titles = list(dict.fromkeys(_TITLE_LABEL_RE.sub("", " ".join(str(r.get("title") or "").split())).rstrip(" -–:") for r in (a, b)))
    out["title"] = " or ".join(t for t in titles if t)[:200] or a.get("title")
    if a.get("numeric_value") != b.get("numeric_value"):  # no single figure stands for all the ways
        out |= {"numeric_value": None, "unit": None}
    if a.get("meaning_en") or b.get("meaning_en"):
        out["meaning_en"] = " or ".join(str(r.get("meaning_en") or r.get("exact_snippet")).strip(" .;") for r in (a, b))
    out["is_mandatory"] = bool(a.get("is_mandatory", True) or b.get("is_mandatory", True))
    return out


def join(rows: list[dict], page_texts: list[str]) -> list[dict]:
    """Conditions that the page connects with "or" become one, quoted with its "or". The others stay as they are."""
    if len(rows) < 2:
        return rows
    pages = []
    for text in page_texts:
        kept = [(c.lower(), i) for i, c in enumerate(text or "") if not c.isspace() and len(c.lower()) == 1]
        pages.append(("".join(c for c, _ in kept), [i for _, i in kept]))
    placed = {id(r): p for r in rows if isinstance(r, dict) and (p := _place(r, pages))}
    gone: set[int] = set()
    last: _Placed | None = None
    for p in sorted(placed.values(), key=lambda p: (p.page, p.start, -p.end)):
        text = page_texts[p.page - 1]
        p.label, p.kind = _label(text[max(0, p.start - 12):p.start], text[p.start:p.end]), rule_kind(SimpleNamespace(**{"title": "", "category": "", **p.row}))
        if last and _one_choice(last, p, text):
            last.row.update(_joined(last.row, p.row, text[last.start:p.end].strip()))
            last.kind = p.kind if last.kind == p.kind else ""
            last.end, last.ways, last.label = p.end, last.ways + 1, p.label
            gone.add(id(p.row))
        elif last is None or last.page != p.page or p.end > last.end:
            last = p
    return [r for r in rows if id(r) not in gone]


# ── A ladder that is still split ─────────────────────────────────────

def _rungs(req: Any, ev: Any, ctx: Any) -> list[tuple[int, int]]:
    """(number of works, value of each) of a condition that asks for similar work of one size, or of one of several, and nothing else."""
    text = req_text(req)
    if ev.kind != "similar_work" or _ALSO_RE.search(text):
        return []
    spec = rules.similar_work_spec_from_requirement(
        SimpleNamespace(title="", exact_snippet=text, numeric_value=getattr(req, "numeric_value", None), unit=getattr(req, "unit", None)),
        estimated_inr=ctx.tender.estimated_inr, authority=ctx.tender.authority)
    if spec is None or spec.assumed or not spec.options:
        return []
    out = [(o.count, bar) for o in spec.options if (bar := o.threshold(spec.base_inr))]
    return out if len(out) == len(spec.options) else []


def settle(reqs: list[Any], evs: list[Any], ctx: Any) -> list[Any]:
    """
    One work of 80%, two of 60%, three of 40% on one page is nearly always a choice. When one way is met, or may be, being
    short of another disqualifies nobody; as we did not see the "or", the user confirms it.
    """
    by_page: dict[Any, list[tuple[int, int, int]]] = {}
    for i, (req, ev) in enumerate(zip(reqs, evs)):
        page = getattr(req, "page_number", None)
        if page:
            by_page.setdefault(page, []).extend((*rung, i) for rung in _rungs(req, ev, ctx))
    out = list(evs)
    for rungs in by_page.values():
        rungs.sort()
        counts, bars = [r[0] for r in rungs], [r[1] for r in rungs]
        ways = list(dict.fromkeys(i for *_, i in rungs))
        if len(ways) < 2 or len(set(counts)) < len(counts) or any(a <= b for a, b in zip(bars, bars[1:])):
            continue
        need = "; or ".join(evs[i].need for i in ways if evs[i].need) or None
        if not any(evs[i].status in ("COMPLIANT", "NEEDS_REVIEW") for i in ways):
            continue
        for i in ways:
            if evs[i].status == "NON_COMPLIANT":
                out[i] = replace(evs[i], status="NEEDS_REVIEW", disqualifier=None, shortfall=None, confirmable=True, clause_unclear=True, rationale=(
                    f"Tenders usually accept any one of these: {need}. You are short of this one, but another of them "
                    f"{'is met' if any(evs[k].status == 'COMPLIANT' for k in ways) else 'may be met'}."),
                    how_to_fix="Open the clause. If it says “or” between them, you meet this.")
    return out
