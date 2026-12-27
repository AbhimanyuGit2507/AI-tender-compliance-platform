"""Finding a file's language, old Hindi fonts, and checking what the AI read against pages in Indian languages."""
import pytest

from app.services import language_read, legacy_fonts, page_reader, sarvam
from app.services.citations import VERIFIED, verify
from app.services.ingestion import TenderFacts, reader_version
from app.services.languages import LANGUAGES, fold_digits, scrambled, written_in
from app.services.money_parse import fold_digits as money_digits
from app.services.search_text import tokens
from app.services.tender_glossary import english_view, to_english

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
    """Every saved read of an English tender stays valid. Change this only when the prompts or the facts for ordinary tenders change."""
    assert reader_version() == "r2-4b1a65ecd5fa23cc"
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


def test_a_shortened_word_is_not_a_number():
    assert "six" not in to_english("सहा. अभियंता, सहा.आयुक्त", "mr")
    assert to_english("सहा महिने", "mr").startswith("six")


# ── Amounts and dates as real notices write them ─────────────────────

def settled(language: str, page: str, **ai):
    from app.services import language_read
    from app.services.extraction.schemas import LegacyHeaderFacts
    from app.services.ingestion import TenderFacts
    assert LegacyHeaderFacts
    facts = TenderFacts(title="Road", **ai)
    language_read.settle(facts, [page], language)
    return facts


@pytest.mark.parametrize("language, text, rupees", [
    ("kn", "ಅಂದಾಜು ಮೊತ್ತ ರೂ. 12.50 ಲಕ್ಷಗಳು", 1_250_000), ("mr", "अंदाजपत्रकीय रक्कम रु. १५० लाखांच्या कामासाठी", 15_000_000),
    ("ta", "மதிப்பீட்டுத் தொகை ரூ. 45.00 இலட்சங்கள்", 4_500_000), ("gu", "અંદાજીત રકમ રૂ. ૨.૫૦ કરોડની", 25_000_000),
    ("te", "అంచనా విలువ రూ. 12.50 లక్షలకు", 1_250_000), ("mr", "अंदाजपत्रकीय रक्कम सव्वा दोन कोटी रुपये", 22_500_000),
    ("mr", "अंदाजपत्रकीय रक्कम रुपये साडेतीन लाख", 350_000), ("hi", "अनुमानित लागत साढ़े तीन लाख रुपये", 350_000),
    ("hi", "अनुमानित लागत डेढ़ करोड़ रुपये", 15_000_000), ("gu", "અંદાજીત રકમ સાડા ત્રણ લાખ રૂપિયા", 350_000),
    ("hi", "अनुमानित लागत (रु. लाख में) : 1250.00", 125_000_000), ("mr", "अंदाजपत्रकीय रक्कम (रु. लाखात) : २४.९९", 2_499_000),
    # written in words we cannot work out: nothing, never a part of it
    ("ta", "மதிப்பீட்டுத் தொகை இருபத்து ஐந்து இலட்சம் ரூபாய்", None), ("gu", "અંદાજીત રકમ બે લાખ પચાસ હજાર રૂપિયા", None),
    ("mr", "अंदाजपत्रकीय रक्कम २ कोटी पन्नास लाख रुपये", None), ("te", "అంచనా విలువ మూడున్నర లక్షలు", None),
])
def test_an_amount_is_read_whole_or_not_at_all(language, text, rupees):
    assert settled(language, text).estimated_value_inr == rupees


def test_the_ai_amount_stays_when_the_notice_writes_it_in_words():
    facts = settled("ta", "மதிப்பீட்டுத் தொகை இருபத்து ஐந்து இலட்சம் ரூபாய்", estimated_value_inr=2_500_000)
    assert facts.estimated_value_inr == 2_500_000 and "in words" in facts.fact_notes["estimated_value"]


@pytest.mark.parametrize("language, page", [
    ("mr", "बयाणा रक्कम : निरंक\nकामाची किंमत रु. ५,००,०००/-"),
    ("gu", "અર્નેસ્ટ મની : લાગુ પડતી નથી\nકામની રકમ રૂ. ૫,૦૦,૦૦૦/-"),
    ("mr", "कामाची किंमत रु. १२,५०,०००/- बयाणा रक्कम १%"),
    ("gu", "અર્નેસ્ટ મની ૧% અથવા વધુમાં વધુ રૂ. ૫,૦૦,૦૦૦/-"),
    ("mr", "अ.क्र. कामाचे नाव निविदा शुल्क रुपये इसारा रक्कम रुपये\n१ मौजे वडगाव येथे रस्ता १,१८०/- २५,०००/-"),
])
def test_another_amount_does_not_become_the_emd(language, page):
    assert settled(language, page).emd_inr is None


