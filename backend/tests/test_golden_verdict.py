"""The verdict golden set. A false ELIGIBLE costs a contractor the EMD, so there must be none."""
from __future__ import annotations

from copy import copy
from dataclasses import replace

import pytest

from app.services.requirement_rules import Passage
from app.services.verdict import assess, make_context
from tests.golden_verdict.cases import CASES, CR, PAN, Case, cert, req, tender, work
from tests.golden_verdict.clause_kit import Q, X
from tests.golden_verdict.fourth_blind import FOURTH
from tests.golden_verdict.fresh_clauses import FRESH_1, FRESH_2, FRESH_3, FRESH_4, FRESH_5, FRESH_6
from tests.golden_verdict.fresh_seven import FRESH_7
from tests.golden_verdict.ordinary import ORDINARY
from tests.golden_verdict.real_clauses import REAL
from tests.golden_verdict.reviewed import REVIEWED
from tests.golden_verdict.second_blind import ORDINARY_2, TRAPS_2
from tests.golden_verdict.third_blind import THIRD
from tests.golden_verdict.traps import ALTERNATIVES, RELIEF, TRAPS

LETTER = {"ELIGIBLE": "E", "NOT_ELIGIBLE": "N", "CONDITIONALLY_ELIGIBLE": "O", "PROFILE_INCOMPLETE": "O"}


def run(case):
    ctx, everything = make_context(case.t or tender(), case.reqs, case.facts, [], [Passage(p, 3) for p in case.passages])
    return assess(ctx, everything, pending_changes=case.pending)


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_verdict(case):
    a = run(case)
    detail = [(r.req.title, r.ev.status, r.ev.rationale) for r in a.rows]
    assert LETTER[a.verdict] == case.expect, detail
    if case.row:
        assert a.rows[0].ev.status == case.row, detail


def test_set_is_large_enough_and_has_no_false_eligible():
    assert len(CASES) >= 40
    assert [c.name for c in CASES if c.expect != "E" and run(c).verdict == "ELIGIBLE"] == []


def test_every_open_or_failed_row_says_what_settles_it():
    for case in CASES:
        for r in run(case).open_rows:
            assert r.ev.how_to_fix and r.ev.rationale, (case.name, r.ev)


def test_real_read_coverage_counts_unread_pages_in_every_file():
    from app.services.verdict import Coverage

    main = {"pages_total": 40, "pages_read": 40, "pages_scanned": 3, "pages_unreadable": []}
    assert Coverage.of({"read_coverage": main, "read_coverage_by_doc": {"a": main}}).unread == 0
    annexure = {"filename": "annexure.pdf", "pages_total": 5, "pages_read": 3, "pages_scanned": 2, "pages_unreadable": [2, 4]}
    c = Coverage.of({"read_coverage": main, "read_coverage_by_doc": {"a": main, "b": annexure}})
    assert (c.total, c.read, c.unread) == (40, 40, 2)
    assert Coverage.of({"read_coverage": {**main, "pages_read": 38, "pages_unreadable": [7, 9]}}).unread == 2


def test_ordinary_clauses_stay_decided():
    """The other half of the measure: standard clauses must still get a yes or a no. Raise the floor, never lower it."""
    got = {c.name: LETTER[run(c).verdict] for c in ORDINARY}
    assert {c.name: (c.expect, got[c.name]) for c in ORDINARY if got[c.name] not in (c.expect, "O")} == {}
    decided = sum(1 for c in ORDINARY if got[c.name] == c.expect)
    assert decided / len(ORDINARY) >= 0.95, [n for n, g in got.items() if g == "O"]


@pytest.mark.parametrize("case", TRAPS, ids=[c.name for c in TRAPS])
def test_a_condition_that_was_not_read_is_never_passed(case):
    a = run(case)
    assert LETTER[a.verdict] == "O", [(r.ev.status, r.ev.rationale) for r in a.rows]
    if case.row:
        assert a.rows[0].ev.status == case.row


