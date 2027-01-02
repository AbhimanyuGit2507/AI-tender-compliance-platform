"""
BidKaro — Guest Trial Endpoint
POST /api/trial/analyze  — Public, 1 free analysis per IP per 24h
GET  /api/trial/status   — Check if current IP has trial available
"""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timezone

import redis.asyncio as aioredis
import structlog
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limiter import rate_limiter
from app.services import guest_read
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/trial", tags=["trial"])

TRIAL_WINDOW_SECONDS = 86_400  # 24 hours
MAX_FILE_BYTES = 20 * 1024 * 1024  # 20 MB


def _get_client_fingerprint(request: Request) -> str:
    """Derive a stable fingerprint from IP + User-Agent for light device isolation."""
    from app.core.rate_limiter import get_client_ip
    ip = get_client_ip(request)
    ua = request.headers.get("user-agent", "")[:120]
    raw = f"{ip}:{ua}"
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


_MEMORY_TRIAL_STORE: dict[str, float] = {}


async def _check_and_consume_trial(fingerprint: str, settings) -> tuple[bool, int]:
    """
    Returns (allowed, seconds_remaining_until_reset).
    Consumes the trial slot atomically if allowed.
    """
    key = f"trial:v2:{fingerprint}"
    now = datetime.now(timezone.utc).timestamp()
    if settings.redis_url:
        try:
            r = aioredis.from_url(settings.redis_url, decode_responses=True)
            pipe = r.pipeline()
            pipe.incr(key)
            pipe.ttl(key)
            count, ttl = await pipe.execute()

            if count == 1:
                # First hit — set expiry
                await r.expire(key, TRIAL_WINDOW_SECONDS)
                ttl = TRIAL_WINDOW_SECONDS

            await r.aclose()

            if count > 1:
                return False, max(0, ttl)
            return True, 0

        except Exception as exc:
            logger.warning("trial_redis_unavailable", error=str(exc))

    # Memory fallback
    expiry = _MEMORY_TRIAL_STORE.get(fingerprint)
    if expiry and expiry > now:
        return False, int(expiry - now)

    _MEMORY_TRIAL_STORE[fingerprint] = now + TRIAL_WINDOW_SECONDS
    return True, 0


async def _return_trial(fingerprint: str, settings) -> None:
    """The free read gave nothing: hand the slot back."""
    _MEMORY_TRIAL_STORE.pop(fingerprint, None)
    if settings.redis_url:
        try:
            r = aioredis.from_url(settings.redis_url, decode_responses=True)
            await r.delete(f"trial:v2:{fingerprint}")
            await r.aclose()
        except Exception as exc:
            logger.warning("trial_slot_not_returned", error=str(exc))


NOT_A_TENDER_DETAIL = {
    "code": "not_a_tender",
    "message": "This file doesn't look like a tender notice. Upload the NIT from the tender portal. Your free read is still available.",
}
FILE_UNREADABLE_DETAIL = {
    "code": "file_unreadable",
    "message": "We could not read any text in this PDF. It may be a scan or damaged. Your free read is still available.",
}


class TrialStatusResponse(BaseModel):
    available: bool
    message: str
    reset_in_seconds: int | None = None


class TrialAnalysisResponse(BaseModel):
    success: bool
    trial_id: str
    # Guest carry-over: send BOTH to POST /api/auth/migrate after signup/login.
    tender_id: str | None = None        # guest Tender UUID created for this analysis
    anon_session_id: str | None = None  # secret binding the tender to this guest (treat like a token)
    filename: str
    tender_title: str | None = None     # name of the work, when the NIT says it
    summary: str
    partial: bool = False               # the AI did not answer: dates and amounts only, and the free read was given back
    key_requirements: list[str]
    requirements: list[dict] = []       # {"text", "page"}: page is where the NIT says it
    authority: str | None = None
    tender_ref: str | None = None
    closing_date: str | None = None     # YYYY-MM-DD, or with the time when the NIT gives one
    estimated_value: int | None = None  # rupees
    emd_amount: int | None = None       # rupees
    key_risks: list[str]
    compliance_score: int = 0  # no longer given: nobody can score a company we do not know. Kept for older pages.
    readiness_label: str = "Conditional"
    page_count: int
    word_count_estimate: int
    cta_message: str


@router.get("/status", response_model=TrialStatusResponse)
async def get_trial_status(request: Request):
    """Check if the current device/IP has a free trial available."""
    settings = get_settings()
    fingerprint = _get_client_fingerprint(request)
    key = f"trial:v2:{fingerprint}"

    try:
        r = aioredis.from_url(settings.redis_url, decode_responses=True)
        count_str = await r.get(key)
        ttl = await r.ttl(key)
        await r.aclose()

        if count_str and int(count_str) >= 1:
            return TrialStatusResponse(
                available=False,
                message="Your free analysis has been used. Sign up for unlimited access.",
                reset_in_seconds=max(0, ttl),
            )
    except Exception:
        pass

    now = datetime.now(timezone.utc).timestamp()
    expiry = _MEMORY_TRIAL_STORE.get(fingerprint)
    if expiry and expiry > now:
        return TrialStatusResponse(
            available=False,
            message="Your free analysis has been used. Sign up for unlimited access.",
            reset_in_seconds=int(expiry - now),
        )

    return TrialStatusResponse(
        available=True,
        message="You have 1 free tender analysis available — no signup required.",
    )


@router.post("/analyze", response_model=TrialAnalysisResponse,  # by address too: a new browser name is not a new device
             dependencies=[Depends(rate_limiter(max_requests=20, window_seconds=86_400, key_prefix="trial_address"))])
