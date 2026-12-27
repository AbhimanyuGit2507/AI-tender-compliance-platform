"""
BidBharo — Blog API (public read + admin CRUD)
Public:
  GET    /api/blog/posts         — Published posts list (search, category filter)
  GET    /api/blog/posts/{slug}  — Single published post by slug
Admin (require_admin_user):
  GET    /api/admin/blog/posts         — All posts (draft + published)
  POST   /api/admin/blog/posts         — Create post
  PUT    /api/admin/blog/posts/{id}    — Update post
  DELETE /api/admin/blog/posts/{id}    — Delete post
"""
from __future__ import annotations

import math
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, require_admin_user
from app.models import BlogPost
from app.services.audit_service import log_audit_event

logger = structlog.get_logger(__name__)
router = APIRouter(tags=["blog"])

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _slugify(value: str) -> str:
    cleaned = _SLUG_RE.sub("-", (value or "").strip().lower()).strip("-")
    return (cleaned or f"post-{uuid.uuid4().hex[:8]}")[:160]


def _estimate_read_minutes(content: str) -> int:
    words = len((content or "").split())
    return max(1, math.ceil(words / 200))


def _validate_cover_url(url: str | None) -> str | None:
    if not url:
        return None
    u = url.strip()
    if not u:
        return None
    if u.startswith("/") or u.startswith("https://") or u.startswith("http://"):
        return u[:512]
    raise ValueError("Cover image URL must start with https://, http://, or /")


def _serialize_post(post: BlogPost, *, include_content: bool = True) -> dict[str, Any]:
    data = {
        "id": str(post.id),
        "slug": post.slug,
        "title": post.title,
        "excerpt": post.excerpt or "",
        "category": post.category,
        "cover_image_url": post.cover_image_url,
        "author_name": post.author_name,
        "read_time_minutes": post.read_time_minutes,
        "status": post.status,
        "published_at": post.published_at.isoformat() if post.published_at else None,
        "created_at": post.created_at.isoformat() if post.created_at else None,
        "updated_at": post.updated_at.isoformat() if post.updated_at else None,
    }
    if include_content:
        data["content"] = post.content
    return data


async def _ensure_unique_slug(db: AsyncSession, desired: str, exclude_id: uuid.UUID | None = None) -> str:
    base = _slugify(desired)
    candidate = base
    for n in range(1, 50):
        stmt = select(BlogPost.id).where(BlogPost.slug == candidate)
        if exclude_id is not None:
            stmt = stmt.where(BlogPost.id != exclude_id)
        exists = (await db.execute(stmt)).scalar_one_or_none()
        if not exists:
            return candidate
        candidate = f"{base[:150]}-{n + 1}"
    return f"{base[:140]}-{uuid.uuid4().hex[:8]}"


class BlogPostCreate(BaseModel):
    title: str = Field(..., min_length=3, max_length=255)
    slug: str | None = Field(None, max_length=180)
    excerpt: str | None = Field(None, max_length=600)
    content: str = Field(..., min_length=10, max_length=100_000)
    category: str = Field("Tender Guides", min_length=1, max_length=64)
    cover_image_url: str | None = Field(None, max_length=512)
    author_name: str = Field("BidBharo Team", min_length=1, max_length=120)
    status: Literal["draft", "published"] = "draft"

    @field_validator("cover_image_url")
    @classmethod
    def _check_url(cls, v: str | None) -> str | None:
        return _validate_cover_url(v)


class BlogPostUpdate(BaseModel):
    title: str | None = Field(None, min_length=3, max_length=255)
    slug: str | None = Field(None, max_length=180)
    excerpt: str | None = Field(None, max_length=600)
    content: str | None = Field(None, min_length=10, max_length=100_000)
    category: str | None = Field(None, min_length=1, max_length=64)
    cover_image_url: str | None = Field(None, max_length=512)
    author_name: str | None = Field(None, min_length=1, max_length=120)
    status: Literal["draft", "published"] | None = None

    @field_validator("cover_image_url")
    @classmethod
    def _check_url(cls, v: str | None) -> str | None:
        return _validate_cover_url(v)


# ── Public endpoints ──────────────────────────────────────────────────

@router.get("/api/blog/posts")
async def list_published_blog_posts(
    q: str = Query("", max_length=120),
    category: str = Query("", max_length=64),
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0, le=1_000_000),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(BlogPost).where(BlogPost.status == "published")
    count_stmt = select(func.count(BlogPost.id)).where(BlogPost.status == "published")

    if q.strip():
        like = f"%{q.strip()}%"
        cond = or_(BlogPost.title.ilike(like), BlogPost.excerpt.ilike(like), BlogPost.content.ilike(like))
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    if category.strip():
        stmt = stmt.where(BlogPost.category == category.strip())
        count_stmt = count_stmt.where(BlogPost.category == category.strip())

    total = int((await db.execute(count_stmt)).scalar_one() or 0)
    rows = (
        await db.execute(
            stmt.order_by(desc(BlogPost.published_at), desc(BlogPost.created_at))
            .offset(offset)
            .limit(limit)
        )
    ).scalars().all()

    cat_rows = (
        await db.execute(
            select(BlogPost.category)
            .where(BlogPost.status == "published")
            .distinct()
            .order_by(BlogPost.category)
        )
    ).scalars().all()

    return {
        "posts": [_serialize_post(p, include_content=False) for p in rows],
        "total": total,
        "categories": list(cat_rows),
    }


