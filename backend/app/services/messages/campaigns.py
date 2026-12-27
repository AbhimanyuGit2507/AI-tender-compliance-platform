"""
Campaigns: one email or WhatsApp message to a group, now or at a set time, sent by a background job.

The people are fixed when it starts (campaign_members), so a restart continues where it stopped. One run at a time sends
a campaign, and each person is marked "sending" before the message goes out, so nobody gets it twice. It sends only
inside the hours for tips and offers and within each person's weekly limit; who has no room today is tried again for
three days. Part of the group can be kept back to see whether the campaign changed anything.

  scheduled -> sending -> sent | partial          cancelled: stopped by an admin
                       -> stopped                 ten failures in a row (for example the daily email limit): can go on

  a person: waiting -> sending -> sent | failed | skipped (said no) | unknown (the server stopped while sending: never
            sent again); late (no room for three days); held_out. "Go on" tries the failed and the late again.
"""
from __future__ import annotations

import hashlib
import time
import uuid
from datetime import datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.models import CampaignMember, EmailCampaign, EmailLog, Job, PaymentOrder, User, WhatsAppLog
from app.services.messages import consent, limits, links
from app.services.messages.control import get_control, is_on
from app.services.messages.once import NOT_SENT, locks, was_mailed
from app.services.messages.prefs import wants_email, wants_whatsapp
from app.services.messages.segments import people

logger = structlog.get_logger(__name__)

KIND = "campaign_run"
FAILURES_IN_A_ROW = 10
TRY_FOR = timedelta(days=3)
RUN_SECONDS = 120  # then it queues itself again, so reading tenders never waits long behind a campaign
BUY_WITHIN = timedelta(days=7)


def log_id(campaign_id, address: str) -> str:
    return f"campaign:{campaign_id}:{hashlib.sha256(address.encode()).hexdigest()[:24]}"


async def start_due(db, now: datetime | None = None) -> None:
    """Called every minute: one job an hour for each campaign that is due or not finished. Does NOT commit."""
    rows = (await db.execute(select(EmailCampaign.id, EmailCampaign.status, EmailCampaign.channel).where(
        EmailCampaign.status.in_(("scheduled", "sending")), EmailCampaign.scheduled_at <= datetime.utcnow()))).all()
    if not rows:
        return
    control = await get_control()
    if control.marketing_paused or not limits.in_hours(control):
        return
    for cid, status, channel in rows:
        if status == "scheduled" and not await is_on("broadcast", channel):
            continue  # it starts when campaigns are switched on again; its three days have not begun
        await _queue(db, cid, f"{cid}:{datetime.utcnow():%Y%m%d%H}")


async def _queue(db, campaign_id, key: str) -> None:
    await db.execute(pg_insert(Job).values(
        id=uuid.uuid4(), kind=KIND, payload={"id": str(campaign_id)}, dedupe_key=key, status="queued", attempts=0, max_attempts=2,
    ).on_conflict_do_nothing(constraint="uq_jobs_kind_dedupe"))


async def run_campaign(payload: dict[str, Any], ctx=None) -> dict[str, int]:
    """{"sent", "failed"}, and "busy": 1 when another run is sending this campaign now."""
    async with locks() as held:
        if not await held.take(f"campaign:{payload['id']}"):
            logger.info("campaign_already_running", campaign_id=payload["id"])
            return {"sent": 0, "failed": 0, "busy": 1}
        done, more = await _run(payload, held)
    if more:  # queued once the lock is free, or the next run could find it still taken
        from app.services.jobs import _session
        async with _session() as db:
            await _queue(db, payload["id"], f"{payload['id']}:part:{uuid.uuid4().hex[:8]}")
            await db.commit()
    return done


