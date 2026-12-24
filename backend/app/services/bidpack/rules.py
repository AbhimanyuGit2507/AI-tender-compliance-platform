"""What the tender text says, found by rule and always with the page and the exact sentence it came from."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Iterable

from app.services.bidpack import emd_payment, validity
from app.services.bidpack.annexures import LIGATURES, DocPages
from app.services.bidpack.validity import count_of
from app.services.bidpack.works import last_years
from app.services.money_parse import fold_digits

_SPLIT = re.compile(r"(?<=[.;।])\s+(?=[A-Z0-9(\"'“\u0900-\u097f])|(?<=[.;:।])[\s–-]+(?=\(?(?:[a-z]|[ivx]{1,4}|\d{1,2}|[क-ह])\)\s)|\s(?=[•●▪◦➢➤✓]\s)|"
                    r"(?<!\bNo\.)(?<!(?i:clause))(?<!(?i:cover))(?<!(?i:section))(?<!(?i:para))(?<!(?i:annexure))(?<!(?i:packet))(?<!(?i:envelope))\s(?=\d{1,2}(?:\.\d{1,2})?[.)]\s+[A-Z\u0900-\u097f])")
# A full stop after one of these, or after initials (I.I.T., A. K.), does not end a sentence, unless a new one clearly begins.
_ABBREV = re.compile(r"(?:\b(?:Nos?|Rs|Sr|Jr|Sl|Dr|Mr|Mrs|Ms|Smt|Er|Prof|Shri|Hon|Capt|Col|Maj|Lt|Gen|viz|i\.e|e\.g|etc|dt|Ltd|Pvt|Co|Corp|Inc|vs|approx|Cl|Fig|Ref|Vol|Art|Sec|Para|Regd|Regn|Govt|Dept|Deptt|Engg?r?|Exe|Exec|Ex|"
                     r"Asst|Asstt|Supdt|Suptd?|Addl|Dy|Jt|Secy|Div|Divn|Univ|Inst|Instt|Bldg|Dist|Distt|Tal|Tq|Teh|St|Rd|Opp|Nr|Ph|Tel|Mob|Extn|Sq|Br|Admn|Mfg|Intl|Natl|Commr|Chd|Sec|Bn)|(?<![A-Za-z])(?:[A-Z]\.\s?){0,6}[A-Z]|(?<![\u0900-\u097f])[\u0900-\u097f]{1,3}(?:\.\s?[\u0900-\u097f]{1,3}){1,5})\.$")
_ABBREV_ANY = re.compile(_ABBREV.pattern.replace("(?<![A-Za-z])(?:[A-Z]", "(?<![A-Za-z])(?-i:[A-Z]").replace("){0,6}[A-Z]|", "){0,6}(?-i:[A-Z])|"), re.I)
_STARTS = re.compile(r"\s*[\"'“(]?(?:The|All|If|In|An|Any|Each|Every|Bids?|Bidders?|Tenders?|Tenderers?|It|This|These|No|Such|Where|When|However|Further|Only|EMD|Earnest|Payment|Contractors?|Offers?|Note)\b(?!\.)|\s*\d{1,2}[.)]\s")


@dataclass
class Sentence:
    doc_id: str
    page: int
    text: str
    lead: str = ""   # the line that opens the list this is an item of: "The bidder shall submit the following:"
    detail: bool = False   # an item inside an item that opened no list of its own: a row of an equipment table
    original: str = ""     # the tender's own words when `text` is their meaning in English

    @property
    def context(self) -> str:
        return f"{self.lead} {self.text}" if self.lead else self.text

    def cite(self) -> dict:
        return {"doc_id": self.doc_id, "page": self.page, "quote": (self.original or self.text)[:400]}


_MARK = re.compile(r"\s*(?P<m>[ivx]{1,8}(?=\s+[A-Z])|\(?(?:\d{1,2}(?:\.\d{1,2}){0,3}|[०-९]{1,2})[.)]|\(?(?:[ivx]{1,8}|[IVX]{1,8}|[a-zA-Z]|[क-ह])\)|(?:[ivx]{1,8}|[a-z]|[A-Z]|[IVX]{2,8}|[क-ह])\.|\d{1,2}(?:\.\d{1,2}){1,3}|[•●▪◦➢➤✓*–-]|\d{1,2})(?=\s)\s*")
# A line that starts with one of the marks begins a new item. A bare number does so only before a capital, so that
# "during the last" + "7 years" broken over two lines stays one sentence.
_LINE_MARK = re.compile(r"\n(?=[ \t]*(?:\(?\d{1,2}(?:\.\d{1,2}){0,3}[.)]\s|\(?[०-९]{1,2}[.)]\s|\(?(?:[ivx]{1,8}|[IVX]{1,8}|[a-zA-Z]|[क-ह])\)\s|(?:[ivx]{1,8}|[a-z]|[A-Z]|[क-ह])\.\s|[ivx]{1,8}\s+[A-Z]|[•●▪◦➢➤✓*–-]\s|"
                        r"\d{1,2}(?:\.\d{1,2}){0,3}\s+(?!(?:Days?|Months?|Years?|Weeks?|Lakhs?|Lacs?|Crores?|Cr|Nos\b|No\.|Hours?|Hrs|MB|KM|Km|MT|DAYS|MONTHS|YEARS)\b)[A-Z\"“\u0900-\u097f]))")
_LIST_INTRO = re.compile(r"^\W*(?:\(?[a-z]\)\s*)?contents?\s*of\s*(?:the\s+)?(?:technical\s+)?(?:proposal|bid|offer)\W*$|\bwhether\s+(?:attached|enclosed|submitted|uploaded)|:\s*[-–]*\s*$|\bfollowings?\b|:\s*\(\s*please\s+(?:attach|enclose|upload|submit)|\bas\s+(?:under|below)\b|\b(?:given|listed|mentioned|stated|detailed)\s+(?:here\s*)?(?:below|under)\b|check\s*-?\s*list|\blist\s+of\s+(?:\w+\s+){0,2}(?:documents?|papers|enclosures)|निम्न\S*|नीचे|अधोलिखित", re.I)
# What makes the list one of papers for the bid: a verb of giving, a checklist, or "Cover 1 shall contain".
_LIST_OF_PAPERS = re.compile(r"\bcontents?\s*of\s*(?:the\s+)?(?:technical\s+)?(?:proposal|bid|offer)\W*$|qualification\s+information\s*:|\b(?:submit\w*|submission|upload\w*|furnish\w*|enclos\w*|attach\w*|produce|scan\w*|accompan\w*)\b|check\s*-?\s*list|प्रस्तुत|संलग्न|अपलोड|दस्तावे\S*|अभिलेख|प्रमाण\s*-?\s*पत्र|जमा|"
                             r"\b(?:cover|envelope|packet|folder|bid|tender|proposal|offer)\b[^.;]{0,60}\b(?:contain|compris|includ|consist|provid)\w*|"
                             r"\b(?:documents?|certificates?|papers)\b[^.;]{0,40}\b(?:required|necessary|needed|mandatory)\b|\b(?:required|necessary|mandatory|list\s+of)\s+(?:\w+\s+)?(?:documents?|certificates?|papers)\b", re.I)
_NOT_PAPERS = re.compile(r"form(?:s|ing)?\s+(?:a\s+)?(?:part|integral)|deemed\s+to|order\s+of\s+(?:precedence|priority)|read\s+(?:and|with)|construed|\bmeans?\b|scope\s+of\s+work", re.I)
# "Check List 105", "List of documents to be uploaded 20-21": a line of the contents page.
_CONTENTS_LINE = re.compile(r"^[^:]{3,140}[a-z)]\s+(?:page\s+)?\d{1,3}(?:\s*[-–]\s*\d{1,3})?$|\.{5,}|(?:check\s*-?\s*list|documents)\s+\d{1,3}\b(?!\s*[.)/])", re.I)
_PAPER_LINE = re.compile(r"\W*(?:\w+\s+){0,4}?(?:certificates?|cop(?:y|ies)|details|statement|affidavit|undertaking|declaration|list|proof|letter|licen[cs]e)\b(?!.*\b(?:shall|must|should|will)\b)", re.I)
_HINDI = re.compile(r"[\u0900-\u097f]")
_ROMAN = {tens + ones: 10 * a + b for a, tens in enumerate(("", "x", "xx", "xxx")) for b, ones in enumerate(("", "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix")) if tens + ones}
_HINDI_LETTERS = "कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसह"


def ends_in_abbreviation(before: str, after: str) -> bool:
    """The full stop at the end of `before` belongs to a short form, and `after` goes on with the same sentence."""
    return bool(_ABBREV_ANY.search(before)) and not _STARTS.match(after)


def _sentences(text: str) -> Iterable[tuple[str, str]]:
    """(mark of a list item or "", sentence) in reading order."""
    for chunk in re.sub(r"[ \t\n]+", " ", _LINE_MARK.sub(" \u2029", text)).split("\u2029"):
        parts = [x for x in _SPLIT.split(chunk.strip()) if x]
        buf, whole = "", True
        for n, part in enumerate(parts):
            buf = f"{buf} {part}".strip()
            rest = parts[n + 1] if n + 1 < len(parts) else ""
            only_mark = (m := _MARK.fullmatch(buf + " ")) is not None
            if rest and (only_mark or ends_in_abbreviation(buf, rest)):
                continue
            m = _MARK.match(buf)
            yield (m["m"], buf[m.end():].strip()) if m and (whole or not re.fullmatch(r"\d+", m["m"])) else ("", buf)
            buf, whole = "", False


def _place(mark: str) -> list[tuple[str, int]]:
    """How a mark can be read: [(style, number)]. "(i)" is a roman one or the letter i."""
    core = mark.strip("().")
    kind = ("(" if mark.startswith("(") else "") + (")" if mark.endswith(")") else "." if mark.endswith(".") else "")
    if re.fullmatch(r"[\d०-९]+(?:\.\d+)*", core):
        *above, last = fold_digits(core).split(".")
        return [(f"{'.'.join(above)}#{kind}", int(last))]
    out = []
    if core.lower() in _ROMAN:
        out.append((f"roman{core.isupper()}{kind}", _ROMAN[core.lower()]))
    if len(core) == 1 and core.isascii() and core.isalpha():
        out.append((f"letter{core.isupper()}{kind}", ord(core.lower()) - 96))
    if core in _HINDI_LETTERS and core:
        out.append((f"hindi{kind}", _HINDI_LETTERS.index(core) + 1))
    return out or [(f"bullet{mark}", 0)]


@dataclass
class _Level:
    lead: str
    at: tuple[str, int] | None = None
    plain: int = 0
    detail: bool = False
    seen: dict[bool, tuple[str, int]] = field(default_factory=dict)   # the last item in Hindi and in English, where the list is printed in both


class ListReader:
    """
    Remembers the line that opens a list of papers and gives it to each item, also across a page break. A list inside an
    item is read on its own, and the outer list goes on after it. A list ends at the first mark that carries on no open
    numbering, or when plain text runs on for more than a few lines.
    """
    PLAIN = 6

    def __init__(self) -> None:
        self.levels: list[_Level] = []
        self.detail = False

    def lead_for(self, mark: str, said: str) -> str:
        opens = bool(_LIST_INTRO.search(said) and _LIST_OF_PAPERS.search(said) and not _NOT_PAPERS.search(said) and not _CONTENTS_LINE.search(said))
        lead, self.detail = "", False
        if self.levels and mark:
            lead = self._carry_on(_place(mark), said)
        elif self.levels and not opens:
            self.levels[-1].plain += 1
            if self.levels[-1].plain > (30 if self._settled() else self.PLAIN):
                self.levels = []
        if opens and (not lead or re.search(r":\s*[-–]*\s*$|:\s*\(\s*please\b", said, re.I)):
            level = _Level(f"{lead} {said}".strip()[-300:])
            self.levels = [*self.levels, level] if lead else [level]
        return lead

    def _settled(self) -> bool:
        """The list has run to iii, or a checklist to d. "xviii" after "xvii" is no accident, whatever notes and clause numbers stand between."""
        at = self.levels[0].at if self.levels else None
        return bool(at and (at[0].startswith("roman") and at[1] >= 3 or at[0].startswith("letter") and at[1] >= 4 and re.search(r"check\s*-?\s*list", self.levels[0].lead, re.I)))

    def _carry_on(self, places: list[tuple[str, int]], said: str) -> str:
        # "(i)" again after a long list, under a heading of its own: another list.
        if self._settled() and self.levels[0].at[0].startswith("roman") and self.levels[-1].plain and any(k == 1 and style.strip("().") == self.levels[0].at[0].strip("().") for style, k in places):
            self.levels = []
            return ""
        for follows in (self._next, self._nearly_next):
            for k in range(len(self.levels) - 1, -1, -1):
                level = self.levels[k]
                if hit := follows(level, places, said):
                    del self.levels[k + 1:]
                    level.at, level.plain, self.detail = hit, 0, level.detail
                    level.seen[bool(_HINDI.search(said))] = hit
                    return level.lead
        # Items inside an item: "3. Proof of experience (a) work orders (b) completion certificates".
        top = self.levels[-1]
        if top.at is None and re.match(r"(?:cover|part|envelope)\b", said, re.I):   # "I. Cover A (Technical Proposal)" stands between the opening line and item 1
            top.plain += 1
            return ""
        inside = next((p for p in places if p[1] <= 1 and top.at and p[0] != top.at[0]), None)
        if inside is None or len(self.levels) > 3:
            if self._settled():
                self.levels[-1].plain += 1
            else:
                self.levels = []
            return ""
        self.levels.append(_Level(top.lead, inside, detail=True))
        self.detail = True
        return top.lead

    @staticmethod
    def _next(level: _Level, places: list[tuple[str, int]], said: str) -> tuple[str, int] | None:
        if level.at is None:
            return next((p for p in places if p[1] <= 1), None)
        return next((p for p in places if p[0] == level.at[0] and (p[1] == level.at[1] + 1 or p[1] == 0)), None)

    @staticmethod
    def _nearly_next(level: _Level, places: list[tuple[str, int]], said: str) -> tuple[str, int] | None:
        if level.at is None:
            return None
        # "4) ... 7)" in Hindi, then "5) ... 7)" in English.
        if (own := level.seen.get(bool(_HINDI.search(said)))) and (own[0], own[1] + 1) in places:
            return own[0], own[1] + 1
        style, n = level.at
        for other, k in places:
            if other == style and n + 1 < k <= n + 5 and len(said) < 120 and _PAPER_LINE.match(said) or other == style and k == n + 2 and re.search(r"check\s*-?\s*list", level.lead, re.I):
                return other, k   # a row or two of the table could not be read
            if k == n + 1 > 1 and style.strip("().") == other.strip("()."):
                return other, k   # "a) ... b. ... c)": one list, typed carelessly
            # 13.1, 13.2, 14.0, 14.1 of a standard bidding document
            if re.search(r"qualification\s+information", level.lead, re.I) and (m := re.match(r"(\d+)#", style)) and (o := re.match(r"(\d+)#", other)) \
                    and int(o[1]) == int(m[1]) + 1 and k <= 1 and re.search(r"qualification|experience|evidence|report|information|proposed|programme|equipment|personnel", said[:80], re.I):
                return other, k
        return None


# The portal's own table of covers: "Cover Details, No. Of Covers - 3", with ".pdf" or ".xls" in every row.
_COVER_TABLE = re.compile(r"cover\s+details\b.{0,20}\bno\.?\s*of\s+covers", re.I | re.S)
_FILE_TYPE = re.compile(r"\s\.(?:pdf|xlsx?|docx?|rar|zip|jpe?g|dwfx?)\b", re.I)
_COVER_NAME = re.compile(r"\n\s*(?:(?P<n>[1-6])\s+)?(?:fee|pre\s*-?\s*qual\w*|technical|financ\w*|price\s+bid)\b[^\n]{0,40}(?:\n[^\n]{0,20}){0,2}$", re.I)
_OTHER_PAPERS = re.compile(r"\bOID\s+Bid\b|other\s+important\s+documents\s+to\s+be\s+uploaded", re.I)
_ROW_TAIL = re.compile(r"\s+\d{1,2}\s+(?:certificate|statutory|bidder|miscellaneous)\s+details\b.*$|\s+OID\s+Bid\b.*$", re.I | re.S)


def cover_table(text: str) -> list[tuple[str, str]]:
    """[(opening line, row)] of the portal's table of covers on this page, each row in the tender's own words."""
    if not (m := _COVER_TABLE.search(text)):
        return []
    parts = _FILE_TYPE.split(text[m.end():])
    out, cover, other = [], 0, False
    for n, part in enumerate(parts):
        row = part
        if n and _OTHER_PAPERS.search(parts[n - 1]):
            other = True
        if name := None if other else _COVER_NAME.search(part):
            row = part[:name.start()]
        if n and (row := re.sub(r"\s+", " ", _ROW_TAIL.sub("", row)).strip()):
            # The checklist is named in the last column only.
            if c := re.search(r"duly\s+filled\b.*check\s*-?\s*list", row, re.I):
                row = row[c.start():]
            if not re.match(r"(?:technical\s+bid\s+)?tender\s+documents?\s*(?:&|and)", row, re.I):
                out.append(("Other important documents to be uploaded with the bid" if other else f"Cover {cover} shall contain the following documents", row[:400]))
        if name:
            cover = int(name["n"] or 0) if int(name["n"] or 0) > cover else cover + 1
    return out


def _tidy_pages(texts: list[str]) -> list[str]:
    """The pages without their running headers, footers and page numbers, which would cut a list or a sentence in two."""
    pages = [(t or "").split("\n") for t in texts]
    def shape(line: str) -> str:
        return re.sub(r"\d+", "#", re.sub(r"\s+", " ", line)).strip().lower()
    ends = []
    for lines in pages:
        full = [n for n, x in enumerate(lines) if x.strip()]
        ends.append(set(full[:7]) | set(full[-7:]))
    seen = Counter(x for lines, near in zip(pages, ends) for x in {shape(lines[n]) for n in near} if len(x) > 3)
    often = {x for x, k in seen.items() if k >= max(3, 0.4 * len(pages))}
    out = []
    for lines, near in zip(pages, ends):
        full = sorted(near)
        numbers = {n for n in (full[:1] + full[-1:]) if re.fullmatch(r"\W*(?:page\s*)?\d{1,3}\W*(?:of\s+\d+)?\W*", lines[n].strip(), re.I)}
        # "3.5LIST OF DOCUMENTS": the number is glued to its heading.
        lines = [re.sub(r"^(\s*\d{1,2}\.\d{1,2})(?=[A-Z][A-Za-z]{2})", r"\1 ", x) for x in lines]
        kept = [x for n, x in enumerate(lines) if not (n in near and (shape(x) in often or n in numbers))]
        # In a table kept as columns the serial number can stand on the second line of its row.
        for n in range(1, len(kept)):
            here, above = kept[n], kept[n - 1]
            if re.fullmatch(r"\s*\d{1,2}\s*", here) and above.strip() and not re.match(r"\s*\d", above) and len(above) - len(above.lstrip()) > len(here) - len(here.lstrip()) + 2:
                kept[n - 1], kept[n] = here.rstrip() + " " + above.strip(), ""
        out.append("\n".join(kept))
    return out


@dataclass
class Listed:
    """One item of a list of papers, whole: the marked line and the plain lines after it."""
    doc_id: str
    page: int
    text: str
    lead: str
    detail: bool = False


class Corpus:
    """The tender's sentences in reading order."""

    def __init__(self, docs: Iterable[DocPages]):
        self.items: list[Sentence] = []
        self.listed: list[Listed] = []
        for d in docs:
            lists, whole = ListReader(), None
            for pno, text in enumerate(_tidy_pages(d.texts), 1):
                for lead, row in cover_table(text.translate(LIGATURES)):
                    self.items.append(Sentence(d.doc_id, pno, row, lead))
                    self.listed.append(Listed(d.doc_id, pno, row, lead))
                for mark, said in _sentences(text.translate(LIGATURES)):
                    lead = lists.lead_for(mark, said)
                    if len(said) > 3:
                        self.items.append(Sentence(d.doc_id, pno, said, lead, lists.detail))
                    if lead:
                        whole = Listed(d.doc_id, pno, said, lead, lists.detail)
                        self.listed.append(whole)
                    elif mark or not lists.levels:
                        whole = None
                    elif whole and whole.page == pno and len(whole.text) < 400:
                        whole.text += " " + said

    def add_meanings(self, requirements: Iterable[Any]) -> None:
        """Clauses quoted in an Indian language, in English: these rules know no other Indian language than Hindi."""
        for r in requirements:
            if getattr(r, "meaning_en", None) and r.page_number and getattr(r, "citation_status", None) in ("verified", "relocated"):
                self.items.append(Sentence(str(r.source_doc_id or ""), r.page_number, r.meaning_en, original=r.exact_snippet or ""))

    def find(self, pattern: str | re.Pattern, also: str | re.Pattern | None = None) -> Sentence | None:
        """The first sentence matching both patterns. Papers asked for are found by asking.py."""
        rx = re.compile(pattern, re.I) if isinstance(pattern, str) else pattern
        rx2 = re.compile(also, re.I) if isinstance(also, str) else also
        for s in self.items:
            if rx.search(s.text) and (rx2 is None or rx2.search(s.text)):
                return s
        return None

    def text(self) -> str:
        return "\n".join(s.text for s in self.items)


