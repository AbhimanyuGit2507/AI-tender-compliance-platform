"""
Sarvam Document AI: reads a page of any Indian language from its picture. Off until SARVAM_API_KEY is set.

Only pages of tender files are sent, never company papers. API: https://docs.sarvam.ai/doc-ai/parse/overview.md
"""
from __future__ import annotations

import asyncio
import html
import re
import time
from typing import Any

import httpx
import structlog

from app.core.config import get_settings
from app.services.languages import LANGUAGES

logger = structlog.get_logger(__name__)

BASE_URL = "https://api.sarvam.ai/doc-ai/v1/job"
PAGES_PER_JOB = 20
POLL_SECONDS = 3.0
_DONE = ("completed", "partially_completed")


def available() -> bool:
    return bool(get_settings().sarvam_api_key.strip())


def page_limit() -> int:
    return get_settings().sarvam_max_pages


def table_text(markup: str) -> str:
    """An HTML table as lines of cells between bars, the way other scanned pages show tables."""
    rows = []
    for row in re.findall(r"<tr\b.*?</tr>", markup, re.S | re.I):
        cells = [" ".join(html.unescape(re.sub(r"<[^>]+>", " ", c)).split()) for c in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", row, re.S | re.I)]
        rows.append(" | ".join(cells))
    return "\n".join(r for r in rows if r.strip(" |"))


def page_text(page: dict[str, Any]) -> str:
    parts = []
    for block in sorted(page.get("blocks") or [], key=lambda b: b.get("reading_order") or 0):
        text = block.get("text") or ""
        text = table_text(text) if "<table" in text.lower() else html.unescape(re.sub(r"<[^>]+>", " ", text))
        if text.strip():
            parts.append(text.strip())
    return "\n\n".join(parts)


def _cut(content: bytes, numbers: list[int]) -> bytes:
    import pymupdf
    with pymupdf.open(stream=content, filetype="pdf") as src, pymupdf.open() as out:
        for n in numbers:
            out.insert_pdf(src, from_page=n - 1, to_page=n - 1)
        return out.tobytes(garbage=3, deflate=True)


async def _job(client: httpx.AsyncClient, pdf: bytes, language: str) -> dict[str, Any]:
    sent = await client.post(f"{BASE_URL}/parse", files={"file": ("pages.pdf", pdf, "application/pdf")},
                             data={"language": LANGUAGES[language].sarvam, "output_format": "json", "content_type": "printed"})
    sent.raise_for_status()
    job, deadline = sent.json()["job_id"], time.monotonic() + get_settings().sarvam_timeout_seconds
    while True:
        await asyncio.sleep(POLL_SECONDS)
        state = await client.get(f"{BASE_URL}/{job}/status")
        state.raise_for_status()
        status = state.json().get("status")
        if status in _DONE:
            break
        if status in ("failed", "rejected"):
            raise RuntimeError(f"job {status}")
        if time.monotonic() > deadline:
            raise TimeoutError("job took too long")
    result = await client.get(f"{BASE_URL}/{job}/results")
    result.raise_for_status()
    return result.json()


async def read_pages(content: bytes, numbers: list[int], language: str, tenant_id=None, tender_id=None,
                     transport: httpx.AsyncBaseTransport | None = None) -> dict[int, str]:
    """{page number: text} for the pages that could be read."""
    from app.services.cost_governor import record_cost_event

    settings = get_settings()
    out: dict[int, str] = {}
    async with httpx.AsyncClient(headers={"api-subscription-key": settings.sarvam_api_key.strip()}, timeout=60, transport=transport) as client:
        for at in range(0, len(numbers), PAGES_PER_JOB):
            batch, began = numbers[at:at + PAGES_PER_JOB], time.monotonic()
            answer = await _job(client, await asyncio.to_thread(_cut, content, batch), language)
            pages = [p for d in answer.get("documents") or [] for p in d.get("pages") or []]
            read = {batch[p["page_num"] - 1]: page_text(p) for p in pages if 1 <= (p.get("page_num") or 0) <= len(batch)}
            out.update({n: t for n, t in read.items() if t.strip()})
            await record_cost_event(operation_type="language_ocr", tier="ocr", provider="sarvam", model_id="sarvam-vision",
                                    cost_inr=len(read) * settings.sarvam_page_cost_inr, tenant_id=tenant_id, tender_id=tender_id,
                                    latency_ms=int((time.monotonic() - began) * 1000))
    return out
