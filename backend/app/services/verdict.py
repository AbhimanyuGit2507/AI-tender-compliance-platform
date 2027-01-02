"""
The eligibility verdict for one company and one tender: rows, overall answer, go / no-go summary, the way to become
eligible, and "what if". Pure functions over loaded rows, so the same code answers the page, the re-check and the tests.

ELIGIBLE means every mandatory condition was read and is met. One open condition, one unread page or one unconfirmed
corrigendum change is enough to hold it back.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from app.services import clause_choice, clause_terms
from app.services.clause_text import req_text, sentences
from app.services.company_profile import CompanyProfile, CompanyWork, build_profile
from app.services.requirement_rules import RESOLVED, Context, Evaluation, Passage, TenderView, emd_position, evaluate, experience_relief, reserved_for_mse

_RULE_FILES = ("verdict.py", "requirement_rules.py", "compliance_rules.py", "company_profile.py", "credentials.py", "money_parse.py",
               "dates_parse.py", "clause_*.py", "rule_*.py", "relief_*.py", "work_*.py")


def _engine_version() -> str:
    """The rules' own source, so that a changed rule always works stored verdicts out again. Nobody has to remember a number."""
    here = Path(__file__).parent
    files = sorted({f for pattern in _RULE_FILES for f in here.glob(pattern)})
    return hashlib.sha256(b"".join(f.name.encode() + f.read_bytes() for f in files)).hexdigest()[:16]


ENGINE_VERSION = _engine_version()

ELIGIBLE, NOT_ELIGIBLE, OPEN, NO_PAPERS = "ELIGIBLE", "NOT_ELIGIBLE", "CONDITIONALLY_ELIGIBLE", "PROFILE_INCOMPLETE"

# Tender lines worth reading for terms that apply across rows (used to pick chunks from the database).
PASSAGE_TERMS = ("joint venture", "joint-venture", "consorti", "jv ", "mse", "msme", "micro", "udyam", "startup", "start-up", "similar", "sub-contract", "subcontract", "sub contract", "bid capacity", "bidding capacity",
                 "manufacturer's authori", "manufacturer authori", "maf", "earnest money", "emd", "bid security", "tender fee",
                 "exempt", "relax", "waive", "concession", "reserved", "costing level")


@dataclass
class Row:
    req: Any
    ev: Evaluation

    @property
    def mandatory(self) -> bool:
        """A condition or a paper the bid needs. Terms for the winner and repeated lines settle nothing."""
        return bool(getattr(self.req, "is_mandatory", True)) and self.ev.group not in (clause_terms.TERM, clause_terms.REPEAT)

    @property
    def open(self) -> bool:
        return self.ev.status not in RESOLVED


@dataclass
class Coverage:
    total: int | None = None
    read: int | None = None
    unread: int = 0

    @classmethod
    def of(cls, summary: dict) -> "Coverage":
        c = summary.get("read_coverage")
        if not isinstance(c, dict):
            return cls()

        def n(key: str) -> int | None:
            v = c.get(key)
            if isinstance(v, (list, tuple)):
                return len(v)
            return int(v) if isinstance(v, (int, float)) else None

        total, read = n("pages_total"), n("pages_read")
        gap = max(0, total - read) if total is not None and read is not None else 0
        # An unread page in any other file of this tender (an annexure, a corrigendum) can hold a condition too.
        by_doc = [d for d in (summary.get("read_coverage_by_doc") or {}).values() if isinstance(d, dict)]
        everywhere = sum(len(d.get("pages_unreadable") or []) for d in by_doc)
        return cls(total, read, max(n("pages_unreadable") or 0, gap, everywhere))


@dataclass
class Assessment:
    rows: list[Row]
    verdict: str
    readiness: int
    reasons: list[str] = field(default_factory=list)      # disqualifying reasons
    holds: list[str] = field(default_factory=list)        # why it cannot be plain ELIGIBLE beyond the rows
    coverage: Coverage = field(default_factory=Coverage)
    completeness_pct: int = 0
    missing_docs: list[str] = field(default_factory=list)

    @property
    def open_rows(self) -> list[Row]:
        return [r for r in self.rows if r.mandatory and r.open]


def make_context(tender: Any, requirements: list[Any], facts: list[Any], docs: list[Any],
                 passages: list[Passage] | None = None) -> tuple[Context, CompanyProfile]:
    """(what is confirmed, the same company with its unconfirmed values included)"""
    return (Context(TenderView.of(tender), build_profile(facts, docs), list(requirements), list(passages or [])),
            build_profile(facts, docs, include_unconfirmed=True))


