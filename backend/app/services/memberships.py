"""
BidBharo — Who works in which company, and as what.

A person signs in once and can belong to several companies (tenant_memberships). Every request names one company
in its token; the membership is read from the database each time, so a removal takes effect on the next request.
users.role is a different thing: the platform role ("admin" there opens /admin), never a role inside a company.

  owner   everything, including moving credits between companies they own
  admin   buy, invite, remove people, delete
  member  day-to-day work, spends credits; cannot buy, invite or delete
  viewer  reads only
"""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tenant, TenantInvite, TenantMembership, User

ROLES = ("owner", "admin", "member", "viewer")
MANAGERS = ("owner", "admin")
INVITE_TTL = timedelta(days=7)
MAX_COMPANIES_PER_OWNER = 25
MAX_TEAM = 50  # people and open invites of one company


def resolve_role(membership_role: str | None, is_home: bool, platform_role: str | None) -> str | None:
    """Role in a company, or None for no access. Someone's own (home) company needs no membership row."""
    if membership_role:
        return membership_role
    if is_home:
        return platform_role if platform_role in ("member", "viewer") else "owner"
    return None


async def role_in(db: AsyncSession, user_id, tenant_id) -> str | None:
    row = (await db.execute(
        select(User.tenant_id, User.role, TenantMembership.role.label("membership"))
        .select_from(User).outerjoin(TenantMembership, (TenantMembership.user_id == User.id) & (TenantMembership.tenant_id == tenant_id))
        .where(User.id == user_id))).first()
    return resolve_role(row.membership, row.tenant_id == tenant_id, row.role) if row else None


def works_in(tenant_id):
    """SQL condition on User: everyone who works in this company."""
    return or_(User.tenant_id == tenant_id,
               User.id.in_(select(TenantMembership.user_id).where(TenantMembership.tenant_id == tenant_id)))


async def people_by_company(db: AsyncSession, tenant_ids) -> dict[uuid.UUID, list[User]]:
    """Registered people with an email, per company."""
    ids = list(tenant_ids)
    out: dict[uuid.UUID, list[User]] = {t: [] for t in ids}
    if not ids:
        return out
    real = (User.email.is_not(None), User.is_anonymous.is_(False))
    for u in (await db.execute(select(User).where(User.tenant_id.in_(ids), *real).order_by(User.created_at))).scalars():
        out[u.tenant_id].append(u)
    rows = await db.execute(select(TenantMembership.tenant_id, User).join(User, User.id == TenantMembership.user_id)
                            .where(TenantMembership.tenant_id.in_(ids), *real).order_by(TenantMembership.created_at))
    for tenant_id, u in rows.all():
        if u.id not in {x.id for x in out[tenant_id]}:
            out[tenant_id].append(u)
    return out


async def companies_of(db: AsyncSession, user_id) -> list[tuple[Tenant, str]]:
    """(company, role) of every active company this person works in, their own first."""
    user = await db.get(User, user_id)
    if user is None:
        return []
    roles = dict((await db.execute(select(TenantMembership.tenant_id, TenantMembership.role)
                                   .where(TenantMembership.user_id == user_id))).all())
    roles[user.tenant_id] = resolve_role(roles.get(user.tenant_id), True, user.role)
    tenants = (await db.execute(select(Tenant).where(Tenant.id.in_(list(roles)), Tenant.is_active.is_(True))
                                .order_by(Tenant.name))).scalars().all()
    return sorted(((t, roles[t.id]) for t in tenants), key=lambda x: x[0].id != user.tenant_id)


async def session_company(db: AsyncSession, user: User) -> tuple[uuid.UUID, str]:
    """Where a sign-in lands: the company used last, if this person still works there, else their own."""
    if user.last_tenant_id and user.last_tenant_id != user.tenant_id:
        role = await role_in(db, user.id, user.last_tenant_id)
        active = (await db.execute(select(Tenant.is_active).where(Tenant.id == user.last_tenant_id))).scalar_one_or_none()
        if role and active:
            return user.last_tenant_id, role
    if not await db.scalar(select(Tenant.is_active).where(Tenant.id == user.tenant_id)):  # their own is suspended: another one, if any
        for tenant, role in await companies_of(db, user.id):
            return tenant.id, role
    return user.tenant_id, await role_in(db, user.id, user.tenant_id) or "owner"


