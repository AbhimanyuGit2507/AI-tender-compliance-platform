"""Bid capacity: the formula the notice gives, with the company's own figures put into it."""
from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from app.services.clause_text import fmt_inr, fy_label, last_completed_fy, window_years
from app.services.money_parse import bounded
from app.services.rule_types import Context, Evaluation, _ev, _short


# ── Bid capacity ─────────────────────────────────────────────────────

_N = r"(\d(?:\.\d+)?)"
_M_RES = (re.compile(rf"{_N}\s*[x×*]?\s*\(?\s*A\s*[x×*.]?\s*N\b"), bounded(rf"\bA\s*[x×*]?\s*N\s*\)?\s*[x×*]\s*{_N}", re.I),
          re.compile(rf"\bA\s*[x×*]\s*{_N}\s*[x×*]\s*N\b", re.I), re.compile(rf"\bM\s*(?:=|is|shall\s+be|:)\s*{_N}", re.I))
_UPDATED_RE = re.compile(r"(?:updat\w+|escalat\w+|enhanc\w+|current\s+price\s+level)[^.;]{0,120}?(\d{1,2}(?:\.\d+)?)\s*%", re.I)


# "minimum required 50% of the bid value"
_CAP_SHARE_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)\s*(?:of\s+)?(?:the\s+)?(?:total\s+)?(?:bid\s+value|estimated\s+(?:cost|value)|tender(?:ed)?\s+(?:value|cost|amount)|"
                           r"amount\s+put\s+to\s+tender|cost\s+of\s+(?:the\s+)?work|value\s+of\s+(?:the\s+)?(?:work|bid|tender))", re.I)
_CAP_WINDOW_RE = re.compile(r"\b(?:in\s+any\s+(?:one\s+)?(?:financial\s+)?year\s+)?(?:during|in|over|of)\s+(?:the\s+)?(?:immediate(?:ly)?\s+)?(?:last|previous|preceding|past)\s+\w+\s*(?:\(\s*\w+\s*\)\s*)?"
                            r"(?:\w+\s+){0,2}?years?\b", re.I)


# "qualified only if their capacity is more than the total bid value": equal is not enough.
_CAP_MORE_RE = re.compile(r"(?<!equal to or )\b(?:more|greater|higher)\s+than\s+(?!or\b)|\bexceeds?\b", re.I)
# What A, B and C stand for in the usual formula. The inputs are the company's own figures for these.
_CAP_TERMS = tuple(re.compile(p, re.I) for p in (
    r"\bequal\s+to\s+or\s+more\s+than\b", r"\bA\s*(?:=|:|is)\s*(?:the\s+)?(?:maximum|highest)\s+(?:annual\s+)?(?:turn\s*-?\s*over|value)\b[^.;=]{0,220}?(?=\bexecuted\b|\bin\s+any\s+one\b|\bduring\b|[.;=])",
    r"\bexcluding\s+(?:the\s+)?(?:amount\s+of\s+)?bonus\b[^.;,]{0,40}(?:,?\s*if\s+any,?)?(?:\s*in\s+(?:respect\s+of\s+)?epc\s+projects?)?", r"\bC\s*=\s*(?:the\s+)?(?:amount\s+of\s+)?bonus\b[^.;]{0,140}", r"\+\s*C\b",
    r"\bB\s*(?:=|:|is)\s*[^.;=]{0,240}?\b(?:commitments?|works?|bidder)\b(?:[^.;=]{0,160}?\b(?:years?|period\s+of\s+completion|completed)\b)?", r"\bN\s*(?:=|:|is)\s*[^.;=]{0,60}?\byears?\b[^.;=]{0,120}?\b(?:invited|completion|works?)\b",
    r"\bpayments?\s+received\b|\bcurrent\s+financial\s+year(?:\s*(?:&|and)\s*(?=during|the|last))?|\bqualif\w+\s+only\s+if\b|\bonly\s+if\b|\bminimum\s+qualification\s+criteria\b"))


def capacity_multiplier(text: str) -> float | None:
    """M in the tender's own formula (A x N x M - B); None when the text does not give it."""
    for rx in _M_RES:
        m = rx.search(text)
        if m and 0 < float(m.group(1)) <= 5:
            return float(m.group(1))
    return None


