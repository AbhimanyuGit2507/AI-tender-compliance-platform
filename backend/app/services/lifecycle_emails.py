"""
BidBharo — Automated Lifecycle & Growth Email Drip Engine (daily 09:00 IST scheduler job).

All drips are strictly idempotent using `email_logs` (template_type + related_id):
  1. Day-1 Activation: registered 1-3d ago, 0 tenders uploaded
  2. Day-3 Vault Completion: registered 3-7d ago, <3 company docs/facts
  3. Day-7 Unused Welcome Credits: registered 7-14d ago, no paid orders, balance >= 25
  4. Abandoned Checkout Recovery: PaymentOrder stuck in `created` > 1h (and < 7d), no later paid order
  5. Monthly Tender ROI Digest: runs on the 1st of each IST month for active tenants
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import func, select

from app.core.config import get_settings
from app.models import (
    BlogPost,
    CompanyDocument,
    CompanyFact,
    EmailLog,
    PaymentOrder,
    Tenant,
    Tender,
    User,
)
from app.services.email_service import get_email_service
from app.services.scheduler import now_ist

logger = structlog.get_logger(__name__)


async def _already_sent(db, template_type: str, related_id: str) -> bool:
    row = (
        await db.execute(
            select(EmailLog.id).where(
                EmailLog.template_type == template_type,
                EmailLog.related_id == related_id,
            ).limit(1)
        )
    ).first()
    return row is not None


async def run_lifecycle_emails(payload: dict[str, Any] | None = None, ctx=None) -> dict[str, int]:
    from app.services.jobs import _session

    now = datetime.utcnow()
    local_today = now_ist().date()
    base = get_settings().public_app_url.rstrip("/")
    email_svc = get_email_service()
    counts = {"day1": 0, "day3": 0, "day7": 0, "abandoned": 0, "monthly_roi": 0}

    async with _session() as db:
        users = (
            await db.execute(
                select(User, Tenant)
                .join(Tenant, Tenant.id == User.tenant_id)
                .where(
                    User.email.is_not(None),
                    User.is_anonymous.is_(False),
                    User.email_verified.is_(True),
                    User.marketing_opt_in.is_(True),
                )
            )
        ).all()

        # Pre-aggregate counts to avoid N+1
        tender_counts = dict(
            (await db.execute(select(Tender.tenant_id, func.count(Tender.id)).group_by(Tender.tenant_id))).all()
        )
        doc_counts = dict(
            (await db.execute(select(CompanyDocument.tenant_id, func.count(CompanyDocument.id)).group_by(CompanyDocument.tenant_id))).all()
        )
        fact_counts = dict(
            (await db.execute(select(CompanyFact.tenant_id, func.count(CompanyFact.id)).group_by(CompanyFact.tenant_id))).all()
        )
        paid_tenants = set(
            (await db.execute(select(PaymentOrder.tenant_id).where(PaymentOrder.status == "paid").distinct())).scalars().all()
        )

        for user, tenant in users:
            if not user.created_at:
                continue
            age_days = (now - user.created_at).days
            t_count = int(tender_counts.get(tenant.id, 0))
            vault_items = int(doc_counts.get(tenant.id, 0)) + int(fact_counts.get(tenant.id, 0))
            name = user.display_name or tenant.name or "there"

            # 1. Day-1 Activation (0 tenders uploaded)
            if 1 <= age_days <= 3 and t_count == 0:
                rel = f"day1:{user.id}"
                if not await _already_sent(db, "lifecycle_day1", rel):
                    res = await email_svc.send_lifecycle_email(
                        to_email=user.email,
                        template_type="lifecycle_day1",
                        subject="Upload your first tender PDF in 60 seconds",
                        heading=f"Ready to test BidBharo, {name}?",
                        paragraphs=[
                            "You have not uploaded a tender yet. Drop any CPWD, NHAI, GeM, or Railways PDF to get a structured Tender Summary — value, EMD, deadline, and key clauses.",
                            "Your daily screening pass covers your first summary free.",
                        ],
                        cta_label="Upload Your First Tender",
                        cta_url=f"{base}/workspace",
                        tenant_id=tenant.id,
                        related_id=rel,
                    )
                    if res.get("success"):
                        counts["day1"] += 1

            # 2. Day-3 Vault Completion (<3 docs/facts)
            if 3 <= age_days <= 7 and vault_items < 3:
                rel = f"day3:{user.id}"
                if not await _already_sent(db, "lifecycle_day3", rel):
                    res = await email_svc.send_lifecycle_email(
                        to_email=user.email,
                        template_type="lifecycle_day3",
                        subject="Complete your Company Vault for accurate eligibility checks",
                        heading="Unlock AI eligibility checks with your real numbers",
                        paragraphs=[
                            "Adding your PAN, GST Certificate, MSME/Udyam status, and 3-year turnover lets BidBharo check every tender against your actual eligibility.",
                            "Upload your Company Letterhead once and every generated bid declaration uses it automatically.",
                        ],
                        cta_label="Complete Company Vault",
                        cta_url=f"{base}/company/documents",
                        tenant_id=tenant.id,
                        related_id=rel,
                    )
                    if res.get("success"):
                        counts["day3"] += 1

            # 3. Day-7 Unused Welcome Credits
            if 7 <= age_days <= 14 and tenant.id not in paid_tenants and int(tenant.credit_balance or 0) >= 25 and t_count == 0:
                rel = f"day7:{user.id}"
                if not await _already_sent(db, "lifecycle_day7", rel):
                    res = await email_svc.send_lifecycle_email(
                        to_email=user.email,
                        template_type="lifecycle_day7",
                        subject=f"Your {int(tenant.credit_balance)} free BidBharo credits are waiting",
                        heading=f"You still have {int(tenant.credit_balance)} credits ready to use",
                        paragraphs=[
                            "Browse live government tenders on Explore and run your first AI summary and eligibility check without paying anything extra.",
                        ],
                        cta_label="Explore Live Tenders",
                        cta_url=f"{base}/explore",
                        tenant_id=tenant.id,
                        related_id=rel,
                    )
                    if res.get("success"):
                        counts["day7"] += 1

        # 4. Abandoned Checkout Recovery (>1h stuck in 'created', <7d old)
        abandoned_orders = (
            await db.execute(
                select(PaymentOrder, User)
                .join(User, User.id == PaymentOrder.user_id)
                .where(
                    PaymentOrder.status == "created",
                    PaymentOrder.created_at <= now - timedelta(hours=1),
                    PaymentOrder.created_at >= now - timedelta(days=7),
                    User.email.is_not(None),
                    User.is_anonymous.is_(False),
                )
                .order_by(PaymentOrder.created_at.desc())
            )
        ).all()
        seen_abandoned_tenants: set = set()
        for order, user in abandoned_orders:
            if order.tenant_id in seen_abandoned_tenants:
                continue
            seen_abandoned_tenants.add(order.tenant_id)
            newer_paid = (
                await db.execute(
                    select(PaymentOrder.id).where(
                        PaymentOrder.tenant_id == order.tenant_id,
                        PaymentOrder.status == "paid",
                        PaymentOrder.created_at >= order.created_at,
                    ).limit(1)
                )
            ).first()
            if newer_paid:
                continue
            rel = f"abandoned:{order.order_id}"
            if await _already_sent(db, "abandoned_checkout", rel):
                continue
            res = await email_svc.send_lifecycle_email(
                to_email=user.email,
                template_type="abandoned_checkout",
                subject=f"Finish your {order.plan_name} checkout on BidBharo",
                heading="Your credit pack is ready when you are",
                paragraphs=[
                    f"It looks like your payment for {order.plan_name} (₹{order.amount_inr}) did not complete.",
                    "Credits stay valid for 12 months and unlock full eligibility checks and letterhead bid packages.",
                ],
                cta_label="Complete Checkout",
                cta_url=f"{base}/billing",
                tenant_id=order.tenant_id,
                related_id=rel,
            )
            if res.get("success"):
                counts["abandoned"] += 1

        # 5. Monthly ROI Digest (1st of month IST)
        if local_today.day == 1 or (payload and payload.get("force_monthly")):
            month_key = local_today.strftime("%Y-%m")
            month_start = now - timedelta(days=30)
            recent_posts = (
                await db.execute(
                    select(BlogPost.title, BlogPost.slug)
                    .where(BlogPost.status == "published")
                    .order_by(BlogPost.published_at.desc().nullslast())
                    .limit(3)
                )
            ).all()
            blog_lines = [f"Read: {p.title} ({base}/blog/{p.slug})" for p in recent_posts]
            monthly_counts = dict(
                (
                    await db.execute(
                        select(Tender.tenant_id, func.count(Tender.id))
                        .where(Tender.created_at >= month_start)
                        .group_by(Tender.tenant_id)
                    )
                ).all()
            )
            for user, tenant in users:
                analyzed = int(monthly_counts.get(tenant.id, 0))
                if analyzed == 0 and int(tender_counts.get(tenant.id, 0)) == 0:
                    continue
                rel = f"roi:{month_key}:{user.id}"
                if await _already_sent(db, "monthly_roi", rel):
                    continue
                hours_saved = max(1, analyzed * 4)
                paras = [
                    f"Last month on BidBharo: {analyzed} tender(s) analyzed (estimated ~{hours_saved} hours saved vs manual review).",
                    f"Current credit balance: {int(tenant.credit_balance or 0)} credits.",
                ]
                if blog_lines:
                    paras.append("Latest guides: " + " | ".join(blog_lines))
                res = await email_svc.send_lifecycle_email(
                    to_email=user.email,
                    template_type="monthly_roi",
                    subject=f"Your monthly BidBharo summary: {analyzed} tenders analyzed",
                    heading=f"Your {month_key} Tender Activity Summary",
                    paragraphs=paras,
                    cta_label="Open Pipeline",
                    cta_url=f"{base}/dashboard",
                    tenant_id=tenant.id,
                    related_id=rel,
                )
                if res.get("success"):
                    counts["monthly_roi"] += 1

    logger.info("lifecycle_emails_done", **counts)
    return counts

