"""Per-model AI prices, used to log what each call costs."""
from __future__ import annotations

import structlog

from app.core.config import get_settings

logger = structlog.get_logger(__name__)

# USD per 1M tokens: (input, cached input, output). Where a provider publishes no cached rate, input is used.
# Add the model here when a default in core/config.py changes (tests enforce it).
MODEL_RATES_USD: dict[str, tuple[float, float, float]] = {
    "openai/gpt-oss-120b": (0.33, 0.17, 0.71),        # Groq
    "openai/gpt-oss-20b": (0.17, 0.17, 0.36),         # Groq, when the larger model has no room left
    "qwen/qwen3.8-27b": (0.80, 0.80, 4.00),           # Groq vision
    "gemini-3.5-flash-lite": (0.30, 0.03, 2.50),      # Gemini API
    "google/gemini-3.5-flash-lite": (0.30, 0.03, 2.50),  # OpenRouter, Google's standard rate
    "google/gemini-3.6-flash": (0.75, 0.075, 3.75),     # until 2026-12-31; 1.50 / 0.15 / 7.50 from 2027-01-01
    # Retired, but an old OPENROUTER_MODEL_* env override can still name them.
    "google/gemini-2.0-flash-001": (0.10, 0.10, 0.40),
    "anthropic/claude-3.5-sonnet": (3.00, 3.00, 15.00),
    "openai/o3-mini": (1.10, 1.10, 4.40),
    "deepseek/deepseek-chat": (0.14, 0.14, 0.28),
    "deepseek/deepseek-r1": (0.55, 0.55, 2.19),
}


def estimate_cost_inr(model: str, input_tokens: int, output_tokens: int, cached_tokens: int = 0) -> float:
    """Cost of one call in INR at the model's own rates. cached_tokens is the part of input_tokens served
    from the provider's prompt cache."""
    rates = MODEL_RATES_USD.get(model)
    if rates is None:
        logger.warning("llm_model_rate_missing", model=model)
        rates = max(MODEL_RATES_USD.values(), key=lambda r: r[2])  # over-estimate rather than under
    usd_in, usd_cached, usd_out = rates
    usd = (input_tokens - cached_tokens) * usd_in + cached_tokens * usd_cached + output_tokens * usd_out
    return usd * get_settings().usd_to_inr / 1_000_000
