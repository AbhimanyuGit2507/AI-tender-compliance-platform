"""
BidBharo — Your own data and your own account (Settings).
GET  /api/account/closing    — what deleting the account would take away
POST /api/account/close/code — a code by email, for someone without a password
POST /api/account/close      — delete the account, with the password or the code
GET  /api/account/export     — everything stored, as one zip
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limiter import check_rate_limit, rate_limiter
from app.core.security import CurrentUser, get_registered_user, verify_password
from app.models import User
from app.services import account_close, account_export
from app.services.audit_service import log_audit_event
from app.services.email_service import generate_otp_code, get_email_service
from app.services.scheduler import ist_date

router = APIRouter(prefix="/api/account", tags=["account"])


@router.get("/closing")
async def closing(db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_registered_user)):
    return await account_close.preview(db, user.user_id)


@router.post("/close/code", dependencies=[Depends(rate_limiter(max_requests=10, window_seconds=60, key_prefix="account_code"))])
async def send_close_code(db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_registered_user)):
    from app.api.auth import _email_unavailable, _otp_cooldown_or_429

    u, service = await db.get(User, user.user_id), get_email_service()
    await _otp_cooldown_or_429(service, u.email, "close")
    if not (await service.send_otp_email(to_email=u.email, otp_code=generate_otp_code(6), purpose="close")).get("success"):
        raise _email_unavailable()
    return {"email": u.email, "expires_in_seconds": service.settings.otp_expire_seconds}


class CloseRequest(BaseModel):
    password: str | None = Field(default=None, max_length=200)
    otp: str | None = Field(default=None, min_length=6, max_length=6)


@router.post("/close")
async def close_account(body: CloseRequest, background: BackgroundTasks, db: AsyncSession = Depends(get_db),
                        user: CurrentUser = Depends(get_registered_user)):
    """A signed-in browser alone is not enough: someone else may be sitting at it."""
    allowed, _, wait = await check_rate_limit(key=f"account_close:{user.user_id}", max_requests=5, window_seconds=900)
    if not allowed:
        raise HTTPException(status_code=429, detail={"code": "too_many_tries", "retry_after": wait, "message": "Too many tries. Wait 15 minutes and try again."})
    u = await db.get(User, user.user_id)
    if body.otp:
        ok, message = await get_email_service().verify_otp(email=u.email, code=body.otp, purpose="close")
        if not ok:
            raise HTTPException(status_code=400, detail={"code": "wrong_code", "message": message})
    elif not (body.password and u.password_hash and verify_password(body.password, u.password_hash)):
        raise HTTPException(status_code=400, detail={"code": "wrong_password", "message": "That password is not right."})
    if email := await account_close.close(db, user.user_id):
        background.add_task(account_close.say_goodbye, email)
    return {"closed": True}


@router.get("/export")
async def export_data(request: Request, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_registered_user)):
    allowed, _, wait = await check_rate_limit(key=f"account_export:{user.user_id}", max_requests=3, window_seconds=3600)
    if not allowed:
        raise HTTPException(status_code=429, detail={"code": "too_many_tries", "retry_after": wait, "message": "You can download your data 3 times an hour. Try again later."})
    await log_audit_event(action="account.exported", tenant_id=user.tenant_id, user_id=user.user_id, resource_type="user",
                          resource_id=str(user.user_id), request=request, db=db)
    await db.commit()
    name = f"BidBharo-data-{ist_date(datetime.utcnow()):%Y-%m-%d}.zip"
    return StreamingResponse(account_export.export(user.user_id), media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "private, no-store"})
