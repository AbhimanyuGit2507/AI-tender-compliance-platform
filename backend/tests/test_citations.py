"""Deterministic citation verification (app/services/citations.py). Pure Python: no DB, no AI."""
from app.services.citations import (
    RELOCATED, UNVERIFIED, VERIFIED, PageIndex, normalize, verify, verify_fact_citations,
)

PAGES = [
    "NOTICE INVITING TENDER\nName of work: Widening of NH-48",
    "3.2  The bidder shall have an average annual  turnover of\nRs. 5.00 crore during the last three financial years.",
    "4.1 Earnest Money Deposit (EMD): ₹ 9,72,000 to be paid online. Bidders must be pre-\nqualified by CPWD.",
]


def test_normalize_folds_case_space_quotes_and_line_hyphens():
    assert normalize("  The  Bidder’s\n\nTURN-\nover ") == "the bidder's turnover"
    assert normalize(None) == ""


def test_verified_on_cited_page_despite_spacing_and_case():
    c = verify("the bidder shall have an average annual turnover of Rs. 5.00 crore", 2, PAGES)
    assert (c.page_number, c.status) == (2, VERIFIED)


def test_wrong_page_is_relocated_to_the_real_page():
    c = verify("Earnest Money Deposit (EMD)", 1, PAGES)
    assert (c.page_number, c.status) == (3, RELOCATED)


def test_hyphen_split_across_lines_still_matches_both_spellings():
    assert verify("Bidders must be pre-qualified by CPWD", 3, PAGES).status == VERIFIED
    assert verify("Bidders must be prequalified by CPWD", 3, PAGES).status == VERIFIED


def test_paraphrase_is_unverified_and_page_is_dropped():
    c = verify("Turnover of at least five crore rupees is mandatory", 2, PAGES)
    assert (c.page_number, c.status) == (None, UNVERIFIED)


def test_short_or_missing_snippets_never_keep_a_page():
    assert verify("EMD", 3, PAGES) == verify("EMD", 3, PAGES)
    assert verify("EMD", 3, PAGES).page_number is None
    assert verify(None, None, PAGES).status is None  # nothing claimed, nothing to flag
    assert verify(None, 7, PAGES).status == UNVERIFIED
    assert verify("some long enough snippet text", "x", []).page_number is None


def test_fact_citations_verified_and_junk_ignored():
    out = verify_fact_citations({
        "emd": {"page_number": 3, "clause_ref": "4.1", "source_snippet": "Earnest Money Deposit (EMD)"},
        "closing_at": {"page_number": 9, "source_snippet": "bids close on 1 Jan"},
        "junk": "not a dict",
        "empty": {"page_number": 2},
    }, PageIndex(PAGES))
    assert out["emd"] == {"page_number": 3, "clause_ref": "4.1", "source_snippet": "Earnest Money Deposit (EMD)", "status": VERIFIED}
    assert out["closing_at"]["status"] == UNVERIFIED and out["closing_at"]["page_number"] is None
    assert set(out) == {"emd", "closing_at"}
    assert verify_fact_citations(None, PAGES) == {}


# ── Persistence + legacy safety (real local Postgres, no AI) ──

import uuid  # noqa: E402

import pytest  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.core.database import get_session_factory  # noqa: E402
from app.models import Tenant, Tender, TenderRequirement  # noqa: E402
from app.schemas.schemas import ComplianceResultRead, coerce_evidence  # noqa: E402


def test_coerce_evidence_handles_legacy_values():
    assert coerce_evidence(None) == []
    assert coerce_evidence({"a": 1}) == []
    assert coerce_evidence(["3f1c-uuid", {"label": "GSTIN 07AAA"}, {"kind": "x"}]) == [{"kind": "other", "label": "GSTIN 07AAA"}]
    item = ComplianceResultRead(id=uuid.uuid4(), tender_id=uuid.uuid4(), requirement_id=uuid.uuid4(),
                                status="COMPLIANT", evidence=None)
    assert item.evidence == []


@pytest.mark.asyncio
async def test_persist_requirements_stores_only_verified_pages():
    from app.services.ingestion import IngestionEngine

    tenant_id, tender_id = uuid.uuid4(), uuid.uuid4()
    async with get_session_factory()() as db:
        db.add(Tenant(id=tenant_id, name="Cite Infra", plan_tier="free", credit_balance=0))
        await db.flush()
        db.add(Tender(id=tender_id, tenant_id=tenant_id, title="Cited tender", status="ready"))
        await db.flush()
        svc = IngestionEngine(db)
        n = await svc._persist_requirements([
            {"title": "Turnover", "category": "financial", "page_number": 1, "clause_ref": "3.2",
             "exact_snippet": "average annual turnover of Rs. 5.00 crore"},
            {"title": "EMD", "category": "financial", "page_number": 3, "exact_snippet": "Earnest Money Deposit (EMD)"},
            {"title": "Made up", "category": "legal", "page_number": 2, "exact_snippet": "bidder must own a helicopter fleet"},
            "junk",
        ], tenant_id=tenant_id, tender_id=tender_id, doc_id=uuid.uuid4(), pages=PageIndex(PAGES))
        await db.commit()
        assert n == 3
        rows = {r.title: r for r in (await db.execute(
            select(TenderRequirement).where(TenderRequirement.tender_id == tender_id))).scalars()}
    assert (rows["Turnover"].page_number, rows["Turnover"].citation_status, rows["Turnover"].clause_ref) == (2, RELOCATED, "3.2")
    assert (rows["EMD"].page_number, rows["EMD"].citation_status) == (3, VERIFIED)
    assert (rows["Made up"].page_number, rows["Made up"].citation_status) == (None, UNVERIFIED)