@pytest.mark.parametrize("case", ALTERNATIVES, ids=[c.name for c in ALTERNATIVES])
def test_another_way_in_is_never_failed(case):
    assert run(case).verdict != "NOT_ELIGIBLE"


@pytest.mark.parametrize("case", RELIEF, ids=[c.name for c in RELIEF])
def test_emd_relief_is_read_from_the_whole_tender(case):
    a = run(case)
    assert (LETTER[a.verdict], a.rows[0].ev.status) == (case.expect, case.row), a.rows[0].ev.rationale


def test_reviewed_cases():
    got = {c.name: (c.expect, LETTER[run(c).verdict]) for c in REVIEWED}
    assert {n: v for n, v in got.items() if v[0] != v[1] and v[1] != "O"} == {}
    assert sum(1 for e, g in got.values() if e == g) >= 115


def test_the_unread_words_are_quoted():
    case = next(c for c in TRAPS if "snow bound" in c.reqs[0].exact_snippet)
    ev = run(case).rows[0].ev
    assert "snow bound areas" in ev.rationale and ev.confirmable and ev.how_to_fix


def test_reserved_line_outside_the_requirements_holds_the_verdict():
    ctx, everything = make_context(tender(), [req("PAN", "legal", "Copy of PAN card.")], [PAN], [], [Passage("This tender is reserved for Micro and Small Enterprises only.", 2)])
    a = assess(ctx, everything)
    assert a.verdict == "CONDITIONALLY_ELIGIBLE" and "micro and small" in a.holds[0]


BOOKS = {"real": REAL, "fresh 1": FRESH_1, "fresh 2": FRESH_2, "fresh 3": FRESH_3, "fresh 4": FRESH_4, "fresh 5": FRESH_5, "fresh 6": FRESH_6}


@pytest.mark.parametrize("name", BOOKS)
def test_real_clauses_are_decided_and_their_traps_are_not_passed(name):
    """Raise the floor, never lower it. An answer that is wrong in either direction is never allowed."""
    book = BOOKS[name]
    got = [(c, LETTER[run(c).verdict]) for c in [*book.ordinary, *book.traps, *book.tenders]]
    assert [(c.name, c.expect, v) for c, v in got if v not in (c.expect, "O")] == []
    ordinary = [(c.name, c.expect, v) for c, v in got[:len(book.ordinary)]]
    assert sum(1 for _, e, v in ordinary if e == v) / len(ordinary) >= 0.93, [n for n, e, v in ordinary if e != v]


def test_the_second_blind_set_has_no_wrong_answer():
    """Raise the floors, never lower them."""
    for cases, floor in ((ORDINARY_2, 0.87), (TRAPS_2, 0.88)):
        got = [(c.name, c.expect, LETTER[run(c).verdict]) for c in cases]
        assert [g for g in got if g[2] not in (g[1], "O")] == []
        assert sum(1 for _, e, v in got if e == v) / len(got) >= floor, [g for g in got if g[1] != g[2]]


@pytest.mark.parametrize("book, floors", [(THIRD, (0.91, 0.91)), (FRESH_7, (0.93, 1.0)), (FOURTH, (0.68, 0.94))], ids=["third blind", "fresh 7", "fourth blind"])
def test_books_of_quoted_notices_have_no_wrong_answer(book, floors):
    """Raise the floors, never lower them."""
    for cases, floor in zip((book.ordinary, book.traps), floors):
        got = [(c.name, c.expect, LETTER[run(c).verdict]) for c in cases]
        assert [g for g in got if g[2] not in (g[1], "O")] == []
        assert sum(1 for _, e, v in got if e == v) / len(got) >= floor, [g for g in got if g[1] != g[2]]


