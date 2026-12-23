"""
BidBharo — WhatsApp Webhook & Channel Preference Endpoints.

  GET  /api/whatsapp/webhook      — Meta Cloud webhook verification challenge
  POST /api/whatsapp/webhook      — Inbound STOP/UNSUBSCRIBE/START opt-out handling
  GET  /api/whatsapp/preferences  — Current user's WhatsApp & preferred_language settings
  PATCH /api/whatsapp/preferences — Update WhatsApp phone, opt-in consent, and preferred_language
"""
from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime
from typing import Any, Literal

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models import User, WebhookReceipt
from app.services.whatsapp_service import get_whatsapp_service, normalize_indian_phone

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp"])

STOP_KEYWORDS = {"stop", "unsubscribe", "cancel", "optout", "opt out", "ruk", "band"}
START_KEYWORDS = {"start", "subscribe", "optin", "opt in", "yes"}


class ChannelPreferencesUpdate(BaseModel):
    whatsapp_phone: str | None = Field(None, max_length=24)
    whatsapp_opt_in: bool = False
    preferred_language: Literal["en", "hi", "hinglish"] = "en"


@router.get("/preferences")
async def get_channel_preferences(
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    u = await db.get(User, user.user_id)
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    return {
        "whatsapp_phone": u.whatsapp_phone or "",
        "whatsapp_opt_in": bool(u.whatsapp_opt_in),
        "preferred_language": u.preferred_language or "en",
        "whatsapp_provider": get_settings().whatsapp_provider,
        # False: the choice is saved, but no message is sent until a provider is connected.
        "whatsapp_available": get_whatsapp_service().readiness()["mode"] == "live",
    }


@router.patch("/preferences")
async def update_channel_preferences(
    body: ChannelPreferencesUpdate,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    u = await db.get(User, user.user_id)
    if not u:
        raise HTTPException(status_code=404, detail="User not found")

    raw_phone = (body.whatsapp_phone or "").strip()
    norm_phone: str | None = None
    if raw_phone:
        norm_phone = normalize_indian_phone(raw_phone)
        if not norm_phone:
            raise HTTPException(status_code=422, detail="Enter a valid WhatsApp number (e.g. +919876543210).")
    if body.whatsapp_opt_in and not norm_phone:
        raise HTTPException(status_code=422, detail="Provide a valid WhatsApp phone number to enable alerts.")

    u.whatsapp_phone = norm_phone
    u.whatsapp_opt_in = bool(body.whatsapp_opt_in and norm_phone)
    u.preferred_language = body.preferred_language
    u.opt_in_updated_at = datetime.utcnow()
    await db.commit()
    return {
        "success": True,
        "whatsapp_phone": u.whatsapp_phone or "",
        "whatsapp_opt_in": bool(u.whatsapp_opt_in),
        "preferred_language": u.preferred_language,
    }


@router.get("/webhook")
async def verify_whatsapp_webhook(
    hub_mode: str | None = Query(None, alias="hub.mode"),
    hub_verify_token: str | None = Query(None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(None, alias="hub.challenge"),
):
    expected = (get_settings().whatsapp_webhook_verify_token or "").strip()
    if hub_mode == "subscribe" and expected and hmac.compare_digest(hub_verify_token or "", expected):
        return PlainTextResponse(hub_challenge or "")
    raise HTTPException(status_code=403, detail="Webhook verification failed")


def _from_provider(raw: bytes, request: Request) -> bool:
    """
    Did our WhatsApp provider send this? Meta signs the raw body with the app secret (X-Hub-Signature-256).
    Interakt and Wati publish no signature scheme, so for them the webhook URL must carry our own secret
    (?token=..., or an X-Webhook-Secret header). Nothing configured: nothing is accepted.
    """
    s = get_settings()
    app_secret = s.whatsapp_app_secret.strip()
    signature = request.headers.get("x-hub-signature-256") or ""
    if app_secret and signature:
        expected = "sha256=" + hmac.new(app_secret.encode(), raw, hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature.encode(), expected.encode())
    secret = s.whatsapp_webhook_secret.strip()
    given = request.headers.get("x-webhook-secret") or request.query_params.get("token") or ""
    return s.whatsapp_provider in ("interakt", "wati") and bool(secret) and hmac.compare_digest(given.encode(), secret.encode())


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def _extract_inbound_messages(payload: dict[str, Any]) -> list[tuple[str, str, str | None]]:
    """(phone, text, message id) of each message in a Meta Cloud, Interakt or Wati payload."""
    out: list[tuple[str, str, str | None]] = []
    for entry in _dicts(payload.get("entry")):
        for change in _dicts(entry.get("changes")):
            for msg in _dicts((change.get("value") or {}).get("messages")):
                text = (msg.get("text") or {}).get("body")
                if msg.get("from") and text:
                    out.append((str(msg["from"]), str(text), msg.get("id")))
    sender = payload.get("waId") or payload.get("from")
    if not out and sender and payload.get("text"):
        out.append((str(sender), str(payload["text"]), payload.get("id") or payload.get("whatsappMessageId")))
    return out


async def _first_time(db: AsyncSession, message_id: str | None) -> bool:
    """Providers deliver a message more than once; an old START must not undo a later STOP."""
    if not message_id:
        return True
    stmt = pg_insert(WebhookReceipt).values(provider="whatsapp", event_id=str(message_id)[:190])
    return (await db.execute(stmt.on_conflict_do_nothing().returning(WebhookReceipt.event_id))).first() is not None


@router.post("/webhook")
async def receive_whatsapp_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    raw = await request.body()
    if not _from_provider(raw, request):
        raise HTTPException(status_code=401, detail={"code": "bad_signature", "message": "Unsigned webhook call refused."})
    try:
        payload = json.loads(raw)
    except ValueError:
        return {"ok": True, "processed": 0}

    messages = _extract_inbound_messages(payload if isinstance(payload, dict) else {})
    updated = 0
    for raw_from, raw_text, message_id in messages:
        phone = normalize_indian_phone(raw_from if raw_from.startswith("+") else f"+{raw_from}")
        command = raw_text.strip().lower()
        if not phone or command not in STOP_KEYWORDS | START_KEYWORDS or not await _first_time(db, message_id):
            continue
        wants = command in START_KEYWORDS
        users = (await db.execute(select(User).where(User.whatsapp_phone == phone))).scalars().all()
        for u in users:
            u.whatsapp_opt_in = wants
            u.opt_in_updated_at = datetime.utcnow()
        updated += len(users)
        logger.info("whatsapp_opt_change", opt_in=wants, phone_suffix=phone[-4:], count=len(users))
    await db.commit()
    return {"ok": True, "processed": len(messages), "updated": updated}
