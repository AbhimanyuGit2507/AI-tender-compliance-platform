"""
BidBharo — Dynamic Cost Governor & Live Telemetry Service.

Quality-first, edge-case-triggered budget guard:
  - NORMAL   (spend < soft_cap):  Full flagship quality & full max_tokens.
  - ECONOMY  (soft <= spend < hard): Route overflow/OCR to cheaper model when configured
                                     and tighten max_tokens; logs baseline_cost_inr vs cost_inr.
  - HARD_CAP (spend >= hard):     Throttle non-critical overflow calls (e.g., extra OCR pages)
                                     and tightly bound core completion tokens so no tender ever
                                     creates a negative-margin tail.

All telemetry writes are non-fatal (exceptions are logged and swallowed so user workflows never fail).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Literal

import structlog
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.model_rates import estimate_cost_inr
from app.models import LLMCall

logger = structlog.get_logger(__name__)

BudgetMode = Literal["normal", "economy", "hard_cap"]

# Tight token caps used ONLY when dynamic economy or hard_cap engages (never on normal tenders).
_ECONOMY_MAX_TOKENS: dict[str, int] = {
    "ocr": 2048,
    "extraction": 6144,
    "rag_query": 900,
    "methodology": 2800,
    "qc_and_hse": 2200,
    "audit": 1100,
    "company_doc_extraction": 1200,
}

_HARD_CAP_MAX_TOKENS: dict[str, int] = {
    "ocr": 0,  # skip extra OCR pages past hard cap
    "extraction": 3072,
    "rag_query": 600,
    "methodology": 1800,
    "qc_and_hse": 1400,
    "audit": 800,
    "company_doc_extraction": 800,
}


@dataclass
class BudgetDecision:
    mode: BudgetMode
    spend_inr: float
    effective_max_tokens: int
    prefer_cheaper_model: bool
    skip_call: bool
    downgraded: bool
    reason: str | None


async def get_tender_spend_inr(tender_id: uuid.UUID | None) -> float:
    """Cumulative live INR spend recorded for a single tender (0.0 if unknown or DB unavailable)."""
    if tender_id is None:
        return 0.0
    try:
        async with get_session_factory()() as db:
            val = (
                await db.execute(
                    select(func.coalesce(func.sum(LLMCall.cost_inr), 0.0))
                    .where(LLMCall.tender_id == tender_id)
                )
            ).scalar_one()
            return float(val or 0.0)
    except Exception as exc:
        logger.debug("cost_governor_spend_lookup_skipped", error=str(exc)[:120])
        return 0.0


async def evaluate_tender_budget(
    *,
    tender_id: uuid.UUID | None,
    operation_type: str,
    requested_max_tokens: int,
    ocr_page_index: int | None = None,
) -> BudgetDecision:
    """Decide whether this call runs at full quality or engages dynamic cost reduction."""
    settings = get_settings()
    if not getattr(settings, "cost_governor_enabled", True):
        return BudgetDecision("normal", 0.0, requested_max_tokens, False, False, False, None)

    spend = await get_tender_spend_inr(tender_id)
    soft = float(getattr(settings, "tender_soft_budget_inr", 18.0))
    hard = float(getattr(settings, "tender_hard_budget_inr", 40.0))
    ocr_econ_page = int(getattr(settings, "ocr_economy_after_page", 12))

    # Hard cap check first
    if tender_id is not None and spend >= hard:
        cap = _HARD_CAP_MAX_TOKENS.get(operation_type, min(requested_max_tokens, 1024))
        skip = operation_type == "ocr"
        return BudgetDecision(
            mode="hard_cap",
            spend_inr=spend,
            effective_max_tokens=0 if skip else min(requested_max_tokens, cap),
            prefer_cheaper_model=True,
            skip_call=skip,
            downgraded=True,
            reason="budget_hard_cap",
        )

    # Soft cap check (edge case: heavy tender approaching ₹18)
    if tender_id is not None and spend >= soft:
        cap = _ECONOMY_MAX_TOKENS.get(operation_type, min(requested_max_tokens, 2048))
        return BudgetDecision(
            mode="economy",
            spend_inr=spend,
            effective_max_tokens=min(requested_max_tokens, cap),
            prefer_cheaper_model=True,
            skip_call=False,
            downgraded=True,
            reason="budget_soft_cap",
        )

    # OCR overflow check (pages past ocr_economy_after_page switch to cheaper/tighter OCR)
    if operation_type == "ocr" and ocr_page_index is not None and ocr_page_index > ocr_econ_page:
        return BudgetDecision(
            mode="economy",
            spend_inr=spend,
            effective_max_tokens=min(requested_max_tokens, _ECONOMY_MAX_TOKENS["ocr"]),
            prefer_cheaper_model=True,
            skip_call=False,
            downgraded=True,
            reason="ocr_page_overflow",
        )

    return BudgetDecision("normal", spend, requested_max_tokens, False, False, False, None)


def compute_baseline_cost_inr(
    *,
    actual_cost_inr: float,
    downgraded: bool,
    primary_model: str,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
    requested_max_tokens: int | None = None,
    effective_max_tokens: int | None = None,
) -> float:
    """Estimate what a downgraded call would have cost at full primary model/budget so analytics show real savings."""
    if not downgraded:
        return actual_cost_inr
    if primary_model and (input_tokens or output_tokens):
        primary_cost = estimate_cost_inr(primary_model, input_tokens, output_tokens, cached_tokens)
        # If output was capped lower than requested, attribute conservative baseline uplift only from observed ratio
        return max(actual_cost_inr, primary_cost)
    if requested_max_tokens and effective_max_tokens is not None and effective_max_tokens < requested_max_tokens:
        # When an OCR page is skipped, baseline equals a typical OCR page cost (~₹0.42 on qwen vision)
        return max(actual_cost_inr, 0.42)
    return actual_cost_inr


async def record_cost_event(
    *,
    operation_type: str,
    tier: str,
    provider: str,
    model_id: str,
    cost_inr: float,
    tenant_id: uuid.UUID | None = None,
    tender_id: uuid.UUID | None = None,
    input_tokens: int = 0,
    cached_tokens: int = 0,
    output_tokens: int = 0,
    baseline_cost_inr: float | None = None,
    downgraded: bool = False,
    downgrade_reason: str | None = None,
    latency_ms: int = 0,
) -> None:
    """Persist one billed AI or external API call into `llm_calls` (fail-safe, isolated DB session)."""
    try:
        async with get_session_factory()() as db:
            db.add(
                LLMCall(
                    tenant_id=tenant_id,
                    tender_id=tender_id,
                    operation_type=(operation_type or "unknown")[:64],
                    tier=(tier or "tier1")[:24],
                    provider=(provider or "unknown")[:48],
                    model_id=(model_id or "unknown")[:128],
                    input_tokens=max(0, int(input_tokens or 0)),
                    cached_tokens=max(0, int(cached_tokens or 0)),
                    output_tokens=max(0, int(output_tokens or 0)),
                    cost_inr=float(max(0.0, cost_inr)),
                    baseline_cost_inr=float(max(0.0, baseline_cost_inr if baseline_cost_inr is not None else cost_inr)),
                    downgraded=bool(downgraded),
                    downgrade_reason=(downgrade_reason or None),
                    latency_ms=max(0, int(latency_ms or 0)),
                )
            )
            await db.commit()
    except Exception as exc:
        logger.debug("cost_event_persist_skipped", op=operation_type, error=str(exc)[:140])

