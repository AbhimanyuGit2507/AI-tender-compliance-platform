"""BidBharo — L1 / AOC Market Intelligence API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.services.market_intel import get_awards_stats, get_tender_history, get_winner_profile

router = APIRouter(prefix="/api/intel", tags=["market_intel"])


@router.get("/awards")
async def awards_overview(
    group_by: str = Query("winner", pattern="^(winner|dept|cat)$"),
    state: str | None = Query(None, max_length=64),
    category: str | None = Query(None, max_length=80),
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    return await get_awards_stats(db, group_by=group_by, state=state, category=category)


@router.get("/winner/{slug}")
async def winner_detail(
    slug: str,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    return await get_winner_profile(db, slug)


@router.get("/tender/{irn}/history")
async def tender_award_history(
    irn: str,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    return await get_tender_history(db, irn)

