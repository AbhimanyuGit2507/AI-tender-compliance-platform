"""
BidBharo — Server-side credit metering.

Every billable action is decided here, never by the client:
  charge()          atomic debit + ledger row (idempotent per tender for one-time stages)
  refund()          reverses one prior debit exactly once
  unlocked_stages() which product stages are paid for each tender

Ledger idempotency keys (unique column):
  debit:{tenant}:{tender}:{stage}   one-time tender stage debit (same format as legacy /plans/consume); stage
                                    language_read is the extra for a notice in an Indian language
  daily-free:{tenant}:{YYYY-MM-DD}  daily free stage1 pass marker (IST day)
  refunded:{ledger_id}              a debit row is re-keyed to this once refunded (re-opens the stage)
  refund:{ledger_id}                the refund row itself (guarantees a single refund per debit)
  signup-bonus:{tenant}             the one signup bonus, granted after email verification
  adm:{tenant}:{client_key}         one admin adjustment (client-supplied key; a replay returns the original)
  docs:{tenant}:{irn}               one-time unlock of a live tender's documents (10 credits)
  itr-trial:{tenant}:{n}            one of the lifetime free ITR imports of a tenant that never bought credits
  itr-trial-returned:{ledger_id}    a free import given back after a failed read (limited, frees slot n)
  rzp-{payment}                     the credits of one captured payment
  reversal:{gateway_ref}            credits taken back for a refund or dispute (gateway refund / dispute id)
  reversal-returned:{gateway_ref}   those credits given back (dispute won, refund failed)
  expiry:{lot}                      what was unused of a top-up when it expired
  closed:{tenant}                   what was unused when the owner deleted the account
  transfer-out:{transfer}:{lot}     credits moved to another company of the same owner; transfer-in: the other side

In daily-free and itr-trial keys, {tenant} is the company whose free allowances apply (allowance_scope): companies
added by one person share them.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import structlog
from fastapi import HTTPException
from sqlalchemy import delete, func, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AlertUse,
    CreditLedgerEntry,
    Notification,
    PaymentOrder,
    PaymentReversal,
    Tenant,
    Tender,
    TenantEntitlement,
    User,
)
from app.services.credit_lots import Lot, replay
from app.services.memberships import allowance_scope, role_in, works_in

logger = structlog.get_logger(__name__)

STAGE_CREDIT_COSTS: dict[str, int] = {
    "stage1_screening": 15,
    "stage2_eligibility": 25,
    "stage3_compile": 60,
    "rag_query": 1,
    "audit_review": 5,
    "boq_export": 5,
    "documents_unlock": 10,  # download a live tender's files; counts toward its read
    "language_read": 3,  # reading a notice in an Indian language: 20% of the read
    "mock_committee": 25,  # optional experimental AI upsell readout (gated by ENABLE_EXPERIMENTAL_AI)
}
ONE_TIME_TENDER_STAGES = {"stage1_screening", "stage2_eligibility", "stage3_compile", "language_read"}

# A tender read in an Indian language costs this much more in each of its paid stages. The read's part is a charge of
# its own (language_read): it is agreed to by itself, and it is what tells the later stages to add theirs.
LANGUAGE_EXTRA_PERCENT = 20
LANGUAGE_PRICED_STAGES = {"stage2_eligibility", "stage3_compile"}

# Product-facing names used by the frontend.
PRODUCT_STAGES: dict[str, str] = {
    "read": "stage1_screening",
    "eligibility": "stage2_eligibility",
    "bid_file": "stage3_compile",
    "question": "rag_query",
    "documents": "documents_unlock",
    "language": "language_read",
}
STAGE_TO_PRODUCT = {v: k for k, v in PRODUCT_STAGES.items()}
PRODUCT_COSTS = {name: STAGE_CREDIT_COSTS[stage] for name, stage in PRODUCT_STAGES.items()}

IST = timezone(timedelta(hours=5, minutes=30))


@dataclass
class ChargeResult:
    stage: str
    cost: int
    balance: int
    idempotent: bool = False
    daily_pass_used: bool = False
    ledger_id: uuid.UUID | None = None


def _resolve_stage(stage_key: str) -> str:
    key = (stage_key or "").strip().lower()
    key = PRODUCT_STAGES.get(key, key)
    if key not in STAGE_CREDIT_COSTS:
        raise HTTPException(status_code=400, detail=f"Unknown billable stage: {stage_key}")
    return key


def _debit_key(tenant_id, tender_id, stage: str) -> str:
    return f"debit:{tenant_id}:{tender_id}:{stage}"


def _daily_key(scope_id) -> str:
    return f"daily-free:{scope_id}:{datetime.now(IST).strftime('%Y-%m-%d')}"


def _allowance_family(scope_id):
    """Every company that shares one set of free allowances."""
    return select(Tenant.id).where(func.coalesce(Tenant.allowance_tenant_id, Tenant.id) == scope_id)


async def _balance(db: AsyncSession, tenant_id) -> int:
    res = await db.execute(select(Tenant.credit_balance).where(Tenant.id == tenant_id))
    bal = res.scalar_one_or_none()
    if bal is None:
        raise HTTPException(status_code=404, detail="Tenant not found")
    return int(bal)


async def _ledger_by_key(db: AsyncSession, key: str) -> CreditLedgerEntry | None:
    res = await db.execute(select(CreditLedgerEntry).where(CreditLedgerEntry.idempotency_key == key))
    return res.scalar_one_or_none()


def with_language(cost: int) -> int:
    """A price with the language extra, rounded up to a whole credit."""
    return cost + -(-cost * LANGUAGE_EXTRA_PERCENT // 100)


def language_costs() -> dict[str, int]:
    """The three stages of a tender in an Indian language as the user pays them, and the read's extra by itself."""
    return {"language": PRODUCT_COSTS["language"], "read": PRODUCT_COSTS["read"] + PRODUCT_COSTS["language"], **{
        p: with_language(PRODUCT_COSTS[p]) for p in ("eligibility", "bid_file")}}


async def with_language_paid(db: AsyncSession, tenant_id, tender_ids) -> set[uuid.UUID]:
    """Those of these tenders that language support is paid for."""
    keys = [_debit_key(tenant_id, t, "language_read") for t in tender_ids if t is not None]
    if not keys:
        return set()
    return set((await db.execute(select(CreditLedgerEntry.tender_id).where(CreditLedgerEntry.idempotency_key.in_(keys)))).scalars())


async def has_language(db: AsyncSession, tenant_id, tender_id) -> bool:
    """Whether language support is paid for this tender."""
    return tender_id is not None and bool(await with_language_paid(db, tenant_id, [tender_id]))


def stage_costs(extra: bool) -> dict[str, int]:
    """What each stage of a tender costs, with or without language support."""
    return {name: with_language(cost) if extra and PRODUCT_STAGES[name] in LANGUAGE_PRICED_STAGES else cost
            for name, cost in PRODUCT_COSTS.items()}


async def _already_paid(db: AsyncSession, tenant_id, tender_id, stage: str) -> bool:
    if await _ledger_by_key(db, _debit_key(tenant_id, tender_id, stage)):
        return True
    if stage == "stage1_screening":
        # Legacy /plans/consume daily pass wrote only the marker row (tender_id set).
        res = await db.execute(
            select(CreditLedgerEntry.id).where(
                CreditLedgerEntry.tenant_id == tenant_id,
                CreditLedgerEntry.tender_id == tender_id,
                CreditLedgerEntry.operation_type == "daily_free_screening",
                CreditLedgerEntry.idempotency_key.like("daily-free:%"),
            ).limit(1)
        )
        return res.first() is not None
    return False


async def lock_tenant(db: AsyncSession, tenant_id) -> None:
    """
    Serialise this tenant's price decisions until commit, so a read and a document unlock cannot both see
    the other as unpaid. Take it before inserting ledger rows. NO KEY UPDATE: ledger FK checks still pass.
    """
    await db.execute(select(Tenant.id).where(Tenant.id == tenant_id).with_for_update(key_share=True))


async def daily_free_available(db: AsyncSession, tenant_id) -> bool:
    return await _ledger_by_key(db, _daily_key(await allowance_scope(db, tenant_id))) is None


def insufficient(stage: str, required: int, available: int) -> HTTPException:
    product = {"language_read": "language support"}.get(stage) or STAGE_TO_PRODUCT.get(stage, stage)
    return HTTPException(
        status_code=402,
        detail={
            "code": "insufficient_credits",
            "message": f"Not enough credits for {product}: {required} required, {available} available. Please recharge.",
            "required": required,
            "available": available,
            "stage": stage,
        },
    )


async def require_spender(db: AsyncSession, tenant_id, user_id) -> None:
    """403 for someone who may only view this company."""
    if user_id is not None and await role_in(db, user_id, tenant_id) == "viewer":
        raise HTTPException(status_code=403, detail={
            "code": "role_forbidden", "message": "You can view this company but not spend its credits."})


