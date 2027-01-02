"""Turnover, payments, profit and solvency: figures read from the clause and compared with the company's accounts."""
from __future__ import annotations

import re
from dataclasses import replace
from datetime import date
from types import SimpleNamespace
from typing import Any

from app.services import clause_residue as residue
from app.services import compliance_rules as rules
from app.services.clause_text import (
    FY_RE, TIMES_RE, WHOLE_COST_RE, WORD_NUM, Threshold, find_dates, fmt_inr, fy_label, last_completed_fy, money_threshold, named_financial_years,
    req_money, sentences, squash, turnover_years, window_years,
)
from app.services.money_parse import bounded, header_scale
from app.services.rule_kinds import _WORDS, _about
from app.services.rule_papers import issue_limit
from app.services.rule_types import Context, Evaluation, KIND_LABEL, _ev, _short, _stand_in


_AS_ON_RE = re.compile(r"\b(?:i\.?\s*e\.?,?|as\s+(?:on|at|of)|ending|ended)\s+(?:the\s+)?(?:31(?:st)?\s*(?:of\s+)?march,?\s*(20\d\d)|31[./-]0?3[./-](20\d\d))", re.I)


def _own_words(text: str, figure: float | None, ctx: Context) -> tuple[list[str], set[str]]:
    """Words of a money clause that need no check: its figure under a "Rs. in lakhs" heading, the latest balance sheet date, the authority's name."""
    read = [m.group(0) for m in _AS_ON_RE.finditer(text) if ctx.tender.bid_date and int(m.group(1) or m.group(2)) == last_completed_fy(ctx.tender.bid_date)]
    if figure:
        read += [TIMES_RE, WHOLE_COST_RE]
        scale = header_scale(text)
        read += [m.group(0) for m in re.finditer(r"(?<![\d.,/])\d[\d,]*(?:\.\d+)?(?![\d%])", text)
                 if any(abs(float(m.group(0).rstrip(",").replace(",", "")) * k - figure) < 1 for k in {1, scale})]
    return read, {w.lower() for w in re.findall(r"[A-Za-z]{2,}", ctx.tender.authority or "")}


_OTHER_PROOF_RE = re.compile(r"\b(?:turn\s*-?\s*over|net\s*-?\s*worth|solvency|banker['’]?s?\s+certificate|working\s+capital|credit\s+(?:line|facility)|fixed\s+deposit|bank\s+guarantee)\b", re.I)


def _own_way(text: str, kind: str) -> tuple[str, list[str]]:
    """"Either a banker's certificate of Rs. X or net worth of Rs. Y": the part on `kind`, and the other ways. Empty when the clause is not of that plain shape."""
    parts = bounded(r"\s*\bor\b\s*", re.I).split(text)
    mine = [p for p in parts if re.search(_WORDS.get(kind, r"(?!)"), p, re.I)]
    rest = [p for p in parts if p not in mine]
    if len(mine) != 1 or not rest or len(rules.find_amounts(mine[0])) != 1 or re.search(r"\bwhichever\b|\band\b|;|%", text, re.I):
        return "", []
    if not all(len(rules.find_amounts(p)) == 1 and _OTHER_PROOF_RE.search(p) for p in rest):
        return "", []
    return mine[0], [re.sub(r"^.*?\b(?=either\b)", "", p, flags=re.I) for p in rest]


# "positive and not less than 20 per cent of the bid cost": more than being positive
_SHARE_WANTED_RE = re.compile(r"(?<!\bby\s)(?<!\bnot\s)\b(?:not\s+(?:be\s+)?less\s+than|at\s*least|minimum(?:\s+of)?|equal\s+to|more\s+than|exceed\w*)\s+(?:\w+\s+){0,2}?\d{1,3}(?:\.\d+)?\s*(?:%|per\s*cent)", re.I)


def _money_rule(kind: str, have: float | None, text: str, req: Any, ctx: Context, *, primary: bool, missing: str,
                fix: str) -> Evaluation:
    label = KIND_LABEL[kind]
    snippet = squash(getattr(req, "exact_snippet", "") or "")
    # The heading "Net worth and turnover" stands before every sentence, so it must not make the turnover sentence speak of net worth.
    said = _about(snippet if re.search(_WORDS.get(kind, r"(?!)"), snippet, re.I) else text, kind)
    mine, rest = _own_way(_about(snippet, kind), kind)
    given = req_money(req) if primary else None
    # The one figure kept for the clause may belong to its other condition: "turnover of Rs. 2 crore. Net worth should be positive."
    if given and given in rules.find_amounts(text) and given not in rules.find_amounts(said) and (rules.find_amounts(said) or re.search(r"\bpositive\b|\bnegative\b", said, re.I)):
        given = None
    th = money_threshold(mine or said, extracted=given,
                         estimated_inr=ctx.tender.estimated_inr)
    if have is None:
        return Evaluation("MISSING", kind, need=th.text() if th.known else None, rationale=f"{label} is not in your papers.",
                          how_to_fix=missing)
    row = Evaluation("NEEDS_REVIEW", kind, need=th.text(), have=fmt_inr(have))
    row.read, row.words = _own_words(text, th.high, ctx)
    if not th.known:
        if kind == "net_worth" and not _SHARE_WANTED_RE.search(said) and (m := re.search(r"\bpositive\b|\bnot\s+(?:be\s+)?negative\b", text, re.I)):
            row.need = "Positive net worth"
            return replace(row, read=[*row.read, m.group(0)], status="COMPLIANT" if have > 0 else "NON_COMPLIANT",
                           rationale=f"The tender asks for a positive net worth. Yours is {fmt_inr(have)}.",
                           evidence=_ev("finance", f"Net worth in Company › Finances ({fmt_inr(have)})"),
                           disqualifier=None if have > 0 else "Net worth is not positive")
        return replace(row, rationale=f"{th.problem} Yours is {fmt_inr(have)}.", confirmable=True, clause_unclear=True,
                       how_to_fix="Read the clause and compare it with your figure.")
    met = th.check(have)
    row.rationale = f"The tender asks for {th.phrase}. Yours is {fmt_inr(have)}."
    if mine and met is not None:
        if not met:
            return replace(row, confirmable=True, how_to_fix=f"Check if you can use the other way the clause gives: {rest[0][:160]}", rationale=f"{row.rationale} The clause gives another way to qualify.")
        row.read += rest
    if met is None:
        return replace(row, confirmable=True, clause_unclear=True, how_to_fix="Read the clause to see which figure applies to you.",
                       rationale=row.rationale + " Your figure falls between the figures the clause mentions.")
    if met and kind in ("net_worth", "working_capital") and re.search(r"\b(?:each|every|all)\s+(?:of\s+)?(?:the\s+)?(?:last|preceding|year)|"
                                                                      r"\bpositive\b[^;]{0,60}\byears?\b|\berod", text, re.I):
        return replace(row, confirmable=True, how_to_fix="Check your balance sheets for each year the clause names.",
                       rationale=row.rationale + " The clause also speaks of earlier years, and your papers show only the latest figure.")
    row.evidence = _ev("finance", f"{label} in Company › Finances ({fmt_inr(have)})")
    if met:
        return replace(row, status="COMPLIANT")
    row.shortfall = _short(have, th.high)
    if ctx.tender.bid_date and any(d.date() < date(last_completed_fy(ctx.tender.bid_date), 3, 31) for d in find_dates(said)):
        return replace(row, confirmable=True, shortfall=None, how_to_fix="Compare the balance sheet of the date in the clause.", rationale=row.rationale + " The clause asks for the figure on an earlier date, and your papers show only the latest one.")
    return replace(row, status="NON_COMPLIANT", how_to_fix=fix, disqualifier=f"{label}: {row.shortfall['text'].lower()}")


