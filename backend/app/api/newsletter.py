"""
BidBharo — Newsletter (double opt-in) and email preference endpoints
Handles:
1. Public lead capture subscription (e.g. Landing page footer)
2. One-click CAN-SPAM / GDPR unsubscribe
3. Authenticated contractor email notification preference controls
"""
from datetime import UTC, datetime
import uuid

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from html import escape

from fastapi.responses import HTMLResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.messages import LABELS, page
from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limiter import rate_limiter
from app.core.security import CurrentUser, get_current_user
from app.models import NewsletterSubscriber, User
from app.services.email.tokens import InvalidToken, make_token, read_token
from app.services.email_service import get_email_service
from app.services.messages import consent, prefs

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/newsletter", tags=["newsletter"])


def _utc_now():
    return datetime.now(UTC).replace(tzinfo=None)


class SubscribeRequest(BaseModel):
    email: EmailStr
    name: str | None = Field(None, max_length=255)
    company: str | None = Field(None, max_length=255)
    source: str = Field("landing_page", max_length=64)


class UpdatePreferencesRequest(BaseModel):
    marketing_opt_in: bool
    tender_alerts_opt_in: bool
    newsletter_opt_in: bool
    weekly_summary_opt_in: bool | None = None  # left out: unchanged


CONFIRM_PURPOSE = "newsletter_confirm"
UNSUBSCRIBE_PURPOSE = "newsletter_unsubscribe"
WEEKLY_SUMMARY_OFF_PURPOSE = "weekly_summary_off"


def _no_salt(_subject: str) -> str:
    return ""


def _api_url(path: str) -> str:
    return get_settings().public_app_url.rstrip("/") + path


