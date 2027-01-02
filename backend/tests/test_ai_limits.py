"""A small AI account (8,000 tokens a minute per model, prompt and reserved answer together) still reads whole tenders."""
from __future__ import annotations

import json
import re
import uuid

import httpx
import pytest

from app.core.config import get_settings
from app.services import llm_router as lr
from app.services import pace
from app.services.extraction.schemas import ExtractionSchemaError
from app.services.ingestion import IngestionEngine
from app.services.llm_router import LLMRequestTooLargeError, LLMRouter, LLMTier, LLMUnavailableError
from app.services.progress import Progress

LIMIT = 8000


class SmallGroq:
    """Refuses exactly as Groq does: 413 above the limit, 429 when a model's minute or day is used up."""

    def __init__(self, exhausted: tuple[str, ...] = (), answer=None):
        self.sent: list[dict] = []
        self.refused: list[int] = []
        self.exhausted = exhausted
        self.answer = answer or (lambda prompt: "{}")
        self.used: dict[str, float] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        model, prompt = body["model"], body["messages"][-1]["content"]
        size = len(prompt) // 4 + body["max_tokens"]
        head = {"x-ratelimit-limit-tokens": str(LIMIT)}
        if model in self.exhausted:
            self.refused.append(429)
            return httpx.Response(429, headers={**head, "retry-after": "1500"}, json={"error": {"message": f"Rate limit reached for model `{model}` on tokens per day (TPD): Limit 200000, Used 199999, Requested {size}."}})
        if size > LIMIT:
            self.refused.append(413)
            return httpx.Response(413, json={"error": {"message": f"Request too large for model `{model}` on tokens per minute (TPM): Limit {LIMIT}, Requested {size}, please reduce your message size and try again."}})
        self.sent.append({"model": model, "prompt": prompt, **{k: body.get(k) for k in ("max_tokens", "reasoning_effort")}})
        return httpx.Response(200, headers={**head, "x-ratelimit-remaining-tokens": str(LIMIT - size)}, json={
            "choices": [{"message": {"content": self.answer(prompt)}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 10, "completion_tokens": 10}})


@pytest.fixture
def groq(monkeypatch):
    pace.reset()
    lr._cooldowns.clear()
    slept: list[float] = []

    async def no_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(pace.asyncio, "sleep", no_sleep)
    settings = get_settings().model_copy(update={"groq_api_key": "k", "openrouter_api_key": "", "gemini_api_key": "", "llm_provider": "multi_direct",
                                                 "model_reasoning_provider": "groq", "app_env": "production"})

    def make(server: SmallGroq) -> LLMRouter:
        router = LLMRouter()
        router._settings = settings
        router._groq_client = httpx.AsyncClient(transport=httpx.MockTransport(server), base_url="https://groq.test")
        router.slept = slept
        return router

    yield make
    pace.reset()
    lr._cooldowns.clear()


def ask(router, text, **kw):
    return router.complete(LLMTier.FAST_TEXT, [{"role": "user", "content": text}], **{"max_tokens": 8192, **kw})


@pytest.mark.asyncio
async def test_a_refused_request_is_asked_again_with_an_answer_that_fits(groq):
    server = SmallGroq()
    resp = await ask(groq(server), "word " * 3000)
    assert resp.provider == "groq" and server.refused == [413]
    assert server.sent[0]["max_tokens"] < 5000 and server.sent[0]["reasoning_effort"] == "low"


@pytest.mark.asyncio
async def test_a_prompt_that_can_never_fit_says_so_and_the_local_model_is_not_tried_on_a_server(groq, monkeypatch):
    server = SmallGroq()
    router = groq(server)
    monkeypatch.setattr(router, "_ollama", lambda: pytest.fail("no local model on a server"))
    with pytest.raises(LLMRequestTooLargeError):
        await ask(router, "word " * 12000)
    assert router.tokens_per_request() == LIMIT and server.sent == []


@pytest.mark.asyncio
async def test_a_used_up_model_does_not_hide_that_the_others_want_less_text(groq):
    """After a restart the first request is full size; with the main model's day used up this put the tender off for 15 minutes."""
    s = get_settings()
    server = SmallGroq(exhausted=(s.model_fast_text,), answer=_answer)
    router = groq(server)
    with pytest.raises(LLMRequestTooLargeError) as err:
        await ask(router, "word " * 12000)
    assert err.value.retry_after and router.tokens_per_request() == LIMIT  # so the tender is sent in small parts now
    facts = await _engine(router)._extract_tender_facts([(n, "The bidder shall submit the form. " * 90) for n in range(1, 13)])
    assert facts.title == "Road work" and {x["model"] for x in server.sent} <= {s.model_fallback_groq, s.model_overflow_groq}


@pytest.mark.asyncio
async def test_calls_spread_over_the_models_and_wait_for_room(groq):
    server = SmallGroq()
    router = groq(server)
    for _ in range(6):
        await ask(router, "word " * 3000)
    used = [s["model"] for s in server.sent]
    assert len(used) == 6 and len(set(used)) == 3      # every model the key has is put to use
    assert sum(router.slept) > 0                       # and the later calls waited instead of being refused
    assert 429 not in server.refused


@pytest.mark.parametrize("kind,limit", [("input tokens per minute (ITPM)", 7000), ("output tokens per minute (OTPM)", 1000)])
def test_separate_limits_for_text_sent_or_written_are_not_the_size_of_a_request(kind, limit):
    pace.learn("qwen", 200, {"x-ratelimit-limit-tokens": "8000"})
    pace.learn("qwen", 429, {"retry-after": "6"}, f"Rate limit reached for model `qwen` in organization `org_abc` on {kind}: Limit {limit}, Used 900, Requested 400.")
    assert pace.limit_of("qwen") == 8000


@pytest.mark.asyncio
async def test_a_used_up_day_moves_to_the_next_model_and_the_last_one_says_when_to_come_back(groq):
    s = get_settings()
    server = SmallGroq(exhausted=(s.model_fast_text,))
    router = groq(server)
    resp = await ask(router, "hello")
    assert resp.model_id != s.model_fast_text
    await ask(router, "hello again")
    assert server.refused.count(429) == 1              # the used-up model is not asked again

    pace.reset()
    everything = SmallGroq(exhausted=(s.model_fast_text, s.model_fallback_groq, s.model_overflow_groq))
    with pytest.raises(LLMUnavailableError) as err:
        await ask(groq(everything), "hello")
    assert 1400 < err.value.retry_after <= 1500


@pytest.mark.asyncio
async def test_a_large_account_is_never_cut_down(groq):
    def big(request):
        body = json.loads(request.content)
        return httpx.Response(200, headers={"x-ratelimit-limit-tokens": "250000", "x-ratelimit-remaining-tokens": "240000"}, json={
            "choices": [{"message": {"content": str(body["max_tokens"])}, "finish_reason": "stop"}]})
    router = groq(big)
    for _ in range(3):
        resp = await ask(router, "word " * 12000)
        assert resp.content == "8192" and resp.provider == "groq"
    assert router.tokens_per_request() is None and router.slept == []


@pytest.mark.asyncio
async def test_reasoning_written_before_the_answer_is_not_shown(groq):
    router = groq(SmallGroq(answer=lambda p: "<think>let me see</think>\n{\"a\": 1}"))
    assert (await ask(router, "hello")).content == '{"a": 1}'
    assert [lr._after_thinking(t) for t in ("<th", "<think>hm", "<think>hm</think> Yes", "No, ", "")] == [None, None, "Yes", "No, ", None]


def _answer(prompt: str) -> str:
    pages = [int(p) for p in re.findall(r"\[Page (\d+)\]", prompt)]
    if "raw_requirements" not in prompt:
        return json.dumps({"title": "Road work", "authority": "PWD", "red_flags": [f"flag {pages[0]}"]})
    return json.dumps({"raw_requirements": [{"title": f"Need {p}", "exact_snippet": f"unique words of page {p}", "page_number": p} for p in set(pages)]})


def _engine(router) -> IngestionEngine:
    engine = IngestionEngine.__new__(IngestionEngine)
    engine.settings, engine.llm, engine._answers = get_settings(), router, {}
    engine.progress = Progress()
    return engine


@pytest.mark.asyncio
async def test_a_long_notice_is_read_in_parts_and_every_page_is_covered(groq):
    server = SmallGroq(answer=_answer)
    engine = _engine(groq(server))
    pages = [(n, f"Clause {n}. " + "the bidder shall submit papers " * 90) for n in range(1, 31)]
    with pytest.raises(LLMRequestTooLargeError):       # nothing is known about the account yet
        await engine._extract_tender_facts(pages)
    facts = await engine._extract_tender_facts(pages)  # ingest_document asks again once the limit is known
    assert {r["title"] for r in facts.raw_requirements} == {f"Need {n}" for n in range(1, 31)}
    assert facts.title == "Road work" and len(facts.red_flags) > 1
    stage = engine.progress.stages["facts"]
    assert stage.done == stage.total > 5 and all("on one line" in s["prompt"] for s in server.sent[-3:])


@pytest.mark.asyncio
async def test_a_retry_does_not_ask_again_for_answers_it_has(groq):
    server = SmallGroq(answer=_answer)
    engine = _engine(groq(server))
    await engine._extract_tender_facts([(1, "short notice")])
    asked = len(server.sent)
    engine._answers_for = "abc"
    await engine._extract_tender_facts([(1, "a second notice")])
    again = _engine(groq(server))
    again._answers = engine._answers
    facts = await again._extract_tender_facts([(1, "a second notice")])
    assert facts.title == "Road work" and len(server.sent) == asked + 2


@pytest.mark.asyncio
async def test_an_unreadable_answer_is_not_kept_for_the_next_attempt(groq):
    engine = _engine(groq(SmallGroq(answer=lambda p: "{bad")))
    engine._answers_for = f"bad-{uuid.uuid4()}"
    with pytest.raises(ExtractionSchemaError):
        await engine._extract_tender_facts([(1, "short notice")])
    assert "{bad" not in str(await engine._load_answers(engine._answers_for))   # what a retry loads
    await engine._drop_checkpoint(engine._answers_for)


@pytest.mark.asyncio
async def test_a_job_waits_as_long_as_the_provider_asks(monkeypatch):
    from sqlalchemy import text

    from app.core.database import db_session
    from app.services import jobs

    async def busy(payload, ctx):
        err = LLMUnavailableError("tier1")
        err.retry_after = 600
        raise err

    monkeypatch.setitem(jobs._handlers, "test_busy_ai", jobs._Handler(busy))
    async with db_session() as db:
        job = await jobs.enqueue(db, "test_busy_ai", {})
    assert await jobs.run_one("t", kinds=("test_busy_ai",))
    async with db_session() as db:
        status, wait = (await db.execute(text("SELECT status, extract(epoch FROM run_after - now()) FROM jobs WHERE id = :i"), {"i": job})).one()
        await db.execute(text("DELETE FROM jobs WHERE id = :i"), {"i": job})
    assert status == "queued" and 590 < float(wait) <= 606


@pytest.mark.asyncio
async def test_nothing_found_by_the_smallest_model_is_asked_of_a_better_one(monkeypatch):
    """It answered {} and an empty list for pages full of facts, and the tender showed them as missing."""
    from app.services.ingestion import IngestionEngine

    engine, asked = IngestionEngine(None), []

    async def complete(**kw):
        avoided = lr._avoided.get()
        asked.append(avoided)
        full = '{"raw_requirements": [{"title": "Turnover"}]}'
        content, model, provider = (full, "big", "groq") if avoided else (answers.pop(0), "small", "groq_overflow")
        return lr.LLMResponse(content=content, model_id=model, tier=LLMTier.FAST_TEXT, input_tokens=1, output_tokens=1, latency_ms=1,
                              cost_inr=0.0, provider=provider, finish_reason="stop")

    monkeypatch.setattr(engine, "llm", type("L", (), {"complete": staticmethod(complete), "tokens_per_request": staticmethod(lambda: 8000)})())
    answers = ['{"raw_requirements":[]}', '{"title": null, "emd_inr": null}', '{"title": "Road"}']
    assert "Turnover" in (await engine._llm_json("a", None, None)).content
    assert "Turnover" in (await engine._llm_json("b", None, None)).content
    assert "Road" in (await engine._llm_json("c", None, None)).content  # a real answer is not asked again
    assert asked == [None, "small", None, "small", None] and lr._avoided.get() is None


def test_a_model_set_aside_is_used_only_when_it_is_the_only_one(groq):
    router = groq(SmallGroq())
    models = router._groq_models(router._settings.model_fast_text)
    pace.learn(models[0], 200, {"x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-tokens": "10"})
    assert router._groq_models(router._settings.model_fast_text)[0] != models[0]  # busy: another one is free sooner
    with lr.without_model(models[-1]):
        assert router._groq_models(router._settings.model_fast_text) == models[:-1]  # the best one is worth the wait
    router._settings = router._settings.model_copy(update={"model_fallback_groq": "", "model_overflow_groq": ""})
    with lr.without_model(models[0]):
        assert router._groq_models(models[0]) == [models[0]]


@pytest.mark.asyncio
async def test_a_short_answer_leaves_no_room_for_long_reasoning(groq):
    """On a large account the model reasoned at length and a company paper's answer of 1,500 tokens was cut off."""
    server = SmallGroq()
    router = groq(server)
    await ask(router, "short", max_tokens=1500)
    await ask(router, "long", max_tokens=5000)
    assert [s["reasoning_effort"] for s in server.sent][0] == "low"


@pytest.mark.asyncio
async def test_a_model_that_cannot_write_so_much_gives_way_at_once(groq):
    refused = []

    class ShortWriter(SmallGroq):
        def __call__(self, request):
            body = json.loads(request.content)
            if "qwen" in body["model"] and "long" in body["messages"][-1]["content"]:
                refused.append(body["model"])
                return httpx.Response(429, json={"error": {"message": (
                    f"Request too large for model `{body['model']}` in organization `org_x` service tier `on_demand` on output tokens per minute "
                    "(OTPM): Limit 1000, Requested 1012. The request's expected output tokens exceed the enforced limit; reduce max_tokens")}})
            return super().__call__(request)
    router = groq(ShortWriter())
    qwen = router._settings.model_fallback_groq

    async def first(text):
        return (await router._call_groq(qwen, provider_name="groq", messages=[{"role": "user", "content": text}], temperature=0.1,
                                        tier=LLMTier.FAST_TEXT, max_tokens=900)).model_id
    assert await first("long") != qwen and refused == [qwen] and router.slept == []
    assert await first("short") == qwen  # it still answers what it can
