"""
Has the bidder's price slipped into a paper that is opened before the price cover?

Every amount in such a paper must have a reason to be there: words beside it that say what it is (EMD, turnover, a past
work ...), or a figure we know from the tender or the company. Words of an offer make it a leak. An amount with no
reason is reported as a doubt for the user to look at, never passed as fine.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Iterable

from app.services.bidpack.money import dec, paise
from app.services.money_parse import Money, find_money, fold_digits

_UNIT = re.compile(r"^\s*(?:/-)?\s*(?:only\s*)?(?:/|per\s+|प्रति\s+)\s*(?:cum|cu\.?\s?m|sqm|sq\.?\s?m|sq\.?\s?ft|m3|m2|rmt|r\.?\s?m\.?t|metre|meter|mtr|kg|quintal|mt\b|tonne|nos?\b|each|unit|litre|km|bag|set|hour|day|month|person|घन|वर्ग)", re.I)
_PRICE_WORD = r"(?:bid|offer|price|rate|quote|quotation|charges?|fees?|cost|amount|consideration|remuneration)"
_QUOTE = re.compile(
    rf"\b(?:we|our|i|bidder)\b[^.;₹]{{0,40}}\b(?:quote[ds]?|offer(?:ed|ing)?|bid(?:ding)?\s+(?:price|amount|value))|\bquoted?\b|\bquoting\b|quotation|"
    rf"\b(?:our|total|net|final|financial|commercial|all[\s-]*inclusive|lump\s*-?\s*sum|lumpsum)\s+(?:financial\s+|commercial\s+|bid\s+|offer(?:ed)?\s+|tendered\s+|project\s+|contract\s+|professional\s+|consultancy\s+|service\s+)*{_PRICE_WORD}|"
    rf"\b(?:professional|consultancy|consulting|service|management|monthly)\s+(?:fees?|charges?)|"
    rf"\b(?:bid|offer(?:ed)?|tendered)\s+(?:price|amount|value|rate|sum)|\bL-?1\s+price|price\s+offered|rate\s+offered|\bour\s+(?:\w+\s+)?estimate\b|"
    rf"हमार[ीाे]\s+(?:\S+\s+){{0,2}}(?:दर|मूल्य|राशि|प्रस्ताव|लागत)|उद्धृत|प्रस्तावित\s+(?:दर|मूल्य|राशि)|कोटेशन", re.I)
# "Our total price ... is Rs. X": nothing in between can change what X is.
_OUR_PRICE_IS = re.compile(rf"\bour\s+(?:\w+\s+){{0,3}}{_PRICE_WORD}\b[^.;₹]{{0,50}}\b(?:is|of|=|:)\s*$", re.I)
_WORK_VERB = (r"(?:do(?:ing)?|execut(?:e|ing)|complet(?:e|ing)|carry(?:ing)?\s+out|perform(?:ing)?|deliver(?:ing)?|suppl(?:y|ying)|provid(?:e|ing)|undertak(?:e|ing)|tak(?:e|ing)\s+up|"
              r"construct(?:ing)?|build(?:ing)?|finish(?:ing)?|render(?:ing)?|install(?:ing)?|charg(?:e|ing)|accept(?:ing)?|work(?:ing)?)")
# "We shall do this work for ...", "ready to execute the job at a sum of ..."
_OFFER = re.compile(rf"\b(?:shall|will|can|would|agree\w*|ready|willing|prepared|propos\w+|undertake|hereby|offer|able|like)\b[^.;]{{0,60}}?\b{_WORK_VERB}\b(?P<rest>[^.;]{{0,90}}?)"
                    r"\b(?:for|at|in|@|within|against)\s*(?:(?:a|an|the|only|total|lump\s*-?\s*sum|sum|amount|price|cost|rate|consideration|of|just|mere)\s+)*$", re.I)
_OFFER_HI = re.compile(r"^\s*(?:\S+\s+){0,2}?(?:में|पर)\s+(?:\S+\s+){0,5}?(?:कर(?:ने|ेंगे|ूंगा|ूँगा|ने\s+को)|तैयार|सहमत|पूर्ण|पूरा|निष्पादित)")
_WHOLE_WORK = re.compile(r"^\W*(?:only\b|/-)?\W*(?:\+|plus|excluding|exclusive\s+of|including|inclusive\s+of|with)?\s*(?:all\s+)?(?:GST|taxes)\b|^\W*(?:only\b)?\W*(?:for|towards|to\s+(?:do|complete|execute))\s+(?:the\s+|this\s+)?"
                         r"(?:entire|whole|complete|full|above|said|subject|total)?\s*(?:work|job|project|scope|assignment|contract)", re.I)
_PAST = r"(?<!be )(?:completed|executed)"
_BENIGN = re.compile(
    r"\bEMD\b|earnest|bid\s+security|security\s+deposit|performance\s+(?:security|guarantee)|bank\s+guarantee|\b(?:tender|bid|document|processing|application|registration|portal|e-?tender(?:ing)?|participation|court|RTI)\s+fees?\b|"
    r"\bcost\s+of\s+(?:the\s+)?(?:tender|bid|form|document|blank)|turn\s*-?over|net\s*-?\s*worth|solvency|credit\s+(?:line|limit|facility)|working\s+capital|estimated\b|\bestimate\s+(?:of|in|by)\s+the\s+(?:tender|department|NIT)|departmental|"
    rf"work\s+orders?|{_PAST}|\bsimilar\b|\bexperience\b|\bagreement\s+(?:no|dated|value)|commitment|works?\s+in\s+hand|balance\s+work|"
    r"bid(?:ding)?\s+capacity|\bstamp|insurance|penalt|damages|compensation|\bfine\b|paid[\s-]*up|authori[sz]ed\s+capital|\bcapital\b|wages?|\bincome\b|\bassets?\b|(?:net|gross|book|annual)\s+profit|profit\s+(?:before|after|for)|\bloan|overdraft|"
    r"\blimit\b|\binvest|purchase|threshold|\bminimum\b|at\s+least|not\s+less|put\s+to\s+tender|\bPAC\b|\bNIT\b|tender\s+value|"
    r"बयाना|धरोहर|अमानत|जमानत|प्रतिभूति|टर्नओवर|कारोबार|अनुमानित|प्राक्कलित|निविदा\s+शुल्क|कार्यादेश|पूर्ण\s+किए|न्यूनतम|शोधन|पूंजी|जुर्माना|मजदूरी|बैंक\s+गारंटी", re.I)
# "Rs. 5,00,000 as EMD": the description that follows must start right after the amount.
_DESCRIBES = re.compile(r"^\W*(?:only\b|/-|each\b|lakhs?\b)?\W*(?:(?:is|was|were|has|have|been|as|towards?|being|for|of|the|our|by\s+way\s+of|in\s+\w+)\s+){0,4}\W*(?:\w+\s+)?$", re.I)
_PRICEY = re.compile(r"\b(?:total|price|cost|amount|rate|charges?|consideration|sum)\b|राशि|मूल्य|\bदर\b|कुल", re.I)
_FILLER = re.compile(r"(?i)\b(?:and|or|to|in|for|during|the|of|f\.?y\.?|financial|years?|respectively|only|rs|inr|upto|is|was|\w)\b|[\d\W_]+|और|तथा")

_PERCENT = re.compile(r"(?P<n>\d+(?:\.\d+)?|\b[a-z]+(?:[\s-]+(?:point|[a-z]+))?(?:[\s-]+[a-z]+)?)\s*(?:%|per\s*cent|percent|प्रतिशत)\s*(?:\([^)]{0,50}\)\s*)?(?P<w>above|below|less|lower|higher|more|discount|rebate|reduction|at\s+par|कम|अधिक)(?!\w)", re.I)
_REBATE = re.compile(r"\b(?:discount|rebate|reduction)\s+of\s+\d+(?:\.\d+)?\s*(?:%|per\s*cent)|\b(?:below|above|less)\b[^.;%]{0,50}\bby\s+\d+(?:\.\d+)?\s*(?:%|per\s*cent)|\b(?:quote|offer|bid|agree|execute|rates?)\b[^.;]{0,50}\bat\s+par\b", re.I)
_OWN_PRICE = re.compile(r"\b(?:we|our|i)\b[^.;]{0,60}\b(?:quote|offer|bid|rate|price)|\bquoted?\b|(?:above|below|less|lower|higher|discount|rebate)[^.;]{0,50}(?:estimat|schedule|\bS\.?O\.?R\b|\bD\.?S\.?R\b|\brates?\b|\bcost|\bamount|\bBOQ\b|\btender|\bPAC\b)|"
                        r"(?:अनुमानित|दर|निविदा)", re.I)
# The tender's own rule about percentages, repeated in a form, is not an offer.
_CONDITION = re.compile(r"\bif\b|\bwhere\b|\bwhen\b|in\s+case|more\s+than|shall\s+(?:deposit|be|furnish)|exceed|above\s*/\s*below", re.I)
_BARE_NUMBER = re.compile(r"(?<![\d,.])\d[\d,]{4,}(?:\.\d{1,2})?(?![\d,])")
_GROUPED = re.compile(r"(?<![\w.,/:-])\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?(?![\d,%])")


@dataclass
class Leak:
    snippet: str
    why: str
    certain: bool = False  # the amount equals the user's own quoted total
    doubt: bool = False    # an amount nobody explains: the user must look
    value: int | None = None


def quoted_amounts(totals: Iterable[Any]) -> set[Decimal]:
    """The user's price in the forms it may be written: exact, and rounded to the rupee."""
    out: set[Decimal] = set()
    for t in totals:
        d = dec(t)
        if d and d >= 10_000:
            out |= {paise(d), d.quantize(Decimal(1))}
    return out


