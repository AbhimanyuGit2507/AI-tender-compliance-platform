"""
BidBharo — Live Tender Discovery & Pre-Qualification Router
GET  /api/discovery/feed          — Search live Indian tenders (India Tenders Register feed)
                                    with Company Vault pre-qualification on each result
GET  /api/discovery/tender/{irn}  — Full tender detail (dates, documents, corrigenda)
POST /api/discovery/{irn}/import  — Import a listed tender into the workspace and ingest its documents

Pre-qualification on listings is an ESTIMATE: listings carry only value/EMD, so thresholds use
standard CPWD norms (avg turnover >= 30% of value; similar work 1x80 / 2x50 / 3x40). The real
clause-level check runs after import, on the tender's own documents.
"""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db, get_session_factory
from app.core.security import CurrentUser, get_registered_user
from app.models import CompanyFact, Tenant, Tender, TenderDocument
from app.services.procurement_math import Project, check_msme_exemption, check_similar_work
from app.services.storage import get_storage_backend, make_storage_key
from app.services import credits as credits_svc
from app.services import jobs as jobs_svc
from app.services.tender_feed import ITRClient, TenderFeedError, get_tender_feed

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/discovery", tags=["discovery"])

TURNOVER_NORM = 0.30  # CPWD Works Manual: avg annual turnover >= 30% of estimated cost
IMPORT_DOC_KINDS = ("nit", "bid_document", "boq", "corrigendum", "spec")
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
        raise HTTPException(status_code=503, detail="Live tender feed is not configured (ITR_API_KEY missing).")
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


async def _browse_cap(db: AsyncSession, tenant_id: uuid.UUID) -> int:
    """Billed browse calls per day: a tenant that has never bought credits gets the smaller allowance."""
    settings = get_settings()
    tier = (await db.execute(select(Tenant.plan_tier).where(Tenant.id == tenant_id))).scalar_one_or_none()
    return settings.itr_tenant_daily_calls if tier and tier != "free" else settings.itr_free_tenant_daily_calls


async def _load_vault_profile(db: AsyncSession, tenant_id: uuid.UUID) -> VaultProfile:
    """Read the tenant's real vault facts. No demo fallbacks: missing data stays missing."""
    facts = (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == tenant_id))).scalars().all()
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


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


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
            sort=sort, page=page, status="active", tenant=str(user.tenant_id),
            tenant_cap=await _browse_cap(db, user.tenant_id),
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


@router.get("/tender/{irn}")
async def get_discovery_tender(irn: str, db: AsyncSession = Depends(get_db),
                               user: CurrentUser = Depends(get_registered_user)):
    """Full listing detail: dates, documents (names/kinds only), corrigenda, flags."""
    feed = _require_feed()
    try:
        t = await feed.tender(irn, tenant=str(user.tenant_id), tenant_cap=await _browse_cap(db, user.tenant_id))
    except TenderFeedError as exc:
        raise _feed_http_error(exc) from exc
    keep = ("irn", "title", "description", "ref_no", "buyer", "source", "category", "tender_type",
            "form_of_contract", "covers", "value_inr", "emd_inr", "fee_inr", "dates", "location",
            "status", "flags", "documents", "corrigenda", "url", "last_changed")
    return {k: t.get(k) for k in keep}