# ── Turnover, profit ─────────────────────────────────────────────────

# "best three financial years out of the last five", "any three FYs within the preceding five"
_ANY_N_RE = re.compile(r"\b(?:(?:taken|worked\s+out|calculated|computed|reckoned)\s+)?(?:(?:over|on|for|from)\s+)?(?:the\s+)?(?:any|best|top|highest)\s+(\d|one|two|three|four|five)\s*(?:\(\s*\w+\s*\)\s*)?(?:(?:best|financial|fiscal|accounting|consecutive)\s+)?(?:(?:years?|yrs?|fys?)\b\s*)?(?:turn\s*-?\s*overs?\s+)?(?:out\s+of|of|within|from|in|during|among)\b(?!\s+(?:rs|inr|₹))", re.I)
_SEGMENT_RE = re.compile(r"turn\s*-?\s*over\s+(?:\w+\s+){0,3}?(?:from|in|of|for)\s+(?:the\s+)?(?:execution\s+of\s+)?(?:similar|civil|"
                         r"construction|relevant|related|electrical|road|building|such|engineering|same)\b", re.I)


# "The previous years shall be given weightage of 10% per year to bring them to the current price level."
_RAISED_RE = re.compile(r"\b(?:brought|bring\w*|increas\w+|updat\w+|enhanc\w+|escalat\w+|weight\s*-?\s*ages?|index\w+)\b", re.I)
_PRICE_LEVEL_RE = bounded(r"\([^()]*\bprice\s+level\b[^()]*\)|[(,]?\s*\b(?:(?:after\s+being\s+|duly\s+)?updated\s+to|(?:at|brought\s+to)\s+(?:the\s+)?(?:current|present))\s+(?:the\s+)?(?:(?:current|present)\s+)?(?:price|cost(?:ing)?)\s+level\b[^().;]{0,120}?(?:below|table|\)|(?=[.;,]|$|\s+(?:shall|should|of|and)\b))\)?", re.I)
_PER_YEAR_RE = re.compile(r"(\d{1,2}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)[^.;]{0,30}?(?:per\s+annum|p\.?\s*a\b|per\s+year|annual|yearly|(?:every|each)\s+year)", re.I)


_RAISING_WORDS = set("""values figures brought bring bringing current present price prices level levels costing cost enhancing enhanced enhancement escalating escalated escalation updating updated update updation indexed index weightage given
simple compound compounded rate rates per annum p a year yearly every each calculated from date completion executed actual upto up to till previous day last tenders receipt submission factor factors table based worked multiplying multiplied adding added
increased increase increasing arrive arrived arriving present day add percent percentage cent weight age ages them given giving completed older earlier past base indicated considered inflation raised raise raising interest closing""".split())


def _raising_left(sentence: str) -> list[str]:
    """What a sentence on raising old figures to today's prices says beyond the rate and the dates."""
    text = _PER_YEAR_RE.sub(" ", re.sub(r"\d{1,2}(?:\.\d+)?\s*(?:%|per\s*cent|percent)", " ", sentence))
    return residue.leftover(re.sub(r"\b[\d.]+\b", " ", text), ["turnover", "bid_capacity", "similar_work"], words=_RAISING_WORDS)


def _surely(row: Evaluation, other: Evaluation | None) -> Evaluation:
    """The answer stands only when the clause read with the years it names for the papers gives the same answer."""
    if other is None or row.status not in ("COMPLIANT", "NON_COMPLIANT") or other.status == row.status:
        return row
    return replace(row, status="NEEDS_REVIEW", disqualifier=None, shortfall=None, evidence=[], confirmable=True, clause_unclear=True, how_to_fix="Read the clause to see which years it counts.",
                   rationale=f"{row.rationale} But the years it names for the papers are not these, and the answer changes with them.")


_TOTAL_RE = re.compile(r"\b(?:in\s+)?(?:cumulative(?:ly)?|aggregate|total(?!\s+(?:estimated|project|contract|tender|bid|cost|value\s+of))|combined|taken\s+together|put\s+together|altogether|sum\s+total)\b", re.I)
_MEASURES = {"total": _TOTAL_RE, "each": re.compile(r"\b(?:each|every)\b|\bper\s+(?:annum|year)\b", re.I), "average": re.compile(r"\baverage\b", re.I), "one": re.compile(r"\b(?:any\s+one|any\s+single|at\s*least\s+one|highest|peak)\b", re.I)}
_BAR_SPLIT_RE = bounded(r",?\s*\bout\s+of\s+which\b,?|,?\s*\b(?:and|with)\s+(?=(?:an?\s+|the\s+|its\s+|minimum\s+|at\s*least\s+)*(?:average|total|cumulative|aggregate|annual|turnover|not\s+less|rs\b))", re.I)


def _separate_bars(text: str) -> list[str]:
    """
    "Total turnover of three years Rs. 32 crore, out of which Rs. 10 crore in each year": one text for each figure, each
    with its own way of measuring. Empty when the clause is not of that plain shape.
    """
    if len(rules.find_amounts(text)) < 2 or re.search(r"\b(?:or|either|whichever|alternativ\w*)\b|/\s*or\b|%", text, re.I):
        return []
    parts, period = [p for s in sentences(text) for p in _BAR_SPLIT_RE.split(s) if p and p.strip()], ""
    with_figure = [p for p in parts if rules.find_amounts(p)]
    if any(len(rules.find_amounts(p)) != 1 for p in with_figure) or not all(re.search(_WORDS["turnover"], p, re.I) for p in with_figure):
        return []
    measures = [[k for k, rx in _MEASURES.items() if rx.search(p)] for p in with_figure]
    if any(len(m) != 1 for m in measures) or len({m[0] for m in measures}) != len(measures):
        return []
    if m := _PERIOD_RE.search(text):
        period = m.group(0)
    elif fys := named_financial_years(text):
        period = "during " + ", ".join(fy_label(y) for y in fys)
    return [p if window_years(p) or named_financial_years(p) or _MEASURES["one"].search(p) else f"{p.strip()} {period}" for p in with_figure] if period else []


