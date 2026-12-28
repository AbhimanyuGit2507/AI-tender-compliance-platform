"""
BidBharo — Live Tender Discovery & Pre-Qualification Router
GET  /api/discovery/feed          — Search live Indian tenders (India Tenders Register feed)
                                    with Company Vault pre-qualification on each result
GET  /api/discovery/tender/{irn}  — Free tender page: detail, documents, what each next step costs
POST /api/discovery/tender/{irn}/documents/{id}/download, .../zip
                                  — Files; charged once per tender, only when a file is delivered
GET  /api/discovery/unlocked      — Tenders whose documents the tenant has bought
POST /api/discovery/{irn}/import  — Import a listed tender into the workspace and ingest its documents

Pre-qualification on listings is an ESTIMATE: listings carry only value/EMD, so thresholds use
standard CPWD norms (avg turnover >= 30% of value; similar work 1x80 / 2x50 / 3x40). The real
clause-level check runs after import, on the tender's own documents.
"""
from __future__ import annotations

import asyncio
import os
import tempfile
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import structlog
from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.background import BackgroundTask
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.deadlines import closes, now_india, parse_closing
from app.core.database import get_db, get_session_factory
from app.core.security import CurrentUser, get_registered_user
from app.models import CompanyFact, FeedTender, Tenant, Tender, TenderDocument
from app.services.procurement_math import Project, check_msme_exemption, check_similar_work
from app.services.storage import get_storage_backend, make_storage_key
from app.services.compliance_rules import UNCONFIRMED
from app.services import credits as credits_svc
from app.services import progress
from app.services import jobs as jobs_svc
from app.services import tender_library
from app.services.memberships import allowance_scope
from app.services.tender_feed import ITRClient, TenderFeedError, get_tender_feed

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/discovery", tags=["discovery"])

TURNOVER_NORM = 0.30  # CPWD Works Manual: avg annual turnover >= 30% of estimated cost
IMPORT_DOC_KINDS = ("nit", "bid_document", "boq", "corrigendum", "spec")
NOTICE_KINDS = ("nit", "bid_document")
NOTICE_CATEGORIES = ("nit", "tender")
IMPORT_ATTEMPTS = 5  # about 7 minutes of waiting for a portal that has not released the notice yet
# Provider tender ids look like T49E7B53D7638. Anything else must never reach an upstream URL.
IRN = Path(pattern=r"^[A-Za-z0-9_-]{1,40}$")
MAX_ZIP_DOCS = 25
MAX_ZIP_BYTES = 150 * 1024 * 1024
DOC_KIND_TO_CATEGORY = {"nit": "nit", "bid_document": "tender", "boq": "boq",
                        "corrigendum": "corrigendum", "spec": "technical"}



# ── Schemas ──────────────────────────────────────────────────────────

class QualificationSummary(BaseModel):
    verdict: str  # QUALIFIED | NEEDS_REVIEW | DISQUALIFIED | NEEDS_PROFILE
    match_score: int | None  # 0-100, None when not computable
    basis: str
    turnover_check: dict[str, Any] | None = None
    similar_work_check: dict[str, Any] | None = None
    emd_check: dict[str, Any] | None = None


class DiscoveryTenderItem(BaseModel):
    external_id: str  # ITR IRN, stable across corrigenda
    title: str
    authority: str | None
    portal: str | None
    portal_tender_id: str | None
    category: str | None
    state: str | None
    district: str | None
    estimated_value_inr: float | None
    emd_inr: float | None
    published_at: str | None
    closing_at: str | None
    status: str
    source_url: str
    qualification: QualificationSummary


class DiscoveryFeedResponse(BaseModel):
    total_count: int
    page: int
    has_more: bool
    qualified_count: int
    profile_complete: bool
    feed: list[DiscoveryTenderItem]


# ── Helpers ──────────────────────────────────────────────────────────

def _require_feed() -> ITRClient:
    feed = get_tender_feed()
    if feed is None:
        raise HTTPException(status_code=503, detail={
            "code": "feed_not_connected", "message": "The live tender feed is not connected yet. You can still upload a tender PDF."})
    return feed


def _feed_http_error(exc: TenderFeedError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.message)


@dataclass
class VaultProfile:
    avg_turnover_inr: float | None
    projects: list[Project]
    is_msme: bool
    is_startup: bool

    @property
    def complete(self) -> bool:
        return self.avg_turnover_inr is not None and bool(self.projects)


async def _browse_budget(db: AsyncSession, tenant_id: uuid.UUID) -> dict[str, Any]:
    """
    Whose billed browse calls these are, and how many a day. A company that has never bought credits gets the smaller
    allowance and shares it with the other free companies of the same person, as it does its other free allowances.
    """
    settings = get_settings()
    tier = (await db.execute(select(Tenant.plan_tier).where(Tenant.id == tenant_id))).scalar_one_or_none()
    if tier and tier != "free":
        return {"tenant": str(tenant_id), "tenant_cap": settings.itr_tenant_daily_calls}
    return {"tenant": f"free:{await allowance_scope(db, tenant_id)}", "tenant_cap": settings.itr_free_tenant_daily_calls}


