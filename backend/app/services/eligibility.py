"""Loads what a verdict needs, runs the engine (services/verdict.py) and stores the result. The caller commits."""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    CompanyDocument,
    CompanyFact,
    ComplianceResult,
    CorrigendumChange,
    KnowledgeChunk,
    Tender,
    TenderRequirement,
)
from app.services import prebid_letter, verdict
from app.services.clause_text import sentences
from app.services.company_profile import CompanyProfile
from app.services.requirement_rules import RESOLVED, Context, Evaluation, Passage
from app.services.scheduler import today_ist

_TERM_RE = re.compile("|".join(rf"\b{re.escape(t.strip())}" for t in verdict.PASSAGE_TERMS), re.I)


@dataclass
class Loaded:
    tender: Tender
    requirements: list[TenderRequirement]
    facts: list[CompanyFact]
    docs: list[CompanyDocument]
    stored: dict[uuid.UUID, ComplianceResult]
    pending: int
    ctx: Context
    all_facts: CompanyProfile

    @property
    def answers(self) -> dict[uuid.UUID, dict]:
        return {rid: r.user_answer_jsonb for rid, r in self.stored.items() if r.user_answer_jsonb}

    def assess(self) -> verdict.Assessment:
        return verdict.assess(self.ctx, self.all_facts, answers=self.answers, pending_changes=self.pending)

    def fingerprint(self) -> str:
        return verdict.fingerprint(self.tender, self.requirements, self.facts, self.docs, self.pending)


async def _passages(db: AsyncSession, tenant_id: uuid.UUID, tender_id: uuid.UUID) -> list[Passage]:
    """Tender lines about joint ventures, MSE relief, similar work and the like, with their pages."""
    rows = (await db.execute(
        select(KnowledgeChunk.content, KnowledgeChunk.page_number)
        .where(KnowledgeChunk.tenant_id == tenant_id, KnowledgeChunk.tender_id == tender_id, KnowledgeChunk.is_superseded.is_(False),
               or_(*[KnowledgeChunk.content.ilike(f"%{t}%") for t in verdict.PASSAGE_TERMS]))
        .order_by(KnowledgeChunk.page_number, KnowledgeChunk.chunk_index).limit(500)
    )).all()
    out, seen = [], set()
    for content, page in rows:
        for s in sentences(content):
            if len(s) > 12 and _TERM_RE.search(s) and s not in seen:
                seen.add(s)
                out.append(Passage(s[:1200], page))
    return out


async def load(db: AsyncSession, tender_id: uuid.UUID, tenant_id: uuid.UUID) -> Loaded:
    tender = (await db.execute(select(Tender).where(Tender.id == tender_id, Tender.tenant_id == tenant_id))).scalar_one_or_none()
    if tender is None:
        raise HTTPException(status_code=404, detail="Tender not found")
    reqs = (await db.execute(
        select(TenderRequirement).where(TenderRequirement.tender_id == tender_id, TenderRequirement.tenant_id == tenant_id,
                                        TenderRequirement.is_superseded.is_(False))
        .order_by(TenderRequirement.page_number.nulls_last(), TenderRequirement.created_at, TenderRequirement.id)
    )).scalars().all()
    facts = (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == tenant_id).order_by(CompanyFact.created_at))).scalars().all()
    docs = (await db.execute(select(CompanyDocument).where(CompanyDocument.tenant_id == tenant_id))).scalars().all()
    stored = (await db.execute(select(ComplianceResult).where(ComplianceResult.tender_id == tender_id,
                                                              ComplianceResult.tenant_id == tenant_id))).scalars().all()
    pending = (await db.execute(select(func.count(CorrigendumChange.id)).where(
        CorrigendumChange.tender_id == tender_id, CorrigendumChange.tenant_id == tenant_id, CorrigendumChange.status == "pending"))).scalar() or 0
    ctx, everything = verdict.make_context(tender, list(reqs), list(facts), list(docs), await _passages(db, tenant_id, tender_id))
    return Loaded(tender, list(reqs), list(facts), list(docs), {r.requirement_id: r for r in stored}, int(pending), ctx, everything)


def row_payload(req: Any, ev: Evaluation) -> dict[str, Any]:
    details = ev.details()
    return {"status": ev.status, "company_value_display": ev.have, "deterministic_pass": None if ev.user_answer else ev.passed,
            "rationale": ev.rationale, "details": details, "query": prebid_letter.query_for(req, ev.status, details),
            "evidence": ev.evidence if ev.status in RESOLVED else []}


async def store(db: AsyncSession, data: Loaded) -> tuple[verdict.Assessment, list[dict]]:
    """Evaluate and save rows, verdict and readiness. Returns the assessment and the pre-bid questions. Does not commit."""
    a = data.assess()
    queries = []
    for row in a.rows:
        p = row_payload(row.req, row.ev)
        rec = data.stored.get(row.req.id)
        if rec is None:
            rec = ComplianceResult(id=uuid.uuid4(), tenant_id=data.tender.tenant_id, tender_id=data.tender.id, requirement_id=row.req.id)
            db.add(rec)
            data.stored[row.req.id] = rec
        rec.status, rec.company_value_display, rec.deterministic_pass = p["status"], p["company_value_display"], p["deterministic_pass"]
        rec.rationale, rec.details_jsonb, rec.matched_fact_ids_jsonb = p["rationale"], p["details"], p["evidence"]
        rec.pre_bid_query_draft = json.dumps(p["query"], ensure_ascii=False) if p["query"] else None
        rec.evaluated_at = func.now()
        if p["query"]:
            queries.append(p["query"])
    data.tender.readiness_score = a.readiness
    data.tender.summary_jsonb = {
        **(data.tender.summary_jsonb or {}), "eligibility_verdict": a.verdict, "credit_guard_active": a.verdict == verdict.NOT_ELIGIBLE,
        "disqualification_reasons": a.reasons, "profile_completeness_pct": a.completeness_pct, "eligibility_fingerprint": data.fingerprint(),
    }
    await db.flush()
    return a, queries


async def rerun_if_unlocked(db: AsyncSession, tender_id: uuid.UUID, tenant_id: uuid.UUID) -> verdict.Assessment | None:
    """Free re-check of a tender whose eligibility is already paid; nothing happens (and nothing is told) otherwise."""
    from app.services import credits as credits_svc

    unlocked = await credits_svc.unlocked_stages(db, tenant_id, [tender_id])
    if "eligibility" not in unlocked.get(tender_id, []):
        return None
    a, _ = await store(db, await load(db, tender_id, tenant_id))
    return a


def view(data: Loaded, a: verdict.Assessment, today: date | None = None) -> dict[str, Any]:
    """Go / no-go, path and routes for the Eligibility tab."""
    today = today or today_ist()
    ways = verdict.routes(data.ctx, today)
    return {"decision": verdict.decision(a, data.ctx, today), "path": verdict.path(a, ways), "routes": ways}
