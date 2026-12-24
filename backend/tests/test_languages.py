"""Finding a file's language, old Hindi fonts, and checking what the AI read against pages in Indian languages."""
import pytest

from app.services import language_read, legacy_fonts, page_reader, sarvam
from app.services.citations import VERIFIED, verify
from app.services.ingestion import TenderFacts, reader_version
from app.services.languages import LANGUAGES, fold_digits, scrambled, written_in
from app.services.money_parse import fold_digits as money_digits
from app.services.search_text import tokens
from app.services.tender_glossary import english_view

HINDI = "लोक निर्माण विभाग द्वारा सड़क निर्माण कार्य हेतु निविदा आमंत्रित की जाती है। निविदाकार को आवश्यक प्रपत्र जमा करने होंगे और धरोहर राशि देनी होगी। " * 3
MARATHI = "सार्वजनिक बांधकाम विभाग यांचे वतीने रस्ता दुरुस्ती कामाचे निविदा मागविण्यात येत आहे. ठेकेदाराने बयाणा रक्कम भरणे आवश्यक आहे आणि मुदत राहील. " * 3
GUJARATI = "ભાવનગર મહાનગરપાલિકા દ્વારા રસ્તા રીપેરીંગ કામ માટે ટેન્ડર મંગાવવામાં આવે છે. ઇજારદારે ટેન્ડર ફી અને ડિપોઝીટ ભરવાની રહેશે. " * 3
ENGLISH = "The Executive Engineer invites tenders for construction of a road. The bidder shall submit the bid before the date and pay the earnest money. " * 4


@pytest.mark.parametrize("text,code", [(HINDI, "hi"), (MARATHI, "mr"), (GUJARATI, "gu"), (ENGLISH, "en"), ("कार्य", None)])
def test_the_language_of_a_file_is_found(text, code):
    assert written_in([text]).code == code


def test_a_bilingual_or_letterhead_file_stays_english():
    assert written_in([HINDI[:120] + ENGLISH]).code == "en"
    assert written_in([HINDI + ENGLISH]).code == "en"  # printed in both languages side by side: its English says everything


def test_every_language_has_a_glossary_and_digits():
    for code, lang in LANGUAGES.items():
        five = chr(lang.base + 0x66 + 5)
        assert fold_digits(five * 2) == money_digits(five * 2) == "55"
        view = english_view("x", code)
        assert view.text == "x"


def test_old_hindi_font_becomes_real_hindi():
    assert legacy_fonts.to_unicode("fufonk") == "निविदा"
    assert legacy_fonts.to_unicode("dk;Z") == "कार्य"
    assert not legacy_fonts.is_legacy(ENGLISH)


def test_letters_in_the_wrong_order_are_noticed():
    assert not scrambled(HINDI) and not scrambled(GUJARATI)
    assert scrambled(" ".join("ि" + w for w in HINDI.split()))


def test_a_view_gives_the_pages_own_words_back():
    page = "ટેન્ડર ફી રકમ : રૂ. ૯૦૦/- જમા કરવી"
    view = english_view(page, "gu")
    assert "900" in view.text and len(view.text) != len(page)
    assert view.source("900") == "૯૦૦"


def test_the_standard_reader_version_did_not_change():
    """Every saved read of an English tender stays valid. Change this only when the prompts for ordinary tenders change."""
    assert reader_version() == "r2-cd543d03beff9b7e"
    assert language_read.reader_version(reader_version(), "gu") != language_read.reader_version(reader_version(), "hi")
    assert len(language_read.reader_version(reader_version(), "gu")) <= 32


def settled(language, page, **ai) -> TenderFacts:
    facts = TenderFacts(title="Road", **ai)
    language_read.settle(facts, [page], language)
    return facts


