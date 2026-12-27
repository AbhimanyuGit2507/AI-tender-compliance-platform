"""Nothing read from a document becomes a company fact by itself, and nothing is filled in with a guess."""
from __future__ import annotations

import json
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.database import db_session
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models import CompanyFact, Tenant, User
from app.services import company_facts as cf
from app.services.llm_router import LLMResponse, LLMRouter


@pytest.fixture
def answer(monkeypatch):
    box = {}

    async def complete(self, tier, messages, **kw):
        if "raise" in box:
            raise RuntimeError("no provider")
        return LLMResponse(content=json.dumps(box["json"]), model_id="fake", tier=tier, input_tokens=1, output_tokens=1, latency_ms=1, cost_inr=0.0)

    monkeypatch.setattr(LLMRouter, "complete", complete)
    return box


async def account():
    tenant, user = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant, name="Papers Infra", credit_balance=0))
        await db.flush()
        db.add(User(id=user, tenant_id=tenant, role="owner", email=f"p_{uuid.uuid4().hex[:8]}@example.in", password_hash=hash_password("Password123!")))
        await db.commit()
    return tenant, {"Authorization": f"Bearer {create_access_token(user, tenant, 'owner')}"}


def client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


async def upload(c, h, text, doc_type, category, name="paper.txt"):
    r = await c.post("/api/company/documents", headers=h, files={"file": (name, text.encode() if isinstance(text, str) else text, "text/plain")},
                     data={"doc_type": doc_type, "category": category})
    assert r.status_code == 201, r.text
    return r.json()


COMPLETION = ("COMPLETION CERTIFICATE\nCertified that M/s Papers Infra completed Construction of cement concrete road at Karad\n"
              "for PWD Division Satara. Completed value of work: Rs. 4,85,00,000\n")


@pytest.mark.asyncio
async def test_work_without_a_date_waits_and_no_year_is_invented(answer):
    answer["json"] = {"projects": [{"name": "Construction of cement concrete road at Karad", "client": "PWD Division Satara", "value_inr": 48500000,
                                    "completion_year": 2024}]}
    tenant, h = await account()
    async with client() as c:
        assert (await upload(c, h, COMPLETION, "completion_cert", "work_experience"))["to_confirm"] == 1
        vault = (await c.get("/api/company/vault", headers=h)).json()
        assert vault["projects"] == [] and vault["pending_count"] == 1
        [p] = (await c.get("/api/company/pending", headers=h)).json()
        assert p["type"] == "work" and p["fields"]["completion_year"] is None and p["missing"] == ["completion_date"]
        assert "4,85,00,000" in p["quote"] and p["filename"] == "paper.txt"
        ok = await c.post(f"/api/company/pending/{p['id']}/confirm", headers=h, json={"fields": {"completion_date": "2025-06-30"}})
        assert ok.status_code == 200
        vault = (await c.get("/api/company/vault", headers=h)).json()
    assert vault["pending_count"] == 0
    assert vault["projects"][0]["completion_date"] == "2025-06-30" and vault["projects"][0]["completion_year"] == 2025


@pytest.mark.asyncio
async def test_figures_and_dates_not_in_the_text_are_dropped(answer):
    answer["json"] = {"projects": [{"name": "Construction of cement concrete road at Karad", "client": "National Highways", "value_inr": 990000000,
                                    "completion_date": "2024-03-31"}], "net_worth_inr": 50000000, "certificate_name": "ISO 9001:2015",
                      "valid_until": "2028-03-31"}
    _, h = await account()
    async with client() as c:
        await upload(c, h, COMPLETION, "completion_cert", "work_experience")
        rows = (await c.get("/api/company/pending", headers=h)).json()
        work = next(r for r in rows if r["type"] == "work")
        assert set(work["missing"]) == {"client", "value_inr", "completion_date"}
        assert not any(r["type"] == "amount" for r in rows)
        assert not any(r["type"] == "certificate" for r in rows)  # a completion certificate proves a work; it is not one of ours
        answer["json"] = {"certificate_name": "ISO 9001:2015", "valid_until": "2028-03-31"}
        await upload(c, h, "Certificate of registration ISO 9001:2015 for the quality management system of the firm.", "iso_cert", "certifications_licenses")
        cert = next(r for r in (await c.get("/api/company/pending", headers=h)).json() if r["type"] == "certificate")
        assert cert["fields"]["valid_until"] is None and "valid_until" in cert["missing"]
        blocked = await c.post(f"/api/company/pending/{work['id']}/confirm", headers=h, json={})
        assert blocked.status_code == 422 and "amount" in blocked.json()["detail"]


@pytest.mark.asyncio
async def test_a_document_never_overwrites_what_the_user_typed(answer):
    answer["json"] = {"net_worth_inr": 30000000}
    _, h = await account()
    async with client() as c:
        await c.put("/api/company/vault", headers=h, json={"net_worth": 80000000})
        await upload(c, h, "Net worth of the firm as on 31.03.2026 is Rs. 3 crore only as per audited books.", "net_worth_cert", "financial")
        assert (await c.get("/api/company/vault", headers=h)).json()["net_worth"] == 80000000
        [p] = (await c.get("/api/company/pending", headers=h)).json()
        assert p["replaces"] == "₹8 Cr"
        await c.post(f"/api/company/pending/{p['id']}/confirm", headers=h, json={})
        assert (await c.get("/api/company/vault", headers=h)).json()["net_worth"] == 30000000


