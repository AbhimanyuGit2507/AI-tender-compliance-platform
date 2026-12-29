"""
BidBharo — Daily reminders: create in-app notifications (deduped per tenant) and email each user a summary.

  company document expiring within 30 / 7 / 0 days, or already expired doc-exp:{id}:{30|7|0|expired}
  instrument (active / refund_due) expiring within 30 / 7 / 0 days     inst-exp:{id}:{30|7|0}
  EMD or guarantee due back: when the tender's due date passes          inst-refund-due:{id}:{due date}
  and every 30 days while it is still not back                         inst-refund:{id}:{refund_due date}[:{60|90|...}]
  tender in new/reviewing/preparing closing within 7 / 3 / 1 / 0 days  tender-close:{id}:{closing day}:{7|3|1|0}
  its pre-bid meeting tomorrow or today                                tender-prebid:{id}:{day}
  tender followed from the live list (services/watches.py)             watch-close:{user}:{irn}:{day}:{7|3|1|0}
  the live listing shows another closing day than before               watch-moved:{user}:{irn}:{day}, tender-moved:{id}:{day}
  submitted tender, 15 days after it closed: won or lost?              tender-result:{id}

Each person gets the closing reminders of the days they chose, on the channels they chose (messages/prefs.py).

Days are IST calendar days. Thresholds are "days left <= n" and only the tightest one crossed is emitted, so a
day the scheduler missed is caught on the next run. A dedupe key is inserted once per tenant (ON CONFLICT DO
NOTHING), so a reminder is never repeated. Each person has their own record of what was sent (messages/once.py): an
email that failed for one of them goes out on the next run, for RETRY_DAYS, with that day's wording and only while it
is still true; the others do not get it again. emailed_at is set once nobody is waiting for it any more.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.deadlines import closing_text, still_open
from app.core.config import get_settings
from app.models import CompanyDocument, Instrument, Notification, Tenant, Tender
from app.services import credits as credits_svc
from app.services import watches
from app.services.clause_text import first_date
from app.services.memberships import people_by_company
from app.services.messages.once import last_told, locks
from app.services.messages.prefs import closing_days, wants_email, wants_whatsapp
from app.services.scheduler import ist_date, today_ist

logger = structlog.get_logger(__name__)

EXPIRY_DAYS = (30, 7, 0)
CLOSING_DAYS = (7, 3, 1, 0)
RESULT_AFTER_DAYS = 15
REFUND_FOLLOW_UP_DAYS = 30
INSTRUMENT_EXPIRED_CATCH_UP_DAYS = 3  # an instrument that expired on a missed run still gets its day-0 reminder
RETRY_DAYS = 3
WHATSAPP_WITHIN = timedelta(hours=20)  # not tried again the next day
TITLE_MAX = 255
KIND_LABEL = {"emd": "EMD", "bg": "Bank guarantee", "pbg": "Performance guarantee", "bsd": "Bid security declaration"}


def _in_days(n: int) -> str:
    return "today" if n == 0 else ("tomorrow" if n == 1 else f"in {n} days")


def _threshold(left: int, thresholds: tuple[int, ...]) -> int | None:
    """Tightest threshold already reached (left <= n), or None when none is."""
    reached = [n for n in thresholds if left <= n]
    return min(reached) if reached else None


def _title(s: str) -> str:
    return s if len(s) <= TITLE_MAX else s[: TITLE_MAX - 1] + "…"


def _in_days_or_past(left: int) -> str:
    return f"{-left} day{'s' if left != -1 else ''} ago" if left < 0 else _in_days(left)


def _inr(v) -> str:
    return f"₹{float(v):,.0f}"


async def collect(db, today: date) -> list[dict[str, Any]]:
    """Every reminder due today (before dedupe)."""
    out: list[dict[str, Any]] = []

    docs = (await db.execute(select(CompanyDocument).where(CompanyDocument.expiry_date.is_not(None),
                                       CompanyDocument.tenant_id.in_(select(Tenant.id))))).scalars().all()
    for d in docs:
        left = (d.expiry_date.date() - today).days
        name = d.filename or d.doc_type
        if left >= 0 and (n := _threshold(left, EXPIRY_DAYS)) is not None:
            out.append(dict(tenant_id=d.tenant_id, kind="document_expiry", dedupe_key=f"doc-exp:{d.id}:{n}",
                            title=_title(f"{name} expires {_in_days(left)}"),
                            body=f"Expiry date {d.expiry_date.date():%d %b %Y}. Upload the renewed document.",
                            link="/company/documents"))
        elif left < 0:
            out.append(dict(tenant_id=d.tenant_id, kind="document_expired", dedupe_key=f"doc-exp:{d.id}:expired",
                            title=_title(f"{name} has expired"),
                            body=f"It expired on {d.expiry_date.date():%d %b %Y}. Upload the renewed document.",
                            link="/company/documents"))

    rows = (await db.execute(
        select(Instrument, Tender.title).outerjoin(Tender, Tender.id == Instrument.tender_id)
        .where(Instrument.status.in_(("active", "refund_due")))
    )).all()
    for i, tender_title in rows:
        label = f"{KIND_LABEL[i.kind]} {_inr(i.amount_inr)}" + (f" for {tender_title}" if tender_title else "")
        left = (i.expires_on - today).days if i.expires_on is not None else None
        n = _threshold(left, EXPIRY_DAYS) if left is not None and left >= -INSTRUMENT_EXPIRED_CATCH_UP_DAYS else None
        if n is not None:
            verb = "expired" if left < 0 else "expires"
            out.append(dict(tenant_id=i.tenant_id, kind="instrument_expiry", dedupe_key=f"inst-exp:{i.id}:{n}",
                            title=_title(f"{label} {verb} {_in_days_or_past(left)}"),
                            body=f"Expiry date {i.expires_on:%d %b %Y}"
                                 + (f", ref {i.reference_no}" if i.reference_no else "") + ". Extend or release it.",
                            link="/instruments"))
        if i.status == "refund_due":
            since = ist_date(i.status_changed_at)
            waited = (today - since).days
            months = (waited - 1) // REFUND_FOLLOW_UP_DAYS
            overdue = i.refund_due_on is not None and i.refund_due_on < today
            if months >= 1:
                suffix = f":{months * REFUND_FOLLOW_UP_DAYS}" if months > 1 else ""
                out.append(dict(tenant_id=i.tenant_id, kind="refund_follow_up",
                                dedupe_key=f"inst-refund:{i.id}:{since.isoformat()}{suffix}",
                                title=_title(f"{label} is not back after {waited} days"),
                                body=f"It has been due for refund since {since:%d %b %Y}. "
                                     + ("The tender's own refund date has passed. " if overdue else "")
                                     + "Make the next letter from EMD and guarantees.",
                                link="/instruments"))
            elif overdue:
                out.append(dict(tenant_id=i.tenant_id, kind="refund_follow_up",
                                dedupe_key=f"inst-refund-due:{i.id}:{i.refund_due_on.isoformat()}",
                                title=_title(f"{label} should have been refunded"),
                                body=f"By the tender it was due by {i.refund_due_on:%d %b %Y}. Ask for it from EMD and guarantees.",
                                link="/instruments"))

    tenders = (await db.execute(
        select(Tender).where(Tender.bid_stage.in_(("new", "reviewing", "preparing")), Tender.closing_at.is_not(None),
                             still_open(Tender.closing_at))
    )).scalars().all()
    near = [t for t in tenders if (t.closing_at.date() - today).days <= CLOSING_DAYS[0]]
    todo = await _still_to_do(db, near)
    for t in near:
        left = (t.closing_at.date() - today).days
        n = _threshold(left, CLOSING_DAYS)
        steps = todo[t.id]
        # The date is in the key: when a corrigendum moves the closing day, the reminders start again.
        out.append(dict(tenant_id=t.tenant_id, kind="tender_closing", dedupe_key=f"tender-close:{t.id}:{t.closing_at:%Y%m%d}:{n}",
                        title=_title(f"{t.title[:200]} closes {_in_days(left)}"),
                        body=f"Bid submission closes {closing_text(t.closing_at)}. "
                             + (f"Still to do: {', '.join(steps)}." if steps else "Everything we track is done. Submit it on the portal."),
                        link=f"/tenders/{t.id}/overview"))
    for t in tenders:
        said = (t.summary_jsonb or {}).get("pre_bid_meeting_date")
        meeting = first_date(said) if isinstance(said, str) else None
        if meeting and (left := (meeting - today).days) in (0, 1):
            out.append(dict(tenant_id=t.tenant_id, kind="pre_bid", dedupe_key=f"tender-prebid:{t.id}:{meeting:%Y%m%d}",
                            title=_title(f"Pre-bid meeting {_in_days(left)}: {t.title[:180]}"),
                            body=f"{t.summary_jsonb['pre_bid_meeting_date']}. Send your questions before it.",
                            link=f"/tenders/{t.id}/overview"))

    asked_after = datetime.combine(today - timedelta(days=RESULT_AFTER_DAYS), datetime.max.time())
    for t in (await db.execute(select(Tender).where(
            Tender.bid_stage == "submitted", Tender.closing_at <= asked_after,
            Tender.closing_at >= asked_after - timedelta(days=60)))).scalars():
        out.append(dict(tenant_id=t.tenant_id, kind="result_question", dedupe_key=f"tender-result:{t.id}",
                        title=_title(f"Did you win {t.title[:200]}?"),
                        body="Set it to Won or Lost. If you lost, we start tracking your EMD refund and write the letter to ask for it.",
                        link=f"/tenders/{t.id}/overview"))
    return out


async def _still_to_do(db, tenders: list[Tender]) -> dict[uuid.UUID, list[str]]:
    """What we know is not done yet for tenders that close soon. Only things we keep track of are named."""
    out: dict[uuid.UUID, list[str]] = {}
    by_tenant: dict[uuid.UUID, list[Tender]] = defaultdict(list)
    for t in tenders:
        by_tenant[t.tenant_id].append(t)
    with_emd = set((await db.execute(select(Instrument.tender_id).where(
        Instrument.tender_id.in_([t.id for t in tenders])))).scalars()) if tenders else set()
    for tenant_id, rows in by_tenant.items():
        stages = await credits_svc.unlocked_stages(db, tenant_id, [t.id for t in rows])
        for t in rows:
            steps = []
            if "eligibility" not in stages[t.id]:
                steps.append("check your eligibility")
            if t.emd_inr and t.id not in with_emd:
                steps.append(f"arrange the EMD of {_inr(t.emd_inr)}")
            if "bid_file" not in stages[t.id]:
                steps.append("make the bid file")
            out[t.id] = steps
    return out


async def run_daily_reminders(payload: dict[str, Any] | None = None, ctx=None) -> dict[str, int]:
    async with locks() as held:
        await held.wait("daily_reminders")
        return await _run(payload)


async def _run(payload: dict[str, Any] | None) -> dict[str, int]:
    from app.services.email_service import HELD, get_email_service
    from app.services.jobs import _session

    today = date.fromisoformat(payload["date"]) if payload and payload.get("date") else today_ist()
    from app.services.credit_expiry import run_credit_expiry
    await run_credit_expiry()  # first, so its warnings go out in this run's email
    created_ids: set[uuid.UUID] = set()
    async with _session() as db:
        due = await watches.refresh_due(db, today)
        due += [{"user_id": None, **r} for r in await collect(db, today)]
        due += await watches.due_reminders(db, today, lambda left: _threshold(left, CLOSING_DAYS))
        active = set((await db.execute(select(Tenant.id).where(Tenant.is_active.is_(True)))).scalars())
        due = [r for r in due if r["tenant_id"] in active]
        for r in due:
            stmt = pg_insert(Notification).values(id=uuid.uuid4(), **r).on_conflict_do_nothing(
                constraint="uq_notifications_tenant_dedupe").returning(Notification.id)
            created_ids.update((await db.execute(stmt)).scalars())
        await db.commit()

        # Everything somebody still waits for (new now, or a send that failed on an earlier run).
        pending = (await db.execute(
            select(Notification).where(Notification.emailed_at.is_(None),
                                       Notification.created_at >= datetime.utcnow() - timedelta(days=RETRY_DAYS))
            .order_by(Notification.created_at)
        )).scalars().all()
        still_true = {(r["tenant_id"], r["dedupe_key"]): r for r in due}
        by_tenant: dict[uuid.UUID, list[Notification]] = defaultdict(list)
        for n in sorted(pending, key=lambda n: -1 if n.kind == FIRST else _URGENCY.get(n.kind, 9)):  # what closes first comes first
            if n.tenant_id in active and (n.kind not in _URGENCY or (n.tenant_id, n.dedupe_key) in still_true):
                by_tenant[n.tenant_id].append(n)
        people = await people_by_company(db, by_tenant)
        mailed, chatted = await last_told(db, "reminders", datetime.utcnow() - timedelta(days=RETRY_DAYS))

        base = get_settings().public_app_url.rstrip("/")
        email_svc = get_email_service()
        from app.services.whatsapp_service import notify_user_whatsapp
        emails = 0
        for tenant_id, users in people.items():
            waiting: set[uuid.UUID] = set()  # for at least one person
            for u in users:
                theirs = [n for n in by_tenant[tenant_id] if n.user_id in (None, u.id) and _wanted(n, u)]
                me = (str(tenant_id), str(u.id))
                try:
                    unsent = [n for n in theirs if n.created_at > mailed.get(me, datetime.min)]
                    if unsent and wants_email(u, "deadlines"):
                        res = await email_svc.send_reminders_digest(
                            u.email, [_item(n, still_true, base) for n in unsent], tenant_id=tenant_id,
                            related_id=f"reminders:{tenant_id}:{u.id}:{datetime.utcnow().isoformat()}")
                        if not res.get("success"):
                            waiting.update(n.id for n in unsent)
                            logger.error("reminder_email_failed", tenant_id=str(tenant_id), error=str(res.get("error"))[:300])
                        elif res.get("status") not in HELD:
                            emails += 1
                    # An email that failed is sent again tomorrow; the WhatsApp message of a reminder goes out once.
                    new = [n for n in theirs if n.created_at > max(chatted.get(me, datetime.min), datetime.utcnow() - WHATSAPP_WITHIN)]
                    if new and wants_whatsapp(u, "deadlines"):
                        first = _item(new[0], still_true, base)
                        await notify_user_whatsapp(u, "deadline_reminder", [str(len(new)), first["title"][:80], first["link"]],
                                                   related_id=f"reminders:{today.isoformat()}:{tenant_id}")
                except Exception as exc:
                    waiting.update(n.id for n in theirs)
                    logger.error("reminder_email_failed", tenant_id=str(tenant_id), error=str(exc)[:300])
            if users:  # saved company by company: a restart goes on where it stopped
                await db.execute(update(Notification).where(Notification.id.in_([n.id for n in by_tenant[tenant_id] if n.id not in waiting]))
                                 .values(emailed_at=datetime.now(timezone.utc)))
                await db.commit()
    logger.info("reminders_done", created=len(created_ids), emails=emails)
    return {"created": len(created_ids), "emails": emails}


# What closes soonest is worth most of the subject line, after a date that moved (kept out of this list on purpose: it
# stays true, so an email that failed is sent the next day although the listing is not read again).
FIRST = "closing_changed"
_URGENCY = {"tender_closing": 0, "watch_closing": 1, "pre_bid": 2, "watch_prebid": 2, "document_expired": 3,
            "document_expiry": 4, "instrument_expiry": 4, "refund_follow_up": 5, "result_question": 9}


def _item(n: Notification, still_true: dict, base: str) -> dict[str, str]:
    """In today's words: what closed "in 3 days" when it was noted may close tomorrow by the time it is sent."""
    r = still_true.get((n.tenant_id, n.dedupe_key)) or {"title": n.title, "body": n.body}
    return {"title": r["title"], "body": r["body"], "link": f"{base}{n.link}"}


def _wanted(n: Notification, u) -> bool:
    """Closing reminders only on the days this person chose (Settings); everything else always."""
    if n.kind not in ("tender_closing", "watch_closing"):
        return True
    day = n.dedupe_key.rsplit(":", 1)[-1]
    return not day.isdigit() or int(day) in closing_days(u)
