"""
What a corrigendum changes, and putting an accepted change into the tender: the new date or amount with the line it came
from, the old condition replaced by the new one, the bid file marked out of date and eligibility checked again (free).
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CorrigendumChange, GeneratedDocument, KnowledgeChunk, Notification, Tender, TenderRequirement
from app.services import eligibility, emd_recovery
from app.services.clause_split import norm_ref
from app.services.clause_text import find_dates, fmt_inr
from app.services.dates_parse import When, fold_digits
from app.services.dates_parse import find_dates as find_times
from app.services.money_parse import _SMALL, find_amounts, find_money
from app.services.requirement_rules import classify
from app.services.search_text import tsvector


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str                  # date | money | days | years | percent
    pattern: re.Pattern
    column: bool = True        # a tenders column; otherwise a key of summary_jsonb

    @property
    def cite_key(self) -> str:
        """The name this fact's citation has in summary_jsonb["citations"] (services/ingestion.py)."""
        return {"emd_inr": "emd", "estimated_value_inr": "estimated_value", "tender_fee_inr": "tender_fee", "pbg_percent": "pbg",
                "pre_bid_meeting_date": "pre_bid_meeting", "bid_opening_date": "bid_opening"}.get(self.key, self.key)


def _f(key: str, label: str, kind: str, pattern: str, column: bool = True) -> Field:
    return Field(key, label, kind, re.compile(pattern, re.I), column)


# Checked in order: "pre-bid meeting date" before any other date, "tender fee" before EMD.
FIELDS = (
    _f("pre_bid_meeting_date", "Pre-bid meeting", "date", r"pre\s*-?\s*bid", column=False),
    _f("tender_fee_inr", "Tender fee", "money", r"tender\s+(?:document\s+|processing\s+)?fee|cost\s+of\s+(?:tender|bid)\s+document|processing\s+fee", column=False),
    _f("emd_inr", "EMD", "money", r"\bemd\b|earnest\s+money|bid\s+security"),
    _f("estimated_value_inr", "Estimated cost", "money", r"estimated\s+(?:cost|value|amount)|\becv\b|amount\s+put\s+to\s+tender|tender\s+value"),
    # Only where a percentage is named: its validity or form can change too, and that is no new value.
    _f("pbg_percent", "Performance security", "percent",
       r"(?<!additional )(?<!bid )\b(?:performance\s+(?:bank\s+)?(?:security|guarantee)|security\s+deposit)\b(?:[^.;\n]|\.(?=\d)){0,120}?\d\s*(?:%|per\s*cent)"),
    _f("bid_validity_days", "Bid validity", "days", r"validity", column=False),
    _f("contract_period_years", "Completion period", "years", r"(?:completion|contract)\s+period|period\s+of\s+(?:completion|contract)|time\s+(?:for|of)\s+completion"),
    _f("closing_at", "Last date to submit", "date",
       r"(?:submission|closing|due)\s*(?:end\s*)?(?:date|time)|last\s+date|end\s+date|date\s+(?:and\s+time\s+)?(?:of|for)\s+(?:bid\s+|tender\s+|online\s+)*(?:submission|closing)"),
    _f("bid_opening_date", "Technical bid opening", "date",
       r"\b(?:technical|bids?|tenders?|offers?|covers?|packets?|envelopes?)\b[^.;,]{0,40}\bopen(?:ing|ed)\b|\bopening\s+(?:date|time|of)|\bdate\b[^.;,]{0,25}\bopening", column=False),
)
BY_KEY = {f.key: f for f in FIELDS}
_PRICE_OPENING_RE = re.compile(r"\b(?:financial|price|commercial)\b[^.;]{0,30}\bopen|\bopen\w*\s+(?:of\s+)?(?:the\s+)?(?:financial|price|commercial)", re.I)
_OPENING_RE = re.compile(r"\bopening\b", re.I)
_DELETED_RE = re.compile(r"\b(?:deleted|withdrawn|removed|dispensed\s+with|stands?\s+cancelled|omitted)\b", re.I)
_REPLACED_RE = re.compile(r"\b(?:replaced|substituted|instead|read\s+as|now\s+reads?|amended|revised|modified|added)\b", re.I)


def current_value(tender: Any, field: Field) -> Any:
    v = getattr(tender, field.key, None) if field.column else (tender.summary_jsonb or {}).get(field.key)
    if isinstance(v, datetime):
        return v.isoformat(timespec="minutes")
    return float(v) if v is not None and field.kind != "date" and not isinstance(v, str) else v