async def _load_vault_profile(db: AsyncSession, tenant_id: uuid.UUID) -> VaultProfile:
    """Read the tenant's real vault facts. No demo fallbacks: missing data stays missing."""
    facts = (await db.execute(select(CompanyFact).where(
        CompanyFact.tenant_id == tenant_id, CompanyFact.verification_status.notin_(UNCONFIRMED)))).scalars().all()
    projects: list[Project] = []
    turnovers: dict[int, float] = {}
    is_msme = is_startup = False
    for f in facts:
        cat = (f.fact_category or "").lower()
        key = (f.fact_key or "").lower()
        payload = f.json_payload or {}
        if ("project" in cat or cat == "experience") and f.numeric_value:
            projects.append(Project(name=f.fact_key, value_inr=float(f.numeric_value),
                                    completion_year=int(payload.get("completion_year") or datetime.now().year)))
        elif ("turnover" in cat or "turnover" in key or cat == "financial") and f.numeric_value:
            turnovers[int(payload.get("year") or len(turnovers))] = float(f.numeric_value)
        elif key in ("msme", "udyam") or "udyam" in key:
            is_msme = True
        elif key in ("startup", "dpiit"):
            is_startup = True
    # Tenders evaluate the last 3 financial years.
    last3 = [v for _, v in sorted(turnovers.items(), reverse=True)[:3]]
    return VaultProfile(
        avg_turnover_inr=sum(last3) / len(last3) if last3 else None,
        projects=projects,
        is_msme=is_msme,
        is_startup=is_startup,
    )


def _prequalify(profile: VaultProfile, value_inr: float | None, emd_inr: float | None,
                category: str | None) -> QualificationSummary:
    if not profile.complete:
        return QualificationSummary(
            verdict="NEEDS_PROFILE", match_score=None,
            basis="Add 3 years of turnover and completed projects to your Company Vault to see eligibility.",
        )
    if not value_inr:
        return QualificationSummary(
            verdict="NEEDS_REVIEW", match_score=None,
            basis="Estimated value not published; open the tender to check eligibility clauses.",
        )

    required_turnover = value_inr * TURNOVER_NORM
    turnover_pass = profile.avg_turnover_inr >= required_turnover
    sw = check_similar_work(profile.projects, value_inr, evaluation_year=datetime.now().year)

    emd_check = None
    if emd_inr:
        kind = (category or "works").lower()
        if kind == "works":
            # GFR 2017 Rule 170 MSE EMD waiver covers goods/services; for works it is tender/state specific.
            emd_check = {"exempt": None, "emd_inr": emd_inr,
                         "basis": "Works: MSE EMD exemption depends on the tender's own clause."}
        else:
            emd = check_msme_exemption(kind, profile.is_msme, profile.is_startup, float(emd_inr))
            emd_check = {"exempt": emd["emd_exempt"], "emd_inr": emd_inr, "basis": "GFR 2017 Rule 170"}

    passed = int(turnover_pass) + int(sw.passes)
    verdict = "QUALIFIED" if passed == 2 else ("NEEDS_REVIEW" if passed == 1 else "DISQUALIFIED")
    return QualificationSummary(
        verdict=verdict,
        match_score=passed * 50,
        basis="Estimated from standard CPWD norms; verify against the tender's own eligibility clauses.",
        turnover_check={
            "passes": turnover_pass,
            "company_avg_inr": profile.avg_turnover_inr,
            "required_min_inr": required_turnover,
        },
        similar_work_check={
            "passes": sw.passes,
            "rule_triggered": sw.rule_triggered,
            "best_work_inr": sw.company_value_inr,
            "threshold_inr": sw.threshold_inr,
        },
        emd_check=emd_check,
    )


PUBLIC_BUCKET = "public"
PUBLIC_MAX_PAGE = 5


class PublicTenderItem(BaseModel):
    external_id: str
    title: str
    authority: str | None
    portal: str | None
    portal_tender_id: str | None
    category: str | None
    state: str | None
    district: str | None
    estimated_value_inr: float | None
    emd_inr: float | None
    published_at: str | None
    closing_at: str | None
    status: str
    source_url: str


class PublicFeedResponse(BaseModel):
    total_count: int
    page: int
    has_more: bool
    max_guest_page: int = PUBLIC_MAX_PAGE
    cached_fallback: bool = False
    feed_connected: bool = True  # False: no live feed; an empty list does not mean there are no matches
    feed: list[PublicTenderItem]


def _slug(state: Any) -> str:
    """The feed writes a state as "tamil-nadu" in searches and as "Tamil Nadu" in a tender."""
    return "-".join(str(state or "").lower().replace("-", " ").split())


