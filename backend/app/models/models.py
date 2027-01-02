"""
BidKaro — Consolidated 14-Table SQLAlchemy 2.x Models
All tables use UUID PKs. Every user-data table carries tenant_id for isolation.
pgvector, tsvector, and GIN indexes are declared here and created via Alembic.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


# ── Helpers ─────────────────────────────────────────────────────────

def _uuid() -> uuid.UUID:
    return uuid.uuid4()


def _now() -> datetime:
    return datetime.utcnow()


# ════════════════════════════════════════════════════════════════════
# TABLE 1 — tenants
# ════════════════════════════════════════════════════════════════════

class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    plan_tier: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="free"
    )  # "free" | "starter" | "pro" | "enterprise"
    credit_balance: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    suspension_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    account_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A company added by someone who already has one shares that first company's free allowances (daily read,
    # trial imports). NULL: this company has its own.
    allowance_tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    # relationships
    users: Mapped[list[User]] = relationship("User", back_populates="tenant")
    tenders: Mapped[list[Tender]] = relationship("Tender", back_populates="tenant")

    __table_args__ = (CheckConstraint("credit_balance >= 0", name="ck_tenants_balance_nonneg"),)


# ════════════════════════════════════════════════════════════════════
# TABLE 2 — users
# ════════════════════════════════════════════════════════════════════

class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    email: Mapped[str | None] = mapped_column(String(320), unique=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="owner"
    )  # platform role: "admin" | "superadmin" open /admin. The role inside a company is in tenant_memberships.
    is_anonymous: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # True only after OTP verification or a Google login with email_verified
    email_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # OAuth Google Subject / ID
    google_id: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True, index=True)
    # anonymous session_id for pre-signup session migration
    anon_session_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # Onboarding wizard completion flag
    onboarding_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # Display name / full name
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Brevo Opt-In & Email Subscriptions
    # Marketing needs a clear yes (services/messages/consent.py); alerts the person set up are on.
    marketing_opt_in: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false", default=False)
    tender_alerts_opt_in: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    newsletter_opt_in: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false", default=False)
    opt_in_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    whatsapp_phone: Mapped[str | None] = mapped_column(String(24), nullable=True)
    whatsapp_opt_in: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false", default=False)
    preferred_language: Mapped[str] = mapped_column(String(16), nullable=False, server_default="en", default="en")
    # Set when the number sent us START from its own phone; a live provider writes only to verified numbers.
    whatsapp_verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Choices beyond the columns above (services/messages/prefs.py): {"deadlines": {"email": true}, "closing_days": [7,3,1,0]}
    message_prefs: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}", default=dict)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # JWT claim `tv` must equal this. Logout and password reset increment it (revokes every token).
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0", default=0)
    weekly_summary_opt_in: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true", default=True)
    # The workspace this person used last; sign-in opens it again while they are still a member.
    last_tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    tenant: Mapped[Tenant] = relationship("Tenant", back_populates="users")

    __table_args__ = (
        Index("ix_users_tenant", "tenant_id"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 3 — parsed_artifacts  (GLOBAL SHA-256 deduplication cache)
# ════════════════════════════════════════════════════════════════════

class ParsedArtifact(Base):
    __tablename__ = "parsed_artifacts"

    file_sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Full Intermediate Representation: list of PageIR dicts
    document_ir_jsonb: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Extracted high-level metadata (title, authority, dates, etc.)
    extracted_metadata_jsonb: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # The read is reused only when it covered every page and was made by the same prompts and schema.
    reader_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false", default=False)
    # Lexical sieve score per page (cached for reuse)
    page_scores_jsonb: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


# ════════════════════════════════════════════════════════════════════
# TABLE 4 — tenders
# ════════════════════════════════════════════════════════════════════

class Tender(Base):
    __tablename__ = "tenders"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    reference_no: Mapped[str | None] = mapped_column(String(128), nullable=True)
    authority: Mapped[str | None] = mapped_column(String(255), nullable=True)
    closing_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    estimated_value_inr: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    emd_inr: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    pbg_percent: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    contract_period_years: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    evaluation_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    readiness_score: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    status: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="pending"
    )  # "pending" | "processing" | "ready" | "error"
    # Cached summary for the Tender Copilot Workspace top strip
    summary_jsonb: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Bid pipeline (business stage, independent of processing `status`)
    bid_stage: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="new"
    )  # "new" | "reviewing" | "preparing" | "submitted" | "won" | "lost" | "dropped"
    bid_stage_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # {"rank": "L1", "our_quote_inr": ..., "winning_quote_inr": ...}
    outcome_jsonb: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # The language the notice is read in, and the question about it (services/tender_language.py); NULL = English
    language_jsonb: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    assigned_to_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    review_status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="draft", default="draft")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )

    tenant: Mapped[Tenant] = relationship("Tenant", back_populates="tenders")
    documents: Mapped[list[TenderDocument]] = relationship(
        "TenderDocument", back_populates="tender"
    )
    requirements: Mapped[list[TenderRequirement]] = relationship(
        "TenderRequirement", back_populates="tender"
    )

    __table_args__ = (
        Index("ix_tenders_tenant", "tenant_id"),
        Index("ix_tenders_closing", "closing_at"),
        Index("ix_tenders_tenant_stage", "tenant_id", "bid_stage"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 5 — tender_documents
# ════════════════════════════════════════════════════════════════════

class TenderDocument(Base):
    __tablename__ = "tender_documents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    tender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), nullable=False
    )
    file_sha256: Mapped[str] = mapped_column(
        String(64), ForeignKey("parsed_artifacts.file_sha256"), nullable=True
    )
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    doc_category: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="tender"
    )  # "nit" | "technical" | "financial" | "boq" | "annexure" | "corrigendum" | "prebid" | "company"
    storage_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    version_num: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    is_corrigendum: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    processing_status: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="queued"
    )  # "queued" | "processing" | "done" | "error"
    processing_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    tender: Mapped[Tender] = relationship("Tender", back_populates="documents")
    artifact: Mapped[ParsedArtifact | None] = relationship("ParsedArtifact")

    __table_args__ = (
        Index("ix_tender_docs_tender", "tender_id"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 6 — tender_requirements
# ════════════════════════════════════════════════════════════════════

class TextTranslation(Base):
    """One sentence of a company's results in another language, translated once. It can hold their figures, so it goes with them."""
    __tablename__ = "text_translations"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    text_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    language: Mapped[str] = mapped_column(String(12), primary_key=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class TenderRequirement(Base):
    __tablename__ = "tender_requirements"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    tender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), nullable=False
    )
    category: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # "financial" | "technical" | "legal" | "experience" | "certificate" | "other"
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    exact_snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    # LLM-normalized version of the condition
    normalized_condition: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Comparator for deterministic checks: "gte" | "lte" | "eq" | "contains" | "date_valid"
    comparator: Mapped[str | None] = mapped_column(String(32), nullable=True)
    numeric_value: Mapped[float | None] = mapped_column(Numeric(18, 4), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_mandatory: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    source_doc_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    clause_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Deterministic snippet-on-page check (services/citations.py): verified | relocated | unverified; NULL = legacy
    citation_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # A clause quoted in an Indian language, in English; the eligibility rules read this. NULL for an English clause
    meaning_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Outgoing cross-references extracted during chunking
    cross_refs_jsonb: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    is_superseded: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    superseded_by_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    tender: Mapped[Tender] = relationship("Tender", back_populates="requirements")
    compliance_results: Mapped[list[ComplianceResult]] = relationship(
        "ComplianceResult", back_populates="requirement"
    )

    __table_args__ = (
        Index("ix_req_tender", "tender_id"),
        Index("ix_tender_requirements_doc", "source_doc_id"),
        Index("ix_req_tenant", "tenant_id"),
        Index("ix_req_clause", "clause_ref", postgresql_using="gin",
              postgresql_ops={"clause_ref": "gin_trgm_ops"}),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 7 — corrigendum_changes
# ════════════════════════════════════════════════════════════════════

class CorrigendumChange(Base):
    __tablename__ = "corrigendum_changes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    tender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), nullable=False
    )
    corrigendum_doc_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    target_req_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    field_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    original_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    impact_type: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )  # "deadline_change" | "requirement_relaxed" | "requirement_added" | "boq_change" | "other"
    impact_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Where the new text is in the corrigendum (services/citations.py statuses)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    citation_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Tender field the change sets ("closing_at", "emd_inr", ...), with its value before and after
    field_key: Mapped[str | None] = mapped_column(String(48), nullable=True)
    old_value_jsonb: Mapped[Any | None] = mapped_column(JSONB, nullable=True)
    new_value_jsonb: Mapped[Any | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")  # pending | applied | dismissed
    applied_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (Index("ix_corrigendum_tender", "tender_id"),)


# ════════════════════════════════════════════════════════════════════
# TABLE 8 — boq_items
# ════════════════════════════════════════════════════════════════════

class BOQItem(Base):
    __tablename__ = "boq_items"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    tender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), nullable=False
    )
    doc_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    item_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    unit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    quantity: Mapped[float | None] = mapped_column(Numeric(18, 4), nullable=True)
    estimated_rate: Mapped[float | None] = mapped_column(Numeric(18, 4), nullable=True)
    quoted_rate: Mapped[float | None] = mapped_column(Numeric(18, 4), nullable=True)
    amount: Mapped[float | None] = mapped_column(Numeric(18, 4), nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_modified_by_corrigendum: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (Index("ix_boq_tender", "tender_id"),)


# ════════════════════════════════════════════════════════════════════
# TABLE 9 — knowledge_chunks  (the RAG vector store)
# ════════════════════════════════════════════════════════════════════

class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    tender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), nullable=False
    )
    doc_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    section_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    clause_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # Built in Python (services/search_text.py) so that Hindi words and clause numbers stay whole
    search_vector: Mapped[Any | None] = mapped_column(TSVECTOR, nullable=True)
    # pgvector embedding — dim set by EMBEDDING_DIM setting
    embedding: Mapped[Any | None] = mapped_column(Vector(384), nullable=True)
    # Outgoing cross-refs: list of clause_refs this chunk references
    cross_refs_jsonb: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # Normalized bounding box [x0, y0, x1, y1] (0.0 to 1.0)
    bbox_jsonb: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    is_superseded: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (
        Index("ix_chunks_tender", "tender_id"),
        Index("ix_knowledge_chunks_doc", "doc_id"),
        Index("ix_chunks_tenant", "tenant_id"),
        # GIN index on tsvector for full-text search
        Index("ix_chunks_fts", "search_vector", postgresql_using="gin"),
        # HNSW index on embedding for fast ANN search
        Index(
            "ix_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        # pg_trgm index on clause_ref for fuzzy matching
        Index(
            "ix_chunks_clause_trgm",
            "clause_ref",
            postgresql_using="gin",
            postgresql_ops={"clause_ref": "gin_trgm_ops"},
        ),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 10 — company_facts
# ════════════════════════════════════════════════════════════════════

class CompanyFact(Base):
    __tablename__ = "company_facts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    fact_category: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # "turnover" | "net_worth" | "project" | "certificate" | "legal" | "contact"
    fact_key: Mapped[str] = mapped_column(String(128), nullable=False)
    raw_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    numeric_value: Mapped[float | None] = mapped_column(Numeric(18, 4), nullable=True)
    json_payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    source_type: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )  # "manual" | "extracted" | "imported"
    source_doc_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="unverified"
    )  # "unverified" | "pending" | "verified" | "rejected"
    confidence: Mapped[float | None] = mapped_column(Numeric(4, 3), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (
        Index("ix_facts_tenant_category", "tenant_id", "fact_category"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 11 — compliance_results
# ════════════════════════════════════════════════════════════════════

class ComplianceResult(Base):
    __tablename__ = "compliance_results"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    tender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), nullable=False
    )
    requirement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tender_requirements.id", ondelete="CASCADE"), nullable=False
    )
    # 10 canonical compliance states
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="unverified"
    )
    # Human-readable display of the company's matching value
    company_value_display: Mapped[str | None] = mapped_column(Text, nullable=True)
    # UUIDs of company_facts records used to reach this conclusion
    matched_fact_ids_jsonb: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # True = computed deterministically by code; False = LLM judgment call
    deterministic_pass: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    pre_bid_query_draft: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Typed result (services/requirement_rules.Evaluation.details): kind, need, have, shortfall, how_to_fix, citation
    details_jsonb: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # The user's own answer to a condition no paper can settle: {answer: meets|does_not_meet, by, at}
    user_answer_jsonb: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    requirement: Mapped[TenderRequirement] = relationship(
        "TenderRequirement", back_populates="compliance_results"
    )

    __table_args__ = (
        Index("ix_compliance_tender", "tender_id"),
        Index("ix_compliance_results_requirement", "requirement_id"),
        Index("ix_compliance_tenant_req", "tenant_id", "requirement_id"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 12 — conversations_and_messages
# ════════════════════════════════════════════════════════════════════

class ConversationMessage(Base):
    __tablename__ = "conversations_and_messages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    tender_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # "user" | "assistant" | "system"
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # "en" | "hi" | "hinglish"
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Assistant messages: False when the documents did not hold an answer (those are never charged)
    answered: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Assistant messages: "HIGH" (proven), "MEDIUM" (compare with the tender's words) or "LOW" (part of it was cut)
    confidence: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # Source citations: [{page_number, clause_ref, snippet, doc_id, bbox}]
    citations_jsonb: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # Follow-up questions shown below the answer
    suggested_actions_jsonb: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # Sliding window conversation summary (stored on assistant messages)
    rolling_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (
        Index("ix_messages_tenant_tender", "tenant_id", "tender_id"),
        Index("ix_messages_created", "created_at"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 13 — generated_documents
# ════════════════════════════════════════════════════════════════════

class GeneratedDocument(Base):
    __tablename__ = "generated_documents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    tender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), nullable=False
    )
    doc_type: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # "cover_letter" | "technical_proposal" | "boq" | "undertaking" | "full_bid"
    version_num: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    # {section_id: {title, content, status, action_required_placeholders}}
    sections_jsonb: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Storage key of the compiled .docx file
    docx_storage_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # Two-layer audit findings
    audit_findings_jsonb: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="draft"
    )  # "draft" | "generating" | "ready" | "error"
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (Index("ix_gendocs_tender", "tender_id"),)


# ════════════════════════════════════════════════════════════════════
# TABLE 14 — credit_ledger_and_ai_runs
# ════════════════════════════════════════════════════════════════════

class StoredFile(Base):
    """A file kept in Postgres (storage backend "db"): survives container restarts, unlike the local disk."""

    __tablename__ = "stored_files"

    key: Mapped[str] = mapped_column(String(512), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False, default="application/octet-stream")
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)


class FeedTender(Base):
    """One live tender as the provider returned it, shared by all tenants so each is billed once per TTL."""

    __tablename__ = "feed_tenders"

    irn: Mapped[str] = mapped_column(String(40), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)


class CreditLedgerEntry(Base):
    __tablename__ = "credit_ledger_and_ai_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    # FK is NOT VALID in production (0005): enforced for new rows, legacy orphans reported by reconciliation.
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT", name="fk_ledger_tenant"), nullable=False
    )
    tender_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    operation_type: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # "signup_bonus" | "plan_purchase" | "ingestion" | "rag_query" | "compliance" | "bid_generate" | "audit"
    # Negative = debit, Positive = credit
    credits_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    # Prevents duplicate charges on retry
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    # AI run metadata (null for plan purchases / manual credits)
    model_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_inr: Mapped[float | None] = mapped_column(Numeric(10, 4), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Credit expiration date (null for consumed debits, timestamp for grants)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    # Why the row exists (admin adjustments, refunds, repairs) and who made it (admin user), 0005.
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (
        Index("ix_ledger_tenant", "tenant_id"),
        Index("ix_ledger_created", "created_at"),
        Index("ix_ledger_tenant_tender", "tenant_id", "tender_id"),
    )


class LedgerReconciliationRun(Base):
    """One nightly wallet-vs-ledger check (0005). details_jsonb: [{tenant_id, balance, ledger_sum, diff}]."""
    __tablename__ = "ledger_reconciliation_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid,
                                          server_default=func.gen_random_uuid())
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tenants_checked: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    mismatches: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    orphan_rows: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    details_jsonb: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))


