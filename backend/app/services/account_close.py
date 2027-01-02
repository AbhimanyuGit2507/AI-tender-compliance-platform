"""
BidBharo — A person deletes their account (Settings > Delete your account).

Gone at once: the person, every company they own with its tenders, papers, results, questions and alerts, and the files.
Colleagues in those companies keep their sign-in and get an empty company of their own. Companies the person only works in
stay as they are; the person leaves them, and their notes there stay without the name.

Kept: payments with their invoices, and the credit entries (tax law; the books must still add up), under a company
without a name; the cost of each AI call, without any text; the address, if it asked us never to write again; and a code
made from the email, which cannot be turned back into it, for a year, so the welcome credits are given once.
"""
from __future__ import annotations

import hashlib
import hmac
import uuid
from datetime import datetime, timedelta
from typing import Any

import structlog
from fastapi import HTTPException
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import Base
from app.core.security import is_platform_admin
from app.models import (
    AuditLog,
    CampaignMember,
    ClosedAccount,
    CompanyDocument,
    ConsentEvent,
    CreditLedgerEntry,
    EmailLog,
    Job,
    NewsletterSubscriber,
    ParsedArtifact,
    PaymentOrder,
    Tenant,
    TenantEntitlement,
    TenantInvite,
    TenantMembership,
    Tender,
    TenderComment,
    TenderDocument,
    User,
    WhatsAppLog,
)
from app.services import credits as credits_svc
from app.services import memberships
from app.services.storage import get_storage_backend

logger = structlog.get_logger(__name__)

KIND_REMOVE_FILES = "account_files"
CLOSED_NAME = "Closed account"
REMEMBER_DAYS = 365
# Tables with a tenant_id that outlive the company. Every other one is emptied for it, a table added later too.
KEPT = {"users", "credit_ledger_and_ai_runs", "payment_orders", "payment_reversals", "llm_calls"}


def email_code(email: str) -> str:
    """A code that is always the same for an address and cannot be turned back into it."""
    return hmac.new(get_settings().app_secret_key.encode(), f"closed:{email.strip().lower()}".encode(), hashlib.sha256).hexdigest()


async def was_closed(db: AsyncSession, email: str | None) -> bool:
    return bool(email) and await db.get(ClosedAccount, email_code(email)) is not None


async def _companies(db: AsyncSession, user_id) -> tuple[list[Tenant], list[uuid.UUID]]:
    """(owned, only worked in), suspended ones included."""
    user = await db.get(User, user_id)
    roles = dict((await db.execute(select(TenantMembership.tenant_id, TenantMembership.role).where(TenantMembership.user_id == user_id))).all())
    roles[user.tenant_id] = memberships.resolve_role(roles.get(user.tenant_id), True, user.role)
    owned = (await db.execute(select(Tenant).where(Tenant.id.in_([t for t, r in roles.items() if r == "owner"])).order_by(Tenant.name))).scalars().all()
    return list(owned), [t for t, r in roles.items() if r != "owner"]


def _blocked(user: User, owned: list[Tenant]) -> tuple[str, str] | None:
    if is_platform_admin(user):
        return "platform_admin", "This account runs BidBharo and can't be deleted here."
    if stopped := next((t for t in owned if not t.is_active), None):
        return "company_suspended", f"{stopped.name} is suspended. Write to support to delete the account."
    return None


async def preview(db: AsyncSession, user_id) -> dict[str, Any]:
    """What deleting would take away, for the person to read first."""
    user = await db.get(User, user_id)
    owned, others = await _companies(db, user_id)
    companies = []
    for t in owned:
        count = {m.__tablename__: (await db.execute(select(func.count()).select_from(m).where(m.tenant_id == t.id))).scalar_one() for m in (Tender, CompanyDocument)}
        people = (await db.execute(select(func.count()).select_from(User).where(
            memberships.works_in(t.id), User.id != user_id, User.is_anonymous.is_(False)))).scalar_one()
        pass_until = (await db.execute(select(func.max(TenantEntitlement.expires_at)).where(
            TenantEntitlement.tenant_id == t.id, TenantEntitlement.revoked_at.is_(None), TenantEntitlement.expires_at > datetime.utcnow()))).scalar_one()
        companies.append({"name": t.name, "credits": int(t.credit_balance or 0), "tenders": count["tenders"], "papers": count["company_documents"],
                          "other_people": people, "pass_until": pass_until.isoformat() if pass_until else None})
    blocked = _blocked(user, owned)
    return {"email": user.email, "has_password": bool(user.password_hash), "companies": companies, "other_companies": len(others),
            "blocked": {"code": blocked[0], "message": blocked[1]} if blocked else None}