async def _public_fallback_feed(
    db: AsyncSession,
    *,
    q: str | None,
    state: str | None,
    category: str | None,
    page: int,
    min_value: float | None = None,
    max_value: float | None = None,
    closing_within_days: int | None = None,
    sort: str | None = None,
    page_size: int = 20,
) -> PublicFeedResponse:
    """Serve recently cached tenders from Postgres when the live public quota or upstream is unavailable."""
    rows = (
        await db.execute(select(FeedTender).order_by(desc(FeedTender.fetched_at)).limit(200))
    ).scalars().all()
    q_low = (q or "").strip().lower()
    st_low = _slug(state)
    now = now_india()
    closing_of: dict[str, datetime | None] = {}
    cat_low = (category or "").strip().lower()

    matched: list[PublicTenderItem] = []
    for row in rows:
        t = row.payload or {}
        if t.get("status") not in (None, "active"):
            continue
        title = t.get("title") or "Untitled tender"
        buyer_raw = t.get("buyer")
        authority = (
            ", ".join(buyer_raw.get("chain") or [])
            if isinstance(buyer_raw, dict)
            else (buyer_raw if isinstance(buyer_raw, str) else None)
        )
        loc = t.get("location") if isinstance(t.get("location"), dict) else {}
        t_state = t.get("state") or loc.get("state")
        t_district = t.get("district") or loc.get("district")
        t_cat = t.get("category")
        if q_low and q_low not in f"{title} {authority or ''} {t.get('ref_no') or ''}".lower():
            continue
        if st_low and _slug(t_state) != st_low:
            continue
        value = t.get("value_inr")
        if (min_value is not None or max_value is not None) and (
                value is None or value < (min_value or 0) or (max_value is not None and value > max_value)):
            continue
        if cat_low and (t_cat or "").lower() != cat_low:
            continue
        src = t.get("source") if isinstance(t.get("source"), dict) else {}
        dates = t.get("dates") if isinstance(t.get("dates"), dict) else {}
        closing = parse_closing(t.get("closing_at") or dates.get("bid_submission_end"))
        until = closes(closing) if closing else None
        if until is not None and until <= now:  # it was open when we read it
            continue
        if closing_within_days and (until is None or until > now + timedelta(days=closing_within_days)):
            continue
        closing_of[t.get("irn") or row.irn] = until
        matched.append(PublicTenderItem(
            external_id=t.get("irn") or row.irn,
            title=title,
            authority=authority,
            portal=src.get("name"),
            portal_tender_id=src.get("tender_id") or t.get("ref_no"),
            category=t_cat,
            state=t_state,
            district=t_district,
            estimated_value_inr=t.get("value_inr"),
            emd_inr=t.get("emd_inr"),
            published_at=t.get("published_at") or dates.get("published"),
            closing_at=t.get("closing_at") or dates.get("bid_submission_end"),
            status=t.get("status") or "active",
            source_url=t.get("url") or "",
        ))

    if sort == "closing":
        matched.sort(key=lambda m: (closing_of[m.external_id] is None, closing_of[m.external_id] or now))
    elif sort in ("value", "value_asc"):
        matched.sort(key=lambda m: (m.estimated_value_inr is None,
                                    (m.estimated_value_inr or 0) * (-1 if sort == "value" else 1)))
    elif sort == "newest":
        matched.sort(key=lambda m: m.published_at or "", reverse=True)
    start = max(0, (page - 1) * page_size)
    slice_items = matched[start:start + page_size]
    return PublicFeedResponse(
        total_count=len(matched),
        page=page,
        has_more=(start + page_size) < len(matched) and page < PUBLIC_MAX_PAGE,
        max_guest_page=PUBLIC_MAX_PAGE,
        cached_fallback=True,
        feed=slice_items,
    )


# ── Public Read-Only Discovery Routes (Wallet-Safe) ──────────────────

@router.get("/public/feed", response_model=PublicFeedResponse)
async def get_public_discovery_feed(
    q: str | None = Query(None, max_length=200),
    state: str | None = Query(None, description="State slug, e.g. maharashtra"),
    category: str | None = Query(None, description="works | goods | services | consultancy"),
    min_value: float | None = Query(None, ge=0),
    max_value: float | None = Query(None, ge=0),
    closing_within_days: int | None = Query(None, ge=1, le=365),
    sort: str | None = Query(None, pattern="^(relevance|closing|newest|value|value_asc)$"),
    page: int = Query(1, ge=1, le=PUBLIC_MAX_PAGE),
    db: AsyncSession = Depends(get_db),
):
    """
    Public, read-only tender listings browse (no auth, no Company Vault scoring, no downloads).
    Protected by a dedicated daily cap, 30-min cache, max guest page, and Postgres cache fallback.
    """
    settings = get_settings()
    feed = get_tender_feed()

    def saved():
        return _public_fallback_feed(db, q=q, state=state, category=category, page=page, min_value=min_value, max_value=max_value,
                                     closing_within_days=closing_within_days, sort=sort)
    if feed is None:
        res = await saved()
        res.feed_connected = False
        return res

    try:
        data = await feed.search(
            q=q, state=state, category=category,
            min_value=min_value, max_value=max_value,
            closing_within_days=closing_within_days,
            sort=sort, page=page, status="active",
            tenant=PUBLIC_BUCKET,
            tenant_cap=settings.itr_public_daily_calls,
            ttl=settings.itr_public_cache_ttl_seconds,
        )
    except TenderFeedError as exc:
        logger.warning("public_discovery_feed_fallback", status=exc.status_code, code=exc.code)
        fallback = await saved()
        if fallback.feed or exc.status_code in (429, 502, 503):
            return fallback
        raise _feed_http_error(exc) from exc

    items: list[PublicTenderItem] = []
    for t in data.get("tenders", []):
        src = t.get("source") or {}
        items.append(PublicTenderItem(
            external_id=t["irn"],
            title=t.get("title") or "Untitled tender",
            authority=t.get("buyer"),
            portal=src.get("name"),
            portal_tender_id=src.get("tender_id"),
            category=t.get("category"),
            state=t.get("state"),
            district=t.get("district"),
            estimated_value_inr=t.get("value_inr"),
            emd_inr=t.get("emd_inr"),
            published_at=t.get("published_at"),
            closing_at=t.get("closing_at"),
            status=t.get("status", "active"),
            source_url=t.get("url", ""),
        ))

    return PublicFeedResponse(
        total_count=int(data.get("total", len(items))),
        page=int(data.get("page", page)),
        has_more=bool(data.get("has_more")) and page < PUBLIC_MAX_PAGE,
        max_guest_page=PUBLIC_MAX_PAGE,
        cached_fallback=False,
        feed=items,
    )


