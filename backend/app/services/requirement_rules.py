"""
Typed eligibility rules. Each tender requirement (text + clause + page) becomes one of the kinds below and is
evaluated by code against the company's confirmed facts.

A row is COMPLIANT only when the clause's own figure, period and scope are read and the company's facts cover them, and
nothing else in the clause is left over (services/clause_residue.py).
Anything the text or the papers leave open is NEEDS_REVIEW or MISSING, with what would settle it. An unknown kind of
requirement is never passed.
"""
from __future__ import annotations

import re
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

from app.services import clause_residue as residue
from app.services import clause_weight
from app.services import compliance_rules as rules
from app.services import clause_cases, clause_repair, relief_fields, relief_sentences
from app.services.clause_text import fmt_inr, req_text, sentences, squash
from app.services.company_profile import CompanyProfile
from app.services.money_parse import bounded
from app.services.rule_bidders import _KIND_WORDS, _MEASURED, _let_in_elsewhere, _only_years, _speaks_of_other, _under_its_own_kind, _without_foreign
from app.services.rule_choice import _choice, _either, _field_relief
from app.services.rule_clause import _combine, _evaluate_kind, _secondary_kinds, _whole_clause
from app.services.rule_kinds import _JV_SENT_RE, classify
from app.services.rule_money import _ANNUALISED_RE, _PER_YEAR_RE, _RAISED_RE, _yearly_cost
from app.services.rule_papers import experience_relief
from app.services.rule_types import Context, Evaluation, RESOLVED, _SEVERITY, _ev, _stand_in
# Kept here for the modules and tests that import them from this one.
from app.services.rule_papers import emd_position, reserved_for_mse  # noqa: F401
from app.services.rule_types import Passage, TenderView  # noqa: F401


# "Rs. 38 lakh (Rs. 28.50 lakh for MSMEs)" and "For MSE & Start-ups: average turnover ... Rs. 50 crore"
_GROUP_WORDS = r"(?:micro\s*(?:,|&|and)?\s*(?:and\s+)?small\s+enterprises?|ms(?:m)?es?|start\s*-?\s*ups?)(?:\s*(?:&|and|/|,)\s*(?:ms(?:m)?es?|start\s*-?\s*ups?))*"
_GROUP_ASIDE_RE = re.compile(rf"\(\s*(?P<bar>(?:rs\.?|₹|inr)?\s*[\d.,]+\s*(?:%|(?:lakhs?|lacs?|crores?|cr)\b)?[^()]{{0,25}}?)\s*(?:for|in\s+case\s+of)\s+(?:the\s+)?{_GROUP_WORDS}\s*\)", re.I)
_GROUP_LINE_RE = re.compile(rf"^(?:for|in\s+(?:the\s+)?case\s+of)\s+(?:the\s+)?{_GROUP_WORDS}\s*[:,-]", re.I)
_BAR_BEFORE_RE = bounded(r"(?:(?:rs\.?|₹|inr)\s*)?[\d.,]*\d\s*(?:%|(?:lakhs?|lacs?|crores?|cr)\b)?[^\d(]{0,45}$", re.I)


