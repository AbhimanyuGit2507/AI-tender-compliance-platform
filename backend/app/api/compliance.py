"""
BidBharo: eligibility and pre-bid queries. The rules live in services/requirement_rules.py and services/verdict.py.
GET  /api/compliance/{tender_id}                                  Matrix, go / no-go, path to eligible (paid stage)
POST /api/compliance/{tender_id}/check                            Evaluate and save (charges the stage once)
POST /api/compliance/{tender_id}/what-if                          Same rules on supposed numbers; nothing is saved
POST /api/compliance/{tender_id}/requirements/{req_id}/confirm    The user's answer to a condition no paper can settle
GET  /api/compliance/{tender_id}/pre-bid-queries[/export]         Pre-bid questions, as data or as a Word letter
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal

import structlog
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models import CompanyFact, ComplianceResult, Tenant, Tender, TenderRequirement
from app.schemas.schemas import ComplianceMatrixResponse, ComplianceResultRead
from app.services import credits as credits_svc
from app.services import clause_reader, eligibility, prebid_letter, progress, verdict
from app.services.clause_text import req_money
from app.services.requirement_rules import RESOLVED

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/compliance", tags=["compliance"])


def _req_threshold_inr(req: Any) -> float:
    """A requirement's monetary threshold. numeric_value is already in rupees: `unit` never rescales it."""
    return float(req_money(req) or 0)


def _math_checks(data: eligibility.Loaded) -> dict[str, Any]:
    c, t = data.ctx.company, data.ctx.tender
    return {"estimated_value_inr": t.estimated_inr or 0.0, "net_worth_inr": c.net_worth, "solvency_inr": c.solvency,
            "is_msme": c.is_mse, "msme_category": c.msme_category, "procurement_kind": t.kind,
            "has_gstin": bool(c.gstin or "gst_cert" in c.doc_types), "has_pan": bool(c.pan or "pan_card" in c.doc_types)}


def _docs(data: eligibility.Loaded) -> list[dict[str, Any]]:
    return [{"id": str(d.id), "filename": d.filename, "category": d.category, "doc_type": d.doc_type,
             "analysis_status": d.analysis_status, "analysis_summary": d.analysis_summary} for d in data.docs]


async def _matrix(data: eligibility.Loaded) -> ComplianceMatrixResponse:
    """Worked out from today's papers and tender on every read, so the page never shows a stale verdict."""
    a = await data.assess()
    items = []
    for row in a.rows:
        p = eligibility.row_payload(row.req, row.ev)
        rec = data.stored.get(row.req.id)
        items.append(ComplianceResultRead(
            id=rec.id if rec else uuid.uuid5(row.req.id, "result"), tender_id=data.tender.id, requirement_id=row.req.id, status=p["status"],
            company_value_display=p["company_value_display"], deterministic_pass=p["deterministic_pass"], rationale=p["rationale"],
            pre_bid_query_draft=p["query"], requirement=row.req, evidence=p["evidence"], details=p["details"], user_answer=row.ev.user_answer))
    saved = (data.tender.summary_jsonb or {}).get("eligibility_fingerprint")
    return ComplianceMatrixResponse(
        tender_id=data.tender.id, readiness_score=a.readiness, total_requirements=len(items),
        compliant_count=sum(i.status in ("COMPLIANT", "EXEMPTION_AVAILABLE") for i in items),
        non_compliant_count=sum(i.status == "NON_COMPLIANT" for i in items),
        missing_count=sum(i.status in ("MISSING", "UNVERIFIED") for i in items),
        disqualification_blockers=[i for i, r in zip(items, a.rows) if r.mandatory and i.status == "NON_COMPLIANT"],
        items=items, eligibility_verdict=a.verdict, profile_completeness_pct=a.completeness_pct, disqualification_reasons=a.reasons,
        missing_profile_docs=a.missing_docs, analyzed_company_docs=_docs(data), math_checks=_math_checks(data),
        credit_guard_active=a.verdict == verdict.NOT_ELIGIBLE, needs_recheck=saved != data.fingerprint(), **await eligibility.view(data, a))


