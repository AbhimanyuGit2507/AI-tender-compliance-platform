"""
What a clause asks about the company itself: how old it is, where its office is, how many works it has in hand, and
whether it makes what it sells. Each is compared with a fact in Company › Details; a missing fact is named.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.services.clause_text import WORD_NUM
from app.services.credentials import STATES, state_in
from app.services.money_parse import bounded

_N = rf"(\d{{1,2}}|{'|'.join(k for k in WORD_NUM if k.isascii())})\s*(?:\(\s*\w+\s*\)\s*)?\+?"


@dataclass(frozen=True)
class Answer:
    status: str             # COMPLIANT | NON_COMPLIANT | NEEDS_REVIEW
    need: str
    why: str
    fix: str = ""
    have: str | None = None
    proof: str = ""
    read: str = ""          # words of the clause this answer already covers


def number(raw: str) -> int:
    return int(raw) if raw.isdigit() else WORD_NUM[raw.lower()]


# ── Works in hand ────────────────────────────────────────────────────

_IN_HAND = r"(?:on|in)\s+(?:their\s+|his\s+|its\s+)?hand|in\s+progress|ongoing|under\s+execution"
_TOO_MANY_RE = re.compile(rf"\b{_N}\s+(?:or\s+more\s+)?(?:ongoing\s+)?(?:works?|contracts?|projects?)\s+(?:or\s+more\s+)?(?:{_IN_HAND})\b", re.I)
_MORE_THAN_RE = re.compile(rf"\bmore\s+than\s+{_N}\s+(?:ongoing\s+)?(?:works?|contracts?|projects?)(?:\s+(?:{_IN_HAND}))?", re.I)
_BARS_RE = re.compile(r"\bnot\s+(?:be\s+)?(?:eligible|allowed|permitted|considered|entitled|have|participate|bid|apply|tender)\b|\bineligible\b|\bdisqualif\w+|\bdebarred\b|\bmaximum\b", re.I)


# "delayed works", "works in this division": only some of the running works are counted, and the papers do not say which.
_SOME_WORKS_RE = re.compile(r"\b(?:delay\w*|behind\s+schedule|slow\w*|incomplete|similar|(?:in|under|with|of)\s+(?:this|that|the\s+same|our|the)\s+(?:\w+\s+)?(?:division|department|circle|office|authority|zone|corporation|district|board|employer|client)|of\s+value|costing|valued|worth|beyond|expired|extended)\b", re.I)


def works_in_hand(text: str, company: Any) -> Answer | None:
    more = _MORE_THAN_RE.search(text) if re.search(_IN_HAND, text, re.I) else None
    m = more or (_TOO_MANY_RE.search(text) if re.search(r"\bor\s+more\b", text, re.I) else None)
    if not m or not _BARS_RE.search(text) or re.search(r"[₹%]|\brs\b|\bcrore|\blakh", text, re.I):
        return None
    top = number(m.group(1)) + (1 if more else 0)       # the count that shuts a bidder out
    running = [w for w in company.works if w.status == "ongoing"]
    need = f"Fewer than {top} works in hand"
    if len(running) >= top and not _SOME_WORKS_RE.search(text):
        return Answer("NON_COMPLIANT", need, f"The tender shuts out a contractor with {top} or more works in hand. You have {len(running)} listed.",
                      "If one of them is finished, enter its completion date in Company › Completed works.", f"{len(running)} works in hand")
    return Answer("NEEDS_REVIEW", need, f"The tender shuts out a contractor with {top} or more works in hand. Your papers list {len(running)}.",
                  "Confirm that you have no other running work.", f"{len(running)} works in hand")


# ── Maker of the goods ───────────────────────────────────────────────

_MAKER_RE = re.compile(r"\bonly\s+(?:original\s+|bona\s*fide\s+)?manufacturers?\b(?!['’]s?\s+auth)|\b(?:bidder|tenderer|vendor|firm|company|supplier|seller)s?\s+(?:must|shall|should)\s+(?:itself\s+|himself\s+|themselves\s+)?be\s+(?:an?\s+|the\s+)?(?:original\s+|actual\s+)?manufacturers?\b|"
                       r"\b(?:traders?|dealers?|resellers?)\b[^.;]{0,40}\b(?:not\s+(?:be\s+)?(?:eligible|allowed|considered|accepted|permitted))|\bonly\s+from\s+(?:the\s+)?(?:original\s+)?manufacturers?\b", re.I)
# "Traders are not eligible for purchase preference": a benefit is refused, not the bid.
_BENEFIT_RE = re.compile(r"\b(?:preference|exempt\w*|benefits?|relax\w*|concession\w*|emd|earnest|bid\s+security|tender\s+fee|waive\w*)\b", re.I)
_OR_BESIDE_RE = re.compile(r"\bor\s+(?:\w+\s+){0,2}?manufacturers?\b|\bmanufacturers?\b[^.;]{0,30}?(?:\bor\b|/)", re.I)
_OR_SELLER_RE = re.compile(r"\bmanufacturers?\b[^.;]{0,60}?(?:\bor\b|/)[^.;]{0,40}?\b(?:dealers?|distributors?|suppliers?|traders?|agents?|resellers?|stockists?)", re.I)


def maker(text: str, company: Any) -> Answer | None:
    if not any(_MAKER_RE.search(s) and not _BENEFIT_RE.search(s) for s in re.split(r"(?<=[.;])\s", text)) or _OR_SELLER_RE.search(text):
        return None
    does, need = company.msme_activity, "Manufacturer of the goods"
    if does in ("trading", "services") and not _OR_BESIDE_RE.search(text):
        return Answer("NON_COMPLIANT", need, f"The tender takes bids from manufacturers only. Your Udyam registration is for {does}.",
                      "If you also make these goods, add that activity to your Udyam registration and upload it again.", f"Udyam activity: {does}")
    if does == "manufacturing":
        return Answer("NEEDS_REVIEW", need, "The tender takes bids from manufacturers only. Your Udyam registration is for manufacturing.", "Confirm that you make the goods this tender asks for.", "Udyam activity: manufacturing")
    if does:
        return Answer("NEEDS_REVIEW", need, f"The tender speaks of manufacturers. Your Udyam registration is for {does}.", "Read the clause to see who else may bid.", f"Udyam activity: {does}")
    return Answer("NEEDS_REVIEW", need, "The tender takes bids from manufacturers only. Your papers do not show whether you make these goods.", "Add your Udyam certificate, which shows your activity, in Company › Documents.")


# "in Delhi and NCR", "in Maharashtra or adjoining States": the place just read is not the only one.
_MORE_PLACES_RE = re.compile(r"^\s*(?:/|&|\(|(?:or|and)\b|,\s*(?!(?:during|in\s+the|within|with|for|of|costing|having|each|which|shall|should)\b)\w)", re.I)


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


def _place(raw: str) -> str:
    p = re.sub(r"^(?:the\s+)?(?:(?:state|city|district)\s+of\s+)?|\s+state$", "", re.sub(r"\s+", " ", raw).strip(" .").lower())
    return _CITY_ALIAS.get(p, p)


def _places(text: str) -> list[str]:
    """The parts of the company's own address."""
    out = [p for raw in re.split(r"/|,|\bor\b|&", text, flags=re.I) if (p := _place(raw))]
    return list(_NCR) if any(p in ("ncr", "delhi ncr") for p in out) else out


