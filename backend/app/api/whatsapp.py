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
import re
import secrets
from datetime import datetime
from typing import Any, Literal

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.safe_input import read_body
from app.core.security import CurrentUser, get_current_user, get_registered_user
from app.models import User, WebhookReceipt, WhatsAppLog
from app.services.messages import consent, prefs
from app.services.messages.control import get_control
from app.services.whatsapp_service import get_whatsapp_service, normalize_indian_phone

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp"])

STOP_KEYWORDS = {"stop", "unsubscribe", "cancel", "optout", "opt out", "ruk", "ruko", "roko", "band", "रोको", "बंद", "थांबवा", "બંધ"}
STOP_MAX_WORDS = 6  # "Stop all these messages please"; a longer text that begins with "band" is about something else
START_KEYWORDS = {"start", "subscribe", "optin", "opt in"}
NEW_KEYWORDS = {"new", "new tenders", "naya", "naye tender", "नया", "नए टेंडर"}
ASK_KEYWORDS = {"due", "help", "tenders", "मदद"} | NEW_KEYWORDS
NEW_AT_MOST = 6  # tenders in one answer
_EDGES = ".,;:!?…।'\"“”‘’()*_-"
_START_CODE = re.compile(r"^start\s+([a-z0-9]{8})$")
HELP_TEXT = ("Write NEW for the latest tenders your alerts found, DUE to see which of your tenders close next, or STOP to stop these messages. "
             "Choose what you get in Settings on BidBharo.")


def _command(text: str) -> str:
    """The message as a command: small letters, one space, no punctuation around words. A short text that begins with a stop word is "stop"."""
    words = [w for w in (w.strip(_EDGES) for w in text.lower().split()) if w not in ("", "please", "pls", "plz")]
    if words and len(words) <= STOP_MAX_WORDS and (words[0].replace("-", "") in STOP_KEYWORDS or " ".join(words[:2]) in STOP_KEYWORDS):
        return "stop"
    return " ".join(words)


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
        "whatsapp_verified": u.whatsapp_verified_at is not None,
        "whatsapp_number": (await get_control(db)).whatsapp_number,
    }


@router.post("/link")
async def make_start_link(user: CurrentUser = Depends(get_registered_user), db: AsyncSession = Depends(get_db)):
    """
    A link that opens WhatsApp with "START <code>" written to our number. Sending it proves the number is theirs and is
    their yes, so nobody can sign up somebody else's phone.
    """
    number = (await get_control(db)).whatsapp_number
    if not number or get_whatsapp_service().readiness()["mode"] != "live":
        raise HTTPException(status_code=409, detail={"code": "whatsapp_off", "message": "WhatsApp messages are not switched on yet."})
    u = await db.get(User, user.user_id)
    code = (u.message_prefs or {}).get("wa_code") or "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(8))
    u.message_prefs = {**(u.message_prefs or {}), "wa_code": code}
    await db.commit()
    return {"url": f"https://wa.me/{number.lstrip('+')}?text=START%20{code.upper()}"}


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

    wants = bool(body.whatsapp_opt_in and norm_phone)
    if wants != bool(u.whatsapp_opt_in) or (wants and u.whatsapp_phone != norm_phone):
        consent.record(db, user_id=u.id, address=norm_phone or u.whatsapp_phone, source="settings",
                       changes=[("whatsapp", "whatsapp", wants)])
    if u.whatsapp_phone != norm_phone:
        u.whatsapp_verified_at = None  # a new number has to be confirmed from its own phone
    u.whatsapp_phone = norm_phone
    u.whatsapp_opt_in = wants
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


async def _delivery_updates(db: AsyncSession, payload: dict[str, Any]) -> None:
    """Meta Cloud: sent, delivered, read and failed marks, and a person's own "stop offers" choice inside WhatsApp."""
    for entry in _dicts(payload.get("entry")):
        for change in _dicts(entry.get("changes")):
            value = change.get("value") if isinstance(change.get("value"), dict) else {}
            for st in _dicts(value.get("statuses")):
                status, now = st.get("status"), datetime.utcnow()
                if not st.get("id") or status not in ("delivered", "read", "failed"):
                    continue
                values: dict[str, Any] = {"status": status}
                if status == "failed":
                    values["error_message"] = json.dumps(_dicts(st.get("errors")))[:1000]
                else:
                    values["delivered_at"] = func.coalesce(WhatsAppLog.delivered_at, now)
                if status == "read":
                    values["read_at"] = now
                done = ("read",) if status == "read" else ("read", "delivered") if status == "delivered" else ()
                await db.execute(update(WhatsAppLog).where(WhatsAppLog.provider_message_id == str(st["id"])[:128],
                                                           WhatsAppLog.status.notin_(done or ("-",))).values(**values))
            for p in _dicts(value.get("user_preferences")):
                phone = normalize_indian_phone(f"+{p.get('wa_id') or ''}")
                if p.get("category") != "marketing_messages" or p.get("value") not in ("stop", "resume") or not phone:
                    continue
                for u in (await db.execute(select(User).where(User.whatsapp_phone == phone))).scalars():
                    # "resume" lifts Meta's block; our own yes to tips has to be given to us.
                    if p["value"] == "stop":
                        consent.record(db, user_id=u.id, address=phone, source="whatsapp_app",
                                       changes=prefs.apply(u, {"streams": {"tips": {"whatsapp": False}, "tender_alerts": {"whatsapp": False}}}))


