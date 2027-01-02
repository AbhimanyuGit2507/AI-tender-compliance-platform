"""
BidKaro — Auth Router
POST /api/auth/register   — Register new user + create tenant
POST /api/auth/login      — Email + password login
POST /api/auth/anonymous  — Create anonymous session token
POST /api/auth/migrate    — Migrate anonymous session to real account
GET  /api/auth/me         — Get current user info
"""
from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import (
    role_forbidden,
    CurrentUser,
    create_access_token,
    get_current_user,
    hash_password,
    is_platform_admin,
    verify_google_token,
    verify_password,
)
from app.models import (
    BOQItem,
    CompanyFact,
    ComplianceResult,
    GeneratedDocument,
    KnowledgeChunk,
    Tenant,
    TenantMembership,
    Tender,
    TenderDocument,
    TenderRequirement,
    User,
)
from app.services import credits as credits_svc
from app.services import jobs, memberships, read_start
from app.services.company_facts import valid_gstin
from app.services.audit_service import get_tenant_audit_logs, log_audit_event
from app.services.email_service import generate_otp_code, get_email_service
from app.services.messages import consent
from app.core.rate_limiter import check_rate_limit, get_client_ip, rate_limiter

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/auth", tags=["auth"])

LOGINS_PER_ACCOUNT = 20  # with a password, in 15 minutes


async def _hand_to_mailbox_owner(db: AsyncSession, user: User) -> None:
    """First proof of mailbox control on an account that was created unverified.

    Whoever registered it may not own the mailbox (pre-hijack: attacker registers a victim's email with their
    own password). Drop that password, revoke every token issued before now, and undo what was linked to the
    account: other companies (the owner would upload papers into a stranger's company) and a WhatsApp number.
    The owner signs in again with the code or Google, and can set a new password through "forgot password".
    """
    user.password_hash = None
    user.token_version = (user.token_version or 0) + 1
    user.last_tenant_id = None
    user.whatsapp_phone, user.whatsapp_opt_in, user.whatsapp_verified_at = None, False, None
    user.message_prefs = {k: v for k, v in (user.message_prefs or {}).items() if k != "wa_code"}
    await db.execute(delete(TenantMembership).where(TenantMembership.user_id == user.id, TenantMembership.tenant_id != user.tenant_id))


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8)
    company_name: str = Field(..., min_length=2)
    name: str | None = None
    gstin: str | None = None
    marketing_opt_in: bool = False  # product updates (marketing): off unless ticked
    tender_alerts_opt_in: bool = True  # service alerts for searches the user sets up: on by default


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class GoogleAuthRequest(BaseModel):
    credential: str = Field(..., min_length=5)
    company_name: str | None = None
    marketing_opt_in: bool = False  # product updates (marketing): off unless ticked
    tender_alerts_opt_in: bool = True  # service alerts for searches the user sets up: on by default


class OtpSendRequest(BaseModel):
    email: EmailStr


class OtpSendResponse(BaseModel):
    success: bool
    message: str
    expires_in_seconds: int = 300
    dev_otp: str | None = None


class OtpVerifyRequest(BaseModel):
    email: EmailStr
    otp: str = Field(..., min_length=4, max_length=8)
    company_name: str | None = None  # Optional company name if provisioning new account
    marketing_opt_in: bool = False  # product updates (marketing): off unless ticked
    tender_alerts_opt_in: bool = True  # service alerts for searches the user sets up: on by default


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str
    tenant_id: str
    is_anonymous: bool
    is_new_user: bool = False
    anon_session_id: str | None = None  # only for anonymous sessions: secret needed by /api/auth/migrate


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ForgotPasswordResponse(BaseModel):
    success: bool
    message: str
    dev_otp: str | None = None


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    otp: str = Field(..., min_length=4, max_length=8)
    new_password: str = Field(..., min_length=8)


class ResetPasswordResponse(BaseModel):
    success: bool
    message: str


class MigrateSessionRequest(BaseModel):
    anon_session_id: str | None = None
    guest_tender_id: str | None = None


class MigrateSessionResponse(BaseModel):
    success: bool
    migrated_tenders_count: int
    primary_tender_id: str | None = None
    message: str



def _email_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail={
            "code": "email_unavailable",
            "message": "Couldn't send the code. Use Google sign-in, or try again in a minute.",
        },
    )