# ── Company papers ───────────────────────────────────────────────────

def completeness(c: CompanyProfile) -> tuple[int, list[str]]:
    has = c.doc_types
    checks = (
        (20, bool(c.gstin or c.pan or has & {"gst_cert", "pan_card"}), None),
        (0, bool(c.gstin or "gst_cert" in has), "GST Registration Certificate"),
        (0, bool(c.pan or "pan_card" in has), "Company PAN Card"),
        (30, bool(c.turnover or c.max_turnover or c.undated_turnover), "CA Turnover Certificate / Audited Balance Sheet"),
        (25, bool(c.works), "Work Orders / Completion Certificates (Experience)"),
        (15, bool(c.solvency or c.net_worth), "Bank Solvency / Net Worth Certificate"),
        (10, any(h.cred.kind not in ("gst", "pan", "udyam", "startup") for h in c.held), None),
    )
    return sum(w for w, ok, _ in checks if ok), [name for _, ok, name in checks if name and not ok]


# ── Verdict ──────────────────────────────────────────────────────────

def _with_answer(ev: Evaluation, answer: dict | None) -> Evaluation:
    """A row only a person can settle, settled by the user's own answer."""
    if not answer or ev.status != "NEEDS_REVIEW" or not ev.confirmable:
        return ev
    if answer.get("answer") == "meets":
        return replace(ev, status="COMPLIANT", rationale=f"You confirmed that you meet this. {ev.rationale}", user_answer=answer,
                       evidence=[{"kind": "user", "label": "Confirmed by you"}], how_to_fix="Keep the paper that proves this ready.")
    if answer.get("answer") == "does_not_meet":
        return replace(ev, status="NON_COMPLIANT", rationale=f"You said you do not meet this. {ev.rationale}", user_answer=answer,
                       disqualifier="You said you do not meet this")
    return ev


def assess(ctx: Context, all_facts: CompanyProfile | None = None, *, answers: dict[Any, dict] | None = None,
           pending_changes: int = 0, unread_files: tuple[str, ...] = ()) -> Assessment:
    answers = answers or {}
    rows = []
    evs = clause_choice.settle(ctx.requirements, [evaluate(req, ctx, all_facts) for req in ctx.requirements], ctx)
    evs = clause_terms.sort_out(ctx.requirements, evs, set(answers))
    for req, ev in zip(ctx.requirements, evs):
        ev = _with_answer(ev, answers.get(getattr(req, "id", None)))
        if ev.disqualifier and not getattr(req, "is_mandatory", True):
            ev = replace(ev, disqualifier=None)
        rows.append(Row(req, ev))
    must = [r for r in rows if r.mandatory]
    cover = Coverage.of(ctx.tender.summary)
    pct, missing = completeness(ctx.company)

    holds: list[str] = []
    if not must:
        holds.append("No eligibility conditions were found in the tender text. Read the tender before you decide.")
    if ctx.tender.summary.get("extraction_failed"):
        holds.append("Parts of the tender could not be read by us. Conditions may be missing here.")
    if cover.unread:
        n = cover.unread
        holds.append(f"{n} page{'s' if n > 1 else ''} of the tender could not be read. Read {'them' if n > 1 else 'it'} yourself: "
                     "conditions there are not in this check.")
    if pending_changes:
        holds.append(f"A corrigendum has {pending_changes} change{'s' if pending_changes > 1 else ''} you have not accepted yet.")
    if unread_files:
        n = len(unread_files)
        holds.append(f"We have not read {'these files' if n > 1 else 'this file'}: {', '.join(unread_files[:3])}{f' and {n - 3} more' if n > 3 else ''}. "
                     "Conditions there are not in this check.")
    c = ctx.company
    kept = next((s for p in ctx.passages if (s := reserved_for_mse(p.text))), None)
    if kept and not (c.udyam and c.msme_category in ("micro", "small") and c.msme_activity != "trading") and not any(reserved_for_mse(req_text(r)) for r in ctx.requirements):
        holds.append(f"The tender may be open only to micro and small enterprises: “{kept[:160]}”. Read this line before you decide.")
    if ctx.tender.bid_date is None:
        holds.append("The closing date was not found, so dates on your papers could not be checked against it.")

    failed = [r for r in must if r.ev.status == "NON_COMPLIANT"]
    open_ = [r for r in must if r.open]
    if failed:
        verdict = NOT_ELIGIBLE
    elif not open_ and not holds:
        verdict = ELIGIBLE
    elif pct < 45 and not (ctx.company.turnover and ctx.company.works) and (not must or any(r.ev.status == "MISSING" for r in open_)):
        verdict = NO_PAPERS
    else:
        verdict = OPEN
    reasons = [f"{getattr(r.req, 'title', '')}: {_reason(r.ev)}" for r in failed]
    done = sum(1 for r in must if not r.open)
    return Assessment(rows, verdict, int(100 * done / len(must)) if must else 0, reasons, holds, cover, pct, missing)