@router.get("/public/tender/{irn}")
async def get_public_discovery_tender(irn: str = IRN):
    """
    Public read-only tender preview (metadata + document names only, no downloads or URLs).
    Shared Postgres `feed_tenders` cache serves repeat views at zero upstream cost.
    """
    settings = get_settings()
    feed = get_tender_feed()
    if feed is None:
        async with get_session_factory()() as db:
            row = await db.get(FeedTender, irn)
        if not row:
            raise HTTPException(status_code=503, detail={
                "code": "feed_not_connected", "message": "The live tender feed is not connected yet."})
        t = row.payload or {}
    else:
        try:
            t = await tender_library.get_tender(feed, irn, PUBLIC_BUCKET, settings.itr_public_daily_calls)
        except TenderFeedError as exc:
            raise _feed_http_error(exc) from exc

    keep = ("irn", "title", "description", "ref_no", "buyer", "source", "category", "tender_type",
            "form_of_contract", "covers", "value_inr", "emd_inr", "fee_inr", "dates", "location",
            "status", "flags", "corrigenda", "url", "last_changed", "other_fields")
    raw_docs = t.get("documents") or []
    safe_docs = [
        {"id": d.get("id"), "name": d.get("name"), "kind": d.get("kind"), "size_bytes": d.get("size_bytes")}
        for d in raw_docs if isinstance(d, dict)
    ]
    return {
        **{k: t.get(k) for k in keep},
        "documents": safe_docs,
        "requires_auth_for_documents": True,
    }


# ── Routes ───────────────────────────────────────────────────────────

@router.get("/feed", response_model=DiscoveryFeedResponse)
async def get_discovery_feed(
    q: str | None = Query(None, max_length=200),
    state: str | None = Query(None, description="State slug, e.g. maharashtra"),
    district: str | None = Query(None),
    category: str | None = Query(None, description="works | goods | services | consultancy"),
    sector: str | None = Query(None),
    dept: str | None = Query(None),
    source: str | None = Query(None, description="Portal id, e.g. cppp, gem, ireps"),
    min_value: float | None = Query(None, ge=0),
    max_value: float | None = Query(None, ge=0),
    closing_within_days: int | None = Query(None, ge=1, le=365),
    mse: bool | None = Query(None),
    emd_exempt: bool | None = Query(None),
    sort: str | None = Query(None, pattern="^(relevance|closing|newest|value|value_asc)$"),
    page: int = Query(1, ge=1, le=500),
    qualified_only: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_registered_user),  # guests cannot spend our paid calls
):
    """Live tenders from 200+ Indian portals, each scored against the tenant's Company Vault."""
    feed = _require_feed()
    try:
        data = await feed.search(
            q=q, state=state, district=district, category=category, sector=sector, dept=dept,
            source=source, min_value=min_value, max_value=max_value,
            closing_within_days=closing_within_days, mse=mse, emd_exempt=emd_exempt,
            sort=sort, page=page, status="active", **await _browse_budget(db, user.tenant_id),
        )
    except TenderFeedError as exc:
        raise _feed_http_error(exc) from exc

    profile = await _load_vault_profile(db, user.tenant_id)
    items: list[DiscoveryTenderItem] = []
    qualified = 0
    for t in data.get("tenders", []):
        qual = _prequalify(profile, t.get("value_inr"), t.get("emd_inr"), t.get("category"))
        if qual.verdict == "QUALIFIED":
            qualified += 1
        elif qualified_only:
            continue
        src = t.get("source") or {}
        items.append(DiscoveryTenderItem(
            external_id=t["irn"],
            title=t.get("title") or "Untitled tender",
            authority=t.get("buyer"),
            portal=src.get("name"),
            portal_tender_id=src.get("tender_id"),
            category=t.get("category"),
            state=t.get("state"),
            district=t.get("district"),
            estimated_value_inr=t.get("value_inr"),
            emd_inr=t.get("emd_inr"),
            published_at=t.get("published_at"),
            closing_at=t.get("closing_at"),
            status=t.get("status", "active"),
            source_url=t.get("url", ""),
            qualification=qual,
        ))

    return DiscoveryFeedResponse(
        total_count=int(data.get("total", len(items))),
        page=int(data.get("page", page)),
        has_more=bool(data.get("has_more")),
        qualified_count=qualified,
        profile_complete=profile.complete,
        feed=items,
    )


