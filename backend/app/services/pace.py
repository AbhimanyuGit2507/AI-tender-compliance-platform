"""
Keeps AI calls inside a provider's per-minute token limit.

Small AI accounts allow only a few thousand tokens a minute per model, and count the prompt plus the space reserved
for the answer. A request above that is refused however often it is retried (HTTP 413); several requests at once are
refused until the minute has passed (HTTP 429). This module learns each model's limit from the provider's own answers,
sizes the reserved answer to fit, and makes a call wait for room instead of failing. A model whose limit is not known
is never slowed down.
"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Any, Mapping

import structlog

logger = structlog.get_logger(__name__)

SMALL_LIMIT = 60_000        # below this, reads are cut into small requests
MIN_ANSWER_TOKENS = 900     # an answer squeezed below this is not worth asking for
_HEADROOM = 0.97            # our token count is an estimate
_IMAGE_TOKENS = 2_100
_LONG_WAIT = 90.0           # a longer "retry after" is a daily limit: use another model meanwhile


class RequestTooLarge(RuntimeError):
    """The prompt alone does not fit in what this model accepts per minute."""

    def __init__(self, model: str, limit: int, needed: int):
        super().__init__(f"{model} accepts {limit} tokens a minute, the request needs {needed}")
        self.model, self.limit, self.needed = model, limit, needed


class ModelExhausted(RuntimeError):
    """The model takes no more requests for a while (usually its daily limit)."""

    def __init__(self, model: str, seconds: float):
        super().__init__(f"{model} takes no more requests for {int(seconds)} s")
        self.model, self.seconds = model, seconds


@dataclass
class _Model:
    limit: int | None = None
    level: float = 0.0           # tokens free now; negative while calls are queued for them
    at: float = 0.0
    waiting: float = 0.0         # tokens of calls that have booked but not been sent
    in_flight: int = 0
    blocked_until: float = 0.0

    def refill(self) -> None:
        now = time.monotonic()
        if self.limit:
            self.level = min(self.limit, self.level + (now - self.at) * self.limit / 60)
        self.at = now


_models: dict[str, _Model] = {}


def _get(model: str) -> _Model:
    return _models.setdefault(model, _Model())


def reset() -> None:
    _models.clear()


def tokens_of(text: str) -> int:
    """A cautious token count. Indian scripts take far more tokens per letter than English."""
    plain = sum(1 for c in text if c < "\x80")
    return int(plain / 3.6 + (len(text) - plain) / 1.4) + 1


def message_tokens(messages: list[dict[str, Any]]) -> int:
    total = 12
    for m in messages:
        content = m.get("content")
        if isinstance(content, str):
            total += tokens_of(content) + 4
        else:
            for part in content or []:
                total += _IMAGE_TOKENS if part.get("type") == "image_url" else tokens_of(str(part.get("text") or ""))
    return total


def limit_of(model: str) -> int | None:
    return _get(model).limit


def never_fits(status: int, body: str) -> bool:
    """Some models also limit the text sent, or written, a minute. A request above one of those is refused however long we wait."""
    return status == 429 and "Request too large" in body and bool(re.search(r"[IO]TPM", body))


def is_small(model: str) -> bool:
    return bool((limit := limit_of(model)) and limit < SMALL_LIMIT)


def fit(model: str, prompt_tokens: int, max_tokens: int) -> int:
    """How much answer space to reserve so the request fits. Raises RequestTooLarge when the prompt leaves none."""
    limit = limit_of(model)
    if not limit:
        return max_tokens
    room = int(limit * _HEADROOM) - prompt_tokens
    if room < min(max_tokens, MIN_ANSWER_TOKENS):
        raise RequestTooLarge(model, limit, prompt_tokens + max_tokens)
    return min(max_tokens, room)


def wait_for(model: str, tokens: int) -> float:
    """Seconds until `tokens` could be sent."""
    m = _get(model)
    m.refill()
    blocked = max(0.0, m.blocked_until - m.at)
    if not m.limit:
        return blocked
    return max(blocked, (min(tokens, m.limit) - m.level) * 60 / m.limit, 0.0)


async def take(model: str, tokens: int) -> None:
    """Book `tokens` and wait until they are free. Calls are served in the order they came."""
    m = _get(model)
    seconds = wait_for(model, tokens)
    if m.blocked_until - time.monotonic() > 0:
        raise ModelExhausted(model, m.blocked_until - time.monotonic())
    if m.limit:
        m.level -= tokens
    if seconds > 0:
        logger.info("llm_waiting_for_room", model=model, seconds=round(seconds, 1), tokens=tokens)
        m.waiting += tokens
        try:
            await asyncio.sleep(seconds)
        except BaseException:
            m.level += tokens
            raise
        finally:
            m.waiting -= tokens
    m.in_flight += 1


def done(model: str) -> None:
    m = _get(model)
    m.in_flight = max(0, m.in_flight - 1)


def _number(value: Any) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def learn(model: str, status: int, headers: Mapping[str, str], body: str = "") -> int | None:
    """Take in what the provider says about its limits. Returns the size it measured for a refused request."""
    m = _get(model)
    limit = _number(headers.get("x-ratelimit-limit-tokens"))
    requested = None
    per_minute = "per minute" in body or "TPM" in body
    # Some accounts also have separate limits for text sent and text written. Those are not the size of a request.
    split = bool(re.search(r"\b(input|output) tokens|ITPM|OTPM", body, re.I))
    if status in (413, 429) and per_minute and not split and (said := re.search(r"Limit\s+(\d+)", body)):
        limit = int(said.group(1))
    if status in (413, 429):
        logger.info("llm_refusal", model=model, status=status, said=re.sub(r"\borg_\w+", "org", body)[:260])
    if status == 413 and (asked := re.search(r"Requested\s+(\d+)", body)):
        requested = int(asked.group(1))
    if limit and limit != m.limit:
        if m.limit is None:
            m.level, m.at = float(limit) - m.waiting, time.monotonic()
        logger.info("llm_limit_learned", model=model, tokens_per_minute=limit)
        m.limit = limit
    left = _number(headers.get("x-ratelimit-remaining-tokens"))
    if left is not None and m.limit:
        m.refill()
        said_free = float(left) - m.waiting
        m.level = said_free if m.in_flight <= 1 else min(m.level, said_free)  # others may have been sent since
    if status == 429 and not never_fits(status, body):
        seconds = float(_number(headers.get("retry-after")) or 0)
        daily = bool(re.search(r"per day|\bTPD\b|\bRPD\b", body))
        if daily or seconds > _LONG_WAIT:
            m.blocked_until = time.monotonic() + max(seconds, 60.0)
            logger.warning("llm_model_exhausted", model=model, seconds=round(max(seconds, 60.0)), daily=daily)
        elif m.limit:
            m.refill()
            m.level = min(m.level, -m.waiting)
    return requested


def blocked_for(model: str) -> float:
    return max(0.0, _get(model).blocked_until - time.monotonic())
