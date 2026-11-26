"""
BidKaro — Compliance & Pre-Bid Query Router
GET  /api/compliance/{tender_id}                  — Get compliance matrix & blockers
POST /api/compliance/{tender_id}/check            — Evaluate company facts vs requirements
GET  /api/compliance/{tender_id}/pre-bid-queries — Export pre-bid clarification requests
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models import CompanyDocument, CompanyFact, ComplianceResult, Tender, TenderRequirement
from app.schemas.schemas import ComplianceMatrixResponse, ComplianceResultRead, PreBidQueryDraft
from app.services.ingestion import normalize_tender_value_to_inr
from app.services.procurement_math import (
    Project,
    calculate_bid_capacity,
    check_all_certificates,
    check_msme_exemption,
    check_similar_work,
)

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/compliance", tags=["compliance"])


def _compute_company_eligibility_profile(
    facts: list[CompanyFact],
    company_docs: list[CompanyDocument],
    tender: Tender,
) -> dict[str, Any]:
    """Compute quantitative company metrics, uploaded doc inventory, and baseline eligibility."""
    projects: list[Project] = []
    certs: list[dict] = []
    turnovers: dict[int, float] = {}
    is_msme = False
    is_startup = False
    gstin = None
    pan = None
    max_turnover_a = 0.0
    ongoing_b = 0.0
    net_worth = 0.0
    solvency_inr = 0.0

    for f in facts:
        cat = (f.fact_category or "").lower()
        key = (f.fact_key or "").lower()
        if key in ("gstin", "registration_gstin") and f.raw_value:
            gstin = f.raw_value
        elif key in ("pan", "registration_pan") and f.raw_value:
            pan = f.raw_value
        elif key == "max_turnover_a" and f.numeric_value:
            max_turnover_a = float(f.numeric_value)
        elif key == "active_commitments_b" and f.numeric_value:
            ongoing_b = float(f.numeric_value)
        elif key == "net_worth" and f.numeric_value:
            net_worth = float(f.numeric_value)
        elif key == "solvency_inr" and f.numeric_value:
            solvency_inr = float(f.numeric_value)
        elif (cat in ("experience", "project") or "project" in cat) and f.numeric_value:
            year = f.json_payload.get("completion_year", 2024) if f.json_payload else 2024
            projects.append(Project(name=f.fact_key, value_inr=float(f.numeric_value), completion_year=year))
        elif cat == "certification" and f.valid_until:
            certs.append({"name": f.fact_key, "expiry_date": f.valid_until})
        elif (cat in ("financial", "turnover") or "turnover" in cat or "turnover" in key) and f.numeric_value:
            year = f.json_payload.get("year", 2024) if f.json_payload else 2024
            turnovers[year] = float(f.numeric_value)
        elif any(k in key or k in cat for k in ("msme", "udyam")):
            is_msme = True
        elif any(k in key or k in cat for k in ("startup", "dpiit")):
            is_startup = True

    if not max_turnover_a and turnovers:
        max_turnover_a = max(turnovers.values())
    avg_turnover = sum(turnovers.values()) / len(turnovers) if turnovers else max_turnover_a

    # Uploaded documents check
    doc_types_present = {d.doc_type for d in company_docs}
    doc_cats_present = {d.category for d in company_docs}
    analyzed_docs = [
        {
            "id": str(d.id),
            "filename": d.filename,
            "category": d.category,
            "doc_type": d.doc_type,
            "analysis_status": d.analysis_status,
            "analysis_summary": d.analysis_summary,
        }
        for d in company_docs
    ]

    missing_profile_docs: list[str] = []
    if not (gstin or "gst_cert" in doc_types_present):
        missing_profile_docs.append("GST Registration Certificate")
    if not (pan or "pan_card" in doc_types_present):
        missing_profile_docs.append("Company PAN Card")
    if not (avg_turnover > 0 or max_turnover_a > 0 or "ca_turnover_cert" in doc_types_present or "audited_balance_sheet" in doc_types_present):
        missing_profile_docs.append("CA Turnover Certificate / Audited Balance Sheet")
    if not (projects or "work_experience" in doc_cats_present):
        missing_profile_docs.append("Work Orders / Completion Certificates (Experience)")
    if not (solvency_inr > 0 or net_worth > 0 or "solvency_cert" in doc_types_present or "net_worth_cert" in doc_types_present):
        missing_profile_docs.append("Bank Solvency / Net Worth Certificate")

    completeness_parts = [
        20 if (gstin and pan) or ({"gst_cert", "pan_card"} & doc_types_present) else 0,
        30 if (avg_turnover > 0 or max_turnover_a > 0) else 0,
        25 if (len(projects) > 0 or "work_experience" in doc_cats_present) else 0,
        15 if (solvency_inr > 0 or net_worth > 0) else 0,
        10 if (len(certs) > 0 or "certifications_licenses" in doc_cats_present) else 0,
    ]
    profile_completeness_pct = min(100, sum(completeness_parts))

    est_val_inr = normalize_tender_value_to_inr(float(tender.estimated_value_inr)) if tender.estimated_value_inr else 0.0
    n_years = float(tender.contract_period_years or 1.0)
    eval_year = tender.closing_at.year if tender.closing_at else 2026

    # Statutory math checks
    bid_cap_res = calculate_bid_capacity(
        max_annual_turnover_inr=max_turnover_a,
        contract_period_years=n_years,
        k_multiplier=2.0,
        ongoing_commitments_inr=ongoing_b,
        tender_estimated_value_inr=est_val_inr or 1.0,
        evaluation_year=eval_year,
    ) if max_turnover_a > 0 else None

    sw_res = check_similar_work(projects, est_val_inr, evaluation_year=eval_year) if (est_val_inr > 0 and projects) else None

    math_checks = {
        "estimated_value_inr": est_val_inr,
        "avg_turnover_inr": avg_turnover,
        "max_turnover_a_inr": max_turnover_a,
        "net_worth_inr": net_worth,
        "solvency_inr": solvency_inr,
        "available_bid_capacity_inr": bid_cap_res.bid_capacity_inr if bid_cap_res else 0.0,
        "bid_capacity_passes": (bid_cap_res.passes if bid_cap_res and est_val_inr > 0 else None),
        "similar_work_rule": sw_res.rule_triggered if sw_res else ("NO_PROJECTS" if not projects else "NO_VALUE"),
        "similar_work_passes": sw_res.passes if sw_res else None,
        "similar_work_best_inr": sw_res.company_value_inr if sw_res else 0.0,
        "is_msme": is_msme,
        "has_gstin": bool(gstin or "gst_cert" in doc_types_present),
        "has_pan": bool(pan or "pan_card" in doc_types_present),
    }

    return {
        "projects": projects,
        "certs": certs,
        "turnovers": turnovers,
        "avg_turnover": avg_turnover,
        "max_turnover_a": max_turnover_a,
        "ongoing_b": ongoing_b,
        "net_worth": net_worth,
        "solvency_inr": solvency_inr,
        "is_msme": is_msme,
        "is_startup": is_startup,
        "gstin": gstin,
        "pan": pan,
        "profile_completeness_pct": profile_completeness_pct,
        "missing_profile_docs": missing_profile_docs,
        "analyzed_company_docs": analyzed_docs,
        "math_checks": math_checks,
        "bid_cap_res": bid_cap_res,
        "sw_res": sw_res,
        "est_val_inr": est_val_inr,
    }


def _determine_overall_verdict(
    profile_pct: int,
    readiness_score: int,
    disq_reasons: list[str],
    missing_profile_docs: list[str],
    has_turnover_and_exp: bool,
) -> tuple[str, bool]:
    """
    Determine canonical verdict & whether Credit Guard should block Bid Documentation spending.
    Returns (verdict, credit_guard_active)
    """
    if len(disq_reasons) > 0 and has_turnover_and_exp:
        return "NOT_ELIGIBLE", True
    if profile_pct < 45 or (not has_turnover_and_exp and len(missing_profile_docs) >= 2):
        return "PROFILE_INCOMPLETE", False
    if len(disq_reasons) > 0:
        return "NOT_ELIGIBLE", True
    if readiness_score >= 75:
        return "ELIGIBLE", False
    return "CONDITIONALLY_ELIGIBLE", False


@router.get("/{tender_id}", response_model=ComplianceMatrixResponse)
async def get_compliance_matrix(
    tender_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Fetch the full 10-state compliance matrix plus profile-backed eligibility verdict."""
    tender_res = await db.execute(
        select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id)
    )
    tender = tender_res.scalar_one_or_none()
    if not tender:
        raise HTTPException(status_code=404, detail="Tender not found")

    facts_res = await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == user.tenant_id))
    facts = facts_res.scalars().all()
    docs_res = await db.execute(select(CompanyDocument).where(CompanyDocument.tenant_id == user.tenant_id))
    company_docs = docs_res.scalars().all()
    prof = _compute_company_eligibility_profile(facts, company_docs, tender)

    # Fetch results joined with requirements
    res = await db.execute(
        select(ComplianceResult, TenderRequirement)
        .join(TenderRequirement, ComplianceResult.requirement_id == TenderRequirement.id)
        .where(
            ComplianceResult.tender_id == tender_id,
            ComplianceResult.tenant_id == user.tenant_id,
            TenderRequirement.is_superseded == False,  # noqa
        )
    )
    rows = res.all()

    items = []
    blockers = []
    disq_reasons: list[str] = []
    compliant_count = 0
    non_compliant_count = 0
    missing_count = 0

    for comp, req in rows:
        draft = comp.pre_bid_query_draft
        if isinstance(draft, str) and draft.strip().startswith("{"):
            try:
                draft = json.loads(draft)
            except Exception:
                pass
        item = ComplianceResultRead(
            id=comp.id,
            tender_id=comp.tender_id,
            requirement_id=comp.requirement_id,
            status=comp.status,  # type: ignore
            company_value_display=comp.company_value_display,
            deterministic_pass=comp.deterministic_pass,
            rationale=comp.rationale,
            pre_bid_query_draft=draft,
            requirement=req,
        )
        items.append(item)

        if comp.status in ("COMPLIANT", "EXEMPTION_AVAILABLE"):
            compliant_count += 1
        elif comp.status == "NON_COMPLIANT":
            non_compliant_count += 1
            if req.is_mandatory:
                blockers.append(item)
                disq_reasons.append(f"{req.title}: {comp.rationale or 'Does not meet mandatory threshold'}")
        elif comp.status in ("MISSING", "UNVERIFIED"):
            missing_count += 1

    # Also add deterministic capacity / similar-work failures if company metrics exist
    mc = prof["math_checks"]
    if mc.get("estimated_value_inr", 0) > 0:
        if mc.get("bid_capacity_passes") is False:
            disq_reasons.append(
                f"Bid Capacity Shortfall: Assessed ₹{mc['available_bid_capacity_inr'] / 1e7:.2f} Cr < Tender Value ₹{mc['estimated_value_inr'] / 1e7:.2f} Cr"
            )
        if mc.get("similar_work_passes") is False and prof["projects"]:
            disq_reasons.append(
                f"Similar Work Experience Shortfall: Best project ₹{mc['similar_work_best_inr'] / 1e7:.2f} Cr does not satisfy CPWD 1x80/2x50/3x40 criteria"
            )

    has_turnover_and_exp = bool(prof["avg_turnover"] > 0 or prof["max_turnover_a"] > 0) and bool(prof["projects"] or "work_experience" in {d.category for d in company_docs})
    verdict, guard_active = _determine_overall_verdict(
        profile_pct=prof["profile_completeness_pct"],
        readiness_score=tender.readiness_score,
        disq_reasons=disq_reasons,
        missing_profile_docs=prof["missing_profile_docs"],
        has_turnover_and_exp=has_turnover_and_exp,
    )

    return ComplianceMatrixResponse(
        tender_id=tender_id,
        readiness_score=tender.readiness_score,
        total_requirements=len(items),
        compliant_count=compliant_count,
        non_compliant_count=non_compliant_count,
        missing_count=missing_count,
        disqualification_blockers=blockers,
        items=items,
        eligibility_verdict=verdict,
        profile_completeness_pct=prof["profile_completeness_pct"],
        disqualification_reasons=disq_reasons,
        missing_profile_docs=prof["missing_profile_docs"],
        analyzed_company_docs=prof["analyzed_company_docs"],
        math_checks=mc,
        credit_guard_active=guard_active,
    )


