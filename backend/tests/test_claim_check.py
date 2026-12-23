"""The guard of Ask: a figure must be in the cited source, HIGH must be earned, and doubt lowers instead of cutting."""
import random
import re

import pytest

from app.evals import golden
from app.services import ask, second_reader
from app.services.claim_check import figures, objection, plain, review, units
from tests import claim_cases, claim_cases_2
from tests.ask_cases import score

RIGHT = claim_cases.RIGHT + claim_cases_2.RIGHT
WRONG = claim_cases.WRONG + claim_cases_2.WRONG
E = "Earnest Money Deposit: Rs. 2,00,000/-. Three similar works of Rs. 40 lakh each are needed. Joint ventures are not allowed."


def answer(raw, *texts, question="", notes=()):
    return ask.finish(raw, [t if isinstance(t, ask.Source) else ask.Source(t, i + 3) for i, t in enumerate(texts)], list(notes), question)


@pytest.mark.parametrize("source,sentence", RIGHT, ids=[s for _, s in RIGHT])
def test_a_correct_sentence_is_never_cut(source, sentence):
    got = answer(sentence, source)
    assert got.answered and got.confidence != "LOW" and got.citations and got.citations[0]["snippet"]


@pytest.mark.parametrize("source,sentence", WRONG, ids=[s for _, s in WRONG])
def test_a_wrong_sentence_is_never_high_and_goes_when_the_second_reader_disproves_it(source, sentence):
    assert answer(sentence, source).confidence != "HIGH"
    no = {1: second_reader.Verdict(second_reader.CONTRADICTED, [(1, source.split("\n")[0])])}
    got = ask.finish(sentence, [ask.Source(source, 3)], [], "", verdicts=no)
    assert not got.answered and got.citations == []


@pytest.mark.parametrize("name", score.SETS)
def test_the_hand_written_answers(name):
    """Without the reader nothing wrong is HIGH and at most 3 in 80 correct answers lose a word; a right reader removes every wrong one."""
    alone, helped = [score.tally(*score.run(name, kind)) for kind in ("none", "ideal")]
    correct = sum(alone["correct"].values())
    for got in (alone, helped):
        assert "HIGH" not in got["wrong"] and got["correct"].get("damaged", 0) <= correct * 3 / 80, got
    assert set(helped["wrong"]) == {"cut"} and helped["correct"].get("HIGH", 0) >= 0.8 * correct, helped


def _statements():
    for _, pages, _ in golden.load():
        for page in pages:
            for raw in {u.raw for u in units(page) if len(u.raw) >= 15}:
                yield page, raw


def test_what_a_notice_says_word_for_word_is_never_cut_and_nearly_always_certain():
    levels = [review(raw, [(page, None)]).level for page, raw in _statements()]
    assert "no" not in levels and levels.count("close") >= 0.95 * len(levels)


def test_a_changed_figure_in_a_real_sentence_is_never_certain():
    rng, tried, missed = random.Random(7), 0, []
    for page, raw in sorted(_statements()):
        text = plain(raw)
        figs = [f for f in figures(text) if f.kind in ("money", "percent", "duration", "time", "date")]
        for f in figs:
            digits = re.search(r"\d+", text[f.start:f.end])
            if not digits:
                continue
            at = f.start + digits.start()
            new = str(int(digits.group()) + rng.choice([11, 13, 17])).zfill(len(digits.group()))
            tried += 1
            if review(text[:at] + new + text[at + len(digits.group()):], [(page, None)]).level == "close":
                missed.append(raw)
    assert tried > 300 and len(missed) <= 0.02 * tried, missed


@pytest.mark.parametrize("raw", ["Yes [1].", "No [1].", "Yes, joint ventures are not allowed [1].", "Yes. Joint ventures are not allowed [1]."])
def test_a_yes_or_no_is_never_certain_without_the_second_reader(raw):
    draft = ask.read_reply(raw, [ask.Source(claim_cases.B, 3)], [], "Are joint ventures allowed?")
    assert len(draft.to_read()) == 1 and ask.settle(draft, [ask.Source(claim_cases.B, 3)]).confidence == "MEDIUM"


@pytest.mark.parametrize("sentence", [
    "The EMD is 3%", "The EMD is Rs. 4,00,000", "The EMD is Rs. 200", "Keep the bid valid for 90 days",
])
def test_a_figure_the_source_does_not_hold_is_cut_even_when_the_number_stands_in_it(sentence):
    assert review(sentence, [(E, None)]).level == "no"  # "3%" is not the "Three" of "Three similar works"


