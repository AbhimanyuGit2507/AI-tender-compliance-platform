"""
The facts a bid form may ask for, and how a blank in a form is recognised as one of them.

A blank is filled only from a fact the company has confirmed, from the tender itself, or from what the user typed.
Everything else stays a marked blank. Dates, signatures and seals are left for the hand that signs.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.services.bidpack.money import group
from app.services.bidpack.works import record

# Values older code wrote when a document did not state them. They are not facts and must never reach a form.
_INVENTED = {
    "udyam-verified", "dpiit-verified", "cert-verified", "accredited body", "accredited registrar", "client",
    "government / psu client", "public authority", "public sector client", "past project", "executed work",
}


@dataclass(frozen=True)
class Field:
    label: str
    scope: str = "company"      # "company": reused in every bid | "tender": this bid only
    fact_key: str | None = None  # the company_facts key the answer is saved under
    long: bool = False


FIELDS: dict[str, Field] = {
    "company_name": Field("Name of the firm"),
    "registered_address": Field("Registered address", fact_key="location", long=True),
    "constitution": Field("Type of firm (proprietorship, partnership, company)", fact_key="business_type"),
    "pan": Field("PAN", fact_key="pan"),
    "gstin": Field("GSTIN", fact_key="gstin"),
    "udyam_no": Field("Udyam registration number", fact_key="udyam"),
    "phone": Field("Phone number", fact_key="office_phone"),
    "email": Field("Email", fact_key="office_email"),
    "fax": Field("Fax number", fact_key="office_fax"),
    "website": Field("Website", fact_key="website"),
    "signatory_name": Field("Name of the authorised signatory", fact_key="signatory_name"),
    "signatory_designation": Field("Designation of the authorised signatory", fact_key="signatory_designation"),
    "signatory_father": Field("Signatory's father's or husband's name"),
    "signatory_age": Field("Signatory's age"),
    "signatory_address": Field("Signatory's home address", long=True),
    "authorised_by": Field("Name and designation of the person giving the authority"),
    "place": Field("Place of signing"),
    "bank_name": Field("Bank name and branch"),
    "bank_account": Field("Bank account number"),
    "bank_ifsc": Field("Bank IFSC code"),
    "epf_no": Field("EPF code number"),
    "esic_no": Field("ESIC code number"),
    "tender_ref": Field("Tender number", "tender"),
    "tender_title": Field("Name of work", "tender", long=True),
    "tender_date": Field("Date of the tender notice", "tender"),
    "tender_portal": Field("Website the tender was downloaded from", "tender"),
    "authority": Field("Tender inviting authority", "tender", long=True),
    "emd_amount": Field("EMD amount in rupees", "tender"),
    "emd_ref": Field("EMD instrument or UTR number", "tender"),
    "emd_date": Field("Date of the EMD instrument", "tender"),
    "emd_bank": Field("Bank that issued the EMD", "tender"),
    "bid_validity_days": Field("Bid validity in days", "tender"),
    "jv_partner": Field("Name of the JV partner", "tender"),
    "jv_partner_address": Field("Address of the JV partner", "tender", long=True),
    "jv_lead_share": Field("Your share in the JV (%)", "tender"),
    "jv_partner_share": Field("JV partner's share (%)", "tender"),
}


@dataclass
class Profile:
    """Confirmed facts, ready to print."""
    values: dict[str, str] = field(default_factory=dict)
    turnovers: list[dict] = field(default_factory=list)  # [{"year": 2025 (FY ending), "value": "123.00"}], newest first
    projects: list[dict] = field(default_factory=list)
    net_worth: str | None = None
    solvency: str | None = None
    commitments: str | None = None
    equipment: list[str] = field(default_factory=list)
    msme_category: str | None = None
    unconfirmed: int = 0  # facts skipped because nobody has confirmed them

    def to_json(self) -> dict:
        return dict(self.__dict__)

    @classmethod
    def from_json(cls, data: dict | None) -> "Profile":
        return cls(**{k: v for k, v in (data or {}).items() if k in cls.__dataclass_fields__})


def real(value: Any) -> str:
    """The value as text, or '' when it is empty or one of the stand-ins older code invented."""
    s = re.sub(r"[ \t]+", " ", str(value or "")).strip()
    return "" if s.lower() in _INVENTED else s


def fy_label(end_year: int) -> str:
    return f"{end_year - 1}-{end_year % 100:02d}"


def build_profile(company_name: str, facts: list[Any], saved: dict[str, str] | None = None) -> Profile:
    from app.services.compliance_rules import UNCONFIRMED, company_msme_category

    prof = Profile(values={"company_name": real(company_name)}, msme_category=company_msme_category(facts))
    by_key = {f.fact_key: key for key, f in FIELDS.items() if f.fact_key}
    by_key |= {"registration_pan": "pan", "registration_gstin": "gstin", "msme": "udyam_no"}
    turnovers: dict[int, str] = {}
    for f in facts:
        key, cat = (f.fact_key or "").lower(), (f.fact_category or "").lower()
        if (getattr(f, "verification_status", None) or "verified") in UNCONFIRMED:
            prof.unconfirmed += cat in ("experience", "project", "financial", "turnover", "registration")
            continue
        num = getattr(f, "numeric_value", None)
        payload = getattr(f, "json_payload", None) or {}
        if key in by_key and real(f.raw_value):
            prof.values[by_key[key]] = real(f.raw_value)
        elif key == "bid_pack_answers":
            for k, v in payload.items():
                prof.values.setdefault(k, v)
        elif cat in ("financial", "turnover") and re.fullmatch(r"turnover_fy\d{4}", key) and num:
            turnovers[int(key[-4:])] = str(num)
        elif key == "net_worth" and num:
            prof.net_worth = str(num)
        elif key == "solvency_inr" and num:
            prof.solvency = str(num)
        elif key == "active_commitments_b" and (num or (num == 0 and payload.get("stated"))):
            prof.commitments = str(num)
        elif cat in ("experience", "project") and (num or payload.get("value_inr")):
            prof.projects.append({
                "id": str(f.id)[:8], "name": real(payload.get("name") or f.fact_key), "client": real(payload.get("client")),
                "value": str(num or payload["value_inr"]), "year": payload.get("completion_year"),
                **record(f.fact_key, num or payload["value_inr"], payload, str(f.id)),
                **{k: real(payload.get(k)) for k in ("agreement_no", "start_date", "stipulated_completion",
                                                     "completed_on", "nature", "completion_date") if real(payload.get(k))},
            })
        elif ("equipment" in cat or "machinery" in cat or "plant" in key) and real(f.raw_value):
            prof.equipment.append(real(f.raw_value))
    prof.turnovers = [{"year": y, "value": turnovers[y]} for y in sorted(turnovers, reverse=True)]
    prof.projects.sort(key=lambda p: (-(int(p["year"]) if str(p.get("year") or "").isdigit() else 0), -float(p["value"])))
    for k, v in (saved or {}).items():
        if isinstance(v, str) and v.strip():
            prof.values.setdefault(k, v.strip())
    return prof


def tender_values(tender: Any, instrument: Any = None) -> dict[str, str]:
    """What the tender itself (and the EMD recorded against it) says."""
    s = getattr(tender, "summary_jsonb", None) or {}
    out = {
        "tender_ref": real(tender.reference_no), "tender_title": real(tender.title), "authority": real(tender.authority),
        "tender_date": real(s.get("publish_date")), "tender_portal": real(s.get("portal")),
        "emd_amount": group(tender.emd_inr) if tender.emd_inr else "",
    }
    try:
        days = int(s.get("bid_validity_days") or 0)
    except (TypeError, ValueError):
        days = 0
    if days > 0:
        out["bid_validity_days"] = str(days)
    if instrument is not None:
        out["emd_ref"], out["emd_bank"] = real(instrument.reference_no), real(instrument.bank)
        if instrument.issued_on:
            out["emd_date"] = instrument.issued_on.strftime("%d-%m-%Y")
    return {k: v for k, v in out.items() if v}


def ist_today() -> datetime:
    from app.services.scheduler import today_ist
    d = today_ist()
    return datetime(d.year, d.month, d.day)


# ── Which fact does this blank want? ─────────────────────────────────
# `cue` is the text just before the blank, or the hint in brackets beside it.

_NO = r"(?:\s*(?:no|number|num)\b\.?s?)?"
_BIDDER = r"(?:the\s+)?(?:bidder|tenderer|firm|company|contractor|agency|applicant|organi[sz]ation|vendor|supplier|service\s+provider)"
_CUES: list[tuple[str, str]] = [
    # by hand, at signing
    ("@hand", r"(?:signature|signed|\bsign\b|seal|stamp|witness(?:es)?|thumb|initials|हस्ताक्षर|मुहर|साक्षी)[^.]{0,40}$"),
    ("@third", r"(?:udin|membership|\bfrn\b|firm\s+reg(?:istratio)?n|chartered\s+accountant|notary|oath)[^.]{0,30}$"),
    ("tender_date", r"(?:nit|tender|bid|rfp|notice|निविदा)(?:no\.|[^.]){0,60}(?:dated?|dt\.?|दिनांक)$"),
    ("@hand", r"(?:\bdated?|\bdt|दिनांक|\bday\s+of|this|on\s+this\s+the)$"),
    # people
    ("signatory_father", r"(?:\b[sdw]\s*/\s*o\b|son\s+of|daughter\s+of|wife\s+of|father'?s?(?:\s*/\s*husband'?s?)?\s+name)[^.]{0,20}$"),
    ("signatory_age", r"\baged?(?:\s+about)?$"),
    ("signatory_address", r"(?:\br\s*/\s*o\b|resident\s+of|residing\s+at)$"),
    ("signatory_designation", r"(?:designation|capacity(?:\s+(?:as|of))?|पदनाम|\bपद)(?:\s+of\s+[\w\s]{3,40})?$"),
    ("signatory_name", r"(?:name\s+(?:and\s+designation\s+)?of\s+(?:the\s+)?(?:duly\s+)?(?:authori[sz]ed\s+)?(?:signatory|person\s+signing|signing\s+person|"
                       r"representative|deponent|executant)|authori[sz]ed\s+(?:signatory|person|representative)(?:'?s)?\s+name|"
                       r"हस्ताक्षरकर्ता\s+का\s+नाम|\bI,?\s*(?:Shri|Sri|Smt|Mr|Ms|Mrs)?\.?(?:\s*/\s*(?:Shri|Smt|Mr|Ms|Mrs|Dr)\.?)*)$"),
    # the bidder
    ("company_name", rf"(?:name\s+of\s+(?:the\s+)?(?:{_BIDDER})(?:\s*/\s*\w+)*|{_BIDDER}(?:'s)?\s+name|full\s+name\s+of\s+{_BIDDER}|"
                     r"\bM\s*/\s*s\.?|for\s+and\s+on\s+behalf\s+of|(?:निविदाकार|फर्म|ठेकेदार|कंपनी)\s+का\s+नाम)$"),
    ("pan", rf"(?:\bPAN\b(?:\s*card)?{_NO}|permanent\s+account\s+number|स्थायी\s+(?:खाता|लेखा)\s+(?:संख्या|सं\.?))(?:\s+of\s+{_BIDDER})?$"),
    ("gstin", rf"(?:\bGST(?:IN|\s*IN)?\b(?:\s*/\s*\w+)?(?:\s+(?:regn?|registration|identification)\.?)?{_NO}|जीएसटी[^.]{{0,20}})(?:\s+of\s+{_BIDDER})?$"),
    ("udyam_no", rf"(?:udyam|msme|\bmse\b)(?:\s+(?:regn?|registration|certificate))?\.?{_NO}$"),
    ("bank_ifsc", r"\bIFSC?\b[^.]{0,12}$"),
    ("bank_account", rf"(?:account|a\s*/\s*c){_NO}$"),
    ("epf_no", r"\b(?:epf|pf|provident\s+fund)\b[^.]{0,24}$"),
    ("esic_no", r"\besic?\b[^.]{0,24}$"),
    ("email", r"\be-?\s?mail(?:\s*(?:id|address))?$"),
    ("tender_portal", r"web\s?site(?:\(s\)|s)?\s+namely$"),
    ("website", r"\bweb\s?site(?:\s+address)?$"),
    ("fax", rf"\bfax{_NO}$"),
    ("phone", rf"(?:\b(?:tele)?phone|\btel\.?|\bmobile|\bcontact)(?:\s*/\s*\w+)*{_NO}$"),
    ("constitution", r"(?:legal\s+status|constitution|type|status)\s+of\s+" + _BIDDER + "$"),
    ("registered_address", r"(?:(?:registered|head|office|postal|correspondence|communication|full|complete|permanent)\s+(?:\w+\s+)?)?address(?:es)?"
                           rf"(?:\s+(?:of|for)\s+(?:{_BIDDER}|communication|correspondence))?$|having\s+(?:its\s+|our\s+)?(?:registered\s+|head\s+)?office\s+at$|पता$"),
    # the tender
    ("tender_ref", rf"(?:\b(?:nit|tender|bid|rfp|rfq|e-?tender|enquiry)\b(?:\s+(?:notice|enquiry|reference|ref|id))*\.?{_NO}|"
                   r"निविदा\s+(?:सूचना\s+)?(?:क्रमांक|संख्या|सं\.?))$"),
    ("tender_title", r"(?:name\s+of\s+(?:the\s+)?(?:work|project|tender)(?:\s*/\s*(?:work|tender|project))?|tender\s+for(?:\s+the\s+work(?:\s+of)?)?|work\s+of|कार्य\s+का\s+नाम)$"),
    ("authority", r"(?:name\s+of\s+(?:the\s+)?(?:employer|tender\s+inviting\s+authority|department|purchaser)|tender\s+inviting\s+authority|\bemployer|department)$"),
    ("emd_amount", r"(?:\bemd\b|earnest\s+money|bid\s+security)[^.]{0,60}(?:rs\.?|₹|inr|amount(?:\s+of)?|rupees)$"),
    ("bid_validity_days", r"valid(?:ity)?[^.]{0,60}(?:period\s+of|for|of)$"),
    ("bank_name", r"(?:name\s+of\s+(?:the\s+)?bank|\bbank(?:er)?s?(?:'s)?\s+name|bank\s+(?:and|&)\s+branch)$"),
    ("place", r"(?:\bplace|\bstation|स्थान)$"),
]
_CUE_RES = [(k, re.compile(p, re.I | re.S)) for k, p in _CUES]
_CUE_TAIL = re.compile(r"[\s:;=\-–—.,(\[\"'“”|/]+$")


def match_cue(cue: str) -> str | None:
    """The field a blank asks for; '@hand' for ink at signing; '@third' for a CA or notary; None when unclear."""
    c = _CUE_TAIL.sub("", re.sub(r"\s+", " ", cue or ""))[-120:]
    if not c:
        return None
    for key, rx in _CUE_RES:
        if rx.search(c):
            return key
    return None
