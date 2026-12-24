"""A tender in an Indian language from upload to paid stages: the user is asked first, and an English tender never notices."""
import io
import uuid

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import func, select

from app.core.database import db_session
from app.core.security import create_access_token
from app.models import CreditLedgerEntry, Job, KnowledgeChunk, ParsedArtifact, Tenant, Tender, TenderDocument, TenderRequirement, User
from app.services import credits, ingestion, jobs, language_pages, page_reader, tender_language
from app.services.llm_router import LLMTier, LLMUnavailableError
from tests.test_reading_pipeline import AI, NIT_TEXT, _cheap_vectors, pdf  # noqa: F401

GUJARATI_NIT = """ભાવનગર મહાનગરપાલિકા
ટેન્ડર નોટીસ નં. ૧૧/૨૦૨૬-૨૭
કામનું નામ : રસ્તા રીપેરીંગ કામ
અંદાજીત રકમ : રૂ. ૮,૦૦,૦૦૦/-
અર્નેસ્ટ મની ડિપોઝીટ : રૂ. ૧૬,૦૦૦/-
ટેન્ડર ફી : રૂ. ૯૦૦/-
ટેન્ડર ભરવાની છેલ્લી તારીખ : ૧૫/૦૨/૨૦૨૭
ઇજારદારે છેલ્લા ત્રણ વર્ષનું સરેરાશ વાર્ષિક ટર્નઓવર રૂ. ૫,૦૦,૦૦૦/- હોવું જોઈએ (must have).
ઇજારદારે ટેન્ડર ફી અને ડિપોઝીટ ભરવાની રહેશે. કામ સમય મર્યાદામાં પૂર્ણ કરવાનું રહેશે. અધુરી વિગતવાળા ટેન્ડર રદ કરવામાં આવશે."""
MARATHI_NIT = """सार्वजनिक बांधकाम विभाग यांचे वतीने निविदा सूचना
कामाचे नाव : रस्ता दुरुस्ती. ठेकेदाराने बयाणा रक्कम भरणे आवश्यक आहे आणि कामाची मुदत राहील.
अंदाजपत्रकीय रक्कम रु. १२,५०,०००/-
बयाणा रक्कम : रु. २५,०००/-
निविदा सादर करण्याची अंतिम तारीख : १५/०१/२०२७
निविदा स्वीकारण्याचे अथवा नाकारण्याचे अधिकार शासन राखून ठेवत आहे. नोंदणी प्रमाणपत्र असणे आवश्यक आहे आणि करणे बंधनकारक राहील."""


def docx(text: str) -> bytes:
    from docx import Document
    doc = Document()
    for line in [*text.splitlines(), f"ક્રમાંક {uuid.uuid4().hex[:4]}"]:
        doc.add_paragraph(line)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


@pytest_asyncio.fixture
async def shop(monkeypatch):
    """A company with 200 credits, and a client that acts for it."""
    from httpx import ASGITransport, AsyncClient
    from app.main import app

    tenant, user = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant, name="Bhasha Co", credit_balance=200))
        await db.flush()
        db.add(CreditLedgerEntry(tenant_id=tenant, operation_type="admin_grant", credits_delta=200, idempotency_key=f"t:{tenant}"))
        # today's free read is used up, so that prices show
        db.add(CreditLedgerEntry(tenant_id=tenant, operation_type="daily_free_screening", credits_delta=0, idempotency_key=credits._daily_key(tenant)))
        db.add(User(id=user, tenant_id=tenant, email=f"{user.hex}@example.com", email_verified=True, role="owner"))
    token = create_access_token(user, tenant, "owner")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers={"Authorization": f"Bearer {token}"}) as client:
        client.tenant = tenant
        yield client


async def upload(shop, content: bytes, language=None, name="nit.docx"):
    r = await shop.post("/api/tenders/upload", files={"files": (name, content)}, data={"language": language} if language else {})
    assert r.status_code == 202, r.text
    body = r.json()
    await jobs.drain(uuid.UUID(body["tender_id"]))
    return body


