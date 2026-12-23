"""
Words that the PDF text broke apart: "duri ng", "a g e n c y", "a t l e a s t T e n Y e a r s". A break is closed only
when the joined word is one that tender clauses use and a part of it is not, so two real words are never run together.
"""
from __future__ import annotations

import re
from functools import lru_cache

from app.services import clause_residue, clause_weight
from app.services.clause_text import WORD_NUM
from app.services.money_parse import bounded

_EXTRA = """average annual turnover turnovers during preceding previous financial years solvency experience similar completed completion execution executed construction supply supplied supplying services service housekeeping
institution institutions university universities government department departments undertaking undertakings private public sector enterprise enterprises proprietor partnership consortium venture joint
costing works project projects contract contracts order orders lakh lakhs crore crores rupees estimated satisfactory satisfactorily successfully certificate certificates registration registered enlisted enlistment
agency agencies company companies firm firms bidder bidders tenderer contractor contractors minimum maximum independent separate different working capital worth positive profit loss incurred submission opening closing"""


@lru_cache(maxsize=1)
def _words() -> frozenset[str]:
    every = clause_residue._COMMON.union(*clause_residue._VOCAB.values()) | clause_weight._LIGHT | set(WORD_NUM) | set(_EXTRA.split())
    return frozenset(w for w in every if w.isascii() and w.isalpha() and (len(w) > 1 or w == "a"))


def _segment(letters: str) -> str | None:
    """"atleastten" as "atleast ten": the fewest known words that make up the letters; None when none do."""
    low, best = letters.lower(), {0: ()}
    for end in range(1, len(low) + 1):
        for start in range(max(0, end - 16), end):
            if start in best and low[start:end] in _words() and (end not in best or len(best[start]) + 1 < len(best[end])):
                best[end] = (*best[start], (start, end))
    return " ".join(letters[a:b] for a, b in best[len(low)]) if len(low) in best else None


_SPACED_RE = re.compile(r"(?<![A-Za-z.&/])(?:[A-Za-z] ){3,}[A-Za-z](?![A-Za-z.&/])")
_PAIR_RE = re.compile(r"(?<![\w.&/'’-])([A-Za-z]+) ([a-z]+)(?![\w.&/'’-])")


def _join_letters(m: re.Match) -> str:
    # A capital opens a word: "a t l e a s t T e n" is "atleast Ten". All capitals have no such mark.
    run = m.group(0).replace(" ", "")
    parts = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", run)
    words = [_segment(p) for p in parts]
    return " ".join(words) if all(words) and max(map(len, parts)) > 2 else m.group(0)


def _join_pair(m: re.Match) -> str:
    a, b = m.group(1), m.group(2)
    known, low = _words(), (a + b).lower()
    if (a.lower(), b) == ("no", "t"):       # a lost "not" would turn the clause round
        return a + b
    broken = a.lower() not in known or b not in known
    return a + b if broken and len(low) > 4 and low in known and not (len(a) > 1 and a.isupper()) else m.group(0)


_VOLTS = ("110", "132", "220", "400", "765")
_SPLIT_VOLTS_RE = re.compile(r"(?<![\d.,])(\d) (\d{2})(?=\s*kv\b)", re.I)

_HINDI_RUN_RE = re.compile(r"[ऀ-ॿ](?:[ऀ-ॿ\s\d.,:;/()'‘’“”।-]|(?:Lakhs?|Lacs?|Crores?|Cr|Rs)\b)*", re.I)
_HINDI_TURNS_RE = re.compile("केवल|सिर्फ|मात्र|यदि|नहीं|नही|अथवा|(?<![ऀ-ॿ])या(?![ऀ-ॿ])|छूट|शिथिल|छोड़|अलावा|प्रत्येक|राज्य|प्रदेश|जिल|संभाग")


_HINDI_DUTY_RE = re.compile("है(?=\\s|$)|हो(?=\\s|$)|होना|होनी|होने|चाहिए|चािहए|अनिवार्य|आवश्यक|जरूरी|ज़रूरी")


