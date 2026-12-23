"""Header facts from tables, and numbers that are not money or dates. Excerpts of published notices as the PDF reader returns them."""
from datetime import datetime

import pytest

from app.services import corrigendum_apply as ca
from app.services.dates_parse import find_dates
from app.services.ingestion import IngestionEngine, TenderFacts
from app.services.nit_facts import damaged_hindi, find_facts
from app.services.nit_tables import cells_of, spaced_cells

MONEY_TABLE = [["S.No", "Nome of Work", "Adv. Cost\n(Rs.ln Lacs)", "Cost\nof\nT/Doc.\n(In Rs}", "Earnest\nMoney\n( in Rs.)", "Time of\ncompletion"],
               ["1.", "2", "3", "4", "5", "6"],
               ["1.", "Construction of Three\nStoreyed Building (G+2)", "537.70", "8500", "10,75,400/-", "18- Months"]]
DATE_TABLE = [["1.", "Date of Issue of Tender Notice", "26/04/2025"],
              ["2.", "Period of downloading of bidding documents", "From 26/04/2025, to 17/05/2025, 6.00 P.M"],
              ["3.", "Bid submission Start Date", "26/04/2025"], ["4.", "Bid Submission End Date", "17/05/2025 up to 6.00 P.M"],
              ["5.", "Date for pre bid meeting to be conducted in the office\nchamber of the executive engineer.", "09/05/2025 at 11:00 AM"],
              ["6.", "Date & time of opening of Technical Bids (Online)", "19/05/2025 at 12:00 Noon in the office chamber of\nRegistrar"]]


def test_a_table_gives_the_header_facts_the_text_does_not():
    page = "NOTICE INVITING E-TENDER\nThe Bidding documents can be downloaded as per schedule of dates given below"
    f = find_facts([page], [[MONEY_TABLE, DATE_TABLE]])
    assert (f.estimated_value_inr.value, f.emd_inr.value, f.tender_fee_inr.value) == (53770000, 1075400, 8500)
    assert (f.closing_at.value, f.opening_at.value) == (datetime(2025, 5, 17, 18), datetime(2025, 5, 19, 12))
    assert f.pre_bid_at.value == datetime(2025, 5, 9, 11)


def test_table_values_reach_the_tender_facts():
    f = TenderFacts(title="T")
    IngestionEngine.reconcile_facts(None, f, ["NOTICE INVITING E-TENDER"], [[MONEY_TABLE, DATE_TABLE]])
    assert (f.estimated_value_inr, f.emd_inr, f.closing_at) == (53770000, 1075400, "2025-05-17T18:00:00")
    assert f.bid_opening_date == "2025-05-19T12:00"


def test_the_row_of_column_numbers_is_no_data():
    assert all(c.value not in ("3", "4", "5") for c in cells_of(MONEY_TABLE))


def test_columns_of_a_printed_table():
    page = "   Name of work             Estimated Cost        Earnest Money\n                             (Rs. in Lakh)         (Rs.)\n   Road repair              45.50                 91,000\n"
    values = {c.value.strip() for c in spaced_cells(page)}
    assert {"45.50", "91,000"} <= values


@pytest.mark.parametrize("page", [
    "Total Amount Rs.\n1 Civil Work\n2 Electrical Work", "Estimated cost Rs.\n1. Name of work", "Estimated cost: Rs. ________ (clause 12)",
    "Estimated cost: as per clause 4.2", "Estimated cost of 25 nos. chairs", "Estimated cost: Rs. 1",
])
def test_serials_clauses_quantities_and_blanks_are_not_an_estimate(page):
    assert find_facts([page]).estimated_value_inr is None


def test_an_estimate_no_larger_than_the_emd_is_left_blank_with_a_note():
    f = TenderFacts(title="T")
    IngestionEngine.reconcile_facts(None, f, ["Estimated cost: Rs. 50,000\nEMD: Rs. 1,00,000"])
    assert f.estimated_value_inr is None and f.emd_inr == 100000 and "50,000" in f.fact_notes["estimated_value"]


def test_the_headers_own_value_wins_over_an_example_and_the_note_says_why():
    f = TenderFacts(title="T")
    IngestionEngine.reconcile_facts(None, f, ["Earnest Money Deposit: Rs. 1,00,000", "For example, if the EMD is Rs. 5,000 the bidder pays online."])
    assert f.emd_inr == 100000 and "5,000" in f.fact_notes["emd"]