async def look(shop, tid) -> dict:
    r = await shop.get(f"/api/tenders/{tid}")
    assert r.status_code == 200, r.text
    return r.json()


async def answer(shop, tid, action, language=None, drain=True):
    r = await shop.post(f"/api/tenders/{tid}/language", json={"action": action, "language": language})
    if drain and r.status_code == 200:
        await jobs.drain(uuid.UUID(tid))
    return r


async def wallet(shop) -> int:
    async with db_session() as db:
        return (await db.get(Tenant, shop.tenant)).credit_balance


GUJARATI_AI = {"title": "Road repair work", "authority": "Bhavnagar Municipal Corporation", "emd_text": "રૂ. ૧૬,૦૦૦/-"}


@pytest.mark.asyncio
async def test_an_english_tender_is_read_as_before(shop, monkeypatch):
    ai = AI().install(monkeypatch)
    body = await upload(shop, pdf([NIT_TEXT]), name="nit.pdf")
    t = await look(shop, body["tender_id"])
    assert t["status"] == "ready" and t["language"] is None and body["credits_charged"] == 15
    assert t["costs"]["eligibility"] == 25 and t["costs"]["bid_file"] == 60
    assert not any("THIS DOCUMENT IS WRITTEN IN" in p for p in ai.prompts)
    async with db_session() as db:
        doc = (await db.execute(select(TenderDocument).where(TenderDocument.tender_id == uuid.UUID(body["tender_id"])))).scalar_one()
        assert (await db.get(ParsedArtifact, doc.file_sha256)).reader_version == ingestion.reader_version()


@pytest.mark.asyncio
async def test_a_gujarati_notice_waits_for_consent_then_reads_in_gujarati(shop, monkeypatch):
    ai = AI(GUJARATI_AI).install(monkeypatch)
    body = await upload(shop, docx(GUJARATI_NIT))
    tid = body["tender_id"]
    t = await look(shop, tid)
    assert t["status"] == "needs_language" and t["documents"][0]["status"] == "waiting"
    assert t["language"]["ask"]["kind"] == "add" and t["language"]["ask"]["detected"]["name"] == "Gujarati" and t["language"]["ask"]["credits"] == 3
    assert ai.prompts == [] and await wallet(shop) == 185  # no AI work before the answer

    r = await answer(shop, tid, "add")
    assert r.status_code == 200 and r.json()["credits_charged"] == 3
    t = await look(shop, tid)
    assert t["status"] == "ready" and t["language"]["read_as"]["code"] == "gu" and t["language"]["ask"] is None
    assert t["emd_inr"] == 16_000 and t["estimated_value_inr"] == 800_000 and t["closing_at"].startswith("2027-02-15")
    assert t["costs"]["eligibility"] == 30 and t["costs"]["bid_file"] == 72
    assert await wallet(shop) == 182
    listed = next(x for x in (await shop.get("/api/tenders")).json() if x["id"] == tid)
    assert listed["costs"] == t["costs"]  # the lists show the price that is charged
    assert all("THIS DOCUMENT IS WRITTEN IN GUJARATI" in p for p in ai.prompts)
    async with db_session() as db:
        chunk = (await db.execute(select(KnowledgeChunk.id).where(
            KnowledgeChunk.tender_id == uuid.UUID(tid), KnowledgeChunk.search_vector.op("@@")(func.to_tsquery("simple", "'earnest'"))))).first()
    assert chunk is not None  # an English question finds the Gujarati page


@pytest.mark.asyncio
async def test_declining_gives_the_standard_read_and_it_can_be_changed_later(shop, monkeypatch):
    ai = AI(GUJARATI_AI).install(monkeypatch)
    tid = (await upload(shop, docx(GUJARATI_NIT)))["tender_id"]
    assert (await answer(shop, tid, "decline")).json()["credits_charged"] == 0
    t = await look(shop, tid)
    assert t["status"] == "ready" and t["language"]["declined"] and t["costs"]["bid_file"] == 60
    assert not any("THIS DOCUMENT IS WRITTEN IN" in p for p in ai.prompts)
    assert (await answer(shop, tid, "add", "gu")).json()["credits_charged"] == 3
    t = await look(shop, tid)
    assert t["status"] == "ready" and t["language"]["support"] and not t["language"]["reread"] and t["emd_inr"] == 16_000
    async with db_session() as db:
        n = (await db.execute(select(func.count(TenderRequirement.id)).where(TenderRequirement.tender_id == uuid.UUID(tid)))).scalar_one()
    assert n == 1  # the second read replaced the first


