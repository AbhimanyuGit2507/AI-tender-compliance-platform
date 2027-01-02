"""What the eligibility rules take in and give back: the tender, the company's side, and one row of the answer."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from types import SimpleNamespace
from typing import Any, Callable

from app.services import compliance_rules as rules
from app.services.clause_text import first_date, fmt_inr, req_text
from app.services.company_profile import CompanyProfile


KIND_LABEL = {
    "turnover": "Turnover", "similar_work": "Similar work", "certificate": "Certificate", "registration": "Registration",
    "bid_capacity": "Bid capacity", "solvency": "Solvency", "net_worth": "Net worth", "working_capital": "Working capital",
    "profit": "Profit record", "emd": "EMD", "tender_fee": "Tender fee", "experience_years": "Years of experience",
    "oem_authorisation": "OEM authorisation", "manpower": "Staff", "equipment": "Machinery", "declaration": "Declaration",
    "local_content": "Local content", "jv_terms": "Joint venture terms", "mse_relief": "MSE or startup relief",
    "location": "Local presence", "other": "Other condition",
}
RESOLVED = ("COMPLIANT", "EXEMPTION_AVAILABLE", "PREFERENCE_AVAILABLE", "NOT_APPLICABLE")
_SEVERITY = {"NON_COMPLIANT": 5, "MISSING": 4, "NEEDS_REVIEW": 3, "UNVERIFIED": 3, "CONFLICTING": 3,
             "EXEMPTION_AVAILABLE": 2, "PREFERENCE_AVAILABLE": 2, "COMPLIANT": 1, "NOT_APPLICABLE": 0}


@dataclass
class Evaluation:
    status: str
    kind: str = "other"
    need: str | None = None
    have: str | None = None
    rationale: str = ""
    how_to_fix: str | None = None
    # {"text": "Short by ₹1.4 Cr", "amount_inr": 14000000} when a number can be put on it
    shortfall: dict | None = None
    evidence: list[dict] = field(default_factory=list)
    disqualifier: str | None = None
    # The user can settle this row by reading the clause ("we meet this" / "we don't").
    confirmable: bool = False
    # The tender's own wording is what is open, so a pre-bid question makes sense.
    clause_unclear: bool = False
    # Only facts the user has not confirmed yet stand between this row and a pass.
    awaiting_confirmation: bool = False
    citation: dict | None = None
    user_answer: dict | None = None
    # The clause's own words this rule used, and words that are answered by the evidence. For the leftover check only.
    read: list[Any] = field(default_factory=list)
    words: set[str] = field(default_factory=set)
    unread: list[str] = field(default_factory=list)
    group: str = "condition"    # or a paper to make with the bid, a term, a repeat (services/clause_terms.py)

    @property
    def passed(self) -> bool | None:
        if self.status in ("COMPLIANT", "EXEMPTION_AVAILABLE", "PREFERENCE_AVAILABLE"):
            return True
        return False if self.status in ("NON_COMPLIANT", "MISSING") else None

    @property
    def display(self) -> str | None:
        return self.have

    def details(self) -> dict:
        return {"kind": self.kind, "kind_label": KIND_LABEL.get(self.kind, "Other condition"), "need": self.need,
                "have": self.have, "shortfall": self.shortfall, "how_to_fix": self.how_to_fix, "basis": self.evidence,
                "confirmable": self.confirmable, "clause_unclear": self.clause_unclear,
                "awaiting_confirmation": self.awaiting_confirmation, "citation": self.citation, "group": self.group}


@dataclass
class Passage:
    """A piece of tender text that mentions JV, MSE relief, similar work and the like, with its page."""
    text: str
    page: int | None = None


@dataclass
class TenderView:
    title: str = ""
    authority: str | None = None
    estimated_inr: float | None = None
    emd_inr: float | None = None
    contract_years: float | None = None
    bid_date: date | None = None
    invited_on: date | None = None
    pre_bid_on: date | None = None
    kind: str | None = None             # works | goods | services
    scope: str | None = None
    summary: dict = field(default_factory=dict)
    pbg_percent: float | None = None

    @classmethod
    def of(cls, tender: Any) -> "TenderView":
        s = getattr(tender, "summary_jsonb", None) or {}
        closing = getattr(tender, "closing_at", None)
        num = lambda k: float(v) if (v := getattr(tender, k, None)) else None  # noqa: E731
        return cls(title=getattr(tender, "title", None) or "", authority=getattr(tender, "authority", None),
                   estimated_inr=num("estimated_value_inr"), emd_inr=num("emd_inr"),
                   contract_years=num("contract_period_years"), pbg_percent=num("pbg_percent"),
                   bid_date=closing.date() if isinstance(closing, datetime) else closing,
                   invited_on=first_date(s.get("publish_date")), pre_bid_on=first_date(s.get("pre_bid_meeting_date")),
                   kind=rules.tender_procurement_kind(tender), scope=s.get("detailed_scope") or s.get("summary"), summary=s)


@dataclass
class Context:
    tender: TenderView
    company: CompanyProfile
    requirements: list[Any] = field(default_factory=list)
    passages: list[Passage] = field(default_factory=list)
    # What was already looked up in the tender's text. Copies made with `replace` share it, so a clause read again in
    # another form does not read the whole tender again. Only answers that depend on the text and the key are kept here.
    memo: dict = field(default_factory=dict, repr=False, compare=False)

    def scan(self, key: Any, find: Callable[[str], list]) -> list:
        """What `find` picks from each text of the tender, in order. Each text is read once for a `key`."""
        seen = self.memo.setdefault(("scan", key), {})
        out = []
        for t in (req_text(r) for r in self.requirements):
            if t not in seen:
                seen[t] = find(t)
            out += seen[t]
        if ("scan", key, "passages") not in self.memo:
            self.memo["scan", key, "passages"] = [x for p in self.passages for x in find(p.text)]
        return out + self.memo["scan", key, "passages"]

    def emd_relief(self, about: str, who: re.Pattern | None = None) -> rules.Relaxation | None:
        texts = self.texts()
        key = ("emd", about, who, tuple(texts))
        if key not in self.memo:
            self.memo[key] = rules.nit_mse_emd_relaxation(texts, about, who) if who else rules.nit_mse_emd_relaxation(texts, about)
        return self.memo[key]

    def texts(self) -> list[str]:
        return [req_text(r) for r in self.requirements] + [p.text for p in self.passages]


def _short(have: float, need: float, what: str = "") -> dict:
    gap = need - have
    return {"amount_inr": int(round(gap)), "text": f"Short by {fmt_inr(gap)}{f' {what}' if what else ''}"}


def _ev(kind: str, label: str) -> list[dict]:
    return [{"kind": kind, "label": label[:200]}]


def _stand_in(req: Any, snippet: str) -> SimpleNamespace:
    """The same requirement with other words."""
    return SimpleNamespace(**{**{k: getattr(req, k, None) for k in ("id", "title", "category", "is_mandatory", "numeric_value", "unit", "clause_ref", "page_number", "citation_status")}, "exact_snippet": snippet})
