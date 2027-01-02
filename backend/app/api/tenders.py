"""
BidKaro — Upload & Tender Management Router
POST /api/tenders/upload     — Upload tender document(s)
GET  /api/tenders            — List tenant's tenders
GET  /api/tenders/{id}       — Get single tender with summary
PATCH /api/tenders/{id}      — Update bid pipeline stage / notes / title / outcome
DELETE /api/tenders/{id}     — Delete tender
GET  /api/tenders/{id}/status — Poll ingestion status via SSE
"""
from __future__ import annotations

import asyncio
import re
import uuid
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, Response, UploadFile, status
from pydantic import BaseModel, Field, StringConstraints, field_validator
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deadlines import closing_iso
from app.core.database import get_db
from app.core.safe_input import draw_page
from app.core.security import CurrentUser, get_current_user, get_registered_user
from app.models import ComplianceResult, GeneratedDocument, ParsedArtifact, Tender, TenderDocument, TenderRequirement
from app.schemas.schemas import coerce_evidence
from app.services import credits as credits_svc
from app.services import progress, read_start, tender_language
from app.services.llm_router import AI_UNAVAILABLE_DETAIL, LLMUnavailableError
from app.services import eligibility
from app.services.ingestion import BOQ_NAME, CORRIGENDUM_PENDING_MSG, PRIMARY_DOC_CATEGORIES
from app.services.emd_recovery import OVER_FOR_US, tender_on_again, tender_over
from app.services import jobs as jobs_svc
from app.services.languages import HINGLISH, LANGUAGES
from app.services.storage import get_storage_backend, make_storage_key
from app.services.tender_delete import delete_with_files

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/tenders", tags=["tenders"])

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".xls"}
MAX_UPLOAD_SIZE_MB = 50
MAX_FILES = 10  # at a time, as on the upload page
MAX_TOGETHER_MB = 100
MAX_FILE_NAME = 200
MAX_LISTED = 500
BID_STAGES = ("new", "reviewing", "preparing", "submitted", "won", "lost", "dropped", "cancelled")
STALE_PROCESSING_MINUTES = 15
STALE_PROCESSING_MSG = "Processing was interrupted. Re-upload the document."

# Summary keys written by the eligibility evaluation; hidden until "eligibility" is paid.
ELIGIBILITY_SUMMARY_KEYS = ("eligibility_verdict", "disqualification_reasons", "credit_guard_active",
                            "profile_completeness_pct", "eligibility_fingerprint", "clause_readings")


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _tender_item(t: Tender, requirements_count: int, unlocked: list[str], extra: bool) -> dict[str, Any]:
    """
    Shape shared by GET /api/tenders items, GET /api/tenders/{id} and PATCH /api/tenders/{id}.
    Until "eligibility" is paid, verdict fields are removed from the summary and readiness_score is null.
    """
    from app.services.ingestion import normalize_tender_value_to_inr
    eligibility_paid = "eligibility" in unlocked
    summary = t.summary_jsonb
    if summary and not eligibility_paid:
        summary = {k: v for k, v in summary.items() if k not in ELIGIBILITY_SUMMARY_KEYS}
    return {
        "id": str(t.id),
        "title": t.title,
        "authority": t.authority,
        "reference_no": t.reference_no,
        "closing_at": closing_iso(t.closing_at),
        "estimated_value_inr": normalize_tender_value_to_inr(t.estimated_value_inr),  # stored in rupees; never rescaled
        "emd_inr": float(t.emd_inr) if t.emd_inr is not None else None,
        "pbg_percent": float(t.pbg_percent) if t.pbg_percent else None,
        "contract_period_years": float(t.contract_period_years) if t.contract_period_years else None,
        "evaluation_type": t.evaluation_type,
        "readiness_score": t.readiness_score if eligibility_paid else None,
        "status": t.status,
        "summary": summary,
        "requirements_count": requirements_count,
        "created_at": _iso(t.created_at),
        "bid_stage": t.bid_stage or "new",
        "bid_stage_updated_at": _iso(t.bid_stage_updated_at),
        "submitted_at": _iso(t.submitted_at),
        "notes": t.notes,
        "outcome": t.outcome_jsonb,
        "unlocked_stages": unlocked,
        # What a read in progress is doing and how long is left; None when nothing is known (waiting, or a restart).
        "progress": progress.snapshot("read", t.id),
        # The language the notice is read in, and the question about it; None for an ordinary tender.
        "language": tender_language.describe(t),
        "costs": credits_svc.stage_costs(extra),
    }


async def _owned_tender(db: AsyncSession, tender_id: uuid.UUID, user: CurrentUser) -> Tender:
    res = await db.execute(select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id))
    tender = res.scalar_one_or_none()
    if not tender:
        raise HTTPException(status_code=404, detail="Tender not found")
    return tender