@pytest.mark.asyncio
async def test_choosing_the_right_language_asks_nothing(shop, monkeypatch):
    AI(GUJARATI_AI).install(monkeypatch)
    body = await upload(shop, docx(GUJARATI_NIT), "gu")
    t = await look(shop, body["tender_id"])
    assert body["credits_charged"] == 18 and t["status"] == "ready" and t["language"]["ask"] is None
    assert await wallet(shop) == 182


@pytest.mark.asyncio
async def test_the_wrong_language_asks_to_switch_without_a_second_charge(shop, monkeypatch):
    AI({"title": "Road repair"}).install(monkeypatch)
    tid = (await upload(shop, docx(MARATHI_NIT), "hi"))["tender_id"]
    ask = (await look(shop, tid))["language"]["ask"]
    assert (ask["kind"], ask["detected"]["code"], ask["chosen"]["code"], ask["credits"]) == ("switch", "mr", "hi", 0)
    assert (await answer(shop, tid, "switch")).json()["credits_charged"] == 0
    t = await look(shop, tid)
    assert t["status"] == "ready" and t["language"]["read_as"]["code"] == "mr" and t["emd_inr"] == 25_000
    assert await wallet(shop) == 182


@pytest.mark.asyncio
async def test_keeping_the_chosen_language_is_respected(shop, monkeypatch):
    AI({"title": "Road repair"}).install(monkeypatch)
    tid = (await upload(shop, docx(MARATHI_NIT), "hi"))["tender_id"]
    await answer(shop, tid, "decline")
    t = await look(shop, tid)
    assert t["status"] == "ready" and t["language"]["read_as"]["code"] == "hi"


@pytest.mark.asyncio
async def test_a_file_that_is_english_after_all_gives_the_extra_back(shop, monkeypatch):
    AI().install(monkeypatch)
    body = await upload(shop, pdf([NIT_TEXT * 2]), "hi", name="nit.pdf")
    t = await look(shop, body["tender_id"])
    assert t["status"] == "ready" and t["language"]["given_back"] == 3 and not t["language"]["support"]
    assert await wallet(shop) == 185 and t["costs"]["eligibility"] == 25


@pytest.mark.asyncio
async def test_a_failed_read_returns_both_charges(shop, monkeypatch):
    AI(GUJARATI_AI).install(monkeypatch)

    async def down(self, *a, **kw):
        raise LLMUnavailableError(LLMTier.FAST_TEXT, "down")
    monkeypatch.setattr("app.services.llm_router.LLMRouter.complete", down)
    monkeypatch.setattr(jobs, "retry_delay", lambda *a: 0)
    tid = (await upload(shop, docx(GUJARATI_NIT), "gu"))["tender_id"]
    assert (await look(shop, tid))["status"] == "error" and await wallet(shop) == 200
    AI(GUJARATI_AI).install(monkeypatch)
    r = await shop.post(f"/api/tenders/{tid}/process")
    await jobs.drain(uuid.UUID(tid))
    t = await look(shop, tid)
    assert r.status_code == 200 and t["status"] == "ready" and t["costs"]["bid_file"] == 72 and await wallet(shop) == 182