def without_hindi_half(text: str) -> str | None:
    """
    The English half of a clause printed in both languages. The Hindi half says the same, so it is left out only when
    every figure in it stands in the English as well, and no word in it limits, excepts or names a place.
    """
    runs = list(_HINDI_RUN_RE.finditer(text))
    english = _HINDI_RUN_RE.sub(" ", text)
    if not runs or "/" not in text or len(re.findall(r"[A-Za-z]{3,}", english)) < 6:
        return None
    figures = lambda t: {f.rstrip(".,").lstrip("0") for f in re.findall(r"\d[\d.,]*", t)} - {""}  # noqa: E731
    # The figure may stand after the Hindi words alone: "Turnover (For 3 Years)/ बिडर का औसत 431 Lakh".
    last = bounded(r"\d[\d.,]*\s*(?:Lakhs?|Lacs?|Crores?|Cr)\b[^ऀ-ॿ]*$", re.I).search(text)
    if last and not figures(last.group(0)) <= figures(english):
        english = f"{english.rstrip()} {last.group(0)}"
    beside = lambda m: "/" in m.group(0)[-3:] or text[:m.start()].rstrip().endswith("/")  # noqa: E731
    for m in runs:
        said, own = m.group(0), figures(m.group(0))
        if _HINDI_TURNS_RE.search(said) or own - figures(english):
            return None
        # Without a figure to match, only a short name beside the English one is a translation; a sentence may ask for more.
        if not own and (len(said.split()) > 6 or _HINDI_DUTY_RE.search(said) or not beside(m) and not any(beside(x) for x in runs)):
            return None
        if own and len(re.findall("।|है(?=\\s|$)|चाहिए", said)) > 1:
            return None
    return re.sub(r"\s+", " ", english).strip()


# "31 – 3 –2017", "2015- 16 to 2019-20": dates with gaps in them
_GAP_DATE_RE = re.compile(r"(?<![\d.,/-])(\d{1,2})\s*[-–—]\s*(\d{1,2})\s*[-–—]\s*(20\d\d)(?!\d)")
_GAP_FY_RE = re.compile(r"(?<![\d.,/-])(20\d\d)\s*[-–—]\s+(\d\d)(?![\d.,%/])")
_UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_WORD_PCT_RE = re.compile(rf"\b(?:({'|'.join(_TENS)})(?:[\s-]+({'|'.join(list(_UNITS)[1:10])}))?|({'|'.join(list(_UNITS)[1:])}))\s+(?=per\s*cent\b|%)", re.I)
_QUOTED_NUMBER_RE = re.compile(rf"[“\"”‘']({'|'.join(list(_UNITS)[1:])}|\d{{1,2}})[”\"“’'](?=\s*(?:years?|yrs?|months?)\b)", re.I)
_RUN_ON_RE = re.compile(r"(?<![\w-])(the|of|and|not)([a-z]{7,})\b")


def _spelled_pct(m: re.Match) -> str:
    n = _TENS[m.group(1).lower()] + _UNITS.get((m.group(2) or "").lower(), 0) if m.group(1) else _UNITS[m.group(3).lower()]
    return f"{n} "


def _open_run_on(m: re.Match) -> str:
    """"theestimated": two known words with the space lost between them."""
    return f"{m.group(1)} {m.group(2)}" if m.group(2) in _words() and m.group(0).lower() not in _words() else m.group(0)


def repair(text: str | None) -> str:
    # Bullets from a symbol font come out as private characters.
    t = re.sub(r"\s+", " ", re.sub("[\ue000-\uf8ff]", " ", text or "")).strip()
    t = _GAP_DATE_RE.sub(lambda m: f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if 1 <= int(m.group(2)) <= 12 and int(m.group(1)) <= 31 else m.group(0), t)
    t = _GAP_FY_RE.sub(lambda m: f"{m.group(1)}-{m.group(2)}" if int(m.group(2)) == (int(m.group(1)) + 1) % 100 else m.group(0), t)
    t = _WORD_PCT_RE.sub(_spelled_pct, t)
    t = _RUN_ON_RE.sub(_open_run_on, _QUOTED_NUMBER_RE.sub(r"\1", t))
    t = _SPLIT_VOLTS_RE.sub(lambda m: m.group(1) + m.group(2) if m.group(1) + m.group(2) in _VOLTS else m.group(0), t)
    t = _SPACED_RE.sub(_join_letters, t)
    out, pos = [], 0
    while m := _PAIR_RE.search(t, pos):        # pairs may overlap: "the duri ng" is looked at as "the duri" and "duri ng"
        joined = _join_pair(m)
        if joined != m.group(0):
            out.append(t[pos:m.start()] + joined)
            pos = m.end()
        else:
            out.append(t[pos:m.start(2)])
            pos = m.start(2)
    return "".join(out) + t[pos:]
