"""Loads what a verdict needs, runs the engine (services/verdict.py) and stores the result. The caller commits."""
from __future__ import annotations

import asyncio
import json
import re
import uuid
from dataclasses import dataclass, replace
from datetime import date
from types import SimpleNamespace
from typing import Any

import structlog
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
    TenderDocument,
    TenderRequirement,
)
from app.services import clause_reader, prebid_letter, verdict
from app.services.clause_text import sentences
from app.services.company_profile import CompanyProfile
from app.services.requirement_rules import RESOLVED, Context, Evaluation, Passage
from app.services.scheduler import today_ist

logger = structlog.get_logger(__name__)

_TERM_RE = re.compile("|".join(rf"\b{re.escape(t.strip())}" for t in verdict.PASSAGE_TERMS), re.I)


# How the note on a corrigendum begins while its changes are looked for, and when that failed (services/ingestion.py).
CHANGES_UNKNOWN = ("We are looking for what", "Changes could not be detected", "Its changes were not looked for")

# What the rules read of a requirement.
_READ = ("id", "title", "category", "exact_snippet", "numeric_value", "unit", "is_mandatory", "clause_ref", "page_number", "citation_status")


def _detached(ctx: Context) -> Context:
    """The context without database objects, so that another thread can work on it: those may reach for the session."""
    return replace(ctx, requirements=[_plain(r) for r in ctx.requirements])


def _plain(r: Any) -> SimpleNamespace:
    """A clause quoted in an Indian language is judged by its meaning in English; the quote itself is what the user sees."""
    row = SimpleNamespace(**{k: getattr(r, k) for k in _READ})
    row.exact_snippet = getattr(r, "meaning_en", None) or row.exact_snippet
    return row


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
    unread: tuple[str, ...] = ()    # files of this tender whose conditions are not in it (yet)

    @property
    def answers(self) -> dict[uuid.UUID, dict]:
        return {rid: r.user_answer_jsonb for rid, r in self.stored.items() if r.user_answer_jsonb}

    async def assess(self) -> verdict.Assessment:
        """A long tender takes up to a second, so the rules run off the event loop."""
        a = await asyncio.to_thread(verdict.assess, _detached(self.ctx), self.all_facts, answers=self.answers, pending_changes=self.pending, unread_files=self.unread)
        for row, req in zip(a.rows, self.ctx.requirements):
            row.req = req
        return a

    async def what_if(self, w: verdict.WhatIf) -> dict:
        return await asyncio.to_thread(verdict.what_if, _detached(self.ctx), self.all_facts, w, answers=self.answers, pending_changes=self.pending, unread_files=self.unread)

    def fingerprint(self) -> str:
        return verdict.fingerprint(self.tender, self.requirements, self.facts, self.docs, self.pending, self.unread)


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
    passages = await _passages(db, tenant_id, tender_id)
    said = {p.text for p in passages}  # clauses in another language, which the search for English words did not find
    passages += [Passage(r.meaning_en[:1200], r.page_number) for r in reqs if r.meaning_en and _TERM_RE.search(r.meaning_en) and r.meaning_en not in said]
    ctx, everything = verdict.make_context(tender, list(reqs), list(facts), list(docs), passages)
    return Loaded(tender, list(reqs), list(facts), list(docs), {r.requirement_id: r for r in stored}, int(pending), ctx, everything,
                  await _unread_files(db, tender_id, tenant_id))


async def _unread_files(db: AsyncSession, tender_id: uuid.UUID, tenant_id: uuid.UUID) -> tuple[str, ...]:
    """Files that failed, still wait, or are a corrigendum whose changes nobody could name. A later file with the same name settles it."""
    files = (await db.execute(select(TenderDocument.filename, TenderDocument.processing_status, TenderDocument.processing_error).where(
        TenderDocument.tender_id == tender_id, TenderDocument.tenant_id == tenant_id, TenderDocument.doc_category != "boq")
        .order_by(TenderDocument.created_at))).all()
    out: dict[str, bool] = {}
    for name, status, note in files:
        read = status == "done" and not (note or "").startswith(CHANGES_UNKNOWN)
        if status != "rejected_invalid_doc":  # not a tender paper: the user was told
            out[name] = read
    return tuple(name for name, read in out.items() if not read)


