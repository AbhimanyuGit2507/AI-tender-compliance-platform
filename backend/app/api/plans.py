"""
BidKaro — Plans, Pricing & Credit Ledger Router
GET /api/plans         — Outcome-oriented tender packs (₹199, ₹499, ₹999)
GET /api/plans/credits — Current tenant credits & AI spend ledger
"""
import hashlib
import hmac
import uuid
from datetime import datetime

import httpx
import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limiter import rate_limiter
from app.core.security import CurrentUser, get_current_user, get_manager
from app.models import (
    CompanyFact,
    CreditLedgerEntry,
    PaymentOrder,
    SubscriptionPlan,
    Tenant,
    User,
)
from app.schemas.schemas import CreditBalanceResponse, LedgerPage, PlanTier
from app.services.credit_lots import CREDIT_DAYS
from app.services import credits as credits_svc
from app.services import open_orders
from app.services.audit_service import log_audit_event
from app.services.credits import STAGE_CREDIT_COSTS  # noqa: F401  (re-export for legacy imports)
from app.services.email.receipts import send_receipt_once
from app.services.scheduler import now_ist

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
    "annual": "annual_alerts",
    "annual_alerts": "annual_alerts",
    "language_single": "language_single",
    "language_growth": "language_growth",
    "language_pro": "language_pro",
}


VALIDITY_COPY = "Credits valid for 12 months"
CREDIT_VALIDITY_DAYS = CREDIT_DAYS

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
        validity_days=CREDIT_VALIDITY_DAYS,
        features=[
            "100 credits: read, eligibility check and bid file for one tender",
            VALIDITY_COPY,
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
        validity_days=CREDIT_VALIDITY_DAYS,
        features=[
            "500 credits: about 5 tenders end to end (~₹100/tender)",
            VALIDITY_COPY,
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
        validity_days=CREDIT_VALIDITY_DAYS,
        features=[
            "1,500 credits: about 15 tenders end to end (~₹67/tender)",
            VALIDITY_COPY,
        ],
    ),
    PlanTier(
        tier_id="annual_alerts",
        name="Annual Alerts & Discovery Pass",
        price_inr=4999,
        tender_credits=5,
        credits=500,
        badge="Annual Pass",
        effective_per_tender=100,
        is_popular=False,
        validity_days=CREDIT_VALIDITY_DAYS,
        features=[
            f"{credits_svc.PASS_SEARCHES} tender searches a day with Email & WhatsApp alerts for 12 months",
            "500 bonus AI tender credits included (about 5 tenders end to end)",
            VALIDITY_COPY,
        ],
    ),
]