_EMD_WORD = r"\bE\.?M\.?D\b|earnest\s+money|bid[\s-]*security|बयाना|धरोहर|अमानत"


def _hundreds(text: str) -> str:
    """Percentages in one form: "ten per cent", "10 (ten) per cent" and "10%" all read "10%"."""
    t = re.sub(r"(\d)\s*\([^)\d]{2,30}\)\s*(?=%|per\s*cent)", r"\1", fold_digits(text), flags=re.I)
    t = re.sub(r"(\d(?:\.\d+)?)\s*(?:%|per\s*cent(?:age)?\b|प्रतिशत)(?:\s*\([^)\d]{2,40}\))?", r"\1%", t, flags=re.I)

    def words(m: re.Match) -> str:
        first, last = count_of(m["a"] or ""), count_of(m["b"])
        if not last:
            return m[0]
        return f"{first + last}%" if first and first >= 20 > last else f"{m['a'] or ''} {last}%"
    return re.sub(r"\b(?:(?P<a>[a-z]+)[\s-]+)?(?P<b>[a-z]+)\s+per\s*cent\b", words, t, flags=re.I)


_NO_EMD = r"(?:EMD|earnest\s+money(?:\s+deposit)?|bid\s+security)\W{0,4}(?:\(EMD\)\W{0,4})?(?:amount\W{0,4})?(?:is\s+|shall\s+be\s+)?(?:nil\b|not\s+(?:applicable|required)|exempted\s+for\s+all)|\bno\s+(?:EMD|earnest\s+money|bid\s+security)\b[^.;]{0,30}\b(?:required|applicable|needed)|bid\s+secur\w+\s+declaration\s+(?:in\s+lieu|instead)"


