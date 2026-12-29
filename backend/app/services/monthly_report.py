"""
BidBharo — "Month in numbers", on the 1st: what a company did here in the month before and what still waits. One email
per person covering every company they own or manage, one in-app notification per company. A company that did nothing
and waits for no money gets nothing. It is a report, not a tip: it follows the "Reports" choice in Settings.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.models import CreditLedgerEntry, EmailLog, Notification, Tenant, Tender, User
from app.services import emd_recovery
from app.services.credits import STAGE_CREDIT_COSTS
from app.services.desk import deadlines
from app.services.memberships import MANAGERS, people_by_company, role_in
from app.services.messages.once import NOT_SENT
from app.services.scheduler import IST, today_ist

logger = structlog.get_logger(__name__)

TEMPLATE = "monthly_roi"


def _utc(day: date) -> datetime:
    """Midnight in India, as the database keeps it."""
    return datetime.combine(day, datetime.min.time(), IST).astimezone(timezone.utc).replace(tzinfo=None)


def _n(count: int, one: str, many: str | None = None) -> str:
    return f"{count} {one if count == 1 else many or one + 's'}"


async def numbers(db, ids: list[uuid.UUID], start: date, end: date) -> dict[uuid.UUID, dict[str, Any]]:
    """What each company did from `start` up to `end` (days in India)."""
    since, until = _utc(start), _utc(end)
    out: dict[uuid.UUID, dict[str, Any]] = {t: {} for t in ids}

    async def count(name: str, model, *where, what=None) -> None:
        for tenant_id, n in (await db.execute(select(model.tenant_id, what if what is not None else func.count())
                                              .where(model.tenant_id.in_(ids), *where).group_by(model.tenant_id))).all():
            out[tenant_id][name] = int(n or 0)

    ledger, during = CreditLedgerEntry, (CreditLedgerEntry.created_at >= since, CreditLedgerEntry.created_at < until)
    await count("read", Tender, Tender.created_at >= since, Tender.created_at < until, Tender.status == "ready")
    for name, stage in (("checked", "stage2_eligibility"), ("files", "stage3_compile")):
        given_back = select(ledger.tender_id).where(ledger.operation_type == f"refund_{stage}", ledger.tender_id.is_not(None), *during)
        await count(name, ledger, ledger.operation_type == stage, ledger.credits_delta < 0, ledger.tender_id.notin_(given_back), *during,
                    what=func.count(ledger.tender_id.distinct()))
    await count("submitted", Tender, Tender.submitted_at >= since, Tender.submitted_at < until)
    for stage in ("won", "lost"):
        await count(stage, Tender, Tender.bid_stage == stage, Tender.bid_stage_updated_at >= since, Tender.bid_stage_updated_at < until)
    await count("used", ledger, ledger.operation_type.in_([*STAGE_CREDIT_COSTS, *(f"refund_{s}" for s in STAGE_CREDIT_COSTS)]), *during,
                what=-func.sum(ledger.credits_delta))
    return out


def lines(done: dict[str, Any], closing: int, stuck: dict[str, Any], balance: int) -> list[str]:
    """Nothing when there is nothing to report."""
    get = lambda k: done.get(k, 0)  # noqa: E731
    out = []
    if get("read"):
        out.append(f"{_n(get('read'), 'tender')} read")
    if get("checked"):
        out.append(f"{_n(get('checked'), 'eligibility check')} made")
    if get("files"):
        out.append(f"{_n(get('files'), 'bid file')} made")
    if get("submitted"):
        out.append(f"{_n(get('submitted'), 'bid')} submitted")
    if get("won") or get("lost"):
        out.append(f"Results: {get('won')} won, {get('lost')} lost")
    if stuck["count"]:
        out.append(f"₹{emd_recovery.inr_digits(stuck['total_inr'])} of EMD and guarantees still to come back ({_n(stuck['count'], 'item')})")
    if not out:
        return []
    if closing:
        out.append(f"{_n(closing, 'tender')} of yours {'closes' if closing == 1 else 'close'} in the next 30 days")
    out.append(f"{max(0, get('used'))} credits used, {balance} left")
    return out


async def run_monthly_report(payload: dict[str, Any] | None = None, ctx=None) -> dict[str, int]:
    """For the month before payload["date"]; safe to run again."""
    from app.services.email_service import HELD, get_email_service
    from app.services.jobs import _session

    today = date.fromisoformat(payload["date"]) if payload and payload.get("date") else today_ist()
    end = today.replace(day=1)
    start = (end - timedelta(days=1)).replace(day=1)
    month, title = f"{start:%Y-%m}", f"{start:%B %Y} in numbers"

    async with _session() as db:
        tenants = {t: (name, int(balance or 0)) for t, name, balance in (await db.execute(
            select(Tenant.id, Tenant.name, Tenant.credit_balance).where(
                Tenant.is_active.is_(True), select(Tender.id).where(Tender.tenant_id == Tenant.id).exists()))).all()}
        if not tenants:
            return {"companies": 0, "emails": 0}
        ids = list(tenants)
        done, due, stuck = await numbers(db, ids, start, end), await deadlines(db, ids, 30), await emd_recovery.stuck_by_company(db, ids)
        said = {t: rows for t in ids if (rows := lines(done[t], len(due.get(t, [])), stuck[t], tenants[t][1]))}
        for tenant_id, rows in said.items():
            await db.execute(pg_insert(Notification).values(
                id=uuid.uuid4(), tenant_id=tenant_id, user_id=None, kind="monthly_report", title=title, body=". ".join(rows) + ".",
                link="/tenders", dedupe_key=f"monthly:{month}", emailed_at=datetime.now(timezone.utc),  # has its own email
            ).on_conflict_do_nothing(constraint="uq_notifications_tenant_dedupe"))
        await db.commit()

        sections: dict[uuid.UUID, tuple[User, list[dict[str, Any]]]] = {}
        for tenant_id, people in (await people_by_company(db, said)).items():
            for u in people:
                if u.weekly_summary_opt_in and u.email_verified and await role_in(db, u.id, tenant_id) in MANAGERS:
                    sections.setdefault(u.id, (u, []))[1].append({"company": tenants[tenant_id][0], "lines": said[tenant_id]})
        told = set((await db.execute(select(EmailLog.related_id).where(
            EmailLog.template_type == TEMPLATE, EmailLog.related_id.like(f"monthly:{month}:%"), EmailLog.status.notin_(NOT_SENT)))).scalars())

    emails = 0
    for user, companies in sections.values():
        related_id = f"monthly:{month}:{user.id}"
        if related_id in told:
            continue
        res = await get_email_service().send_monthly_report(user.email, title, companies, related_id=related_id)
        emails += bool(res.get("success")) and res.get("status") not in HELD
    logger.info("monthly_report_done", companies=len(said), emails=emails)
    return {"companies": len(said), "emails": emails}