async def charge(
    db: AsyncSession,
    tenant_id,
    user_id,
    stage_key: str,
    tender_id=None,
    use_daily_pass: bool = True,
) -> ChargeResult:
    """
    Debit credits for one billable action. Does NOT commit; the caller commits.
    Raises HTTPException(402) with a structured detail when the balance is short.
    """
    stage = _resolve_stage(stage_key)
    cost = STAGE_CREDIT_COSTS[stage]
    one_time = stage in ONE_TIME_TENDER_STAGES and tender_id is not None
    idem_key = _debit_key(tenant_id, tender_id, stage) if one_time else None

    if one_time and await _already_paid(db, tenant_id, tender_id, stage):
        return ChargeResult(stage, 0, await _balance(db, tenant_id), idempotent=True)

    await require_spender(db, tenant_id, user_id)
    if stage in LANGUAGE_PRICED_STAGES:
        if await db.scalar(select(Tender.id).where(Tender.id == tender_id, Tender.status == "needs_language")):
            raise HTTPException(status_code=409, detail={
                "code": "needs_language", "message": "Choose the language of this tender first. It has not been read yet."})
        if await has_language(db, tenant_id, tender_id):
            cost = with_language(cost)
    daily_key, discounted_irn = None, None
    if stage == "stage1_screening" and tender_id is not None:
        await lock_tenant(db, tenant_id)
    if stage == "stage1_screening" and use_daily_pass and await daily_free_available(db, tenant_id):
        daily_key = _daily_key(await allowance_scope(db, tenant_id))
        cost = 0
    elif stage == "stage1_screening" and tender_id is not None:
        irn = await _tender_irn(db, tenant_id, tender_id)
        discount = await read_discount(db, tenant_id, irn) if irn else 0
        if discount:
            cost, discounted_irn = cost - discount, irn

    try:
        async with db.begin_nested():
            if cost > 0:
                res = await db.execute(
                    text(
                        "UPDATE tenants SET credit_balance = credit_balance - :cost "
                        "WHERE id = :id AND credit_balance >= :cost RETURNING credit_balance"
                    ),
                    {"cost": cost, "id": tenant_id},
                )
                row = res.first()
                if row is None:
                    raise insufficient(stage, cost, await _balance(db, tenant_id))
                balance = int(row[0])
            else:
                balance = await _balance(db, tenant_id)

            if daily_key:
                db.add(CreditLedgerEntry(
                    tenant_id=tenant_id, tender_id=tender_id, operation_type="daily_free_screening",
                    credits_delta=0, idempotency_key=daily_key,
                ))
            entry = CreditLedgerEntry(
                id=uuid.uuid4(), tenant_id=tenant_id, tender_id=tender_id, operation_type=stage,
                credits_delta=-cost, idempotency_key=idem_key, model_id=discounted_irn,
            )
            db.add(entry)
            await db.flush()
    except IntegrityError:
        # Lost a race: a concurrent request already paid this tender stage (or took the daily pass).
        if one_time and await _already_paid(db, tenant_id, tender_id, stage):
            return ChargeResult(stage, 0, await _balance(db, tenant_id), idempotent=True)
        if daily_key:
            return await charge(db, tenant_id, user_id, stage, tender_id, use_daily_pass=False)
        raise

    logger.info("credits_charged", tenant_id=str(tenant_id), tender_id=str(tender_id) if tender_id else None,
                stage=stage, cost=cost, balance=balance, daily_pass=bool(daily_key), user_id=str(user_id))
    from app.core.config import get_settings
    threshold = int(get_settings().low_credit_threshold or 25)
    if cost > 0 and balance < threshold:
        _schedule_low_credit_warning(tenant_id, balance, threshold)
    return ChargeResult(stage, cost, balance, daily_pass_used=bool(daily_key), ledger_id=entry.id)


# What a paid stage works from. With none of it there is nothing to compare or fill in, so the user is asked first.
STAGE_NEEDS = {"stage2_eligibility": ("turnover", "works", "net_worth"), "stage3_compile": ("registration",)}


async def papers_for(db: AsyncSession, tenant_id) -> dict[str, dict]:
    """
    Per paid stage: whether the company profile holds anything that stage uses, what is missing, and whether papers were
    uploaded whose details still wait for the user's yes. Free, and says nothing about any tender.
    """
    from app.models import CompanyDocument, CompanyFact
    from app.services.company_profile import build_profile
    facts = (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == tenant_id).order_by(CompanyFact.created_at))).scalars().all()
    docs = (await db.execute(select(CompanyDocument).where(CompanyDocument.tenant_id == tenant_id))).scalars().all()

    def held(c) -> set[str]:
        return {name for name, there in (
            ("turnover", c.turnover or c.max_turnover or c.undated_turnover), ("works", c.works),
            ("net_worth", c.net_worth or c.solvency), ("registration", c.gstin or c.pan)) if there}

    have, with_unconfirmed = held(build_profile(facts, docs)), held(build_profile(facts, docs, include_unconfirmed=True))
    out = {}
    for stage, needs in STAGE_NEEDS.items():
        missing = [n for n in needs if n not in have]
        out[STAGE_TO_PRODUCT[stage]] = {"ready": len(missing) < len(needs), "missing": missing,
                                        "waiting": [n for n in missing if n in with_unconfirmed]}
    return out


async def require_papers(db: AsyncSession, tenant_id, tender_id, stage_key: str, *, accepted: bool) -> None:
    """409 before a first charge for a stage the company profile has nothing for, unless the user said to go on without."""
    stage = _resolve_stage(stage_key)
    if accepted or await _already_paid(db, tenant_id, tender_id, stage):
        return
    if await db.scalar(select(Tender.id).where(Tender.id == tender_id, Tender.status == "needs_language")):
        return  # charge() names that first
    product = STAGE_TO_PRODUCT[stage]
    papers = (await papers_for(db, tenant_id))[product]
    if papers["ready"]:
        return
    cost = with_language(STAGE_CREDIT_COSTS[stage]) if await has_language(db, tenant_id, tender_id) else STAGE_CREDIT_COSTS[stage]
    raise HTTPException(status_code=409, detail={
        "code": "no_company_papers", "stage": product, "required": cost, "missing": papers["missing"], "waiting": papers["waiting"],
        "message": "Your company details are still empty, so there is nothing to check this tender against. Nothing was charged."
        if product == "eligibility" else
        "Your company details are still empty, so the forms would stay blank. Nothing was charged."})


async def charge_read(db: AsyncSession, tenant_id, user_id, tender_id, *, in_language: bool) -> tuple[ChargeResult, ChargeResult | None]:
    """The read of a tender and, with it, its language extra. When credits are short the 402 names the price of both. Does NOT commit."""
    read = None
    try:
        read = await charge(db, tenant_id, user_id, "read", tender_id)
        return read, await charge(db, tenant_id, user_id, "language", tender_id) if in_language else None
    except HTTPException as exc:
        short = exc.detail if isinstance(exc.detail, dict) else {}
        if not in_language or short.get("code") != "insufficient_credits":
            raise
        if read is not None:  # the caller rolls the read back: its credits are still there
            raise insufficient(short["stage"], short["required"] + read.cost, short["available"] + read.cost) from exc
        extra = 0 if await has_language(db, tenant_id, tender_id) else PRODUCT_COSTS["language"]
        raise insufficient(short["stage"], short["required"] + extra, short["available"]) from exc


def _schedule_low_credit_warning(tenant_id, balance: int, threshold: int) -> None:
    """Non-blocking, deduped low-credit email + WhatsApp alert when balance drops below threshold."""
    try:
        import asyncio
        loop = asyncio.get_running_loop()
        loop.create_task(_send_low_credit_warning_safe(tenant_id, balance, threshold))
    except Exception:
        pass


async def _send_low_credit_warning_safe(tenant_id, balance: int, threshold: int) -> None:
    try:
        from datetime import timedelta
        from app.core.config import get_settings
        from app.core.database import db_session
        from app.models import EmailLog, Tenant, User
        from app.services.email_service import get_email_service
        from app.services.whatsapp_service import notify_user_whatsapp

        cutoff = datetime.utcnow() - timedelta(days=7)
        async with db_session() as db:
            recent = (
                await db.execute(
                    select(EmailLog.id).where(
                        EmailLog.tenant_id == tenant_id,
                        EmailLog.template_type == "low_credits",
                        EmailLog.created_at >= cutoff,
                    ).limit(1)
                )
            ).first()
            if recent is not None:
                return
            tenant = await db.get(Tenant, tenant_id)
            users = (
                await db.execute(
                    select(User).where(
                        works_in(tenant_id),
                        User.email.is_not(None),
                        User.is_anonymous.is_(False),
                    )
                )
            ).scalars().all()
        if not tenant or not users:
            return
        email_svc = get_email_service()
        base = get_settings().public_app_url.rstrip("/")
        for u in users:
            await email_svc.send_low_credit_warning(
                u.email, tenant.name or "your company", balance, threshold=threshold, tenant_id=tenant_id
            )
            await notify_user_whatsapp(
                u, "low_credits_alert", [str(balance), f"{base}/billing"], related_id=f"low_credits:{tenant_id}"
            )
    except Exception as exc:
        logger.warning("low_credit_alert_failed", tenant_id=str(tenant_id), error=str(exc)[:200])


