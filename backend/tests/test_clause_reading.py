"""The parts under the verdict: proof wording, sizes, the GeM form fields and who is spared the EMD."""
from __future__ import annotations

import pytest

from app.services import clause_roles, relief_fields, work_nature, work_size
from app.services.compliance_rules import emd_exemption_outcome
from tests.golden_verdict.cases import fact, req, tender, udyam


def proof(text, kind="turnover"):
    return " | ".join(clause_roles.proof_words(text, [kind]))


def test_proof_wording_is_found_and_kept_to_show():
    assert "certified by a Chartered Accountant" in proof("Average annual turnover of Rs. 3 crore in the last three years, duly certified by a Chartered Accountant with UDIN.")


@pytest.mark.parametrize("hidden", ["from irrigation works alone", "for each of the lots"])
def test_proof_wording_never_covers_a_condition_behind_it(hidden):
    assert hidden not in proof(f"Average annual turnover of Rs. 3 crore in the last three years, certified by a Chartered Accountant {hidden}.")


def test_sizes_are_compared_with_the_name_of_the_work():
    need = work_size.needed("One similar work with DG set of capacity not less than 160 KVA").sizes
    assert work_size.compare(need, "SITC of 250 KVA DG set at Pune")[0] is True
    assert work_size.compare(need, "SITC of 100 KVA DG set at Pune")[0] is False
    assert work_size.compare(need, "SITC of DG set at Pune")[0] is None


@pytest.mark.parametrize("answer", ["Yes", "No", "Partial"])
def test_gem_form_fields(answer):
    got = relief_fields.fields(f"Minimum Average Annual Turnover of the bidder 100 Lakh (s). MSE Exemption for Years Of Experience and Turnover: {answer}")
    assert [(f.who, f.answer) for f in got] == [("mse", answer.lower())]


GEM = ("Under MSE category, only manufacturers for goods and Service Providers for Services are eligible for exemption from EMD. "
       "Traders are excluded from the purview of this Policy.")


@pytest.mark.parametrize("kind, category, activity, expect", [
    ("goods", "Micro", "manufacturing", "exempt"), ("services", "Small", "services", "exempt"), ("goods", "Micro", "trading", "not_exempt"),
    ("goods", "Micro", "services", "unknown"), ("services", "Micro", "manufacturing", "unknown"), ("services", "Medium", "services", "not_exempt")])
def test_emd_under_the_gem_rule(kind, category, activity, expect):
    assert emd_exemption_outcome(tender(kind=kind), [udyam(category, activity)], [req("EMD", "financial", GEM)]) == expect


def test_a_bid_that_says_no_beats_the_gem_rule():
    rows = [req("EMD", "financial", GEM), req("EMD exemption", "financial", "MSE Exemption for EMD: No")]
    assert emd_exemption_outcome(tender(kind="services"), [udyam("Micro", "services")], rows) == "not_exempt"


def test_a_startup_is_exempt_only_by_the_words_of_the_tender():
    startup = [fact("registration", "startup", "DIPP12345")]
    says = lambda text: [req("EMD", "financial", text)]  # noqa: E731
    exempting = says("Startups recognised by DPIIT are exempted from submission of EMD.")
    assert emd_exemption_outcome(tender(), startup, exempting) == "exempt"
    assert emd_exemption_outcome(tender(), [], exempting) != "exempt"
    assert emd_exemption_outcome(tender(), startup, says("Startups are not exempted from EMD.")) != "exempt"
    assert emd_exemption_outcome(tender(), startup, says("Startups may be given relaxation in turnover.")) != "exempt"


def test_a_figure_after_the_colon_is_not_a_definition_of_similar_work():
    assert work_nature.similar_work_definition("Similar Work Requirement (1x80: 8.0 Cr)") is None
    assert not work_nature.outside("River pipeline", "Water Supply Pipeline", ["8.0 Cr"])
