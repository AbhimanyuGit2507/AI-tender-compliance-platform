"""Facts the first read left blank are looked for on every page, and only the notice's own words are kept."""
from __future__ import annotations

import json

import pytest

from app.services import second_look as s
from app.services.ingestion import TenderFacts

PAGES = ["NOTICE INVITING TENDER\nSupply of bags. EMD Rs. 1,00,000/-.", *["General conditions of the contract. " * 40] * 8,
         "7. The tenderer shall keep the tender open for acceptance for a period of 90 days from the date of opening.\n"
         "Security Deposit : Rs. 3,00,000/- (Rupees Three Lakhs only), to be given within two weeks.",
         "12. Defect liability period: 24 months from the date of completion.\nTime allowed for execution of work : 16 Months.\n"
         "Date for Pre-Bid Conference Nil",
         "Lead time for supply: 45 days from the date of the purchase order. Performance Guarantee: as per clause 9."]


def answer(*rows):
    async def ask(prompt):
        ask.prompt = prompt
        return "```json\n" + json.dumps({"facts": [dict(zip(("key", "page", "quote", "answer"), r)) for r in rows]}) + "\n```"
    return ask


@pytest.mark.asyncio
async def test_facts_far_behind_the_first_pages_are_found():
    ask = answer(("bid_validity_days", 10, "open for acceptance for a period of 90 days from the date of opening", "90 days from the date of opening"),
                 ("defect_liability_months", 11, "Defect liability period: 24 months from the date of completion", "24 months"),
                 ("contract_period_years", 11, "Time allowed for execution of work : 16 Months", "16 Months"),
                 ("pbg_percent", 10, "Security Deposit : Rs. 3,00,000/- (Rupees Three Lakhs only)", "Rs. 3,00,000/-"))
    f = TenderFacts(emd_inr=100000)
    filled = await s.fill(f, PAGES, ask)
    assert set(filled) == {"bid_validity_days", "defect_liability_months", "contract_period_years", "pbg_percent"}
    assert (f.bid_validity_days, f.defect_liability_months, round(f.contract_period_years, 2)) == (90, 24, 1.33)
    assert f.pbg_percent is None and f.stated["pbg_percent"] == "Rs. 3,00,000/-"  # a fixed sum is no percentage: the notice's words are shown
    assert f.citations["pbg"]["page_number"] == 10 and f.looked == s.VERSION
    assert '"emd_inr"' not in ask.prompt  # known already
    assert len(ask.prompt) < s.MAX_CHARS + 4500


@pytest.mark.asyncio
async def test_only_words_that_stand_on_the_page_count():
    f = TenderFacts()
    await s.fill(f, PAGES, answer(
        ("bid_validity_days", 10, "the bid shall be valid for 120 days", "120 days"),  # not in the notice
        ("defect_liability_months", 11, "Defect liability period: 24 months from the date of completion", "36 months"),  # not in its own quote
        ("pbg_percent", 12, "Performance Guarantee: as per clause 9", "as per clause 9"),  # sends the reader elsewhere
        ("made_up", 11, "Date for Pre-Bid Conference Nil", "Nil")))
    assert (f.bid_validity_days, f.defect_liability_months, f.pbg_percent, f.stated, f.citations) == (None, None, None, {}, {})


@pytest.mark.asyncio
async def test_a_wrong_page_is_corrected_and_nil_is_an_answer():
    f = TenderFacts()
    await s.fill(f, PAGES, answer(("pre_bid_meeting_date", 3, "Date for Pre-Bid Conference Nil", "Nil"),
                                  ("contract_period_years", 12, "Lead time for supply: 45 days from the date of the purchase order", "45 days")))
    assert f.pre_bid_meeting_date is None and f.stated == {"pre_bid_meeting_date": "Nil", "contract_period_years": "45 days"}
    assert f.citations["pre_bid_meeting"]["page_number"] == 11


@pytest.mark.asyncio
async def test_a_failure_never_fails_the_read_and_can_be_tried_again():
    async def down(prompt):
        raise RuntimeError("busy")
    f = TenderFacts(title="Road")
    assert await s.fill(f, PAGES, down) == [] and f.looked == 0 and f.title == "Road"

    async def prose(prompt):
        return "I could not find anything."
    assert await s.fill(f, PAGES, prose) == [] and f.looked == 0