@router.get("/api/blog/posts/{slug}")
async def get_published_blog_post(
    slug: str,
    db: AsyncSession = Depends(get_db),
):
    post = (
        await db.execute(
            select(BlogPost).where(BlogPost.slug == slug, BlogPost.status == "published")
        )
    ).scalar_one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail={"code": "blog_post_not_found", "message": "Article not found."})
    return _serialize_post(post, include_content=True)


# ── Admin endpoints ───────────────────────────────────────────────────

@router.get("/api/admin/blog/posts")
async def admin_list_blog_posts(
    post_status: str = Query("", alias="status", max_length=16),
    q: str = Query("", max_length=120),
    admin: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(BlogPost)
    if post_status in ("draft", "published"):
        stmt = stmt.where(BlogPost.status == post_status)
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(BlogPost.title.ilike(like), BlogPost.slug.ilike(like), BlogPost.category.ilike(like)))
    rows = (
        await db.execute(stmt.order_by(desc(BlogPost.updated_at), desc(BlogPost.created_at)))
    ).scalars().all()
    return {"posts": [_serialize_post(p, include_content=True) for p in rows], "total": len(rows)}


@router.post("/api/admin/blog/posts", status_code=status.HTTP_201_CREATED)
async def admin_create_blog_post(
    body: BlogPostCreate,
    request: Request,
    admin: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    slug = await _ensure_unique_slug(db, body.slug or body.title)
    now = _utc_now_naive()
    post = BlogPost(
        slug=slug,
        title=body.title.strip(),
        excerpt=(body.excerpt or "").strip() or None,
        content=body.content.strip(),
        category=body.category.strip() or "Tender Guides",
        cover_image_url=body.cover_image_url,
        author_name=body.author_name.strip() or "BidBharo Team",
        read_time_minutes=_estimate_read_minutes(body.content),
        status=body.status,
        published_at=now if body.status == "published" else None,
        created_by=admin.user_id,
    )
    db.add(post)
    await db.flush()
    await log_audit_event(
        action="admin.blog_created",
        tenant_id=admin.tenant_id,
        user_id=admin.user_id,
        resource_type="blog_post",
        resource_id=str(post.id),
        details={"slug": post.slug, "title": post.title, "status": post.status},
        request=request,
        db=db,
    )
    await db.commit()
    await db.refresh(post)
    return _serialize_post(post, include_content=True)


@router.put("/api/admin/blog/posts/{post_id}")
async def admin_update_blog_post(
    post_id: uuid.UUID,
    body: BlogPostUpdate,
    request: Request,
    admin: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    post = (await db.execute(select(BlogPost).where(BlogPost.id == post_id))).scalar_one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail={"code": "blog_post_not_found"})

    if body.title is not None:
        post.title = body.title.strip()
    if body.slug is not None and body.slug.strip():
        post.slug = await _ensure_unique_slug(db, body.slug, exclude_id=post.id)
    if body.excerpt is not None:
        post.excerpt = body.excerpt.strip() or None
    if body.content is not None:
        post.content = body.content.strip()
        post.read_time_minutes = _estimate_read_minutes(post.content)
    if body.category is not None:
        post.category = body.category.strip() or "Tender Guides"
    if "cover_image_url" in body.model_fields_set:
        post.cover_image_url = body.cover_image_url
    if body.author_name is not None:
        post.author_name = body.author_name.strip() or "BidBharo Team"
    if body.status is not None:
        if body.status == "published" and post.published_at is None:
            post.published_at = _utc_now_naive()
        elif body.status == "draft":
            post.published_at = None
        post.status = body.status

    post.updated_at = _utc_now_naive()
    await log_audit_event(
        action="admin.blog_updated",
        tenant_id=admin.tenant_id,
        user_id=admin.user_id,
        resource_type="blog_post",
        resource_id=str(post.id),
        details={"slug": post.slug, "status": post.status},
        request=request,
        db=db,
    )
    await db.commit()
    await db.refresh(post)
    return _serialize_post(post, include_content=True)


@router.delete("/api/admin/blog/posts/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
async def admin_delete_blog_post(
    post_id: uuid.UUID,
    request: Request,
    admin: CurrentUser = Depends(require_admin_user),
    db: AsyncSession = Depends(get_db),
):
    post = (await db.execute(select(BlogPost).where(BlogPost.id == post_id))).scalar_one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail={"code": "blog_post_not_found"})

    slug = post.slug
    await db.delete(post)
    await log_audit_event(
        action="admin.blog_deleted",
        tenant_id=admin.tenant_id,
        user_id=admin.user_id,
        resource_type="blog_post",
        resource_id=str(post_id),
        details={"slug": slug},
        request=request,
        db=db,
    )
    await db.commit()
    return None
