"""
BidBharo — Corrigendum change detection.

Reads an ingested corrigendum/addendum and records what it changes (CorrigendumChange rows),
so GET /api/corrigendum/{tender_id} can show Original vs Updated. Re-running for the same
document replaces its previous rows. Changes are only kept when the updated text is actually
found in the corrigendum (no invented changes).
"""
from __future__ import annotations

import json
import re
import uuid
from typing import Any

import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CorrigendumChange, KnowledgeChunk, Tender, TenderRequirement
from app.services import citations, corrigendum_apply, corrigendum_rules, eligibility
from app.services.money_parse import fold_digits
from app.services.llm_router import LLMRequestTooLargeError, LLMTier, LLMUnavailableError, get_llm_router, without_model

logger = structlog.get_logger(__name__)

IMPACT_TYPES = ("major", "minor", "deadline_extension", "scope_change", "financial_criteria")
MAX_CORRIGENDUM_CHARS = 40_000
TRIES = 3  # with another model each time, when an answer cannot be used


def _norm_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9\u0900-\u0963\u0970-\u0dff]+", fold_digits(text or "").lower())


def _grounded(updated_text: str, source_words: set[str]) -> bool:
    """At least 60% of the quoted words, and every number in them, must occur in the corrigendum text."""
    words = _norm_words(updated_text)
    if not words or any(w not in source_words for w in words if any(c.isdigit() for c in w)):
        return False
    return sum(1 for w in words if w in source_words) / len(words) >= 0.6


def _parse_json(raw: str) -> dict | None:
    raw = (raw or "").strip()
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


async def _pages(db: AsyncSession, tenant_id: uuid.UUID, doc_id: uuid.UUID) -> citations.PageIndex:
    """The corrigendum's page texts, from its stored chunks."""
    rows = (await db.execute(select(KnowledgeChunk.page_number, KnowledgeChunk.content).where(
        KnowledgeChunk.tenant_id == tenant_id, KnowledgeChunk.doc_id == doc_id).order_by(KnowledgeChunk.chunk_index))).all()
    texts: dict[int, str] = {}
    for page, content in rows:
        if page:
            texts[page] = f"{texts.get(page, '')}\n{content}"
    return citations.PageIndex([texts.get(i, "") for i in range(1, max(texts, default=0) + 1)])


