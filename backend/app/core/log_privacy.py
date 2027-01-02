"""Keeps people's email addresses out of the server logs; the email log in the admin pages has them in full."""
from __future__ import annotations

import structlog

_KEYS = ("email", "recipient", "to_email")


def mask_email(address: str) -> str:
    """asha@example.in -> as***@example.in"""
    name, at, domain = address.partition("@")
    return f"{name[:2]}***{at}{domain}"


def mask_emails(_logger, _method: str, event: dict) -> dict:
    for key in _KEYS:
        if isinstance(event.get(key), str):
            event[key] = mask_email(event[key])
    return event


def configure_logging() -> None:
    processors = structlog.get_config()["processors"]
    if mask_emails not in processors:
        structlog.configure(processors=[mask_emails, *processors])