@pytest.mark.asyncio
async def test_a_notice_that_makes_no_sense_without_the_language_can_be_read_with_it(shop, monkeypatch):
    AI(GUJARATI_AI).install(monkeypatch)
    tid = (await upload(shop, docx("આ ગામની શાળાના બાળકો રોજ સવારે મેદાનમાં રમે છે અને પછી ઘરે જાય છે. " * 12), name="file.docx"))["tender_id"]
    before = await wallet(shop)
    await answer(shop, tid, "decline")
    t = await look(shop, tid)
    assert t["status"] == "invalid_document" and t["language"]["declined"] and t["language"]["detected"]["code"] == "gu"
    assert await wallet(shop) == before + 15  # nothing useful was read
    r = await shop.post(f"/api/tenders/{tid}/process?language=gu")
    assert r.status_code == 200 and await wallet(shop) == before - 3
    await jobs.drain(uuid.UUID(tid))
    assert (await look(shop, tid))["language"]["support"]
    ready = (await upload(shop, docx(GUJARATI_NIT), "gu"))["tender_id"]
    assert (await shop.post(f"/api/tenders/{ready}/process?language=hi")).status_code == 409


@pytest.mark.asyncio
async def test_a_later_language_read_that_fails_keeps_the_old_one(shop, monkeypatch):
    AI(GUJARATI_AI).install(monkeypatch)
    tid = (await upload(shop, docx(GUJARATI_NIT)))["tender_id"]
    await answer(shop, tid, "decline")

    async def down(self, *a, **kw):
        raise LLMUnavailableError(LLMTier.FAST_TEXT, "down")
    monkeypatch.setattr("app.services.llm_router.LLMRouter.complete", down)
    monkeypatch.setattr(jobs, "retry_delay", lambda *a: 0)
    await answer(shop, tid, "add", "gu")
    t = await look(shop, tid)
    assert t["status"] == "ready" and t["title"] == "Road repair work" and t["documents"][0]["status"] == "done"
    assert t["language"]["given_back"] == 3 and await wallet(shop) == 185 and t["stage_billing"]["read"]["paid"]


@pytest.mark.asyncio
async def test_no_credits_no_language(shop, monkeypatch):
    AI(GUJARATI_AI).install(monkeypatch)
    tid = (await upload(shop, docx(GUJARATI_NIT)))["tender_id"]
    async with db_session() as db:
        (await db.get(Tenant, shop.tenant)).credit_balance = 2
    r = await answer(shop, tid, "add")
    assert r.status_code == 402 and r.json()["detail"]["code"] == "insufficient_credits"
    assert (await look(shop, tid))["language"]["ask"] is not None  # still asked


@pytest.mark.asyncio
@pytest.mark.parametrize("balance", [16, 10])
async def test_a_short_balance_is_told_the_price_of_read_and_language_together(shop, balance):
    async with db_session() as db:
        (await db.get(Tenant, shop.tenant)).credit_balance = balance
    r = await shop.post("/api/tenders/upload", files={"files": ("nit.docx", docx(GUJARATI_NIT))}, data={"language": "gu"})
    assert r.status_code == 402 and (r.json()["detail"]["required"], r.json()["detail"]["available"]) == (18, balance)
    assert await wallet(shop) == balance


@pytest.mark.asyncio
async def test_a_viewer_may_read_results_in_another_language():
    from app.core.security import _enforce_role
    _enforce_role("viewer", "POST", f"/api/tenders/{uuid.uuid4()}/localized")
    for path in ("language", "process", "localized/x"):
        with pytest.raises(HTTPException):
            _enforce_role("viewer", "POST", f"/api/tenders/{uuid.uuid4()}/{path}")


@pytest.mark.asyncio
async def test_only_known_languages_and_the_owner(shop, monkeypatch):
    AI(GUJARATI_AI).install(monkeypatch)
    r = await shop.post("/api/tenders/upload", files={"files": ("n.docx", docx(GUJARATI_NIT))}, data={"language": "fr"})
    assert r.status_code == 422 and await wallet(shop) == 200
    assert (await answer(shop, str(uuid.uuid4()), "add", "gu")).status_code == 404


