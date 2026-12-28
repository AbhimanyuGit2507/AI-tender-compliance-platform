"""
BidBharo — Getting EMD and bank guarantees back after a tender is over for us.

"Stuck" money is an instrument that is due back (refund_due), or still active although its tender was lost,
dropped or cancelled. The date it is due comes only from the tender's own refund clause, quoted with its page;
when the tender says nothing we can find, the date is "not stated". Letters state facts from the record: the
instrument, the tender, that clause, and our own earlier letters.
"""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CompanyFact, Instrument, InstrumentEvent, KnowledgeChunk, Tender, Tenant, User
from app.services.scheduler import ist_date, today_ist

OVER_FOR_US = ("lost", "dropped", "cancelled")
LETTERS = ("first_request", "reminder", "escalation", "bg_return")
LETTER_NEEDS = {"reminder": "first_request", "escalation": "reminder"}
KIND_NAME = {"emd": "Earnest Money Deposit (EMD)", "bg": "Bank Guarantee", "pbg": "Performance Bank Guarantee"}
MODE_NAME = {"online": "online payment", "dd": "demand draft", "bg": "bank guarantee", "fdr": "fixed deposit receipt"}

# ── The tender's own refund rule ──

_MONEY = r"(?:earnest\s+money|bid\s+security|\bE\.?M\.?D\.?\b)"
_BACK = r"(?:refund|return|releas|discharg)"
_DAYS = re.compile(r"(?:within|not\s+later\s+than|latest\s+by)\s+(?:a\s+period\s+of\s+)?(\d{1,3})\s*(?:\([^)]{0,40}\)\s*)?"
                   r"(?:calendar\s+|working\s+)?days", re.I)


def find_refund_rule(chunks: list[tuple[str, str | None, int | None]]) -> dict[str, Any] | None:
    """
    First sentence of the tender that says the EMD of unsuccessful bidders is returned, preferring one that gives
    a number of days. `chunks` are (page text, clause, page); the quote is always a verbatim piece of that text.
    """
    best = None
    for text, clause, page in chunks:
        for sentence in re.split(r"(?<=[.;])\s+(?=[A-Z(\d])|\n{2,}", text or ""):
            s = sentence.strip()
            if not (20 <= len(s) <= 450) or not re.search(_MONEY, s, re.I) or not re.search(_BACK, s, re.I):
                continue
            if not re.search(r"unsuccessful|un-successful|not\s+(?:been\s+)?(?:selected|successful)|other\s+bidders", s, re.I):
                continue
            days = _DAYS.search(s)
            rule = {"quote": s, "clause": clause, "page": page, "days": int(days.group(1)) if days else None}
            if rule["days"]:
                return rule
            best = best or rule
    return best


async def refund_rule(db: AsyncSession, tenant_id, tender_id) -> dict[str, Any] | None:
    rows = (await db.execute(select(KnowledgeChunk.content, KnowledgeChunk.clause_ref, KnowledgeChunk.page_number)
                             .where(KnowledgeChunk.tenant_id == tenant_id, KnowledgeChunk.tender_id == tender_id,
                                    KnowledgeChunk.is_superseded.is_(False), KnowledgeChunk.page_number.is_not(None),
                                    KnowledgeChunk.content.op("~*")(r"earnest|bid security|\mEMD\M"))
                             .order_by(KnowledgeChunk.chunk_index).limit(200))).all()
    return find_refund_rule([tuple(r) for r in rows])


def rule_text(rule: dict[str, Any]) -> str:
    where = ", ".join(x for x in (f"clause {rule['clause']}" if rule["clause"] else "", f"page {rule['page']}" if rule["page"] else "") if x)
    return f"“{rule['quote']}” ({where})" if where else f"“{rule['quote']}”"