async def refund(
    db: AsyncSession,
    tenant_id,
    tender_id,
    stage_key: str,
    reason: str,
    ledger_id: uuid.UUID | None = None,
) -> int:
    """
    Reverse one prior debit exactly once and re-open the stage (and the daily pass if it paid for it).
    Pass ledger_id to refund a specific non-idempotent debit (e.g. a rag_query). Returns credits refunded.
    Does NOT commit; the caller commits.
    """
    stage = _resolve_stage(stage_key)
    q = select(CreditLedgerEntry).with_for_update()
    if ledger_id is not None:
        q = q.where(CreditLedgerEntry.id == ledger_id, CreditLedgerEntry.tenant_id == tenant_id)
    else:
        q = q.where(CreditLedgerEntry.idempotency_key == _debit_key(tenant_id, tender_id, stage))
    debit = (await db.execute(q)).scalar_one_or_none()
    if debit is None or debit.credits_delta > 0 or (debit.idempotency_key or "").startswith("refunded:"):
        return 0

    amount = -int(debit.credits_delta)
    try:
        async with db.begin_nested():
            debit.idempotency_key = f"refunded:{debit.id}"
            db.add(CreditLedgerEntry(
                tenant_id=tenant_id, tender_id=debit.tender_id, operation_type=f"refund_{stage}"[:64],
                credits_delta=amount, idempotency_key=f"refund:{debit.id}", model_id=(reason or "")[:128] or None,
            ))
            if amount > 0:
                await db.execute(
                    update(Tenant).where(Tenant.id == tenant_id)
                    .values(credit_balance=Tenant.credit_balance + amount)
                )
            if stage == "stage1_screening" and amount == 0 and debit.tender_id is not None:
                # The daily free pass paid for this read: give it back.
                await db.execute(delete(CreditLedgerEntry).where(
                    CreditLedgerEntry.tenant_id == tenant_id,
                    CreditLedgerEntry.tender_id == debit.tender_id,
                    CreditLedgerEntry.operation_type == "daily_free_screening",
                ))
            if stage == "stage1_screening" and debit.tender_id is not None:
                await _return_trial_import(db, tenant_id, debit.tender_id)
            await db.flush()
    except IntegrityError:
        return 0  # already refunded concurrently
    logger.info("credits_refunded", tenant_id=str(tenant_id), tender_id=str(tender_id), stage=stage,
                amount=amount, reason=reason)
    if stage == "stage1_screening" and debit.tender_id is not None:  # no read, no reading in a language
        amount += await refund(db, tenant_id, debit.tender_id, "language", reason)
    return amount


async def unlocked_stages(db: AsyncSession, tenant_id, tender_ids) -> dict[uuid.UUID, list[str]]:
    """Map tender_id -> paid product stages among read|eligibility|bid_file."""
    ids = [t if isinstance(t, uuid.UUID) else uuid.UUID(str(t)) for t in tender_ids]
    out: dict[uuid.UUID, list[str]] = {t: [] for t in ids}
    if not ids:
        return out
    order = ["read", "eligibility", "bid_file"]
    res = await db.execute(
        select(CreditLedgerEntry.tender_id, CreditLedgerEntry.operation_type, CreditLedgerEntry.idempotency_key)
        .where(CreditLedgerEntry.tenant_id == tenant_id, CreditLedgerEntry.tender_id.in_(ids))
    )
    for tid, op, key in res.all():
        key = key or ""
        if key.startswith("debit:"):
            stage = key.rsplit(":", 1)[-1]
        elif key.startswith("daily-free:") and op == "daily_free_screening":
            stage = "stage1_screening"
        else:
            continue
        product = STAGE_TO_PRODUCT.get(stage)
        if product in order and product not in out[tid]:
            out[tid].append(product)
    return {t: sorted(v, key=order.index) for t, v in out.items()}


async def stage_billing(db: AsyncSession, tenant_id, tender_id) -> dict[str, dict]:
    """
    Per tender stage: {paid, credits, daily_free}. `paid` is taken from unlocked_stages() so it can never
    disagree with the paywall; refunded debits (re-keyed to refunded:) are not paid.
    """
    tender_id = tender_id if isinstance(tender_id, uuid.UUID) else uuid.UUID(str(tender_id))
    paid = (await unlocked_stages(db, tenant_id, [tender_id])).get(tender_id, [])
    out = {p: {"paid": p in paid, "credits": 0, "daily_free": False} for p in ("read", "eligibility", "bid_file")}
    rows = (await db.execute(
        select(CreditLedgerEntry.idempotency_key, CreditLedgerEntry.credits_delta)
        .where(CreditLedgerEntry.tenant_id == tenant_id, CreditLedgerEntry.tender_id == tender_id,
               CreditLedgerEntry.idempotency_key.like("debit:%"))
    )).all()
    for key, delta in rows:
        product = STAGE_TO_PRODUCT.get(key.rsplit(":", 1)[-1])
        if product in out and out[product]["paid"]:
            out[product]["credits"] = -int(delta)
    if out["read"]["paid"] and out["read"]["credits"] == 0:
        out["read"]["daily_free"] = True  # a paid-for read that cost 0 used the daily free pass
    return out


# ── Admin adjustments: the only admin path that changes a wallet ──

ADMIN_ADJUST_MAX = 100_000


@dataclass
class AdjustResult:
    ledger_id: uuid.UUID
    old_balance: int
    new_balance: int
    replayed: bool


async def _balance_after(db: AsyncSession, row: CreditLedgerEntry) -> int:
    """Wallet right after `row` (ledger == wallet, so the running ledger sum up to that row)."""
    return int((await db.execute(
        select(func.coalesce(func.sum(CreditLedgerEntry.credits_delta), 0)).where(
            CreditLedgerEntry.tenant_id == row.tenant_id,
            tuple_(CreditLedgerEntry.created_at, CreditLedgerEntry.id) <= tuple_(row.created_at, row.id),
        )
    )).scalar_one())


async def _replay(db: AsyncSession, row: CreditLedgerEntry, delta: int) -> AdjustResult:
    if int(row.credits_delta) != delta:
        raise HTTPException(status_code=409, detail={"code": "idempotency_key_reused",
                                                     "original_delta": int(row.credits_delta)})
    new = await _balance_after(db, row)
    return AdjustResult(row.id, new - delta, new, replayed=True)


async def admin_adjust(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    delta: int,
    reason: str,
    client_key: str,
) -> AdjustResult:
    """
    Add (delta > 0) or remove (delta < 0) credits on an admin's behalf. Does NOT commit; the caller commits.
    Over-deduction is rejected (409 insufficient_balance), never clamped. The ledger row carries the applied
    delta, the reason and the admin. A replay of client_key returns the original result.
    """
    delta = int(delta)
    if delta == 0 or abs(delta) > ADMIN_ADJUST_MAX:
        raise HTTPException(status_code=422, detail={"code": "invalid_delta"})
    key = f"adm:{tenant_id}:{client_key}"
    existing = await _ledger_by_key(db, key)
    if existing is not None:
        return await _replay(db, existing, delta)

    try:
        async with db.begin_nested():
            row = (await db.execute(
                text("UPDATE tenants SET credit_balance = credit_balance + :delta "
                     "WHERE id = :id AND credit_balance + :delta >= 0 RETURNING credit_balance"),
                {"delta": delta, "id": tenant_id},
            )).first()
            if row is None:
                available = await _balance(db, tenant_id)  # 404 when the tenant does not exist
                raise HTTPException(status_code=409, detail={
                    "code": "insufficient_balance", "available": available, "requested": delta})
            new_balance = int(row[0])
            entry = CreditLedgerEntry(
                id=uuid.uuid4(), tenant_id=tenant_id, operation_type="admin_grant" if delta > 0 else "admin_deduct",
                credits_delta=delta, idempotency_key=key, reason=reason, actor_user_id=actor_user_id,
            )
            db.add(entry)
            await db.flush()
    except IntegrityError:
        existing = await _ledger_by_key(db, key)  # a concurrent request with the same key won
        if existing is None:
            raise
        return await _replay(db, existing, delta)

    logger.info("credits_admin_adjusted", tenant_id=str(tenant_id), delta=delta, balance=new_balance,
                actor_user_id=str(actor_user_id))
    return AdjustResult(entry.id, new_balance - delta, new_balance, replayed=False)


async def repair_ledger(db: AsyncSession, tenant_id, actor_user_id, reason: str, expected_diff: int) -> CreditLedgerEntry:
    """
    Align the ledger with the wallet (the wallet is what was enforced) with one `ledger_repair` row. The wallet
    row is locked; if the live diff is not the one the admin saw, 409 diff_changed. Does NOT commit.
    """
    bal = (await db.execute(select(Tenant.credit_balance).where(Tenant.id == tenant_id).with_for_update())
           ).scalar_one_or_none()
    if bal is None:
        raise HTTPException(status_code=404, detail="Tenant not found")
    total = (await db.execute(select(func.coalesce(func.sum(CreditLedgerEntry.credits_delta), 0))
                              .where(CreditLedgerEntry.tenant_id == tenant_id))).scalar_one()
    diff = int(bal) - int(total)
    if diff != int(expected_diff) or diff == 0:
        raise HTTPException(status_code=409, detail={"code": "diff_changed", "diff": diff})
    entry = CreditLedgerEntry(id=uuid.uuid4(), tenant_id=tenant_id, operation_type="ledger_repair",
                              credits_delta=diff, idempotency_key=f"repair:{uuid.uuid4()}", reason=reason,
                              actor_user_id=actor_user_id)
    db.add(entry)
    await db.flush()
    logger.warning("ledger_repaired", tenant_id=str(tenant_id), diff=diff, actor_user_id=str(actor_user_id))
    return entry


