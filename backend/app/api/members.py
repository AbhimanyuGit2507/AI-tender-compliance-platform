"""
BidBharo — People of the current company.
GET    /api/team/members                 — people and open invites
POST   /api/team/invites                 — invite by email (owner/admin); the link works 7 days, once, for that email
POST   /api/team/invites/{id}/resend     — new link, the old one stops working
DELETE /api/team/invites/{id}            — revoke
POST   /api/team/invites/preview|accept  — by the invited person, signed in with the invited email
PATCH  /api/team/members/{user_id}       — change role (never to or from owner)
DELETE /api/team/members/{user_id}       — remove; their session for this company ends at once
POST   /api/team/leave                   — leave a company you do not own
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.alerts import iso_z
from app.api.workspaces import workspace_token
from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limiter import rate_limiter
from app.core.security import CurrentUser, get_manager, get_registered_user
from app.models import Tenant, TenantInvite, TenantMembership, Tender, User
from app.services import memberships
from app.services.audit_service import log_audit_event
from app.services.email_service import get_email_service

router = APIRouter(prefix="/api/team", tags=["team"])

InviteRole = Literal["admin", "member", "viewer"]


def _invite_item(i: TenantInvite) -> dict:
    return {"id": str(i.id), "email": i.email, "role": i.role, "sent_at": iso_z(i.sent_at),
            "expires_at": iso_z(i.expires_at), "expired": i.expires_at < datetime.utcnow()}


async def _open_invites(db: AsyncSession, tenant_id) -> list[TenantInvite]:
    return list((await db.execute(select(TenantInvite).where(
        TenantInvite.tenant_id == tenant_id, TenantInvite.accepted_at.is_(None), TenantInvite.revoked_at.is_(None))
        .order_by(TenantInvite.created_at))).scalars().all())


@router.get("/members")
async def list_members(db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_registered_user)):
    people = (await memberships.people_by_company(db, [user.tenant_id]))[user.tenant_id]
    members = [{"user_id": str(p.id), "name": p.display_name or p.email, "email": p.email,
                "role": await memberships.role_in(db, p.id, user.tenant_id), "is_you": p.id == user.user_id}
               for p in people]
    manages = user.role in memberships.MANAGERS
    return {"your_role": user.role, "can_manage": manages, "members": members,
            "invites": [_invite_item(i) for i in await _open_invites(db, user.tenant_id)] if manages else []}


class InviteCreate(BaseModel):
    email: EmailStr
    role: InviteRole = "member"


async def _send(db: AsyncSession, invite: TenantInvite, token: str, user: CurrentUser) -> dict:
    """Email the link. It is also returned once to the inviter, who may share it when email is not set up."""
    company = (await db.execute(select(Tenant.name).where(Tenant.id == invite.tenant_id))).scalar_one() or "their company"
    inviter = await db.get(User, user.user_id)
    url = f"{get_settings().public_app_url.rstrip('/')}/invite?token={token}"
    sent = await get_email_service().send_team_invite(invite.email, company, inviter.display_name or inviter.email or "",
                                                      invite.role, url, tenant_id=invite.tenant_id)
    return {**_invite_item(invite), "email_sent": sent.get("status") == "sent", "accept_url": url}


@router.post("/invites", status_code=201,
             dependencies=[Depends(rate_limiter(max_requests=30, window_seconds=3600, key_prefix="team_invite"))])
async def invite_member(body: InviteCreate, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_manager)):
    email = body.email.strip().lower()
    if not (await db.execute(select(User.email_verified).where(User.id == user.user_id))).scalar_one():
        raise HTTPException(status_code=403, detail={"code": "email_not_verified",
                                                     "message": "Confirm your email first. Then invite people."})
    people = (await memberships.people_by_company(db, [user.tenant_id]))[user.tenant_id]
    if email in {(p.email or "").lower() for p in people}:
        raise HTTPException(status_code=409, detail={"code": "already_member", "message": f"{email} already works in this company."})
    if len(people) + len(await _open_invites(db, user.tenant_id)) >= memberships.MAX_TEAM:
        raise HTTPException(status_code=422, detail={"code": "limit_reached", "message": f"A company can have up to {memberships.MAX_TEAM} people."})
    invite = TenantInvite(id=uuid.uuid4(), tenant_id=user.tenant_id, email=email, role=body.role, invited_by=user.user_id)
    token = memberships.renew_invite(invite)
    db.add(invite)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail={"code": "already_invited",
                                                     "message": f"{email} already has an open invite. Send it again instead."}) from None
    await log_audit_event(action="team.invited", tenant_id=user.tenant_id, user_id=user.user_id, resource_type="invite",
                          resource_id=str(invite.id), details={"email": email, "role": body.role}, db=db)
    await db.commit()
    return await _send(db, invite, token, user)


async def _owned_invite(db: AsyncSession, invite_id: uuid.UUID, user: CurrentUser) -> TenantInvite:
    i = (await db.execute(select(TenantInvite).where(
        TenantInvite.id == invite_id, TenantInvite.tenant_id == user.tenant_id, TenantInvite.accepted_at.is_(None),
        TenantInvite.revoked_at.is_(None)))).scalar_one_or_none()
    if i is None:
        raise HTTPException(status_code=404, detail={"code": "invite_not_found", "message": "This invite is no longer open."})
    return i


@router.post("/invites/{invite_id}/resend",
             dependencies=[Depends(rate_limiter(max_requests=30, window_seconds=3600, key_prefix="team_invite"))])
async def resend_invite(invite_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_manager)):
    invite = await _owned_invite(db, invite_id, user)
    token = memberships.renew_invite(invite)
    await db.commit()
    return await _send(db, invite, token, user)


@router.delete("/invites/{invite_id}", status_code=204)
async def revoke_invite(invite_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_manager)):
    (await _owned_invite(db, invite_id, user)).revoked_at = datetime.utcnow()
    await db.commit()
    return Response(status_code=204)


class InviteToken(BaseModel):
    token: str = Field(min_length=20, max_length=100)


@router.post("/invites/preview")
async def preview_invite(body: InviteToken, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_registered_user)):
    email = (await db.execute(select(User.email).where(User.id == user.user_id))).scalar_one()
    invite = await memberships.open_invite(db, body.token, email)
    company = (await db.execute(select(Tenant.name).where(Tenant.id == invite.tenant_id))).scalar_one() or "their company"
    inviter = await db.get(User, invite.invited_by) if invite.invited_by else None
    return {"company_name": company, "role": invite.role, "expires_at": iso_z(invite.expires_at),
            "invited_by": (inviter.display_name or inviter.email) if inviter else None}


@router.post("/invites/accept")
async def accept_invite(body: InviteToken, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_registered_user)):
    """
    Join the company and get a session for it. Only with a confirmed email: the inviter also gets the link, so the link
    alone does not prove that this is the invited person.
    """
    email, confirmed = (await db.execute(select(User.email, User.email_verified).where(User.id == user.user_id))).one()
    if not confirmed:
        raise HTTPException(status_code=403, detail={"code": "email_not_verified",
                                                     "message": "Confirm your email first. Then join the company."})
    invite = await memberships.open_invite(db, body.token, email)
    invite.accepted_at = datetime.utcnow()
    if await memberships.role_in(db, user.user_id, invite.tenant_id) is None:
        db.add(TenantMembership(user_id=user.user_id, tenant_id=invite.tenant_id, role=invite.role))
    await log_audit_event(action="team.joined", tenant_id=invite.tenant_id, user_id=user.user_id, resource_type="user",
                          resource_id=str(user.user_id), details={"email": email, "role": invite.role}, db=db)
    await db.flush()
    return await workspace_token(db, user, invite.tenant_id)


async def _other_member(db: AsyncSession, user_id: uuid.UUID, user: CurrentUser) -> str:
    """Role of a colleague the caller may change. Owners can only be changed by support."""
    role = await memberships.role_in(db, user_id, user.tenant_id)
    if role is None:
        raise HTTPException(status_code=404, detail={"code": "member_not_found", "message": "This person does not work in this company."})
    if role == "owner":
        raise HTTPException(status_code=409, detail={"code": "owner_protected", "message": "The owner cannot be changed or removed."})
    return role


class RoleChange(BaseModel):
    role: InviteRole


@router.patch("/members/{user_id}")
async def change_role(user_id: uuid.UUID, body: RoleChange, db: AsyncSession = Depends(get_db),
                      user: CurrentUser = Depends(get_manager)):
    old = await _other_member(db, user_id, user)
    row = (await db.execute(select(TenantMembership).where(
        TenantMembership.user_id == user_id, TenantMembership.tenant_id == user.tenant_id))).scalar_one_or_none()
    if row is None:
        db.add(TenantMembership(user_id=user_id, tenant_id=user.tenant_id, role=body.role))
    else:
        row.role = body.role
    if body.role != "admin":
        await _revoke_invites_of(db, user_id, user.tenant_id)
    await log_audit_event(action="team.role_changed", tenant_id=user.tenant_id, user_id=user.user_id, resource_type="user",
                          resource_id=str(user_id), details={"from": old, "to": body.role}, db=db)
    await db.commit()
    return {"user_id": str(user_id), "role": body.role}


async def _revoke_invites_of(db: AsyncSession, user_id, tenant_id) -> None:
    """Someone who may no longer invite leaves no open invite behind (it could be to their own second address)."""
    await db.execute(update(TenantInvite).where(
        TenantInvite.tenant_id == tenant_id, TenantInvite.invited_by == user_id,
        TenantInvite.accepted_at.is_(None), TenantInvite.revoked_at.is_(None)).values(revoked_at=datetime.utcnow()))


async def _end_membership(db: AsyncSession, user_id, tenant_id, action: str, by) -> None:
    await db.execute(update(Tender).where(Tender.tenant_id == tenant_id, Tender.assigned_to_user_id == user_id)
                     .values(assigned_to_user_id=None))
    await _revoke_invites_of(db, user_id, tenant_id)
    await memberships.leave_company(db, user_id, tenant_id)
    await log_audit_event(action=action, tenant_id=tenant_id, user_id=by, resource_type="user",
                          resource_id=str(user_id), details={}, db=db)
    await db.commit()


@router.delete("/members/{user_id}", status_code=204)
async def remove_member(user_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_manager)):
    await _other_member(db, user_id, user)
    await _end_membership(db, user_id, user.tenant_id, "team.removed", user.user_id)
    return Response(status_code=204)


@router.post("/leave")
async def leave(db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_registered_user)):
    """Leave the current company; answers with a session for your own."""
    await _other_member(db, user.user_id, user)
    await _end_membership(db, user.user_id, user.tenant_id, "team.left", user.user_id)
    home = (await db.execute(select(User.tenant_id).where(User.id == user.user_id))).scalar_one()
    return await workspace_token(db, user, home)