async def set_due_from_rule(db: AsyncSession, i: Instrument) -> None:
    """
    Fill the tender's rule, and a due date counted from the day the tender was marked lost unless a person entered
    one. The rule speaks about unsuccessful bidders, so it is used only for a lost tender.
    """
    if i.tender_id is None or i.refund_rule is not None:
        return
    stage = (await db.execute(select(Tender.bid_stage).where(Tender.id == i.tender_id))).scalar_one_or_none()
    if stage != "lost":
        return
    rule = await refund_rule(db, i.tenant_id, i.tender_id)
    if rule is None:
        return
    i.refund_rule = rule_text(rule)[:500]
    if rule["days"] and i.refund_due_on is None:
        i.refund_due_on = ist_date(i.status_changed_at) + timedelta(days=rule["days"])


async def tender_over(db: AsyncSession, tenant_id, tender_id, user_id) -> int:
    """The tender was lost, dropped or cancelled: its active EMDs are due back. Does NOT commit."""
    rows = (await db.execute(select(Instrument).where(
        Instrument.tenant_id == tenant_id, Instrument.tender_id == tender_id, Instrument.kind.in_(("emd", "bg")),
        Instrument.mode != "exempt", Instrument.status == "active").with_for_update())).scalars().all()
    for i in rows:
        i.status, i.status_changed_at = "refund_due", datetime.utcnow()
        await set_due_from_rule(db, i)
        record(db, i, "status", "refund_due", user_id)
    return len(rows)


async def tender_on_again(db: AsyncSession, tenant_id, tender_id, over_since: datetime | None, user_id) -> int:
    """
    The tender was marked lost, dropped or cancelled by mistake: EMDs that `tender_over` made due then are active again,
    without the date counted from that day. One a letter was already written for stays due. Does NOT commit.
    """
    if over_since is None:
        return 0
    lettered = select(InstrumentEvent.instrument_id).where(InstrumentEvent.kind == "letter", InstrumentEvent.created_at >= over_since)
    rows = (await db.execute(select(Instrument).where(
        Instrument.tenant_id == tenant_id, Instrument.tender_id == tender_id, Instrument.kind.in_(("emd", "bg")),
        Instrument.status == "refund_due", Instrument.status_changed_at >= over_since, Instrument.id.not_in(lettered)).with_for_update())).scalars().all()
    for i in rows:
        days = _DAYS.search(i.refund_rule or "")
        if days and i.refund_due_on == ist_date(i.status_changed_at) + timedelta(days=int(days.group(1))):
            i.refund_due_on = None
        i.refund_rule = None
        i.status, i.status_changed_at = "active", datetime.utcnow()
        record(db, i, "status", "active", user_id)
    return len(rows)


# ── Timeline ──

def record(db: AsyncSession, i: Instrument, kind: str, detail: str, user_id) -> None:
    db.add(InstrumentEvent(tenant_id=i.tenant_id, instrument_id=i.id, kind=kind, detail=detail, user_id=user_id))


async def timeline(db: AsyncSession, instrument_id) -> list[tuple[InstrumentEvent, str | None]]:
    return (await db.execute(select(InstrumentEvent, User.display_name)
                             .outerjoin(User, User.id == InstrumentEvent.user_id)
                             .where(InstrumentEvent.instrument_id == instrument_id)
                             .order_by(InstrumentEvent.created_at, InstrumentEvent.id))).all()


# ── Money stuck ──

def stuck_condition():
    """SQL condition on Instrument outer-joined to Tender."""
    return and_(Instrument.kind != "bsd", Instrument.mode != "exempt", Instrument.amount_inr > 0,
                or_(Instrument.status == "refund_due",
                    and_(Instrument.status == "active", Instrument.kind.in_(("emd", "bg")),
                         Tender.bid_stage.in_(OVER_FOR_US))))


def next_letter(i: Instrument, sent: set[str]) -> str | None:
    """The letter to send next, or None when all three have gone out."""
    if i.kind in ("bg", "pbg") or i.mode == "bg":
        return "bg_return" if "bg_return" not in sent else "reminder" if "reminder" not in sent else (
            "escalation" if "escalation" not in sent else None)
    return next((x for x in ("first_request", "reminder", "escalation") if x not in sent), None)


