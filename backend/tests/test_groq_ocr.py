"""Scanned pages are read through Groq vision when it is the only provider configured."""
from __future__ import annotations

import pytest

from app.core.config import Settings
from app.services import llm_router as lr


@pytest.mark.asyncio
async def test_ocr_page_uses_groq_vision_when_it_is_the_only_key(monkeypatch):
    s = Settings(_env_file=None, app_env="development", groq_api_key="gsk_test", gemini_api_key="",
                 openrouter_api_key="", llm_provider="multi_direct")
    seen = {}

    async def fake_call(self, **kw):
        seen.update(model=kw["model"], provider=kw["provider_name"], content=kw["messages"][0]["content"])
        return lr.LLMResponse(content="कार्यालय अधिशासी अभियंता", model_id=kw["model"], tier=kw["tier"],
                              input_tokens=1, output_tokens=1, latency_ms=1, cost_inr=0.0,
                              provider=kw["provider_name"], finish_reason="stop")

    monkeypatch.setattr(lr.LLMRouter, "_call_openai_compatible", fake_call)
    monkeypatch.setattr(lr, "get_settings", lambda: s)
    router = lr.LLMRouter()
    text = await router.ocr_page(b"\x89PNG fake")
    assert text == "कार्यालय अधिशासी अभियंता"
    assert seen["model"] == "qwen/qwen3.8-27b" and seen["provider"] == "groq_vision"
    assert seen["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")


@pytest.mark.asyncio
async def test_ocr_page_returns_empty_when_nothing_reads_the_page(monkeypatch):
    s = Settings(_env_file=None, app_env="development", groq_api_key="gsk_test", gemini_api_key="",
                 openrouter_api_key="", llm_provider="multi_direct")

    async def blank(self, **kw):
        return types.SimpleNamespace(content="   ")

    monkeypatch.setattr(lr.LLMRouter, "_call_openai_compatible", blank)
    monkeypatch.setattr(lr, "get_settings", lambda: s)
    assert await lr.LLMRouter().ocr_page(b"x") == ""