# ════════════════════════════════════════════════════════════════════
# TABLE 15 — audit_logs  (Enterprise Security & SOC 2 Compliance Trail)
# ════════════════════════════════════════════════════════════════════

class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    action: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # "auth.login", "auth.otp_verify", "auth.google_login", "tender.upload", "compliance.override", "credits.top_up", "vault.update"
    resource_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    details_jsonb: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (
        Index("ix_audit_tenant_created", "tenant_id", "created_at"),
        Index("ix_audit_action", "action"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 16 — email_logs  (Transactional Email Delivery History)
# ════════════════════════════════════════════════════════════════════

class EmailLog(Base):
    __tablename__ = "email_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    recipient_email: Mapped[str] = mapped_column(String(320), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    template_type: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # "otp" | "welcome" | "low_credits" | "credit_expiry" | "tender_ready"
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="sent"
    )  # "sent" | "delivered" | "failed" | "dev_fallback" | "bounced" | "complained" | "held_out" (kept back to compare)
    brevo_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What the email is about (e.g. a Razorpay order id for a receipt); unique per template when set (0005).
    related_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    # From Brevo's webhook (api/messages.py). An open made by a mail program on its own is not counted.
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    clicked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        Index("ix_email_logs_message_id", "brevo_message_id"),
        Index("ix_email_recipient", "recipient_email"),
        Index("ix_email_template", "template_type"),
        Index("ix_email_created", "created_at"),
        Index("uq_email_logs_receipt_order", "template_type", "related_id", unique=True,
              postgresql_where=text("related_id IS NOT NULL")),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 17 — system_settings (Dynamic Platform Parameters & Economics)
# ════════════════════════════════════════════════════════════════════

class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    category: Mapped[str] = mapped_column(String(32), server_default="general")
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)


