"""Integration tests for Phase 3: L1/AOC Market Intel cache & graceful fallback + Team review/comments."""
from __future__ import annotations

import uuid
from datetime import datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.core.database import get_session_factory
from app.core.security import create_access_token
from app.main import app
from app.models import MarketIntelCache, Tenant, Tender, TenderComment, User


@pytest.mark.asyncio
async def test_market_intel_cache_and_team_workflow():
    sf = get_session_factory()
    tenant_id = uuid.uuid4()
    other_tenant_id = uuid.uuid4()
    user_id = uuid.uuid4()
    other_user_id = uuid.uuid4()
    tender_id = uuid.uuid4()
    cache_key = "awards:winner:TestState:all"

    async with sf() as db:
        db.add(Tenant(id=tenant_id, name="Team Alpha", credit_balance=50))
        db.add(Tenant(id=other_tenant_id, name="Team Beta", credit_balance=50))
        await db.flush()
        db.add(User(id=user_id, tenant_id=tenant_id, email=f"t1-{uuid.uuid4().hex[:6]}@example.com", role="owner", email_verified=True, display_name="Asha"))
        db.add(User(id=other_user_id, tenant_id=other_tenant_id, email=f"t2-{uuid.uuid4().hex[:6]}@example.com", role="owner", email_verified=True))
        db.add(Tender(id=tender_id, tenant_id=tenant_id, title="Bridge Work", status="ready"))
        db.add(MarketIntelCache(
            cache_key=cache_key,
            payload_jsonb={"results": [{"name": "L&T Infra", "count": 4, "total_value_inr": 50000000}]},
            fetched_at=datetime.utcnow(),
        ))
        await db.commit()

    hdr = {"Authorization": f"Bearer {create_access_token(user_id=user_id, tenant_id=tenant_id, role='owner')}"}
    other_hdr = {"Authorization": f"Bearer {create_access_token(user_id=other_user_id, tenant_id=other_tenant_id, role='owner')}"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Cached intel hit returns cached=True without calling network
            mi = await client.get("/api/intel/awards?group_by=winner&state=TestState", headers=hdr)
            assert mi.status_code == 200
            assert mi.json()["available"] is True
            assert mi.json()["cached"] is True
            assert mi.json()["data"]["results"][0]["name"] == "L&T Infra"

            # 2. Tenant isolation on team notes
            iso = await client.get(f"/api/tenders/{tender_id}/team", headers=other_hdr)
            assert iso.status_code == 404

            # 3. Review transition & comment CRUD
            rv = await client.patch(f"/api/tenders/{tender_id}/review", json={
                "review_status": "approved_to_submit",
                "assigned_to_user_id": str(user_id),
            }, headers=hdr)
            assert rv.status_code == 200
            assert rv.json()["review_status"] == "approved_to_submit"

            cm = await client.post(f"/api/tenders/{tender_id}/comments", json={
                "body": "Check PBG clause before uploading cover 1",
                "clause_ref": "Cl. 8.1",
            }, headers=hdr)
            assert cm.status_code == 201
            cid = cm.json()["id"]

            tm = await client.get(f"/api/tenders/{tender_id}/team", headers=hdr)
            assert tm.status_code == 200
            assert len(tm.json()["comments"]) == 1

            dl = await client.delete(f"/api/tenders/{tender_id}/comments/{cid}", headers=hdr)
            assert dl.status_code == 200
    finally:
        async with sf() as db:
            await db.execute(delete(MarketIntelCache).where(MarketIntelCache.cache_key == cache_key))
            await db.execute(delete(TenderComment).where(TenderComment.tender_id == tender_id))
            await db.execute(delete(Tender).where(Tender.id == tender_id))
            await db.execute(delete(User).where(User.id.in_([user_id, other_user_id])))
            await db.execute(delete(Tenant).where(Tenant.id.in_([tenant_id, other_tenant_id])))
            await db.commit()

