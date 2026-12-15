"""
BidBharo — Live tender listings feed (India Tenders Register API adapter).

Docs: https://indiatendersregister.com/api/docs  (OpenAPI: /api/v1/openapi.json)
Auth: `Authorization: Bearer <ITR_API_KEY>`. Billing: ₹0.50 per HTTP 200 on billed
endpoints (search, tender detail, documents, download); errors are never billed.

The adapter keeps a small per-process TTL cache so repeated feed views and
detail clicks within a few minutes do not re-bill the wallet. Swap the vendor
by implementing the same four coroutines (search / tender / documents / download).
"""
from __future__ import annotations

import time
from collections import OrderedDict
from typing import Any

import httpx
import structlog

from app.core.config import get_settings

logger = structlog.get_logger(__name__)

MAX_FILE_BYTES = 50 * 1024 * 1024

# Search filters the ITR API accepts; anything else returns HTTP 400 upstream.
SEARCH_PARAMS = {
    "q", "state", "district", "pincode", "category", "cat", "sector", "buyer_type",
    "dept", "org", "source", "status", "min_value", "max_value", "min_emd", "max_emd",
    "emd_exempt", "max_fee", "fee_free", "mse", "mii", "type", "closing_within_days",
    "closing_after", "closing_before", "published_after", "published_before",
    "published_within_days", "match", "listing", "sort", "page",
}


class TenderFeedError(Exception):
    """Upstream feed error with an HTTP status suitable to surface to the client."""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class _TTLCache:
    def __init__(self, ttl_seconds: int, max_entries: int = 512):
        self.ttl = ttl_seconds
        self.max = max_entries
        self._data: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    def get(self, key: str) -> Any | None:
        hit = self._data.get(key)
        if not hit:
            return None
        expires, value = hit
        if expires < time.monotonic():
            self._data.pop(key, None)
            return None
        self._data.move_to_end(key)
        return value

    def set(self, key: str, value: Any) -> None:
        self._data[key] = (time.monotonic() + self.ttl, value)
        self._data.move_to_end(key)
        while len(self._data) > self.max:
            self._data.popitem(last=False)


class ITRClient:
    """Async client for the India Tenders Register REST API (v1)."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://indiatendersregister.com/api/v1",
        timeout: float = 20.0,
        cache_ttl_seconds: int = 600,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            timeout=timeout,
            transport=transport,
        )
        self._cache = _TTLCache(cache_ttl_seconds)

    async def _request(self, method: str, path: str, params: dict[str, Any] | None = None,
                       cache: bool = True) -> dict[str, Any]:
        params = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        # httpx serialises bools as "true"/"false" only via str(); normalise explicitly.
        params = {k: (str(v).lower() if isinstance(v, bool) else v) for k, v in params.items()}
        key = f"{method} {path} {sorted(params.items())}"
        if cache and (hit := self._cache.get(key)) is not None:
            return hit
        try:
            res = await self._client.request(method, path, params=params)
        except httpx.HTTPError as exc:
            logger.warning("tender_feed_unreachable", path=path, error=str(exc))
            raise TenderFeedError(503, "feed_unreachable", "Tender feed is unreachable. Try again shortly.") from exc

        if res.status_code in (200, 202):
            data = res.json()
            if cache and res.status_code == 200:
                self._cache.set(key, data)
            return data

        try:
            body = res.json()
        except ValueError:
            body = {}
        code = body.get("error", "feed_error")
        logger.warning("tender_feed_error", path=path, status=res.status_code, code=code)
        # Never leak wallet/auth problems as client errors: they are our ops issue.
        if res.status_code in (401, 402, 403):
            raise TenderFeedError(503, code, "Tender feed is temporarily unavailable.")
        if res.status_code == 429:
            raise TenderFeedError(503, code, "Tender feed daily quota reached. Try again later.")
        if res.status_code in (404, 410):
            raise TenderFeedError(404, code, body.get("message", "Tender not found."))
        if res.status_code == 400:
            raise TenderFeedError(400, code, body.get("message", "Invalid search filter."))
        raise TenderFeedError(502, code, "Tender feed returned an error.")

    async def search(self, **filters: Any) -> dict[str, Any]:
        unknown = set(filters) - SEARCH_PARAMS
        if unknown:
            raise ValueError(f"Unsupported search filters: {sorted(unknown)}")
        return await self._request("GET", "/tenders/search", filters)

    async def tender(self, irn: str) -> dict[str, Any]:
        return await self._request("GET", f"/tender/{irn}")

    async def documents(self, irn: str) -> dict[str, Any]:
        return await self._request("GET", f"/tender/{irn}/documents", {"text": False})

    async def download(self, document_id: int) -> dict[str, Any]:
        """Returns {status: ready|waiting, download_url, retry_after, ...}. Not cached: links are short-lived."""
        return await self._request("POST", f"/documents/{document_id}/download", cache=False)

    async def fetch_file(self, url: str) -> bytes:
        """Stream a signed document URL into memory, refusing files over MAX_FILE_BYTES."""
        chunks: list[bytes] = []
        size = 0
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
            async with client.stream("GET", url) as res:
                if res.status_code != 200:
                    raise TenderFeedError(502, "download_failed", f"Document download failed ({res.status_code}).")
                async for chunk in res.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_FILE_BYTES:
                        raise TenderFeedError(413, "file_too_large", "Document exceeds 50MB limit.")
                    chunks.append(chunk)
        return b"".join(chunks)


_client: ITRClient | None = None


def get_tender_feed() -> ITRClient | None:
    """Singleton client, or None when ITR_API_KEY is not configured."""
    global _client
    settings = get_settings()
    if not settings.itr_api_key:
        return None
    if _client is None:
        _client = ITRClient(
            api_key=settings.itr_api_key,
            base_url=settings.itr_base_url,
            cache_ttl_seconds=settings.itr_cache_ttl_seconds,
        )
    return _client