def _asks_emd(c: Corpus) -> Sentence | None:
    """The line that asks for the EMD itself."""
    return next((s for s in c.items if re.search(_EMD_WORD, s.text, re.I) and re.search(r"\b(?:shall|must|should|has\s+to|have\s+to|to\s+be|is\s+to|required)\b[^.;]{0,80}\b(?:deposit|submit|furnish|paid|pay\b|accompan|enclos|upload)|\baccompanied\s+(?:by|with)", s.text, re.I)
                 and not re.search(r"successful|refund|return|forfeit|exempt|performance", s.text, re.I)), None)


def emd_rules(c: Corpus) -> dict[str, Any]:
    """
    {"validity": {"days", "days_max", "from": "bid_validity" | "opening" | "date" | "unclear", ...cite}, "validities": [every period stated],
     "validity_unread": cite of a validity sentence we could not read, "beneficiary": {"name", ...cite},
     "payee_unclear": the same when the name looks cut short}
    """
    out: dict[str, Any] = {}
    if stated := validity.emd_validity(c.items):
        out["validity"], out["validities"] = stated[0], stated[:6]
    elif s := c.find(_EMD_WORD, r"valid|वैध"):
        out["validity_unread"] = s.cite()
    named = []
    for s in c.items:
        if re.search(_EMD_WORD + r"|demand\s+draft|\bDD\b|\bFDR\b|banker'?s?\s+cheque", s.context, re.I) and not re.search(r"performance", s.text, re.I) and (name := _payee(s.text)):
            named.append((name, s))
    if named:
        # A table or a line wrap can cut the name. Another clause often has it whole: "Executive Engineer" -> "Executive Engineer, CED-I, New Delhi".
        def same(x: str) -> str:
            return re.sub(r"[^a-z0-9]", "", x.lower())

        def cut(x: tuple[str, Sentence]) -> bool:
            return bool(_CUT_NAME.search(x[0]) or re.search(re.escape(x[0]) + r"\W*\s(?:DD|FDR|BG|BC)\s*[,/]", x[1].text))
        first = named[0]
        if cut(first):
            first = max((x for x in named if same(x[0]).startswith(same(first[0])) and not cut(x)), key=lambda x: len(same(x[0])), default=first)
        out["payee_unclear" if cut(first) else "beneficiary"] = {"name": first[0], **first[1].cite()}
    if ways := emd_payment.read(c.items):
        out["ways"] = ways
    if split := emd_payment.parts(c.items):
        out["parts"] = split
    if least := emd_payment.share(c.items):
        out["share"] = least
    if not re.search(_NO_EMD, c.text(), re.I) and (s := _asks_emd(c)):
        out["asked"] = s.cite()
    if sums := emd_payment.amounts(c.items):
        out["amounts"] = sums
    return out


