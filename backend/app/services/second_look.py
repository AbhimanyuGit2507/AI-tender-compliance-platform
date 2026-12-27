"""
Facts the first read of a notice left blank, looked for once more on every page.

The first read sends the pages most likely to state dates and amounts. On a small AI account that is only the start of a
long notice, and the bid validity or the defect liability usually stands far behind it. Here rules pick the lines of the
whole file that speak of a blank fact, one short AI call says which of them states it, and only an answer whose words
stand on the quoted page is kept. Figures are read from those words by rules, never taken from the AI.

`stated` keeps the notice's own words for a fact, because not every notice fits our columns: a security of a fixed
Rs. 3,00,000 is no percentage, and "from the date of the work order" is no date.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import structlog

from app.services.citations import UNVERIFIED, PageIndex, normalize, verify
from app.services.dates_parse import find_dates
from app.services.languages import name_of
from app.services.money_parse import parse_inr
from app.services.tender_glossary import english_view

logger = structlog.get_logger(__name__)

VERSION = 1  # saved with the tender as summary.looked: a tender looked through by an older version may be looked through again
MAX_CHARS = 11_000  # about 3,000 tokens: fits a small account's limit together with the answer
PER_FACT = 3
ANSWER_CHARS = 140


@dataclass(frozen=True)
class Wanted:
    key: str           # the column or summary key
    cite: str          # its key in `citations`
    ask: str           # what the AI is asked for
    label: re.Pattern  # the words that speak of it
    near: re.Pattern   # what usually stands beside it when it is stated
    language: bool = True  # also in a notice read in an Indian language (its amounts and closing date have rules of their own)


def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern.replace(" ", r"[\s\-]*"), re.I)


_DATE = re.compile(r"\d{1,2}\s*[./-]\s*\d{1,2}\s*[./-]\s*\d{2,4}|\d{1,2}(?:st|nd|rd|th)?[\s,.-]+[A-Za-z]{3,9}[\s,.'-]+\d{2,4}")
_SPAN_OR_END = re.compile(r"\d+\s*(?:\([^)]{0,30}\)\s*)?(?:calendar\s+)?(?:day|week|month|year)|(?:to|till|until)\s+" + _DATE.pattern, re.I)  # or up to a date
_MONEY = re.compile(r"(?:rs\.?|₹|inr)\s*[\d,]+|[\d,]{4,}\s*/-|\b(?:lakh|lac|crore)", re.I)
_SPAN = re.compile(r"\d+\s*(?:\([^)]{0,30}\)\s*)?(?:calendar\s+)?(?:day|week|month|year)", re.I)
_SHARE = re.compile(r"\d\s*(?:\([^)]{0,20}\)\s*)?(?:%|per\s*cent)|" + _MONEY.pattern, re.I)

WANTED: tuple[Wanted, ...] = (
    Wanted("closing_at", "closing_at", "last date and time to submit the bid",
           _rx(r"(?:last|closing|due|end) date|bid submission|submission of (?:the )?(?:bid|tender|offer)s?|receipt of (?:the )?(?:bid|tender)s?|(?:bid|tender) (?:closing|due|end)"), _DATE, False),
    Wanted("estimated_value_inr", "estimated_value", "estimated cost / value put to tender",
           _rx(r"estimated (?:cost|value|amount|project cost)|(?:cost|amount) put to tender|\bECPT\b|probable amount|(?:tender|contract|project) (?:value|cost)|approx\w*\.? (?:cost|value)"), _MONEY, False),
    Wanted("emd_inr", "emd", "earnest money deposit / bid security amount",
           _rx(r"earnest money|\bE\.? ?M\.? ?D\b|bid security"), _MONEY, False),
    Wanted("tender_fee_inr", "tender_fee", "tender fee / cost of the tender document",
           _rx(r"(?:tender|bid|document|application|processing) fee|(?:cost|price) of (?:the )?(?:tender|bid|blank) (?:document|form|paper)"), _MONEY, False),
    Wanted("pbg_percent", "pbg", "performance security / performance guarantee / security deposit the winner gives (percent or amount)",
           _rx(r"performance (?:bank )?(?:security|guarantee)|\be?PBG\b|security (?:deposit|money)|performance security"), _SHARE),
    Wanted("contract_period_years", "contract_period", "time allowed to complete the work or supply, or the length of the contract",
           _rx(r"(?:period|time|date) (?:of|for|allowed for) (?:the )?(?:completion|contract|work|supply|delivery|execution|services?|agreement)|completion (?:period|time)|contract (?:period|duration|term)|delivery (?:period|schedule|time)|"
               r"tenure|contractual period|(?:lead|stipulated) time|time (?:limit|allowed)|duration of (?:the )?(?:contract|work|project)|(?:valid|contract) for a period"), _SPAN_OR_END),
    Wanted("bid_validity_days", "bid_validity", "how long the bid must stay valid",
           _rx(r"validity (?:of|period|for)|(?:bid|offer|tender|quotation|rate|price)s? (?:offer )?validity|(?:remain|kept|keep|be|hold|held|is|are) (?:valid|open|firm)[^.\n]{0,40}(?:for|upto|up to|till)|open for acceptance|valid for"), _SPAN),
    Wanted("defect_liability_months", "defect_liability", "defect liability period, warranty or maintenance period after completion",
           _rx(r"defects? (?:liability|notification)|\bDLP\b|warranty|guarantee period|(?:free )?maintenance period|guaranteed? for"), _SPAN),
    Wanted("publish_date", "publish_date", "date of this notice (issue or publishing date)",
           _rx(r"publish\w* date|date of (?:issue|publi\w+|NIT|tender notice)|(?:issue|NIT|tender) date|\bdated?\b"), _DATE),
    Wanted("pre_bid_meeting_date", "pre_bid_meeting", "pre-bid meeting date and time",
           _rx(r"pre (?:bid|tender|proposal) (?:meeting|conference|discussion)"), _DATE),
    Wanted("bid_opening_date", "bid_opening", "date and time the (technical) bids are opened",
           _rx(r"(?:opening|opened) (?:date|of|on)|(?:bid|tender|technical|cover)s? (?:bids? )?opening|will be opened"), _DATE),
    Wanted("evaluation_type", "evaluation_type", "number of covers / bid system (single bid, two bid, QCBS)",
           _rx(r"(?:single|one|two|three|double|2|3) (?:bid|cover|packet|part|envelope|stage)|\bQCBS\b|quality (?:and|cum|&) cost"), re.compile(r".")),
)
BY_KEY = {w.key: w for w in WANTED}


def _missing(facts, w: Wanted) -> bool:
    value = getattr(facts, w.key)
    return value in (None, "") or (value == 0 and w.cite not in (facts.citations or {}))  # a bare 0: the AI found nothing


def blanks(facts: Any, language: str | None = None) -> list[Wanted]:
    """What the read left open. A fact with a note is not blank: the notice was found to say several things about it."""
    stated, notes = getattr(facts, "stated", None) or {}, getattr(facts, "fact_notes", None) or {}
    return [w for w in WANTED if _missing(facts, w) and w.key not in stated and w.cite not in notes and (w.language or not language)]


# ── The lines worth reading ──────────────────────────────────────────

def _window(text: str, start: int, end: int) -> tuple[int, int]:
    lo, hi = max(0, start - 110), min(len(text), end + 330)
    if lo:
        cut = max(text.rfind("\n", lo, start), text.rfind(" ", lo, lo + 25))
        lo = cut + 1 if cut >= lo else lo
    if hi < len(text):
        cut = text.rfind(" ", end, hi)
        hi = cut if cut > end else hi
    return lo, hi


def passages(wanted: list[Wanted], views: list[str]) -> list[tuple[int, str]]:
    """(page, lines) for the wanted facts: for each, the places that name it, first those with a figure of its kind right after."""
    spans: dict[int, list[tuple[int, int]]] = {}
    room = MAX_CHARS
    ranked = []
    for w in wanted:
        found = []
        for n, text in enumerate(views, start=1):
            for m in list(w.label.finditer(text))[:12]:
                after = w.near.search(text, m.end(), m.end() + 220)
                before = None if after else w.near.search(text, max(0, m.start() - 70), m.start())
                gap = after.start() - m.end() if after else 260 if before else 999
                found.append((gap // 60, n, m.start(), m.end()))
        ranked.append(sorted(found)[:40])
    for turn in range(PER_FACT):  # every fact gets its best place before any gets a second one
        for found in ranked:
            for _, n, start, end in found:
                lo, hi = _window(views[n - 1], start, end)
                if any(a <= start and end <= b for a, b in spans.get(n, [])):
                    continue
                if hi - lo > room:
                    continue
                spans.setdefault(n, []).append((lo, hi))
                room -= hi - lo
                break
    out = []
    for n in sorted(spans):
        merged: list[list[int]] = []
        for lo, hi in sorted(spans[n]):
            if merged and lo <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], hi)
            else:
                merged.append([lo, hi])
        out += [(n, views[n - 1][lo:hi].strip()) for lo, hi in merged]
    return out


def build_prompt(wanted: list[Wanted], found: list[tuple[int, str]], language: str | None = None) -> str:
    asked = "\n".join(f'- "{w.key}": {w.ask}' for w in wanted)
    lines = "\n\n".join(f"[Page {n}]\n{t}" for n, t in found)
    script = f"\n- THIS DOCUMENT IS WRITTEN IN {name_of(language).upper()}. Copy its words in its own script and digits." if language else ""
    return f"""These are lines from an Indian government tender notice. For each fact below, find the line that STATES it for this tender.