def _by_group(req: Any, ctx: Context) -> Evaluation | None:
    """A clause with one bar for everybody and a lower one for small enterprises or startups: the company's own bar decides."""
    text = squash(getattr(req, "exact_snippet", "") or "")
    parts = sentences(text)
    lines = [s for s in parts if _GROUP_LINE_RE.search(s) and (rules.find_amounts(s) or re.search(r"\d\s*%", s))]
    asides = list(_GROUP_ASIDE_RE.finditer(text))
    if classify(req) not in _MEASURED or not asides and (not lines or len(lines) == len(parts)):
        return None
    if asides:
        words = " ".join(m.group(0) for m in asides)
        usual, lower, last = _GROUP_ASIDE_RE.sub(" ", text), "", 0
        for m in asides:
            head = text[last:m.start()].rstrip()
            lower += _BAR_BEFORE_RE.sub(" ", head) + " " + m.group("bar")
            last = m.end()
        lower += text[last:]
    else:
        words = " ".join(lines)
        usual, lower = " ".join(f"{s.rstrip(' .;')}." for s in parts if s not in lines), " ".join(
            f"{_GROUP_LINE_RE.sub('', s).strip(' .;')}." for s in parts if s in lines or not rules.find_amounts(s) and not re.search(r"\d\s*%", s))
    c = ctx.company
    names_mse, names_new = bool(relief_sentences._MSE_RE.search(words)), bool(relief_sentences._STARTUP_RE.search(words))
    member = True if names_mse and c.is_mse or names_new and c.is_startup else None if names_mse and c.msme_category is None or names_new and not c.is_startup and c.registration_year is None else False

    def read(snippet: str) -> Evaluation:
        own = _stand_in(req, snippet)
        own.numeric_value = None        # the extracted figure may be either of the two
        return evaluate_with(own, replace(ctx, requirements=[own if r is req else r for r in ctx.requirements]))

    plain = read(usual)
    if member is False or plain.status in RESOLVED:
        return plain
    low = read(lower)
    if member:
        return replace(low, rationale=f"The tender has a lower figure for small enterprises and startups, and it applies to you. {low.rationale}")
    if plain.status == "NON_COMPLIANT" and low.status != "NON_COMPLIANT":
        missing = " or ".join(x for x in ("your Udyam number and category" if names_mse and c.msme_category is None else "", "whether you are a startup recognised by DPIIT" if names_new else "") if x)
        return replace(plain, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, clause_unclear=True, unread=[words[:200]], how_to_fix=f"Add {missing} in Company › Details, then check again.",
                       rationale=f"{plain.rationale} The tender has a lower figure for some bidders. Your papers do not show {missing}.")
    return plain


def _spared(req: Any, ctx: Context) -> Evaluation | None:
    """A condition with a sentence that spares some bidders it: worked out for this company. None when there is none that can be settled."""
    kind, parts = classify(req), sentences(squash(getattr(req, "exact_snippet", "") or ""))
    if kind not in _MEASURED:
        return None
    settled = {s: r for s in parts if not _JV_SENT_RE.search(s) and (r := relief_sentences.settle(s, ctx.company))}
    if not settled or len(settled) == len(parts):
        return None
    bare = _stand_in(req, ". ".join(s.rstrip(" .;") for s in parts if s not in settled) + ".")
    ctx = replace(ctx, requirements=[bare if r is req else r for r in ctx.requirements])
    row = evaluate_with(bare, ctx)
    reliefs = [(s, r) for s, r in settled.items() if r.effect != "none" and not _speaks_of_other(s, kind)]
    if row.status in RESOLVED or not reliefs:
        return row
    said, best = min(reliefs, key=lambda x: ("full", "share", "unknown").index(x[1].effect))
    quote = f"“{said[:200].rstrip(' .;')}”"
    proof, attach = (("DPIIT startup recognition", "Attach your DPIIT certificate to claim it.") if best.who == "startups"
                     else (f"Udyam {ctx.company.udyam or 'registration'}", "Attach your Udyam certificate to claim it."))
    free = replace(row, status="EXEMPTION_AVAILABLE", disqualifier=None, shortfall=None, confirmable=False, clause_unclear=False, unread=[], evidence=_ev("registration", proof), how_to_fix=attach)
    if best.effect == "full":
        # The relief covers this condition only. Any other sentence of the clause still binds.
        others = [s for s in parts if s not in settled and not re.search(_KIND_WORDS[kind], s, re.I)]
        if rest := [p for s in others for p in residue.leftover(s, [kind]) if clause_weight.carries(p)]:
            return replace(free, status="NEEDS_REVIEW", confirmable=True, unread=rest, evidence=[], how_to_fix="Read the clause. If the rest of it is also true for you, confirm it.",
                           rationale=f"The tender spares {best.who} this condition: {quote}. The clause also says {'; '.join(f'“{p[:120]}”' for p in rest[:3])}, which we did not check.")
        return replace(free, have=f"Relaxed for {best.who}", rationale=f"The tender spares {best.who} this condition: {quote}. {row.rationale}")
    if best.effect == "share" and kind in ("turnover", "net_worth", "solvency", "working_capital"):
        c, k = ctx.company, 1 / best.share
        up = lambda v: v * k if v is not None and v > 0 else v  # noqa: E731
        less = evaluate_with(bare, replace(ctx, company=c.copy(turnover={y: v * k for y, v in c.turnover.items()}, net_worth=up(c.net_worth), solvency=up(c.solvency), working_capital=up(c.working_capital))))
        if less.status == "COMPLIANT":
            return replace(free, status="COMPLIANT", have=row.have, evidence=[*less.evidence[:0], *_ev("registration", proof)], rationale=f"{row.rationale} But the tender asks {best.who} for only {best.share * 100:g}% of this figure, and you have that.")
        if less.status == "NON_COMPLIANT" and row.status == "NON_COMPLIANT":
            return replace(row, rationale=f"{row.rationale} Even the {best.share * 100:g}% the tender asks of {best.who} is not met.")
    if row.status != "NON_COMPLIANT":
        return row
    fix = f"Add {best.missing} in Company › Details, then check again. If this sentence does not cover you, you do not meet the condition." if best.missing else "Read the sentence and work out the lower figure for your company."
    return replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, clause_unclear=True, unread=[said], how_to_fix=fix,
                   rationale=f"{row.rationale} But the tender also says {quote}." + (f" Your papers do not show {best.missing}." if best.missing else ""))