# ── Signup bonus: granted once per tenant, only after the owner's email is verified ──

SIGNUP_BONUS_CREDITS = 25  # becomes runtime config pricing.signup_bonus_credits (PLAN-5 B2)


async def welcome_credits_waiting(db: AsyncSession, user_id, tenant_id) -> int:
    """The signup bonus this person still gets for their own first company by confirming their email, else 0."""
    waiting = (await db.execute(select(User.id).where(
        User.id == user_id, User.tenant_id == tenant_id, User.role == "owner", User.is_anonymous.is_(False),
        User.email_verified.is_(False), User.email.is_not(None),
        ~select(CreditLedgerEntry.id).where(CreditLedgerEntry.tenant_id == tenant_id,
                                            CreditLedgerEntry.operation_type == "signup_bonus").exists()))).first()
    return SIGNUP_BONUS_CREDITS if waiting and not await _returning(db, tenant_id) else 0


async def _returning(db: AsyncSession, tenant_id) -> bool:
    """Someone of this company deleted an account with the same email in the last year."""
    from app.services.account_close import was_closed

    emails = (await db.execute(select(User.email).where(User.tenant_id == tenant_id, User.email.is_not(None)))).scalars().all()
    return any([await was_closed(db, email) for email in emails])


async def grant_signup_bonus(db: AsyncSession, tenant_id) -> bool:
    """
    Grant the signup bonus exactly once (key signup-bonus:{tenant}). Tenants that got the legacy bonus at
    registration (key signup-{tenant}) get nothing more, and neither does an address whose account was deleted in
    the last year. Does NOT commit. Returns True when granted now.
    """
    if await _returning(db, tenant_id):
        return False
    legacy = await db.execute(select(CreditLedgerEntry.id).where(
        CreditLedgerEntry.tenant_id == tenant_id, CreditLedgerEntry.operation_type == "signup_bonus").limit(1))
    if legacy.first() is not None:
        return False
    try:
        async with db.begin_nested():
            db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type="signup_bonus",
                                     credits_delta=SIGNUP_BONUS_CREDITS, idempotency_key=f"signup-bonus:{tenant_id}",
                                     reason="Welcome credits after email verification"))
            await db.flush()
            await db.execute(update(Tenant).where(Tenant.id == tenant_id)
                             .values(credit_balance=Tenant.credit_balance + SIGNUP_BONUS_CREDITS))
    except IntegrityError:
        return False
    logger.info("signup_bonus_granted", tenant_id=str(tenant_id), credits=SIGNUP_BONUS_CREDITS)
    return True


# ── Purchases: the only place a payment becomes credits ──

UNLIMITED_ALERTS = "unlimited_alerts"
PASS_ENTITLEMENTS = {"annual_alerts": UNLIMITED_ALERTS}  # plan id -> what it gives beyond its credits


@dataclass
class Settlement:
    balance: int
    expires_at: datetime
    ledger_id: uuid.UUID


async def settle_purchase(db: AsyncSession, order: PaymentOrder, payment_id: str, method: str | None,
                          operation_type: str) -> Settlement | None:
    """
    Give a captured payment's credits, its pass, and mark the order paid. The caller has locked `order`, confirmed
    that the money was captured, and commits. None when this payment was already credited.
    """
    key = f"rzp-{payment_id}"
    await lock_tenant(db, order.tenant_id)
    if order.status == "paid" or await _ledger_by_key(db, key) is not None:
        return None
    await _lock_payment(db, payment_id)
    now = datetime.utcnow()
    expires_at = now + timedelta(days=int(order.validity_days))
    credits = int(order.credits_to_grant)
    order.status, order.payment_id, order.payment_method, order.paid_at = "paid", payment_id, method, now
    order.invoice_no = order.invoice_no or f"INV-{now.strftime('%Y%m')}-{uuid.uuid4().hex[:6].upper()}"
    entry = CreditLedgerEntry(id=uuid.uuid4(), tenant_id=order.tenant_id, operation_type=operation_type,
                              credits_delta=credits, cost_inr=float(order.amount_inr), expires_at=expires_at,
                              idempotency_key=key)
    db.add(entry)
    await db.execute(update(Tenant).where(Tenant.id == order.tenant_id)
                     .values(credit_balance=Tenant.credit_balance + credits, plan_tier=order.plan_id))
    kind = PASS_ENTITLEMENTS.get(order.plan_id)
    if kind:
        start = await entitled_until(db, order.tenant_id, kind) or now  # an early renewal adds to the end
        db.add(TenantEntitlement(tenant_id=order.tenant_id, kind=kind, order_id=order.order_id, starts_at=start,
                                 expires_at=start + timedelta(days=int(order.validity_days))))
    await db.flush()
    early = (await db.execute(select(PaymentReversal).where(
        PaymentReversal.payment_id == payment_id, PaymentReversal.status == "pending").with_for_update())).scalars().all()
    for reversal in early:
        await _take_back(db, reversal, order)
    return Settlement(await _balance(db, order.tenant_id), expires_at, entry.id)


async def entitled_until(db: AsyncSession, tenant_id, kind: str) -> datetime | None:
    """End of the last pass that is not over or revoked; None when there is none."""
    return (await db.execute(select(func.max(TenantEntitlement.expires_at)).where(
        TenantEntitlement.tenant_id == tenant_id, TenantEntitlement.kind == kind,
        TenantEntitlement.revoked_at.is_(None), TenantEntitlement.expires_at > datetime.utcnow()))).scalar_one()


# ── Refunds and disputes of a payment ──

async def _lock_payment(db: AsyncSession, payment_id: str) -> None:
    """Crediting a payment and reversing it wait for each other, so a refund that arrives in between is not missed."""
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(f"payment:{payment_id}", 0))))


async def reverse_payment(db: AsyncSession, ref: str, kind: str, payment_id: str, amount_paise: int) -> PaymentReversal:
    """
    Take back the credits of refunded or disputed money, in proportion, once per gateway id (`ref`). The balance
    stops at zero; the rest is recorded as owed. Credits moved to another company are followed. Does NOT commit.
    """
    await _lock_payment(db, payment_id)
    await db.execute(pg_insert(PaymentReversal).values(
        id=uuid.uuid4(), provider_ref=ref, kind=kind, payment_id=payment_id, amount_paise=int(amount_paise),
        status="pending").on_conflict_do_nothing(index_elements=["provider_ref"]))
    reversal = await _locked_reversal(db, ref)
    if reversal.status == "pending":
        order = (await db.execute(select(PaymentOrder).where(
            PaymentOrder.payment_id == payment_id, PaymentOrder.status == "paid").with_for_update())).scalar_one_or_none()
        if order is not None:  # otherwise settle_purchase applies it
            await _take_back(db, reversal, order)
    return reversal


async def _locked_reversal(db: AsyncSession, ref: str) -> PaymentReversal:
    return (await db.execute(select(PaymentReversal).where(PaymentReversal.provider_ref == ref).with_for_update()
                             .execution_options(populate_existing=True))).scalar_one()


async def _bought_lots(db: AsyncSession, payment_id: str) -> list[CreditLedgerEntry]:
    """The credits of one payment wherever they are now: the purchase, then every company they were moved to."""
    found = [x for x in [await _ledger_by_key(db, f"rzp-{payment_id}")] if x is not None]
    for entry in found:  # grows while we follow the moves
        found += (await db.execute(select(CreditLedgerEntry).where(
            CreditLedgerEntry.operation_type == "credit_transfer_in",
            CreditLedgerEntry.idempotency_key.like(f"transfer-in:%:{entry.id}")))).scalars().all()
    return found


async def _change(db: AsyncSession, tenant_id, delta: int, operation_type: str, key: str, reason: str, payment_id: str) -> None:
    db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type=operation_type, credits_delta=delta, idempotency_key=key,
                             reason=reason, model_id=payment_id))
    await db.execute(update(Tenant).where(Tenant.id == tenant_id).values(credit_balance=Tenant.credit_balance + delta))
    await db.flush()


async def _applied(db: AsyncSession, payment_id: str) -> list[PaymentReversal]:
    return list((await db.execute(select(PaymentReversal).where(
        PaymentReversal.payment_id == payment_id, PaymentReversal.status == "applied"))).scalars().all())


def _due(order: PaymentOrder, reversals: list[PaymentReversal]) -> int:
    """Credits that this much refunded or disputed money stands for."""
    paise = min(order.amount_paise, sum(r.amount_paise for r in reversals))
    return round(int(order.credits_to_grant) * paise / order.amount_paise)


