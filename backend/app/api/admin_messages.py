"""
BidBharo — Admin > Messages.
GET    /api/admin/comms/messages             — every automatic message: on/off, words, 30-day results; hours and limits
PATCH  /api/admin/comms/control              — hours, limits, pause
PATCH  /api/admin/comms/messages/{key}       — switch a channel, edit or reset the words
POST   /api/admin/comms/messages/{key}/preview | /test
GET    /api/admin/comms/health               — is sending set up; who said yes to what
GET    /api/admin/comms/suppressions, DELETE — addresses that bounced or complained
GET    /api/admin/comms/audience             — how many people a campaign would reach
GET/POST /api/admin/comms/campaigns, POST .../test, .../{id}/cancel, .../{id}/continue
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import desc, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, require_admin_user
from app.models import EmailCampaign, EmailSuppression, User
from app.services.alert_ideas import KINDS
from app.services.audit_service import log_audit_event
from app.services.email_service import get_email_service
from app.services.messages import campaigns, control, limits, links, stats
from app.services.messages.catalog import BY_KEY, MESSAGES
from app.services.messages.segments import SEGMENTS, people
from app.services.whatsapp_service import PRICE_INR, WHATSAPP_TEMPLATES, get_whatsapp_service

router = APIRouter(prefix="/api/admin/comms", tags=["admin"])

SAMPLE = {"name": "Asha", "tender": "Construction of 4 km cement concrete road, Nashik", "closing": "18 Jan 2027, 15:00 IST", "credits": 25,
          "plan": "Growth pack", "amount": "499", "read": 4, "done": 1, "alerts": "Your tender alerts are still running.",
          "suggestion": "From your papers we would start with: Roads in Maharashtra.", "guides": "", "tender_id": "sample"}


def _refuse(message: str, code: str = "invalid") -> HTTPException:
    return HTTPException(status_code=422, detail={"code": code, "message": message})


async def _audit(db, request: Request, admin: CurrentUser, action: str, what: str, details: dict[str, Any]) -> None:
    await log_audit_event(action=f"admin.{action}", tenant_id=admin.tenant_id, user_id=admin.user_id, resource_type="messages",
                          resource_id=what, details=details, request=request, db=db)
    await db.commit()


async def _message(db, m, numbers: dict[str, Any]) -> dict[str, Any]:
    template = WHATSAPP_TEMPLATES.get(m.whatsapp or "")
    return {
        "key": m.key, "name": m.name, "purpose": m.purpose, "when": m.when, "stream": m.stream, "goal": m.goal,
        "email": await control.is_on(m.key, "email", db),
        "whatsapp": await control.is_on(m.key, "whatsapp", db) if template else None,
        "whatsapp_template": {"name": m.whatsapp, "category": template["category"], "text": template["body_preview"],
                              "price_inr": round(PRICE_INR[template["category"]], 2)} if template else None,
        "text": await control.text_of(m.key, db) if m.text else None, "default_text": m.text, "variables": m.variables,
        "edited": bool((await control.overrides(db)).get(m.key, {}).get("text")),
        "results": numbers[m.key],
    }


@router.get("/messages")
async def list_messages(db: AsyncSession = Depends(get_db), admin: CurrentUser = Depends(require_admin_user)):
    numbers = await stats.by_message(db)
    return {"control": (await control.get_control(db)).model_dump(), "messages": [await _message(db, m, numbers) for m in MESSAGES]}


@router.patch("/control")
async def change_control(changes: dict[str, Any], request: Request, db: AsyncSession = Depends(get_db),
                         admin: CurrentUser = Depends(require_admin_user)):
    unknown = set(changes) - set(control.Control.model_fields)
    if unknown:
        raise _refuse(f"Unknown setting: {', '.join(sorted(unknown))}")
    try:
        new = await control.save_control(db, changes, admin.user_id)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise _refuse(str(first["msg"]).removeprefix("Value error, ")) from None
    except ValueError as exc:
        raise _refuse(str(exc)) from None
    await _audit(db, request, admin, "messages_control", "control", changes)
    return new.model_dump()


class MessagePatch(BaseModel):
    email: bool | None = None
    whatsapp: bool | None = None
    text: dict[str, str] | None = None
    reset_text: bool = False


def _known(key: str):
    m = BY_KEY.get(key)
    if m is None:
        raise HTTPException(status_code=404, detail="Unknown message")
    return m


@router.patch("/messages/{key}")
async def change_message(key: str, body: MessagePatch, request: Request, db: AsyncSession = Depends(get_db),
                         admin: CurrentUser = Depends(require_admin_user)):
    m = _known(key)
    if m.purpose == "account" and (body.email is not None or body.whatsapp is not None):
        raise _refuse("Sign-in codes, receipts and invites are always sent.", "always_on")
    changes: dict[str, Any] = {"email": body.email, "whatsapp": body.whatsapp}
    if body.text is not None or body.reset_text:
        changes["text"] = None if body.reset_text else body.text
    try:
        await control.save_override(db, key, changes, admin.user_id)
    except ValueError as exc:
        raise _refuse(str(exc)) from None
    await _audit(db, request, admin, "message_changed", key, {k: v for k, v in changes.items() if v is not None or k == "text"})
    return await _message(db, m, await stats.by_message(db))


class Words(BaseModel):
    text: dict[str, str] | None = None


async def _sample(db, key: str, body: Words) -> dict[str, Any]:
    m = _known(key)
    if m.text is None:
        raise _refuse("This message is made from the tender's own data. Its words cannot be edited.")
    try:
        w = {**m.text, **(control.check_text(key, body.text) if body.text else await control.text_of(key, db))}
    except ValueError as exc:
        raise _refuse(str(exc)) from None
    return {"subject": control.fill(w["subject"], SAMPLE), "heading": control.fill(w["heading"], SAMPLE), "cta_label": w["button"],
            "paragraphs": [p for p in control.fill(w["body"], SAMPLE).splitlines() if p.strip()], "cta_url": links.url(control.fill(w["path"], SAMPLE))}


async def _my_email(db, admin: CurrentUser) -> str:
    u = await db.get(User, admin.user_id)
    if not u or not u.email:
        raise _refuse("Your admin account has no email address.")
    return u.email


@router.post("/messages/{key}/preview")
async def preview_message(key: str, body: Words, db: AsyncSession = Depends(get_db), admin: CurrentUser = Depends(require_admin_user)):
    s = await _sample(db, key, body)
    return {"subject": s["subject"], "html": get_email_service().lifecycle_html(s["heading"], s["paragraphs"], s["cta_label"], s["cta_url"])}


@router.post("/messages/{key}/test")
async def test_message(key: str, body: Words, db: AsyncSession = Depends(get_db), admin: CurrentUser = Depends(require_admin_user)):
    s, to = await _sample(db, key, body), await _my_email(db, admin)
    res = await get_email_service().send_lifecycle_email(to_email=to, template_type="admin_test", **{**s, "subject": f"[TEST] {s['subject']}"})
    return {"recipient": to, "success": bool(res.get("success")), "status": res.get("status")}


@router.get("/health")
async def sending_health(db: AsyncSession = Depends(get_db), admin: CurrentUser = Depends(require_admin_user)):
    return await stats.health(db)


@router.get("/suppressions")
async def list_suppressions(db: AsyncSession = Depends(get_db), admin: CurrentUser = Depends(require_admin_user)):
    rows = (await db.execute(select(EmailSuppression).order_by(desc(EmailSuppression.created_at)).limit(200))).scalars()
    return [{"email": r.email, "reason": r.reason, "created_at": r.created_at.isoformat() + "Z"} for r in rows]


@router.delete("/suppressions/{email}", status_code=204)
async def lift_suppression(email: str, request: Request, db: AsyncSession = Depends(get_db), admin: CurrentUser = Depends(require_admin_user)):
    row = await db.get(EmailSuppression, email.strip().lower())
    if row is None:
        raise HTTPException(status_code=404, detail="Not in the list")
    if row.reason == "complained":
        raise _refuse("They marked our mail as spam. Write to them only if they ask you to.", "complained")
    await db.delete(row)
    await _audit(db, request, admin, "suppression_lifted", row.email, {})


# ── Campaigns ───────────────────────────────────────────────────────

class CampaignDraft(BaseModel):
    channel: Literal["email", "whatsapp"] = "email"
    subject: str = Field(min_length=3, max_length=255)
    body: str = Field(min_length=5, max_length=12000)
    segment: str = "newsletter"
    badge: str = Field("Announcement", min_length=1, max_length=40)
    cta_label: str | None = Field(None, max_length=60)
    cta_path: str | None = Field(None, max_length=300)
    state: str | None = Field(None, max_length=40)
    work: str | None = Field(None, max_length=40)
    holdout_pct: int = Field(0, ge=0, le=50)
    scheduled_at: datetime | None = None  # with its time zone; empty: now
    idempotency_key: str | None = Field(None, pattern=r"^[A-Za-z0-9-]{8,64}$")

    @field_validator("cta_path")
    @classmethod
    def _own_page(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if v and (not v.startswith("/") or v.startswith("//") or "\\" in v):
            raise ValueError("The button opens a page of BidBharo: start with one slash, like /find")
        return v or None

    @field_validator("segment")
    @classmethod
    def _segment(cls, v: str) -> str:
        if v not in SEGMENTS:
            raise ValueError("Unknown group")
        return v

    @property
    def audience(self) -> dict[str, str]:
        return {k: v for k, v in (("state", self.state), ("work", self.work)) if v}


async def _campaign(db, c: EmailCampaign, with_results: bool = True) -> dict[str, Any]:
    return {
        "id": str(c.id), "subject": c.subject, "channel": c.channel, "segment": c.segment, "segment_name": SEGMENTS.get(c.segment, c.segment),
        "audience": c.audience or {}, "status": c.status, "holdout_pct": c.holdout_pct,
        "scheduled_at": c.scheduled_at.isoformat() + "Z" if c.scheduled_at else None,
        "created_at": c.created_at.isoformat() + "Z" if c.created_at else None,
        "finished_at": c.finished_at.isoformat() + "Z" if c.finished_at else None,
        "total_recipients": c.total_recipients, "sent_count": c.sent_count, "failed_count": c.failed_count,
        "results": await campaigns.results(db, c) if with_results else None,
    }


@router.get("/audience")
async def audience(segment: str = Query("newsletter"), channel: Literal["email", "whatsapp"] = "email", state: str | None = None,
                   work: str | None = None, db: AsyncSession = Depends(get_db), admin: CurrentUser = Depends(require_admin_user)):
    try:
        found = await people(db, segment, channel, {"state": state, "work": work})
    except ValueError as exc:
        raise _refuse(str(exc)) from None
    ctl = await control.get_control(db)
    recent = await limits.recent_marketing(db, *(([p.address for p in found], []) if channel == "email" else ([], [p.address for p in found])))
    price = PRICE_INR["MARKETING"] if channel == "whatsapp" else 0
    return {"count": len(found), "no_room_now": sum(not limits.room(recent.get(p.address), ctl) for p in found),
            "cost_inr": round(len(found) * price, 2), "in_hours": limits.in_hours(ctl), "paused": ctl.marketing_paused,
            "segments": SEGMENTS, "works": {k: name for k, (name, _) in KINDS.items()}}


@router.get("/campaigns")
async def list_campaigns(db: AsyncSession = Depends(get_db), admin: CurrentUser = Depends(require_admin_user)):
    rows = (await db.execute(select(EmailCampaign).order_by(desc(EmailCampaign.created_at)).limit(30))).scalars().all()
    return [await _campaign(db, c) for c in rows]


@router.post("/campaigns/test")
async def test_campaign(body: CampaignDraft, db: AsyncSession = Depends(get_db), admin: CurrentUser = Depends(require_admin_user)):
    if body.channel == "whatsapp":
        u = await db.get(User, admin.user_id)
        if not u or not u.whatsapp_phone:
            raise _refuse("Add your WhatsApp number in Settings first.")
        res = await get_whatsapp_service().send_template(u.whatsapp_phone, "offer_update", [
            u.display_name or "there", " ".join(body.body.split())[:600], links.url(body.cta_path or "/today")], user_id=u.id, tenant_id=u.tenant_id)
        return {"recipient": u.whatsapp_phone, "success": bool(res.get("success")), "status": res.get("status")}
    to = await _my_email(db, admin)
    res = await get_email_service().send_broadcast_email(to, f"[TEST] {body.subject}", body.body, badge=body.badge, cta_label=body.cta_label,
                                                         cta_path=body.cta_path, test=True)
    return {"recipient": to, "success": bool(res.get("success")), "status": res.get("status")}


@router.post("/campaigns", status_code=201)
async def create_campaign(body: CampaignDraft, request: Request, db: AsyncSession = Depends(get_db),
                          admin: CurrentUser = Depends(require_admin_user)):
    if not body.idempotency_key:
        raise _refuse("Reload the page and send again.", "idempotency_key_required")
    if not await control.is_on("broadcast", body.channel, db):
        raise _refuse(f"Campaigns by {'WhatsApp' if body.channel == 'whatsapp' else 'email'} are switched off in Automatic messages.", "switched_off")
    now = datetime.now(timezone.utc)
    at = body.scheduled_at
    if at is not None and at.tzinfo is None:
        raise _refuse("The time needs its time zone.")
    if at is not None and (at - now).days > 90:
        raise _refuse("Choose a time within 90 days.")
    at = (max(at, now) if at else now).astimezone(timezone.utc).replace(tzinfo=None)
    created = (await db.execute(pg_insert(EmailCampaign).values(
        id=uuid.uuid4(), subject=body.subject.strip(), body_markdown=body.body, segment=body.segment, total_recipients=0, sent_count=0,
        failed_count=0, status="scheduled", idempotency_key=body.idempotency_key, created_by=admin.user_id, channel=body.channel,
        badge=body.badge, cta_label=body.cta_label or None, cta_path=body.cta_path, audience=body.audience, holdout_pct=body.holdout_pct,
        scheduled_at=at).on_conflict_do_nothing(index_elements=["idempotency_key"]).returning(EmailCampaign.id))).first()
    c = (await db.execute(select(EmailCampaign).where(EmailCampaign.idempotency_key == body.idempotency_key))).scalar_one()
    if not created and (c.subject, c.body_markdown, c.segment, c.channel) != (body.subject.strip(), body.body, body.segment, body.channel):
        raise HTTPException(status_code=409, detail={"code": "idempotency_key_reused", "message": "This draft was already sent with other text. Start a new draft."})
    if created:
        await campaigns.start_due(db)
        await _audit(db, request, admin, "campaign_created", str(c.id), {"segment": body.segment, "channel": body.channel, "subject": body.subject[:120]})
        from app.services.jobs import wake
        wake()
    return await _campaign(db, c)


async def _find(db, campaign_id: uuid.UUID) -> EmailCampaign:
    c = await db.get(EmailCampaign, campaign_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return c


@router.post("/campaigns/{campaign_id}/cancel")
async def cancel_campaign(campaign_id: uuid.UUID, request: Request, db: AsyncSession = Depends(get_db),
                          admin: CurrentUser = Depends(require_admin_user)):
    c = await _find(db, campaign_id)
    if c.status not in ("scheduled", "sending", "stopped"):
        raise HTTPException(status_code=409, detail={"code": "finished", "message": "This campaign has already finished."})
    c.status, c.finished_at = "cancelled", datetime.utcnow()
    await _audit(db, request, admin, "campaign_cancelled", str(c.id), {})
    return await _campaign(db, c)


@router.post("/campaigns/{campaign_id}/continue")
async def continue_campaign(campaign_id: uuid.UUID, request: Request, db: AsyncSession = Depends(get_db),
                            admin: CurrentUser = Depends(require_admin_user)):
    c = await _find(db, campaign_id)
    if c.status not in ("stopped", "partial") or c.scheduled_at is None:
        raise HTTPException(status_code=409, detail={"code": "not_stopped", "message": "Only a campaign that stopped or partly failed can go on."})
    await campaigns.go_on(db, c)
    await _audit(db, request, admin, "campaign_continued", str(c.id), {})
    return await _campaign(db, c)
