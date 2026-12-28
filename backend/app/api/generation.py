"""
BidBharo — Bid file: make the pack, show it, fill it, check it, download it.

POST   /api/generation/{tender_id}/compile              Make or update the bid file (stage "bid_file", charged once per tender)
GET    /api/generation/{tender_id}/pack                 The pack: papers per cover, their state, blanks, checks
PUT    /api/generation/{tender_id}/pack                 Save answers, choices, "done" and "not needed" marks
GET    /api/generation/{tender_id}/pack/items/{id}/file One paper as Word or PDF
GET    /api/generation/{tender_id}/pack/items/{id}/preview  One paper as pictures of its pages
GET    /api/generation/{tender_id}/pack/download        Everything as ZIP, one cover as PDF, or the drafts as Word
POST   /api/generation/{tender_id}/pack/files           Upload a final (signed) file
DELETE /api/generation/{tender_id}/pack/files/{file_id}
POST   /api/generation/{tender_id}/audit                Final check before submission
GET    /api/generation/{tender_id}/documents            Earlier versions
GET    /api/generation/{tender_id}/download/{doc_id}    An earlier version in Word

Everything except /compile requires the "bid_file" stage to be paid (402 stage_locked).
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import re
import uuid
from datetime import datetime
from typing import Any, Literal

import structlog
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models import BidPack, BidPackFile, CompanyFact, CorrigendumChange, GeneratedDocument, Tenant, Tender, TenderRequirement
from app.schemas.schemas import DocumentGenerateRequest
from app.services.compliance_rules import UNCONFIRMED
from app.services import credits as credits_svc
from app.services import progress
from app.services.bid_compiler import BidCompilerService
from app.services.bidpack import pack as bidpack
from app.services.bidpack import service, shield
from app.services.bidpack.files import safe_name, split_name
from app.services.llm_router import AI_UNAVAILABLE_DETAIL, LLMUnavailableError, get_llm_router
from app.services.storage import get_storage_backend, make_storage_key

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/generation", tags=["generation"])

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_UPLOAD = 25 * 1024 * 1024
MAX_FILES = 60
UPLOAD_TYPES = {"pdf", "jpg", "jpeg", "png", "xls", "xlsx", "xlsm", "doc", "docx", "zip", "rar", "dwg", "dwf"}
# Request names of single papers -> the paper in the pack
_ONE_PAPER = {"cover_letter": "cover_letter", "non_blacklisting": "non_blacklisting", "bid_validity": "no_deviation", "experience_table": "similar_works",
              "tech_methodology": "methodology", "methodology": "methodology", "qc_plan": "quality_safety", "hse_plan": "quality_safety"}


async def _tender(db: AsyncSession, tender_id: uuid.UUID, user: CurrentUser) -> Tender:
    tender = (await db.execute(select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id))).scalar_one_or_none()
    if not tender:
        raise HTTPException(status_code=404, detail="Tender not found")
    return tender


async def _view(db: AsyncSession, tender_id: uuid.UUID, user: CurrentUser) -> service.View:
    """The paid, compiled pack. 402 before payment, 409 before it is made."""
    await credits_svc.require_stage(db, user.tenant_id, tender_id, "bid_file")
    tender = await _tender(db, tender_id, user)
    row = await service.get_pack(db, user.tenant_id, tender_id)
    if row is None or not row.sources_jsonb:
        raise HTTPException(status_code=409, detail={"code": "pack_not_made", "message": "Make the bid file first."})
    return await service.view(await service.load_inputs(db, user.tenant_id, tender), row)


@router.post("/{tender_id}/compile")
async def compile_bid_documents(
    tender_id: uuid.UUID,
    body: DocumentGenerateRequest,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """
    Make the bid file from the tender and the company's confirmed facts. Once paid, making it again is free and keeps
    the user's answers and uploads. `doc_type` "all" is the whole pack; a single paper's name returns only that paper.
    """
    tender = await _tender(db, tender_id, user)
    # Server-side metering: the "bid_file" stage is charged once per tender (402 when short).
    await credits_svc.require_papers(db, user.tenant_id, tender_id, "bid_file", accepted=body.without_papers)
    charge = await credits_svc.charge(db, user.tenant_id, user.user_id, "bid_file", tender_id)
    await db.commit()
    live = progress.begin("bid_file", tender_id)
    live.plan(forms=1, sections=0, papers=1)
    try:
        return await _compile(tender, body, db, user)
    except BaseException as exc:
        if not charge.idempotent:
            await db.rollback()
            await credits_svc.refund(db, user.tenant_id, tender_id, "bid_file", f"compile_failed:{type(exc).__name__}")
            await db.commit()
        if isinstance(exc, LLMUnavailableError):
            raise HTTPException(status_code=503, detail=AI_UNAVAILABLE_DETAIL) from exc
        raise
    finally:
        progress.end("bid_file", tender_id)


async def _compile(tender: Tender, body: DocumentGenerateRequest, db: AsyncSession, user: CurrentUser) -> dict:
    doc_type = body.doc_type.lower()
    only = _ONE_PAPER.get(doc_type)
    if only is None and doc_type != "all":
        raise HTTPException(status_code=422, detail="Unknown document type.")
    inputs = await service.load_inputs(db, user.tenant_id, tender)
    row = await service.get_pack(db, user.tenant_id, tender.id, create=True)
    await db.commit()  # the drafts take a minute: until then nobody could delete the tender
    try:
        errors = await service.make(db, inputs, row, get_llm_router(), dict(body.custom_fields or {}), only)
    except bidpack.BadAnswer as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if only in ("methodology", "quality_safety") and errors and only not in row.sources_jsonb["narratives"]:
        raise errors[0]  # the one paper asked for could not be written: nothing is charged
    if only is None and not row.sources_jsonb["readable"] and any(d.doc_category not in bidpack.SKIP_CATEGORIES for d in inputs.documents):
        raise HTTPException(status_code=422, detail={"code": "tender_unreadable", "message": "We could not read any text in this tender's files, so the bid file was not made. No credits were charged. "
                                                                                              "Upload a clearer copy and try again."})
    view = await service.view(inputs, row)
    texts = view.texts()
    if only:
        texts = {doc_type: texts[only]}
        checks = [c for c in view.checks if only in c.item_ids]
    else:
        checks = view.checks
    findings = shield.legacy_findings(checks)

    version = ((await db.execute(select(func.max(GeneratedDocument.version_num)).where(
        GeneratedDocument.tender_id == tender.id, GeneratedDocument.tenant_id == user.tenant_id))).scalar() or 0) + 1
    content = await view.docx(only=only)
    storage_key = make_storage_key(user.tenant_id, tender.id, f"bid_package_{doc_type}_v{version}.docx")
    await get_storage_backend().put(storage_key, content, DOCX)
    doc = GeneratedDocument(id=uuid.uuid4(), tenant_id=user.tenant_id, tender_id=tender.id, doc_type=doc_type, version_num=version, sections_jsonb=texts,
                            docx_storage_key=storage_key, audit_findings_jsonb=findings, status="completed")
    db.add(doc)
    await db.commit()
    if version == 1:
        await _notify_ready(db, user, tender, doc.id)
    return {
        "id": str(doc.id), "document_id": str(doc.id), "tender_id": str(tender.id), "doc_type": doc_type, "version": version, "sections": list(texts), "storage_key": storage_key,
        "audit_findings": findings, "status": "completed", "message": f"Bid file made with {len(texts)} paper{'s' if len(texts) != 1 else ''}.",
        "drafts_failed": len(errors),
    }


async def _notify_ready(db: AsyncSession, user: CurrentUser, tender: Tender, doc_id: uuid.UUID) -> None:
    """Email and WhatsApp once, when the first version is made. A failure here never fails the bid file."""
    try:
        from app.core.config import get_settings
        from app.models import User
        from app.services.email_service import get_email_service
        from app.services.whatsapp_service import notify_user_whatsapp

        u = await db.get(User, user.user_id)
        tenant = await db.get(Tenant, user.tenant_id)
        if u and u.email and not u.is_anonymous:
            await get_email_service().send_bid_package_ready_alert(u.email, (tenant.name if tenant else "") or "your company", tender.title, tender.id, tenant_id=user.tenant_id)
            base = get_settings().public_app_url.rstrip("/")
            await notify_user_whatsapp(u, "bid_package_ready", [tender.title[:80], f"{base}/tenders/{tender.id}/overview"], related_id=f"bid_package:{doc_id}")
    except Exception as exc:
        logger.warning("bid_package_notify_failed", tender_id=str(tender.id), error=str(exc)[:200])


# ── The pack ─────────────────────────────────────────────────────────

@router.get("/{tender_id}/pack")
async def get_bid_pack(tender_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """The pack with the user's answers applied and every check run. {"compiled": false} before it is made."""
    await credits_svc.require_stage(db, user.tenant_id, tender_id, "bid_file")
    tender = await _tender(db, tender_id, user)
    row = await service.get_pack(db, user.tenant_id, tender_id)
    if row is None or not row.sources_jsonb:
        return {"compiled": False}
    return (await service.view(await service.load_inputs(db, user.tenant_id, tender), row)).to_api()