@dataclass(frozen=True)
class Asked:
    """The places a clause names. "Nagpur, Maharashtra" is one place; its State only says where Nagpur is."""
    places: tuple[tuple[str, str], ...]     # (place, the State written after it)
    how: str                                # "any" one will do | "all" are wanted | "?" the wording does not say


_AND_LIST_RE = re.compile(r"&(?!\s*K\b)|\band\b(?!\s+(?:Kashmir|Nicobar|Diu|Nagar))", re.I)
_SEPARATOR_RE = re.compile(rf"(/|,|\bor\b|{_AND_LIST_RE.pattern})", re.I)


def _is_state(p: str) -> bool:
    return p in STATES and p != "delhi"


def asked_places(text: str) -> Asked:
    bits = _SEPARATOR_RE.split(text)
    out, seps, last = [], [], ""
    for i in range(0, len(bits), 2):
        sep = bits[i - 1].strip().lower() if i else ""
        p = _place(bits[i])
        if not p:
            last = last or sep      # ", or": the word says more than the comma
            continue
        sep, last = (sep if sep != "," else last or sep), ""
        # "Nagpur Maharashtra"
        tail = next((s for s in STATES if _is_state(s) and p.endswith(" " + s)), "")
        town, state = (_place(p[:-len(tail)]), tail) if tail else (p, "")
        if out and sep == "," and _is_state(p) and not _is_state(out[-1][0]) and not out[-1][1] and _CITY_STATE.get(out[-1][0], p) == p:
            out[-1] = (out[-1][0], p)
            continue
        if out:
            seps.append(sep)
        out.append((town, state))
    joined = [x for x in seps if x != ","]
    how = "any" if not seps or joined and all(x in ("or", "/") for x in joined) else "all" if joined and all(x in ("and", "&") for x in joined) else "?"
    if any(p in ("ncr", "delhi ncr") for p, _ in out) and how == "any":
        out = [*((p, "") for p in _NCR), *(x for x in out if x[0] not in ("ncr", "delhi ncr"))]
    return Asked(tuple(out), how)