async def _file_keys(db: AsyncSession, tenant_ids: list[uuid.UUID]) -> set[str]:
    """Files these companies point to, except those another company points to as well."""
    mine, others = set(), set()
    for table in Base.metadata.sorted_tables:
        for column in table.c:
            if column.name.endswith("storage_key") and "tenant_id" in table.c:
                rows = (await db.execute(select(column).where(table.c.tenant_id.in_(tenant_ids), column.is_not(None)))).scalars().all()
                mine.update(rows)
                if rows:
                    others.update((await db.execute(select(column).where(table.c.tenant_id.not_in(tenant_ids), column.in_(rows)))).scalars())
    return mine - others


async def _readings(db: AsyncSession, tenant_ids: list[uuid.UUID]) -> set[str]:
    """Under which names the readings of files that nobody else has are stored."""
    from app.services.language_read import artifact_key
    from app.services.languages import LANGUAGES

    other = select(TenderDocument.file_sha256).where(TenderDocument.tenant_id.not_in(tenant_ids))
    shas = (await db.execute(select(TenderDocument.file_sha256).distinct().where(
        TenderDocument.tenant_id.in_(tenant_ids), TenderDocument.file_sha256.is_not(None), TenderDocument.file_sha256.not_in(other)))).scalars().all()
    return {artifact_key(sha, language) for sha in shas for language in (None, *LANGUAGES)}


async def _close_company(db: AsyncSession, tenant: Tenant, owner_id) -> None:
    """Empty one company. The row stays, without a name, when it has entries in the books."""
    people = (await db.execute(select(User.id).where(memberships.works_in(tenant.id), User.id != owner_id, User.is_anonymous.is_(False)))).scalars().all()
    for person in people:
        await memberships.leave_company(db, person, tenant.id)
    await db.execute(delete(User).where(User.tenant_id == tenant.id, User.is_anonymous.is_(True)))
    await credits_svc.close_wallet(db, tenant.id)
    # An invoice names its buyer, also when the company's own name is gone. An order that was never paid names nobody.
    await db.execute(update(PaymentOrder).where(PaymentOrder.tenant_id == tenant.id, PaymentOrder.status == "paid", PaymentOrder.buyer_company.is_(None))
                     .values(buyer_company=tenant.name))
    await db.execute(update(PaymentOrder).where(PaymentOrder.tenant_id == tenant.id, PaymentOrder.paid_at.is_(None))
                     .values(buyer_company=None, buyer_gstin=None))
    await db.execute(delete(Job).where(Job.status == "queued", Job.payload["tenant_id"].astext == str(tenant.id)))
    for table in reversed(Base.metadata.sorted_tables):
        if "tenant_id" in table.c and table.name not in KEPT:
            await db.execute(delete(table).where(table.c.tenant_id == tenant.id))


async def _forget_person(db: AsyncSession, user: User) -> None:
    email = (user.email or "").strip().lower()
    await db.execute(update(TenderComment).where(TenderComment.user_id == user.id).values(author_name="Former member"))
    await db.execute(update(TenantInvite).where(TenantInvite.invited_by == user.id, TenantInvite.accepted_at.is_(None), TenantInvite.revoked_at.is_(None))
                     .values(revoked_at=datetime.utcnow()))
    await db.execute(update(Tender).where(Tender.assigned_to_user_id == user.id).values(assigned_to_user_id=None))
    addresses = [a for a in (email, user.whatsapp_phone) if a]
    await db.execute(delete(ConsentEvent).where(or_(ConsentEvent.user_id == user.id, func.lower(ConsentEvent.address).in_(addresses))))
    await db.execute(delete(CampaignMember).where(or_(CampaignMember.user_id == user.id, func.lower(CampaignMember.address).in_(addresses))))
    await db.execute(delete(WhatsAppLog).where(WhatsAppLog.user_id == user.id))
    await db.execute(delete(AuditLog).where(or_(AuditLog.user_id == user.id, func.lower(AuditLog.details_jsonb["email"].astext) == email)))
    await db.execute(update(PaymentOrder).where(PaymentOrder.user_id == user.id).values(user_id=None))
    await db.execute(update(CreditLedgerEntry).where(CreditLedgerEntry.actor_user_id == user.id).values(actor_user_id=None))
    if email:
        await db.execute(delete(TenantInvite).where(func.lower(TenantInvite.email) == email))
        await db.execute(delete(NewsletterSubscriber).where(func.lower(NewsletterSubscriber.email) == email))
        await db.execute(delete(EmailLog).where(func.lower(EmailLog.recipient_email) == email))
        await db.merge(ClosedAccount(email_hash=email_code(email), closed_at=datetime.utcnow()))


