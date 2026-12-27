"""
BidBharo — Automatic tips: one job a day (Admin > Messages sets the hour), for people who said yes to tips and offers.

Each person gets at most one a day, the most useful one that fits them now (ORDER), and no more in a week than the
admin allows, campaigns included. A tip goes out once for its occasion: `email_logs` (template_type + related_id)
remembers it. The words are in services/messages/catalog.py and can be edited in the admin panel.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import func, select

from app.core.deadlines import closing_text, now_india, still_open
from app.models import (
    BlogPost,
    CompanyDocument,
    CompanyFact,
    CreditLedgerEntry,
    EmailLog,
    PaymentOrder,
    SavedSearch,
    Tenant,
    Tender,
    User,
)
from app.services import credits as credits_svc
from app.services import open_orders
from app.services.email_service import HELD, get_email_service
from app.services.messages import limits, links
from app.services.messages.control import fill, get_control, is_on, text_of
from app.services.messages.once import locks
from app.services.messages.prefs import wants_email
from app.services.scheduler import now_ist

logger = structlog.get_logger(__name__)

# The nearest to a bid first: someone whose tender closes this week needs that, not a tip about alerts.
ORDER = ("read_no_check", "abandoned_checkout", "lifecycle_day1", "no_alert", "lifecycle_day3", "lifecycle_day7", "win_back", "monthly_roi")
COUNT_NAMES = {"lifecycle_day1": "day1", "lifecycle_day3": "day3", "lifecycle_day7": "day7", "abandoned_checkout": "abandoned"}
CHECKOUT_AFTER = timedelta(hours=24)         # a nudge within the hour lowered sales in a field test; a day later raised them
CHECKOUT_AFTER_URGENT = timedelta(hours=2)   # when one of their tenders closes within two days
AWAY_DAYS = 30


async def _candidates(db, users: list[tuple[User, Tenant]], now: datetime, first_of_month: bool) -> dict[uuid.UUID, list[tuple[str, str, dict[str, Any]]]]:
    """user id -> [(message, occasion, values for the words)] in the order of ORDER."""
    async def counts(model, *where) -> dict:
        return dict((await db.execute(select(model.tenant_id, func.count(model.id)).where(*where).group_by(model.tenant_id))).all())

    tenders, docs, facts = await counts(Tender), await counts(CompanyDocument), await counts(CompanyFact)
    alerts = await counts(SavedSearch)
    month_tenders = await counts(Tender, Tender.created_at >= now - timedelta(days=30)) if first_of_month else {}
    paid = set((await db.execute(select(PaymentOrder.tenant_id).where(PaymentOrder.status == "paid").distinct())).scalars())
    out: dict[uuid.UUID, list[tuple[str, str, dict[str, Any]]]] = defaultdict(list)

    # Read a day or more ago, still open for two days or more, eligibility not checked.
    waiting: dict[uuid.UUID, Tender] = {}
    rows = (await db.execute(select(Tender).where(
        Tender.bid_stage.in_(("new", "reviewing")), Tender.status == "ready", still_open(Tender.closing_at),
        Tender.closing_at >= now_india() + timedelta(days=2), Tender.created_at <= now - timedelta(hours=20),
        Tender.created_at >= now - timedelta(days=14)).order_by(Tender.closing_at))).scalars().all()
    by_tenant: dict[uuid.UUID, list[Tender]] = defaultdict(list)
    for t in rows:
        by_tenant[t.tenant_id].append(t)
    for tenant_id, ts in by_tenant.items():
        stages = await credits_svc.unlocked_stages(db, tenant_id, [t.id for t in ts])
        waiting |= {tenant_id: t for t in ts[:1] if "read" in stages[t.id] and "eligibility" not in stages[t.id]}

    closing_soon = set((await db.execute(select(Tender.tenant_id).where(
        Tender.bid_stage.in_(("new", "reviewing", "preparing")), still_open(Tender.closing_at),
        Tender.closing_at <= now_india() + timedelta(days=2)))).scalars())
    orders: dict[uuid.UUID, PaymentOrder] = {}
    last_paid = dict((await db.execute(select(PaymentOrder.tenant_id, func.max(PaymentOrder.created_at))
                                       .where(PaymentOrder.status == "paid").group_by(PaymentOrder.tenant_id))).all())
    for o in (await db.execute(select(PaymentOrder).where(
            PaymentOrder.status == "created", PaymentOrder.payment_id.is_(None), PaymentOrder.created_at >= now - timedelta(days=7))
            .order_by(PaymentOrder.created_at))).scalars():
        wait = CHECKOUT_AFTER_URGENT if o.tenant_id in closing_soon else CHECKOUT_AFTER
        if o.created_at <= now - wait and not (last_paid.get(o.tenant_id) and last_paid[o.tenant_id] >= o.created_at):
            orders[o.user_id] = o  # the latest one

    guides = ""
    if first_of_month:
        posts = (await db.execute(select(BlogPost.title, BlogPost.slug).where(BlogPost.status == "published")
                                  .order_by(BlogPost.published_at.desc().nullslast()).limit(3))).all()
        guides = "\n".join(f"Read: {p.title} ({links.url('/blog/' + p.slug)})" for p in posts)
    month = now_ist(now).strftime("%Y-%m")
    spent_ever = set((await db.execute(select(CreditLedgerEntry.tenant_id).where(CreditLedgerEntry.credits_delta < 0).distinct())).scalars())

    for user, tenant in users:
        age = (now - user.created_at).days if user.created_at else 0
        name = user.display_name or tenant.name or "there"
        balance = int(tenant.credit_balance or 0)
        mine = out[user.id]
        if t := waiting.get(tenant.id):
            mine.append(("read_no_check", f"check:{t.id}:{user.id}", {
                "tender": t.title[:90], "closing": closing_text(t.closing_at), "credits": balance, "tender_id": t.id}))
        if o := orders.get(user.id):
            mine.append(("abandoned_checkout", f"abandoned:{o.order_id}", {"plan": o.plan_name, "amount": f"{float(o.amount_inr):,.0f}"}))
        if 1 <= age <= 3 and not tenders.get(tenant.id):
            mine.append(("lifecycle_day1", f"day1:{user.id}", {"name": name}))
        if 2 <= age <= 10 and not alerts.get(tenant.id):
            mine.append(("no_alert", f"no-alert:{user.id}", {"name": name, "suggestion": await _suggestion(db, tenant.id)}))
        done = int(docs.get(tenant.id, 0)) + int(facts.get(tenant.id, 0))
        if 3 <= age <= 7 and done < 3:
            mine.append(("lifecycle_day3", f"day3:{user.id}", {"name": name, "done": done}))
        if 7 <= age <= 14 and tenant.id not in paid and balance >= 25 and tenant.id not in spent_ever:
            mine.append(("lifecycle_day7", f"day7:{user.id}", {"name": name, "credits": balance}))
        if user.last_seen_at and now - user.last_seen_at >= timedelta(days=AWAY_DAYS):
            mine.append(("win_back", f"away:{user.last_seen_at:%Y%m%d}:{user.id}", {
                "name": name, "alerts": "Your tender alerts are still running." if alerts.get(tenant.id)
                else "One alert is enough to know when a tender for your kind of work comes out."}))
        if first_of_month and tenders.get(tenant.id):
            mine.append(("monthly_roi", f"roi:{month}:{user.id}", {
                "read": int(month_tenders.get(tenant.id, 0)), "credits": balance, "guides": guides}))
        mine.sort(key=lambda c: ORDER.index(c[0]))
    return out


async def _suggestion(db, tenant_id) -> str:
    from app.services.alert_ideas import ideas
    first = next(iter(await ideas(db, tenant_id)), None)
    return f"From your papers we would start with: {first['name']}." if first else ""


async def run_lifecycle_emails(payload: dict[str, Any] | None = None, ctx=None) -> dict[str, int]:
    from app.services.jobs import _session

    now = datetime.utcnow()
    first_of_month = now_ist().day == 1 or bool(payload and payload.get("force_monthly"))
    counts = {COUNT_NAMES.get(k, k): 0 for k in ORDER}
    control = await get_control()
    # From the scheduler the job can start late (server asleep); outside the hours it waits for tomorrow.
    if control.marketing_paused or (payload and payload.get("date") and not limits.in_hours(control)):
        logger.info("lifecycle_skipped", paused=control.marketing_paused)
        return counts
    email_svc = get_email_service()
    await open_orders.settle_open_orders()  # nobody who paid is told that their checkout was left open

    async with _session() as db, locks() as held:
        users = [(u, t) for u, t in (await db.execute(
            select(User, Tenant).join(Tenant, Tenant.id == User.tenant_id).where(
                User.email.is_not(None), User.is_anonymous.is_(False), User.email_verified.is_(True), Tenant.is_active.is_(True)))).all() if wants_email(u, "tips")]
        emails = [u.email.strip().lower() for u, _ in users]
        recent = await limits.recent_marketing(db, emails, [])
        due = await _candidates(db, users, now, first_of_month)
        off = {k for k in ORDER if not await is_on(k, "email", db)}
        keys = {rel for cs in due.values() for _, rel, _ in cs}
        sent = set((await db.execute(select(EmailLog.template_type, EmailLog.related_id).where(
            EmailLog.related_id.in_(keys)))).tuples()) if keys else set()
        words = {k: await text_of(k, db) for k in ORDER}

        for (user, tenant), email in zip(users, emails):
            if not limits.room(recent.get(email), control):
                continue
            pick = next(((k, rel, v) for k, rel, v in due[user.id] if k not in off and (k, rel) not in sent), None)
            if pick is None:
                continue
            key, rel, values = pick
            # A campaign may be writing to this person right now, or have done so since the list was read.
            if not await held.take(limits.lock_key(email)) or not limits.room(
                    (await limits.recent_marketing(db, [email], [])).get(email), control):
                continue
            if limits.held_back(email, control.holdout_pct):
                db.add(EmailLog(id=uuid.uuid4(), tenant_id=tenant.id, recipient_email=email, subject=words[key]["subject"][:255],
                                template_type=key, status="held_out", related_id=rel))
                await db.commit()
                continue
            w = words[key]
            res = await email_svc.send_lifecycle_email(
                to_email=user.email, template_type=key, subject=fill(w["subject"], values), heading=fill(w["heading"], values),
                paragraphs=[p for p in fill(w["body"], values).splitlines() if p.strip()], cta_label=w["button"],
                cta_url=links.url(fill(w["path"], values)), tenant_id=tenant.id, related_id=rel)
            if res.get("success") and res.get("status") not in HELD:
                counts[COUNT_NAMES.get(key, key)] += 1
    logger.info("lifecycle_emails_done", **counts)
    return counts
