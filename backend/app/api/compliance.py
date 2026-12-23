"""
BidKaro — Compliance & Pre-Bid Query Router
GET  /api/compliance/{tender_id}                  — Get compliance matrix & blockers
POST /api/compliance/{tender_id}/check            — Evaluate company facts vs requirements
GET  /api/compliance/{tender_id}/pre-bid-queries — Export pre-bid clarification requests
"""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models import CompanyDocument, CompanyFact, ComplianceResult, Tender, TenderRequirement
from app.schemas.schemas import ComplianceMatrixResponse, ComplianceResultRead, PreBidQueryDraft
from app.services import credits as credits_svc
from app.services.compliance_rules import (
    WorkRecord,
    company_msme_category,
    emd_exemption_outcome,
    evaluate_similar_work,
    route_requirement,
    similar_work_spec_from_requirement,
    tender_procurement_kind,
)
from app.services.ingestion import normalize_tender_value_to_inr
from app.services.procurement_math import (
    Project,
    calculate_bid_capacity,
    check_all_certificates,
    check_similar_work,
)

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/compliance", tags=["compliance"])


_UNCONFIRMED_STATUSES = ("unverified", "rejected")


def _fact_metrics(facts: list[CompanyFact]) -> dict[str, Any]:
    """Company numbers from facts. A project without a completion year stays undated (never assumed)."""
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
            year = (f.json_payload or {}).get("completion_year")
            projects.append(Project(name=f.fact_key, value_inr=float(f.numeric_value),
                                    completion_year=int(year) if year else None))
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
    return {"projects": projects, "certs": certs, "turnovers": turnovers, "is_msme": is_msme,
            "is_startup": is_startup, "gstin": gstin, "pan": pan, "max_turnover_a": max_turnover_a,
            "ongoing_b": ongoing_b, "net_worth": net_worth, "solvency_inr": solvency_inr,
            "avg_turnover": avg_turnover}


def _unconfirmed_routes(m: dict[str, Any]) -> set[str]:
    """Requirement routes for which only unconfirmed (auto-filled) facts carry a value."""
    routes = set()
    if m["avg_turnover"] > 0:
        routes.add("turnover")
    if m["max_turnover_a"] > 0:
        routes.add("bid_capacity")
    if m["net_worth"] > 0:
        routes.add("net_worth")
    if m["solvency_inr"] > 0:
        routes.add("solvency")
    if m["projects"]:
        routes.add("similar_work")
    if m["gstin"] or m["pan"]:
        routes.add("registration")
    if m["certs"]:
        routes.update(("certificate", "registration"))
    if m["is_msme"]:
        routes.add("emd")
    return routes


def _compute_company_eligibility_profile(
    facts: list[CompanyFact],
    company_docs: list[CompanyDocument],
    tender: Tender,
) -> dict[str, Any]:
    """Compute quantitative company metrics, uploaded doc inventory, and baseline eligibility.
    Unconfirmed (unverified / rejected) facts are not used as proof; they are listed under "unconfirmed"."""
    def _is_unconfirmed(f) -> bool:
        return (getattr(f, "verification_status", None) or "verified") in _UNCONFIRMED_STATUSES

    confirmed = [f for f in facts if not _is_unconfirmed(f)]
    unconfirmed = [f for f in facts if _is_unconfirmed(f)]
    m = _fact_metrics(confirmed)
    projects, certs, turnovers = m["projects"], m["certs"], m["turnovers"]
    gstin, pan, is_startup = m["gstin"], m["pan"], m["is_startup"]
    max_turnover_a, ongoing_b, avg_turnover = m["max_turnover_a"], m["ongoing_b"], m["avg_turnover"]
    net_worth, solvency_inr = m["net_worth"], m["solvency_inr"]
    msme_category = company_msme_category(facts)
    is_msme = msme_category in ("micro", "small")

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

    # Authority-default baseline (assumed): shown in math_checks only, never a disqualifier by itself.
    sw_res = check_similar_work(projects, est_val_inr, evaluation_year=eval_year, authority=tender.authority,
                                bid_opening=tender.closing_at.date() if tender.closing_at else None
                                ) if (est_val_inr > 0 and projects) else None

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
        "msme_category": msme_category,
        "procurement_kind": tender_procurement_kind(tender),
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
        "msme_category": msme_category,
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
        "facts": facts,
        "company_docs": company_docs,
        "unconfirmed": _unconfirmed_routes(_fact_metrics(unconfirmed)),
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
    # Paywall: 402 stage_locked until "eligibility" is paid for this tender (404 if not the tenant's).
    await credits_svc.require_stage(db, user.tenant_id, tender_id, "eligibility")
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
            evidence=comp.matched_fact_ids_jsonb,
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