def _req_threshold_inr(req: TenderRequirement) -> float:
    """Convert TenderRequirement numeric_value + unit cleanly to Rupees (INR)."""
    val = float(req.numeric_value or 0.0)
    unit = (req.unit or "").lower()
    if val <= 0:
        return 0.0
    if "cr" in unit:
        return val * 1_00_00_000.0
    if "lac" in unit or "lakh" in unit:
        return val * 1_00_000.0
    if val < 50_000 and ("financial" in (req.category or "").lower() or "experience" in (req.category or "").lower()):
        return val * 1_00_00_000.0
    return val


async def evaluate_compliance_for_tenant(
    db: AsyncSession,
    tender_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> dict[str, Any]:
    """
    Core deterministic eligibility evaluator comparing all tender requirements and
    statutory criteria against the tenant's completed Company Profile & analyzed documents.
    Used both by POST /api/compliance/{tender_id}/check and automatically after ingestion.
    """
    tender_res = await db.execute(
        select(Tender).where(Tender.id == tender_id, Tender.tenant_id == tenant_id)
    )
    tender = tender_res.scalar_one_or_none()
    if not tender:
        raise HTTPException(status_code=404, detail="Tender not found")

    reqs_res = await db.execute(
        select(TenderRequirement).where(
            TenderRequirement.tender_id == tender_id,
            TenderRequirement.tenant_id == tenant_id,
            TenderRequirement.is_superseded == False,  # noqa
        )
    )
    requirements = reqs_res.scalars().all()

    facts_res = await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == tenant_id))
    facts = facts_res.scalars().all()
    docs_res = await db.execute(select(CompanyDocument).where(CompanyDocument.tenant_id == tenant_id))
    company_docs = docs_res.scalars().all()

    prof = _compute_company_eligibility_profile(facts, company_docs, tender)
    projects = prof["projects"]
    certs = prof["certs"]
    avg_turnover = prof["avg_turnover"]
    max_turnover_a = prof["max_turnover_a"]
    net_worth = prof["net_worth"]
    solvency_inr = prof["solvency_inr"]
    is_msme = prof["is_msme"]
    is_startup = prof["is_startup"]
    est_val_inr = prof["est_val_inr"]

    evaluated_count = 0
    compliant_count = 0
    disq_reasons: list[str] = []

    for req in requirements:
        cat = (req.category or "").lower()
        title_lower = (req.title or "").lower()
        status_val = "UNVERIFIED"
        comp_display = None
        pass_det = None
        rationale = ""
        draft_query = None

        if "similar" in title_lower or "experience" in title_lower or cat == "experience":
            eval_base = est_val_inr or _req_threshold_inr(req) or 10_00_00_000.0
            if not projects:
                status_val = "MISSING"
                pass_det = False
                comp_display = "No Completed Works Uploaded"
                rationale = "Upload Work Orders & Completion Certificates in Company Profile to verify CPWD 3/2/1 experience."
            else:
                sw_res = check_similar_work(projects, eval_base, evaluation_year=tender.closing_at.year if tender.closing_at else 2026)
                pass_det = sw_res.passes
                status_val = "COMPLIANT" if sw_res.passes else "NON_COMPLIANT"
                comp_display = f"Best: ₹{sw_res.company_value_inr / 1e7:.2f} Cr"
                rationale = f"Evaluated under rule {sw_res.rule_triggered}. Required ₹{sw_res.threshold_inr / 1e7:.2f} Cr."
                if not sw_res.passes:
                    disq_reasons.append(f"Similar Work Experience: Best project ₹{sw_res.company_value_inr / 1e7:.2f} Cr < Required ₹{sw_res.threshold_inr / 1e7:.2f} Cr")
                    draft_query = {
                        "clause_ref": req.clause_ref or "Similar Work Clause",
                        "existing_provision": req.exact_snippet or req.title,
                        "requested_relaxation": "Request relaxation of single work value or allow JV/consortium experience aggregation.",
                        "justification": "Company has executed substantial works and meets overall financial solvency.",
                    }

        elif "turnover" in title_lower:
            req_val = _req_threshold_inr(req) or (est_val_inr * 0.40 if est_val_inr else 0.0)
            if avg_turnover <= 0:
                status_val = "MISSING"
                pass_det = False
                comp_display = "Turnover Not Set"
                rationale = "Upload CA Turnover Certificate / Audited Balance Sheets in Company Profile."
            else:
                comp_display = f"Avg: ₹{avg_turnover / 1e7:.2f} Cr"
                if req_val > 0:
                    pass_det = avg_turnover >= req_val
                    status_val = "COMPLIANT" if pass_det else "NON_COMPLIANT"
                    rationale = f"Average turnover ₹{avg_turnover / 1e7:.2f} Cr vs required ₹{req_val / 1e7:.2f} Cr."
                    if not pass_det:
                        disq_reasons.append(f"Turnover Shortfall: Company Avg ₹{avg_turnover / 1e7:.2f} Cr < Required ₹{req_val / 1e7:.2f} Cr")
                else:
                    status_val = "COMPLIANT"
                    pass_det = True
                    rationale = f"Verified company turnover: ₹{avg_turnover / 1e7:.2f} Cr."

        elif "net worth" in title_lower or "networth" in title_lower:
            req_nw = _req_threshold_inr(req)
            if net_worth <= 0:
                status_val = "MISSING"
                comp_display = "Net Worth Not Configured"
                rationale = "Upload CA Net Worth Certificate in Company Profile."
            else:
                comp_display = f"₹{net_worth / 1e7:.2f} Cr"
                pass_det = (net_worth >= req_nw) if req_nw > 0 else True
                status_val = "COMPLIANT" if pass_det else "NON_COMPLIANT"
                rationale = f"Company Net Worth ₹{net_worth / 1e7:.2f} Cr vs required ₹{req_nw / 1e7:.2f} Cr." if req_nw > 0 else "Positive Net Worth verified."
                if not pass_det:
                    disq_reasons.append(f"Net Worth Shortfall: ₹{net_worth / 1e7:.2f} Cr < Required ₹{req_nw / 1e7:.2f} Cr")

        elif "solvency" in title_lower:
            req_sol = _req_threshold_inr(req)
            if solvency_inr <= 0:
                status_val = "MISSING"
                comp_display = "Solvency Not Uploaded"
                rationale = "Upload Bank Solvency Certificate in Company Profile."
            else:
                comp_display = f"₹{solvency_inr / 1e7:.2f} Cr"
                pass_det = (solvency_inr >= req_sol) if req_sol > 0 else True
                status_val = "COMPLIANT" if pass_det else "NON_COMPLIANT"
                rationale = f"Bank Solvency ₹{solvency_inr / 1e7:.2f} Cr vs required ₹{req_sol / 1e7:.2f} Cr." if req_sol > 0 else "Bank Solvency verified."
                if not pass_det:
                    disq_reasons.append(f"Bank Solvency Shortfall: ₹{solvency_inr / 1e7:.2f} Cr < Required ₹{req_sol / 1e7:.2f} Cr")

        elif "bid capacity" in title_lower or "2an" in title_lower:
            bid_cap = prof["bid_cap_res"]
            if not bid_cap:
                status_val = "MISSING"
                comp_display = "Max Turnover (A) Not Set"
                rationale = "Set Max Annual Turnover A & Commitments B in Company Profile."
            else:
                comp_display = f"₹{bid_cap.bid_capacity_inr / 1e7:.2f} Cr"
                pass_det = bid_cap.passes
                status_val = "COMPLIANT" if pass_det else "NON_COMPLIANT"
                rationale = f"Assessed Capacity (2AN - B) = ₹{bid_cap.bid_capacity_inr / 1e7:.2f} Cr vs Est. Cost ₹{est_val_inr / 1e7:.2f} Cr."
                if not pass_det:
                    disq_reasons.append(f"Bid Capacity Shortfall: ₹{bid_cap.bid_capacity_inr / 1e7:.2f} Cr < ₹{est_val_inr / 1e7:.2f} Cr")

        elif "emd" in title_lower or "earnest money" in title_lower:
            tender_cat = ((tender.summary_jsonb or {}).get("tender_category") or "works").lower()
            ex_res = check_msme_exemption(tender_cat, is_msme, is_startup, float(req.numeric_value or tender.emd_inr or 0))
            if ex_res["emd_exempt"]:
                status_val = "EXEMPTION_AVAILABLE"
                comp_display = "MSME Exemption Eligible"
                rationale = "; ".join(ex_res["relaxations"])
                pass_det = True
            else:
                status_val = "COMPLIANT"
                emd_amt = float(req.numeric_value or tender.emd_inr or 0)
                comp_display = f"EMD: ₹{emd_amt / 1e5:.2f} L" if emd_amt else "EMD via BG/FDR"
                rationale = "EMD to be deposited via BG/FDR per tender provisions."
                pass_det = True

        elif "gst" in title_lower or "pan" in title_lower:
            has_both = prof["math_checks"]["has_gstin"] and prof["math_checks"]["has_pan"]
            status_val = "COMPLIANT" if has_both else "MISSING"
            comp_display = f"GSTIN: {prof['gstin'] or 'Missing'} | PAN: {prof['pan'] or 'Missing'}"
            pass_det = has_both
            rationale = "Verified statutory tax registrations." if has_both else "Upload PAN & GST Registration Certificate in Company Profile."

        elif "certificate" in cat or any(k in title_lower for k in ("iso", "license", "registration", "epf", "esic")):
            closing_dt = tender.closing_at or datetime.now()
            matching_cert = next(
                (c for c in certs if any(tok in c["name"].lower() or c["name"].lower() in title_lower for tok in title_lower.split() if len(tok) > 2)),
                None,
            )
            doc_match = any(d.category in ("certifications", "certifications_licenses") for d in company_docs)
            if matching_cert:
                cert_res = check_all_certificates([matching_cert], closing_dt)
                if cert_res and cert_res[0].is_valid:
                    status_val = "COMPLIANT"
                    comp_display = f"Valid (expires {cert_res[0].expiry_date.strftime('%d-%b-%Y')})"
                    pass_det = True
                    rationale = f"Certificate valid past tender closing date ({closing_dt.strftime('%d-%b-%Y')})."
                else:
                    status_val = "NON_COMPLIANT"
                    comp_display = "Expired before closing"
                    pass_det = False
                    rationale = f"Certificate expires before closing date ({closing_dt.strftime('%d-%b-%Y')})."
                    if req.is_mandatory:
                        disq_reasons.append(f"Expired Mandatory Certificate: {req.title}")
            elif doc_match:
                status_val = "COMPLIANT"
                comp_display = "Uploaded in Profile"
                pass_det = True
                rationale = "Supporting certification document present in Company Profile."
            else:
                status_val = "MISSING"
                comp_display = "Certificate Not Uploaded"
                rationale = "Upload matching certificate or license in Company Profile."

        # Upsert compliance result
        existing_res = await db.execute(
            select(ComplianceResult).where(
                ComplianceResult.tender_id == tender_id,
                ComplianceResult.requirement_id == req.id,
            )
        )
        comp_record = existing_res.scalar_one_or_none()
        draft_str = json.dumps(draft_query) if isinstance(draft_query, dict) else draft_query
        if comp_record:
            comp_record.status = status_val
            comp_record.company_value_display = comp_display
            comp_record.deterministic_pass = pass_det
            comp_record.rationale = rationale
            comp_record.pre_bid_query_draft = draft_str
        else:
            db.add(ComplianceResult(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                tender_id=tender_id,
                requirement_id=req.id,
                status=status_val,
                company_value_display=comp_display,
                deterministic_pass=pass_det,
                rationale=rationale,
                pre_bid_query_draft=draft_str,
            ))

        evaluated_count += 1
        if status_val in ("COMPLIANT", "EXEMPTION_AVAILABLE"):
            compliant_count += 1

    # Also apply quantitative baseline checks if tender has estimated value even when 0 parsed requirements exist
    mc = prof["math_checks"]
    if est_val_inr > 0:
        if mc.get("bid_capacity_passes") is False and not any("Bid Capacity" in d for d in disq_reasons):
            disq_reasons.append(f"Bid Capacity Shortfall: Assessed ₹{mc['available_bid_capacity_inr'] / 1e7:.2f} Cr < Est. Value ₹{est_val_inr / 1e7:.2f} Cr")
        if mc.get("similar_work_passes") is False and projects and not any("Similar Work" in d for d in disq_reasons):
            disq_reasons.append(f"Similar Work Experience Shortfall: Best ₹{mc['similar_work_best_inr'] / 1e7:.2f} Cr does not satisfy CPWD 1x80/2x50/3x40 rule")

    # Compute readiness score cleanly from requirements + profile match
    if evaluated_count > 0:
        new_readiness = int((compliant_count / evaluated_count) * 100)
    else:
        # Score from quantitative profile match when requirement rows aren't parsed individually
        parts_ok = 0
        parts_total = 4
        if mc["has_gstin"] and mc["has_pan"]:
            parts_ok += 1
        if avg_turnover > 0 and (est_val_inr == 0 or avg_turnover >= est_val_inr * 0.40):
            parts_ok += 1
        if mc.get("bid_capacity_passes") is True or (est_val_inr == 0 and max_turnover_a > 0):
            parts_ok += 1
        if mc.get("similar_work_passes") is True or (est_val_inr == 0 and len(projects) > 0):
            parts_ok += 1
        new_readiness = int((parts_ok / parts_total) * 100) if prof["profile_completeness_pct"] > 0 else 0

    has_turnover_and_exp = bool(avg_turnover > 0 or max_turnover_a > 0) and bool(projects or "work_experience" in {d.category for d in company_docs})
    verdict, guard_active = _determine_overall_verdict(
        profile_pct=prof["profile_completeness_pct"],
        readiness_score=new_readiness,
        disq_reasons=disq_reasons,
        missing_profile_docs=prof["missing_profile_docs"],
        has_turnover_and_exp=has_turnover_and_exp,
    )

    tender.readiness_score = new_readiness
    existing_sum = dict(tender.summary_jsonb or {})
    existing_sum["eligibility_verdict"] = verdict
    existing_sum["credit_guard_active"] = guard_active
    existing_sum["disqualification_reasons"] = disq_reasons
    existing_sum["profile_completeness_pct"] = prof["profile_completeness_pct"]
    tender.summary_jsonb = existing_sum

    await db.commit()

    overall_status = "COMPLIANT" if verdict == "ELIGIBLE" else (
        "PARTIALLY_COMPLIANT" if verdict in ("CONDITIONALLY_ELIGIBLE", "PROFILE_INCOMPLETE") else "NON_COMPLIANT"
    )

    return {
        "tender_id": str(tender_id),
        "evaluated_requirements": evaluated_count,
        "compliant_count": compliant_count,
        "overall_status": overall_status,
        "eligibility_verdict": verdict,
        "credit_guard_active": guard_active,
        "disqualification_reasons": disq_reasons,
        "missing_profile_docs": prof["missing_profile_docs"],
        "analyzed_company_docs": prof["analyzed_company_docs"],
        "profile_completeness_pct": prof["profile_completeness_pct"],
        "math_checks": mc,
        "readiness_score": new_readiness,
        "message": f"Eligibility evaluated ({verdict}). Readiness score: {new_readiness}%.",
    }