# The clause asks the bidder to have the office; "bills shall be sent to the head office" does not.
_HAS_OFFICE_RE = re.compile(r"\b(?:have|having|has|possess\w*|maintain\w*|with)\b[^.;]{0,60}?\b(?:offices?|cent(?:re|er)s?|establishments?)\b|\b(?:offices?|cent(?:re|er)s?|establishments?)\b[^.;]{0,60}?\b(?:shall|should|must)\s+be\b", re.I)


def office(text: str, company: Any) -> Answer | None:
    if not any(_HAS_OFFICE_RE.search(s) for s in text.split(";")[1:] or [text]):
        return None
    m = _OFFICE_RE.search(text) or _LIMITS_RE.search(text)
    if not m:
        return None
    asked, kind = bounded(r"\s+state$", re.I).sub("", m.group("where").strip(" ,/")), (m.groupdict().get("kind") or "").lower()
    if re.search(r"\bbranch\b|\bor\b[^.;]{0,30}\boffice", text, re.I) or re.search(r"/|,|\bor\b", kind):
        kind = ""           # another office will do as well, and only the bidder knows of those
    need = f"{(kind + ' office').strip().capitalize()} in {asked}"
    if not company.location:
        return Answer("NEEDS_REVIEW", need, "Your office address is not in your papers.", "Add your address in Company › Details, then check again.")
    mine, asks = _places(company.location), asked_places(asked)
    wanted = [p for p, _ in asks.places]
    # "in Mumbai / Thane Municipal Corporation / Vasai": more places, any one of which will do.
    more = bounded(r"(?:\s*(?:(?:/\s*)+|\bor\b)\s*(?-i:[A-Z])\w*(?:\s+(?-i:[A-Z])\w*)*\s*)+(?=[.;]|$)", re.I).match(text[m.end("where"):])
    here = [w == "india" or any(w == p or w == _CITY_STATE.get(p) for p in mine) for w in wanted]
    # One address answers a list only when any place on it will do; of "Mumbai and Pune" it is one of two.
    if wanted and (all(here) or any(here) and asks.how == "any"):
        return Answer("COMPLIANT", need, f"Your address in Company › Details is {company.location}.", have=company.location, proof=f"Address: {company.location}", read=more.group(0) if more else "")
    written = dict(asks.places)
    home = lambda p: written.get(p) or _CITY_STATE.get(p) or state_in(p)  # noqa: E731
    my_state = next((s for p in mine if (s := home(p))), "")
    # Only places we know can be told apart: another State, or another city of the same State when both cities are known.
    my_city = next((p for p in mine if p in _CITY_STATE), None)
    elsewhere = bool(my_state) and not _MORE_PLACES_RE.search(text[m.end("where"):]) and all(home(w) and (home(w) != my_state or w in _CITY_STATE and my_city) for w in (_CITY_ALIAS.get(w, w) for w in wanted) if w != "ncr")
    if kind in ("registered", "head", "corporate", "principal") and elsewhere:
        return Answer("NON_COMPLIANT", need, f"The tender wants a {kind} office in {asked}. Your address is {company.location}.", "If your registered office is in that place, correct the address in Company › Details.", company.location)
    return Answer("NEEDS_REVIEW", need, f"Your address is {company.location}. Your papers do not show another office in {asked}.", f"Confirm if you have an office in {asked}.", company.location)


