"""What follows a read: whether it succeeded, the refund when it did not, corrigenda that waited for the notice, and the alerts."""
from __future__ import annotations

import uuid

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import KnowledgeChunk, Tender, TenderDocument
from app.services import progress, tender_language
from app.services.llm_router import LLMUnavailableError
from app.services.ingest_store import _primary_doc_id
from app.services.ingest_types import CORRIGENDUM_PENDING_MSG, PRIMARY_DOC_CATEGORIES

logger = structlog.get_logger(__name__)


async def analysis_succeeded(db: AsyncSession, tender_id: uuid.UUID) -> bool:
    """
    No job left to run and the primary document was read. A finished BOQ alone is not an analysis: the
    notice may still be downloading, processing or about to fail and be refunded.
    """
    from app.services import jobs as jobs_svc

    if await jobs_svc.has_pending_jobs(db, [tender_id]):
        return False
    primary = await _primary_doc_id(db, tender_id)
    if primary is None:
        return False
    status = (await db.execute(select(TenderDocument.processing_status).where(TenderDocument.id == primary))).scalar_one()
    return status == "done"


async def fail_tender_and_refund(tenant_id: uuid.UUID, tender_id: uuid.UUID, message: str,
                                 reason: str) -> None:
    """Mark a tender errored with a user-facing message and refund its "read" charge (once)."""
    from app.core.database import db_session
    from app.services import credits as credits_svc

    progress.end("read", tender_id)
    async with db_session() as db:
        tender = await db.get(Tender, tender_id)
        if tender is None:
            return
        reread = tender_language.state_of(tender).get("reread")
        await db.execute(  # nothing will look for the changes of a corrigendum any more
            update(TenderDocument)
            .where(TenderDocument.tender_id == tender_id, TenderDocument.processing_error == CORRIGENDUM_PENDING_MSG)
            .values(processing_error=None if reread else "Its changes were not looked for, because the tender notice could not be read.")
        )
        if reread:  # it was read before: that read stays, only the extra goes back
            await tender_language.reread_failed(db, tender, reason)
            return
        await db.execute(
            update(TenderDocument)
            .where(TenderDocument.tender_id == tender_id,
                   TenderDocument.processing_status.in_(("queued", "processing")))
            .values(processing_status="error", processing_error=message)
        )
        refunded = await credits_svc.refund(db, tenant_id, tender_id, "read", reason)
        tender.status = "error"
        tender.summary_jsonb = {
            **(tender.summary_jsonb or {}),
            "error": message,
            # Frontend reads summary.credits_refunded (0 when the daily free pass paid, or already refunded)
            "credits_refunded": int(refunded) or int((tender.summary_jsonb or {}).get("credits_refunded") or 0),
        }


async def _notice_to_come(db: AsyncSession, tender_id: uuid.UUID, besides: uuid.UUID) -> bool:
    """A notice of this tender still waits to be downloaded or read. `besides`: the file (or import) that asks."""
    from app.services import jobs as jobs_svc

    unread = select(TenderDocument.id).where(
        TenderDocument.tender_id == tender_id, TenderDocument.id != besides, TenderDocument.doc_category.in_(PRIMARY_DOC_CATEGORIES),
        TenderDocument.processing_status.in_(("queued", "processing", tender_language.WAITING))).limit(1)
    return (await db.execute(unread)).first() is not None or await jobs_svc.notice_to_come(db, tender_id, PRIMARY_DOC_CATEGORIES, besides)


async def detect_pending_corrigenda(tenant_id: uuid.UUID, tender_id: uuid.UUID, besides: uuid.UUID, texts: dict[uuid.UUID, str] | None = None) -> None:
    """
    Look for the changes of every corrigendum read so far, once no notice is left to read: a change can only point at a
    condition of the notice when that condition is known. `texts`: full text of a file that was read just now.
    """
    from app.core.database import db_session

    async with db_session() as db:
        if await _notice_to_come(db, tender_id, besides):
            return
        waiting = (await db.execute(select(TenderDocument.id).where(
            TenderDocument.tender_id == tender_id, TenderDocument.processing_status == "done",
            TenderDocument.processing_error == CORRIGENDUM_PENDING_MSG).order_by(TenderDocument.created_at, TenderDocument.filename))).scalars().all()
        found = {d: (texts or {}).get(d) or "\n".join((await db.execute(select(KnowledgeChunk.content).where(
            KnowledgeChunk.doc_id == d).order_by(KnowledgeChunk.chunk_index))).scalars()) for d in waiting}
    for doc_id, text in found.items():
        await _run_corrigendum_detection(tenant_id, tender_id, doc_id, text)