_FAVOUR = re.compile(r"(?:in\s+(?:the\s+)?favou?r\s+of|favouring|in\s+the\s+name\s+of|(?:drawn|made|payable|pledged)\s+(?:to|in\s+favou?r\s+of))\s*[:\-–]?\s*(?:the\s+)?[\"'“‘]?(?=[A-Z])", re.I)
_PAYEE_END = re.compile(r"\s(?:DD|FDR|BG|BC)\s*[,/]|[;\"”’\n(]|\.(?=\s|$)|,?\s*\b(?:payable|from|issued|valid|drawn|on\s+any|and\s+(?:shall|should|must|payable|valid|to\s+be|the)|as\s+(?:per|EMD|earnest)|towards|to\s+be\s+(?:deposited|submitted|paid|made|sent)|or\s+(?:an?|by|in|through|as)|with\s+(?:UTR|details|a\b|the)|in\s+the\s+(?:form|format|shape)|as\s+(?:mentioned|given|specified|prescribed|detailed)|shall|should|must|which|along\s+with|encashable|for\s+(?:an?\s+|the\s+)?"
                        r"(?:amount|sum|EMD)|having|is\s+to|has\s+to|is\s+required|before|with\s+validity|by\s+(?:way|means)|through|of\s+(?:Rs|₹)|along)\b", re.I)


