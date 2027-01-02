"""Clauses that offer two ways to qualify, and the bid form's own answer on relief."""
from __future__ import annotations

import re
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

from app.services import clause_residue as residue
from app.services import compliance_rules as rules
from app.services import credentials as creds
from app.services import relief_fields
from app.services.clause_text import fmt_inr, sentences
from app.services.money_parse import bounded
from app.services.rule_clause import _evaluate_kind, _whole_clause
from app.services.rule_money import _turnover_at
from app.services.rule_types import Context, Evaluation, KIND_LABEL, _ev


# Two different kinds of proof with "or" between them: "banker's certificate of Rs. X or net worth certificate of Rs. Y",
# "enlisted in Class IV, or: unenlisted contractors with three similar works ...".
_ROUTE_KINDS: tuple[tuple[str, re.Pattern], ...] = (
    ("solvency", re.compile(r"\bsolvency\b|\bbanker['’]?s?['’]?\s+certificate", re.I)), ("net_worth", re.compile(r"\bnet\s*-?\s*worth\b", re.I)), ("turnover", re.compile(r"\bturn\s*-?\s*over\b", re.I)),
    ("working_capital", re.compile(r"\bworking\s+capital\b|\bline\s+of\s+credit\b", re.I)), ("similar_work", re.compile(r"\bsimilar\s+(?:\w+\s+){0,3}?works?\b|\bcompleted\s+works?\b", re.I)),
    ("registration", re.compile(r"\b(?:enlist\w*|registration|registered)\b", re.I)))
_OR_SPLIT_RE = bounded(r"[,;.]?\s*(?:\bor\b|/\s*or\b)\s*[:,]?\s+(?:in\s+(?:place|lieu)\s+(?:of\s+(?:it|this|that|the\s+same)|thereof)\s*,?\s*|alternatively\s*,?\s*)?", re.I)


# "... or Net Worth Certificate from a Chartered Accountant": the other way starts right after the "or"
_OR_PAPER_RE = bounded(r"(?:an?\s+|the\s+|valid\s+|latest\s+|bank\s+){0,5}(?:net\s*-?\s*worth|solvency|line\s+of\s+credit)\s+certificates?\b", re.I)


# "A registered company, firm or agency": what the bidder is, not a registration that lets it in.
_REGISTERED_BODY_RE = re.compile(r"\bregistered\s+(?:(?:private|public|limited|partnership|proprietorship)\s+)*(?:compan(?:y|ies)|firms?|agenc(?:y|ies)|societ(?:y|ies)|trusts?|partnerships?|bod(?:y|ies)|entit(?:y|ies)|organi[sz]ations?)\b", re.I)


def _routes_in(part: str) -> list[str]:
    part = _REGISTERED_BODY_RE.sub(" ", part)
    hits = [(m.start(), k) for k, rx in _ROUTE_KINDS if (m := rx.search(part))]
    kinds = [k for _, k in sorted(hits)]
    # "Non-CPWD registered contractors shall have executed ...": the word names the bidder, the works are the condition.
    return [k for k in kinds if k != "registration"] if "similar_work" in kinds and "registration" in kinds and not creds.class_in(part) else kinds


def _choice(text: str) -> list[tuple[str, str]]:
    """[(kind, words), ...] when the clause offers two different ways to qualify; empty when it does not plainly do so."""
    if re.search(r"\b(?:and/or|both|all\s+of)\b", text, re.I):
        return []
    found = []
    splits = list(_OR_SPLIT_RE.finditer(text))
    if len(splits) > 40:        # a page of lists, or a broken scan: nothing here is plainly one of two ways
        return []
    for m in splits:
        left, right = text[:m.start()], text[m.end():]
        a, b = _routes_in(left), _routes_in(right)
        if len(a) == 1 and len(b) == 1 and a != b:
            stated = [k in ("registration",) or bool(rules.find_amounts(p) or re.search(r"\d\s*%", p)) or k == "net_worth" and bool(re.search(r"\bpositive\b", p, re.I)) for k, p in ((a[0], left), (b[0], right))]
            if all(stated) or any(stated) and _OR_PAPER_RE.match(right):
                found.append([(a[0], left), (b[0], right)])
    # Where several places fit, the second way starts right after the "or".
    near = lambda p: min(m.start() for k, rx in _ROUTE_KINDS if k == p[1][0] and (m := rx.search(p[1][1])))  # noqa: E731
    return min(found, key=near, default=[])


# "Either will do."
_EITHER_DOES_RE = bounded(r"\s*[.;,]\s*(?:either|any\s+one)(?:\s+(?:one|of\s+(?:them|these|the\s+two|the\s+above)))?\s+(?:will|shall|would|is)\s+(?:do|suffice|be\s+(?:accepted|acceptable|sufficient|enough)|sufficient|enough|acceptable)\s*\.?\s*$", re.I)