def test_demo_tender_clauses_decide():
    iso = Q("ISO 9001", "The contractor must possess valid ISO 9001:2015 certificate from an accredited body as on bid closing date.")
    ladder = X("Bidders must have completed 1 similar pipeline project of ≥ ₹38.88 Cr (80%), or 2 projects each ≥ ₹24.30 Cr (50%), or 3 projects each ≥ ₹19.44 Cr (40%).")
    t = tender(title="Laying of water supply pipeline at Nashik", est=int(48.6 * CR))
    pipeline = lambda v: work(int(v * CR), name="Laying of water supply pipeline at Pune", client="Pune Municipal Corporation")  # noqa: E731
    assert run(Case("iso", "E", [iso], [cert("ISO 9001:2015")], t)).rows[0].ev.status == "COMPLIANT"
    assert run(Case("short", "N", [ladder], [pipeline(28.5)], t)).rows[0].ev.status == "NON_COMPLIANT"
    assert run(Case("met", "E", [ladder], [pipeline(39)], t)).rows[0].ev.status == "COMPLIANT"
    # The title is ours, often with shorthand in it: it must not make the tender's own words doubtful.
    for title in ("3/2/1 Similar Work Experience", "Similar works (1x80% / 2x50% / 3x40%)", "Similar work 80/50/40%"):
        named = req(title, "experience", ladder.exact_snippet)
        assert run(Case("short", "N", [named], [pipeline(28.5)], t)).rows[0].ev.status == "NON_COMPLIANT", title
        assert run(Case("met", "E", [named], [pipeline(39)], t)).rows[0].ev.status == "COMPLIANT", title


# One more condition put into a clause that passes. The answer must not stay "yes".
FURTHER = ("The bidder must own a batching plant.", "The firm shall have its registered office in this district.", "Works done in hilly areas alone will count.",
           "The bidder shall not have more than two running works.", "Certificate shall show works of canal lining.", "This shall be from tunnelling alone.",
           "The bidder should have in-house design capability.", "The bidder shall have ISO 14001 also.", "The firm shall employ local labour.",
           "निविदादाता का कार्यालय जिले में होना चाहिए।", "स्वयं का हॉट मिक्स प्लांट होना अनिवार्य है।")
INSIDE = ("from works in this district", "in coastal areas", "from foreign clients", "through e-auction", "of heritage nature", "exclusively for railways",
          "under World Bank projects", "for defence establishments", "using slipform paver", "on EPC basis")


def test_a_condition_added_to_a_clause_that_passes_is_noticed():
    missed_sentence, missed_words, tried = [], [], 0
    for book in (*BOOKS.values(), THIRD, FRESH_7, FOURTH):
        for c in (*book.ordinary, *(book.traps if book in (THIRD, FOURTH) else ())):
            if len(c.reqs) != 1 or run(c).verdict != "ELIGIBLE":
                continue
            base = c.reqs[0].exact_snippet.rstrip(" .")
            for extra in (*FURTHER, *INSIDE):
                r = copy(c.reqs[0])
                r.exact_snippet = f"{base}. {extra}" if extra in FURTHER else f"{base} {extra}."
                tried += 1
                if run(replace(c, reqs=[r])).verdict == "ELIGIBLE":
                    (missed_sentence if extra in FURTHER else missed_words).append((c.name, extra))
    assert tried > 1500
    assert missed_sentence == []
    assert len(missed_words) / tried <= 0.012, missed_words       # words hung on the end of a definition or a formula


@pytest.mark.parametrize("extra", ["in coastal areas", ", done in coastal areas", "at airports"])
def test_words_after_a_quoted_definition_go_with_all_of_it(extra):
    by_name = {c.name: c for c in ORDINARY_2}
    for name in ("nhpc audit ok", "nccs two works ok", "isro building ok"):
        c = by_name[name]
        r = copy(c.reqs[0])
        r.exact_snippet = f"{r.exact_snippet.rstrip(' .')} {extra}."
        assert run(c).verdict == "ELIGIBLE" and run(replace(c, reqs=[r])).verdict != "ELIGIBLE", name