NOTICES = {
    "mr": ("अंदाजपत्रकीय रक्कम रु. १२,५०,०००/-\nबयाणा रक्कम : रु. २५,०००/-\nकोऱ्या निविदेची किंमत : रु. १,०००/-\n"
           "निविदा सादर करण्याची अंतिम तारीख : १५/०१/२०२७ दुपारी ३.०० वाजेपर्यंत", 1_250_000, 25_000, 1_000, "2027-01-15T15:00:00"),
    "hi": ("अनुमानित लागत रू. 12.50 लाख\nरू. 25,000/- की धरोहर राशि बैंक ड्राफ्ट द्वारा देनी होगी।\nनिविदा प्रपत्र शुल्क रू. 500/-\n"
           "निविदा जमा करने की अंतिम तिथि 12.01.2027 को अपराह्न 3:00 बजे तक", 1_250_000, 25_000, 500, "2027-01-12T15:00:00"),
    "ta": ("மதிப்பீட்டுத் தொகை ரூ. 12.50 இலட்சம்\nமுன்வைப்புத் தொகை ரூ. 25,000/-\n"
           "ஒப்பந்தப்புள்ளி சமர்ப்பிக்க கடைசி நாள் 15.01.2027 பிற்பகல் 3.00 மணி வரை", 1_250_000, 25_000, None, "2027-01-15T15:00:00"),
}


@pytest.mark.parametrize("language", NOTICES)
def test_rules_find_amounts_and_the_deadline(language):
    page, value, emd, fee, closing = NOTICES[language]
    f = settled(language, page)
    assert (f.estimated_value_inr, f.emd_inr, f.tender_fee_inr, f.closing_at) == (value, emd, fee, closing)
    assert verify(f.citations["emd"]["source_snippet"], 1, [page]).status == VERIFIED  # quoted in the notice's own words


def test_an_amount_the_notice_does_not_state_is_dropped():
    f = settled("mr", NOTICES["mr"][0], estimated_value_inr=99_00_000, emd_inr=25_000)
    assert f.estimated_value_inr == 1_250_000 and f.emd_inr == 25_000


def test_two_different_amounts_leave_the_fact_open_with_a_note():
    f = settled("gu", "અર્નેસ્ટ મનીની રકમ : રૂ. ૧૫,૦૦૦/-\n\nઅર્નેસ્ટ મનીની રકમ : રૂ. ૨૫,૦૦૦/-")
    assert f.emd_inr is None and "₹15,000" in f.fact_notes["emd"] and "₹25,000" in f.fact_notes["emd"]


def test_a_deadline_beside_another_last_date_is_flagged():
    f = settled("hi", NOTICES["hi"][0] + "\n\nनिविदा विक्रय 05.01.2027", closing_at="2027-01-05T00:00:00")
    assert "12 Jan 2027" in f.fact_notes["closing_at"]


def test_a_list_number_after_a_time_is_not_part_of_it():
    f = settled("hi", "10\nनिविदा जमा करने की अंतिम तिथि\n27-01-2026, 05 PM\n11\nतकनीकी निविदा खोलने की तिथि\n28-01-2026, 05 PM\n12\n")
    assert f.closing_at == "2026-01-27T17:00:00"


def test_an_unclear_figure_is_said():
    facts = TenderFacts(title="Road", emd_inr=25_000)
    language_read.settle(facts, [NOTICES["mr"][0]], "mr", {1: ["२५,०००/-"]})
    assert "unclear" in facts.fact_notes["emd"]


def test_a_translation_with_another_figure_is_dropped():
    clause = "बोलीदाता का औसत वार्षिक टर्नओवर विगत 3 वर्षों में 50 लाख रुपये होना चाहिए"
    good, bad, wrong = (dict(exact_snippet=clause, meaning_en=m, numeric_value=v) for m, v in (
        ("Average annual turnover of Rs. 50,00,000 in the last 3 years", 5_000_000.0),
        ("Average annual turnover of Rs. 80 lakh in the last 3 years", 5_000_000.0),
        ("Average annual turnover of Rs. 50 lakh in the last 3 years", 9_000_000.0)))
    out = language_read.settle_requirements([good, bad, wrong], "hi")
    assert out[0]["meaning_en"] and out[0]["numeric_value"] == 5_000_000
    assert out[1]["meaning_en"] is None
    assert out[2]["numeric_value"] is None