async def _otp_cooldown_or_429(email_service, email: str, purpose: str) -> None:
    ok, wait = await email_service.otp_cooldown_ok(email, purpose)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "otp_cooldown", "retry_after": wait,
                    "message": f"Please wait {wait} seconds before asking for another code."},
        )


def _note_signup_choice(db: AsyncSession, user: User, source: str) -> None:
    """A tick for tips and offers at signup is a yes to marketing: keep when and where it was given."""
    if user.marketing_opt_in:
        user.opt_in_updated_at = datetime.utcnow()
        consent.record(db, user_id=user.id, address=user.email, changes=[("tips", "email", True)], source=source)


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limiter(max_requests=15, window_seconds=60, key_prefix="auth_reg"))],
)
async def register(body: RegisterRequest, request: Request, db: AsyncSession = Depends(get_db)):
    """Create a new tenant + owner user. Awards free trial credits and dispatches welcome email."""
    clean_email = body.email.strip().lower()

    # Check duplicate email (case-insensitive)
    existing_res = await db.execute(select(User).where(func.lower(User.email) == clean_email))
    existing = existing_res.scalar_one_or_none()
    if existing:
        suggested_method = "google" if existing.google_id else ("password" if existing.password_hash else "otp")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "An account with this email already exists.",
                "code": "ACCOUNT_EXISTS",
                "suggested_method": suggested_method,
                "email": clean_email,
            },
        )

    # Create tenant
    tenant = Tenant(
        id=uuid.uuid4(),
        name=body.company_name.strip(),
        plan_tier="free",
        credit_balance=0,
    )
    db.add(tenant)
    await db.flush()

    # Create user
    already = HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
        "message": "An account with this email already exists.", "code": "ACCOUNT_EXISTS", "suggested_method": "password", "email": clean_email})
    user = User(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        email=clean_email,
        password_hash=hash_password(body.password),
        display_name=body.name.strip() if body.name else None,
        role="owner",
        is_anonymous=False,
        marketing_opt_in=body.marketing_opt_in,
        tender_alerts_opt_in=body.tender_alerts_opt_in,
        newsletter_opt_in=False,  # newsletter needs its own double opt-in
    )
    db.add(user)
    try:  # the same form sent twice at once
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise already from exc
    _note_signup_choice(db, user, "signup")

    # No signup bonus yet: it is granted once the email is verified (OTP sign-in, Google, password reset).

    if body.gstin and valid_gstin(body.gstin.strip().upper()):  # a mistyped one is left out: Company asks for it again
        gstin_fact = CompanyFact(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            fact_category="registration",
            fact_key="gstin",
            raw_value=body.gstin.strip().upper(),
            verification_status="verified",
            confidence=1.0,
        )
        db.add(gstin_fact)

    await db.flush()

    db.add(TenantMembership(user_id=user.id, tenant_id=tenant.id, role="owner"))
    token = create_access_token(user.id, tenant.id, "owner", token_version=user.token_version or 0)
    logger.info("user_registered", user_id=str(user.id), tenant=str(tenant.id))

    # Send Welcome Onboarding Email & Sync Brevo Opt-In
    try:
        email_svc = get_email_service()
        await email_svc.send_welcome_email(
            to_email=user.email,
            company_name=tenant.name,
            trial_credits=credits_svc.SIGNUP_BONUS_CREDITS,
            tenant_id=tenant.id,
        )
        if body.marketing_opt_in:
            await email_svc.sync_brevo_contact(
                email=user.email,
                name=body.name,
                company=tenant.name,
                marketing_opt_in=True,
            )
    except Exception as e:
        logger.warning("welcome_email_dispatch_failed", error=str(e))

    # Record Audit Event
    await log_audit_event(
        action="auth.register",
        tenant_id=tenant.id,
        user_id=user.id,
        resource_type="tenant",
        resource_id=str(tenant.id),
        details={"company_name": tenant.name, "email": user.email, "method": "password"},
        request=request,
        db=db,
    )

    return TokenResponse(
        access_token=token,
        user_id=str(user.id),
        tenant_id=str(tenant.id),
        is_anonymous=False,
        is_new_user=True,
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limiter(max_requests=25, window_seconds=60, key_prefix="auth_login"))],
)
async def login(body: LoginRequest, request: Request, db: AsyncSession = Depends(get_db)):
    clean_email = body.email.strip().lower()
    # Per account too, for guesses spread over many addresses. The emailed code and Google still work meanwhile.
    allowed, _, wait = await check_rate_limit(f"login_account:{clean_email}", LOGINS_PER_ACCOUNT, 900)
    if not allowed:
        raise HTTPException(status_code=429, headers={"Retry-After": str(wait)}, detail={
            "code": "too_many_tries", "message": "Too many tries for this account. Sign in with a code to your email, or try again in 15 minutes."})
    result = await db.execute(select(User).where(func.lower(User.email) == clean_email))
    user = result.scalar_one_or_none()

    if not user:
        await log_audit_event(
            action="auth.login_failed",
            details={"email": clean_email, "reason": "user_not_found"},
            request=request,  # without db: the refusal below undoes what this request wrote
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "message": "No account found with this email. Please verify your email or create a free account.",
                "code": "ERR_NO_ACCOUNT",
                "email": clean_email,
            },
        )

    if not user.password_hash:
        if user.google_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "message": "This account was created with Google Single Sign-On. Please sign in with Google or use Email Passcode.",
                    "code": "ACCOUNT_USES_GOOGLE",
                    "email": clean_email,
                },
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "message": "This account uses passwordless Email Passcodes. Please switch to the Email Passcode (OTP) tab.",
                    "code": "ACCOUNT_USES_OTP",
                    "email": clean_email,
                },
            )

    if not verify_password(body.password, user.password_hash):
        await log_audit_event(
            action="auth.login_failed",
            details={"email": clean_email, "reason": "invalid_password"},
            request=request,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "message": "Incorrect password. Please verify your password or use Email Passcode (OTP).",
                "code": "INVALID_PASSWORD",
                "email": clean_email,
            },
        )

    company_id, role = await memberships.session_company(db, user)
    token = create_access_token(user.id, company_id, role, token_version=user.token_version or 0)

    await log_audit_event(
        action="auth.login",
        tenant_id=user.tenant_id,
        user_id=user.id,
        resource_type="user",
        resource_id=str(user.id),
        details={"email": user.email, "method": "password"},
        request=request,
        db=db,
    )

    # Dispatch Brevo New Login Alert
    try:
        email_svc = get_email_service()
        ip_addr = get_client_ip(request)
        ua = request.headers.get("user-agent", "Web Browser")
        await email_svc.send_new_login_alert(
            to_email=user.email,
            ip_address=ip_addr,
            device_info=ua,
            tenant_id=user.tenant_id,
        )
    except Exception as exc:
        logger.warning("login_alert_email_failed", error=str(exc))

    return TokenResponse(
        access_token=token,
        user_id=str(user.id),
        tenant_id=str(company_id),
        is_anonymous=False,
    )


