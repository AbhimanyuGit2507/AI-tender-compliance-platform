"""
BidBharo — Was our verdict right? Asked once a tender has a result; feeds the accuracy view in the admin panel.
GET /api/tenders/{id}/verdict-feedback   — whether to ask, the clauses we judged, and the answer given
PUT /api/tenders/{id}/verdict-feedback   — yes / no, why, and which clauses we got wrong
"""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_registered_user
from app.models import ComplianceResult, Tender, TenderRequirement, VerdictFeedback
from app.services import credits as credits_svc

router = APIRouter(prefix="/api/tenders", tags=["tenders"])

WITH_RESULT = ("won", "lost")
JUDGED = ("COMPLIANT", "NON_COMPLIANT")  # clauses where we gave a definite answer


async def _verdict(db: AsyncSession, tender_id: uuid.UUID, user: CurrentUser) -> tuple[Tender, str | None]:
    """The tender and our verdict on it, or None when eligibility was never paid or checked."""
    tender = (await db.execute(select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id))).scalar_one_or_none()
    if tender is None:
        raise HTTPException(status_code=404, detail="Tender not found")
    paid = "eligibility" in (await credits_svc.unlocked_stages(db, user.tenant_id, [tender_id]))[tender_id]
    return tender, (tender.summary_jsonb or {}).get("eligibility_verdict") if paid else None


async def _clauses(db: AsyncSession, tender_id: uuid.UUID) -> list[Any]:
    return (await db.execute(
        select(TenderRequirement.id, TenderRequirement.category, TenderRequirement.title, ComplianceResult.status)
        .join(ComplianceResult, ComplianceResult.requirement_id == TenderRequirement.id)
        .where(TenderRequirement.tender_id == tender_id, ComplianceResult.status.in_(JUDGED))
        .order_by(TenderRequirement.category, TenderRequirement.title))).all()


async def _stored(db: AsyncSession, tender_id: uuid.UUID) -> VerdictFeedback | None:
    return (await db.execute(select(VerdictFeedback).where(VerdictFeedback.tender_id == tender_id))).scalar_one_or_none()


def _answer(f: VerdictFeedback | None) -> dict[str, Any] | None:
    return {"was_right": f.was_right, "reason": f.reason,
            "wrong_requirement_ids": [c["requirement_id"] for c in f.clauses_jsonb if c["wrong"]]} if f else None


@router.get("/{tender_id}/verdict-feedback")
async def get_verdict_feedback(tender_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                               user: CurrentUser = Depends(get_registered_user)):
    tender, verdict = await _verdict(db, tender_id, user)
    feedback = await _stored(db, tender_id)
    can_answer = bool(verdict) and tender.bid_stage in WITH_RESULT
    return {"ask": can_answer and feedback is None, "can_answer": can_answer, "verdict": verdict,
            "clauses": [{"requirement_id": str(r.id), "category": r.category, "title": r.title, "status": r.status}
                        for r in await _clauses(db, tender_id)] if can_answer else [],
            "feedback": _answer(feedback)}


class VerdictAnswer(BaseModel):
    was_right: bool
    reason: str | None = Field(default=None, max_length=1000)
    wrong_requirement_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)


@router.put("/{tender_id}/verdict-feedback")
async def save_verdict_feedback(tender_id: uuid.UUID, body: VerdictAnswer, db: AsyncSession = Depends(get_db),
                                user: CurrentUser = Depends(get_registered_user)):
    tender, verdict = await _verdict(db, tender_id, user)
    if not verdict or tender.bid_stage not in WITH_RESULT:
        raise HTTPException(status_code=409, detail={
            "code": "no_result_yet", "message": "Mark the tender won or lost first. We can only ask about a verdict we gave."})
    wrong = set() if body.was_right else set(body.wrong_requirement_ids)
    clauses = [{"requirement_id": str(r.id), "category": r.category, "status": r.status, "wrong": r.id in wrong}
               for r in await _clauses(db, tender_id)]
    f = await _stored(db, tender_id)
    if f is None:
        f = VerdictFeedback(tenant_id=user.tenant_id, tender_id=tender_id)
        db.add(f)
    f.user_id, f.was_right, f.reason, f.clauses_jsonb = user.user_id, body.was_right, (body.reason or "").strip() or None, clauses
    await db.commit()
    return _answer(f)


async def accuracy(db: AsyncSession) -> dict[str, Any]:
    """
    For the admin panel. A clause counts as right when the whole verdict was right, or when the customer named other
    clauses as the wrong ones. A "no" that names no clause counts against the verdict but against no clause type.
    """
    rows = (await db.execute(select(VerdictFeedback, Tender.title).join(Tender, Tender.id == VerdictFeedback.tender_id)
                             .order_by(VerdictFeedback.updated_at.desc()))).all()
    by: dict[str, list[int]] = {}
    unnamed = 0
    for f, _ in rows:
        if not f.was_right and not any(c["wrong"] for c in f.clauses_jsonb):
            unnamed += 1
            continue
        for c in f.clauses_jsonb:
            n = by.setdefault(c["category"], [0, 0])
            n[0] += 1
            n[1] += bool(c["wrong"])
    right = sum(f.was_right for f, _ in rows)
    return {
        "answers": len(rows), "right": right, "wrong_without_clause": unnamed,
        "accuracy_pct": round(100 * right / len(rows), 1) if rows else None,
        "by_clause_type": sorted(({"category": k, "judged": n, "wrong": w, "accuracy_pct": round(100 * (n - w) / n, 1)}
                                  for k, (n, w) in by.items()), key=lambda x: x["accuracy_pct"]),
        "recent_wrong": [{"tender_title": title, "reason": f.reason, "at": f.updated_at.isoformat() + "Z",
                          "clauses": sorted({c["category"] for c in f.clauses_jsonb if c["wrong"]})}
                         for f, title in rows if not f.was_right][:20],
    }