async def _expired_of(db: AsyncSession, lots: list[CreditLedgerEntry]) -> int:
    """Credits of a payment that ran out unused: they are gone already, so a refund must not take others for them."""
    return -int((await db.execute(select(func.coalesce(func.sum(CreditLedgerEntry.credits_delta), 0)).where(
        CreditLedgerEntry.idempotency_key.in_([f"expiry:{x.id}" for x in lots])))).scalar_one())


async def _shift_later_passes(db: AsyncSession, own: TenantEntitlement, begins: datetime, by: timedelta) -> None:
    await db.flush()
    await db.execute(update(TenantEntitlement).where(
        TenantEntitlement.tenant_id == own.tenant_id, TenantEntitlement.kind == own.kind, TenantEntitlement.id != own.id,
        TenantEntitlement.starts_at >= begins)
        .values(starts_at=TenantEntitlement.starts_at + by, expires_at=TenantEntitlement.expires_at + by)
        .execution_options(synchronize_session=False))


async def _pass_of(db: AsyncSession, order: PaymentOrder) -> TenantEntitlement | None:
    return (await db.execute(select(TenantEntitlement).where(TenantEntitlement.order_id == order.order_id).with_for_update()
                             .execution_options(populate_existing=True))).scalar_one_or_none()


async def _end_pass(db: AsyncSession, order: PaymentOrder) -> None:
    """End the pass of a returned payment. A renewal waiting behind it starts now, so the returned year is not given free."""
    own = await _pass_of(db, order)
    if own is None or own.revoked_at is not None:
        return
    own.revoked_at = datetime.utcnow()
    rest = own.expires_at - max(own.starts_at, own.revoked_at)
    if rest > timedelta(0):
        await _shift_later_passes(db, own, own.expires_at, -rest)


async def _restore_pass(db: AsyncSession, order: PaymentOrder) -> None:
    own = await _pass_of(db, order)
    if own is None or own.revoked_at is None:
        return
    since = max(own.starts_at, own.revoked_at)
    own.revoked_at = None
    if own.expires_at > since:
        await _shift_later_passes(db, own, since, own.expires_at - since)


async def _take_back(db: AsyncSession, reversal: PaymentReversal, order: PaymentOrder) -> None:
    lots = await _bought_lots(db, reversal.payment_id)
    for tenant_id in sorted({order.tenant_id, *(x.tenant_id for x in lots)}, key=str):  # the order transfer() uses
        await lock_tenant(db, tenant_id)
    lots = await _bought_lots(db, reversal.payment_id)
    earlier = await _applied(db, reversal.payment_id)
    due = max(0, _due(order, [*earlier, reversal]) - await _expired_of(db, lots) - sum(r.credits_taken + r.credits_owed for r in earlier))
    why = "Payment refunded" if reversal.kind == "refund" else "Payment disputed"
    key = f"reversal:{reversal.provider_ref}"
    taken = min(due, await _balance(db, order.tenant_id))
    if taken:
        await _change(db, order.tenant_id, -taken, "payment_reversal", key, why, reversal.payment_id)
    for moved in lots[1:]:  # credits of this payment that were moved to another company of the same owner
        if taken >= due:
            break
        await lock_tenant(db, moved.tenant_id)
        left = next((x.remaining for x in await open_lots(db, moved.tenant_id) if x.id == moved.id), 0)
        part = min(due - taken, left, await _balance(db, moved.tenant_id))
        if part > 0:
            await _change(db, moved.tenant_id, -part, "payment_reversal", f"{key}:{moved.id}", why, reversal.payment_id)
            await notify(db, moved.tenant_id, "credits", f"{why}: {part} credits removed",
                         f"They came from {order.plan_name}, invoice {order.invoice_no}.", "/billing", f"{key}:{moved.id}")
            taken += part
    reversal.status, reversal.tenant_id = "applied", order.tenant_id
    reversal.credits_taken, reversal.credits_owed = taken, due - taken
    if reversal.kind == "dispute" or _due(order, [*earlier, reversal]) >= int(order.credits_to_grant):
        await _end_pass(db, order)
    await notify(db, order.tenant_id, "credits", f"{why}: {taken} credits removed",
                 f"{order.plan_name}, invoice {order.invoice_no}.", "/billing", key)
    await db.flush()
    logger.warning("payment_reversed", tenant_id=str(order.tenant_id), ref=reversal.provider_ref, kind=reversal.kind,
                   taken=taken, owed=due - taken)


async def return_reversal(db: AsyncSession, ref: str, kind: str, payment_id: str, amount_paise: int) -> PaymentReversal:
    """
    The dispute was won (or the refund failed): give the credits back once. Only what the other refunds and
    disputes of this payment do not still claim: a dispute settled by a refund gives nothing back. Does NOT commit.
    """
    await _lock_payment(db, payment_id)
    await db.execute(pg_insert(PaymentReversal).values(
        id=uuid.uuid4(), provider_ref=ref, kind=kind, payment_id=payment_id, amount_paise=int(amount_paise),
        status="restored").on_conflict_do_nothing(index_elements=["provider_ref"]))
    reversal = await _locked_reversal(db, ref)
    if reversal.status == "applied":
        order = (await db.execute(select(PaymentOrder).where(PaymentOrder.payment_id == payment_id))).scalars().first()
        others = [r for r in await _applied(db, payment_id) if r.id != reversal.id]
        claimed = max(0, _due(order, others) - await _expired_of(db, await _bought_lots(db, payment_id))) if order else 0
        still = max(0, claimed - sum(r.credits_taken + r.credits_owed for r in others))
        keep = min(still, reversal.credits_taken)
        if others:  # what stays taken (or owed) now belongs to the refund that remains
            others[0].credits_taken += keep
            others[0].credits_owed += min(still - keep, reversal.credits_owed)
        await _give_back(db, reversal, reversal.credits_taken - keep, payment_id)
        if not others and order is not None:
            await _restore_pass(db, order)
    reversal.status, reversal.credits_owed = "restored", 0
    await db.flush()
    return reversal


async def _give_back(db: AsyncSession, reversal: PaymentReversal, amount: int, payment_id: str) -> None:
    """Return credits to the companies they were taken from."""
    rows = (await db.execute(select(CreditLedgerEntry).where(
        CreditLedgerEntry.model_id == payment_id, CreditLedgerEntry.operation_type.in_(("payment_reversal", "payment_reversal_returned")))
        .order_by(CreditLedgerEntry.created_at))).scalars().all()
    held: dict[tuple, int] = {}
    for r in rows:
        place = (r.tenant_id, ":".join((r.idempotency_key or "").split(":")[2:]))  # the moved lot, or "" for the buyer
        held[place] = held.get(place, 0) - int(r.credits_delta)
    for tenant_id in sorted({t for t, _ in held}, key=str):
        await lock_tenant(db, tenant_id)
    reason = "Dispute closed in your favour" if reversal.kind == "dispute" else "Refund did not go through"
    for (tenant_id, lot), had in held.items():
        part = min(amount, had)
        if part > 0:
            await _change(db, tenant_id, part, "payment_reversal_returned",
                          f"reversal-returned:{reversal.provider_ref}" + (f":{lot}" if lot else ""), reason, payment_id)
            amount -= part


async def credits_owed(db: AsyncSession, tenant_id) -> int:
    """Credits of reversed payments that were already spent."""
    return int((await db.execute(select(func.coalesce(func.sum(PaymentReversal.credits_owed), 0)).where(
        PaymentReversal.tenant_id == tenant_id, PaymentReversal.status == "applied"))).scalar_one())


async def notify(db: AsyncSession, tenant_id, kind: str, title: str, body: str, link: str, dedupe_key: str) -> bool:
    """One in-app notification for the whole company; the daily reminder email includes it. True when new."""
    res = await db.execute(pg_insert(Notification).values(
        id=uuid.uuid4(), tenant_id=tenant_id, user_id=None, kind=kind, title=title[:255], body=body, link=link,
        dedupe_key=dedupe_key).on_conflict_do_nothing(constraint="uq_notifications_tenant_dedupe").returning(Notification.id))
    return res.first() is not None


# ── Expiry: credits are valid for the period shown at purchase; the first to expire are used first ──

async def open_lots(db: AsyncSession, tenant_id) -> list[Lot]:
    """What is left of each top-up, the first to expire first."""
    rows = (await db.execute(select(CreditLedgerEntry).where(
        CreditLedgerEntry.tenant_id == tenant_id, CreditLedgerEntry.credits_delta != 0))).scalars().all()
    return replay(rows)


async def expire_lot(db: AsyncSession, tenant_id, lot_id: uuid.UUID) -> int:
    """Remove what is unused of one top-up. Returns credits removed (0 when already done). Does NOT commit."""
    await lock_tenant(db, tenant_id)
    lot = next((x for x in await open_lots(db, tenant_id) if x.id == lot_id), None)
    unused = min(lot.remaining, await _balance(db, tenant_id)) if lot else 0
    if not unused or await _ledger_by_key(db, f"expiry:{lot_id}") is not None:
        return 0
    db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type="credit_expiry", credits_delta=-unused,
                             idempotency_key=f"expiry:{lot_id}",
                             reason=f"Unused credits, valid until {lot.expires_at:%d %b %Y}"))
    await db.execute(update(Tenant).where(Tenant.id == tenant_id)
                     .values(credit_balance=Tenant.credit_balance - unused))
    await db.flush()
    logger.info("credits_expired", tenant_id=str(tenant_id), credits=unused, lot=str(lot_id))
    return unused