async def allowance_scope(db: AsyncSession, tenant_id) -> uuid.UUID:
    """The company whose free allowances (daily read, trial imports) this company uses: usually itself."""
    return (await db.execute(select(func.coalesce(Tenant.allowance_tenant_id, Tenant.id))
                             .where(Tenant.id == tenant_id))).scalar_one_or_none() or tenant_id


async def create_company(db: AsyncSession, user_id, name: str) -> Tenant:
    """
    Another company for someone who already has one. It starts with no credits and no welcome bonus, and shares
    the free allowances of its creator's own company. Does NOT commit.
    """
    home_id = (await db.execute(select(User.tenant_id).where(User.id == user_id).with_for_update())).scalar_one()
    owned = (await db.execute(select(func.count()).select_from(TenantMembership).where(
        TenantMembership.user_id == user_id, TenantMembership.role == "owner"))).scalar_one()
    if owned >= MAX_COMPANIES_PER_OWNER:
        raise HTTPException(status_code=422, detail={
            "code": "limit_reached", "limit": MAX_COMPANIES_PER_OWNER,
            "message": f"You can own up to {MAX_COMPANIES_PER_OWNER} companies. Write to support if you need more."})
    tenant = Tenant(id=uuid.uuid4(), name=name, plan_tier="free", credit_balance=0, allowance_tenant_id=await allowance_scope(db, home_id))
    db.add(tenant)
    await db.flush()
    db.add(TenantMembership(user_id=user_id, tenant_id=tenant.id, role="owner"))
    await db.flush()
    return tenant


# ── Invites: the emailed token is stored only as a hash ──

def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def renew_invite(invite: TenantInvite) -> str:
    """Give the invite a new token (the old link stops working) and another 7 days. Returns the token."""
    token = secrets.token_urlsafe(32)
    invite.token_hash = _hash(token)
    invite.sent_at = datetime.utcnow()
    invite.expires_at = invite.sent_at + INVITE_TTL
    return token


async def open_invite(db: AsyncSession, token: str, email: str | None) -> TenantInvite:
    """The invite this token opens for this person. 404 unknown/revoked/used, 410 expired, 403 other address."""
    invite = (await db.execute(select(TenantInvite).where(TenantInvite.token_hash == _hash(token or ""))
                               .with_for_update())).scalar_one_or_none()
    if invite is None or invite.revoked_at or invite.accepted_at:
        raise HTTPException(status_code=404, detail={
            "code": "invite_not_found", "message": "This invite link is no longer valid. Ask for a new one."})
    if invite.expires_at < datetime.utcnow():
        raise HTTPException(status_code=410, detail={
            "code": "invite_expired", "message": "This invite has expired. Ask for a new one."})
    if (email or "").strip().lower() != invite.email:
        raise HTTPException(status_code=403, detail={
            "code": "invite_other_email", "message": f"This invite is for {invite.email}. Sign in with that email to accept it."})
    return invite


async def leave_company(db: AsyncSession, user_id, tenant_id) -> None:
    """
    End someone's access to a company. If it was their own (home) company, they get a new empty one, because every
    account needs one; it brings no welcome credits. An owner's new company keeps sharing the free allowances of the
    one left (else leaving would renew them); anyone else gets their own, not their employer's. Does NOT commit.
    """
    owned = await role_in(db, user_id, tenant_id) == "owner"
    await db.execute(TenantMembership.__table__.delete().where(
        TenantMembership.user_id == user_id, TenantMembership.tenant_id == tenant_id))
    user = await db.get(User, user_id, with_for_update=True)
    if user.last_tenant_id == tenant_id:
        user.last_tenant_id = None
    if user.tenant_id == tenant_id:
        own = Tenant(id=uuid.uuid4(), name=f"{user.display_name or (user.email or 'My').split('@')[0]}'s company",
                     plan_tier="free", credit_balance=0, allowance_tenant_id=await allowance_scope(db, tenant_id) if owned else None)
        db.add(own)
        await db.flush()
        user.tenant_id = own.id
        db.add(TenantMembership(user_id=user_id, tenant_id=own.id, role="owner"))
    await db.flush()