_NON_MONEY_UNITS = ("percent", "%", "count", "nos", "number", "year", "month", "day")


def _req_threshold_inr(req: TenderRequirement) -> float:
    """A requirement's monetary threshold. numeric_value is already in rupees: `unit` never rescales it."""
    val = float(req.numeric_value or 0.0)
    unit = (req.unit or "").lower()
    if val <= 0 or any(u in unit for u in _NON_MONEY_UNITS):
        return 0.0
    return val


@dataclass
class RowResult:
    status: str = "UNVERIFIED"
    display: str | None = None
    passed: bool | None = None
    rationale: str = ""
    draft: dict | None = None
    # What in the company profile satisfied this requirement ([{kind, label}]); kept only when it is met.
    evidence: list[dict] = field(default_factory=list)
    # Disqualification reason (only for a mandatory, failed requirement)
    disqualifier: str | None = None


_CERT_STOPWORDS = {"certificate", "certificates", "certification", "valid", "registration", "registered", "copy",
                   "the", "and", "with", "from", "issued", "for", "bidder", "must", "should", "have", "any", "all",
                   "company", "firm", "license", "licence", "self", "attested", "submit", "submitted"}
_TAX_ID_RE = re.compile(r"\bgst(?:in)?\b|\bpan\b", re.I)


def _cr(v: float) -> str:
    return f"₹{v / 1e7:.2f} Cr"


def _matching_cert(certs: list[dict], title: str) -> dict | None:
    tokens = {t for t in re.findall(r"[a-z0-9]+", title.lower()) if len(t) > 2 and t not in _CERT_STOPWORDS}
    for c in certs:
        name_tokens = set(re.findall(r"[a-z0-9]+", c["name"].lower()))
        if tokens & name_tokens:
            return c
    return None


def _threshold_row(have: float, need: float, label: str, missing_text: str, evidence_label: str) -> RowResult:
    """Company value vs the NIT's rupee threshold. No threshold in the NIT -> NEEDS_REVIEW (never invented)."""
    if have <= 0:
        return RowResult("MISSING", f"{label} Not Set", False, missing_text)
    row = RowResult(display=_cr(have), evidence=[{"kind": "finance", "label": evidence_label}])
    if need <= 0:
        row.status, row.rationale = "NEEDS_REVIEW", (
            f"The NIT's {label.lower()} threshold was not found in the extracted clause; check it against "
            f"your {_cr(have)}.")
        return row
    row.passed = have >= need
    row.status = "COMPLIANT" if row.passed else "NON_COMPLIANT"
    row.rationale = f"{label} {_cr(have)} vs required {_cr(need)}."
    if not row.passed:
        row.disqualifier = f"{label} Shortfall: {_cr(have)} < Required {_cr(need)}"
    return row