async def close_wallet(db: AsyncSession, tenant_id) -> int:
    """Take away what is left because the owner deletes the account. Returns credits removed. Does NOT commit."""
    await lock_tenant(db, tenant_id)
    left = await _balance(db, tenant_id)
    if left:
        db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type="account_closed", credits_delta=-left,
                                 idempotency_key=f"closed:{tenant_id}", reason="Unused when the owner deleted the account"))
        await db.execute(update(Tenant).where(Tenant.id == tenant_id).values(credit_balance=0))
        await db.flush()
    return left


# ── Transfer between two companies of one owner ──

async def transfer(db: AsyncSession, user_id, from_id: uuid.UUID, to_id: uuid.UUID, amount: int, client_key: str) -> dict:
    """
    Move bought credits between two companies `user_id` owns. They keep their expiry; welcome credits stay where
    they are. A replay of client_key returns the current balances and moves nothing. Does NOT commit.
    """
    if from_id == to_id or amount <= 0:
        raise HTTPException(status_code=422, detail={"code": "invalid_transfer", "message": "Choose two different companies."})
    if [await role_in(db, user_id, t) for t in (from_id, to_id)] != ["owner", "owner"]:
        raise HTTPException(status_code=403, detail={
            "code": "role_forbidden", "message": "You can move credits only between companies you own."})
    if await db.scalar(select(func.count()).select_from(Tenant).where(Tenant.id.in_((from_id, to_id)), Tenant.is_active.is_(False))):
        raise HTTPException(status_code=409, detail={
            "code": "company_suspended", "message": "One of these companies is suspended. Its credits can't be moved."})
    for tenant_id in sorted((from_id, to_id), key=str):  # one order, so two opposite transfers cannot deadlock
        await lock_tenant(db, tenant_id)
    mark = f"{from_id}:{client_key}"
    done = (await db.execute(select(CreditLedgerEntry.tenant_id, func.sum(CreditLedgerEntry.credits_delta)).where(
        CreditLedgerEntry.idempotency_key.like(f"transfer-in:{mark}:%")).group_by(CreditLedgerEntry.tenant_id))).first()
    if done is not None:
        if done[0] != to_id or int(done[1]) != amount:
            raise HTTPException(status_code=409, detail={"code": "idempotency_key_reused",
                                                         "message": "This transfer was already made with other values."})
    else:
        lots = [x for x in await open_lots(db, from_id) if x.operation_type != "signup_bonus"
                and x.expires_at > datetime.utcnow()]  # moving never extends an expired pack
        available = min(sum(x.remaining for x in lots), await _balance(db, from_id))
        if available < amount:
            raise HTTPException(status_code=409, detail={
                "code": "insufficient_balance", "available": available, "requested": amount,
                "message": f"Only {available} credits can be moved. Welcome credits stay with the company that got them."})
        names = dict((await db.execute(select(Tenant.id, Tenant.name).where(Tenant.id.in_((from_id, to_id))))).all())
        left = amount
        for lot in lots:
            part = min(left, lot.remaining)
            db.add(CreditLedgerEntry(tenant_id=from_id, operation_type="credit_transfer_out", credits_delta=-part,
                                     idempotency_key=f"transfer-out:{mark}:{lot.id}", actor_user_id=user_id,
                                     reason=f"Moved to {names[to_id]}"[:250]))
            db.add(CreditLedgerEntry(tenant_id=to_id, operation_type="credit_transfer_in", credits_delta=part,
                                     idempotency_key=f"transfer-in:{mark}:{lot.id}", actor_user_id=user_id,
                                     expires_at=lot.expires_at, reason=f"Moved from {names[from_id]}"[:250]))
            left -= part
            if not left:
                break
        for tenant_id, delta in ((from_id, -amount), (to_id, amount)):
            await db.execute(update(Tenant).where(Tenant.id == tenant_id)
                             .values(credit_balance=Tenant.credit_balance + delta))
        await db.flush()
        logger.info("credits_transferred", from_tenant=str(from_id), to_tenant=str(to_id), credits=amount, user_id=str(user_id))
    return {"from_balance": await _balance(db, from_id), "to_balance": await _balance(db, to_id), "credits": amount}


# ── Paid tenants, and the free ITR imports of everyone else ──
# An ITR import costs us real money (about Rs 6); a self-uploaded PDF does not.

ITR_TRIAL_IMPORTS = 3
ITR_TRIAL_OP = "itr_trial_import"


_returned = select(func.coalesce(func.sum(PaymentReversal.amount_paise), 0)).where(
    PaymentReversal.payment_id == PaymentOrder.payment_id, PaymentReversal.status == "applied").correlate(PaymentOrder).scalar_subquery()


def _bought():
    """Ledger rows of completed credit purchases that were not refunded in full. Signup bonus and admin grants do not count."""
    refunded = select(PaymentOrder.id).where(
        CreditLedgerEntry.idempotency_key == "rzp-" + PaymentOrder.payment_id, _returned >= PaymentOrder.amount_paise).correlate(CreditLedgerEntry).exists()
    return CreditLedgerEntry.operation_type.in_(TOPUP_OPS), CreditLedgerEntry.credits_delta > 0, ~refunded


def paid_tenant_ids():
    """Tenants that bought credits."""
    return select(CreditLedgerEntry.tenant_id).where(*_bought())


# ── What a purchase gives in tender alerts ──
# One search (one alert in one state, run once) costs us Rs 0.59 with GST. A pack gives a number of them that costs about
# 5% of its price; see "Cost against pack price" in docs/ROADMAP_STATUS.md before changing these.
ALERT_RULES = ((1500, 100), (500, 50), (0, 10))  # credits bought at least; searches
PASS_SEARCHES = 15  # a day; an alert that also runs in the afternoon takes two. Above about 17 the pass loses money
ALERT_DAYS = 365  # to use the searches of a purchase


def _alert_rule(bought: int) -> int:
    return next(searches for least, searches in ALERT_RULES if bought >= least)


def alerts_of_pack(plan_id: str, bought: int) -> dict[str, int]:
    """For the packs in Billing: searches in all, or a day with a pass, and the days to use them."""
    if PASS_ENTITLEMENTS.get(plan_id) == UNLIMITED_ALERTS:
        return {"a_day": PASS_SEARCHES, "days": ALERT_DAYS}
    return {"searches": _alert_rule(bought), "days": ALERT_DAYS}


@dataclass(frozen=True)
class AlertPlan:
    """What a company's alerts get. `pool`: companies of one owner share the searches of their packs; a pass is its company's own."""
    kind: str                     # pass | pack
    pool: uuid.UUID
    searches: int                 # a pass: a day; a pack: left now, 0 when all are used
    given: int = 0                # a pack: of how many, in the purchases that still count
    until: datetime | None = None


def _searches_left(bought: list[tuple[int, datetime]], used: list[tuple[int, datetime]], now: datetime) -> int:
    """What runs takes from the oldest purchase that was open on that day, so an old one never uses up a new one."""
    lots = [[searches, at, at + timedelta(days=ALERT_DAYS)] for searches, at in sorted(bought, key=lambda x: x[1])]
    for n, at in used:
        for lot in lots:
            if lot[1] <= at < lot[2]:
                take = min(n, lot[0])
                lot[0] -= take
                n -= take
    return sum(left for left, _, until in lots if until > now)