async def _listed_tender(db: AsyncSession, user: CurrentUser, irn: str) -> tuple[ITRClient, dict[str, Any]]:
    feed = _require_feed()
    try:
        budget = await _browse_budget(db, user.tenant_id)
        t = await tender_library.get_tender(feed, irn, budget["tenant"], budget["tenant_cap"])
    except TenderFeedError as exc:
        # The portal took the tender down. Whoever bought its files, or brought it in, keeps what we hold.
        mine = exc.status_code == 404 and (await credits_svc.documents_paid(db, user.tenant_id, irn)
                                           or await _workspace_tender(db, user.tenant_id, irn))
        row = await db.get(FeedTender, irn) if mine else None
        if row is None:
            raise _feed_http_error(exc) from exc
        t = row.payload
    return feed, t


async def _workspace_tender(db: AsyncSession, tenant_id: uuid.UUID, irn: str) -> Tender | None:
    return (await db.execute(
        select(Tender).where(Tender.tenant_id == tenant_id, Tender.summary_jsonb["itr_irn"].astext == irn)
    )).scalars().first()


async def _documents_access(db: AsyncSession, tenant_id: uuid.UUID, irn: str) -> str:
    """
    open      bought, or included in a paid read that produced an analysis
    analysing paid read still running: no download yet (it may fail and be refunded), and no second charge
    locked    costs credits
    """
    if await credits_svc.documents_paid(db, tenant_id, irn):
        return "open"
    tender = await _workspace_tender(db, tenant_id, irn)
    if tender is None or "read" not in (await credits_svc.unlocked_stages(db, tenant_id, [tender.id]))[tender.id]:
        return "locked"
    from app.services.ingestion import analysis_succeeded
    if await analysis_succeeded(db, tender.id):
        return "open"
    return "locked" if tender.status == "error" else "analysing"


def _analysing() -> HTTPException:
    return HTTPException(status_code=409, detail={
        "code": "analysing", "message": "We are reading this tender now. Downloads open when that finishes."})


@router.get("/tender/{irn}")
async def get_discovery_tender(irn: str = IRN, db: AsyncSession = Depends(get_db),
                               user: CurrentUser = Depends(get_registered_user)):
    """The free tender page: description, dates, document names, and what each next step would cost."""
    _, t = await _listed_tender(db, user, irn)
    keep = ("irn", "title", "description", "ref_no", "buyer", "source", "category", "tender_type",
            "form_of_contract", "covers", "value_inr", "emd_inr", "fee_inr", "dates", "location",
            "status", "flags", "documents", "corrigenda", "url", "last_changed", "other_fields")
    tender = await _workspace_tender(db, user.tenant_id, irn)
    costs = credits_svc.PRODUCT_COSTS
    read_cost = costs["read"]
    if tender and "read" in (await credits_svc.unlocked_stages(db, user.tenant_id, [tender.id]))[tender.id]:
        read_cost = 0
    elif await credits_svc.daily_free_available(db, user.tenant_id):
        read_cost = 0
    else:
        read_cost -= await credits_svc.read_discount(db, user.tenant_id, irn)
    profile = await _load_vault_profile(db, user.tenant_id)
    access = await _documents_access(db, user.tenant_id, irn)
    return {
        **{k: t.get(k) for k in keep},
        "qualification": _prequalify(profile, t.get("value_inr"), t.get("emd_inr"), t.get("category")),
        "documents_unlocked": access == "open",
        "documents_analysing": access == "analysing",
        "documents_cost": costs["documents"],
        "read_cost": read_cost,
        "tender_id": str(tender.id) if tender and not await _import_failed(db, tender) else None,  # a failed import can be repeated
    }


@router.get("/unlocked")
async def list_unlocked_documents(db: AsyncSession = Depends(get_db),
                                  user: CurrentUser = Depends(get_registered_user)):
    rows = await credits_svc.unlocked_documents(db, user.tenant_id)
    return {"tenders": [{"irn": irn, "title": title, "unlocked_at": at.isoformat()} for irn, title, at in rows]}


def _safe_name(doc: dict[str, Any]) -> str:
    """Portal file names are untrusted: keep the last path part only."""
    name = str(doc.get("name") or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if c.isprintable()).strip().lstrip(".")
    return name[-150:] or f"document_{doc.get('id')}"


