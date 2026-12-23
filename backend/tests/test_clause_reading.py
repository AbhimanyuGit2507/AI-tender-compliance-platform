"""The parts under the verdict: proof wording, sizes, the GeM form fields and who is spared the EMD."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services import clause_residue, clause_roles, relief_fields, relief_sentences, work_nature, work_size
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


def company(**k):
    return SimpleNamespace(**{"msme_category": None, "msme_activity": None, "udyam": None, "is_startup": False, "registration_year": None, **k})


@pytest.mark.parametrize("sentence, facts, effect, missing", [
    ("MSEs are exempted from this condition.", {"msme_category": "micro", "msme_activity": "manufacturing"}, "full", ""),
    ("MSEs are exempted from this condition.", {"msme_category": "medium"}, "none", ""),
    ("MSEs are exempted from this condition.", {}, "unknown", "Udyam"),
    ("MSEs need show only 50% of this figure.", {"msme_category": "small", "msme_activity": "manufacturing"}, "share", ""),
    ("SC/ST owned MSEs need not meet this.", {"msme_category": "micro", "msme_activity": "manufacturing"}, "unknown", "owns"),
    ("Startups are exempted from this condition.", {}, "unknown", "DPIIT"),
    ("Startups are exempted from this condition.", {"registration_year": 2009}, "none", ""),
    ("Startups are exempted from this condition.", {"is_startup": True}, "full", ""),
    ("CPSEs are exempted from this condition.", {}, "none", ""),
    ("No relaxation will be given to MSEs.", {"msme_category": "micro"}, "none", "")])
def test_a_relief_is_settled_by_the_facts_of_the_company_or_names_the_missing_one(sentence, facts, effect, missing):
    got = relief_sentences.settle(sentence, company(**facts))
    assert got.effect == effect and missing in got.missing


@pytest.mark.parametrize("sentence, helps", [
    ("Ongoing works with 90% physical progress shall also be considered.", True),
    ("Prior turnover may be relaxed for startups.", True),
    ("Micro and small enterprises need not submit proof of prior experience.", True),
    ("Private works will also be considered on production of TDS certificates.", False),
    ("Works in other districts shall also be considered if they are bridges.", False),
    ("Only works above 5 km shall also be considered.", False),
    ("Works done as a subcontractor may also be considered.", False),
    ("Works in other states are not acceptable.", False),
    ("The bidder must also be registered with the municipality.", False)])
def test_only_a_sentence_that_asks_nothing_is_set_aside(sentence, helps):
    assert relief_sentences.only_helps(sentence) is helps


@pytest.mark.parametrize("words", [
    "The tender committee may overlook a shortfall of up to 10 percent.", "A running work 80% finished will also be accepted.", "SC/ST units need not meet this.",
    "Alternatively a fixed deposit will do.", "This may be relaxed by the competent authority.", "80 प्रतिशत पूर्ण चालू कार्य भी मान्य होंगे।"])
def test_words_that_let_a_bidder_in_are_never_passed_over(words):
    assert clause_residue.lets_in(f"One similar work of Rs. 8 crore in the last seven years. {words}", ["similar_work"])
