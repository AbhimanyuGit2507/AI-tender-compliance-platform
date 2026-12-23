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

import base64
import io
import json
import re
import uuid
from datetime import datetime
from typing import Any

import structlog
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models import CompanyDocument, CompanyFact, CreditLedgerEntry, Tenant
from app.schemas.schemas import CompanyFactCreate, CompanyFactRead
from app.services import credits as credits_svc
from app.services.llm_router import LLMTier, get_llm_router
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
    is_startup: bool | None = None
    startup_reg_no: str | None = None
    registration_year: int | None = None
    turnovers: list[TurnoverItem] | None = None
    max_turnover_a: float | None = None
    active_commitments_b: float | None = None
    net_worth: float | None = None
    solvency_inr: float | None = None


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
    completion_year: int = Field(default=2024)
    category: str | None = "Infrastructure & Civil"


class CertificateCreateRequest(BaseModel):
    name: str = Field(..., min_length=2)
    issuer: str | None = None
    valid_from: datetime | None = None
    valid_until: datetime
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
    registration_year = 2018
    max_turnover_a = 0.0
    active_commitments_b = 0.0
    net_worth = 0.0
    solvency_inr = 0.0
    onboarding_completed = False

    turnovers_dict: dict[int, float] = {}
    projects: list[dict[str, Any]] = []
    certificates: list[dict[str, Any]] = []

    for f in facts:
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
            msme_reg_no = f.raw_value
        elif key in ("startup", "dpiit"):
            is_startup = True
            startup_reg_no = f.raw_value
        elif key == "registration_year" and f.numeric_value:
            registration_year = int(f.numeric_value)
        elif key == "max_turnover_a" and f.numeric_value:
            max_turnover_a = float(f.numeric_value)
        elif key == "active_commitments_b" and f.numeric_value:
            active_commitments_b = float(f.numeric_value)
        elif key == "net_worth" and f.numeric_value:
            net_worth = float(f.numeric_value)
        elif key == "solvency_inr" and f.numeric_value:
            solvency_inr = float(f.numeric_value)
        elif key == "onboarding_completed":
            onboarding_completed = True
        elif cat in ("financial", "turnover") and "turnover" in key and f.numeric_value:
            year = f.json_payload.get("year", 2024) if f.json_payload else 2024
            turnovers_dict[year] = float(f.numeric_value)
        elif cat in ("experience", "project") and f.numeric_value:
            payload = f.json_payload or {}
            projects.append({
                "id": str(f.id),
                "name": payload.get("name") or f.fact_key,
                "client": payload.get("client") or "Public Sector Client",
                "value_inr": float(f.numeric_value),
                "completion_year": payload.get("completion_year") or 2024,
                "category": payload.get("category") or "Infrastructure",
                "raw_value": f.raw_value,
            })
        elif cat == "certification" and f.valid_until:
            payload = f.json_payload or {}
            certificates.append({
                "id": str(f.id),
                "name": f.fact_key,
                "issuer": payload.get("issuer") or "Accredited Registrar",
                "valid_from": f.valid_from.isoformat() if f.valid_from else None,
                "expiry_date": f.valid_until.isoformat(),
                "doc_ref": payload.get("doc_ref") or "CERT-VERIFIED",
            })

    # Fetch uploaded CompanyDocument records
    docs_res = await db.execute(
        select(CompanyDocument)
        .where(CompanyDocument.tenant_id == user.tenant_id)
        .order_by(CompanyDocument.created_at.desc())
    )
    company_docs = docs_res.scalars().all()
    docs_list = [
        {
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
        for d in company_docs
    ]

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
        "is_startup": is_startup,
        "startup_reg_no": startup_reg_no,
        "registration_year": registration_year,
        "turnovers": turnover_list,
        "max_turnover_a": max_turnover_a,
        "active_commitments_b": active_commitments_b,
        "net_worth": net_worth,
        "solvency_inr": solvency_inr,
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

    if body.company_name:
        tenant.name = body.company_name.strip()

    async def _upsert_fact(category: str, key: str, raw: str | None, num: float | None = None, payload: dict | None = None):
        res = await db.execute(
            select(CompanyFact).where(
                CompanyFact.tenant_id == user.tenant_id,
                CompanyFact.fact_key == key,
            )
        )
        fact = res.scalar_one_or_none()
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
            reg_val = body.msme_reg_no or "UDYAM-VERIFIED"
            await _upsert_fact("registration", "udyam", reg_val)
        else:
            await db.execute(
                delete(CompanyFact).where(
                    CompanyFact.tenant_id == user.tenant_id,
                    CompanyFact.fact_key.in_(["udyam", "msme"]),
                )
            )

    if body.is_startup is not None:
        if body.is_startup:
            s_val = body.startup_reg_no or "DPIIT-VERIFIED"
            await _upsert_fact("registration", "startup", s_val)
        else:
            await db.execute(
                delete(CompanyFact).where(
                    CompanyFact.tenant_id == user.tenant_id,
                    CompanyFact.fact_key.in_(["startup", "dpiit"]),
                )
            )

    if body.registration_year:
        await _upsert_fact("registration", "registration_year", str(body.registration_year), float(body.registration_year))

    if body.max_turnover_a is not None:
        await _upsert_fact("financial", "max_turnover_a", f"₹{body.max_turnover_a / 1e7:.2f} Cr", body.max_turnover_a)
    if body.active_commitments_b is not None:
        await _upsert_fact("financial", "active_commitments_b", f"₹{body.active_commitments_b / 1e7:.2f} Cr", body.active_commitments_b)
    if body.net_worth is not None:
        await _upsert_fact("financial", "net_worth", f"₹{body.net_worth / 1e7:.2f} Cr", body.net_worth)
    if body.solvency_inr is not None:
        await _upsert_fact("financial", "solvency_inr", f"₹{body.solvency_inr / 1e7:.2f} Cr", body.solvency_inr)

    # Upsert turnovers
    if body.turnovers:
        for t in body.turnovers:
            key = f"turnover_fy{t.year}"
            raw = f"Turnover FY {t.year}: ₹{t.value_inr / 1_00_00_000:.2f} Cr"
            payload = {"year": t.year, "value_inr": t.value_inr}
            await _upsert_fact("financial", key, raw, t.value_inr, payload)

    # Mark onboarding complete
    await _upsert_fact("onboarding", "onboarding_completed", "Completed", 1.0)

    await db.commit()
    logger.info("company_vault_updated", tenant_id=str(user.tenant_id))
    return {"status": "success", "message": "Company Vault successfully updated."}


# ── 2. Project Sub-Resource Endpoints ────────────────────────────────

@router.post("/projects", status_code=status.HTTP_201_CREATED)
async def add_company_project(
    body: ProjectCreateRequest,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Add a completed project to the Company Vault (directly feeds 1x80/2x50/3x40 checks)."""
    fact = CompanyFact(
        id=uuid.uuid4(),
        tenant_id=user.tenant_id,
        fact_category="project",
        fact_key=body.name.strip(),
        raw_value=f"{body.name} for {body.client} (₹{body.value_inr / 1_00_00_000:.2f} Cr, {body.completion_year})",
        numeric_value=body.value_inr,
        json_payload={
            "name": body.name.strip(),
            "client": body.client.strip(),
            "value_inr": body.value_inr,
            "completion_year": body.completion_year,
            "category": body.category,
        },
        verification_status="verified",
        confidence=1.0,
    )
    db.add(fact)
    await db.commit()
    await db.refresh(fact)
    logger.info("company_project_added", project_id=str(fact.id), name=body.name)
    return {
        "id": str(fact.id),
        "name": body.name,
        "client": body.client,
        "value_inr": body.value_inr,
        "completion_year": body.completion_year,
        "category": body.category,
    }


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
        fact_key=body.name.strip(),
        raw_value=f"{body.name} (Valid until {body.valid_until.strftime('%d-%b-%Y')})",
        valid_from=body.valid_from,
        valid_until=body.valid_until,
        json_payload={
            "name": body.name.strip(),
            "issuer": body.issuer or "Accredited Body",
            "doc_ref": body.doc_ref or "CERT-VERIFIED",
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
        "expiry_date": body.valid_until.isoformat(),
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
        )
    )
    fact = existing_res.scalar_one_or_none()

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
    user: CurrentUser = Depends(get_current_user),
):
    """'Drop Old Bid to Auto-Fill Profile': AI auto-extraction from past bids."""
    content = await file.read()
    if len(content) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds 25MB limit")
    # Free, but capped per tenant per IST day (429 daily_limit); logged in the ledger with credits_delta=0.
    await credits_svc.record_company_doc_read(
        db, user.tenant_id, get_settings().company_doc_reads_per_day, note=(file.filename or "")[:128]
    )

    text_excerpt = ""
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(stream=content, filetype="pdf")
        pages_text = [page.get_text() for page in doc[:15]]
        text_excerpt = "\n".join(pages_text)
    except Exception:
        text_excerpt = content[:50000].decode("utf-8", errors="ignore")

    router_svc = get_llm_router()
    prompt = f"""You are an Indian procurement data extraction specialist.
Analyze this submitted bid document excerpt and extract structured company credentials.
Format strictly as a JSON object with keys:
- "company_name": string
- "turnover": list of {{"year": int, "value_inr": float}}
- "past_projects": list of {{"name": string, "client": string, "value_inr": float, "completion_year": int}}
- "certificates": list of {{"name": string, "valid_until": "YYYY-MM-DD" or null}}
- "registrations": list of {{"type": "GSTIN"|"PAN"|"UDYAM"|"CIN", "number": string}}

Document text:
{text_excerpt[:12000]}"""

    extracted_facts = []
    try:
        resp = await router_svc.generate(
            tier=LLMTier.TIER_1_FAST_TEXT,
            prompt=prompt,
            system_prompt="Return only valid parseable JSON. Do not hallucinate credentials not present in the document.",
            response_json=True,
            max_tokens=2000,
        )

        import json
        clean_json_str = resp.text.strip()
        if "```json" in clean_json_str:
            clean_json_str = clean_json_str.split("```json")[1].split("```")[0].strip()
        parsed = json.loads(clean_json_str)

        for p in parsed.get("past_projects", []):
            fact = CompanyFact(
                id=uuid.uuid4(),
                tenant_id=user.tenant_id,
                fact_category="project",
                fact_key=p.get("name", "Past Project"),
                raw_value=f"{p.get('name')} for {p.get('client')} — ₹{p.get('value_inr', 0):,.2f}",
                numeric_value=p.get("value_inr"),
                json_payload=p,
                source_type="old_bid_ai_extracted",
                verification_status="unverified",
                confidence=0.85,
            )
            db.add(fact)
            extracted_facts.append(fact)

        for t in parsed.get("turnover", []):
            fact = CompanyFact(
                id=uuid.uuid4(),
                tenant_id=user.tenant_id,
                fact_category="financial",
                fact_key=f"turnover_fy{t.get('year')}",
                raw_value=f"Annual Turnover FY{t.get('year')}: ₹{t.get('value_inr', 0):,.2f}",
                numeric_value=t.get("value_inr"),
                json_payload=t,
                source_type="old_bid_ai_extracted",
                verification_status="unverified",
                confidence=0.90,
            )
            db.add(fact)
            extracted_facts.append(fact)

        for c in parsed.get("certificates", []):
            exp_date = None
            if c.get("valid_until"):
                try:
                    exp_date = datetime.strptime(c["valid_until"], "%Y-%m-%d")
                except Exception:
                    pass
            fact = CompanyFact(
                id=uuid.uuid4(),
                tenant_id=user.tenant_id,
                fact_category="certification",
                fact_key=c.get("name", "Certification"),
                raw_value=c.get("name", "Certification"),
                valid_until=exp_date,
                json_payload=c,
                source_type="old_bid_ai_extracted",
                verification_status="unverified",
                confidence=0.88,
            )
            db.add(fact)
            extracted_facts.append(fact)

        await db.commit()

    except Exception as e:
        logger.warning("old_bid_extraction_partial", error=str(e))

    return {
        "status": "success",
        "extracted_candidate_facts_count": len(extracted_facts),
        "message": f"Successfully extracted {len(extracted_facts)} candidate facts. Please review and confirm in your Company Profile.",
    }


# ── 6. AI-Analyzed Company Documents Library ─────────────────────────

def _extract_company_text_from_bytes(content: bytes, filename: str) -> str:
    """Extract text from PDF, DOCX, or plain text file safely."""
    ext = (filename or "").lower().rsplit(".", 1)[-1] if "." in (filename or "") else ""
    if ext == "pdf":
        try:
            try:
                import pymupdf as fitz
            except ImportError:
                import fitz
            doc = fitz.open(stream=content, filetype="pdf")
            text = "\n".join(page.get_text("text") for page in doc[:15])
            doc.close()
            return text
        except Exception:
            pass
    elif ext in ("docx",):
        try:
            from docx import Document
            doc = Document(io.BytesIO(content))
            return "\n".join(p.text for p in doc.paragraphs if p.text.strip())
        except Exception:
            pass
    return content[:50000].decode("utf-8", errors="ignore")


def _regex_extract_company_facts(text: str, doc_type: str, filename: str) -> dict[str, Any]:
    """Deterministic Indian statutory & financial fallback extractor."""
    out: dict[str, Any] = {}
    if not text:
        return out

    # GSTIN pattern: 2 digits + 10 char PAN + 1 + Z + 1
    m_gst = re.search(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b", text)
    if m_gst:
        out["gstin"] = m_gst.group(1)

    # PAN pattern
    m_pan = re.search(r"\b([A-Z]{5}\d{4}[A-Z])\b", text)
    if m_pan:
        out["pan"] = m_pan.group(1)

    # UDYAM pattern
    m_udyam = re.search(r"\b(UDYAM-[A-Z]{2}-\d{2}-\d{7})\b", text, re.IGNORECASE)
    if m_udyam:
        out["msme_reg_no"] = m_udyam.group(1).upper()

    # Turnover / Solvency / Net Worth amounts in Cr or Lakhs
    m_turn = re.search(r"(?:turnover|gross\s*receipts)[^\d\n]{0,40}([\d\.,]+)\s*(Crore|Cr|Lakh|Lac)", text, re.IGNORECASE)
    if m_turn or doc_type in ("ca_turnover_cert", "audited_balance_sheet"):
        if m_turn:
            num = float(m_turn.group(1).replace(",", ""))
            mul = 1e7 if "cr" in m_turn.group(2).lower() else 1e5
            out["turnover_inr"] = num * mul

    m_solv = re.search(r"solven(?:cy|t)[^\d\n]{0,40}([\d\.,]+)\s*(Crore|Cr|Lakh|Lac)", text, re.IGNORECASE)
    if m_solv:
        num = float(m_solv.group(1).replace(",", ""))
        mul = 1e7 if "cr" in m_solv.group(2).lower() else 1e5
        out["solvency_inr"] = num * mul

    m_nw = re.search(r"net\s*worth[^\d\n]{0,40}([\d\.,]+)\s*(Crore|Cr|Lakh|Lac)", text, re.IGNORECASE)
    if m_nw:
        num = float(m_nw.group(1).replace(",", ""))
        mul = 1e7 if "cr" in m_nw.group(2).lower() else 1e5
        out["net_worth_inr"] = num * mul

    if doc_type in ("work_order", "completion_cert", "similar_work_summary"):
        m_val = re.search(r"(?:contract|work|completion|award|order)\s*(?:value|cost|amount)[^\d\n]{0,30}([\d\.,]+)\s*(Crore|Cr|Lakh|Lac)", text, re.IGNORECASE)
        if m_val:
            num = float(m_val.group(1).replace(",", ""))
            mul = 1e7 if "cr" in m_val.group(2).lower() else 1e5
            out["project_value_inr"] = num * mul

    return out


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
    docs = res.scalars().all()
    return [
        {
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
        for d in docs
    ]


@router.post("/documents", status_code=status.HTTP_201_CREATED)
async def upload_and_analyze_company_document(
    file: UploadFile = File(...),
    category: str = Form(default="registration_identity"),
    doc_type: str = Form(default="custom"),
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """
    Upload any Company Profile document (Registration, Financial, Work Experience, Certification).
    AI automatically extracts key structured parameters (GSTIN, PAN, Udyam, Turnovers, Projects,
    Solvency, Certificate Validities) and persists them directly into CompanyFact & CompanyDocument.
    """
    content = await file.read()
    if len(content) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds 25MB limit")
    # Free, but capped per tenant per IST day (429 daily_limit); logged in the ledger with credits_delta=0.
    await credits_svc.record_company_doc_read(
        db, user.tenant_id, get_settings().company_doc_reads_per_day, note=(file.filename or "")[:128]
    )

    filename = file.filename or "company_document"
    mime_type = file.content_type or "application/octet-stream"
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""

    text_content = ""
    if ext in ("png", "jpg", "jpeg", "webp"):
        try:
            router_svc = get_llm_router()
            text_content = await router_svc.ocr_page(
                content,
                prompt="Extract all text, registration numbers (GSTIN/PAN/Udyam), rupee amounts, dates, and company details from this document.",
            )
        except Exception as e:
            logger.debug("company_doc_image_ocr_skipped", error=str(e))
            text_content = f"Uploaded image credential: {filename}"
    else:
        text_content = _extract_company_text_from_bytes(content, filename)

    extracted: dict[str, Any] = _regex_extract_company_facts(text_content, doc_type, filename)
    analysis_summary = f"Analyzed {filename} ({doc_type.replace('_', ' ').title()})"
    expiry_dt: datetime | None = None

    # Tier 1 LLM Structured Company Credential Extraction
    if text_content and len(text_content.strip()) > 30:
        try:
            router_svc = get_llm_router()
            prompt = f"""Extract structured Indian procurement credentials from this uploaded company document ({doc_type}).
Return strictly JSON with optional keys:
{{
  "summary": "1 concise sentence summarizing what this document certifies",
  "company_name": string or null,
  "gstin": string or null,
  "pan": string or null,
  "msme_reg_no": string or null,
  "signatory_name": string or null,
  "turnover_years": [{{"year": 2025, "value_inr": 50000000}}],
  "max_turnover_a_inr": float in Rupees or null,
  "net_worth_inr": float in Rupees or null,
  "solvency_inr": float in Rupees or null,
  "projects": [{{"name": string, "client": string, "value_inr": float in Rupees, "completion_year": 2024}}],
  "certificate_name": string or null,
  "issuer": string or null,
  "valid_until": "YYYY-MM-DD" or null
}}

TEXT:
{text_content[:10000]}"""
            resp = await router_svc.complete(
                tier=LLMTier.FAST_TEXT,
                messages=[{"role": "user", "content": prompt}],
                tenant_id=user.tenant_id,
                operation_type="company_doc_extraction",
                max_tokens=1500,
                temperature=0.0,
            )
            raw_txt = (resp.content or "").strip()
            s_idx = raw_txt.find("{")
            e_idx = raw_txt.rfind("}")
            if s_idx != -1 and e_idx != -1:
                parsed = json.loads(raw_txt[s_idx : e_idx + 1])
                if isinstance(parsed, dict):
                    for k, v in parsed.items():
                        if v is not None and v != "":
                            extracted[k] = v
                    if parsed.get("summary"):
                        analysis_summary = str(parsed["summary"])
        except Exception as e:
            logger.debug("company_doc_llm_fallback_used", error=str(e))

    doc_record = CompanyDocument(
        id=uuid.uuid4(),
        tenant_id=user.tenant_id,
        category=category,
        doc_type=doc_type,
        filename=filename,
        mime_type=mime_type,
        file_size=len(content),
        extracted_text=(text_content or "")[:20000],
        extracted_facts_jsonb=extracted,
        analysis_status="analyzed",
        analysis_summary=analysis_summary,
    )

    # Keep the file itself: the bid pack encloses it. A storage failure must not lose the facts just read.
    try:
        storage_key = make_storage_key(user.tenant_id, doc_record.id, filename)
        await get_storage_backend().put(storage_key, content, mime_type)
        doc_record.storage_key = storage_key
    except Exception as e:
        logger.warning("company_doc_store_failed", doc_id=str(doc_record.id), error=str(e)[:200])

    if extracted.get("valid_until"):
        try:
            expiry_dt = datetime.strptime(str(extracted["valid_until"])[:10], "%Y-%m-%d")
            doc_record.expiry_date = expiry_dt
        except Exception:
            pass

    db.add(doc_record)
    await db.flush()

    async def _upsert_fact_from_doc(cat: str, key: str, raw: str, num: float | None = None, payload: dict | None = None, exp: datetime | None = None):
        res = await db.execute(
            select(CompanyFact).where(
                CompanyFact.tenant_id == user.tenant_id,
                CompanyFact.fact_key == key,
            )
        )
        existing = res.scalar_one_or_none()
        if existing:
            existing.fact_category = cat
            existing.raw_value = raw
            if num is not None:
                existing.numeric_value = num
            if payload:
                existing.json_payload = payload
            if exp:
                existing.valid_until = exp
            existing.source_type = "document_ai_extracted"
            existing.source_doc_id = doc_record.id
            existing.verification_status = "verified"
            existing.confidence = 0.95
        else:
            db.add(CompanyFact(
                id=uuid.uuid4(),
                tenant_id=user.tenant_id,
                fact_category=cat,
                fact_key=key,
                raw_value=raw,
                numeric_value=num,
                json_payload=payload,
                valid_until=exp,
                source_type="document_ai_extracted",
                source_doc_id=doc_record.id,
                verification_status="verified",
                confidence=0.95,
            ))

    # Sync extracted fields into CompanyFact automatically
    if extracted.get("gstin"):
        await _upsert_fact_from_doc("registration", "gstin", str(extracted["gstin"]).upper())
    if extracted.get("pan"):
        await _upsert_fact_from_doc("registration", "pan", str(extracted["pan"]).upper())
    if extracted.get("msme_reg_no"):
        await _upsert_fact_from_doc("registration", "udyam", str(extracted["msme_reg_no"]).upper())
    if extracted.get("signatory_name"):
        await _upsert_fact_from_doc("registration", "signatory_name", str(extracted["signatory_name"]))

    # Turnovers
    if isinstance(extracted.get("turnover_years"), list):
        for ty in extracted["turnover_years"]:
            if isinstance(ty, dict) and ty.get("value_inr"):
                yr = int(ty.get("year") or 2025)
                val = float(ty["value_inr"])
                if 0 < val < 50000:
                    val *= 1e7
                await _upsert_fact_from_doc("financial", f"turnover_fy{yr}", f"Turnover FY{yr}: ₹{val / 1e7:.2f} Cr", val, {"year": yr, "value_inr": val})
    elif extracted.get("turnover_inr"):
        val = float(extracted["turnover_inr"])
        if 0 < val < 50000:
            val *= 1e7
        await _upsert_fact_from_doc("financial", "turnover_fy2025", f"Turnover FY2025: ₹{val / 1e7:.2f} Cr", val, {"year": 2025, "value_inr": val})

    if extracted.get("max_turnover_a_inr"):
        val = float(extracted["max_turnover_a_inr"])
        if 0 < val < 50000:
            val *= 1e7
        await _upsert_fact_from_doc("financial", "max_turnover_a", f"₹{val / 1e7:.2f} Cr", val)

    if extracted.get("net_worth_inr"):
        val = float(extracted["net_worth_inr"])
        if 0 < val < 50000:
            val *= 1e7
        await _upsert_fact_from_doc("financial", "net_worth", f"₹{val / 1e7:.2f} Cr", val)

    if extracted.get("solvency_inr"):
        val = float(extracted["solvency_inr"])
        if 0 < val < 50000:
            val *= 1e7
        await _upsert_fact_from_doc("financial", "solvency_inr", f"₹{val / 1e7:.2f} Cr", val)

    # Past Projects
    proj_list = extracted.get("projects") if isinstance(extracted.get("projects"), list) else []
    if not proj_list and extracted.get("project_value_inr"):
        proj_list = [{
            "name": filename.rsplit(".", 1)[0].replace("_", " "),
            "client": "Government / PSU Client",
            "value_inr": float(extracted["project_value_inr"]),
            "completion_year": 2024,
        }]
    for p in proj_list:
        if isinstance(p, dict) and p.get("name") and p.get("value_inr"):
            pval = float(p["value_inr"])
            if 0 < pval < 50000:
                pval *= 1e7
            db.add(CompanyFact(
                id=uuid.uuid4(),
                tenant_id=user.tenant_id,
                fact_category="project",
                fact_key=str(p["name"])[:120],
                raw_value=f"{p['name']} ({p.get('client', 'Client')}, ₹{pval / 1e7:.2f} Cr)",
                numeric_value=pval,
                json_payload={
                    "name": p["name"],
                    "client": p.get("client") or "Public Authority",
                    "value_inr": pval,
                    "completion_year": int(p.get("completion_year") or 2024),
                    "category": "Executed Work",
                },
                source_type="document_ai_extracted",
                source_doc_id=doc_record.id,
                verification_status="verified",
                confidence=0.92,
            ))

    # Certificates
    if category == "certifications_licenses" or extracted.get("certificate_name"):
        cert_name = str(extracted.get("certificate_name") or doc_type.replace("_", " ").title())[:120]
        cert_exp = expiry_dt or datetime(2028, 3, 31)
        await _upsert_fact_from_doc(
            "certification",
            cert_name,
            f"{cert_name} (Valid until {cert_exp.strftime('%d-%b-%Y')})",
            None,
            {"name": cert_name, "issuer": extracted.get("issuer") or "Accredited Body", "doc_ref": filename},
            cert_exp,
        )

    await db.commit()
    await db.refresh(doc_record)

    return {
        "id": str(doc_record.id),
        "category": doc_record.category,
        "doc_type": doc_record.doc_type,
        "filename": doc_record.filename,
        "analysis_status": doc_record.analysis_status,
        "analysis_summary": doc_record.analysis_summary,
        "extracted_facts": doc_record.extracted_facts_jsonb,
        "expiry_date": doc_record.expiry_date.isoformat() if doc_record.expiry_date else None,
        "created_at": doc_record.created_at.isoformat(),
    }


@router.delete("/documents/{doc_id}")
async def delete_company_document(
    doc_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Remove an uploaded company profile document and its extracted facts."""
    res = await db.execute(
        select(CompanyDocument).where(
            CompanyDocument.id == doc_id,
            CompanyDocument.tenant_id == user.tenant_id,
        )
    )
    doc_rec = res.scalar_one_or_none()
    if not doc_rec:
        raise HTTPException(status_code=404, detail="Document not found")

    await db.execute(
        delete(CompanyFact).where(
            CompanyFact.tenant_id == user.tenant_id,
            CompanyFact.source_doc_id == doc_id,
        )
    )
    storage_key = doc_rec.storage_key
    await db.delete(doc_rec)
    await db.commit()
    if storage_key:
        try:
            await get_storage_backend().delete(storage_key)
        except Exception as e:
            logger.warning("company_doc_file_delete_failed", doc_id=str(doc_id), error=str(e)[:200])
    return {"ok": True, "message": "Company document removed."}


# ── 7. Company Letterhead Studio (Top Header & Bottom Footer) ────────

@router.get("/letterhead")
async def get_company_letterhead(
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Get tenant's configured Company Letterhead settings & images."""
    res = await db.execute(
        select(CompanyFact).where(
            CompanyFact.tenant_id == user.tenant_id,
            CompanyFact.fact_key == "company_letterhead_config",
        )
    )
    fact = res.scalar_one_or_none()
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
    res = await db.execute(
        select(CompanyFact).where(
            CompanyFact.tenant_id == user.tenant_id,
            CompanyFact.fact_key == "company_letterhead_config",
        )
    )
    fact = res.scalar_one_or_none()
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
    user: CurrentUser = Depends(get_current_user),
):
    """
    Upload top header or bottom footer letterhead image (PNG/JPG/WebP/PDF first page).
    Normalized & stored as persistent Data URI in PostgreSQL so it survives container restarts
    and embeds cleanly into generated .DOCX bids & previews.
    """
    if position not in ("header", "footer"):
        raise HTTPException(status_code=400, detail="position must be 'header' or 'footer'")

    content = await file.read()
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
            pix = page.get_pixmap(dpi=150, alpha=False)
            img_bytes = pix.tobytes("png")
            out_mime = "image/png"
            doc.close()
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Could not convert PDF letterhead to image: {e}")

    # Compress/resize large images safely with Pillow so DB JSONB stays snappy
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(img_bytes))
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGB")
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
    except Exception:
        pass

    b64 = base64.b64encode(img_bytes).decode("ascii")
    data_url = f"data:{out_mime};base64,{b64}"

    res = await db.execute(
        select(CompanyFact).where(
            CompanyFact.tenant_id == user.tenant_id,
            CompanyFact.fact_key == "company_letterhead_config",
        )
    )
    fact = res.scalar_one_or_none()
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