@router.post(
    "/subscribe",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(rate_limiter(max_requests=3, window_seconds=3600, key_prefix="newsletter_sub"))],
)
async def subscribe_newsletter(
    body: SubscribeRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Double opt-in: record a pending subscriber and email a confirmation link. Nothing is subscribed (in our
    table or in Brevo) until the link is clicked. 3 requests per hour per IP.
    """
    clean_email = body.email.strip().lower()
    subscriber = (await db.execute(
        select(NewsletterSubscriber).where(NewsletterSubscriber.email == clean_email)
    )).scalar_one_or_none()

    if subscriber is None:
        subscriber = NewsletterSubscriber(
            id=uuid.uuid4(), email=clean_email, is_active=False,
            name=body.name.strip() if body.name else None,
            company=body.company.strip() if body.company else None,
            opt_in_source=body.source or "landing_page",
        )
        db.add(subscriber)
        await db.flush()

    if not subscriber.is_active:
        confirm_url = _api_url(f"/api/newsletter/confirm?token={make_token(clean_email, CONFIRM_PURPOSE, ttl_days=7)}")
        try:
            await get_email_service().send_opt_in_confirmation_email(
                to_email=clean_email, name=body.name, company=body.company, confirm_url=confirm_url,
            )
        except Exception as e:
            logger.warning("newsletter_confirmation_email_failed", email=clean_email, error=str(e))

    # Same answer whether or not the address was already subscribed.
    return {"success": True, "status": "pending_confirmation",
            "message": "Check your inbox and click the link to confirm your subscription."}


@router.get("/confirm", response_class=HTMLResponse)
async def confirm_newsletter(token: str, db: AsyncSession = Depends(get_db)):
    """Confirmation link from the email: activates the subscription and syncs the Brevo contact."""
    try:
        clean_email = read_token(token, CONFIRM_PURPOSE, _no_salt)
    except InvalidToken:
        raise HTTPException(status_code=400, detail={"code": "invalid_token"})

    subscriber = (await db.execute(
        select(NewsletterSubscriber).where(NewsletterSubscriber.email == clean_email)
    )).scalar_one_or_none()
    if subscriber is None:
        subscriber = NewsletterSubscriber(id=uuid.uuid4(), email=clean_email, opt_in_source="confirm_link")
        db.add(subscriber)
    if not subscriber.is_active:
        consent.record(db, address=clean_email, changes=[("newsletter", "email", True)], source="newsletter_confirm")
    subscriber.is_active = True
    subscriber.updated_at = _utc_now()
    user = (await db.execute(select(User).where(User.email == clean_email))).scalar_one_or_none()
    if user:
        user.newsletter_opt_in = True
        user.opt_in_updated_at = _utc_now()
    await db.flush()

    try:
        res = await get_email_service().sync_brevo_contact(
            email=clean_email, name=subscriber.name, company=subscriber.company,
            marketing_opt_in=bool(user and user.marketing_opt_in), newsletter_opt_in=True,
            tender_alerts_opt_in=bool(user.tender_alerts_opt_in) if user else False,
        )
        if isinstance(res, dict) and res.get("contact_id"):
            subscriber.brevo_contact_id = str(res["contact_id"])[:64]
    except Exception as e:
        logger.warning("newsletter_brevo_sync_failed", email=clean_email, error=str(e))

    return HTMLResponse(
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Subscribed</title></head>"
        "<body style='font-family:sans-serif;padding:40px;'><h1>You are subscribed</h1>"
        "<p>Thank you. You will get the BidBharo newsletter at this address.</p>"
        f"<p><a href='{escape(_api_url('/'))}'>Go to BidBharo</a></p></body></html>"
    )


async def _perform_unsubscribe(token: str | None, db: AsyncSession) -> None:
    clean_email = _subject(token, UNSUBSCRIBE_PURPOSE)

    subscriber = (await db.execute(
        select(NewsletterSubscriber).where(NewsletterSubscriber.email == clean_email)
    )).scalar_one_or_none()
    if subscriber:
        subscriber.is_active = False
        subscriber.updated_at = _utc_now()
    user = (await db.execute(select(User).where(func.lower(User.email) == clean_email))).scalar_one_or_none()
    if user:
        user.marketing_opt_in = False
        user.newsletter_opt_in = False
        user.opt_in_updated_at = _utc_now()
    consent.record(db, user_id=user.id if user else None, address=clean_email, source="email_link",
                   changes=[("tips", "email", False), ("newsletter", "email", False)])
    await db.flush()

    try:
        await get_email_service().unsubscribe_brevo_contact(clean_email)
    except Exception as e:
        logger.warning("newsletter_brevo_unsub_failed", email=clean_email, error=str(e))


def _subject(token: str | None, purpose: str) -> str:
    if not token:
        raise HTTPException(status_code=400, detail={"code": "token_required"})
    try:
        return read_token(token, purpose, _no_salt)
    except InvalidToken:
        raise HTTPException(status_code=400, detail={"code": "invalid_token"}) from None


def _ask(what: str, email: str, path: str, token: str) -> HTMLResponse:
    """Asks once. Mail scanners open every link, so opening it must not change anything."""
    return page("Stop these emails?", f"<p><b>{escape(what)}</b> will no longer come to {escape(email)}.</p>"
                f"<form method='post' action='/api/newsletter{path}?token={escape(token)}'><button>Stop them</button></form>")


@router.get("/unsubscribe", response_class=HTMLResponse)
async def unsubscribe_newsletter_get(token: str | None = None):
    return _ask(LABELS["news"], _subject(token, UNSUBSCRIBE_PURPOSE), "/unsubscribe", token)


@router.post("/unsubscribe")
async def unsubscribe_newsletter(request: Request, token: str | None = None, db: AsyncSession = Depends(get_db)):
    """The button on the page above, a mail program's one-click button (RFC 8058: a form, not JSON), or {"token": ...}."""
    if not token:
        try:
            body = await request.json()
        except ValueError:
            body = None
        token = str(body.get("token") or "") if isinstance(body, dict) else None
    await _perform_unsubscribe(token, db)
    if "text/html" in request.headers.get("accept", ""):
        return page("Stopped", f"<p>You will get no more tips, offers or newsletters from us.</p><p><a href='{escape(_api_url('/'))}'>Go to BidBharo</a></p>")
    return {"success": True, "message": "You have been unsubscribed from BidBharo newsletters and product updates."}


@router.get("/weekly-summary/off", response_class=HTMLResponse)
async def weekly_summary_off_page(token: str = ""):
    return _ask(LABELS["weekly_summary"], _subject(token, WEEKLY_SUMMARY_OFF_PURPOSE), "/weekly-summary/off", token)


@router.post("/weekly-summary/off", response_class=HTMLResponse)
async def weekly_summary_off(token: str = "", db: AsyncSession = Depends(get_db)):
    """The button on that page, or the mail program's one-click button (RFC 8058)."""
    email = _subject(token, WEEKLY_SUMMARY_OFF_PURPOSE)
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user:
        consent.record(db, user_id=user.id, address=email, source="email_link",
                       changes=prefs.apply(user, {"streams": {"weekly_summary": {"email": False}}}))
        await db.commit()
    return HTMLResponse(
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Weekly summary off</title></head>"
        "<body style='font-family:sans-serif;padding:40px;'><h1>Weekly summary is off</h1>"
        "<p>You will not get this email again. Reminders about deadlines and papers continue. "
        "You can switch it back on in Settings.</p>"
        f"<p><a href='{escape(_api_url('/settings'))}'>Open Settings</a></p></body></html>"
    )


@router.get("/preferences")
async def get_email_preferences(
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Get current user's email opt-in and notification preferences.
    """
    u_res = await db.execute(select(User).where(User.id == user.user_id))
    u = u_res.scalar_one_or_none()
    if not u:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    return {
        "email": u.email,
        "marketing_opt_in": u.marketing_opt_in,
        "tender_alerts_opt_in": u.tender_alerts_opt_in,
        "newsletter_opt_in": u.newsletter_opt_in,
        "weekly_summary_opt_in": u.weekly_summary_opt_in,
        "opt_in_updated_at": u.opt_in_updated_at.isoformat() if u.opt_in_updated_at else None,
    }


@router.patch("/preferences")
async def update_email_preferences(
    body: UpdatePreferencesRequest,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Update user's email opt-in preferences and sync them with Brevo.
    """
    u_res = await db.execute(select(User).where(User.id == user.user_id))
    u = u_res.scalar_one_or_none()
    if not u:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    chosen = {"tips": body.marketing_opt_in, "tender_alerts": body.tender_alerts_opt_in, "newsletter": body.newsletter_opt_in}
    if body.weekly_summary_opt_in is not None:
        chosen["weekly_summary"] = body.weekly_summary_opt_in
    if body.tender_alerts_opt_in != u.tender_alerts_opt_in:
        # The older Settings page has one switch for alerts and reminders: it still moves both.
        chosen |= {"deadlines": body.tender_alerts_opt_in, "updates": body.tender_alerts_opt_in}
    changes = prefs.apply(u, {"streams": {k: {"email": v} for k, v in chosen.items()}})
    consent.record(db, user_id=u.id, address=u.email, source="settings", changes=changes)
    if u.email and any(stream == "newsletter" for stream, _, _ in changes):
        await consent.set_subscriber(db, u.email, u.newsletter_opt_in)
    u.opt_in_updated_at = _utc_now()

    await db.flush()

    # Sync with Brevo
    if u.email:
        email_service = get_email_service()
        try:
            if not body.marketing_opt_in:
                await email_service.unsubscribe_brevo_contact(u.email)
            else:
                await email_service.sync_brevo_contact(
                    email=u.email,
                    name=u.display_name,
                    marketing_opt_in=body.marketing_opt_in,
                    tender_alerts_opt_in=body.tender_alerts_opt_in,
                    newsletter_opt_in=body.newsletter_opt_in,
                )
        except Exception as e:
            logger.warning("brevo_pref_sync_failed", error=str(e))

    return {
        "success": True,
        "preferences": {
            "marketing_opt_in": u.marketing_opt_in,
            "tender_alerts_opt_in": u.tender_alerts_opt_in,
            "newsletter_opt_in": u.newsletter_opt_in,
            "weekly_summary_opt_in": u.weekly_summary_opt_in,
            "opt_in_updated_at": u.opt_in_updated_at.isoformat() if u.opt_in_updated_at else None,
        },
        "message": "Email preferences successfully updated and synchronized.",
    }