@router.post(
    "/google",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limiter(max_requests=25, window_seconds=60, key_prefix="auth_google"))],
)
async def google_login(body: GoogleAuthRequest, request: Request, db: AsyncSession = Depends(get_db)):
    """
    Authenticate or register via Google OAuth2 Single Sign-On (SSO).
    Verifies ID token, provisions new tenant if user is new, or signs in existing contractor.
    """

    # 1. Verify Google Token
    google_user = await verify_google_token(body.credential)
    clean_email = google_user.email.strip().lower()

    # 2. Check if user exists by google_id or email
    user = (await db.execute(select(User).where(User.google_id == google_user.sub))).scalars().first()
    if user is None:
        user = (await db.execute(
            select(User).where(func.lower(User.email) == clean_email)
        )).scalars().first()

    is_new = False
    if user:
        # Link google_id to an existing password/OTP account only because Google has verified
        # ownership of this email (verify_google_token rejects unverified emails and foreign audiences).
        if not user.google_id and google_user.email_verified:
            user.google_id = google_user.sub
        elif user.google_id and user.google_id != google_user.sub:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail="This email is linked to a different Google account.")
        if google_user.email_verified and not user.email_verified:
            await _hand_to_mailbox_owner(db, user)
            user.email_verified = True
            await credits_svc.grant_signup_bonus(db, user.tenant_id)
        await db.flush()

        tenant_res = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
        tenant = tenant_res.scalar_one_or_none()
    else:
        # Provision new Tenant + User
        is_new = True
        company_name = (body.company_name or "").strip()  # not given: Today asks for it. Never made up: bid papers carry it.

        tenant = Tenant(
            id=uuid.uuid4(),
            name=company_name,
            plan_tier="free",
            credit_balance=0,
        )
        db.add(tenant)
        await db.flush()

        user = User(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            email=clean_email,
            password_hash=None,
            google_id=google_user.sub,
            display_name=google_user.name,
            role="owner",
            is_anonymous=False,
            email_verified=bool(google_user.email_verified),
            marketing_opt_in=body.marketing_opt_in,
            tender_alerts_opt_in=body.tender_alerts_opt_in,
            newsletter_opt_in=False,  # newsletter needs its own double opt-in
        )
        db.add(user)
        _note_signup_choice(db, user, "google_signup")

        await db.flush()
        db.add(TenantMembership(user_id=user.id, tenant_id=tenant.id, role="owner"))
        if user.email_verified:
            await credits_svc.grant_signup_bonus(db, tenant.id)

        # Send welcome email & Sync Brevo Opt-in
        try:
            email_svc = get_email_service()
            await email_svc.send_welcome_email(
                to_email=clean_email,
                company_name=company_name,
                trial_credits=credits_svc.SIGNUP_BONUS_CREDITS,
                tenant_id=tenant.id,
            )
            if body.marketing_opt_in:
                await email_svc.sync_brevo_contact(
                    email=clean_email,
                    name=google_user.name,
                    company=company_name,
                    marketing_opt_in=True,
                )
        except Exception as e:
            logger.warning("google_welcome_email_failed", error=str(e))

    company_id, role = await memberships.session_company(db, user)
    token = create_access_token(user.id, company_id, role, token_version=user.token_version or 0)

    await log_audit_event(
        action="auth.google_register" if is_new else "auth.google_login",
        tenant_id=user.tenant_id,
        user_id=user.id,
        resource_type="user",
        resource_id=str(user.id),
        details={"email": clean_email, "google_id": google_user.sub, "method": "google_sso"},
        request=request,
        db=db,
    )

    return TokenResponse(
        access_token=token,
        user_id=str(user.id),
        tenant_id=str(company_id),
        is_anonymous=False,
        is_new_user=is_new,
    )



