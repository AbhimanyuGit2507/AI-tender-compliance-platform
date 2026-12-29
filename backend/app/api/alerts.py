"""
BidBharo — Saved searches (Find-page filters) with a daily email digest.
GET    /api/alerts/searches        — list; `new_count` is what the last digest found (null if none ran lately).
                                     Never calls the billed tender feed.
POST   /api/alerts/searches        — create (max 10 without the annual pass: 422 {code: limit_reached})
PATCH  /api/alerts/searches/{id}   — rename / change filters / how often / email / WhatsApp
DELETE /api/alerts/searches/{id}
GET    /api/alerts/ideas           — alerts suggested from the company's own papers (free)
POST   /api/alerts/preview         — what an alert would find now (one browse call of the company's daily allowance)
GET/POST/DELETE /api/alerts/watches[/{irn}] — "Remind me": tenders someone follows without buying anything
GET/POST /api/alerts/feedback?token= — "Not for me" in the alert email: the alert learns from one tap
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from html import escape
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, get_registered_user, role_forbidden
from app.models import SavedSearch, TenderWatch
from app.services import alerts as alerts_svc
from app.services import credits as credits_svc
from app.services import watches
from app.services.email.tokens import InvalidToken, read_token
from app.services.messages import links
from app.services.messages.control import get_control

router = APIRouter(prefix="/api/alerts", tags=["alerts"])

MAX_SEARCHES_PER_TENANT = 10  # more can be saved with the annual pass, which runs credits.PASS_SEARCHES a day
NEW_COUNT_FRESH_FOR = timedelta(days=2)  # an older digest result (emails off, opted out) is not "new"


def iso_z(dt: datetime | None) -> str | None:
    return dt.isoformat(timespec="seconds") + "Z" if dt else None


def _check_filters(v: dict[str, Any] | None) -> dict[str, str] | None:
    return None if v is None else alerts_svc.validate_filters(v)  # ValueError -> 422


class SavedSearchCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    filters: dict[str, Any] = Field(default_factory=dict)
    email_digest: bool = True
    whatsapp: bool = False
    frequency: Literal["twice", "daily", "weekly"] = "daily"

    _filters = field_validator("filters")(_check_filters)


class SavedSearchPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    filters: dict[str, Any] | None = None
    email_digest: bool | None = None
    whatsapp: bool | None = None
    frequency: Literal["twice", "daily", "weekly"] | None = None

    _filters = field_validator("filters")(_check_filters)


def _item(s: SavedSearch) -> dict[str, Any]:
    fresh = s.last_run_at is not None and datetime.utcnow() - s.last_run_at < NEW_COUNT_FRESH_FOR
    return {
        "id": str(s.id), "name": s.name, "filters": s.filters or {}, "email_digest": s.email_digest,
        "whatsapp": s.whatsapp, "frequency": s.frequency, "last_match_at": iso_z(s.last_match_at),
        "last_run_at": iso_z(s.last_run_at), "new_count": s.new_count if fresh else None, "created_at": iso_z(s.created_at),
    }


async def _owned(db: AsyncSession, search_id: uuid.UUID, user: CurrentUser) -> SavedSearch:
    s = (await db.execute(select(SavedSearch).where(SavedSearch.id == search_id,
                                                    SavedSearch.tenant_id == user.tenant_id))).scalar_one_or_none()
    if s is None:
        raise HTTPException(status_code=404, detail="Saved search not found")
    return s


@router.get("/searches")
async def list_saved_searches(db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    searches = (await db.execute(select(SavedSearch).where(SavedSearch.tenant_id == user.tenant_id)
                                 .order_by(SavedSearch.created_at))).scalars().all()
    return [_item(s) for s in searches]


@router.post("/searches", status_code=201)
async def create_saved_search(body: SavedSearchCreate, db: AsyncSession = Depends(get_db),
                              user: CurrentUser = Depends(get_current_user)):
    count = (await db.execute(select(func.count(SavedSearch.id))
                              .where(SavedSearch.tenant_id == user.tenant_id))).scalar() or 0
    if count >= MAX_SEARCHES_PER_TENANT and not await credits_svc.entitled_until(
            db, user.tenant_id, credits_svc.UNLIMITED_ALERTS):
        raise HTTPException(status_code=422, detail={
            "code": "limit_reached",
            "message": f"You can save up to {MAX_SEARCHES_PER_TENANT} searches. Delete one, or get the annual pass, which runs {credits_svc.PASS_SEARCHES} searches a day.",
            "limit": MAX_SEARCHES_PER_TENANT,
        })
    s = SavedSearch(tenant_id=user.tenant_id, user_id=user.user_id, name=body.name.strip(),
                    filters=body.filters, email_digest=body.email_digest, whatsapp=body.whatsapp,
                    frequency=body.frequency, seen_irns=[])
    db.add(s)
    await db.commit()
    await db.refresh(s)
    return _item(s)


@router.patch("/searches/{search_id}")
async def update_saved_search(search_id: uuid.UUID, body: SavedSearchPatch, db: AsyncSession = Depends(get_db),
                              user: CurrentUser = Depends(get_current_user)):
    s = await _owned(db, search_id, user)
    if s.user_id != user.user_id and user.role not in ("owner", "admin"):
        raise role_forbidden("You can change only the alerts you set.")
    fields = body.model_fields_set
    if "name" in fields and body.name:
        s.name = body.name.strip()
    if "filters" in fields and body.filters is not None and body.filters != s.filters:
        s.filters, s.new_count = body.filters, None
    if "email_digest" in fields and body.email_digest is not None:
        s.email_digest = body.email_digest
    if body.whatsapp is not None:
        s.whatsapp = body.whatsapp
    if body.frequency is not None:
        s.frequency = body.frequency
    await db.commit()
    await db.refresh(s)
    return _item(s)


@router.delete("/searches/{search_id}", status_code=204)
async def delete_saved_search(search_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                              user: CurrentUser = Depends(get_current_user)):
    s = await _owned(db, search_id, user)
    if s.user_id != user.user_id and user.role not in ("owner", "admin"):
        raise role_forbidden("You can delete only the searches you saved.")
    await db.delete(s)
    await db.commit()
    return Response(status_code=204)


# ── Setting an alert up well ────────────────────────────────────────

@router.get("/ideas")
async def alert_ideas(db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    from app.services.alert_ideas import ideas

    def looks_for(f: dict[str, Any]) -> tuple[str, str]:  # an alert made from an idea and then narrowed is still that idea
        return (f.get("words") or "", f.get("state") or "")
    have = {looks_for(f or {}) for f in (await db.execute(
        select(SavedSearch.filters).where(SavedSearch.tenant_id == user.tenant_id))).scalars()}
    plan = await alerts_svc.state_for(db, user.tenant_id)
    return {"ideas": [i for i in await ideas(db, user.tenant_id) if looks_for(i["filters"]) not in have],
            # `running` is for web builds from before 30 December 2026: all (null), the first one, or none.
            "running": None if plan["kind"] != "free" else min(1, (await get_control(db)).free_alert_calls), "plan": plan}


class PreviewRequest(BaseModel):
    filters: dict[str, Any] = Field(default_factory=dict)
    _filters = field_validator("filters")(_check_filters)


@router.post("/preview")
async def preview_alert(body: PreviewRequest, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_registered_user)):
    """What came out in the last 7 days that this alert would have sent."""
    from app.api.discovery import _browse_budget, _feed_http_error, _load_vault_profile, _require_feed
    from app.services.tender_feed import TenderFeedError
    feed = _require_feed()
    search = SavedSearch(id=uuid.uuid4(), name="preview", filters=body.filters, seen_irns=[], last_run_at=None)
    try:
        items, more = await alerts_svc.select_new_matches(
            feed, search, await _load_vault_profile(db, user.tenant_id), **await _browse_budget(db, user.tenant_id))
    except TenderFeedError as exc:
        raise _feed_http_error(exc) from exc
    return {"count": len(items) + more, "too_many": more >= alerts_svc.MORE_IS_TOO_MANY,
            "items": [{k: i[k] for k in ("irn", "title", "authority", "state", "value", "closing", "verdict", "why")} for i in items[:5]]}


# ── Remind me ───────────────────────────────────────────────────────

Irn = Path(pattern=r"^[A-Za-z0-9_\-]{3,40}$")


@router.get("/watches")
async def list_watches(db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    rows = (await db.execute(select(TenderWatch).where(TenderWatch.user_id == user.user_id, TenderWatch.tenant_id == user.tenant_id)
                             .order_by(TenderWatch.closing_at.asc().nulls_last()))).scalars()
    return [watches.as_item(w) for w in rows]


@router.post("/watches/{irn}", status_code=201)
async def follow_tender(irn: str = Irn, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_registered_user)):
    from app.api.discovery import _listed_tender
    count = (await db.execute(select(func.count(TenderWatch.id)).where(
        TenderWatch.user_id == user.user_id, TenderWatch.tenant_id == user.tenant_id))).scalar_one()
    if count >= watches.MAX_WATCHES:
        raise HTTPException(status_code=422, detail={
            "code": "limit_reached", "message": f"You can follow up to {watches.MAX_WATCHES} tenders. Stop following one first."})
    _, listing = await _listed_tender(db, user, irn)
    return watches.as_item(await watches.follow(db, user.user_id, user.tenant_id, irn, listing))


@router.delete("/watches/{irn}", status_code=204)
async def unfollow_tender(irn: str = Irn, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    await db.execute(delete(TenderWatch).where(TenderWatch.user_id == user.user_id, TenderWatch.tenant_id == user.tenant_id, TenderWatch.irn == irn))
    await db.commit()
    return Response(status_code=204)


# ── "Not for me" in the email ───────────────────────────────────────

def _about(token: str) -> tuple[uuid.UUID, str, float | None, str | None, str] | None:
    try:
        sid, irn, value, state, title = json.loads(read_token(token, links.FEEDBACK, lambda _s: ""))
        return uuid.UUID(sid), irn, value, state, title
    except (InvalidToken, ValueError):
        return None


@router.get("/feedback", response_class=HTMLResponse)
async def feedback_page(token: str = "", db: AsyncSession = Depends(get_db)):
    from app.api.messages import page
    about = _about(token)
    s = await db.get(SavedSearch, about[0]) if about else None
    if s is None:
        return page("This link has expired", f"<p><a href='{escape(links.url('/alerts'))}'>Open your alerts</a></p>", 400)
    _, _, value, state, title = about
    words = "".join(f"<label><input type='checkbox' name='word' value='{escape(w)}'>{escape(w)}</label>" for w in alerts_svc.words_to_leave_out(title))
    choice = "<label><input type='radio' name='reason' value='{}'{}>{}</label>".format
    return page("Why is this one not for you?", (
        f"<p>{escape(title)}</p><form method='post' action='/api/alerts/feedback?token={escape(token)}'>"
        + choice("once", " checked", "Just this one")
        + (choice("too_big", "", "Too big for us") + choice("too_small", "", "Too small for us") if value else "")
        + (choice("place", "", f"Wrong place: {escape(state.replace('-', ' ').title())}") if state else "")
        + (choice("work", "", "Not our kind of work. Leave out tenders with these words:") + f"<div style='padding-left:28px'>{words}</div>" if words else "")
        + f"<button>Save</button></form><p style='margin-top:16px;font-size:13px;color:#64748B'>This changes your alert “{escape(s.name)}”.</p>"))


@router.post("/feedback", response_class=HTMLResponse)
async def feedback_save(request: Request, token: str = "", db: AsyncSession = Depends(get_db)):
    from app.api.messages import page
    about = _about(token)
    s = await db.get(SavedSearch, about[0]) if about else None
    if s is None:
        return page("This link has expired", f"<p><a href='{escape(links.url('/alerts'))}'>Open your alerts</a></p>", 400)
    form = await request.form()
    reason = str(form.get("reason") or "once")
    edit = f"<p><a href='{escape(links.url(f'/alerts?edit={s.id}'))}'>See or change this alert</a></p>"
    if reason == "once":
        return page("Thank you", "<p>We will not send this tender again.</p>" + edit)
    allowed = set(alerts_svc.words_to_leave_out(about[4]))
    try:
        s.filters, said = alerts_svc.learn(s.filters or {}, reason, value=about[2], state=about[3],
                                           words=[w for w in map(str, form.getlist("word")) if w in allowed])
    except ValueError as exc:
        return page("Nothing changed", f"<p>{escape(str(exc))}</p>" + edit, 400)
    s.new_count = None
    await db.commit()
    return page("Your alert is changed", f"<p>From tomorrow “{escape(s.name)}” sends {escape(said)}.</p>" + edit)