def _reason(ev: Evaluation) -> str:
    return (ev.shortfall or {}).get("text") or ev.disqualifier or ev.rationale


# ── Ways in ──────────────────────────────────────────────────────────

_JV_RE = re.compile(r"\bjoint\s*[-–]?\s*ventures?\b|\bconsorti(?:um|a)\b|\bjv\b", re.I)
_JV_NO_RE = re.compile(r"\b(?:joint\s*[-–]?\s*ventures?|consorti(?:um|a)|jv)\b[^.;]{0,80}?\b(?:not|never)\s+(?:be\s+)?(?:\w+\s+)?(?:allow|permit|accept|eligible|"
                       r"entertain|consider|applicable|acceptable)\w*|\bno\s+(?:joint\s*[-–]?\s*venture|consortium|jv)\b|"
                       r"\b(?:joint\s*[-–]?\s*ventures?|consortium|jv)\b[^.;]{0,20}[:\-–]\s*(?:no|not\s+(?:allowed|permitted))\b|"
                       r"\bnot\s+(?:allow|permit|accept)\w*[^.;]{0,40}\b(?:joint\s*[-–]?\s*venture|consortium|jv)\b", re.I)
_JV_YES_RE = re.compile(r"\b(?:allow|permit|accept|eligible|may|can)\w*\b|\blead\s+(?:partner|member)|\beach\s+(?:partner|member)|"
                        r"\bmembers?\s+of\s+(?:the\s+)?(?:jv|joint|consort)|\bmaximum\b", re.I)
_OEM_RE = re.compile(r"\bmanufacturer['’]?s?\s+authori[sz]ation|\bmaf\b|\boem\s+authori[sz]", re.I)


def _find(ctx: Context, test) -> tuple[str, int | None, str | None] | None:
    """First tender sentence that passes the test, with its page and clause."""
    for r in ctx.requirements:
        if getattr(r, "citation_status", None) == "unverified":
            continue
        for s in sentences(getattr(r, "exact_snippet", None)):
            if test(s):
                return s[:300], getattr(r, "page_number", None), getattr(r, "clause_ref", None)
    for p in ctx.passages:
        for s in sentences(p.text):
            if test(s):
                return s[:300], p.page, None
    return None


def jv_position(ctx: Context) -> dict:
    no = _find(ctx, lambda s: _JV_NO_RE.search(s))
    yes = None if no else _find(ctx, lambda s: _JV_RE.search(s) and _JV_YES_RE.search(s))
    hit = no or yes
    return {"key": "jv", "title": "Joint venture", "available": "no" if no else "yes" if yes else "not_stated",
            "text": "This tender does not allow a joint venture." if no else
                    "This tender allows a joint venture. Check the share and experience each partner must have." if yes else
                    "The tender text we read does not say if a joint venture is allowed. Ask in the pre-bid meeting.",
            "snippet": hit[0] if hit else None, "page": hit[1] if hit else None, "clause": hit[2] if hit else None}


