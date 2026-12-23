"""The price-in-technical-cover check: catches the bidder's price, leaves ordinary amounts alone."""
import pytest

from app.services.bidpack.price_leak import find_leaks, leaks_added
from app.services.procurement_math import audit_cover1_commercial_leak

BENIGN = [
    "EMD of Rs. 12,40,000/- is enclosed as a demand draft.",
    "Tender fee of Rs. 5,900 has been paid online.",
    "Our average annual turnover for the last three years is ₹8.40 Crore.",
    "The estimated cost of the work is Rs. 12,40,00,000/-.",
    "We completed the Katol bypass for ZP Nagpur, value of work Rs. 4,50,00,000, in 2023.",
    "Work order No. 12/B dated 02-04-2022 for ₹2.50 Crore from MSRDC.",
    "Bank solvency certificate of Rs. 5 Crore is enclosed.",
    "Labour will be paid minimum wages of Rs. 612 per day as notified.",
    "Compaction shall be done at a moisture content 2% below optimum.",
    "If the quoted amount is more than 15% below the estimated cost, the contractor shall deposit additional security.",
    "The aggregate retained is 10% less than the limit.",
    "Machinery worth ₹1.20 Crore was purchased in 2024.",
]
LEAKS = [
    "We quote ₹4,250 per cum for item 2.1",
    "Our financial bid price is ₹4,50,00,000/- for the scope.",
    "Our offer is 12.5% below the estimated cost.",
    "We offer to do the work at 7 percent above the schedule of rates.",
    "Our total price including turnover tax is Rs. 98,00,000.",
    "We have quoted a sum of Rs. 11,20,00,000 against the estimated cost.",
    "Excavation will be done at Rs. 310 per cum.",
    "We are pleased to give a rebate of 3% if the work is awarded early.",
]


@pytest.mark.parametrize("text", BENIGN)
def test_ordinary_amounts_are_not_a_leak(text):
    assert find_leaks(text) == []
    assert audit_cover1_commercial_leak(text).has_leak is False


@pytest.mark.parametrize("text", LEAKS)
def test_the_bidders_price_is_a_leak(text):
    assert find_leaks(text)
    assert audit_cover1_commercial_leak(text).has_leak is True


def test_the_quoted_total_is_caught_even_without_any_words():
    leaks = find_leaks("Summary\n10,54,00,000.00", totals=["105400000"])
    assert len(leaks) == 1 and leaks[0].certain
    assert find_leaks("Summary\n10,54,00,000.00", totals=["99999999"]) == []


def test_the_tenders_own_printed_words_are_not_the_bidders_leak():
    printed = "Total bid price Rs. 1,00,000 is an example.\nName: ____"
    assert leaks_added(printed.replace("____", "Ramesh"), printed) == []
    assert leaks_added(printed.replace("____", "our price is Rs. 5,00,000"), printed)