def _met_without_help(req: Any, ctx: Context) -> Evaluation | None:
    """The clause read without the sentences that can only let more bidders in, when the company meets even that stricter reading."""
    parts = sentences(squash(getattr(req, "exact_snippet", "") or ""))
    kept = [s for s in parts if not relief_sentences.only_helps(s)]
    if classify(req) not in _MEASURED or not kept or len(kept) == len(parts):
        return None
    bare = _stand_in(req, ". ".join(s.rstrip(" .;(") for s in kept) + ".")
    row = evaluate_with(bare, replace(ctx, requirements=[bare if r is req else r for r in ctx.requirements]))
    return row if row.status == "COMPLIANT" else None


def evaluate_with(req: Any, ctx: Context) -> Evaluation:
    full = req_text(req)
    if classify(req) in ("turnover", "solvency", "net_worth", "working_capital", "similar_work") and (yearly := _yearly_cost(full, ctx))[0] != full:
        own = _stand_in(req, _ANNUALISED_RE.sub("", squash(getattr(req, "exact_snippet", "") or "")))
        own.title = _ANNUALISED_RE.sub("", own.title or "")
        return evaluate_with(own, replace(yearly[1], requirements=[own if r is req else r for r in ctx.requirements]))
    if (indian := _without_foreign(req)) is not None:
        return evaluate_with(indian, replace(ctx, requirements=[indian if r is req else r for r in ctx.requirements]))
    said_here = squash(getattr(req, "exact_snippet", "") or "")
    if classify(req) in _MEASURED and (only := clause_cases.not_needed(said_here, ctx.tender.estimated_inr)):
        return Evaluation("NOT_APPLICABLE", classify(req), need="Only for bigger tenders", rationale=f"The clause says this is “{only}”. This tender is estimated at {fmt_inr(ctx.tender.estimated_inr)}.")
    plainer = clause_cases.office_in_english(said_here)
    if classify(req) in _MEASURED:
        cost = ctx.tender.estimated_inr
        plainer = clause_cases.own_band(said_here, cost) or clause_cases.one_of_two(said_here, cost) or clause_cases.own_size(said_here, ctx.company.msme_category) or clause_cases.never_below(said_here)
    other = _under_its_own_kind(req)
    if other is None and plainer:
        other = _stand_in(req, plainer)
        other.title = "" if clause_cases.office_in_english(said_here) else other.title
        if getattr(other, "numeric_value", None):
            other.numeric_value = None        # the extracted figure may be any of those the clause gives
    if other is not None:
        return evaluate_with(other, replace(ctx, requirements=[other if r is req else r for r in ctx.requirements]))
    if (own_bar := _by_group(req, ctx)) is not None:
        return own_bar
    if (spared := _spared(req, ctx)) is not None:
        return spared
    if relief_fields.fields(full):
        bare = SimpleNamespace(**{**{k: getattr(req, k, None) for k in ("id", "category", "is_mandatory", "numeric_value", "unit", "clause_ref", "page_number", "citation_status")},
                                  "title": relief_fields.without_fields(getattr(req, "title", "")), "exact_snippet": relief_fields.without_fields(getattr(req, "exact_snippet", ""))})
        row = evaluate_with(bare, replace(ctx, requirements=[bare if r is req else r for r in ctx.requirements]))
        return _field_relief(row, row.kind, req, full, ctx)
    if parts := _choice(squash(getattr(req, "exact_snippet", "")) or full):
        return _either(req, parts, ctx)
    kind = classify(req)
    if kind == "similar_work" and _only_years(full):
        kind = "experience_years"
    text = full
    said = squash(getattr(req, "exact_snippet", "") or "") or full
    rows = [_evaluate_kind(kind, req, text, ctx, True)]
    second = _secondary_kinds(kind, req, ctx)
    rows += [_evaluate_kind(k, req, t, ctx, False) for k, t in second]
    kinds = [kind, *(k for k, _ in second)]
    return _whole_clause(_combine(rows), text, rows, kinds + ["emd_relief"] * (kind in ("emd", "tender_fee")), ctx, said)


