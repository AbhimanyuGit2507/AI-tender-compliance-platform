"""Price arithmetic: exact decimals, missing rates never assumed, the tender's own GST and low-bid rules."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.bidpack.boq_pricing import clean_pricing, compute, item_sort_key
from app.services.bidpack.money import group, percent_words, rupees_words


def item(rate=None, qty="100", est="500", unit="cum", amount=None, no="1"):
    return SimpleNamespace(id=uuid4(), item_no=no, unit=unit, quantity=qty, estimated_rate=est, quoted_rate=rate, amount=amount)


def test_item_rate_total_is_exact():
    c = compute([item("33.33", "3", "30"), item("0.10", "3", "1")], {}, {})
    assert c["basis"] == "item" and c["quoted"] == "100.29" and c["complete"]
    assert c["estimate"] == "93.00" and c["percent"] == "7.84"


def test_a_missing_rate_is_reported_not_assumed():
    a, b = item("450"), item(None)
    c = compute([a, b], {}, {})
    assert c["missing"] == [str(b.id)] and not c["complete"]
    assert c["quoted"] == "45000.00"
    assert c["percent"] is None, "a part-priced BOQ must not be compared with the full estimate"


def test_headings_need_no_rate_and_zero_rates_are_reported():
    head = item(None, None, None, unit=None)
    z = item("0")
    c = compute([head, z, item("450")], {}, {})
    assert c["missing"] == [] and c["zero"] == [str(z.id)] and c["items"] == 2


def test_percentage_rate():
    c = compute([item(amount="50000")], {"basis": "percentage", "percent": "12.5", "direction": "below"}, {})
    assert c["quoted"] == "43750.00" and c["percent"] == "-12.50"
    assert c["percent_text"] == "12.5% below (Twelve point Five Percent below)"
    assert c["quoted_words"] == "Rupees Forty Three Thousand Seven Hundred Fifty Only"


def test_gst_only_as_the_tender_states():
    silent = compute([item("450")], {}, {})
    assert silent["gst"]["amount"] is None and silent["gst"]["percent"] is None
    extra = compute([item("450")], {}, {"gst": {"mode": "extra", "percent": "18"}})
    assert extra["gst"]["amount"] == "8100.00" and extra["gst"]["total"] == "53100.00"
    inside = compute([item("590")], {}, {"gst": {"mode": "included", "percent": "18"}})
    assert inside["gst"]["amount"] == "9000.00" and inside["gst"]["total"] == "59000.00"


def test_low_bid_uses_the_tenders_rule_first():
    rule = {"low_bid": {"below_percent": "15", "security_from_percent": "85", "quote": "q", "page": 3}}
    c = compute([item("400")], {}, rule)  # 20% below
    assert c["low_bid"]["level"] == "tender_rule" and c["low_bid"]["additional_security"] == "2500.00"
    assert compute([item("430")], {}, rule)["low_bid"] is None
    neutral = compute([item("380")], {}, {})
    assert neutral["low_bid"]["level"] == "note" and "additional_security" not in neutral["low_bid"]


def test_break_even_uses_only_the_users_costs():
    assert compute([item("450")], {}, {})["break_even"] is None
    c = compute([item("450")], {"costs": {"material": "30000", "labour": "10000", "overhead_percent": "10", "margin_percent": "10"}}, {})
    assert c["break_even"]["break_even"] == "44000.00" and c["break_even"]["target"] == "48400.00"
    assert c["break_even"]["profit"] == "1000.00" and c["break_even"]["below_break_even"] is False


@pytest.mark.parametrize("bad", [{"basis": "x"}, {"percent": "abc"}, {"percent": "100", "direction": "below"}, {"lump_sum": "-1"}, {"costs": {"labour": "-5"}}])
def test_bad_input_is_refused(bad):
    with pytest.raises(ValueError):
        clean_pricing(bad)


def test_items_sort_the_way_a_boq_is_numbered():
    assert sorted(["10", "2", "1.10", "1.2", "1", None, "2(a)"], key=item_sort_key) == ["1", "1.2", "1.10", "2", "2(a)", "10", None]


def test_indian_grouping_and_words():
    assert group("123456789.5", 2) == "12,34,56,789.50"
    assert rupees_words("12040000.75") == "Rupees One Crore Twenty Lakh Forty Thousand and Paise Seventy Five Only"
    assert percent_words("5.05") == "Five point Zero Five Percent"