async def detect_corrigendum_changes(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    tender_id: uuid.UUID,
    doc_id: uuid.UUID,
    corrigendum_text: str,
    unchecked: list[str] | None = None,
) -> int:
    """
    Detect changes with the LLM and replace this document's undecided CorrigendumChange rows; the ones the user
    accepted or dismissed stay. Tells the company and checks eligibility again (free). Does NOT commit.
    Raises LLMUnavailableError when no AI answer could be used, unless the rules (corrigendum_rules.py) found changes
    themselves: those are kept, and the reason is added to `unchecked`, because the rest of the file was not looked at.
    """
    text = (corrigendum_text or "").strip()[:MAX_CORRIGENDUM_CHARS]
    if not text:
        return 0

    tender = await db.get(Tender, tender_id)
    reqs = (await db.execute(
        select(TenderRequirement).where(
            TenderRequirement.tender_id == tender_id,
            TenderRequirement.tenant_id == tenant_id,
            TenderRequirement.is_superseded.is_(False),
            TenderRequirement.source_doc_id.is_distinct_from(doc_id),   # the corrigendum's own text is not the original
        ).order_by(TenderRequirement.page_number.nulls_last(), TenderRequirement.created_at).limit(60)
    )).scalars().all()
    def req_lines(quote: int) -> str:
        return "\n".join(f"[{i}] {r.clause_ref or 'N/A'} | {r.title} | {(r.exact_snippet or '')[:quote]}"
                         for i, r in enumerate(reqs)) or "(none extracted)"

    facts = (
        f"Closing date: {tender.closing_at.isoformat() if tender and tender.closing_at else 'unknown'}; "
        f"Estimated value INR: {tender.estimated_value_inr if tender else 'unknown'}; "
        f"EMD INR: {tender.emd_inr if tender else 'unknown'}"
    )

    def build_prompt(part: str, quote: int) -> str:
        return f"""You compare an Indian government tender corrigendum/addendum against the original tender.
List ONLY changes the corrigendum explicitly makes. Quote "updated_text" verbatim from the corrigendum.
Do not invent changes. If nothing changes, return {{"changes": []}}.

ORIGINAL TENDER FACTS: {facts}
ORIGINAL REQUIREMENTS (index | clause | title | text):
{req_lines(quote)}

<corrigendum>
{part}
</corrigendum>

Return ONLY JSON:
{{"changes": [{{"field_name": "short name of what changed (e.g. Bid submission end date, EMD, Clause 4.2 turnover)",
  "original_text": "the original value/text if stated in the corrigendum or the requirement list, else empty",
  "updated_text": "verbatim new text from the corrigendum",
  "impact_type": "major|minor|deadline_extension|scope_change|financial_criteria",
  "impact_summary": "one sentence on what this means for a bidder",
  "requirement_index": integer index from the list above or null}}]}}"""

    async def read(part: str, quote: int = 200) -> list:
        """
        The changes in this text. A text no AI provider accepts at once is read in halves: nothing is left out. An answer
        that is no list of changes says nothing about the file, so another model is asked.
        """
        writer = None
        try:
            for attempt in range(TRIES):
                with without_model(writer):
                    resp = await get_llm_router().complete(
                        tier=LLMTier.FAST_TEXT, messages=[{"role": "user", "content": build_prompt(part, quote)}], tenant_id=tenant_id,
                        tender_id=tender_id, operation_type="corrigendum_detection", max_tokens=2500, temperature=0.0)
                found = (_parse_json(resp.content) or {}).get("changes")
                if isinstance(found, list):
                    return found
                writer = resp.model_id
                logger.warning("corrigendum_answer_unusable", tender_id=str(tender_id), attempt=attempt + 1, model=writer)
        except LLMRequestTooLargeError:
            if quote > 60:
                return await read(part, 60)
            if len(part) < 1500:
                raise
            cut = part.rfind("\n", len(part) // 3, len(part) // 2 + 1)
            cut = cut if cut > 0 else len(part) // 2
            return [*await read(part[:cut], quote), *await read(part[cut:], quote)]
        raise LLMUnavailableError(LLMTier.FAST_TEXT, "no usable list of changes")

    ended = corrigendum_apply.cancellation(text)
    by_rule = corrigendum_rules.find_changes(text, tender) if tender is not None and ended is None else []
    try:
        changes = await read(text)
    except LLMUnavailableError as exc:
        if ended is None and not by_rule:
            raise
        changes = []  # what the rules are sure of matters more than what the AI could add
        if unchecked is not None:
            unchecked.append(str(exc)[:200])
    if ended is not None:  # said once, whether the AI listed it or not
        changes = [{"field_name": "Tender cancelled", "updated_text": ended, "impact_type": "major",
                    "impact_summary": "The department has cancelled this tender. Accept this to stop its reminders and to ask for your EMD back."},
                   *(c for c in changes if not (isinstance(c, dict) and corrigendum_apply.cancellation(str(c.get("updated_text") or ""))))]
    data = {"changes": changes}
    source_words = set(_norm_words(text))

    await db.execute(delete(CorrigendumChange).where(
        CorrigendumChange.tender_id == tender_id,
        CorrigendumChange.tenant_id == tenant_id,
        CorrigendumChange.corrigendum_doc_id == doc_id,
        CorrigendumChange.status == "pending",
    ))
    kept = (await db.execute(select(CorrigendumChange.updated_text, CorrigendumChange.field_key).where(
        CorrigendumChange.tender_id == tender_id, CorrigendumChange.tenant_id == tenant_id,
        CorrigendumChange.corrigendum_doc_id == doc_id))).all()
    decided, fields = {citations.normalize(t) for t, _ in kept}, {k for _, k in kept if k}
    pages, source = await _pages(db, tenant_id, doc_id), citations.normalize(corrigendum_text)
    count = 0
    for ch in (data.get("changes") or [])[:50]:
        if not isinstance(ch, dict):
            continue
        updated = str(ch.get("updated_text") or "").strip()
        if not _grounded(updated, source_words) or citations.normalize(updated) in decided:
            continue
        cancels = ch.get("updated_text") == ended
        idx = ch.get("requirement_index")
        target = reqs[idx] if isinstance(idx, int) and 0 <= idx < len(reqs) else None
        name = str(ch.get("field_name") or "Change")[:128]
        target = None if cancels else corrigendum_apply.match_requirement(updated, name, target, list(reqs))
        # Only an exact quote is read for a value; anything else is left for the user to type.
        exact = citations.normalize(updated) in source
        field = corrigendum_apply.field_of(name, updated) if tender and not cancels else None
        old = corrigendum_apply.current_value(tender, field) if field else None
        value: Any = corrigendum_apply.read_value(field, updated, old) if field and exact else None
        if field and exact and value is None:  # a quote cut short by the AI: the rule read the whole sentence
            value = next((r.new for r in by_rule if r.field is field and citations.normalize(updated) in citations.normalize(r.quote)), None)
        if field is None and target is not None and exact and corrigendum_apply.is_deletion(updated):
            value = {"deleted": True}
        if cancels:
            value = {"cancelled": True}
        if field:
            fields.add(field.key)
        cite = citations.verify(updated, None, pages)
        impact = ch.get("impact_type") if ch.get("impact_type") in IMPACT_TYPES else "minor"
        db.add(CorrigendumChange(
            tenant_id=tenant_id,
            tender_id=tender_id,
            corrigendum_doc_id=doc_id,
            target_req_id=target.id if target else None,
            field_name=name,
            original_text=str(ch.get("original_text") or (target.exact_snippet if target else "") or ""),
            updated_text=updated,
            impact_type=impact,
            impact_summary=str(ch.get("impact_summary") or "") or None,
            page_number=cite.page_number,
            citation_status=citations.VERIFIED if cite.page_number else cite.status,
            field_key=field.key if field else None,
            old_value_jsonb=old,
            new_value_jsonb=value,
        ))
        count += 1
    for r in by_rule:  # what the AI missed
        if r.field.key in fields or citations.normalize(r.quote) not in source:
            continue
        cite = citations.verify(r.quote, None, pages)
        db.add(CorrigendumChange(
            tenant_id=tenant_id, tender_id=tender_id, corrigendum_doc_id=doc_id, field_name=r.field.label, original_text="", updated_text=r.quote,
            impact_type="deadline_extension" if r.field.kind == "date" else "financial_criteria", page_number=cite.page_number,
            citation_status=citations.VERIFIED if cite.page_number else cite.status, field_key=r.field.key, old_value_jsonb=r.old, new_value_jsonb=r.new))
        count += 1
    await db.flush()
    if count and tender is not None:
        await corrigendum_apply.notify(
            db, tender, f"Corrigendum: {tender.title}",
            f"{count} change{'s' if count > 1 else ''} found. Read and accept {'them' if count > 1 else 'it'} to update this tender.", f"corr-found:{doc_id}")
        await eligibility.rerun_if_unlocked(db, tender_id, tenant_id)
    logger.info("corrigendum_changes_detected", tender_id=str(tender_id), doc_id=str(doc_id), changes=count)
    return count
