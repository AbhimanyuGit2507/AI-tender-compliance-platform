"""One clause from end to end: the rule for each kind in it, the rows put together, and what nobody read."""
from __future__ import annotations

import re
from dataclasses import replace
from datetime import date
from types import SimpleNamespace
from typing import Any

from app.services import clause_residue as residue
from app.services import clause_roles as roles
from app.services import clause_weight
from app.services import compliance_rules as rules
from app.services import credentials as creds
from app.services import clause_company, relief_sentences, work_nature
from app.services.clause_text import WORD_NUM, find_dates, named_financial_years, req_text, sentences, squash, turnover_years, window_years
from app.services.money_parse import bounded
from app.services.rule_capacity import _bid_capacity
from app.services.rule_kinds import _BLACKLIST, _EXP_YEARS_RE, _JV_SENT_RE, _NOUN_OR_RE, _WHO_BIDS_RE, classify
from app.services.rule_money import _money_rule, _period_words, _profit, _solvency, _turnover
from app.services.rule_papers import _RELAX_RE, _credentials, _emd, _relief
from app.services.rule_similar_work import _FY_LIST, _client_words, _name_words, _similar_work
from app.services.rule_types import Context, Evaluation, KIND_LABEL, RESOLVED, _SEVERITY, _ev


# ── Rows only a person can settle ────────────────────────────────────

_ASK = {
    "oem_authorisation": ("This needs a letter from the manufacturer for this tender.", "Ask the manufacturer for an authorisation letter that names this tender."),
    "manpower": ("Your staff are not in your papers, so this cannot be checked.", "Compare the staff list in the clause with your team."),
    "equipment": ("Your machinery is not in your papers, so this cannot be checked.", "Compare the machinery list in the clause with what you own or can hire."),
    "local_content": ("Local content depends on the items you will supply.", "Work out your local content. Class I needs 50% or more and Class II needs 20% or more, unless the tender says otherwise."),
    "location": ("Offices are not checked automatically.", "Check if you have the office or service centre the clause asks for."),
    "declaration": ("Only you can declare this.", "Read what you will be declaring. Confirm if it is true for your company."),
    "other": ("We do not check this kind of condition automatically.", "Read the clause and confirm if you meet it."),
}


def _ask(kind: str, text: str, ctx: Context) -> Evaluation:
    why, fix = _ASK.get(kind, _ASK["other"])
    row = Evaluation("NEEDS_REVIEW", kind, need="See clause", rationale=why, how_to_fix=fix, confirmable=True)
    if kind == "location" and ctx.company.location:
        row.have = ctx.company.location[:120]
    return row


_IN_BUSINESS_RE = re.compile(rf"\b(?:in\s+existence|in\s+(?:the\s+)?business|in\s+operation|established|incorporated|existence)\b[^.;]{{0,80}}?\b(?:for|since|before|of|last|least|minimum)\s+(?:a\s+)?(?:at\s*least\s+|the\s+last\s+|minimum\s+(?:of\s+)?|period\s+of\s+|last\s+|not\s+less\s+than\s+)*(\d{{1,2}}|{'|'.join(k for k in WORD_NUM if k.isascii())})\s*(?:\(\s*\w+\s*\)\s*)?(?:years?|yrs?)\b", re.I)


def _in_business(text: str, ctx: Context) -> Evaluation:
    """How long the company has existed, from its registration year. Fails when too young; the kind of business is for the user to confirm."""
    raw = _IN_BUSINESS_RE.search(text).group(1).lower()
    n, since, bid = int(raw) if raw.isdigit() else WORD_NUM[raw], ctx.company.registration_year, ctx.tender.bid_date
    row = Evaluation("NEEDS_REVIEW", "experience_years", need=f"{n} years in business", confirmable=True, how_to_fix="Check the date on your registration or incorporation certificate.")
    if not since or not bid:
        return replace(row, rationale="The year your company was registered is not in your papers.")
    row.have = f"Registered in {since}"
    if bid.year - since < n:
        return replace(row, status="NON_COMPLIANT", confirmable=False, disqualifier=f"In business since {since}; {n} years needed",
                       rationale=f"The tender asks for {n} years in business. Your company was registered in {since}.", how_to_fix="The age of a company cannot be changed. A joint venture partner may help, if this tender allows one.")
    return replace(row, rationale=f"The tender asks for {n} years in business. Your company was registered in {since}. Confirm that you did this kind of business through these years.")