async def _run(payload: dict[str, Any], held) -> tuple[dict[str, int], bool]:
    """(what went out, is there time needed for more)."""
    from app.services.email_service import HELD, get_email_service
    from app.services.jobs import _session
    from app.services.whatsapp_service import get_whatsapp_service

    done = {"sent": 0, "failed": 0}
    async with _session() as db:
        c = await db.get(EmailCampaign, uuid.UUID(payload["id"]))
        if c is None or c.status not in ("scheduled", "sending"):
            return done, False
        control = await get_control()
        if c.status == "scheduled":
            if control.marketing_paused or not limits.in_hours(control) or not await is_on("broadcast", c.channel):
                return done, False
            for p in await people(db, c.segment, c.channel, c.audience):
                kept = limits.held_back(p.address, c.holdout_pct, str(c.id))
                await db.execute(pg_insert(CampaignMember).values(
                    campaign_id=c.id, address=p.address, user_id=p.user_id, tenant_id=p.tenant_id,
                    status="held_out" if kept else "waiting", sent_at=datetime.utcnow() if kept else None).on_conflict_do_nothing())
            # The three days for people without room run from the real start, not from a time we slept through.
            c.status, c.scheduled_at = "sending", datetime.utcnow()
            c.total_recipients = (await db.execute(select(func.count()).select_from(CampaignMember).where(
                CampaignMember.campaign_id == c.id, CampaignMember.status != "held_out"))).scalar_one()
            await db.commit()

        await _settle_interrupted(db, c)
        waiting = (await db.execute(select(CampaignMember).where(
            CampaignMember.campaign_id == c.id, CampaignMember.status == "waiting").order_by(CampaignMember.address))).scalars().all()
        addresses = [m.address for m in waiting]
        recent = await limits.recent_marketing(db, *((addresses, []) if c.channel == "email" else ([], addresses)))
        in_a_row, stop, more, last_error, started = 0, False, False, None, time.monotonic()
        for m in waiting:
            # Stopping, pausing and saying no all work in the middle of a campaign.
            if time.monotonic() - started > payload.get("seconds", RUN_SECONDS):
                more = True
                break
            await db.refresh(c, ["status"])
            control = await get_control()
            if c.status != "sending" or control.marketing_paused or not limits.in_hours(control) or not await is_on("broadcast", c.channel):
                break
            if not limits.room(recent.get(m.address), control):
                continue
            # Someone else's tip or campaign may have gone out since the list was read, or be going out right now.
            if not await held.take(limits.lock_key(m.address)):
                continue
            now_sent = await limits.recent_marketing(db, *(([m.address], []) if c.channel == "email" else ([], [m.address])))
            if not limits.room(now_sent.get(m.address), control):
                continue
            user = await db.get(User, m.user_id, populate_existing=True) if m.user_id else None
            stream = "newsletter" if c.segment == "newsletter" else "tips"
            if m.user_id:
                yes = user is not None and (wants_email(user, stream) if c.channel == "email" else wants_whatsapp(user, "tips"))
            else:
                yes = stream != "newsletter" or m.address in await consent.newsletter_readers(db, m.address)
            if not yes:
                m.status = "skipped"
                await db.commit()
                continue
            claimed = (await db.execute(update(CampaignMember).where(
                CampaignMember.campaign_id == c.id, CampaignMember.address == m.address, CampaignMember.status == "waiting")
                .values(status="sending").returning(CampaignMember.address))).first()
            await db.commit()
            if claimed is None:
                continue
            if c.channel == "email":
                already = await was_mailed(db, "broadcast", log_id(c.id, m.address))
                res = {"success": True} if already else await get_email_service().send_broadcast_email(
                    m.address, c.subject, c.body_markdown, badge=c.badge, related_id=log_id(c.id, m.address),
                    cta_label=c.cta_label, cta_path=c.cta_path, tenant_id=m.tenant_id)
            else:
                name = (user.display_name if user else None) or "there"
                res = await get_whatsapp_service().send_template(
                    m.address, "offer_update", [name[:60], " ".join(c.body_markdown.split())[:600], links.url(c.cta_path or "/today")],
                    language=getattr(user, "preferred_language", "en") or "en", tenant_id=m.tenant_id, user_id=m.user_id,
                    related_id=log_id(c.id, m.address))
            ok = bool(res.get("success"))
            m.status = ("skipped" if res.get("status") in HELD else "sent") if ok else "failed"
            m.sent_at = datetime.utcnow() if ok else None
            done["sent" if ok else "failed"] += 1
            in_a_row, last_error = (0, last_error) if ok else (in_a_row + 1, str(res.get("error") or res.get("status"))[:200])
            await db.commit()
            if in_a_row >= FAILURES_IN_A_ROW:
                stop = True
                break
        await _close(db, c, stop)
        if stop:
            logger.error("campaign_stopped", campaign_id=str(c.id), error=last_error)
    logger.info("campaign_run_done", campaign_id=payload["id"], **done)
    return done, more