async def _read_and_validate(files: list[UploadFile]) -> list[tuple[UploadFile, bytes, str]]:
    """Read every file and validate extension + size before anything is charged or stored."""
    from pathlib import Path

    if not files:
        raise HTTPException(status_code=400, detail="No files uploaded")
    if len(files) > MAX_FILES:
        raise HTTPException(status_code=400, detail=f"Add at most {MAX_FILES} files at a time.")
    if sum(f.size or 0 for f in files) > MAX_TOGETHER_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"These files are more than {MAX_TOGETHER_MB} MB together. Add them in two parts.")
    payloads: list[tuple[UploadFile, bytes, str]] = []
    for file in files:
        ext = Path(file.filename or "").suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"File type '{ext}' not supported. Allowed: {sorted(ALLOWED_EXTENSIONS)}",
            )
        content = await file.read()
        if len(content) > MAX_UPLOAD_SIZE_MB * 1024 * 1024:
            raise HTTPException(
                status_code=413,
                detail=f"File '{file.filename}' exceeds {MAX_UPLOAD_SIZE_MB}MB limit.",
            )
        file.filename = _file_name(file.filename, ext)
        payloads.append((file, content, ext))
    return payloads


def _file_name(name: str, ext: str) -> str:
    """The name as it is stored and shown: nothing the database refuses, and no longer than it holds."""
    return name.replace("\x00", "")[:-len(ext)][:MAX_FILE_NAME - len(ext)].strip() + ext


def _categorise(filename: str, ext: str) -> str:
    """Document category from filename heuristics. A notice that also holds the BOQ is first of all the notice."""
    fname_lower = (filename or "").lower()
    if "corrigendum" in fname_lower or "addendum" in fname_lower:
        return "corrigendum"
    if ext in (".xlsx", ".xls"):
        return "boq"
    if re.search(r"(?<![a-z])nit(?![a-z])", fname_lower):
        return "nit"
    if "tender" not in fname_lower and BOQ_NAME.search(fname_lower):
        return "boq"
    return "tender"


def _categories(payloads: list[tuple[UploadFile, bytes, str]], has_notice: bool = False) -> list[str]:
    """One category per file. A tender needs a notice to be read, so without one the first PDF or Word file is it, whatever its name."""
    found = [_categorise(file.filename, ext) for file, _, ext in payloads]
    if not has_notice and not any(c in PRIMARY_DOC_CATEGORIES for c in found):
        first = next((i for i, (_, _, ext) in enumerate(payloads) if ext in (".pdf", ".docx")), None)
        if first is not None:
            found[first] = "nit"
    return found


async def _store_documents(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    tender_id: uuid.UUID,
    payloads: list[tuple[UploadFile, bytes, str]],
    categories: list[str],
) -> list[dict[str, Any]]:
    """Store files and add TenderDocument rows (caller commits)."""
    storage = get_storage_backend()
    out = []
    for (file, content, _), category in zip(payloads, categories, strict=True):
        storage_key = make_storage_key(tenant_id, tender_id, file.filename or "document")
        await storage.put(storage_key, content, file.content_type or "application/octet-stream")
        doc = TenderDocument(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            tender_id=tender_id,
            filename=file.filename or "document",
            doc_category=category,
            storage_key=storage_key,
            is_corrigendum=category == "corrigendum",
            processing_status="queued",
        )
        db.add(doc)
        out.append({
            "doc_id": str(doc.id),
            "filename": file.filename,
            "category": category,
            "storage_key": storage_key,
            "is_corrigendum": category == "corrigendum",
            "size_mb": round(len(content) / (1024 * 1024), 2),
        })
    return out


async def _dispatch_ingestion(
    db: AsyncSession, tenant_id: uuid.UUID, tender_id: uuid.UUID, docs: list[dict[str, Any]], language: bool = False,
    replace_boq: bool = False,
) -> list[dict[str, Any]]:
    """
    Queue ingestion for each stored document in the caller's transaction: a durable `ingest_document` job
    (deduped per document), or a Celery task when USE_CELERY_WORKER=true and Redis answers.
    The caller commits, then calls jobs_svc.wake().
    """
    from app.core.config import get_settings
    from app.services.redis_events import is_redis_available

    use_celery = get_settings().use_celery_worker and is_redis_available()
    results = []
    for item in docs:
        kwargs = {
            "tenant_id": str(tenant_id),
            "tender_id": str(tender_id),
            "doc_id": item["doc_id"],
            "storage_key": item["storage_key"],
            "filename": item["filename"] or "document",
            "doc_category": item["category"],
            "is_corrigendum": item["is_corrigendum"],
            **({"language": True} if language else {}),  # read after ordinary tenders
            **({"replace_boq": True} if replace_boq else {}),  # its lines stand in the place of the earlier BOQ
        }
        task_id = None
        if use_celery:
            try:
                from app.workers.tasks_ingestion import ingest_document_task
                task_id = ingest_document_task.apply_async(kwargs=kwargs).id
            except Exception as celery_err:
                logger.warning("celery_dispatch_failed_using_job_queue", error=str(celery_err))
        if task_id is None:
            task_id = str(await jobs_svc.enqueue(db, jobs_svc.KIND_INGEST_DOCUMENT, kwargs, dedupe_key=item["doc_id"]))
        results.append({
            "doc_id": item["doc_id"],
            "filename": item["filename"],
            "category": item["category"],
            "task_id": task_id,
            "size_mb": item.get("size_mb"),
        })
    return results


