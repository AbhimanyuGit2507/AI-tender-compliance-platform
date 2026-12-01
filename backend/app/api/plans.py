"""
BidKaro — Plans, Pricing & Credit Ledger Router
GET /api/plans         — Outcome-oriented tender packs (₹199, ₹499, ₹999)
GET /api/plans/credits — Current tenant credits & AI spend ledger
"""
from datetime import datetime, timedelta
import hashlib
import hmac
import uuid

import httpx
import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, require_admin_user
from app.models import (
    CompanyFact,
    CreditLedgerEntry,
    PaymentOrder,
    SubscriptionPlan,
    Tenant,
    User,
)
from app.schemas.schemas import CreditBalanceResponse, PlanTier
from app.services.audit_service import log_audit_event
from app.services.email_service import get_email_service

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/plans", tags=["plans"])


_PLAN_ALIAS_MAP: dict[str, str] = {
    "single": "single_pack",
    "single_pack": "single_pack",
    "topup_100": "single_pack",
    "active": "growth_pack",
    "growth": "growth_pack",
    "growth_pack": "growth_pack",
    "topup_500": "growth_pack",
    "pro": "pro_contractor",
    "enterprise": "pro_contractor",
    "pro_contractor": "pro_contractor",
    "topup_1500": "pro_contractor",
}


PLANS: list[PlanTier] = [
    PlanTier(
        tier_id="single_pack",
        name="Single Tender Pass",
        price_inr=199,
        tender_credits=1,
        credits=100,
        badge="Starter Pass",
        effective_per_tender=199,
        is_popular=False,
        validity_days=90,
        features=[
            "1 Complete Tender Lifecycle (100 Credits)",
            "Full 10-State Compliance Matrix",
            "BOQ Line Item Extraction & Excel Export",
            "Corrigendum Diff & Supersession Checker",
            "Standard Undertakings .DOCX Generation",
            "Pre-Bid Clarification Request Table",
        ],
    ),
    PlanTier(
        tier_id="growth_pack",
        name="Active Bidder 5-Tender Pack",
        price_inr=499,
        tender_credits=5,
        credits=500,
        badge="Most Popular",
        effective_per_tender=100,
        is_popular=True,
        validity_days=90,
        features=[
            "5 Complete Tender Lifecycles (500 Credits · ~₹100/tender)",
            "All Single Tender Pass Features",
            "Automated Technical Methodology Writer",
            "Two-Layer Pre-Submission Audit",
            "Full Historical Corrigendum Tracking",
            "Email & Priority Chat Support",
        ],
    ),
    PlanTier(
        tier_id="pro_contractor",
        name="Enterprise EPC 15-Tender Pack",
        price_inr=999,
        tender_credits=15,
        credits=1500,
        badge="Best Value",
        effective_per_tender=67,
        is_popular=False,
        validity_days=90,
        features=[
            "15 Complete Tender Lifecycles (1,500 Credits · ~₹67/tender)",
            "All Active Bidder Features",
            "Unlimited Pre-Bid Query Auto-Drafting",
            "Custom Technical & HSE Plan Compiler",
            "Multi-User Team Workspaces",
            "Dedicated Account Manager",
        ],
    ),
]


def _normalize_pack_credits(raw_credits: int) -> int:
    c = int(raw_credits or 0)
    return c if c >= 100 else c * 100