@pytest.mark.asyncio
async def test_the_paid_stages_charge_the_extra_and_refund_it(shop):
    tid = uuid.uuid4()
    async with db_session() as db:
        db.add(Tender(id=tid, tenant_id=shop.tenant, title="x", status="ready"))
        await db.flush()
        for stage, cost in (("read", 15), ("language", 3), ("eligibility", 30), ("bid_file", 72)):
            assert (await credits.charge(db, shop.tenant, uuid.uuid4(), stage, tid, use_daily_pass=False)).cost == cost
        assert (await credits.charge(db, shop.tenant, uuid.uuid4(), "language", tid)).idempotent
        assert (await credits.unlocked_stages(db, shop.tenant, [tid]))[tid] == ["read", "eligibility", "bid_file"]
        assert await credits.refund(db, shop.tenant, tid, "eligibility", "x") == 30
        assert await credits.refund(db, shop.tenant, tid, "read", "x") == 18
    assert await wallet(shop) == 200 - 72


@pytest.mark.asyncio
async def test_language_packs_are_sold_but_not_added_to_the_public_list(shop):
    public = (await shop.get("/api/plans")).json()
    everything = (await shop.get("/api/plans?languages=true")).json()
    packs = {p["tier_id"]: p for p in everything if p["language_pack"]}
    assert not any(p["language_pack"] for p in public) and set(packs) == {"language_single", "language_growth", "language_pro"}
    assert (packs["language_single"]["price_inr"], packs["language_single"]["credits"]) == (239, 120)
    assert (packs["language_growth"]["price_inr"], packs["language_growth"]["credits"]) == (599, 600)
    assert (packs["language_pro"]["price_inr"], packs["language_pro"]["credits"]) == (1199, 1800)
    from app.api.plans import _resolve_plan_pack
    async with db_session() as db:
        assert (await _resolve_plan_pack(db, "language_growth"))["credits"] == 600


@pytest.mark.asyncio
async def test_ordinary_reads_go_before_language_reads(shop):
    first, second = uuid.uuid4(), uuid.uuid4()
    kind = f"order_{first.hex[:6]}"
    ran = []

    async def run(payload, ctx):
        ran.append(payload.get("language", False))
    jobs.register(kind, run)
    async with db_session() as db:
        await jobs.enqueue(db, kind, {"language": True}, dedupe_key=str(first))
        await jobs.enqueue(db, kind, {}, dedupe_key=str(second))
    while await jobs.run_one("t", kinds=(kind,)):
        pass
    assert ran == [False, True]


@pytest.mark.asyncio
async def test_a_job_that_yields_keeps_its_attempts(shop):
    kind, calls = f"yield_{uuid.uuid4().hex[:6]}", []

    async def run(payload, ctx):
        calls.append(ctx.attempt)
        if len(calls) < 3:
            raise jobs.JobYield()
    jobs.register(kind, run)
    async with db_session() as db:
        job = await jobs.enqueue(db, kind, {}, dedupe_key="y")
    while await jobs.run_one("t", kinds=(kind,)):
        pass
    async with db_session() as db:
        assert (await db.get(Job, job)).status == "done"
    assert calls == [1, 1, 1]


@pytest.mark.asyncio
async def test_a_scan_in_a_chosen_language_is_read_on_this_server(shop, monkeypatch):
    ai = AI(GUJARATI_AI).install(monkeypatch)
    read = []

    async def page(png, language):
        read.append(language)
        return page_reader.ReadPage(GUJARATI_NIT, ["16,000"])
    monkeypatch.setattr(page_reader, "can_read", lambda language: True)
    monkeypatch.setattr(page_reader, "read_page", page)
    monkeypatch.setattr(page_reader, "script_of", lambda png: "Gujarati")
    monkeypatch.setattr(language_pages.sarvam, "available", lambda: False)
    async def nobody_waits():
        return None
    monkeypatch.setattr(ingestion, "let_others_first", nobody_waits)
    tid = (await upload(shop, pdf(["", ""], pictures={1, 2}), "gu", name="scan.pdf"))["tender_id"]
    t = await look(shop, tid)
    assert t["status"] == "ready" and read == ["gu", "gu"] and ai.ocr_calls == 0
    assert "unclear" in t["summary"]["fact_notes"]["emd"] and t["summary"]["read_coverage"]["pages_scanned"] == 2


