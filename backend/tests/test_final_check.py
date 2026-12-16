"""A6: final check — leak scanner scoped to narrative sections; real tender kind and company MSE category;
a requirement with no snippet never crashes Layer B; Layer B passes on an empty JSON findings list."""
from __future__ import annotations

import uuid
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.models import Tender
from app.services import bid_compiler as bc
from app.services.bid_compiler import BidCompilerService
from app.services.llm_router import LLMResponse, LLMTier
from app.services.procurement_math import NarrativeSection, audit_cover1_commercial_leak

CLEAN = {
    "cover_letter": "We submit our bid for the above work in accordance with the tender conditions. " * 2,
    "non_blacklisting": "AFFIDAVIT on Non-Judicial Stamp Paper of ₹100/-. We are not blacklisted by any authority. " * 2,
    "bid_validity": "Our bid shall remain valid for the period stated in the tender documents without deviation. " * 2,
}


def table_section(kind, text):
    return NarrativeSection(kind=kind, text=text)


def para(text):
    return NarrativeSection(kind="tech_methodology", text=text)


def test_experience_table_is_not_a_leak():
    assert audit_cover1_commercial_leak([table_section("experience", "₹ 12.50 Cr")]).leak is False
    assert audit_cover1_commercial_leak([table_section("experience_table", "Value ₹ 45.00 Cr")]).leak is False


def test_stamp_paper_line_is_not_a_leak():
    assert audit_cover1_commercial_leak([para("Stamp Paper of ₹100/-")]).leak is False


def test_quoted_rate_in_methodology_is_a_leak():
    assert audit_cover1_commercial_leak([para("We quote ₹4,250 per cum for item 2.1")]).leak is True


def test_plain_text_still_scanned():
    assert audit_cover1_commercial_leak("Our financial bid price is ₹4,50,00,000/- for the scope.").has_leak is True


def _tender(category: str | None, requirements_text: str | None = None) -> Tender:
    summary = {"tender_category": category} if category else {}
    return Tender(id=uuid.uuid4(), tenant_id=uuid.uuid4(), title="Supply of pumps", reference_no="R/1",
                  authority="PWD", closing_at=datetime(2027, 1, 15), emd_inr=2_00_000, summary_jsonb=summary)


def _fact(category, key, raw):
    return SimpleNamespace(fact_category=category, fact_key=key, raw_value=raw, numeric_value=None, json_payload=None,
                           verification_status="verified", valid_until=None)


def _req(snippet, title="Earnest Money Deposit"):
    return SimpleNamespace(id=uuid.uuid4(), category="financial", title=title, exact_snippet=snippet, clause_ref=None)


class _Router:
    def __init__(self, content):
        self.content, self.prompts = content, []

    async def generate(self, tier=LLMTier.REASONING, prompt="", **kw):
        self.prompts.append(prompt)
        return LLMResponse(content=self.content, model_id="fake", tier=tier, input_tokens=1, output_tokens=1,
                           latency_ms=1, cost_inr=0.0, provider="fake", finish_reason="stop")


def _audit(tender, sections, facts=(), reqs=()):
    return BidCompilerService(tender.tenant_id, tender).run_two_layer_audit(
        sections=sections, requirements=list(reqs), company_facts=list(facts), corrigenda_count=0)


@pytest.mark.asyncio
async def test_experience_table_and_stamp_paper_do_not_trigger_leak_finding():
    sections = {**CLEAN, "experience_table": "| Highway NH-48 | NHAI | ₹ 45.00 Cr | 2024 |"}
    findings = await _audit(_tender("Works"), sections)
    assert not any(f.clause_ref == "Two-Envelope Commercial Leak" for f in findings)


@pytest.mark.asyncio
async def test_rate_in_methodology_triggers_leak_finding():
    sections = {**CLEAN, "tech_methodology": "We quote ₹4,250 per cum for item 2.1 of the BOQ."}
    findings = await _audit(_tender("Works"), sections)
    assert any(f.clause_ref == "Two-Envelope Commercial Leak" for f in findings)


@pytest.mark.asyncio
async def test_final_check_uses_company_msme_and_tender_kind(monkeypatch):
    monkeypatch.setattr(bc, "get_llm_router", lambda: _Router('{"findings": []}'))
    sections = {**CLEAN, "cover_letter": CLEAN["cover_letter"] + " We claim MSME exemption from EMD."}
    micro = [_fact("registration", "udyam", "UDYAM-MH-01-0000001 (Micro)")]
    # goods tender, company not MSE, no waiver claimed -> no MSE finding (old code assumed is_msme=True)
    goods = await _audit(_tender("Goods"), CLEAN, facts=[])
    assert "EMD MSME Compliance" not in [f.clause_ref for f in goods]
    # goods tender, micro company claiming the waiver -> valid, not flagged
    goods_micro = await _audit(_tender("Goods"), sections, facts=micro)
    assert "EMD MSME Compliance" not in [f.clause_ref for f in goods_micro]
    # goods tender, company with no MSE registration claiming the waiver -> flagged
    goods_false_claim = await _audit(_tender("Goods"), sections, facts=[])
    assert "EMD MSME Compliance" in [f.clause_ref for f in goods_false_claim]
    # works tender, micro company, NIT silent -> claiming the waiver is flagged
    works = await _audit(_tender("Works"), sections, facts=micro, reqs=[])
    assert "EMD MSME Compliance" in [f.clause_ref for f in works]
    # works tender whose NIT grants MSE EMD exemption -> not flagged
    granted = [_req("Micro and Small Enterprises are exempted from payment of EMD.")]
    ok = await _audit(_tender("Works"), sections, facts=micro, reqs=granted)
    assert "EMD MSME Compliance" not in [f.clause_ref for f in ok]


@pytest.mark.asyncio
async def test_none_snippet_does_not_crash_layer_b(monkeypatch):
    router = _Router('{"findings": []}')
    monkeypatch.setattr(bc, "get_llm_router", lambda: router)
    reqs = [SimpleNamespace(id=uuid.uuid4(), category=None, title="Curing", exact_snippet=None, clause_ref=None)]
    findings = await _audit(_tender("Works"), {**CLEAN, "tech_methodology": "Curing for 14 days."}, reqs=reqs)
    assert router.prompts, "Layer B should have run"
    assert not any("could not run" in f.issue for f in findings)
    assert not any(f.clause_ref == "Technical Scope & Specs" for f in findings)


@pytest.mark.asyncio
async def test_layer_b_findings_come_from_json_list(monkeypatch):
    router = _Router('{"findings": [{"issue": "Curing period below 14 days", "resolution": "State 14 days"}]}')
    monkeypatch.setattr(bc, "get_llm_router", lambda: router)
    reqs = [_req("Curing shall be 14 days", title="Curing")]
    findings = await _audit(_tender("Works"), {**CLEAN, "tech_methodology": "Curing 7 days. ALL CRITERIA VERIFIED"},
                            reqs=reqs)
    layer_b = [f for f in findings if f.clause_ref == "Technical Scope & Specs"]
    assert len(layer_b) == 1 and "Curing period below 14 days" in layer_b[0].issue
