"""
BidKaro — Consolidated Pydantic v2 Schemas for APIs and LLM Structured Outputs
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


# ── Canonical Enums & Literals ───────────────────────────────────────

ComplianceStatus = Literal[
    "COMPLIANT",
    "NON_COMPLIANT",
    "MISSING",
    "NEEDS_REVIEW",
    "UNVERIFIED",
    "NOT_APPLICABLE",
    "EXEMPTION_AVAILABLE",
    "PREFERENCE_AVAILABLE",
    "SUPERSEDED",
    "CONFLICTING",
]

ContractCategory = Literal["Works", "Goods", "Services", "EPC"]

ImpactType = Literal["major", "minor", "deadline_extension", "scope_change", "financial_criteria"]


# ── Auth & Tenant Schemas ────────────────────────────────────────────

class TenantBase(BaseModel):
    name: str = "Default Tenant"
    plan_tier: str = "trial"


class TenantRead(TenantBase):
    id: uuid.UUID
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class UserRegister(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8)
    company_name: str | None = None


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str
    tenant_id: str
    email: str
    is_anonymous: bool


class UserRead(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    email: str
    role: str
    is_anonymous: bool
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


# ── Tender & Document Schemas ────────────────────────────────────────

class TenderDocumentRead(BaseModel):
    id: uuid.UUID
    filename: str
    doc_category: str
    storage_key: str
    is_corrigendum: bool
    processing_status: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class TenderCreate(BaseModel):
    title: str = Field(default="Untitled Tender", max_length=255)
    reference_no: str | None = None
    authority: str | None = None


class TenderSummary(BaseModel):
    title: str
    authority: str
    reference_no: str
    closing_at: str | None = None
    estimated_value_inr: float | None = None
    emd_inr: float | None = None
    pbg_percent: float | None = None
    contract_period_years: float | None = None
    evaluation_type: str | None = None
    red_flag_count: int = 0
    summary_text: str = ""


class TenderRead(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    title: str
    reference_no: str | None
    authority: str | None
    closing_at: datetime | None
    estimated_value_inr: float | None
    emd_inr: float | None
    pbg_percent: float | None
    contract_period_years: float | None
    evaluation_type: str | None
    readiness_score: int
    status: str
    summary_jsonb: dict[str, Any] | None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class TenderDetailResponse(TenderRead):
    documents: list[TenderDocumentRead] = []


# ── Requirement & Compliance Schemas ─────────────────────────────────

class TenderRequirementRead(BaseModel):
    id: uuid.UUID
    tender_id: uuid.UUID
    category: str
    title: str
    exact_snippet: str = ""
    normalized_condition: str | None = None
    comparator: str | None = None
    numeric_value: float | None = None
    unit: str | None = None
    is_mandatory: bool = True
    page_number: int | None = None
    clause_ref: str | None = None
    # verified | relocated | unverified; None = legacy row never checked (services/citations.py)
    citation_status: str | None = None
    cross_refs: list[str] = Field(default_factory=list, alias="cross_refs_jsonb")
    is_superseded: bool = False
    superseded_by_id: uuid.UUID | None = None
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    @field_validator("cross_refs", mode="before")
    @classmethod
    def set_cross_refs(cls, v):
        return v or []

    @field_validator("exact_snippet", mode="before")
    @classmethod
    def set_exact_snippet(cls, v):
        return v or ""


def coerce_evidence(v: Any) -> list[dict[str, Any]]:
    """Evidence that satisfied a requirement ([{kind, label}]). Legacy rows hold NULL, ids or junk: render as []."""
    if not isinstance(v, list):
        return []
    return [
        {"kind": str(e.get("kind") or "other")[:32], "label": str(e["label"])[:200]}
        for e in v if isinstance(e, dict) and e.get("label")
    ]


class PreBidQueryDraft(BaseModel):
    clause_ref: str
    existing_provision: str
    requested_relaxation: str
    justification: str
    page: int | None = None


class ComplianceResultRead(BaseModel):
    id: uuid.UUID
    tender_id: uuid.UUID
    requirement_id: uuid.UUID
    status: ComplianceStatus
    company_value_display: str | None = None
    deterministic_pass: bool | None = None
    rationale: str | None = None
    pre_bid_query_draft: PreBidQueryDraft | None = None
    requirement: TenderRequirementRead | None = None
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    # {kind, kind_label, need, have, shortfall {text, amount_inr}, how_to_fix, basis, confirmable, citation}
    details: dict[str, Any] | None = None
    user_answer: dict[str, Any] | None = None
    model_config = ConfigDict(from_attributes=True)

    @field_validator("evidence", mode="before")
    @classmethod
    def set_evidence(cls, v):
        return coerce_evidence(v)


class ComplianceMatrixResponse(BaseModel):
    tender_id: uuid.UUID
    readiness_score: int
    total_requirements: int
    compliant_count: int
    non_compliant_count: int
    missing_count: int
    disqualification_blockers: list[ComplianceResultRead]
    items: list[ComplianceResultRead]
    eligibility_verdict: str = "PROFILE_INCOMPLETE"
    profile_completeness_pct: int = 0
    disqualification_reasons: list[str] = []
    missing_profile_docs: list[str] = []
    analyzed_company_docs: list[dict[str, Any]] = []
    math_checks: dict[str, Any] = {}
    credit_guard_active: bool = False
    decision: dict[str, Any] | None = None      # go / no-go summary (services/verdict.decision)
    path: list[dict[str, Any]] = []             # what settles each failed or open condition
    routes: list[dict[str, Any]] = []           # joint venture, relief, pre-bid question: what this tender allows
    needs_recheck: bool = False                 # saved results are older than the papers or the tender


# ── Corrigendum Schemas ──────────────────────────────────────────────

class CorrigendumChangeRead(BaseModel):
    id: uuid.UUID
    tender_id: uuid.UUID
    corrigendum_doc_id: uuid.UUID | None = None
    target_req_id: uuid.UUID | None = None
    field_name: str
    original_text: str
    updated_text: str
    impact_type: ImpactType
    impact_summary: str | None = None
    page_number: int | None = None
    citation_status: str | None = None
    field_key: str | None = None
    old_value_jsonb: Any | None = None
    new_value_jsonb: Any | None = None
    status: str = "pending"
    applied_at: datetime | None = None
    created_at: datetime
    # For the screen: the tender detail this sets, its value before and after, and whether the user must type the new one
    field_label: str | None = None
    field_kind: Literal["date", "money", "days", "years"] | None = None
    old_display: str | None = None
    new_display: str | None = None
    needs_value: bool = False
    removes_condition: bool = False
    cancels_tender: bool = False
    model_config = ConfigDict(from_attributes=True)


# ── BOQ Schemas ──────────────────────────────────────────────────────

class BOQItemRead(BaseModel):
    id: uuid.UUID
    tender_id: uuid.UUID
    item_no: str | None
    description: str
    unit: str | None
    quantity: float | None
    estimated_rate: float | None
    quoted_rate: float | None = None
    amount: float | None
    remarks: str | None
    is_modified_by_corrigendum: bool = False
    is_heading: bool = False            # a row that only groups the rows below it
    quoted_amount: str | None = None    # exact, two decimals
    rate_per: int = 1                   # 100 when the rate is for 100 units
    model_config = ConfigDict(from_attributes=True)


class BOQSummaryResponse(BaseModel):
    tender_id: uuid.UUID
    total_items: int
    total_estimated_amount: float
    total_quoted_amount: float = 0.0
    variance_pct: float | None = None
    items: list[BOQItemRead]
    price: dict = {}     # services/bidpack/boq_pricing.compute
    pricing: dict = {}   # what the user chose and entered
    updated: int | None = None


# ── RAG & Copilot Schemas ────────────────────────────────────────────

class Citation(BaseModel):
    id: str
    page_number: int | None
    clause_ref: str | None
    section_path: str | None
    doc_id: str | None
    rrf_score: float
    content_preview: str
    cross_refs: list[str] = []


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=2000)
    top_k: int = Field(default=6, ge=1, le=20)
    include_superseded: bool = False


class QueryResponse(BaseModel):
    answer: str
    citations: list[Citation]
    suggested_actions: list[str] = []
    model_id: str
    cost_inr: float
    latency_ms: int


class ChatMessageRead(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    citations: list[Citation] = []
    suggested_actions: list[str] = []
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


# ── Company Fact & Profile Schemas ───────────────────────────────────

class CompanyFactBase(BaseModel):
    fact_category: str  # financial | experience | certification | registration | legal
    fact_key: str       # turnover_fy2023 | net_worth | similar_work_proj1 | iso_9001
    raw_value: str
    numeric_value: float | None = None
    json_payload: dict[str, Any] | None = None
    valid_from: datetime | None = None
    valid_until: datetime | None = None


class CompanyFactCreate(CompanyFactBase):
    pass


class CompanyFactRead(CompanyFactBase):
    id: uuid.UUID
    tenant_id: uuid.UUID
    source_type: str = "manual"
    source_doc_id: uuid.UUID | None = None
    verification_status: str = "unverified"
    confidence: float = 1.0
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


# ── Generation & Document Compilation Schemas ────────────────────────

class DocumentGenerateRequest(BaseModel):
    doc_type: str = Field(..., description="e.g. cover_letter, non_blacklisting, tech_methodology, qc_plan, hse_plan")
    selected_requirements: list[uuid.UUID] = []
    custom_instructions: str | None = None
    custom_fields: dict[str, str] = Field(default_factory=dict)
    without_papers: bool = False  # the user was told that the company details are empty and wants the file anyway


class AuditFinding(BaseModel):
    clause_ref: str
    issue: str
    severity: Literal["critical", "warning", "info"]
    resolution: str


class GeneratedDocumentRead(BaseModel):
    id: uuid.UUID
    tender_id: uuid.UUID
    doc_type: str
    version_num: int
    sections: dict[str, Any]
    docx_storage_key: str | None
    audit_findings: list[AuditFinding] = []
    status: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


# ── Plans & Credit Ledger Schemas ────────────────────────────────────

class PlanTier(BaseModel):
    tier_id: str
    name: str
    price_inr: int
    tender_credits: int
    credits: int | None = None
    badge: str | None = None
    effective_per_tender: int | None = None
    is_popular: bool = False
    validity_days: int | None = None
    language_pack: bool = False  # sized for tenders in Indian languages, whose stages cost 20% more
    alerts: dict[str, int | None] | None = None  # {searches (null: all), days of every morning}: services/credits.py
    features: list[str]


class CreditBalanceResponse(BaseModel):
    tenant_id: uuid.UUID
    plan_tier: str
    available_credits: int
    total_ai_spend_inr: float
    costs: dict[str, int] = {}
    daily_free_available: bool = False
    company_doc_reads_used: int = 0
    company_doc_reads_limit: int = 0
    expires_at: str | None = None  # when the first credits run out, and how many of them are unused
    expiring_credits: int = 0
    annual_pass: dict = {}  # {"active": bool, "expires_at": str | None}
    language_costs: dict[str, int] = {}  # the stages of a tender in an Indian language, "read" with its extra
    welcome_credits_waiting: int = 0  # given once this person confirms their email
    credits_owed: int = 0  # spent credits of payments that were refunded or disputed


class LedgerItem(BaseModel):
    id: str
    created_at: str | None
    tender_id: str | None
    tender_title: str | None
    operation_type: str
    stage: str | None  # read | eligibility | bid_file | question
    kind: str  # charge | free | refund | topup | bonus | adjustment | reversal | expiry | transfer
    delta: int
    reason: str | None
    balance_after: int


class LedgerPage(BaseModel):
    items: list[LedgerItem]
    total: int
    page: int
    page_size: int