async def _settle_interrupted(db, c: EmailCampaign) -> None:
    """People a run was sending to when the server stopped. The log says what became of it; without a line we cannot know, so never again."""
    for m in (await db.execute(select(CampaignMember).where(
            CampaignMember.campaign_id == c.id, CampaignMember.status == "sending"))).scalars().all():
        log = EmailLog if c.channel == "email" else WhatsAppLog
        found = (await db.execute(select(log.status, log.created_at).where(log.related_id == log_id(c.id, m.address))
                                  .order_by(log.created_at.desc()).limit(1))).first()
        m.status = "unknown" if found is None else "failed" if found.status in NOT_SENT else "sent"
        m.sent_at = found.created_at if m.status == "sent" else None
    await db.commit()


async def _close(db, c: EmailCampaign, stopped: bool) -> None:
    await db.refresh(c)
    if c.status == "sending":
        old = datetime.utcnow() - (c.scheduled_at or c.created_at) > TRY_FOR
        if old:
            await db.execute(update(CampaignMember).where(CampaignMember.campaign_id == c.id, CampaignMember.status == "waiting")
                             .values(status="late"))
    counts = dict((await db.execute(select(CampaignMember.status, func.count()).where(CampaignMember.campaign_id == c.id)
                                    .group_by(CampaignMember.status))).all())
    c.sent_count, c.failed_count = int(counts.get("sent", 0)), int(counts.get("failed", 0))
    if c.status == "sending":
        if stopped:
            c.status = "stopped"
        elif not counts.get("waiting"):
            c.status = "partial" if c.failed_count or counts.get("late") else "sent"
            c.finished_at = datetime.utcnow()
    await db.commit()


async def go_on(db, c: EmailCampaign, queue: bool = True) -> None:
    """Continue a stopped campaign; the ones that failed or had no room in time are tried again, for three days."""
    await db.execute(update(CampaignMember).where(CampaignMember.campaign_id == c.id, CampaignMember.status.in_(("failed", "late")))
                     .values(status="waiting"))
    c.status, c.finished_at, c.scheduled_at = "sending", None, datetime.utcnow()
    if queue:
        await _queue(db, c.id, f"{c.id}:again:{uuid.uuid4().hex[:8]}")
    await db.commit()


async def results(db, c: EmailCampaign) -> dict[str, Any]:
    """Sent, delivered, opened, clicked, and who bought within 7 days: of those who got it and of those kept back."""
    members = dict((await db.execute(select(CampaignMember.status, func.count()).where(CampaignMember.campaign_id == c.id)
                                     .group_by(CampaignMember.status))).all())
    like = f"campaign:{c.id}:%"
    if c.channel == "email":
        row = (await db.execute(select(func.count(EmailLog.delivered_at), func.count(EmailLog.opened_at), func.count(EmailLog.clicked_at)).where(
            EmailLog.template_type == "broadcast", EmailLog.related_id.like(like)))).one()
    else:
        row = (*(await db.execute(select(func.count(WhatsAppLog.delivered_at), func.count(WhatsAppLog.read_at)).where(
            WhatsAppLog.related_id.like(like)))).one(), None)

    async def buyers(status: str) -> int:
        return (await db.execute(select(func.count(func.distinct(CampaignMember.address))).where(
            CampaignMember.campaign_id == c.id, CampaignMember.status == status,
            select(PaymentOrder.id).where(
                PaymentOrder.tenant_id == CampaignMember.tenant_id, PaymentOrder.status == "paid",
                PaymentOrder.paid_at >= CampaignMember.sent_at,
                PaymentOrder.paid_at <= CampaignMember.sent_at + BUY_WITHIN).exists()))).scalar_one()
    return {"members": members, "delivered": row[0], "opened": row[1], "clicked": row[2],
            "bought": await buyers("sent"), "bought_held_out": await buyers("held_out")}
