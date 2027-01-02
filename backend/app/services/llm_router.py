"""
BidKaro — LLM Router Service (10/10 Resilient Multi-Provider Circuit Breaker)
Unified routing across:
  - Tier 0: Deterministic (₹0.00 / $0.00 — Lexical Sieve, Combinatorial Procurement Math)
  - Tier 1: Fast Text & Extraction (Groq Llama 3.1 8B, 800+ tok/s)
  - Tier 2: Multimodal OCR (Google Gemini Flash-Lite)
  - Tier 3: Legal & Technical Reasoning (DeepSeek-V3/R1 via OpenRouter, Groq Llama 3.3 70B, or Gemini Pro)

Features automatic circuit-breaker fallback:
If a primary provider is unavailable, unconfigured, or rate-limited (HTTP 429/503),
the router automatically cascades to the next operational provider in <200ms.
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from collections.abc import AsyncIterator, Awaitable, Callable
from enum import Enum
from typing import Any

import httpx
import structlog

from app.core.config import get_settings
from app.core.model_rates import estimate_cost_inr
from app.services import pace

logger = structlog.get_logger(__name__)


AI_UNAVAILABLE_DETAIL = {
    "code": "ai_unavailable",
    "message": "The AI service is temporarily unavailable. No credits were charged. Please try again shortly.",
}


class LLMUnavailableError(RuntimeError):
    """Raised when every configured LLM provider failed (or none is configured)."""

    def __init__(self, tier: "LLMTier | str", message: str = "All AI providers are unavailable"):
        super().__init__(message)
        self.tier = tier
        self.retry_after: float | None = None  # seconds, when the provider said when it will answer again


class LLMRequestTooLargeError(LLMUnavailableError):
    """The prompt is larger than every configured provider accepts per minute. Send less text at a time."""


class LLMTruncatedError(RuntimeError):
    """The model stopped at its output-token limit (finish_reason == "length"): the answer is incomplete."""


async def with_less_text(ask: Callable[[float], Awaitable[Any]]) -> Any:
    """`ask(share)` sends that share of a long text; less is sent only when no provider accepts the whole of it."""
    for share in (1.0, 0.6):
        try:
            return await ask(share)
        except LLMRequestTooLargeError:
            logger.info("llm_sending_less_text", share=share)
    return await ask(0.35)


class LLMTier(str, Enum):
    DETERMINISTIC = "tier0"   # No LLM call; deterministic code path
    FAST_TEXT = "tier1"       # Groq fast text (extraction, RAG Q&A)
    MULTIMODAL_OCR = "tier2"  # Gemini multimodal (scanned pages)
    REASONING = "tier3"       # DeepSeek V3/R1 / Groq 70B / Gemini Pro

    # Backwards-compatible aliases
    TIER_0_DETERMINISTIC = "tier0"
    TIER_1_FAST_TEXT = "tier1"
    TIER_2_MULTIMODAL_OCR = "tier2"
    TIER_3_REASONING = "tier3"


@dataclass
class LLMResponse:
    content: str
    model_id: str
    tier: LLMTier
    input_tokens: int
    output_tokens: int
    latency_ms: int
    cost_inr: float
    provider: str = "unknown"
    # "stop" | "length" (cut at max_tokens) | provider-specific; None when the provider does not say
    finish_reason: str | None = None
    cached_tokens: int = 0

    @property
    def text(self) -> str:
        return self.content

    def __str__(self) -> str:
        return self.content


# A provider that just failed hard (timeout, connection error, 5xx, 401/403) is skipped for a minute, so each
# call does not pay its timeout again before falling back. 429 (rate limit) and 400/404 (model rejected) are not "down".
COOLDOWN_SECONDS = 60.0
_cooldowns: dict[str, float] = {}


_avoided: ContextVar[str | None] = ContextVar("avoided_model", default=None)


@contextmanager
def without_model(model: str | None):
    """Inside this block another model answers, where there is one, the best first: a second opinion on a doubtful answer."""
    token = _avoided.set(model)
    try:
        yield
    finally:
        _avoided.reset(token)


def _is_down(exc: Exception) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return code >= 500 or code in (401, 403)
    return isinstance(exc, (httpx.TimeoutException, httpx.TransportError))


SMALL_CALL_TOKENS = 5_000  # a typical call, for choosing the model that is free soonest
_THINKING = "<think>"


def _without_thinking(text: str) -> str:
    """Some models write their reasoning before the answer."""
    if not text.lstrip().startswith(_THINKING):
        return text
    _, closed, answer = text.partition("</think>")
    return answer.lstrip() if closed else ""


def _after_thinking(text: str) -> str | None:
    """The start of an answer without the model's reasoning; None while that cannot be told yet."""
    start = text.lstrip()
    if start.startswith(_THINKING):
        return _without_thinking(text) if "</think>" in text else None
    return None if _THINKING.startswith(start) else text


SHORT_ANSWER = 2400  # tokens


def _think_less(model: str, max_tokens: int) -> bool:
    """This model's reasoning is paid from the room for its answer: little of it on a small account, and where the answer is
    short, or the answer is cut off before it is written."""
    return model.startswith("openai/gpt-oss") and (pace.is_small(model) or max_tokens <= SHORT_ANSWER)