async def _before_fetch(db: AsyncSession, user: CurrentUser, irn: str) -> tuple[str, dict[str, Any]]:
    """Refuse before any billed provider call. Returns (access, whose provider calls these are and how many a day)."""
    access = await _documents_access(db, user.tenant_id, irn)
    if access == "analysing":
        raise _analysing()
    if access == "locked":
        await credits_svc.require_documents_affordable(db, user.tenant_id, irn)
    budget = await _browse_budget(db, user.tenant_id)
    await db.commit()  # do not hold a database connection while the portal is slow
    return access, budget


async def _deliver(db: AsyncSession, user: CurrentUser, irn: str, title: str) -> None:
    """A file is in hand: charge for this tender's documents unless they are already paid for."""
    await credits_svc.lock_tenant(db, user.tenant_id)
    access = await _documents_access(db, user.tenant_id, irn)
    if access == "analysing":
        raise _analysing()
    if access == "locked":
        await credits_svc.unlock_documents(db, user.tenant_id, user.user_id, irn, title)
    await db.commit()


def _still_fetching() -> JSONResponse:
    return JSONResponse(status_code=202, content={
        "status": "waiting", "retry_after": 10,
        "message": "The file is being fetched from the tender portal. Try again in a few seconds."})


@router.post("/tender/{irn}/documents/{doc_id}/download")
async def download_tender_document(doc_id: int, irn: str = IRN, db: AsyncSession = Depends(get_db),
                                   user: CurrentUser = Depends(get_registered_user)):
    feed, t = await _listed_tender(db, user, irn)
    doc = next((d for d in t.get("documents") or [] if d.get("id") == doc_id), None)
    if doc is None:
        raise HTTPException(status_code=404, detail="This tender has no such document.")
    _, budget = await _before_fetch(db, user, irn)
    try:
        content = await tender_library.fetch_document(
            feed, irn, doc_id, **budget, size=doc.get("size_bytes"))
    except (TenderFeedError, KeyError, ValueError) as exc:
        if not isinstance(exc, TenderFeedError):
            exc = TenderFeedError(502, "download_failed", "The document could not be downloaded. Try again shortly.")
        if exc.status_code == 404:
            raise HTTPException(status_code=404, detail="The tender portal has not released this file. "
                                "Try again later or get it from the portal.") from exc
        raise _feed_http_error(exc) from exc
    if content is None:
        return _still_fetching()
    await _deliver(db, user, irn, t.get("title") or irn)
    return Response(content, media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(_safe_name(doc))}"})


@router.post("/tender/{irn}/documents/zip")
async def download_tender_documents(irn: str = IRN, partial: bool = False, db: AsyncSession = Depends(get_db),
                                    user: CurrentUser = Depends(get_registered_user)):
    """
    Every document of the tender in one zip. Files that cannot be fetched are named in MISSING.txt, and an
    unpaid set with missing files is charged only when the caller repeats with partial=true.
    """
    feed, t = await _listed_tender(db, user, irn)
    docs = [d for d in t.get("documents") or [] if d.get("id") is not None][:MAX_ZIP_DOCS]
    if not docs:
        raise HTTPException(status_code=404, detail="This tender has no documents to download.")
    access, budget = await _before_fetch(db, user, irn)

    fd, path = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    delivered, total, missing, names, waiting = 0, 0, [], set(), False
    try:
        with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
            for d in docs:
                name = _safe_name(d)
                if name in names:
                    name = f"{d['id']}_{name}"
                names.add(name)
                try:
                    content = await tender_library.fetch_document(
                        feed, irn, d["id"], **budget, size=d.get("size_bytes"))
                except (TenderFeedError, KeyError, ValueError) as exc:
                    logger.warning("discovery_zip_doc_failed", irn=irn, doc=d.get("id"), error=str(exc))
                    content = None
                else:
                    waiting = waiting or content is None
                if content is None or total + len(content) > MAX_ZIP_BYTES:
                    missing.append(name)
                    continue
                z.writestr(name, content)
                total += len(content)
                delivered += 1
            if delivered and missing:
                z.writestr("MISSING.txt", "Could not be added. Download these one by one:\n" + "\n".join(missing))
        if not delivered:
            os.unlink(path)
            if waiting:
                return _still_fetching()
            raise HTTPException(status_code=502, detail="No document could be downloaded. You were not charged.")
        if missing and access == "locked" and not partial:
            raise HTTPException(status_code=409, detail={
                "code": "partial_documents", "available": delivered, "total": len(docs), "missing": missing,
                "message": f"The tender portal has released only {delivered} of {len(docs)} files."})
        await _deliver(db, user, irn, t.get("title") or irn)
    except BaseException:
        if os.path.exists(path):
            os.unlink(path)
        raise
    return FileResponse(path, media_type="application/zip", filename=f"{irn}-documents.zip",
                        background=BackgroundTask(os.unlink, path))


async def _import_failed(db: AsyncSession, tender: Tender) -> bool:
    """The import brought no notice, so its credits went back: the tender can be imported again."""
    if tender.status != "error" or "read" in (await credits_svc.unlocked_stages(db, tender.tenant_id, [tender.id]))[tender.id]:
        return False
    return not await _has_notice(db, tender.id)