def field_of(name: str, text: str) -> Field | None:
    """The tender field a change is about, from its short name first, then its text."""
    for source in (name, text):
        found = [f for f in FIELDS if f.pattern.search(source or "")]
        if found and found[0].key == "closing_at" and _OPENING_RE.search(source) and not re.search(r"submission|closing", source, re.I):
            found = found[1:]
        if found and not (found[0].key == "bid_opening_date" and _PRICE_OPENING_RE.search(source)):
            return found[0]
    return None


# A date that is the last date of something other than the bid itself: a download, a query, a hard copy, a validity.
_OTHER_DATE_RE = re.compile(
    r"\bdownload\w*|\bpurchas\w*|\bsale\b|\bsold\b|\bobtain\w*|\bcollect\w*|\bissu(?:e|ance)\s+of\b|\bquer\w+|\bclarif\w*|\bhard\s*-?\s*cop\w+|\bphysical\w*|\boriginals?\b(?!\s+(?:last|closing|due|date|bid\s+(?:due|submission)))|\bsamples?\b|"
    r"\bopen(?:ing|ed)?\b|\bpre\s*-?\s*bid\b|\bvalid\w*|\bpublish\w*|\bpublication\b|\bcorrigend\w*\s+(?:no|dated|issued)|\bsite\s+visit|\binspect\w*|\bregistrations?\b|\bmeeting\b|\bpresentation\b|"
    r"\bcompletion\b|\bcommenc\w*|\bstart\w*|\bwithdraw\w*|\bmodif\w*|\brefund\w*|\bseek\w*|\brais\w+|\brepl(?:y|ies)\b|\brespon\w+|\bfee\b|\bemd\b|\bearnest\b|\bsecurity\b|\bbank\s+guarantee\b|\bpay\w*|"
    r"डाउनलोड|विक्रय|खोल|हार्ड", re.I)
_BID_DATE_RE = re.compile(r"(?:\b(?:bids?|tenders?|offers?|online|proposals?|quotations?)\b[^.;,]{0,40}\b(?:submi\w+|receipt|received|due|clos\w+|end)|\b(?:submi\w+|receipt|clos\w+|due|end)\b[^.;,]{0,40}\b(?:bids?|tenders?|offers?|proposals?|quotations?|dates?)\b|"
                         r"\bdate\s+(?:and\s+time\s+)?(?:of|for)\s+(?:submission|closing|receipt)\b|\blast\s+date\b|जमा|अंतिम\s+तिथि)", re.I)
# Digits, or "noon", that look like a time of day and were not read as one.
_CLOCK_RE = re.compile(r"\b\d{1,2}\s*[:.]\s*\d{2}\b|\b\d{1,2}\s*(?:a\.?\s?m|p\.?\s?m)\b|\b\d{3,4}\s*(?:hrs?|hours?)\b|\bnoon\b|\bmid\s*-?\s*night\b|\bo['’]?\s*clock\b|\bhrs?\b|\bhours?\b|बजे", re.I)


_SAME_AS_BEFORE_RE = re.compile(r"\b(?:remains?|stands?|shall\s+remain|will\s+remain|is|are)\s+(?:the\s+)?(?:unchanged|unaltered|same)\b|\bno\s+change\b", re.I)
_EVENTS = (("pre_bid_meeting_date", re.compile(r"\bpre\s*-?\s*bid\b", re.I)), ("bid_opening_date", re.compile(r"\bopen(?:ing|ed|s)?\b", re.I)),
           ("closing_at", re.compile(r"\b(?:submission|submitted|clos(?:ing|es|ed)|due\s+date|last\s+date|end\s+date|receipt)\b", re.I)), ("other", _PRICE_OPENING_RE))


def _sentences(t: str) -> list[tuple[int, int]]:
    ends = [m.end() for m in re.finditer(r"(?<!\bi\.e)(?<!\be\.g)(?<!\bviz)(?<!\bNo)(?<!\bRs)(?<!\bdt)[.;](?=\s|$)(?!(?<=\bhrs\.)\s+(?-i:[a-z]))", t, re.I)]
    return [(a, b) for a, b in zip([0, *ends], [*ends, len(t)]) if t[a:b].strip()]


def _blank(t: str, start: int, end: int) -> str:
    return t[:start] + " " * (end - start) + t[end:]