@router.post(
    "/otp/send",
    response_model=OtpSendResponse,
    dependencies=[Depends(rate_limiter(max_requests=10, window_seconds=60, key_prefix="auth_otp_send"))],
)
async def send_otp(body: OtpSendRequest):
    """
    Generate and dispatch a 6-digit OTP code to the requested email via Brevo transactional email.
    If Brevo API key is not configured, logs code locally and returns dev fallback.
    """
    email_service = get_email_service()
    await _otp_cooldown_or_429(email_service, body.email, "login")
    otp_code = generate_otp_code(6)

    result = await email_service.send_otp_email(to_email=body.email, otp_code=otp_code, purpose="login")
    if not result.get("success"):
        raise _email_unavailable()

    return OtpSendResponse(
        success=True,
        message=f"A 6-digit verification code has been dispatched to {body.email}",
        expires_in_seconds=email_service.settings.otp_expire_seconds,
        dev_otp=result.get("dev_otp") if get_settings().app_env == "development" else None,
    )


@router.post(
    "/otp/verify",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limiter(max_requests=20, window_seconds=60, key_prefix="auth_otp_verify"))],
)
async def verify_otp(body: OtpVerifyRequest, request: Request, db: AsyncSession = Depends(get_db)):
    """
    Verify 6-digit OTP code.
    If valid:
    - If user already exists: authenticates and returns JWT.
    - If user does not exist: provisions a new tenant + user with welcome credits and returns JWT.
    """
    email_service = get_email_service()

    # 1. Verify code
    is_valid, msg = await email_service.verify_otp(email=body.email, code=body.otp, purpose="login")
    if not is_valid:
        await log_audit_event(
            action="auth.otp_verify_failed",
            details={"email": body.email, "reason": msg},
            request=request,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=msg,
        )

    # 2. Check if user exists
    clean_email = body.email.strip().lower()
    result = await db.execute(select(User).where(func.lower(User.email) == clean_email))
    user = result.scalar_one_or_none()

    is_new = False
    if not user:
        is_new = True
        company_name = (body.company_name or "").strip()  # as above

        tenant = Tenant(
            id=uuid.uuid4(),
            name=company_name,
            plan_tier="free",
            credit_balance=0,
        )
        db.add(tenant)
        await db.flush()

        user = User(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            email=clean_email,
            password_hash=None,  # Passwordless / OTP user
            role="owner",
            is_anonymous=False,
            email_verified=True,
            marketing_opt_in=body.marketing_opt_in,
            tender_alerts_opt_in=body.tender_alerts_opt_in,
            newsletter_opt_in=False,  # newsletter needs its own double opt-in
        )
        db.add(user)
        _note_signup_choice(db, user, "code_signup")

        await db.flush()
        db.add(TenantMembership(user_id=user.id, tenant_id=tenant.id, role="owner"))
        await credits_svc.grant_signup_bonus(db, tenant.id)

        # Send welcome email via Brevo & Sync Opt-in
        try:
            await email_service.send_welcome_email(
                to_email=clean_email,
                company_name=company_name,
                trial_credits=credits_svc.SIGNUP_BONUS_CREDITS,
                tenant_id=tenant.id,
            )
            if body.marketing_opt_in:
                await email_service.sync_brevo_contact(
                    email=clean_email,
                    company=company_name,
                    marketing_opt_in=True,
                )
        except Exception as e:
            logger.warning("welcome_email_failed_otp", error=str(e))

        logger.info("otp_user_provisioned", user_id=str(user.id), tenant_id=str(tenant.id), email=clean_email)
    elif not user.email_verified:
        await _hand_to_mailbox_owner(db, user)
        user.email_verified = True  # OTP proves control of the mailbox
        await credits_svc.grant_signup_bonus(db, user.tenant_id)
        await db.flush()

    company_id, role = await memberships.session_company(db, user)
    token = create_access_token(user.id, company_id, role, token_version=user.token_version or 0)

    await log_audit_event(
        action="auth.otp_register" if is_new else "auth.otp_login",
        tenant_id=user.tenant_id,
        user_id=user.id,
        resource_type="user",
        resource_id=str(user.id),
        details={"email": clean_email, "method": "brevo_otp"},
        request=request,
        db=db,
    )

    # If returning user, send new login alert email
    if not is_new:
        try:
            ip_addr = get_client_ip(request)
            ua = request.headers.get("user-agent", "Web Browser")
            await email_service.send_new_login_alert(
                to_email=clean_email,
                ip_address=ip_addr,
                device_info=ua,
                tenant_id=user.tenant_id,
            )
        except Exception as exc:
            logger.warning("login_alert_email_failed_otp", error=str(exc))

    return TokenResponse(
        access_token=token,
        user_id=str(user.id),
        tenant_id=str(company_id),
        is_anonymous=False,
        is_new_user=is_new,
    )



