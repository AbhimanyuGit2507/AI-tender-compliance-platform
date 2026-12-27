"""
Signed, expiring tokens for links in emails (newsletter confirm/unsubscribe, later the preference center).

Token = base64url(JSON {"s": subject, "p": purpose, "e": expiry}) "." base64url(HMAC-SHA256). The key is
APP_SECRET_KEY plus a per-subject salt, so rotating a subject's salt revokes every token issued for it.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Callable

from app.core.config import get_settings


class InvalidToken(ValueError):
    pass


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(body: str, salt: str) -> str:
    key = (get_settings().app_secret_key + "|" + (salt or "")).encode()
    return _b64(hmac.new(key, body.encode(), hashlib.sha256).digest())


def make_token(subject: str, purpose: str, ttl_days: int = 180, salt: str = "") -> str:
    body = _b64(json.dumps({"s": subject, "p": purpose, "e": int(time.time()) + ttl_days * 86_400},
                           separators=(",", ":")).encode())
    return f"{body}.{_sign(body, salt)}"


def read_token(token: str, purpose: str, salt_lookup: Callable[[str], str]) -> str:
    """Return the token's subject, or raise InvalidToken (bad format, signature, purpose or expired)."""
    try:
        body, sig = (token or "").split(".", 1)
        data = json.loads(_unb64(body))
        subject, token_purpose, expires = str(data["s"]), data["p"], int(data["e"])
    except Exception as exc:
        raise InvalidToken("malformed token") from exc
    if not hmac.compare_digest(sig.encode(), _sign(body, salt_lookup(subject)).encode()):  # bytes: a typed "é" is only a wrong signature
        raise InvalidToken("bad signature")
    if token_purpose != purpose:
        raise InvalidToken("wrong purpose")
    if expires < time.time():
        raise InvalidToken("expired")
    return subject