async def _has_notice(db: AsyncSession, tender_id: uuid.UUID, categories: tuple[str, ...] = NOTICE_CATEGORIES) -> bool:
    return (await db.execute(select(TenderDocument.id).where(
        TenderDocument.tender_id == tender_id, TenderDocument.doc_category.in_(categories)).limit(1))).first() is not None


def _already_imported(tender: Tender) -> dict[str, Any]:
    return {"tender_id": str(tender.id), "title": tender.title, "status": tender.status,
            "message": "Tender already in your workspace.", "redirect_url": f"/tenders/{tender.id}/overview"}


@router.post("/{irn}/import", status_code=202)
async def import_discovery_tender(
    irn: str = IRN,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_registered_user),
):
    """
    Create a workspace tender from a live listing, then download its NIT / bid document / BOQ /
    corrigenda in the background and run the normal ingestion pipeline on each.
    """
    _require_feed()

    if (existing := await _workspace_tender(db, user.tenant_id, irn)) and not await _import_failed(db, existing):
        return _already_imported(existing)

    await credits_svc.require_import_allowance(db, user.tenant_id, irn)
    _, t = await _listed_tender(db, user, irn)
    await credits_svc.lock_tenant(db, user.tenant_id)  # a double click waits here and finds the first one's tender
    if existing := await _workspace_tender(db, user.tenant_id, irn):
        await db.refresh(existing)
        if not await _import_failed(db, existing):
            return _already_imported(existing)

    dates = t.get("dates") or {}
    buyer_chain = (t.get("buyer") or {}).get("chain") or []
    src = t.get("source") or {}
    tender = existing or Tender(id=uuid.uuid4(), tenant_id=user.tenant_id)
    for column, value in dict(
        title=(t.get("title") or "Imported tender")[:512],
        authority=" / ".join(buyer_chain[-2:])[:255] or None,
        reference_no=(t.get("ref_no") or irn)[:128],
        estimated_value_inr=t.get("value_inr"),
        emd_inr=t.get("emd_inr"),
        closing_at=parse_closing(dates.get("bid_submission_end")),
        status="processing",
        summary_jsonb={
            "itr_irn": irn,
            "portal": src.get("name"),
            "portal_tender_id": src.get("tender_id"),
            "category": t.get("category"),
            "location": (t.get("location") or {}).get("text"),
            "source_url": t.get("url"),
            "dates": dates,
            "flags": t.get("flags"),
            "corrigenda_count": len(t.get("corrigenda") or []),
            "imported_at": datetime.now(timezone.utc).isoformat(),
        },
    ).items():
        setattr(tender, column, value)
    db.add(tender)
    await db.flush()
    await credits_svc.reserve_trial_import(db, user.tenant_id, tender.id, irn)
    # Server-side metering: importing = reading the tender ("read" stage, daily free pass applies).
    # Raises 402 (and rolls back the tender) when credits are short.
    charge = await credits_svc.charge(db, user.tenant_id, user.user_id, "read", tender.id)

    if existing:  # files that did arrive the last time, but were not read
        for d in (await db.execute(select(TenderDocument).where(
                TenderDocument.tender_id == tender.id, TenderDocument.processing_status != "done"))).scalars():
            d.processing_status, d.processing_error = "queued", None
            await _queue_reading(db, d)

    docs = [d for d in (t.get("documents") or []) if d.get("kind") in IMPORT_DOC_KINDS]
    docs.sort(key=lambda d: d["kind"] not in NOTICE_KINDS)  # the notice first, also when the list is cut
    docs = docs[: get_settings().itr_max_import_docs]
    # Durable: the tender, the charge and the import job commit together.
    await jobs_svc.enqueue(db, jobs_svc.KIND_DISCOVERY_IMPORT, {
        "tenant_id": str(user.tenant_id), "tender_id": str(tender.id), "irn": irn, "docs": docs,
    }, dedupe_key=str(tender.id), max_attempts=IMPORT_ATTEMPTS)
    await db.commit()
    jobs_svc.wake()

    logger.info("discovery_tender_imported", tender_id=str(tender.id), irn=irn, docs=len(docs))
    return {"tender_id": str(tender.id), "title": tender.title, "status": tender.status,
            "documents_queued": len(docs),
            "credits_charged": charge.cost, "daily_pass_used": charge.daily_pass_used,
            "available_credits": charge.balance,
            "message": f"Importing '{tender.title}' with {len(docs)} document(s).",
            "redirect_url": f"/tenders/{tender.id}/overview"}