@router.post(
    "/anonymous",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limiter(max_requests=10, window_seconds=3600, key_prefix="auth_anon"))],
)
async def create_anonymous_session(db: AsyncSession = Depends(get_db)):
    """
    Stage 0: Create a short-lived anonymous tenant + user for pre-signup uploads.
    The session_id is returned so it can be migrated after signup.
    """
    session_id = secrets.token_hex(24)

    tenant = Tenant(id=uuid.uuid4(), name="Anonymous", plan_tier="free", credit_balance=0)
    db.add(tenant)
    await db.flush()

    user = User(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        role="owner",
        is_anonymous=True,
        anon_session_id=session_id,
    )
    db.add(user)
    await db.flush()

    # Short-lived token: 2 hours
    token = create_access_token(user.id, tenant.id, user.role, is_anonymous=True, expires_minutes=120)

    return TokenResponse(
        access_token=token,
        user_id=str(user.id),
        tenant_id=str(tenant.id),
        is_anonymous=True,
        anon_session_id=session_id,
    )


@router.post(
    "/migrate",
    response_model=MigrateSessionResponse,
    dependencies=[Depends(rate_limiter(max_requests=10, window_seconds=60, key_prefix="auth_migrate"))],
)
async def migrate_anonymous_session(
    body: MigrateSessionRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Migrate tenders, documents, and compliance records from an anonymous guest session
    (or specific guest_tender_id) into the newly authenticated user's tenant.
    """
    if current_user.is_anonymous:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot migrate to an anonymous user session",
        )

    migrated_count = 0
    primary_tender_id = None
    source_tenant_ids = set()

    # The anon_session_id is the guest's secret (returned only to that guest by /api/trial/analyze or
    # /api/auth/anonymous). It is REQUIRED: a bare guest_tender_id can never claim anything.
    candidate_tenant_ids: set[uuid.UUID] = set()
    if body.anon_session_id:
        anon_users_res = await db.execute(
            select(User.tenant_id).where(User.anon_session_id == body.anon_session_id, User.is_anonymous == True)  # noqa: E712
        )
        candidate_tenant_ids.update(anon_users_res.scalars().all())

    guest_tender: Tender | None = None
    if body.guest_tender_id and candidate_tenant_ids:
        try:
            tid = uuid.UUID(body.guest_tender_id)
            guest_tender = (await db.execute(
                select(Tender).where(Tender.id == tid, Tender.tenant_id.in_(candidate_tenant_ids))
            )).scalar_one_or_none()
        except ValueError:
            pass
        # Only the guest tenant that owns this tender is migrated.
        candidate_tenant_ids = {guest_tender.tenant_id} if guest_tender else set()

    # Security: only migrate out of tenants that have at least one user and whose users are ALL
    # anonymous guests. A tenant with any registered user (any plan tier) is never a source.
    for cand in candidate_tenant_ids:
        if cand == current_user.tenant_id:
            continue
        flags = (await db.execute(select(User.is_anonymous).where(User.tenant_id == cand))).scalars().all()
        if flags and all(flags):
            source_tenant_ids.add(cand)
    if guest_tender and guest_tender.tenant_id in source_tenant_ids:
        primary_tender_id = str(guest_tender.id)

    if not source_tenant_ids:
        return MigrateSessionResponse(
            success=False,
            migrated_tenders_count=0,
            primary_tender_id=None,
            message="No anonymous session or guest tender found to migrate.",
        )

    brought: list[Tender] = []
    for src_id in source_tenant_ids:
        if src_id == current_user.tenant_id:
            continue
        # Find all tenders belonging to source tenant
        tenders_res = await db.execute(select(Tender).where(Tender.tenant_id == src_id))
        tenders = tenders_res.scalars().all()
        for t in tenders:
            t.tenant_id = current_user.tenant_id
            brought.append(t)
            migrated_count += 1
            if not primary_tender_id:
                primary_tender_id = str(t.id)

        # Update documents
        await db.execute(
            update(TenderDocument)
            .where(TenderDocument.tenant_id == src_id)
            .values(tenant_id=current_user.tenant_id)
        )
        # Update requirements
        await db.execute(
            update(TenderRequirement)
            .where(TenderRequirement.tenant_id == src_id)
            .values(tenant_id=current_user.tenant_id)
        )
        # Update company facts and the remaining tender-scoped tables
        for model in (CompanyFact, KnowledgeChunk, BOQItem, ComplianceResult, GeneratedDocument):
            await db.execute(
                update(model)
                .where(model.tenant_id == src_id)
                .values(tenant_id=current_user.tenant_id)
            )

    # The guest saw a preview. The full read starts by itself when it is free, and otherwise waits for the user's yes.
    await db.flush()
    started = False
    for t in brought:
        if t.status == read_start.UNREAD:
            read_start.keep_preview(t)
            started = await read_start.start_if_free(db, t, current_user.user_id) or started
    await db.commit()
    if started:
        jobs.wake()

    logger.info(
        "guest_session_migrated",
        migrated_count=migrated_count,
        to_tenant=str(current_user.tenant_id),
        user_id=str(current_user.user_id),
    )

    return MigrateSessionResponse(
        success=True,
        migrated_tenders_count=migrated_count,
        primary_tender_id=primary_tender_id,
        message=f"Successfully migrated {migrated_count} tender(s) to your account workspace.",
    )


@router.post(
    "/forgot-password",
    response_model=ForgotPasswordResponse,
    dependencies=[Depends(rate_limiter(max_requests=5, window_seconds=60, key_prefix="auth_forgot"))],
)
async def forgot_password(body: ForgotPasswordRequest, db: AsyncSession = Depends(get_db)):
    """
    Dispatch a 6-digit password reset OTP to user's email via Brevo transactional email.
    """
    clean_email = body.email.strip().lower()
    email_service = get_email_service()
    # Same cooldown and the same answer whether or not the account exists (no account enumeration).
    await _otp_cooldown_or_429(email_service, clean_email, "reset")
    res = await db.execute(select(User).where(func.lower(User.email) == clean_email))
    user = res.scalar_one_or_none()

    if user is not None:
        result = await email_service.send_otp_email(to_email=clean_email, otp_code=generate_otp_code(6),
                                                    purpose="reset")
        if not result.get("success"):
            raise _email_unavailable()

    return ForgotPasswordResponse(
        success=True,
        message="If an account exists for this email, a 6-digit reset code has been sent.",
    )


@router.post(
    "/reset-password",
    response_model=ResetPasswordResponse,
    dependencies=[Depends(rate_limiter(max_requests=10, window_seconds=60, key_prefix="auth_reset"))],
)
async def reset_password(body: ResetPasswordRequest, db: AsyncSession = Depends(get_db)):
    """
    Verify reset OTP and set new password for the account.
    """
    clean_email = body.email.strip().lower()
    email_service = get_email_service()

    # 1. Verify OTP code
    is_valid, msg = await email_service.verify_otp(email=clean_email, code=body.otp, purpose="reset")
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=msg,
        )

    # 2. Update password
    res = await db.execute(select(User).where(func.lower(User.email) == clean_email))
    user = res.scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User account not found.",
        )

    if not user.email_verified and not user.is_anonymous:
        await _hand_to_mailbox_owner(db, user)
        user.email_verified = True  # the reset code proves control of the mailbox
        await credits_svc.grant_signup_bonus(db, user.tenant_id)
    user.password_hash = hash_password(body.new_password)
    # Revoke every token issued before the reset (all devices must sign in again).
    user.token_version = (user.token_version or 0) + 1
    await db.flush()

    logger.info("password_reset_successful", user_id=str(user.id), email=clean_email)

    return ResetPasswordResponse(
        success=True,
        message="Your password has been successfully reset. You can now sign in.",
    )


@router.post("/logout")
async def logout(
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Server-side logout: increments users.token_version, which revokes this user's tokens on every device."""
    await db.execute(
        update(User).where(User.id == user.user_id).values(token_version=User.token_version + 1)
    )
    await db.commit()
    logger.info("user_logged_out", user_id=str(user.user_id))
    return {"success": True, "message": "Signed out on all devices."}


class EmailConfirmRequest(BaseModel):
    otp: str = Field(..., min_length=6, max_length=6)


async def _unconfirmed(db: AsyncSession, user_id, lock: bool = False) -> User:
    query = select(User).where(User.id == user_id)
    u = (await db.execute(query.with_for_update() if lock else query)).scalar_one_or_none()
    if u is None or u.is_anonymous or not u.email:
        raise HTTPException(status_code=400, detail={"code": "no_email", "message": "This account has no email address to confirm."})
    if u.email_verified:
        raise HTTPException(status_code=409, detail={"code": "already_confirmed", "message": "Your email is already confirmed."})
    return u


@router.post("/email/send-code", dependencies=[Depends(rate_limiter(max_requests=10, window_seconds=60, key_prefix="auth_confirm_send"))])
async def send_confirm_code(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Send a code to the signed-in person's own address. It confirms the email and nothing else."""
    u = await _unconfirmed(db, user.user_id)
    email_service = get_email_service()
    await _otp_cooldown_or_429(email_service, u.email, "confirm")
    result = await email_service.send_otp_email(to_email=u.email, otp_code=generate_otp_code(6), purpose="confirm")
    if not result.get("success"):
        raise HTTPException(status_code=503, detail={"code": "email_unavailable", "message": "Couldn't send the code. Try again in a minute."})
    return {"email": u.email, "expires_in_seconds": email_service.settings.otp_expire_seconds}


@router.post("/email/confirm", dependencies=[Depends(rate_limiter(max_requests=20, window_seconds=60, key_prefix="auth_confirm"))])
async def confirm_email(body: EmailConfirmRequest, user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """
    The person signed in and holding the code is one person, so the password and sessions stay
    (unlike a first sign-in by code, which may come from someone other than whoever registered).
    """
    u = await _unconfirmed(db, user.user_id, lock=True)
    ok, message = await get_email_service().verify_otp(email=u.email, code=body.otp, purpose="confirm")
    if not ok:
        raise HTTPException(status_code=400, detail={"code": "wrong_code", "message": message})
    u.email_verified = True
    granted = u.role == "owner" and await credits_svc.grant_signup_bonus(db, u.tenant_id)
    await db.commit()
    return {"credits_added": credits_svc.SIGNUP_BONUS_CREDITS if granted else 0}


@router.get("/me")
async def get_me(
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Tenant).where(Tenant.id == user.tenant_id)
    )
    tenant = result.scalar_one_or_none()

    u_res = await db.execute(select(User).where(User.id == user.user_id))
    u = u_res.scalar_one_or_none()
    now = datetime.utcnow()
    if u and (u.last_seen_at is None or now - u.last_seen_at > timedelta(hours=6)):
        u.last_seen_at = now  # "not seen for a month" messages, and alerts that slow down for people who left

    gstin_res = await db.execute(
        select(CompanyFact.raw_value).where(
            CompanyFact.tenant_id == user.tenant_id,
            CompanyFact.fact_key.in_(["gstin", "registration_gstin"]),
        ).order_by(CompanyFact.created_at.desc()).limit(1)
    )
    gstin = gstin_res.scalar_one_or_none()

    return {
        "user_id": str(user.user_id),
        "tenant_id": str(user.tenant_id),
        "email": u.email if u else None,
        "display_name": u.display_name if u else None,
        "company_name": tenant.name if tenant else None,
        "gstin": gstin,
        # Platform role: "admin" opens /admin. Someone listed in ADMIN_EMAILS keeps their own role in the database.
        "role": ("owner" if u is None else "admin" if is_platform_admin(u) and u.role != "superadmin" else u.role),
        "workspace_role": user.role,
        "is_anonymous": user.is_anonymous,
        "onboarding_complete": u.onboarding_complete if u else False,
        "marketing_opt_in": u.marketing_opt_in if u else False,
        "tender_alerts_opt_in": u.tender_alerts_opt_in if u else True,
        "newsletter_opt_in": u.newsletter_opt_in if u else False,
        "weekly_summary_opt_in": u.weekly_summary_opt_in if u else True,
        "credit_balance": tenant.credit_balance if tenant else 0,
        "plan_tier": tenant.plan_tier if tenant else "free",
        "award_data": bool((get_settings().itr_api_key or "").strip()),  # the page is offered only when it has something to show
    }


@router.get("/audit-logs")
async def get_audit_trail(
    limit: int = 50,
    offset: int = 0,
    action: str | None = None,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Retrieve immutable enterprise audit trail for the current tenant.
    SOC 2 & ISO 27001 compliance export ready.
    """
    if user.role not in ("owner", "admin"):  # it names invited people and colleagues' devices
        raise role_forbidden("Only the owner or an admin of this company can see this.")
    logs, total = await get_tenant_audit_logs(
        tenant_id=user.tenant_id,
        db=db,
        limit=min(limit, 100),
        offset=offset,
        action=action,
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": str(log.id),
                "action": log.action,
                "resource_type": log.resource_type,
                "resource_id": log.resource_id,
                "user_id": str(log.user_id) if log.user_id else None,
                "ip_address": log.ip_address,
                "user_agent": log.user_agent,
                "details": log.details_jsonb,
                "created_at": log.created_at.isoformat() if log.created_at else None,
            }
            for log in logs
        ],
    }


@router.patch("/me/onboarding")
async def complete_onboarding(
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Mark the current user's onboarding as complete."""
    result = await db.execute(select(User).where(User.id == user.user_id))
    u = result.scalar_one_or_none()
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    u.onboarding_complete = True
    await db.flush()
    logger.info("onboarding_completed", user_id=str(user.user_id))
    return {"success": True, "onboarding_complete": True}


@router.patch("/me/profile")
async def update_profile(
    body: dict,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update display name for current user."""
    result = await db.execute(select(User).where(User.id == user.user_id))
    u = result.scalar_one_or_none()
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    if "display_name" in body:
        u.display_name = str(body["display_name"] or "").strip()[:255] or None
    await db.flush()
    return {"success": True, "display_name": u.display_name}
