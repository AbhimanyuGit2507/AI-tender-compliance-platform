"""The suite runs offline: any real outbound call fails the test that made it (RUN_LIVE_TESTS=1 opts out)."""
from __future__ import annotations

import httpx
import pytest

from tests.conftest import RUN_LIVE_TESTS

pytestmark = pytest.mark.skipif(RUN_LIVE_TESTS, reason="guard is off for live runs")


@pytest.mark.asyncio
@pytest.mark.parametrize("url", [
    "https://api.groq.com/openai/v1/models",
    "https://openrouter.ai/api/v1/models",
    "https://indiatendersregister.com/api/v1/account",
    "http://localhost:11434/v1/models",  # Ollama is local but still a live model
    "http://203.0.113.9/",               # raw IP: no name lookup to catch it
])
async def test_real_network_calls_are_blocked_and_recorded(url, _no_live_calls):
    async with httpx.AsyncClient(timeout=2, trust_env=False) as c:
        with pytest.raises(httpx.ConnectError):
            await c.get(url)
    assert _no_live_calls
    _no_live_calls.clear()


def test_gemini_sdk_is_blocked_and_recorded(_no_live_calls):
    genai = pytest.importorskip("google.generativeai")

    with pytest.raises(ConnectionError):
        genai.GenerativeModel("gemini-3.5-flash-lite").generate_content("hi")
    assert _no_live_calls == ["gemini sdk"]
    _no_live_calls.clear()
