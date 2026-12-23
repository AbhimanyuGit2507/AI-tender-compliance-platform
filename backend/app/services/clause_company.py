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
                       r"\b(?:traders?|dealers?|resellers?)\b[^.;]{0,40}\b(?:not\s+(?:be\s+)?(?:eligible|allowed|considered|accepted|permitted))|\bonly\s+from\s+(?:the\s+)?(?:original\s+)?manufacturers?\b", re.I)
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

_OFFICE_RE = re.compile(r"\b(?P<kind>(?:(?:registered|head|corporate|principal|regional|zonal|branch|local|project|service|head\s*quarters?)(?:\s*(?:/|,|\bor\b)\s*)?)*)\s*(?:offices?|service\s+cent(?:re|er)s?|establishments?)\s+(?:\w+\s+){0,2}?(?:in|at|within|located\s+(?:in|at)|situated\s+(?:in|at))\s+"
                        r"(?P<where>(?:the\s+)?(?:state\s+of\s+|city\s+of\s+|district\s+of\s+)?(?-i:[A-Z])[\w/]*(?:(?:\s*(?:/|,|\bor\b|&)\s*|\s+)(?-i:[A-Z])[\w/]*)*)", re.I)
_LIMITS_RE = re.compile(r"\boffices?\b[^.;]{0,120}?\b(?:in|within)\s+(?:the\s+)?(?:geographical\s+|municipal\s+|territorial\s+)?(?:limits?|boundar(?:y|ies)|jurisdiction|area)\s+of\s+(?P<where>(?:the\s+)?(?:state\s+of\s+|city\s+of\s+)?(?-i:[A-Z])\w*(?:\s+(?-i:[A-Z])\w*)*)", re.I)
_NCR = ("delhi", "new delhi", "ncr", "noida", "greater noida", "gurgaon", "gurugram", "ghaziabad", "faridabad")
# The State of the cities that offices are most often asked in.
_CITY_STATE = {**{c: "delhi" for c in ("delhi", "new delhi")}, **{c: "uttar pradesh" for c in ("noida", "greater noida", "ghaziabad", "lucknow", "kanpur", "varanasi", "agra", "prayagraj", "meerut")}, **{c: "haryana" for c in ("gurugram", "faridabad", "panipat", "karnal")},
               **{c: "maharashtra" for c in ("mumbai", "pune", "nagpur", "nashik", "thane", "solapur", "kolhapur", "amravati")}, **{c: "karnataka" for c in ("bengaluru", "mysuru", "hubballi", "mangaluru")}, **{c: "tamil nadu" for c in ("chennai", "coimbatore", "madurai", "salem")},
               **{c: "telangana" for c in ("hyderabad", "warangal")}, **{c: "andhra pradesh" for c in ("visakhapatnam", "vijayawada", "guntur", "tirupati")}, **{c: "west bengal" for c in ("kolkata", "howrah", "siliguri", "durgapur")}, **{c: "gujarat" for c in ("ahmedabad", "surat", "vadodara", "rajkot", "gandhinagar")},
               **{c: "rajasthan" for c in ("jaipur", "jodhpur", "kota", "udaipur", "ajmer")}, **{c: "madhya pradesh" for c in ("bhopal", "indore", "jabalpur", "gwalior")}, **{c: "bihar" for c in ("patna", "gaya", "muzaffarpur")}, **{c: "jharkhand" for c in ("ranchi", "jamshedpur", "dhanbad")},
               **{c: "odisha" for c in ("bhubaneswar", "cuttack", "rourkela")}, **{c: "assam" for c in ("guwahati", "dibrugarh", "silchar")}, **{c: "kerala" for c in ("kochi", "thiruvananthapuram", "kozhikode")}, **{c: "chhattisgarh" for c in ("raipur", "bilaspur", "bhilai")},
               **{c: "punjab" for c in ("ludhiana", "amritsar", "jalandhar", "mohali")}, "dehradun": "uttarakhand", "haridwar": "uttarakhand", "shillong": "meghalaya", "agartala": "tripura", "imphal": "manipur", "shimla": "himachal pradesh", "panaji": "goa", "puducherry": "puducherry"}