# ════════════════════════════════════════════════════════════════════
# TABLE 18 — subscription_plans (Live Outcome-Oriented Tender Packs)
# ════════════════════════════════════════════════════════════════════

class SubscriptionPlan(Base):
    __tablename__ = "subscription_plans"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # "single_pack", "growth_pack", "pro_contractor"
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    badge: Mapped[str | None] = mapped_column(String(64), nullable=True)
    price_inr: Mapped[float] = mapped_column(Float, nullable=False)
    credits: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_per_tender: Mapped[str | None] = mapped_column(String(64), nullable=True)
    features: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    is_popular: Mapped[bool] = mapped_column(Boolean, server_default="false")
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true")
    sort_order: Mapped[int] = mapped_column(Integer, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


# ════════════════════════════════════════════════════════════════════
# TABLE 19 — newsletter_subscribers (Brevo Lead & Opt-In Captures)
# ════════════════════════════════════════════════════════════════════

class NewsletterSubscriber(Base):
    __tablename__ = "newsletter_subscribers"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    company: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    opt_in_source: Mapped[str] = mapped_column(String(64), nullable=False, server_default="landing_page")
    brevo_contact_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, onupdate=func.now())

    __table_args__ = (
        Index("ix_newsletter_active", "is_active"),
        Index("ix_newsletter_created", "created_at"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 20 — company_documents (AI-Analyzed Tendering Profile Docs)
# ════════════════════════════════════════════════════════════════════

class CompanyDocument(Base):
    __tablename__ = "company_documents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(64), nullable=False)
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_facts_jsonb: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    analysis_status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="analyzed")
    analysis_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    expiry_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    storage_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)  # the file itself, for the bid pack
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (
        Index("ix_company_docs_tenant_cat", "tenant_id", "category"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 21 — payment_orders (Authoritative Razorpay Order -> Credit Binding)
# ════════════════════════════════════════════════════════════════════

class PaymentOrder(Base):
    __tablename__ = "payment_orders"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    plan_id: Mapped[str] = mapped_column(String(64), nullable=False)
    plan_name: Mapped[str] = mapped_column(String(128), nullable=False)
    order_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    payment_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    receipt: Mapped[str] = mapped_column(String(64), nullable=False)
    invoice_no: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    amount_inr: Mapped[int] = mapped_column(Integer, nullable=False)
    credits_to_grant: Mapped[int] = mapped_column(Integer, nullable=False)
    validity_days: Mapped[int] = mapped_column(Integer, nullable=False, server_default="365")
    currency: Mapped[str] = mapped_column(String(8), nullable=False, server_default="INR")
    mode: Mapped[str] = mapped_column(String(24), nullable=False, server_default="razorpay")
    payment_method: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="created")
    buyer_gstin: Mapped[str | None] = mapped_column(String(32), nullable=True)
    buyer_company: Mapped[str | None] = mapped_column(String(255), nullable=True)
    metadata_jsonb: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        Index("ix_payment_orders_tenant_status", "tenant_id", "status"),
        Index("ix_payment_orders_created", "created_at"),
    )