async def _store_provider_ocr(feed: ITRClient, storage, irn: str | None, d: dict[str, Any], storage_key: str) -> None:
    """Scanned PDFs have no text layer. The provider already OCR'd them (page-split), so fetch that text
    (one billed call) and keep it beside the file for ingestion. Never fails the import: without it the
    pipeline falls back to its own OCR."""
    import json
    from app.services.ingestion import EXTERNAL_PAGES_SUFFIX
    if not irn or d.get("text_status") != "ocr" or not d.get("has_text") or d.get("kind") == "boq":
        return
    try:
        text = await feed.document_text(irn, int(d["id"]))
    except (TenderFeedError, KeyError, ValueError) as exc:
        logger.warning("discovery_ocr_text_failed", irn=irn, doc=d.get("id"), error=str(exc))
        return
    pages = text.split("\f")
    while pages and not pages[-1].strip():
        pages.pop()
    if pages:
        await storage.put(storage_key + EXTERNAL_PAGES_SUFFIX,
                          json.dumps({"source": "itr_ocr", "pages": pages}).encode("utf-8"), "application/json")


class NoticeNotReady(Exception):
    """The portal has not released the tender notice yet: the import job tries again later."""


async def _queue_reading(db: AsyncSession, doc: TenderDocument) -> None:
    await jobs_svc.enqueue(db, jobs_svc.KIND_INGEST_DOCUMENT, {
        "tenant_id": str(doc.tenant_id), "tender_id": str(doc.tender_id), "doc_id": str(doc.id),
        "storage_key": doc.storage_key, "filename": doc.filename, "doc_category": doc.doc_category,
        "is_corrigendum": doc.is_corrigendum,
    }, dedupe_key=str(doc.id))


async def import_documents_job(payload: dict[str, Any], last_attempt: bool = True) -> None:
    """
    Job `discovery_import`: download each listed document, store it and queue its `ingest_document` job.
    While the portal has not released a notice the job is retried; when none arrives at all, the read is refunded.
    Safe to retry: document ids are derived from (tender, ITR document id), and a document already stored
    by an earlier attempt is not downloaded or queued again.
    """
    tenant_id, tender_id = uuid.UUID(payload["tenant_id"]), uuid.UUID(payload["tender_id"])
    docs: list[dict[str, Any]] = payload.get("docs") or []
    feed = get_tender_feed()
    if feed is None:
        raise RuntimeError("Live tender feed is not configured (ITR_API_KEY missing).")

    storage = get_storage_backend()
    session_factory = get_session_factory()
    queued, notice_late = 0, False
    live = progress.begin("read", tender_id)
    live.plan(download=len(docs), pages=12, tables=3, facts=4, index=2)
    live.start("download", len(docs))
    for i, d in enumerate(docs):
        live.step("download", int(i > 0))
        name = d.get("name") or f"document_{d.get('id')}"
        is_notice = d.get("kind") in NOTICE_KINDS
        doc_id = uuid.uuid5(tender_id, f"itr-doc:{d.get('id')}")
        async with session_factory() as db:
            if await db.get(TenderDocument, doc_id) is not None:
                queued += 1
                continue
        try:  # reuses the file when the user already downloaded it
            content = await tender_library.fetch_document(
                feed, payload.get("irn") or str(tender_id), int(d["id"]), size=d.get("size_bytes"))
        except (TenderFeedError, KeyError, ValueError) as exc:
            logger.warning("discovery_doc_download_failed", tender_id=str(tender_id), doc=name, error=str(exc))
            notice_late |= is_notice and getattr(exc, "status_code", 0) >= 500
            continue
        if content is None:
            logger.warning("discovery_doc_not_ready", tender_id=str(tender_id), doc=name)
            notice_late |= is_notice
            continue

        category = DOC_KIND_TO_CATEGORY.get(d.get("kind"), "tender")
        storage_key = make_storage_key(tenant_id, tender_id, name)
        await storage.put(storage_key, content, "application/octet-stream")
        await _store_provider_ocr(feed, storage, payload.get("irn"), d, storage_key)
        async with session_factory() as db:
            doc = TenderDocument(
                id=doc_id, tenant_id=tenant_id, tender_id=tender_id, filename=name[:512],
                doc_category=category, storage_key=storage_key,
                is_corrigendum=category == "corrigendum", processing_status="queued",
            )
            db.add(doc)
            await _queue_reading(db, doc)
            await db.commit()
        jobs_svc.wake()
        queued += 1

    if notice_late and not last_attempt:
        raise NoticeNotReady("The tender notice is not available from the portal yet.")
    from app.services.ingestion import PRIMARY_DOC_CATEGORIES, detect_pending_corrigenda, fail_tender_and_refund
    listed = any(d.get("kind") in NOTICE_KINDS for d in docs)
    async with session_factory() as db:  # where the portal lists no notice, a specification has to do
        has_notice = await _has_notice(db, tender_id, NOTICE_CATEGORIES if listed else PRIMARY_DOC_CATEGORIES)
    if has_notice:
        await detect_pending_corrigenda(tenant_id, tender_id, besides=tender_id)
    else:
        msg = "The portal did not give us the tender notice. Try again later, or download it there and upload it here."
        await fail_tender_and_refund(tenant_id, tender_id, msg, "import_no_documents")
        async with session_factory() as db:
            tender = await db.get(Tender, tender_id)
            if tender:
                tender.summary_jsonb = {**(tender.summary_jsonb or {}), "import_error": msg}
                await db.commit()
    logger.info("discovery_import_documents_done", tender_id=str(tender_id), queued=queued, total=len(docs))