async def _answer(db: AsyncSession, phone: str, command: str) -> None:
    """DUE: the tenders this person's companies have closing next. NEW: what their alerts found. Only to a confirmed number."""
    u = (await db.execute(select(User).where(User.whatsapp_phone == phone, User.whatsapp_verified_at.is_not(None))
                          .order_by(User.created_at).limit(1))).scalar_one_or_none()
    text = HELP_TEXT
    if u and command in ("due", "tenders"):
        from app.services.desk import deadlines
        from app.services.memberships import companies_of
        due = await deadlines(db, [t.id for t, _ in await companies_of(db, u.id)], 30)
        rows = sorted((t for ts in due.values() for t in ts), key=lambda t: t["closing_at"])[:8]
        text = "\n".join(f"{t['closing_at'][:10]}: {t['title'][:90]}" for t in rows) or "None of your tenders closes in the next 30 days."
    elif u and command in NEW_KEYWORDS:
        from app.services.alerts import recent_matches
        from app.services.memberships import companies_of
        from app.services.messages import links
        found = await recent_matches(db, u.id, [t.id for t, _ in await companies_of(db, u.id)])
        text = "\n\n".join(f"{t['title'][:140]}\nValue {t['value']}, closes {t['closing']}\n{links.url('/find/' + t['irn'])}" for t in found[:NEW_AT_MOST])
        if len(found) > NEW_AT_MOST:
            text += f"\n\n{len(found) - NEW_AT_MOST} more: {links.url('/alerts')}"
        text = text or f"Your alerts found nothing new in the last 7 days. See or change them: {links.url('/alerts')}"
    await get_whatsapp_service().reply(phone, text)


@router.post("/webhook")
async def receive_whatsapp_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    raw = await read_body(request)
    if not _from_provider(raw, request):
        raise HTTPException(status_code=401, detail={"code": "bad_signature", "message": "Unsigned webhook call refused."})
    try:
        payload = json.loads(raw)
    except ValueError:
        return {"ok": True, "processed": 0}

    payload = payload if isinstance(payload, dict) else {}
    await _delivery_updates(db, payload)
    messages = _extract_inbound_messages(payload)
    updated = 0
    for raw_from, raw_text, message_id in messages:
        phone = normalize_indian_phone(raw_from if raw_from.startswith("+") else f"+{raw_from}")
        command = _command(raw_text)
        code = _START_CODE.match(command)
        if not phone or not (code or command in {"stop"} | START_KEYWORDS | ASK_KEYWORDS) or not await _first_time(db, message_id):
            continue
        if command in ASK_KEYWORDS:
            await _answer(db, phone, command)
            continue
        wants = bool(code) or command in START_KEYWORDS
        whose = User.message_prefs["wa_code"].astext == code.group(1) if code else User.whatsapp_phone == phone
        users = (await db.execute(select(User).where(whose))).scalars().all()
        if code and not users:  # the code works once; sent again from the linked phone it is an ordinary START
            users = (await db.execute(select(User).where(User.whatsapp_phone == phone))).scalars().all()
        for u in users:
            u.message_prefs = {k: v for k, v in (u.message_prefs or {}).items() if k != "wa_code"}
            u.whatsapp_phone, u.whatsapp_opt_in = phone, wants
            if wants:
                u.whatsapp_verified_at = datetime.utcnow()
            u.opt_in_updated_at = datetime.utcnow()
            consent.record(db, user_id=u.id, address=phone, source="whatsapp_reply", wording=raw_text.strip()[:300],
                           changes=[("whatsapp", "whatsapp", wants)])
        updated += len(users)
        await get_whatsapp_service().reply(phone, (
            f"You will get your tender deadlines here. {HELP_TEXT}" if wants else "Stopped. You will get no more messages from BidBharo here.")
            if users else "This number is not linked to a BidBharo account. Open Settings on BidBharo to link it.")
        logger.info("whatsapp_opt_change", opt_in=wants, phone_suffix=phone[-4:], count=len(users))
    await db.commit()
    return {"ok": True, "processed": len(messages), "updated": updated}