async def close(db: AsyncSession, user_id) -> str | None:
    """Delete the account and everything above. Commits. Returns the email, for the goodbye."""
    from app.services import jobs
    from app.services.ingest_resume import answers_key, checkpoint_key

    user = (await db.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one()
    owned, _ = await _companies(db, user_id)
    if blocked := _blocked(user, owned):
        raise HTTPException(status_code=409, detail={"code": blocked[0], "message": blocked[1]})
    email, ids = user.email, [t.id for t in owned]
    for tenant_id in sorted(ids):  # one order, so two owners closing at once cannot wait for each other
        await credits_svc.lock_tenant(db, tenant_id)
    readings = await _readings(db, ids)
    keys = await _file_keys(db, ids) | {key(name) for name in readings for key in (checkpoint_key, answers_key)}
    for tenant in owned:
        await _close_company(db, tenant, user_id)
    await db.execute(delete(ParsedArtifact).where(ParsedArtifact.file_sha256.in_(readings)))  # after the documents that point to them
    await _forget_person(db, user)
    await db.flush()
    await db.execute(delete(User).where(User.id == user_id))
    for tenant in owned:
        in_books = [(await db.execute(select(m.id).where(m.tenant_id == tenant.id).limit(1))).first() for m in (CreditLedgerEntry, PaymentOrder)]
        if any(in_books):
            await db.execute(update(Tenant).where(Tenant.id == tenant.id).values(
                name=CLOSED_NAME, is_active=False, suspension_reason="Deleted by its owner", account_notes=None))
        else:
            await db.execute(delete(Tenant).where(Tenant.id == tenant.id))
    await jobs.enqueue(db, KIND_REMOVE_FILES, {"folders": [f"{t}/" for t in ids], "keys": sorted(keys)})
    db.add(AuditLog(id=uuid.uuid4(), action="account.closed", details_jsonb={"companies": len(ids)}))
    await db.commit()
    logger.info("account_closed", companies=len(ids), files=len(keys))
    return email


async def remove_files(payload: dict[str, Any]) -> int:
    """The files of a closed account. A file in its folder that now belongs to someone else stays. Safe to repeat."""
    from app.services.jobs import _session

    storage, keys = get_storage_backend(), set(payload["keys"])
    for folder in payload["folders"]:
        keys.update(await storage.keys(folder))
    async with _session() as db:
        keys -= set((await db.execute(select(TenderDocument.storage_key).where(TenderDocument.storage_key.in_(keys)))).scalars())
    for key in keys:
        await storage.delete(key)
    logger.info("account_files_removed", count=len(keys))
    return len(keys)


async def say_goodbye(email: str) -> None:
    """Take the address off the mailing list and confirm by email; the record of that email goes too."""
    from app.core.database import db_session
    from app.services.email_service import get_email_service

    service = get_email_service()
    await service.delete_brevo_contact(email)
    await service.send_account_closed(email)
    async with db_session() as db:
        await db.execute(delete(EmailLog).where(func.lower(EmailLog.recipient_email) == email.strip().lower()))
        await db.commit()


async def forget_old_codes(db: AsyncSession) -> None:
    await db.execute(delete(ClosedAccount).where(ClosedAccount.closed_at < datetime.utcnow() - timedelta(days=REMEMBER_DAYS)))