def _all_bars(req: Any, bars: list[str], text: str, ctx: Context) -> Evaluation:
    """Every figure of the clause has to be met; one that is missed decides it."""
    rows = []
    for said in bars:
        own = _stand_in(req, said)
        own.title, own.numeric_value = "", None
        rows.append(_turnover(own, said, ctx, True))
    order = {"NON_COMPLIANT": 0, "MISSING": 1, "NEEDS_REVIEW": 2, "COMPLIANT": 3}
    worst = min(rows, key=lambda r: order.get(r.status, 2))
    return replace(worst, need="; and ".join(r.need for r in rows if r.need), read=[*(p for r in rows for p in r.read), *_MEASURES.values(), re.compile(r"\bout\s+of\s+which\b|\bthus\b|\brespectively\b", re.I)],
                   unread=[p for r in rows for p in r.unread], rationale=" ".join(r.rationale for r in rows), evidence=[e for r in rows for e in r.evidence] if worst.status == "COMPLIANT" else [])


# Not the financial years the papers are kept by; "assessment year 2024-25" is the financial year before it.
_OTHER_YEARS_RE = re.compile(r"\b(?:calendar|assessment|english|crop|academic)\s+years?\b", re.I)


def _with_other_years(text: str, kind: str, ctx: Context) -> str | None:
    """The clause as it reads with the other years it names: those of its papers, or its own period without the years listed beside it."""
    clause, named = _about(text, kind), _about(text, kind, True)
    if named != clause:
        years = ", ".join(fy_label(y) for y in named_financial_years(named))
        return f"{_YEARS_OF_RE.sub(' ', clause).rstrip(' .;')} during {years}"
    span = turnover_years(clause, ctx.tender.bid_date)
    return FY_RE.sub(" ", clause) if span and span.clash else None


