"""Results in the reader's language: each sentence once per company, never with a changed figure, never before it is paid for."""
import json
import re
import uuid

import pytest
from sqlalchemy import func, select

from app.core.database import db_session
from app.models import Tender, TenderRequirement, TextTranslation
from app.services import ask, translate
from app.services.llm_router import LLMResponse, LLMTier, LLMUnavailableError
from tests.test_language_flow import AI, GUJARATI_AI, GUJARATI_NIT, NIT_TEXT, _cheap_vectors, answer, docx, pdf, shop, upload  # noqa: F401


class Words:
    """An AI that answers a translation prompt by putting `prefix` before each text."""

    def __init__(self, monkeypatch, prefix="अनुवाद: ", change=lambda t: t):
        self.calls, self.prefix, self.change, self.error = [], prefix, change, None
        monkeypatch.setattr(translate, "get_llm_router", lambda: self)

    async def complete(self, tier=None, messages=None, **kw):
        texts = json.loads(messages[-1]["content"].split("\n\n", 1)[1])
        self.calls.append(texts)
        if self.error:
            raise self.error
        return type("R", (), {"content": json.dumps({"texts": {k: self.prefix + self.change(v) for k, v in texts.items()}})})()


@pytest.mark.parametrize("source, said, ok", [
    ("Pay Rs. 16,000 by 15/02/2027.", "15/02/2027 સુધીમાં રૂ. 16,000 ભરો.", True),
    ("Pay Rs. 16,000 by 15/02/2027.", "૧૫/૦૨/૨૦૨૭ સુધીમાં રૂ. ૧૬,૦૦૦ ભરો.", True),
    ("Pay Rs. 16,000 by 15/02/2027.", "15/02/2027 સુધીમાં રૂ. 61,000 ભરો.", False),
    ("Pay Rs. 16,000.", "રૂ. 16,000 ભરો, 3 દિવસમાં.", False),
    ("The bidder must attach a registration certificate.", "The bidder must attach a registration certificate.", False),
    ("Pay Rs. 16,000 [1] now [2].", "રૂ. 16,000 [1] હમણાં ભરો [2].", True),
    ("Pay Rs. 16,000 [1] now [2].", "રૂ. 16,000 (1) હમણાં ભરો [2].", False),
    ("A turnover of ₹5 lakh is needed.", "₹5 લાખનું ટર્નઓવર જરૂરી છે.", True),
    ("A turnover of ₹5 L is needed.", "₹5 લાખ ટર્નઓવર જરૂરી છે.", True),
    ("A turnover of ₹5 lakh is needed.", "₹5 કરોડ ટર્નઓવર જરૂરી છે.", False),
    ("A penalty of 10% applies.", "10 ટકા દંડ લાગે છે.", True),
    ("Check it yourself.", "自行 તપાસો.", False),  # a real answer of a live model
    ("Check it yourself.", "स्वयं તપાસો.", False),
    ("Read “Annexure A” – ½ page, café.", "“Annexure A” વાંચો – ½ પાનું, café.", True),
    ("The work must be finished in twelve months, or a penalty is charged for each week of delay.", "કામ.", False),
])
def test_only_a_faithful_translation_is_used(source, said, ok):
    assert translate.faithful(source, said, "gu") is ok


@pytest.mark.asyncio
async def test_overview_is_translated_once_and_kept(shop, monkeypatch):
    AI().install(monkeypatch)
    tid = (await upload(shop, pdf([NIT_TEXT]), name="nit.pdf"))["tender_id"]
    async with db_session() as db:
        t = await db.get(Tender, uuid.UUID(tid))
        t.summary_jsonb = {**t.summary_jsonb, "detailed_scope": "Repair of 12 km road.", "red_flags": [{"text": "Penalty of 10% for delay.", "page": 3}, "Only 7 days left."]}
    ai = Words(monkeypatch, change=lambda t: t.replace("7", "9"))  # the third sentence comes back with a wrong figure
    r = (await shop.post(f"/api/tenders/{tid}/localized", json={"language": "mr"})).json()
    assert r["texts"]["Repair of 12 km road."] == "अनुवाद: Repair of 12 km road." and "Penalty of 10% for delay." in r["texts"]
    assert "Only 7 days left." not in r["texts"] and r["left"] == 0
    async with db_session() as db:
        assert (await db.execute(select(func.count()).select_from(TextTranslation).where(TextTranslation.tenant_id == shop.tenant))).scalar_one() == len(r["texts"])
    ai.calls.clear()
    await shop.post(f"/api/tenders/{tid}/localized", json={"language": "mr"})
    assert [list(c.values()) for c in ai.calls] == [["Only 7 days left."]]  # only what was not usable is asked again
    ai.error = LLMUnavailableError("no key")
    kept = await shop.post(f"/api/tenders/{tid}/localized", json={"language": "mr"})
    assert kept.status_code == 200 and kept.json()["texts"] == r["texts"] and kept.json()["left"] == 1
    assert (await shop.post(f"/api/tenders/{tid}/localized", json={"language": "ta"})).status_code == 503
    assert (await shop.post(f"/api/tenders/{tid}/localized", json={"language": "xx"})).status_code == 422
    assert (await shop.post(f"/api/tenders/{uuid.uuid4()}/localized", json={"language": "mr"})).status_code == 404