def _own_words(field: Field, t: str) -> str:
    """The text without the dates that belong to something else: what stays as it was, and other events named beside this one."""
    spans = _sentences(t)
    same = [(a, b) for a, b in spans if _SAME_AS_BEFORE_RE.search(t[a:b])]
    if len(same) < len([1 for a, b in spans if find_times(t[a:b])]):
        for a, b in same:
            t = _blank(t, a, b)
    if field.key == "closing_at":
        return t  # a deadline is read only when nothing else could be meant: _another_date
    events, last = [], None
    for a, b in _sentences(t):
        at, last = a, None
        for w in find_times(t[a:b]):
            lead = t[at:a + w.start]
            hits = [(m.end(), key) for key, rx in _EVENTS for m in rx.finditer(lead)]
            last = max(hits)[1] if hits else last
            events.append((a + w.start, a + w.end, last))
            at = a + w.end
    if any(key == field.key for _, _, key in events):
        for a, b, key in events:
            if key != field.key:
                t = _blank(t, a, b)
        return t
    return t if not any(key for _, _, key in events) else re.sub(r"\d", " ", t)


_BY_DAYS_RE = re.compile(r"\b(?:extended|postponed|advanced|preponed)\s+(?:further\s+)?(?:by|for)\s+(?:a\s+(?:further\s+)?period\s+of\s+)?(\w+)\s*(?:\(\s*\w+\s*\)\s*)?(days?|weeks?)", re.I)


def _date_value(field: Field, text: str, old: Any) -> str | None:
    """
    The new date, with its hour when the text gives one. None whenever another reading is possible: more than one new
    day, an hour that is written but not understood, or a date that is the last date of something else.
    """
    was = (find_times(str(old).replace("T", " ")) or [None])[0] if old else None
    t = _own_words(field, fold_digits(text))
    found = [w for w in find_times(t) if was is None or w.value.date() != was.value.date()]
    if not found:
        # Only the hour of the same day may have changed.
        same = {w.value for w in find_times(t) if w.has_time and was is not None and w.value != was.value}
        return same.pop().isoformat(timespec="minutes") if len(same) == 1 and (not field.column or not _OTHER_DATE_RE.search(text)) else None
    if len({w.value.date() for w in found}) != 1:
        return None
    if field.key == "closing_at" and _another_date(t, found):
        return None
    if was is not None and (by := _BY_DAYS_RE.search(t)):  # "extended by seven days, i.e. up to ...": both must say the same day
        n = int(by.group(1)) if by.group(1).isdigit() else _SMALL.get(by.group(1).lower())
        if n and abs((found[0].value.date() - was.value.date()).days) != n * (7 if by.group(2).lower().startswith("w") else 1):
            return None
    timed = {w.value for w in found if w.has_time}
    if len(timed) == 1:
        return timed.pop().isoformat(timespec="minutes")
    # What is left once every date and its hour are out: an hour still standing there belongs to this change and was not read.
    rest = list(t)
    for w in find_times(t):
        rest[w.start:w.end] = " " * (w.end - w.start)
    if timed or _CLOCK_RE.search("".join(rest)):
        # The day of a meeting is still worth having without its hour; a deadline is not.
        return None if field.column else found[0].value.date().isoformat()
    new = found[0].value
    if not field.column and not (was and was.has_time):
        return new.date().isoformat()
    if was is not None:       # the text gives a new day and no hour: the hour stays as it was
        new = new.replace(hour=was.value.hour, minute=was.value.minute)
    return new.isoformat(timespec="minutes")


def _another_date(t: str, found: list[When]) -> bool:
    """Whether the date may be the last date of something else. The words that say so stand in the same sentence."""
    for w in found:
        around = next((t[a:b] for a, b in _sentences(t) if a <= w.start < b), t)
        if _OTHER_DATE_RE.search(around) or not _BID_DATE_RE.search(around):
            return True
    return False


_PART_RE = re.compile(r"\bbalance\b|\bremaining\b|\brest\b|\bpart(?:ly)?\b|\bnot\s+(?:less|more)\s+than\b|\bat\s*least\b|\bminimum\b|\bmaximum\b|\bup\s*to\b|\bsubject\s+to\b|\beach\b|\bper\s+(?:lot|package|group|item|bid)|\bexcluding\b|"
                      r"\bin\s+addition\b|\badditional\b|\bincreas\w*\s+by\b|\breduc\w*\s+by\b|\b(?:enhanced|decreased|raised|lowered)\s+by\b|\bmore\s+than\b|\bexceed\w*|\blot\b|\bpackage\b|\bgroup\b", re.I)