class PackUpdate(BaseModel):
    answers: dict[str, str | list[list[str]] | None] = Field(default_factory=dict)  # blank key -> text or table rows; null clears
    signed_off: dict[str, bool] = Field(default_factory=dict)                        # paper id -> signed and done
    left_out: dict[str, str | None] = Field(default_factory=dict)                    # paper id -> reason; null brings it back
    needed: dict[str, bool] = Field(default_factory=dict)                            # paper id -> the user says the tender needs it
    lines: dict[str, Literal["paper", "not_needed", "read"] | None] = Field(default_factory=dict)  # line without a paper, or the unclear pages -> what the user says
    checked: dict[str, str | None] = Field(default_factory=dict)                     # warning the user has settled -> the mark it showed; null opens it again
    jv: bool | None = None
    mse_claim: bool | None = None
    letter_language: Literal["en", "hi", "mr", "gu"] | None = None                   # our own letters; the tender's forms stay as they are


@router.put("/{tender_id}/pack")
async def update_bid_pack(tender_id: uuid.UUID, body: PackUpdate, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    view = await _view(db, tender_id, user)
    # Lock the row: two quick saves must not lose each other's answers.
    row = (await db.execute(select(BidPack).where(BidPack.id == view.row.id).with_for_update().execution_options(populate_existing=True))).scalar_one()
    known = {f["key"] for it in view.items for f in it.fields}
    answers, options = dict(row.answers_jsonb or {}), dict(row.options_jsonb or {})
    for key, value in body.answers.items():
        if key not in known and key not in bidpack.FIELDS:
            raise HTTPException(status_code=422, detail="That blank is no longer in the bid file. Refresh the page.")
        try:
            clean = bidpack.clean_answer(key, value)
        except bidpack.BadAnswer as exc:
            raise HTTPException(status_code=422, detail={"code": "bad_answer", "key": key, "message": str(exc)}) from exc
        if clean is None:
            answers.pop(key, None)
        else:
            answers[key] = clean
    signed, left = dict(options.get("signed_off") or {}), dict(options.get("left_out") or {})
    for item_id, done in body.signed_off.items():
        it = view.item(item_id)
        if it is None:
            raise HTTPException(status_code=404, detail="Paper not found")
        if done and it.blanks:
            raise HTTPException(status_code=422, detail="Fill the blanks in this paper first.")
        signed.pop(item_id, None)
        if done:
            signed[item_id] = {"at": datetime.utcnow().isoformat(), "by": str(user.user_id), "digest": bidpack.content_digest(it)}
    for item_id, reason in body.left_out.items():
        if view.item(item_id) is None:
            raise HTTPException(status_code=404, detail="Paper not found")
        left.pop(item_id, None)
        if reason is not None:
            left[item_id] = reason.strip()[:200]
    needed = dict(options.get("needed") or {})
    for item_id, wanted in body.needed.items():
        if view.item(item_id) is None:
            raise HTTPException(status_code=404, detail="Paper not found")
        needed.pop(item_id, None)
        if wanted:
            needed[item_id] = True
    settled = dict(options.get("lines") or {})
    asked = {x["id"]: x for x in view.sources.get("lines") or []}
    pages = bidpack.unread_id(view.sources) if view.sources.get("unread") else None
    for line_id, choice in body.lines.items():
        if line_id not in asked and line_id != pages and line_id not in settled:
            raise HTTPException(status_code=404, detail="Line not found")
        if choice and (choice == "read") != (line_id == pages):
            raise HTTPException(status_code=422, detail="That choice does not fit this line.")
        old = settled.pop(line_id, None) or {}
        if choice:
            settled[line_id] = {k: v for k, v in {**old, **asked.get(line_id, {})}.items() if k in ("title", "text", "doc_id", "page")} | {"as": choice}
    checked = _confirmed(view, body.checked, dict(options.get("checked") or {}), signed, user)
    options |= {"signed_off": signed, "left_out": left, "needed": needed, "lines": settled, "checked": checked}
    options |= {k: v for k in ("jv", "mse_claim", "letter_language") if (v := getattr(body, k)) is not None}
    row.answers_jsonb, row.options_jsonb = answers, options
    if body.answers:
        await _remember(db, user.tenant_id, bidpack.reusable({k: answers.get(k) for k in body.answers}))
    await db.commit()
    return (await service.view(view.i, row)).to_api()


def _confirmed(view: service.View, said: dict[str, str | None], checked: dict, signed: dict, user: CurrentUser) -> dict:
    """The warnings the user has looked at, each with the mark of what it said. A blocker cannot be confirmed away."""
    shown = {c.id: c for c in view.checks}
    for check_id, mark in said.items():
        if mark is None:
            checked.pop(check_id, None)
            continue
        check = shown.get(check_id)
        if check is None or not check.settle:
            raise HTTPException(status_code=422, detail="This cannot be marked as checked. Refresh the page.")
        if check.mark != mark:
            raise HTTPException(status_code=409, detail="This has changed. Read it again.")
        by = {"at": datetime.utcnow().isoformat(), "by": str(user.user_id)}
        if check_id == "sign":  # each paper is marked, so that a later change to one opens only that one again
            signed |= {x.id: by | {"digest": bidpack.content_digest(x)} for x in view.items if x.id in check.item_ids}
        else:
            checked[check_id] = by | {"mark": mark}
    return checked


async def _remember(db: AsyncSession, tenant_id: uuid.UUID, changed: dict[str, Any]) -> None:
    """Answers about the company are offered in the next bid too."""
    if not changed:
        return
    fact = (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == tenant_id, CompanyFact.fact_key == bidpack.ANSWERS_FACT).with_for_update())).scalars().first()
    saved = {k: v for k, v in {**((fact.json_payload if fact else None) or {}), **changed}.items() if v}
    if fact:
        fact.json_payload = saved
    elif saved:
        db.add(CompanyFact(id=uuid.uuid4(), tenant_id=tenant_id, fact_category="preferences", fact_key=bidpack.ANSWERS_FACT, json_payload=saved, source_type="manual", verification_status="verified"))