def routes(ctx: Context, today: date) -> list[dict]:
    """Legal ways in that this tender itself offers (or denies), with its own line."""
    out = [jv_position(ctx)]
    c = ctx.company
    line = experience_relief(ctx)
    hit = _find(ctx, lambda s: s[:300] == line) if line else None
    if line:
        out.append({"key": "relief", "title": "MSE or startup relaxation", "available": "yes",
                    "text": "The tender relaxes turnover or experience for companies like yours. Attach your certificate to claim it.",
                    "snippet": line, "page": hit[1] if hit else None, "clause": hit[2] if hit else None})
    elif c.msme_category or c.is_startup:
        out.append({"key": "relief", "title": "MSE or startup relaxation", "available": "not_stated", "snippet": None, "page": None, "clause": None,
                    "text": "We found no line that relaxes turnover or experience for MSEs or startups in this tender."})
    if any(getattr(r, "id", None) and _OEM_RE.search(req_text(r)) for r in ctx.requirements):
        hit = _find(ctx, lambda s: _OEM_RE.search(s))
        out.append({"key": "oem", "title": "Manufacturer's authorisation", "available": "yes",
                    "text": "A dealer can bid with a letter from the manufacturer. Ask for one that names this tender.",
                    "snippet": hit[0] if hit else None, "page": hit[1] if hit else None, "clause": hit[2] if hit else None})
    pb = ctx.tender.pre_bid_on
    if pb and pb >= today:
        out.append({"key": "prebid", "title": "Ask before the pre-bid meeting", "available": "yes", "deadline": pb.isoformat(),
                    "text": f"Send your question before {pb:%d %b %Y}. The department can change a condition for everyone by corrigendum.",
                    "snippet": None, "page": None, "clause": None})
    else:
        out.append({"key": "prebid", "title": "Ask before the pre-bid meeting", "available": "no" if pb else "not_stated",
                    "deadline": pb.isoformat() if pb else None, "snippet": None, "page": None, "clause": None,
                    "text": f"The pre-bid meeting was on {pb:%d %b %Y}." if pb else "No pre-bid meeting date was found in the tender."})
    return out


_ROUTES_FOR = {
    "turnover": ("jv", "relief", "prebid"), "similar_work": ("jv", "relief", "prebid"), "bid_capacity": ("jv", "prebid"),
    "net_worth": ("jv", "prebid"), "solvency": ("prebid",), "working_capital": ("jv", "prebid"), "profit": ("jv", "prebid"),
    "oem_authorisation": ("oem", "prebid"), "experience_years": ("jv", "relief", "prebid"), "equipment": ("jv", "prebid"),
    "manpower": ("jv", "prebid"), "certificate": ("prebid",), "registration": ("prebid",),
}


def path(a: Assessment, ways: list[dict]) -> list[dict]:
    """Every failed or open mandatory condition, worst first, with what would settle it."""
    usable = {w["key"] for w in ways if w["available"] == "yes"}
    out = []
    for r in sorted(a.open_rows, key=lambda r: (r.ev.status != "NON_COMPLIANT", clause_terms.weight(r.ev))):
        keys = _ROUTES_FOR.get(r.ev.kind, ("prebid",))
        out.append({
            "requirement_id": str(getattr(r.req, "id", "")), "title": getattr(r.req, "title", ""), "status": r.ev.status, **r.ev.details(),
            "rationale": r.ev.rationale, "unread": r.ev.unread[:6],  # the clause's words that need the user's eyes
            # A missing paper is fixed by adding it; only a shortfall or an unclear clause needs another way in.
            "routes": [k for k in keys if k in usable] if r.ev.status == "NON_COMPLIANT" or r.ev.clause_unclear else [],
        })
    return out


# ── Go / no-go ───────────────────────────────────────────────────────

def confidence(a: Assessment, ctx: Context) -> dict:
    unverified = sum(1 for r in a.rows if getattr(r.req, "citation_status", None) == "unverified")
    level, text = "high", "Every page was read, and each condition is quoted from the tender."
    if a.coverage.unread or ctx.tender.summary.get("extraction_failed") or not any(r.mandatory for r in a.rows):
        level, text = "low", a.holds[0] if a.holds else "Parts of the tender could not be read."
    elif unverified:
        level = "medium"
        text = f"{unverified} condition{'s' if unverified > 1 else ''} could not be matched word for word with the tender."
    elif a.coverage.total is None:
        level, text = "medium", "This tender was read before we started counting pages, so we cannot say how much of it was read."
    return {"level": level, "text": text, "pages_total": a.coverage.total, "pages_read": a.coverage.read,
            "pages_unreadable": a.coverage.unread}


_HEAD = {ELIGIBLE: "You can bid", NOT_ELIGIBLE: "Do not bid as things stand", OPEN: "Not decided yet", NO_PAPERS: "Add your papers first"}