# "In favour of the Authority", "in the name of the bidder": a role, not a name to write on an instrument.
_NO_NAME = re.compile(r"^(?:Authority|Bidd(?:er|ing)|Tenderer|Beneficiary|Mode\s+of|Employer|Purchaser|Buyer|Contractor|Owner|JV|Joint\s+Venture|Firm|Company|Name\s+of|Department|Client|Bank|Agency|Lead)\b(?!\s+(?:of|[A-Z][a-z]+\s+[A-Z]))|"
                      r"^Bidding|\bstamps?\b|Mode\s+of\s+Payment|^JV\b", re.I)


# An office with no place or department, or a name that stops in the middle: not a name to write on an instrument.
_CUT_NAME = re.compile(r"^(?:(?:The|Chief|Executive|Superintending|Assistant|Deputy|Joint|Additional|Senior|Divisional|District|Municipal|Managing|General|Finance|Accounts|Project)\s+)*"
                       r"(?:Engineer|Registrar|Director|Commissioner|Manager|Secretary|Principal|Chairman|Officer|Controller|Treasurer|Collector|President|Superintendent|Dean|CEO|CMO|Pay\s+and\s+Accounts\s+Officer)$|"
                       r"(?:\b(?:of|and|for|the|&)|[&/-])$", re.I)