def _nearest(rx: re.Pattern, before: str, after: str) -> int | None:
    """How many characters away the closest match is. Words before an amount describe it better than words after."""
    ends = [len(before) - m.end() for m in rx.finditer(before)]
    starts = [m.start() + 25 for m in rx.finditer(after)]
    return min(ends + starts, default=None)


def _benign(before: str, after: str) -> int | None:
    ends = [len(before) - m.end() for m in _BENIGN.finditer(before)]
    m = _BENIGN.search(after)
    if m and (_DESCRIBES.match(after[:m.start()]) or re.search(r"\b(?:19|20)\d\d\b", after[:m.start()])):
        ends.append(m.start() + 25)
    return min(ends, default=None)


def _sentence_before(text: str) -> str:
    return re.split(r"(?<!Rs)(?<!No)(?<!रु)[.;।]\s", text)[-1]


def _amounts(line: str) -> list[tuple[Money, bool]]:
    """(amount, marked): marked by ₹, Rs, lakh or words. A bare grouped figure is also listed."""
    marked = find_money(line)
    out = [(m, True) for m in marked]
    for m in _GROUPED.finditer(line):
        if not any(a.start < m.end() and m.start() < a.end for a in marked):
            out.append((Money(int(Decimal(m.group().replace(",", ""))), m.start(), m.end()), False))
    return sorted(out, key=lambda x: x[0].start)