async def _run_corrigendum_detection(tenant_id: uuid.UUID, tender_id: uuid.UUID, doc_id: uuid.UUID,
                                     text: str) -> None:
    """Record what a corrigendum changes. A detection failure never fails the document itself."""
    from app.core.database import db_session
    from app.services.corrigendum_detector import detect_corrigendum_changes

    note, count, unchecked = None, 0, []
    try:
        async with db_session() as db:
            count = await detect_corrigendum_changes(db, tenant_id, tender_id, doc_id, text, unchecked)
            if unchecked:  # the start of this sentence also keeps the eligibility answer open (services/eligibility.py)
                note = ("Changes could not be detected in full (AI service unavailable). We list only the ones we are sure of. "
                        "Read the corrigendum yourself, or upload it again later.")
            elif count == 0:
                note = "No specific changes could be identified in this corrigendum."
    except LLMUnavailableError:
        note = "Changes could not be detected (AI service unavailable). Re-upload the corrigendum later."
    except Exception as exc:
        logger.warning("corrigendum_detection_failed", tender_id=str(tender_id), error=str(exc))
        note = "Changes could not be detected for this corrigendum."
    async with db_session() as db:
        await db.execute(update(TenderDocument).where(TenderDocument.id == doc_id).values(processing_error=note))
    if count:
        await _notify_corrigendum_safe(tenant_id, tender_id, count)


async def _notify_tender_ready_safe(tenant_id: uuid.UUID, tender_id: uuid.UUID) -> None:
    try:
        from app.core.database import db_session
        from app.models import Tenant, User
        from app.services.memberships import works_in
        from app.services.email_service import get_email_service
        from app.services.messages.prefs import wants_email, wants_whatsapp
        from app.services.whatsapp_service import notify_user_whatsapp
        from app.core.config import get_settings

        async with db_session() as db:
            tender = await db.get(Tender, tender_id)
            tenant = await db.get(Tenant, tenant_id)
            users = (
                await db.execute(
                    select(User).where(
                        works_in(tenant_id),
                        User.email.is_not(None),
                        User.is_anonymous.is_(False),
                    )
                )
            ).scalars().all()
        users = [u for u in users if wants_email(u, "updates") or wants_whatsapp(u, "updates")]
        if not tender or not users:
            return
        email_svc = get_email_service()
        base = get_settings().public_app_url.rstrip("/")
        val_inr = f"₹{float(tender.estimated_value_inr):,.0f}" if tender.estimated_value_inr else "Not specified"
        for u in users:
            await email_svc.send_tender_ready_alert(
                u.email,
                (tenant.name if tenant else "") or "your company",
                tender.title,
                int(tender.readiness_score or 0),
                tender_id,
                tenant_id=tenant_id,
            )
            await notify_user_whatsapp(
                u,
                "tender_ready_alert",
                [tender.title[:80], val_inr, str(int(tender.readiness_score or 0)), f"{base}/tenders/{tender_id}/overview"],
                related_id=f"tender_ready:{tender_id}",
            )
    except Exception as exc:
        logger.warning("tender_ready_notify_failed", tender_id=str(tender_id), error=str(exc)[:200])


async def _notify_corrigendum_safe(tenant_id: uuid.UUID, tender_id: uuid.UUID, change_count: int) -> None:
    try:
        from app.core.database import db_session
        from app.models import Tenant, User
        from app.services.memberships import works_in
        from app.services.email_service import get_email_service
        from app.services.messages.prefs import wants_email, wants_whatsapp
        from app.services.whatsapp_service import notify_user_whatsapp
        from app.core.config import get_settings

        async with db_session() as db:
            tender = await db.get(Tender, tender_id)
            tenant = await db.get(Tenant, tenant_id)
            users = (
                await db.execute(
                    select(User).where(
                        works_in(tenant_id),
                        User.email.is_not(None),
                        User.is_anonymous.is_(False),
                    )
                )
            ).scalars().all()
        users = [u for u in users if wants_email(u, "updates") or wants_whatsapp(u, "updates")]
        if not tender or not users:
            return
        email_svc = get_email_service()
        base = get_settings().public_app_url.rstrip("/")
        summary = f"{change_count} change(s) detected in the newly uploaded corrigendum."
        for u in users:
            await email_svc.send_corrigendum_alert(
                u.email,
                (tenant.name if tenant else "") or "your company",
                tender.title,
                f"Corrigendum ({change_count} update{'s' if change_count != 1 else ''})",
                summary,
                tender_id,
                tenant_id=tenant_id,
            )
            await notify_user_whatsapp(
                u,
                "corrigendum_alert",
                [tender.title[:80], summary, f"{base}/tenders/{tender_id}/overview"],
                related_id=f"corrigendum:{tender_id}",
            )
    except Exception as exc:
        logger.warning("corrigendum_notify_failed", tender_id=str(tender_id), error=str(exc)[:200])
