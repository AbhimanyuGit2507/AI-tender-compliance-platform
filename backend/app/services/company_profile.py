"""
The company as the eligibility rules see it, built from CompanyFact rows. A missing value stays missing:
no assumed year, date, class or amount ever enters a verdict.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from types import SimpleNamespace
from typing import Any

from app.services import credentials as creds_svc
from app.services.clause_text import find_dates
from app.services.compliance_rules import UNCONFIRMED, company_msme_activity, company_msme_category
from app.services.credentials import Credential, HeldCredential

UDYAM_RE = re.compile(r"\bUDYAM-[A-Z]{2}-\d{2}-\d{7}\b", re.I)
_OLD_UAM_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z]\d{7}\b", re.I)
_CERT_CATEGORIES = ("certification", "certificate", "certifications", "license", "licence")
PENDING = "pending"     # category of a value read from a document that would change or add to a saved one


@dataclass
class CompanyWork:
    name: str
    value_inr: float
    earliest: date | None = None      # completion date; a year alone spans the whole year
    latest: date | None = None
    category: str | None = None
    client: str | None = None
    status: str = "completed"         # completed | substantial | ongoing
    role: str = "prime"               # prime | jv | subcontract
    share_pct: float | None = None    # our share when the work was done in a joint venture
    id: str = ""
    # A "what if" work typed on the Eligibility tab: taken as similar work for a government client.
    hypothetical: bool = False


@dataclass
class CompanyProfile:
    turnover: dict[int, float] = field(default_factory=dict)   # by the year the financial year ends in
    undated_turnover: float | None = None
    max_turnover: float | None = None
    net_worth: float | None = None
    solvency: float | None = None
    solvency_issued: date | None = None
    working_capital: float | None = None
    commitments: float | None = None
    commitments_known: bool = False
    profit: dict[int, bool] = field(default_factory=dict)      # year -> made a profit
    works: list[CompanyWork] = field(default_factory=list)
    held: list[HeldCredential] = field(default_factory=list)
    gstin: str | None = None
    pan: str | None = None
    udyam: str | None = None          # the number, only when it is a real Udyam number
    udyam_old: bool = False           # an Udyog Aadhaar number, invalid since 30 June 2022
    msme_category: str | None = None  # micro | small | medium | unknown | None
    msme_activity: str | None = None
    is_startup: bool = False
    registration_year: int | None = None
    doc_types: set[str] = field(default_factory=set)
    location: str | None = None

    @property
    def is_mse(self) -> bool:
        return self.msme_category in ("micro", "small")

    def copy(self, **changes: Any) -> "CompanyProfile":
        return replace(self, **{"turnover": dict(self.turnover), "works": list(self.works), "held": list(self.held),
                                "profit": dict(self.profit), **changes})


def _year(v: Any) -> int | None:
    try:
        y = int(float(v))
    except (TypeError, ValueError):
        return None
    return y if 1950 <= y <= 2100 else None


def _day(v: Any) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    found = find_dates(str(v)) if v else []
    return found[0].date() if found else None


def work_from_payload(name: str, value: float, p: dict, fact_id: str = "") -> CompanyWork:
    done = _day(p.get("completion_date"))
    year = _year(p.get("completion_year"))
    earliest, latest = (done, done) if done else ((date(year, 1, 1), date(year, 12, 31)) if year else (None, None))
    status = str(p.get("completion_status") or "completed").lower()
    role = str(p.get("role") or "prime").lower()
    try:
        share = float(p["share_pct"]) if p.get("share_pct") not in (None, "") else None
    except (TypeError, ValueError):
        share = None
    return CompanyWork(name=str(p.get("name") or name), value_inr=value, earliest=earliest, latest=latest,
                       category=p.get("category"), client=p.get("client"),
                       status=status if status in ("completed", "substantial", "ongoing") else "completed",
                       role=role if role in ("prime", "jv", "subcontract") else "prime", share_pct=share, id=fact_id)


def pending_target(fact: Any) -> Any | None:
    """The fact a pending proposal would become, as a fact-like object."""
    p = getattr(fact, "json_payload", None) or {}
    t = p.get("target")
    if not isinstance(t, dict):
        return None
    return SimpleNamespace(
        id=getattr(fact, "id", None), fact_category=t.get("category") or "", fact_key=t.get("key") or "",
        raw_value=t.get("raw"), numeric_value=t.get("num"), json_payload=t.get("payload"),
        valid_from=None, valid_until=_day(t.get("valid_until")), verification_status="needs_confirmation")


def is_unconfirmed(f: Any) -> bool:
    return (getattr(f, "verification_status", None) or "verified") in UNCONFIRMED


def build_profile(facts: list[Any], company_docs: list[Any], *, include_unconfirmed: bool = False) -> CompanyProfile:
    """Confirmed facts only, unless asked for the "what if you confirm these" view (rejected ones never count)."""
    rows: list[Any] = []
    for f in facts:
        if (f.fact_category or "").lower() == PENDING:
            target = pending_target(f) if include_unconfirmed and f.verification_status != "rejected" else None
            if target is not None:
                rows.append(target)
        elif not is_unconfirmed(f) or (include_unconfirmed and f.verification_status != "rejected"):
            rows.append(f)

    p = CompanyProfile(doc_types={d.doc_type for d in company_docs if getattr(d, "doc_type", None)})
    for f in rows:
        cat, key = (f.fact_category or "").lower(), (f.fact_key or "").lower()
        raw = (f.raw_value or "").strip()
        num = float(f.numeric_value) if f.numeric_value is not None else None
        payload = f.json_payload if isinstance(f.json_payload, dict) else {}
        fid = str(getattr(f, "id", "") or "")
        if key in ("gstin", "registration_gstin"):
            if raw:
                p.gstin = raw
                p.held.append(HeldCredential(Credential("gst", state=creds_svc.GST_STATE.get(raw[:2], "")),
                                             f"GSTIN {raw}", fact_id=fid))
        elif key in ("pan", "registration_pan"):
            if raw:
                p.pan = raw
                p.held.append(HeldCredential(Credential("pan"), f"PAN {raw}", fact_id=fid))
        elif key in ("udyam", "msme"):
            m = UDYAM_RE.search(raw)
            p.udyam = m.group(0).upper() if m else None
            p.udyam_old = not m and bool(_OLD_UAM_RE.search(raw))
            if m:
                p.held.append(HeldCredential(Credential("udyam"), f"Udyam {p.udyam}", fact_id=fid))
        elif key in ("startup", "dpiit"):
            p.is_startup = bool(raw) and raw.upper() != "DPIIT-VERIFIED"
            if p.is_startup:
                p.held.append(HeldCredential(Credential("startup"), f"DPIIT recognition {raw}", fact_id=fid))
        elif key == "registration_year":
            p.registration_year = _year(num)
        elif key == "location":
            p.location = raw or None
        elif key == "max_turnover_a":
            p.max_turnover = num if num else p.max_turnover
        elif key == "active_commitments_b":
            if num:
                p.commitments, p.commitments_known = num, True
            elif num == 0 and payload.get("stated"):
                p.commitments, p.commitments_known = 0.0, True
        elif key == "net_worth":
            p.net_worth = num if num else p.net_worth
        elif key == "solvency_inr":
            if num:
                p.solvency, p.solvency_issued = num, _day(payload.get("issued_on"))
        elif key == "working_capital":
            p.working_capital = num if num else p.working_capital
        elif key.startswith("profit_fy"):
            y = _year(payload.get("year"))
            if y and payload.get("result") in ("profit", "loss"):
                p.profit[y] = payload["result"] == "profit"
        elif cat == "experience" or "project" in cat:
            if num and num > 0:
                p.works.append(work_from_payload(f.fact_key, num, payload, fid))
        elif cat in _CERT_CATEGORIES:
            text = " ".join(x for x in (f.fact_key, payload.get("issuer"), payload.get("class"), payload.get("number")) if x)
            for c in creds_svc.flat(text):
                p.held.append(HeldCredential(c, payload.get("name") or f.fact_key, _day(f.valid_until), fid))
        elif cat in ("financial", "turnover") or "turnover" in key:
            if num and num > 0 and ("turnover" in key or cat == "turnover"):
                y = _year(payload.get("year"))
                if y:
                    p.turnover[y] = num
                else:
                    p.undated_turnover = num
    p.msme_category = company_msme_category(rows if not include_unconfirmed else [
        SimpleNamespace(**{k: getattr(f, k, None) for k in ("fact_key", "fact_category", "raw_value", "json_payload")},
                        verification_status="verified") for f in rows])
    p.msme_activity = company_msme_activity(rows)
    if p.udyam_old:
        p.msme_category = None
    return p
