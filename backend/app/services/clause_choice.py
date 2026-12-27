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

_OR = r"(?:or|अथवा|या|किंवा|અથવા)"
_LABEL = r"(?:[(\[]?\s*(?:[ivx]{1,4}|[a-h]|\d{1,2})\s*[.)\]]\s*)?"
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


def _is_choice(before: str, first: str, between: str, then: str) -> bool:
    before, first, between, then = (" ".join(x.split()) for x in (before, first, between, then))  # a run of spaces costs nothing
    m = _BETWEEN_RE.fullmatch(between)
    return bool(m and (m.group("or") or _ANY_ONE_RE.search(before) or _ENDS_RE.search(first) or _BEGINS_RE.match(then)))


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
        if last and last.page == p.page and p.start >= last.end and p.end - last.start <= _MOST and _is_choice(
                text[max(0, last.start - 240):last.start], text[last.start:last.end], text[last.end:p.start], text[p.start:p.end]):
            last.row.update(_joined(last.row, p.row, text[last.start:p.end].strip()))
            last.end, last.ways = p.end, last.ways + 1
            gone.add(id(p.row))
        elif last is None or last.page != p.page or p.end > last.end:
            last = p
    return [r for r in rows if id(r) not in gone]


# ── A ladder that is still split ─────────────────────────────────────

def _rung(req: Any, ev: Any, ctx: Any) -> tuple[int, int] | None:
    """(number of works, value of each) of a condition that asks for one size of similar work and nothing else."""
    text = req_text(req)
    if ev.kind != "similar_work" or _ALSO_RE.search(text):
        return None
    spec = rules.similar_work_spec_from_requirement(
        SimpleNamespace(title="", exact_snippet=text, numeric_value=getattr(req, "numeric_value", None), unit=getattr(req, "unit", None)),
        estimated_inr=ctx.tender.estimated_inr, authority=ctx.tender.authority)
    if spec is None or spec.assumed or len(spec.options) != 1:
        return None
    o = spec.options[0]
    return (o.count, bar) if (bar := o.threshold(spec.base_inr)) else None


def settle(reqs: list[Any], evs: list[Any], ctx: Any) -> list[Any]:
    """
    One work of 80%, two of 60%, three of 40% on one page is nearly always a choice. When one way is met, or may be, being
    short of another disqualifies nobody; as we did not see the "or", the user confirms it.
    """
    by_page: dict[Any, list[tuple[int, int, int]]] = {}
    for i, (req, ev) in enumerate(zip(reqs, evs)):
        page = getattr(req, "page_number", None)
        if page and (rung := _rung(req, ev, ctx)):
            by_page.setdefault(page, []).append((*rung, i))
    out = list(evs)
    for rungs in by_page.values():
        rungs.sort()
        counts, bars = [r[0] for r in rungs], [r[1] for r in rungs]
        if len(rungs) < 2 or len(set(counts)) < len(counts) or any(a <= b for a, b in zip(bars, bars[1:])):
            continue
        ways = [i for *_, i in rungs]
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