@router.post("/upload", status_code=status.HTTP_202_ACCEPTED)
async def upload_tender(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    tender_title: str = Form(default="Untitled Tender"),
    language: str = Form(default="auto"),
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_registered_user),
):
    """
    Upload one or more files of ONE tender (PDF, DOCX, XLSX, XLS). Requires a registered user
    (guests use /api/trial/*). Charges the "read" stage once for the whole upload before
    ingestion starts (402 when short; refunded automatically if ingestion fails).
    `language`: "auto" (found from the file; the user is asked before a notice in an Indian language is read) or the code
    of an Indian language, which adds the language charge now.
    Returns immediately; poll GET /api/tenders/{id} or the SSE status endpoint for progress.
    """
    tenant_id = user.tenant_id
    code = tender_language.check_code(language)
    payloads = await _read_and_validate(files)

    tender = Tender(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        title=(tender_title or "Untitled Tender")[:512],
        status="pending",
    )
    db.add(tender)
    await db.flush()

    # Server-side metering: one "read" charge per uploaded tender (raises 402 and rolls back).
    charge, extra = await credits_svc.charge_read(db, tenant_id, user.user_id, tender.id, in_language=bool(code))
    if code:
        tender_language.choose(tender, code)

    stored = await _store_documents(db, tenant_id, tender.id, payloads, _categories(payloads))
    # Documents, charge and jobs commit together: a crash after this point cannot lose the work.
    results_docs = await _dispatch_ingestion(db, tenant_id, tender.id, stored, language=bool(code))
    await db.commit()
    jobs_svc.wake()
    logger.info("upload_complete", tender_id=str(tender.id), docs=len(results_docs))

    return {
        "tender_id": str(tender.id),
        "tenant_id": str(tenant_id),
        "documents": results_docs,
        "status": "processing",
        "credits_charged": charge.cost + (extra.cost if extra else 0),
        "daily_pass_used": charge.daily_pass_used,
        "available_credits": extra.balance if extra else charge.balance,
        "message": f"Uploaded {len(results_docs)} document(s). Processing in background.",
    }


@router.post("/{tender_id}/documents", status_code=status.HTTP_202_ACCEPTED)
async def attach_tender_documents(
    tender_id: uuid.UUID,
    files: list[UploadFile] = File(...),
    category: Literal["boq", "corrigendum"] | None = Form(default=None),
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_registered_user),
):
    """
    Attach more files (BOQ, corrigendum, ...) to an EXISTING tender and ingest only those.
    No credits are charged here, but the tender's "read" stage must already be paid (a refunded or
    unpaid read is locked, so attachments cannot be ingested for free). Corrigendum files also
    run change detection, so GET /api/corrigendum/{tender_id} lists the changes once processed.
    """
    await credits_svc.require_stage(db, user.tenant_id, tender_id, "read")  # 404 if not owned, 402 if unpaid
    payloads = await _read_and_validate(files)
    if category:
        categories = [category] * len(payloads)
    else:
        has_notice = (await db.execute(select(TenderDocument.id).where(
            TenderDocument.tender_id == tender_id, TenderDocument.doc_category.in_(PRIMARY_DOC_CATEGORIES)).limit(1))).first() is not None
        categories = _categories(payloads, has_notice)
    stored = await _store_documents(db, user.tenant_id, tender_id, payloads, categories)
    # The BOQ tab sends `category`: there the button says "Replace BOQ". Files added elsewhere can be further parts of it.
    results = await _dispatch_ingestion(db, user.tenant_id, tender_id, stored, replace_boq=category == "boq")
    await db.commit()
    jobs_svc.wake()
    return {
        "tender_id": str(tender_id),
        "documents": [{"doc_id": d["doc_id"], "filename": d["filename"], "category": d["category"]} for d in results],
        "status": "processing",
    }


@router.get("/{tender_id}/brief")
async def download_tender_brief(
    tender_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_registered_user),
):
    """The Word brief for the free read carried into this account. Free: it only restates the stored read."""
    from app.services.tender_brief import build_brief_docx

    tender = await _owned_tender(db, tender_id, user)
    read = tender.summary_jsonb if isinstance(tender.summary_jsonb, dict) else {}
    if not read.get("summary"):
        raise HTTPException(status_code=404, detail="This tender has no free read to download.")
    blob = build_brief_docx(tender.title or "Tender brief", read)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", (tender.title or "tender"))[:60].strip("_") or "tender"
    return Response(
        content=blob,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="BidBharo_brief_{safe}.docx"'},
    )


