"""The guard of Ask: an answer may only say what the text it cites says."""
import random
import re

import pytest

from app.evals import golden
from app.services import ask
from app.services.claim_check import check, figures, plain, units
from tests import claim_cases, claim_cases_2

RIGHT = claim_cases.RIGHT + claim_cases_2.RIGHT
WRONG = claim_cases.WRONG + claim_cases_2.WRONG


def answer(raw, *texts, question="", notes=()):
    return ask.finish(raw, [t if isinstance(t, ask.Source) else ask.Source(t, i + 3) for i, t in enumerate(texts)], list(notes), question)


@pytest.mark.parametrize("source,sentence", RIGHT, ids=[s for _, s in RIGHT])
def test_a_correct_sentence_survives(source, sentence):
    got = answer(sentence, source)
    assert got.answered and got.confidence == "HIGH" and got.citations


@pytest.mark.parametrize("source,sentence", WRONG, ids=[s for _, s in WRONG])
def test_a_wrong_sentence_is_cut_and_nothing_is_charged(source, sentence):
    got = answer(sentence, source)
    assert not got.answered and got.citations == []


def _statements():
    for _, pages, _ in golden.load():
        for page in pages:
            for raw in {u.raw for u in units(page) if len(u.raw) >= 15}:
                yield page, raw


def test_what_a_notice_says_word_for_word_always_survives():
    cut = [raw for page, raw in _statements() if check(raw, [(page, None)])[0] == "bad"]
    assert cut == []


def test_a_changed_figure_in_a_real_sentence_is_caught():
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
            if check(text[:at] + new + text[at + len(digits.group()):], [(page, None)])[0] != "bad":
                missed.append(raw)
    assert tried > 300 and len(missed) <= 0.02 * tried, missed


@pytest.mark.parametrize("raw,question,answered", [
    ("Yes [1].", "Are joint ventures allowed?", False), ("No [1].", "Are joint ventures allowed?", True),
    ("Yes, you can [1].", "Can I bid as a JV?", False), ("36 months [1].", "How long is the defect liability?", True),
    ("Rs. 6.20 crore [1].", "What net worth do I need?", False), ("Rs. 6.20 crore [1].", "What turnover do I need?", True),
])
def test_a_short_answer_is_read_with_its_question(raw, question, answered):
    assert answer(raw, claim_cases.B, question=question).answered is answered


def test_only_the_cited_source_counts():
    assert not answer("The bid is valid for 120 days [2].", claim_cases.A, claim_cases.B).answered
    assert answer("The bid is valid for 120 days [1].", claim_cases.A, claim_cases.B).answered


def test_a_wrong_sentence_is_cut_and_the_right_one_stays():
    got = answer("The EMD is Rs. 12,40,000 [1]. Joint ventures are allowed [2].", claim_cases.A, claim_cases.B)
    assert got.text == "The EMD is Rs. 12,40,000 [1]." and got.confidence == "LOW" and len(got.citations) == 1


def test_lists_and_tables_are_checked_row_by_row():
    got = answer("Deadline:\n- 15.01.2027, 3 PM [1]\n- 16.01.2027 [1]", claim_cases.A)
    assert got.text == "Deadline:\n- 15.01.2027, 3 PM [1]"
    table = "| EMD | Performance security |\n|---|---|\n| Rs. 12,40,000 [1] | 5% [2] |"
    assert answer(table, claim_cases.A, claim_cases.B).text == table
    assert not answer(table.replace("5%", "10%"), claim_cases.A, claim_cases.B).answered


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
