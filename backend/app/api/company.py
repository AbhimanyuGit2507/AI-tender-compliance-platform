"""
BidKaro — Company Vault, Profile & Evidence Base Router
GET    /api/company/vault                — Get complete Company Vault profile & facts
PUT    /api/company/vault                — Update company entity, financial capacity & onboarding
POST   /api/company/projects             — Add past executed project (for 1x80/2x50/3x40 checks)
DELETE /api/company/projects/{id}        — Delete project
POST   /api/company/certificates         — Add compliance certificate with expiry date
DELETE /api/company/certificates/{id}   — Delete certificate
GET    /api/company/credits              — Get live credit balance and transaction history
GET    /api/company/facts                — Get verified company evidence base
POST   /api/company/facts                — Create or update company fact
POST   /api/company/upload-old-bid       — 'Drop Old Bid to Auto-Fill Profile' dropzone
"""
from __future__ import annotations

import asyncio
import base64
import io
import uuid
from datetime import date, datetime
from typing import Any, Literal

import structlog
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.safe_input import draw_page, open_picture
from app.core.security import CurrentUser, get_current_user, get_registered_user
from app.models import CompanyDocument, CompanyFact, CreditLedgerEntry, Tenant
from app.schemas.schemas import CompanyFactCreate, CompanyFactRead
from app.services import company_facts, company_papers, jobs
from app.services import credits as credits_svc
from app.services.clause_text import fmt_inr
from app.services.company_profile import PENDING, is_unconfirmed
from app.services.compliance_rules import company_msme_activity, company_msme_category
from app.services.storage import get_storage_backend, make_storage_key

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/company", tags=["company"])

RECOMMENDED_DOCUMENTS = [
    {
        "category": "registration_identity",
        "category_label": "Registration & Identity",
        "description": "4 core statutory registration documents",
        "docs": [
            {"doc_type": "incorporation_cert", "title": "Company Incorporation Certificate", "subtitle": "Certificate of Incorporation from MCA / Partnership Deed", "priority": "Recommended", "impact": "Establishes legal entity & incorporation vintage"},
            {"doc_type": "pan_card", "title": "PAN Card", "subtitle": "Company / Proprietor PAN issued by Income Tax Dept.", "priority": "Mandatory", "impact": "Required in Cover 1 & statutory affidavits"},
            {"doc_type": "gst_cert", "title": "GST Registration Certificate", "subtitle": "GSTIN registration certificate (Form REG-06)", "priority": "Mandatory", "impact": "Required for tax compliance & invoice validation"},
            {"doc_type": "msme_udyam", "title": "MSME / Udyam Certificate", "subtitle": "Udyam Registration if registered as Micro/Small Enterprise", "priority": "Recommended", "impact": "Unlocks GFR 170 EMD / Tender Fee exemptions (Goods & Services)"},
        ],
    },
    {
        "category": "financial",
        "category_label": "Financial Documents",
        "description": "4 financial capacity & audit proofs",
        "docs": [
            {"doc_type": "audited_balance_sheet", "title": "Audited Balance Sheets & ITR (3 Years)", "subtitle": "Audited P&L and Balance Sheets for last 3 FYs", "priority": "Mandatory", "impact": "Feeds 3-Yr Average Turnover & Net Worth checks"},
            {"doc_type": "ca_turnover_cert", "title": "CA Turnover Certificate (with UDIN)", "subtitle": "Statutory Auditor turnover certificate (CPWD Form B base)", "priority": "Mandatory", "impact": "Directly unlocks CPWD Cl. 4.2 turnover & Bid Capacity A"},
            {"doc_type": "net_worth_cert", "title": "Net Worth Certificate", "subtitle": "Positive Net Worth certificate issued by Practicing CA", "priority": "Recommended", "impact": "Required for high-value NHAI / PSU EPC tenders"},
            {"doc_type": "solvency_cert", "title": "Bank Solvency Certificate", "subtitle": "Scheduled Bank Solvency Certificate (< 6 months old)", "priority": "Mandatory", "impact": "Proves working capital liquidity (typically 20-40% of NIT value)"},
        ],
    },
    {
        "category": "work_experience",
        "category_label": "Work Experience",
        "description": "3 past performance & similar-work proofs",
        "docs": [
            {"doc_type": "work_order", "title": "Work Orders / Letter of Award (LOA)", "subtitle": "Official award letters for past executed contracts", "priority": "Mandatory", "impact": "Establishes scope similarity & contract timeline"},
            {"doc_type": "completion_cert", "title": "Completion / Performance Certificates", "subtitle": "Client-certified Completion Certificates (CPWD Form C)", "priority": "Mandatory", "impact": "Feeds CPWD 1x80% / 2x50% / 3x40% similar-work eligibility"},
            {"doc_type": "similar_work_summary", "title": "Ongoing Commitments & Experience Schedule", "subtitle": "Statement of works in hand (Bid Capacity Factor B)", "priority": "Recommended", "impact": "Required for 2 x A x N - B Bid Capacity calculation"},
        ],
    },
    {
        "category": "certifications_licenses",
        "category_label": "Certifications & Licenses",
        "description": "3 technical accreditations & statutory licenses",
        "docs": [
            {"doc_type": "iso_cert", "title": "ISO Certifications (9001 / 14001 / 45001)", "subtitle": "Valid quality, environment & HSE management certificates", "priority": "Recommended", "impact": "Verified against tender submission closing date"},
            {"doc_type": "contractor_license", "title": "Contractor Enlistment / Class License", "subtitle": "CPWD / PWD / MES / Electrical Contractor Class License", "priority": "Mandatory", "impact": "Required for classified public works eligibility"},
            {"doc_type": "epf_esic", "title": "EPF / ESIC / Labour Registration", "subtitle": "Employees Provident Fund & ESIC statutory registrations", "priority": "Recommended", "impact": "Prevents Cover 1 statutory rejection"},
        ],
    },
]

DEFAULT_LETTERHEAD = {
    "enabled": True,
    "apply_mode": "all_except_stamp",  # "all_except_stamp" | "rfp_only"
    "header_mode": "text",              # "image" | "text"
    "header_text": "",
    "header_subtext": "",
    "header_image_data_url": None,
    "footer_mode": "text",              # "image" | "text"
    "footer_text": "",
    "footer_image_data_url": None,
}


