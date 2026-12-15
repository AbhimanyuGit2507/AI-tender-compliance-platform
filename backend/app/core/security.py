"""
BidKaro — Security: JWT authentication, password hashing, and dependencies.
"""
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import bcrypt
from jose import JWTError, jwt
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24  # 24 hours

_bearer = HTTPBearer(auto_error=False)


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
    exp: datetime


def create_access_token(
    user_id: UUID,
    tenant_id: UUID,
    role: str,
    is_anonymous: bool = False,
    expires_minutes: int = ACCESS_TOKEN_EXPIRE_MINUTES,
    token_version: int = 0,
) -> str:
    settings = get_settings()
    expire = datetime.now(UTC) + timedelta(minutes=expires_minutes)
    payload = {
        "sub": str(user_id),
        "tenant_id": str(tenant_id),
        "role": role,
        "is_anonymous": is_anonymous,
        "tv": int(token_version or 0),
        "exp": expire,
    }
    return jwt.encode(payload, settings.app_secret_key, algorithm=ALGORITHM)


def decode_token(token: str) -> TokenPayload:
    settings = get_settings()
    try:
        data = jwt.decode(token, settings.app_secret_key, algorithms=[ALGORITHM])
        return TokenPayload(**data)
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        ) from exc


# ── FastAPI Dependencies ────────────────────────────────────────────

class CurrentUser(BaseModel):
    user_id: UUID
    tenant_id: UUID
    role: str
    is_anonymous: bool


SESSION_EXPIRED_DETAIL = {"code": "session_expired", "message": "Your session has ended. Please sign in again."}
ACCOUNT_SUSPENDED_DETAIL = {"code": "account_suspended", "message": "This account is suspended. Contact support."}


async def _check_session(db: AsyncSession, payload: TokenPayload) -> None:
    """The token must match the user's current token_version and tenant; the tenant must be active."""
    from sqlalchemy import select
    from app.models import Tenant, User

    try:
        user_id, tenant_id = UUID(payload.sub), UUID(payload.tenant_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=SESSION_EXPIRED_DETAIL)
    row = (await db.execute(
        select(User.token_version, User.tenant_id, Tenant.is_active)
        .join(Tenant, Tenant.id == User.tenant_id)
        .where(User.id == user_id)
    )).first()
    if row is None or row.tenant_id != tenant_id or int(row.token_version or 0) != payload.tv:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=SESSION_EXPIRED_DETAIL)
    if not row.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ACCOUNT_SUSPENDED_DETAIL)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: AsyncSession = Depends(get_db),
) -> CurrentUser:
    """
    Dependency that returns the authenticated user.
    401 without a valid token, 401 {code: session_expired} after logout / password reset / user deletion,
    403 {code: account_suspended} when the tenant is suspended.
    """
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )
    payload = decode_token(credentials.credentials)
    await _check_session(db, payload)
    return CurrentUser(
        user_id=UUID(payload.sub),
        tenant_id=UUID(payload.tenant_id),
        role=payload.role,
        is_anonymous=payload.is_anonymous,
    )


async def get_optional_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: AsyncSession = Depends(get_db),
) -> CurrentUser | None:
    """
    Dependency for endpoints that work for both anonymous and authenticated users.
    Returns None for unauthenticated requests.
    """
    if credentials is None:
        return None
    try:
        return await get_current_user(credentials, db)
    except HTTPException:
        return None


def require_role(*roles: str):
    """Dependency factory: enforces that the current user has one of the given roles."""
    async def _check(user: Annotated[CurrentUser, Depends(get_current_user)]) -> CurrentUser:
        if user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires role: {', '.join(roles)}",
            )
        return user
    return _check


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
    row = res.first()
    if row is not None and not row.is_anonymous:
        if row.role in ("admin", "superadmin"):
            return user
        settings = get_settings()
        admin_emails = {e.strip().lower() for e in (settings.admin_emails or "").split(",") if e.strip()}
        if row.email and row.email_verified and row.email.strip().lower() in admin_emails:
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
    client_id = (get_settings().google_client_id or "").strip()
    if not client_id:
        return  # not configured (local dev); production must set GOOGLE_CLIENT_ID
    if client_id not in (data.get("aud"), data.get("azp"), data.get("issued_to")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google token was not issued for this application",
        )


async def verify_google_token(credential: str) -> GoogleUserInfo:
    """
    Verify a Google ID token (JWT) or OAuth2 access token via Google's tokeninfo endpoint.
    Requires aud/azp == GOOGLE_CLIENT_ID (when configured) and a verified email.
    """
    import httpx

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