@pytest.mark.parametrize("source,sentence,level", [
    ("Defect liability period: 03 (Three calendar) Months", "The defect liability period is 3 months", "close"),
    ("A penalty of Rs. 500 per day per unit shall be charged", "The penalty is Rs. 500 per hour", "no"),
    ("Department's rate: Rs. 92.35 per kg", "The rate is Rs. 92.35 per tonne", "no"),
    ("Rs. 1,000 per worker per day shall be deducted", "Rs. 1,000 per worker per month is deducted", "no"),
    ("Deploy 62 workers, of which 40% shall be women", "40% of 62 workers is about 25", "open"),
    ("Department's rate: Rs. 92.35", "The rate is Rs. 92.35 per kg", "open"),
    ("The plant must be within 60 km of the site", "The plant must be at least 60 km from the site", "open"),
    ("अनुरक्षण अवधि दो वर्ष होगी", "अनुरक्षण अवधि 2 वर्ष है", "close"),
    ("Estimated cost: Rs. 12,45,60,000. Turnover: Rs. 373.68 lakh", "The turnover is 30% of the estimated cost of Rs. 12,45,60,000", "open"),
    ("Quantity: 64. It may change by 25%", "On 64 units that is 16 units", "open"), ("Quantity: 64. It may change by 25%", "On 64 units that is 26 units", "no"),
    ("LOA issued on 01.12.2026. Sign within 28 days", "28 days from 1 December 2026 is 29 December 2026", "open"),
    ("LOA issued on 01.12.2026. Sign within 28 days", "28 days from 1 December 2026 is 30 December 2026", "no"),
    ("Retention: 28 days", "Retention: 4 weeks", "close"),
])
def test_units_rates_and_sums(source, sentence, level):
    assert review(sentence, [(source, None)]).level == level


@pytest.mark.parametrize("sentence,proof,why", [
    ("The turnover must be Rs. 5 crore", "Estimated cost: Rs. 9 crore", "figure"),
    ("The plant must be at least 60 km away", "a hot mix plant situated within 60 km of the work site", "limit"),
    ("The later date counts, whichever is later", "whichever is earlier", "opposite"), ("The rate includes shuttering", "excluding the cost of shuttering", "opposite"),
    ("Joint ventures are allowed", "Joint ventures are not allowed", "negation"), ("A JV can bid", "Are JV allowed to bid: No", "negation"),
    ("You cannot withdraw", "Withdrawal is not permitted", None), ("The EMD is Rs. 2 lakh", "Earnest Money Deposit: Rs. 2,00,000/-", None),
])
def test_the_readers_proof_is_held_to_the_same_figures_and_the_same_yes_or_no(sentence, proof, why):
    page = f"{proof}. The turnover must be Rs. 5 crore."  # the figure is in the source, but not in the words offered as proof
    assert objection(sentence, proof, [page]) == why


@pytest.mark.parametrize("source,sentence", [
    ("1.3 Earnest Money Deposit: Rs. 22,45,600/-", "The EMD is ₹22,45,600"),
    ("1.5 Last date and time of submission of bid: 14.10.2026 up to 15:00 hrs", "You must submit the bid by 3:00 PM on 14 October 2026"),
    ("Payment: 80% of the contract value shall be released on delivery and the remaining 20% after successful installation", "80% of the contract value is paid on delivery and the remaining 20% after successful installation"),
    ("Payment: 80% on delivery and 20% after installation", "20% is paid after installation and 80% on delivery"),
    ("The contractor shall submit an irrevocable Performance Guarantee of 5% (Five percent) of the tendered amount within 15 days from the date of issue of letter of acceptance",
     "Within 15 days of the letter of acceptance you must give a performance guarantee of 5% of the tendered amount"),
    ("Water shall be arranged by the contractor at his own cost", "You arrange water at your own cost"), ("Labour cess at 1% shall be deducted from each bill", "From each bill, a labour cess of 1% is cut"),
    ("16.(1) The Security Deposit shall be 5% of the contract value", "5% of the contract value is the security deposit"),
    ("1.15 Validity of Tender: 120 days from the last date of submission of tenders", "The tender must stay valid for 120 days from the last date of submission"),
])
def test_one_sentence_of_the_tender_restated_is_certain_whatever_the_order(source, sentence):
    assert review(sentence, [(source, None)]).level == "close" and answer(f"{sentence} [1].", source).confidence == "HIGH"