# ════════════════════════════════════════════════════════════════════
# TABLE 22 — jobs (durable background job queue; see app/services/jobs.py)
# ════════════════════════════════════════════════════════════════════

class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="queued"
    )  # "queued" | "running" | "done" | "failed"
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="3")
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Idempotency: one in-flight job per (kind, dedupe_key); NULL keys never collide.
    dedupe_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("kind", "dedupe_key", name="uq_jobs_kind_dedupe"),
        Index("ix_jobs_status_run_after", "status", "run_after"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 23 — saved_searches (Find-page filters + daily email digest)
# ════════════════════════════════════════════════════════════════════

class SavedSearch(Base):
    __tablename__ = "saved_searches"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    # Find-page keys: q, state, category, closing, value, fit, sort (all strings)
    filters: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    email_digest: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true", default=True)
    whatsapp: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false", default=False)
    frequency: Mapped[str] = mapped_column(String(8), nullable=False, server_default="daily", default="daily")  # twice | daily | weekly
    last_match_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Matches the last digest found; served as the "N new" badge so listing searches costs no feed call.
    new_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The last matches themselves (at most 10), for the answer to NEW on WhatsApp: {irn, title, value, closing, closing_at}
    last_matches: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # IRNs already sent in a digest (last 500)
    seen_irns: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]", default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), default=_now, onupdate=_now
    )

    __table_args__ = (
        Index("ix_saved_searches_tenant", "tenant_id"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 24 — instruments (EMD / bank guarantee ledger)
# ════════════════════════════════════════════════════════════════════

INSTRUMENT_KINDS = ("emd", "bg", "pbg", "bsd")
INSTRUMENT_MODES = ("online", "dd", "bg", "fdr", "exempt")
INSTRUMENT_STATUSES = ("active", "refund_due", "refunded", "forfeited", "released")


class Instrument(Base):
    __tablename__ = "instruments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    tender_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    mode: Mapped[str] = mapped_column(String(8), nullable=False)
    amount_inr: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)
    reference_no: Mapped[str | None] = mapped_column(String(128), nullable=True)
    bank: Mapped[str | None] = mapped_column(String(128), nullable=True)
    issued_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    expires_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="active", default="active")
    # When `status` last changed (drives the "follow up the refund" reminder).
    status_changed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When the department must return the money, and where the tender says so. NULL: not stated.
    refund_due_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    refund_rule: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), default=_now, onupdate=_now
    )

    __table_args__ = (
        CheckConstraint("kind IN ('emd','bg','pbg','bsd')", name="ck_instruments_kind"),
        CheckConstraint("mode IN ('online','dd','bg','fdr','exempt')", name="ck_instruments_mode"),
        CheckConstraint("status IN ('active','refund_due','refunded','forfeited','released')",
                        name="ck_instruments_status"),
        CheckConstraint("amount_inr >= 0", name="ck_instruments_amount"),
        Index("ix_instruments_tenant_status", "tenant_id", "status"),
        Index("ix_instruments_tender", "tender_id"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 25 — notifications (in-app reminders; user_id NULL = whole tenant)
# ════════════════════════════════════════════════════════════════════

class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    link: Mapped[str] = mapped_column(String(255), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(255), nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Set once the reminder email went out; rows still NULL are retried on the next run (0005).
    emailed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)

    __table_args__ = (
        UniqueConstraint("tenant_id", "dedupe_key", name="uq_notifications_tenant_dedupe"),
        Index("ix_notifications_tenant_created", "tenant_id", "created_at"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 26 — blog_posts (public blog managed from Admin panel)
# ════════════════════════════════════════════════════════════════════

class BlogPost(Base):
    __tablename__ = "blog_posts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    slug: Mapped[str] = mapped_column(String(180), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="Tender Guides")
    cover_image_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    author_name: Mapped[str] = mapped_column(String(120), nullable=False, default="BidBharo Team")
    read_time_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), default=_now, onupdate=_now
    )

    __table_args__ = (
        CheckConstraint("status IN ('draft', 'published')", name="ck_blog_posts_status"),
        Index("ix_blog_posts_status_published", "status", "published_at"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 27 — llm_calls (live AI & ITR API cost telemetry per call)
# ════════════════════════════════════════════════════════════════════

class LLMCall(Base):
    __tablename__ = "llm_calls"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    tender_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    operation_type: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    tier: Mapped[str] = mapped_column(String(24), nullable=False, default="tier1")
    provider: Mapped[str] = mapped_column(String(48), nullable=False, default="unknown")
    model_id: Mapped[str] = mapped_column(String(128), nullable=False, default="unknown")
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_inr: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    baseline_cost_inr: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    downgraded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    downgrade_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now, index=True)

    __table_args__ = (
        Index("ix_llm_calls_tender_created", "tender_id", "created_at"),
        Index("ix_llm_calls_op_created", "operation_type", "created_at"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 29 — whatsapp_logs (pluggable WhatsApp delivery & dry-run audit)
# ════════════════════════════════════════════════════════════════════

class WhatsAppLog(Base):
    __tablename__ = "whatsapp_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    recipient_phone: Mapped[str] = mapped_column(String(24), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, server_default="disabled")
    template_name: Mapped[str] = mapped_column(String(80), nullable=False)
    language: Mapped[str] = mapped_column(String(16), nullable=False, server_default="en")
    params_jsonb: Mapped[list | dict | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="simulated")  # simulated | sent | failed
    provider_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    related_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now, index=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        Index("ix_whatsapp_logs_message_id", "provider_message_id"),
        Index("ix_whatsapp_logs_template_created", "template_name", "created_at"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 30 — email_campaigns (Admin broadcast & newsletter history)
# ════════════════════════════════════════════════════════════════════

class EmailCampaign(Base):
    __tablename__ = "email_campaigns"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    segment: Mapped[str] = mapped_column(String(64), nullable=False, server_default="newsletter")
    total_recipients: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sent_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="sent")
    # Sent by the composer once per draft: a repeated request resumes this campaign instead of starting another.
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True, index=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now, index=True)
    channel: Mapped[str] = mapped_column(String(12), nullable=False, server_default="email", default="email")  # email | whatsapp
    badge: Mapped[str] = mapped_column(String(40), nullable=False, server_default="Announcement", default="Announcement")
    cta_label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    cta_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Narrows the segment: {"state": "maharashtra", "category": "works"}
    audience: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}", default=dict)
    holdout_pct: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0", default=0)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # UTC
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class CampaignMember(Base):
    """Who a campaign is for, fixed when it starts: a repeat continues it, and the people kept back can be compared."""

    __tablename__ = "campaign_members"

    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("email_campaigns.id", ondelete="CASCADE"), primary_key=True)
    address: Mapped[str] = mapped_column(String(320), primary_key=True)  # email or phone
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="waiting", default="waiting")
    # waiting | sent | failed | skipped | held_out
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class EmailSuppression(Base):
    """Addresses that bounced for good or marked us as spam: no alert, reminder or marketing goes there again."""

    __tablename__ = "email_suppressions"

    email: Mapped[str] = mapped_column(String(320), primary_key=True)
    reason: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)


