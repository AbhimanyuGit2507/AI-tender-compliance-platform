"""ITR bills Rs 0.50 per successful call, so every call path is cached, capped and fails closed."""
from __future__ import annotations

import asyncio

import httpx
import pytest

from app.services.tender_feed import ITRClient, TenderFeedError

SEARCH = {"total": 1, "page": 1, "has_more": False, "tenders": [{"irn": "T1", "title": "Road"}]}
DOWNLOAD_READY = {"status": "ready", "url": "https://blob.example/x.pdf", "expires_at": "2026-12-16T06:33:46Z",
                  "charged_inr": 0.5, "document": {"id": 7, "name": "nit.pdf", "kind": "nit"}}


def make(handler, **kw):
    calls = []

    def wrapped(req: httpx.Request):
        calls.append((req.method, req.url.path, dict(req.url.params)))
        return handler(req)

    client = ITRClient("itr_test", transport=httpx.MockTransport(wrapped), **kw)
    return client, calls


def ok_handler(req):
    if req.url.path.endswith("/account"):
        return httpx.Response(200, json={"balance_inr": 50, "calls_remaining": 100})
    if req.url.path.endswith("/download"):
        return httpx.Response(200, json=DOWNLOAD_READY)
    return httpx.Response(200, json=SEARCH)


def billed(calls):
    return [c for c in calls if not c[1].endswith("/account")]


@pytest.mark.asyncio
async def test_download_exposes_the_live_api_url_as_download_url():
    c, _ = make(ok_handler)
    dl = await c.download(7)
    assert dl["download_url"] == "https://blob.example/x.pdf" and dl["status"] == "ready"


@pytest.mark.asyncio
async def test_identical_concurrent_searches_bill_once():
    c, calls = make(ok_handler)
    await asyncio.gather(*[c.search(status="active", q="road") for _ in range(5)])
    assert len(billed(calls)) == 1


@pytest.mark.asyncio
async def test_tenant_daily_cap_stops_interactive_browsing_but_not_others():
    c, calls = make(ok_handler, tenant_daily_cap=3)
    for i in range(3):
        await c.search(status="active", q=f"q{i}", tenant="tenant-a")
    with pytest.raises(TenderFeedError) as e:
        await c.search(status="active", q="q-new", tenant="tenant-a")
    assert e.value.status_code == 429 and e.value.code == "tenant_daily_cap"
    await c.search(status="active", q="q-new", tenant="tenant-b")  # another tenant is unaffected
    await c.search(status="active", q="q0", tenant="tenant-a")      # cache hits are free and still served
    assert len(billed(calls)) == 4


@pytest.mark.asyncio
async def test_global_daily_cap_fails_closed_with_503():
    c, calls = make(ok_handler, global_daily_cap=2, tenant_daily_cap=99)
    await c.search(status="active", q="a")
    await c.search(status="active", q="b")
    with pytest.raises(TenderFeedError) as e:
        await c.search(status="active", q="c")
    assert e.value.status_code == 503 and e.value.code == "global_daily_cap"
    assert len(billed(calls)) == 2


@pytest.mark.asyncio
async def test_low_wallet_stops_calls_before_spending():
    def low(req):
        if req.url.path.endswith("/account"):
            return httpx.Response(200, json={"balance_inr": 2.0})
        return httpx.Response(200, json=SEARCH)

    c, calls = make(low, min_wallet_inr=5)
    with pytest.raises(TenderFeedError) as e:
        await c.search(status="active")
    assert e.value.status_code == 503 and e.value.code == "wallet_low"
    assert billed(calls) == []


@pytest.mark.asyncio
async def test_unreadable_wallet_does_not_block_search():
    def broken(req):
        if req.url.path.endswith("/account"):
            return httpx.Response(500, json={})
        return httpx.Response(200, json=SEARCH)

    c, calls = make(broken)
    assert (await c.search(status="active"))["total"] == 1


@pytest.mark.asyncio
async def test_detail_is_cached_longer_than_search():
    c, calls = make(ok_handler, cache_ttl_seconds=0, detail_cache_ttl_seconds=3600)
    await c.tender("T1"); await c.tender("T1")
    await c.search(status="active"); await c.search(status="active")
    paths = [x[1].removeprefix("/api/v1") for x in billed(calls)]
    assert paths.count("/tender/T1") == 1 and paths.count("/tenders/search") == 2


@pytest.mark.asyncio
async def test_per_call_cap_overrides_the_default_for_unpaid_tenants():
    c, _ = make(ok_handler, tenant_daily_cap=60)
    for i in range(2):
        await c.search(status="active", q=f"u{i}", tenant="free-t", tenant_cap=2)
    with pytest.raises(TenderFeedError) as e:
        await c.search(status="active", q="u-new", tenant="free-t", tenant_cap=2)
    assert e.value.code == "tenant_daily_cap"
    await c.search(status="active", q="p0", tenant="paid-t")  # default (paid) allowance untouched


@pytest.mark.asyncio
async def test_concurrent_distinct_searches_cannot_overshoot_the_cap():
    gate = asyncio.Event()

    async def slow(req: httpx.Request):
        if req.url.path.endswith("/account"):
            return httpx.Response(200, json={"balance_inr": 50})
        await gate.wait()  # every upstream call is in flight before any finishes
        return httpx.Response(200, json=SEARCH)

    c, calls = make(slow, tenant_daily_cap=3, global_daily_cap=99)
    tasks = [asyncio.create_task(c.search(status="active", q=f"x{i}", tenant="t")) for i in range(8)]
    await asyncio.sleep(0.1)
    gate.set()
    results = await asyncio.gather(*tasks, return_exceptions=True)
    assert sum(isinstance(r, dict) for r in results) == 3
    assert len(billed(calls)) == 3


@pytest.mark.asyncio
async def test_failed_calls_give_the_slot_back():
    state = {"fail": True}

    def flaky(req):
        if req.url.path.endswith("/account"):
            return httpx.Response(200, json={"balance_inr": 50})
        return httpx.Response(500, json={}) if state["fail"] else httpx.Response(200, json=SEARCH)

    c, _ = make(flaky, tenant_daily_cap=1)
    with pytest.raises(TenderFeedError):
        await c.search(status="active", q="a", tenant="t")
    state["fail"] = False
    assert (await c.search(status="active", q="a", tenant="t"))["total"] == 1  # the error did not use the daily slot


@pytest.mark.asyncio
async def test_wallet_is_checked_on_a_server_that_has_just_booted(monkeypatch):
    import time
    real = time.monotonic
    start = real()
    monkeypatch.setattr("app.services.tender_feed.time.monotonic", lambda: real() - start + 3)
    c, calls = make(lambda req: httpx.Response(200, json={"balance_inr": 2.0} if req.url.path.endswith("/account") else SEARCH), min_wallet_inr=5)
    with pytest.raises(TenderFeedError):
        await c.search(status="active")
    assert billed(calls) == []
