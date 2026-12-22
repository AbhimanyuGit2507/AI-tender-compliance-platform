"""
BidBharo — Server-side credit metering.

Every billable action is decided here, never by the client:
  charge()          atomic debit + ledger row (idempotent per tender for one-time stages)
  refund()          reverses one prior debit exactly once
  unlocked_stages() which product stages are paid for each tender

Ledger idempotency keys (unique column):
  debit:{tenant}:{tender}:{stage}   one-time tender stage debit (same format as legacy /plans/consume)
  daily-free:{tenant}:{YYYY-MM-DD}  daily free stage1 pass marker (IST day)
  refunded:{ledger_id}              a debit row is re-keyed to this once refunded (re-opens the stage)
  refund:{ledger_id}                the refund row itself (guarantees a single refund per debit)
  signup-bonus:{tenant}             the one signup bonus, granted after email verification
  adm:{tenant}:{client_key}         one admin adjustment (client-supplied key; a replay returns the original)
  docs:{tenant}:{irn}               one-time unlock of a live tender's documents (10 credits)
  itr-trial:{tenant}:{n}            one of the lifetime free ITR imports of a tenant that never bought credits
  itr-trial-returned:{ledger_id}    a free import given back after a failed read (limited, frees slot n)
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import structlog
from fastapi import HTTPException
from sqlalchemy import delete, func, select, text, tuple_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CreditLedgerEntry, Tenant

logger = structlog.get_logger(__name__)

STAGE_CREDIT_COSTS: dict[str, int] = {
    "stage1_screening": 15,
    "stage2_eligibility": 25,
    "stage3_compile": 60,
    "rag_query": 1,
    "audit_review": 5,
    "boq_export": 5,
    "documents_unlock": 10,  # download a live tender's files; counts toward its read
    "mock_committee": 25,  # optional experimental AI upsell readout (gated by ENABLE_EXPERIMENTAL_AI)
}
ONE_TIME_TENDER_STAGES = {"stage1_screening", "stage2_eligibility", "stage3_compile"}

# Product-facing names used by the frontend.
PRODUCT_STAGES: dict[str, str] = {
    "read": "stage1_screening",
    "eligibility": "stage2_eligibility",
    "bid_file": "stage3_compile",
    "question": "rag_query",
    "documents": "documents_unlock",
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


def _daily_key(tenant_id) -> str:
    return f"daily-free:{tenant_id}:{datetime.now(IST).strftime('%Y-%m-%d')}"


async def _balance(db: AsyncSession, tenant_id) -> int:
    res = await db.execute(select(Tenant.credit_balance).where(Tenant.id == tenant_id))
    bal = res.scalar_one_or_none()
    if bal is None:
        raise HTTPException(status_code=404, detail="Tenant not found")
    return int(bal)


async def _ledger_by_key(db: AsyncSession, key: str) -> CreditLedgerEntry | None:
    res = await db.execute(select(CreditLedgerEntry).where(CreditLedgerEntry.idempotency_key == key))
    return res.scalar_one_or_none()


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
    return await _ledger_by_key(db, _daily_key(tenant_id)) is None


def insufficient(stage: str, required: int, available: int) -> HTTPException:
    product = STAGE_TO_PRODUCT.get(stage, stage)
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

    daily_key, discounted_irn = None, None
    if stage == "stage1_screening" and tender_id is not None:
        await lock_tenant(db, tenant_id)
    if stage == "stage1_screening" and use_daily_pass and await daily_free_available(db, tenant_id):
        daily_key = _daily_key(tenant_id)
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
                        User.tenant_id == tenant_id,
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
    return amount


async def unlocked_stages(db: AsyncSession, tenant_id, tender_ids) -> dict[uuid.UUID, list[str]]:
    """Map tender_id -> paid product stages among read|eligibility|bid_file."""
    ids = [t if isinstance(t, uuid.UUID) else uuid.UUID(str(t)) for t in tender_ids]
    out: dict[uuid.UUID, list[str]] = {t: [] for t in ids}
    if not ids:
        return out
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
        if product and product != "question" and product not in out[tid]:
            out[tid].append(product)
    order = ["read", "eligibility", "bid_file"]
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


async def grant_signup_bonus(db: AsyncSession, tenant_id) -> bool:
    """
    Grant the signup bonus exactly once (key signup-bonus:{tenant}). Tenants that got the legacy bonus at
    registration (key signup-{tenant}) get nothing more. Does NOT commit. Returns True when granted now.
    """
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


# ── Paid tenants, and the free ITR imports of everyone else ──
# An ITR import costs us real money (about Rs 6); a self-uploaded PDF does not.

ITR_TRIAL_IMPORTS = 3
ITR_TRIAL_OP = "itr_trial_import"


def paid_tenant_ids():
    """Tenants with at least one completed credit purchase. Signup bonus and admin grants do not count."""
    return select(CreditLedgerEntry.tenant_id).where(
        CreditLedgerEntry.operation_type.in_(TOPUP_OPS), CreditLedgerEntry.credits_delta > 0)


async def has_purchased(db: AsyncSession, tenant_id) -> bool:
    res = await db.execute(paid_tenant_ids().where(CreditLedgerEntry.tenant_id == tenant_id).limit(1))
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


async def _trial_slots_taken(db: AsyncSession, tenant_id) -> set[str]:
    res = await db.execute(select(CreditLedgerEntry.idempotency_key).where(
        CreditLedgerEntry.tenant_id == tenant_id, CreditLedgerEntry.idempotency_key.like(f"itr-trial:{tenant_id}:%")))
    return set(res.scalars().all())


async def _return_trial_import(db: AsyncSession, tenant_id, tender_id) -> None:
    """A failed import gives its free slot back, at most ITR_TRIAL_IMPORTS times ever: ITR billed it anyway."""
    rows = (await db.execute(select(CreditLedgerEntry).where(
        CreditLedgerEntry.tenant_id == tenant_id, CreditLedgerEntry.operation_type == ITR_TRIAL_OP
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
        CreditLedgerEntry.idempotency_key.like(f"itr-trial:{tenant_id}:%")))).scalars().all()


async def require_import_allowance(db: AsyncSession, tenant_id, irn: str | None = None) -> None:
    """Cheap pre-check, run before any billed ITR call. reserve_trial_import() is the race-safe gate."""
    if await has_purchased(db, tenant_id):
        return
    if irn and (await documents_paid(db, tenant_id, irn) or await _trial_slots_for(db, tenant_id, irn)):
        return
    if len(await _trial_slots_taken(db, tenant_id)) >= ITR_TRIAL_IMPORTS:
        raise import_trial_used()


async def reserve_trial_import(db: AsyncSession, tenant_id, tender_id, irn: str | None = None) -> None:
    """
    Record one free ITR tender for an unpaid tenant (no-op for paid ones). Downloading a tender and then
    analysing it is one slot; so is a download after an analysis. Does NOT commit.
    """
    if await has_purchased(db, tenant_id):
        return
    await lock_tenant(db, tenant_id)
    for _ in range(ITR_TRIAL_IMPORTS + 1):
        for slot in (await _trial_slots_for(db, tenant_id, irn)) if irn else []:  # again after a lost race
            if tender_id is None:
                return
            if slot.tender_id is None:
                slot.tender_id = tender_id
                return
        taken = await _trial_slots_taken(db, tenant_id)
        key = next((k for n in range(1, ITR_TRIAL_IMPORTS + 1)
                    if (k := f"itr-trial:{tenant_id}:{n}") not in taken), None)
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


def _ledger_kind(op: str, delta: int) -> str:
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


def stage_locked(product: str) -> HTTPException:
    return HTTPException(
        status_code=402,
        detail={
            "code": "stage_locked",
            "stage": product,
            "message": STAGE_LOCKED_MESSAGES.get(product, "Unlock this stage to see this."),
            "required": PRODUCT_COSTS[product],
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
        raise stage_locked(product)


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
