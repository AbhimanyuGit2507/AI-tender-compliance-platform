"""A4/A5: requirements are routed by category (not title substrings); NIT-driven similar work; unified MSE rule;
no invented thresholds; unverified company facts and unverified citations are never proof."""
from __future__ import annotations

import uuid
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.services.compliance_rules import (
    Relaxation,
    company_msme_category,
    emd_exemption_outcome,
    mse_emd_outcome,
    nit_mse_emd_relaxation,
    route_requirement,
)
from app.services.requirement_rules import evaluate
from app.services.verdict import make_context


def req(title, category, numeric_value=None, unit=None, snippet=None, citation_status="verified"):
    return SimpleNamespace(id=uuid.uuid4(), title=title, category=category, numeric_value=numeric_value, unit=unit,
                           exact_snippet=snippet or title, clause_ref=None, is_mandatory=True,
                           citation_status=citation_status)


def fact(category, key, raw=None, num=None, payload=None, status="verified", valid_until=None):
    return SimpleNamespace(fact_category=category, fact_key=key, raw_value=raw, numeric_value=num,
                           json_payload=payload, verification_status=status, valid_until=valid_until)


def tender(category="Works", authority="PWD Maharashtra", est=10_00_00_000, emd=10_00_000):
    return SimpleNamespace(estimated_value_inr=est, emd_inr=emd, contract_period_years=1, authority=authority,
                           closing_at=datetime(2027, 1, 15), readiness_score=0,
                           summary_jsonb={"tender_category": category})


def rel(kind, value):
    return Relaxation(kind=kind, value=value)


def evaluate_one(r, facts=(), t=None, reqs=None):
    t = t or tender()
    ctx, everything = make_context(t, reqs or [r], list(facts), [])
    return evaluate(r, ctx, everything)


# ── routing ───────────────────────────────────────────────────────────

def test_company_registration_not_routed_to_pan():
    assert route_requirement(req("Company registration with CPWD Class I", "legal")) == "registration"


def test_personnel_experience_not_similar_work():
    assert route_requirement(req("Graduate engineer with 5 years experience", "technical")) == "personnel"


@pytest.mark.parametrize("title,cat,route", [
    ("Average annual turnover", "financial", "turnover"),
    ("Net worth", "financial", "net_worth"),
    ("Bank solvency certificate", "financial", "solvency"),
    ("Bid capacity (2AN - B)", "financial", "bid_capacity"),
    ("Similar works completed", "experience", "similar_work"),
    ("Earnest Money Deposit", "financial", "emd"),
    ("ISO 9001 certificate", "document", "certificate"),
    ("Hot mix plant of 60 TPH", "technical", "equipment"),
    ("Company profile", "other", "other"),
    ("Experience of similar work", "other", "similar_work"),
])
def test_route_by_category_and_anchored_words(title, cat, route):
    assert route_requirement(req(title, cat)) == route


def test_registration_requirement_not_met_by_gstin_and_pan():
    facts = [fact("registration", "gstin", "27ABCDE1234F1Z5"), fact("registration", "pan", "ABCDE1234F")]
    row = evaluate_one(req("Company registration with CPWD Class I", "legal"), facts)
    assert row.status != "COMPLIANT"


def test_gst_requirement_met_by_gstin_and_pan():
    facts = [fact("registration", "gstin", "27ABCDE1234F1Z5"), fact("registration", "pan", "ABCDE1234F")]
    assert evaluate_one(req("GST registration and PAN", "legal"), facts).status == "COMPLIANT"


# ── thresholds ────────────────────────────────────────────────────────

def test_turnover_without_threshold_is_not_evaluated():
    row = evaluate_one(req("Average annual turnover", "financial", numeric_value=None),
                       [fact("turnover", "turnover_fy2025", num=5_00_00_000, payload={"year": 2025})])
    assert row.status == "NEEDS_REVIEW"


@pytest.mark.parametrize("title,key", [("Net worth", "net_worth"), ("Solvency", "solvency_inr")])
def test_net_worth_and_solvency_without_threshold_need_review(title, key):
    row = evaluate_one(req(title, "financial"), [fact("financial", key, num=1_00_00_000)])
    assert row.status == "NEEDS_REVIEW"


def test_turnover_threshold_in_rupees_not_rescaled():
    facts = [fact("turnover", f"turnover_fy{y}", num=2_00_00_000, payload={"year": y}) for y in (2024, 2025, 2026)]
    r = req("Average annual turnover", "financial", numeric_value=1_50_00_000, unit="crore")
    assert evaluate_one(r, facts).status == "COMPLIANT"
    # One year alone is not a three-year average.
    assert evaluate_one(r, facts[1:2]).status == "MISSING"


# ── similar work (A4 in the matrix) ───────────────────────────────────

def _work(value, year, status="verified"):
    return fact("project", f"Construction of CC road {uuid.uuid4().hex[:4]}", num=value, payload={"completion_year": year}, status=status)


def test_similar_work_uses_nit_threshold():
    r = req("Similar work", "experience", numeric_value=4_16_00_000, unit="rupee",
            snippet="one similar work of value Rs. 4.16 Crore")
    road = tender()
    road.title = "Construction of road"
    assert evaluate_one(r, [_work(4_20_00_000, 2025)], t=road).status == "COMPLIANT"
    # 4 Cr would pass only if raised at 7% a year. The tender does not say so, so it falls short.
    assert evaluate_one(r, [_work(4_00_00_000, 2025)], t=road).status == "NON_COMPLIANT"
    assert evaluate_one(r, [_work(3_00_00_000, 2025)], t=road).status == "NON_COMPLIANT"


