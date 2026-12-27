""""(a) One work of 19 lakh (or) (b) Two of 14 lakh (or) (c) Three of 9 lakh" is one condition, not three."""
from __future__ import annotations

import pytest

from app.services.clause_choice import join
from app.services.verdict import assess, make_context
from tests.golden_verdict.cases import req, tender, work

PAGE = """2.2 Bidders should have completed in the last 7 years:
(a) One similar completed work of aggregate value not less than Rs. 19.30 lakhs   (or)
(b) Two similar completed works, each value not less than Rs. 14.48 lakhs            (or)
(c) Three similar completed works, each value not less than Rs. 9.65 lakhs
Intending bidder shall produce proof.
(d) The bidder shall have a valid GST registration."""
A, B, C = ("(a) One similar completed work of aggregate value not less than Rs. 19.30 lakhs",
           "(b) Two similar completed works, each value not less than Rs. 14.48 lakhs",
           "(c) Three similar completed works, each value not less than Rs. 9.65 lakhs")


def row(snippet, title, value=None, page=1, **kw):
    return {"category": "experience", "title": title, "exact_snippet": snippet, "numeric_value": value, "unit": "rupee" if value else None, "page_number": page, **kw}


def test_ways_joined_by_or_on_the_page_become_one_condition():
    gst = row("The bidder shall have a valid GST registration.", "GST")
    out = join([row(C, "Experience threshold (c)", 965000), gst, row(A, "Experience threshold (a)", 1930000), row(B, "Experience threshold (b)", 1448000)], [PAGE])
    assert [r["title"] for r in out] == ["GST", "Experience threshold"] or [r["title"] for r in out] == ["Experience threshold", "GST"]
    one = next(r for r in out if r["title"] != "GST")
    assert one["exact_snippet"].count("(or)") == 2 and one["exact_snippet"].endswith("9.65 lakhs") and one["numeric_value"] is None


@pytest.mark.parametrize("page,n", [
    ("The firm shall have a Class II licence from PWD\nOR\na Class III licence from CPWD.", 1),
    ("Any one of the following is needed: (i) The firm shall have a Class II licence from PWD\n(ii) a Class III licence from CPWD.", 1),
    ("(i) The firm shall have a Class II licence from PWD\n(ii) a Class III licence from CPWD.", 2),
    ("The firm shall have a Class II licence from PWD and\na Class III licence from CPWD.", 2),
    ("The firm shall have a Class II licence from PWD and/or\na Class III licence from CPWD.", 2),
    ("The firm shall have a Class II licence from PWD. For work or supply, also a Class III licence from CPWD.", 2),
])
def test_only_a_plain_or_joins(page, n):
    rows = [row("The firm shall have a Class II licence from PWD", "Class II"), row("a Class III licence from CPWD", "Class III")]
    assert len(join(rows, [page])) == n


def test_words_the_page_does_not_have_are_left_alone():
    rows = [row("Something the page never says at all", "X", page=7), row(A, "A"), {"title": "no quote"}]
    assert join(rows, [PAGE, ""]) == rows and join([], []) == []


def verdict(reqs, facts):
    ctx, everything = make_context(tender(), reqs, facts, [], [])
    return assess(ctx, everything)


def test_the_joined_clause_is_met_by_one_large_work():
    one = join([row(A, "Work (a)", 1930000), row(B, "Work (b)", 1448000), row(C, "Work (c)", 965000)], [PAGE])[0]
    a = verdict([req(one["title"], "experience", one["exact_snippet"])], [work(15400000)])
    assert a.rows[0].ev.status == "COMPLIANT", a.rows[0].ev


def test_a_ladder_that_stayed_split_never_turns_a_company_away():
    """Tenders read earlier have three rows. We did not see the "or", so the user settles it; it is not a "no" and not a "yes"."""
    reqs = [req("Similar work", "experience", t) for t in (A, B, C)]
    a = verdict(reqs, [work(15400000)])
    assert [r.ev.status for r in a.rows] == ["COMPLIANT", "NEEDS_REVIEW", "NEEDS_REVIEW"] and a.verdict != "NOT_ELIGIBLE"
    assert all(r.ev.confirmable for r in a.rows[1:])
    small = verdict(reqs, [work(100000)])
    assert small.verdict == "NOT_ELIGIBLE" and all(r.ev.status == "NON_COMPLIANT" for r in small.rows)


# ── What is no condition ────────────────────────────────────────────

@pytest.mark.parametrize("text,term", [
    ("After award of work to the successful bidder, the contractor shall submit a time schedule for approval.", True),
    ("Security Deposit shall be @ 2.5% of tendered value.", True),
    ("The tenderer shall acquaint themselves with the site and no claim will be entertained.", True),
    ("Canvassing of any kind is strictly prohibited.", True),
    ("The successful bidder shall have at least three years of experience.", False),
    ("The successful bidder must hold a valid electrical licence.", False),
    ("Bidders are advised to upload the affidavit along with the bid.", False),
    ("The bidder should not have been debarred by any department.", False),
    ("One similar work completed with the defect liability period completed.", False),
])
def test_only_what_follows_the_award_or_advises_is_a_term(text, term):
    from app.services.clause_terms import is_term
    assert is_term(text) is term


def test_terms_and_repeats_leave_the_count_and_papers_stand_apart():
    reqs = [req("Labour licence", "legal", "Valid labour licence"), req("Labour licence", "legal", "Labour Licence"),
            req("Security deposit", "financial", "Security Deposit shall be @ 2.5% of tendered value."),
            req("Form B", "document", "Form B - List of works in hand"),
            req("Similar work", "experience", A)]
    a = verdict(reqs, [work(100000)])
    assert [r.ev.group for r in a.rows] == ["condition", "repeat", "term", "paper", "condition"]
    assert [r.mandatory for r in a.rows] == [True, False, False, True, True]
    from datetime import date
    from app.services.verdict import decision
    ctx, _ = make_context(tender(), reqs, [work(100000)], [], [])
    d = decision(a, ctx, date(2026, 12, 27))
    assert (d["total_count"], d["paper_count"], d["failed_count"]) == (2, 1, 1) and a.verdict == "NOT_ELIGIBLE"


def test_what_decides_the_bid_is_named_first():
    from datetime import date
    from app.services.verdict import decision, path
    reqs = [req("Performance Guarantee", "financial", "5% of tendered value."), req("Read this", "other", "The bidder shall quote for all items."),
            req("Average turnover", "financial", "Average annual turnover of the last three years shall be at least Rs. 12 lakh.")]
    ctx, everything = make_context(tender(), reqs, [], [], [])
    a = assess(ctx, everything)
    assert a.rows[0].ev.group == "term"
    assert decision(a, ctx, date(2026, 12, 27))["reasons"][0]["text"].startswith("Average turnover")
    assert path(a, [])[0]["title"] == "Average turnover"


def test_an_answer_of_the_user_is_never_set_aside():
    r = req("Site", "other", "The tenderer shall acquaint themselves with the site.")
    ctx, everything = make_context(tender(), [r], [], [], [])
    row = assess(ctx, everything, answers={r.id: {"answer": "does_not_meet"}}).rows[0]
    assert row.ev.group == "condition"