def _either(req: Any, parts: list[tuple[str, str]], ctx: Context) -> Evaluation:
    """Met by any one of the ways the clause offers; failed only when every one of them fails."""
    rows = []
    parts = [(kind, _EITHER_DOES_RE.sub(".", part)) for kind, part in parts]
    for kind, part in parts:
        own = SimpleNamespace(**{**{k: getattr(req, k, None) for k in ("id", "category", "is_mandatory", "clause_ref", "page_number", "citation_status")},
                                 "title": "", "exact_snippet": part, "numeric_value": None, "unit": None})
        row = _evaluate_kind(kind, own, part, ctx, True)
        rows.append(_whole_clause(row, part, [row], [kind], ctx))
    lab = lambda r: KIND_LABEL.get(r.kind, "Other")  # noqa: E731
    met = next((r for r in rows if r.status == "COMPLIANT"), None)
    need = "; or ".join(f"{lab(r)}: {r.need}" for r in rows if r.need)
    if met:
        # What the last way ends with may bind everybody ("..., and own a crane").
        kind, part = parts[-1]
        tail = [] if met is rows[-1] else residue.leftover(part, [kind, "registration"], read=[*rows[-1].read, residue.PCT_OF_BASE_RE])
        met = replace(met, need=need, rationale=f"The clause accepts either of two. {lab(met)}: {met.rationale}")
        if not tail:
            return met
        return replace(met, status="NEEDS_REVIEW", evidence=[], confirmable=True, unread=tail, how_to_fix="Read the clause. If the rest of it is also true for you, confirm it.",
                       rationale=f"{met.rationale} The clause also says “{tail[0][:120]}”, which we did not check.")
    text = "The clause accepts either of two. " + " ".join(f"{lab(r)}: {r.rationale}" for r in rows)
    if all(r.status == "NON_COMPLIANT" for r in rows):
        return replace(rows[0], need=need, rationale=text, have="; ".join(f"{lab(r)}: {r.have}" for r in rows if r.have) or None, disqualifier="; ".join(r.disqualifier for r in rows if r.disqualifier))
    best = min(rows, key=lambda r: {"NEEDS_REVIEW": 0, "MISSING": 1}.get(r.status, 2))
    return replace(best, need=need, rationale=text, have="; ".join(f"{lab(r)}: {r.have}" for r in rows if r.have) or None, disqualifier=None, evidence=[])


def _field_relief(row: Evaluation, kind: str, req: Any, text: str, ctx: Context) -> Evaluation:
    """The GeM form's own Yes / No / Partial answer on relief from experience and turnover."""
    if kind not in ("turnover", "similar_work", "experience_years", "other") or row.status in ("COMPLIANT", "NOT_APPLICABLE"):
        return row
    c, answers = ctx.company, relief_fields.fields(text)
    for f in answers:
        may = relief_fields.may_claim(ctx.tender.kind, c.msme_category, c.msme_activity) if f.who == "mse" else c.is_startup
        if f.answer == "no" or may is False:
            continue
        who = "startups recognised by DPIIT" if f.who == "startup" else "micro and small enterprises"
        if may is None:
            return replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, rationale=f"{row.rationale} The tender relaxes this for {who} who make the goods or give the service themselves.",
                           how_to_fix="Add your Udyam category and main activity in Company › Details, then check again.")
        proof = _ev("registration", "DPIIT startup recognition" if f.who == "startup" else f"Udyam {c.udyam or 'registration'}")
        free = replace(row, status="EXEMPTION_AVAILABLE", have=f"Relaxed for {who}", rationale=f"The bid form says {who} need not meet this. {row.rationale}", disqualifier=None, shortfall=None,
                       confirmable=False, clause_unclear=False, unread=[], evidence=proof, how_to_fix="Attach your DPIIT certificate to claim it." if f.who == "startup" else "Attach your Udyam certificate to claim it.")
        if f.answer == "yes":
            others = [s for s in sentences(relief_fields.without_fields(text))[1:] if not re.search(r"turn\s*-?\s*over|\bexperience\b", s, re.I)]
            if rest := [p for s in others for p in residue.leftover(s, [kind])]:
                return replace(free, status="NEEDS_REVIEW", confirmable=True, unread=rest, evidence=[], how_to_fix="Read the clause. If the rest of it is also true for you, confirm it.",
                               rationale=f"{free.rationale} The clause also says {'; '.join(f'“{p[:120]}”' for p in rest[:3])}, which we did not check.")
            return free
        if kind == "turnover" and f.turnover_inr:
            lower = SimpleNamespace(title="", exact_snippet=f"Average annual turnover of last 3 financial years not less than Rs. {f.turnover_inr}", numeric_value=f.turnover_inr, unit="INR")
            again = _turnover_at(lower, lower.exact_snippet, ctx, True)
            note = f"The bid form lowers this to {fmt_inr(f.turnover_inr)} for {who}. "
            return replace(free, need=again.need, have=again.have, rationale=note + again.rationale) if again.status == "COMPLIANT" else replace(again, rationale=note + again.rationale)
        return replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, rationale=f"{row.rationale} The bid form lowers this for {who}" + (f" to {f.years} years" if f.years else "") + ".",
                       how_to_fix="Compare the lower figure in the bid form with your papers.")
    return row