def test_similar_work_default_is_marked_assumed():
    row = evaluate_one(req("Similar work experience", "experience"), [_work(9_00_00_000, 2025)])
    assert row.status == "NEEDS_REVIEW"      # a usual rule the tender does not state proves nothing
    assert "assumed" in row.rationale.lower()


def test_similar_work_without_completion_year_needs_review():
    w = fact("project", "undated", num=9_00_00_000, payload={})
    assert evaluate_one(req("Similar work experience", "experience"), [w]).status == "NEEDS_REVIEW"


# ── unverified proof ──────────────────────────────────────────────────

def test_unverified_company_fact_is_not_proof():
    r = req("Average annual turnover", "financial", numeric_value=1_00_00_000)
    row = evaluate_one(r, [fact("turnover", "t25", num=5_00_00_000, payload={"year": 2025}, status="unverified")])
    assert row.status == "NEEDS_REVIEW"
    assert "confirm" in row.rationale.lower()


def test_unverified_citation_is_not_proof():
    r = req("Average annual turnover", "financial", numeric_value=10_00_00_000, citation_status="unverified")
    row = evaluate_one(r, [fact("turnover", "t25", num=1_00_00_000, payload={"year": 2025})])
    assert row.status == "NEEDS_REVIEW" and row.disqualifier is None


# ── MSE ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind,cat,nit,expected", [
    ("goods", "small", None, "exempt"), ("goods", "medium", None, "not_exempt"),
    ("services", "micro", None, "exempt"), ("goods", None, None, "not_exempt"),
    ("works", "micro", None, "not_stated"), ("works", "micro", rel("mse_emd", "yes"), "exempt"),
    ("works", "small", rel("mse_emd", "no"), "not_exempt"), ("works", "medium", rel("mse_emd", "yes"), "not_exempt"),
])
def test_mse_emd_outcome(kind, cat, nit, expected):
    assert mse_emd_outcome(kind, cat, nit) == expected


def test_nit_relaxation_read_from_clause_text():
    yes = nit_mse_emd_relaxation(["Micro & Small Enterprises registered under Udyam are exempted from payment of EMD."])
    no = nit_mse_emd_relaxation(["MSEs shall not be exempted from submission of EMD for this works contract."])
    assert yes.value == "yes" and no.value == "no"
    assert nit_mse_emd_relaxation(["EMD of Rs. 2,00,000 by bank guarantee."]) is None


def test_msme_category_from_udyam_fact():
    assert company_msme_category([fact("registration", "udyam", "UDYAM-MH-12-0000001 (Small)")]) == "small"
    assert company_msme_category([fact("registration", "udyam", "UDYAM-MH-12-0000001",
                                       payload={"category": "Medium"})]) == "medium"
    assert company_msme_category([fact("registration", "udyam", "UDYAM-MH-12-0000001")]) == "unknown"
    assert company_msme_category([fact("registration", "udyam", "Micro", status="unverified")]) is None
    assert company_msme_category([]) is None


def test_works_emd_row_not_exempt_when_nit_silent():
    facts = [fact("registration", "udyam", "UDYAM-MH-12-0000001 (Micro)")]
    row = evaluate_one(req("Earnest Money Deposit", "financial", snippet="EMD Rs. 10,00,000"), facts)
    assert row.status == "NEEDS_REVIEW"


def test_goods_emd_row_exempt_for_small():
    def row(activity):
        facts = [fact("registration", "udyam", "UDYAM-MH-12-0000001 (Small)", payload={"activity": activity})]
        return evaluate_one(req("Earnest Money Deposit", "financial"), facts, t=tender(category="Goods"))

    assert row("manufacturing").status == "EXEMPTION_AVAILABLE"
    assert "Performance Security reduced" not in row("manufacturing").rationale
    assert row(None).status == "NEEDS_REVIEW"        # traders are excluded and the activity is not known
    assert row("trading").status == "COMPLIANT"      # plain payment


def test_final_check_and_matrix_agree_on_mse():
    facts = [fact("registration", "udyam", "UDYAM-MH-12-0000001 (Micro)")]
    r = req("Earnest Money Deposit", "financial",
            snippet="Micro and Small Enterprises are exempted from payment of EMD.")
    t = tender(category="Works")
    matrix = evaluate_one(r, facts, t=t, reqs=[r])
    final = emd_exemption_outcome(t, facts, [r])
    assert final == "exempt" and matrix.status == "EXEMPTION_AVAILABLE"


def test_whole_document_sentences_can_be_passed_for_the_emd_rule():
    t = SimpleNamespace(summary_jsonb={"procurement_kind": "goods"})
    facts = [SimpleNamespace(fact_key="udyam", fact_category="registration", raw_value="UDYAM-MH-12-0000001 (Micro)", verification_status="verified", json_payload={})]
    assert emd_exemption_outcome(t, facts, []) == "exempt"
    for line in ("MSE Exemption for EMD: No", "The exemption stands withdrawn.", "EMD must be paid by all."):
        assert emd_exemption_outcome(t, facts, [], extra_texts=[line]) == "not_exempt"
    assert emd_exemption_outcome(t, facts, [], extra_texts=["MSEs get 50% relaxation in EMD."]) == "unknown"
