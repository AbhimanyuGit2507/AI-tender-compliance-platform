"""The verdict golden set. A false ELIGIBLE costs a contractor the EMD, so there must be none."""
from __future__ import annotations

import pytest

from app.services.requirement_rules import Passage
from app.services.verdict import assess, make_context
from tests.golden_verdict.cases import CASES, tender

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