def capacity_inputs(text: str, ctx: Context) -> dict:
    mult = next((m for t in [text, *ctx.texts()] if (t is text or re.search(r"bid(?:ding)?\s+capacity", t, re.I))
                 and (m := capacity_multiplier(t))), None)
    win = window_years(text) or 5
    last = last_completed_fy(ctx.tender.bid_date) if ctx.tender.bid_date else None
    return {"multiplier": mult, "window": win, "last_fy": last}


def _bid_capacity(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    c, t = ctx.company, ctx.tender
    inp = capacity_inputs(text, ctx)
    mult, win, last = inp["multiplier"], inp["window"], inp["last_fy"]
    row = Evaluation("NEEDS_REVIEW", "bid_capacity",
                     need=f"{fmt_inr(t.estimated_inr)} or more" if t.estimated_inr else "See clause")
    if not c.turnover and not c.max_turnover:
        return replace(row, status="MISSING", rationale="Bid capacity needs your highest yearly turnover, which is not in your papers.",
                       how_to_fix="Add turnover by year and works in hand in Company › Finances.")
    if mult is None:
        return replace(row, confirmable=True, clause_unclear=True,
                       rationale="The formula for bid capacity could not be read from the clause.",
                       how_to_fix="Read the formula in the clause and work out your capacity from it.")
    for gone, what, fix in ((t.contract_years, "the completion period", "Read the completion period in the tender."),
                            (t.estimated_inr, "the estimated cost", "Read the estimated cost in the tender."),
                            (last, "the closing date", "Read the closing date in the tender.")):
        if not gone:
            return replace(row, confirmable=True, rationale=f"Bid capacity cannot be worked out: {what} was not found in the tender.",
                           how_to_fix=fix)
    span = [last - i for i in range(win)]
    up = _UPDATED_RE.search(text)
    rate = float(up.group(1)) / 100 if up else 0.0
    vals = {y: c.turnover[y] * (1 + rate * (last - y)) for y in span if y in c.turnover}
    if not vals:
        return replace(row, status="MISSING", rationale=f"None of your turnover figures is from the last {win} years.",
                       how_to_fix="Add recent yearly turnover in Company › Finances.")
    if not c.commitments_known:
        return replace(row, status="MISSING", rationale="Bid capacity subtracts the works you have in hand, and that is not in your papers.",
                       how_to_fix="Enter the value of works in hand in Company › Finances. Enter 0 if you have none.")
    a = max(vals.values())
    cap = a * t.contract_years * mult - (c.commitments or 0)
    share = _CAP_SHARE_RE.search(text)
    bar = t.estimated_inr * float(share.group(1)) / 100 if share else t.estimated_inr
    more = bool(_CAP_MORE_RE.search(text))
    row.need, row.have = f"More than {fmt_inr(bar)}" if more else f"{fmt_inr(bar)} or more", fmt_inr(cap)
    row.read = [rx for rx in _M_RES] + [_CAP_WINDOW_RE, *_CAP_TERMS] + ([up.group(0)] if up else []) + ([share.group(0)] if share else [])
    if any(window_years(m.group(0)) != win for m in _CAP_WINDOW_RE.finditer(text)):
        row.read.remove(_CAP_WINDOW_RE)
    row.rationale = (f"By the tender's formula: highest turnover {fmt_inr(a)} x {t.contract_years:g} years x {mult:g}, less works in hand "
                     f"{fmt_inr(c.commitments or 0)} = {fmt_inr(cap)}. The work is {fmt_inr(t.estimated_inr)}"
                     + (f", and the tender asks for {float(share.group(1)):g}% of it." if share else "."))
    if cap > bar or cap == bar and not more:
        return replace(row, status="COMPLIANT", evidence=_ev("finance", "Highest yearly turnover and works in hand in Company › Finances"))
    row.shortfall = _short(cap, bar, "bid capacity") if cap < bar else {"amount_inr": 1, "text": "Equal to the work's value, and the clause wants more than that"}
    missing = [y for y in span if y not in c.turnover]
    if missing:
        return replace(row, status="MISSING", rationale=row.rationale + " Some years are not added, and a higher year would raise this.",
                       how_to_fix="Add turnover for " + ", ".join(fy_label(y) for y in missing) + ".")
    return replace(row, status="NON_COMPLIANT", disqualifier=f"Bid capacity: {row.shortfall['text'][0].lower()}{row.shortfall['text'][1:]}",
                   how_to_fix="Capacity rises as works in hand finish. Update works in hand if some are already complete.")