async def alert_plans(db: AsyncSession, tenant_id=None) -> dict[uuid.UUID, AlertPlan]:
    """The companies with a pack of the last year or a pass; for `tenant_id`, only it and its owner's other companies."""
    now = datetime.utcnow()
    scope = func.coalesce(Tenant.allowance_tenant_id, Tenant.id)
    family = () if tenant_id is None else (scope == await allowance_scope(db, tenant_id),)
    # Two years back: a run of the last year may have taken from a purchase that has ended since.
    since = now - timedelta(days=2 * ALERT_DAYS)
    bought: dict[uuid.UUID, list[tuple[int, datetime]]] = {}
    for pool, amount, at, plan_id, paid, returned in (await db.execute(
            select(scope, CreditLedgerEntry.credits_delta, CreditLedgerEntry.created_at, PaymentOrder.plan_id, PaymentOrder.amount_paise, _returned)
            .join(Tenant, Tenant.id == CreditLedgerEntry.tenant_id)
            .outerjoin(PaymentOrder, CreditLedgerEntry.idempotency_key == "rzp-" + PaymentOrder.payment_id)
            .where(*_bought(), CreditLedgerEntry.created_at > since, *family))).all():
        if plan_id in PASS_ENTITLEMENTS:
            continue  # its searches are the pass
        kept = 1 - returned / paid if paid else 1  # a payment that was partly given back keeps that part of its searches
        bought.setdefault(pool, []).append((int(_alert_rule(amount) * kept), at))
    used: dict[uuid.UUID, list[tuple[int, datetime]]] = {}
    for pool, n, at in (await db.execute(
            select(scope, AlertUse.searches, AlertUse.created_at).join(Tenant, Tenant.id == AlertUse.tenant_id)
            .where(AlertUse.created_at > since, *family).order_by(AlertUse.created_at))).all():
        used.setdefault(pool, []).append((n, at))
    pools: dict[uuid.UUID, AlertPlan] = {}
    for pool, lots in bought.items():
        until = max(at for _, at in lots) + timedelta(days=ALERT_DAYS)
        if until > now:
            given = sum(n for n, at in lots if at + timedelta(days=ALERT_DAYS) > now)
            pools[pool] = AlertPlan("pack", pool, _searches_left(lots, used.get(pool, []), now), given, until)
    out: dict[uuid.UUID, AlertPlan] = {}
    if pools:
        out = {t: pools[p] for t, p in (await db.execute(select(Tenant.id, scope).where(scope.in_(list(pools))))).all()}
    passes = (await db.execute(select(Tenant.id, func.max(TenantEntitlement.expires_at))
                               .join(Tenant, Tenant.id == TenantEntitlement.tenant_id)
                               .where(TenantEntitlement.kind == UNLIMITED_ALERTS, TenantEntitlement.revoked_at.is_(None),
                                      TenantEntitlement.expires_at > now, *family).group_by(Tenant.id))).all()
    return out | {t: AlertPlan("pass", t, PASS_SEARCHES, until=until) for t, until in passes}


async def use_alert_searches(db: AsyncSession, tenant_id, n: int) -> int | None:
    """Take the searches an alert just ran from the pack. What is left, or None for a pass or no pack. Commits."""
    plan = (await alert_plans(db, tenant_id)).get(tenant_id)
    if plan is None or plan.kind != "pack" or not plan.searches or not n:
        return None
    db.add(AlertUse(tenant_id=tenant_id, searches=n))
    left = max(0, plan.searches - n)
    if not left:
        await notify(db, tenant_id, "alert_searches", "The tender searches of your pack are used",
                     "Your first alert goes on free, about once a week. Any pack gives new searches for all your alerts.",
                     "/alerts", f"alert-searches:{datetime.utcnow():%Y%m%d}")
    await db.commit()
    return left


async def has_purchased(db: AsyncSession, tenant_id) -> bool:
    """This company, or one sharing its owner's free allowances, has bought credits."""
    family = _allowance_family(await allowance_scope(db, tenant_id))
    res = await db.execute(paid_tenant_ids().where(CreditLedgerEntry.tenant_id.in_(family)).limit(1))
    return res.first() is not None


def import_trial_used() -> HTTPException:
    return HTTPException(
        status_code=402,
        detail={
            "code": "import_trial_used",
            "message": (f"You have used your {ITR_TRIAL_IMPORTS} free imports from live tenders. Buy any credit "
                        "pack to import more. You can still upload a tender PDF yourself."),
            "limit": ITR_TRIAL_IMPORTS,
        },
    )


async def _trial_slots_taken(db: AsyncSession, scope_id) -> set[str]:
    res = await db.execute(select(CreditLedgerEntry.idempotency_key).where(
        CreditLedgerEntry.idempotency_key.like(f"itr-trial:{scope_id}:%")))
    return set(res.scalars().all())


async def _return_trial_import(db: AsyncSession, tenant_id, tender_id) -> None:
    """A failed import gives its free slot back, at most ITR_TRIAL_IMPORTS times ever: ITR billed it anyway."""
    family = _allowance_family(await allowance_scope(db, tenant_id))
    rows = (await db.execute(select(CreditLedgerEntry).where(
        CreditLedgerEntry.tenant_id.in_(family), CreditLedgerEntry.operation_type == ITR_TRIAL_OP
    ).with_for_update())).scalars().all()
    if sum(r.idempotency_key.startswith("itr-trial-returned:") for r in rows) >= ITR_TRIAL_IMPORTS:
        return
    for r in rows:
        if r.model_id and await documents_paid(db, tenant_id, r.model_id):
            continue  # the files were delivered: that slot was used
        if r.tender_id == tender_id and r.idempotency_key.startswith("itr-trial:"):
            r.idempotency_key = f"itr-trial-returned:{r.id}"


async def _trial_slots_for(db: AsyncSession, tenant_id, irn: str) -> list[CreditLedgerEntry]:
    return (await db.execute(select(CreditLedgerEntry).where(
        CreditLedgerEntry.tenant_id == tenant_id, CreditLedgerEntry.model_id == irn,
        CreditLedgerEntry.idempotency_key.like("itr-trial:%")))).scalars().all()


async def require_import_allowance(db: AsyncSession, tenant_id, irn: str | None = None) -> None:
    """Cheap pre-check, run before any billed ITR call. reserve_trial_import() is the race-safe gate."""
    if await has_purchased(db, tenant_id):
        return
    if irn and (await documents_paid(db, tenant_id, irn) or await _trial_slots_for(db, tenant_id, irn)):
        return
    if len(await _trial_slots_taken(db, await allowance_scope(db, tenant_id))) >= ITR_TRIAL_IMPORTS:
        raise import_trial_used()


async def reserve_trial_import(db: AsyncSession, tenant_id, tender_id, irn: str | None = None) -> None:
    """
    Record one free ITR tender for an unpaid tenant (no-op for paid ones). Downloading a tender and then
    analysing it is one slot; so is a download after an analysis. Does NOT commit.
    """
    if await has_purchased(db, tenant_id):
        return
    scope_id = await allowance_scope(db, tenant_id)
    await lock_tenant(db, scope_id)
    for _ in range(ITR_TRIAL_IMPORTS + 1):
        for slot in (await _trial_slots_for(db, tenant_id, irn)) if irn else []:  # again after a lost race
            if tender_id is None:
                return
            if slot.tender_id is None:
                slot.tender_id = tender_id
                return
        taken = await _trial_slots_taken(db, scope_id)
        key = next((k for n in range(1, ITR_TRIAL_IMPORTS + 1)
                    if (k := f"itr-trial:{scope_id}:{n}") not in taken), None)
        if key is None:
            break
        try:
            async with db.begin_nested():
                db.add(CreditLedgerEntry(tenant_id=tenant_id, tender_id=tender_id, operation_type=ITR_TRIAL_OP,
                                         credits_delta=0, idempotency_key=key, model_id=irn))
                await db.flush()
            return
        except IntegrityError:
            continue  # a concurrent import took this slot; look again
    raise import_trial_used()


# ── Documents of a live tender: paid once per tender, counted toward its read ──

def _documents_key(tenant_id, irn: str) -> str:
    return f"docs:{tenant_id}:{irn}"


async def documents_paid(db: AsyncSession, tenant_id, irn: str) -> bool:
    return await _ledger_by_key(db, _documents_key(tenant_id, irn)) is not None


async def _tender_irn(db: AsyncSession, tenant_id, tender_id) -> str | None:
    from app.models import Tender

    return (await db.execute(select(Tender.summary_jsonb["itr_irn"].astext).where(
        Tender.id == tender_id, Tender.tenant_id == tenant_id))).scalar_one_or_none()


async def read_discount(db: AsyncSession, tenant_id, irn: str) -> int:
    """
    Credits already spent on this tender's files, taken off one read. Once only: while a discounted read
    stands (it is not refunded), deleting the tender and analysing it again costs the full price.
    """
    entry = await _ledger_by_key(db, _documents_key(tenant_id, irn))
    if entry is None or entry.credits_delta >= 0:
        return 0
    used = (await db.execute(select(CreditLedgerEntry.id).where(
        CreditLedgerEntry.tenant_id == tenant_id, CreditLedgerEntry.model_id == irn,
        CreditLedgerEntry.operation_type == "stage1_screening",
        CreditLedgerEntry.idempotency_key.like("debit:%")).limit(1))).first()
    return 0 if used else -int(entry.credits_delta)


async def keep_documents(db: AsyncSession, tenant_id, irn: str, title: str) -> None:
    """A paid, analysed tender is being deleted: its files stay the tenant's. Does NOT commit."""
    if not await documents_paid(db, tenant_id, irn):
        db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type="documents_unlock", credits_delta=0,
                                 idempotency_key=_documents_key(tenant_id, irn), reason=title[:250], model_id=irn))
        await db.flush()


async def require_documents_affordable(db: AsyncSession, tenant_id, irn: str) -> None:
    """Run before any billed ITR download: the trial limit, then the balance."""
    await require_import_allowance(db, tenant_id, irn)
    cost = STAGE_CREDIT_COSTS["documents_unlock"]
    available = await _balance(db, tenant_id)
    if available < cost:
        raise insufficient("documents_unlock", cost, available)


