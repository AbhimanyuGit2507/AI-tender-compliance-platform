"""Integration tests for Phase 2 & 3: Pre-Bid Letterhead DOCX export and BOQ quoted-rate editor + priced XLSX."""
from __future__ import annotations

import io
import uuid

import openpyxl
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.core.database import get_session_factory
from app.core.security import create_access_token
from app.main import app
from app.models import (
    BOQItem,
    ComplianceResult,
    CreditLedgerEntry,
    Tenant,
    Tender,
    TenderRequirement,
    User,
)


@pytest.mark.asyncio
async def test_prebid_docx_export_and_boq_rates_and_priced_xlsx():
    sf = get_session_factory()
    tenant_id = uuid.uuid4()
    user_id = uuid.uuid4()
    tender_id = uuid.uuid4()
    req_id = uuid.uuid4()
    comp_id = uuid.uuid4()
    boq_id = uuid.uuid4()

    async with sf() as db:
        db.add(Tenant(id=tenant_id, name="Alpha Infra Pvt Ltd", credit_balance=100))
        await db.flush()
        db.add(User(
            id=user_id,
            tenant_id=tenant_id,
            email=f"boq-{uuid.uuid4().hex[:8]}@example.com",
            role="owner",
            email_verified=True,
        ))
        db.add(Tender(
            id=tender_id,
            tenant_id=tenant_id,
            title="Road Widening Phase 2",
            reference_no="PWD/2026/009",
            authority="PWD Division 1",
            status="ready",
        ))
        await db.flush()
        # Mark eligibility stage paid so pre-bid export passes stage gate
        db.add(CreditLedgerEntry(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            tender_id=tender_id,
            operation_type="stage2_eligibility",
            credits_delta=-25,
            idempotency_key=f"debit:{tenant_id}:{tender_id}:stage2_eligibility",
        ))
        db.add(TenderRequirement(
            id=req_id,
            tenant_id=tenant_id,
            tender_id=tender_id,
            category="financial",
            title="Minimum Turnover ₹10 Cr",
            clause_ref="Cl. 4.2",
            exact_snippet="Average turnover shall be ₹10 Cr.",
        ))
        await db.flush()
        db.add(ComplianceResult(
            id=comp_id,
            tenant_id=tenant_id,
            tender_id=tender_id,
            requirement_id=req_id,
            status="NON_COMPLIANT",
            rationale="Shortfall of ₹2 Cr",
        ))
        db.add(BOQItem(
            id=boq_id,
            tenant_id=tenant_id,
            tender_id=tender_id,
            item_no="1",
            description="Excavation in ordinary soil",
            unit="cum",
            quantity=100,
            estimated_rate=500,
            amount=50000,
        ))
        await db.commit()

    token = create_access_token(user_id=user_id, tenant_id=tenant_id, role="owner")
    hdr = {"Authorization": f"Bearer {token}"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Pre-bid DOCX export
            d = await client.get(f"/api/compliance/{tender_id}/pre-bid-queries/export", headers=hdr)
            assert d.status_code == 200
            assert "wordprocessingml" in d.headers.get("content-type", "")
            assert d.content[:2] == b"PK"  # valid zip/docx magic

            # 2. BOQ quoted rates update
            r = await client.put(f"/api/boq/{tender_id}/rates", json={
                "rates": [{"item_id": str(boq_id), "quoted_rate": 450.0}]
            }, headers=hdr)
            assert r.status_code == 200
            body = r.json()
            assert body["updated"] == 1
            assert body["total_estimated_amount"] == 50000.0
            assert body["total_quoted_amount"] == 45000.0
            assert body["variance_pct"] == -10.0

            # 3. 2-tab priced XLSX export
            x = await client.get(f"/api/boq/{tender_id}/export", headers=hdr)
            assert x.status_code == 200
            wb = openpyxl.load_workbook(io.BytesIO(x.content))
            assert "Schedule of Rates (BOQ)" in wb.sheetnames
            assert "Margin Summary" in wb.sheetnames
    finally:
        async with sf() as db:
            await db.execute(delete(BOQItem).where(BOQItem.id == boq_id))
            await db.execute(delete(ComplianceResult).where(ComplianceResult.id == comp_id))
            await db.execute(delete(TenderRequirement).where(TenderRequirement.id == req_id))
            await db.execute(delete(CreditLedgerEntry).where(CreditLedgerEntry.tenant_id == tenant_id))
            await db.execute(delete(Tender).where(Tender.id == tender_id))
            await db.execute(delete(User).where(User.id == user_id))
            await db.execute(delete(Tenant).where(Tenant.id == tenant_id))
            await db.commit()

