"""Integration tests for wallet-safe public tender discovery endpoints."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_session_factory
from app.main import app
from app.models import FeedTender


@pytest.mark.asyncio
async def test_public_discovery_feed_and_tender_preview(monkeypatch):
    # Prevent live upstream HTTP calls in tests; exercises the Postgres cache fallback cleanly.
    monkeypatch.setattr("app.api.discovery.get_tender_feed", lambda: None)
    irn = f"TPUB{uuid.uuid4().hex[:8].upper()}"
    async with get_session_factory()() as db:
        db.add(
            FeedTender(
                irn=irn,
                payload={
                    "irn": irn,
                    "title": f"Public Bridge Repair {irn}",
                    "ref_no": f"PWD/{irn}",
                    "buyer": {"chain": ["Maharashtra PWD"]},
                    "source": {"name": "State PWD", "tender_id": irn},
                    "category": "works",
                    "location": {"state": "maharashtra", "district": "pune"},
                    "value_inr": 25_000_000,
                    "emd_inr": 250_000,
                    "status": "active",
                    "dates": {"bid_submission_end": "2027-01-15T12:00:00Z"},
                    "documents": [
                        {
                            "id": 99,
                            "name": "NIT.pdf",
                            "kind": "nit",
                            "size_bytes": 120_000,
                            "download_url": "https://secret.example/signed-url",
                        }
                    ],
                },
                fetched_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
        await db.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Public feed works without auth and enforces guest page cap
        r_feed = await client.get(f"/api/discovery/public/feed?q={irn}&category=works")
        assert r_feed.status_code == 200, r_feed.text
        body = r_feed.json()
        assert body["max_guest_page"] == 5
        assert any(t["external_id"] == irn for t in body["feed"])
        for t in body["feed"]:
            assert "qualification" not in t

        r_cap = await client.get("/api/discovery/public/feed?page=6")
        assert r_cap.status_code == 422

        # Public tender preview works without auth, strips download_url
        r_det = await client.get(f"/api/discovery/public/tender/{irn}")
        assert r_det.status_code == 200, r_det.text
        det = r_det.json()
        assert det["irn"] == irn
        assert det["requires_auth_for_documents"] is True
        assert det["documents"][0]["name"] == "NIT.pdf"
        assert "download_url" not in det["documents"][0]

        # Signed-in endpoints remain strictly protected
        assert (await client.get("/api/discovery/feed")).status_code == 401
        assert (await client.post(f"/api/discovery/tender/{irn}/documents/zip")).status_code == 401

    async with get_session_factory()() as db:
        row = await db.get(FeedTender, irn)
        if row:
            await db.delete(row)
            await db.commit()