@router.post("/{tender_id}/check")
async def run_compliance_check(
    tender_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """
    Deterministically evaluate ALL tender requirements and statutory criteria against
    the tenant's completed Company Profile & AI-analyzed Company Documents.
    Returns exact eligibility verdict + credit-guard status to prevent wasting credits on ineligible bids.
    """
    return await evaluate_compliance_for_tenant(db=db, tender_id=tender_id, tenant_id=user.tenant_id)


@router.get("/{tender_id}/pre-bid-queries")
async def get_pre_bid_queries(
    tender_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """
    Auto-generate a formal Pre-Bid Clarification Request Table
    (Clause | Existing Provision | Requested Relaxation | Justification)
    for all NON_COMPLIANT or restrictive clauses.
    """
    res = await db.execute(
        select(ComplianceResult, TenderRequirement)
        .join(TenderRequirement, ComplianceResult.requirement_id == TenderRequirement.id)
        .where(
            ComplianceResult.tender_id == tender_id,
            ComplianceResult.tenant_id == user.tenant_id,
            ComplianceResult.status.in_(["NON_COMPLIANT", "NEEDS_REVIEW", "CONFLICTING"]),
        )
    )
    rows = res.all()

    queries = []
    for comp, req in rows:
        if comp.pre_bid_query_draft:
            queries.append(comp.pre_bid_query_draft)
        else:
            queries.append({
                "clause_ref": req.clause_ref or "Clause Reference",
                "existing_provision": req.exact_snippet or req.title,
                "requested_relaxation": "Request clarification / relaxation to allow broader competitive participation.",
                "justification": comp.rationale or "To ensure level playing field and competitive bidding in public interest.",
            })

    return {
        "tender_id": str(tender_id),
        "total_queries": len(queries),
        "queries": queries,
    }