def decision(a: Assessment, ctx: Context, today: date) -> dict:
    t = ctx.tender
    failed = [r for r in a.open_rows if r.ev.status == "NON_COMPLIANT"]
    papers = [r for r in a.rows if r.mandatory and r.ev.group == clause_terms.PAPER]
    open_ = [r for r in a.open_rows if r.ev.status != "NON_COMPLIANT" and r.ev.group != clause_terms.PAPER]
    open_.sort(key=lambda r: clause_terms.weight(r.ev))
    own = [r for r in a.rows if r.mandatory and r.ev.user_answer and r.ev.status == "COMPLIANT"]
    reasons = [{"text": f"{getattr(r.req, 'title', '')}: {_reason(r.ev)}", "requirement_id": str(getattr(r.req, "id", "")), "tone": "bad"} for r in failed]
    reasons += [{"text": h, "requirement_id": None, "tone": "warn"} for h in a.holds]
    reasons += [{"text": f"{getattr(r.req, 'title', '')}: {r.ev.how_to_fix or r.ev.rationale}", "requirement_id": str(getattr(r.req, "id", "")),
                 "tone": "warn"} for r in open_]
    if n := sum(1 for r in papers if r.open):
        reasons.append({"text": f"{n} paper{'s' if n > 1 else ''} to prepare for this bid. The bid file makes or lists {'them' if n > 1 else 'it'}.", "requirement_id": None, "tone": "warn"})
    if not reasons:
        met = [r for r in a.rows if r.mandatory and r.ev.status in RESOLVED]
        first = sorted(met, key=lambda r: r.ev.kind not in ("turnover", "similar_work", "bid_capacity"))
        reasons = [{"text": f"{getattr(r.req, 'title', '')}: {r.ev.rationale}", "requirement_id": str(getattr(r.req, "id", "")), "tone": "good"}
                   for r in first if r.ev.status != "NOT_APPLICABLE"]
    days = (t.bid_date - today).days if t.bid_date else None
    emd = emd_position(ctx)["outcome"] if t.emd_inr else None
    fee = t.summary.get("tender_fee_inr")
    fee = float(fee) if isinstance(fee, (int, float)) and fee > 0 else None
    security = t.estimated_inr * t.pbg_percent / 100 if t.estimated_inr and t.pbg_percent else None
    return {
        "verdict": a.verdict, "headline": "Closed" if days is not None and days < 0 else _HEAD[a.verdict],
        "failed_count": len(failed), "open_count": len(open_), "met_count": sum(1 for r in a.rows if r.mandatory and not r.open and r.ev.group != clause_terms.PAPER),
        "total_count": sum(1 for r in a.rows if r.mandatory) - len(papers), "paper_count": len(papers),
        "self_confirmed_count": len(own),
        "days_left": days, "closing_on": t.bid_date.isoformat() if t.bid_date else None,
        "money": {"emd_inr": t.emd_inr, "emd_exempt": emd == "exempt", "emd_maybe_exempt": emd in ("unknown", "not_stated"),
                  "tender_fee_inr": fee, "performance_security_inr": security, "performance_security_percent": t.pbg_percent,
                  "with_bid_inr": (0 if emd == "exempt" else (t.emd_inr or 0)) + (fee or 0) or None},
        "reasons": reasons[:3], "confidence": confidence(a, ctx), "holds": a.holds,
    }


# ── What if ──────────────────────────────────────────────────────────

@dataclass
class WhatIf:
    average_turnover_inr: float | None = None
    work_value_inr: float | None = None
    works_count: int = 1
    net_worth_inr: float | None = None
    solvency_inr: float | None = None
    commitments_inr: float | None = None
    partner_turnover_inr: float | None = None
    partner_work_value_inr: float | None = None
    partner_net_worth_inr: float | None = None

    @property
    def has_partner(self) -> bool:
        return any((self.partner_turnover_inr, self.partner_work_value_inr, self.partner_net_worth_inr))


def _supposed_works(value: float, n: int, name: str, on: date | None) -> list[CompanyWork]:
    done = (on or date.today()) - timedelta(days=548)
    return [CompanyWork(name=name, value_inr=value, earliest=done, latest=done, hypothetical=True) for _ in range(n)]