def find_leaks(text: str, totals: Iterable[Any] = (), known: Iterable[Any] = ()) -> list[Leak]:
    """`known`: amounts that have another meaning (printed in the tender, turnover, past works ...)."""
    prices = quoted_amounts(totals)
    fine = {int(d) for k in known if (d := dec(k)) is not None}
    out: list[Leak] = []
    seen: set[str] = set()

    def add(line: str, a: int, b: int, why: str, **kind: Any) -> None:
        snippet = re.sub(r"\s+", " ", line[max(0, a - 60):b + 40]).strip()
        if snippet not in seen:
            seen.add(snippet)
            out.append(Leak(snippet, why, **kind))

    lines = [fold_digits(x).strip() for x in re.sub(r"[ \t\xa0]+", " ", text or "").splitlines()]
    lines = [x for x in lines if x]
    for n, line in enumerate(lines):
        taken: list[tuple[int, int]] = []
        for m in _BARE_NUMBER.finditer(line) if prices else ():
            if dec(m.group()) in prices:
                add(line, m.start(), m.end(), "This is your quoted total.", certain=True)
                taken.append(m.span())
        found = _amounts(line)
        previous = 0
        said = ""
        for k, (m, marked) in enumerate(found):
            # Only words of the same sentence, since the amount before it, describe an amount.
            own = _sentence_before(line[max(previous, m.start - 160):m.start])
            if k and not _FILLER.sub("", own):
                own = said + own            # "Rs. 5 crore, Rs. 6 crore and Rs. 7 crore"
            elif not k and len(_sentence_before(line[:m.start])) == len(line[:m.start]):
                # The sentence may begin on the line above, or a table prints the label in its own line.
                up = lines[n - 1] if n else ""
                if not _FILLER.sub("", own):
                    up = " ".join(lines[max(0, n - 6):n])
                    up = _sentence_before(up) if re.search(r"[A-Za-z\u0900-\u097f]", _sentence_before(up)) else up
                elif re.search(r"[.;:।|]\s*$", up) or _amounts(up):
                    up = ""
                own = f"{_sentence_before(up)[-160:]} {own}"
            said, previous = own, m.end
            if any(a < m.end and m.start < b for a, b in taken):
                continue
            stop = found[k + 1][0].start if k + 1 < len(found) else len(line)
            rest = line[m.end:min(stop, m.end + 80)]
            if stop == len(line) and len(rest) < 25 and n + 1 < len(lines) and not re.search(r"[.;।|]\s*$", rest) and rest.strip():
                rest += " " + lines[n + 1][:60]
            after = re.split(r"[.;।](?:\s|$)", rest)[0]
            quote, benign = _nearest(_QUOTE, own, after), _benign(own, after)
            offer = _OFFER.search(own)
            offered = bool(offer and not _BENIGN.search(offer["rest"])) or bool(_OFFER_HI.search(after))
            strong = _OUR_PRICE_IS.search(own) or offered or (quote is not None and (benign is None or quote <= benign))
            if strong and (marked or m.value >= 10_000):
                add(line, m.start, m.end, "An amount described as your price.")
            elif benign is None and marked and _UNIT.match(line[m.end:]):
                add(line, m.start, m.end, "A rate per unit.")
            elif benign is None and m.value not in fine:
                if marked and _WHOLE_WORK.search(after):
                    add(line, m.start, m.end, "An amount described as your price.")
                elif marked or (m.value >= 10_000 and _PRICEY.search(own)):
                    add(line, m.start, m.end, "We cannot tell what this amount is.", doubt=True, value=m.value)
        for m in _PERCENT.finditer(line):
            around = line[max(0, m.start() - 80):m.end() + 60]
            if _OWN_PRICE.search(around) and not _CONDITION.search(line[max(0, m.start() - 90):m.start()]):
                add(line, m.start(), m.end(), "A percentage above or below the estimate.")
        for m in _REBATE.finditer(line):
            if not _CONDITION.search(line[max(0, m.start() - 90):m.start()]):
                add(line, m.start(), m.end(), "A percentage or discount on the price.")
    return out


def leaks_added(filled: str, original: str, totals: Iterable[Any] = (), known: Iterable[Any] = ()) -> list[Leak]:
    """Leaks in a filled form that the tender's own printed text does not already contain."""
    before = find_leaks(original)
    printed, amounts = {x.snippet for x in before}, {x.value for x in before if x.doubt}
    return [x for x in find_leaks(filled, totals, known) if x.certain or (x.snippet not in printed and not (x.doubt and x.value in amounts))]