FACTS:
{asked}

LINES:
{lines}

Answer with JSON only: {{"facts": [{{"key": "...", "page": integer N of the [Page N] marker, "quote": "the words of the line, copied exactly, at most 200 characters", "answer": "the part of the quote that is the answer itself, copied exactly"}}]}}
Rules:
- Copy, never rephrase, translate or calculate. "answer" must be inside "quote".
- Leave a fact out when no line states it, when the line only refers to another place ("as per NIT", "see clause 5"), when it is an empty form field, or when you are not sure.
- The answer carries the figure with its unit, date or percentage, for example "90 days", "5% of the contract value", "Rs. 3,00,000/-", "12.03.2027 at 15:00 hrs". It may be "Nil" or "Not applicable" when the notice says so.
- EMD is given with the bid. The performance security or security deposit is given by the winner. Do not mix them up.{script}"""


# ── From the notice's words to our columns ───────────────────────────

_UNIT_DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}
_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "nine": 9, "ten": 10, "twelve": 12, "eighteen": 18}
_LENGTH = re.compile(r"(\d+(?:\.\d+)?|(?<!ty )(?<!ty-)(?<!hundred )(?<!and )\b(?:" + "|".join(_WORDS) + r")\b)\)?\s*(?:\((?!\d)[^)]{0,30}\)\s*)?(?:calendar\s+|working\s+)?(day|week|month|year)", re.I)


def _length(said: str) -> tuple[float, str] | None:
    found = {(float(_WORDS.get(n.lower(), 0) or n), u.lower()) for n, u in _LENGTH.findall(said)}
    return found.pop() if len(found) == 1 else None  # "2 years, extendable by 1 year" stays in words


def value_of(key: str, said: str) -> Any:
    """The figure for the column, or None when the words do not fit it."""
    if key in ("estimated_value_inr", "emd_inr", "tender_fee_inr"):
        amount = parse_inr(said)
        return amount if amount and re.search(r"\d", said) and "%" not in said else None
    if key == "pbg_percent":
        shares = {float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*(?:\([^)]{0,20}\)\s*)?(?:%|per\s*cent)", said, re.I)}
        return shares.pop() if len(shares) == 1 and max(shares | {0}) <= 50 else None
    if key == "closing_at":
        dates = find_dates(said)
        return dates[0].value.isoformat() if len({d.value.date() for d in dates}) == 1 else None
    if key == "bid_opening_date":
        dates = find_dates(said)
        return dates[0].value.isoformat(timespec="minutes") if len(dates) == 1 else None
    if key in ("publish_date", "pre_bid_meeting_date"):
        dates = find_dates(said)
        return (dates[0].value.strftime("%d %b %Y, %H:%M" if dates[0].has_time else "%d %b %Y")) if len(dates) == 1 else None
    if key == "evaluation_type":
        return said[:60]
    length = _length(said)
    if length is None:
        return None
    n, unit = length
    days = n * _UNIT_DAYS[unit]
    if key == "contract_period_years":
        return n if unit == "year" else n / 12 if unit == "month" else None  # "45 days" says more than 0.12 years
    if key == "bid_validity_days":
        return int(days) if unit in ("day", "week") else None
    if key == "defect_liability_months":
        return int(n * 12) if unit == "year" else int(n) if unit == "month" and n == int(n) else None
    return None


_REFERS = re.compile(r"^\W*(?:as (?:per|specified|mentioned|given|stated|indicated)|refer|see|clause|nit|xx+|_+|\.\.+|-+)\b", re.I)
_NOTHING = re.compile(r"\b(?:nil|not\s+applicable|n\.?a\.?|not\s+required|exempt\w*|no)\b", re.I)


def take(facts: Any, wanted: list[Wanted], answers: Any, pages: list[str], language: str | None = None) -> list[str]:
    """Write the answers that stand on their page into the blank facts. Returns the facts that were filled."""
    index = PageIndex(pages)
    open_ = {w.key: w for w in wanted}
    filled = []
    for a in answers if isinstance(answers, list) else []:
        if not isinstance(a, dict) or not (w := open_.get(a.get("key"))):
            continue
        quote, said = " ".join(str(a.get("quote") or "").split())[:300], " ".join(str(a.get("answer") or "").split())[:ANSWER_CHARS]
        if len(said) < 2 or _REFERS.match(said) or normalize(said) not in normalize(quote):
            continue
        c = verify(quote, a.get("page"), index)
        if c.status == UNVERIFIED or not c.page_number:
            continue
        plain = english_view(said, language).text if language else said
        value = value_of(w.key, plain)
        if value is None and not (re.search(r"\d", plain) or _NOTHING.search(plain)):
            continue  # words without a figure answer none of these questions
        if value is None and w.key in ("closing_at", "estimated_value_inr", "emd_inr"):
            continue  # these decide a bid: only a readable figure counts
        if value is not None:
            setattr(facts, w.key, value)
        if value is None or w.key == "pbg_percent":
            facts.stated[w.key] = said
        facts.citations[w.cite] = {"page_number": c.page_number, "clause_ref": None, "source_snippet": quote}
        del open_[w.key]
        filled.append(w.key)
    return filled


async def fill(facts: Any, pages: list[str], ask: Callable[[str], Awaitable[str]], language: str | None = None) -> list[str]:
    """
    Look for the blank facts on every page. `ask` sends one prompt and returns the answer text. A failure here never fails
    the read: what was found before stays, and `looked` stays 0 so that it can be tried again.
    """
    wanted = blanks(facts, language)
    if not isinstance(facts.citations, dict):
        facts.citations = {}
    if not wanted:
        facts.looked = VERSION
        return []
    views = [english_view(p or "", language) for p in pages] if language else None
    found = passages(wanted, [v.text for v in views] if views else [p or "" for p in pages])
    if views:  # the AI quotes the notice, not our reading of it
        found = [(n, own) for n, t in found if (own := views[n - 1].source(t))]
    if not found:
        facts.looked = VERSION
        return []
    try:
        raw = await ask(build_prompt(wanted, found, language))
        start, end = raw.find("{"), raw.rfind("}")
        answers = json.loads(raw[start:end + 1]).get("facts")
    except Exception as exc:
        logger.warning("second_look_skipped", error=str(exc)[:200])
        return []
    filled = take(facts, wanted, answers, pages, language)
    facts.looked = VERSION
    logger.info("second_look", wanted=[w.key for w in wanted], filled=filled)
    return filled