_OLD_BEFORE_RE = re.compile(r"(?:\b(?:in\s+(?:place|lieu)\s+of|instead\s+of|rather\s+than|earlier|existing|previous(?:ly)?|original(?:ly)?|old|from)\b|पूर्व)[^\d;]{0,60}$", re.I)
# "28.01.2027 is extended to ...", "Rs. 1,66,400 shall be read as ...": the value the words are about is the old one.
_OLD_AFTER_RE = re.compile(r"[^\d;]{0,25}?(?:\b(?:is|are|be|been|stands?)\s+(?:hereby\s+|now\s+|further\s+)*(?:extended|revised|postponed|preponed|rescheduled|amended|changed|modified|corrected|enhanced|increased|reduced|"
                           r"decreased|substituted|replaced)\b|\bread\b(?!\s+(?:in\s+(?:place|lieu)|instead|for)\b)|के\s+(?:स्थान\s+पर|बजाय)|(?:से|को)\s+(?:बढ़ाकर|बढाकर|संशोधित)|ऐवजी|ને\s+બદલે)", re.I)


def _without_old(field: Field, text: str) -> str:
    """The text without the value its own words call the old one ("in place of", "for ... read ...", "from ... to ...")."""
    t = fold_digits(text)
    spans = [(m.start, m.end) for m in (find_times(t) if field.kind == "date" else find_money(t) if field.kind == "money" else [])]
    left, last = t, 0
    for a, b in spans:
        if _OLD_BEFORE_RE.search(t[last:a]) or _OLD_AFTER_RE.match(t[b:]):
            left = _blank(left, a, b)
        last = b
    return left if left != t else text


def read_value(field: Field, text: str, old: Any) -> Any | None:
    """The new value, only when the text leaves one possibility once the old value is set aside."""
    text = _without_old(field, text)
    if field.kind == "date":
        return _date_value(field, text, old)
    if field.kind == "money":
        # A share, a cap or a change by some amount is not the amount itself.
        if _PART_RE.search(text) or re.search(r"\d\s*%|per\s*cent", text, re.I) and len(find_money(text)) != 1:
            return None
        amounts = {float(a) for a in find_amounts(text) if a >= 100 and (old is None or abs(a - float(old)) >= 1)}
        return amounts.pop() if len(amounts) == 1 else None
    if field.kind == "percent":
        shares = {float(n) for n in re.findall(r"(\d+(?:\.\d+)?)\s*(?:%|per\s*cent)", fold_digits(text), re.I)} - {float(old) if old is not None else None}
        return shares.pop() if len(shares) == 1 and 0 < min(shares) <= 100 else None
    if field.kind == "days":
        found = {int(n) for n in re.findall(r"(\d{2,3})\s*(?:\(\s*[\w ]+\s*\)\s*)?days", text, re.I)} - {int(old) if isinstance(old, (int, float)) else None}
        return found.pop() if len(found) == 1 else None
    years = set()
    for n, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(?:\(\s*[\w ]+\s*\)\s*)?(months?|years?|days?)", text, re.I):
        per = 1 if unit.lower().startswith("y") else 12 if unit.lower().startswith("m") else 365
        years.add(round(float(n) / per, 4))
    years = {y for y in years if old is None or abs(y - float(old)) > 0.01}
    return years.pop() if len(years) == 1 else None


def clean_value(field: Field, value: Any) -> Any:
    """A value the user typed. Raises ValueError when it cannot be the field's value."""
    if field.kind == "date":
        found = find_dates(str(value).replace("T", " "))
        if not found:
            raise ValueError(f"Enter the new date for {field.label}.")
        return found[0].isoformat(timespec="minutes") if field.column or found[0].hour or found[0].minute else found[0].date().isoformat()
    try:
        n = float(value)
    except (TypeError, ValueError):
        n = -1.0
    if not 0 <= n <= (100 if field.kind == "percent" else 1e13):
        raise ValueError(f"Enter the new value for {field.label}.")
    return int(n) if field.kind == "days" else n


