"""
Deterministic Indian-rupee amount parser (shared by extraction, eligibility, BOQ and corrigendum diffs).

Every amount is returned as an integer number of rupees. Handles ₹ / Rs / Rs. / INR / Rupees / रु. / रुपये,
Indian digit grouping (2,08,000 / 10,40,00,000), Devanagari digits, crore / cr / करोड़, lakh / lac / L / लाख,
thousand, "1 crore 35 lakh", a trailing "/-", and amounts in words in English and Hindi.
A number counts as money only when a currency marker, a scale word or "/-" says so: dates, percentages, clause
numbers, quantities and phone numbers are never read as amounts, and a bare number is never guessed to be crores.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

# Every Indian script's digits. The name is older than the other scripts.
DEVANAGARI_DIGITS = {base + 0x66 + i: str(i) for base in range(0x0900, 0x0D80, 0x80) for i in range(10)}

_CRORE_HI = r"करोड(?:़)?|करोड़"  # with or without the nukta, composed or not
_SCALE_PATTERNS = [
    (re.compile(rf"(?:crores?|cr\.?|{_CRORE_HI})", re.I), 10_000_000),
    (re.compile(r"(?:lakhs?|lacs?|l|लाख)", re.I), 100_000),
    (re.compile(r"(?:thousand|हज(?:़)?ार|हज़ार)", re.I), 1_000),
    (re.compile(r"(?:million|mn)", re.I), 1_000_000),
    (re.compile(r"(?:billion|bn)", re.I), 1_000_000_000),
]
_UNIT = rf"crores?|cr\.?|{_CRORE_HI}|lakhs?|lacs?|लाख|thousand|हज(?:़)?ार|हज़ार|million|mn|billion|bn"
_UNIT_END = r"(?![a-zऀ-ॣ])"
_CUR = r"₹|(?<![a-z])rs(?![a-z])\.?|(?<![a-z])inr(?![a-z])|(?<![a-z])rupees?(?![a-z])|(?<![ऀ-ॿ])र[ुू](?:पये|पए|पया|पयों|\.|॰|[0०](?=\s*\d))?(?![ऀ-ॣ])"


@lru_cache(maxsize=None)
def bounded(pattern: str, flags: int = 0, gap: int = 20) -> re.Pattern:
    """`re.compile`, with every run of spaces and digits given a longest length. A page of blanks or digits, as a broken
    scan gives them, would otherwise be read again from each of its characters."""
    for open_run, most in ((r"\s", gap), (r"\d", 20), (r"[\d.,]", 30), (r"[\d,.]", 30), (r"[\d,]", 30)):
        pattern = pattern.replace(open_run + "*", f"{open_run}{{0,{most}}}").replace(open_run + "+", f"{open_run}{{1,{most}}}")
    return re.compile(pattern, flags)


_NUM = r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?"
# one figure broken by blanks at its commas, as scans and narrow columns give it: "3, 50,00,000", "18 , 40 , 000"
SPACED_NUM = r"\d{1,3}(?:\s?,\s?\d{2})*\s?,\s?\d{3}(?![\d,])(?:\.\d+)?"
# only after a currency marker: also "Rs. 1,350000"
_NUM_LOOSE = SPACED_NUM + r"|\d{1,3}(?:\s,\s\d{2,3})+|\d[\d,]*\d(?:\.\d+)?|\d+(?:\.\d+)?"
_AFTER = r"(?!\d|,\d|\.\d)"
_AMOUNT_RE = bounded(   # the figure may stand far from its "Rs." in a table
    rf"(?:(?P<cur>{_CUR})\s*[.:=,]?\s*(?P<num>{_NUM_LOOSE}){_AFTER}(?:\s*(?P<unit>{_UNIT}|l){_UNIT_END})?"
    rf"|(?<![\w.,/:\-])(?P<num2>{_NUM}){_AFTER}(?:\s*(?P<unit2>{_UNIT}){_UNIT_END}"
    rf"|(?P<post>\s*/-|\s*/=|\s*(?:rupees?(?![a-z])|र[ुू]पये|र[ुू]पए))))",
    re.IGNORECASE, gap=200,
)
_SUBUNIT_RE = bounded(rf"\s*(?:,\s*)?(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>{_UNIT}){_UNIT_END}", re.I)
# "5 lakh litres", "2 lakh population", "144 Cr.P.C.": scaled numbers that are not money
_NOT_MONEY_AFTER = bounded(
    r"\.?\s*(?:\(s\)\s*)?(?:p\.?\s*c\b|litres?|liters?|ltrs?|kl\b|nos?\b|units?\b|bricks?|tonnes?|tons?|mt\b|kgs?\b|km\b|"
    r"sq\.?|cum\b|cu\.|persons?|people|population|bags?|met(?:re|er)s?|cubic|trees?|saplings?|लीटर|घन|वर्ग|जनसंख्या)", re.I)
_PERCENT_AFTER = bounded(r"\s*(?:%|per\s*cent|percent|प्रतिशत)", re.I)
_BARE_RE = bounded(rf"\s*(?P<num>{_NUM})\s*(?:/-|/=)?\s*")
_HEADER_SCALE_RE = re.compile(rf"(?:\b[il]n|में|\()\s*(?:rs\.?\s*|₹\s*|inr\s*)?(?:in\s*)?(?P<unit>{_UNIT}){_UNIT_END}|(?P<unit2>लाख|{_CRORE_HI})\s*में", re.I)

_SMALL = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_HINDI = (
    "एक दो तीन चार पांच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस बीस "
    "इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस "
    "इकतालीस बयालीस तैंतालीस चौवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ "
    "इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उनासी अस्सी "
    "इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे"
).split()


def _hi(word: str) -> str:
    """Hindi spelling fold: no nukta, no nasal marks, so पाँच / पांच / पांच match."""
    word = word.replace("ड़", "ड").replace("ज़", "ज").replace("ढ़", "ढ")
    return re.sub("[़ँं]", "", word)


_SMALL.update({_hi(w): i for i, w in enumerate(_HINDI, start=1)})
_SMALL.update({_hi("छः"): 6, _hi("छ"): 6, _hi("पन्द्रह"): 15, _hi("शून्य"): 0})
_HUNDRED = {"hundred", "सौ"}
_WORD_SCALES = {"crore": 10_000_000, "crores": 10_000_000, "lakh": 100_000, "lakhs": 100_000,
                "lac": 100_000, "lacs": 100_000, "thousand": 1_000, _hi("करोड़"): 10_000_000, "लाख": 100_000,
                _hi("हज़ार"): 1_000}
# Said before a number ("साढ़े तीन लाख" is 3.5 lakh), and one and a half, two and a half. The Latin names are those a
# notice in another language is given in its English view (tender_glossary).
_PARTS = {_hi("सवा"): 0.25, "sava": 0.25, _hi("साढ़े"): 0.5, "sade": 0.5, _hi("पौने"): -0.25, "paune": -0.25}
_HALVES = {_hi("डेढ़"): 1.5, "dedh": 1.5, _hi("ढाई"): 2.5, _hi("अढ़ाई"): 2.5, "dhai": 2.5}
_CURRENCY_WORDS = {"rupees", "rupee", "rs", "inr", "रुपये", "रूपये", "रुपए", "रूपए", "रुपया", "रु", "रू"}
_FILLERS = {"and", "एव", "और", "only", "मात्र"}
_WORD_RE = re.compile(r"[a-z]+|[ऀ-ॣ]+", re.I)


@dataclass(frozen=True)
class Money:
    value: int   # rupees
    start: int   # span in the text that was searched
    end: int


def fold_digits(text: str) -> str:
    """Devanagari digits as ASCII digits; every character keeps its position."""
    return text.translate(DEVANAGARI_DIGITS)


def _scale(unit: str | None) -> int:
    if unit:
        for pattern, factor in _SCALE_PATTERNS:
            if pattern.fullmatch(unit.strip()):
                return factor
    return 1


def _to_int(num: str, unit: str | None) -> int:
    return int(round(float(re.sub(r"[,\s]", "", num)) * _scale(unit)))


def digits_of(text: str) -> str:
    """The digits of an amount written without a scale word, blanks and commas left out: "2 40 000.00/-" -> "240000"."""
    t = fold_digits(text)
    return "" if re.search(rf"(?:{_UNIT}|\d\s*l){_UNIT_END}", t, re.I) else re.sub(r"[,\s]", "", re.sub(r"\.\d{1,2}(?!\d)", "", t))


def word_value(word: str) -> int | None:
    """What a Hindi number word is worth; None for any other word."""
    return _SMALL.get(_hi(word)) if word and word[0] > "z" else None


def _word_amounts(text: str) -> list[Money]:
    """Runs of number words that name a currency or a scale ("Rupees One Crore Thirty Five Lakh only")."""
    out: list[Money] = []
    run: list[tuple[str, int, int]] = []

    def close() -> None:
        while run and run[-1][0] in _FILLERS:
            run.pop()
        words = [w for w, _, _ in run]
        numeric = [w for w in words if w in _SMALL or w in _HUNDRED or w in _WORD_SCALES or w in _PARTS or w in _HALVES]
        marked = any(w in _CURRENCY_WORDS or w in _WORD_SCALES or w in _HUNDRED for w in words)
        # "crore" alone (from "1.35 Crore") is a scale of a figure, not an amount in words
        if marked and any(w in _SMALL or w in _HALVES or w in _PARTS for w in numeric):
            total = current = 0
            for w in numeric:
                if w in _SMALL:
                    current += _SMALL[w]
                elif w in _PARTS or w in _HALVES:
                    current += _PARTS.get(w) or _HALVES[w]
                elif w in _HUNDRED:
                    current = (current or 1) * 100
                else:
                    total += (current if current > 0.5 else 1 + current) * _WORD_SCALES[w]  # "सवा लाख" is 1.25 lakh
                    current = 0
            out.append(Money(int(round(total + current)), run[0][1], run[-1][2]))
        run.clear()

    last_end = None
    for m in _WORD_RE.finditer(text):
        word = _hi(m.group().lower())
        known = word in _SMALL or word in _PARTS or word in _HALVES or word in _HUNDRED or word in _WORD_SCALES or word in _CURRENCY_WORDS
        gap = text[last_end:m.start()] if last_end is not None else ""
        if run and re.search(r"[^\s\-,./]", gap):
            close()
        if known or (run and word in _FILLERS):
            if word in _CURRENCY_WORDS and any(w in _SMALL or w in _HALVES or w in _WORD_SCALES for w, _, _ in run):
                run.append((word, m.start(), m.end()))
                close()
            else:
                run.append((word, m.start(), m.end()))
        elif run:
            close()
        last_end = m.end()
    if run:
        close()
    return out


def find_money(text: str | None) -> list[Money]:
    """Every rupee amount in `text` with its span, in order. An amount repeated in words is reported once."""
    return list(_find_money(text)) if text else []


@lru_cache(maxsize=2048)
def _find_money(text: str) -> tuple[Money, ...]:
    t = fold_digits(text)
    out: list[Money] = []
    pos = 0
    while m := _AMOUNT_RE.search(t, pos):
        num, unit = m.group("num") or m.group("num2"), m.group("unit") or m.group("unit2")
        end = m.end()
        pos = end
        if _PERCENT_AFTER.match(t, end) or (unit and _NOT_MONEY_AFTER.match(t, end) and not m.group("cur")):
            continue
        value, scale = _to_int(num, unit), _scale(unit)
        while scale > 1_000 and (sub := _SUBUNIT_RE.match(t, end)):  # "1 crore 35 lakh"
            sub_scale = _scale(sub.group("unit"))
            if sub_scale >= scale or t[end:sub.start("num")].count(","):
                break
            value += _to_int(sub.group("num"), sub.group("unit"))
            scale, end = sub_scale, sub.end()
        pos = max(pos, end)
        out.append(Money(value, m.start(), end))
    taken = list(out)
    for w in _word_amounts(t):
        if any(a.start < w.end and w.start < a.end for a in taken):
            continue
        before = max((a for a in taken if a.end <= w.start), key=lambda a: a.end, default=None)
        if before and before.value == w.value and w.start - before.end < 40:
            continue
        out.append(w)
    return tuple(sorted(out, key=lambda a: a.start))


def format_inr(value: float) -> str:
    """Rs. in Indian grouping: ₹12,40,000."""
    n = str(int(round(float(value))))
    head, tail = n[:-3], n[-3:]
    head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
    return f"₹{head},{tail}" if head else f"₹{tail}"


def find_amounts(text: str | None) -> list[int]:
    """Every rupee amount in `text` that carries a currency marker or a scale word, in order of appearance."""
    return [m.value for m in find_money(text)]


MOST_RUPEES = 10 ** 12  # ₹1 lakh crore


def scaled(figure: float, scale: int) -> int:
    """A figure under "Rs. in Lakh". One that would pass ₹1 lakh crore was written in full rupees in spite of the heading."""
    return int(round(figure if figure * scale > MOST_RUPEES else figure * scale))


def header_scale(text: str | None) -> int:
    """1,00,000 for a column headed "Rs. in Lakhs", 1,00,00,000 for "(₹ in Crore)", else 1."""
    m = _HEADER_SCALE_RE.search(text or "")
    return _scale(m.group("unit") or m.group("unit2")) if m else 1


def parse_inr(text: str | None) -> int | None:
    """The first rupee amount stated in `text` (digits with marker/scale, a bare number, or words), else None."""
    if text is None:
        return None
    text = fold_digits(str(text))
    if not text.strip():
        return None
    scale = header_scale(text)
    if scale > 1:  # "245.67 (Rs. in lakhs)"
        numbers = re.findall(rf"(?<![\w.,]){_NUM}{_AFTER}", _HEADER_SCALE_RE.sub(" ", text))
        if len(numbers) == 1:
            return scaled(float(numbers[0].replace(",", "")), scale)
    amounts = find_amounts(text)
    if amounts:
        return amounts[0]
    bare = _BARE_RE.fullmatch(text)
    return _to_int(bare.group("num"), None) if bare else None
