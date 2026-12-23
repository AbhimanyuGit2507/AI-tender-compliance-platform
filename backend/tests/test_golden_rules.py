"""The rule-based reading is scored on the synthetic golden set; the build fails when accuracy drops."""
import pytest

from app.evals.golden import DATES, FIELDS, MONEY, load, score_rules
from app.services.nit_facts import amount_on_pages, find_facts

THRESHOLD = 0.97        # over all fields
FIELD_THRESHOLD = 0.92  # and no single field may hide behind the others


@pytest.fixture(scope="module")
def score():
    return score_rules()


def test_the_set_is_large_and_varied():
    docs = load()
    assert len(docs) >= 25
    assert {g["doc_type"] for _, _, g in docs} >= {"tender_nit", "tender_corrigendum", "identity_pan", "company_statutory"}
    assert sum(any("ऀ" <= c <= "ॿ" for c in "".join(p)) for _, p, _ in docs) >= 3


def test_overall_accuracy(score):
    assert score.accuracy() >= THRESHOLD, "\n".join(score.misses)


@pytest.mark.parametrize("name", [*FIELDS, "quote_on_page"])
def test_field_accuracy(score, name):
    assert score.accuracy(name) >= FIELD_THRESHOLD, "\n".join(m for m in score.misses if f": {name}:" in m)


def test_nothing_is_found_where_nothing_is_stated():
    facts = find_facts(["The contractor shall keep the site clean. Office phone 0135-2712345. Printed on 12.01.2027."])
    assert all(getattr(facts, f) is None for f in (*MONEY, *DATES, "similar_work", "turnover_percent"))


def test_amount_on_pages_reads_any_format():
    pages = ["Cost (Rs. in Lakh) 412.56 and EMD Rs.8,25,000/-"]
    assert amount_on_pages(41_256_000, pages) and amount_on_pages(825_000, pages)
    assert not amount_on_pages(500_000, pages)