@router.get("/{tender_id}", response_model=ComplianceMatrixResponse)
async def get_compliance_matrix(tender_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    # Paywall: 402 stage_locked until "eligibility" is paid for this tender (404 if not the tenant's).
    await credits_svc.require_stage(db, user.tenant_id, tender_id, "eligibility")
    return await _matrix(await eligibility.load(db, tender_id, user.tenant_id))


async def _email_pre_bid_queries(db: AsyncSession, tender: Tender, tenant_id: uuid.UUID, count: int) -> None:
    """Once per tender, when there are questions worth sending to the department."""
    from app.models import EmailLog, User
    from app.services.email_service import get_email_service
    from app.services.memberships import works_in

    already = (await db.execute(select(EmailLog.id).where(EmailLog.template_type == "prebid_queries",
                                                          EmailLog.related_id == f"prebid:{tender.id}").limit(1))).first()
    if already is not None:
        return
    users = (await db.execute(select(User).where(works_in(tenant_id), User.email.is_not(None), User.is_anonymous.is_(False)))).scalars().all()
    svc = get_email_service()
    for u in users:
        await svc.send_prebid_queries_alert(u.email, "your company", tender.title, count, tender.id, tenant_id=tenant_id)


async def evaluate_compliance_for_tenant(db: AsyncSession, tender_id: uuid.UUID, tenant_id: uuid.UUID) -> dict[str, Any]:
    """
    Evaluate every requirement against the company's confirmed papers and save the result.
    Runs only after the "eligibility" stage is paid: POST /check, and free re-runs after a new document.
    """
    data = await eligibility.load(db, tender_id, tenant_id)
    a, queries = await eligibility.store(db, data)
    await db.commit()
    if queries:
        try:
            await _email_pre_bid_queries(db, data.tender, tenant_id, len(queries))
        except Exception as exc:
            logger.warning("prebid_notify_failed", tender_id=str(tender_id), error=str(exc)[:200])

    overall = {verdict.ELIGIBLE: "COMPLIANT", verdict.NOT_ELIGIBLE: "NON_COMPLIANT"}.get(a.verdict, "PARTIALLY_COMPLIANT")
    return {
        "tender_id": str(tender_id), "evaluated_requirements": len(a.rows),
        "compliant_count": sum(r.ev.status in RESOLVED for r in a.rows), "overall_status": overall, "eligibility_verdict": a.verdict,
        "credit_guard_active": a.verdict == verdict.NOT_ELIGIBLE, "disqualification_reasons": a.reasons, "missing_profile_docs": a.missing_docs,
        "analyzed_company_docs": _docs(data), "profile_completeness_pct": a.completeness_pct, "math_checks": _math_checks(data),
        "readiness_score": a.readiness, "message": f"Eligibility checked. {a.readiness}% of the conditions are settled.",
    }


@router.post("/{tender_id}/check")
async def run_compliance_check(tender_id: uuid.UUID, without_papers: bool = False, db: AsyncSession = Depends(get_db),
                               user: CurrentUser = Depends(get_current_user)):
    """
    Charges the "eligibility" stage once per tender (402 when short; refunded if evaluation fails). Re-checking is free.
    With an empty company profile it charges nothing and answers 409 `no_company_papers`, unless `without_papers` is set.
    """
    owned = await db.execute(select(Tender.id).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id))
    if owned.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Tender not found")

    if "eligibility" not in (await credits_svc.unlocked_stages(db, user.tenant_id, [tender_id]))[tender_id]:
        await _require_conditions(db, tender_id)
    await credits_svc.require_papers(db, user.tenant_id, tender_id, "eligibility", accepted=without_papers)
    charge = await credits_svc.charge(db, user.tenant_id, user.user_id, "eligibility", tender_id)
    await db.commit()
    progress.begin("eligibility", tender_id)  # so that a page opened again meanwhile shows that the check is running
    try:
        result = await evaluate_compliance_for_tenant(db=db, tender_id=tender_id, tenant_id=user.tenant_id)
    except BaseException as exc:
        if not charge.idempotent:
            await db.rollback()
            await credits_svc.refund(db, user.tenant_id, tender_id, "eligibility", f"eligibility_failed:{type(exc).__name__}")
            await db.commit()
        progress.end("eligibility", tender_id)
        raise
    # The check is saved and paid for by now: outside the refund above, so nothing that happens here can give the credits back.
    try:
        await _explain_open_clauses(db, tender_id, user.tenant_id)
    finally:
        progress.end("eligibility", tender_id)
    return result


async def _require_conditions(db: AsyncSession, tender_id: uuid.UUID) -> None:
    """409 before the first charge when there is nothing to check yet: the tender is not read, or no condition was found in it."""
    status = (await db.execute(select(Tender.status).where(Tender.id == tender_id))).scalar_one()
    if status != "ready":
        raise HTTPException(status_code=409, detail={
            "code": "tender_not_ready", "message": "This tender has not been read yet. Check eligibility when the reading is done. You were not charged."})
    found = await db.execute(select(TenderRequirement.id).where(
        TenderRequirement.tender_id == tender_id, TenderRequirement.is_superseded.is_(False)).limit(1))
    if found.first() is None:
        raise HTTPException(status_code=409, detail={
            "code": "no_conditions", "message": "We found no eligibility conditions in this tender's files, so there is nothing to check. "
                                                "Add the full tender notice first. You were not charged."})


