"""
Which certificate or registration a text is about: ISO 9001 is not ISO 14001, Class II is not Class I,
a CPWD enlistment is not an MES one. Matching is by standard / type / class / authority, never by shared words.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Credential:
    kind: str
    code: str = ""              # ISO / IS number, CMMI level
    edition: str = ""           # 2015 in ISO 9001:2015
    klass: str = ""             # A, B, I, II ... as written
    authority: str = ""         # cpwd, pwd, mes ...
    state: str = ""
    trade: str = ""             # civil, electrical ... for a contractor registration that names one

    @property
    def label(self) -> str:
        if self.kind == "iso":
            return f"ISO {self.code}" + (f":{self.edition}" if self.edition else "")
        if self.kind == "bis":
            return f"BIS licence (IS {self.code})" if self.code else "BIS licence"
        if self.kind == "cmmi":
            return f"CMMI Level {self.code}" if self.code else "CMMI"
        base = LABEL.get(self.kind, self.kind.upper())
        who = self.authority.upper() if self.authority else ""
        parts = [p for p in (self.state.title(), who, f"Class {self.klass}" if self.klass else "", self.trade) if p]
        return f"{base} ({', '.join(parts)})" if parts else base


LABEL = {
    "contractor": "Contractor registration", "electrical": "Electrical contractor licence", "gst": "GST registration",
    "pan": "PAN", "tan": "TAN", "udyam": "Udyam registration", "epf": "EPF registration", "esic": "ESIC registration",
    "labour": "Labour licence", "bocw": "BOCW registration", "nabl": "NABL accreditation", "nabh": "NABH accreditation",
    "fssai": "FSSAI licence", "psara": "PSARA licence", "startup": "DPIIT startup recognition",
    "incorporation": "Company incorporation certificate", "nsic": "NSIC registration", "drug": "Drug licence",
    "explosive": "Explosives licence", "trade": "Trade licence", "shop": "Shops and establishments registration",
    "pollution": "Pollution board consent", "iec": "Import export code", "rdso": "RDSO approval", "gem": "GeM registration",
    "ptax": "Professional tax registration", "partnership": "Partnership deed", "ce": "CE marking",
    "dsc": "Digital signature certificate", "fire": "Fire licence",
}
# Registrations that do not lapse on a date: no expiry is needed to count them.
PERPETUAL = {"gst", "pan", "tan", "udyam", "epf", "esic", "startup", "incorporation", "iec", "partnership", "gem", "ptax"}

_SIMPLE: tuple[tuple[str, str], ...] = (
    ("gst", r"\bgst(?:in|n)?\b|goods\s+(?:and|&)\s+services?\s+tax|जीएसटी"),
    ("pan", r"\bpan\b(?!\s*-?\s*india)|permanent\s+account\s+number|पैन"),
    ("tan", r"\btan\b(?!\s*k)"),
    ("udyam", r"\budyam\b|\bmsme\b|\bmses?\b|उद्यम"),
    ("epf", r"\bepfo?\b|provident\s+fund|\bpf\b(?!\s*c)"),
    ("esic", r"\besic?\b|employees?['’]?\s+state\s+insurance"),
    ("labour", r"\blabou?r\s+(?:licen[cs]e|registration)|contract\s+labou?r|श्रम\s+(?:लाइसेंस|पंजीयन)"),
    ("bocw", r"\bbocw\b|building\s+(?:and|&)\s+other\s+construction\s+workers?"),
    ("nabl", r"\bnabl\b"), ("nabh", r"\bnabh\b"), ("fssai", r"\bfssai\b"), ("psara", r"\bpsara\b"),
    ("startup", r"\bdpiit\b|\bdipp\b|\bstart\s*-?\s*ups?\b"), ("nsic", r"\bnsic\b"),
    ("incorporation", r"\bincorporation\b|\bcin\b|registrar\s+of\s+companies"),
    ("drug", r"\bdrugs?\s+licen[cs]e"), ("explosive", r"\bexplosives?\s+licen[cs]e|\bpeso\b"),
    ("trade", r"\btrade\s+licen[cs]e"), ("shop", r"\bshops?\s+(?:and|&)\s+(?:commercial\s+)?establishments?|\bgumasta\b"),
    ("pollution", r"pollution\s+control|consent\s+to\s+(?:operate|establish)|\bcto\b|\bcte\b"),
    ("iec", r"\biec\s+(?:code|certificate|no)|import\s*-?\s*export\s+code"), ("rdso", r"\brdso\b"),
    ("gem", r"\bgem\s+(?:registration|seller|portal)"), ("ptax", r"\bprofession(?:al)?\s+tax"),
    ("partnership", r"\bpartnership\s+deed"), ("ce", r"\bce\s+(?:mark\w*|certif\w*)"),
    ("dsc", r"\bdigital\s+signature|\bdsc\b"), ("fire", r"\bfire\s+(?:licen[cs]e|safety\s+(?:certificate|licen[cs]e)|noc)"),
)
_SIMPLE_RX = [(k, re.compile(p, re.I)) for k, p in _SIMPLE]
_ISO_NUMS = {"9001", "14001", "45001", "18001", "27001", "22000", "50001", "13485", "20000", "17025", "37001", "22301",
             "15189", "17020", "21001", "41001", "39001", "3834", "27701"}
_ISO_RE = re.compile(r"\b(?:iso|ohsas)(?:\s*/\s*iec)?[\s:\-]*(\d{4,5})(?:\s*[:\-]\s*((?:19|20)\d\d))?", re.I)
_ISO_TAIL_RE = re.compile(r"\s*(?:,|/|&|and|or|as\s+well\s+as)\s*(?:iso\s*)?(\d{4,5})(?:\s*[:\-]\s*((?:19|20)\d\d))?", re.I)
_IS_RE = re.compile(r"\bIS[\s:\-]*(\d{3,5})\b")
_BIS_RE = re.compile(r"\bbis\b|\bisi\s+mark|bureau\s+of\s+indian\s+standards", re.I)
_CMMI_RE = re.compile(r"\bcmmi?\b[\s\-]*(?:dev|svc)?[\s\-]*(?:maturity\s+)?(?:level|l)?[\s\-]*([1-5]|iii|iv|v)?\b", re.I)
_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6}

_AUTHORITIES = (("cpwd", r"\bcpwd\b|central\s+public\s+works"), ("mes", r"\bmes\b|military\s+engineer"),
                ("nhai", r"\bnhai\b"), ("railway", r"\brailways?\b"), ("bro", r"\bbro\b|border\s+roads?"),
                ("psu", r"\bpsus?\b|public\s+sector"), ("cidco", r"\bcidco\b"), ("mjp", r"\bmjp\b|jeevan\s+pradhikaran"),
                ("phed", r"\bphed\b|\bphe\b|public\s+health\s+engineering"), ("wrd", r"\bwrd\b|water\s+resources"),
                ("pwd", r"(?<!central )\bpwd\b|(?<!central )public\s+works\s+dep\w*|लोक\s+निर्माण"),
                ("municipal", r"\bmunicipal\w*|\bnagar\s+(?:nigam|palika|parishad)|\bmcd\b|\bbmc\b|\bpmc\b"),
                ("discom", r"\bdiscom\b|vidyut|electricity\s+board"))
_AUTH_RX = [(k, re.compile(p, re.I)) for k, p in _AUTHORITIES]
_CONTRACTOR_RE = re.compile(
    r"\b(?:enlist(?:ed|ment)|empanel\w*|contractors?['’]?\s+(?:registration|licen[cs]e|enlistment|class)|"
    r"registered\s+(?:\w+\s+){0,3}?contractors?|regist(?:ered|ration)\s+(?:\w+\s+){0,4}?(?:with|in|by|of|as)\s+[^.;]{0,60}?"
    r"(?:cpwd|pwd|mes|nhai|railways?|public\s+works|phed|wrd|municipal|nagar|cidco|contractor|irrigation|jal\s+nigam|"
    r"government\s+department|govt\.?\s+dep)|"
    r"\b(?:cpwd|pwd|mes|phed|wrd|railway)\s+(?:\w+\s+){0,3}?(?:registration|registered|enlistment|class|licen[cs]e))|पंजीकृत\s+ठेकेदार", re.I)
_ELEC_RE = re.compile(r"\belectrical\s+(?:contractor['’]?s?\s+)?(?:\w+\s+)?(?:licen[cs]e|contractor)|विद्युत\s+(?:ठेकेदार|लाइसेंस)", re.I)
_CLASS_RE = re.compile(r"\b(?:class|category|grade)\s*[-–:'\"“(]*\s*(super|special|aa|[a-e]|[ivx]{1,4}|[1-6])\b(?!\w)|"
                       r"\b([a-e]|[ivx]{1,4}|[1-6](?:st|nd|rd|th)?|super|special)\s*[-'\"”]?\s*class\b", re.I)

STATES = ("andhra pradesh", "arunachal pradesh", "assam", "bihar", "chhattisgarh", "goa", "gujarat", "haryana",
          "himachal pradesh", "jharkhand", "karnataka", "kerala", "madhya pradesh", "maharashtra", "manipur", "meghalaya",
          "mizoram", "nagaland", "odisha", "punjab", "rajasthan", "sikkim", "tamil nadu", "telangana", "tripura",
          "uttar pradesh", "uttarakhand", "west bengal", "delhi", "jammu and kashmir", "ladakh", "puducherry", "chandigarh")
GST_STATE = {"01": "jammu and kashmir", "02": "himachal pradesh", "03": "punjab", "04": "chandigarh", "05": "uttarakhand",
             "06": "haryana", "07": "delhi", "08": "rajasthan", "09": "uttar pradesh", "10": "bihar", "11": "sikkim",
             "12": "arunachal pradesh", "13": "nagaland", "14": "manipur", "15": "mizoram", "16": "tripura",
             "17": "meghalaya", "18": "assam", "19": "west bengal", "20": "jharkhand", "21": "odisha", "22": "chhattisgarh",
             "23": "madhya pradesh", "24": "gujarat", "27": "maharashtra", "29": "karnataka", "30": "goa", "32": "kerala",
             "33": "tamil nadu", "34": "puducherry", "36": "telangana", "37": "andhra pradesh", "38": "ladakh"}


_TRADES = (("civil", r"\bb\s*&\s*r\b|building(?:s)?\s*(?:&|and)\s*roads?|\bcivil\b"), ("electrical", r"\belectrical\b|\be\s*&\s*m\b"),
           ("horticulture", r"\bhorticultur\w+"), ("mechanical", r"\bmechanical\b"), ("furniture", r"\bfurniture\b"))


def trade_in(text: str) -> str:
    named = [k for k, p in _TRADES if re.search(p, text, re.I)]
    return named[0] if len(named) == 1 else ""


def state_in(text: str) -> str:
    t = text.lower()
    return next((s for s in STATES if re.search(rf"\b{s}\b", t)), "")


def class_in(text: str) -> str:
    m = _CLASS_RE.search(text)
    raw = (m.group(1) or m.group(2)) if m else ""
    return re.sub(r"(?:st|nd|rd|th)$", "", raw, flags=re.I).upper() if raw else ""


def class_rank(klass: str) -> tuple[str, int] | None:
    """(system, rank): lower rank = higher class. Letters and numbers are different systems and never compared."""
    k = klass.lower()
    if not k:
        return None
    if k in ("super", "special"):
        return "top", 0
    if k in _ROMAN:
        return "number", _ROMAN[k]
    if k.isdigit():
        return "number", int(k)
    return ("letter", 0) if k == "aa" else ("letter", ord(k[0]) - ord("a") + 1)


def parse(text: str | None) -> list[list[Credential]]:
    """
    Credentials a text names, as groups: every group is needed, any member of a group will do
    ("ISO 9001 and ISO 14001" -> two groups; "CPWD or MES registration" -> one group of two).
    """
    t = re.sub(r"\s+", " ", text or "")
    hits: list[tuple[int, int, Credential]] = []
    pos = -1
    for m in _ISO_RE.finditer(t):
        if m.start() < pos:      # already read as part of a list ("ISO 9001 or ISO 14001")
            continue
        hits.append((m.start(), m.end(), Credential("iso", m.group(1), m.group(2) or "")))
        pos = m.end()
        while (n := _ISO_TAIL_RE.match(t, pos)) and n.group(1) in _ISO_NUMS:
            hits.append((n.start(1), n.end(), Credential("iso", n.group(1), n.group(2) or "")))
            pos = n.end()
    is_nums = list(_IS_RE.finditer(t))
    if m := _BIS_RE.search(t):
        if is_nums:
            hits += [(n.start(), n.end(), Credential("bis", n.group(1))) for n in is_nums]
        else:
            hits.append((m.start(), m.end(), Credential("bis")))
    elif re.search(r"licen[cs]e|certif|mark", t, re.I):
        hits += [(n.start(), n.end(), Credential("bis", n.group(1))) for n in is_nums]
    if m := _CMMI_RE.search(t):
        lvl = (m.group(1) or "").lower()
        hits.append((m.start(), m.end(), Credential("cmmi", str(_ROMAN.get(lvl, lvl)))))
    elec = _ELEC_RE.search(t)
    if elec:
        hits.append((elec.start(), elec.end(), Credential("electrical", klass=class_in(t), state=state_in(t))))
    con = _CONTRACTOR_RE.search(t)
    # "Class A electrical contractor licence" is the licence, unless a works department is named too.
    if con and elec and not any(rx.search(t) for _, rx in _AUTH_RX):
        con = None
    if con and not (elec and elec.start() <= con.start() <= elec.end()):
        auths = [(k, rx.search(t)) for k, rx in _AUTH_RX]
        named = [(k, a.start(), a.end()) for k, a in auths if a]
        klass, state, trade = class_in(t), state_in(t), trade_in(t)
        if named:
            hits += [(s, e, Credential("contractor", klass=klass, authority=k,
                                       state=state if k not in ("cpwd", "mes", "railway") else "", trade=trade)) for k, s, e in named]
        else:
            hits.append((con.start(), con.end(), Credential("contractor", klass=klass, state=state, trade=trade)))
    for kind, rx in _SIMPLE_RX:
        if m := rx.search(t):
            hits.append((m.start(), m.end(), Credential(kind, state=state_in(t) if kind == "gst" else "")))
    hits.sort(key=lambda h: h[0])

    groups: list[list[Credential]] = []
    prev_end = None
    contractors = [c for *_, c in hits if c.kind == "contractor"]
    for start, end, cred in hits:
        if cred.kind == "contractor" and cred is not contractors[0]:
            # "registered with CPWD / MES / any State PWD": one registration with any of them is enough.
            next(g for g in groups if g[0].kind == "contractor").append(cred)
            continue
        between = t[prev_end:start] if prev_end is not None else ""
        if groups and groups[-1][0].kind == cred.kind and re.fullmatch(
                r"[^.;]{0,12}?(?:\bor\b|/)[^.;]{0,12}?", between, re.I):
            groups[-1].append(cred)
        elif [cred] not in groups:
            groups.append([cred])
        prev_end = end
    return groups


def flat(text: str | None) -> list[Credential]:
    return [c for g in parse(text) for c in g]


@dataclass
class HeldCredential:
    cred: Credential
    name: str
    valid_until: date | None = None
    fact_id: str = ""


@dataclass
class Match:
    result: str                    # held | expired | lower_class | unsure | absent
    held: HeldCredential | None = None
    why: str = ""


_ORDER = {"held": 0, "unsure": 1, "expired": 2, "lower_class": 3, "absent": 4}


def _match_one(need: Credential, h: HeldCredential, on: date | None) -> Match:
    c = h.cred
    if c.kind != need.kind:
        return Match("absent")
    if need.kind in ("iso", "bis") and need.code:
        if not c.code:
            return Match("unsure", h, f"“{h.name}” does not show which standard it covers")
        if c.code != need.code:
            return Match("absent")
        if need.edition and c.edition and c.edition < need.edition:
            return Match("unsure", h, f"“{h.name}” is the {c.edition} edition; the tender asks for {need.edition}")
    if need.kind == "cmmi" and need.code:
        if not c.code:
            return Match("unsure", h, f"“{h.name}” does not show the CMMI level")
        if int(c.code) < int(need.code):
            return Match("lower_class", h, f"yours is Level {c.code}; the tender asks for Level {need.code}")
    if need.kind in ("contractor", "electrical"):
        if need.authority and c.authority != need.authority:
            mine = c.authority.upper() if c.authority else "an authority we could not read"
            return Match("unsure", h, f"yours is with {mine}; the tender names {need.authority.upper()}")
        if need.state and c.state != need.state:
            return Match("unsure", h, f"the tender asks for {need.state.title()}; yours shows "
                                      f"{c.state.title() if c.state else 'no state'}")
        if need.trade and c.trade != need.trade:
            return Match("unsure", h, f"the tender asks for {need.trade} registration; yours shows {c.trade or 'no trade'}")
        if need.klass:
            want, got = class_rank(need.klass), class_rank(c.klass)
            if got is None:
                return Match("unsure", h, f"“{h.name}” does not show the class; the tender asks for Class {need.klass}")
            if got[0] != want[0] and got[0] != "top":
                return Match("unsure", h, f"yours is Class {c.klass}; the tender asks for Class {need.klass}")
            if got[1] > want[1]:
                return Match("lower_class", h, f"yours is Class {c.klass}; the tender asks for Class {need.klass}")
    if need.kind == "gst" and need.state and c.state != need.state:
        return Match("unsure", h, f"the tender mentions {need.state.title()}; your GSTIN is for "
                                  f"{c.state.title() if c.state else 'another state'}")
    if need.kind in PERPETUAL:
        return Match("held", h)
    if h.valid_until is None:
        return Match("unsure", h, f"the validity date of “{h.name}” is not in your papers")
    if on is None:
        return Match("unsure", h, "the closing date was not found, so validity cannot be checked")
    if h.valid_until < on:       # valid through the whole of its last day
        return Match("expired", h, f"“{h.name}” is valid till {h.valid_until:%d %b %Y}; it must be valid on {on:%d %b %Y}")
    return Match("held", h)


def match(group: list[Credential], held: list[HeldCredential], on: date | None) -> Match:
    """Best match for a group of alternatives, checked for validity on `on` (the tender's reference date)."""
    results = [_match_one(need, h, on) for need in group for h in held]
    return min(results, key=lambda m: _ORDER[m.result], default=Match("absent"))