def show(field: Field, value: Any) -> str:
    if value in (None, ""):
        return "Not stated"
    if field.kind == "date":
        d = (find_dates(str(value).replace("T", " ")) or [None])[0]
        return str(value) if d is None else f"{d:%d %b %Y, %H:%M}" if (d.hour or d.minute) else f"{d:%d %b %Y}"
    if field.kind == "money":
        return fmt_inr(float(value))
    if field.kind == "percent":
        return f"{float(value):g}%"
    return f"{int(value)} days" if field.kind == "days" else f"{round(float(value) * 12):g} months"


def match_requirement(text: str, name: str, suggested: Any | None, originals: list[Any]) -> Any | None:
    """The condition a change replaces. A suggestion of another kind is dropped; the only one of the same kind is taken."""
    kind = classify(SimpleNamespace(title=name, exact_snippet=text, category="other"))
    if suggested is not None:
        return suggested if kind in ("other", classify(suggested)) else None
    same = [r for r in originals if classify(r) == kind] if kind != "other" else []
    return same[0] if len(same) == 1 else None


def is_deletion(text: str) -> bool:
    """The condition is dropped, with nothing put in its place."""
    return bool(_DELETED_RE.search(text)) and not _REPLACED_RE.search(text) and not find_amounts(text)


_CANCELLED_RE = re.compile(r"\b(?:is|are|has|have|stands?)\s+(?:(?:been|hereby|now|being|treated\s+as)\s+){0,3}(?:cancelled|canceled|withdrawn|scrapped|recalled|annulled)\b|"
                           r"(?:निविदा|टेंडर|ટેન્ડર|ટેંડર|નિવિદા)(?:\s+(?:सूचना|प्रक्रिया|સૂચના|પ્રક્રિયા))?\s+(?:को\s+)?(?:निरस्त|रद्द|રદ)", re.I)
_WHOLE_RE = re.compile(r"(?:.*\bthat\s+|[^:]{0,60}:\s*)?(?:(?:the|this|these|said|above|mentioned|subject|aforesaid|captioned|entire|whole|present)[\s,-]+){0,5}"
                       r"(?:notice\s+inviting\s+(?:e-?\s*)?(?:tenders?|bids?|quotations?)|n\.?i\.?t\.?|(?:e\s?-?\s*)?(?:tender(?:ing)?s?|bid(?:ding)?s?)(?:\s+(?:notice|process|document))?|rf[pq])"
                       r"(?=\s*$|\s*[,(]?\s*(?:(?:no|number|id|ref|reference|invited|issued|floated|published|vide|under|dated|dt|for|nit)\b|[\w/-]*\d))", re.I)
_NOT_YET_RE = re.compile(r"\b(?:if|in\s+case|in\s+the\s+event|unless|until|when|where|may|right\s+to|not)\b|यदि|अगर|जर\s|જો\s|अधिकार|અધિકાર|नहीं|नाही|નથી|"
                         r"\b(?:lots?|items?|schedules?|packages?|clauses?|conditions?|corrigend\w+|addend\w+|meeting|fee)\b|शर्त|अट\b|बैठक|शुल्क|शुद्धिपत्र", re.I)


def cancellation(text: str) -> str | None:
    """The sentence that ends the whole tender ("this NIT is hereby cancelled"), not one part of it and not a mere right to."""
    text = text or ""
    for m in _CANCELLED_RE.finditer(text):
        end = re.search(r"[.;।](?=\s|$)|\n\s*\n", text[m.end():m.end() + 300])
        rest = text[m.end():m.end() + (end.start() if end else 300)]
        if re.match(r"\s*(?:,\s*)?(?:if|in\s+case|unless|when)\b", rest, re.I):
            continue
        local = not m.group().isascii()
        before = re.split(r"(?<!\bNo)(?<!\bno)(?<!\bdt)[.;।]\s|\n\s*\n", text[max(0, m.start() - 500):m.start()])[-1]
        lines = [ln.strip() for ln in before.split("\n") if ln.strip()] or [""]
        for n in range(len(lines)):  # a heading without a full stop stands before the sentence
            said = " ".join(" ".join(lines[n:]).split())
            if (local or _WHOLE_RE.match(said)) and not _NOT_YET_RE.search(said):
                return " ".join(f"{said} {m.group()}{rest}".split())
    return None


def is_cancellation(change: CorrigendumChange) -> bool:
    return isinstance(change.new_value_jsonb, dict) and bool(change.new_value_jsonb.get("cancelled"))


# ── Applying ─────────────────────────────────────────────────────────

