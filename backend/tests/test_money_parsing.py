"""A3: rupee-only amounts; deterministic INR parser; no crore guessing or unit double-scaling."""
from types import SimpleNamespace

import pytest

from app.api.compliance import _req_threshold_inr
from app.services.ingestion import normalize_emd_to_inr, normalize_tender_value_to_inr
from app.services.money_parse import find_amounts, parse_inr


@pytest.mark.parametrize("text,inr", [
    ("Rs. 2,08,000/-", 208000), ("₹1.35 Crore", 13500000), ("Rs 45 lakh", 4500000),
    ("INR 10,40,00,000", 104000000), ("Rupees Two Lakh Eight Thousand Only", 208000),
    ("₹ 45,000", 45000), ("1.5 करोड़", 15000000), ("Rs. 15.00 Crore", 150000000), ("45 Lakhs", 4500000),
    ("Rs. 2.5 L", 250000), ("₹3.2 Cr.", 32000000), ("12 lacs", 1200000), ("50 thousand", 50000),
    ("Rupees Forty Five Crores Only", 450000000), ("2 लाख", 200000), ("1,23,456.60", 123457),
    ("Rs. 45,00,00,000/- (Rupees Forty Five Crores Only)", 450000000),
    ("Rupees One Crore Twenty Lakh Fifty Thousand Five Hundred only", 12050500),
])
def test_parse_inr(text, inr):
    assert parse_inr(text) == inr


@pytest.mark.parametrize("text", ["not applicable", "", None, "as per NIT", "Clause 4.1"])
def test_parse_inr_returns_none_without_an_amount(text):
    assert parse_inr(text) is None


def test_find_amounts():
    assert find_amounts("EMD of Rs. 2,00,000 and tender fee ₹ 1,000 + GST; work of 1.5 crore") == [200000, 1000, 15000000]
    assert find_amounts("Clause 4.1.2 dated 12.03.2026") == []


def _req(numeric_value, unit=None, category="financial"):
    return SimpleNamespace(numeric_value=numeric_value, unit=unit, category=category)


def test_threshold_not_rescaled_when_unit_crore():
    assert _req_threshold_inr(_req(13500000, "crore")) == 13500000


def test_small_threshold_not_assumed_crore():
    assert _req_threshold_inr(_req(45000, None, "experience")) == 45000


def test_non_money_unit_is_not_a_rupee_threshold():
    assert _req_threshold_inr(_req(40, "percent", "experience")) == 0
    assert _req_threshold_inr(_req(3, "count", "experience")) == 0


def test_small_values_not_assumed_crore():
    assert normalize_tender_value_to_inr(45000) == 45000
    assert normalize_tender_value_to_inr(185.5) == 185.5
    assert normalize_emd_to_inr(250, 50_00_00_000) == 250