def _language_pack(tier_id: str, base: PlanTier, name: str) -> PlanTier:
    """A pack for the same number of tenders in Indian languages: 20% more credits, 20% more to pay."""
    percent = credits_svc.LANGUAGE_EXTRA_PERCENT
    price, amount = -(-base.price_inr * (100 + percent) // 100), base.credits * (100 + percent) // 100
    count = base.tender_credits
    return PlanTier(
        tier_id=tier_id, name=name, price_inr=price, tender_credits=count, credits=amount, badge="Indian languages",
        effective_per_tender=round(price / count), validity_days=CREDIT_VALIDITY_DAYS, language_pack=True,
        features=[
            f"{amount:,} credits: {'one tender' if count == 1 else f'about {count} tenders'} in Hindi, Marathi, Gujarati or 8 more languages, end to end",
            "The same credits work for English tenders too",
            VALIDITY_COPY,
        ])


LANGUAGE_PLANS: list[PlanTier] = [
    _language_pack("language_single", PLANS[0], "Language Single Tender Pass"),
    _language_pack("language_growth", PLANS[1], "Language 5-Tender Pack"),
    _language_pack("language_pro", PLANS[2], "Language 15-Tender Pack"),
]
LANGUAGE_PLAN_IDS = {p.tier_id for p in LANGUAGE_PLANS}


async def _language_plans(db: AsyncSession) -> list[PlanTier]:
    """The built-in language packs, except those an admin took over with a row of the same id (active or switched off)."""
    known = set((await db.execute(select(SubscriptionPlan.id).where(SubscriptionPlan.id.in_(LANGUAGE_PLAN_IDS)))).scalars().all())
    return [p for p in LANGUAGE_PLANS if p.tier_id not in known]


@router.get("", response_model=list[PlanTier])
async def list_plans(languages: bool = Query(False), db: AsyncSession = Depends(get_db)):
    """
    List all available outcome-oriented tender packs (dynamically backed by database). `languages=true` adds the packs for
    tenders in Indian languages; the public pricing page does not ask for them.
    """
    res = await db.execute(
        select(SubscriptionPlan)
        .where(SubscriptionPlan.is_active == True)
        .order_by(SubscriptionPlan.sort_order)
    )
    db_plans = res.scalars().all()
    if db_plans:
        out: list[PlanTier] = []
        for p in db_plans:
            norm_credits = int(p.credits)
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
                    validity_days=CREDIT_VALIDITY_DAYS,
                    language_pack=p.id in LANGUAGE_PLAN_IDS,
                    features=p.features or [],
                )
            )
    else:
        out = list(PLANS)
    if languages:
        out = out + await _language_plans(db)
    else:
        out = [p for p in out if not p.language_pack]
    return [p.model_copy(update={"alerts": credits_svc.alerts_of_pack(p.tier_id, p.credits)}) for p in out]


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

    # Credits returned to a pack that has expired stay, but have no date left to name.
    first_out = next((lot for lot in await credits_svc.open_lots(db, user.tenant_id) if lot.expires_at > datetime.utcnow()), None)
    pass_until = await credits_svc.entitled_until(db, user.tenant_id, credits_svc.UNLIMITED_ALERTS)

    return CreditBalanceResponse(
        tenant_id=tenant.id,
        plan_tier=tenant.plan_tier,
        available_credits=tenant.credit_balance,
        total_ai_spend_inr=round(float(total_spend), 4),
        costs={k: v for k, v in credits_svc.PRODUCT_COSTS.items() if k != "language"},
        language_costs=credits_svc.language_costs(),
        daily_free_available=await credits_svc.daily_free_available(db, user.tenant_id),
        company_doc_reads_used=await credits_svc.company_doc_reads_used(db, user.tenant_id),
        company_doc_reads_limit=get_settings().company_doc_reads_per_day,
        expires_at=first_out.expires_at.isoformat() + "Z" if first_out else None,
        expiring_credits=first_out.remaining if first_out else 0,
        annual_pass={"active": pass_until is not None, "expires_at": pass_until.isoformat() + "Z" if pass_until else None},
        welcome_credits_waiting=await credits_svc.welcome_credits_waiting(db, user.user_id, user.tenant_id),
        credits_owed=await credits_svc.credits_owed(db, user.tenant_id),
    )