_SCORING_RE = re.compile(r"\b(?:marks|marking\s+(?:scheme|criteria|system))\b(?!\s*(?:and|&|/|or)\s*(?:seals?|sign\w*|stamps?|labels?)\b)|\b\d+\s*(?:points?|marks?)\b|\b(?:points?|marks?)\s+(?:will|shall|are|is|to|awarded|given|allotted|for)\b|\b(?:scor(?:e|es|ed|ing)|weight\s*-?\s*ages?|weights?\s*[:=])\b|\bqcbs\b|\bअंक\b", re.I)
_SCORE_TITLE_RE = re.compile(rf"{_SCORING_RE.pattern}|\b(?:technical|bid|comparative)\s+evaluation\b|\bevaluation\s+(?:criteria|matrix|sheet|parameters?)\b", re.I)
_TO_QUALIFY_RE = re.compile(r"\b(?:must|shall|should|minimum|at\s*least|required|mandatory|essential|not\s+(?:be\s+)?less\s+than|qualify|reject\w*|disqualif\w*|ineligible)\b", re.I)


def _is_scoring(s: str) -> bool:
    """The sentence gives marks for reaching a figure. Weightage that raises old figures to today's prices is not that."""
    return bool(_SCORING_RE.search(s)) and not (_RAISED_RE.search(s) and _PER_YEAR_RE.search(s))


def _only_scored(req: Any, row: Evaluation, ctx: Context) -> Evaluation:
    """Falling short in a clause that gives marks costs marks, not the bid, unless another sentence of it sets a minimum that is missed."""
    parts, title = sentences(squash(getattr(req, "exact_snippet", "") or "") or req_text(req)), getattr(req, "title", "") or ""
    kept = [s for s in parts if not _is_scoring(s)]
    if row.status != "NON_COMPLIANT" or len(kept) == len(parts) and not _SCORE_TITLE_RE.search(title):
        return row
    if bars := [s for s in kept if _TO_QUALIFY_RE.search(s)]:
        own = _stand_in(req, ". ".join(s.rstrip(" .;") for s in bars) + ".")
        own.title, own.numeric_value = "", None
        if len(kept) == len(parts) and not re.search(r"\bqualify\b|\breject|\bineligible\b|\bdisqualif|\bminimum\b|\bmandatory\b", " ".join(bars), re.I):
            pass            # under a heading on marks, "should have" may still only describe what earns them
        elif evaluate_with(own, replace(ctx, requirements=[own if r is req else r for r in ctx.requirements])).status == "NON_COMPLIANT":
            return row
    return replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, clause_unclear=True, how_to_fix="Work out your marks, and check if the tender sets a minimum score.",
                   rationale=f"{row.rationale} But this clause gives marks, so falling short may cost marks and not the bid.")


_WINNER_RE = re.compile(r"\b(?:successful|selected|winning|awarded)\s+(?:bidder|tenderer|contractor|agency|firm|vendor|supplier)s?\b[^.;]{0,40}\b(?:shall|will|must|should|has\s+to|is\s+required\s+to)\b", re.I)