def _turnover(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    if len(bars := _separate_bars(squash(getattr(req, "exact_snippet", "") or ""))) > 1:
        return _all_bars(req, bars, text, ctx)
    row = _turnover_raised(req, text, ctx, primary)
    other = _with_other_years(text, "turnover", ctx) if row.status in ("COMPLIANT", "NON_COMPLIANT") else None
    row = _surely(row, other and _turnover_raised(req, other, ctx, primary))
    if row.status in ("COMPLIANT", "NON_COMPLIANT") and (odd := _OTHER_YEARS_RE.search(_about(text, "turnover"))):
        return replace(row, status="NEEDS_REVIEW", disqualifier=None, shortfall=None, evidence=[], confirmable=True, clause_unclear=True, how_to_fix=f"Work out your figure for the {odd.group(0)} the clause names.",
                       rationale=f"{row.rationale} But the clause counts {odd.group(0)}, and your papers show financial years.")
    return row


def _turnover_raised(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    """Turnover, with older years raised to today's prices when the clause itself says so."""
    raising = [s for s in sentences(text) if _RAISED_RE.search(s) and _PER_YEAR_RE.search(s)]
    rate = float(_PER_YEAR_RE.search(raising[0]).group(1)) if raising else None
    table = None if raising else _PRICE_LEVEL_RE.search(text) if re.search(r"\bupdated\s+to\b|\bfactors?\b", text, re.I) else None
    span = turnover_years(_about(text, "turnover"), ctx.tender.bid_date)
    if (rate is None or rate > 20) and table is None or span is None or not ctx.company.turnover:
        return _turnover_at(req, text, ctx, primary)
    plain = " ; ".join(s for s in sentences(text) if s not in raising)
    plain = _PRICE_LEVEL_RE.sub(" ", plain)
    top, k = span.years[0], (rate or 10) / 100
    at = lambda extra: replace(ctx, company=ctx.company.copy(turnover={  # noqa: E731
        y: v * (1 + k * max(0, top - y + extra)) if rate is not None or extra else v for y, v in ctx.company.turnover.items()}))
    low, high = _turnover_at(req, plain, at(0), primary), _turnover_at(req, plain, at(1), primary)
    if low.status == high.status or low.status == "COMPLIANT":
        row = low if rate is not None or low.status == "COMPLIANT" else _turnover_at(req, plain, ctx, primary)
    else:
        row = replace(low, status="NEEDS_REVIEW", disqualifier=None, shortfall=None, confirmable=True, clause_unclear=True,
                      how_to_fix="Work out each year's turnover at current prices by the clause, then compare.",
                      rationale=low.rationale + " Raising older years to current prices decides this one, so work it out by the clause.")
    row.read = [*row.read, *raising, _PRICE_LEVEL_RE]
    row.unread = [*row.unread, *(p for s in raising or [m.group(0) for m in _PRICE_LEVEL_RE.finditer(text)] for p in _raising_left(s))]
    if rate is not None and row.status in ("COMPLIANT", "NON_COMPLIANT"):
        row.rationale += f" Older years are raised by {rate:g}% a year, as the clause says."
    return row


# "V/N or V whichever is less; V = advertised value, N = years for completion"
_VN_RE = re.compile(r"\bV\s*/\s*N\b['‘’\"“”]*(?:\s*(?:or|and|,)\s*['‘’\"“”]*V\b['‘’\"“”]*)?(?:\s*,?\s*which\s*ever\s+is\s+(?:less|lower))?")
_VN_MEANS_RE = re.compile(r"(?:\bwhere\b[\s,:]*)?(?<![\w/])['‘’\"“”]*[VN]['‘’\"“”]*\s*[=:-]\s*(?:the\s+)?(?:(?:advertised|estimated|tender(?:ed)?)\s+(?:value|cost)|number\s+of\s+years?|period\s+of\s+(?:completion|contract)|completion\s+period)"
                          r"(?:\s+(?:of|the|tender|bid|work|works|in|crores?|lakhs?|rupees|rs|prescribed|for|completion|contract|which|bids?|tenders?|have|has|been|are|is|invited|years?)\b)*", re.I)
_PAYMENTS_RE = re.compile(r"\bcontractual\s+payments?\b", re.I)


def _payments(text: str, ctx: Context, th: Threshold) -> Evaluation:
    """Railway rule: payments received over the past years plus this year so far, taken together."""
    c, bid = ctx.company, ctx.tender.bid_date
    row = Evaluation("NEEDS_REVIEW", "turnover", need=f"{th.text()} received in all" if th.known else "See clause", confirmable=True, clause_unclear=not th.known,
                     how_to_fix="Add up the payments in your TDS statement (Form 26AS) for the years the clause names.")
    n = window_years(text)
    if not (th.known and bid and n):
        return replace(row, rationale="The clause adds up contract payments over a period, and part of it could not be read.")
    this_year = last_completed_fy(bid) + 1 if re.search(r"\bcurrent\s+(?:financial\s+)?year\b", text, re.I) else None
    years = [last_completed_fy(bid) - i for i in range(n)]
    known = {y: c.turnover[y] for y in [*years, *([this_year] if this_year else [])] if y in c.turnover}
    total = sum(known.values())
    row.have = f"{fmt_inr(total)} in all" if known else None
    row.rationale = f"The tender asks for {th.phrase} of contract payments in all over {', '.join(fy_label(y) for y in reversed(years))}{' and this year so far' if this_year else ''}. Your turnover for these years adds up to {fmt_inr(total)}."
    row.read = [*_period_words(text, SimpleNamespace(years=years)), residue.PCT_OF_BASE_RE,
                re.compile(r"\b(?:must\s+have\s+)?received\b|\bcontractual\s+payments?\b|\band\s+(?:in\s+)?(?:the\s+)?current\s+financial\s+year\b(?:\s+up\s*to\s+(?:the\s+)?(?:end\s+of\s+the\s+previous\s+month\b[^.;,]{0,40}?invited|date\s+of\s+(?:\w+\s+){1,5}))?|\b(?:advertised|total|sum)\b", re.I)]
    if th.check(total):
        return replace(row, status="COMPLIANT", confirmable=False, how_to_fix=None, evidence=_ev("finance", f"Turnover adds up to {fmt_inr(total)} (Company › Finances)"))
    if gone := [y for y in years if y not in c.turnover]:
        return replace(row, status="MISSING", confirmable=False, shortfall=_short(total, th.high), how_to_fix="Add turnover for " + ", ".join(fy_label(y) for y in gone) + " in Company › Finances.")
    if this_year and this_year not in c.turnover:
        return replace(row, rationale=row.rationale + " Payments received this year are not in your papers and may cover the rest.")
    gap = _short(total, th.high)
    return replace(row, status="NON_COMPLIANT", confirmable=False, shortfall=gap, disqualifier=f"Contract payments: {gap['text'].lower()}",
                   how_to_fix="Payments of past years cannot be changed. A joint venture partner is the usual route, if this tender allows one.")


# "achieved in at least two financial years, in the last five years, a minimum annual turnover of ..."
_SOME_YEARS_RE = re.compile(r"\bin\s+(?:at\s*least|any|a\s+minimum\s+of)\s+(two|three|2|3)\s*(?:\(\s*\w+\s*\)\s*)?(?:financial\s+)?years\s*,?\s*(?:out\s+of|of|in|during|within)\s+(?=(?:the\s+)?(?:last|preceding|previous|past)\b)", re.I)


# The bid form's own line: "Minimum Average Annual Turnover of the bidder (For 3 Years) 8 Lakh (s)": the last three years.
_FORM_YEARS_RE = re.compile(r"\(\s*for\s+(?:the\s+)?\d\s+years?\s*\)", re.I)


def _number_word(n: int) -> str:
    return next((w for w, v in WORD_NUM.items() if v == n and w.isascii()), str(n))


def _some_years(clause: str, ctx: Context, th: Threshold, some: re.Match) -> Evaluation:
    """So many years of the period must each reach the figure."""
    n, span, t = WORD_NUM.get(some.group(1).lower()) or int(some.group(1)), turnover_years(clause, ctx.tender.bid_date), ctx.company.turnover
    row = Evaluation("NEEDS_REVIEW", "turnover", need=f"{th.text()} in {n} years", have=_years_text(t), confirmable=True)
    if span is None or len(span.years) <= n:
        return replace(row, clause_unclear=True, rationale="We could not tell which years count. Compare the clause with your turnover.")
    good, unknown = [y for y in span.years if y in t and th.check(t[y])], [y for y in span.years if y not in t]
    row.read = [*_period_words(clause, span), some.group(0), re.compile(r"\bachieved\b|\bannual\s+financial\b", re.I)]
    row.rationale = f"The tender asks for {th.phrase} in at least {n} of the last {len(span.years)} years. You reached it in {len(good)}."
    if len(good) >= n:
        return replace(row, status="COMPLIANT", confirmable=False, evidence=_ev("finance", f"Turnover in {', '.join(fy_label(y) for y in good)} (Company › Finances)"))
    if len(good) + len(unknown) >= n:
        return replace(row, status="MISSING", confirmable=False, how_to_fix="Add turnover for " + ", ".join(fy_label(y) for y in unknown) + " in Company › Finances.")
    if any(t.get(y, 0) >= th.low for y in span.years if y not in good):
        return replace(row, clause_unclear=True, rationale=row.rationale + " Some years are at the edge of the figure.")
    return replace(row, status="NON_COMPLIANT", confirmable=False, disqualifier=f"Turnover: {th.text()} reached in {len(good)} years, {n} needed",
                   how_to_fix="Turnover of past years cannot be changed. A joint venture partner is the usual route, if this tender allows one.")


# "Where the firm was formed less than three years ago, the average shall be taken only over the financial years completed since its formation"
_YOUNG_FIRM_RE = re.compile(r"\b(?:formed|incorporated|established|registered|started|constituted|set\s+up|founded)\b[^.;]{0,30}?\bless\s+than\b[^.;]{0,30}?\byears?\b[^.;]{0,60}?\baverage\b[^.;]{0,60}?\b(?:(?:completed\s+)?since\s+(?:its|their|the)\s+(?:formation|incorporation|inception|establishment)|years?\s+(?:that\s+)?(?:it|they|the\s+firm|the\s+company)\s+(?:has|have)\s+(?:completed|been\s+in\s+existence))", re.I)
_YEARS_OF_RE = re.compile(r"\b(?:during|for|in|of|over)\s+(?:the\s+)?(?:last|previous|preceding|past)\s+\w+\s+(?:consecutive\s+)?(?:financial\s+)?years?\b(?:\s+(?:ending|ended)\s+(?:on\s+)?[\d./-]{8,10})?", re.I)


def _turnover_at(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    c, clause = ctx.company, _about(text, "turnover") if not _PAYMENTS_RE.search(text) or re.search(_WORDS["turnover"], text, re.I) else text
    th = money_threshold(clause, extracted=req_money(req) if primary else None, estimated_inr=ctx.tender.estimated_inr)
    by_years = _VN_RE.search(text) if not th.known else None
    if by_years and ctx.tender.estimated_inr and ctx.tender.contract_years:
        v, n = ctx.tender.estimated_inr, ctx.tender.contract_years
        bar = int(round(min(v, v / n) if re.search(r"which", by_years.group(0), re.I) else v / n))
        th = Threshold(low=bar, high=bar)
    row = Evaluation("NEEDS_REVIEW", "turnover", need=th.text() if th.known else None)
    if (some := _SOME_YEARS_RE.search(clause)) and th.known and c.turnover and not re.search(r"\baverage\b", clause, re.I):
        return _some_years(clause, ctx, th, some)
    if _PAYMENTS_RE.search(clause) and not re.search(_WORDS["turnover"], clause, re.I) and c.turnover:
        return _payments(clause, ctx, th)
    if not c.turnover and not c.undated_turnover:
        return replace(row, status="MISSING", rationale="Your yearly turnover is not in your papers.",
                       how_to_fix="Add turnover for each year in Company › Finances, or upload your CA turnover certificate.")
    if not th.known:
        return replace(row, need="See clause", have=_years_text(c.turnover), confirmable=True, clause_unclear=True,
                       rationale=f"{th.problem} Compare the clause with your turnover.",
                       how_to_fix="Read the clause and compare it with your yearly turnover.")
    span = turnover_years(clause, ctx.tender.bid_date)
    if span is not None and c.registration_year and (young := _YOUNG_FIRM_RE.search(text)) and (lived := [y for y in span.years if y > c.registration_year]) and len(lived) < len(span.years) and all(y in c.turnover for y in lived):
        # The clause itself averages a new firm over the years it has completed.
        plain = " ; ".join(s for s in sentences(text) if young.group(0) not in s)
        shown = " and ".join(fy_label(y) for y in lived)
        row = _turnover_at(req, f"{_YEARS_OF_RE.sub(' ', plain)} during {', '.join(f'{y - 1}-{y % 100:02d}' for y in lived)}", ctx, primary)
        return replace(row, read=[*row.read, *_period_words(text, span), re.compile(rf"(?:\b(?:if|where|when|in\s+case)\s+)?(?:the\s+|a\s+)?(?:(?:firm|company|bidder|agency)\s+)?(?:(?:is|was|has\s+been|were)\s+)?{re.escape(young.group(0))}", re.I)], rationale=f"{row.rationale} Your company started in {c.registration_year}, so the clause counts only {shown}.")
    if span is None:
        return replace(row, have=_years_text(c.turnover), confirmable=True,
                       rationale="The closing date was not found, so we cannot tell which years count.",
                       how_to_fix="Check the closing date in the tender, then compare the right years.")
    known = {y: c.turnover[y] for y in span.years if y in c.turnover}
    missing = [y for y in span.years if y not in c.turnover]
    own, row.words = _own_words(clause, th.high, ctx)
    row.read = own + _period_words(text, span) + ([_VN_RE, _VN_MEANS_RE] if by_years else [])
    any_n = _ANY_N_RE.search(clause)
    average_word = re.search(r"\baverage\b|\bavg\b|औसत", clause + " " + (req.title or "" if primary else ""), re.I)
    each = re.search(r"\b(?:in\s+)?each\s+(?:of|year|financial)|\bevery\s+year|प्रत्येक\s+(?:वित्तीय\s+)?वर्ष|\ball\s+(?:the\s+)?(?:last\s+)?(?:three|3|five|5)\s+years", clause, re.I)
    if not each and not average_word and window_years(clause):       # "in the last 3 years ... minimum of Rs. 500 lakhs p.a."
        each = re.search(r"\b(?:lakhs?|lacs?|crores?|cr|/-)\.?\s*(?:p\.?\s*a\b|per\s+(?:annum|year)|every\s+year|each\s+year|annually)", clause, re.I)
        if each:
            row.read.append(re.compile(r"\bp\.?\s*a\b\.?|\bper\s+(?:annum|year)\b|\bannually\b", re.I))
    if both := bounded(r",?\s*\bboth\s+(?=(?:over|for|during|in)\s+the\s+(?:last|past|previous|preceding)\b)", re.I).search(clause):
        row.read.append(both.group(0))
    best = re.search(r"\b(?:any\s+one|at\s*least\s+one|any\s+of\s+the|(?:the\s+)?(?:highest|peak)\s+(?:(?:annual|yearly|financial)\s+)*turn\s*-?\s*over(?:\s+(?:reached|achieved|attained))?)\b", clause, re.I)
    total = _TOTAL_RE.search(clause)
    years = ", ".join(fy_label(y) for y in span.years)
    if any_n and len(known) >= (n := WORD_NUM.get(any_n.group(1).lower()) or int(any_n.group(1))):
        # "the best three years out of the last five financial years ending 31.03.2026"
        k = len(span.years)
        for said in _ANY_N_RE.finditer(text):        # the title and the clause may both say it
            if said.group(1).lower() in (str(n), _number_word(n)):
                row.read += [said.group(0), re.compile(re.escape(said.group(0)) + rf"\s*(?:the\s+)?(?:(?:last|past|previous|preceding|immediate|following)\s+)*(?:{k}|{_number_word(k)})\s*(?:\(\s*\w+\s*\)\s*)?(?:consecutive\s+)?(?:financial\s+)?years?\b", re.I)]
        top = sorted(known.values(), reverse=True)[:n]
        have, label, missing_ok = sum(top) / n, f"Average of your best {n} years" if n > 1 else "Best year", True
        readings = [have]
    elif best and known:
        row.read += [re.compile(r"\bin\s+at\s*least\s+one\s+(?=of\s+(?:the\s+)?(?:last|past|preceding|previous))", re.I), re.compile(re.escape(best.group(0)) + r"(?:\s+(?:financial\s+)?years?)?", re.I)]
        if not re.search(r"\bnot\b|\bnever\b|\bno\b", clause, re.I):
            row.read.append(re.compile(r"\b(?:should|must|shall)\s+have\s+(?:crossed|reached|touched|recorded)\b", re.I))
        have, label, missing_ok = max(known.values()), "Best year", True
        readings = [have]
    elif missing:
        need_years = " and ".join(fy_label(y) for y in missing)
        return replace(row, status="MISSING", have=_years_text(known) if known else _years_text(c.turnover),
                       rationale=f"The tender looks at {years}. Your turnover for {need_years} is not in your papers"
                                 + (". A yearly figure without its year cannot be used." if c.undated_turnover and not known else ".")
                                 + (f" {span.note}" if span.note else ""),
                       shortfall={"text": f"Turnover for {need_years} not added"},
                       how_to_fix=f"Add turnover for {need_years} in Company › Finances.")
    else:
        missing_ok = False
        mean = sum(known.values()) / len(span.years)
        if total:
            have, label, readings = sum(known.values()), "Total", [sum(known.values())]
            row.read.append(_TOTAL_RE)
            if re.search(r"\baverage\b|\bannual|\byearly|औसत|वार्षिक", _about(getattr(req, "exact_snippet", None) or clause, "turnover"), re.I):     # a total of yearly turnover, or of one year
                readings += [mean, min(known.values())]
        elif each:
            row.read.append(re.compile(r"\b(?:in\s+)?(?:each|every)\s+(?:of\s+)?(?:the\s+)?(?:last\s+)?(?:financial\s+)?(?:years?)?|\ball\b|प्रत्येक\s+(?:वित्तीय\s+)?वर्ष", re.I))
            have, label, readings = min(known.values()), "Lowest year", [min(known.values())]
        else:
            have, label, readings = mean, "Average", [mean]
            if not average_word or not span.stated and not _FORM_YEARS_RE.search(clause):     # wording leaves room: the worst and best reading must agree
                readings += [min(known.values()), max(known.values())]
        if average_word and th.low != th.high:           # e.g. an average and a separate bar for a single year
            readings.append(min(known.values()) if min(known.values()) < th.low else have)
    verdicts = {th.check(v) for v in readings}
    row.have = f"{label} {fmt_inr(have)}"
    row.evidence = _ev("finance", f"{label} turnover {fmt_inr(have)} over {years} (Company › Finances)")
    row.rationale = f"The tender asks for {th.phrase} over {years}. {label}: {fmt_inr(have)}."
    if span.note:
        row.rationale += f" {span.note}"
    if verdicts == {True}:
        if _SEGMENT_RE.search(clause):
            return replace(row, confirmable=True, rationale=row.rationale + " The clause counts only turnover from a particular kind of "
                           "work; your papers show total turnover.", how_to_fix="Check how much of your turnover is from that kind of work.")
        return replace(row, status="COMPLIANT")
    if verdicts == {False}:
        if missing_ok and missing:
            return replace(row, status="MISSING", shortfall=_short(have, th.high), rationale=row.rationale + " Some years are not added yet.",
                           how_to_fix="Add the missing years: " + ", ".join(fy_label(y) for y in missing) + ".")
        row.shortfall = _short(have, th.high, "average turnover" if label == "Average" else "turnover")
        return replace(row, status="NON_COMPLIANT", disqualifier=f"Turnover: {row.shortfall['text'][0].lower()}{row.shortfall['text'][1:]}",
                       how_to_fix="Turnover of past years cannot be changed. A joint venture partner is the usual route, if this tender allows one.")
    return replace(row, confirmable=True, clause_unclear=True, how_to_fix="Read the clause to see which years and which figure it uses.",
                   rationale=row.rationale + " The wording can be read in more than one way, and the answer changes with it.")


_PERIOD_RE = re.compile(r"\b(?:(?:during|within|in|over|for|of)\s+)?(?:the\s+)?(?:immediate(?:ly)?\s+)?(?:last|previous|preceding|past|पिछले|विगत|गत)\s+(?:immediate(?:ly)?\s+|लगातार\s+)?(?:preceding\s+)?"
                        r"(?:(\d{1,2}|[a-z]+|एक|दो|तीन|चार|पांच|पाँच|सात|दस)(?:\s*\(\s*[\w ]+\s*\))?(?:\s+|-))?(?:(?:consecutive|completed|financial|audited|accounting|वित्तीय)\s+){0,3}(?:years?|yrs?|fys?|वर्षों|वर्ष|साल)(?:\s+में)?", re.I)
_YEAR_END_WORDS_RE = re.compile(r"\b(?:ending|ended|as\s+on|upto|up\s+to|till)\s+(?:on\s+)?(?:the\s+)?(?:31(?:st)?\s*(?:of\s+)?mar(?:ch)?,?\s*20\d\d|31[./-]0?3[./-](20\d\d))(?:\s+of\s+the\s+(?:previous|preceding|last)\s+financial\s+year\b)?", re.I)


def _period_words(clause: str, span: Any) -> list[Any]:
    """The words that name the period, when the period they name is the one that was tested."""
    out: list[Any] = [_YEAR_END_WORDS_RE] if len({re.findall(r"20\d\d", m.group(0))[0] for m in _YEAR_END_WORDS_RE.finditer(clause)}) == 1 else []
    n = len(span.years)
    for m in _PERIOD_RE.finditer(clause):
        if (window_years(m.group(0)) or 1) == n:
            out.append(m.group(0))
    out += [m.group(0) for m in re.finditer(rf"\(?\b(?:for|in|of)\s+(?:the\s+)?0?{n}\s+(?:financial\s+)?years?\b\)?", clause, re.I)]
    if fys := named_financial_years(clause):
        if set(fys) == set(span.years):
            out.append(re.compile(r"\b(?:(?:in|for|during)\s+)?(?:the\s+)?(?:financial\s+years?|fy|years?)?\s*(?<!\d)20\d\d\s*[-–/]\s*(?:20\d\d|\d\d)(?!\d)(?:\s*(?:to|till|upto|up\s+to)(?=\s))?", re.I))
    return out


def _years_text(t: dict[int, float]) -> str | None:
    return ", ".join(f"{fy_label(y)}: {fmt_inr(v)}" for y, v in sorted(t.items(), reverse=True)[:5]) or None


# "in each of the last three years", "for the last three consecutive years": a single loss fails it.
_EVERY_YEAR_RE = re.compile(r"\b(?:in|for|during)\s+(?:each|every|all)\s+(?:of\s+)?(?:the\s+)?(?:last|past|preceding|previous|year)|\b(?:last|past|preceding|previous)\s+\w+\s*(?:\(\s*\w+\s*\)\s*)?consecutive\b", re.I)
_SHEETS_RE = re.compile(r"\b(?:during\s+|in\s+)?(?:the\s+)?(?:available\s+)?last\s+(\w+)\s*(?:\(\s*\w+\s*\)\s*)?(?:consecutive\s+)?(?:audited\s+)?balance\s+sheets?\b", re.I)


_ONE_YEAR_PROFIT_RE = re.compile(r"\b(?:earned|made|shown|recorded|have|had)\s+(?:a\s+)?(?:net\s+)?profits?\s+(?:at\s*least\s+in\s+(?:any\s+)?one|in\s+at\s*least\s+(?:any\s+)?one|in\s+any\s+one)\s+(?:financial\s+)?year\b(?:\s+out)?", re.I)


# "no loss for any consecutive two years during the last three", "loss in any two consecutive years"
_LOSS_RUN_RE = re.compile(r"\b(?:(?:for|in|during)\s+)?(?:any\s+)?(?:consecutive(?:ly)?\s+(two|three|2|3)|(?<!last\s)(?<!preceding\s)(?<!previous\s)(?<!past\s)(?<!immediate\s)\b(two|three|2|3)\s*(?:\(\s*\w+\s*\)\s*)?consecutive)\s+(?:financial\s+)?years\b", re.I)


# "in two consecutive financial years out of the last five"
_RUN_OF_RE = re.compile(r"\bconsecutive\s+(?:financial\s+)?years\s+out\s+of\b", re.I)


# "लगातार लाभ में रही हो", "किसी भी वर्ष में हानि न हो", "किसी एक वर्ष में हानि होने पर निविदा अमान्य"
_HI_NO_LOSS_RE = re.compile(r"(?:लगातार|प्रत्येक\s+(?:वित्तीय\s+)?वर्ष|सभी\s+वर्षों?)\s+(?:में\s+)?(?:शुद्ध\s+)?लाभ|किसी\s+(?:भी\s+)?(?:एक\s+)?(?:वित्तीय\s+)?वर्ष\s+(?:में\s+)?(?:भी\s+)?(?:हानि|घाटा)(?:\s+(?:नहीं|न(?=\s)|होने\s+पर))")


def _count_of(word: str) -> int:
    return WORD_NUM.get(word.lower()) or (int(word) if word.isdigit() else 0)


_N_WORD = r"(one|two|three|four|five|[1-5])\s*(?:\(\s*\w+\s*\)\s*)?"
# "a profit in at least three of the last five years, and the latest of the five must be one of them"
_PROFIT_YEARS_RE = re.compile(rf"\bprofits?\s+(?:in|for|during)\s+(?:at\s*least|a\s+minimum\s+of|minimum|any)\s+{_N_WORD}(?:years?\s+)?(?:out\s+)?of\b", re.I)
_NEWEST_TOO_RE = bounded(r",?\s*\band\s+(?:in\s+)?the\s+(?:latest|last|most\s+recent)\s+(?:(?:year\s+)?of\s+(?:the|these|those)\s+\w+|(?:financial\s+)?year)(?:\s+(?:must|should|shall)\s+be\s+(?:one\s+of\s+them|among\s+them|a\s+profit\w*|in\s+profit))", re.I)
# "a firm that has closed its books in loss in two or more of the last five years will not be considered"
_LOSS_YEARS_OUT_RE = re.compile(rf"\bloss(?:es)?\s+(?:in|for|during)\s+{_N_WORD}or\s+more\b(?:\s+(?:years?\s+)?(?:out\s+)?of\b)?", re.I)
_LOSS_SHUTS_RE = re.compile(r"\b(?:(?:shall|will|is|are|would|must)\s+not\s+(?:be\s+)?(?:considered|eligible|allowed|accepted|qualify|qualified|entertained)|(?:shall|will|is|are|stands?)\s+(?:be\s+)?(?:rejected|disqualified|ineligible|not\s+eligible))\b", re.I)
_ANY_ORDER_RE = bounded(r",?\s*\bwhether\s+or\s+not\s+(?:\w+\s+){1,4}(?:follow\s+one\s+another|consecutive|in\s+a\s+row)\b|\bclosed\s+(?:its|their)\s+books\s+in\b", re.I)
_OVERLOOKED_RE = re.compile(r"\b(?:will|shall|may)\s+be\s+(?:overlooked|ignored|condoned|excused|allowed|permitted)\b(?=[^;]*$)|\b(?:a\s+firm\s+with\s+)?loss(?:es)?\s+in\s+more\s+years\s+than\s+(?:that|this)\s+(?:is|will\s+be|shall\s+be)\s+(?:disqualified|rejected|not\s+eligible)", re.I)


def _profit(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    other = _with_other_years(text, "profit", ctx)
    return _surely(_profit_at(_about(text, "profit"), ctx), other and _profit_at(other, ctx))


def _profit_at(clause: str, ctx: Context) -> Evaluation:
    span = turnover_years(clause, ctx.tender.bid_date, default_n=5)
    row = Evaluation("NEEDS_REVIEW", "profit", need=squash(clause)[:160], confirmable=True,
                     how_to_fix="Mark profit or loss for each year in Company › Finances.")
    if span is None:
        return replace(row, rationale="The closing date was not found, so we cannot tell which years count.")
    row.read = _period_words(clause, span) + [m.group(0) for m in _SHEETS_RE.finditer(clause) if (WORD_NUM.get(m.group(1).lower()) or m.group(1)) in (len(span.years), str(len(span.years)))]
    p = ctx.company.profit
    missing = [y for y in span.years if y not in p]
    row.have = ", ".join(f"{fy_label(y)}: {'profit' if p[y] else 'loss'}" for y in span.years if y in p) or None
    if missing:
        return replace(row, status="MISSING", confirmable=False,
                       shortfall={"text": f"Profit or loss for {', '.join(fy_label(y) for y in missing)} not added"},
                       rationale=f"The tender looks at {', '.join(fy_label(y) for y in span.years)}. Some years are not marked as profit or loss.")
    losses = [y for y in span.years if not p[y]]
    if hi := re.search(r"(एक|दो|तीन)\s+(?:(?:वित्तीय\s+)?(?:वर्ष(?:ों)?|साल)\s+)?से\s+अधिक\s+(?:(?:वित्तीय\s+)?(?:वर्ष(?:ों)?|साल)\s+)?(?:में\s+|के\s+लिए\s+)?(?:कोई\s+)?(?:की\s+)?(?:हानि|घाटा)\s+(?:नहीं|न(?=\s))", clause):
        n = {"एक": 1, "दो": 2, "तीन": 3}[hi.group(1)]
        row.read.append(hi.group(0))
        return replace(row, status="COMPLIANT" if len(losses) <= n else "NON_COMPLIANT", confirmable=False, how_to_fix=None,
                       evidence=_ev("finance", f"Loss in {len(losses)} of {len(span.years)} years") if len(losses) <= n else [],
                       rationale=f"The tender allows a loss in up to {n} years. You had {len(losses)}.",
                       disqualifier=None if len(losses) <= n else f"Profit record: loss in {len(losses)} years, {n} allowed")
    if at_least := _PROFIT_YEARS_RE.search(clause):
        n, good = _count_of(at_least.group(1)), [y for y in span.years if p[y]]
        newest = _NEWEST_TOO_RE.search(clause)
        row.read += [at_least.group(0), *([newest.group(0)] if newest else [])]
        ok = len(good) >= n and (not newest or p[span.years[0]])
        if 0 < n < len(span.years):
            return replace(row, status="COMPLIANT" if ok else "NON_COMPLIANT", confirmable=False, how_to_fix=None if ok else "Past accounts cannot be changed. A joint venture partner is the usual route, if this tender allows one.",
                           evidence=_ev("finance", f"Profit in {', '.join(fy_label(y) for y in good)}") if ok else [],
                           rationale=f"The tender asks for a profit in at least {n} of these {len(span.years)} years{' and in the latest one' if newest else ''}. You made a profit in {', '.join(fy_label(y) for y in good) or 'none of them'}.",
                           disqualifier=None if ok else f"Profit record: profit in {len(good)} of {len(span.years)} years" + (", and a loss in the latest one" if newest and not p[span.years[0]] else ""))
    if (out := _LOSS_YEARS_OUT_RE.search(clause)) and _LOSS_SHUTS_RE.search(clause):
        n = _count_of(out.group(1))
        row.read += [out.group(0), _LOSS_SHUTS_RE, _ANY_ORDER_RE]
        ok = len(losses) < n
        return replace(row, status="COMPLIANT" if ok else "NON_COMPLIANT", confirmable=False, how_to_fix=None, evidence=_ev("finance", f"Loss in {len(losses)} of {len(span.years)} years") if ok else [],
                       rationale=f"The tender shuts out a firm with a loss in {n} or more of these years. You had {len(losses)}.", disqualifier=None if ok else f"Profit record: loss in {len(losses)} years")
    row.read.append(_OVERLOOKED_RE)
    allowed = re.search(r"\bloss\w*\s*(?:\([^()]{0,80}\)\s*)?(?:in|for|during)\s+(?:not\s+)?more\s+than\s+(\w+)", clause, re.I)
    if losses and (every := _HI_NO_LOSS_RE.search(clause)):
        return replace(row, status="NON_COMPLIANT", confirmable=False, read=[*row.read, every.group(0)], disqualifier=f"Profit record: loss in {', '.join(fy_label(y) for y in losses)}",
                       rationale=f"The tender allows no loss in these years. You had a loss in {', '.join(fy_label(y) for y in losses)}.",
                       how_to_fix="Past accounts cannot be changed. A joint venture partner is the usual route, if this tender allows one.")
    if losses and (run := _LOSS_RUN_RE.search(clause)):
        n = WORD_NUM.get((run.group(1) or run.group(2)).lower()) or int(run.group(1) or run.group(2))
        if 1 < n < len(span.years):
            streak = max((k for y in losses for k in range(1, len(span.years) + 1) if all(y - i in losses for i in range(k))), default=0)
            row.read += [run.group(0), *([re.compile(r"\bout\s+of\s+(?:the\s+)?(?:last|past|preceding|previous)\s+\w+\b(?:\s+(?:financial\s+)?years?)?", re.I)] if window_years(clause) in (None, len(span.years)) and _RUN_OF_RE.search(clause) else [])]
            ok = streak < n
            return replace(row, status="COMPLIANT" if ok else "NON_COMPLIANT", confirmable=False, how_to_fix=None if ok else "Past accounts cannot be changed. A joint venture partner is the usual route, if this tender allows one.",
                           evidence=_ev("finance", f"No {n} loss years in a row in {', '.join(fy_label(y) for y in reversed(span.years))}") if ok else [],
                           rationale=f"The tender does not allow a loss in {n} years in a row. You had a loss in {', '.join(fy_label(y) for y in losses)}.",
                           disqualifier=None if ok else f"Profit record: loss in {streak} years in a row")
    if not losses:
        return replace(row, status="COMPLIANT", confirmable=False, rationale="You made a profit in every year the tender looks at.",
                       evidence=_ev("finance", f"Profit in {', '.join(fy_label(y) for y in span.years)}"), how_to_fix=None)
    if allowed:
        w = allowed.group(1).lower()
        row.read.append(allowed.group(0))
        n = int(w) if w.isdigit() else WORD_NUM.get(w)
        if n is not None:
            ok = len(losses) <= n
            return replace(row, status="COMPLIANT" if ok else "NON_COMPLIANT", confirmable=False,
                           evidence=_ev("finance", f"Loss in {len(losses)} of {len(span.years)} years") if ok else [],
                           rationale=f"The tender allows a loss in up to {n} years. You had {len(losses)}.",
                           disqualifier=None if ok else f"Profit record: loss in {len(losses)} years, {n} allowed")
    if re.search(r"\b(?:before|prior\s+to)\s+(?:\w+\s+)?(?:tax\w*|depreciation|interest)\b|\b(?:cash|operating|gross)\s+(?:profits?|loss\w*)|\bebitda\b|\bpbt\b", clause, re.I):
        return replace(row, clause_unclear=True, rationale=f"You had a loss in {', '.join(fy_label(y) for y in losses)}. The clause counts profit in another way than your papers do.")
    if re.search(r"\b(?:earned|made|have|having|show\w*|recorded)\s+(?:a\s+)?(?:net\s+)?profits?\b|\bprofit\s*-?\s*making\b|\b(?:profitable|positive)\b", clause, re.I) and _EVERY_YEAR_RE.search(clause):
        return replace(row, status="NON_COMPLIANT", confirmable=False, disqualifier=f"Profit record: loss in {', '.join(fy_label(y) for y in losses)}",
                       rationale=f"The tender asks for a profit in every year. You had a loss in {', '.join(fy_label(y) for y in losses)}.",
                       how_to_fix="Past accounts cannot be changed. A joint venture partner is the usual route, if this tender allows one.")
    if once := _ONE_YEAR_PROFIT_RE.search(clause):
        good = [y for y in span.years if p[y]]
        row.read.append(once.group(0))
        return replace(row, status="COMPLIANT" if good else "NON_COMPLIANT", confirmable=False, how_to_fix=None if good else "Past accounts cannot be changed. A joint venture partner is the usual route, if this tender allows one.",
                       rationale=f"The tender asks for a profit in at least one of these years. You made a profit in {', '.join(fy_label(y) for y in good) or 'none of them'}.",
                       evidence=_ev("finance", f"Profit in {', '.join(fy_label(y) for y in good)}") if good else [], disqualifier=None if good else "Profit record: no profit in any of the years asked for")
    if re.search(r"\b(?:no|not|never)\b[^.;]{0,40}?\bloss(?:es)?\s+(?:in|during|for)\s+(?:any|either|each|the\s+last|last|the\s+preceding|the\s+previous)\b", clause, re.I) and not re.search(r"\bout\s+of\b|\bmore\s+than\b|\bcash\s+loss", clause, re.I):
        return replace(row, status="NON_COMPLIANT", confirmable=False, disqualifier=f"Profit record: loss in {', '.join(fy_label(y) for y in losses)}",
                       rationale=f"The tender allows no loss in these years. You had a loss in {', '.join(fy_label(y) for y in losses)}.",
                       how_to_fix="Past accounts cannot be changed. A joint venture partner is the usual route, if this tender allows one.")
    return replace(row, rationale=f"You had a loss in {', '.join(fy_label(y) for y in losses)}. Read the clause to see if that is allowed.",
                   clause_unclear=True)


def _yearly_cost(text: str, ctx: Context) -> tuple[str, Context]:
    """"100% of the annualised tender value": the estimated cost of one year of the contract."""
    t, est, n = _ANNUALISED_RE.sub(" ", text), ctx.tender.estimated_inr, ctx.tender.contract_years
    if t == text or not est or not n:
        return text, ctx
    return t, replace(ctx, tender=replace(ctx.tender, estimated_inr=est / max(n, 1)))


_ANNUALISED_RE = re.compile(r"\bannuali[sz]ed\s+(?=(?:estimated\s+)?(?:tender|contract|bid|cost|value|estimated))", re.I)


def _solvency(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    c = ctx.company
    row = _money_rule("solvency", c.solvency, text, req, ctx, primary=primary,
                      missing="Add the amount and date of your bank solvency certificate in Company › Finances.",
                      fix="Ask your bank for a solvency certificate of the higher amount.")
    if row.status != "COMPLIANT":
        return row
    rule = issue_limit(text, ctx.tender)
    if rule is None:
        return row
    row.read = [*row.read, rule.quote]
    if c.solvency_issued is None or rule.sure is None:
        return replace(row, status="NEEDS_REVIEW", evidence=[], confirmable=False,
                       rationale=row.rationale + f" The certificate must be {rule.label}, and " +
                       ("its date is not in your papers." if c.solvency_issued is None else "the closing date was not found."),
                       how_to_fix="Add the date on your solvency certificate in Company › Finances." if c.solvency_issued is None else
                       "Check the closing date in the tender.")
    if c.solvency_issued >= rule.sure:
        return row
    dated = f"Your certificate is dated {c.solvency_issued:%d %b %Y}. The tender wants one {rule.label}."
    fresh = "Ask your bank for a fresh solvency certificate before the closing date."
    if c.solvency_issued >= rule.failed_before:
        return replace(row, status="NEEDS_REVIEW", evidence=[], confirmable=True, rationale=dated + " It is at the edge of that period.", how_to_fix=fresh)
    return replace(row, status="NON_COMPLIANT", evidence=[], disqualifier=f"Solvency certificate is not {rule.label}", rationale=dated, how_to_fix=fresh)
