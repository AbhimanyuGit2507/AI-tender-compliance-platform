"""
What a clause asks about the company itself: how old it is, where its office is, how many works it has in hand, and
whether it makes what it sells. Each is compared with a fact in Company › Details; a missing fact is named.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.services.clause_text import WORD_NUM
from app.services.credentials import state_in

_N = rf"(\d{{1,2}}|{'|'.join(k for k in WORD_NUM if k.isascii())})\s*(?:\(\s*\w+\s*\)\s*)?\+?"


@dataclass(frozen=True)
class Answer:
    status: str             # COMPLIANT | NON_COMPLIANT | NEEDS_REVIEW
    need: str
    why: str
    fix: str = ""
    have: str | None = None
    proof: str = ""


def number(raw: str) -> int:
    return int(raw) if raw.isdigit() else WORD_NUM[raw.lower()]


# ── Works in hand ────────────────────────────────────────────────────

_IN_HAND = r"(?:on|in)\s+(?:their\s+|his\s+|its\s+)?hand|in\s+progress|ongoing|under\s+execution"
_TOO_MANY_RE = re.compile(rf"\b{_N}\s+(?:or\s+more\s+)?(?:ongoing\s+)?(?:works?|contracts?|projects?)\s+(?:or\s+more\s+)?(?:{_IN_HAND})\b", re.I)
_MORE_THAN_RE = re.compile(rf"\bmore\s+than\s+{_N}\s+(?:ongoing\s+)?(?:works?|contracts?|projects?)(?:\s+(?:{_IN_HAND}))?", re.I)
_BARS_RE = re.compile(r"\bnot\s+(?:be\s+)?(?:eligible|allowed|permitted|considered|entitled|have|participate|bid|apply|tender)\b|\bineligible\b|\bdisqualif\w+|\bdebarred\b|\bmaximum\b", re.I)


def works_in_hand(text: str, company: Any) -> Answer | None:
    more = _MORE_THAN_RE.search(text) if re.search(_IN_HAND, text, re.I) else None
    m = more or (_TOO_MANY_RE.search(text) if re.search(r"\bor\s+more\b", text, re.I) else None)
    if not m or not _BARS_RE.search(text) or re.search(r"[₹%]|\brs\b|\bcrore|\blakh", text, re.I):
        return None
    top = number(m.group(1)) + (1 if more else 0)       # the count that shuts a bidder out
    running = [w for w in company.works if w.status == "ongoing"]
    need = f"Fewer than {top} works in hand"
    if len(running) >= top:
        return Answer("NON_COMPLIANT", need, f"The tender shuts out a contractor with {top} or more works in hand. You have {len(running)} listed.",
                      "If one of them is finished, enter its completion date in Company › Completed works.", f"{len(running)} works in hand")
    return Answer("NEEDS_REVIEW", need, f"The tender shuts out a contractor with {top} or more works in hand. Your papers list {len(running)}.",
                  "Confirm that you have no other running work.", f"{len(running)} works in hand")


# ── Maker of the goods ───────────────────────────────────────────────

_MAKER_RE = re.compile(r"\bonly\s+(?:original\s+|bona\s*fide\s+)?manufacturers?\b(?!['’]s?\s+auth)|\b(?:bidder|tenderer|vendor|firm|company|supplier|seller)s?\s+(?:must|shall|should)\s+(?:itself\s+|himself\s+|themselves\s+)?be\s+(?:an?\s+|the\s+)?(?:original\s+|actual\s+)?manufacturers?\b|"
                       r"\b(?:traders?|dealers?|resellers?)\b[^.;]{0,40}\b(?:not\s+(?:be\s+)?(?:eligible|allowed|considered|accepted|permitted))", re.I)
_OR_SELLER_RE = re.compile(r"\bmanufacturers?\b[^.;]{0,60}?(?:\bor\b|/)[^.;]{0,40}?\b(?:dealers?|distributors?|suppliers?|traders?|agents?|resellers?|stockists?)", re.I)


def maker(text: str, company: Any) -> Answer | None:
    if not _MAKER_RE.search(text) or _OR_SELLER_RE.search(text):
        return None
    does, need = company.msme_activity, "Manufacturer of the goods"
    if does in ("trading", "services"):
        return Answer("NON_COMPLIANT", need, f"The tender takes bids from manufacturers only. Your Udyam registration is for {does}.",
                      "If you also make these goods, add that activity to your Udyam registration and upload it again.", f"Udyam activity: {does}")
    if does == "manufacturing":
        return Answer("NEEDS_REVIEW", need, "The tender takes bids from manufacturers only. Your Udyam registration is for manufacturing.", "Confirm that you make the goods this tender asks for.", "Udyam activity: manufacturing")
    return Answer("NEEDS_REVIEW", need, "The tender takes bids from manufacturers only. Your papers do not show whether you make these goods.", "Add your Udyam certificate, which shows your activity, in Company › Documents.")


# ── Office ───────────────────────────────────────────────────────────

_OFFICE_RE = re.compile(r"\b(?P<kind>(?:registered|head|corporate|principal|regional|branch|local|project|service)?)\s*(?:/\s*\w+\s+)?(?:offices?|service\s+cent(?:re|er)s?|establishments?)\s+(?:\w+\s+){0,2}?(?:in|at|within|located\s+(?:in|at)|situated\s+(?:in|at))\s+"
                        r"(?P<where>(?:the\s+)?(?:state\s+of\s+|city\s+of\s+|district\s+of\s+)?(?-i:[A-Z])[\w/]*(?:(?:\s*(?:/|,|\bor\b|&)\s*|\s+)(?-i:[A-Z])[\w/]*)*)", re.I)
_NCR = ("delhi", "new delhi", "ncr", "noida", "greater noida", "gurgaon", "gurugram", "ghaziabad", "faridabad")
_CITY_ALIAS = {"bombay": "mumbai", "bangalore": "bengaluru", "calcutta": "kolkata", "madras": "chennai", "poona": "pune", "gauhati": "guwahati", "pondicherry": "puducherry", "gurgaon": "gurugram"}


def _places(text: str) -> list[str]:
    parts = [re.sub(r"^(?:the\s+)?(?:(?:state|city|district)\s+of\s+)?", "", p.strip().lower()) for p in re.split(r"/|,|\bor\b|&", text)]
    out = [_CITY_ALIAS.get(p, p) for p in parts if p]
    return list(_NCR) if any(p in ("ncr", "delhi ncr") for p in out) else out


def office(text: str, company: Any) -> Answer | None:
    m = _OFFICE_RE.search(text)
    if not m:
        return None
    asked, kind = m.group("where").strip(" ,/"), (m.group("kind") or "").lower()
    need = f"{(kind + ' office').strip().capitalize()} in {asked}"
    if not company.location:
        return Answer("NEEDS_REVIEW", need, "Your office address is not in your papers.", "Add your address in Company › Details, then check again.")
    mine, wanted = _places(company.location), _places(asked)
    if any(w == p for w in wanted for p in mine):
        return Answer("COMPLIANT", need, f"Your address in Company › Details is {company.location}.", have=company.location, proof=f"Address: {company.location}")
    my_state, their_states = state_in(company.location), {s for w in wanted if (s := state_in(w))}
    # A city is only known to be another one when the address names its own city as well.
    elsewhere = bool(their_states) and bool(my_state) and my_state not in their_states and all(state_in(w) for w in wanted) or not their_states and len(mine) > 1
    if kind in ("registered", "head", "corporate", "principal") and elsewhere:
        return Answer("NON_COMPLIANT", need, f"The tender wants a {kind} office in {asked}. Your address is {company.location}.", "If your registered office is in that place, correct the address in Company › Details.", company.location)
    return Answer("NEEDS_REVIEW", need, f"Your address is {company.location}. Your papers do not show another office in {asked}.", f"Confirm if you have an office in {asked}.", company.location)


# ── Age ──────────────────────────────────────────────────────────────

_AGE = r"(?:for\s+|since\s+|of\s+|from\s+)?(?:a\s+)?(?:the\s+)?(?:at\s*least\s+|atleast\s+|last\s+|past\s+|minimum\s+(?:period\s+)?(?:of\s+)?|(?:a\s+)?period\s+of\s+|not\s+less\s+than\s+|more\s+than\s+)*"
_YEARS = r"(?:consecutive\s+)?(?:financial\s+)?(?:years?|yrs?)\b"
_STANDING = r"(?:existence|business|operation|market|trade|industry|incorporat\w+|establish\w+|registered|standing|experience|field)"
_AGE_RES = (re.compile(rf"\b{_STANDING}\b[^.;]{{0,120}}?\b{_AGE}{_N}\s*{_YEARS}", re.I),
            re.compile(rf"\b{_N}\s*{_YEARS}['’]?\s*(?:of\s+|in\s+)?(?:[\w/&-]+\s+){{0,4}}?{_STANDING}\b", re.I))
# Existing as a company, and nothing about what it did in that time.
_ONLY_AGE_RE = re.compile(rf"\b(?:in\s+existence|in\s+operation|incorporated|established|registered)\b\s*(?:in\s+india\s+)?{_AGE}{_N}\s*{_YEARS}|\b{_N}\s*{_YEARS}\s*(?:old|of\s+existence|in\s+existence)\b", re.I)


def years_asked(text: str) -> int | None:
    for rx in (*_AGE_RES, _ONLY_AGE_RE):
        if m := rx.search(text):
            return number(next(g for g in m.groups() if g))
    return None


def only_age(text: str) -> bool:
    return bool(_ONLY_AGE_RE.search(text)) and not re.search(r"\bexperience\b|\bbusiness\s+of\b|\bfield\s+of\b", text, re.I)