_CITY_ALIAS = {"bombay": "mumbai", "bangalore": "bengaluru", "calcutta": "kolkata", "madras": "chennai", "poona": "pune", "gauhati": "guwahati", "pondicherry": "puducherry", "gurgaon": "gurugram"}


def _places(text: str) -> list[str]:
    parts = [re.sub(r"^(?:the\s+)?(?:(?:state|city|district)\s+of\s+)?", "", p.strip().lower()) for p in re.split(r"/|,|\bor\b|&", text)]
    out = [_CITY_ALIAS.get(p, p) for p in parts if p]
    return list(_NCR) if any(p in ("ncr", "delhi ncr") for p in out) else out


# The clause asks the bidder to have the office; "bills shall be sent to the head office" does not.
_HAS_OFFICE_RE = re.compile(r"\b(?:have|having|has|possess\w*|maintain\w*|with)\b[^.;]{0,60}?\b(?:offices?|cent(?:re|er)s?|establishments?)\b|\b(?:offices?|cent(?:re|er)s?|establishments?)\b[^.;]{0,60}?\b(?:shall|should|must)\s+be\b", re.I)


def office(text: str, company: Any) -> Answer | None:
    if not any(_HAS_OFFICE_RE.search(s) for s in text.split(";")[1:] or [text]):
        return None
    m = _OFFICE_RE.search(text) or _LIMITS_RE.search(text)
    if not m:
        return None
    asked, kind = re.sub(r"\s+state$", "", m.group("where").strip(" ,/"), flags=re.I), (m.groupdict().get("kind") or "").lower()
    if re.search(r"\bbranch\b|\bor\b[^.;]{0,30}\boffice", text, re.I) or re.search(r"/|,|\bor\b", kind):
        kind = ""           # another office will do as well, and only the bidder knows of those
    need = f"{(kind + ' office').strip().capitalize()} in {asked}"
    if not company.location:
        return Answer("NEEDS_REVIEW", need, "Your office address is not in your papers.", "Add your address in Company › Details, then check again.")
    mine, wanted = _places(company.location), _places(asked)
    if any(w == p for w in wanted for p in mine) or wanted == ["india"] or any(w == _CITY_STATE.get(p) for w in wanted for p in mine):
        return Answer("COMPLIANT", need, f"Your address in Company › Details is {company.location}.", have=company.location, proof=f"Address: {company.location}")
    home = lambda p: _CITY_STATE.get(p) or state_in(p)  # noqa: E731
    my_state = next((s for p in mine if (s := home(p))), "")
    # Only places we know can be told apart: another State, or another city of the same State when both cities are known.
    my_city = next((p for p in mine if p in _CITY_STATE), None)
    elsewhere = bool(my_state) and all(home(w) and (home(w) != my_state or w in _CITY_STATE and my_city) for w in {_CITY_ALIAS.get(w, w) for w in wanted} - {"ncr"})
    if kind in ("registered", "head", "corporate", "principal") and elsewhere:
        return Answer("NON_COMPLIANT", need, f"The tender wants a {kind} office in {asked}. Your address is {company.location}.", "If your registered office is in that place, correct the address in Company › Details.", company.location)
    return Answer("NEEDS_REVIEW", need, f"Your address is {company.location}. Your papers do not show another office in {asked}.", f"Confirm if you have an office in {asked}.", company.location)


# ── Where a past work was done ───────────────────────────────────────

_WORK_PLACE_RE = re.compile(r"\b(?:executed|completed|done|carried\s+out|performed)\s+(?:with)?in\s+(?:the\s+)?(?:states?\s+of\s+)?(?P<where>(?-i:[A-Z])\w+(?:(?:\s*/\s*|\s*,\s*|\s+or\s+|\s+)(?-i:[A-Z])\w+)*)", re.I)
_STATE_SPELLINGS = {"chattisgarh": "chhattisgarh", "chhatisgarh": "chhattisgarh", "orissa": "odisha", "uttaranchal": "uttarakhand"}


def _state_of(place: str) -> str:
    p = place.strip().lower()
    return _CITY_STATE.get(_CITY_ALIAS.get(p, p)) or state_in(_STATE_SPELLINGS.get(p, p)) or ""


