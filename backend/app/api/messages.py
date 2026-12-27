"""
BidBharo — What each person gets, and what mail programs and Brevo tell us.
GET/PATCH /api/messages/preferences     — the table in Settings: kind of message x channel, and the reminder days
GET/POST  /api/messages/manage?token=   — the same choices from the link in an email, without signing in
GET/POST  /api/messages/off?token=      — stop one kind of email (POST alone is the mail program's one-click button)
POST      /api/messages/brevo/{secret}  — Brevo reports: delivered, opened, clicked, bounced, marked as spam
"""
from __future__ import annotations

import hmac
from datetime import datetime
from html import escape
from typing import Any, Literal

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_registered_user
from app.models import EmailLog, EmailSuppression, NewsletterSubscriber, User
from app.services.email.tokens import InvalidToken, read_token
from app.services.email_service import get_email_service
from app.services.messages import consent, links, prefs
from app.services.messages.control import get_control
from app.services.messages.stats import brevo_secret
from app.services.whatsapp_service import get_whatsapp_service

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/messages", tags=["messages"])


class Channels(BaseModel):
    email: bool | None = None
    whatsapp: bool | None = None


class PreferencesPatch(BaseModel):
    streams: dict[Literal["tender_alerts", "deadlines", "updates", "weekly_summary", "tips", "newsletter"], Channels] = Field(default_factory=dict)
    closing_days: list[Literal[7, 3, 1, 0]] | None = None


async def _me(db: AsyncSession, user: CurrentUser) -> User:
    u = await db.get(User, user.user_id)
    if u is None:
        raise HTTPException(status_code=404, detail="User not found")
    return u


async def _view(db: AsyncSession, u: User) -> dict[str, Any]:
    suppressed = await db.get(EmailSuppression, (u.email or "").strip().lower())
    return {**prefs.as_dict(u), "email": u.email,
            "email_problem": suppressed.reason if suppressed else None,
            "whatsapp": {"phone": u.whatsapp_phone or "", "on": bool(u.whatsapp_opt_in), "verified": u.whatsapp_verified_at is not None,
                         "available": get_whatsapp_service().readiness()["mode"] == "live",
                         "can_link": bool((await get_control(db)).whatsapp_number)}}


async def _apply(db: AsyncSession, u: User, changes: dict[str, Any], source: str) -> None:
    changed = prefs.apply(u, changes)
    consent.record(db, user_id=u.id, address=u.email, changes=changed, source=source)
    touched = {s for s, channel, _ in changed if channel == "email"}
    if "newsletter" in touched:  # the footer's sign-up list knows the address too
        await db.execute(update(NewsletterSubscriber).where(func.lower(NewsletterSubscriber.email) == u.email.lower())
                         .values(is_active=u.newsletter_opt_in))
    await db.commit()
    if touched & {"tips", "newsletter"}:
        try:
            email_svc = get_email_service()
            if u.marketing_opt_in or u.newsletter_opt_in:
                await email_svc.sync_brevo_contact(email=u.email, name=u.display_name, marketing_opt_in=u.marketing_opt_in,
                                                   newsletter_opt_in=u.newsletter_opt_in, tender_alerts_opt_in=u.tender_alerts_opt_in)
            else:
                await email_svc.unsubscribe_brevo_contact(u.email)
        except Exception as exc:  # our own record decides what we send; Brevo's copy can wait
            logger.warning("brevo_sync_failed", error=str(exc)[:200])


@router.get("/preferences")
async def get_preferences(db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_registered_user)):
    return await _view(db, await _me(db, user))


@router.patch("/preferences")
async def set_preferences(body: PreferencesPatch, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_registered_user)):
    u = await _me(db, user)
    streams = {k: {c: v for c, v in ch.model_dump().items() if v is not None} for k, ch in body.streams.items()}
    await _apply(db, u, {"streams": streams, "closing_days": body.closing_days}, "settings")
    return await _view(db, u)