@pytest.mark.asyncio
async def test_nothing_is_asked_when_nothing_is_blank_or_nothing_is_said():
    async def never(prompt):
        raise AssertionError("asked")
    full = TenderFacts(**{w.key: 1 for w in s.WANTED})
    await s.fill(full, PAGES, never)
    f = TenderFacts()
    await s.fill(f, ["Bill of quantities. Item 1: earthwork."], never)
    assert full.looked == f.looked == s.VERSION


def test_a_bare_zero_is_no_amount():
    """The AI wrote emd_inr: 0 for a notice that never mentions an EMD, and the bid file took it for "no EMD"."""
    from app.services.ingestion import IngestionEngine
    pages = ["Supply of LED lights. Total bags 10. Warranty two years."]
    f = TenderFacts(emd_inr=0)
    assert "emd_inr" in [w.key for w in s.blanks(f)]
    IngestionEngine(None).reconcile_facts(f, pages)
    assert f.emd_inr is None
    nil = ["Supply of LED lights. EMD: Nil. Warranty two years."]
    f = TenderFacts(emd_inr=0, citations={"emd": {"page_number": 1, "source_snippet": "Supply of LED lights. EMD: Nil."}})
    assert "emd_inr" not in [w.key for w in s.blanks(f)]
    IngestionEngine(None).reconcile_facts(f, nil)
    assert f.emd_inr == 0


def test_a_period_that_ends_on_a_date_is_looked_at():
    pages = ["Supply of bags", "2. Tenure of the Supply\nThe contractual period will be from the date of award of the order up to 31.12.2025"]
    period = [w for w in s.WANTED if w.key == "contract_period_years"]
    assert "31.12.2025" in "".join(t for _, t in s.passages(period, pages))
    assert s.value_of("contract_period_years", "from the date of award of the order up to 31.12.2025") is None  # its words are shown


def test_a_fact_the_notice_is_unclear_about_is_not_blank():
    f = TenderFacts(fact_notes={"emd": "The notice gives several amounts"})
    assert "emd_inr" not in [w.key for w in s.blanks(f)]


@pytest.mark.parametrize("key, said, value", [
    ("bid_validity_days", "seventy five (75) days", 75), ("bid_validity_days", "3 months", None), ("bid_validity_days", "12 weeks", 84),
    ("pbg_percent", "5% of ECPT or contract amount", 5), ("pbg_percent", "3 (three) per cent", 3), ("pbg_percent", "5% or 10%", None),
    ("pbg_percent", "Rs. 3,00,000/-", None), ("contract_period_years", "2 years, extendable by 1 year", None), ("contract_period_years", "18 months", 1.5),
    ("defect_liability_months", "1 Year", 12), ("defect_liability_months", "five years", 60), ("emd_inr", "Rs. 4,10,362/-", 410362), ("emd_inr", "2%", None),
    ("closing_at", "22/09/2026 up to 15.00 Hrs", "2026-09-22T15:00:00"), ("closing_at", "10/09/2026 to 22/09/2026", None),
])
def test_figures_are_read_from_the_words_by_rules(key, said, value):
    assert s.value_of(key, said) == value


@pytest.mark.asyncio
async def test_a_hindi_notice_is_quoted_in_hindi():
    pages = ["निविदा सूचना", "निविदा की वैधता अवधि 90 दिन रहेगी।\nकार्य पूर्ण करने की अवधि 6 माह"]
    ask = answer(("bid_validity_days", 2, "निविदा की वैधता अवधि 90 दिन रहेगी", "90 दिन"))
    f = TenderFacts()
    filled = await s.fill(f, pages, ask, "hi")
    assert "THIS DOCUMENT IS WRITTEN IN HINDI" in ask.prompt and "वैधता" in ask.prompt
    assert filled == ["bid_validity_days"] and f.bid_validity_days == 90
    assert '"closing_at"' not in ask.prompt and '"emd_inr"' not in ask.prompt  # these have rules of their own