@router.get("")
async def list_tenders(
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """List the tenant's tenders (at most MAX_LISTED, latest first) with requirement counts, bid stage and unlocked stages."""
    from app.services.ingestion import fail_tender_and_refund

    result = await db.execute(
        select(Tender)
        .where(Tender.tenant_id == user.tenant_id)
        .order_by(Tender.created_at.desc())
        .limit(MAX_LISTED)
    )
    tenders = result.scalars().all()

    # Stale recovery: never re-dispatch (that duplicated live jobs). Tenders stuck in pending/processing
    # for > 15 min with no queued/running job left are marked errored and their "read" charge refunded.
    # A tender whose job is waiting for a retry (or is still running) is not stale.
    stale_cutoff = datetime.utcnow() - timedelta(minutes=STALE_PROCESSING_MINUTES)
    stale = [t for t in tenders
             if t.status in ("processing", "pending") and t.updated_at and t.updated_at < stale_cutoff]
    if stale:
        busy = await jobs_svc.has_pending_jobs(db, [t.id for t in stale])
        stale = [t for t in stale if t.id not in busy]
    for t in stale:
        try:
            await fail_tender_and_refund(user.tenant_id, t.id, STALE_PROCESSING_MSG, "stale_processing")
            await db.refresh(t)
        except Exception as exc:
            logger.warning("stale_recovery_failed", tender_id=str(t.id), error=str(exc))

    # Get requirement counts per tender
    counts_res = await db.execute(
        select(
            TenderRequirement.tender_id,
            func.count(TenderRequirement.id),
        )
        .where(TenderRequirement.tenant_id == user.tenant_id)
        .group_by(TenderRequirement.tender_id)
    )
    req_counts = dict(counts_res.all())
    unlocked = await credits_svc.unlocked_stages(db, user.tenant_id, [t.id for t in tenders])

    extra = await credits_svc.with_language_paid(db, user.tenant_id, [t.id for t in tenders if t.language_jsonb])
    return [_tender_item(t, req_counts.get(t.id, 0), unlocked.get(t.id, []), t.id in extra) for t in tenders]


class TenderOutcome(BaseModel):
    rank: int | None = Field(default=None, ge=1, le=999)  # 2 for L2; "L2" is accepted and stored as 2
    our_quote_inr: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    winning_quote_inr: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    remarks: str | None = Field(default=None, max_length=2000)

    @field_validator("rank", mode="before")
    @classmethod
    def _plain_number(cls, v):
        return (re.sub(r"^\s*[LT]\s*-?\s*", "", v, flags=re.I).strip() or None) if isinstance(v, str) else v


class TenderPatchRequest(BaseModel):
    bid_stage: Literal["new", "reviewing", "preparing", "submitted", "won", "lost", "dropped", "cancelled"] | None = None
    notes: str | None = Field(default=None, max_length=20000)
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)] | None = None
    outcome: TenderOutcome | None = None


@router.patch("/{tender_id}")
async def update_tender(
    tender_id: uuid.UUID,
    body: TenderPatchRequest,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_registered_user),
):
    """Update the bid pipeline fields of a tender. Only fields present in the body are changed."""
    tender = await _owned_tender(db, tender_id, user)
    fields = body.model_fields_set
    now = datetime.utcnow()

    if "bid_stage" in fields and body.bid_stage is not None and body.bid_stage != tender.bid_stage:
        was, since = tender.bid_stage, tender.bid_stage_updated_at
        tender.bid_stage = body.bid_stage
        tender.bid_stage_updated_at = now
        if body.bid_stage == "submitted" and tender.submitted_at is None:
            tender.submitted_at = now
        if body.bid_stage in OVER_FOR_US:
            await db.flush()
            await tender_over(db, user.tenant_id, tender.id, user.user_id)
        elif was in OVER_FOR_US:
            await tender_on_again(db, user.tenant_id, tender.id, since, user.user_id)
    if "notes" in fields:
        tender.notes = body.notes
    if "title" in fields and body.title:
        tender.title = body.title
    if "outcome" in fields:
        tender.outcome_jsonb = body.outcome.model_dump(exclude_none=True) if body.outcome else None

    await db.commit()
    await db.refresh(tender)
    req_count = (await db.execute(
        select(func.count(TenderRequirement.id)).where(TenderRequirement.tender_id == tender.id)
    )).scalar() or 0
    unlocked = await credits_svc.unlocked_stages(db, user.tenant_id, [tender.id])
    return _tender_item(tender, req_count, unlocked.get(tender.id, []), await credits_svc.has_language(db, user.tenant_id, tender.id))


