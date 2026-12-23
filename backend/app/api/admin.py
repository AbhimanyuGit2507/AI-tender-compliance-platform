"""
BidKaro — Executive Admin Control Center API
Provides 360-degree observability and operational governance:
- Real-time financial, pipeline, and AI unit economics metrics
- Multi-tenant customer directory & CRM with instant credit grants / suspension
- Dynamic database-backed plans & pricing editor
- How often our eligibility verdicts were right, by clause type
- Global multi-tenant audit logs & Brevo transactional delivery logs
Protected by: require_admin_user dependency (admin / superadmin RBAC).
"""
from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import desc, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, require_admin_user
from app.models import (
    AuditLog,
    BlogPost,
    CompanyFact,
    CreditLedgerEntry,
    EmailLog,
    LedgerReconciliationRun,
    NewsletterSubscriber,
    SubscriptionPlan,
    Tenant,
    Tender,
    User,
)
from app.services import credits as credits_svc
from app.services.audit_service import log_audit_event

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/admin", tags=["admin"])


# ── Schemas ──────────────────────────────────────────────────────────

class CreditGrantRequest(BaseModel):
    delta: int = Field(..., ge=-100_000, le=100_000, description="Credits to add (positive) or deduct (negative)")
    reason: str = Field(..., min_length=10, max_length=500, description="Shown on the customer's credit history")
    idempotency_key: str = Field(..., min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")

    @field_validator("delta")
    @classmethod
    def _non_zero(cls, v: int) -> int:
        if v == 0:
            raise ValueError("delta must not be 0")
        return v


class LedgerRepairRequest(BaseModel):
    reason: str = Field(..., min_length=10, max_length=500)
    expected_diff: int


class StatusUpdateRequest(BaseModel):
    is_active: bool
    reason: str | None = None


class PlanTierUpdateRequest(BaseModel):
    plan_tier: str
    reason: str | None = None


class PlanUpsertRequest(BaseModel):
    id: str = Field(..., min_length=2, max_length=32)
    name: str = Field(..., min_length=2, max_length=128)
    badge: str | None = None
    price_inr: float = Field(..., gt=0)
    credits: int = Field(..., ge=1)
    effective_per_tender: str | None = None
    features: list[str] = Field(default_factory=list)
    is_popular: bool = False
    is_active: bool = True
    sort_order: int = 0


# ── 1. Real-Time Executive Metrics & Unit Economics ──────────────────

_REAL_TENANT = """NOT (EXISTS (SELECT 1 FROM users u WHERE u.tenant_id = t.id AND u.is_anonymous)
     AND NOT EXISTS (SELECT 1 FROM users u WHERE u.tenant_id = t.id AND NOT u.is_anonymous))"""


async def platform_metrics(db: AsyncSession, tenant_ids: list[uuid.UUID] | None = None) -> dict[str, Any]:
    """
    Business KPIs from money and ledger facts only. Revenue = paid, non-demo Razorpay orders.
    Stage counts = distinct (tenant, tender) with a debit or daily-free ledger key (refunded debits are re-keyed
    to refunded:, so they drop out). tenant_ids scopes every figure (tests); None = whole platform.
    """
    def scope(col: str) -> str:
        return f" AND {col} = ANY(:ids)" if tenant_ids is not None else ""

    p = {"ids": list(tenant_ids)} if tenant_ids is not None else {}
    since = (datetime.now(timezone.utc) - timedelta(days=30)).replace(tzinfo=None)
    q = lambda sql, **extra: db.execute(text(sql), {**p, **extra})  # noqa: E731

    tenants_total, tenants_active = (await q(
        f"SELECT count(*), count(*) FILTER (WHERE t.is_active) FROM tenants t WHERE {_REAL_TENANT}"
        + scope("t.id"))).one()
    paid = "status = 'paid' AND mode <> 'demo'" + scope("tenant_id")
    orders, revenue, paying = (await q(
        f"SELECT count(*), COALESCE(SUM(amount_inr), 0), count(DISTINCT tenant_id) FROM payment_orders WHERE {paid}"
    )).one()
    revenue_30d = (await q(f"SELECT COALESCE(SUM(amount_inr), 0) FROM payment_orders WHERE {paid} "
                           "AND paid_at >= :since", since=since)).scalar_one()
    stage_rows = (await q(
        "SELECT stage, count(DISTINCT (tenant_id, tender_id)) FROM ("
        " SELECT tenant_id, tender_id, split_part(idempotency_key, ':', 4) AS stage FROM credit_ledger_and_ai_runs"
        " WHERE idempotency_key LIKE 'debit:%' AND tender_id IS NOT NULL" + scope("tenant_id") +
        " UNION ALL SELECT tenant_id, tender_id, 'stage1_screening' FROM credit_ledger_and_ai_runs"
        " WHERE idempotency_key LIKE 'daily-free:%' AND operation_type = 'daily_free_screening'"
        " AND tender_id IS NOT NULL" + scope("tenant_id") + ") x GROUP BY stage")).all()
    by_stage = {credits_svc.STAGE_TO_PRODUCT.get(stage): int(n) for stage, n in stage_rows}
    minted, refunds, debits = (await q(
        "SELECT COALESCE(SUM(credits_delta) FILTER (WHERE credits_delta > 0 AND operation_type NOT LIKE 'refund%'"
        "  AND operation_type NOT IN ('credit_transfer_in', 'payment_reversal_returned')), 0),"
        " COALESCE(SUM(credits_delta) FILTER (WHERE credits_delta > 0 AND operation_type LIKE 'refund%'), 0),"
        " COALESCE(-SUM(credits_delta) FILTER (WHERE credits_delta < 0"  # used on tenders; not moved, expired or refunded
        "  AND operation_type NOT IN ('credit_transfer_out', 'credit_expiry', 'payment_reversal')), 0)"
        " FROM credit_ledger_and_ai_runs WHERE true" + scope("tenant_id"))).one()
    liability = (await q("SELECT COALESCE(SUM(credit_balance), 0) FROM tenants WHERE true" + scope("id"))).scalar_one()
    tenders_total = (await q("SELECT count(*) FROM tenders WHERE true" + scope("tenant_id"))).scalar_one()

    revenue = int(revenue or 0)
    # Additive counts for Overview shortcuts (fail-soft if optional tables aren't migrated yet)
    failed_jobs = 0
    blog_published = 0
    blog_draft = 0
    newsletter_active = 0
    if tenant_ids is None:
        try:
            failed_jobs = int((await q("SELECT count(*) FROM jobs WHERE status = 'failed'")).scalar_one() or 0)
        except Exception:
            failed_jobs = 0
        try:
            blog_published = int((await q("SELECT count(*) FROM blog_posts WHERE status = 'published'")).scalar_one() or 0)
            blog_draft = int((await q("SELECT count(*) FROM blog_posts WHERE status = 'draft'")).scalar_one() or 0)
        except Exception:
            pass
        try:
            newsletter_active = int((await q("SELECT count(*) FROM newsletter_subscribers WHERE is_active = true")).scalar_one() or 0)
        except Exception:
            pass

    return {
        "revenue_inr_incl_gst": revenue,
        "revenue_30d_inr_incl_gst": int(revenue_30d or 0),
        "paid_orders": int(orders or 0),
        "avg_order_value_inr": round(revenue / orders, 2) if orders else 0.0,
        "paying_tenants": int(paying or 0),
        "tenants_total": int(tenants_total or 0),
        "tenants_active": int(tenants_active or 0),
        "tenders_total": int(tenders_total or 0),
        "stage_counts": {k: by_stage.get(k, 0) for k in ("read", "eligibility", "bid_file")},
        "credits_minted": int(minted or 0),
        "credits_burned_net": int(debits or 0) - int(refunds or 0),
        "credits_liability": int(liability or 0),
        "failed_jobs": failed_jobs,
        "blog_published": blog_published,
        "blog_draft": blog_draft,
        "newsletter_active": newsletter_active,
    }


@router.get("/ops")
async def get_admin_ops(
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """Process memory, job queue depth/age and the latest failed jobs (what to look at when something is slow)."""
    from app.services.ops import ops_snapshot
    return await ops_snapshot(db)


@router.get("/metrics")
async def get_admin_metrics(
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """Platform KPIs from paid orders and the credit ledger. AI cost and margin arrive with llm_calls (B6)."""
    return {**await platform_metrics(db), "timestamp": datetime.now(timezone.utc).isoformat()}


# ── 2. Multi-Tenant Customer Directory & CRM ─────────────────────────

@router.get("/tenants")
async def list_admin_tenants(
    q: str = Query("", description="Search company name, email, or gstin"),
    plan: str = Query("", description="Filter by plan tier"),
    status_filter: str = Query("all", description="all | active | suspended"),
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Searchable, paginated directory of all contractor entities on the platform.
    """
    offset = (page - 1) * limit
    stmt = select(Tenant).order_by(desc(Tenant.created_at))

    if plan:
        stmt = stmt.where(Tenant.plan_tier == plan)

    if status_filter == "active":
        stmt = stmt.where(Tenant.is_active == True)
    elif status_filter == "suspended":
        stmt = stmt.where(Tenant.is_active == False)

    if q.strip():
        search_term = f"%{q.strip().lower()}%"
        # Join with users to allow searching by email
        stmt = (
            stmt.outerjoin(User, User.tenant_id == Tenant.id)
            .where(
                or_(
                    func.lower(Tenant.name).like(search_term),
                    func.lower(User.email).like(search_term),
                )
            )
            .distinct()
        )

    # Count total
    count_stmt = select(func.count(func.distinct(Tenant.id))).select_from(stmt.subquery())
    total_res = await db.execute(count_stmt)
    total_count = total_res.scalar() or 0

    # Fetch page
    result = await db.execute(stmt.offset(offset).limit(limit))
    tenants = result.scalars().all()

    # Batch owner lookups and tender counts (eliminates N+1 per tenant row)
    tenant_ids = [t.id for t in tenants]
    owners_by_tenant: dict[uuid.UUID, User] = {}
    tender_counts: dict[uuid.UUID, int] = {}
    if tenant_ids:
        u_res = await db.execute(
            select(User)
            .where(User.tenant_id.in_(tenant_ids))
            .order_by(User.tenant_id, User.created_at)
        )
        for u in u_res.scalars().all():
            if u.tenant_id not in owners_by_tenant:
                owners_by_tenant[u.tenant_id] = u
        tc_res = await db.execute(
            select(Tender.tenant_id, func.count(Tender.id))
            .where(Tender.tenant_id.in_(tenant_ids))
            .group_by(Tender.tenant_id)
        )
        for tid, cnt in tc_res.all():
            tender_counts[tid] = int(cnt or 0)

    items = []
    for t in tenants:
        owner = owners_by_tenant.get(t.id)
        items.append({
            "id": str(t.id),
            "company_name": t.name,
            "plan_tier": t.plan_tier,
            "credit_balance": t.credit_balance,
            "is_active": getattr(t, "is_active", True),
            "suspension_reason": getattr(t, "suspension_reason", None),
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "owner_email": owner.email if owner else None,
            "owner_name": owner.display_name if owner else None,
            "tender_count": tender_counts.get(t.id, 0),
        })

    return {
        "items": items,
        "total": total_count,
        "page": page,
        "limit": limit,
        "total_pages": (total_count + limit - 1) // limit,
    }


@router.get("/tenants/{tenant_id}")
async def get_admin_tenant_dossier(
    tenant_id: uuid.UUID,
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Comprehensive contractor dossier: users, qualification vault facts, tenders, and ledger history.
    """
    t_res = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = t_res.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    # Users
    users_res = await db.execute(select(User).where(User.tenant_id == tenant_id))
    users = users_res.scalars().all()

    # Company Facts (Turnover, Net Worth, GSTIN)
    facts_res = await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == tenant_id))
    facts = facts_res.scalars().all()

    # Tenders
    tenders_res = await db.execute(
        select(Tender).where(Tender.tenant_id == tenant_id).order_by(desc(Tender.created_at)).limit(20)
    )
    tenders = tenders_res.scalars().all()

    # Recent Ledger + full ledger sum for integrity check
    ledger_sum_res = await db.execute(
        select(func.coalesce(func.sum(CreditLedgerEntry.credits_delta), 0))
        .where(CreditLedgerEntry.tenant_id == tenant_id)
    )
    ledger_sum = int(ledger_sum_res.scalar_one() or 0)
    ledger_diff = int(tenant.credit_balance or 0) - ledger_sum

    ledger_res = await db.execute(
        select(CreditLedgerEntry)
        .where(CreditLedgerEntry.tenant_id == tenant_id)
        .order_by(desc(CreditLedgerEntry.created_at))
        .limit(25)
    )
    ledger = ledger_res.scalars().all()

    return {
        "tenant": {
            "id": str(tenant.id),
            "name": tenant.name,
            "plan_tier": tenant.plan_tier,
            "credit_balance": tenant.credit_balance,
            "ledger_sum": ledger_sum,
            "ledger_diff": ledger_diff,
            "credits_owed": await credits_svc.credits_owed(db, tenant.id),
            "is_active": getattr(tenant, "is_active", True),
            "suspension_reason": getattr(tenant, "suspension_reason", None),
            "account_notes": getattr(tenant, "account_notes", None),
            "created_at": tenant.created_at.isoformat() if tenant.created_at else None,
        },
        "users": [
            {
                "id": str(u.id),
                "email": u.email,
                "role": u.role,
                "display_name": u.display_name,
                "email_verified": bool(u.email_verified),
                "is_anonymous": bool(u.is_anonymous),
                "created_at": u.created_at.isoformat() if u.created_at else None,
            }
            for u in users
        ],
        "vault_facts": [
            {
                "id": str(f.id),
                "category": f.fact_category,
                "key": f.fact_key,
                "value": f.raw_value,
                "status": f.verification_status,
            }
            for f in facts
        ],
        "tenders": [
            {
                "id": str(t.id),
                "title": t.title,
                "ref_no": t.reference_no,
                "status": t.status,
                "value_cr": round(float(t.estimated_value_inr) / 10_000_000.0, 2) if t.estimated_value_inr else 0.0,
                "score": t.readiness_score,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in tenders
        ],
        "ledger": [
            {
                "id": str(l.id),
                "operation_type": l.operation_type,
                "delta": l.credits_delta,
                "key": l.idempotency_key,
                "reason": l.reason,
                "model_id": l.model_id,
                "cost_inr": float(l.cost_inr) if l.cost_inr else None,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in ledger
        ],
    }


@router.post("/tenants/{tenant_id}/credits")
async def grant_admin_credits(
    tenant_id: uuid.UUID,
    body: CreditGrantRequest,
    request: Request,
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Add or deduct credits. Over-deduction is rejected (409), never clamped; a replayed idempotency_key returns
    the original result. The audit row is written in the same transaction.
    """
    result = await credits_svc.admin_adjust(db, tenant_id, user.user_id, body.delta, body.reason,
                                            body.idempotency_key)
    if not result.replayed:
        await log_audit_event(
            action="admin.credit_adjustment",
            tenant_id=tenant_id,
            user_id=user.user_id,
            resource_type="tenant",
            resource_id=str(tenant_id),
            details={"requested": body.delta, "applied": body.delta, "old_balance": result.old_balance,
                     "new_balance": result.new_balance, "reason": body.reason,
                     "ledger_id": str(result.ledger_id)},
            request=request,
            db=db,
        )
    await db.commit()
    return {
        "tenant_id": str(tenant_id),
        "old_balance": result.old_balance,
        "new_balance": result.new_balance,
        "ledger_id": str(result.ledger_id),
        "replayed": result.replayed,
    }


@router.post("/tenants/{tenant_id}/ledger-repair")
async def repair_tenant_ledger(
    tenant_id: uuid.UUID,
    body: LedgerRepairRequest,
    request: Request,
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """Post one ledger_repair row so SUM(ledger) equals the wallet. 409 diff_changed if the diff moved."""
    entry = await credits_svc.repair_ledger(db, tenant_id, user.user_id, body.reason, body.expected_diff)
    await log_audit_event(
        action="admin.ledger_repair", tenant_id=tenant_id, user_id=user.user_id, resource_type="credit_ledger",
        resource_id=str(entry.id), details={"credits_delta": entry.credits_delta, "reason": body.reason},
        request=request, db=db,
    )
    await db.commit()
    return {"ledger_id": str(entry.id), "credits_delta": entry.credits_delta}


@router.get("/ledger/reconciliation")
async def get_ledger_reconciliation(
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """The latest finished wallet-vs-ledger reconciliation run."""
    run = (await db.execute(
        select(LedgerReconciliationRun).where(LedgerReconciliationRun.finished_at.is_not(None))
        .order_by(desc(LedgerReconciliationRun.started_at)).limit(1)
    )).scalar_one_or_none()
    if run is None:
        return {"last_run": None}
    return {"last_run": {
        "id": str(run.id),
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat(),
        "tenants_checked": run.tenants_checked,
        "mismatches": run.mismatches,
        "orphan_rows": run.orphan_rows,
        "details": run.details_jsonb,
    }}


@router.post("/ledger/reconciliation/run", status_code=status.HTTP_202_ACCEPTED)
async def run_ledger_reconciliation(
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """Queue a reconciliation run now (report only)."""
    from app.services import jobs as jobs_svc
    from app.services.ledger_reconcile import KIND_LEDGER_RECONCILE

    job_id = await jobs_svc.enqueue(db, KIND_LEDGER_RECONCILE, {}, max_attempts=3)
    await db.commit()
    jobs_svc.wake()
    return {"job_id": str(job_id)}


@router.patch("/tenants/{tenant_id}/status")
async def update_tenant_status(
    tenant_id: uuid.UUID,
    body: StatusUpdateRequest,
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Suspend or reactivate a contractor tenant account.
    """
    t_res = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = t_res.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    tenant.is_active = body.is_active
    tenant.suspension_reason = body.reason if not body.is_active else None

    await log_audit_event(
        action="admin.tenant_status_change",
        tenant_id=tenant.id,
        user_id=user.user_id,
        resource_type="tenant",
        resource_id=str(tenant.id),
        details={"is_active": body.is_active, "reason": body.reason},
        db=db,
    )

    await db.commit()

    return {
        "status": "success",
        "tenant_id": str(tenant.id),
        "is_active": tenant.is_active,
        "suspension_reason": tenant.suspension_reason,
    }


@router.patch("/tenants/{tenant_id}/plan")
async def update_tenant_plan(
    tenant_id: uuid.UUID,
    body: PlanTierUpdateRequest,
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Modify a tenant's subscription plan tier directly.
    """
    t_res = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = t_res.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    old_tier = tenant.plan_tier
    tenant.plan_tier = body.plan_tier

    await log_audit_event(
        action="admin.plan_tier_change",
        tenant_id=tenant.id,
        user_id=user.user_id,
        resource_type="tenant",
        resource_id=str(tenant.id),
        details={"old_tier": old_tier, "new_tier": body.plan_tier, "reason": body.reason},
        db=db,
    )

    await db.commit()

    return {
        "status": "success",
        "tenant_id": str(tenant.id),
        "plan_tier": tenant.plan_tier,
    }


# ── 3. Dynamic Database-Backed Plans & Pricing ───────────────────────

@router.get("/plans")
async def list_admin_plans(
    include_inactive: bool = True,
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Retrieve all database-managed subscription packs.
    """
    stmt = select(SubscriptionPlan).order_by(SubscriptionPlan.sort_order)
    if not include_inactive:
        stmt = stmt.where(SubscriptionPlan.is_active == True)

    res = await db.execute(stmt)
    plans = res.scalars().all()

    return [
        {
            "id": p.id,
            "name": p.name,
            "badge": p.badge,
            "price_inr": p.price_inr,
            "credits": p.credits,
            "effective_per_tender": p.effective_per_tender,
            "features": p.features or [],
            "is_popular": p.is_popular,
            "is_active": p.is_active,
            "sort_order": p.sort_order,
            "updated_at": p.updated_at.isoformat() if p.updated_at else None,
        }
        for p in plans
    ]


@router.put("/plans/{plan_id}")
async def update_admin_plan(
    plan_id: str,
    body: PlanUpsertRequest,
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Update pricing, credit allotment, promotional badges, or features for a subscription pack.
    """
    res = await db.execute(select(SubscriptionPlan).where(SubscriptionPlan.id == plan_id))
    plan = res.scalar_one_or_none()

    if not plan:
        plan = SubscriptionPlan(id=plan_id)
        db.add(plan)

    plan.name = body.name
    plan.badge = body.badge
    plan.price_inr = body.price_inr
    plan.credits = body.credits
    plan.effective_per_tender = body.effective_per_tender or f"₹{round(body.price_inr / max(1, body.credits // 100), 1)} / tender"
    plan.features = body.features
    plan.is_popular = body.is_popular
    plan.is_active = body.is_active
    plan.sort_order = body.sort_order
    plan.updated_at = datetime.utcnow()

    await log_audit_event(
        action="admin.plan_updated",
        user_id=user.user_id,
        resource_type="subscription_plan",
        resource_id=plan.id,
        details={"price_inr": plan.price_inr, "credits": plan.credits, "is_active": plan.is_active},
        db=db,
    )

    await db.commit()

    return {
        "status": "success",
        "plan_id": plan.id,
        "message": f"Plan '{plan.name}' successfully updated.",
    }


@router.post("/plans")
async def create_admin_plan(
    body: PlanUpsertRequest,
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Create a new promotional or enterprise subscription pack.
    """
    existing = await db.execute(select(SubscriptionPlan).where(SubscriptionPlan.id == body.id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail=f"Plan ID '{body.id}' already exists.")

    plan = SubscriptionPlan(
        id=body.id,
        name=body.name,
        badge=body.badge,
        price_inr=body.price_inr,
        credits=body.credits,
        effective_per_tender=body.effective_per_tender,
        features=body.features,
        is_popular=body.is_popular,
        is_active=body.is_active,
        sort_order=body.sort_order,
    )
    db.add(plan)

    await log_audit_event(
        action="admin.plan_created",
        user_id=user.user_id,
        resource_type="subscription_plan",
        resource_id=plan.id,
        details={"name": plan.name, "price_inr": plan.price_inr, "credits": plan.credits},
        db=db,
    )

    await db.commit()

    return {"status": "success", "plan_id": plan.id}


# ── 4. How often our eligibility verdicts were right ─────────────────

@router.get("/verdict-accuracy")
async def get_verdict_accuracy(user: CurrentUser = Depends(require_admin_user), db: AsyncSession = Depends(get_db)):
    """Customers' answers after a result, by clause type (worst first)."""
    from app.api.verdicts import accuracy
    return await accuracy(db)


# ── 5. Multi-Tenant Audit Logs & Email Logs ──────────────────────────

@router.get("/audit-logs")
async def get_global_audit_logs(
    action: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Global multi-tenant audit logs with search and filter capabilities.
    """
    stmt = select(AuditLog).order_by(desc(AuditLog.created_at))
    if action:
        stmt = stmt.where(AuditLog.action.like(f"%{action}%"))

    count_stmt = select(func.count(AuditLog.id))
    if action:
        count_stmt = count_stmt.where(AuditLog.action.like(f"%{action}%"))
    count_res = await db.execute(count_stmt)
    total = count_res.scalar() or 0

    logs_res = await db.execute(stmt.offset(offset).limit(limit))
    logs = logs_res.scalars().all()

    return {
        "total": total,
        "items": [
            {
                "id": str(l.id),
                "action": l.action,
                "tenant_id": str(l.tenant_id) if l.tenant_id else None,
                "user_id": str(l.user_id) if l.user_id else None,
                "ip_address": l.ip_address,
                "user_agent": l.user_agent,
                "details": l.details_jsonb,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in logs
        ],
    }


def _mask_subject(subject: str | None, template_type: str | None) -> str | None:
    """Legacy OTP emails carried the code in the subject; never show it to an admin."""
    if subject and template_type == "otp":
        return re.sub(r"\b\d{6}\b", "••••••", subject)
    return subject


@router.get("/email-logs")
async def get_global_email_logs(
    recipient: str | None = Query(None),
    template_type: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Global transactional email delivery logs dispatched via Brevo.
    """
    stmt = select(EmailLog).order_by(desc(EmailLog.created_at))
    if recipient:
        stmt = stmt.where(EmailLog.recipient_email.like(f"%{recipient}%"))
    if template_type:
        stmt = stmt.where(EmailLog.template_type == template_type)

    count_stmt = select(func.count(EmailLog.id))
    if recipient:
        count_stmt = count_stmt.where(EmailLog.recipient_email.like(f"%{recipient}%"))
    if template_type:
        count_stmt = count_stmt.where(EmailLog.template_type == template_type)
    count_res = await db.execute(count_stmt)
    total = count_res.scalar() or 0

    logs_res = await db.execute(stmt.offset(offset).limit(limit))
    logs = logs_res.scalars().all()

    return {
        "total": total,
        "items": [
            {
                "id": str(e.id),
                "recipient": e.recipient_email,
                "subject": _mask_subject(e.subject, e.template_type),
                "template_type": e.template_type,
                "status": e.status,
                "brevo_message_id": e.brevo_message_id,
                "error_message": e.error_message,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in logs
        ],
    }


@router.get("/newsletter")
async def get_admin_newsletter_subscribers(
    q: str = Query("", max_length=120),
    active_only: bool = Query(False),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """Paginated newsletter subscriber directory."""
    stmt = select(NewsletterSubscriber).order_by(desc(NewsletterSubscriber.created_at))
    count_stmt = select(func.count(NewsletterSubscriber.id))
    if active_only:
        stmt = stmt.where(NewsletterSubscriber.is_active.is_(True))
        count_stmt = count_stmt.where(NewsletterSubscriber.is_active.is_(True))
    if q.strip():
        like = f"%{q.strip()}%"
        cond = or_(
            NewsletterSubscriber.email.ilike(like),
            NewsletterSubscriber.name.ilike(like),
            NewsletterSubscriber.company.ilike(like),
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total = int((await db.execute(count_stmt)).scalar() or 0)
    rows = (await db.execute(stmt.offset(offset).limit(limit))).scalars().all()
    return {
        "total": total,
        "items": [
            {
                "id": str(s.id),
                "email": s.email,
                "name": s.name,
                "company": s.company,
                "is_active": bool(s.is_active),
                "opt_in_source": s.opt_in_source,
                "created_at": s.created_at.isoformat() if s.created_at else None,
            }
            for s in rows
        ],
    }


@router.get("/cost-analytics")
async def get_admin_cost_analytics(
    granularity: str = Query("day", pattern="^(day|month|year)$"),
    days: int = Query(30, ge=1, le=3650),
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Deep live AI & ITR cost analytics grouped by day / month / year:
    - Cost trend delta % (is avg cost/tender increasing or decreasing?)
    - Spend vs Revenue & real gross margin
    - Per-operation and per-model breakdown
    - Top 10 most expensive tenders & dynamic budget guard savings
    """
    from app.core.config import get_settings

    settings = get_settings()
    trunc_unit = {"day": "day", "month": "month", "year": "year"}[granularity]
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    window_start = now - timedelta(days=days)
    prev_start = window_start - timedelta(days=days)

    # 1. Summary KPIs for current window
    cur_cost_row = (
        await db.execute(
            text(
                "SELECT count(*), "
                "COALESCE(SUM(cost_inr), 0), "
                "COALESCE(SUM(baseline_cost_inr), 0), "
                "COALESCE(SUM(CASE WHEN provider = 'itr_feed' THEN cost_inr ELSE 0 END), 0), "
                "COALESCE(SUM(input_tokens), 0), "
                "COALESCE(SUM(output_tokens), 0), "
                "COALESCE(SUM(CASE WHEN downgraded THEN 1 ELSE 0 END), 0), "
                "count(DISTINCT tender_id) FILTER (WHERE tender_id IS NOT NULL) "
                "FROM llm_calls WHERE created_at >= :ws"
            ),
            {"ws": window_start},
        )
    ).one()
    total_calls = int(cur_cost_row[0] or 0)
    total_cost = float(cur_cost_row[1] or 0.0)
    total_baseline = float(cur_cost_row[2] or 0.0)
    itr_cost = float(cur_cost_row[3] or 0.0)
    ai_cost = max(0.0, total_cost - itr_cost)
    in_tok = int(cur_cost_row[4] or 0)
    out_tok = int(cur_cost_row[5] or 0)
    downgraded_calls = int(cur_cost_row[6] or 0)
    tenders_counted = int(cur_cost_row[7] or 0)
    avg_cost_per_tender = (total_cost / tenders_counted) if tenders_counted else 0.0
    saved_inr = max(0.0, total_baseline - total_cost)

    # Previous window comparison for trend delta
    prev_row = (
        await db.execute(
            text(
                "SELECT COALESCE(SUM(cost_inr), 0), "
                "count(DISTINCT tender_id) FILTER (WHERE tender_id IS NOT NULL) "
                "FROM llm_calls WHERE created_at >= :ps AND created_at < :ws"
            ),
            {"ps": prev_start, "ws": window_start},
        )
    ).one()
    prev_cost = float(prev_row[0] or 0.0)
    prev_tenders = int(prev_row[1] or 0)
    prev_avg = (prev_cost / prev_tenders) if prev_tenders else 0.0
    trend_pct = round(((avg_cost_per_tender - prev_avg) / prev_avg) * 100.0, 1) if prev_avg > 0 else 0.0
    trend_direction = "decreasing" if trend_pct < -1.0 else ("increasing" if trend_pct > 1.0 else "flat")

    # Revenue in same window (paid, non-demo orders)
    rev_window = float(
        (
            await db.execute(
                text(
                    "SELECT COALESCE(SUM(amount_inr), 0) FROM payment_orders "
                    "WHERE status = 'paid' AND mode <> 'demo' AND paid_at >= :ws"
                ),
                {"ws": window_start},
            )
        ).scalar_one()
        or 0.0
    )
    net_rev_window = rev_window * (1.0 - 0.0236)  # after 2.36% Razorpay fee
    gross_margin_pct = round(((net_rev_window - total_cost) / net_rev_window) * 100.0, 1) if net_rev_window > 0 else None

    # 2. Time series
    cost_series_rows = (
        await db.execute(
            text(
                f"SELECT date_trunc('{trunc_unit}', created_at) AS bucket, "
                "COALESCE(SUM(cost_inr), 0), "
                "COALESCE(SUM(CASE WHEN provider = 'itr_feed' THEN cost_inr ELSE 0 END), 0), "
                "COALESCE(SUM(baseline_cost_inr - cost_inr), 0), "
                "count(DISTINCT tender_id) FILTER (WHERE tender_id IS NOT NULL), "
                "COALESCE(SUM(CASE WHEN downgraded THEN 1 ELSE 0 END), 0) "
                "FROM llm_calls WHERE created_at >= :ws "
                "GROUP BY bucket ORDER BY bucket ASC"
            ),
            {"ws": window_start},
        )
    ).all()

    rev_series_rows = (
        await db.execute(
            text(
                f"SELECT date_trunc('{trunc_unit}', paid_at) AS bucket, "
                "COALESCE(SUM(amount_inr), 0) "
                "FROM payment_orders WHERE status = 'paid' AND mode <> 'demo' AND paid_at >= :ws "
                "GROUP BY bucket"
            ),
            {"ws": window_start},
        )
    ).all()
    rev_map = {r[0].isoformat()[:10]: float(r[1] or 0.0) for r in rev_series_rows if r[0]}

    series = []
    for bucket, c_tot, c_itr, c_saved, t_cnt, d_cnt in cost_series_rows:
        if not bucket:
            continue
        key = bucket.isoformat()[:10]
        label = (
            bucket.strftime("%d %b") if granularity == "day"
            else (bucket.strftime("%b %Y") if granularity == "month" else bucket.strftime("%Y"))
        )
        t_cnt_i = int(t_cnt or 0)
        c_tot_f = round(float(c_tot or 0.0), 2)
        c_itr_f = round(float(c_itr or 0.0), 2)
        rev_f = round(rev_map.get(key, 0.0), 2)
        series.append({
            "period": key,
            "label": label,
            "total_cost_inr": c_tot_f,
            "ai_cost_inr": round(max(0.0, c_tot_f - c_itr_f), 2),
            "itr_cost_inr": c_itr_f,
            "saved_inr": round(max(0.0, float(c_saved or 0.0)), 2),
            "tenders_count": t_cnt_i,
            "avg_cost_per_tender": round(c_tot_f / t_cnt_i, 2) if t_cnt_i else 0.0,
            "revenue_inr": rev_f,
            "downgraded_calls": int(d_cnt or 0),
        })

    # 3. By Operation
    op_rows = (
        await db.execute(
            text(
                "SELECT operation_type, count(*), COALESCE(SUM(input_tokens), 0), COALESCE(SUM(output_tokens), 0), "
                "COALESCE(SUM(cost_inr), 0), COALESCE(SUM(CASE WHEN downgraded THEN 1 ELSE 0 END), 0) "
                "FROM llm_calls WHERE created_at >= :ws "
                "GROUP BY operation_type ORDER BY SUM(cost_inr) DESC"
            ),
            {"ws": window_start},
        )
    ).all()
    by_operation = [
        {
            "operation_type": r[0],
            "calls": int(r[1] or 0),
            "input_tokens": int(r[2] or 0),
            "output_tokens": int(r[3] or 0),
            "cost_inr": round(float(r[4] or 0.0), 4),
            "share_pct": round((float(r[4] or 0.0) / total_cost) * 100.0, 1) if total_cost > 0 else 0.0,
            "downgraded_calls": int(r[5] or 0),
        }
        for r in op_rows
    ]

    # 4. By Model
    model_rows = (
        await db.execute(
            text(
                "SELECT model_id, provider, count(*), COALESCE(SUM(input_tokens), 0), COALESCE(SUM(output_tokens), 0), "
                "COALESCE(SUM(cost_inr), 0), COALESCE(AVG(latency_ms), 0), "
                "COALESCE(SUM(CASE WHEN downgraded THEN 1 ELSE 0 END), 0) "
                "FROM llm_calls WHERE created_at >= :ws "
                "GROUP BY model_id, provider ORDER BY SUM(cost_inr) DESC"
            ),
            {"ws": window_start},
        )
    ).all()
    by_model = [
        {
            "model_id": r[0],
            "provider": r[1],
            "calls": int(r[2] or 0),
            "input_tokens": int(r[3] or 0),
            "output_tokens": int(r[4] or 0),
            "cost_inr": round(float(r[5] or 0.0), 4),
            "avg_latency_ms": int(r[6] or 0),
            "downgraded_calls": int(r[7] or 0),
        }
        for r in model_rows
    ]

    # 5. Top 10 most expensive tenders
    top_rows = (
        await db.execute(
            text(
                "SELECT lc.tender_id, COALESCE(MAX(t.title), 'Tender'), COALESCE(SUM(lc.cost_inr), 0), "
                "COALESCE(SUM(lc.baseline_cost_inr - lc.cost_inr), 0), count(*), "
                "COALESCE(SUM(CASE WHEN lc.downgraded THEN 1 ELSE 0 END), 0) "
                "FROM llm_calls lc LEFT JOIN tenders t ON t.id = lc.tender_id "
                "WHERE lc.tender_id IS NOT NULL AND lc.created_at >= :ws "
                "GROUP BY lc.tender_id ORDER BY SUM(lc.cost_inr) DESC LIMIT 10"
            ),
            {"ws": window_start},
        )
    ).all()
    hard_cap = float(getattr(settings, "tender_hard_budget_inr", 40.0))
    top_tenders = [
        {
            "tender_id": str(r[0]),
            "title": r[1],
            "cost_inr": round(float(r[2] or 0.0), 2),
            "saved_inr": round(max(0.0, float(r[3] or 0.0)), 2),
            "calls": int(r[4] or 0),
            "downgraded_calls": int(r[5] or 0),
            "budget_pct": round((float(r[2] or 0.0) / hard_cap) * 100.0, 1) if hard_cap > 0 else 0.0,
        }
        for r in top_rows
    ]

    return {
        "granularity": granularity,
        "days": days,
        "summary": {
            "total_calls": total_calls,
            "total_cost_inr": round(total_cost, 2),
            "ai_cost_inr": round(ai_cost, 2),
            "itr_cost_inr": round(itr_cost, 2),
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "tenders_counted": tenders_counted,
            "avg_cost_per_tender": round(avg_cost_per_tender, 2),
            "prev_avg_cost_per_tender": round(prev_avg, 2),
            "trend_pct": trend_pct,
            "trend_direction": trend_direction,
            "downgraded_calls": downgraded_calls,
            "saved_inr": round(saved_inr, 2),
            "revenue_inr": round(rev_window, 2),
            "gross_margin_pct": gross_margin_pct,
        },
        "policy": {
            "enabled": bool(getattr(settings, "cost_governor_enabled", True)),
            "soft_budget_inr": float(getattr(settings, "tender_soft_budget_inr", 18.0)),
            "hard_budget_inr": hard_cap,
            "ocr_economy_after_page": int(getattr(settings, "ocr_economy_after_page", 12)),
            "usd_to_inr": float(settings.usd_to_inr),
            "primary_text_model": settings.model_fast_text,
            "primary_ocr_model": settings.model_ocr_groq,
        },
        "series": series,
        "by_operation": by_operation,
        "by_model": by_model,
        "top_tenders": top_tenders,
    }


# ── Comms, Broadcast Campaigns & WhatsApp Readiness Center ──────────

class AdminBroadcastRequest(BaseModel):
    subject: str = Field(..., min_length=3, max_length=255)
    body: str = Field(..., min_length=5, max_length=12000)
    segment: str = Field("newsletter")  # newsletter | all_users | free_unused | paying
    test_only: bool = False
    badge: str = Field("Announcement", max_length=40)
    # One per draft, required for a real send: sending the same draft again continues it, never repeats it.
    idempotency_key: str | None = Field(None, pattern=r"^[A-Za-z0-9-]{8,64}$")


async def _segment_recipients(db: AsyncSession, segment: str) -> list[str]:
    from app.models import PaymentOrder

    if segment == "newsletter":
        sub_emails = (
            await db.execute(select(NewsletterSubscriber.email).where(NewsletterSubscriber.is_active.is_(True)))
        ).scalars().all()
        user_emails = (
            await db.execute(
                select(User.email).where(
                    User.email.is_not(None),
                    User.is_anonymous.is_(False),
                    User.newsletter_opt_in.is_(True),
                )
            )
        ).scalars().all()
        return sorted({e.strip().lower() for e in (*sub_emails, *user_emails) if e})
    if segment == "all_users":
        rows = (
            await db.execute(
                select(User.email).where(
                    User.email.is_not(None),
                    User.is_anonymous.is_(False),
                    User.marketing_opt_in.is_(True),
                )
            )
        ).scalars().all()
        return sorted({e.strip().lower() for e in rows if e})
    if segment == "free_unused":
        paid_ids = select(PaymentOrder.tenant_id).where(PaymentOrder.status == "paid").distinct()
        rows = (
            await db.execute(
                select(User.email)
                .join(Tenant, Tenant.id == User.tenant_id)
                .where(
                    User.email.is_not(None),
                    User.is_anonymous.is_(False),
                    User.marketing_opt_in.is_(True),
                    ~User.tenant_id.in_(paid_ids),
                    Tenant.credit_balance >= 25,
                )
            )
        ).scalars().all()
        return sorted({e.strip().lower() for e in rows if e})
    if segment == "paying":
        paid_ids = select(PaymentOrder.tenant_id).where(PaymentOrder.status == "paid").distinct()
        rows = (
            await db.execute(
                select(User.email).where(
                    User.email.is_not(None),
                    User.is_anonymous.is_(False),
                    User.marketing_opt_in.is_(True),
                    User.tenant_id.in_(paid_ids),
                )
            )
        ).scalars().all()
        return sorted({e.strip().lower() for e in rows if e})
    raise HTTPException(status_code=422, detail=f"Unknown segment: {segment}")


@router.get("/comms/overview")
async def get_admin_comms_overview(
    db: AsyncSession = Depends(get_db),
    admin: CurrentUser = Depends(require_admin_user),
):
    from app.models import EmailCampaign, WhatsAppLog
    from app.services.whatsapp_service import get_whatsapp_service

    wa_readiness = get_whatsapp_service().readiness()
    wa_logs = (
        await db.execute(select(WhatsAppLog).order_by(desc(WhatsAppLog.created_at)).limit(40))
    ).scalars().all()
    campaigns = (
        await db.execute(select(EmailCampaign).order_by(desc(EmailCampaign.created_at)).limit(20))
    ).scalars().all()
    segments = {
        seg: len(await _segment_recipients(db, seg))
        for seg in ("newsletter", "all_users", "free_unused", "paying")
    }
    return {
        "whatsapp": wa_readiness,
        "segments": segments,
        "whatsapp_logs": [
            {
                "id": str(w.id),
                "recipient_phone": w.recipient_phone,
                "provider": w.provider,
                "template_name": w.template_name,
                "language": w.language,
                "status": w.status,
                "error_message": w.error_message,
                "created_at": w.created_at.isoformat() if w.created_at else None,
            }
            for w in wa_logs
        ],
        "campaigns": [
            {
                "id": str(c.id),
                "subject": c.subject,
                "segment": c.segment,
                "total_recipients": c.total_recipients,
                "sent_count": c.sent_count,
                "failed_count": c.failed_count,
                "status": c.status,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c in campaigns
        ],
    }


@router.post("/comms/broadcast")
async def send_admin_broadcast(
    body: AdminBroadcastRequest,
    db: AsyncSession = Depends(get_db),
    admin: CurrentUser = Depends(require_admin_user),
):
    from app.models import EmailCampaign
    from app.services.email_service import get_email_service

    email_svc = get_email_service()
    if body.test_only:
        admin_user = await db.get(User, admin.user_id)
        target = admin_user.email if admin_user else None
        if not target:
            raise HTTPException(status_code=400, detail="Admin account has no email address")
        res = await email_svc.send_broadcast_email(target, f"[TEST] {body.subject}", body.body, badge=body.badge)
        return {"test_only": True, "recipient": target, "success": bool(res.get("success")), "status": res.get("status")}

    if not body.idempotency_key:
        raise HTTPException(status_code=422, detail={"code": "idempotency_key_required", "message": "Reload the page and send again."})
    await db.execute(pg_insert(EmailCampaign).values(
        id=uuid.uuid4(), subject=body.subject.strip()[:255], body_markdown=body.body, segment=body.segment,
        total_recipients=0, sent_count=0, failed_count=0, status="sending",
        idempotency_key=body.idempotency_key, created_by=admin.user_id,
    ).on_conflict_do_nothing(index_elements=["idempotency_key"]))
    await db.commit()
    campaign = (await db.execute(select(EmailCampaign).where(EmailCampaign.idempotency_key == body.idempotency_key))).scalar_one()
    if (campaign.subject, campaign.body_markdown, campaign.segment) != (body.subject.strip()[:255], body.body, body.segment):
        raise HTTPException(status_code=409, detail={
            "code": "idempotency_key_reused", "message": "This draft was already sent with other text. Start a new draft."})
    # Held until the commit below, and released by Postgres if this process dies: one sender at a time.
    lock = text("SELECT pg_try_advisory_xact_lock(hashtextextended(:k, 0))")
    if not (await db.execute(lock, {"k": f"campaign:{campaign.id}"})).scalar_one():
        raise HTTPException(status_code=409, detail={"code": "already_sending", "message": "This email is being sent right now."})

    def log_id(addr: str) -> str:
        return f"campaign:{campaign.id}:{hashlib.sha256(addr.encode()).hexdigest()[:24]}"

    delivered = set((await db.execute(select(EmailLog.related_id).where(
        EmailLog.template_type == "broadcast", EmailLog.related_id.like(f"campaign:{campaign.id}:%"),
        EmailLog.status.in_(("sent", "dev_fallback"))))).scalars())
    recipients = await _segment_recipients(db, body.segment)
    failed = 0
    for addr in recipients:
        if log_id(addr) in delivered:
            continue
        res = await email_svc.send_broadcast_email(addr, body.subject, body.body, badge=body.badge, related_id=log_id(addr))
        if res.get("success"):
            delivered.add(log_id(addr))
        else:
            failed += 1

    campaign.sent_count, campaign.failed_count = len(delivered), failed
    campaign.total_recipients = len(delivered) + failed
    campaign.status = "sent" if failed == 0 else ("partial" if delivered else "failed")
    await db.commit()
    return {
        "id": str(campaign.id),
        "segment": body.segment,
        "total_recipients": campaign.total_recipients,
        "sent_count": campaign.sent_count,
        "failed_count": failed,
        "status": campaign.status,
    }