@pytest.mark.asyncio
async def test_a_scan_of_another_script_asks_before_it_is_read(shop, monkeypatch):
    ai = AI(GUJARATI_AI).install(monkeypatch)
    monkeypatch.setattr(page_reader, "script_of", lambda png: "Tamil")
    tid = (await upload(shop, pdf(["", ""], pictures={1, 2}), "gu", name="scan.pdf"))["tender_id"]
    t = await look(shop, tid)
    assert t["status"] == "needs_language" and t["language"]["ask"]["detected"]["code"] == "ta" and ai.ocr_calls == 0


@pytest.mark.asyncio
async def test_answers_change_only_what_they_say():
    assert tender_language.next_step({}, "en") == tender_language.next_step({}, None) == ("standard", None)
    assert tender_language.next_step({}, "gu") == ("ask", "gu")
    assert tender_language.next_step({"declined": True}, "gu") == ("standard", None)
    assert tender_language.next_step({"support": True, "read_as": "hi"}, "mr") == ("ask", "mr")
    assert tender_language.next_step({"support": True, "read_as": "hi", "sure": True}, "mr") == ("read", "hi")
    assert tender_language.next_step({"support": True, "read_as": "hi"}, "en") == ("english", None)


# ── Several files, and reads that go wrong ───────────────────────────

async def upload_two(shop, files, language=None):
    r = await shop.post("/api/tenders/upload", files=[("files", f) for f in files], data={"language": language} if language else {})
    assert r.status_code == 202, r.text
    await jobs.drain(uuid.UUID(r.json()["tender_id"]))
    return r.json()["tender_id"]


async def attach(shop, tid, name, content):
    r = await shop.post(f"/api/tenders/{tid}/documents", files={"files": (name, content)})
    assert r.status_code in (200, 202), r.text
    await jobs.drain(uuid.UUID(tid))