@router.get("/{tender_id}")
async def get_tender(
    tender_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Get full tender details including requirements, generated documents, and compliance results."""
    tender = await _owned_tender(db, tender_id, user)
    try:  # the stamp in the header must agree with the Eligibility tab
        async with db.begin_nested():
            refreshed = await eligibility.refresh_if_stale(db, tender_id, user.tenant_id)
        if refreshed:
            await db.commit()
    except Exception as exc:  # the page still opens, with the saved verdict
        logger.warning("verdict_refresh_failed", tender_id=str(tender_id), error=str(exc)[:200])
    tender = await _owned_tender(db, tender_id, user)

    # Fetch documents with page count from parsed_artifacts
    docs_result = await db.execute(
        select(TenderDocument, ParsedArtifact.page_count)
        .outerjoin(ParsedArtifact, TenderDocument.file_sha256 == ParsedArtifact.file_sha256)
        .where(TenderDocument.tender_id == tender_id)
    )
    docs_with_pages = docs_result.all()
    page_counts = [page_count for _, page_count in docs_with_pages if page_count]
    total_pages = max(page_counts) if page_counts else 1

    # Fetch requirements
    reqs_result = await db.execute(
        select(TenderRequirement)
        .where(TenderRequirement.tender_id == tender_id)
        .order_by(TenderRequirement.created_at.asc())
    )
    reqs = reqs_result.scalars().all()

    unlocked = await credits_svc.unlocked_stages(db, user.tenant_id, [tender.id])
    paid = unlocked.get(tender.id, [])

    # Paid-stage results are returned only when that stage is paid (empty lists otherwise).
    gendocs = []
    if "bid_file" in paid:
        gendocs_result = await db.execute(
            select(GeneratedDocument)
            .where(GeneratedDocument.tender_id == tender_id)
            .order_by(GeneratedDocument.created_at.desc())
        )
        gendocs = gendocs_result.scalars().all()

    comp_records = []
    if "eligibility" in paid:
        comp_result = await db.execute(
            select(ComplianceResult).where(ComplianceResult.tender_id == tender_id)
        )
        comp_records = comp_result.scalars().all()
    return {
        **(item := _tender_item(tender, len(reqs), paid, await credits_svc.has_language(db, user.tenant_id, tender.id))),
        "reads_ahead": await jobs_svc.reads_ahead(db, tender.id) if tender.status == "pending" and not item["progress"] else 0,
        "stage_billing": await credits_svc.stage_billing(db, user.tenant_id, tender.id),
        "page_count": total_pages,
        "documents": [
            {
                "id": str(d.id),
                "filename": d.filename,
                "category": d.doc_category,
                # a corrigendum is being read until its changes are known, so that a page waiting for them keeps asking
                "status": "processing" if d.processing_error == CORRIGENDUM_PENDING_MSG and tender.status != "needs_language" else d.processing_status,
                "processing_error": d.processing_error,
                "is_corrigendum": d.is_corrigendum,
                "page_count": page_count or 1,
                "created_at": d.created_at.isoformat(),
            }
            for d, page_count in docs_with_pages
        ],
        "requirements": [
            {
                "id": str(r.id),
                "clause_ref": r.clause_ref,
                "category": r.category,
                "title": r.title,
                "mandatory": r.is_mandatory,
                "is_mandatory": r.is_mandatory,
                "page_number": r.page_number,
                "source_doc_id": str(r.source_doc_id) if r.source_doc_id else None,
                "citation_status": r.citation_status,
                "exact_snippet": r.exact_snippet,
                "meaning_en": r.meaning_en,
                "numeric_value": float(r.numeric_value) if r.numeric_value else None,
                "unit": r.unit,
                "is_superseded": r.is_superseded,
            }
            for r in reqs
        ],
        "generated_documents": [
            {
                "id": str(gd.id),
                "doc_type": gd.doc_type,
                "version_num": gd.version_num,
                "sections": list(gd.sections_jsonb.keys()) if gd.sections_jsonb else [],
                "download_url": f"/api/generation/{tender_id}/download/{gd.id}",
                "audit_findings": gd.audit_findings_jsonb or [],
                "status": gd.status,
                "created_at": gd.created_at.isoformat(),
            }
            for gd in gendocs
        ],
        "compliance_results": [
            {
                "requirement_id": str(c.requirement_id),
                "status": c.status,
                "company_value_display": c.company_value_display,
                "deterministic_pass": c.deterministic_pass,
                "rationale": c.rationale,
                "pre_bid_query_draft": c.pre_bid_query_draft,
                "evidence": coerce_evidence(c.matched_fact_ids_jsonb),
            }
            for c in comp_records
        ],
    }


def _page_picture(pdf_bytes: bytes, page_number: int, clause: str | None, quote: str | None) -> bytes:
    """One page as PNG, with the cited clause number or words marked. 404 when the file has no such page."""
    import pymupdf
    wanted: list[str] = []
    if clause:
        wanted.append(clause)
        number = re.sub(r"[^\d.]", "", clause).strip()
        if number and number != clause:
            wanted.append(number)
    if quote and len(words := re.sub(r"\s+", " ", quote).strip()) > 8:
        wanted.append(words[:40])
    try:
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
            if page_number > len(doc):
                raise HTTPException(status_code=404, detail=f"Page {page_number} exceeds document page count {len(doc)}")
            page = doc.load_page(page_number - 1)
            marks = next((found for term in wanted if len(term) >= 2 and (found := page.search_for(term))), [])
            for quad in marks:
                annot = page.add_highlight_annot(quad)
                annot.set_colors(stroke=(1.0, 0.65, 0.05))
                annot.update()
            return draw_page(page).tobytes("png")
    finally:
        pymupdf.TOOLS.store_shrink(100)  # otherwise every picture drawn stays in memory


@router.get("/{tender_id}/pages/{page_number}/image")
async def get_tender_page_image(
    tender_id: uuid.UUID,
    page_number: int,
    highlight_clause: str | None = None,
    highlight_text: str | None = None,
    doc_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """
    Requires the Authorization: Bearer header (no query-string tokens) and tenant ownership.
    Renders page_number (1-indexed) of the tender PDF at 150 DPI to PNG bytes: of document doc_id when given
    (a citation's source_doc_id), otherwise of the first NIT.
    Optionally highlights cited clause text/numbers using PyMuPDF annotations.
    Returns 404 if the document or page is not available.
    """
    if page_number < 1:
        raise HTTPException(status_code=400, detail="Page number must be >= 1")

    await _owned_tender(db, tender_id, user)

    query = select(TenderDocument).where(TenderDocument.tender_id == tender_id, TenderDocument.tenant_id == user.tenant_id)
    if doc_id is not None:
        query = query.where(TenderDocument.id == doc_id)
    docs = (await db.execute(query.order_by(TenderDocument.created_at.asc()))).scalars().all()
    doc = next((d for d in docs if d.doc_category in ("nit", "tender")), docs[0] if docs else None)
    if doc is None:
        raise HTTPException(status_code=404, detail="No tender document found")

    storage = get_storage_backend()
    try:
        pdf_bytes = await storage.get(doc.storage_key)
    except Exception:
        raise HTTPException(status_code=404, detail="Document file not found in storage")

    try:
        png_bytes = await asyncio.to_thread(_page_picture, pdf_bytes, page_number, highlight_clause, highlight_text)
        return Response(
            content=png_bytes,
            media_type="image/png",
            headers={
                "Cache-Control": "private, no-store",
                "Content-Disposition": f"inline; filename=page_{page_number}.png",
            },
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.warning("render_pdf_page_failed", error=str(e), tender_id=str(tender_id), page=page_number)
        raise HTTPException(status_code=500, detail="Failed to render page image")


@router.get("/{tender_id}/status")
async def tender_status_sse(
    tender_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """
    Server-Sent Events stream for real-time ingestion progress.
    Auth: Authorization: Bearer header only (tokens in URLs leak into logs/Referer); tenant ownership is verified.
    Browsers should poll GET /api/tenders/{id} instead of using EventSource.
    Subscribes to Redis Pub/Sub channel tender_events:{tender_id}.
    Includes a 15-second keep-alive comment ping.
    """
    from app.services.redis_events import stream_tender_events

    await _owned_tender(db, tender_id, user)
    await db.close()  # do not hold a pooled connection for the life of the stream

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(
        stream_tender_events(tender_id),
        media_type="text/event-stream",
        headers=headers,
    )


@router.get("/{tender_id}/work")
async def work_in_progress(tender_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """Live progress of long work on this tender, for a page that waits for it. A part is null when it is not running."""
    await _owned_tender(db, tender_id, user)
    return {"read": progress.snapshot("read", tender_id), "bid_file": progress.snapshot("bid_file", tender_id),
            "eligibility": progress.snapshot("eligibility", tender_id)}


@router.post("/{tender_id}/process")
async def process_tender(
    tender_id: uuid.UUID,
    language: str | None = None,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_registered_user),
):
    """
    Trigger or retry background analysis for the tender's documents (durable job queue).
    `language`: read a notice that could not be read in the ordinary way with language support, which adds its charge.
    """
    res = await db.execute(
        select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id)
    )
    tender = res.scalar_one_or_none()
    if not tender:
        raise HTTPException(status_code=404, detail="Tender not found")

    docs_res = await db.execute(
        select(TenderDocument).where(TenderDocument.tender_id == tender_id)
    )
    docs = docs_res.scalars().all()
    if not docs:
        raise HTTPException(status_code=422, detail={"code": "no_documents", "message": "This tender has no files to read. Upload the notice first."})
    if (tender.summary_jsonb or {}).get("itr_irn") and not any(d.doc_category in PRIMARY_DOC_CATEGORIES for d in docs):
        raise HTTPException(status_code=409, detail={
            "code": "no_notice", "message": "The portal did not give us the notice of this tender. Open it in Find tenders and press Analyse again, or upload the notice yourself."})

    if code := tender_language.check_code(language):
        if tender.status not in ("invalid_document", "error"):  # a tender that was read is changed with POST /language
            raise HTTPException(status_code=409, detail={"code": "not_failed", "message": "Choose the language on the tender page."})
        tender_language.choose(tender, code)
    lang = tender_language.state_of(tender)
    # Re-analysis is a "read": free if this tender's read is still paid, charged again if it was refunded. So is its language.
    charge, extra = await credits_svc.charge_read(db, user.tenant_id, user.user_id, tender_id, in_language=bool(lang.get("support")))
    triggered = await read_start.queue(db, tender, list(docs), in_language=bool(lang.get("support")))
    await db.commit()
    jobs_svc.wake()

    return {
        "ok": True,
        "tender_id": str(tender_id),
        "triggered_documents": triggered,
        "credits_charged": charge.cost + (extra.cost if extra else 0),
        "message": f"Triggered analysis for {len(triggered)} document(s).",
    }


@router.post("/{tender_id}/look-again")
async def look_again_for_facts(tender_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_registered_user)):
    """Search every page for the facts this tender still lacks. Part of the paid read: free, and done once per version of the search."""
    from app.services import second_look
    from app.services.ingestion import look_again
    await credits_svc.require_stage(db, user.tenant_id, tender_id, "read")
    tender = await _owned_tender(db, tender_id, user)
    if tender.status != "ready":
        raise HTTPException(status_code=409, detail={"code": "not_ready", "message": "This tender has not been read yet."})
    if ((tender.summary_jsonb or {}).get("looked") or 0) >= second_look.VERSION:
        return {"filled": []}
    try:
        filled = await asyncio.wait_for(look_again(db, tender), 100)
    except (LLMUnavailableError, TimeoutError) as exc:
        raise HTTPException(status_code=503, detail=AI_UNAVAILABLE_DETAIL) from exc
    await db.commit()
    return {"filled": filled}


class LanguageAnswer(BaseModel):
    action: Literal["add", "switch", "decline"]
    language: str | None = None


@router.post("/{tender_id}/language")
async def answer_language(
    tender_id: uuid.UUID,
    body: LanguageAnswer,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_registered_user),
):
    """
    The user's answer to "this notice is in Gujarati", or a later change of mind. "add" and "switch" read the notice in
    `language` (the one found, when left out) and charge the language extra once per tender; "decline" costs nothing.
    """
    await credits_svc.require_stage(db, user.tenant_id, tender_id, "read")
    tender = (await db.execute(select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id)
                               .with_for_update())).scalar_one()
    result = await tender_language.answer(db, tender, user.user_id, body.action, body.language)
    await db.commit()
    jobs_svc.wake()
    return {**result, "language": tender_language.describe(tender), "status": tender.status}


@router.delete("/{tender_id}", status_code=status.HTTP_200_OK)
async def delete_tender(
    tender_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """
    Delete a tender and all associated documents and requirements. A paid read of which nothing was delivered yet is
    refunded, and its files are no longer read.
    """
    res = await db.execute(
        select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id)
    )
    tender = res.scalar_one_or_none()
    if not tender:
        raise HTTPException(status_code=404, detail="Tender not found")

    irn = (tender.summary_jsonb or {}).get("itr_irn")
    if irn and "read" in (await credits_svc.unlocked_stages(db, user.tenant_id, [tender_id]))[tender_id]:
        from app.services.ingestion import analysis_succeeded
        if await analysis_succeeded(db, tender_id):  # the files were included in that paid read: they stay the tenant's
            await credits_svc.keep_documents(db, user.tenant_id, irn, tender.title)

    refunded = 0
    await jobs_svc.cancel_queued(db, tender_id)
    if not await _anything_read(db, tender):
        refunded = await credits_svc.refund(db, user.tenant_id, tender_id, "read", "deleted_before_read")
    await delete_with_files(db, tender)
    return {"ok": True, "message": "Tender deleted successfully", "credits_refunded": refunded}


async def _anything_read(db: AsyncSession, tender: Tender) -> bool:
    """A file of this tender was read, now or before a new read of it began."""
    if (tender.summary_jsonb or {}).get("read_coverage"):
        return True
    return (await db.execute(select(TenderDocument.id).where(
        TenderDocument.tender_id == tender.id, TenderDocument.processing_status == "done").limit(1))).first() is not None


class LocalizedRequest(BaseModel):
    language: Literal[(*LANGUAGES, HINGLISH)]  # type: ignore[valid-type]
    part: Literal["overview", "eligibility", "documents"] = "overview"


@router.post("/{tender_id}/localized")
async def localized_results(tender_id: uuid.UUID, body: LocalizedRequest, db: AsyncSession = Depends(get_db),
                            user: CurrentUser = Depends(get_current_user)):
    """What one tab shows, sentence by sentence in another language. Free. `left`: sentences for the next request."""
    from app.services import translate
    from app.services.llm_router import AI_UNAVAILABLE_DETAIL, LLMUnavailableError

    tender = (await db.execute(select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id))).scalar_one_or_none()
    if not tender:
        raise HTTPException(status_code=404, detail="Tender not found")
    summary = tender.summary_jsonb or {}
    if body.part == "eligibility":
        from app.api.compliance import _matrix
        await credits_svc.require_stage(db, user.tenant_id, tender_id, "eligibility")
        texts = translate.eligibility_texts(await _matrix(await eligibility.load(db, tender_id, user.tenant_id)))
    elif body.part == "documents":
        texts = translate.document_texts(summary, list((await db.execute(
            select(TenderRequirement.title).where(TenderRequirement.tender_id == tender_id).order_by(TenderRequirement.page_number))).scalars()))
    else:
        texts = translate.overview_texts(summary)
    try:
        said, left = await translate.translate(db, texts, body.language, tenant_id=user.tenant_id, tender_id=tender_id)
    except LLMUnavailableError as exc:
        raise HTTPException(status_code=503, detail=AI_UNAVAILABLE_DETAIL) from exc
    return {"language": body.language, "texts": said, "left": left}


@router.post("/{tender_id}/summary/translate")
async def translate_tender_summary(
    tender_id: uuid.UUID,
    body: dict,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Translate tender summary scope & risks into Hindi or Hinglish; cached in summary_jsonb['localized']."""
    import json
    from app.services.llm_router import AI_UNAVAILABLE_DETAIL, LLMTier, LLMUnavailableError, get_llm_router

    lang = str((body or {}).get("language") or "en").strip().lower()
    if lang not in ("en", "hi", "hinglish"):
        raise HTTPException(status_code=422, detail="language must be en, hi, or hinglish")

    tender = (
        await db.execute(select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id))
    ).scalar_one_or_none()
    if not tender:
        raise HTTPException(status_code=404, detail="Tender not found")

    summary = dict(tender.summary_jsonb or {})
    if lang == "en":
        return {"language": "en", "cached": True, "scope": summary.get("detailed_scope") or summary.get("summary") or "", "red_flags": summary.get("red_flags") or []}

    localized = dict(summary.get("localized") or {})
    if lang in localized and isinstance(localized[lang], dict):
        return {"language": lang, "cached": True, **localized[lang]}

    scope_src = str(summary.get("detailed_scope") or summary.get("summary") or tender.title or "")[:4000]
    flags_src = [
        (f if isinstance(f, str) else f.get("text") or f.get("description") or f.get("flag") or f.get("title") or "")
        for f in (summary.get("red_flags") or [])[:12]
    ]
    lang_desc = "simple Hindi (Devanagari script)" if lang == "hi" else "simple Hinglish (Roman script, clear mix of Hindi and English)"
    prompt = (
        f"Translate the tender scope and red_flags below into {lang_desc}. "
        "Keep exact rupee figures, percentages, dates, and clause numbers untouched. "
        'Return strict JSON: {"scope": "...", "red_flags": ["...", ...]}.\n\n'
        + json.dumps({"scope": scope_src, "red_flags": flags_src}, ensure_ascii=False)
    )
    try:
        resp = await get_llm_router().complete(
            tier=LLMTier.FAST_TEXT,
            messages=[
                {"role": "system", "content": "You are a precise Indian tender translator. Output valid JSON only."},
                {"role": "user", "content": prompt},
            ],
            tenant_id=user.tenant_id,
            tender_id=tender_id,
            operation_type="summary_translate",
            max_tokens=1500,
            temperature=0.1,
        )
        text = re.sub(r"^```(?:json)?|```$", "", (resp.content or "").strip(), flags=re.I).strip()
        parsed = json.loads(text)
        out = {"scope": str(parsed["scope"]), "red_flags": [str(x) for x in parsed["red_flags"]]}
        if not out["scope"].strip() or len(out["red_flags"]) != len(flags_src):
            raise ValueError("incomplete translation")
    except (LLMUnavailableError, ValueError, KeyError, TypeError) as exc:  # never keep a broken answer as the translation
        logger.warning("summary_translate_failed", error=str(exc)[:200])
        raise HTTPException(status_code=503, detail=AI_UNAVAILABLE_DETAIL) from exc

    await db.refresh(tender, with_for_update=True)  # the AI took its time: a change made meanwhile stays
    summary = dict(tender.summary_jsonb or {})
    summary["localized"] = {**(summary.get("localized") or {}), lang: out}
    tender.summary_jsonb = summary
    await db.commit()
    return {"language": lang, "cached": False, **out}

