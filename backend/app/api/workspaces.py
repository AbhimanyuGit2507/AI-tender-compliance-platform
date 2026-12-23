"""
BidBharo — One sign-in, several companies.
GET  /api/workspaces               — the companies this person works in, with their role
POST /api/workspaces               — add a company (no welcome credits; shares the free allowances of your own)
POST /api/workspaces/{id}/switch   — a token for that company
POST /api/workspaces/transfer      — move bought credits between two companies you own
GET  /api/workspaces/desk          — deadlines, verdicts, papers and stuck EMD across all of them
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, create_access_token, get_registered_user
from app.models import Tenant, User
from app.services import credits as credits_svc
from app.services import memberships
from app.services.audit_service import log_audit_event
from app.services.desk import desk

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])


def _company(t: Tenant, role: str, current: uuid.UUID) -> dict:
    return {"tenant_id": str(t.id), "name": t.name, "role": role, "credits": int(t.credit_balance or 0),
            "is_current": t.id == current}


async def workspace_token(db: AsyncSession, user: CurrentUser, tenant_id: uuid.UUID) -> dict:
    """Session for another company this person works in. Same sign-in, so the same 30-day limit. Commits."""
    role = await memberships.role_in(db, user.user_id, tenant_id)
    tenant = await db.get(Tenant, tenant_id)
    if role is None or tenant is None:
        raise HTTPException(status_code=404, detail={"code": "company_not_found", "message": "You do not work in this company."})
    if not tenant.is_active:
        raise HTTPException(status_code=409, detail={"code": "company_suspended", "message": f"{tenant.name} is suspended. Contact support."})
    u = await db.get(User, user.user_id)
    u.last_tenant_id = tenant_id
    await db.commit()
    return {"access_token": create_access_token(u.id, tenant_id, role, token_version=u.token_version or 0, auth_at=user.auth_at),
            "token_type": "bearer", "user_id": str(u.id), "tenant_id": str(tenant_id), "name": tenant.name, "role": role}


@router.get("")
async def list_workspaces(db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_registered_user)):
    return [_company(t, role, user.tenant_id) for t, role in await memberships.companies_of(db, user.user_id)]


class CompanyCreate(BaseModel):
    name: str = Field(min_length=2, max_length=255)

    @field_validator("name")
    @classmethod
    def _trim(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 2:
            raise ValueError("Enter the company name")
        return v


@router.post("", status_code=201)
async def add_company(body: CompanyCreate, db: AsyncSession = Depends(get_db),
                      user: CurrentUser = Depends(get_registered_user)):
    tenant = await memberships.create_company(db, user.user_id, body.name)
    await log_audit_event(action="workspace.created", tenant_id=tenant.id, user_id=user.user_id, resource_type="tenant",
                          resource_id=str(tenant.id), details={"name": tenant.name}, db=db)
    await db.commit()
    return _company(tenant, "owner", user.tenant_id)


@router.get("/desk")
async def get_desk(db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_registered_user)):
    return await desk(db, user.user_id)


class TransferRequest(BaseModel):
    from_tenant_id: uuid.UUID
    to_tenant_id: uuid.UUID
    credits: int = Field(gt=0, le=1_000_000)
    idempotency_key: str = Field(pattern=r"^[A-Za-z0-9-]{8,36}$")


@router.post("/transfer")
async def transfer_credits(body: TransferRequest, db: AsyncSession = Depends(get_db),
                           user: CurrentUser = Depends(get_registered_user)):
    result = await credits_svc.transfer(db, user.user_id, body.from_tenant_id, body.to_tenant_id, body.credits,
                                        body.idempotency_key)
    await db.commit()
    return result


@router.post("/{tenant_id}/switch")
async def switch_workspace(tenant_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                           user: CurrentUser = Depends(get_registered_user)):
    return await workspace_token(db, user, tenant_id)