def test_headings_above_their_figures_are_not_guessed():
    facts = settled("gu", "અંદાજીત રકમ (રૂ.)   અર્નેસ્ટ મની   ટેન્ડર ફી\n૧૨,૫૦,૦૦૦/-   ૧૨,૫૦૦/-   ૯૦૦/-", estimated_value_inr=1_250_000, emd_inr=12_500)
    assert (facts.estimated_value_inr, facts.emd_inr, facts.tender_fee_inr) == (1_250_000, 12_500, None)


def test_a_figure_without_a_unit_does_not_replace_the_ai_amount():
    import json

    from app.services import language_read
    from app.services.extraction.schemas import parse_header
    said = parse_header(language_read.english_amounts(json.dumps({"estimated_value_text": "1250.00", "estimated_value_inr": 125_000_000, "emd_text": "रु. 25,000/-"}), "hi"))
    assert said.estimated_value_inr == 125_000_000 and said.emd_inr == 25_000


@pytest.mark.parametrize("language, page, closing, opening", [
    ("bn", "দরপত্র জমা দেওয়ার শেষ তারিখ ১৫/০১/২০২৭ বেলা ১১.৩০ ঘটিকা", "2027-01-15T11:30:00", None),
    ("mr", "निविदा सादर करण्याची अंतिम तारीख १५/०१/२०२७ रोजी दु. ३.०० वाजता", "2027-01-15T15:00:00", None),
    ("hi", "निविदा जमा करने की अंतिम तिथि 15.01.2027 रात्रि 8:00 बजे तक", "2027-01-15T20:00:00", None),
    ("hi", "निविदा जमा करने की अंतिम तिथि 15.01.2027 को 3:00 बजे अपराह्न तक", "2027-01-15T15:00:00", None),
    ("hi", "निविदा खोलने की तिथि 16.01.2027 दिन के 3.00 बजे", None, "2027-01-16T15:00"),
    ("gu", "ટેન્ડર ખોલવાની તારીખ ૧૬/૦૧/૨૦૨૭ ૪.૦૦ કલાકે", None, "2027-01-16T00:00"),  # nobody opens at four in the morning
    ("mr", "निविदा सादर करण्याची अंतिम तारीख १५/०१/२०२७ रोजी सकाळी ११.०० ते दुपारी ३.०० वाजेपर्यंत", "2027-01-15T15:00:00", None),
    ("mr", "निविदा सादर करण्याची अंतिम तारीख १५/०१/२०२७ ऐवजी २२/०१/२०२७ दुपारी ३.०० वाजेपर्यंत", "2027-01-22T15:00:00", None),
    ("mr", "अंतिम तारीख १५/०१/२०२७ दुपारी ३.००\nनिविदा उघडण्याचा दिनांक : नंतर कळविण्यात येईल", "2027-01-15T15:00:00", None),
    ("mr", "दिनांक १०/०३/२०२६ रोजी दुपारी १२.०० वाजता कार्यालयात\nनिविदा उघडण्यात येतील.", None, "2026-03-10T12:00"),
    ("mr", "निविदा प्रसिद्धी दिनांक ०१/०१/२०२७\nअंतिम तारीख : पोर्टलवर पहावी", None, None),
])
def test_dates_and_clock_words(language, page, closing, opening):
    facts = settled(language, page)
    assert (facts.closing_at, facts.bid_opening_date) == (closing, opening)


def test_days_stay_days():
    from app.services.tender_glossary import to_english
    assert "days" in to_english("15 दिन के भीतर", "hi") and "lakh" not in to_english("हे लक्षात घ्यावे", "mr")


def test_a_threshold_of_a_few_rupees_is_not_kept():
    from app.services.language_read import settle_requirements
    row = {"exact_snippet": "उलाढाल रु. ५० असावी", "numeric_value": 50, "unit": "rupee"}
    assert settle_requirements([row], "mr")[0]["numeric_value"] is None