def _payee(text: str) -> str | None:
    """The name after "in favour of", with its short forms kept whole: "Registrar, I.I.T. Delhi"."""
    m = next((x for x in _FAVOUR.finditer(text) if text[x.end():x.end() + 1].isupper()), None)
    if not m or re.search(r"power\s+of\s+attorney|stamp\s+duty", text, re.I):
        return None
    rest = text[m.end():m.end() + 170]
    end = len(rest)
    for stop in _PAYEE_END.finditer(rest):
        if stop.group() == "." and ends_in_abbreviation(rest[:stop.end()], rest[stop.end():].strip()) and rest[stop.end():].strip():
            continue
        end = stop.start()
        # "PWD (B&R) Division" keeps its bracket.
        if stop.group() == "(" and (b := re.match(r"\([^)]{1,20}\)\s*,?\s*[A-Z]", rest[stop.start():])) and b:
            end = len(rest)
            continue
        break
    name = rest[:end].strip(" ,-–'’")
    name = name if name.count("(") >= name.count(")") else name[:name.index(")")].strip(" ,")
    if _NO_NAME.search(name):
        return None
    name = name if re.search(r"(?:[A-Z]\.){2,}$|\b(?:Ltd|Pvt|Co)\.$", name) else name.rstrip(".")
    return name if len(name) > 3 else None


_SIZE = re.compile(r"(?<![\w.])(?P<n>\d+(?:\.\d+)?)\s*(?P<u>MB|KB|GB|(?:mega|kilo|giga)\s*bytes?)\b", re.I)
_WHOLE = re.compile(r"\btotal\b|\baggregate\b|\boverall\b|\bcombined\b|\btogether\b|\bentire\b|\bcumulative\b|\ball\s+(?:the\s+)?(?:files|documents|uploads)|(?:each|per|a|one|single|whole|complete)\s+(?:cover|packet|envelope|bid)\b", re.I)
_EACH = re.compile(r"\b(?:each|every|per|single|individual|any|one|a)\s+(?:\w+\s+){0,2}?(?:file|document|pdf|scan|upload|attachment)|\beach\b|\bindividual", re.I)
_FORMAT = re.compile(r"\b(?:jpe?g|png|tiff?|gif|xlsx?|excel|docx?|ms[\s-]*word|rar|zip|dwfx?|dwg|autocad)\b", re.I)
_PRICE_PART = re.compile(r"\bBOQ\b|bill\s+of\s+quantit|\bprice\b|financial|commercial|rate\s+sheet", re.I)


def _sizes(c: Corpus) -> list[tuple[str, float, Sentence]]:
    """("file" | "total", MB, sentence) for each upload limit; each size is read with the words around it only."""
    out: list[tuple[str, float, Sentence]] = []
    for s in c.items:
        text = fold_digits(s.text)
        found = list(_SIZE.finditer(text))
        if not found or not re.search(r"file|document|upload|pdf|scan|size|attachment|cover|फाइल", text, re.I):
            continue
        for n, m in enumerate(found):
            before = text[found[n - 1].end() if n else 0:m.start()]
            after = re.split(r"[,;.]|\band\b", text[m.end():found[n + 1].start() if n + 1 < len(found) else len(text)])[0]
            if re.search(r"\b(?:minimum|at\s+least|not\s+(?:be\s+)?less\s+than|between|from)\s*$|\bminimum\b[^,;.]{0,25}$|photo(?:graph)?s?\b|signature|bandwidth|\bRAM\b|speed|browser|\bJRE\b|version", before[-70:], re.I):
                continue
            if not re.search(r"size|exceed|more\s+than|maximum|\bmax\b|up\s*to|less\s+than|limit|within|below|under|above|beyond|larger|bigger|\btotal\b|aggregate|overall|combined|\beach\b|\bper\b|अधिक", before + after, re.I):
                continue
            unit = m["u"][0].upper()
            mb = float(m["n"]) * (1024 if unit == "G" else 1) / (1024 if unit == "K" else 1)
            each = _EACH.search(after) or _EACH.search(before)
            whole = _WHOLE.search(after) or _WHOLE.search(before)
            # Words after the size decide first: "5 MB each and 20 MB in total".
            scope = "file" if _EACH.search(after) and not _WHOLE.search(after) else "total" if _WHOLE.search(after) else "total" if whole and not each else "file" if each and not whole else \
                    ("total" if whole.start() > each.start() else "file") if whole and each else "file"
            out.append((scope, round(mb, 3), s))
    return out