def test_two_plain_values_stay_blank_with_both_shown():
    f = TenderFacts(title="T")
    IngestionEngine.reconcile_facts(None, f, ["Earnest Money Deposit: Rs. 1,00,000", "Earnest Money Deposit: Rs. 2,00,000"])
    assert f.emd_inr is None and all(v in f.fact_notes["emd"] for v in ("1,00,000", "2,00,000"))


def test_turnover_percent_comes_from_its_own_column():
    table = [["Work", "Amount in lacs", "Financial Turnover required", "Similar nature of works"],
             ["Construction", "537.70", "Average Annual\nFinancial Turnover\nshould be at least 50%\nof the Advertised Cost\nduring Last 05 Years.",
              "three similar works not less than\n40% of Advertised\nCost each"]]
    page = " ".join(" ".join(r) for r in table)
    assert find_facts([page], [[table]]).turnover_percent.value == 50


@pytest.mark.parametrize("text,n", [("5.1.10. Overwriting should be avoided", 0), ("5.1.10 The bidder shall sign", 0), ("5.1.27 at 3.00 PM", 1), ("Closing date 5.1.27", 1), ("05.01.10\nBidders", 1)])
def test_a_clause_number_is_not_a_date(text, n):
    assert len(find_dates(text)) == n


DAMAGED = "कामगारों की बखार्ˑगी कायŘ तक पहुंच प्रितिनिध समानुदेशन और उप िकराएदारी पįरवतर्न पįरवधर्न चूक आिद मात्राओं की अनुसूची पयार्ɑता कायŘ का मापन माप पुˑक अितįरƅ वˑुओं के मूʞ आिद का पता लगाना अिनिʮत सामग्री अनुिचत कायर् को हटाना आभासी समापन के बाद दोष पूणर्ता का प्रमाण पत्र "


def test_damaged_hindi_is_said_to_be_unreadable():
    f = TenderFacts(title="T")
    IngestionEngine.reconcile_facts(None, f, [DAMAGED])
    assert f.closing_at is None and "cannot be read" in f.fact_notes["closing_at"] and "page 1" in f.fact_notes["emd"]
    assert not damaged_hindi("निविदा जमा करने की अंतिम तिथि और समय " * 20)


@pytest.mark.parametrize("name,text,old,key,new", [
    ("Closing date", "The due date for submission of bids is extended by seven days, i.e. up to 22/01/2027, 3.00 PM.", "2027-01-15T15:00", "closing_at", "2027-01-22T15:00"),
    ("Closing date", "The due date for submission of bids is extended by ten days, i.e. up to 22/01/2027, 3.00 PM.", "2027-01-15T15:00", "closing_at", None),
    ("Closing date", "The due date for submission of bids is extended by seven days.", "2027-01-15T15:00", "closing_at", None),
    ("Pre-bid meeting", "The pre-bid meeting is rescheduled to 12.01.2027 at 11:00 hrs. Closing date 15.01.2027 remains unchanged.", "2027-01-05T11:00", "pre_bid_meeting_date", "2027-01-12T11:00"),
    ("Pre-bid meeting", "The pre-bid meeting of 05.01.2027 stands cancelled. Closing date is 15.01.2027.", "2027-01-05T11:00", "pre_bid_meeting_date", None),
    ("Technical bid opening date", "Technical bids shall now be opened on 21.01.2027 at 11:00 hrs, i.e. one day after the last date of submission 20.01.2027 17:00 hrs.",
     "2027-01-16T11:00", "bid_opening_date", "2027-01-21T11:00"),
    ("Bid opening date", "The last date for submission has been extended up to 27.11.2018 1500 Hrs. and the bids will be opened at 1530 Hrs. on 28.11.2018.",
     "2018-11-16T15:30", "bid_opening_date", "2018-11-28T15:30"),
    ("Opening of price bids", "Price bids will be opened on 21.01.2027 at 11:00 hrs", None, None, None),
])
def test_corrigendum_dates_of_other_events(name, text, old, key, new):
    f = ca.field_of(name, text)
    assert (f.key if f else None) == key and (ca.read_value(f, text, old) if f else None) == new