# ── Where a past work was done ───────────────────────────────────────

_STATE_SPELLINGS = {"chattisgarh": "chhattisgarh", "chhatisgarh": "chhattisgarh", "orissa": "odisha", "uttaranchal": "uttarakhand"}
_STATE_LETTERS = {"up": "uttar pradesh", "mp": "madhya pradesh", "hp": "himachal pradesh", "ap": "andhra pradesh", "tn": "tamil nadu", "wb": "west bengal", "uk": "uttarakhand", "j&k": "jammu and kashmir", "jk": "jammu and kashmir"}
# A region that covers parts of several States: a work in one of them may or may not lie inside it.
_REGIONS = {"ncr": {"delhi", "haryana", "uttar pradesh", "rajasthan"}, "national capital region": {"delhi", "haryana", "uttar pradesh", "rajasthan"}}

_WORK_PLACE_RE = re.compile(r"\b(?:executed|completed|done|carried\s+out|performed)\s+(?:with)?in\s+(?:the\s+)?(?:states?\s+of\s+)?(?P<where>(?-i:[A-Z])[\w.&]+(?:(?:\s*/\s*|\s*,\s*|\s*&\s*|\s+(?:or|and)\s+|\s+)(?-i:[A-Z])[\w.&]*)*)", re.I)


@dataclass(frozen=True)
class Place:
    states: frozenset[str]      # a work in one of these counts
    near: frozenset[str]        # a work in one of these may lie inside the region the clause names
    whole: bool                 # every place the clause names was understood

    def takes(self, there: str | None) -> bool | None:
        """True inside, False outside, None when it cannot be told."""
        if there in self.states:
            return True
        return False if there and self.whole and there not in self.near else None


def _state_of(place: str) -> str:
    p = place.strip().lower()
    return _CITY_STATE.get(_CITY_ALIAS.get(p, p)) or state_in(_STATE_SPELLINGS.get(p, p)) or ""


def work_place(text: str) -> Place | None:
    """Where a clause wants the work done; None when it names no place that is known here."""
    for m in _WORK_PLACE_RE.finditer(text):
        states, near, whole = set(), set(), not _MORE_PLACES_RE.search(text[m.end():])
        # "Nagpur, Maharashtra": a work elsewhere in that State may not count. "Maharashtra and Goa" may want a work in each.
        within = {state for town, state in asked_places(m.group("where")).places if state}
        every = bool(_AND_LIST_RE.search(m.group("where")))
        for p in (p.strip(" .").lower() for p in re.split(r"/|,|&(?!\s*K\b)|\bor\b|\band\b(?!\s+Kashmir)", m.group("where"), flags=re.I) if p.strip(" .")):
            region = next((r for r in _REGIONS if re.search(rf"\b{r}\b", p)), None)
            named = [w for w in STATES if re.search(rf"\b{w}\b", _STATE_SPELLINGS.get(p, p))] or [x for x in (_STATE_LETTERS.get(p.replace(".", "").replace(" ", "")),) if x]
            states.update(named)
            near.update(_REGIONS.get(region, ()))
            whole = whole and bool(region or len(named) == 1)
        if within or every:
            near, states = near | states, set()
            whole = whole or bool(within) and near == within and len(asked_places(m.group("where")).places) == len(within)
        if states or near:
            return Place(frozenset(states), frozenset(near), whole)
    return None