def _experience_years(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    m = _EXP_YEARS_RE.search(text)
    raw = next((g for g in m.groups() if g), "") if m else ""
    n = int(raw) if raw.isdigit() else WORD_NUM.get(raw.lower())
    row = Evaluation("NEEDS_REVIEW", "experience_years", need=f"{n} years of experience" if n else "See clause", confirmable=True,
                     how_to_fix="Check that your oldest work order or completion certificate covers this period.")
    # The registration year and the works of this kind answer it just as when the clause asks for nothing else.
    said = [s for s in sentences(clause_company.without_maker_words(text)) if clause_company.years_asked(s) == n]
    if n and len(said) == 1 and (row_now := _age(said[0], n, ctx)):
        return row_now
    dated = [w.earliest for w in ctx.company.works if w.earliest]
    if not (n and dated and ctx.tender.bid_date):
        return replace(row, rationale="Your papers do not show how long you have done this kind of work.")
    span = (ctx.tender.bid_date - min(dated)).days / 365.25
    return replace(row, have=f"Oldest listed work: {min(dated).year}",
                   rationale=f"Your oldest listed work is about {span:.0f} years old. " + ("That suggests you meet this; confirm that the work is of the kind "
                             "the clause asks for." if span >= n + 1 else "Older work, if you have it, is not listed."))


def _jv(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    return Evaluation("NOT_APPLICABLE", "jv_terms", need="Only for joint ventures", rationale="These terms apply only if you bid with a partner. "
                      "This check is for your company alone.")


_EVAL = {"turnover": _turnover, "profit": _profit, "solvency": _solvency, "bid_capacity": _bid_capacity, "similar_work": _similar_work,
         "emd": _emd, "tender_fee": lambda r, t, c, p: _emd(r, t, c, p, "tender_fee"), "mse_relief": _relief, "experience_years": _experience_years,
         "jv_terms": _jv,
         "net_worth": lambda r, t, c, p: _money_rule("net_worth", c.company.net_worth, t, r, c, primary=p,
                                                     missing="Add your net worth in Company › Finances, or upload the CA certificate.",
                                                     fix="Net worth is taken from audited accounts. A joint venture partner is the usual route, if this tender allows one."),
         "working_capital": lambda r, t, c, p: _money_rule("working_capital", c.company.working_capital, t, r, c, primary=p,
                                                           missing="Add your working capital in Company › Finances.",
                                                           fix="A bank credit line certificate can cover this if the clause allows it."),
         "certificate": lambda r, t, c, p: _credentials(r, t, c, p, "certificate"),
         "registration": lambda r, t, c, p: _credentials(r, t, c, p, "registration")}

# A quote often carries more conditions than its title ("Financial capacity": turnover AND net worth AND solvency).
_SECOND = (("turnover", re.compile(r"\bturn\s*-?\s*over\b", re.I)), ("net_worth", re.compile(r"\bnet\s*-?\s*worth\b", re.I)),
           ("solvency", re.compile(r"\bsolvency\b", re.I)), ("working_capital", re.compile(r"\bworking\s+capital\b", re.I)),
           ("bid_capacity", re.compile(r"\bbid(?:ding)?\s+capacity\b", re.I)),
           ("similar_work", re.compile(r"\bsimilar\s+(?:\w+\s+){0,3}?works?\b|\b(?:one|two|three|single)\s+(?:\w+\s+){0,3}?(?:works?|contracts?|orders?|projects?)\s+(?:\w+\s+){0,4}?(?:of|worth|valu\w+|costing)\b[^.;]{0,30}(?:rs|₹|lakh|crore)", re.I)),
           ("profit", re.compile(r"\bincurred\s+(?:any\s+)?loss|\bprofit[- ]making\b", re.I)),
           ("declaration", re.compile(_BLACKLIST, re.I)),
           ("experience_years", _EXP_YEARS_RE),
           ("equipment", re.compile(r"\b(?:own|possess|have)\b(?:(?!\bexperience|\bsuppl)[^.;]){0,60}\b(?:plants?|machinery|equipment|excavators?|batching|pavers?)\b", re.I)),
           ("oem_authorisation", re.compile(r"\bmanufacturer['’]?s?\s+authori[sz]ation|\bmaf\b", re.I)))
_MUST_HOLD_RE = re.compile(r"\b(?:must|shall|should)\s+(?:also\s+)?(?:\w+\s+)?(?:have|hold|possess|be\s+(?:registered|enlisted|certified|licen[cs]ed))|\bvalid\b", re.I)
_WEAK_CREDS = ("udyam", "startup", "nsic", "gem", "dsc")


def _from_answer(kind: str, a: clause_company.Answer, text: str) -> Evaluation:
    return Evaluation(a.status, kind, need=a.need, have=a.have, rationale=a.why, how_to_fix=a.fix or None, confirmable=a.status == "NEEDS_REVIEW", evidence=_ev("company", a.proof) if a.proof else [],
                      disqualifier=f"{a.need}: {a.have}" if a.status == "NON_COMPLIANT" else None)


def _about_company(kind: str, text: str, ctx: Context) -> Evaluation | None:
    """Conditions on the company itself, whatever heading they stand under. None when the clause has none of them."""
    if kind in ("other", "similar_work", "bid_capacity", "declaration") and (a := clause_company.works_in_hand(text, ctx.company)):
        return _from_answer("other", a, text)
    if kind in ("location", "other") and (a := clause_company.office(text, ctx.company)):
        return replace(_from_answer("location", a, text), read=[clause_company._OFFICE_RE, clause_company._LIMITS_RE, *([a.read] if a.read else [])])
    if kind == "oem_authorisation" and (n := clause_company.years_asked(clause_company.without_maker_words(text))) and not rules.find_amounts(text):
        row = _age(text, n, ctx)        # a letter from the maker does not make the firm older
        if row and row.status == "NON_COMPLIANT":
            return replace(row, read=[*row.read, clause_company.MAKER_WORDS_RE])
    if kind in ("other", "oem_authorisation", "registration", "certificate") and not creds.parse(text) and (a := clause_company.maker(text, ctx.company)):
        return _from_answer("other", a, text)
    if (kind in ("other", "similar_work", "experience_years") or kind == "registration" and clause_company.only_age(text)) and not rules.find_amounts(text) and not re.search(r"\d\s*%", text) and (n := clause_company.years_asked(text)) and not rules.count_phrases(text)[1]:
        return _age(text, n, ctx)
    return None


# "experience in supplying taxies"
_EXPERIENCE_IN_RE = re.compile(r"\bexperience\b.{0,140}?\b(?:in|of)\s+((?:suppl|provid|construct|maint|install|execut|operat|manufactur|print|clean)\w+\s+(?:of\s+)?[a-z]+(?:\s+[a-z]+)?)", re.I)


def _doing(words: set[str]) -> set[str]:
    """"supply" in a work's name answers "supplying" in the clause."""
    return words | {f"{w}ing" for w in words} | {"experience", "market", "business", "field"}


def _age(text: str, n: int, ctx: Context) -> Evaluation | None:
    """Years of experience or of business: the registration year sets the most it can be, the oldest work of the kind shows what it is."""
    since, bid, stated = ctx.company.registration_year, ctx.tender.bid_date, ""
    if (on := re.search(r"\b(?:before|as\s+on|prior\s+to|till|upto)\b[^.;]{0,20}?(?=\d)(.{8,14})", text, re.I)) and (day := find_dates(on.group(1))) and bid and day[0].date() <= bid:
        bid, stated = day[0].date(), on.group(0)
    row = Evaluation("NEEDS_REVIEW", "experience_years", need=f"{n} years of experience", confirmable=True, how_to_fix="Check that your oldest work order or completion certificate covers this period.",
                     read=[*clause_company._AGE_RES, clause_company._ONLY_AGE_RE, stated])
    if not bid:
        return None
    if since and bid.year - since < n:
        return replace(row, status="NON_COMPLIANT", confirmable=False, have=f"Registered in {since}", disqualifier=f"In business since {since}; {n} years needed",
                       rationale=f"The tender asks for {n} years. Your company was registered in {since}.", how_to_fix="The age of a company cannot be changed. A joint venture partner may help, if this tender allows one.")
    if since and clause_company.only_age(text):
        row = replace(row, have=f"Registered in {since}", rationale=f"The tender asks for {n} years. Your company was registered in {since}, counted from that year.")
        return replace(row, status="COMPLIANT", confirmable=False, how_to_fix=None, evidence=_ev("registration", f"Registered in {since}")) if bid.year - since > n else row
    need, what = work_nature.required_nature(text, [], ctx.tender.title, ctx.tender.scope), _EXPERIENCE_IN_RE.search(text)
    of_kind = lambda w: work_nature.compare(w.name, w.category, need)[0] or work_nature.same_thing(w.name, ctx.tender.title) or bool(what) and work_nature.same_thing(w.name, what.group(1))  # noqa: E731
    done = [w for w in ctx.company.works if w.status != "ongoing" and w.latest and w.latest <= bid and of_kind(w)]
    old = [w for w in done if (bid - w.latest).days >= n * 365.25]
    # One finished work of the kind in each of the last N financial years shows the same.
    fy = lambda d: d.year + (d.month > 3)  # noqa: E731
    recent = {fy(w.latest): w for w in done}
    row.read += [*_client_words(text, done), *_period_words(text, SimpleNamespace(years=range(window_years(text) or 0)))]
    if len(named_financial_years(text)) == window_years(text):
        row.read += [bounded(rf"(?:\bi\.?\s*e\.?\s*,?\s*)?[(\[]?\s*{_FY_LIST}", re.I), re.compile(r"\bout\s+of\b(?=[^.;]{0,40}\byears?\b)", re.I)]
    if not old and any(all(last - i in recent for i in range(n)) for last in (fy(bid), fy(bid) - 1)):
        return replace(row, status="COMPLIANT", confirmable=False, how_to_fix=None, have=f"Works in {n} years running", evidence=[{"kind": "work", "label": f"{w.name}, completed {w.latest:%Y}"[:200]} for w in recent.values()][:n],
                       words=_doing(set.union(*(_name_words(w) for w in recent.values()))), rationale=f"The tender asks for {n} years. You finished works of this kind in each of the last {n} financial years.")
    if old:
        w = min(old, key=lambda w: w.latest)
        return replace(row, status="COMPLIANT", confirmable=False, how_to_fix=None, have=f"Oldest work: {w.latest.year}", words=_doing(_name_words(w)), evidence=[{"kind": "work", "label": f"{w.name}, completed {w.latest:%Y}"[:200]}],
                       rationale=f"The tender asks for {n} years. Your work “{w.name}” was completed in {w.latest.year}, so your experience goes back at least that far.")
    return None


def _evaluate_kind(kind: str, req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    if primary and (row := _about_company(kind, text, ctx)) is not None:
        return row
    if kind == "other" and _IN_BUSINESS_RE.search(text):
        return _in_business(text, ctx)
    fn = _EVAL.get(kind)
    return fn(req, text, ctx, primary) if fn else _ask(kind, text, ctx)


def _secondary_kinds(primary: str, req: Any, ctx: Context) -> list[tuple[str, str]]:
    """Other conditions inside the quote that no other mandatory row already covers."""
    if primary in ("jv_terms", "mse_relief"):
        parts = [s for s in sentences(getattr(req, "exact_snippet", "")) if not _JV_SENT_RE.search(s)]
        if primary == "mse_relief" or not parts:
            return []
    else:
        parts = [s for s in sentences(getattr(req, "exact_snippet", "")) if not _JV_SENT_RE.search(s)]
    if primary == "bid_capacity":     # "A = maximum turnover in any one year" is part of the formula, not a condition
        parts = [s for s in parts if not re.search(r"\bturn\s*-?\s*over\b", s, re.I) or not re.search(r"\bA\s*(?:=|:|is)|\bmaximum\b|\bhighest\b", s)]
    covered = {classify(r) for r in ctx.requirements if r is not req and getattr(r, "is_mandatory", True)} | {primary}
    out = []
    for kind, rx in _SECOND:
        if kind in covered:
            continue
        hit = [s for s in parts if rx.search(s) and not (_RELAX_RE.search(s) and rules._MSE_RE.search(s))]
        if hit:
            out.append((kind, " ; ".join(hit)))
    if primary not in ("certificate", "registration"):
        for s in parts:
            if primary == "location":       # "registered office in Mumbai / Mira Bhayander Municipal Corporation": places, no enlistment
                s = re.sub(r"\bregistered\s+(?=(?:\w+\s+)?offices?\b)", " ", s, flags=re.I)
            if _MUST_HOLD_RE.search(s) and (named := [g for g in creds.parse(_WHO_BIDS_RE.sub(" ", s)) if g[0].kind not in _WEAK_CREDS]):
                if primary in ("turnover", "similar_work", "emd", "net_worth", "solvency", "profit"):
                    named = [g for g in named if g[0].kind not in ("gst", "pan", "tan")]
                if named and not any(r is not req and creds.parse(req_text(r)) == creds.parse(s) for r in ctx.requirements):
                    out.append(("certificate", s))
    return out


def _combine(rows: list[Evaluation]) -> Evaluation:
    first = rows[0]
    worst = max(rows, key=lambda r: _SEVERITY[r.status])
    if len(rows) == 1 or _SEVERITY[worst.status] <= 1 and all(r.status in ("COMPLIANT", "NOT_APPLICABLE") for r in rows) and len(
            [r for r in rows if r.status == "COMPLIANT"]) <= 1:
        return next((r for r in rows if r.status == "COMPLIANT"), first)
    lab = lambda r: KIND_LABEL.get(r.kind, "Other")  # noqa: E731
    join = lambda attr: "; ".join(f"{lab(r)}: {v}" for r in rows if (v := getattr(r, attr))) or None  # noqa: E731
    open_rows = [r for r in rows if r.status not in RESOLVED]
    return replace(first, status=worst.status, need=join("need"), have=join("have"), rationale=" ".join(f"{lab(r)}: {r.rationale}" for r in rows),
                   how_to_fix=" ".join(dict.fromkeys(r.how_to_fix for r in open_rows if r.how_to_fix)) or None,
                   shortfall=next((r.shortfall for r in sorted(rows, key=lambda r: -_SEVERITY[r.status]) if r.shortfall), None),
                   evidence=[e for r in rows for e in r.evidence] if not open_rows else [],
                   disqualifier="; ".join(r.disqualifier for r in rows if r.disqualifier) or None,
                   confirmable=worst.status == "NEEDS_REVIEW" and all(r.confirmable for r in open_rows),
                   clause_unclear=any(r.clause_unclear for r in rows))


# Kinds whose rule never looks at a rupee figure: a further figure beside them was not compared with anything.
_NO_FIGURE = {"profit", "certificate", "registration", "jv_terms", "mse_relief"}


def _used_dates(text: str, kinds: list[str], ctx: Context) -> set[date]:
    """Dates that say nothing new: the closing date, and the first and last day of the years a money rule worked with."""
    used = {ctx.tender.bid_date} if ctx.tender.bid_date else set()
    if {"turnover", "profit"} & set(kinds) and (span := turnover_years(text, ctx.tender.bid_date)):
        used |= {date(max(span.years), 3, 31), date(min(span.years) - 1, 4, 1)}
    return used


def _leftover(text: str, rows: list[Evaluation], kinds: list[str], used: set[date] = frozenset()) -> list[str]:
    left = residue.leftover(text, kinds, read=[p for r in rows for p in r.read], words=set().union(*(r.words for r in rows)), used=used)
    left += [p for r in rows for p in r.unread]
    left = [p for p in left if clause_weight.carries(p, used)]
    money = [k for k in kinds if k in residue.MONEY_KINDS]
    if money and _NO_FIGURE & set(kinds) and "similar_work" not in kinds:
        figures = {a for a in rules.find_amounts(text) if a >= 1000}
        if len(figures) > len(set(money)):
            left.append("a second amount in the clause")
    # The title is our own short name for the clause, so a piece found in both is quoted once.
    return [p for i, p in enumerate(left) if p.lower() not in (q.lower() for q in left[:i])]


def _attach(row: Evaluation, text: str, kinds: list[str]) -> Evaluation:
    """A met row still says which proof the clause wants with the bid."""
    if row.status != "COMPLIANT" or {"emd", "tender_fee"} & set(kinds):
        return row
    wanted = [p for p in roles.proof_words(text, kinds) if len(p) > 14]
    return replace(row, rationale=f"{row.rationale} Attach what the clause asks for: " + "; ".join(f"“{p[:140]}”" for p in wanted[:2]) + ".") if wanted else row


def _whole_clause(row: Evaluation, text: str, rows: list[Evaluation], kinds: list[str], ctx: Context, said: str | None = None) -> Evaluation:
    """
    Met only when the whole clause was understood; failed only when nothing left over could change that. `said` is the
    tender's own wording: the title is our name for the clause, so words found only there ask for nothing.
    """
    if row.status not in (*RESOLVED, "NON_COMPLIANT"):
        return row
    left = _leftover(said or text, rows, kinds, _used_dates(text, kinds, ctx))
    if said and said != text:
        title = text[:len(text) - len(said)].lower()
        left = [p for p in left if p.lower() in said.lower() or p.lower() not in title]
    if row.status == "NON_COMPLIANT":
        # "No relaxation will be given to any bidder" takes nothing away from a failure.
        left = [p for p in left if not any(p in s and relief_sentences.refuses(s) for s in sentences(squash(text)))]
        failed = [r for r in rows if r.status == "NON_COMPLIANT"]
        plain = _NOUN_OR_RE.sub(" ", text)
        choice = any(r.kind != "similar_work" for r in failed) and _OTHER_WAY_RE.search(text) or _HI_RELIEF_RE.search(text) or len(failed) < len(rows) and _CHOICE_RE.search(plain) or any(r.kind != "similar_work" for r in failed) and _ONE_OF_RE.search(text)
        opens = residue.lets_in(text, kinds, read=[p for r in rows for p in r.read], words=set().union(*(r.words for r in rows)))
        opens += [s for s in relief_sentences.lets_others_in(said or text) if s not in opens and not any(isinstance(p, str) and squash(p).strip(" .;") == s.strip(" .;") for r in rows for p in r.read)]
        left = [*opens, *(p for p in left if not any(p.lower() in o.lower() for o in opens))]
        if not choice and not opens and not any(residue.may_undo_failure(left, r.kind) for r in failed):
            return row
        quote = "; ".join(f"“{p[:120]}”" for p in left[:2]) or "“or”"
        return replace(row, status="NEEDS_REVIEW", disqualifier=None, confirmable=True, clause_unclear=True, unread=left,
                       rationale=f"{row.rationale} But the clause also says {quote}, which may change this.",
                       how_to_fix="Read the clause to see if it gives you another way to meet it.")
    if not left:
        return _attach(row, text, kinds)
    quote = "; ".join(f"“{p[:120]}”" for p in left[:3])
    done = "" if row.status == "NOT_APPLICABLE" else "The part we could check is met. "
    return replace(row, status="NEEDS_REVIEW", evidence=[], confirmable=True, unread=left,
                   rationale=f"{row.rationale} {done}The clause also says {quote}, which we did not check.".strip(),
                   how_to_fix="Read the clause. If the rest of it is also true for you, confirm it.")


# "or the turnover of its parent company": words that open another way to meet a money condition.
_OTHER_WAY_RE = re.compile(r"\bor\b(?!\s+more)[^.;]{0,60}?\b(?:partners?|parent|holding|promoters?|jv|joint\s*[-–]?\s*venture|consorti\w+|net\s*-?\s*worth|line\s+of\s+credit)\b|अथवा|(?<![ऀ-ॿ])या(?![ऀ-ॿ])", re.I)
_HI_RELIEF_RE = re.compile("छूट|शिथिल|संयुक्त\\s+(?:उपक्रम|उद्यम)|भागीदार")
# "demonstrate at least one of the following parameters": falling short of one of them settles nothing.
_ONE_OF_RE = re.compile(r"\b(?:any\s+(?:one\s+)?|either\s+|one\s+)of\s+the\s+(?:following|below|above)\b", re.I)
# "turnover of Rs. 3 crore or net worth of Rs. 1 crore": one of the two may be enough.
_CHOICE_RE = re.compile(r"\bor\b(?!\s+(?:more|above|higher|equal|equivalent|its|part|any\s+other))|\beither\b|\balternativ", re.I)