class NeedsValue(ValueError):
    pass


async def _replace_requirement(db: AsyncSession, change: CorrigendumChange, target: TenderRequirement) -> None:
    if isinstance(change.new_value_jsonb, dict) and change.new_value_jsonb.get("deleted"):
        target.is_superseded = True
        return
    words = set(re.findall(r"\w+", (change.updated_text or "").lower()))
    own = (await db.execute(select(TenderRequirement).where(
        TenderRequirement.tender_id == change.tender_id, TenderRequirement.tenant_id == change.tenant_id,
        TenderRequirement.source_doc_id == change.corrigendum_doc_id, TenderRequirement.is_superseded.is_(False),
        TenderRequirement.id != target.id))).scalars().all() if change.corrigendum_doc_id else []

    def overlap(r: TenderRequirement) -> float:
        have = set(re.findall(r"\w+", (r.exact_snippet or r.title or "").lower()))
        return len(words & have) / max(1, min(len(words), len(have)))

    # The corrigendum was read like any other file, so its own version of the condition may already be there.
    new = max((r for r in own if classify(r) == classify(target) and overlap(r) >= 0.6), key=overlap, default=None)
    if new is None:
        amounts = {a for a in find_amounts(change.updated_text) if a >= 1000}
        new = TenderRequirement(
            id=uuid.uuid4(), tenant_id=change.tenant_id, tender_id=change.tender_id, category=target.category, title=target.title,
            exact_snippet=change.updated_text, is_mandatory=target.is_mandatory, clause_ref=target.clause_ref, source_doc_id=change.corrigendum_doc_id,
            page_number=change.page_number, citation_status=change.citation_status, numeric_value=amounts.pop() if len(amounts) == 1 else None)
        db.add(new)
        await db.flush()
    target.is_superseded, target.superseded_by_id = True, new.id


def same_clause(a: str | None, b: str | None) -> bool:
    """"4.2" and "4.2(b)" are the same clause or one inside the other; "4.2" and "14.2" or "4.20" are not."""
    a, b = norm_ref(a), norm_ref(b)
    if not a or not b:
        return True     # one side has no number: the quoted words decide
    short, long = sorted((a, b), key=len)
    return long.startswith(short) and (len(long) == len(short) or long[len(short)] in ".(")


async def _retire_chunks(db: AsyncSession, target: TenderRequirement) -> int:
    """The old wording of a replaced condition stops being used for answers and terms. Other clauses in the same piece of text stay."""
    words = (target.exact_snippet or "").split()
    if len(words) < 4:
        return 0
    old = re.compile(r"\s+".join(map(re.escape, words)), re.I)
    rows = (await db.execute(select(KnowledgeChunk).where(
        KnowledgeChunk.tender_id == target.tender_id, KnowledgeChunk.tenant_id == target.tenant_id,
        KnowledgeChunk.doc_id == target.source_doc_id, KnowledgeChunk.is_superseded.is_(False)))).scalars().all()
    hit = [c for c in rows if same_clause(c.clause_ref, target.clause_ref) and old.search(c.content)]
    for c in hit:
        c.is_superseded = True
        rest = old.sub("", c.content).strip()
        if len(rest) >= 40:
            db.add(KnowledgeChunk(
                id=uuid.uuid4(), tenant_id=c.tenant_id, tender_id=c.tender_id, doc_id=c.doc_id, chunk_index=c.chunk_index, page_number=c.page_number,
                section_path=c.section_path, clause_ref=c.clause_ref, content=rest, search_vector=cast(tsvector(rest), TSVECTOR),
                cross_refs_jsonb=c.cross_refs_jsonb, is_superseded=False))
    return len(hit)


def _set_field(tender: Tender, change: CorrigendumChange, field: Field, value: Any, now: datetime) -> None:
    summary = dict(tender.summary_jsonb or {})
    if field.column:
        setattr(tender, field.key, datetime.fromisoformat(value) if field.kind == "date" else value)
        if field.key == "closing_at":
            summary["closing_date_text"] = value
    else:
        summary[field.key] = value
        if field.key == "tender_fee_inr":
            summary["tender_fee_display"] = "NIL" if value == 0 else f"₹{value:,.0f}"
    summary["citations"] = {**(summary.get("citations") or {}), field.cite_key: {
        "page_number": change.page_number, "clause_ref": None, "source_snippet": change.updated_text[:400], "status": change.citation_status,
        "source": "corrigendum", "doc_id": str(change.corrigendum_doc_id) if change.corrigendum_doc_id else None}}
    summary["corrigendum_values"] = {**(summary.get("corrigendum_values") or {}), field.key: {
        "old": change.old_value_jsonb, "new": value, "change_id": str(change.id), "applied_at": now.isoformat(timespec="seconds")}}
    tender.summary_jsonb = summary