async def stuck_by_company(db: AsyncSession, tenant_ids) -> dict[uuid.UUID, dict[str, Any]]:
    """Per company: {total_inr, count, overdue_count, items}, the longest-waiting item first."""
    ids = list(tenant_ids)
    out: dict[uuid.UUID, dict[str, Any]] = {t: {"total_inr": 0.0, "count": 0, "overdue_count": 0, "items": []} for t in ids}
    if not ids:
        return out
    rows = (await db.execute(select(Instrument, Tender.title, Tender.authority)
                             .outerjoin(Tender, Tender.id == Instrument.tender_id)
                             .where(Instrument.tenant_id.in_(ids), stuck_condition())
                             .order_by(Instrument.status_changed_at))).all()
    letters: dict[uuid.UUID, set[str]] = {}
    if rows:
        for iid, detail in (await db.execute(select(InstrumentEvent.instrument_id, InstrumentEvent.detail).where(
                InstrumentEvent.kind == "letter", InstrumentEvent.instrument_id.in_([i.id for i, *_ in rows])))).all():
            letters.setdefault(iid, set()).add(detail)
    today = today_ist()
    for i, title, authority in rows:
        box = out[i.tenant_id]
        overdue = bool(i.refund_due_on and i.refund_due_on < today)
        box["total_inr"] += float(i.amount_inr)
        box["count"] += 1
        box["overdue_count"] += overdue
        box["items"].append({
            "id": str(i.id), "kind": i.kind, "mode": i.mode, "amount_inr": float(i.amount_inr),
            "tender_id": str(i.tender_id) if i.tender_id else None, "tender_title": title, "authority": authority,
            "since": ist_date(i.status_changed_at).isoformat(), "days_waiting": (today - ist_date(i.status_changed_at)).days,
            "due_on": i.refund_due_on.isoformat() if i.refund_due_on else None, "overdue": overdue,
            "next_letter": next_letter(i, letters.get(i.id, set())),
        })
    return out


# ── Letters ──

def _d(value: date | None) -> str:
    return value.strftime("%d %B %Y") if value else ""


def inr_digits(v) -> str:
    """Indian digit grouping: 12,34,567."""
    n = f"{int(round(float(v)))}"
    head, tail = n[:-3], n[-3:]
    return (re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head) + "," if head else "") + tail


def _inr(v) -> str:
    return f"Rs. {inr_digits(v)}"


def _ask(what: str) -> str:
    return f"[[ACTION REQUIRED: {what}]]"


def letter_text(letter: str, i: Instrument, tender: Tender, company: str, signatory: str, designation: str,
                address: str, sent: dict[str, date], today: date) -> tuple[str, str]:
    """(title, body). Only facts on record; anything missing is marked for the person to fill in."""
    is_guarantee = i.kind in ("bg", "pbg") or i.mode == "bg"
    what = KIND_NAME.get(i.kind, "Deposit")
    ref = f", tender no. {tender.reference_no}" if tender.reference_no else ""
    details = [f"Amount: {_inr(i.amount_inr)}", f"Given as: {MODE_NAME.get(i.mode, i.mode)}"]
    if i.reference_no:
        details.append(f"Instrument no.: {i.reference_no}")
    if i.bank:
        details.append(f"Bank: {i.bank}")
    if i.issued_on:
        details.append(f"Date of issue: {_d(i.issued_on)}")
    if i.expires_on and is_guarantee:
        details.append(f"Valid until: {_d(i.expires_on)}")
    because = {
        "lost": "The contract was not awarded to us.",
        "dropped": "We are not pursuing this tender further.",
        "cancelled": "This tender has been cancelled.",
    }.get(tender.bid_stage, "")
    rule = f"The tender document states: {i.refund_rule}" if i.refund_rule else ""
    earlier = [f"{'our letter' if n == 0 else 'our reminder'} dated {_d(sent[k])}" for n, k in
               enumerate(k for k in ("first_request", "bg_return", "reminder") if k in sent)]
    earlier_text = " and ".join(earlier)

    action = "return the original guarantee, duly discharged, and confirm its cancellation to the issuing bank" if is_guarantee \
        else "refund the amount to our bank account below"
    if letter in ("first_request", "bg_return"):
        subject = f"Return and cancellation of {what}" if is_guarantee else f"Request for refund of {what}"
        opening = f"We submitted the {what} described below for “{tender.title}”{ref}. {because}".strip()
        ask = f"Please {action}."
    elif letter == "reminder":
        subject = f"Reminder: {'return of' if is_guarantee else 'refund of'} {what}"
        opening = f"This is a reminder of {earlier_text}, about the {what} we submitted for “{tender.title}”{ref}. According to our records it has not been returned."
        ask = f"Please {action}, or tell us in writing what is pending."
    else:
        subject = f"Pending {'return of' if is_guarantee else 'refund of'} {what}: request for your intervention"
        opening = (f"We wrote to your office by {earlier_text} about the {what} we submitted for “{tender.title}”{ref}. "
                   "According to our records it has not been returned.")
        ask = f"We request you to direct the concerned office to {action}, and to let us know the date by which this will be done."
    to = ("The Head of Office" if letter == "escalation" else "The Tender Inviting Authority") + f"\n{tender.authority or _ask('Department name and address')}"
    parts = [
        f"Date: {_d(today)}", f"To,\n{to}", f"Subject: {subject}{ref}", "Sir / Madam,", opening, "\n".join(details),
        rule, ask,
        "" if is_guarantee else "Bank account for the refund:\n" + "\n".join(
            [f"Account name: {company}", f"Account number: {_ask('Account number')}", f"IFSC: {_ask('IFSC')}"]),
        "\n".join(["Yours faithfully,", f"For {company}", "", signatory or _ask("Signatory name"), designation, address]).strip(),
    ]
    return subject, "\n\n".join(p for p in parts if p)