@pytest.mark.parametrize("source,sentence", [
    ("Payment: 80% on delivery and 20% after installation", "80% is paid after installation and 20% on delivery"), ("Payment: 80% on delivery and 20% after installation", "80% is paid on delivery"),
    ("The PG is due within 15 days from the date of issue of letter of acceptance", "The PG is due within 15 days from the date of opening"), ("The EMD shall be released in 30 days", "The EMD shall be paid in 30 days"),
    ("Technical bid opening: 15.10.2026 at 15:30 hrs", "You must submit the technical bid by 3:30 PM on 15 October 2026"), ("Water shall be arranged by the department", "You arrange water"),
    ("Tenderers who are not registered are eligible", "Registered tenderers are not eligible"), ("Tenderers who are not registered are not eligible", "Registered tenderers are eligible"),
    ("Security deposit: 5% of the contract value, not exceeding Rs. 10 lakh", "The security deposit is 5% of the contract value"),
])
def test_a_restatement_that_moves_or_drops_something_is_not_certain(source, sentence):
    assert review(sentence, [(source, None)]).level != "close"


def test_only_the_cited_source_counts():
    assert not answer("The bid is valid for 120 days [2].", claim_cases.A, claim_cases.B).answered
    assert answer("The bid is valid for 120 days [1].", claim_cases.A, claim_cases.B).answered


def test_a_wrong_sentence_is_cut_and_the_right_one_stays():
    got = answer("The EMD is Rs. 12,40,000 [1]. The defect liability is 17 months [2].", claim_cases.A, claim_cases.B)
    assert got.text == "The EMD is Rs. 12,40,000 [1]." and got.confidence == "LOW" and len(got.citations) == 1


def test_lists_and_tables_are_checked_row_by_row():
    got = answer("Deadline:\n- 15.01.2027, 3 PM [1]\n- 19.01.2027 [1]", claim_cases.A)
    assert got.text == "Deadline:\n- 15.01.2027, 3 PM [1]"
    table = "| EMD | Performance security |\n|---|---|\n| Rs. 12,40,000 [1] | 5% [2] |"
    assert answer(table, claim_cases.A, claim_cases.B).text == table
    assert not answer(table.replace("5%", "10%"), claim_cases.A, claim_cases.B).answered


def test_a_heading_goes_with_the_list_it_introduces():
    got = answer("The EMD is Rs. 12,40,000 [1].\n\nOther dates [1]:\n- 19.01.2027 [1]\n- 20.01.2027 [1]", claim_cases.A)
    assert got.text == "The EMD is Rs. 12,40,000 [1]."


def test_the_askers_own_wrong_figure_may_be_denied_but_not_confirmed():
    assert answer("No, the EMD is not Rs. 50 lakh. It is Rs. 12.40 lakh [1].", claim_cases.A, question="Is the EMD 50 lakh?").answered
    assert not answer("Yes, the EMD is Rs. 50 lakh [1].", claim_cases.A, question="Is the EMD 50 lakh?").answered


def test_the_companys_own_figures_never_become_the_tenders():
    req = ask.Source('Mandatory requirement: Turnover. The tender says: "Average annual turnover Rs. 6.20 Crore."', 4,
                     quote="Average annual turnover Rs. 6.20 Crore.",
                     own="Check result for this company: NON_COMPLIANT. Company has: Rs. 4 crore turnover.")
    notes = ["Result of the eligibility check: NOT_ELIGIBLE"]
    assert answer("You have a turnover of Rs. 4 crore but the tender needs Rs. 6.20 crore [1].", req, notes=notes).answered
    assert answer("You are not eligible yet: your turnover is Rs. 4 crore [1].", req, notes=notes).answered
    assert not answer("The tender needs a turnover of Rs. 4 crore [1].", req, notes=notes).answered
    assert not answer("You are eligible [1].", req, notes=notes).answered


def test_a_boq_row_still_backs_its_quantity():
    row = ask.Source("BOQ item 3: Excavation in hard rock. Quantity: 1,250 cum. Department's estimated rate: ₹480 per cum.", None, "BOQ item 3", where="boq")
    assert answer("Item 3 is 1,250 cum of excavation in hard rock [1].", row).citations[0]["where"] == "boq"
    assert not answer("Item 3 is 1,520 cum of excavation in hard rock [1].", row).answered