def _only_after_award(req: Any, row: Evaluation, ctx: Context) -> Evaluation:
    """A duty of the bidder who wins is no condition to bid. What the other sentences ask still counts."""
    parts = sentences(squash(getattr(req, "exact_snippet", "") or "") or req_text(req))
    kept = [s for s in parts if not _WINNER_RE.search(s)]
    if row.status != "NON_COMPLIANT" or len(kept) == len(parts):
        return row
    if kept:
        own = _stand_in(req, ". ".join(s.rstrip(" .;") for s in kept) + ".")
        own.numeric_value = None
        if evaluate_with(own, replace(ctx, requirements=[own if r is req else r for r in ctx.requirements])).status == "NON_COMPLIANT":
            return row
    return replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, clause_unclear=True, how_to_fix="Check that you can do this if you win.",
                   rationale=f"{row.rationale} But this is asked of the bidder who wins, not to take part.")


def evaluate(req: Any, ctx: Context, all_facts: CompanyProfile | None = None) -> Evaluation:
    """
    One requirement's verdict on confirmed facts. `all_facts` is the same company with its unconfirmed values included:
    when those would change a failing answer, the row asks for the confirmation instead of failing.
    """
    snippet = squash(getattr(req, "exact_snippet", "") or "")
    if (whole := clause_repair.repair(snippet)) != snippet:      # words the PDF broke apart; the quote shown stays as it stands in the tender
        mended = _stand_in(req, whole)
        row = evaluate(mended, replace(ctx, requirements=[mended if r is req else r for r in ctx.requirements]), all_facts)
        row.citation = {**row.citation, "snippet": getattr(req, "exact_snippet", None)}
        return row
    row = evaluate_with(req, ctx)
    if row.status == "NEEDS_REVIEW" and (half := clause_repair.without_hindi_half(snippet)):
        english = _stand_in(req, half)
        alone = evaluate_with(english, replace(ctx, requirements=[english if r is req else r for r in ctx.requirements]))
        row = alone if alone.status in ("COMPLIANT", "NON_COMPLIANT") else row
    if row.status in ("NEEDS_REVIEW", "MISSING") and (sure := _met_without_help(req, ctx)):
        row = sure
    row = _only_after_award(req, _only_scored(req, row, ctx), ctx)
    if row.status in ("NON_COMPLIANT", "MISSING") and all_facts is not None:
        alt = evaluate_with(req, replace(ctx, company=all_facts))
        if _SEVERITY[alt.status] < _SEVERITY[row.status] or (alt.have and not row.have):
            row = replace(row, status="NEEDS_REVIEW", have="Confirm your details", shortfall=None, disqualifier=None, confirmable=False,
                          awaiting_confirmation=True, clause_unclear=False,
                          rationale="We read a value for this from your documents. Confirm it and we will use it here.",
                          how_to_fix="Open Company and confirm the details waiting there.")
    if row.status == "NON_COMPLIANT" and (line := _let_in_elsewhere(req, row, ctx)):
        row = replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, clause_unclear=True, unread=[line[:300]],
                      rationale=row.rationale + f" But another part of the tender says “{line[:200]}”, which may change this.", how_to_fix="Read that line to see if it lets you in another way.")
    if row.status == "NON_COMPLIANT" and row.kind in ("turnover", "similar_work", "experience_years") and (line := experience_relief(ctx)):
        row = replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, clause_unclear=True,
                      rationale=row.rationale + f" But the tender relaxes this for companies like yours: “{line[:160]}”",
                      how_to_fix="Read how far the relaxation goes, and attach your Udyam or DPIIT certificate to claim it.")
    # A requirement whose quote was not found in the tender is not a basis for a verdict.
    if getattr(req, "citation_status", None) == "unverified" and row.status not in ("NOT_APPLICABLE", "NEEDS_REVIEW"):
        # A pass can be settled by reading the clause; a failure on doubtful text cannot be waved through.
        row = replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=row.status in RESOLVED, evidence=[],
                      how_to_fix="Open the tender and find this clause. " + (row.how_to_fix or ""),
                      rationale="The tender text quoted for this could not be found word for word in the document, so check the clause first. "
                                + row.rationale)
    row.citation = {"page": getattr(req, "page_number", None), "clause": getattr(req, "clause_ref", None),
                    "snippet": getattr(req, "exact_snippet", None), "status": getattr(req, "citation_status", None),
                    "doc_id": str(doc) if (doc := getattr(req, "source_doc_id", None)) else None}
    if row.disqualifier and not getattr(req, "is_mandatory", True):
        row.disqualifier = None
    return row