async def _explain_open_clauses(db: AsyncSession, tender_id: uuid.UUID, tenant_id: uuid.UUID) -> None:
    if not get_settings().eligibility_clause_reader:
        return
    try:
        await clause_reader.read_open_rows(db, await eligibility.load(db, tender_id, tenant_id))
    except Exception as exc:
        logger.warning("clause_read_skipped", tender_id=str(tender_id), error=str(exc)[:200])


_Inr = Field(default=None, ge=0, le=1e13)


class WhatIfRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    average_turnover_inr: float | None = _Inr
    work_value_inr: float | None = _Inr
    works_count: int = Field(default=1, ge=1, le=5)
    net_worth_inr: float | None = _Inr
    solvency_inr: float | None = _Inr
    commitments_inr: float | None = _Inr
    partner_turnover_inr: float | None = _Inr
    partner_work_value_inr: float | None = _Inr
    partner_net_worth_inr: float | None = _Inr


@router.post("/{tender_id}/what-if")
async def what_if(tender_id: uuid.UUID, body: WhatIfRequest, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """The same rules on numbers the user types in. Free once the stage is paid; saves nothing."""
    await credits_svc.require_stage(db, user.tenant_id, tender_id, "eligibility")
    data = await eligibility.load(db, tender_id, user.tenant_id)
    return await data.what_if(verdict.WhatIf(**body.model_dump()))


class RowAnswerRequest(BaseModel):
    answer: Literal["meets", "does_not_meet", "clear"]


@router.post("/{tender_id}/requirements/{requirement_id}/confirm", response_model=ComplianceMatrixResponse)
async def confirm_requirement(tender_id: uuid.UUID, requirement_id: uuid.UUID, body: RowAnswerRequest, db: AsyncSession = Depends(get_db),
                              user: CurrentUser = Depends(get_current_user)):
    """Record the user's own answer. Only for conditions the rules leave to a person: a failed figure cannot be waved through."""
    await credits_svc.require_stage(db, user.tenant_id, tender_id, "eligibility")
    data = await eligibility.load(db, tender_id, user.tenant_id)
    row = next((r for r in (await data.assess()).rows if r.req.id == requirement_id), None)
    if row is None:
        raise HTTPException(status_code=404, detail="Requirement not found")
    if body.answer != "clear" and not (row.ev.confirmable or row.ev.user_answer):
        raise HTTPException(status_code=409, detail="This condition is decided from your papers. Update your company details instead.")
    if requirement_id not in data.stored:
        await eligibility.store(db, data)
    rec = data.stored[requirement_id]
    rec.user_answer_jsonb = None if body.answer == "clear" else {
        "answer": body.answer, "by": str(user.user_id), "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    await eligibility.store(db, data)
    await db.commit()
    return await _matrix(await eligibility.load(db, tender_id, user.tenant_id))


async def _queries(db: AsyncSession, tenant_id: uuid.UUID, tender_id: uuid.UUID) -> list[dict]:
    rows = (await db.execute(
        select(ComplianceResult, TenderRequirement).join(TenderRequirement, ComplianceResult.requirement_id == TenderRequirement.id)
        .where(ComplianceResult.tender_id == tender_id, ComplianceResult.tenant_id == tenant_id, TenderRequirement.is_superseded.is_(False))
        .order_by(TenderRequirement.page_number.nulls_last(), TenderRequirement.created_at, TenderRequirement.id))).all()
    return [q for comp, req in rows if (q := prebid_letter.query_for(req, comp.status, comp.details_jsonb))]


@router.get("/{tender_id}/pre-bid-queries")
async def get_pre_bid_queries(tender_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    await credits_svc.require_stage(db, user.tenant_id, tender_id, "eligibility")
    queries = await _queries(db, user.tenant_id, tender_id)
    return {"tender_id": str(tender_id), "total_queries": len(queries), "queries": queries}


@router.get("/{tender_id}/pre-bid-queries/export")
async def export_pre_bid_queries_docx(tender_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """The pre-bid letter (.docx) on the company's letterhead."""
    await credits_svc.require_stage(db, user.tenant_id, tender_id, "eligibility")
    tender = (await db.execute(select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id))).scalar_one_or_none()
    if tender is None:
        raise HTTPException(status_code=404, detail="Tender not found")
    facts = (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == user.tenant_id))).scalars().all()
    sender = prebid_letter.Sender.of(await db.get(Tenant, user.tenant_id), list(facts))
    content = prebid_letter.build_docx(tender, sender, await _queries(db, user.tenant_id, tender_id))
    safe_ref = "".join(c if c.isalnum() or c in "-_" else "_" for c in (tender.reference_no or str(tender_id)[:8]))[:40]
    return Response(content=content, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="PreBid_Queries_{safe_ref}.docx"'})
