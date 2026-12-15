"""A4: similar-work thresholds come from the NIT; 7% simple escalation; 7-year window; authority defaults only
when the NIT is silent (DoE 3x40/2x50/1x80, CPWD 3x40/2x60/1x80) and then marked assumed."""
from datetime import date
from types import SimpleNamespace

from app.services.compliance_rules import (
    SimilarWorkOption,
    SimilarWorkSpec,
    WorkRecord,
    default_similar_work_spec,
    evaluate_similar_work,
    similar_work_spec_from_requirement,
)


def spec(options, base, window_years=7, escalation_pct=7.0, kind="simple"):
    return SimilarWorkSpec(options=[SimilarWorkOption(c, p) for c, p in options], window_years=window_years,
                           escalation_pct=escalation_pct, escalation_kind=kind, base_inr=base, assumed=False)


def wr(value, year, month=6, day=30):
    return WorkRecord(value_inr=value, completed_on=date(year, month, day))


def req(title="Similar work", snippet="", numeric_value=None, unit=None):
    return SimpleNamespace(title=title, exact_snippet=snippet, numeric_value=numeric_value, unit=unit,
                           category="experience")


def test_simple_seven_percent_escalation():
    w = WorkRecord(value_inr=5_00_00_000, completed_on=date(2022, 1, 15))
    out = evaluate_similar_work([w], spec(options=[(1, 80)], base=6_00_00_000), date(2027, 1, 15))
    assert out.escalated[w.id] == 5_00_00_000 + int(5_00_00_000 * 0.07 * 5)   # 6.75 Cr
    assert out.outcome == "meets"


def test_work_older_than_window_excluded():
    old = WorkRecord(value_inr=3_00_00_000, completed_on=date(2010, 3, 1))
    out = evaluate_similar_work([old], spec(options=[(1, 80)], base=10_00_00_000), date(2027, 1, 15))
    assert out.outcome == "fails"                          # was PASS via 10% compound


def test_window_ends_last_day_of_month_before_bid_opening():
    # bid opening 15-Jan-2027 -> window 01-Jan-2020 .. 31-Dec-2026
    inside = WorkRecord(value_inr=9_00_00_000, completed_on=date(2020, 1, 1))
    too_new = WorkRecord(value_inr=9_00_00_000, completed_on=date(2027, 1, 5))
    s = spec(options=[(1, 80)], base=10_00_00_000)
    assert evaluate_similar_work([inside], s, date(2027, 1, 15)).outcome == "meets"
    assert evaluate_similar_work([too_new], s, date(2027, 1, 15)).outcome == "fails"


def test_cpwd_two_works_need_sixty_percent():
    s = default_similar_work_spec("CPWD Delhi", 10_00_00_000)
    works = [wr(5_50_00_000, 2026, 11, 30), wr(5_50_00_000, 2026, 11, 30)]   # ~5.55 Cr after escalation
    assert evaluate_similar_work(works, s, date(2027, 1, 15)).outcome == "fails"
    assert s.assumed is True
    doe = default_similar_work_spec("Ministry of Health", 10_00_00_000)
    assert evaluate_similar_work(works, doe, date(2027, 1, 15)).outcome == "meets"   # 2x50 elsewhere


def test_doe_default_two_works_fifty_percent():
    s = default_similar_work_spec("Ministry of Health", 10_00_00_000)
    assert [o.pct for o in s.options] == [40, 50, 80]
    assert [o.count for o in s.options] == [3, 2, 1]
    assert s.assumed is True and s.escalation_pct == 7 and s.escalation_kind == "simple" and s.window_years == 7
    works = [wr(5_50_00_000, 2025), wr(5_50_00_000, 2025)]
    out = evaluate_similar_work(works, s, date(2027, 1, 15))
    assert out.outcome == "meets" and out.option_used.count == 2 and len(out.matched) == 2


def test_nit_threshold_overrides_tender_value():
    r = req("Similar work of value not less than Rs. 4.16 Crore", "one similar work of value Rs. 4.16 Crore",
            numeric_value=4_16_00_000, unit="rupee")
    s = similar_work_spec_from_requirement(r, estimated_inr=10_00_00_000, authority="CPWD")
    assert s.base_inr == 4_16_00_000
    assert s.assumed is False


def test_nit_options_parsed_from_clause_text():
    text = ("The bidder must have completed similar works during the last 7 years: One single completed work "
            "costing not less than Rs. 36.00 Crore (80% of E), OR Two completed works each costing not less than "
            "Rs. 22.50 Crore (50% of E), OR Three completed works each costing not less than Rs. 18.00 Crore "
            "(40% of E).")
    s = similar_work_spec_from_requirement(req(snippet=text), estimated_inr=45_00_00_000, authority="CPWD")
    assert s.assumed is False
    assert sorted((o.count, o.amount_inr) for o in s.options) == [(1, 36_00_00_000), (2, 22_50_00_000),
                                                                  (3, 18_00_00_000)]


def test_nit_stated_escalation_and_window_are_used():
    text = ("Three similar works each of 40% of estimated cost in the last 5 years; values updated at "
            "10% per annum compound.")
    s = similar_work_spec_from_requirement(req(snippet=text), estimated_inr=10_00_00_000)
    assert (s.window_years, s.escalation_pct, s.escalation_kind) == (5, 10.0, "compound")
    assert [(o.count, o.pct) for o in s.options] == [(3, 40.0)]


def test_silent_nit_uses_authority_default_and_is_assumed():
    s = similar_work_spec_from_requirement(req(snippet="Bidder shall have experience of similar works."),
                                           estimated_inr=10_00_00_000, authority="Central Public Works Department")
    assert s.assumed is True and [o.pct for o in s.options] == [40, 60, 80]


def test_no_base_value_means_no_spec():
    assert similar_work_spec_from_requirement(req(snippet="similar works"), estimated_inr=None) is None


def test_undated_work_needs_review_not_pass():
    w = WorkRecord(value_inr=9_00_00_000, completed_on=None)
    out = evaluate_similar_work([w], spec(options=[(1, 80)], base=10_00_00_000), date(2027, 1, 15))
    assert out.outcome == "needs_review"


def test_clause_number_is_not_a_work_count():
    r = req("Clause 4.2 Similar Work Requirement (1x80: 8.0 Cr)", numeric_value=8_00_00_000)
    s = similar_work_spec_from_requirement(r, estimated_inr=10_00_00_000)
    assert [(o.count, o.amount_inr) for o in s.options] == [(1, 8_00_00_000)]
