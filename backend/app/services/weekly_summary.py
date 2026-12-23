"""
BidBharo — Monday summary for the people who run a company: deadlines in the next 14 days, EMD still not back, and
papers that expire within 30 days. One email per person covering every company they own or manage, one in-app
notification per company. Nothing to say means nothing is sent. The email can be switched off from its own link.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.models import EmailLog, Notification, Tenant, User
from app.services import emd_recovery
from app.services.desk import DEADLINE_DAYS, EXPIRY_DAYS, deadlines, expiring_papers
from app.services.memberships import MANAGERS, people_by_company, role_in
from app.services.scheduler import today_ist

logger = structlog.get_logger(__name__)

TEMPLATE = "weekly_summary"


def _inr(v: float) -> str:
    return "₹" + emd_recovery.inr_digits(v)


def _lines(due: list[dict], papers: list[dict], stuck: dict[str, Any]) -> list[str]:
    out = [f"{t['title'][:120]} closes on {today_ist() + timedelta(days=t['days_left']):%d %b}" for t in due[:5]]
    if len(due) > 5:
        out.append(f"{len(due) - 5} more tenders close within {DEADLINE_DAYS} days")
    if stuck["count"]:
        late = f", {stuck['overdue_count']} past the due date" if stuck["overdue_count"] else ""
        out.append(f"{_inr(stuck['total_inr'])} of EMD and guarantees not back yet ({stuck['count']} item{'s' if stuck['count'] != 1 else ''}{late})")
    for p in papers[:5]:
        verb = "expired on" if p["days_left"] < 0 else "expires on"
        out.append(f"{p['name'][:120]} {verb} {date.fromisoformat(p['expires_on']):%d %b %Y}")
    if len(papers) > 5:
        out.append(f"{len(papers) - 5} more papers need renewal")
    return out


async def run_weekly_summary(payload: dict[str, Any] | None = None, ctx=None) -> dict[str, int]:
    """Runs on Mondays (India time); safe to run again the same week."""
    from app.services.email_service import get_email_service
    from app.services.jobs import _session

    today = date.fromisoformat(payload["date"]) if payload and payload.get("date") else today_ist()
    if today.weekday() != 0:
        return {"companies": 0, "emails": 0}
    week = today.isoformat()

    async with _session() as db:
        names = dict((await db.execute(select(Tenant.id, Tenant.name).where(
            Tenant.is_active.is_(True),
            select(User.id).where(User.tenant_id == Tenant.id, User.is_anonymous.is_(False)).exists()
            | Tenant.allowance_tenant_id.is_not(None)))).all())
        ids = list(names)
        if not ids:
            return {"companies": 0, "emails": 0}
        due = await deadlines(db, ids, DEADLINE_DAYS)
        papers = await expiring_papers(db, ids, EXPIRY_DAYS)
        stuck = await emd_recovery.stuck_by_company(db, ids)
        lines = {t: rows for t in ids if (rows := _lines(due[t], papers[t], stuck[t]))}
        for tenant_id, rows in lines.items():
            await db.execute(pg_insert(Notification).values(
                id=uuid.uuid4(), tenant_id=tenant_id, user_id=None, kind="weekly_summary", title="Your week ahead",
                body=". ".join(rows) + ".", link="/today", dedupe_key=f"weekly:{week}",
                emailed_at=datetime.now(timezone.utc),  # has its own email; keep it out of the reminder digest
            ).on_conflict_do_nothing(constraint="uq_notifications_tenant_dedupe"))
        await db.commit()

        sections: dict[uuid.UUID, tuple[User, list[dict[str, Any]]]] = {}
        for tenant_id, people in (await people_by_company(db, lines)).items():
            for u in people:
                if u.weekly_summary_opt_in and u.email_verified and await role_in(db, u.id, tenant_id) in MANAGERS:
                    sections.setdefault(u.id, (u, []))[1].append({"company": names[tenant_id], "lines": lines[tenant_id]})
        done = set((await db.execute(select(EmailLog.related_id).where(
            EmailLog.template_type == TEMPLATE, EmailLog.related_id.like(f"weekly:{week}:%"),
            EmailLog.status.in_(("sent", "dev_fallback"))))).scalars())

    emails = 0
    for user, companies in sections.values():
        related_id = f"weekly:{week}:{user.id}"
        if related_id in done:
            continue
        res = await get_email_service().send_weekly_summary(user.email, companies, related_id=related_id)
        emails += bool(res.get("success"))
    logger.info("weekly_summary_done", companies=len(lines), emails=emails)
    return {"companies": len(lines), "emails": emails}