def evaluate_requirement(req: Any, prof: dict[str, Any], tender: Any, *, requirements: list[Any]) -> RowResult:
    """One requirement's deterministic verdict. Routed by category (compliance_rules.route_requirement)."""
    route = route_requirement(req)
    title = req.title or ""
    est_val_inr = prof["est_val_inr"]
    row = RowResult()

    if route == "similar_work":
        projects = prof["projects"]
        spec = similar_work_spec_from_requirement(req, estimated_inr=est_val_inr, authority=tender.authority)
        if not projects:
            row = RowResult("MISSING", "No Completed Works Uploaded", False,
                            "Upload Work Orders & Completion Certificates in Company Profile to check similar work.")
        elif spec is None:
            row = RowResult("NEEDS_REVIEW", rationale="The similar-work threshold was not found in the NIT and the "
                                                      "estimated cost is unknown; check the clause.")
        else:
            works = [WorkRecord(value_inr=int(p.value_inr), name=p.name,
                                completed_on=date(int(p.completion_year), 3, 31) if p.completion_year else None)
                     for p in projects]
            opening = tender.closing_at.date() if tender.closing_at else date.today()
            out = evaluate_similar_work(works, spec, opening)
            rule = " / ".join(o.label for o in spec.options)
            basis = (f"Assumed {'CPWD' if any(o.pct == 60 for o in spec.options) else 'DoE Works Manual 2025'} "
                     "default (the NIT states no threshold). " if spec.assumed else "Threshold from the NIT. ")
            esc = f"{spec.escalation_pct:g}% {spec.escalation_kind} escalation per year, {spec.window_years}-year window."
            row.display = f"Best: {_cr(out.best_escalated_inr)}" if out.escalated else "No dated work in window"
            row.rationale = f"{basis}Rule {rule}; {esc} {out.reason}"
            if out.outcome == "meets":
                row.status, row.passed = "COMPLIANT", True
                row.evidence = [{"kind": "work", "label": f"Completed work: {w.name} ({_cr(w.value_inr)}, "
                                                          f"{w.completed_on:%Y})"} for w in out.matched]
            elif out.outcome == "needs_review":
                row.status = "NEEDS_REVIEW"
            else:
                row.status, row.passed = "NON_COMPLIANT", False
                row.disqualifier = (f"Similar Work Experience: best {_cr(out.best_escalated_inr)} does not meet "
                                    f"{rule}{' (assumed default)' if spec.assumed else ''}")
                row.draft = {
                    "clause_ref": req.clause_ref or "Similar Work Clause",
                    "existing_provision": req.exact_snippet or title,
                    "requested_relaxation": "Request relaxation of single work value or allow JV/consortium experience aggregation.",
                    "justification": "Company has executed substantial works and meets overall financial solvency.",
                }

    elif route == "turnover":
        avg = prof["avg_turnover"]
        row = _threshold_row(avg, _req_threshold_inr(req), "Average Turnover",
                             "Upload CA Turnover Certificate / Audited Balance Sheets in Company Profile.",
                             f"Turnover in Company › Finances (average {_cr(avg)})")
    elif route == "net_worth":
        row = _threshold_row(prof["net_worth"], _req_threshold_inr(req), "Net Worth",
                             "Upload CA Net Worth Certificate in Company Profile.",
                             f"Net worth in Company › Finances ({_cr(prof['net_worth'])})")
    elif route == "solvency":
        row = _threshold_row(prof["solvency_inr"], _req_threshold_inr(req), "Bank Solvency",
                             "Upload Bank Solvency Certificate in Company Profile.",
                             f"Bank solvency in Company › Finances ({_cr(prof['solvency_inr'])})")

    elif route == "bid_capacity":
        bid_cap = prof["bid_cap_res"]
        if not bid_cap:
            row = RowResult("MISSING", "Max Turnover (A) Not Set", None,
                            "Set Max Annual Turnover A & Commitments B in Company Profile.")
        elif est_val_inr <= 0:
            row = RowResult("NEEDS_REVIEW", _cr(bid_cap.bid_capacity_inr), None,
                            "The estimated cost was not found, so bid capacity cannot be compared.")
        else:
            row = RowResult(display=_cr(bid_cap.bid_capacity_inr), passed=bid_cap.passes,
                            evidence=[{"kind": "finance", "label": "Highest yearly turnover (A) and current commitments (B) in Company › Finances"}])
            row.status = "COMPLIANT" if bid_cap.passes else "NON_COMPLIANT"
            row.rationale = f"Assessed Capacity (2AN - B) = {_cr(bid_cap.bid_capacity_inr)} vs Est. Cost {_cr(est_val_inr)}."
            if not bid_cap.passes:
                row.disqualifier = f"Bid Capacity Shortfall: {_cr(bid_cap.bid_capacity_inr)} < {_cr(est_val_inr)}"

    elif route == "emd":
        outcome = emd_exemption_outcome(tender, prof["facts"], requirements)
        kind = tender_procurement_kind(tender)
        startup_exempt = prof["is_startup"] and kind in ("goods", "services")
        emd_amt = float(req.numeric_value or tender.emd_inr or 0)
        if outcome == "exempt" or startup_exempt:
            row = RowResult("EXEMPTION_AVAILABLE", "MSE Exemption Eligible" if outcome == "exempt" else
                            "Startup Exemption Eligible", True,
                            "EMD exemption for micro / small enterprises (Udyam registration required)."
                            if outcome == "exempt" else "EMD waived for DPIIT-recognised Startups (Goods/Services).",
                            evidence=[{"kind": "registration", "label": "MSME / Udyam registration in your profile"
                                       if outcome == "exempt" else "Startup (DPIIT) recognition in your profile"}])
        elif outcome == "not_stated":
            row = RowResult("NEEDS_REVIEW", "Deposit EMD unless the NIT exempts MSEs", None,
                            "This is a works tender and the NIT does not say micro / small enterprises are exempt from "
                            "EMD. Plan to deposit the EMD, or ask in the pre-bid meeting.",
                            draft={"clause_ref": req.clause_ref or "EMD Clause",
                                   "existing_provision": req.exact_snippet or title,
                                   "requested_relaxation": "Please confirm whether Micro and Small Enterprises "
                                                           "registered under Udyam are exempt from EMD.",
                                   "justification": "Public Procurement Policy for MSEs Order, 2012."})
        elif outcome == "unknown":
            row = RowResult("NEEDS_REVIEW", "Confirm Udyam category", None,
                            "Your Udyam registration does not show whether you are micro, small or medium. Only "
                            "micro and small enterprises get the EMD exemption; add the category in Company Profile.")
        else:
            row = RowResult("COMPLIANT", f"EMD: ₹{emd_amt / 1e5:.2f} L" if emd_amt else "EMD via BG/FDR", True,
                            "EMD to be deposited via BG/FDR per tender provisions.")

    elif route == "registration" and _TAX_ID_RE.search(title):
        has_both = prof["math_checks"]["has_gstin"] and prof["math_checks"]["has_pan"]
        row = RowResult("COMPLIANT" if has_both else "MISSING",
                        f"GSTIN: {prof['gstin'] or 'Missing'} | PAN: {prof['pan'] or 'Missing'}", has_both,
                        "Verified statutory tax registrations." if has_both
                        else "Upload PAN & GST Registration Certificate in Company Profile.")
        if has_both:
            row.evidence = [{"kind": "registration", "label": f"GSTIN {prof['gstin']}"},
                            {"kind": "registration", "label": f"PAN {prof['pan']}"}]

    elif route in ("registration", "certificate"):
        closing_dt = tender.closing_at or datetime.now()
        matching_cert = _matching_cert(prof["certs"], title)
        cert_docs = [d for d in prof["company_docs"] if d.category in ("certifications", "certifications_licenses")]
        if matching_cert:
            cert_res = check_all_certificates([matching_cert], closing_dt)
            if cert_res and cert_res[0].is_valid:
                row = RowResult("COMPLIANT", f"Valid (expires {cert_res[0].expiry_date.strftime('%d-%b-%Y')})", True,
                                f"Certificate valid past tender closing date ({closing_dt.strftime('%d-%b-%Y')}).",
                                evidence=[{"kind": "certificate", "label": f"{matching_cert['name']}, valid till "
                                                                           f"{cert_res[0].expiry_date.strftime('%d-%b-%Y')}"}])
            else:
                row = RowResult("NON_COMPLIANT", "Expired before closing", False,
                                f"Certificate expires before closing date ({closing_dt.strftime('%d-%b-%Y')}).",
                                disqualifier=f"Expired Mandatory Certificate: {title}")
        elif cert_docs:
            row = RowResult("NEEDS_REVIEW", "Document uploaded, not matched", None,
                            f"Check that one of your uploaded certificates covers: {title}.")
        else:
            row = RowResult("MISSING", "Certificate Not Uploaded", None,
                            "Upload matching certificate, registration or license in Company Profile.")

    # Unconfirmed (AI-filled, unverified) company values are never proof: ask the user to confirm them.
    if row.status == "MISSING" and route in prof["unconfirmed"]:
        row = RowResult("NEEDS_REVIEW", "Confirm profile value", None,
                        "Your Company Profile has an unconfirmed (auto-filled) value for this. Confirm it in "
                        "Company Profile to use it.")
    # A requirement whose NIT quote was not found on its page is not a basis for a verdict.
    if getattr(req, "citation_status", None) == "unverified" and row.status in (
            "COMPLIANT", "NON_COMPLIANT", "EXEMPTION_AVAILABLE"):
        row.status, row.passed, row.disqualifier = "NEEDS_REVIEW", None, None
        row.rationale = ("The quoted NIT text for this requirement could not be found on its page; check the clause "
                         "before relying on this. " + row.rationale)
    if row.disqualifier and not req.is_mandatory:
        row.disqualifier = None
    return row