@pytest.mark.asyncio
async def test_identity_number_on_its_own_certificate_is_saved_other_papers_ask(answer):
    answer["json"] = {}
    _, h = await account()
    text = "Form GST REG-06 Registration Certificate. Registration number 27ABCDE1234F1Z0 Legal name Papers Infra"
    async with client() as c:
        await upload(c, h, text, "gst_cert", "registration_identity")
        assert (await c.get("/api/company/vault", headers=h)).json()["gstin"] == "27ABCDE1234F1Z0"
    _, h = await account()
    async with client() as c:
        await upload(c, h, "Work order from client with GSTIN 27ABCDE1234F1Z0 for road work at Pune", "work_order", "work_experience")
        assert (await c.get("/api/company/vault", headers=h)).json()["gstin"] is None


@pytest.mark.asyncio
async def test_unreadable_file_says_so(answer):
    answer["raise"] = True
    _, h = await account()
    async with client() as c:
        d = await upload(c, h, b"\x00\x01\x02" * 50, "iso_cert", "certifications_licenses", "scan.bin")
        assert d["analysis_status"] == "failed" and d["to_confirm"] == 0
        assert (await c.get("/api/company/pending", headers=h)).json() == []


@pytest.mark.asyncio
async def test_pending_details_belong_to_one_company(answer):
    answer["json"] = {"net_worth_inr": 30000000}
    _, a = await account()
    _, b = await account()
    async with client() as c:
        await upload(c, a, "Net worth of the firm as on 31.03.2026 is Rs. 3 crore only as per audited books.", "net_worth_cert", "financial")
        [p] = (await c.get("/api/company/pending", headers=a)).json()
        assert (await c.post(f"/api/company/pending/{p['id']}/confirm", headers=b, json={})).status_code == 404
        assert (await c.post(f"/api/company/pending/{p['id']}/reject", headers=b)).status_code == 404
        assert (await c.post(f"/api/company/pending/{p['id']}/reject", headers=a)).status_code == 200
        assert (await c.get("/api/company/pending", headers=a)).json() == []


@pytest.mark.asyncio
async def test_guessed_values_saved_by_older_versions_go_back_to_the_user():
    from datetime import datetime

    from alembic.script import ScriptDirectory
    from sqlalchemy import text as sql

    from app.core.migrations import alembic_config

    migration = ScriptDirectory.from_config(alembic_config()).get_revision("0015_verdict").module
    tenant, h = await account()
    async with db_session() as db:
        db.add(CompanyFact(tenant_id=tenant, fact_category="project", fact_key="Old road", numeric_value=20000000, source_type="document_ai_extracted",
                           verification_status="verified", json_payload={"name": "Old road", "client": "Public Authority", "completion_year": 2024}))
        db.add(CompanyFact(tenant_id=tenant, fact_category="certification", fact_key="ISO 9001", valid_until=datetime(2028, 3, 31),
                           source_type="document_ai_extracted", verification_status="verified", json_payload={"issuer": "Accredited Body"}))
        db.add(CompanyFact(tenant_id=tenant, fact_category="project", fact_key="Typed road", numeric_value=10000000, source_type="manual",
                           verification_status="verified", json_payload={"name": "Typed road", "client": "PWD", "completion_year": 2024}))
        await db.flush()
        for _ in range(2):
            for stmt in migration.STATEMENTS:
                if stmt.startswith("UPDATE company_facts"):
                    await db.execute(sql(stmt))
        await db.commit()
    async with client() as c:
        vault = (await c.get("/api/company/vault", headers=h)).json()
        rows = (await c.get("/api/company/pending", headers=h)).json()
    assert [p["name"] for p in vault["projects"]] == ["Typed road"] and vault["certificates"] == []
    work = next(r for r in rows if r["type"] == "work")
    assert work["fields"]["completion_year"] is None and work["fields"]["client"] is None
    assert next(r for r in rows if r["type"] == "certificate")["fields"]["valid_until"] is None


@pytest.mark.asyncio
async def test_cleared_and_zero_are_different():
    tenant, h = await account()
    async with client() as c:
        await c.put("/api/company/vault", headers=h, json={"active_commitments_b": 0, "net_worth": 100000})
        v = (await c.get("/api/company/vault", headers=h)).json()
        assert v["active_commitments_b"] == 0 and v["registration_year"] is None
        await c.put("/api/company/vault", headers=h, json={"active_commitments_b": None, "is_msme": True, "msme_reg_no": "UDYAM-MH-12-0000001",
                                                           "msme_category": "Small", "msme_activity": "trading"})
        v = (await c.get("/api/company/vault", headers=h)).json()
    assert v["active_commitments_b"] is None and v["net_worth"] == 100000
    assert (v["msme_category"], v["msme_activity"]) == ("Small", "trading")
    async with db_session() as db:
        assert (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == tenant, CompanyFact.fact_key == "active_commitments_b"))).first() is None


@pytest.mark.parametrize("value,text,want", [
    (48500000, "Value Rs. 4,85,00,000", 48500000), (48500000, "Value Rs. 4.85 crore", 48500000), (4.85, "Value Rs. 4.85 crore", 48500000),
    (45025000, "Turnover (Rs. in lakhs) 2024-25 450.25", 45025000), (48500000, "Value Rs. 4.58 crore", None), (4.85, "Clause 4.85", None),
    (20260000, "Date 2026", None),
])
def test_amount_must_be_in_the_text(value, text, want):
    assert cf.grounded_amount(value, text)[0] == want