# ── Links in emails ─────────────────────────────────────────────────

LABELS = {"tender_alerts": "New tenders for my alerts", "deadlines": "Deadlines, papers and guarantees", "updates": "Progress of my tenders",
          "weekly_summary": "Week ahead, on Mondays", "tips": "Tips and offers", "newsletter": "Newsletter", "news": "Tips, offers and newsletter"}


def page(title: str, inner: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(status_code=status, content=(
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<meta name='robots' content='noindex'><title>{escape(title)} · BidBharo</title><style>"
        "body{font-family:system-ui,sans-serif;background:#F6F8FB;color:#0F172A;margin:0;padding:32px 16px}"
        "main{max-width:520px;margin:0 auto;background:#fff;border:1px solid #E2E8F0;border-radius:14px;padding:28px}"
        "h1{font-size:21px;margin:0 0 12px;color:#013D8D}p{line-height:1.5;margin:0 0 14px}label{display:block;padding:11px 0;border-bottom:1px solid #EEF2F7}"
        "input{width:18px;height:18px;margin-right:10px;vertical-align:middle}a{color:#013D8D}"
        "button{margin-top:18px;background:#013D8D;color:#fff;border:0;border-radius:9px;padding:12px 20px;font-size:15px;font-weight:600;cursor:pointer}"
        f"</style></head><body><main><h1>{escape(title)}</h1>{inner}</main></body></html>"))


def _expired() -> HTMLResponse:
    return page("This link has expired", f"<p>Sign in and open Settings to choose what you get.</p><p><a href='{escape(links.url('/settings'))}'>Open Settings</a></p>", 400)


async def _by_email(db: AsyncSession, email: str) -> User | None:
    return (await db.execute(select(User).where(func.lower(User.email) == email))).scalar_one_or_none()


@router.get("/manage", response_class=HTMLResponse)
async def manage_page(token: str = "", db: AsyncSession = Depends(get_db)):
    try:
        email = read_token(token, links.MANAGE, lambda _s: "")
    except InvalidToken:
        return _expired()
    u = await _by_email(db, email)
    if u is None:
        subscribed = (await db.execute(select(NewsletterSubscriber.is_active).where(func.lower(NewsletterSubscriber.email) == email))).scalar_one_or_none()
        on = {"newsletter": bool(subscribed)}
    else:
        on = {s: c["email"] for s, c in prefs.as_dict(u)["streams"].items()}
    boxes = "".join(f"<label><input type='checkbox' name='{s}' value='1'{' checked' if v else ''}>{escape(LABELS[s])}</label>" for s, v in on.items())
    return page("What we send you", f"<p>Emails to {escape(email)}. Untick what you do not want.</p>"
                f"<form method='post' action='/api/messages/manage?token={escape(token)}'>{boxes}<button>Save</button></form>"
                "<p style='margin-top:18px;font-size:13px;color:#64748B'>Sign-in codes and receipts always come.</p>")


@router.post("/manage", response_class=HTMLResponse)
async def manage_save(request: Request, token: str = "", db: AsyncSession = Depends(get_db)):
    try:
        email = read_token(token, links.MANAGE, lambda _s: "")
    except InvalidToken:
        return _expired()
    form = await request.form()
    u = await _by_email(db, email)
    if u is None:
        await _subscriber(db, email, form.get("newsletter") == "1")
    else:
        await _apply(db, u, {"streams": {s: {"email": form.get(s) == "1"} for s in prefs.STREAMS}}, "email_link")
    return page("Saved", f"<p>From now on you get only what you chose.</p><p><a href='{escape(links.url('/'))}'>Go to BidBharo</a></p>")


async def _subscriber(db: AsyncSession, email: str, on: bool) -> None:
    changed = (await db.execute(update(NewsletterSubscriber).where(
        func.lower(NewsletterSubscriber.email) == email, NewsletterSubscriber.is_active.is_not(on)).values(is_active=on))).rowcount
    if changed:
        consent.record(db, address=email, changes=[("newsletter", "email", on)], source="email_link")
    await db.commit()


def _off_subject(token: str) -> tuple[str, str] | None:
    try:
        email, _, stream = read_token(token, links.OFF, lambda _s: "").rpartition("|")
    except InvalidToken:
        return None
    return (email, stream) if stream in LABELS else None


@router.get("/off", response_class=HTMLResponse)
async def off_page(token: str = ""):
    """Asks once. Mail scanners open every link, so opening it must not change anything."""
    found = _off_subject(token)
    if found is None:
        return _expired()
    email, stream = found
    return page("Stop these emails?", f"<p><b>{escape(LABELS[stream])}</b> will no longer come to {escape(email)}.</p>"
                f"<form method='post' action='/api/messages/off?token={escape(token)}'><button>Stop them</button></form>"
                f"<p style='margin-top:18px'><a href='{escape(links.manage_url(email))}'>Choose what you get instead</a></p>")


@router.post("/off", response_class=HTMLResponse)
async def off_now(token: str = "", db: AsyncSession = Depends(get_db)):
    found = _off_subject(token)
    if found is None:
        return _expired()
    email, stream = found
    which = ("tips", "newsletter") if stream == "news" else (stream,)
    u = await _by_email(db, email)
    if u is not None:
        await _apply(db, u, {"streams": {s: {"email": False} for s in which}}, "email_link")
    if "newsletter" in which:
        await _subscriber(db, email, False)
    return page("Stopped", f"<p>{escape(LABELS[stream])} will no longer come to {escape(email)}.</p>"
                f"<p><a href='{escape(links.manage_url(email))}'>Change this</a></p>")


# ── Brevo reports ───────────────────────────────────────────────────

_GONE = {"hard_bounce": "bounced", "invalid_email": "bounced", "spam": "complained"}


@router.post("/brevo/{secret}")
async def brevo_report(secret: str, request: Request, db: AsyncSession = Depends(get_db)):
    """The secret is in the address (Admin > Messages shows it). Opens made by a mail program on its own are not counted."""
    if not hmac.compare_digest(secret.encode(), brevo_secret().encode()):
        raise HTTPException(status_code=403, detail="Forbidden")
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid JSON") from None
    for event in body if isinstance(body, list) else [body]:
        if isinstance(event, dict):
            await _one_report(db, event)
    await db.commit()
    return {"ok": True}


async def _one_report(db: AsyncSession, event: dict[str, Any]) -> None:
    name, now = str(event.get("event") or ""), datetime.utcnow()
    email, message_id = str(event.get("email") or "").strip().lower()[:320], str(event.get("message-id") or "")[:128]
    values: dict[str, Any] = {}
    if name in ("delivered", "opened", "unique_opened", "click"):
        values["delivered_at"] = func.coalesce(EmailLog.delivered_at, now)
    if name in ("opened", "unique_opened", "click"):
        values["opened_at"] = func.coalesce(EmailLog.opened_at, now)
    if name == "click":
        values["clicked_at"] = func.coalesce(EmailLog.clicked_at, now)
    if name in _GONE:
        values["status"] = _GONE[name]
        values["error_message"] = str(event.get("reason") or name)[:500]
    if message_id and values:
        await db.execute(update(EmailLog).where(EmailLog.brevo_message_id == message_id).values(**values))
    if name in _GONE and email:
        # Only for an address we have written to: the report must not be a way to silence anyone else.
        known = (await db.execute(select(EmailLog.id).where(EmailLog.recipient_email == email).limit(1))).first()
        if known:
            await db.execute(pg_insert(EmailSuppression).values(email=email, reason=_GONE[name]).on_conflict_do_nothing())
    if name in ("spam", "unsubscribed") and email and (u := await _by_email(db, email)):
        consent.record(db, user_id=u.id, address=email, source="brevo_" + name,
                       changes=prefs.apply(u, {"streams": {"tips": {"email": False}, "newsletter": {"email": False}}}))