def row_payload(req: Any, ev: Evaluation) -> dict[str, Any]:
    details = ev.details()
    return {"status": ev.status, "company_value_display": ev.have, "deterministic_pass": None if ev.user_answer else ev.passed,
            "rationale": ev.rationale, "details": details, "query": prebid_letter.query_for(req, ev.status, details),
            "evidence": ev.evidence if ev.status in RESOLVED else []}


async def store(db: AsyncSession, data: Loaded) -> tuple[verdict.Assessment, list[dict]]:
    """Evaluate and save rows, verdict and readiness. Returns the assessment and the pre-bid questions. Does not commit."""
    a = await data.assess()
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
    await db.flush()
    await db.refresh(data.tender, ["summary_jsonb"], with_for_update={"key_share": True})  # a file read or a corrigendum may have written it meanwhile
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


async def refresh_if_stale(db: AsyncSession, tender_id: uuid.UUID, tenant_id: uuid.UUID, *, always: bool = False) -> bool:
    """
    Save the verdict again, free, when the papers, the tender or our rules changed since it was saved. The tender list, the
    page header, Ask and the bid file read the saved one. Only for a paid check of a bid still being prepared: after that the
    saved verdict is the record of what we said. `always`: also when only the calendar moved (a certificate has expired).
    """
    from app.services import credits as credits_svc
    from app.services.desk import OPEN_STAGES

    tender = (await db.execute(select(Tender).where(
        Tender.id == tender_id, Tender.tenant_id == tenant_id, Tender.bid_stage.in_(OPEN_STAGES),
        Tender.summary_jsonb["eligibility_verdict"].astext.is_not(None),
    ).with_for_update(skip_locked=True).execution_options(populate_existing=True))).scalar_one_or_none()
    if tender is None or "eligibility" not in (await credits_svc.unlocked_stages(db, tenant_id, [tender_id])).get(tender_id, []):
        return False
    data = await load(db, tender_id, tenant_id)
    if not always and (tender.summary_jsonb or {}).get("eligibility_fingerprint") == data.fingerprint():
        return False
    await store(db, data)
    return True


async def refresh_open_verdicts() -> int:
    """Nightly: every paid check of an open tender, each in its own transaction. Returns how many were saved."""
    from app.core.database import db_session
    from app.core.deadlines import still_open
    from app.services.desk import OPEN_STAGES

    async with db_session() as db:
        rows = (await db.execute(select(Tender.id, Tender.tenant_id).where(
            Tender.bid_stage.in_(OPEN_STAGES), or_(Tender.closing_at.is_(None), still_open(Tender.closing_at)),
            Tender.summary_jsonb["eligibility_verdict"].astext.is_not(None)))).all()
    saved = 0
    for tender_id, tenant_id in rows:
        await asyncio.sleep(0)      # let waiting requests in between two tenders
        try:
            async with db_session() as db:
                saved += await refresh_if_stale(db, tender_id, tenant_id, always=True)
                await db.commit()
        except Exception as exc:  # one odd tender must not keep the others from being refreshed
            logger.warning("verdict_refresh_failed", tender_id=str(tender_id), error=str(exc)[:200])
    logger.info("verdicts_refreshed", saved=saved, looked_at=len(rows))
    return saved


async def view(data: Loaded, a: verdict.Assessment, today: date | None = None) -> dict[str, Any]:
    """Go / no-go, path and routes for the Eligibility tab."""
    today = today or today_ist()
    ways = await asyncio.to_thread(verdict.routes, _detached(data.ctx), today)
    readings = clause_reader.for_page(data.tender, a.open_rows)  # an AI explanation beside a row; no row is decided by it
    path = [{**p, "reading": readings.get(p["requirement_id"])} for p in verdict.path(a, ways)]
    return {"decision": verdict.decision(a, data.ctx, today), "path": path, "routes": ways}
