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

import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CorrigendumChange, Tender, TenderRequirement
from app.services.llm_router import LLMTier, get_llm_router

logger = structlog.get_logger(__name__)

IMPACT_TYPES = ("major", "minor", "deadline_extension", "scope_change", "financial_criteria")
MAX_CORRIGENDUM_CHARS = 40_000


def _norm_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def _grounded(updated_text: str, source_words: set[str]) -> bool:
    """At least 60% of the quoted words must occur in the corrigendum text."""
    words = _norm_words(updated_text)
    if not words:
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


async def detect_corrigendum_changes(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    tender_id: uuid.UUID,
    doc_id: uuid.UUID,
    corrigendum_text: str,
) -> int:
    """
    Detect changes with the LLM and replace this document's CorrigendumChange rows. Does NOT commit.
    Raises LLMUnavailableError when no AI provider is available.
    """
    text = (corrigendum_text or "").strip()[:MAX_CORRIGENDUM_CHARS]
    if not text:
        return 0

    tender = await db.get(Tender, tender_id)
    reqs = (await db.execute(
        select(TenderRequirement).where(
            TenderRequirement.tender_id == tender_id,
            TenderRequirement.tenant_id == tenant_id,
            TenderRequirement.is_superseded == False,  # noqa: E712
        ).limit(60)
    )).scalars().all()
    req_lines = "\n".join(
        f"[{i}] {r.clause_ref or 'N/A'} | {r.title} | {(r.exact_snippet or '')[:200]}" for i, r in enumerate(reqs)
    ) or "(none extracted)"
    facts = (
        f"Closing date: {tender.closing_at.isoformat() if tender and tender.closing_at else 'unknown'}; "
        f"Estimated value INR: {tender.estimated_value_inr if tender else 'unknown'}; "
        f"EMD INR: {tender.emd_inr if tender else 'unknown'}"
    )

    prompt = f"""You compare an Indian government tender corrigendum/addendum against the original tender.
List ONLY changes the corrigendum explicitly makes. Quote "updated_text" verbatim from the corrigendum.
Do not invent changes. If nothing changes, return {{"changes": []}}.

ORIGINAL TENDER FACTS: {facts}
ORIGINAL REQUIREMENTS (index | clause | title | text):
{req_lines}

<corrigendum>
{text}
</corrigendum>

Return ONLY JSON:
{{"changes": [{{"field_name": "short name of what changed (e.g. Bid submission end date, EMD, Clause 4.2 turnover)",
  "original_text": "the original value/text if stated in the corrigendum or the requirement list, else empty",
  "updated_text": "verbatim new text from the corrigendum",
  "impact_type": "major|minor|deadline_extension|scope_change|financial_criteria",
  "impact_summary": "one sentence on what this means for a bidder",
  "requirement_index": integer index from the list above or null}}]}}"""

    resp = await get_llm_router().complete(
        tier=LLMTier.FAST_TEXT,
        messages=[{"role": "user", "content": prompt}],
        tenant_id=tenant_id,
        tender_id=tender_id,
        operation_type="corrigendum_detection",
        max_tokens=2500,
        temperature=0.0,
    )
    data = _parse_json(resp.content) or {}
    source_words = set(_norm_words(text))

    await db.execute(delete(CorrigendumChange).where(
        CorrigendumChange.tender_id == tender_id,
        CorrigendumChange.tenant_id == tenant_id,
        CorrigendumChange.corrigendum_doc_id == doc_id,
    ))
    count = 0
    for ch in (data.get("changes") or [])[:50]:
        if not isinstance(ch, dict):
            continue
        updated = str(ch.get("updated_text") or "").strip()
        if not _grounded(updated, source_words):
            continue
        idx = ch.get("requirement_index")
        target = reqs[idx] if isinstance(idx, int) and 0 <= idx < len(reqs) else None
        impact = ch.get("impact_type") if ch.get("impact_type") in IMPACT_TYPES else "minor"
        db.add(CorrigendumChange(
            tenant_id=tenant_id,
            tender_id=tender_id,
            corrigendum_doc_id=doc_id,
            target_req_id=target.id if target else None,
            field_name=(str(ch.get("field_name") or "Change"))[:128],
            original_text=str(ch.get("original_text") or (target.exact_snippet if target else "") or ""),
            updated_text=updated,
            impact_type=impact,
            impact_summary=str(ch.get("impact_summary") or "") or None,
        ))
        count += 1
    await db.flush()
    logger.info("corrigendum_changes_detected", tender_id=str(tender_id), doc_id=str(doc_id), changes=count)
    return count