# ── Schemas for Vault ────────────────────────────────────────────────

class TurnoverItem(BaseModel):
    year: int
    value_inr: float
    display: str | None = None


class ProfitItem(BaseModel):
    year: int = Field(..., ge=1980, le=2100)
    result: Literal["profit", "loss"] | None = None


class CompanyVaultUpdateRequest(BaseModel):
    company_name: str | None = None
    business_type: str | None = None
    industry_sector: str | None = None
    location: str | None = None
    about_company: str | None = None
    website: str | None = None
    office_phone: str | None = None
    office_email: str | None = None
    office_fax: str | None = None
    signatory_name: str | None = None
    signatory_designation: str | None = None
    branch_offices: list[str] | None = None
    search_keywords: list[str] | None = None
    gstin: str | None = None
    pan: str | None = None
    is_msme: bool | None = None
    msme_reg_no: str | None = None
    msme_category: Literal["Micro", "Small", "Medium"] | None = None
    msme_activity: Literal["manufacturing", "services", "trading"] | None = None
    is_startup: bool | None = None
    startup_reg_no: str | None = None
    registration_year: int | None = None
    turnovers: list[TurnoverItem] | None = None
    max_turnover_a: float | None = None
    active_commitments_b: float | None = None
    net_worth: float | None = None
    solvency_inr: float | None = None
    solvency_issued_on: date | None = None
    working_capital: float | None = None
    profits: list[ProfitItem] | None = None


class LetterheadConfigRequest(BaseModel):
    enabled: bool = True
    apply_mode: str = "all_except_stamp"  # "all_except_stamp" | "rfp_only"
    header_mode: str = "text"             # "image" | "text"
    header_text: str | None = ""
    header_subtext: str | None = ""
    header_image_data_url: str | None = None
    footer_mode: str = "text"             # "image" | "text"
    footer_text: str | None = ""
    footer_image_data_url: str | None = None


class ProjectCreateRequest(BaseModel):
    name: str = Field(..., min_length=2)
    client: str = Field(..., min_length=2)
    value_inr: float = Field(..., gt=0)
    completion_year: int | None = Field(default=None, ge=1950, le=2100)
    completion_date: date | None = None
    completion_status: Literal["completed", "substantial", "ongoing"] = "completed"
    role: Literal["prime", "jv", "subcontract"] = "prime"
    share_pct: float | None = Field(default=None, gt=0, le=100)
    category: str | None = None


class CertificateCreateRequest(BaseModel):
    name: str = Field(..., min_length=2)
    issuer: str | None = None
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    doc_ref: str | None = None


# ── 1. Complete Company Vault CRUD ───────────────────────────────────

