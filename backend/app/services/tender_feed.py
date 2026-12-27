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

import asyncio
import time
from datetime import datetime, timedelta, timezone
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
    "published_within_days", "match", "listing", "sort", "page", "per_page",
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

    def set(self, key: str, value: Any, ttl: float | None = None) -> None:
        ttl = self.ttl if ttl is None else ttl
        if ttl <= 0:
            return
        self._data[key] = (time.monotonic() + ttl, value)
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
        cache_ttl_seconds: int = 900,
        transport: httpx.AsyncBaseTransport | None = None,
        detail_cache_ttl_seconds: int = 3600,
        tenant_daily_cap: int = 60,
        global_daily_cap: int = 600,
        min_wallet_inr: float = 5.0,
    ):
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            timeout=timeout,
            transport=transport,
        )
        self._cache = _TTLCache(cache_ttl_seconds)
        self._detail_ttl = detail_cache_ttl_seconds
        self.tenant_daily_cap = tenant_daily_cap
        self.global_daily_cap = global_daily_cap
        self.min_wallet_inr = min_wallet_inr
        self._inflight: dict[str, asyncio.Lock] = {}
        self._day = ""
        self._tenant_calls: dict[str, int] = {}
        self.billed_today = 0
        self._wallet: tuple[float, float | None] = (float("-inf"), None)  # (checked at monotonic, balance); never yet

    # ── spend guards: every billed call is Rs 0.50 of our money ──

    def _roll_day(self) -> None:
        ist = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
        if ist != self._day:
            self._day, self._tenant_calls, self.billed_today = ist, {}, 0

    async def _wallet_ok(self) -> None:
        """Free /account call, at most every 5 minutes. An unreadable wallet never blocks browsing."""
        checked, balance = self._wallet
        if time.monotonic() - checked > 300:
            try:
                res = await self._client.get("/account")
                balance = float(res.json().get("balance_inr")) if res.status_code == 200 else None
            except (httpx.HTTPError, ValueError, TypeError):
                balance = None
            self._wallet = (time.monotonic(), balance)
        if balance is not None and balance < self.min_wallet_inr:
            logger.error("itr_wallet_low", balance_inr=balance)
            raise TenderFeedError(503, "wallet_low", "Tender feed is temporarily unavailable.")

    def _admit(self, tenant: str | None, cap: int | None = None) -> None:
        self._roll_day()
        if self.billed_today >= self.global_daily_cap:
            logger.error("itr_global_daily_cap", cap=self.global_daily_cap)
            raise TenderFeedError(503, "global_daily_cap", "Tender feed is busy today. Try again tomorrow.")
        if tenant and self._tenant_calls.get(tenant, 0) >= (cap if cap is not None else self.tenant_daily_cap):
            raise TenderFeedError(429, "tenant_daily_cap",
                                  "You have reached today's browsing limit. It resets at midnight IST. "
                                  "Tenders you already opened stay available.")

    def _reserve(self, tenant: str | None) -> None:
        """Take the slot before the upstream await, so concurrent requests cannot all pass the cap check."""
        self.billed_today += 1
        if tenant:
            self._tenant_calls[tenant] = self._tenant_calls.get(tenant, 0) + 1

    def _release(self, tenant: str | None) -> None:
        """Give the slot back when the call did not bill (network error, non-200)."""
        self.billed_today = max(0, self.billed_today - 1)
        if tenant and self._tenant_calls.get(tenant):
            self._tenant_calls[tenant] -= 1

    async def _request(self, method: str, path: str, params: dict[str, Any] | None = None,
                       cache: bool = True, tenant: str | None = None, ttl: float | None = None,
                       tenant_cap: int | None = None) -> dict[str, Any]:
        params = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        # httpx serialises bools as "true"/"false" only via str(); normalise explicitly.
        params = {k: (str(v).lower() if isinstance(v, bool) else v) for k, v in params.items()}
        key = f"{method} {path} {sorted(params.items())}"
        if cache and (hit := self._cache.get(key)) is not None:
            return hit
        # Identical requests in flight share one billed call.
        lock = self._inflight.setdefault(key, asyncio.Lock())
        async with lock:
            try:
                if cache and (hit := self._cache.get(key)) is not None:
                    return hit
                return await self._billed_request(method, path, params, key, cache, tenant, ttl, tenant_cap)
            finally:
                self._inflight.pop(key, None)

    async def _billed_request(self, method, path, params, key, cache, tenant, ttl, tenant_cap=None) -> dict[str, Any]:
        await self._wallet_ok()
        self._admit(tenant, tenant_cap)
        self._reserve(tenant)
        try:
            data, billed = await self._send(method, path, params, key, cache, ttl)
        except BaseException:
            self._release(tenant)  # errors are not billed
            raise
        if not billed:
            self._release(tenant)  # a 202 "waiting" is not billed either
        return data

    async def _send(self, method, path, params, key, cache, ttl) -> tuple[dict[str, Any], bool]:
        """Returns (data, billed). Only HTTP 200 is billed by the provider."""
        try:
            res = await self._client.request(method, path, params=params)
        except httpx.HTTPError as exc:
            logger.warning("tender_feed_unreachable", path=path, error=str(exc))
            raise TenderFeedError(503, "feed_unreachable", "Tender feed is unreachable. Try again shortly.") from exc

        if res.status_code in (200, 202):
            data = res.json()
            if res.status_code == 200:
                clean_path = path.split("?")[0]
                logger.info("itr_billed_call", path=clean_path, today=self.billed_today)
                op_name = (
                    "itr_search" if "/search" in clean_path
                    else ("itr_document_text" if "/documents" in clean_path
                          else ("itr_download" if "/download" in clean_path else "itr_detail"))
                )
                from app.services.cost_governor import record_cost_event
                await record_cost_event(
                    operation_type=op_name,
                    tier="external_api",
                    provider="itr_feed",
                    model_id="itr_v1",
                    cost_inr=0.50,
                    baseline_cost_inr=0.50,
                )
                if cache:
                    self._cache.set(key, data, ttl)
            return data, res.status_code == 200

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

    async def search(self, tenant: str | None = None, tenant_cap: int | None = None,
                     ttl: float | None = None, **filters: Any) -> dict[str, Any]:
        unknown = set(filters) - SEARCH_PARAMS
        if unknown:
            raise ValueError(f"Unsupported search filters: {sorted(unknown)}")
        return await self._request("GET", "/tenders/search", filters, tenant=tenant,
                                   tenant_cap=tenant_cap, ttl=ttl)

    async def tender(self, irn: str, tenant: str | None = None, tenant_cap: int | None = None) -> dict[str, Any]:
        """One tender in full. It already lists its documents, so /documents is never needed."""
        return await self._request("GET", f"/tender/{irn}", tenant=tenant, ttl=self._detail_ttl, tenant_cap=tenant_cap)

    async def document_text(self, irn: str, document_id: int, tenant: str | None = None,
                            max_chars: int = 100_000, max_calls: int = 4) -> str:
        """Full OCR/text-layer text of one document. Pages are separated by form feeds (\\f).
        Each call is billed (Rs 0.50), so it follows `next_offset` at most `max_calls` times."""
        out: list[str] = []
        offset = 0
        for _ in range(max_calls):
            data = await self._request(
                "GET", f"/tender/{irn}/documents",
                {"text": True, "document_id": document_id, "offset": offset, "max_chars": max_chars},
                tenant=tenant, ttl=self._detail_ttl)
            doc = next((x for x in data.get("documents") or [] if x.get("id") == document_id), None)
            if not doc or not doc.get("text"):
                break
            out.append(doc["text"])
            if doc.get("next_offset") is None:
                break
            offset = int(doc["next_offset"])
        return "".join(out)

    async def documents(self, irn: str) -> dict[str, Any]:
        return await self._request("GET", f"/tender/{irn}/documents", {"text": False})

    async def download(self, document_id: int, tenant: str | None = None,
                       tenant_cap: int | None = None) -> dict[str, Any]:
        """Returns {status: ready|waiting, download_url (the API's `url`), retry_after, ...}. Not cached: links are short-lived."""
        data = await self._request("POST", f"/documents/{document_id}/download", cache=False,
                                   tenant=tenant, tenant_cap=tenant_cap)
        # The live API names the signed link `url`; callers use `download_url`.
        if data.get("status") == "ready" and not data.get("download_url"):
            data["download_url"] = data.get("url")
        return data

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
            detail_cache_ttl_seconds=settings.itr_detail_cache_ttl_seconds,
            tenant_daily_cap=settings.itr_tenant_daily_calls,
            global_daily_cap=settings.itr_global_daily_calls,
            min_wallet_inr=settings.itr_min_wallet_inr,
        )
    return _client
