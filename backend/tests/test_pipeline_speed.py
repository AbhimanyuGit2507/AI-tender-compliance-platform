"""Ingestion speed: independent LLM calls and OCR pages run together; a dead provider is skipped for a while."""
import asyncio
import time
import uuid

import httpx
import pytest

from app.services import llm_router as lr
from app.services.ingestion import IngestionEngine, PageIR


class _Resp:
    def __init__(self, content): self.content, self.finish_reason = content, "stop"


@pytest.mark.asyncio
async def test_header_and_requirements_are_asked_together(monkeypatch):
    engine = IngestionEngine.__new__(IngestionEngine)
    engine.settings = type("S", (), {"max_extraction_tokens": 32000})()
    calls = []

    async def header(pages, t, tid):
        calls.append("h"); await asyncio.sleep(0.2); return type("H", (), {"model_dump": lambda s: {"title": "T"}})()

    async def reqs(pages, t, tid):
        calls.append("r"); await asyncio.sleep(0.2); return []

    monkeypatch.setattr(engine, "_extract_header", header)
    monkeypatch.setattr(engine, "_extract_requirements", reqs)
    t0 = time.monotonic()
    facts = await engine._extract_tender_facts([(1, "text")])
    assert time.monotonic() - t0 < 0.35 and sorted(calls) == ["h", "r"] and facts.title == "T"


@pytest.mark.asyncio
async def test_scanned_pages_are_read_four_at_a_time(monkeypatch):
    pytest.importorskip("fitz")
    import fitz
    doc = fitz.open()
    for _ in range(8):
        doc.new_page()
    raw = doc.tobytes()
    running = {"now": 0, "peak": 0}

    class FakeLLM:
        async def ocr_page(self, img, prompt="", **kw):
            running["now"] += 1; running["peak"] = max(running["peak"], running["now"])
            await asyncio.sleep(0.4); running["now"] -= 1  # an answer takes longer than drawing a page, which is done one at a time
            return "text read from the page"

    engine = IngestionEngine.__new__(IngestionEngine)
    engine.llm = FakeLLM()
    engine.settings = type("S", (), {"openrouter_api_key": "k", "gemini_api_key": "", "groq_api_key": "", "ocr_max_pages": 30})()
    pages = [PageIR(page_number=i + 1, text="", char_count=0, extraction_method="pymupdf") for i in range(8)]
    out = await engine._ocr_scanned_pages(pages, list(range(1, 9)), raw)
    assert all(p.text == "text read from the page" for p in out)
    assert running["peak"] == 4


@pytest.mark.asyncio
async def test_a_provider_that_just_failed_is_skipped_for_a_minute(monkeypatch):
    lr._cooldowns.clear()
    router = lr.LLMRouter()
    posts = []

    class Client:
        async def post(self, *a, **k):
            posts.append(1)
            raise httpx.ConnectTimeout("down")

    for _ in range(2):
        with pytest.raises(Exception):
            await router._call_openai_compatible(Client(), "m", [], 10, 0.0, lr.LLMTier.FAST_TEXT, "groq_fast_text")
    assert len(posts) == 1  # the second call never reached the network
    lr._cooldowns.clear()