@pytest.mark.asyncio
async def test_a_long_tender_is_translated_in_portions(shop, monkeypatch):
    AI().install(monkeypatch)
    tid = (await upload(shop, pdf([NIT_TEXT]), name="nit.pdf"))["tender_id"]
    async with db_session() as db:
        t = await db.get(Tender, uuid.UUID(tid))
        t.summary_jsonb = {**t.summary_jsonb, "red_flags": [f"Risk {i}: " + "read this clause with care. " * 30 for i in range(12)]}
    ai = Words(monkeypatch)
    first = (await shop.post(f"/api/tenders/{tid}/localized", json={"language": "hi"})).json()
    assert first["left"] > 0 and sum(len(v) for c in ai.calls for v in c.values()) <= translate.MAX_NEW
    second = (await shop.post(f"/api/tenders/{tid}/localized", json={"language": "hi"})).json()
    assert second["left"] < first["left"] and len(second["texts"]) > len(first["texts"])


@pytest.mark.asyncio
async def test_eligibility_is_translated_only_after_it_is_paid(shop, monkeypatch):
    AI().install(monkeypatch)
    tid = (await upload(shop, pdf([NIT_TEXT]), name="nit.pdf"))["tender_id"]
    async with db_session() as db:
        if not (await db.execute(select(func.count()).select_from(TenderRequirement).where(TenderRequirement.tender_id == uuid.UUID(tid)))).scalar_one():
            db.add(TenderRequirement(tender_id=uuid.UUID(tid), tenant_id=shop.tenant, category="financial", title="Average annual turnover", is_mandatory=True))
    ai = Words(monkeypatch)
    locked = await shop.post(f"/api/tenders/{tid}/localized", json={"language": "gu", "part": "eligibility"})
    assert locked.status_code == 402 and ai.calls == []
    assert (await shop.post(f"/api/compliance/{tid}/check?without_papers=true")).status_code == 200
    ai.prefix = "અનુવાદ: "
    r = await shop.post(f"/api/tenders/{tid}/localized", json={"language": "gu", "part": "eligibility"})
    m = (await shop.get(f"/api/compliance/{tid}")).json()
    assert r.status_code == 200 and m["decision"]["reasons"][0]["text"] in r.json()["texts"]


@pytest.mark.asyncio
async def test_an_answer_in_marathi_is_checked_in_english_first(shop, monkeypatch):
    AI(GUJARATI_AI).install(monkeypatch)
    tid = (await upload(shop, docx(GUJARATI_NIT)))["tender_id"]
    await answer(shop, tid, "add")
    prompts = []

    class Router:
        async def stream(self, messages, **kw):
            text = "\n".join(m["content"] for m in messages)
            prompts.append(text)
            n = next(m[0] for m in re.findall(r'<source id="(\d+)"[^>]*>(.*?)</source>', text, re.S) if "૧૬,૦૦૦" in m[1])
            yield f"The earnest money deposit is Rs. 16,000 [{n}]."
            yield LLMResponse("", "x", LLMTier.FAST_TEXT, 1, 1, 1, 0.0)

        async def complete(self, *a, **kw):
            raise RuntimeError("no second reader here")

        def tokens_per_request(self):
            return None

    monkeypatch.setattr(ask, "get_llm_router", lambda: Router())
    Words(monkeypatch, prefix="उत्तर: ")
    events = []

    async def on_event(kind, data):
        events.append((kind, data))
    async with db_session() as db:
        t = await db.get(Tender, uuid.UUID(tid))
        got = await ask.answer_question(db, question="What is the EMD?", language="mr", tender=t, history=[], on_event=on_event)
    assert got.answered and got.text == "उत्तर: The earnest money deposit is Rs. 16,000 [1]."
    assert "૧૬,૦૦૦" in got.citations[0]["snippet"]  # the tender's own words behind it
    assert "Write in plain English" in prompts[0]
    assert ("status", {"stage": "translating"}) in events and not any(k == "delta" for k, _ in events)


@pytest.mark.parametrize("language, source, translated, good", [
    ("hi", "EMD is Rs. 5 lakh and the work value is Rs. 2 crore.", "EMD 5 करोड़ रुपये है और कार्य का मूल्य 2 लाख रुपये है।", False),
    ("hi", "EMD is Rs. 5 lakh and the work value is Rs. 2 crore.", "कार्य का मूल्य 2 करोड़ रुपये है और EMD 5 लाख रुपये है।", True),
    ("hi", "The bid must stay valid for 90 days.", "निविदा 90 महीने तक वैध रहनी चाहिए।", False),
    ("hi", "The fee is Rs. 50 thousand.", "शुल्क 50 रुपये है।", False),
    ("hi", "Closes at 3:00 PM on 15 Jan 2027.", "15 जनवरी 2027 को सुबह 3:00 बजे बंद।", False),
    ("hi", "Closes at 3:00 PM on 15 Jan 2027.", "15 जनवरी 2027 को दोपहर 3:00 बजे बंद।", True),
    ("hi", "Closes on 15 Jan 2027.", "15 जून 2027 को बंद।", False),
    ("hi", "You are not eligible for this tender.", "आप इस निविदा के लिए पात्र हैं।", False),
    ("hi", "You are not eligible for this tender.", "आप इस निविदा के लिए पात्र नहीं हैं।", True),
    ("mr", "You are not eligible for this tender.", "तुम्ही या निविदेसाठी पात्र नाही.", True),
    ("gu", "You are not eligible for this tender.", "તમે આ ટેન્ડર માટે પાત્ર નથી.", True),
    ("kn", "Work must follow the tender specifications.", "ಕೆಲಸವು ಟೆಂಡರ್ ವಿಶೇಷಣಗಳಂತೆ ಇರಬೇಕು.", True),
    ("gu", "The road must be durable.", "રસ્તો ટકાઉ હોવો જોઈએ.", True),
    ("hi", "EMD is needed [1, 2].", "EMD चाहिए [1,2].", True),
    ("mr", "You need 80% of the value.", "मूल्याच्या 80 टक्के आवश्यक आहे.", True),
])
def test_a_translation_keeps_each_figure_with_its_unit_its_month_and_its_not(language, source, translated, good):
    assert translate.faithful(source, translated, language) is good