class ConsentEvent(Base):
    """Every yes and no to messages: who, for what, when, from where and the words they saw. Never updated."""

    __tablename__ = "consent_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    address: Mapped[str | None] = mapped_column(String(320), nullable=True, index=True)
    purpose: Mapped[str] = mapped_column(String(24), nullable=False)
    channel: Mapped[str] = mapped_column(String(12), nullable=False)
    granted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    wording: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)


class AlertUse(Base):
    """Searches that the alerts of a company with a pack ran (services/credits.py: alert_plans)."""

    __tablename__ = "alert_uses"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    searches: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)

    __table_args__ = (Index("ix_alert_uses_tenant", "tenant_id"),)


class TenderWatch(Base):
    """"Remind me": a listed tender someone follows without buying anything."""

    __tablename__ = "tender_watches"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    irn: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    buyer: Mapped[str | None] = mapped_column(String(300), nullable=True)
    value_inr: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    emd_inr: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    closing_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # Indian time, like tenders.closing_at
    prebid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)

    __table_args__ = (
        UniqueConstraint("user_id", "tenant_id", "irn", name="uq_tender_watch"),
        Index("ix_tender_watches_closing", "closing_at"),
        Index("ix_tender_watches_tenant", "tenant_id"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 31 — market_intel_cache (24h Postgres cache for ITR L1/AOC API)
# ════════════════════════════════════════════════════════════════════

class MarketIntelCache(Base):
    __tablename__ = "market_intel_cache"

    cache_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    payload_jsonb: Mapped[dict] = mapped_column(JSONB, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now, index=True)


# ════════════════════════════════════════════════════════════════════
# TABLE 32 — tender_comments (internal team notes & review sign-off)
# ════════════════════════════════════════════════════════════════════

class TenderComment(Base):
    __tablename__ = "tender_comments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    tender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    author_name: Mapped[str] = mapped_column(String(128), nullable=False, server_default="Team Member")
    clause_ref: Mapped[str | None] = mapped_column(String(80), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)

    __table_args__ = (
        Index("ix_tender_comments_tender_created", "tender_id", "created_at"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 33 — tenant_memberships (who works in which company, and as what)
# ════════════════════════════════════════════════════════════════════

class TenantMembership(Base):
    __tablename__ = "tenant_memberships"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)

    __table_args__ = (
        UniqueConstraint("user_id", "tenant_id", name="uq_tenant_memberships_user_tenant"),
        CheckConstraint("role IN ('owner','admin','member','viewer')", name="ck_tenant_memberships_role"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 34 — tenant_invites (only the hash of the emailed token is stored)
# ════════════════════════════════════════════════════════════════════

class TenantInvite(Base):
    __tablename__ = "tenant_invites"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    invited_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)

    __table_args__ = (
        CheckConstraint("role IN ('admin','member','viewer')", name="ck_tenant_invites_role"),
        Index("uq_tenant_invites_open", "tenant_id", "email", unique=True,
              postgresql_where=text("accepted_at IS NULL AND revoked_at IS NULL")),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 35 — tenant_entitlements (what a pass gives beyond credits, until when)
# ════════════════════════════════════════════════════════════════════

class TenantEntitlement(Base):
    __tablename__ = "tenant_entitlements"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)  # "unlimited_alerts"
    order_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)


# ════════════════════════════════════════════════════════════════════
# TABLE 36 — payment_reversals (refunds and disputes, once per gateway id)
# ════════════════════════════════════════════════════════════════════

class PaymentReversal(Base):
    __tablename__ = "payment_reversals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    provider_ref: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)  # rfnd_... or disp_...
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    payment_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    # pending: arrived before the payment was credited. applied: credits taken. restored: given back (dispute won).
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    credits_taken: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0", default=0)
    credits_owed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0", default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now, onupdate=_now)

    __table_args__ = (
        CheckConstraint("kind IN ('refund','dispute')", name="ck_payment_reversals_kind"),
        CheckConstraint("status IN ('pending','applied','restored')", name="ck_payment_reversals_status"),
    )


# ════════════════════════════════════════════════════════════════════
# TABLE 37 — webhook_receipts (each provider message is handled once)
# ════════════════════════════════════════════════════════════════════

class WebhookReceipt(Base):
    __tablename__ = "webhook_receipts"

    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(190), primary_key=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)


class ClosedAccount(Base):
    """An account its owner deleted: only a code made from the email (services/account_close.py), kept for a year."""

    __tablename__ = "closed_accounts"

    email_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    closed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)


# ════════════════════════════════════════════════════════════════════
# TABLE 38 — instrument_events (timeline of one EMD or guarantee)
# ════════════════════════════════════════════════════════════════════

class InstrumentEvent(Base):
    __tablename__ = "instrument_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    instrument_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)  # "created" | "status" | "letter"
    detail: Mapped[str] = mapped_column(String(64), nullable=False)  # the new status, or the letter type
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)

    __table_args__ = (Index("ix_instrument_events_instrument", "instrument_id", "created_at"),)


