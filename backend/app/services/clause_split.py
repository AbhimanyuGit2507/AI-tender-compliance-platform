"""
Clause numbers and clause-aware chunks of a tender page.

Indian NITs number clauses "4", "4.2", "4.2(b)", "4.2(b)(ii)", "Clause 12" or "खंड 5". A reference is stored bare
("4.2(b)") so that a question about clause 4.2(b) can find the exact chunk that holds it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.services.money_parse import bounded, fold_digits

MAX_WORDS = 220       # the embedding model reads about 512 tokens
MIN_WORDS = 60        # a heading starts a new chunk only when the current one is worth keeping on its own
OVERLAP_WORDS = 30    # carried over when one long clause is cut

_WORD = r"clause|cl\.|section|sec\.|para(?:graph)?|article|खंड|खण्ड|धारा|अनुच्छेद|कंडिका"
_SUBS = r"(?:\s*\((?:[a-z]{1,2}|[ivx]{1,5}|\d{1,2})\))*"
_NAMED = re.compile(rf"^\s*(?:{_WORD})\s*(?:no\.?\s*)?[-:]?\s*(\d{{1,3}}(?:\.\d{{1,3}})*{_SUBS})(?![\d/])", re.I)
_DOTTED = re.compile(rf"^\s*(\d{{1,3}}(?:\.\d{{1,3}}){{1,4}}{_SUBS})\s*[.):\-]?(?=\s|$)(.*)$", re.I)
_SINGLE = re.compile(rf"^\s*(\d{{1,3}}{_SUBS})\s*[.):]\s+(?=\S)(.*)$", re.I)
_SUB = re.compile(r"^\s*(?:\(([a-z]{1,2}|[ivx]{1,5})\)|([a-z]|[ivx]{1,5})\))\s*(?=\S|$)", re.I)
# "1.35 Crore", "4.50 %", "12.5 km": a quantity at the start of a line, not a clause number
_QUANTITY = bounded(r"\s*(?:crores?|cr\b|lakhs?|lacs?|%|percent|per\s*cent|km|kms|m\b|mtr|met(?:er|re)|mm|cum|sqm|sq|mt\b|kg|hrs?|hours?|a\.?m|p\.?m|लाख|करोड़|प्रतिशत|बजे|/-)", re.I)
# A reference inside running text or a question: "clause 4.2(b)", "4.2(b)", "4.2.1"
_REF_IN_TEXT = re.compile(
    rf"(?:(?:{_WORD})\s*(?:no\.?\s*)?[-:]?\s*(\d{{1,3}}(?:\.\d{{1,3}})*{_SUBS})|(?<![\w./₹,-])(\d{{1,3}}(?:\.\d{{1,3}})+{_SUBS}|\d{{1,3}}(?:\([a-z]{{1,4}}\))+))"
    r"(?![\d%])(?!\.\d)", re.I)


def _roman_value(item: str) -> int:
    if not item or not re.fullmatch(r"x{0,3}(?:ix|iv|v?i{0,3})", item):
        return 0
    values = [{"i": 1, "v": 5, "x": 10}[c] for c in item]
    return sum(-v if i + 1 < len(values) and v < values[i + 1] else v for i, v in enumerate(values))


def norm_ref(ref: str | None) -> str | None:
    """"Clause 4.2 (B)." -> "4.2(b)"; None when there is no number in it."""
    m = re.search(rf"\d{{1,3}}(?:\.\d{{1,3}})*{_SUBS}", fold_digits(ref or ""), re.I)
    return re.sub(r"\s+", "", m.group()).lower() if m else None


def refs_in(text: str | None) -> list[str]:
    """Clause references mentioned in a question or a sentence, bare and in order."""
    out: list[str] = []
    t = fold_digits(text or "")
    for m in _REF_IN_TEXT.finditer(t):
        if m.group(2) and _QUANTITY.match(t, m.end()):
            continue
        ref = norm_ref(m.group(1) or m.group(2))
        if ref and ref not in out:
            out.append(ref)
    return out


class ClauseTracker:
    """Reads lines in order and names the clause each heading line opens (state carries over pages)."""

    def __init__(self) -> None:
        self.current: str | None = None   # full reference in force
        self._base: str | None = None     # number without sub-items
        self._letter: str | None = None
        self._roman = 0                   # last roman item, so "(v)" after "(iv)" is five, not the letter v

    def feed(self, line: str) -> str | None:
        t = fold_digits(line).rstrip()
        if m := _NAMED.match(t):
            return self._open(norm_ref(m.group(1)))
        if (m := _DOTTED.match(t)) and not _QUANTITY.match(m.group(2)):
            parts = re.match(r"[\d.]+", m.group(1)).group().split(".")
            if not parts[0].strip("0") or (len(parts) == 2 and len(parts[1]) == 2 and parts[1].endswith("0")):
                return None  # "0.5", "12.50": an amount in a table cell
            return self._open(norm_ref(m.group(1)))
        if m := _SINGLE.match(t):
            if re.match(r"[^\W\d_]|[\"'“(]", m.group(2)) and not _QUANTITY.match(m.group(2)):
                return self._open(norm_ref(m.group(1)))
            return None
        if self._base and (m := _SUB.match(t)):
            item = (m.group(1) or m.group(2)).lower()
            n = _roman_value(item)
            next_letter = bool(self._letter) and len(item) == 1 and ord(item) == ord(self._letter) + 1
            if n and not next_letter and (n == 1 or n == self._roman + 1):
                self._roman = n
                self.current = f"{self._base}({self._letter})({item})" if self._letter else f"{self._base}({item})"
            else:
                self._letter = item if len(item) == 1 else None
                self._roman = 0
                self.current = f"{self._base}({item})"
            return self.current
        return None

    def _open(self, ref: str | None) -> str | None:
        if not ref:
            return None
        self.current = ref
        self._base = ref.split("(")[0]
        subs = re.findall(r"\(([^)]{1,300})\)", ref)
        self._letter = subs[0] if subs and len(subs[0]) == 1 and not _roman_value(subs[0]) else None
        self._roman = _roman_value(subs[-1]) if subs else 0
        return ref


@dataclass
class Chunk:
    text: str
    clause_ref: str | None
    headings: list[str] = field(default_factory=list)  # every clause that starts inside the chunk


def find_clause_headings(text: str) -> list[str]:
    """Every clause reference that opens a line of `text`, in order."""
    tracker, out = ClauseTracker(), []
    for line in text.splitlines():
        if (ref := tracker.feed(line)) and ref not in out:
            out.append(ref)
    return out


def clause_at(text: str, quote: str, start: str | None) -> str | None:
    """The clause in force where `quote` begins inside a chunk that opens in clause `start`."""
    def squeeze(t: str) -> str:
        return re.sub(r"[\W_]+", "", t.lower())

    at = squeeze(text).find(squeeze(quote)[:60])
    if at < 0 or not squeeze(quote):
        return start
    tracker, seen = ClauseTracker(), 0
    if start:
        tracker._open(start)
    for line in text.splitlines():
        tracker.feed(line)
        seen += len(squeeze(line))
        if seen > at:
            break
    return tracker.current


def _pieces(line: str) -> list[str]:
    """A very long line (one paragraph per line) cut at sentence ends into pieces a chunk can hold."""
    if len(line.split()) <= MIN_WORDS:
        return [line]
    out, buf = [], []
    for sentence in re.split(r"(?<=[.;:।])\s+", line):
        words = sentence.split()
        while len(words) > MIN_WORDS:
            if buf:
                out.append(" ".join(buf))
                buf = []
            out.append(" ".join(words[:MIN_WORDS]))
            words = words[MIN_WORDS:]
        if len(buf) + len(words) > MIN_WORDS:
            out.append(" ".join(buf))
            buf = []
        buf += words
    if buf:
        out.append(" ".join(buf))
    return out


def split_page(text: str, tracker: ClauseTracker) -> list[Chunk]:
    """Chunks of one page, broken at clause headings. Nothing on the page is dropped, however short."""
    chunks: list[Chunk] = []
    lines: list[str] = []
    words = 0
    ref, headings = tracker.current, []

    def flush() -> None:
        nonlocal lines, words, headings
        body = "\n".join(lines).strip()
        if body:
            chunks.append(Chunk(body, ref, headings))
        lines, words, headings = [], 0, []

    for raw in text.splitlines():
        if not raw.strip():
            continue
        opened = tracker.feed(raw)
        if opened and words >= MIN_WORDS:
            flush()
        for piece in _pieces(raw.strip()):
            n = len(piece.split())
            if words and words + n > MAX_WORDS:
                tail = " ".join(" ".join(lines).split()[-OVERLAP_WORDS:])
                flush()
                ref = tracker.current
                lines, words = [tail], len(tail.split())
            if opened and not headings and (not lines or words < 12):
                ref = opened
            lines.append(piece)
            words += n
        if opened:
            headings.append(opened)
            if not ref:
                ref = opened
    flush()
    return chunks
