"""Unit-economics guards: capped free ITR imports, paid-only morning digest, per-model AI rates."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select

from app.api import discovery
from app.core import model_rates
from app.core.config import Settings, get_settings
from app.core.database import get_session_factory
from app.main import create_app
from app.models import CreditLedgerEntry, Job, SavedSearch, Tenant, Tender
from app.services import alerts as alerts_svc
from app.services import credits as credits_svc
from app.services import email_service
from app.services.llm_router import LLMRouter, LLMTier
from app.services.tender_feed import ITRClient
from tests.test_phase2 import FakeEmail, _listing, _make_user, _mock_feed

app = create_app()
db_session = get_session_factory()


async def _buy_pack(tenant_id: uuid.UUID) -> None:
    async with db_session() as db:
        db.add(CreditLedgerEntry(tenant_id=tenant_id, operation_type="razorpay_purchase", credits_delta=100,
                                 idempotency_key=f"rzp-{uuid.uuid4().hex}"))
        await db.commit()


# ── Free ITR imports ────────────────────────────────────────────────

def _import_feed(calls: list[str]) -> ITRClient:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        irn = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json={"irn": irn, "title": f"Works {irn}", "documents": []})

    return ITRClient(api_key="test-key", transport=httpx.MockTransport(handler))


async def _rich_user() -> tuple[dict, uuid.UUID, uuid.UUID]:
    headers, tenant_id, user_id, _ = await _make_user()
    async with db_session() as db:
        (await db.get(Tenant, tenant_id)).credit_balance = 1000  # credits are never the limit here
        await db.commit()
    return headers, tenant_id, user_id


async def _import(headers: dict, irns: list[str]) -> list[httpx.Response]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        return [await c.post(f"/api/discovery/{irn}/import", headers=headers) for irn in irns]


async def _tenders(tenant_id: uuid.UUID) -> int:
    async with db_session() as db:
        return (await db.execute(select(func.count(Tender.id)).where(Tender.tenant_id == tenant_id))).scalar_one()


@pytest_asyncio.fixture
async def _no_leftover_jobs():
    yield
    async with db_session() as db:  # never leave a runnable import job in the shared dev database
        await db.execute(delete(Job).where(Job.kind == "discovery_import", Job.status == "queued"))
        await db.commit()


@pytest.mark.asyncio
async def test_unpaid_tenant_gets_three_lifetime_itr_imports(monkeypatch, _no_leftover_jobs):
    calls: list[str] = []
    feed = _import_feed(calls)
    monkeypatch.setattr(discovery, "get_tender_feed", lambda: feed)
    headers, tenant_id, _ = await _rich_user()
    irns = [f"T{uuid.uuid4().hex[:10]}" for _ in range(4)]

    res = await _import(headers, irns)

    assert [r.status_code for r in res] == [202, 202, 202, 402]
    detail = res[3].json()["detail"]
    assert detail["code"] == "import_trial_used" and detail["limit"] == 3 and detail["message"]
    assert not [p for p in calls if p.endswith(irns[3])]  # refused before any billed ITR call
    assert await _tenders(tenant_id) == 3

    # Lifetime: deleting a tender does not give the slot back.
    async with db_session() as db:
        await db.execute(delete(Tender).where(Tender.id == uuid.UUID(res[0].json()["tender_id"])))
        await db.commit()
    assert (await _import(headers, [irns[3]]))[0].status_code == 402


@pytest.mark.asyncio
async def test_paid_tenant_imports_past_the_trial_limit(monkeypatch, _no_leftover_jobs):
    feed = _import_feed([])
    monkeypatch.setattr(discovery, "get_tender_feed", lambda: feed)
    headers, tenant_id, _ = await _rich_user()
    await _buy_pack(tenant_id)

    res = await _import(headers, [f"T{uuid.uuid4().hex[:10]}" for _ in range(4)])

    assert [r.status_code for r in res] == [202] * 4


@pytest.mark.asyncio
async def test_refunded_import_returns_the_trial_slot(monkeypatch, _no_leftover_jobs):
    feed = _import_feed([])
    monkeypatch.setattr(discovery, "get_tender_feed", lambda: feed)
    headers, tenant_id, _ = await _rich_user()
    irns = [f"T{uuid.uuid4().hex[:10]}" for _ in range(4)]
    first = (await _import(headers, irns[:3]))[0]

    async with db_session() as db:  # e.g. no document could be downloaded
        await credits_svc.refund(db, tenant_id, uuid.UUID(first.json()["tender_id"]), "read", "import_no_documents")
        await db.commit()

    assert (await _import(headers, [irns[3]]))[0].status_code == 202


@pytest.mark.asyncio
async def test_failed_imports_return_a_slot_only_three_times(monkeypatch, _no_leftover_jobs):
    """Every failed import was still billed by ITR, so returning slots forever would be an open tap."""
    feed = _import_feed([])
    monkeypatch.setattr(discovery, "get_tender_feed", lambda: feed)
    headers, tenant_id, _ = await _rich_user()

    statuses = []
    for _ in range(8):
        res = (await _import(headers, [f"T{uuid.uuid4().hex[:10]}"]))[0]
        statuses.append(res.status_code)
        if res.status_code == 202:
            async with db_session() as db:
                await credits_svc.refund(db, tenant_id, uuid.UUID(res.json()["tender_id"]), "read", "ingestion_error")
                await db.commit()

    assert statuses == [202] * 6 + [402] * 2


# ── Morning digest ──────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_digest_runs_only_for_tenants_that_bought_credits_when_free_alerts_are_off(monkeypatch):
    """Free companies share a small daily number of paid searches (tests/test_messages.py); the admin can set it to 0."""
    from app.services.messages import control

    async def no_free_alerts(db=None):
        return control.Control(free_alert_calls=0)
    monkeypatch.setattr(alerts_svc, "get_control", no_free_alerts)
    now = datetime.utcnow()
    calls: list[dict] = []
    feed = _mock_feed([_listing("TPAID1", now, now + timedelta(days=9))], calls)
    fake = FakeEmail()
    monkeypatch.setattr(alerts_svc, "get_tender_feed", lambda: feed)
    monkeypatch.setattr(email_service, "get_email_service", lambda: fake)

    _, free_tenant, free_user, free_email = await _make_user()
    _, paid_tenant, paid_user, paid_email = await _make_user()
    await _buy_pack(paid_tenant)
    marker = uuid.uuid4().hex
    async with db_session() as db:
        for tenant_id, user_id, who in ((free_tenant, free_user, "free"), (paid_tenant, paid_user, "paid")):
            db.add(SavedSearch(tenant_id=tenant_id, user_id=user_id, name=who,
                               filters={"q": f"{who}-{marker}"}, seen_irns=[]))
        await db.commit()

    await alerts_svc.run_daily_digest({})

    emailed = [to for to, _ in fake.digests]
    assert paid_email in emailed and free_email not in emailed
    queried = [c.get("q") for c in calls]
    assert f"paid-{marker}" in queried and f"free-{marker}" not in queried  # no ITR spend on unpaid


# ── AI cost rates ───────────────────────────────────────────────────

@pytest.mark.parametrize("model,usd_in,usd_cached,usd_out", [
    ("openai/gpt-oss-120b", 0.33, 0.17, 0.71),
    ("qwen/qwen3.8-27b", 0.80, 0.80, 4.00),
    ("gemini-3.5-flash-lite", 0.30, 0.03, 2.50),
    ("google/gemini-3.5-flash-lite", 0.30, 0.03, 2.50),
    ("google/gemini-3.6-flash", 0.75, 0.075, 3.75),
])
def test_each_model_is_priced_at_its_own_rate(model, usd_in, usd_cached, usd_out):
    cost = model_rates.estimate_cost_inr(model, 1_000_000, 1_000_000, cached_tokens=400_000)
    assert cost == pytest.approx((0.6 * usd_in + 0.4 * usd_cached + usd_out) * get_settings().usd_to_inr)


def test_unknown_model_is_priced_high_not_as_gemini():
    assert model_rates.estimate_cost_inr("acme/mystery-1", 1_000_000, 0) >= model_rates.estimate_cost_inr(
        "anthropic/claude-3.5-sonnet", 1_000_000, 0)


def test_every_configured_model_has_a_rate():
    fields = [n for n in Settings.model_fields
              if (n.startswith("model_") or n.startswith("openrouter_model_")) and n != "model_reasoning_provider"]
    missing = {Settings.model_fields[n].default for n in fields} - set(model_rates.MODEL_RATES_USD)
    assert not missing


@pytest.mark.asyncio
async def test_groq_call_cost_uses_reported_cached_tokens():
    router = LLMRouter()
    router._settings = Settings(llm_provider="multi_direct", groq_api_key="gsk-test", openrouter_api_key="",
                                model_fast_text="openai/gpt-oss-120b")
    resp = MagicMock(status_code=200)
    resp.json.return_value = {
        "choices": [{"message": {"content": "ok"}}],
        "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000,
                  "prompt_tokens_details": {"cached_tokens": 400_000}},
    }
    router._groq_client = AsyncMock(spec=httpx.AsyncClient)
    router._groq_client.post.return_value = resp

    res = await router.complete(tier=LLMTier.FAST_TEXT, messages=[{"role": "user", "content": "x"}])

    assert res.cost_inr == pytest.approx((0.6 * 0.33 + 0.4 * 0.17 + 0.71) * get_settings().usd_to_inr)
