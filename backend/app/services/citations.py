"""
BidBharo — Deterministic citation verification (no AI).

The extraction model quotes a verbatim snippet and names the page it came from. Models sometimes get the
page wrong or paraphrase the quote, so before a page number is shown to a contractor we check the quote
against the real page text:

  verified    the snippet is on the cited page
  relocated   the snippet is on a different page; the page is corrected to where it really is
  unverified  the snippet is on no page; the page is dropped so no invented page number is ever shown

A missing status (None) means a legacy row that was never checked.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app.services.money_parse import DEVANAGARI_DIGITS

VERIFIED = "verified"
RELOCATED = "relocated"
UNVERIFIED = "unverified"

MIN_SNIPPET_CHARS = 12  # shorter quotes ("EMD", "5 years") match too many places to prove anything

_FOLD = str.maketrans({
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'",
    "“": '"', "”": '"', "„": '"', "″": '"',
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "−": "-",
    " ": " ", "­": "",  # no-break space, soft hyphen
    # The same Malayalam letter has an old and a new spelling; joiners inside an Indian word are invisible.
    "\u200b": "", "\u200c": "", "\u200d": "",
    "\u0d7a": "\u0d23\u0d4d", "\u0d7b": "\u0d28\u0d4d", "\u0d7c": "\u0d30\u0d4d", "\u0d7d": "\u0d32\u0d4d", "\u0d7e": "\u0d33\u0d4d",
})
_LINE_HYPHEN = re.compile(r"(\w)-[ \t]*\r?\n[ \t]*(\w)")  # "word-\nbreak" -> "wordbreak"
_SPACE = re.compile(r"\s+")
_ELLIPSIS = re.compile(r"\s*(?:\.{3,}|…)\s*")
_SEPARATORS = re.compile(r"[-\s|]+")  # line-break hyphens, and the bars between table cells


def normalize(text: str | None) -> str:
    """Unicode-fold, join words hyphenated across PDF lines, lower-case and collapse whitespace."""
    if not text:
        return ""
    t = unicodedata.normalize("NFKC", text).translate(_FOLD).translate(DEVANAGARI_DIGITS)
    t = _LINE_HYPHEN.sub(r"\1\2", t)
    return _SPACE.sub(" ", t).strip().lower()


@dataclass
class Citation:
    page_number: int | None
    status: str | None


class PageIndex:
    """Page texts normalized once, so many snippets can be checked cheaply."""

    def __init__(self, pages: list[str] | None):
        self.norm = [normalize(p) for p in (pages or [])]
        self.bare = [_SEPARATORS.sub("", n) for n in self.norm]

    def __len__(self) -> int:
        return len(self.norm)

    def has(self, needle: str, page: int) -> bool:
        """Same words in the same order. Spaces, cell bars and line-break hyphens ("pre-\\nqualification") do not
        count; a quote shortened with "..." must have every part on the page, in order."""
        if needle in self.norm[page - 1]:
            return True
        at = 0
        parts = [p for p in (_SEPARATORS.sub("", p) for p in _ELLIPSIS.split(needle)) if p]
        for part in parts:
            at = self.bare[page - 1].find(part, at)
            if at < 0 or (len(parts) > 1 and len(part) < MIN_SNIPPET_CHARS // 2):
                return False
            at += len(part)
        return bool(parts)


def verify(snippet: str | None, page_number, pages: "PageIndex | list[str] | None") -> Citation:
    """
    Check `snippet` against the page texts (index 0 = page 1). Never returns a page the snippet
    was not found on.
    """
    index = pages if isinstance(pages, PageIndex) else PageIndex(pages)
    try:
        page = int(page_number) if page_number not in (None, "") else None
    except (TypeError, ValueError):
        page = None
    needle = normalize(snippet)
    if not len(index) or len(needle) < MIN_SNIPPET_CHARS:
        return Citation(None, UNVERIFIED if needle or page else None)

    if page and 1 <= page <= len(index) and index.has(needle, page):
        return Citation(page, VERIFIED)
    for i in range(1, len(index) + 1):
        if i != page and index.has(needle, i):
            return Citation(i, RELOCATED)
    return Citation(None, UNVERIFIED)


def verify_fact_citations(raw: dict | None, pages: "PageIndex | list[str] | None") -> dict:
    """Verify the key-fact citations the extractor returned ({fact: {page_number, clause_ref, source_snippet}})."""
    out: dict[str, dict] = {}
    if not isinstance(raw, dict):
        return out
    index = pages if isinstance(pages, PageIndex) else PageIndex(pages)
    for key, c in raw.items():
        if not isinstance(c, dict):
            continue
        snippet = (c.get("source_snippet") or "").strip()[:400] or None
        clause = (str(c.get("clause_ref")).strip()[:128] or None) if c.get("clause_ref") else None
        if not snippet and not clause:
            continue
        v = verify(snippet, c.get("page_number"), index)
        out[str(key)[:48]] = {
            "page_number": v.page_number,
            "clause_ref": clause,
            "source_snippet": snippet,
            "status": v.status,
        }
    return out
