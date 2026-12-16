"""Scanned NITs: the listing provider's page-split OCR text fills pages our own extraction found empty."""
from __future__ import annotations

import json

import httpx
import pytest

from app.services.ingestion import PageIR, apply_external_pages, load_external_pages
from app.services.tender_feed import ITRClient


def pages(*texts):
    return [PageIR(page_number=i + 1, text=t, char_count=len(t)) for i, t in enumerate(texts)]


def test_empty_pages_are_filled_and_real_text_is_kept():
    out = apply_external_pages(pages("", "Real text layer " * 5, "  "), ["ocr one", "ocr two", "ocr three"])
    assert [p.text for p in out][0] == "ocr one" and out[1].text.startswith("Real text layer")
    assert out[2].text == "ocr three" and out[0].extraction_method == "itr_ocr" and out[1].extraction_method == "pymupdf"
    assert [p.page_number for p in out] == [1, 2, 3]


def test_page_count_mismatch_is_ignored_so_citations_cannot_drift():
    out = apply_external_pages(pages("", ""), ["only one page"])
    assert [p.text for p in out] == ["", ""]
    assert apply_external_pages(pages(""), None)[0].text == ""


@pytest.mark.asyncio
async def test_load_external_pages_missing_or_bad_returns_none():
    class S:
        def __init__(self, raw): self.raw = raw
        async def get(self, key):
            if self.raw is None: raise FileNotFoundError(key)
            return self.raw
    assert await load_external_pages(S(None), "k") is None
    assert await load_external_pages(S(b"not json"), "k") is None
    assert await load_external_pages(S(json.dumps({"pages": ["a", "b"]}).encode()), "k") == ["a", "b"]


@pytest.mark.asyncio
async def test_document_text_follows_next_offset_and_bills_per_call():
    calls = []

    def handler(req: httpx.Request):
        if req.url.path.endswith("/account"):
            return httpx.Response(200, json={"balance_inr": 50})
        off = int(req.url.params["offset"]); calls.append(off)
        doc = {"id": 9, "text": "AAA\f" if off == 0 else "BBB", "next_offset": 4 if off == 0 else None}
        return httpx.Response(200, json={"documents": [doc]})

    feed = ITRClient("k", transport=httpx.MockTransport(handler))
    assert await feed.document_text("T1", 9) == "AAA\fBBB"
    assert calls == [0, 4]


@pytest.mark.asyncio
async def test_import_stores_provider_ocr_beside_a_scanned_nit_only(monkeypatch):
    from app.api import discovery

    stored: dict[str, bytes] = {}

    class Store:
        async def put(self, key, data, content_type="x"): stored[key] = data

    def handler(req: httpx.Request):
        if req.url.path.endswith("/account"):
            return httpx.Response(200, json={"balance_inr": 50})
        return httpx.Response(200, json={"documents": [{"id": 5, "text": "p1\fp2\f", "next_offset": None}]})

    feed = ITRClient("k", transport=httpx.MockTransport(handler))
    scanned = {"id": 5, "kind": "nit", "text_status": "ocr", "has_text": True}
    await discovery._store_provider_ocr(feed, Store(), "T1", scanned, "t/x/nit.pdf")
    assert json.loads(stored["t/x/nit.pdf.pagetext.json"])["pages"] == ["p1", "p2"]  # trailing blank page dropped
    stored.clear()
    for d in ({**scanned, "text_status": "text"}, {**scanned, "kind": "boq"}, {**scanned, "has_text": False}):
        await discovery._store_provider_ocr(feed, Store(), "T1", d, "t/x/other.pdf")
    assert stored == {}  # native-text PDFs, BOQs and unreadable docs cost nothing extra