def file_rules(c: Corpus) -> dict[str, Any]:
    """
    The upload limits the tender states: {"max_mb": 5, "scope": "file" | "total", "cite", "total_mb", "total_cite", "strict_mb", "strict_cite",
    "pdf_only": bool, "pdf_cite", "formats": [other types it names]}. `strict_mb`: a smaller limit stated somewhere else.
    """
    out: dict[str, Any] = {}
    sizes = _sizes(c)
    for scope, key, cite in (("total", "total_mb", "total_cite"), ("file", "max_mb", "cite")):
        rows = [(mb, s) for k, mb, s in sizes if k == scope]
        if rows:
            mb, s = max(rows, key=lambda x: x[0])
            out[key], out[cite] = mb, s.cite()
            low, at = min(rows, key=lambda x: x[0])
            if scope == "file" and low < mb:
                out["strict_mb"], out["strict_cite"] = low, at.cite()
    if "max_mb" in out:
        out["scope"] = "file"
    elif "total_mb" in out:
        out["max_mb"], out["cite"], out["scope"] = out.pop("total_mb"), out.pop("total_cite"), "total"

    formats: set[str] = set()
    only = named = None
    for s in c.items:
        t = s.text
        if not re.search(r"\bPDF\b|format|upload|scan|file", t, re.I):
            continue
        for part in re.split(r"[;,]|\band\b|\bwhile\b|\bwhereas\b|\bbut\b", t):
            if not _PRICE_PART.search(part):
                formats |= {x.lower() for x in _FORMAT.findall(part)}
        if re.search(r"\bPDF\b", t, re.I) and re.search(r"format|only|shall|should|must|may\b|upload|scan|convert|accept|allow|reject|\bin\s+\.?PDF", t, re.I):
            named = named or s
            # "only" must belong to PDF: "only in PDF", "PDF format only", "no other format", "other than PDF ... rejected".
            tied = re.search(r"\b(?:only|exclusively|solely)\b(?:(?!\b(?:xlsx?|excel|BOQ|jpe?g|docx?)\b)[^;.,]){0,35}?\bPDF\b|\bPDF\b(?:(?!\b(?:xlsx?|excel|BOQ|jpe?g|docx?|price)\b)[^;.,]){0,30}?\b(?:only|alone|exclusively)\b|"
                             r"\b(?:other\s+than|except)\s+(?:in\s+)?PDF\b|\bPDF\b[^;]{0,60}\bno\s+other\s+format", t, re.I)
            if tied and not re.search(r"not\s+(?:necessarily\s+)?(?:only|limited)", t, re.I):
                only = only or s
    if named:
        out["pdf_only"], out["pdf_cite"], out["formats"] = bool(only) and not formats, (only or named).cite(), sorted(formats)
    return out


def validity_days(c: Corpus) -> dict | None:
    """{"days", "days_max", "conflict"?, ...cite}: how long the bid must stay open."""
    return validity.bid_validity(c.items)


def bid_capacity_formula(c: Corpus) -> dict | None:
    """{"multiplier": "2", ...cite} for a formula of the shape multiplier x A x N - B."""
    x = r"\s*[x×*X.]?\s*"
    s = c.find(rf"(?:\d(?:\.\d+)?{x}\(?\s*A{x}N|A{x}N{x}\d(?:\.\d+)?)[\s)\]]*[-–−]\s*B")
    if not s:
        return None
    m = re.search(rf"(\d(?:\.\d+)?){x}\(?\s*A{x}N|A{x}N{x}(\d(?:\.\d+)?)", s.text, re.I)
    if not m:
        return None
    a = c.find(r"\bA\s*[=:–-]|(?:maximum|highest|max\.?)\s+(?:annual\s+)?(?:value|turn)", r"(?:last|past|previous|preceding)\s+\S+")
    return {"multiplier": m.group(1) or m.group(2), "years": last_years(a.text) if a else None, **s.cite()}


_GST = r"(?:\bGST\b|goods\s+(?:and|&)\s+services?\s+tax|जीएसटी)"
_NOT_THE_RATE = re.compile(r"\bTDS\b|\bTCS\b|deduct|withh[eo]ld|at\s+source|\bcess\b|recover|penalt|interest|works\s+contract\s+tax|income\s+tax", re.I)
_ABOUT_PRICE = re.compile(r"\brates?\b|\bpric(?:e|es|ing)\b|quot|\boffer|(?:bid|tendered|contract)\s+(?:amount|value|sum)|\bcost\b|\bamount\b|\bbids?\b|दर", re.I)
_OTHER_SUM = re.compile(r"turn\s*-?over|(?:tender|document|processing|bid)\s+(?:document\s+)?fee|cost\s+of\s+(?:tender|bid|document)|similar\s+works?|work\s+done|completed|experience|estimated\s+cost|\bPAC\b|put\s+to\s+tender", re.I)
_SLABS = {"3", "5", "12", "18", "28", "40"}


def _gst_mode(text: str) -> str | None:
    out = re.search(rf"(?:exclu(?:ding|sive\s+of|des?)|except(?:ing)?|without|other\s+than|\bplus|not\s+(?:be\s+)?includ(?:e|ing|ed)|net\s+of)\s+(?:the\s+)?(?:applicable\s+)?{_GST}|"
                    rf"{_GST}[^.;]{{0,60}}?(?:\bextra\b|separately|in\s+addition|over\s+and\s+above|reimburs|not\s+(?:be\s+)?includ|\bexclu)", text, re.I)
    inside = re.search(rf"(?<!not )(?<!not be )\binclu(?:ding|sive\s+of|de[sd]?)\b[^.;]{{0,80}}?(?:{_GST}|all\s+(?:\w+\s+)?taxes)|{_GST}[^.;]{{0,40}}?(?:is|are|shall\s+be|be|deemed)\s+(?:deemed\s+)?(?:to\s+be\s+)?(?:included|inclusive)|"
                       rf"{_GST}[^.;]{{0,60}}?\b(?:no(?:t|thing)?|never)\b[^.;]{{0,25}}?(?:\bextra\b|separately|in\s+addition|over\s+and\s+above|reimburs)|\bno(?:thing)?\s+(?:extra|separate|additional)\b[^.;]{{0,40}}?{_GST}|"
                       rf"{_GST}[^.;]{{0,40}}?borne\s+by\s+the\s+(?:contractor|bidder|tenderer|agency)", text, re.I)
    if out and re.search(r"\b(?:no|not|nothing|never)\b(?!\s+(?:be\s+)?inclu)[^.;]{0,25}(?:\bextra\b|separately|in\s+addition|over\s+and\s+above|reimburs)", out.group(), re.I):
        out = None
    return "extra" if out else "included" if inside else None


