"""
BidBharo — Daily reminders: create in-app notifications (deduped per tenant) and email each user a summary.

  company document expiring within 30 / 7 / 0 days, or already expired doc-exp:{id}:{30|7|0|expired}
  instrument (active / refund_due) expiring within 30 / 7 / 0 days     inst-exp:{id}:{30|7|0}
  instrument in refund_due for more than 30 days                       inst-refund:{id}:{refund_due date}
  tender in new/reviewing/preparing closing within 3 / 1 days          tender-close:{id}:{3|1}

Days are IST calendar days. Thresholds are "days left <= n" and only the tightest one crossed is emitted, so a
day the scheduler missed is caught on the next run. A dedupe key is inserted once per tenant (ON CONFLICT DO
NOTHING), so a reminder is never repeated. Reminder rows whose email has not gone out yet (emailed_at IS NULL,
created in the last RETRY_DAYS) are emailed each run until a send succeeds.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import get_settings
from app.models import CompanyDocument, Instrument, Notification, Tenant, Tender, User
from app.services.scheduler import ist_date, today_ist

logger = structlog.get_logger(__name__)

EXPIRY_DAYS = (30, 7, 0)
CLOSING_DAYS = (3, 1)
REFUND_FOLLOW_UP_DAYS = 30
INSTRUMENT_EXPIRED_CATCH_UP_DAYS = 3  # an instrument that expired on a missed run still gets its day-0 reminder
RETRY_DAYS = 3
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
            if (today - since).days > REFUND_FOLLOW_UP_DAYS:
                out.append(dict(tenant_id=i.tenant_id, kind="refund_follow_up",
                                dedupe_key=f"inst-refund:{i.id}:{since.isoformat()}",
                                title=_title("Follow up the refund"),
                                body=f"{label} has been due for refund since {since:%d %b %Y}.",
                                link="/instruments"))

    tenders = (await db.execute(
        select(Tender).where(Tender.bid_stage.in_(("new", "reviewing", "preparing")), Tender.closing_at.is_not(None),
                             Tender.closing_at >= datetime.utcnow())
    )).scalars().all()
    for t in tenders:
        left = (ist_date(t.closing_at) - today).days
        if (n := _threshold(left, CLOSING_DAYS)) is not None:
            out.append(dict(tenant_id=t.tenant_id, kind="tender_closing", dedupe_key=f"tender-close:{t.id}:{n}",
                            title=_title(f"{t.title[:200]} closes {_in_days(left)}"),
                            body=f"Bid submission closes {ist_date(t.closing_at):%d %b %Y}. Stage: {t.bid_stage}.",
                            link=f"/tenders/{t.id}/overview"))
    return out


async def run_daily_reminders(payload: dict[str, Any] | None = None, ctx=None) -> dict[str, int]:
    from app.services.email_service import get_email_service
    from app.services.jobs import _session

    today = date.fromisoformat(payload["date"]) if payload and payload.get("date") else today_ist()
    created = 0
    async with _session() as db:
        for r in await collect(db, today):
            stmt = pg_insert(Notification).values(id=uuid.uuid4(), user_id=None, **r).on_conflict_do_nothing(
                constraint="uq_notifications_tenant_dedupe").returning(Notification.id)
            if (await db.execute(stmt)).first() is not None:
                created += 1
        await db.commit()

        # Everything not yet emailed (new now, or a send that failed on an earlier run).
        pending = (await db.execute(
            select(Notification).where(Notification.user_id.is_(None), Notification.emailed_at.is_(None),
                                       Notification.created_at >= datetime.utcnow() - timedelta(days=RETRY_DAYS))
            .order_by(Notification.created_at)
        )).scalars().all()
        by_tenant: dict[uuid.UUID, list[Notification]] = defaultdict(list)
        for n in pending:
            by_tenant[n.tenant_id].append(n)
        users = (await db.execute(
            select(User).where(User.tenant_id.in_(list(by_tenant)), User.email.is_not(None),
                               User.is_anonymous.is_(False))
        )).scalars().all() if by_tenant else []

        base = get_settings().public_app_url.rstrip("/")
        email_svc = get_email_service()
        from app.services.whatsapp_service import notify_user_whatsapp
        emails = 0
        sent_tenants: set[uuid.UUID] = set()
        for u in users:
            email, tenant_id = u.email, u.tenant_id
            items = [{"title": n.title, "body": n.body, "link": f"{base}{n.link}"} for n in by_tenant[tenant_id]]
            try:
                res = await email_svc.send_reminders_digest(email, items, tenant_id=tenant_id)
                if res.get("success"):
                    emails += 1
                    sent_tenants.add(tenant_id)
                else:
                    logger.error("reminder_email_failed", tenant_id=str(tenant_id), error=str(res.get("error"))[:300])
                if items:
                    await notify_user_whatsapp(
                        u,
                        "deadline_reminder",
                        [str(len(items)), items[0]["title"][:80], items[0]["link"]],
                        related_id=f"reminders:{today.isoformat()}:{tenant_id}",
                    )
            except Exception as exc:
                logger.error("reminder_email_failed", tenant_id=str(tenant_id), error=str(exc)[:300])
        sent_ids = [n.id for t in sent_tenants for n in by_tenant[t]]
        if sent_ids:
            await db.execute(update(Notification).where(Notification.id.in_(sent_ids))
                             .values(emailed_at=datetime.now(timezone.utc)))
            await db.commit()

        # Credit pack expiry warnings (30d & 7d before PaymentOrder validity ends)
        await _send_credit_expiry_reminders(db, today, email_svc)
    logger.info("reminders_done", created=created, emails=emails)
    return {"created": created, "emails": emails}


async def _send_credit_expiry_reminders(db, today: date, email_svc) -> int:
    from app.models import EmailLog, PaymentOrder
    sent = 0
    try:
        rows = (
            await db.execute(
                select(PaymentOrder, Tenant)
                .join(Tenant, Tenant.id == PaymentOrder.tenant_id)
                .where(
                    PaymentOrder.status == "paid",
                    PaymentOrder.paid_at.is_not(None),
                    Tenant.credit_balance > 0,
                )
            )
        ).all()
        for order, tenant in rows:
            expiry_date = (order.paid_at + timedelta(days=int(order.validity_days or 365))).date()
            left = (expiry_date - today).days
            if left not in (30, 7):
                continue
            rel = f"credit_expiry:{order.order_id}:{left}d"
            seen = (
                await db.execute(
                    select(EmailLog.id).where(
                        EmailLog.template_type == "credit_expiry",
                        EmailLog.related_id == rel,
                    ).limit(1)
                )
            ).first()
            if seen is not None:
                continue
            users = (
                await db.execute(
                    select(User).where(
                        User.tenant_id == tenant.id,
                        User.email.is_not(None),
                        User.is_anonymous.is_(False),
                    )
                )
            ).scalars().all()
            for u in users:
                res = await email_svc.send_credit_expiry_email(
                    u.email,
                    tenant.name or "your company",
                    int(min(tenant.credit_balance, order.credits_to_grant)),
                    expiry_date.strftime("%d %b %Y"),
                    tenant_id=tenant.id,
                )
                if res.get("success"):
                    sent += 1
    except Exception as exc:
        logger.warning("credit_expiry_reminder_failed", error=str(exc)[:200])
    return sent
