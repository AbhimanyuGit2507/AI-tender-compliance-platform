"""Tests for Dynamic Cost Governor and /api/admin/cost-analytics endpoint."""
from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.core.database import get_session_factory
from app.core.security import create_access_token
from app.main import app
from app.models import LLMCall, Tenant, User
from app.services.cost_governor import evaluate_tender_budget, record_cost_event


async def _seed_user(role: str) -> tuple[uuid.UUID, uuid.UUID, str]:
    tenant_id = uuid.uuid4()
    user_id = uuid.uuid4()
    async with get_session_factory()() as db:
        db.add(Tenant(id=tenant_id, name=f"CostTest {tenant_id.hex[:6]}"))
        await db.flush()
        db.add(User(id=user_id, tenant_id=tenant_id, email=f"ct_{user_id.hex[:6]}@bidbharo.test", role=role, email_verified=True))
        await db.commit()
    return tenant_id, user_id, create_access_token(user_id=user_id, tenant_id=tenant_id, role=role)


@pytest.mark.asyncio
async def test_dynamic_cost_governor_and_analytics():
    tenant_id, _, admin_token = await _seed_user("superadmin")
    _, _, member_token = await _seed_user("member")
    tender_id = uuid.uuid4()

    try:
        # 1. Fresh tender is NORMAL (full quality, full max_tokens)
        d0 = await evaluate_tender_budget(tender_id=tender_id, operation_type="extraction", requested_max_tokens=8192)
        assert d0.mode == "normal" and not d0.downgraded and d0.effective_max_tokens == 8192

        # 2. OCR page 13 triggers ocr_page_overflow economy mode even below ₹18
        d_ocr = await evaluate_tender_budget(tender_id=tender_id, operation_type="ocr", requested_max_tokens=4096, ocr_page_index=13)
        assert d_ocr.mode == "economy" and d_ocr.downgraded and d_ocr.reason == "ocr_page_overflow"
        assert d_ocr.effective_max_tokens == 2048

        # 3. Record ₹20 spend → enters ECONOMY mode (soft cap = ₹18)
        await record_cost_event(
            operation_type="ocr", tier="tier2", provider="groq_vision", model_id="qwen/qwen3.8-27b",
            cost_inr=20.0, baseline_cost_inr=20.0, tenant_id=tenant_id, tender_id=tender_id,
            input_tokens=2000, output_tokens=1500, latency_ms=800,
        )
        d1 = await evaluate_tender_budget(tender_id=tender_id, operation_type="extraction", requested_max_tokens=8192)
        assert d1.mode == "economy" and d1.downgraded and d1.reason == "budget_soft_cap"
        assert d1.effective_max_tokens == 6144

        # 4. Record ₹22 more (total ₹42 ≥ ₹40 hard cap) → OCR skipped, core calls tightly capped
        await record_cost_event(
            operation_type="ocr", tier="tier2", provider="openrouter_vision", model_id="google/gemini-3.5-flash-lite",
            cost_inr=22.0, baseline_cost_inr=30.0, tenant_id=tenant_id, tender_id=tender_id,
            input_tokens=2000, output_tokens=1500, downgraded=True, downgrade_reason="budget_soft_cap", latency_ms=500,
        )
        await record_cost_event(
            operation_type="itr_download", tier="external_api", provider="itr_feed", model_id="itr_v1",
            cost_inr=0.50, baseline_cost_inr=0.50, tenant_id=tenant_id, tender_id=tender_id,
        )
        d_hard_ocr = await evaluate_tender_budget(tender_id=tender_id, operation_type="ocr", requested_max_tokens=4096)
        assert d_hard_ocr.mode == "hard_cap" and d_hard_ocr.skip_call is True
        d_hard_rag = await evaluate_tender_budget(tender_id=tender_id, operation_type="rag_query", requested_max_tokens=1200)
        assert d_hard_rag.mode == "hard_cap" and not d_hard_rag.skip_call and d_hard_rag.effective_max_tokens == 600

        # 5. Analytics API: member forbidden, admin gets full breakdown across day/month/year
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await client.get("/api/admin/cost-analytics", headers={"Authorization": f"Bearer {member_token}"})).status_code == 403
            for gran in ("day", "month", "year"):
                res = await client.get(
                    f"/api/admin/cost-analytics?granularity={gran}&days=30",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
                assert res.status_code == 200, res.text
                body = res.json()
                assert body["summary"]["total_cost_inr"] >= 42.5
                assert body["summary"]["saved_inr"] >= 8.0
                assert body["summary"]["downgraded_calls"] >= 1
                assert body["policy"]["hard_budget_inr"] == 40.0
                assert any(t["tender_id"] == str(tender_id) for t in body["top_tenders"])
                assert len(body["series"]) >= 1
                assert any(op["operation_type"] == "ocr" for op in body["by_operation"])
    finally:
        async with get_session_factory()() as db:
            await db.execute(delete(LLMCall).where(LLMCall.tender_id == tender_id))
            await db.commit()