async def evaluate_compliance_for_tenant(
    db: AsyncSession,
    tender_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> dict[str, Any]:
    """
    Core deterministic eligibility evaluator comparing all tender requirements and
    statutory criteria against the tenant's completed Company Profile & analyzed documents.
    Runs only after the "eligibility" stage is paid: POST /api/compliance/{tender_id}/check, and the free
    re-run after a new document is ingested for a tender whose eligibility is already unlocked.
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
    avg_turnover = prof["avg_turnover"]
    max_turnover_a = prof["max_turnover_a"]
    est_val_inr = prof["est_val_inr"]

    evaluated_count = 0
    compliant_count = 0
    disq_reasons: list[str] = []

    for req in requirements:
        row = evaluate_requirement(req, prof, tender, requirements=requirements)
        status_val, comp_display, pass_det = row.status, row.display, row.passed
        rationale, draft_query, evidence = row.rationale, row.draft, row.evidence
        if row.disqualifier:
            disq_reasons.append(row.disqualifier)

        # Upsert compliance result
        existing_res = await db.execute(
            select(ComplianceResult).where(
                ComplianceResult.tender_id == tender_id,
                ComplianceResult.requirement_id == req.id,
            )
        )
        comp_record = existing_res.scalar_one_or_none()
        draft_str = json.dumps(draft_query) if isinstance(draft_query, dict) else draft_query
        if status_val not in ("COMPLIANT", "EXEMPTION_AVAILABLE", "PREFERENCE_AVAILABLE"):
            evidence = []
        if comp_record:
            comp_record.status = status_val
            comp_record.company_value_display = comp_display
            comp_record.deterministic_pass = pass_det
            comp_record.rationale = rationale
            comp_record.pre_bid_query_draft = draft_str
            comp_record.matched_fact_ids_jsonb = evidence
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
                matched_fact_ids_jsonb=evidence,
            ))

        evaluated_count += 1
        if status_val in ("COMPLIANT", "EXEMPTION_AVAILABLE"):
            compliant_count += 1

    # Also apply quantitative baseline checks if tender has estimated value even when 0 parsed requirements exist
    mc = prof["math_checks"]
    if est_val_inr > 0:
        if mc.get("bid_capacity_passes") is False and not any("Bid Capacity" in d for d in disq_reasons):
            disq_reasons.append(f"Bid Capacity Shortfall: Assessed ₹{mc['available_bid_capacity_inr'] / 1e7:.2f} Cr < Est. Value ₹{est_val_inr / 1e7:.2f} Cr")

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

    # Notify once per tender when restrictive/non-compliant clauses warrant pre-bid clarification queries.
    try:
        from app.models import EmailLog, User
        from app.services.memberships import works_in
        from app.services.email_service import get_email_service

        flagged_count = (
            await db.execute(
                select(func.count(ComplianceResult.id)).where(
                    ComplianceResult.tender_id == tender_id,
                    ComplianceResult.tenant_id == tenant_id,
                    ComplianceResult.status.in_(["NON_COMPLIANT", "NEEDS_REVIEW", "CONFLICTING"]),
                )
            )
        ).scalar() or 0
        if flagged_count > 0:
            rel_id = f"prebid:{tender_id}"
            already = (
                await db.execute(
                    select(EmailLog.id).where(
                        EmailLog.template_type == "prebid_queries",
                        EmailLog.related_id == rel_id,
                    ).limit(1)
                )
            ).first()
            if already is None:
                users = (
                    await db.execute(
                        select(User).where(
                            works_in(tenant_id),
                            User.email.is_not(None),
                            User.is_anonymous.is_(False),
                            User.tender_alerts_opt_in.is_(True),
                        )
                    )
                ).scalars().all()
                email_svc = get_email_service()
                for u in users:
                    await email_svc.send_prebid_queries_alert(
                        u.email, "your company", tender.title, int(flagged_count), tender_id, tenant_id=tenant_id
                    )
    except Exception as exc:
        logger.warning("prebid_notify_failed", tender_id=str(tender_id), error=str(exc)[:200])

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
    Charges the "eligibility" stage once per tender (402 when short; refunded if evaluation fails).
    """
    owned = await db.execute(
        select(Tender.id).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id)
    )
    if owned.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Tender not found")

    charge = await credits_svc.charge(db, user.tenant_id, user.user_id, "eligibility", tender_id)
    await db.commit()
    try:
        return await evaluate_compliance_for_tenant(db=db, tender_id=tender_id, tenant_id=user.tenant_id)
    except BaseException as exc:
        if not charge.idempotent:
            await db.rollback()
            await credits_svc.refund(db, user.tenant_id, tender_id, "eligibility", f"eligibility_failed:{type(exc).__name__}")
            await db.commit()
        raise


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
    await credits_svc.require_stage(db, user.tenant_id, tender_id, "eligibility")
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