async def make_letter(db: AsyncSession, i: Instrument, letter: str, user_id) -> tuple[str, bytes]:
    """(file name, DOCX on the company's letterhead). Records the letter on the timeline. Does NOT commit."""
    from app.services.bid_compiler import BidCompilerService

    is_guarantee = i.kind in ("bg", "pbg") or i.mode == "bg"
    if letter == "bg_return" and not is_guarantee:
        raise _refuse("not_a_guarantee", "This letter is for bank guarantees. Use the refund request instead.")
    tender = await db.get(Tender, i.tender_id) if i.tender_id else None
    if tender is None or tender.tenant_id != i.tenant_id:
        raise _refuse("tender_needed", "Link this instrument to its tender first: the letter must name the tender.")
    if i.status in ("refunded", "released", "forfeited"):
        raise _refuse("already_settled", f"This instrument is marked {i.status}, so there is nothing to ask for.")
    sent: dict[str, date] = {}
    for e, _ in await timeline(db, i.id):
        if e.kind == "letter":
            sent.setdefault(e.detail, ist_date(e.created_at))
    needs = LETTER_NEEDS.get(letter)
    if needs and needs not in sent and not (letter == "reminder" and "bg_return" in sent):
        raise _refuse("earlier_letter_needed", "Make the first request before a reminder."
                      if letter == "reminder" else "Make a reminder before escalating.")
    await set_due_from_rule(db, i)

    facts = {f.fact_key: f for f in (await db.execute(select(CompanyFact).where(
        CompanyFact.tenant_id == i.tenant_id, CompanyFact.fact_key.in_(
            ("company_letterhead_config", "signatory_name", "signatory_designation", "location"))))).scalars()}

    def fact(key: str) -> str:
        return (facts[key].raw_value or "") if key in facts else ""

    company = (await db.execute(select(Tenant.name).where(Tenant.id == i.tenant_id))).scalar_one()
    title, body = letter_text(letter, i, tender, company, fact("signatory_name"), fact("signatory_designation"),
                              fact("location"), sent, today_ist())
    letterhead = facts["company_letterhead_config"].json_payload if "company_letterhead_config" in facts else None
    blob = BidCompilerService(i.tenant_id, tender).compile_to_docx({title: body}, company, letterhead_config=letterhead,
                                                                   doc_type=f"emd_{letter}")
    record(db, i, "letter", letter, user_id)
    return f"{letter}_{i.kind}_{i.reference_no or str(i.id)[:8]}.docx", blob


def _refuse(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=409, detail={"code": code, "message": message})