class LLMRouter:
    """
    Single entry point for all LLM calls with multi-provider circuit breaking.
    Usage:
        router = get_llm_router()
        resp = await router.complete(
            tier=LLMTier.FAST_TEXT,
            messages=[{"role": "user", "content": "..."}],
            tenant_id=...,
            operation_type="extraction",
        )
    """

    def __init__(self):
        self._settings = get_settings()
        self._groq_client: httpx.AsyncClient | None = None
        self._gemini_client: httpx.AsyncClient | None = None
        self._openrouter_client: httpx.AsyncClient | None = None
        self._ollama_client: httpx.AsyncClient | None = None

    # ── Client Factories (lazy) ──────────────────────────────────────

    def _groq(self) -> httpx.AsyncClient:
        if self._groq_client is None:
            self._groq_client = httpx.AsyncClient(
                base_url=self._settings.groq_base_url,
                headers={"Authorization": f"Bearer {self._settings.groq_api_key}"},
                timeout=60.0,
            )
        return self._groq_client

    def _openrouter(self) -> httpx.AsyncClient:
        if self._openrouter_client is None:
            base_url = getattr(self._settings, "openrouter_base_url", "https://openrouter.ai/api/v1")
            api_key = getattr(self._settings, "openrouter_api_key", "")
            self._openrouter_client = httpx.AsyncClient(
                base_url=base_url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "HTTP-Referer": "https://bidkaro.com",
                    "X-Title": "BidKaro Procurement AI",
                },
                timeout=60.0,
            )
        return self._openrouter_client

    def _ollama(self) -> httpx.AsyncClient:
        if self._ollama_client is None:
            base_url = getattr(self._settings, "ollama_base_url", "http://localhost:11434/v1")
            self._ollama_client = httpx.AsyncClient(
                base_url=base_url,
                timeout=180.0,
            )
        return self._ollama_client

    # ── Public Generation Interface ──────────────────────────────────

    async def generate(
        self,
        tier: LLMTier = LLMTier.FAST_TEXT,
        prompt: str = "",
        system_prompt: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.1,
        tenant_id: uuid.UUID | None = None,
        tender_id: uuid.UUID | None = None,
        operation_type: str = "generation",
        response_json: bool = False,
        response_format: dict | None = None,
        **kwargs: Any,
    ) -> LLMResponse:
        user_prompt = kwargs.get("user_prompt", prompt)
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_prompt})

        fmt = response_format
        if response_json and not fmt:
            fmt = {"type": "json_object"}

        return await self.complete(
            tier=tier,
            messages=messages,
            tenant_id=tenant_id,
            tender_id=tender_id,
            operation_type=operation_type,
            response_format=fmt,
            max_tokens=max_tokens,
            temperature=temperature,
        )

    async def complete(
        self,
        tier: LLMTier,
        messages: list[dict[str, Any]],
        *,
        tenant_id: uuid.UUID | None = None,
        tender_id: uuid.UUID | None = None,
        operation_type: str = "unknown",
        response_format: dict | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.1,
    ) -> LLMResponse:
        """
        Route completion with automatic circuit breaker fallback, dynamic per-tender
        cost governor, and non-fatal live cost telemetry recorded into `llm_calls`.
        """
        from app.services.cost_governor import (
            compute_baseline_cost_inr,
            evaluate_tender_budget,
            record_cost_event,
        )

        decision = await evaluate_tender_budget(
            tender_id=tender_id,
            operation_type=operation_type,
            requested_max_tokens=max_tokens,
        )
        effective_max_tokens = decision.effective_max_tokens if decision.effective_max_tokens > 0 else max_tokens
        resp = await self._dispatch_complete(
            tier=tier,
            messages=messages,
            tenant_id=tenant_id,
            tender_id=tender_id,
            operation_type=operation_type,
            response_format=response_format,
            max_tokens=effective_max_tokens,
            temperature=temperature,
        )
        primary_model = (
            self._settings.model_reasoning
            if tier == LLMTier.REASONING
            else (self._settings.model_multimodal_ocr if tier == LLMTier.MULTIMODAL_OCR else self._settings.model_fast_text)
        )
        baseline_cost = compute_baseline_cost_inr(
            actual_cost_inr=resp.cost_inr,
            downgraded=decision.downgraded,
            primary_model=primary_model,
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            cached_tokens=resp.cached_tokens,
            requested_max_tokens=max_tokens,
            effective_max_tokens=effective_max_tokens,
        )
        await record_cost_event(
            operation_type=operation_type,
            tier=tier.value if isinstance(tier, LLMTier) else str(tier),
            provider=resp.provider,
            model_id=resp.model_id,
            cost_inr=resp.cost_inr,
            tenant_id=tenant_id,
            tender_id=tender_id,
            input_tokens=resp.input_tokens,
            cached_tokens=resp.cached_tokens,
            output_tokens=resp.output_tokens,
            baseline_cost_inr=baseline_cost,
            downgraded=decision.downgraded,
            downgrade_reason=decision.reason,
            latency_ms=resp.latency_ms,
        )
        return resp

    async def _dispatch_complete(
        self,
        tier: LLMTier,
        messages: list[dict[str, Any]],
        *,
        tenant_id: uuid.UUID | None = None,
        tender_id: uuid.UUID | None = None,
        operation_type: str = "unknown",
        response_format: dict | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.1,
    ) -> LLMResponse:
        """
        Route completion with automatic circuit breaker fallback.
        Priority determined by settings.llm_provider ("openrouter" | "multi_direct" | "ollama").
        """
        settings = self._settings
        refused: Exception | None = None  # why Groq did not answer: decides what the caller is told in the end

        if tier == LLMTier.DETERMINISTIC:
            raise ValueError("Tier 0 is deterministic — no LLM call needed.")

        # ── TIER 1: FAST TEXT & EXTRACTION ───────────────────────────
        if tier == LLMTier.FAST_TEXT:
            # Step 0: Local Free LLM (Ollama) if explicitly chosen as provider
            if settings.llm_provider == "ollama" or getattr(settings, "model_reasoning_provider", "") == "ollama":
                try:
                    return await self._call_openai_compatible(
                        client=self._ollama(),
                        model=getattr(settings, "ollama_model", "llama3.1:8b"),
                        messages=messages,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        response_format=response_format,
                        tier=tier,
                        provider_name="ollama_local",
                    )
                except Exception as e:
                    logger.warning("tier1_primary_ollama_failed_cascading", error=str(e))

            # Option A: Unified OpenRouter Single Wallet (Primary)
            openrouter_key = getattr(settings, "openrouter_api_key", "")
            use_openrouter_primary = (
                settings.llm_provider == "openrouter"
                or (bool(openrouter_key) and not bool(settings.groq_api_key))
            )

            if use_openrouter_primary and openrouter_key:
                try:
                    fast_model = settings.openrouter_model_fast_text
                    return await self._call_openai_compatible(
                        client=self._openrouter(),
                        model=fast_model,
                        messages=messages,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        response_format=response_format,
                        tier=tier,
                        provider_name="openrouter_fast_text",
                    )
                except Exception as e:
                    logger.warning("tier1_primary_openrouter_failed_cascading", error=str(e))

            # Option B / Circuit Breaker Step: Direct Groq (Fast Text)
            if settings.groq_api_key:
                try:
                    return await self._call_groq(
                        settings.model_fast_text, provider_name="groq", messages=messages, max_tokens=max_tokens,
                        temperature=temperature, response_format=response_format, tier=tier,
                    )
                except Exception as e:
                    refused = e
                    logger.warning("tier1_groq_failed_cascading", error=str(e)[:300])

            # Circuit Breaker Step: Gemini Flash Direct
            if settings.gemini_api_key:
                try:
                    return await self._call_gemini(
                        model=settings.model_multimodal_ocr,
                        messages=messages,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        tier=tier,
                    )
                except Exception as e:
                    logger.warning("tier1_fallback_gemini_failed_cascading", error=str(e))

            # Circuit Breaker Step: OpenRouter as secondary fallback (if not tried first)
            if not use_openrouter_primary and openrouter_key:
                try:
                    fast_model = settings.openrouter_model_fast_text
                    return await self._call_openai_compatible(
                        client=self._openrouter(),
                        model=fast_model,
                        messages=messages,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        response_format=response_format,
                        tier=tier,
                        provider_name="openrouter_fast_text",
                    )
                except Exception as e:
                    logger.warning("tier1_fallback_openrouter_failed", error=str(e))

            # Circuit Breaker Step: Local Free LLM (Ollama)
            if self._local_model_expected() and settings.llm_provider != "ollama" and getattr(settings, "model_reasoning_provider", "") != "ollama":
                try:
                    return await self._call_openai_compatible(
                        client=self._ollama(),
                        model=getattr(settings, "ollama_model", "llama3.1:8b"),
                        messages=messages,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        response_format=response_format,
                        tier=tier,
                        provider_name="ollama_local",
                    )
                except Exception:
                    pass

            # If no API keys set or all failed:
            return self._stub_response(tier, settings.model_fast_text, refused)

        # ── TIER 2: MULTIMODAL OCR ───────────────────────────────────
        elif tier == LLMTier.MULTIMODAL_OCR:
            openrouter_key = getattr(settings, "openrouter_api_key", "")
            use_openrouter_ocr = (
                settings.llm_provider == "openrouter"
                or (bool(openrouter_key) and not bool(settings.gemini_api_key))
            )

            # Option A Primary: OpenRouter Vision (settings.openrouter_model_ocr)
            if use_openrouter_ocr and openrouter_key:
                try:
                    ocr_model = settings.openrouter_model_ocr
                    return await self._call_openai_compatible(
                        client=self._openrouter(),
                        model=ocr_model,
                        messages=messages,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        response_format=response_format,
                        tier=tier,
                        provider_name="openrouter_vision",
                    )
                except Exception as e:
                    logger.warning("tier2_primary_openrouter_ocr_failed_cascading", error=str(e))

            # Option B / Fallback: Direct Gemini Flash-Lite
            if settings.gemini_api_key:
                try:
                    return await self._call_gemini(
                        model=settings.model_multimodal_ocr,
                        messages=messages,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        tier=tier,
                    )
                except Exception as e:
                    logger.warning("tier2_gemini_ocr_failed_cascading", error=str(e))

            # Secondary Fallback: OpenRouter if not tried initially
            if not use_openrouter_ocr and openrouter_key:
                try:
                    ocr_model = settings.openrouter_model_ocr
                    return await self._call_openai_compatible(
                        client=self._openrouter(),
                        model=ocr_model,
                        messages=messages,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        response_format=response_format,
                        tier=tier,
                        provider_name="openrouter_vision",
                    )
                except Exception as e:
                    logger.warning("tier2_fallback_openrouter_ocr_failed", error=str(e))

            # Fallback: Fall back to Tier 1 fast text
            return await self.complete(
                LLMTier.FAST_TEXT,
                messages,
                tenant_id=tenant_id,
                tender_id=tender_id,
                operation_type=operation_type,
                max_tokens=max_tokens,
                temperature=temperature,
                response_format=response_format,
            )

        # ── TIER 3: DEEP REASONING & BID SYNTHESIS ──────────────────
        elif tier == LLMTier.REASONING:
            provider = getattr(settings, "model_reasoning_provider", "openrouter")
            openrouter_key = getattr(settings, "openrouter_api_key", "")

            # If Ollama is chosen for 100% free local execution
            if provider == "ollama" or settings.llm_provider == "ollama":
                try:
                    return await self._call_openai_compatible(
                        client=self._ollama(),
                        model=getattr(settings, "ollama_model", "llama3.1:8b"),
                        messages=messages,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        response_format=response_format,
                        tier=tier,
                        provider_name="ollama_local",
                    )
                except Exception as e:
                    logger.warning("tier3_ollama_failed_cascading", error=str(e))

            # Option A Primary: OpenRouter (settings.openrouter_model_reasoning / _audit)
            use_openrouter_reasoning = (
                settings.llm_provider == "openrouter"
                or provider == "openrouter"
                or (bool(openrouter_key) and not bool(settings.groq_api_key))
            )

            if use_openrouter_reasoning and openrouter_key:
                try:
                    if operation_type in ("audit", "pre_flight_audit"):
                        reasoning_model = getattr(settings, "openrouter_model_audit", settings.openrouter_model_reasoning)
                    else:
                        reasoning_model = settings.openrouter_model_reasoning

                    if "claude-3.5-sonnet" in reasoning_model or "claude-3.7-sonnet" in reasoning_model:
                        p_name = "openrouter_claude_sonnet"
                    elif "o3-mini" in reasoning_model:
                        p_name = "openrouter_o3_mini"
                    elif "deepseek-r1" in reasoning_model:
                        p_name = "openrouter_deepseek_r1"
                    elif "gemini" in reasoning_model and "pro" in reasoning_model:
                        p_name = "openrouter_gemini_pro"
                    elif "deepseek" in reasoning_model:
                        p_name = "openrouter_deepseek"
                    else:
                        p_name = "openrouter_reasoning"

                    return await self._call_openai_compatible(
                        client=self._openrouter(),
                        model=reasoning_model,
                        messages=messages,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        response_format=response_format,
                        tier=tier,
                        provider_name=p_name,
                    )
                except Exception as e:
                    logger.warning("tier3_openrouter_failed_cascading", error=str(e))

            # Groq Reasoning (Tier 3)
            if settings.groq_api_key:
                try:
                    return await self._call_groq(
                        settings.model_reasoning, provider_name="groq_reasoning", messages=messages, max_tokens=max_tokens,
                        temperature=temperature, response_format=response_format, tier=tier,
                    )
                except Exception as e:
                    refused = e
                    logger.warning("tier3_groq_failed_cascading", error=str(e)[:300])

            # Gemini Pro Fallback
            if settings.gemini_api_key:
                try:
                    return await self._call_gemini(
                        model=settings.model_fallback_gemini,
                        messages=messages,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        tier=tier,
                    )
                except Exception as e:
                    logger.warning("tier3_gemini_pro_failed", error=str(e))

            # Secondary OpenRouter fallback if not tried first
            if not use_openrouter_reasoning and openrouter_key:
                try:
                    reasoning_model = settings.openrouter_model_reasoning
                    return await self._call_openai_compatible(
                        client=self._openrouter(),
                        model=reasoning_model,
                        messages=messages,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        response_format=response_format,
                        tier=tier,
                        provider_name="openrouter_deepseek",
                    )
                except Exception as e:
                    logger.warning("tier3_fallback_openrouter_failed", error=str(e))

            # Fallback to Local Free LLM (Ollama)
            if self._local_model_expected() and provider != "ollama" and settings.llm_provider != "ollama":
                try:
                    return await self._call_openai_compatible(
                        client=self._ollama(),
                        model=getattr(settings, "ollama_model", "llama3.1:8b"),
                        messages=messages,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        response_format=response_format,
                        tier=tier,
                        provider_name="ollama_local",
                    )
                except Exception:
                    pass

            return self._stub_response(tier, settings.model_reasoning, refused)

        raise ValueError(f"Unknown tier: {tier}")

    # ── Groq: one key, several models, each with its own limits ──────

    def _local_model_expected(self) -> bool:
        """A local model as the last resort is for a developer's machine; a server has none unless it was set up."""
        return not (self._settings.is_production and "localhost" in (self._settings.ollama_base_url or ""))

    def _groq_models(self, primary: str | None) -> list[str]:
        """The primary model, then the others this key can use. On a small account the one that is free soonest comes first."""
        s = self._settings
        models = list(dict.fromkeys(m for m in (primary, s.model_fallback_groq, getattr(s, "model_overflow_groq", "")) if m))
        if (avoided := _avoided.get()) and len(models) > 1:
            return [m for m in models if m != avoided]
        if pace.is_small(models[0]):
            waits = {m: pace.wait_for(m, SMALL_CALL_TOKENS) for m in models}
            models.sort(key=lambda m: 0.0 if waits[m] <= 4 else waits[m])
        return models

    def _groq_name(self, model: str, primary: str | None, name: str) -> str:
        return name if model == primary else "groq_qwen_fallback" if model == self._settings.model_fallback_groq else "groq_overflow"

    async def _call_groq(self, primary: str | None, *, provider_name: str, **call: Any) -> LLMResponse:
        """Ask Groq. A model that rejects the call, is too small for it or has used up its limit gives way to the next."""
        problem: Exception | None = None
        too_large: pace.RequestTooLarge | None = None
        for model in self._groq_models(primary):
            try:
                return await self._call_openai_compatible(
                    client=self._groq(), model=model, provider_name=self._groq_name(model, primary, provider_name), **call)
            except httpx.HTTPStatusError as e:
                if e.response.status_code not in (400, 404, 413, 429):
                    raise
                problem = problem or e
            except pace.ModelExhausted as e:
                problem = e
            except pace.RequestTooLarge as e:
                problem, too_large = problem or e, e
            logger.warning("groq_next_model", from_model=model, error=str(problem)[:200])
        if too_large:  # one model has used up its day, another only wants less text at a time: that is no reason to wait
            raise too_large from problem if problem is not too_large else None
        raise problem or RuntimeError("no Groq model is configured")

    def tokens_per_request(self) -> int | None:
        """What one request may use (prompt and answer) when only a small Groq account can answer; None = no small limit."""
        s = self._settings
        if s.openrouter_api_key or s.gemini_api_key or not s.groq_api_key or s.llm_provider == "ollama":
            return None
        models = self._groq_models(s.model_fast_text or s.model_fallback_groq)
        model = next((m for m in models if not pace.blocked_for(m)), models[0])
        return pace.limit_of(model) if pace.is_small(model) else None

    # ── Streaming ────────────────────────────────────────────────────

    async def stream(
        self,
        messages: list[dict[str, Any]],
        *,
        tenant_id: uuid.UUID | None = None,
        tender_id: uuid.UUID | None = None,
        operation_type: str = "unknown",
        max_tokens: int = 2048,
        temperature: float = 0.1,
    ) -> AsyncIterator[str | LLMResponse]:
        """
        Fast-text answer as it is written: text pieces, then one LLMResponse with the whole text and its cost.
        Providers are tried in the same order as `complete`. A provider that fails before its first word is skipped;
        one that breaks off midway raises LLMUnavailableError, because its half answer has already been shown.
        With no streaming provider the answer comes from `complete` in one piece.
        """
        from app.services.cost_governor import evaluate_tender_budget, record_cost_event

        s = self._settings
        decision = await evaluate_tender_budget(tender_id=tender_id, operation_type=operation_type, requested_max_tokens=max_tokens)
        limit = decision.effective_max_tokens or max_tokens
        providers: list[tuple[Any, str, str]] = []
        if s.openrouter_api_key:
            providers.append((self._openrouter, s.openrouter_model_fast_text, "openrouter_fast_text"))
        if s.groq_api_key:
            fast = s.model_fast_text or s.model_fallback_groq
            groq = [(self._groq, m, self._groq_name(m, fast, "groq")) for m in self._groq_models(fast)]
            providers = [*providers, *groq] if s.llm_provider == "openrouter" else [*groq, *providers]  # as in `complete`
        if s.llm_provider == "ollama":
            providers = [(self._ollama, s.ollama_model, "ollama_local")]

        for client, model, name in providers:
            if _cooldowns.get(name, 0.0) > time.monotonic():
                continue
            started = False
            try:
                async for item in self._stream_openai_compatible(client(), model, messages, limit, temperature, name):
                    if isinstance(item, LLMResponse):
                        await record_cost_event(
                            operation_type=operation_type, tier=LLMTier.FAST_TEXT.value, provider=name, model_id=model,
                            cost_inr=item.cost_inr, tenant_id=tenant_id, tender_id=tender_id, input_tokens=item.input_tokens,
                            cached_tokens=item.cached_tokens, output_tokens=item.output_tokens, downgraded=decision.downgraded,
                            downgrade_reason=decision.reason, latency_ms=item.latency_ms,
                        )
                    started = True
                    yield item
                return
            except (httpx.HTTPError, ValueError, KeyError, RuntimeError) as e:  # RuntimeError: also no room at this model
                logger.warning("llm_stream_failed", provider=name, started=started, error=str(e)[:200])
                if _is_down(e):
                    _cooldowns[name] = time.monotonic() + COOLDOWN_SECONDS
                if started:
                    raise LLMUnavailableError(LLMTier.FAST_TEXT, "the answer broke off") from e

        resp = await self.complete(LLMTier.FAST_TEXT, messages, tenant_id=tenant_id, tender_id=tender_id,
                                   operation_type=operation_type, max_tokens=max_tokens, temperature=temperature)
        yield resp.content
        yield resp

    async def _stream_openai_compatible(
        self, client: httpx.AsyncClient, model: str, messages: list[dict], max_tokens: int, temperature: float, name: str,
    ) -> AsyncIterator[str | LLMResponse]:
        t0 = time.monotonic()
        payload = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature,
                   "stream": True, "stream_options": {"include_usage": True}}
        parts: list[str] = []
        usage: dict[str, Any] = {}
        finish = None
        paced = name.startswith("groq")
        held: str | None = ""  # the first words are held back until it is clear they are not the model thinking aloud
        if paced:
            prompt_tokens = pace.message_tokens(messages)
            payload["max_tokens"] = pace.fit(model, prompt_tokens, max_tokens)
            if _think_less(model, max_tokens):
                payload["reasoning_effort"] = "low"
            await pace.take(model, prompt_tokens + payload["max_tokens"])
        async with client.stream("POST", "/chat/completions", json=payload) as resp:
            if resp.status_code >= 400:
                await resp.aread()
            if paced:
                pace.learn(model, resp.status_code, resp.headers, resp.text if resp.status_code >= 400 else "")
                pace.done(model)
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue  # blank lines and ": keep-alive" comments
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                event = json.loads(data)
                if event.get("error"):
                    raise RuntimeError(f"provider error in stream: {str(event['error'])[:200]}")
                usage = event.get("usage") or (event.get("x_groq") or {}).get("usage") or usage
                for choice in event.get("choices") or []:
                    finish = choice.get("finish_reason") or finish
                    if piece := (choice.get("delta") or {}).get("content"):
                        if held is not None:
                            held += piece
                            if (piece := _after_thinking(held)) is None:
                                continue
                            held = None
                            if not piece:
                                continue
                        parts.append(piece)
                        yield piece
        if held and (rest := _without_thinking(held)):  # an answer shorter than the marker
            parts.append(rest)
            yield rest
        if finish is None or not parts:
            raise RuntimeError("the stream ended without finishing" if parts else "the stream was empty")
        text = "".join(parts)
        tokens_in = usage.get("prompt_tokens") or sum(len(str(m["content"])) for m in messages) // 4
        tokens_out = usage.get("completion_tokens") or len(text) // 4
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        yield LLMResponse(
            content=text, model_id=model, tier=LLMTier.FAST_TEXT, input_tokens=tokens_in, output_tokens=tokens_out,
            latency_ms=int((time.monotonic() - t0) * 1000), provider=name, finish_reason=finish, cached_tokens=cached,
            cost_inr=0.0 if name == "ollama_local" else estimate_cost_inr(model, tokens_in, tokens_out, cached),
        )

    # ── Multimodal Page OCR ──────────────────────────────────────────

    async def ocr_page(
        self,
        image_bytes: bytes,
        prompt: str = "Extract all text from this tender document page. Preserve table structure with | separators.",
        *,
        tenant_id: uuid.UUID | None = None,
        tender_id: uuid.UUID | None = None,
        ocr_page_index: int | None = None,
    ) -> str:
        """
        Extract text from scanned page bytes using multimodal vision with dynamic budget governance.
        At normal budget: keeps full primary quality.
        Past soft cap or ocr_economy_after_page: prefers cheaper vision model & tightens max_tokens.
        Past hard cap: skips extra OCR pages gracefully and records baseline savings.
        """
        import base64
        from app.services.cost_governor import evaluate_tender_budget, record_cost_event

        settings = self._settings
        decision = await evaluate_tender_budget(
            tender_id=tender_id,
            operation_type="ocr",
            requested_max_tokens=4096,
            ocr_page_index=ocr_page_index,
        )
        if decision.skip_call:
            logger.warning("ocr_skipped_hard_budget_cap", tender_id=str(tender_id), spend_inr=decision.spend_inr)
            await record_cost_event(
                operation_type="ocr",
                tier=LLMTier.MULTIMODAL_OCR.value,
                provider="cost_governor",
                model_id="skipped_hard_cap",
                cost_inr=0.0,
                baseline_cost_inr=0.42,
                tenant_id=tenant_id,
                tender_id=tender_id,
                downgraded=True,
                downgrade_reason=decision.reason,
            )
            return ""

        ocr_max_tokens = decision.effective_max_tokens if decision.effective_max_tokens > 0 else 4096
        openrouter_key = getattr(settings, "openrouter_api_key", "")
        # Under economy mode, prefer cheaper Gemini vision if a key is available even if Groq is primary.
        use_openrouter_ocr = (
            settings.llm_provider == "openrouter"
            or (bool(openrouter_key) and not bool(settings.gemini_api_key))
            or (decision.prefer_cheaper_model and bool(openrouter_key))
        )

        # 1. Option A: Try OpenRouter Vision if chosen, economy-preferred, or available
        if use_openrouter_ocr and openrouter_key:
            try:
                b64_img = base64.b64encode(image_bytes).decode("utf-8")
                messages = [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": f"data:image/png;base64,{b64_img}"
                                },
                            },
                        ],
                    }
                ]
                ocr_model = settings.openrouter_model_ocr
                resp = await self._call_openai_compatible(
                    client=self._openrouter(),
                    model=ocr_model,
                    messages=messages,
                    max_tokens=ocr_max_tokens,
                    temperature=0.1,
                    tier=LLMTier.MULTIMODAL_OCR,
                    provider_name="openrouter_vision",
                )
                await record_cost_event(
                    operation_type="ocr", tier=LLMTier.MULTIMODAL_OCR.value, provider=resp.provider,
                    model_id=resp.model_id, cost_inr=resp.cost_inr,
                    baseline_cost_inr=max(resp.cost_inr, 0.42) if decision.downgraded else resp.cost_inr,
                    tenant_id=tenant_id, tender_id=tender_id,
                    input_tokens=resp.input_tokens, cached_tokens=resp.cached_tokens, output_tokens=resp.output_tokens,
                    downgraded=decision.downgraded, downgrade_reason=decision.reason, latency_ms=resp.latency_ms,
                )
                return resp.content
            except Exception as e:
                logger.warning("openrouter_ocr_page_failed_cascading", error=str(e))

        # 2. Option B: Try Direct Gemini SDK
        if settings.gemini_api_key:
            try:
                text_out = await self._call_gemini_vision(image_bytes, prompt)
                await record_cost_event(
                    operation_type="ocr", tier=LLMTier.MULTIMODAL_OCR.value, provider="gemini_vision",
                    model_id=settings.model_multimodal_ocr, cost_inr=0.25, baseline_cost_inr=0.42 if decision.downgraded else 0.25,
                    tenant_id=tenant_id, tender_id=tender_id,
                    downgraded=decision.downgraded, downgrade_reason=decision.reason,
                )
                return text_out
            except Exception as e:
                logger.warning("direct_gemini_ocr_page_failed_cascading", error=str(e))

        # 2b. Groq vision (qwen): the one provider every deployment has a key for
        if getattr(settings, "groq_api_key", ""):
            try:
                b64_img = base64.b64encode(image_bytes).decode("utf-8")
                resp = await self._call_openai_compatible(
                    client=self._groq(),
                    model=settings.model_ocr_groq,
                    messages=[{"role": "user", "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64_img}"}},
                    ]}],
                    max_tokens=ocr_max_tokens,
                    temperature=0.1,
                    tier=LLMTier.MULTIMODAL_OCR,
                    provider_name="groq_vision",
                )
                await record_cost_event(
                    operation_type="ocr", tier=LLMTier.MULTIMODAL_OCR.value, provider=resp.provider,
                    model_id=resp.model_id, cost_inr=resp.cost_inr,
                    baseline_cost_inr=resp.cost_inr,
                    tenant_id=tenant_id, tender_id=tender_id,
                    input_tokens=resp.input_tokens, cached_tokens=resp.cached_tokens, output_tokens=resp.output_tokens,
                    downgraded=decision.downgraded, downgrade_reason=decision.reason, latency_ms=resp.latency_ms,
                )
                if resp.content and resp.content.strip():
                    return resp.content
            except Exception as e:
                logger.warning("groq_ocr_page_failed_cascading", error=str(e))

        # 3. Secondary Fallback: OpenRouter if not tried initially
        if not use_openrouter_ocr and openrouter_key:
            try:
                b64_img = base64.b64encode(image_bytes).decode("utf-8")
                messages = [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": f"data:image/png;base64,{b64_img}"
                                },
                            },
                        ],
                    }
                ]
                ocr_model = settings.openrouter_model_ocr
                resp = await self._call_openai_compatible(
                    client=self._openrouter(),
                    model=ocr_model,
                    messages=messages,
                    max_tokens=ocr_max_tokens,
                    temperature=0.1,
                    tier=LLMTier.MULTIMODAL_OCR,
                    provider_name="openrouter_vision",
                )
                await record_cost_event(
                    operation_type="ocr", tier=LLMTier.MULTIMODAL_OCR.value, provider=resp.provider,
                    model_id=resp.model_id, cost_inr=resp.cost_inr, baseline_cost_inr=resp.cost_inr,
                    tenant_id=tenant_id, tender_id=tender_id,
                    input_tokens=resp.input_tokens, cached_tokens=resp.cached_tokens, output_tokens=resp.output_tokens,
                    downgraded=decision.downgraded, downgrade_reason=decision.reason, latency_ms=resp.latency_ms,
                )
                return resp.content
            except Exception as e:
                logger.warning("openrouter_fallback_ocr_page_failed", error=str(e))

        logger.warning("all_ocr_providers_failed_or_unconfigured")
        return ""

    # ── OpenAI-Compatible Engine (Groq / OpenRouter) ────────────────

    async def _call_openai_compatible(
        self,
        client: httpx.AsyncClient,
        model: str,
        messages: list[dict],
        max_tokens: int,
        temperature: float,
        tier: LLMTier,
        provider_name: str,
        response_format: dict | None = None,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if response_format:
            payload["response_format"] = response_format

        until = _cooldowns.get(provider_name, 0.0)
        if until > time.monotonic():
            raise RuntimeError(f"{provider_name} skipped: it failed a moment ago")
        paced = provider_name.startswith("groq")  # each Groq model has a per-minute token limit (services/pace.py)
        prompt_tokens = pace.message_tokens(messages) if paced else 0
        t0 = time.monotonic()
        max_attempts = 5
        resp = None
        for attempt in range(max_attempts):
            if paced:
                payload["max_tokens"] = pace.fit(model, prompt_tokens, max_tokens)
                if _think_less(model, max_tokens):
                    payload["reasoning_effort"] = "low"  # reasoning is paid from the same small allowance
                await pace.take(model, prompt_tokens + payload["max_tokens"])
            try:
                try:
                    resp = await client.post("/chat/completions", json=payload)
                finally:
                    if paced:
                        pace.done(model)
                if paced:
                    measured = pace.learn(model, resp.status_code, resp.headers, resp.text if resp.status_code >= 400 else "")
                    if resp.status_code == 413 and measured and attempt < max_attempts - 1:
                        # Now the limit is known: ask again with an answer that fits, or tell the caller to send less.
                        prompt_tokens = max(prompt_tokens, measured - payload["max_tokens"])
                        continue
                    if resp.status_code == 429 and (away := pace.blocked_for(model)) > 0:
                        raise pace.ModelExhausted(model, away)
                    if pace.never_fits(resp.status_code, resp.text if resp.status_code == 429 else ""):
                        raise pace.ModelExhausted(model, 60)  # the next model is asked at once
                if resp.status_code == 429 and attempt < max_attempts - 1:
                    retry_header = resp.headers.get("retry-after")
                    wait_sec = float(retry_header) if retry_header else (3.0 * (attempt + 1))
                    wait_sec = min(max(wait_sec, 6.0), 60.0)
                    logger.warning("llm_call_rate_limited_retrying", provider=provider_name, model=model, wait_sec=wait_sec, attempt=attempt + 1)
                    await asyncio.sleep(wait_sec)
                    continue
                resp.raise_for_status()
                break
            except httpx.HTTPStatusError as e:
                logger.error("llm_call_failed", tier=tier.value, model=model,
                             provider=provider_name, status=e.response.status_code,
                             body=e.response.text[:500])
                if _is_down(e):
                    _cooldowns[provider_name] = time.monotonic() + COOLDOWN_SECONDS
                raise
            except Exception as e:
                if _is_down(e):
                    logger.warning("llm_provider_cooling_down", provider=provider_name, error=str(e)[:200])
                    _cooldowns[provider_name] = time.monotonic() + COOLDOWN_SECONDS
                raise
        latency_ms = int((time.monotonic() - t0) * 1000)

        data = resp.json()
        usage = data.get("usage", {})
        input_tok = usage.get("prompt_tokens", 0)
        output_tok = usage.get("completion_tokens", 0)
        cached_tok = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        cost = 0.0 if provider_name == "ollama_local" else estimate_cost_inr(model, input_tok, output_tok, cached_tok)
        choice = data["choices"][0]
        content = _without_thinking(choice["message"].get("content") or "")
        finish_reason = choice.get("finish_reason")

        logger.info("llm_call_ok", tier=tier.value, model=model, provider=provider_name,
                    input_tokens=input_tok, output_tokens=output_tok,
                    cost_inr=cost, latency_ms=latency_ms, finish_reason=finish_reason)

        return LLMResponse(
            content=content,
            model_id=model,
            tier=tier,
            input_tokens=input_tok,
            output_tokens=output_tok,
            latency_ms=latency_ms,
            cost_inr=cost,
            provider=provider_name,
            finish_reason=finish_reason,
            cached_tokens=cached_tok,
        )

    # ── Gemini Native Engine ─────────────────────────────────────────

    async def _call_gemini(
        self,
        model: str,
        messages: list[dict],
        max_tokens: int,
        temperature: float,
        tier: LLMTier,
    ) -> LLMResponse:
        """Call Gemini via google.generativeai SDK."""
        import google.generativeai as genai

        settings = self._settings
        genai.configure(api_key=settings.gemini_api_key)
        gmodel = genai.GenerativeModel(model)

        prompt = "\n".join(
            f"{m['role'].upper()}: {m['content']}" for m in messages
        )

        t0 = time.monotonic()
        response = await asyncio.to_thread(
            gmodel.generate_content,
            prompt,
            generation_config={"max_output_tokens": max_tokens, "temperature": temperature},
        )
        latency_ms = int((time.monotonic() - t0) * 1000)

        content = response.text
        finish_reason = None
        try:
            raw_finish = response.candidates[0].finish_reason
            name = getattr(raw_finish, "name", str(raw_finish)).upper()
            finish_reason = "length" if "MAX_TOKENS" in name else ("stop" if "STOP" in name else name.lower())
        except Exception:
            pass
        input_tok = len(prompt) // 4
        output_tok = len(content) // 4
        cost = estimate_cost_inr(model, input_tok, output_tok)

        logger.info("gemini_call_ok", tier=tier.value, model=model, provider="gemini",
                    latency_ms=latency_ms, cost_inr=cost)

        return LLMResponse(
            content=content,
            model_id=model,
            tier=tier,
            input_tokens=input_tok,
            output_tokens=output_tok,
            latency_ms=latency_ms,
            cost_inr=cost,
            provider="gemini",
            finish_reason=finish_reason,
        )

    async def _call_gemini_vision(self, image_bytes: bytes, prompt: str) -> str:
        """Call Gemini via google.generativeai SDK for vision OCR."""
        import base64
        import google.generativeai as genai

        settings = self._settings
        genai.configure(api_key=settings.gemini_api_key)
        model = genai.GenerativeModel(settings.model_multimodal_ocr)
        b64 = base64.b64encode(image_bytes).decode()
        resp = await asyncio.to_thread(
            model.generate_content,
            [
                prompt,
                {"mime_type": "image/png", "data": b64},
            ],
        )
        return resp.text

    # ── Helpers ──────────────────────────────────────────────────────

    @staticmethod
    def _stub_response(tier: LLMTier, model: str, refused: Exception | None = None) -> LLMResponse:
        """Never fabricate output: every provider failed, so fail loudly."""
        if isinstance(refused, pace.RequestTooLarge):
            error = LLMRequestTooLargeError(tier, str(refused))
            if isinstance(refused.__cause__, pace.ModelExhausted):
                error.retry_after = refused.__cause__.seconds
            raise error
        logger.error("llm_all_providers_failed", tier=str(tier), model=model)
        error = LLMUnavailableError(tier)
        if isinstance(refused, pace.ModelExhausted):
            error.retry_after = refused.seconds
        raise error

    async def close(self):
        if self._groq_client:
            await self._groq_client.aclose()
        if self._gemini_client:
            await self._gemini_client.aclose()
        if self._openrouter_client:
            await self._openrouter_client.aclose()
        if self._ollama_client:
            await self._ollama_client.aclose()


# ── Module-level singleton ──────────────────────────────────────────
_router: LLMRouter | None = None


def get_llm_router() -> LLMRouter:
    global _router
    if _router is None:
        _router = LLMRouter()
    return _router