async def notify(db: AsyncSession, tender: Tender, title: str, body: str, dedupe: str) -> None:
    await db.execute(pg_insert(Notification).values(
        id=uuid.uuid4(), tenant_id=tender.tenant_id, user_id=None, kind="corrigendum", title=title[:255], body=body,
        link=f"/tenders/{tender.id}/changes", dedupe_key=dedupe[:255]).on_conflict_do_nothing(constraint="uq_notifications_tenant_dedupe"))


async def apply_changes(db: AsyncSession, tender: Tender, changes: list[CorrigendumChange], dismissed: list[CorrigendumChange],
                        values: dict[uuid.UUID, Any], user_id: uuid.UUID | None = None) -> dict[str, Any]:
    """Put the accepted changes into the tender. Does not commit; raises NeedsValue before touching anything."""
    ready: list[tuple[CorrigendumChange, Field | None, Any]] = []
    for ch in changes:
        field = BY_KEY.get(ch.field_key or "")
        value = ch.new_value_jsonb
        if field and ch.id in values:
            value = clean_value(field, values[ch.id])
        if field and value is None:
            raise NeedsValue(f"Enter the new value for {field.label}. We could not read it for certain from the corrigendum.")
        other = next((v for _, f, v in ready if field and f is field and v != value), None)
        if other is not None:
            raise ValueError(f"Two changes give a different value for {field.label}: {show(field, other)} and {show(field, value)}. "
                             "Accept the one from the older corrigendum first, then the newer one.")
        ready.append((ch, field, value))

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    replaced = chunks = 0
    for ch, field, value in ready:
        if field:
            ch.old_value_jsonb = current_value(tender, field)
            ch.new_value_jsonb = value
            _set_field(tender, ch, field, value, now)
        if is_cancellation(ch) and tender.bid_stage not in emd_recovery.OVER_FOR_US:
            tender.bid_stage, tender.bid_stage_updated_at = "cancelled", now  # no more reminders for it
            await db.flush()
            await emd_recovery.tender_over(db, tender.tenant_id, tender.id, user_id)
        if ch.target_req_id:
            target = (await db.execute(select(TenderRequirement).where(
                TenderRequirement.id == ch.target_req_id, TenderRequirement.tenant_id == tender.tenant_id))).scalar_one_or_none()
            if target is not None and not target.is_superseded:
                await _replace_requirement(db, ch, target)
                chunks += await _retire_chunks(db, target)
                replaced += 1
        ch.status, ch.applied_at = "applied", now
    for ch in dismissed:
        ch.status, ch.applied_at = "dismissed", now

    stale = False
    if ready:
        stale = bool((await db.execute(select(func.count(GeneratedDocument.id)).where(
            GeneratedDocument.tender_id == tender.id, GeneratedDocument.tenant_id == tender.tenant_id))).scalar())
        if stale:
            tender.summary_jsonb = {**(tender.summary_jsonb or {}), "bid_file_stale": {
                "since": now.isoformat(timespec="seconds"), "reason": "The tender was changed by a corrigendum after this bid file was made."}}
    await db.flush()
    before = (tender.summary_jsonb or {}).get("eligibility_verdict")
    result = await eligibility.rerun_if_unlocked(db, tender.id, tender.tenant_id)
    after = result.verdict if result else None
    if ready:
        body = f"{len(ready)} change{'s' if len(ready) > 1 else ''} from the corrigendum {'are' if len(ready) > 1 else 'is'} now in this tender."
        if after:
            body += " Eligibility was checked again" + (" and the result changed." if after != before else ". The result is the same.")
        if stale:
            body += " Make the bid file again before you submit."
        await notify(db, tender, f"Corrigendum applied: {tender.title}", body, f"corr-applied:{ready[0][0].id}")
    return {"applied": len(ready), "dismissed": len(dismissed), "superseded_requirements": replaced, "superseded_chunks": chunks,
            "bid_file_stale": stale, "verdict_before": before if after else None, "verdict_after": after}