@router.get("/vault")
async def get_company_vault(
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Returns the authenticated tenant's complete Company Profile & Vault."""
    tenant_res = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = tenant_res.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    facts_res = await db.execute(
        select(CompanyFact).where(CompanyFact.tenant_id == user.tenant_id)
    )
    facts = facts_res.scalars().all()

    # Extract fields
    gstin = None
    pan = None
    business_type = None
    industry_sector = None
    location = None
    about_company = ""
    website = ""
    office_phone = ""
    office_email = ""
    office_fax = ""
    signatory_name = None
    signatory_designation = ""
    signatory_kyc = None
    branch_offices: list[str] = []
    search_keywords: list[str] = []
    letterhead_cfg = dict(DEFAULT_LETTERHEAD)
    is_msme = False
    msme_reg_no = None
    is_startup = False
    startup_reg_no = None
    msme_category = None
    msme_activity = None
    registration_year = None
    max_turnover_a = 0.0
    active_commitments_b = None
    solvency_issued_on = None
    working_capital = None
    profits: list[dict[str, Any]] = []
    net_worth = 0.0
    solvency_inr = 0.0
    onboarding_completed = False

    turnovers_dict: dict[int, float] = {}
    projects: list[dict[str, Any]] = []
    certificates: list[dict[str, Any]] = []

    pending_count = len(company_facts.waiting(facts))
    for f in facts:
        if f.fact_category == PENDING or is_unconfirmed(f):
            continue    # listed at /api/company/pending until the user confirms it
        cat = f.fact_category.lower()
        key = f.fact_key.lower()

        if key in ("gstin", "registration_gstin"):
            gstin = f.raw_value
        elif key in ("pan", "registration_pan"):
            pan = f.raw_value
        elif key in ("business_type", "primary_business_type"):
            business_type = f.raw_value
        elif key in ("industry_sector", "sector"):
            industry_sector = f.raw_value
        elif key in ("location", "region_of_operations"):
            location = f.raw_value
        elif key == "about_company":
            about_company = f.raw_value or ""
        elif key == "website":
            website = f.raw_value or ""
        elif key == "office_phone":
            office_phone = f.raw_value or ""
        elif key == "office_email":
            office_email = f.raw_value or ""
        elif key == "office_fax":
            office_fax = f.raw_value or ""
        elif key == "signatory_name":
            signatory_name = f.raw_value
        elif key == "signatory_designation":
            signatory_designation = f.raw_value or ""
        elif key == "branch_offices" and f.json_payload:
            branch_offices = f.json_payload.get("items", [])
        elif key == "search_keywords" and f.json_payload:
            search_keywords = f.json_payload.get("items", [])
        elif key == "company_letterhead_config" and f.json_payload:
            letterhead_cfg = {**DEFAULT_LETTERHEAD, **f.json_payload}
        elif key in ("signatory_kyc", "signatory_aadhaar"):
            signatory_kyc = f.json_payload or {"raw": f.raw_value}
        elif key in ("msme", "udyam"):
            is_msme = True
            msme_reg_no = f.raw_value if f.raw_value and f.raw_value != "UDYAM-VERIFIED" else None
            category = company_msme_category([f])
            msme_category = category.title() if category in ("micro", "small", "medium") else None
            msme_activity = company_msme_activity([f])
        elif key in ("startup", "dpiit"):
            is_startup = True
            startup_reg_no = f.raw_value if f.raw_value and f.raw_value != "DPIIT-VERIFIED" else None
        elif key == "registration_year" and f.numeric_value:
            registration_year = int(f.numeric_value)
        elif key == "max_turnover_a" and f.numeric_value:
            max_turnover_a = float(f.numeric_value)
        elif key == "active_commitments_b" and f.numeric_value is not None:
            if f.numeric_value > 0 or (f.json_payload or {}).get("stated"):
                active_commitments_b = float(f.numeric_value)
        elif key == "net_worth" and f.numeric_value:
            net_worth = float(f.numeric_value)
        elif key == "solvency_inr" and f.numeric_value:
            solvency_inr = float(f.numeric_value)
            solvency_issued_on = (f.json_payload or {}).get("issued_on")
        elif key == "working_capital" and f.numeric_value:
            working_capital = float(f.numeric_value)
        elif key.startswith("profit_fy") and f.json_payload:
            profits.append({"year": f.json_payload.get("year"), "result": f.json_payload.get("result")})
        elif key == "onboarding_completed":
            onboarding_completed = True
        elif cat in ("financial", "turnover") and "turnover" in key and f.numeric_value:
            year = (f.json_payload or {}).get("year")
            if year:
                turnovers_dict[int(year)] = float(f.numeric_value)
        elif cat in ("experience", "project") and f.numeric_value:
            payload = f.json_payload or {}
            projects.append({
                "id": str(f.id),
                "name": payload.get("name") or f.fact_key,
                "client": payload.get("client"),
                "value_inr": float(f.numeric_value),
                "completion_year": payload.get("completion_year"),
                "completion_date": payload.get("completion_date"),
                "completion_status": payload.get("completion_status") or "completed",
                "role": payload.get("role") or "prime",
                "share_pct": payload.get("share_pct"),
                "category": payload.get("category"),
                "raw_value": f.raw_value,
            })
        elif cat == "certification":
            payload = f.json_payload or {}
            certificates.append({
                "id": str(f.id),
                "name": f.fact_key,
                "issuer": payload.get("issuer"),
                "valid_from": f.valid_from.isoformat() if f.valid_from else None,
                "expiry_date": f.valid_until.isoformat() if f.valid_until else None,
                "doc_ref": payload.get("doc_ref"),
            })

    # Fetch uploaded CompanyDocument records
    docs_res = await db.execute(
        select(CompanyDocument)
        .where(CompanyDocument.tenant_id == user.tenant_id)
        .order_by(CompanyDocument.created_at.desc())
    )
    company_docs = docs_res.scalars().all()
    docs_list = [_doc_view(d) for d in company_docs]

    # Prepare sorted turnovers
    turnover_list = []
    for y in sorted(turnovers_dict.keys(), reverse=True):
        val = turnovers_dict[y]
        turnover_list.append({
            "year": y,
            "value_inr": val,
            "display": f"₹{val / 1_00_00_000:.2f} Cr",
        })

    if not max_turnover_a and turnover_list:
        max_turnover_a = max(t["value_inr"] for t in turnover_list)

    # Calculate true Profile Completeness % across 7 pillars
    has_reg_id = bool(gstin and pan) or any(d.doc_type in ("pan_card", "gst_cert") for d in company_docs)
    has_fin_docs = (max_turnover_a > 0 or len(turnover_list) > 0) and (solvency_inr > 0 or net_worth > 0)
    has_work_exp = len(projects) > 0 or any(d.category == "work_experience" for d in company_docs)
    has_certs = len(certificates) > 0 or any(d.category == "certifications_licenses" for d in company_docs)
    has_entity = bool(tenant.name and (signatory_name or location or office_phone or office_email))
    has_letterhead = bool(
        letterhead_cfg.get("header_image_data_url")
        or letterhead_cfg.get("header_text")
        or letterhead_cfg.get("footer_image_data_url")
    )

    score_parts = [
        20 if has_reg_id else 0,
        25 if has_fin_docs else (12 if max_turnover_a > 0 or solvency_inr > 0 else 0),
        20 if has_work_exp else 0,
        15 if has_certs else 0,
        10 if has_entity else 0,
        10 if has_letterhead else 0,
    ]
    completeness_pct = min(100, sum(score_parts))

    return {
        "tenant_id": str(tenant.id),
        "company_name": tenant.name,
        "gstin": gstin,
        "pan": pan,
        "business_type": business_type,
        "industry_sector": industry_sector,
        "location": location,
        "about_company": about_company,
        "website": website,
        "office_phone": office_phone,
        "office_email": office_email,
        "office_fax": office_fax,
        "signatory_name": signatory_name,
        "signatory_designation": signatory_designation,
        "signatory_kyc": signatory_kyc,
        "branch_offices": branch_offices,
        "search_keywords": search_keywords,
        "letterhead": letterhead_cfg,
        "is_msme": is_msme,
        "msme_reg_no": msme_reg_no,
        "msme_category": msme_category,
        "msme_activity": msme_activity,
        "is_startup": is_startup,
        "startup_reg_no": startup_reg_no,
        "registration_year": registration_year,
        "turnovers": turnover_list,
        "max_turnover_a": max_turnover_a,
        "active_commitments_b": active_commitments_b,
        "net_worth": net_worth,
        "solvency_inr": solvency_inr,
        "solvency_issued_on": solvency_issued_on,
        "working_capital": working_capital,
        "profits": sorted(profits, key=lambda p: -(p["year"] or 0)),
        "pending_count": pending_count,
        "projects": projects,
        "certificates": certificates,
        "documents": docs_list,
        "recommended_checklist": RECOMMENDED_DOCUMENTS,
        "profile_completeness_pct": completeness_pct,
        "onboarding_completed": onboarding_completed or len(turnover_list) > 0,
        "credit_balance": tenant.credit_balance,
        "plan_tier": tenant.plan_tier,
    }


@router.put("/vault")
async def update_company_vault(
    body: CompanyVaultUpdateRequest,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Updates company entity details, financial capacity, and onboarding state."""
    tenant_res = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = tenant_res.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    await credits_svc.lock_tenant(db, user.tenant_id)  # two first saves at once must not store a detail twice
    if body.company_name:
        tenant.name = body.company_name.strip()

    async def _upsert_fact(category: str, key: str, raw: str | None, num: float | None = None, payload: dict | None = None):
        res = await db.execute(
            select(CompanyFact).where(
                CompanyFact.tenant_id == user.tenant_id,
                CompanyFact.fact_key == key,
            ).order_by(CompanyFact.created_at)
        )
        fact, *extra = res.scalars().all() or [None]
        for row in extra:
            await db.delete(row)
        if fact:
            fact.fact_category = category
            fact.raw_value = raw
            fact.numeric_value = num
            fact.json_payload = payload
            fact.verification_status = "verified"
            fact.confidence = 1.0
        else:
            fact = CompanyFact(
                id=uuid.uuid4(),
                tenant_id=user.tenant_id,
                fact_category=category,
                fact_key=key,
                raw_value=raw,
                numeric_value=num,
                json_payload=payload,
                verification_status="verified",
                confidence=1.0,
            )
            db.add(fact)

    sent = body.model_fields_set

    async def _drop(*keys: str):
        await db.execute(delete(CompanyFact).where(CompanyFact.tenant_id == user.tenant_id, CompanyFact.fact_key.in_(keys)))

    if body.gstin is not None:
        await _upsert_fact("registration", "gstin", body.gstin.strip().upper())
    if body.pan is not None:
        await _upsert_fact("registration", "pan", body.pan.strip().upper())
    if body.business_type is not None:
        await _upsert_fact("registration", "business_type", body.business_type.strip())
    if body.industry_sector is not None:
        await _upsert_fact("registration", "industry_sector", body.industry_sector.strip())
    if body.location is not None:
        await _upsert_fact("registration", "location", body.location.strip())
    if body.about_company is not None:
        await _upsert_fact("registration", "about_company", body.about_company.strip())
    if body.website is not None:
        await _upsert_fact("registration", "website", body.website.strip())
    if body.office_phone is not None:
        await _upsert_fact("registration", "office_phone", body.office_phone.strip())
    if body.office_email is not None:
        await _upsert_fact("registration", "office_email", body.office_email.strip())
    if body.office_fax is not None:
        await _upsert_fact("registration", "office_fax", body.office_fax.strip())
    if body.signatory_name is not None:
        await _upsert_fact("registration", "signatory_name", body.signatory_name.strip())
    if body.signatory_designation is not None:
        await _upsert_fact("registration", "signatory_designation", body.signatory_designation.strip())
    if body.branch_offices is not None:
        cleaned_branches = [b.strip() for b in body.branch_offices if b and b.strip()]
        await _upsert_fact("registration", "branch_offices", ", ".join(cleaned_branches), None, {"items": cleaned_branches})
    if body.search_keywords is not None:
        cleaned_kw = [k.strip() for k in body.search_keywords if k and k.strip()]
        await _upsert_fact("registration", "search_keywords", ", ".join(cleaned_kw), None, {"items": cleaned_kw})

    if body.is_msme is not None:
        if body.is_msme:
            old = (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == user.tenant_id, CompanyFact.fact_key == "udyam"))
                   ).scalars().first()
            before = (old.json_payload if old is not None else None) or {}
            await _upsert_fact("registration", "udyam", (body.msme_reg_no or "").strip().upper() or None, payload={
                "msme_category": body.msme_category if "msme_category" in sent else before.get("msme_category"),
                "activity": body.msme_activity if "msme_activity" in sent else before.get("activity")})
        else:
            await db.execute(
                delete(CompanyFact).where(
                    CompanyFact.tenant_id == user.tenant_id,
                    CompanyFact.fact_key.in_(["udyam", "msme"]),
                )
            )

    if body.is_startup is not None:
        if body.is_startup:
            await _upsert_fact("registration", "startup", (body.startup_reg_no or "").strip() or None)
        else:
            await db.execute(
                delete(CompanyFact).where(
                    CompanyFact.tenant_id == user.tenant_id,
                    CompanyFact.fact_key.in_(["startup", "dpiit"]),
                )
            )

    if body.registration_year:
        await _upsert_fact("registration", "registration_year", str(body.registration_year), float(body.registration_year))

    # A figure cleared by the user (sent as null) is removed: "not given" is never stored as zero.
    issued = {"issued_on": body.solvency_issued_on.isoformat()} if body.solvency_issued_on else None
    for field_name, extra in (("max_turnover_a", None), ("active_commitments_b", {"stated": True}), ("net_worth", None),
                              ("solvency_inr", issued), ("working_capital", None)):
        value = getattr(body, field_name)
        if value is not None:
            await _upsert_fact("financial", field_name, fmt_inr(value), value, extra)
        elif field_name in sent:
            await _drop(field_name)
    for item in body.profits or []:
        if item.result:
            await _upsert_fact("financial", f"profit_fy{item.year}", item.result, None, {"year": item.year, "result": item.result})
        else:
            await _drop(f"profit_fy{item.year}")

    # Upsert turnovers
    if body.turnovers:
        for t in body.turnovers:
            key = f"turnover_fy{t.year}"
            if t.value_inr <= 0:
                await _drop(key)
                continue
            raw = f"Turnover FY {t.year}: ₹{t.value_inr / 1_00_00_000:.2f} Cr"
            payload = {"year": t.year, "value_inr": t.value_inr}
            await _upsert_fact("financial", key, raw, t.value_inr, payload)

    # Mark onboarding complete
    await _upsert_fact("onboarding", "onboarding_completed", "Completed", 1.0)

    await db.commit()
    logger.info("company_vault_updated", tenant_id=str(user.tenant_id))
    return {"status": "success", "message": "Company Vault successfully updated."}


# ── 2. Project Sub-Resource Endpoints ────────────────────────────────

def _fill_project(fact: CompanyFact, body: ProjectCreateRequest) -> dict[str, Any]:
    name, client = body.name.strip(), body.client.strip()
    fact.fact_category, fact.fact_key = "project", name[:128]
    fact.raw_value, fact.numeric_value = f"{name} for {client} ({fmt_inr(body.value_inr)})", body.value_inr
    fact.json_payload = {
        "name": name,
        "client": client,
        "value_inr": body.value_inr,
        "completion_year": body.completion_date.year if body.completion_date else body.completion_year,
        "completion_date": body.completion_date.isoformat() if body.completion_date else None,
        "completion_status": body.completion_status,
        "role": body.role,
        "share_pct": body.share_pct,
        "category": body.category,
    }
    fact.verification_status, fact.confidence = "verified", 1.0
    return {"id": str(fact.id), "name": body.name, "client": body.client, "value_inr": body.value_inr,
            "completion_year": body.completion_year, "category": body.category}


@router.post("/projects", status_code=status.HTTP_201_CREATED)
async def add_company_project(
    body: ProjectCreateRequest,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Add a completed project to the Company Vault (directly feeds 1x80/2x50/3x40 checks)."""
    fact = CompanyFact(id=uuid.uuid4(), tenant_id=user.tenant_id)
    out = _fill_project(fact, body)
    db.add(fact)
    await db.commit()
    logger.info("company_project_added", project_id=str(fact.id))
    return out


@router.put("/projects/{project_id}")
async def change_company_project(project_id: uuid.UUID, body: ProjectCreateRequest, db: AsyncSession = Depends(get_db),
                                 user: CurrentUser = Depends(get_current_user)):
    fact = (await db.execute(select(CompanyFact).where(
        CompanyFact.id == project_id, CompanyFact.tenant_id == user.tenant_id, CompanyFact.fact_category == "project")
        .with_for_update())).scalar_one_or_none()
    if fact is None:
        raise HTTPException(status_code=404, detail="Project not found")
    out = _fill_project(fact, body)
    await db.commit()
    return out


@router.delete("/projects/{project_id}")
async def delete_company_project(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Remove a project from the Company Vault."""
    res = await db.execute(
        select(CompanyFact).where(
            CompanyFact.id == project_id,
            CompanyFact.tenant_id == user.tenant_id,
        )
    )
    fact = res.scalar_one_or_none()
    if not fact:
        raise HTTPException(status_code=404, detail="Project not found")

    await db.delete(fact)
    await db.commit()
    return {"status": "success", "message": "Project removed."}


# ── 3. Certificate Sub-Resource Endpoints ───────────────────────────

@router.post("/certificates", status_code=status.HTTP_201_CREATED)
async def add_company_certificate(
    body: CertificateCreateRequest,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Add a compliance certificate with expiry date."""
    fact = CompanyFact(
        id=uuid.uuid4(),
        tenant_id=user.tenant_id,
        fact_category="certification",
        fact_key=body.name.strip()[:128],
        raw_value=body.name.strip() + (f" (valid until {body.valid_until:%d %b %Y})" if body.valid_until else ""),
        valid_from=body.valid_from,
        valid_until=body.valid_until,
        json_payload={
            "name": body.name.strip(),
            "issuer": body.issuer,
            "doc_ref": body.doc_ref,
        },
        verification_status="verified",
        confidence=1.0,
    )
    db.add(fact)
    await db.commit()
    await db.refresh(fact)
    logger.info("company_certificate_added", cert_id=str(fact.id), name=body.name)
    return {
        "id": str(fact.id),
        "name": body.name,
        "issuer": body.issuer,
        "expiry_date": body.valid_until.isoformat() if body.valid_until else None,
        "doc_ref": body.doc_ref,
    }


@router.delete("/certificates/{cert_id}")
async def delete_company_certificate(
    cert_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Remove a certificate from the Company Vault."""
    res = await db.execute(
        select(CompanyFact).where(
            CompanyFact.id == cert_id,
            CompanyFact.tenant_id == user.tenant_id,
        )
    )
    fact = res.scalar_one_or_none()
    if not fact:
        raise HTTPException(status_code=404, detail="Certificate not found")

    await db.delete(fact)
    await db.commit()
    return {"status": "success", "message": "Certificate removed."}


# ── 4. Live Credit Balance & Transaction History ────────────────────

_LEDGER_OP_LABELS = {
    "signup_bonus": "Welcome Bonus Credits",
    "plan_purchase": "Plan Credit Pack Purchase",
    "razorpay_purchase": "Razorpay Express Checkout Recharge",
    "razorpay_webhook": "Razorpay Webhook Captured Recharge",
    "admin_topup": "Admin Manual Credit Adjustment",
    "daily_free_screening": "Daily Free Stage 1 Screening Pass",
    "itr_trial_import": "Free Live Tender Import",
    "documents_unlock": "Tender Documents Download",
    "stage1_screening": "Stage 1: NIT Extraction & Summary",
    "stage2_eligibility": "Stage 2: Vault Compliance & Eligibility Audit",
    "stage3_compile": "Stage 3: Full Bid Document Compilation (.DOCX)",
    "rag_query": "AI Evidence Citation Query",
    "audit_review": "Two-Layer Pre-Submission Red-Team Audit",
    "boq_export": "BOQ Line-Item Extraction & Excel Export",
}


@router.get("/credits")
async def get_company_credits(
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Returns the tenant's current credit balance, transaction ledger, and recent invoices."""
    from app.models import PaymentOrder

    tenant_res = await db.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = tenant_res.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    ledger_res = await db.execute(
        select(CreditLedgerEntry)
        .where(CreditLedgerEntry.tenant_id == user.tenant_id)
        .order_by(CreditLedgerEntry.created_at.desc())
        .limit(40)
    )
    entries = ledger_res.scalars().all()

    orders_res = await db.execute(
        select(PaymentOrder)
        .where(PaymentOrder.tenant_id == user.tenant_id, PaymentOrder.status == "paid")
        .order_by(PaymentOrder.created_at.desc())
        .limit(20)
    )
    orders = orders_res.scalars().all()

    return {
        "tenant_id": str(tenant.id),
        "credit_balance": tenant.credit_balance,
        "plan_tier": tenant.plan_tier,
        "transactions": [
            {
                "id": str(e.id),
                "operation_type": e.operation_type,
                "description": _LEDGER_OP_LABELS.get(e.operation_type, e.operation_type.replace("_", " ").title()),
                "credits_delta": e.credits_delta,
                "cost_inr": float(e.cost_inr) if e.cost_inr is not None else None,
                "tender_id": str(e.tender_id) if e.tender_id else None,
                "expires_at": e.expires_at.isoformat() if e.expires_at else None,
                "created_at": e.created_at.isoformat(),
            }
            for e in entries
        ],
        "invoices": [
            {
                "invoice_no": o.invoice_no,
                "order_id": o.order_id,
                "payment_id": o.payment_id,
                "plan_id": o.plan_id,
                "plan_name": o.plan_name,
                "amount_inr": o.amount_inr,
                "credits_added": o.credits_to_grant,
                "payment_method": o.payment_method,
                "mode": o.mode,
                "paid_at": o.paid_at.isoformat() if o.paid_at else o.created_at.isoformat(),
            }
            for o in orders
        ],
    }


# ── 5. Legacy Raw Facts Endpoints ───────────────────────────────────

@router.get("/papers-for-stages")
async def papers_for_stages(db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """Whether the company details hold what a paid stage works from, so that the app can say so before anything is charged."""
    return await credits_svc.papers_for(db, user.tenant_id)


@router.get("/facts", response_model=list[CompanyFactRead])
async def list_company_facts(
    category: str | None = None,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Retrieve all raw company profile facts for the tenant."""
    query = select(CompanyFact).where(CompanyFact.tenant_id == user.tenant_id)
    if category:
        query = query.where(CompanyFact.fact_category == category)
    query = query.order_by(CompanyFact.created_at.desc())

    res = await db.execute(query)
    facts = res.scalars().all()
    return [CompanyFactRead.model_validate(f) for f in facts]


@router.post("/facts", response_model=CompanyFactRead)
async def create_or_update_fact(
    body: CompanyFactCreate,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Create or manually confirm a company fact."""
    existing_res = await db.execute(
        select(CompanyFact).where(
            CompanyFact.tenant_id == user.tenant_id,
            CompanyFact.fact_category == body.fact_category,
            CompanyFact.fact_key == body.fact_key,
        ).order_by(CompanyFact.created_at.desc())  # papers can give the same detail twice; the newest is corrected
    )
    fact = existing_res.scalars().first()

    if fact:
        fact.raw_value = body.raw_value
        fact.numeric_value = body.numeric_value
        fact.json_payload = body.json_payload
        fact.valid_from = body.valid_from
        fact.valid_until = body.valid_until
        fact.verification_status = "verified"
        fact.confidence = 1.0
    else:
        fact = CompanyFact(
            id=uuid.uuid4(),
            tenant_id=user.tenant_id,
            fact_category=body.fact_category,
            fact_key=body.fact_key,
            raw_value=body.raw_value,
            numeric_value=body.numeric_value,
            json_payload=body.json_payload,
            valid_from=body.valid_from,
            valid_until=body.valid_until,
            source_type="manual",
            verification_status="verified",
            confidence=1.0,
        )
        db.add(fact)

    await db.commit()
    await db.refresh(fact)
    return CompanyFactRead.model_validate(fact)


@router.post("/upload-old-bid")
async def upload_old_bid_to_autofill(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_registered_user),
):
    """'Drop Old Bid to Auto-Fill Profile': AI auto-extraction from past bids."""
    content = await file.read()
    if len(content) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds 25MB limit")
    # Free, but capped per tenant per IST day (429 daily_limit); logged in the ledger with credits_delta=0.
    await credits_svc.record_company_doc_read(
        db, user.tenant_id, get_settings().company_doc_reads_per_day, note=(file.filename or "")[:128]
    )

    text_excerpt = await asyncio.to_thread(company_papers.plain_text, content, file.filename or "")
    if not company_papers.is_readable(text_excerpt):
        text_excerpt = await company_papers.picture_text(content, user.tenant_id)
    if not company_papers.is_readable(text_excerpt):
        raise HTTPException(status_code=422, detail="We could not read any text in this file.")

    saved: list[CompanyFact] = []
    try:
        found = await company_papers.ask_model(text_excerpt[:12000], "old_bid", user.tenant_id)
        items = company_facts.proposals(found, text_excerpt, category="old_bid", doc_type="old_bid")
        saved = await company_facts.save_proposals(db, user.tenant_id, items, doc=None, filename=file.filename or "Old bid",
                                                   source_type="old_bid_ai_extracted")
        await db.commit()
    except Exception as e:
        await db.rollback()
        logger.warning("old_bid_extraction_failed", error=str(e)[:200])
        raise HTTPException(status_code=503, detail="We could not read this file just now. Try again in a few minutes.") from e

    return {
        "status": "success",
        "extracted_candidate_facts_count": len(saved),
        "message": f"We found {len(saved)} details. Confirm them in Company to use them.",
    }


# ── 6. AI-Analyzed Company Documents Library ─────────────────────────

@router.get("/documents")
async def list_company_documents(
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """List all uploaded and AI-analyzed company profile documents."""
    res = await db.execute(
        select(CompanyDocument)
        .where(CompanyDocument.tenant_id == user.tenant_id)
        .order_by(CompanyDocument.created_at.desc())
    )
    return [_doc_view(d) for d in res.scalars()]


def _doc_view(d: CompanyDocument) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "category": d.category,
        "doc_type": d.doc_type,
        "filename": d.filename,
        "mime_type": d.mime_type,
        "file_size": d.file_size,
        "analysis_status": d.analysis_status,
        "analysis_summary": d.analysis_summary,
        "extracted_facts": d.extracted_facts_jsonb or {},
        "expiry_date": d.expiry_date.isoformat() if d.expiry_date else None,
        "created_at": d.created_at.isoformat(),
    }


async def _remove_document(db: AsyncSession, tenant_id: uuid.UUID, doc: CompanyDocument) -> str | None:
    """Remove a document and the unconfirmed details read from it (does not commit). A detail that another paper states too
    waits under that paper. Returns the key of its file."""
    gone = (await db.execute(select(CompanyFact).where(
        CompanyFact.tenant_id == tenant_id, CompanyFact.source_doc_id == doc.id,
        CompanyFact.verification_status.in_(company_facts.READ_STATUSES)))).scalars().all()
    targets = [company_facts.target_of(f) for f in gone]
    for f in gone:
        await db.delete(f)
    await db.delete(doc)
    await db.flush()
    if targets:
        await company_papers.ask_again(db, tenant_id, targets)
    return doc.storage_key


async def _delete_file(storage_key: str | None) -> None:
    if storage_key:
        try:
            await get_storage_backend().delete(storage_key)
        except Exception as e:
            logger.warning("company_doc_file_delete_failed", error=str(e)[:200])


async def _document(db: AsyncSession, tenant_id: uuid.UUID, doc_id: uuid.UUID) -> CompanyDocument:
    doc = (await db.execute(select(CompanyDocument).where(CompanyDocument.id == doc_id, CompanyDocument.tenant_id == tenant_id))
           ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


@router.post("/documents", status_code=status.HTTP_201_CREATED)
async def upload_and_analyze_company_document(
    file: UploadFile = File(...),
    category: str = Form(default="registration_identity", max_length=64),
    doc_type: str = Form(default="custom", max_length=64),
    replace: uuid.UUID | None = Form(default=None),
    later: bool = Form(default=False),
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_registered_user),
):
    """
    Keep a company paper and read it. What is read waits for the user's yes. `doc_type=auto` sorts the paper by itself.
    A scan or a photo, and every paper sent with `later`, is read by a job: it comes back as "processing".
    `replace` is the document this one takes the place of.
    """
    content = await file.read()
    if len(content) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds 25MB limit")
    if not content:
        raise HTTPException(status_code=422, detail="This file is empty.")
    filename = (file.filename or "company_document").replace("\x00", "")[-255:]
    mime_type = (file.content_type or "application/octet-stream")[:128]
    auto = doc_type == company_papers.AUTO
    old = await _document(db, user.tenant_id, replace) if replace else None
    if auto and old is None:  # a whole folder dropped twice
        again = (await db.execute(select(CompanyDocument).where(
            CompanyDocument.tenant_id == user.tenant_id, CompanyDocument.filename == filename, CompanyDocument.file_size == len(content),
            CompanyDocument.storage_key.is_not(None), CompanyDocument.analysis_status != "failed").limit(1))).scalar_one_or_none()
        if again is not None:
            return {**_doc_view(again), "to_confirm": 0, "already_added": True}
    text = await asyncio.to_thread(company_papers.plain_text, content, filename)
    picture = not company_papers.is_readable(text) and await asyncio.to_thread(company_papers.has_picture, content)

    # Free, but capped per tenant per IST day (429 daily_limit); logged in the ledger with credits_delta=0.
    await credits_svc.record_company_doc_read(
        db, user.tenant_id, get_settings().company_doc_reads_per_day, note=filename[:128]
    )
    doc = CompanyDocument(id=uuid.uuid4(), tenant_id=user.tenant_id, category="other" if auto else category,
                          doc_type="custom" if auto else doc_type, filename=filename, mime_type=mime_type,
                          file_size=len(content), extracted_facts_jsonb={}, analysis_status="processing")
    # The bid file encloses the paper itself, so a paper that could not be kept is not a success.
    try:
        doc.storage_key = make_storage_key(user.tenant_id, doc.id, filename)
        await get_storage_backend().put(doc.storage_key, content, mime_type)
    except Exception as e:
        logger.warning("company_doc_store_failed", doc_id=str(doc.id), error=str(e)[:200])
        raise HTTPException(status_code=503, detail="We could not save this file just now. Nothing was added. Try again in a few minutes.") from e

    db.add(doc)
    await db.flush()
    to_confirm = 0
    if later or picture:
        await jobs.enqueue(db, jobs.KIND_COMPANY_PAPER, {"doc_id": str(doc.id), "auto": auto}, dedupe_key=str(doc.id))
    else:
        if auto:
            doc.doc_type = company_papers.AUTO
        to_confirm = await company_papers.take_in(db, doc, text)
    old_key = await _remove_document(db, user.tenant_id, old) if old is not None else None
    await db.commit()
    jobs.wake()
    await _delete_file(old_key)
    await db.refresh(doc)
    return {**_doc_view(doc), "to_confirm": to_confirm}


class DocumentKindRequest(BaseModel):
    doc_type: str


@router.patch("/documents/{doc_id}")
async def change_document_kind(doc_id: uuid.UUID, body: DocumentKindRequest, db: AsyncSession = Depends(get_db),
                               user: CurrentUser = Depends(get_current_user)):
    """Put a paper under another heading, when it was sorted wrongly."""
    if body.doc_type not in company_papers.CATEGORY:
        raise HTTPException(status_code=422, detail="Choose a kind of paper from the list.")
    doc = await _document(db, user.tenant_id, doc_id)
    if doc.analysis_status == "processing":
        raise HTTPException(status_code=409, detail="We are still reading this paper. Try again in a minute.")
    doc.doc_type, doc.category = body.doc_type, company_papers.CATEGORY[body.doc_type]
    await db.commit()
    return _doc_view(doc)


# ── 7. Details waiting for the user's confirmation ───────────────────

class PendingConfirmRequest(BaseModel):
    fields: dict[str, Any] = Field(default_factory=dict)


async def _pending_fact(db: AsyncSession, tenant_id: uuid.UUID, fact_id: uuid.UUID) -> CompanyFact:
    fact = (await db.execute(select(CompanyFact).where(CompanyFact.id == fact_id, CompanyFact.tenant_id == tenant_id).with_for_update()
                             )).scalar_one_or_none()
    if fact is None or fact.verification_status not in company_facts.READ_STATUSES:
        raise HTTPException(status_code=404, detail="This detail is no longer waiting.")
    return fact


@router.get("/pending")
async def list_pending_details(db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """Details read from documents that the user has not confirmed. They are not used as proof until then."""
    facts = (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == user.tenant_id).order_by(CompanyFact.created_at))).scalars().all()
    sure = {f.id for f in company_facts.sure_ones(facts)}
    names = dict((await db.execute(select(CompanyDocument.id, CompanyDocument.filename).where(CompanyDocument.tenant_id == user.tenant_id))).all())
    saved = company_facts.saved_of(facts)
    return [{**v, "filename": names.get(f.source_doc_id) or v["filename"], "sure": f.id in sure}
            for f in company_facts.waiting(facts) for v in [company_facts.view(f, saved)]]


class ConfirmManyRequest(BaseModel):
    ids: list[uuid.UUID] = Field(..., min_length=1, max_length=200)


@router.post("/pending/confirm-all")
async def confirm_pending_details(body: ConfirmManyRequest, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    """One yes for the details the user has in front of them. One that needs a closer look (incomplete, replacing a saved
    value, or different in two papers) is left waiting."""
    await credits_svc.lock_tenant(db, user.tenant_id)
    facts = (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == user.tenant_id)
                              .order_by(CompanyFact.created_at).with_for_update())).scalars().all()
    wanted, done = set(body.ids), 0
    waiting = sum(f.fact_category == PENDING for f in facts)
    for fact in company_facts.sure_ones(facts):
        if fact.id in wanted:
            try:
                await company_facts.confirm(db, fact)
                done += 1
            except company_facts.NotReady:
                continue
    await db.commit()
    return {"confirmed": done, "waiting": waiting - done}


@router.post("/pending/{fact_id}/confirm")
async def confirm_pending_detail(fact_id: uuid.UUID, body: PendingConfirmRequest, db: AsyncSession = Depends(get_db),
                                 user: CurrentUser = Depends(get_current_user)):
    await credits_svc.lock_tenant(db, user.tenant_id)
    fact = await _pending_fact(db, user.tenant_id, fact_id)
    try:
        row = await company_facts.confirm(db, fact, body.fields)
    except company_facts.NotReady as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await db.commit()
    return {"id": str(row.id), "status": "confirmed"}


@router.post("/pending/{fact_id}/reject")
async def reject_pending_detail(fact_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    await db.delete(await _pending_fact(db, user.tenant_id, fact_id))
    await db.commit()
    return {"id": str(fact_id), "status": "removed"}


@router.delete("/documents/{doc_id}")
async def delete_company_document(
    doc_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Remove a document and the unconfirmed details read from it. What the user confirmed is theirs and stays."""
    key = await _remove_document(db, user.tenant_id, await _document(db, user.tenant_id, doc_id))
    await db.commit()
    await _delete_file(key)
    return {"ok": True, "message": "Company document removed."}


# ── 7. Company Letterhead Studio (Top Header & Bottom Footer) ────────

async def _letterhead(db: AsyncSession, tenant_id: uuid.UUID, change: bool = False) -> CompanyFact | None:
    """The one row that holds the letterhead. `change` keeps other saves out until commit and removes older copies."""
    if change:
        await credits_svc.lock_tenant(db, tenant_id)
    rows = (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == tenant_id, CompanyFact.fact_key == "company_letterhead_config")
                             .order_by(CompanyFact.created_at.desc()))).scalars().all()
    for old in rows[1:] if change else ():
        await db.delete(old)
    return rows[0] if rows else None


@router.get("/letterhead")
async def get_company_letterhead(
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Get tenant's configured Company Letterhead settings & images."""
    fact = await _letterhead(db, user.tenant_id)
    cfg = {**DEFAULT_LETTERHEAD, **(fact.json_payload or {})} if fact else dict(DEFAULT_LETTERHEAD)
    return cfg


@router.put("/letterhead")
async def update_company_letterhead(
    body: LetterheadConfigRequest,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Save Company Letterhead toggle, rules, top header and bottom footer."""
    payload = body.model_dump()
    fact = await _letterhead(db, user.tenant_id, change=True)
    if fact:
        fact.json_payload = payload
        fact.raw_value = f"Letterhead ({'Enabled' if body.enabled else 'Disabled'}, {body.apply_mode})"
        fact.verification_status = "verified"
    else:
        db.add(CompanyFact(
            id=uuid.uuid4(),
            tenant_id=user.tenant_id,
            fact_category="letterhead",
            fact_key="company_letterhead_config",
            raw_value=f"Letterhead ({'Enabled' if body.enabled else 'Disabled'}, {body.apply_mode})",
            json_payload=payload,
            verification_status="verified",
            confidence=1.0,
        ))
    await db.commit()
    return {"ok": True, "letterhead": payload}


@router.post("/letterhead/upload")
async def upload_letterhead_image(
    file: UploadFile = File(...),
    position: str = Form(default="header"),  # "header" | "footer"
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_registered_user),
):
    """
    Upload top header or bottom footer letterhead image (PNG/JPG/WebP/PDF first page).
    Normalized & stored as persistent Data URI in PostgreSQL so it survives container restarts
    and embeds cleanly into generated .DOCX bids & previews.
    """
    if position not in ("header", "footer"):
        raise HTTPException(status_code=400, detail="position must be 'header' or 'footer'")

    content = await file.read(5 * 1024 * 1024 + 1)
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Letterhead image exceeds 5MB limit")

    mime = file.content_type or "image/png"
    filename = (file.filename or "").lower()

    # If user uploads a PDF letterhead page, rasterize top/bottom or full page cleanly via PyMuPDF
    img_bytes = content
    out_mime = mime
    if filename.endswith(".pdf") or mime == "application/pdf":
        try:
            try:
                import pymupdf as fitz
            except ImportError:
                import fitz
            doc = fitz.open(stream=content, filetype="pdf")
            page = doc[0]
            img_bytes = draw_page(page).tobytes("png")
            out_mime = "image/png"
            doc.close()
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Could not convert PDF letterhead to image: {e}")

    # Compress/resize large images safely with Pillow so DB JSONB stays snappy
    try:
        from PIL import Image
        im = open_picture(img_bytes)
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGBA" if im.has_transparency_data else "RGB")  # else a clear background prints black
        max_w = 1400
        if im.width > max_w:
            ratio = max_w / im.width
            im = im.resize((max_w, int(im.height * ratio)), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        if im.mode == "RGBA":
            im.save(buf, format="PNG", optimize=True)
            out_mime = "image/png"
        else:
            im.save(buf, format="JPEG", quality=88, optimize=True)
            out_mime = "image/jpeg"
        img_bytes = buf.getvalue()
    except Exception as e:
        raise HTTPException(status_code=422, detail="We could not open this picture. Use a PNG or JPG image, or a PDF.") from e

    b64 = base64.b64encode(img_bytes).decode("ascii")
    data_url = f"data:{out_mime};base64,{b64}"

    fact = await _letterhead(db, user.tenant_id, change=True)
    cfg = {**DEFAULT_LETTERHEAD, **(fact.json_payload or {})} if fact else dict(DEFAULT_LETTERHEAD)
    cfg["enabled"] = True
    if position == "header":
        cfg["header_mode"] = "image"
        cfg["header_image_data_url"] = data_url
    else:
        cfg["footer_mode"] = "image"
        cfg["footer_image_data_url"] = data_url

    if fact:
        fact.json_payload = cfg
    else:
        db.add(CompanyFact(
            id=uuid.uuid4(),
            tenant_id=user.tenant_id,
            fact_category="letterhead",
            fact_key="company_letterhead_config",
            raw_value="Letterhead Configured",
            json_payload=cfg,
            verification_status="verified",
            confidence=1.0,
        ))

    await db.commit()
    return {"ok": True, "position": position, "data_url": data_url, "letterhead": cfg}
