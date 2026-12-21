"""Integration tests for BidBharo Blog API (public read + admin CRUD)."""
from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_session_factory
from app.core.security import create_access_token
from app.main import app
from app.models import Tenant, User


async def _seed_user(role: str) -> tuple[uuid.UUID, uuid.UUID, str]:
    tenant_id = uuid.uuid4()
    user_id = uuid.uuid4()
    async with get_session_factory()() as db:
        db.add(Tenant(id=tenant_id, name=f"Blog Test {tenant_id.hex[:6]}"))
        await db.flush()
        db.add(
            User(
                id=user_id,
                tenant_id=tenant_id,
                email=f"blog_{user_id.hex[:6]}@bidbharo.test",
                role=role,
                email_verified=True,
            )
        )
        await db.commit()
    token = create_access_token(user_id=user_id, tenant_id=tenant_id, role=role)
    return tenant_id, user_id, token


@pytest.mark.asyncio
async def test_blog_admin_crud_and_public_visibility():
    transport = ASGITransport(app=app)
    _, _, admin_token = await _seed_user("superadmin")
    _, _, member_token = await _seed_user("member")
    admin_hdr = {"Authorization": f"Bearer {admin_token}"}
    member_hdr = {"Authorization": f"Bearer {member_token}"}
    unique = uuid.uuid4().hex[:8]
    title = f"Tender Eligibility Guide {unique}"

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Non-admin cannot create or list drafts
        r_forbid = await client.get("/api/admin/blog/posts", headers=member_hdr)
        assert r_forbid.status_code == 403

        # Create draft post
        r_create = await client.post(
            "/api/admin/blog/posts",
            headers=admin_hdr,
            json={
                "title": title,
                "excerpt": "Quick checklist for contractors.",
                "content": "## Checklist\n\n- PAN Card\n- Work Orders",
                "category": "Tender Guides",
                "status": "draft",
            },
        )
        assert r_create.status_code == 201, r_create.text
        created = r_create.json()
        post_id = created["id"]
        slug = created["slug"]
        assert created["status"] == "draft"
        assert created["published_at"] is None

        # Draft is hidden publicly
        r_pub_draft = await client.get(f"/api/blog/posts/{slug}")
        assert r_pub_draft.status_code == 404

        # Publish post
        r_pub = await client.put(
            f"/api/admin/blog/posts/{post_id}",
            headers=admin_hdr,
            json={"status": "published"},
        )
        assert r_pub.status_code == 200
        assert r_pub.json()["status"] == "published"
        assert r_pub.json()["published_at"] is not None

        # Now visible publicly by slug and in listing
        r_get = await client.get(f"/api/blog/posts/{slug}")
        assert r_get.status_code == 200
        assert r_get.json()["title"] == title

        r_list = await client.get(f"/api/blog/posts?q={unique}&category=Tender%20Guides")
        assert r_list.status_code == 200
        assert any(p["id"] == post_id for p in r_list.json()["posts"])

        # Delete cleans up
        r_del = await client.delete(f"/api/admin/blog/posts/{post_id}", headers=admin_hdr)
        assert r_del.status_code == 204

        r_gone = await client.get(f"/api/blog/posts/{slug}")
        assert r_gone.status_code == 404