def work_place(text: str) -> set[str] | None:
    """The States a clause wants the work done in; None when it names none, or names a place that is not known here."""
    for m in _WORK_PLACE_RE.finditer(text):
        parts = [p for p in re.split(r"/|,|\bor\b", m.group("where"), flags=re.I) if p.strip()]
        found = {state_in(_STATE_SPELLINGS.get(p.strip().lower(), p.strip().lower())) for p in parts}
        if parts and all(found):
            return found
    return None


def known_place(name: str, client: str | None) -> str | None:
    """The State a work was done in, when its own name says so."""
    if s := state_in(name):
        return s
    m = re.search(r"\b(?:at|in|near)\s+((?-i:[A-Z])\w+)", name)
    return (_state_of(m.group(1)) if m else "") or None


# ── Age ──────────────────────────────────────────────────────────────

_AGE = r"(?:for\s+|since\s+|of\s+|from\s+)?(?:a\s+)?(?:the\s+)?(?:at\s*least\s+|atleast\s+|last\s+|past\s+|minimum\s+(?:period\s+)?(?:of\s+)?|(?:a\s+)?period\s+of\s+|not\s+less\s+than\s+|more\s+than\s+)*"
_YEARS = r"(?:consecutive\s+)?(?:financial\s+)?(?:years?|yrs?)\b"
_STANDING = r"(?:existence|business|operation|market|trade|industry|incorporat\w+|establish\w+|registered|standing|experience|field)"
_AGE_RES = (re.compile(rf"\b{_STANDING}\b[^.;]{{0,200}}?\b{_AGE}{_N}\s*{_YEARS}", re.I),
            re.compile(rf"\b{_N}\s*{_YEARS}['’]?\s*(?:of\s+|in\s+)?(?:[\w/&-]+\s+){{0,4}}?{_STANDING}\b", re.I))
# Existing as a company, and nothing about what it did in that time.
_ONLY_AGE_RE = re.compile(rf"\b(?:in\s+existence|in\s+operation|incorporated|established|registered)\b\s*(?:in\s+india\s+)?(?:as\s+(?:such|an?|the)\s+(?:\w+\s+){{0,2}})?{_AGE}{_N}\s*{_YEARS}|\b{_N}\s*{_YEARS}\s*(?:old|of\s+existence|in\s+existence)\b", re.I)


# The age of a person, a product or another firm is not the age of the bidder.
_NOT_THE_BIDDER_RE = re.compile(r"\b(?:offered|models?|products?|equipments?|machine\w*|brands?|makes?|oem|engineers?|managers?|personnel|staff|employees?|supervisors?|experts?|consultants?|team|operators?|technicians?|key|warrant\w*|guarantee\w*|liability|maintenance\s+period|promoters?|directors?)\b", re.I)


MAKER_WORDS_RE = re.compile(r"\b(?:shall|should|must|to)\s+be\s+(?:either\s+)?(?:an?\s+|the\s+)?(?:oem|original\s+equipment\s+manufacturer|manufacturer)\b[^.;]*?(?=\band\b|\bhaving\b)", re.I)


def without_maker_words(text: str) -> str:
    """"The firm should be an OEM / authorised distributor of an OEM and in business for 10 years": the years are the firm's."""
    return MAKER_WORDS_RE.sub(" ", text)


def years_asked(text: str) -> int | None:
    if _NOT_THE_BIDDER_RE.search(text):
        return None
    for rx in (*_AGE_RES, _ONLY_AGE_RE):
        for m in rx.finditer(text):
            # "works completed during the last 7 years" is a period to look in, not an age.
            if not _PERIOD_BEFORE_RE.search(m.group(0)):
                return number(next(g for g in m.groups() if g))
    return None


_PERIOD_BEFORE_RE = re.compile(r"\b(?:during|in|within|over)\s+(?:the\s+)?(?:last|past|preceding|previous|immediate)\b[^.;]{0,30}$", re.I)


def only_age(text: str) -> bool:
    return bool(_ONLY_AGE_RE.search(text)) and not re.search(r"\bexperience\b|\bbusiness\s+of\b|\bfield\s+of\b", text, re.I)
