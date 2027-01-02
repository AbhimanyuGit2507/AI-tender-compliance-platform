"""
BidKaro — Security: JWT authentication, password hashing, and dependencies.
"""
import re
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import bcrypt
import jwt
import structlog
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7 days; a token past half its life is renewed on use (sliding session)
SESSION_MAX_DAYS = 30  # absolute limit: after this the user signs in again, however active

_bearer = HTTPBearer(auto_error=False)
logger = structlog.get_logger(__name__)
TOKEN_EXPIRED_DETAIL = {"code": "token_expired", "message": "Your session expired. Please sign in again."}
TOKEN_INVALID_DETAIL = {"code": "token_invalid", "message": "Your sign-in is not valid. Please sign in again."}


# ── Password ────────────────────────────────────────────────────────

def hash_password(plain: str) -> str:
    pwd_bytes = plain.encode("utf-8")[:72]
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(pwd_bytes, salt).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8")[:72], hashed.encode("utf-8"))
    except Exception:
        return False


# ── JWT ─────────────────────────────────────────────────────────────

class TokenPayload(BaseModel):
    sub: str          # user UUID
    tenant_id: str
    role: str
    is_anonymous: bool = False
    tv: int = 0       # users.token_version at issue time (tokens issued before this claim existed count as 0)
    auth_at: int | None = None  # epoch seconds of the sign-in this session started with (kept across renewals)
    exp: datetime


def create_access_token(
    user_id: UUID,
    tenant_id: UUID,
    role: str,
    is_anonymous: bool = False,
    expires_minutes: int = ACCESS_TOKEN_EXPIRE_MINUTES,
    token_version: int = 0,
    auth_at: int | None = None,
) -> str:
    settings = get_settings()
    expire = datetime.now(UTC) + timedelta(minutes=expires_minutes)
    payload = {
        "sub": str(user_id),
        "tenant_id": str(tenant_id),
        "role": role,
        "is_anonymous": is_anonymous,
        "tv": int(token_version or 0),
        "auth_at": int(auth_at if auth_at is not None else datetime.now(UTC).timestamp()),
        "exp": expire,
    }
    return jwt.encode(payload, settings.app_secret_key, algorithm=ALGORITHM)


def decode_token(token: str) -> TokenPayload:
    settings = get_settings()
    try:
        data = jwt.decode(token, settings.app_secret_key, algorithms=[ALGORITHM])
        return TokenPayload(**data)
    except jwt.ExpiredSignatureError as exc:
        logger.info("auth_401", reason="token_expired")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=TOKEN_EXPIRED_DETAIL) from exc
    except (jwt.InvalidTokenError, ValueError) as exc:
        logger.info("auth_401", reason="token_invalid")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=TOKEN_INVALID_DETAIL) from exc


# ── FastAPI Dependencies ────────────────────────────────────────────

class CurrentUser(BaseModel):
    user_id: UUID
    tenant_id: UUID
    role: str  # in this company (services/memberships.py), not the platform role
    is_anonymous: bool
    auth_at: int | None = None  # when this session signed in: a token for another company keeps the same 30 days


SESSION_EXPIRED_DETAIL = {"code": "session_expired", "message": "Your session has ended. Please sign in again."}
ACCOUNT_SUSPENDED_DETAIL = {"code": "account_suspended", "message": "This account is suspended. Contact support."}


async def _check_session(db: AsyncSession, payload: TokenPayload) -> str:
    """The token must match the user's current token_version, and the user must work in the token's company, which
    must be active. Returns the user's current role there (from the database, not the token)."""
    from sqlalchemy import select
    from app.models import Tenant, TenantMembership, User
    from app.services.memberships import resolve_role

    try:
        user_id, tenant_id = UUID(payload.sub), UUID(payload.tenant_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=SESSION_EXPIRED_DETAIL)
    row = (await db.execute(
        select(User.token_version, User.tenant_id, Tenant.is_active, User.role, TenantMembership.role.label("membership"))
        .select_from(User).join(Tenant, Tenant.id == tenant_id)
        .outerjoin(TenantMembership, (TenantMembership.user_id == User.id) & (TenantMembership.tenant_id == tenant_id))
        .where(User.id == user_id)
    )).first()
    role = resolve_role(row.membership, row.tenant_id == tenant_id, row.role) if row is not None else None
    if role is None or int(row.token_version or 0) != payload.tv:
        logger.info("auth_401", reason="session_revoked" if row is not None else "user_gone")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=SESSION_EXPIRED_DETAIL)
    if not row.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ACCOUNT_SUSPENDED_DETAIL)
    return role


