"""
BidKaro — Executive Admin Control Center API
Provides 360-degree observability and operational governance:
- Real-time financial, pipeline, and AI unit economics metrics
- Multi-tenant customer directory & CRM with instant credit grants / suspension
- Dynamic database-backed plans & pricing editor
- Live credit economics & progressive stage delta costs tuning
- System governance, feature flags, and AI provider routing
- Global multi-tenant audit logs & Brevo transactional delivery logs
Protected by: require_admin_user dependency (admin / superadmin RBAC).
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import desc, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, require_admin_user
from app.models import (
    AuditLog,
    CompanyFact,
    CreditLedgerEntry,
    EmailLog,
    LedgerReconciliationRun,
    SubscriptionPlan,
    SystemSetting,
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


class SettingUpdateRequest(BaseModel):
    value: dict[str, Any]
    description: str | None = None


# ── 1. Real-Time Executive Metrics & Unit Economics ──────────────────

_REAL_TENANT = """NOT (EXISTS (SELECT 1 FROM users u WHERE u.tenant_id = t.id AND u.is_anonymous)
     AND NOT EXISTS (SELECT 1 FROM users u WHERE u.tenant_id = t.id AND NOT u.is_anonymous))"""


async def platform_metrics(db: AsyncSession, tenant_ids: list[uuid.UUID] | None = None) -> dict[str, Any]:
    """
    Business KPIs from money and ledger facts only. Revenue = paid, non-demo Razorpay orders (incl. GST).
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
        "SELECT COALESCE(SUM(credits_delta) FILTER (WHERE credits_delta > 0 AND operation_type NOT LIKE 'refund%'), 0),"
        " COALESCE(SUM(credits_delta) FILTER (WHERE credits_delta > 0 AND operation_type LIKE 'refund%'), 0),"
        " COALESCE(-SUM(credits_delta) FILTER (WHERE credits_delta < 0), 0)"
        " FROM credit_ledger_and_ai_runs WHERE true" + scope("tenant_id"))).one()
    liability = (await q("SELECT COALESCE(SUM(credit_balance), 0) FROM tenants WHERE true" + scope("id"))).scalar_one()
    tenders_total = (await q("SELECT count(*) FROM tenders WHERE true" + scope("tenant_id"))).scalar_one()

    revenue = int(revenue or 0)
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

    items = []
    for t in tenants:
        # Fetch owner user
        u_res = await db.execute(select(User).where(User.tenant_id == t.id).order_by(User.created_at))
        owner = u_res.scalar_one_or_none()

        # Count tenders
        tender_count_res = await db.execute(
            select(func.count(Tender.id)).where(Tender.tenant_id == t.id)
        )
        t_count = tender_count_res.scalar() or 0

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
            "tender_count": t_count,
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

    # Recent Ledger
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


# ── 4. Dynamic Platform Economics & System Settings ──────────────────

@router.get("/settings")
async def get_admin_settings(
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Retrieve all global dynamic parameters (stage costs, trial limits, LLM routing).
    """
    res = await db.execute(select(SystemSetting))
    settings = res.scalars().all()

    settings_dict = {}
    for s in settings:
        settings_dict[s.key] = {
            "value": s.value_json,
            "description": s.description,
            "category": s.category,
            "updated_at": s.updated_at.isoformat() if s.updated_at else None,
        }

    return settings_dict


@router.put("/settings/{key}")
async def update_admin_setting(
    key: str,
    body: SettingUpdateRequest,
    user: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Update a dynamic system setting (e.g. stage delta costs, guest trial rules, or AI routing).
    """
    res = await db.execute(select(SystemSetting).where(SystemSetting.key == key))
    setting = res.scalar_one_or_none()

    if not setting:
        setting = SystemSetting(
            key=key,
            value_json=body.value,
            description=body.description,
            updated_by=user.user_id,
        )
        db.add(setting)
    else:
        setting.value_json = body.value
        if body.description:
            setting.description = body.description
        setting.updated_by = user.user_id
        setting.updated_at = datetime.utcnow()

    await log_audit_event(
        action="admin.setting_updated",
        user_id=user.user_id,
        resource_type="system_setting",
        resource_id=key,
        details={"key": key, "new_value": body.value},
        db=db,
    )

    await db.commit()

    return {
        "status": "success",
        "key": key,
        "value": setting.value_json,
        "message": f"System setting '{key}' updated successfully.",
    }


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

    count_res = await db.execute(select(func.count(AuditLog.id)))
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

    count_res = await db.execute(select(func.count(EmailLog.id)))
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