def _gst_percent(items: list[Sentence]) -> str | None:
    """The rate of GST itself, when the page gives one and only one. The 2% deducted at source is not it."""
    found: set[str] = set()
    for s in items:
        for part in re.split(r"[;,](?!\d)|\.\s", _hundreds(s.text)):
            for m in re.finditer(rf"{_GST}[^%\d]{{0,40}}?(\d{{1,2}}(?:\.\d+)?)%|(\d{{1,2}}(?:\.\d+)?)%\s*(?:of\s+|as\s+|towards\s+)?{_GST}", part, re.I):
                n = (m[1] or m[2])
                if n in _SLABS and not _NOT_THE_RATE.search(part):
                    found.add(n)
                    found |= set(re.findall(r"(\d{1,2})%", part)) & _SLABS  # "12% or 18% as the case may be"
    return found.pop() if len(found) == 1 else None


def _low_threshold(text: str) -> str | None:
    """How far below the estimate the tender's rule starts, in percent. "Below 80% of the estimate" is 20; "below 10% of the estimate" is 10."""
    t = _hundreds(text)
    est = r"(?:the\s+)?(?:\w+\s+){0,3}?(?:estimat\w*|project|tender\w*|departmental|\bPAC\b|\bNIT\b|put\s+to|amount|cost|schedule|value)"
    n = r"(\d{1,2}(?:\.\d+)?)%"
    found: list[Decimal] = []
    for m in re.finditer(rf"\b(?:below|less\s+than|lower\s+than|under|up\s*to|less|lower)\s+(?:by\s+)?(?:more\s+than\s+)?{n}\s*(?:of|from)?\s*{est}|{n}\s+or\s+(?:less|lower)\s+(?:of|than)\s+{est}", t, re.I):
        v = Decimal(m[1] or m[2])
        # A share of the estimate from 60% up can only be the price itself; up to 40% it can only be the gap.
        if v >= 60:
            found.append(100 - v)
        elif v <= 40 and not re.match(r"up\s*to", m.group(), re.I):
            found.append(v)
    for m in re.finditer(rf"{n}(?:\s+or\s+more)?\s*(?:and\s+(?:up\s*to|above)\s+[\d.]+%\s*)?(?:below|less\b|lower\b)|\b(?:below|less|lower)\b[^.;%\d]{{0,60}}?\b(?:by|beyond|exceeding|over)\s+(?:more\s+than\s+|over\s+)?{n}|\b(?:below|less|lower)\s+(?:by\s+)?(?:more\s+than\s+|over\s+)?{n}(?!\s*(?:of|from)\b)", t, re.I):
        v = Decimal(next(x for x in m.groups() if x))
        if v <= 40:
            found.append(v)
    return f"{min(found).normalize():f}" if found else None


def price_rules(c: Corpus) -> dict[str, Any]:
    """How the price is asked for: basis (percentage / item / lump sum), GST wording and the low-bid rule."""
    out: dict[str, Any] = {}
    for basis, rx in (("percentage", r"percentage\s+rate|percent(?:age)?\s+(?:above|below)|above\s*/\s*below|\bat\s+par\b"),
                      ("item", r"\bitem\s+(?:wise\s+)?rates?\b|item-?\s?wise\s+rate|\b(?:unit\s+)?rates?\s+(?:of|for|against|in\s+respect\s+of)\s+(?:each|every|all|individual|the\s+individual)\s+(?:and\s+every\s+)?(?:the\s+)?(?:\w+\s+)?items?\b|"
                               r"\b(?:each|every|all\s+the)\s+items?\b[^.;]{0,40}\b(?:rates?|priced)\b|\bunit\s+rates?\b[^.;]{0,60}\bitems?\b|मद\s*-?\s*वार\s+दर|प्रत्येक\s+मद"), ("lump_sum", r"lump\s*-?\s*sum\s+(?:tender|bid|contract|basis|price|quote|offer)")):
        if s := c.find(rx):
            out["basis"] = {"value": basis, **s.cite()}
            break
    modes: list[tuple[str, Sentence]] = []
    for s in c.items:
        if _ABOUT_PRICE.search(s.text) and (mode := _gst_mode(s.text)) and (not _OTHER_SUM.search(s.text) or re.search(r"\bquot|\brates?\b", s.text, re.I)):
            modes.append((mode, s))
    if modes and len({m for m, _ in modes}) == 1:
        mode, s = modes[0]
        near = [x for x in c.items if x.doc_id == s.doc_id and x.page == s.page]
        out["gst"] = {"mode": mode, "percent": _gst_percent(near), **s.cite()}
    elif modes:
        out["gst_unclear"] = next(s for m, s in modes if m != modes[0][0]).cite()  # the tender says both
    low = (r"abnormally\s+low|unbalanced\s+(?:bid|tender|rate)|(?:additional|extra|differential)\s+(?:performance\s+)?(?:security|guarantee)|"
           r"(?:below|less\s+than|lower\s+than)\s+[^.]{0,40}(?:estimat|tender|departmental)|\d+\s*(?:%|per\s*cent)\s*(?:or\s+more\s+)?(?:below|less|lower)")
    rows = [s for s in c.items if re.search(low, s.text, re.I) and re.search(r"%|per\s*cent|abnormally", s.text, re.I)]
    if rows:
        s, limit = next(((x, v) for x in rows if (v := _low_threshold(x.text))), (rows[0], None))
        rule: dict[str, Any] = {**s.cite()}
        t = _hundreds(s.text)
        if limit:
            rule["below_percent"] = limit
        if re.search(r"(?:additional|extra|differential)\s+(?:performance\s+)?(?:security|guarantee)", t, re.I) and (
                m := re.search(r"difference\s+between\s+(?:the\s+)?(\d{2}(?:\.\d+)?)\s*%\s+of\s+(?:the\s+)?(?:estimated|project|tender|departmental)[^.]{0,60}\band\s+(?:the\s+)?(?:quoted|tendered|bid|offered|contract)", t, re.I)):
            rule["security_from_percent"] = m.group(1)
        out["low_bid"] = rule
    return out