def _attachment(content: bytes, media_type: str, filename: str, inline: bool = False) -> Response:
    return Response(content, media_type=media_type, headers={"Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{filename}"', "X-Content-Type-Options": "nosniff"})


@router.get("/{tender_id}/pack/items/{item_id}/file")
async def download_pack_item(tender_id: uuid.UUID, item_id: str, format: Literal["pdf", "docx"] = "pdf", db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    view = await _view(db, tender_id, user)
    it = view.item(item_id)
    content = await view.item_file(it, format) if it else None
    if content is None:
        raise HTTPException(status_code=404, detail="Paper not found")
    return _attachment(content, "application/pdf" if format == "pdf" else DOCX, f"{safe_name(it.title)}.{format}", inline=format == "pdf")


@router.get("/{tender_id}/pack/items/{item_id}/preview")
async def preview_pack_item(tender_id: uuid.UUID, item_id: str, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """The paper as pictures: phones cannot show a PDF inside a page."""
    view = await _view(db, tender_id, user)
    it = view.item(item_id)
    found = await view.preview(it) if it else None
    if found is None:
        raise HTTPException(status_code=404, detail="Paper not found")
    return {"pages": [f"data:image/png;base64,{base64.b64encode(p).decode()}" for p in found[0]], "total": found[1]}


@router.get("/{tender_id}/pack/download")
async def download_pack(tender_id: uuid.UUID, format: Literal["zip", "pdf", "docx"] = "zip", cover: int | None = Query(None, ge=1, le=9),
                        db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    view = await _view(db, tender_id, user)
    if cover is not None and all(c["no"] != cover for c in view.covers):
        raise HTTPException(status_code=404, detail="Cover not found")
    name = f"Bid_file_{safe_name(view.i.tender.reference_no or view.i.tender.title, 30)}"
    if format == "pdf":
        if cover is None:
            raise HTTPException(status_code=422, detail="Choose a cover.")
        folder = next(c["folder"] for c in view.covers if c["no"] == cover)
        content = await view.pdf(cover)
        if content is None:
            raise HTTPException(status_code=422, detail="This cover has no papers yet.")
        return _attachment(content, "application/pdf", f"{name}_{folder}.pdf")
    if format == "docx":
        return _attachment(await view.docx(cover), DOCX, f"{name}{f'_cover_{cover}' if cover else ''}.docx")
    return _attachment(await view.zip(), "application/zip", f"{name}.zip")


@router.post("/{tender_id}/pack/files", status_code=201)
async def upload_pack_file(tender_id: uuid.UUID, file: UploadFile = File(...), item_id: str | None = Form(None), cover: int | None = Form(None),
                           db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """A signed or final file: for one paper of the pack, or an extra one for a cover."""
    view = await _view(db, tender_id, user)
    it = view.item(item_id) if item_id else None
    if item_id and it is None:
        raise HTTPException(status_code=404, detail="Paper not found")
    if len(view.i.files) >= MAX_FILES:
        raise HTTPException(status_code=422, detail=f"A bid file can hold {MAX_FILES} uploads. Delete one first.")
    content = await file.read(MAX_UPLOAD + 1)
    if len(content) > MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="The file is larger than 25 MB.")
    if not content:
        raise HTTPException(status_code=422, detail="The file is empty.")
    filename = re.sub(r"[\x00-\x1f/\\\"]", "_", file.filename or "file")[-200:]
    if split_name(filename)[1] not in UPLOAD_TYPES:
        raise HTTPException(status_code=422, detail="Upload a PDF, image, Word, Excel, ZIP, RAR or drawing file.")
    pages, text = await asyncio.to_thread(service.read_upload, filename, content)
    key = make_storage_key(user.tenant_id, tender_id, filename)
    await get_storage_backend().put(key, content, file.content_type or "application/octet-stream")
    db.add(BidPackFile(id=uuid.uuid4(), tenant_id=user.tenant_id, tender_id=tender_id, item_id=it.id if it else None, cover_no=it.cover if it else cover, filename=filename,
                       mime_type=(file.content_type or "")[:128] or None, size_bytes=len(content), page_count=pages, storage_key=key, text_content=text or None))
    await db.commit()
    return (await service.view(await service.load_inputs(db, user.tenant_id, view.i.tender), view.row)).to_api()


@router.delete("/{tender_id}/pack/files/{file_id}")
async def delete_pack_file(tender_id: uuid.UUID, file_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    view = await _view(db, tender_id, user)
    row = next((f for f in view.i.files if f.id == file_id), None)
    if row is None:
        raise HTTPException(status_code=404, detail="File not found")
    key = row.storage_key
    await db.delete(row)
    await db.commit()
    try:
        await get_storage_backend().delete(key)
    except Exception as exc:
        logger.warning("bid_pack_file_delete_failed", file_id=str(file_id), error=str(exc)[:200])
    return (await service.view(await service.load_inputs(db, user.tenant_id, view.i.tender), view.row)).to_api()


# ── Final check ──────────────────────────────────────────────────────

async def _suggestions(view: service.View, user: CurrentUser, db: AsyncSession) -> list[shield.Check]:
    """The written sections compared with the tender's verified requirements by AI, once per version of the text."""
    drafts = view.sources.get("narratives") or {}
    reqs = [r for r in view.i.requirements if r.category in ("technical", "experience", "other") and r.citation_status in ("verified", "relocated")]
    if not drafts or not reqs:
        return []
    digest = hashlib.sha256(repr((sorted(drafts.items()), sorted(str(r.id) for r in reqs))).encode()).hexdigest()[:16]
    kept = view.sources.get("suggestions") or {}
    if kept.get("digest") != digest:
        found = await BidCompilerService(user.tenant_id, view.i.tender).semantic_review(drafts.get("methodology", ""), drafts.get("quality_safety", ""), reqs, cited_only=True)
        failed = any(f.requirement is None for f in found)
        checks = [shield.Check(f"suggestion.{n}", shield.WARNING, "Suggestion for your written sections" if f.requirement else "Written sections not compared by AI",
                               re.sub(r"^Semantic Audit Warning: ", "", f.issue), "Written sections", f.resolution,
                               {"doc_id": str(f.requirement.source_doc_id) if f.requirement.source_doc_id else None, "page": f.requirement.page_number, "quote": f.requirement.exact_snippet}
                               if f.requirement is not None and f.requirement.page_number else None).to_dict() for n, f in enumerate(found, 1)]
        if failed:
            return [shield.Check(**c) for c in checks]
        kept = {"digest": digest, "checks": checks}
        made = view.row.compiled_at
        await db.refresh(view.row, with_for_update=True)
        if view.row.compiled_at == made:  # not made again while the AI compared
            view.row.sources_jsonb = {**(view.row.sources_jsonb or {}), "suggestions": kept}
        await db.commit()
    return [shield.Check(**c) for c in kept["checks"]]


@router.post("/{tender_id}/audit")
async def run_pre_submission_audit(tender_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """
    Final check before submission, included in the "bid_file" stage. Every mechanical reason for rejection by rule,
    plus AI suggestions on the written sections. A bid file from before the pack existed gets the text check.
    """
    await credits_svc.require_stage(db, user.tenant_id, tender_id, "bid_file")
    tender = await _tender(db, tender_id, user)
    latest = (await db.execute(select(GeneratedDocument).where(GeneratedDocument.tender_id == tender_id, GeneratedDocument.tenant_id == user.tenant_id)
                               .order_by(GeneratedDocument.created_at.desc()).limit(1))).scalar_one_or_none()
    row = await service.get_pack(db, user.tenant_id, tender_id)
    view = None
    if row is not None and row.sources_jsonb:
        view = await service.view(await service.load_inputs(db, user.tenant_id, tender), row)
        checks = view.checks + await _suggestions(view, user, db)
        findings, shown = shield.legacy_findings(checks), view.checks_api(checks)
    else:
        shown = []
        requirements = (await db.execute(select(TenderRequirement).where(TenderRequirement.tender_id == tender_id, TenderRequirement.tenant_id == user.tenant_id,
                                                                         TenderRequirement.is_superseded.is_(False)))).scalars().all()
        facts = (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == user.tenant_id, CompanyFact.verification_status.notin_(UNCONFIRMED)))).scalars().all()
        changes = (await db.execute(select(func.count(CorrigendumChange.id)).where(CorrigendumChange.tender_id == tender_id, CorrigendumChange.tenant_id == user.tenant_id,
                                                                                   CorrigendumChange.status != "dismissed"))).scalar() or 0
        found = await BidCompilerService(user.tenant_id, tender).run_two_layer_audit(
            sections=(latest.sections_jsonb if latest else None) or {}, requirements=list(requirements), company_facts=list(facts), corrigenda_count=changes)
        findings = [f.to_dict() for f in found]
    if latest:
        latest.audit_findings_jsonb = findings
        await db.commit()
    critical = sum(f["severity"] == "critical" for f in findings)
    return {"tender_id": str(tender_id), "total_findings": len(findings), "critical_blockers": critical, "warnings": sum(f["severity"] == "warning" for f in findings),
            "is_submission_ready": critical == 0 and (view is None or shield.ready(view.checks) and bidpack.reviewed(view.sources, view.options)), "findings": findings, "checks": shown}


# ── Earlier versions ─────────────────────────────────────────────────

@router.get("/{tender_id}/documents")
async def list_generated_documents(
    tender_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """List all previously generated bid document compilations for this tender."""
    await credits_svc.require_stage(db, user.tenant_id, tender_id, "bid_file")
    res = await db.execute(
        select(GeneratedDocument)
        .where(
            GeneratedDocument.tender_id == tender_id,
            GeneratedDocument.tenant_id == user.tenant_id,
        )
        .order_by(GeneratedDocument.created_at.desc())
    )
    docs = res.scalars().all()
    return [
        {
            "id": str(d.id),
            "tender_id": str(d.tender_id),
            "doc_type": d.doc_type,
            "version_num": d.version_num,
            "sections": list((d.sections_jsonb or {}).keys()),
            "status": d.status,
            "created_at": d.created_at.isoformat(),
        }
        for d in docs
    ]


@router.get("/{tender_id}/download/{doc_id}")
async def download_docx(
    tender_id: uuid.UUID,
    doc_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Download the generated .docx file from object storage."""
    await credits_svc.require_stage(db, user.tenant_id, tender_id, "bid_file")
    res = await db.execute(
        select(GeneratedDocument).where(
            GeneratedDocument.id == doc_id,
            GeneratedDocument.tender_id == tender_id,
            GeneratedDocument.tenant_id == user.tenant_id,
        )
    )
    doc = res.scalar_one_or_none()
    if not doc or not doc.docx_storage_key:
        raise HTTPException(status_code=404, detail="Document file not found")

    storage = get_storage_backend()
    content = await storage.get(doc.docx_storage_key)
    if not content:
        raise HTTPException(status_code=404, detail="Stored binary not found")

    filename = f"{doc.doc_type}_{str(tender_id)[:8]}.docx"
    return StreamingResponse(
        io.BytesIO(content),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