async def unlock_documents(db: AsyncSession, tenant_id, user_id, irn: str, title: str) -> ChargeResult:
    """Charge for a tender's documents once. Call only when a file is about to be delivered. Does NOT commit."""
    stage = "documents_unlock"
    cost = STAGE_CREDIT_COSTS[stage]
    if await documents_paid(db, tenant_id, irn):
        return ChargeResult(stage, 0, await _balance(db, tenant_id), idempotent=True)
    await require_spender(db, tenant_id, user_id)
    await reserve_trial_import(db, tenant_id, None, irn)
    try:
        async with db.begin_nested():
            row = (await db.execute(
                text("UPDATE tenants SET credit_balance = credit_balance - :cost "
                     "WHERE id = :id AND credit_balance >= :cost RETURNING credit_balance"),
                {"cost": cost, "id": tenant_id},
            )).first()
            if row is None:
                raise insufficient(stage, cost, await _balance(db, tenant_id))
            db.add(CreditLedgerEntry(
                tenant_id=tenant_id, operation_type=stage, credits_delta=-cost,
                idempotency_key=_documents_key(tenant_id, irn), reason=title[:250], model_id=irn,
            ))
            await db.flush()
    except IntegrityError:
        if await documents_paid(db, tenant_id, irn):
            return ChargeResult(stage, 0, await _balance(db, tenant_id), idempotent=True)
        raise
    logger.info("credits_charged", tenant_id=str(tenant_id), stage=stage, cost=cost, irn=irn, user_id=str(user_id))
    return ChargeResult(stage, cost, int(row[0]))


async def unlocked_documents(db: AsyncSession, tenant_id) -> list[tuple[str, str, datetime]]:
    """(irn, title, unlocked_at) of every tender whose documents the tenant bought, newest first."""
    rows = (await db.execute(
        select(CreditLedgerEntry.model_id, CreditLedgerEntry.reason, CreditLedgerEntry.created_at)
        .where(CreditLedgerEntry.tenant_id == tenant_id, CreditLedgerEntry.operation_type == "documents_unlock")
        .order_by(CreditLedgerEntry.created_at.desc()).limit(50)
    )).all()
    return [(irn, title or irn, at) for irn, title, at in rows]


# ── Credit ledger (history shown to the customer) ──

LEDGER_HIDDEN_OPS = ("company_doc_read", "daily_free_screening", "itr_trial_import")  # all always credits_delta=0
TOPUP_OPS = {"plan_purchase", "razorpay_purchase", "razorpay_webhook"}
ADJUSTMENT_OPS = {"admin_topup", "admin_grant", "admin_deduct"}


OTHER_KINDS = {
    "payment_reversal": "reversal", "payment_reversal_returned": "reversal", "credit_expiry": "expiry",
    "credit_transfer_out": "transfer", "credit_transfer_in": "transfer",
}


def _ledger_kind(op: str, delta: int) -> str:
    if op in OTHER_KINDS:
        return OTHER_KINDS[op]
    if op.startswith("refund"):
        return "refund"
    if op == "signup_bonus":
        return "bonus"
    if op in TOPUP_OPS:
        return "topup"
    if op in ADJUSTMENT_OPS:
        return "adjustment"
    if delta < 0:
        return "charge"
    return "free" if delta == 0 else "topup"


def _ledger_stage(op: str) -> str | None:
    base = op[len("refund_"):] if op.startswith("refund_") else op
    return STAGE_TO_PRODUCT.get(base)


async def ledger_page(db: AsyncSession, tenant_id, page: int = 1, page_size: int = 25) -> dict:
    """
    Newest-first credit history. balance_after is derived: current balance minus the deltas of every newer
    row, where "newer" is ordered by (created_at, id) so rows sharing a timestamp still get a fixed order.
    """
    from app.models import Tender

    page, page_size = max(1, page), max(1, min(page_size, 100))
    visible = (CreditLedgerEntry.tenant_id == tenant_id, CreditLedgerEntry.operation_type.not_in(LEDGER_HIDDEN_OPS))
    total = (await db.execute(select(func.count()).select_from(CreditLedgerEntry).where(*visible))).scalar_one()
    rows = (await db.execute(
        select(CreditLedgerEntry, Tender.title)
        .outerjoin(Tender, (Tender.id == CreditLedgerEntry.tender_id) & (Tender.tenant_id == tenant_id))
        .where(*visible)
        .order_by(CreditLedgerEntry.created_at.desc(), CreditLedgerEntry.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    )).all()

    items = []
    if rows:
        first = rows[0][0]
        newer = (await db.execute(
            select(func.coalesce(func.sum(CreditLedgerEntry.credits_delta), 0)).where(
                CreditLedgerEntry.tenant_id == tenant_id,
                tuple_(CreditLedgerEntry.created_at, CreditLedgerEntry.id) > tuple_(first.created_at, first.id),
            )
        )).scalar_one()
        running = await _balance(db, tenant_id) - int(newer)
        for e, title in rows:
            delta = int(e.credits_delta)
            items.append({
                "id": str(e.id),
                "created_at": e.created_at.isoformat() if e.created_at else None,
                "tender_id": str(e.tender_id) if e.tender_id else None,
                "tender_title": title,
                "operation_type": e.operation_type,
                "stage": _ledger_stage(e.operation_type),
                "kind": _ledger_kind(e.operation_type, delta),
                "delta": delta,
                "reason": e.reason or (e.model_id if e.operation_type.startswith("refund") else None),
                "balance_after": running,
            })
            running -= delta  # hidden rows between page rows are all 0-delta, so this stays exact
    return {"items": items, "total": int(total), "page": page, "page_size": page_size}


# ── Paywall: results of a paid stage are never served before that stage is paid ──

STAGE_LOCKED_MESSAGES = {
    "eligibility": "Check eligibility to see this.",
    "bid_file": "Make the bid file to see this.",
}


def stage_locked(product: str, cost: int | None = None) -> HTTPException:
    return HTTPException(
        status_code=402,
        detail={
            "code": "stage_locked",
            "stage": product,
            "message": STAGE_LOCKED_MESSAGES.get(product, "Unlock this stage to see this."),
            "required": PRODUCT_COSTS[product] if cost is None else cost,
        },
    )


async def require_stage(db: AsyncSession, tenant_id, tender_id, product: str) -> None:
    """404 when the tender is not the tenant's; 402 stage_locked when `product` is not paid for it."""
    from app.models import Tender

    tender_id = tender_id if isinstance(tender_id, uuid.UUID) else uuid.UUID(str(tender_id))
    owned = await db.execute(select(Tender.id).where(Tender.id == tender_id, Tender.tenant_id == tenant_id))
    if owned.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Tender not found")
    unlocked = await unlocked_stages(db, tenant_id, [tender_id])
    if product not in unlocked.get(tender_id, []):
        raise stage_locked(product, stage_costs(await has_language(db, tenant_id, tender_id))[product])


# ── Company document reads: free, but capped per tenant per IST day ──

COMPANY_DOC_READ_OP = "company_doc_read"


def _company_doc_prefix(tenant_id) -> str:
    return f"company-doc:{tenant_id}:{datetime.now(IST).strftime('%Y-%m-%d')}:"


async def company_doc_reads_used(db: AsyncSession, tenant_id) -> int:
    """Today's (IST) company-document reads; same day key as the 429 cap in record_company_doc_read()."""
    return int((await db.execute(
        select(func.count()).select_from(CreditLedgerEntry).where(
            CreditLedgerEntry.tenant_id == tenant_id,
            CreditLedgerEntry.idempotency_key.like(_company_doc_prefix(tenant_id) + "%"),
        )
    )).scalar_one())


async def record_company_doc_read(db: AsyncSession, tenant_id, limit: int, note: str | None = None) -> int:
    """
    Reserve one of the tenant's `limit` free company-document reads for today (IST) and record it in the
    ledger (credits_delta=0) so the AI cost stays visible. Slots are unique idempotency keys, so concurrent
    uploads can never exceed the cap. Raises 429 {code: daily_limit} when the cap is reached.
    Commits the reservation. Returns the slot number (1..limit).
    """
    prefix = _company_doc_prefix(tenant_id)
    for _ in range(5):
        used = (await db.execute(
            select(CreditLedgerEntry.idempotency_key)
            .where(CreditLedgerEntry.tenant_id == tenant_id, CreditLedgerEntry.idempotency_key.like(prefix + "%"))
        )).scalars().all()
        taken = {int(k.rsplit(":", 1)[-1]) for k in used if k.rsplit(":", 1)[-1].isdigit()}
        free = next((n for n in range(1, limit + 1) if n not in taken), None)
        if free is None:
            raise HTTPException(
                status_code=429,
                detail={
                    "code": "daily_limit",
                    "message": f"You can add up to {limit} documents a day. Try again tomorrow.",
                },
            )
        try:
            async with db.begin_nested():
                db.add(CreditLedgerEntry(
                    tenant_id=tenant_id, operation_type=COMPANY_DOC_READ_OP, credits_delta=0,
                    idempotency_key=f"{prefix}{free}", model_id=(note or "")[:128] or None,
                ))
                await db.flush()
        except IntegrityError:
            continue  # a concurrent upload took this slot; look again
        await db.commit()
        return free
    raise HTTPException(status_code=409, detail="Too many concurrent uploads. Please retry.")