def known_place(name: str, client: str | None) -> str | None:
    """The State a work was done in, when its own name says so and nothing in it or in the client's name points to another."""
    found = {w for w in STATES if re.search(rf"\b{w}\b", name, re.I)}
    found |= {s for m in re.finditer(r"\b(?:at|in|near|of)\s+((?-i:[A-Z])\w+(?:\s+(?-i:[A-Z])\w+)?)", name) if (s := _state_of(m.group(1)) or _state_of(m.group(1).split()[0]))}
    if len(found) != 1:
        return None
    elsewhere = {w for w in STATES if re.search(rf"\b{w}\b", client or "", re.I)} - found
    return None if elsewhere else next(iter(found))


# ── Age ──────────────────────────────────────────────────────────────

_AGE = r"(?:for\s+|since\s+|of\s+|from\s+)?(?:a\s+)?(?:the\s+)?(?:a\s+(?=min)|(?:the\s+)?(?:last|past|preceding|previous)\s+(?!\w+\s+(?:works?|contracts?))|at\s*least\s+(?:for\s+)?|atleast\s+|last\s+|past\s+|minimum\s+(?:period\s+)?(?:of\s+)?|(?:a\s+)?period\s+of\s+|not\s+less\s+than\s+|more\s+than\s+)*"
_YEARS = r"(?:consecutive\s+)?(?:financial\s+)?(?:years?|yrs?)\b"
_STANDING = r"(?:existence|business|operation|market|trade|industry|incorporat\w+|establish\w+|registered|standing|experience|field)"
_AGE_RES = (re.compile(rf"\b{_STANDING}\b[^.;]{{0,200}}?\b{_AGE}{_N}\s*{_YEARS}", re.I),
            re.compile(rf"\b{_N}\s*{_YEARS}['’]?\s*(?:of\s+|in\s+)?(?:[\w/&-]+\s+){{0,4}}?{_STANDING}\b", re.I))
# Existing as a company, and nothing about what it did in that time.
_ONLY_AGE_RE = re.compile(rf"\b(?:in\s+existence|in\s+operation|incorporated|established|registered)\b\s*(?:in\s+india\s+)?(?:as\s+(?:such|an?|the)\s+(?:\w+\s+){{0,2}})?{_AGE}{_N}\s*{_YEARS}|\b{_N}\s*{_YEARS}\s*(?:old|of\s+existence|in\s+existence)\b", re.I)


# The age of a person, a product or another firm is not the age of the bidder.
_THING_RE = re.compile(r"\b(?:offered|models?|products?|equipments?|machine\w*|brands?|makes?)\b", re.I)
_NOT_THE_BIDDER_RE = re.compile(r"\b(?:oem|engineers?|managers?|personnel|staff|employees?|supervisors?|experts?|consultants?|team|operators?|technicians?|key|warrant\w*|guarantee\w*|liability|maintenance\s+period|promoters?|directors?)\b", re.I)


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
            # "3 years of experience in supplying equipment" is the bidder's; "the equipment must have been in the market for 3 years" is not.
            if not _PERIOD_BEFORE_RE.search(m.group(0)) and not _THING_RE.search(text[:m.end()]):
                return number(next(g for g in m.groups() if g))
    return None


_PERIOD_BEFORE_RE = re.compile(r"\b(?:during|in|out\s+of|within|over)\s+(?:the\s+)?(?:last|past|preceding|previous|immediate)\b[^.;]{0,30}$", re.I)


def only_age(text: str) -> bool:
    return bool(_ONLY_AGE_RE.search(text)) and not re.search(r"\bexperience\b|\bbusiness\s+of\b|\bfield\s+of\b", text, re.I)