@router.post("/{irn}/import", status_code=202)
async def import_discovery_tender(
    irn: str,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_registered_user),
):
    """
    Create a workspace tender from a live listing, then download its NIT / bid document / BOQ /
    corrigenda in the background and run the normal ingestion pipeline on each.
    """
    feed = _require_feed()

    existing = (await db.execute(
        select(Tender).where(
            Tender.tenant_id == user.tenant_id,
            Tender.summary_jsonb["itr_irn"].astext == irn,
        )
    )).scalars().first()
    if existing:
        return {"tender_id": str(existing.id), "title": existing.title, "status": existing.status,
                "message": "Tender already in your workspace.", "redirect_url": f"/tenders/{existing.id}/overview"}

    await credits_svc.require_import_allowance(db, user.tenant_id)
    try:
        t = await feed.tender(irn, tenant=str(user.tenant_id), tenant_cap=await _browse_cap(db, user.tenant_id))
    except TenderFeedError as exc:
        raise _feed_http_error(exc) from exc

    dates = t.get("dates") or {}
    buyer_chain = (t.get("buyer") or {}).get("chain") or []
    src = t.get("source") or {}
    tender = Tender(
        id=uuid.uuid4(),
        tenant_id=user.tenant_id,
        title=(t.get("title") or "Imported tender")[:512],
        authority=" / ".join(buyer_chain[-2:])[:255] or None,
        reference_no=(t.get("ref_no") or irn)[:128],
        estimated_value_inr=t.get("value_inr"),
        emd_inr=t.get("emd_inr"),
        closing_at=_parse_dt(dates.get("bid_submission_end")),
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
    )
    db.add(tender)
    await db.flush()
    await credits_svc.reserve_trial_import(db, user.tenant_id, tender.id)
    # Server-side metering: importing = reading the tender ("read" stage, daily free pass applies).
    # Raises 402 (and rolls back the tender) when credits are short.
    charge = await credits_svc.charge(db, user.tenant_id, user.user_id, "read", tender.id)

    docs = [d for d in (t.get("documents") or []) if d.get("kind") in IMPORT_DOC_KINDS]
    docs = docs[: get_settings().itr_max_import_docs]
    # Durable: the tender, the charge and the import job commit together.
    await jobs_svc.enqueue(db, jobs_svc.KIND_DISCOVERY_IMPORT, {
        "tenant_id": str(user.tenant_id), "tender_id": str(tender.id), "irn": irn, "docs": docs,
    }, dedupe_key=str(tender.id))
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


async def import_documents_job(payload: dict[str, Any]) -> None:
    """
    Job `discovery_import`: download each listed document, store it and queue its `ingest_document` job.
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
    queued = 0
    for d in docs:
        name = d.get("name") or f"document_{d.get('id')}"
        doc_id = uuid.uuid5(tender_id, f"itr-doc:{d.get('id')}")
        async with session_factory() as db:
            if await db.get(TenderDocument, doc_id) is not None:
                queued += 1
                continue
        try:
            dl = await feed.download(int(d["id"]))
            for _ in range(3):  # ITR returns 202 "waiting" while it fetches from the portal
                if dl.get("status") == "ready":
                    break
                await asyncio.sleep(min(int(dl.get("retry_after") or 5), 20))
                dl = await feed.download(int(d["id"]))
            if dl.get("status") != "ready":
                logger.warning("discovery_doc_not_ready", tender_id=str(tender_id), doc=name)
                continue
            content = await feed.fetch_file(dl["download_url"])
        except (TenderFeedError, KeyError, ValueError) as exc:
            logger.warning("discovery_doc_download_failed", tender_id=str(tender_id), doc=name, error=str(exc))
            continue

        category = DOC_KIND_TO_CATEGORY.get(d.get("kind"), "tender")
        storage_key = make_storage_key(tenant_id, tender_id, name)
        await storage.put(storage_key, content, "application/octet-stream")
        await _store_provider_ocr(feed, storage, payload.get("irn"), d, storage_key)
        async with session_factory() as db:
            db.add(TenderDocument(
                id=doc_id, tenant_id=tenant_id, tender_id=tender_id, filename=name[:512],
                doc_category=category, storage_key=storage_key,
                is_corrigendum=category == "corrigendum", processing_status="queued",
            ))
            await jobs_svc.enqueue(db, jobs_svc.KIND_INGEST_DOCUMENT, {
                "tenant_id": str(tenant_id), "tender_id": str(tender_id), "doc_id": str(doc_id),
                "storage_key": storage_key, "filename": name, "doc_category": category,
                "is_corrigendum": category == "corrigendum",
            }, dedupe_key=str(doc_id))
            await db.commit()
        jobs_svc.wake()
        queued += 1

    if queued == 0:
        from app.services.ingestion import fail_tender_and_refund
        msg = "No documents could be downloaded from the portal. Upload them manually."
        await fail_tender_and_refund(tenant_id, tender_id, msg, "import_no_documents")
        async with session_factory() as db:
            tender = await db.get(Tender, tender_id)
            if tender:
                tender.summary_jsonb = {**(tender.summary_jsonb or {}), "import_error": msg}
                await db.commit()
    logger.info("discovery_import_documents_done", tender_id=str(tender_id), queued=queued, total=len(docs))