@router.get("", response_model=list[PlanTier])
async def list_plans(db: AsyncSession = Depends(get_db)):
    """List all available outcome-oriented tender packs (dynamically backed by database)."""
    res = await db.execute(
        select(SubscriptionPlan)
        .where(SubscriptionPlan.is_active == True)
        .order_by(SubscriptionPlan.sort_order)
    )
    db_plans = res.scalars().all()
    if db_plans:
        out: list[PlanTier] = []
        for p in db_plans:
            norm_credits = _normalize_pack_credits(p.credits)
            t_count = max(1, norm_credits // 100)
            out.append(
                PlanTier(
                    tier_id=p.id,
                    name=p.name,
                    price_inr=int(round(p.price_inr)),
                    tender_credits=t_count,
                    credits=norm_credits,
                    badge=p.badge,
                    effective_per_tender=int(round(p.price_inr / t_count)),
                    is_popular=bool(p.is_popular),
                    validity_days=90,
                    features=p.features or [],
                )
            )
        return out
    return PLANS


@router.get("/credits", response_model=CreditBalanceResponse)
async def get_credit_balance(
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Retrieve current credit balance and total AI spend for the tenant."""
    tenant_res = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = tenant_res.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    spend_res = await db.execute(
        select(func.sum(CreditLedgerEntry.cost_inr)).where(
            CreditLedgerEntry.tenant_id == user.tenant_id
        )
    )
    total_spend = spend_res.scalar() or 0.0

    return CreditBalanceResponse(
        tenant_id=tenant.id,
        plan_tier=tenant.plan_tier,
        available_credits=tenant.credit_balance,
        total_ai_spend_inr=round(float(total_spend), 4),
    )


class TopUpRequest(BaseModel):
    credits: int
    plan_tier: str | None = None
    amount_inr: float | None = None
    description: str | None = None
    target_tenant_id: uuid.UUID | None = None


@router.post("/top-up")
async def top_up_credits(
    body: TopUpRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin_user: CurrentUser = Depends(require_admin_user),
):
    """
    Admin-only credit adjustment endpoint.
    Regular contractors must purchase packs via /razorpay/create-order + /razorpay/verify-payment.
    """
    if body.credits <= 0 or body.credits > 100000:
        raise HTTPException(status_code=400, detail="Credits must be between 1 and 100,000")

    target_tid = body.target_tenant_id or admin_user.tenant_id
    tenant_res = await db.execute(select(Tenant).where(Tenant.id == target_tid).with_for_update())
    tenant = tenant_res.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    tenant.credit_balance = (tenant.credit_balance or 0) + body.credits
    if body.plan_tier:
        tenant.plan_tier = body.plan_tier

    expiry_date = datetime.utcnow() + timedelta(days=90)

    ledger_entry = CreditLedgerEntry(
        id=uuid.uuid4(),
        tenant_id=target_tid,
        operation_type="admin_topup",
        credits_delta=body.credits,
        cost_inr=body.amount_inr or 0.0,
        expires_at=expiry_date,
    )
    db.add(ledger_entry)

    await log_audit_event(
        action="credits.admin_top_up",
        tenant_id=target_tid,
        user_id=admin_user.user_id,
        resource_type="credit_ledger",
        resource_id=str(ledger_entry.id),
        details={
            "credits_added": body.credits,
            "new_balance": tenant.credit_balance,
            "plan_tier": tenant.plan_tier,
            "amount_inr": body.amount_inr,
            "description": body.description or "Admin adjustment",
            "expires_at": expiry_date.isoformat(),
        },
        request=request,
        db=db,
    )

    await db.commit()
    await db.refresh(tenant)

    return {
        "status": "success",
        "tenant_id": tenant.id,
        "new_balance": tenant.credit_balance,
        "plan_tier": tenant.plan_tier,
        "expires_at": expiry_date.isoformat(),
    }


STAGE_CREDIT_COSTS: dict[str, int] = {
    "stage1_screening": 15,
    "stage2_eligibility": 25,
    "stage3_compile": 60,
    "rag_query": 1,
    "audit_review": 5,
    "boq_export": 5,
}

_ONE_TIME_TENDER_STAGES = {"stage1_screening", "stage2_eligibility", "stage3_compile"}


class ConsumeCreditsRequest(BaseModel):
    stage: str
    tender_id: str | None = None
    use_daily_pass: bool = False


@router.post("/consume")
async def consume_credits(
    body: ConsumeCreditsRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """
    Authoritative server-side credit debit for Stage 1/2/3 unlocks & AI actions.
    Supports daily free Stage 1 screening pass verification and per-tender idempotency.
    """
    stage_key = body.stage.strip().lower()
    if stage_key not in STAGE_CREDIT_COSTS:
        raise HTTPException(status_code=400, detail=f"Unknown billable stage: {body.stage}")

    base_cost = STAGE_CREDIT_COSTS[stage_key]
    parsed_tender_uuid: uuid.UUID | None = None
    if body.tender_id:
        try:
            parsed_tender_uuid = uuid.UUID(str(body.tender_id))
        except (ValueError, TypeError):
            parsed_tender_uuid = None

    idem_key: str | None = None
    if body.tender_id and stage_key in _ONE_TIME_TENDER_STAGES:
        idem_key = f"debit:{user.tenant_id}:{body.tender_id}:{stage_key}"
        existing_res = await db.execute(
            select(CreditLedgerEntry).where(CreditLedgerEntry.idempotency_key == idem_key)
        )
        if existing_res.scalar_one_or_none():
            t_res = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
            t = t_res.scalar_one_or_none()
            return {
                "status": "already_unlocked",
                "stage": stage_key,
                "cost": 0,
                "new_balance": t.credit_balance if t else 0,
                "idempotent": True,
                "daily_pass_used": False,
            }

    tenant_res = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id).with_for_update())
    tenant = tenant_res.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    today_str = datetime.utcnow().strftime("%Y-%m-%d")
    daily_pass_applied = False
    if stage_key == "stage1_screening" and body.use_daily_pass:
        daily_key = f"daily-free:{user.tenant_id}:{today_str}"
        daily_res = await db.execute(
            select(CreditLedgerEntry).where(CreditLedgerEntry.idempotency_key == daily_key)
        )
        if not daily_res.scalar_one_or_none():
            daily_pass_applied = True
            cost = 0
            ledger = CreditLedgerEntry(
                id=uuid.uuid4(),
                tenant_id=user.tenant_id,
                tender_id=parsed_tender_uuid,
                operation_type="daily_free_screening",
                credits_delta=0,
                idempotency_key=daily_key,
            )
            db.add(ledger)
            await db.commit()
            return {
                "status": "unlocked_daily_pass",
                "stage": stage_key,
                "cost": 0,
                "new_balance": tenant.credit_balance,
                "idempotent": False,
                "daily_pass_used": True,
            }
        cost = base_cost
    else:
        cost = base_cost

    if (tenant.credit_balance or 0) < cost:
        raise HTTPException(
            status_code=402,
            detail=f"Insufficient credits ({tenant.credit_balance or 0} available, {cost} required for {stage_key}). Please recharge your workspace wallet.",
        )

    tenant.credit_balance = (tenant.credit_balance or 0) - cost
    ledger = CreditLedgerEntry(
        id=uuid.uuid4(),
        tenant_id=user.tenant_id,
        tender_id=parsed_tender_uuid,
        operation_type=stage_key,
        credits_delta=-cost,
        idempotency_key=idem_key,
    )
    db.add(ledger)

    await log_audit_event(
        action="credits.stage_consumed",
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        resource_type="credit_ledger",
        resource_id=str(ledger.id),
        details={
            "stage": stage_key,
            "tender_id": body.tender_id,
            "cost": cost,
            "new_balance": tenant.credit_balance,
        },
        request=request,
        db=db,
    )

    await db.commit()
    await db.refresh(tenant)

    return {
        "status": "debited",
        "stage": stage_key,
        "cost": cost,
        "new_balance": tenant.credit_balance,
        "idempotent": False,
        "daily_pass_used": daily_pass_applied,
    }


@router.post("/trigger-expiry-check")
async def trigger_credit_expiry_check(
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """
    Scan for expiring credit grants (expiring within next 7 days) and dispatch
    courtesy warning emails to the tenant owner via Brevo.
    """
    now = datetime.utcnow()
    seven_days = now + timedelta(days=7)

    # Check entries for this tenant expiring soon
    res = await db.execute(
        select(CreditLedgerEntry).where(
            CreditLedgerEntry.tenant_id == user.tenant_id,
            CreditLedgerEntry.credits_delta > 0,
            CreditLedgerEntry.expires_at != None,  # noqa
            CreditLedgerEntry.expires_at <= seven_days,
            CreditLedgerEntry.expires_at > now,
        )
    )
    expiring_entries = res.scalars().all()

    tenant_res = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = tenant_res.scalar_one_or_none()

    user_res = await db.execute(select(User).where(User.id == user.user_id))
    u = user_res.scalar_one_or_none()

    alerts_sent = 0
    email_svc = get_email_service()

    if expiring_entries and tenant and u and u.email:
        total_expiring = sum(e.credits_delta for e in expiring_entries)
        earliest_expiry = min(e.expires_at for e in expiring_entries if e.expires_at)
        formatted_date = earliest_expiry.strftime("%d %B %Y")

        await email_svc.send_credit_expiry_email(
            to_email=u.email,
            company_name=tenant.name,
            expiring_credits=total_expiring,
            expiry_date_str=formatted_date,
            tenant_id=tenant.id,
        )
        alerts_sent += 1

    return {
        "status": "completed",
        "tenant_id": str(user.tenant_id),
        "expiring_entries_found": len(expiring_entries),
        "alerts_dispatched": alerts_sent,
    }


@router.post("/check-low-balance")
async def check_low_balance_alert(
    threshold: int = 10,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """
    If tenant credit balance is below threshold, dispatch low credit warning email.
    """
    tenant_res = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = tenant_res.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    user_res = await db.execute(select(User).where(User.id == user.user_id))
    u = user_res.scalar_one_or_none()

    if (tenant.credit_balance or 0) <= threshold and u and u.email:
        email_svc = get_email_service()
        res = await email_svc.send_low_credit_warning(
            to_email=u.email,
            company_name=tenant.name,
            current_credits=tenant.credit_balance or 0,
            threshold=threshold,
            tenant_id=tenant.id,
        )
        return {"alert_sent": True, "balance": tenant.credit_balance, "result": res}

    return {"alert_sent": False, "balance": tenant.credit_balance, "message": "Balance sufficient"}


# ── Razorpay Payment Gateway Endpoints ─────────────────────────────────────

PACK_CONFIG: dict[str, dict] = {
    "single": {"title": "Single Tender Pass", "plan_tier": "single_pack", "price_inr": 199.0, "credits": 100, "validity_days": 90},
    "single_pack": {"title": "Single Tender Pass", "plan_tier": "single_pack", "price_inr": 199.0, "credits": 100, "validity_days": 90},
    "topup_100": {"title": "Single Tender Pass", "plan_tier": "single_pack", "price_inr": 199.0, "credits": 100, "validity_days": 90},
    "active": {"title": "Active Bidder 5-Tender Pack", "plan_tier": "growth_pack", "price_inr": 499.0, "credits": 500, "validity_days": 90},
    "growth": {"title": "Active Bidder 5-Tender Pack", "plan_tier": "growth_pack", "price_inr": 499.0, "credits": 500, "validity_days": 90},
    "growth_pack": {"title": "Active Bidder 5-Tender Pack", "plan_tier": "growth_pack", "price_inr": 499.0, "credits": 500, "validity_days": 90},
    "topup_500": {"title": "Active Bidder 5-Tender Pack", "plan_tier": "growth_pack", "price_inr": 499.0, "credits": 500, "validity_days": 90},
    "pro": {"title": "Enterprise EPC 15-Tender Pack", "plan_tier": "pro_contractor", "price_inr": 999.0, "credits": 1500, "validity_days": 90},
    "enterprise": {"title": "Enterprise EPC 15-Tender Pack", "plan_tier": "pro_contractor", "price_inr": 999.0, "credits": 1500, "validity_days": 90},
    "pro_contractor": {"title": "Enterprise EPC 15-Tender Pack", "plan_tier": "pro_contractor", "price_inr": 999.0, "credits": 1500, "validity_days": 90},
    "topup_1500": {"title": "Enterprise EPC 15-Tender Pack", "plan_tier": "pro_contractor", "price_inr": 999.0, "credits": 1500, "validity_days": 90},
}


async def _resolve_plan_pack(db: AsyncSession, raw_plan_id: str) -> dict | None:
    clean_id = (raw_plan_id or "").strip().lower()
    canonical_id = _PLAN_ALIAS_MAP.get(clean_id, clean_id)
    for candidate in (clean_id, canonical_id):
        if not candidate:
            continue
        plan_res = await db.execute(select(SubscriptionPlan).where(SubscriptionPlan.id == candidate))
        db_plan = plan_res.scalar_one_or_none()
        if db_plan:
            if not db_plan.is_active:
                return None
            return {
                "title": db_plan.name,
                "plan_tier": db_plan.id,
                "price_inr": float(db_plan.price_inr),
                "credits": _normalize_pack_credits(db_plan.credits),
                "validity_days": 90,
            }
    return PACK_CONFIG.get(clean_id) or PACK_CONFIG.get(canonical_id)


async def _get_tenant_gstin(db: AsyncSession, tenant_id: uuid.UUID) -> str | None:
    fact_res = await db.execute(
        select(CompanyFact.raw_value)
        .where(CompanyFact.tenant_id == tenant_id, CompanyFact.fact_key == "gstin")
        .order_by(CompanyFact.created_at.desc())
        .limit(1)
    )
    return fact_res.scalar_one_or_none()


class RazorpayOrderRequest(BaseModel):
    plan_id: str


class RazorpayOrderResponse(BaseModel):
    order_id: str
    amount: int
    amount_inr: float
    currency: str
    key_id: str
    plan_id: str
    plan_title: str
    credits: int
    is_test_mode: bool
    is_live_gateway: bool = False
    key_mode: str = "demo"
    validity_days: int = 90
    prefill_name: str | None = None
    prefill_email: str | None = None
    company_name: str | None = None


class RazorpayVerifyRequest(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str
    plan_id: str | None = None


@router.get("/razorpay/config")
async def get_razorpay_gateway_config():
    """Return non-secret payment gateway readiness and supported quick-pay rails."""
    settings = get_settings()
    key_id = settings.razorpay_key_id.strip()
    key_secret = settings.razorpay_key_secret.strip()
    webhook_secret = settings.razorpay_webhook_secret.strip()
    configured = bool(key_id and key_secret)
    is_prod = settings.app_env.lower() == "production"

    if configured:
        mode = "test" if key_id.startswith("rzp_test_") else "live"
    elif (not is_prod) or settings.allow_demo_checkout:
        mode = "demo"
    else:
        mode = "unconfigured"

    return {
        "configured": configured,
        "mode": mode,
        "webhook_configured": bool(webhook_secret),
        "demo_allowed": (not is_prod) or bool(settings.allow_demo_checkout),
        "checkout_flow": "modal_upi_first",
        "quick_methods": ["upi_qr", "upi_intent", "card", "netbanking", "wallet"],
    }


@router.post("/razorpay/create-order", response_model=RazorpayOrderResponse)
async def create_razorpay_order(
    body: RazorpayOrderRequest,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Create an authoritative Razorpay order bound to a persisted PaymentOrder row.
    Fails closed in production when Razorpay keys are unconfigured unless allow_demo_checkout is enabled.
    """
    settings = get_settings()
    pack = await _resolve_plan_pack(db, body.plan_id)
    if not pack:
        raise HTTPException(status_code=400, detail=f"Invalid or inactive plan ID: {body.plan_id}")

    amount_inr = float(pack["price_inr"])
    amount_paise = int(round(amount_inr * 100))
    receipt_id = f"rcpt_{uuid.uuid4().hex[:12]}"

    key_id = settings.razorpay_key_id.strip()
    key_secret = settings.razorpay_key_secret.strip()
    is_prod = settings.app_env.lower() == "production"

    if key_id and key_secret:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.post(
                    "https://api.razorpay.com/v1/orders",
                    auth=(key_id, key_secret),
                    json={
                        "amount": amount_paise,
                        "currency": "INR",
                        "receipt": receipt_id,
                        "notes": {
                            "tenant_id": str(user.tenant_id),
                            "user_id": str(user.user_id),
                            "plan_id": pack["plan_tier"],
                            "credits": str(pack["credits"]),
                        },
                    },
                )
                if res.status_code not in (200, 201):
                    logger.error("razorpay_order_failed", status=res.status_code, body=res.text)
                    raise HTTPException(status_code=502, detail="Failed to initialize order with Razorpay")

                order_data = res.json()
                order_id = order_data["id"]
                is_demo_mode = False
                key_mode = "test" if key_id.startswith("rzp_test_") else "live"
        except httpx.RequestError as exc:
            logger.error("razorpay_network_error", error=str(exc))
            raise HTTPException(status_code=502, detail="Could not reach Razorpay servers")
    elif (not is_prod) or settings.allow_demo_checkout:
        order_id = f"order_demo_{uuid.uuid4().hex[:14]}"
        key_id = "rzp_demo_bidkaro"
        is_demo_mode = True
        key_mode = "demo"
        logger.info("razorpay_demo_order_created", order_id=order_id, amount_inr=amount_inr)
    else:
        logger.warning("razorpay_blocked_unconfigured_production", tenant_id=str(user.tenant_id))
        raise HTTPException(
            status_code=503,
            detail="Live Razorpay payments are not configured yet on this server. Add RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET in Render Environment.",
        )

    tenant_res = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = tenant_res.scalar_one_or_none()
    user_res = await db.execute(select(User).where(User.id == user.user_id))
    u = user_res.scalar_one_or_none()
    buyer_gstin = await _get_tenant_gstin(db, user.tenant_id) if tenant else None

    payment_order = PaymentOrder(
        id=uuid.uuid4(),
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        plan_id=pack["plan_tier"],
        plan_name=pack["title"],
        order_id=order_id,
        receipt=receipt_id,
        amount_paise=amount_paise,
        amount_inr=int(round(amount_inr)),
        credits_to_grant=int(pack["credits"]),
        validity_days=int(pack.get("validity_days", 90)),
        currency="INR",
        mode="demo" if is_demo_mode else "razorpay",
        status="created",
        buyer_gstin=buyer_gstin,
        buyer_company=tenant.name if tenant else "Registered Contractor",
        metadata_jsonb={"requested_plan_id": body.plan_id, "key_mode": key_mode},
    )
    db.add(payment_order)
    await db.commit()

    return RazorpayOrderResponse(
        order_id=order_id,
        amount=amount_paise,
        amount_inr=amount_inr,
        currency="INR",
        key_id=key_id,
        plan_id=pack["plan_tier"],
        plan_title=pack["title"],
        credits=int(pack["credits"]),
        is_test_mode=is_demo_mode,
        is_live_gateway=not is_demo_mode,
        key_mode=key_mode,
        validity_days=int(pack.get("validity_days", 90)),
        prefill_name=u.display_name if u else None,
        prefill_email=u.email if u else None,
        company_name=tenant.name if tenant else None,
    )


@router.post("/razorpay/verify-payment")
async def verify_razorpay_payment(
    body: RazorpayVerifyRequest,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Verify Razorpay HMAC-SHA256 signature against persisted PaymentOrder,
    credit tenant wallet atomically, and dispatch tax invoice email via Brevo.
    """
    settings = get_settings()
    is_prod = settings.app_env.lower() == "production"

    order_res = await db.execute(
        select(PaymentOrder)
        .where(PaymentOrder.order_id == body.razorpay_order_id)
        .with_for_update()
    )
    order = order_res.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Payment order not found or expired")

    if order.tenant_id != user.tenant_id:
        raise HTTPException(status_code=403, detail="Payment order belongs to another workspace")

    tenant_res = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id).with_for_update())
    tenant = tenant_res.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    if order.status == "paid":
        return {
            "status": "success",
            "message": "Payment already processed",
            "idempotent": True,
            "new_balance": tenant.credit_balance,
            "plan_tier": tenant.plan_tier,
            "credits_added": order.credits_to_grant,
            "invoice_no": order.invoice_no,
            "payment_id": order.payment_id or body.razorpay_payment_id,
            "order_id": order.order_id,
            "amount_inr": order.amount_inr,
            "plan_title": order.plan_name,
            "payment_method": order.payment_method,
        }

    if not body.razorpay_payment_id or not body.razorpay_order_id:
        raise HTTPException(status_code=400, detail="Missing payment references")

    key_id = settings.razorpay_key_id.strip()
    key_secret = settings.razorpay_key_secret.strip()
    payment_method: str | None = "demo"

    if order.mode != "demo":
        if not key_secret:
            raise HTTPException(status_code=503, detail="Razorpay secret is not configured for verification")

        msg = f"{body.razorpay_order_id}|{body.razorpay_payment_id}"
        expected_sig = hmac.new(
            key_secret.encode("utf-8"),
            msg.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        if not hmac.compare_digest(expected_sig, body.razorpay_signature or ""):
            logger.error(
                "razorpay_signature_mismatch",
                order_id=body.razorpay_order_id,
                payment_id=body.razorpay_payment_id,
            )
            raise HTTPException(status_code=400, detail="Invalid Razorpay payment signature")

        payment_method = None
        if key_id and key_secret:
            try:
                async with httpx.AsyncClient(timeout=4.0) as client:
                    pay_res = await client.get(
                        f"https://api.razorpay.com/v1/payments/{body.razorpay_payment_id}",
                        auth=(key_id, key_secret),
                    )
                    if pay_res.status_code == 200:
                        pay_data = pay_res.json()
                        payment_method = pay_data.get("method")
                        rzp_status = pay_data.get("status")
                        rzp_amount = pay_data.get("amount")
                        if rzp_status == "failed":
                            order.status = "failed"
                            await db.commit()
                            raise HTTPException(status_code=400, detail="Payment failed at Razorpay gateway")
                        if rzp_amount is not None and int(rzp_amount) < order.amount_paise:
                            raise HTTPException(status_code=400, detail="Captured payment amount mismatch")
            except httpx.RequestError:
                pass
    else:
        if is_prod and not settings.allow_demo_checkout:
            raise HTTPException(status_code=403, detail="Demo checkout verification is disabled in production")

    idempotency_key = f"rzp-{body.razorpay_payment_id}"
    existing_tx = await db.execute(
        select(CreditLedgerEntry).where(CreditLedgerEntry.idempotency_key == idempotency_key)
    )
    if existing_tx.scalar_one_or_none():
        return {
            "status": "success",
            "message": "Payment already processed",
            "idempotent": True,
            "new_balance": tenant.credit_balance,
            "plan_tier": tenant.plan_tier,
            "credits_added": order.credits_to_grant,
            "invoice_no": order.invoice_no,
            "payment_id": body.razorpay_payment_id,
            "order_id": order.order_id,
            "amount_inr": order.amount_inr,
            "plan_title": order.plan_name,
            "payment_method": order.payment_method or payment_method,
        }

    now = datetime.utcnow()
    credits_to_add = int(order.credits_to_grant)
    amount_inr = float(order.amount_inr)
    expiry_date = now + timedelta(days=int(order.validity_days or 90))
    invoice_no = f"INV-{now.strftime('%Y%m')}-{uuid.uuid4().hex[:6].upper()}"

    tenant.credit_balance = (tenant.credit_balance or 0) + credits_to_add
    tenant.plan_tier = order.plan_id

    order.status = "paid"
    order.payment_id = body.razorpay_payment_id
    order.payment_method = payment_method
    order.invoice_no = invoice_no
    order.paid_at = now

    ledger_entry = CreditLedgerEntry(
        id=uuid.uuid4(),
        tenant_id=user.tenant_id,
        operation_type="razorpay_purchase",
        credits_delta=credits_to_add,
        cost_inr=amount_inr,
        expires_at=expiry_date,
        idempotency_key=idempotency_key,
    )
    db.add(ledger_entry)

    await log_audit_event(
        action="payments.razorpay_captured",
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        resource_type="credit_ledger",
        resource_id=str(ledger_entry.id),
        details={
            "razorpay_order_id": body.razorpay_order_id,
            "razorpay_payment_id": body.razorpay_payment_id,
            "credits_added": credits_to_add,
            "amount_inr": amount_inr,
            "new_balance": tenant.credit_balance,
            "invoice_no": invoice_no,
            "plan_tier": tenant.plan_tier,
            "payment_method": payment_method,
            "mode": order.mode,
        },
        request=request,
        db=db,
    )

    await db.commit()
    await db.refresh(tenant)

    try:
        user_res = await db.execute(select(User).where(User.id == user.user_id))
        u = user_res.scalar_one_or_none()
        if u and u.email:
            email_svc = get_email_service()
            await email_svc.send_payment_success_invoice(
                to_email=u.email,
                company_name=tenant.name,
                plan_name=order.plan_name,
                credits_added=credits_to_add,
                amount_inr=amount_inr,
                payment_id=body.razorpay_payment_id,
                order_id=body.razorpay_order_id,
                invoice_no=invoice_no,
                tenant_id=tenant.id,
            )
    except Exception as exc:
        logger.warning("payment_invoice_email_failed", error=str(exc))

    return {
        "status": "success",
        "idempotent": False,
        "new_balance": tenant.credit_balance,
        "plan_tier": tenant.plan_tier,
        "credits_added": credits_to_add,
        "invoice_no": invoice_no,
        "payment_id": body.razorpay_payment_id,
        "order_id": body.razorpay_order_id,
        "amount_inr": order.amount_inr,
        "plan_title": order.plan_name,
        "payment_method": payment_method,
        "expires_at": expiry_date.isoformat(),
    }


@router.get("/invoice/{invoice_no}")
async def get_tax_invoice_details(
    invoice_no: str,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Retrieve GST tax invoice breakdown (SAC 998313) from the persisted PaymentOrder
    for the invoice number, or active plan preview when requested for legacy entries.
    """
    tenant_res = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = tenant_res.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    user_res = await db.execute(select(User).where(User.id == user.user_id))
    u = user_res.scalar_one_or_none()

    order_res = await db.execute(
        select(PaymentOrder).where(
            PaymentOrder.invoice_no == invoice_no,
            PaymentOrder.tenant_id == user.tenant_id,
        )
    )
    order = order_res.scalar_one_or_none()

    if order:
        amount_inr = float(order.amount_inr)
        plan_title = order.plan_name
        credits_added = order.credits_to_grant
        invoice_dt = order.paid_at or order.created_at
        buyer_gstin = order.buyer_gstin or await _get_tenant_gstin(db, user.tenant_id)
        payment_ref = order.payment_id
        order_ref = order.order_id
        payment_method = order.payment_method
    else:
        pack = PACK_CONFIG.get(tenant.plan_tier or "growth_pack", PACK_CONFIG["growth_pack"])
        amount_inr = float(pack["price_inr"])
        plan_title = pack["title"]
        credits_added = int(pack["credits"])
        invoice_dt = datetime.utcnow()
        buyer_gstin = await _get_tenant_gstin(db, user.tenant_id)
        payment_ref = None
        order_ref = None
        payment_method = None

    base_taxable = round(amount_inr / 1.18, 2)
    cgst = round((amount_inr - base_taxable) / 2, 2)
    sgst = round((amount_inr - base_taxable) / 2, 2)

    return {
        "invoice_no": invoice_no,
        "invoice_date": invoice_dt.strftime("%d %B %Y"),
        "sac_code": "998313",
        "service_description": f"BidKaro AI Procurement Intelligence Platform - {plan_title}",
        "credits_added": credits_added,
        "payment_id": payment_ref,
        "order_id": order_ref,
        "payment_method": payment_method,
        "seller": {
            "name": "BidKaro Technologies Private Limited",
            "gstin": "07AABCB1234F1Z5",
            "address": "DLF Cyber City, Tower B, Gurugram, Haryana 122002, India",
            "state_code": "07",
        },
        "buyer": {
            "name": order.buyer_company if order and order.buyer_company else tenant.name,
            "email": u.email if u else "",
            "gstin": buyer_gstin or "Unregistered / Not Provided",
            "tenant_id": str(tenant.id),
        },
        "financials": {
            "currency": "INR",
            "taxable_amount": base_taxable,
            "cgst_rate_pct": 9.0,
            "cgst_amount": cgst,
            "sgst_rate_pct": 9.0,
            "sgst_amount": sgst,
            "total_gst_amount": round(cgst + sgst, 2),
            "total_invoice_amount": amount_inr,
        },
        "payment_status": "PAID",
        "place_of_supply": "Haryana (07)",
        "reverse_charge_applicable": False,
    }


@router.post("/razorpay/webhook")
async def razorpay_webhook(
    request: Request,
    x_razorpay_signature: str = Header(None, alias="X-Razorpay-Signature"),
    db: AsyncSession = Depends(get_db),
):
    """
    Asynchronous server-to-server webhook from Razorpay for captured/failed payments.
    Fails closed when webhook secret is configured with invalid signature or missing in production.
    """
    settings = get_settings()
    webhook_secret = settings.razorpay_webhook_secret.strip()
    is_prod = settings.app_env.lower() == "production"

    if not webhook_secret:
        if is_prod and not settings.allow_demo_checkout:
            raise HTTPException(status_code=503, detail="Razorpay webhook secret is not configured")

    body_bytes = await request.body()

    if webhook_secret:
        expected_sig = hmac.new(
            webhook_secret.encode("utf-8"),
            body_bytes,
            hashlib.sha256,
        ).hexdigest()

        if not x_razorpay_signature or not hmac.compare_digest(expected_sig, x_razorpay_signature):
            raise HTTPException(status_code=400, detail="Invalid webhook signature")

    import json
    try:
        payload = json.loads(body_bytes.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    event = payload.get("event")
    logger.info("razorpay_webhook_event_received", event=event)

    payment_entity = payload.get("payload", {}).get("payment", {}).get("entity", {})
    rzp_order_id = payment_entity.get("order_id")
    payment_id = payment_entity.get("id")
    payment_method = payment_entity.get("method")

    if event == "payment.failed" and rzp_order_id:
        order_res = await db.execute(select(PaymentOrder).where(PaymentOrder.order_id == rzp_order_id))
        order = order_res.scalar_one_or_none()
        if order and order.status == "created":
            order.status = "failed"
            order.payment_id = payment_id
            order.payment_method = payment_method
            await db.commit()
        return {"status": "received", "event": event}

    if event in ("payment.captured", "order.paid") and payment_id:
        try:
            idempotency_key = f"rzp-{payment_id}"
            existing = await db.execute(
                select(CreditLedgerEntry).where(CreditLedgerEntry.idempotency_key == idempotency_key)
            )
            if existing.scalar_one_or_none():
                return {"status": "received", "idempotent": True}

            order = None
            if rzp_order_id:
                order_res = await db.execute(
                    select(PaymentOrder).where(PaymentOrder.order_id == rzp_order_id).with_for_update()
                )
                order = order_res.scalar_one_or_none()

            if order:
                paid_paise = payment_entity.get("amount")
                if paid_paise is not None and int(paid_paise) < order.amount_paise:
                    logger.error("razorpay_webhook_underpayment", order_id=rzp_order_id, paid=paid_paise, expected=order.amount_paise)
                    return {"status": "ignored", "reason": "underpayment"}
                t_id = order.tenant_id
                credits_to_add = int(order.credits_to_grant)
                amount_inr = float(order.amount_inr)
                plan_tier = order.plan_id
                validity_days = int(order.validity_days or 90)
            else:
                notes = payment_entity.get("notes", {})
                tenant_id_str = notes.get("tenant_id")
                plan_id = notes.get("plan_id")
                if not (tenant_id_str and plan_id):
                    return {"status": "received"}
                t_id = uuid.UUID(tenant_id_str)
                pack = await _resolve_plan_pack(db, plan_id)
                if not pack:
                    return {"status": "received"}
                credits_to_add = int(pack["credits"])
                amount_inr = float(pack["price_inr"])
                plan_tier = pack["plan_tier"]
                validity_days = int(pack.get("validity_days", 90))

            tenant_res = await db.execute(select(Tenant).where(Tenant.id == t_id).with_for_update())
            tenant = tenant_res.scalar_one_or_none()
            if tenant:
                now = datetime.utcnow()
                expiry_date = now + timedelta(days=validity_days)
                invoice_no = f"INV-{now.strftime('%Y%m')}-{uuid.uuid4().hex[:6].upper()}"
                tenant.credit_balance = (tenant.credit_balance or 0) + credits_to_add
                tenant.plan_tier = plan_tier
                if order:
                    order.status = "paid"
                    order.payment_id = payment_id
                    order.payment_method = payment_method
                    order.invoice_no = order.invoice_no or invoice_no
                    order.paid_at = now
                entry = CreditLedgerEntry(
                    id=uuid.uuid4(),
                    tenant_id=t_id,
                    operation_type="razorpay_webhook",
                    credits_delta=credits_to_add,
                    cost_inr=amount_inr,
                    expires_at=expiry_date,
                    idempotency_key=idempotency_key,
                )
                db.add(entry)
                await log_audit_event(
                    action="payments.razorpay_webhook_captured",
                    tenant_id=t_id,
                    resource_type="credit_ledger",
                    resource_id=str(entry.id),
                    details={
                        "razorpay_order_id": rzp_order_id,
                        "razorpay_payment_id": payment_id,
                        "credits_added": credits_to_add,
                        "amount_inr": amount_inr,
                        "payment_method": payment_method,
                    },
                    db=db,
                )
                await db.commit()
                logger.info("razorpay_webhook_processed_successfully", payment_id=payment_id)
        except Exception as e:
            logger.error("razorpay_webhook_processing_error", error=str(e))

    return {"status": "received"}