def ai_goes_down(monkeypatch):
    async def down(self, *a, **kw):
        raise LLMUnavailableError(LLMTier.FAST_TEXT, "down")
    monkeypatch.setattr("app.services.llm_router.LLMRouter.complete", down)
    monkeypatch.setattr(jobs, "retry_delay", lambda *a: 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("english_first", [True, False])
async def test_an_english_file_beside_the_notice_does_not_end_language_support(shop, monkeypatch, english_first):
    AI(GUJARATI_AI).install(monkeypatch)
    files = [("nit.docx", docx(GUJARATI_NIT)), ("tender.pdf", pdf([NIT_TEXT * 2]))]
    tid = await upload_two(shop, files[::-1] if english_first else files, "gu")
    t = await look(shop, tid)
    assert t["status"] == "ready" and t["language"]["support"] and t["language"]["ask"] is None
    assert t["costs"]["bid_file"] == 72 and await wallet(shop) == 182
    await attach(shop, tid, "tender.pdf", pdf([NIT_TEXT * 3]))  # nor does one added later bring the price down
    assert (await look(shop, tid))["costs"]["bid_file"] == 72 and await wallet(shop) == 182


@pytest.mark.asyncio
async def test_two_english_files_give_the_extra_back_once(shop, monkeypatch):
    AI().install(monkeypatch)
    tid = await upload_two(shop, [("nit.pdf", pdf([NIT_TEXT * 2])), ("tender.pdf", pdf([NIT_TEXT * 3]))], "hi")
    t = await look(shop, tid)
    assert t["language"]["given_back"] == 3 and not t["language"]["support"] and await wallet(shop) == 185


@pytest.mark.asyncio
async def test_a_language_file_that_fails_beside_a_good_notice_gives_the_extra_back(shop, monkeypatch):
    AI().install(monkeypatch)
    tid = (await upload(shop, pdf([NIT_TEXT]), name="nit.pdf"))["tender_id"]
    await attach(shop, tid, "tender.docx", docx(GUJARATI_NIT))
    ai_goes_down(monkeypatch)
    assert (await answer(shop, tid, "add")).json()["credits_charged"] == 3
    t = await look(shop, tid)
    assert t["status"] == "ready" and not t["language"]["support"] and t["costs"]["bid_file"] == 60
    assert await wallet(shop) == 185 and t["stage_billing"]["read"]["paid"]


@pytest.mark.asyncio
async def test_a_switch_that_fails_keeps_the_language_it_had(shop, monkeypatch):
    AI(GUJARATI_AI).install(monkeypatch)
    tid = (await upload(shop, docx(GUJARATI_NIT), "gu"))["tender_id"]
    ai_goes_down(monkeypatch)
    assert (await answer(shop, tid, "switch", "mr")).status_code == 200
    t = await look(shop, tid)
    assert t["status"] == "ready" and t["language"]["support"] and t["language"]["read_as"]["code"] == "gu"
    assert await wallet(shop) == 182 and t["costs"]["bid_file"] == 72


@pytest.mark.asyncio
async def test_no_paid_stage_before_the_language_is_settled(shop, monkeypatch):
    AI(GUJARATI_AI).install(monkeypatch)
    tid = (await upload(shop, docx(GUJARATI_NIT)))["tender_id"]
    r = await shop.post(f"/api/compliance/{tid}/check")
    assert r.status_code == 409 and await wallet(shop) == 185


@pytest.mark.asyncio
async def test_an_answer_while_the_file_is_still_being_parked_is_refused(shop, monkeypatch):
    AI(GUJARATI_AI).install(monkeypatch)
    tid = (await upload(shop, docx(GUJARATI_NIT)))["tender_id"]
    async with db_session() as db:
        job = (await db.execute(select(Job).where(Job.payload["tender_id"].astext == tid))).scalar_one()
        job.status = "running"
    assert (await answer(shop, tid, "add", drain=False)).status_code == 409 and await wallet(shop) == 185
    async with db_session() as db:
        (await db.get(Job, job.id)).status = "done"
    assert (await answer(shop, tid, "add")).status_code == 200


@pytest.mark.asyncio
async def test_an_answer_given_while_another_file_is_looked_at_counts_for_that_file_too(shop, monkeypatch):
    AI(GUJARATI_AI).install(monkeypatch)
    from app.services import language_pages
    tid = str(uuid.uuid4())
    real = language_pages.sample

    def sample(pages, content, is_pdf):
        if "બીજી ફાઇલ" in pages[0].text:  # the user answers now, about the first file
            import asyncio
            asyncio.run_coroutine_threadsafe(answers(), loop).result(20)
        return real(pages, content, is_pdf)

    async def answers():
        async with db_session() as db:
            t = (await db.execute(select(Tender).where(Tender.tenant_id == shop.tenant))).scalar_one()
            await credits.charge(db, shop.tenant, None, "language", t.id)
            t.language_jsonb = {**t.language_jsonb, "ask": None, "support": True, "read_as": "gu"}
    import asyncio
    loop = asyncio.get_running_loop()
    monkeypatch.setattr(language_pages, "sample", sample)
    tid = await upload_two(shop, [("nit.docx", docx(GUJARATI_NIT)), ("tender.docx", docx("બીજી ફાઇલ\n" + GUJARATI_NIT))])
    docs = {d["filename"]: d["status"] for d in (await look(shop, tid))["documents"]}
    assert docs["tender.docx"] == "done"


@pytest.mark.asyncio
async def test_a_language_read_nobody_marked_gives_way_once_and_then_finishes(shop):
    kind, runs = jobs.KIND_INGEST_DOCUMENT, []
    keep = jobs._handlers[kind]
    tid = str(uuid.uuid4())

    async def run(payload, ctx):
        runs.append(payload["n"])
        await jobs.let_others_first()
    jobs.register(kind, run)
    try:
        async with db_session() as db:
            for n in range(2):
                await jobs.enqueue(db, kind, {"tender_id": tid, "n": n}, dedupe_key=f"{tid}{n}")
        assert await jobs.drain(uuid.UUID(tid), max_jobs=30) <= 4 and set(runs) == {0, 1}
        async with db_session() as db:
            done = (await db.execute(select(Job.status).where(Job.payload["tender_id"].astext == tid))).scalars().all()
        assert done == ["done", "done"]
    finally:
        jobs._handlers[kind] = keep