@router.get("/credits/ledger", response_model=LedgerPage)
async def get_credit_ledger(
    page: int = Query(1, ge=1, le=100_000),
    page_size: int = Query(25, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Paginated credit history, newest first, with the balance after each row."""
    return await credits_svc.ledger_page(db, user.tenant_id, page, page_size)


@router.post("/top-up", status_code=410)
async def top_up_credits():
    """Retired: admin credit changes go through POST /api/admin/tenants/{id}/credits (credits.admin_adjust)."""
    raise HTTPException(status_code=410, detail={"code": "use_admin_credits"})


@router.post("/consume", status_code=410)
async def consume_credits():
    """Removed: billable stages are charged server-side by the endpoints themselves (credits.charge)."""
    raise HTTPException(status_code=410, detail={"code": "endpoint_removed"})


# Low-credit and credit-expiry emails are lifecycle flows (PLAN-4 Phase B), never user-triggered routes.


# ── Razorpay Payment Gateway Endpoints ─────────────────────────────────────

# Every id a pack can be bought by (its own and its aliases), from PLANS above.
PACK_CONFIG: dict[str, dict] = {
    alias: {"title": p.name, "plan_tier": p.tier_id, "price_inr": float(p.price_inr), "credits": p.credits,
            "validity_days": p.validity_days}
    for p in [*PLANS, *LANGUAGE_PLANS] for alias, tier_id in _PLAN_ALIAS_MAP.items() if tier_id == p.tier_id
}


async def _resolve_plan_pack(db: AsyncSession, raw_plan_id: str) -> dict | None:
    """DB packs are authoritative; the code PACK_CONFIG is used only when the DB has no active pack."""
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
                "credits": int(db_plan.credits),
                "validity_days": CREDIT_VALIDITY_DAYS,
            }
    if canonical_id in LANGUAGE_PLAN_IDS:
        return PACK_CONFIG[canonical_id]  # built in until an admin saves a row with this id
    active_db_packs = (await db.execute(
        select(func.count()).select_from(SubscriptionPlan).where(SubscriptionPlan.is_active == True)  # noqa: E712
    )).scalar_one()
    if active_db_packs:
        return None
    return PACK_CONFIG.get(clean_id) or PACK_CONFIG.get(canonical_id)


def _demo_checkout_allowed() -> bool:
    """Demo (fake) orders and their verification exist only on a development server that opts in."""
    settings = get_settings()
    return settings.app_env == "development" and bool(settings.allow_demo_checkout)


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
    validity_days: int = 365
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

    if configured:
        mode = "test" if key_id.startswith("rzp_test_") else "live"
    elif _demo_checkout_allowed():
        mode = "demo"
    else:
        mode = "unconfigured"

    return {
        "configured": configured,
        "mode": mode,
        "webhook_configured": bool(webhook_secret),
        "demo_allowed": _demo_checkout_allowed(),
        "checkout_flow": "modal_upi_first",
        "quick_methods": ["upi_qr", "upi_intent", "card", "netbanking", "wallet"],
    }


@router.post("/razorpay/create-order", response_model=RazorpayOrderResponse)
async def create_razorpay_order(
    body: RazorpayOrderRequest,
    user: CurrentUser = Depends(get_manager),
    db: AsyncSession = Depends(get_db),
):
    """
    Create an authoritative Razorpay order bound to a persisted PaymentOrder row.
    Fails closed when Razorpay keys are unconfigured, except on a development server with allow_demo_checkout.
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
    elif _demo_checkout_allowed():
        order_id = f"order_demo_{uuid.uuid4().hex[:14]}"
        key_id = "rzp_demo_bidkaro"
        is_demo_mode = True
        key_mode = "demo"
        logger.info("razorpay_demo_order_created", order_id=order_id, amount_inr=amount_inr)
    else:
        logger.warning("razorpay_blocked_unconfigured_production", tenant_id=str(user.tenant_id))
        raise HTTPException(
            status_code=503,
            detail="Online payments are switched off right now. Email support@bidbharo.com and we will help you.",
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
        validity_days=int(pack.get("validity_days", CREDIT_VALIDITY_DAYS)),
        currency="INR",
        mode="demo" if is_demo_mode else "razorpay",
        status="created",
        buyer_gstin=buyer_gstin,
        buyer_company=(tenant.name if tenant else "") or (u.display_name if u else None) or "Registered Contractor",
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
        validity_days=int(pack.get("validity_days", CREDIT_VALIDITY_DAYS)),
        prefill_name=u.display_name if u else None,
        prefill_email=u.email if u else None,
        company_name=tenant.name if tenant else None,
    )


async def _verify_pending(db: AsyncSession, order: PaymentOrder, payment_id: str) -> JSONResponse:
    """The signature is good, so the payment exists: remember it, and the open-order job asks about it until it is captured."""
    order.payment_id = payment_id
    await db.commit()
    return JSONResponse(status_code=202, content={
        "status": "pending",
        "order_id": order.order_id,
        "message": "We could not confirm the payment with Razorpay yet. Credits are added as soon as it is confirmed.",
    })


@router.post("/razorpay/verify-payment")
async def verify_razorpay_payment(
    body: RazorpayVerifyRequest,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Verify Razorpay HMAC-SHA256 signature against persisted PaymentOrder,
    credit tenant wallet atomically, and dispatch payment invoice email via Brevo.
    """
    settings = get_settings()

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
        await send_receipt_once(db, order)  # no-op when the webhook already sent it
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
            raise HTTPException(status_code=503, detail="We could not check this payment right now. If money left your account, the credits are added on their own.")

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
                    if pay_res.status_code != 200:
                        logger.warning("razorpay_payment_fetch_failed", status=pay_res.status_code,
                                       order_id=body.razorpay_order_id)
                        return await _verify_pending(db, order, body.razorpay_payment_id)
                    if pay_res.status_code == 200:
                        pay_data = pay_res.json()
                        payment_method = pay_data.get("method")
                        rzp_status = pay_data.get("status")
                        rzp_amount = pay_data.get("amount")
                        if rzp_status == "refunded":
                            raise HTTPException(status_code=400, detail={
                                "code": "payment_refunded", "message": "This payment was refunded, so no credits were added."})
                        if rzp_status == "failed":
                            order.status = "failed"
                            await db.commit()
                            raise HTTPException(status_code=400, detail="Payment failed at Razorpay gateway")
                        if rzp_amount is not None and int(rzp_amount) < order.amount_paise:
                            raise HTTPException(status_code=400, detail="Captured payment amount mismatch")
                        if rzp_status != "captured":  # "authorized" is only a hold: the money is not ours yet
                            return await _verify_pending(db, order, body.razorpay_payment_id)
            except httpx.RequestError as exc:
                # Never credit an unconfirmed payment: the webhook (or the next verify) settles it.
                logger.warning("razorpay_payment_fetch_error", error=str(exc), order_id=body.razorpay_order_id)
                return await _verify_pending(db, order, body.razorpay_payment_id)
    else:
        if not _demo_checkout_allowed():
            raise HTTPException(status_code=403, detail="Demo checkout verification is disabled on this server")

    settled = await credits_svc.settle_purchase(db, order, body.razorpay_payment_id, payment_method, "razorpay_purchase")
    if settled is None:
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

    await log_audit_event(
        action="payments.razorpay_captured",
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        resource_type="credit_ledger",
        resource_id=str(settled.ledger_id),
        details={
            "razorpay_order_id": body.razorpay_order_id,
            "razorpay_payment_id": body.razorpay_payment_id,
            "credits_added": order.credits_to_grant,
            "amount_inr": float(order.amount_inr),
            "new_balance": settled.balance,
            "invoice_no": order.invoice_no,
            "plan_tier": order.plan_id,
            "payment_method": payment_method,
            "mode": order.mode,
        },
        request=request,
        db=db,
    )

    await db.commit()
    await db.refresh(tenant)

    await send_receipt_once(db, order)  # exactly once per order, shared with the webhook

    return {
        "status": "success",
        "idempotent": False,
        "new_balance": tenant.credit_balance,
        "plan_tier": tenant.plan_tier,
        "credits_added": order.credits_to_grant,
        "invoice_no": order.invoice_no,
        "payment_id": body.razorpay_payment_id,
        "order_id": body.razorpay_order_id,
        "amount_inr": order.amount_inr,
        "plan_title": order.plan_name,
        "payment_method": payment_method,
        "expires_at": settled.expires_at.isoformat(),
    }


@router.get("/invoice/{invoice_no}")
async def get_tax_invoice_details(
    invoice_no: str,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Retrieve payment invoice details from the persisted PaymentOrder.
    BidBharo is not currently GST-registered, so invoices do not charge or split GST.
    """
    tenant_res = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = tenant_res.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    order_res = await db.execute(
        select(PaymentOrder).where(
            PaymentOrder.invoice_no == invoice_no,
            PaymentOrder.tenant_id == user.tenant_id,
        )
    )
    order = order_res.scalar_one_or_none()

    if order is None:
        raise HTTPException(status_code=404, detail={"code": "invoice_not_found"})
    u = await db.get(User, order.user_id) if order.user_id else None  # who paid, not who is looking

    amount_inr = float(order.amount_inr)
    plan_title = order.plan_name
    credits_added = order.credits_to_grant
    invoice_dt = order.paid_at or order.created_at
    payment_ref = order.payment_id
    order_ref = order.order_id
    payment_method = order.payment_method

    s = get_settings()
    gst_on = bool(getattr(s, "seller_gst_enabled", False) and getattr(s, "seller_gstin", "").strip())
    if gst_on:
        subtotal = round(amount_inr / 1.18, 2)
        gst_amt = round(amount_inr - subtotal, 2)
        seller = {
            "name": s.seller_legal_name or "BidBharo",
            "email": "support@bidbharo.com",
            "gstin": s.seller_gstin.strip(),
            "address": s.seller_address or "",
            "sac_code": s.seller_sac_code or "998313",
        }
        financials = {
            "currency": "INR",
            "subtotal_amount": subtotal,
            "gst_applicable": True,
            "gst_rate_pct": 18,
            "gst_amount": gst_amt,
            "total_invoice_amount": amount_inr,
        }
        inv_type = "TAX INVOICE"
        note = "GST inclusive at 18% (SAC " + (s.seller_sac_code or "998313") + ")."
    else:
        seller = {
            "name": "BidBharo",
            "email": "support@bidbharo.com",
        }
        financials = {
            "currency": "INR",
            "subtotal_amount": amount_inr,
            "gst_applicable": False,
            "total_invoice_amount": amount_inr,
        }
        inv_type = "INVOICE"
        note = "No GST is charged on this invoice."

    return {
        "invoice_no": invoice_no,
        "invoice_type": inv_type,
        "invoice_date": now_ist(invoice_dt).strftime("%d %B %Y"),
        "service_description": f"BidBharo AI Tender Documentation Platform - {plan_title}",
        "credits_added": credits_added,
        "payment_id": payment_ref,
        "order_id": order_ref,
        "payment_method": payment_method,
        "seller": seller,
        "buyer": {
            "name": order.buyer_company or tenant.name,
            "email": u.email if u else "",
            "tenant_id": str(tenant.id),
        },
        "financials": financials,
        "payment_status": "PAID",
        "note": note,
    }


@router.post("/razorpay/check-open", dependencies=[Depends(rate_limiter(max_requests=30, window_seconds=600, key_prefix="check_open"))])
async def check_open_orders(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """After the payment window closed without an answer: ask Razorpay whether this company's money arrived."""
    settled = await open_orders.settle_open_orders(user.tenant_id, days=2)
    return {"credited": settled, "credit_balance": (await db.execute(select(Tenant.credit_balance).where(Tenant.id == user.tenant_id))).scalar_one()}


@router.post("/razorpay/webhook")
async def razorpay_webhook(
    request: Request,
    x_razorpay_signature: str = Header(None, alias="X-Razorpay-Signature"),
    db: AsyncSession = Depends(get_db),
):
    """
    Asynchronous server-to-server webhook from Razorpay for captured/failed payments.
    Always requires a valid signature (503 if the secret is unset). Credits only via an existing PaymentOrder.
    """
    settings = get_settings()
    webhook_secret = settings.razorpay_webhook_secret.strip()

    # Always fail closed: an unsigned webhook could mint credits for anyone.
    if not webhook_secret:
        raise HTTPException(status_code=503, detail="Razorpay webhook secret is not configured")

    body_bytes = await request.body()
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
    logger.info("razorpay_webhook_event_received", rzp_event=event)

    payment_entity = payload.get("payload", {}).get("payment", {}).get("entity", {})
    rzp_order_id = payment_entity.get("order_id")
    payment_id = payment_entity.get("id")
    payment_method = payment_entity.get("method")

    if event == "payment.failed" and rzp_order_id:
        order_res = await db.execute(select(PaymentOrder).where(PaymentOrder.order_id == rzp_order_id).with_for_update())
        order = order_res.scalar_one_or_none()
        if order and order.status == "created":
            order.status = "failed"
            order.payment_id = payment_id
            order.payment_method = payment_method
            await db.commit()
        return {"status": "received", "event": event}

    if event in ("payment.captured", "order.paid") and payment_id:
        try:
            if not rzp_order_id:
                return {"status": "ignored", "reason": "no_order_id"}
            order_res = await db.execute(
                select(PaymentOrder).where(PaymentOrder.order_id == rzp_order_id).with_for_update()
            )
            order = order_res.scalar_one_or_none()
            # Credit only against a PaymentOrder we created; never trust payload notes.
            if not order:
                logger.warning("razorpay_webhook_unknown_order", order_id=rzp_order_id)
                return {"status": "ignored", "reason": "unknown_order"}
            if order.status == "paid":
                await send_receipt_once(db, order)
                return {"status": "received", "idempotent": True}
            paid_paise = payment_entity.get("amount")
            if paid_paise is None or int(paid_paise) < order.amount_paise:
                logger.error("razorpay_webhook_underpayment", order_id=rzp_order_id, paid=paid_paise, expected=order.amount_paise)
                return {"status": "ignored", "reason": "underpayment"}
            settled = await credits_svc.settle_purchase(db, order, payment_id, payment_method, "razorpay_webhook")
            if settled is None:
                return {"status": "received", "idempotent": True}
            await log_audit_event(
                action="payments.razorpay_webhook_captured",
                tenant_id=order.tenant_id,
                resource_type="credit_ledger",
                resource_id=str(settled.ledger_id),
                details={
                    "razorpay_order_id": rzp_order_id,
                    "razorpay_payment_id": payment_id,
                    "credits_added": order.credits_to_grant,
                    "amount_inr": float(order.amount_inr),
                    "payment_method": payment_method,
                },
                db=db,
            )
            await db.commit()
            logger.info("razorpay_webhook_processed_successfully", payment_id=payment_id)
            await send_receipt_once(db, order)
        except HTTPException:
            raise
        except Exception as e:
            await _webhook_failed(db, e, payment_id)

    if event in _REVERSAL_EVENTS:
        kind, entity_name = _REVERSAL_EVENTS[event]
        entity = payload.get("payload", {}).get(entity_name, {}).get("entity", {})
        ref, reversed_payment, amount = entity.get("id"), entity.get("payment_id"), entity.get("amount")
        if not ref or not reversed_payment or not amount:
            return {"status": "ignored", "reason": "incomplete_event"}
        give_back = event in ("payment.dispute.won", "refund.failed") or (
            event == "payment.dispute.closed" and not entity.get("amount_deducted"))
        try:
            apply = credits_svc.return_reversal if give_back else credits_svc.reverse_payment
            reversal = await apply(db, ref, kind, reversed_payment, int(amount))
            await log_audit_event(
                action=f"payments.{event}", tenant_id=reversal.tenant_id, resource_type="payment_reversal",
                resource_id=str(reversal.id),
                details={"ref": ref, "razorpay_payment_id": reversed_payment, "amount_paise": int(amount),
                         "status": reversal.status, "credits_taken": reversal.credits_taken,
                         "credits_owed": reversal.credits_owed},
                db=db,
            )
            await db.commit()
        except Exception as e:
            await _webhook_failed(db, e, reversed_payment)

    return {"status": "received"}


# Razorpay event -> (reversal kind, payload entity). refund.created is only a request: the money moves on
# refund.processed. A dispute holds the credits from the day it is opened until it is won.
_REVERSAL_EVENTS = {
    "refund.processed": ("refund", "refund"),
    "refund.failed": ("refund", "refund"),
    "payment.dispute.created": ("dispute", "dispute"),
    "payment.dispute.lost": ("dispute", "dispute"),
    "payment.dispute.won": ("dispute", "dispute"),
    "payment.dispute.closed": ("dispute", "dispute"),
}


async def _webhook_failed(db: AsyncSession, exc: Exception, payment_id: str) -> None:
    """500 makes Razorpay retry; every ledger key is unique, so a retry never credits or debits twice."""
    await db.rollback()
    logger.error("razorpay_webhook_processing_error", error=str(exc), payment_id=payment_id)
    raise HTTPException(status_code=500, detail={"code": "webhook_processing_failed"})
