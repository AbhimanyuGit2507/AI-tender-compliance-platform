"""
BidBharo — WhatsApp Webhook & Channel Preference Endpoints.

  GET  /api/whatsapp/webhook      — Meta Cloud webhook verification challenge
  POST /api/whatsapp/webhook      — Inbound STOP/UNSUBSCRIBE/START opt-out handling
  GET  /api/whatsapp/preferences  — Current user's WhatsApp & preferred_language settings
  PATCH /api/whatsapp/preferences — Update WhatsApp phone, opt-in consent, and preferred_language
"""
from __future__ import annotations

import hmac
from datetime import datetime
from typing import Any, Literal

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models import User
from app.services.whatsapp_service import normalize_indian_phone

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


def _extract_inbound_messages(payload: dict[str, Any]) -> list[tuple[str, str]]:
    """Extract (phone, text) pairs from Meta Cloud, Interakt, or Wati webhook payloads."""
    out: list[tuple[str, str]] = []
    # Meta Cloud API format
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            val = change.get("value") or {}
            for msg in val.get("messages") or []:
                frm = msg.get("from")
                txt = (msg.get("text") or {}).get("body") or ""
                if frm and txt:
                    out.append((str(frm), str(txt)))
    # Interakt / generic format
    if not out and payload.get("waId") and payload.get("text"):
        out.append((str(payload["waId"]), str(payload["text"])))
    if not out and payload.get("from") and payload.get("text"):
        out.append((str(payload["from"]), str(payload["text"])))
    return out


@router.post("/webhook")
async def receive_whatsapp_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    try:
        payload = await request.json()
    except Exception:
        return {"ok": True, "processed": 0}

    messages = _extract_inbound_messages(payload if isinstance(payload, dict) else {})
    updated = 0
    for raw_from, raw_text in messages:
        norm = normalize_indian_phone(raw_from if raw_from.startswith("+") else f"+{raw_from}")
        cmd = raw_text.strip().lower()
        if not norm:
            continue
        if cmd in STOP_KEYWORDS:
            users = (await db.execute(select(User).where(User.whatsapp_phone == norm))).scalars().all()
            for u in users:
                u.whatsapp_opt_in = False
                u.opt_in_updated_at = datetime.utcnow()
                updated += 1
            logger.info("whatsapp_opt_out", phone_suffix=norm[-4:], count=len(users))
        elif cmd in START_KEYWORDS:
            users = (await db.execute(select(User).where(User.whatsapp_phone == norm))).scalars().all()
            for u in users:
                u.whatsapp_opt_in = True
                u.opt_in_updated_at = datetime.utcnow()
                updated += 1
            logger.info("whatsapp_opt_in_webhook", phone_suffix=norm[-4:], count=len(users))
    if updated:
        await db.commit()
    return {"ok": True, "processed": len(messages), "updated": updated}

