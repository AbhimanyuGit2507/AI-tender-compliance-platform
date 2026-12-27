"""Links inside messages: signed links that change one person's choices without a sign-in, and the site address they start with."""
from __future__ import annotations

import time

import httpx
import structlog

from app.core.config import get_settings
from app.services.email.tokens import make_token

logger = structlog.get_logger(__name__)

MANAGE, OFF, FEEDBACK = "msg_manage", "msg_off", "alert_feedback"
FALLBACK_SITE = "https://bidbharo.vercel.app"
RECHECK_SECONDS = 3600
_checked = 0.0
_configured: str | None = None
site_status: dict[str, object] = {"checked": False, "ok": None}


def url(path: str) -> str:
    return get_settings().public_app_url.rstrip("/") + path


def manage_url(email: str) -> str:
    return url("/api/messages/manage?token=" + make_token(email.strip().lower(), MANAGE, ttl_days=365))


def off_url(email: str, stream: str) -> str:
    return url("/api/messages/off?token=" + make_token(f"{email.strip().lower()}|{stream}", OFF, ttl_days=365))


async def _is_our_site(base: str) -> bool:
    """Does this address answer with our own API? A parked domain answers 200 with somebody else's page."""
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            res = await client.get(base.rstrip("/") + "/api/health")
        return res.status_code == 200 and "json" in res.headers.get("content-type", "") and isinstance(res.json(), dict)
    except (httpx.HTTPError, ValueError):
        return False


async def check_site(force: bool = False) -> None:
    """
    Production only: while PUBLIC_APP_URL does not open this app (the domain is parked or not pointed here yet), links
    in messages use the address that does. Checked every hour, so the real domain takes over by itself.
    """
    global _checked, _configured
    settings = get_settings()
    if not settings.is_production or (not force and _checked and time.monotonic() - _checked < RECHECK_SECONDS):
        return
    _checked = time.monotonic()
    _configured = _configured or settings.public_app_url
    ok = await _is_our_site(_configured)
    settings.public_app_url = _configured if ok or not settings.is_production else FALLBACK_SITE
    site_status.update(checked=True, ok=ok, configured=_configured, used=settings.public_app_url)
    if not ok:
        logger.error("public_app_url_is_not_our_site", configured=_configured, used=settings.public_app_url)