@router.get("/{tender_id}/pre-bid-queries/export")
async def export_pre_bid_queries_docx(
    tender_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Export a formal Pre-Bid Clarification Request Letter (.docx) on the tenant's Company Letterhead."""
    import io
    from datetime import date
    from docx import Document
    from docx.shared import Inches, Pt, RGBColor
    from fastapi.responses import Response
    from app.models import CompanyFact, Tenant

    await credits_svc.require_stage(db, user.tenant_id, tender_id, "eligibility")
    tender = (
        await db.execute(select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id))
    ).scalar_one_or_none()
    if tender is None:
        raise HTTPException(status_code=404, detail="Tender not found")

    tenant = await db.get(Tenant, user.tenant_id)
    facts = (
        await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == user.tenant_id))
    ).scalars().all()
    letterhead_cfg: dict = {}
    signatory = ""
    designation = ""
    address = ""
    for f in facts:
        k = (f.fact_key or "").lower()
        if k == "company_letterhead_config" and isinstance(f.json_payload, dict):
            letterhead_cfg = f.json_payload
        elif k == "signatory_name" and not signatory and f.raw_value:
            signatory = f.raw_value
        elif k == "signatory_designation" and not designation and f.raw_value:
            designation = f.raw_value
        elif k == "location" and not address and f.raw_value:
            address = f.raw_value

    rows = (
        await db.execute(
            select(ComplianceResult, TenderRequirement)
            .join(TenderRequirement, ComplianceResult.requirement_id == TenderRequirement.id)
            .where(
                ComplianceResult.tender_id == tender_id,
                ComplianceResult.tenant_id == user.tenant_id,
                ComplianceResult.status.in_(["NON_COMPLIANT", "NEEDS_REVIEW", "CONFLICTING"]),
            )
        )
    ).all()
    queries = []
    for comp, req in rows:
        if comp.pre_bid_query_draft and isinstance(comp.pre_bid_query_draft, dict):
            queries.append(comp.pre_bid_query_draft)
        else:
            queries.append({
                "clause_ref": req.clause_ref or "Clause Reference",
                "existing_provision": req.exact_snippet or req.title,
                "requested_relaxation": "Request clarification / relaxation to allow broader competitive participation.",
                "justification": comp.rationale or "To ensure a level playing field and competitive bidding.",
            })

    doc = Document()
    company_name = tenant.name if tenant else "Bidder Company"
    section = doc.sections[0]
    section.top_margin = Inches(0.8)
    section.bottom_margin = Inches(0.8)
    section.left_margin = Inches(0.8)
    section.right_margin = Inches(0.8)

    # Apply Company Letterhead header/footer when available
    import base64
    def _decode_data_url(data_url: str):
        try:
            if "," not in data_url:
                return None
            _, b64 = data_url.split(",", 1)
            return io.BytesIO(base64.b64decode(b64))
        except Exception:
            return None
    if letterhead_cfg.get("header_mode") == "image" and letterhead_cfg.get("header_image_data_url"):
        img_stream = _decode_data_url(letterhead_cfg["header_image_data_url"])
        if img_stream:
            hp = section.header.paragraphs[0]
            hp.add_run().add_picture(img_stream, width=Inches(6.5))
    elif letterhead_cfg.get("header_text") or company_name:
        hp = section.header.paragraphs[0]
        r = hp.add_run(letterhead_cfg.get("header_text") or company_name)
        r.bold = True
        r.font.size = Pt(11)
        r.font.color.rgb = RGBColor(0x01, 0x3D, 0x8D)

    if letterhead_cfg.get("footer_mode") == "image" and letterhead_cfg.get("footer_image_data_url"):
        f_stream = _decode_data_url(letterhead_cfg["footer_image_data_url"])
        if f_stream:
            fp = section.footer.paragraphs[0]
            fp.add_run().add_picture(f_stream, width=Inches(6.5))
    elif letterhead_cfg.get("footer_text") or address:
        fp = section.footer.paragraphs[0]
        r = fp.add_run(letterhead_cfg.get("footer_text") or address)
        r.font.size = Pt(8.5)
        r.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)

    title_p = doc.add_paragraph()
    tr = title_p.add_run("PRE-BID CLARIFICATION REQUEST")
    tr.bold = True
    tr.font.size = Pt(14)
    tr.font.color.rgb = RGBColor(0x01, 0x3D, 0x8D)

    doc.add_paragraph(f"Date: {date.today().strftime('%d %B %Y')}")
    doc.add_paragraph(f"To,\n{tender.authority or 'The Tendering Authority'}")
    sub = doc.add_paragraph()
    sub_r = sub.add_run(
        f"Subject: Request for Pre-Bid Clarifications — {tender.title}"
        + (f" (Ref: {tender.reference_no})" if tender.reference_no else "")
    )
    sub_r.bold = True
    doc.add_paragraph(
        "Sir / Madam,\n\n"
        "With reference to the subject tender, we respectfully submit the following pre-bid clarification "
        "and relaxation requests for your kind consideration in the interest of fair and competitive participation:"
    )

    if queries:
        table = doc.add_table(rows=1, cols=5)
        table.style = "Table Grid"
        headers = ["#", "Clause Ref", "Existing Provision", "Requested Clarification / Relaxation", "Justification"]
        for i, h in enumerate(headers):
            cell = table.rows[0].cells[i]
            cell.text = ""
            run = cell.paragraphs[0].add_run(h)
            run.bold = True
            run.font.size = Pt(9)
        for idx, q in enumerate(queries, start=1):
            row = table.add_row().cells
            row[0].text = str(idx)
            row[1].text = str(q.get("clause_ref") or "")
            row[2].text = str(q.get("existing_provision") or "")
            row[3].text = str(q.get("requested_relaxation") or "")
            row[4].text = str(q.get("justification") or "")
    else:
        doc.add_paragraph("No restrictive or non-compliant clauses were flagged during preliminary review.")

    doc.add_paragraph(
        "\nWe request the authority to issue a formal response/corrigendum addressing the above points.\n\n"
        "Thanking you,\n\n"
        f"For {company_name}\n"
        f"{signatory or 'Authorized Signatory'}\n"
        f"{designation or 'Director / Proprietor'}"
    )

    buf = io.BytesIO()
    doc.save(buf)
    safe_ref = "".join(c if c.isalnum() or c in "-_" else "_" for c in (tender.reference_no or str(tender_id)[:8]))[:40]
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="PreBid_Queries_{safe_ref}.docx"'},
    )