def role_forbidden(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"code": "role_forbidden", "message": message})


# What a viewer may still change: their own account, their own companies, and what they have read.
_VIEWER_MAY = ("/api/auth/logout", "/api/auth/me", "/api/account/", "/api/workspaces", "/api/team/invites/accept", "/api/team/invites/preview", "/api/team/leave",
               "/api/notifications/", "/api/newsletter/", "/api/whatsapp/preferences", "/api/whatsapp/link", "/api/messages/preferences", "/api/admin/", "/api/trial/")
# Reading results in another language is a POST, but changes nothing of the company's.
_VIEWER_MAY_READ = re.compile(r"^/api/tenders/[^/]+/localized$")
# What a member may delete (their own notes and searches; each endpoint checks whose they are).
_MEMBER_MAY_DELETE = re.compile(r"^/api/(tenders/[^/]+/comments/|alerts/searches/|alerts/watches/|admin/)")


def _enforce_role(role: str, method: str, path: str) -> None:
    """Applies to every endpoint, so a new one is closed to viewers without having to remember it."""
    if method in ("GET", "HEAD", "OPTIONS") or role in ("owner", "admin"):
        return
    if role == "viewer" and not path.startswith(_VIEWER_MAY) and not _VIEWER_MAY_READ.match(path):
        raise role_forbidden("You can view this company but not change anything. Ask its owner for more access.")
    if role == "member" and method == "DELETE" and not _MEMBER_MAY_DELETE.match(path):
        raise role_forbidden("Only the owner or an admin of this company can delete.")


def _renew_if_due(payload: TokenPayload, response: Response | None, role: str) -> None:
    """Sliding session: past half its life, hand back a fresh token (X-Renewed-Token). The 30-day clock keeps running."""
    if response is None or payload.is_anonymous:
        return
    if payload.auth_at is None:  # signed in before sliding sessions existed: let it run out, no new clock
        return
    now = datetime.now(UTC)
    if payload.exp - now > timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES) / 2:
        return
    hard_stop = payload.auth_at + SESSION_MAX_DAYS * 86400
    minutes = min(ACCESS_TOKEN_EXPIRE_MINUTES, int((hard_stop - now.timestamp()) // 60))
    if minutes <= 0:
        return
    response.headers["X-Renewed-Token"] = create_access_token(
        UUID(payload.sub), UUID(payload.tenant_id), role, token_version=payload.tv, auth_at=payload.auth_at,
        expires_minutes=minutes)
    response.headers["Cache-Control"] = "private, no-store"  # a shared cache must never keep a token


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: AsyncSession = Depends(get_db),
    response: Response = None,
    request: Request = None,
) -> CurrentUser:
    """
    Dependency that returns the authenticated user.
    401 without a valid token, 401 {code: session_expired} after logout / password reset / user deletion,
    403 {code: account_suspended} when the tenant is suspended, {code: role_forbidden} when the role is too low.
    """
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )
    payload = decode_token(credentials.credentials)
    if payload.auth_at is not None and datetime.now(UTC).timestamp() - payload.auth_at > SESSION_MAX_DAYS * 86400:
        logger.info("auth_401", reason="session_too_old")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=SESSION_EXPIRED_DETAIL)
    role = await _check_session(db, payload)
    if request is not None:
        _enforce_role(role, request.method, request.url.path)
    _renew_if_due(payload, response, role)
    return CurrentUser(
        user_id=UUID(payload.sub),
        tenant_id=UUID(payload.tenant_id),
        role=role,
        is_anonymous=payload.is_anonymous,
        auth_at=payload.auth_at,
    )


async def get_optional_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: AsyncSession = Depends(get_db),
    response: Response = None,
) -> CurrentUser | None:
    """
    Dependency for endpoints that work for both anonymous and authenticated users.
    Returns None for unauthenticated requests.
    """
    if credentials is None:
        return None
    try:
        return await get_current_user(credentials, db, response)
    except HTTPException:
        return None


