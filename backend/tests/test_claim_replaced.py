"""A figure that a corrigendum replaced is never given as certain, and the sentence that replaces it is shown."""
import pytest

from app.services import ask, claim_check, second_reader
from app.services.claim_replaced import replaced_by

NOTICE = "Last date and time of closing of online submission of tenders: 05/01/2026 (18.00 Hrs)."
CHANGE = "The last date for submission of tenders given as 05/01/2026 in the NIT is extended to 12/01/2026 (18.00 Hrs)."


@pytest.mark.parametrize("claim, source", [
    ("The last date is 05/01/2026 (18.00 Hrs).", CHANGE),
    ("Proposal 150 days valid rehna chahiye.", "The period of validity of Proposal in Clause 1.2.1 shall be read as 180 days in place of 150 days."),
    ("क्षतिपूर्ति की दर 0.25% प्रति सप्ताह है।", "खंड 28 में निर्धारित क्षतिपूर्ति की दर 0.25% प्रति सप्ताह के स्थान पर 0.5% प्रति सप्ताह पढ़ी जाए।"),
    ("Average annual turnover of Rs. 12.07 lakhs is needed.", "The average annual turnover requirement in Clause 2.4 is revised from Rs. 12.07 lakhs to Rs. 9.00 lakhs."),
    ("The EMD is Rs. 2 lakh.", "EMD of Rs. 2 lakh shall be read as Rs. 3 lakh."),
])
def test_the_replaced_figure_is_found(claim, source):
    assert replaced_by(claim, source) == source.rstrip(".।")


@pytest.mark.parametrize("claim, source", [
    ("The last date is now 12/01/2026, extended from 05/01/2026.", CHANGE),
    ("The last date is 12/01/2026.", CHANGE),
    ("The original last date was 05/01/2026.", CHANGE),
    ("Tender documents cost Rs. 500 on 05/01/2026.", "Site visit on 05/01/2026 is postponed to 12/01/2026."),
    ("Bills are paid within 30 days.", "Payment within 30 days may be extended to 45 days by the Engineer."),
    ("The EMD is Rs. 2 lakh.", "The tender fee of Rs. 2 lakh is revised to Rs. 3 lakh."),
])
def test_other_figures_are_left_alone(claim, source):
    assert replaced_by(claim, source) is None


@pytest.mark.parametrize("answer", ["The last date is 05/01/2026 (18.00 Hrs) [1].", "The last date for online submission is 05/01/2026 [1][2]."])
def test_an_old_date_is_shown_beside_the_corrigendum(answer):
    sources = [ask.Source(NOTICE, 2, "1"), ask.Source(CHANGE, 3, "Corrigendum 1")]
    draft = ask.read_reply(answer, sources, [], "What is the last date for submission?")
    statement, = draft.to_read()
    assert statement.sources == [1, 2]
    # Even a second reader that waves it through does not make it certain.
    waved = {1: second_reader.Verdict(second_reader.SUPPORTED, [(1, NOTICE)])}
    got = ask.settle(draft, sources, verdicts=waved)
    assert got.confidence == "MEDIUM" and CHANGE.rstrip(".") in [c["snippet"] for c in got.citations]


@pytest.mark.parametrize("text, denies", [("department ka payment aaya ho ya nahi", False), ("whether paid or not", False), ("यह मान्य नहीं है", True)])
def test_whether_or_not_denies_nothing(text, denies):
    assert claim_check._denies(claim_check.plain(text), set()) is denies


def test_the_second_reader_can_cut_it():
    sources = [ask.Source(NOTICE, 2, "1"), ask.Source(CHANGE, 3, "Corrigendum 1")]
    draft = ask.read_reply("The last date is 05/01/2026 [1].", sources, [], "What is the last date?")
    got = ask.settle(draft, sources, verdicts={1: second_reader.Verdict(second_reader.CONTRADICTED, [(2, CHANGE)])})
    assert not got.answered