def suppose(c: CompanyProfile, w: WhatIf, bid_date: date | None, partner: bool) -> CompanyProfile:
    """The same company with the numbers typed in; nothing is saved."""
    c = c.copy()
    last = (bid_date or date.today()).year
    years = range(last - 10, last + 1)
    if w.average_turnover_inr:
        c.turnover = {y: w.average_turnover_inr for y in years}
        c.max_turnover = w.average_turnover_inr
    if w.work_value_inr:
        c.works += _supposed_works(w.work_value_inr, max(1, min(w.works_count, 5)), "Work you are supposing", bid_date)
    if w.net_worth_inr is not None:
        c.net_worth = w.net_worth_inr
    if w.solvency_inr is not None:
        c.solvency = w.solvency_inr
        c.solvency_issued = c.solvency_issued or ((bid_date or date.today()) - timedelta(days=30))
    if w.commitments_inr is not None:
        c.commitments, c.commitments_known = w.commitments_inr, True
    if partner:
        if w.partner_turnover_inr:
            c.turnover = {y: c.turnover.get(y, 0) + w.partner_turnover_inr for y in (c.turnover or years)}
            c.max_turnover = max(c.turnover.values())
        if w.partner_work_value_inr:
            c.works += _supposed_works(w.partner_work_value_inr, 1, "Your partner's work", bid_date)
        if w.partner_net_worth_inr:
            c.net_worth = (c.net_worth or 0) + w.partner_net_worth_inr
    return c


def what_if(ctx: Context, all_facts: CompanyProfile | None, w: WhatIf, *, answers: dict | None = None, pending_changes: int = 0,
            unread_files: tuple[str, ...] = ()) -> dict:
    now = assess(ctx, all_facts, answers=answers, pending_changes=pending_changes, unread_files=unread_files)
    jv = jv_position(ctx)
    partner = w.has_partner and jv["available"] != "no"
    also = suppose(all_facts, w, ctx.tender.bid_date, partner) if all_facts is not None else None
    then = assess(replace(ctx, company=suppose(ctx.company, w, ctx.tender.bid_date, partner)), also, answers=answers,
                  pending_changes=pending_changes, unread_files=unread_files)
    notes = []
    if w.has_partner:
        if not partner:
            notes.append("This tender does not allow a joint venture, so the partner's numbers were left out.")
        else:
            notes.append("Partner numbers are simply added to yours. The tender decides how much each partner must have, so read its joint "
                         "venture terms." if jv["available"] == "yes" else
                         "The tender text we read does not say if a joint venture is allowed. Ask before you count on a partner.")
    verdict = then.verdict
    if partner and verdict == ELIGIBLE:
        verdict = OPEN
    changed = [{"requirement_id": str(getattr(b.req, "id", "")), "title": getattr(b.req, "title", ""), "kind": n.ev.kind,
                "before": b.ev.status, "after": n.ev.status, "need": n.ev.need, "have": n.ev.have, "shortfall": n.ev.shortfall}
               for b, n in zip(now.rows, then.rows) if b.ev.status != n.ev.status or b.ev.have != n.ev.have]
    return {"verdict_now": now.verdict, "verdict": verdict, "changed": changed, "notes": notes, "saved": False,
            "still_open": [{"requirement_id": str(getattr(r.req, "id", "")), "title": getattr(r.req, "title", ""), "status": r.ev.status,
                            "shortfall": r.ev.shortfall} for r in then.open_rows]}


# ── Staleness ────────────────────────────────────────────────────────

_NOT_COMPANY = ("company_letterhead_config", "onboarding")


def fingerprint(tender: Any, requirements: list[Any], facts: list[Any], docs: list[Any], pending_changes: int = 0,
                unread_files: tuple[str, ...] = ()) -> str:
    """Changes whenever anything the verdict depends on changes."""
    s = getattr(tender, "summary_jsonb", None) or {}
    data = [
        ENGINE_VERSION, pending_changes, *([list(unread_files)] if unread_files else []),
        [str(getattr(tender, k, None)) for k in ("title", "authority", "estimated_value_inr", "emd_inr", "closing_at", "contract_period_years")],
        [str(s.get(k)) for k in ("procurement_kind", "tender_category", "publish_date", "read_coverage", "read_coverage_by_doc", "extraction_failed", "tender_fee_inr")],
        sorted([str(r.id), str(r.is_mandatory), str(r.numeric_value), str(r.citation_status)] for r in requirements),
        sorted([str(f.id), f.fact_key or "", str(f.raw_value), str(f.numeric_value), json.dumps(f.json_payload, sort_keys=True, default=str),
                str(f.valid_until), str(f.verification_status)] for f in facts
               if not any((f.fact_key or "").lower().startswith(k) for k in _NOT_COMPANY)),
        sorted([str(d.id), str(d.doc_type)] for d in docs),
    ]
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()[:24]