def test_amounts_in_the_answer_reach_the_parsers_in_english():
    raw = '{"emd_text": "૫૦ લાખ રૂપિયા", "title": "Road", "citations": {"emd": {"source_snippet": "૫૦ લાખ"}}}'
    from app.services.extraction.schemas import parse_header
    header = parse_header(language_read.english_amounts(raw, "gu"))
    assert header.emd_inr == 5_000_000 and header.citations["emd"]["source_snippet"] == "૫૦ લાખ"


def test_quotes_match_across_spellings_and_digits():
    assert verify("ടെന്‍ഡര്‍ ഫോറം വില 400", 1, ["ടെൻഡർ ഫോറം വില 400 രൂപ"]).status == VERIFIED
    assert verify("રૂ. 20,000 ડિપોઝીટ ભરવી", 1, ["રૂ. ૨૦,૦૦૦ ડિપોઝીટ ભરવી"]).status == VERIFIED
    assert tokens("ડિપોઝીટ ૨૦,૦૦૦") == ["ડિપોઝીટ", "20000"]


def test_figures_two_readings_disagree_on_are_reported():
    word = lambda text, conf, x=0: page_reader._Word((1, 1, 1), x, 0, x + 50, 20, conf, text)  # noqa: E731
    words = [word("98,000", 90), word("8721", 85, 100)]
    doubtful = page_reader._settle_figures(words, [word("98,000", 95), word("8724", 92, 100)])
    assert words[1].text == "8724" and doubtful == ["8724"]


def test_sarvam_pages_become_text_with_table_cells():
    page = {"blocks": [{"reading_order": 2, "text": "<table><tr><td>EMD</td><td>₹ 5,000</td></tr></table>"}, {"reading_order": 1, "text": "Notice &amp; terms"}]}
    assert sarvam.page_text(page) == "Notice & terms\n\nEMD | ₹ 5,000"


@pytest.mark.asyncio
async def test_sarvam_reads_the_pages_it_is_given(monkeypatch):
    import fitz
    import httpx

    doc = fitz.open()
    for _ in range(3):
        doc.new_page()
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.headers.get("api-subscription-key")))
        if request.url.path.endswith("/parse"):
            assert b"gu-IN" in request.content
            return httpx.Response(201, json={"job_id": "j1", "status": "pending"})
        if request.url.path.endswith("/status"):
            return httpx.Response(200, json={"status": "completed"})
        return httpx.Response(200, json={"documents": [{"pages": [{"page_num": 1, "blocks": [{"text": "પાનું"}]}, {"page_num": 2, "blocks": []}]}]})

    monkeypatch.setattr(sarvam, "POLL_SECONDS", 0)
    monkeypatch.setattr(sarvam.get_settings(), "sarvam_api_key", "k-test")
    billed = []

    async def bill(**kw):
        billed.append(kw["cost_inr"])
    monkeypatch.setattr("app.services.cost_governor.record_cost_event", bill)
    assert await sarvam.read_pages(doc.tobytes(), [2, 3], "gu", transport=httpx.MockTransport(answer)) == {2: "પાનું"}
    assert [s[1].rsplit("/", 1)[-1] for s in seen] == ["parse", "status", "results"] and seen[0][2] == "k-test"
    assert billed == [2 * 0.59]


def test_a_notice_printed_again_in_english_is_an_english_notice():
    from app.services import language_pages
    from app.services.ingestion import PageIR
    hindi = "निविदा जमा करने की अंतिम तिथि तक सभी ठेकेदार अपनी निविदा तथा धरोहर राशि कार्यालय में जमा करेंगे और शर्तों का पालन करेंगे। " * 3
    english = "The bidder shall submit the tender with the earnest money deposit to the office before the last date and the work shall be done as per the conditions of the contract. " * 4
    def found(*texts):
        return language_pages.sample([PageIR(page_number=i, text=t, char_count=len(t)) for i, t in enumerate(texts, 1)], b"", False).code
    assert found(*[hindi] * 50, *[english] * 50) == "en"
    assert found(*[hindi] * 50, *[english] * 10) == "hi"  # only an annexure in English
    assert found(*[hindi] * 60) == "hi"