async def guest_analyze(
    request: Request,
    file: UploadFile = File(..., description="Tender PDF (max 20MB)"),
    db: AsyncSession = Depends(get_db),
):
    """
    Public endpoint. Accepts a tender PDF and returns a quick AI analysis.
    Rate limited: 1 per device fingerprint per 24 hours.
    """
    settings = get_settings()

    # ── 1. Validate the file (a refused file does not use up the free read) ──
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file provided.")
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=415, detail="Only PDF files are accepted for trial analysis.")
    contents = await file.read(MAX_FILE_BYTES + 1)
    if len(contents) > MAX_FILE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Maximum allowed size is {MAX_FILE_BYTES // (1024*1024)}MB.",
        )

    # ── 2. One free read per device per day ───────────────────────────
    fingerprint = _get_client_fingerprint(request)
    allowed, reset_secs = await _check_and_consume_trial(fingerprint, settings)
    if not allowed:
        hours = round(reset_secs / 3600, 1)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "error": "TrialExhausted",
                "message": f"Your free analysis slot resets in ~{hours}h. Create a free account for unlimited access.",
                "reset_in_seconds": reset_secs,
                "signup_url": "/signup",
            },
        )

    # ── 3. Quick extraction + AI analysis; the slot goes back if it fails ──
    from app.services.llm_router import AI_UNAVAILABLE_DETAIL, LLMUnavailableError
    try:
        read = await guest_read.read(contents)
        tender_id, anon_session_id = await _save_guest_tender(db, contents, file.filename, read)
    except BaseException as exc:
        await _return_trial(fingerprint, settings)
        if isinstance(exc, guest_read.NoText):
            raise HTTPException(status_code=422, detail=FILE_UNREADABLE_DETAIL) from exc
        if isinstance(exc, guest_read.NotATender):
            raise HTTPException(status_code=422, detail=NOT_A_TENDER_DETAIL) from exc
        if isinstance(exc, LLMUnavailableError):
            raise HTTPException(status_code=503, detail=AI_UNAVAILABLE_DETAIL) from exc
        if isinstance(exc, HTTPException) or not isinstance(exc, Exception):
            raise
        logger.error("trial_analysis_failed", error=str(exc))
        raise HTTPException(status_code=500, detail={
            "code": "analysis_failed", "message": "Something went wrong on our side. Your free read is still available."}) from exc

    if read.partial:  # only half of what was promised: the visitor may ask again
        await _return_trial(fingerprint, settings)
    trial_id = uuid.uuid4().hex[:12]
    logger.info(
        "trial_analysis_complete",
        trial_id=trial_id,
        fingerprint=fingerprint,
        filename=file.filename,
        partial=read.partial,
    )

    return TrialAnalysisResponse(
        success=True,
        trial_id=trial_id,
        tender_id=tender_id,
        anon_session_id=anon_session_id,
        filename=file.filename or "tender.pdf",
        tender_title=read.title,
        summary=read.summary,
        partial=read.partial,
        key_requirements=[r["text"] for r in read.requirements],
        requirements=read.requirements,
        authority=read.facts.get("authority"),
        tender_ref=read.facts.get("tender_ref"),
        closing_date=read.facts.get("closing_at") or read.facts.get("closing_date"),
        estimated_value=read.facts.get("estimated_value"),
        emd_amount=read.facts.get("emd_amount"),
        key_risks=read.key_risks,
        page_count=read.page_count,
        word_count_estimate=read.word_count,
        cta_message=(
            "This is your free preview. Sign up free to unlock full compliance matrix, "
            "BOQ analysis, document generation, and our AI procurement copilot."
        ),
    )


async def _save_guest_tender(db: AsyncSession, pdf: bytes, filename: str, read: guest_read.GuestRead) -> tuple[str, str]:
    """
    Persist the guest's tender in a throw-away anonymous tenant so it can be carried over after signup.
    Returns (tender_id, anon_session_id). The tender has status "trial" and its NIT queued but NOT
    ingested; after migration, POST /api/tenders/{id}/process runs the full (metered) analysis.
    """
    from app.models import Tenant, Tender, TenderDocument, User
    from app.services.storage import get_storage_backend, make_storage_key

    anon_session_id = secrets.token_hex(24)
    tenant = Tenant(id=uuid.uuid4(), name="Anonymous", plan_tier="free", credit_balance=0)
    db.add(tenant)
    await db.flush()
    db.add(User(id=uuid.uuid4(), tenant_id=tenant.id, role="owner", is_anonymous=True,
                anon_session_id=anon_session_id))
    tender = Tender(
        id=uuid.uuid4(), tenant_id=tenant.id, title=read.title or filename.rsplit(".", 1)[0][:512] or "Guest tender",
        status="trial",
        summary_jsonb={
            "source": "guest_trial",
            "summary": read.summary,
            "key_requirements": [r["text"] for r in read.requirements],
            "facts": read.facts,
            "requirements": read.requirements,
            "key_risks": read.key_risks,
            "page_count": read.page_count,
        },
    )
    db.add(tender)
    await db.flush()
    storage_key = make_storage_key(tenant.id, tender.id, filename)
    await get_storage_backend().put(storage_key, pdf, "application/pdf")
    db.add(TenderDocument(tenant_id=tenant.id, tender_id=tender.id, filename=filename[:512],
                          doc_category="nit", storage_key=storage_key, processing_status="queued"))
    await db.commit()
    return str(tender.id), anon_session_id
