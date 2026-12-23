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
from app.services import eligibility
from app.services.clause_split import norm_ref
from app.services.clause_text import find_dates, fmt_inr
from app.services.dates_parse import When, fold_digits
from app.services.dates_parse import find_dates as find_times
from app.services.money_parse import find_amounts, find_money
from app.services.requirement_rules import classify
from app.services.search_text import tsvector


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str                  # date | money | days | years
    pattern: re.Pattern
    column: bool = True        # a tenders column; otherwise a key of summary_jsonb

    @property
    def cite_key(self) -> str:
        """The name this fact's citation has in summary_jsonb["citations"] (services/ingestion.py)."""
        return {"emd_inr": "emd", "estimated_value_inr": "estimated_value", "tender_fee_inr": "tender_fee",
                "pre_bid_meeting_date": "pre_bid_meeting"}.get(self.key, self.key)


def _f(key: str, label: str, kind: str, pattern: str, column: bool = True) -> Field:
    return Field(key, label, kind, re.compile(pattern, re.I), column)


# Checked in order: "pre-bid meeting date" before any other date, "tender fee" before EMD.
FIELDS = (
    _f("pre_bid_meeting_date", "Pre-bid meeting", "date", r"pre\s*-?\s*bid", column=False),
    _f("tender_fee_inr", "Tender fee", "money", r"tender\s+(?:document\s+|processing\s+)?fee|cost\s+of\s+(?:tender|bid)\s+document|processing\s+fee", column=False),
    _f("emd_inr", "EMD", "money", r"\bemd\b|earnest\s+money|bid\s+security"),
    _f("estimated_value_inr", "Estimated cost", "money", r"estimated\s+(?:cost|value|amount)|\becv\b|amount\s+put\s+to\s+tender|tender\s+value"),
    _f("bid_validity_days", "Bid validity", "days", r"validity", column=False),
    _f("contract_period_years", "Completion period", "years", r"(?:completion|contract)\s+period|period\s+of\s+(?:completion|contract)|time\s+(?:for|of)\s+completion"),
    _f("closing_at", "Last date to submit", "date",
       r"(?:submission|closing|due)\s*(?:end\s*)?(?:date|time)|last\s+date|end\s+date|date\s+(?:and\s+time\s+)?(?:of|for)\s+(?:bid\s+|tender\s+|online\s+)*(?:submission|closing)"),
)
BY_KEY = {f.key: f for f in FIELDS}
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
        found = next((f for f in FIELDS if f.pattern.search(source or "")), None)
        if found and not (found.key == "closing_at" and _OPENING_RE.search(source) and not re.search(r"submission|closing", source, re.I)):
            return found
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


def _date_value(field: Field, text: str, old: Any) -> str | None:
    """
    The new date, with its hour when the text gives one. None whenever another reading is possible: more than one new
    day, an hour that is written but not understood, or a date that is the last date of something else.
    """
    was = (find_times(str(old).replace("T", " ")) or [None])[0] if old else None
    t = fold_digits(text)
    found = [w for w in find_times(t) if was is None or w.value.date() != was.value.date()]
    if not found:
        # Only the hour of the same day may have changed.
        same = {w.value for w in find_times(t) if w.has_time and was is not None and w.value != was.value}
        return same.pop().isoformat(timespec="minutes") if len(same) == 1 and (not field.column or not _OTHER_DATE_RE.search(text)) else None
    if len({w.value.date() for w in found}) != 1:
        return None
    if field.key == "closing_at" and _another_date(t, found):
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
        start = max((m.end() for m in re.finditer(r"[.;](?=\s)", t[:w.start])), default=0)
        end = next((w.end + m.start() for m in re.finditer(r"[.;](?=\s|$)", t[w.end:])), len(t))
        around = t[start:end]
        if _OTHER_DATE_RE.search(around) or not _BID_DATE_RE.search(around):
            return True
    return False


_PART_RE = re.compile(r"\bbalance\b|\bremaining\b|\brest\b|\bpart(?:ly)?\b|\bnot\s+(?:less|more)\s+than\b|\bat\s*least\b|\bminimum\b|\bmaximum\b|\bup\s*to\b|\bsubject\s+to\b|\beach\b|\bper\s+(?:lot|package|group|item|bid)|\bexcluding\b|"
                      r"\bin\s+addition\b|\badditional\b|\bincreas\w*\s+by\b|\breduc\w*\s+by\b|\b(?:enhanced|decreased|raised|lowered)\s+by\b|\bmore\s+than\b|\bexceed\w*|\blot\b|\bpackage\b|\bgroup\b", re.I)


def read_value(field: Field, text: str, old: Any) -> Any | None:
    """The new value, only when the text leaves one possibility once the old value is set aside."""
    if field.kind == "date":
        return _date_value(field, text, old)
    if field.kind == "money":
        # A share, a cap or a change by some amount is not the amount itself.
        if _PART_RE.search(text) or re.search(r"\d\s*%|per\s*cent", text, re.I) and len(find_money(text)) != 1:
            return None
        amounts = {float(a) for a in find_amounts(text) if a >= 100 and (old is None or abs(a - float(old)) >= 1)}
        return amounts.pop() if len(amounts) == 1 else None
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
    if not 0 <= n <= 1e13:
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
                        values: dict[uuid.UUID, Any]) -> dict[str, Any]:
    """Put the accepted changes into the tender. Does not commit; raises NeedsValue before touching anything."""
    ready: list[tuple[CorrigendumChange, Field | None, Any]] = []
    for ch in changes:
        field = BY_KEY.get(ch.field_key or "")
        value = ch.new_value_jsonb
        if field and ch.id in values:
            value = clean_value(field, values[ch.id])
        if field and value is None:
            raise NeedsValue(f"Enter the new value for {field.label}. We could not read it for certain from the corrigendum.")
        ready.append((ch, field, value))

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    replaced = chunks = 0
    for ch, field, value in ready:
        if field:
            ch.old_value_jsonb = current_value(tender, field)
            ch.new_value_jsonb = value
            _set_field(tender, ch, field, value, now)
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