def test_an_english_half_anywhere_makes_the_file_english_and_a_hindi_list_is_hindi():
    from app.services import language_pages
    from app.services.ingestion import PageIR
    from app.services.languages import written_in
    hindi = "निविदा जमा करने की अंतिम तिथि तक सभी ठेकेदार अपनी निविदा तथा धरोहर राशि कार्यालय में जमा करेंगे और शर्तों का पालन करेंगे। " * 3
    english = "The bidder shall submit the tender with the earnest money deposit to the office before the last date and the work shall be done as per the conditions of the contract. " * 4
    for n in (15, 22, 30):
        pages = [PageIR(page_number=i, text=t, char_count=len(t)) for i, t in enumerate([hindi] * n + [english] * n, 1)]
        assert language_pages.sample(pages, b"", False).code == "en"
    # one Hindi page with the conditions and one English table: the user is asked
    pages = [PageIR(page_number=i, text=t, char_count=len(t)) for i, t in enumerate([hindi, english[:len(hindi) // 2]], 1)]
    assert language_pages.sample(pages, b"", False).code == "hi"
    assert written_in(["सड़क व नाली निर्माण दिनांक 05.01.2027 वार्ड नाली व खड़ंजा निर्माण दिनांक 06.01.2027 " * 5]).code == "hi"


def test_the_bold_figures_of_an_old_font_are_converted_with_it():
    import types
    spans = [("KrutiDev010", "vuqekfur ykxr :i;s"), ("KrutiDev010-Bold", "12]50]000@&"), ("Arial", "12@2")]
    page = types.SimpleNamespace(get_text=lambda kind: {"blocks": [{"lines": [{"spans": [{"font": f, "text": t}]} for f, t in spans]}]},
                                 get_fonts=lambda: [(0, "", "", "KrutiDev010")])
    from app.services import legacy_fonts
    out = legacy_fonts.convert_page(page, "vuqekfur ykxr :i;s 12]50]000@&")
    assert "12,50,000/-" in out and "12@2" in out


@pytest.mark.parametrize("block, kept", [
    ({"layout_tag": "header", "text": "This image contains no readable text. It is a seal or logo featuring two figures holding hands."}, False),
    ({"layout_tag": "image", "text": "This image contains a signature. It does not contain any text.", "bbox_norm": [0.1, 0.1, 0.9, 0.9]}, False),
    ({"layout_tag": "image", "text": "हे चित्र एका स्वाक्षरीचे आहे.", "bbox_norm": [0.66, 0.76, 0.77, 0.81]}, False),
    ({"layout_tag": "image", "text": "कार्यकारी अभियंता", "bbox_norm": [0.66, 0.76, 0.77, 0.81]}, False),  # a round seal
    ({"layout_tag": "image", "text": "निविदा सादर करण्याची अंतिम तारीख 15/01/2027", "bbox_norm": [0.05, 0.1, 0.95, 0.8]}, True),  # a pasted notice
    ({"layout_tag": "image-caption", "text": "निविदा सूचना", "bbox_norm": [0.48, 0.14, 0.59, 0.16]}, True),
    ({"layout_tag": "paragraph", "text": "The image of the deposit receipt is uploaded with the bid."}, True),
    ({"layout_tag": "paragraph", "text": "या कामाचा कालावधी 12 महिने आहे."}, True),
])
def test_what_sarvam_says_about_a_picture_is_not_the_notice(block, kept):
    assert bool(sarvam.page_text({"blocks": [block]})) is kept


@pytest.mark.parametrize("quote, percent", [
    ("Earnest money deposit (2%) Rs. 2 lacs", None), ("EMD @ 2% of the estimated cost", None), ("धरोहर राशि 2 प्रतिशत", None),
    ("Performance security 5% of the contract value", 5), ("EMD of the successful bidder is kept as security deposit (5%)", 5),
    ("बयाणा रक्कम १%, सुरक्षा रक्कम ५%", 5), ("5% of the contract value", 5),
])
def test_a_performance_security_is_not_taken_from_the_earnest_money(quote, percent):
    from app.services.ingestion import TenderFacts, drop_borrowed_security
    facts = TenderFacts(title="x", pbg_percent=percent or 2, citations={"pbg": {"source_snippet": quote, "page_number": 1}})
    drop_borrowed_security(facts)
    assert facts.pbg_percent == percent and ("pbg" in facts.citations) is (percent is not None)