# ════════════════════════════════════════════════════════════════════
# TABLE 39 — verdict_feedback (was our verdict right, once the result is known)
# ════════════════════════════════════════════════════════════════════

class VerdictFeedback(Base):
    __tablename__ = "verdict_feedback"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    tender_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), nullable=False, unique=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    was_right: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # The clauses we judged at that time: [{"category", "status", "wrong"}]
    clauses_jsonb: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now, onupdate=_now)


# ════════════════════════════════════════════════════════════════════
# TABLES 40-41 — bid_packs (one per tender) and the final files the user uploads into it
# ════════════════════════════════════════════════════════════════════

class BidPack(Base):
    __tablename__ = "bid_packs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    # Read from the tender when the pack was made: covers, forms, asks, rules, facts used, change basis
    sources_jsonb: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    answers_jsonb: Mapped[dict | None] = mapped_column(JSONB, nullable=True)   # blank key -> what the user typed
    options_jsonb: Mapped[dict | None] = mapped_column(JSONB, nullable=True)   # signed off, left out, JV, MSE claim
    pricing_jsonb: Mapped[dict | None] = mapped_column(JSONB, nullable=True)   # rate basis, percentage, own costs
    compiled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), default=_now, onupdate=_now
    )


class BidPackFile(Base):
    __tablename__ = "bid_pack_files"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    item_id: Mapped[str | None] = mapped_column(String(80), nullable=True)  # the pack paper it replaces; NULL = extra
    cover_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    storage_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    text_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), default=_now)