async def get_registered_user(
    user: Annotated[CurrentUser, Depends(get_current_user)],
) -> CurrentUser:
    """Authenticated, non-anonymous user (guest sessions must use /api/trial/*)."""
    if user.is_anonymous:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Please sign in or create an account to continue.",
        )
    return user


async def get_manager(user: Annotated[CurrentUser, Depends(get_registered_user)]) -> CurrentUser:
    """Owner or admin of the company: may buy, invite and remove."""
    if user.role not in ("owner", "admin"):
        raise role_forbidden("Only the owner or an admin of this company can do this.")
    return user


def is_platform_admin(row) -> bool:
    """A user row with the admin role, or whose verified email is in ADMIN_EMAILS."""
    if row is None or row.is_anonymous:
        return False
    if row.role in ("admin", "superadmin"):
        return True
    admin_emails = {e.strip().lower() for e in (get_settings().admin_emails or "").split(",") if e.strip()}
    return bool(row.email and row.email_verified and row.email.strip().lower() in admin_emails)


async def require_admin_user(
    user: Annotated[CurrentUser, Depends(get_current_user)],
    db: AsyncSession = Depends(get_db),
) -> CurrentUser:
    """
    Admin only by the DB role ('admin'/'superadmin'), or an email in ADMIN_EMAILS whose
    address is verified. JWT role claims are never trusted on their own.
    """
    from sqlalchemy import select
    from app.models import User
    res = await db.execute(
        select(User.email, User.role, User.email_verified, User.is_anonymous).where(User.id == user.user_id)
    )
    if is_platform_admin(res.first()):
        return user

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Administrative access required. Access denied.",
    )


# ── Google OAuth2 SSO ───────────────────────────────────────────────

class GoogleUserInfo(BaseModel):
    sub: str
    email: str
    name: str | None = None
    picture: str | None = None
    email_verified: bool = True


def _google_info(data: dict, sub_key: str = "sub") -> GoogleUserInfo:
    email = data.get("email")
    sub = data.get(sub_key) or data.get("sub") or data.get("user_id")
    if not email or not sub:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Google token has no email")
    if str(data.get("email_verified", "")).lower() != "true":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Google email address is not verified")
    return GoogleUserInfo(
        sub=sub,
        email=email.strip().lower(),
        name=data.get("name"),
        picture=data.get("picture"),
        email_verified=True,
    )


def _check_audience(data: dict) -> None:
    settings = get_settings()
    client_id = (settings.google_client_id or "").strip()
    if not client_id:  # only possible with allow_unverified_google_audience, see verify_google_token
        return
    if client_id not in (data.get("aud"), data.get("azp"), data.get("issued_to")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google token was not issued for this application",
        )


async def verify_google_token(credential: str) -> GoogleUserInfo:
    """
    Verify a Google ID token (JWT) or OAuth2 access token via Google's tokeninfo endpoint.
    Requires aud/azp == GOOGLE_CLIENT_ID and a verified email. Without GOOGLE_CLIENT_ID a token issued to any
    other website would pass, so sign-in is refused (503) unless a development server opts out of the check.
    """
    import httpx

    settings = get_settings()
    if not (settings.google_client_id or "").strip() and not (
            settings.app_env == "development" and settings.allow_unverified_google_audience):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "google_not_configured",
                    "message": "Google sign-in is not available right now. Use an email code instead."},
        )

    cred = credential.strip() if credential else ""
    if not cred:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google credential token cannot be empty",
        )
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            if cred.count(".") == 2:
                res = await client.get("https://oauth2.googleapis.com/tokeninfo", params={"id_token": cred})
                if res.status_code == 200:
                    data = res.json()  # tokeninfo only answers 200 for Google-signed, unexpired tokens
                    _check_audience(data)
                    return _google_info(data)
            else:
                res = await client.get("https://oauth2.googleapis.com/tokeninfo", params={"access_token": cred})
                if res.status_code == 200:
                    data = res.json()
                    _check_audience(data)
                    if not data.get("email"):
                        # tokeninfo omits email without the email scope; userinfo supplies it
                        ui = await client.get(
                            "https://www.googleapis.com/oauth2/v3/userinfo",
                            headers={"Authorization": f"Bearer {cred}"},
                        )
                        if ui.status_code == 200:
                            data = {**ui.json(), "aud": data.get("aud")}
                    return _google_info(data)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google token verification failed",
        )
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired Google authentication credentials. Please sign in again.",
    )
