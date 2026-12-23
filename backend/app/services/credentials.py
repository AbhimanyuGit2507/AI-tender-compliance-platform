"""
Which certificate or registration a text is about: ISO 9001 is not ISO 14001, Class II is not Class I,
a CPWD enlistment is not an MES one. Matching is by standard / type / class / authority, never by shared words.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.services.money_parse import bounded


@dataclass(frozen=True)
class Credential:
    kind: str
    code: str = ""              # ISO / IS number, CMMI level
    edition: str = ""           # 2015 in ISO 9001:2015
    klass: str = ""             # A, B, I, II ... as written
    authority: str = ""         # cpwd, pwd, mes ...
    state: str = ""
    trade: str = ""             # civil, electrical ... for a contractor registration that names one
    or_above: bool = False      # the clause accepts a higher class in words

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
    "ptax": "Professional tax registration", "partnership": "Partnership deed", "ce": "CE marking", "gmp": "GMP certificate",
    "dsc": "Digital signature certificate", "fire": "Fire licence",
}
# Registrations that do not lapse on a date: no expiry is needed to count them.
PERPETUAL = {"gst", "pan", "tan", "udyam", "epf", "esic", "startup", "incorporation", "iec", "partnership", "gem", "ptax"}

_SIMPLE: tuple[tuple[str, str], ...] = (
    ("gst", r"\bgst(?:in|n)?\b|goods\s+(?:and|&)\s+services?\s+tax|जीएसटी|(?:माल|वस्तु)\s+(?:एवं|और|तथा|व)\s+सेवा\s*कर"),
    ("pan", r"\bpan\b(?!\s*-?\s*india)|permanent\s+account\s+number|\bregistered\s+with\s+(?:the\s+)?income\s*-?\s*tax\s+department|पैन|स्थायी\s+(?:खाता|लेखा)\s+(?:संख्या|क्रमांक|नंबर)"),
    ("tan", r"\btan\b(?!\s*k)"),
    ("udyam", r"\budyam\b|\bmsme\b|\bmses?\b|उद्यम"),
    ("epf", r"\bepfo?\b|(?:employees?['’]?s?\s+)?provident\s+fund(?:\s+organi[sz]ation)?|\bpf\b(?!\s*c)"),
    ("esic", r"\besic?\b|employees?['’]?\s+state\s+insurance(?:\s+corporation)?"),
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
    ("partnership", r"\bpartnership\s+deed"), ("ce", r"\bce\s+(?:mark\w*|certif\w*)"), ("gmp", r"\bgmp\b|good\s+manufacturing\s+practices?"),
    ("dsc", r"\bdigital\s+signature|\bdsc\b"), ("fire", r"\bfire\s+(?:licen[cs]e|safety\s+(?:certificate|licen[cs]e)|noc)"),
)
_QUALITY = {"gmp", "ce", "bis"}
_SIMPLE_RX = [(k, re.compile(p, re.I)) for k, p in _SIMPLE]
_ISO_NUMS = {"9001", "14001", "45001", "18001", "27001", "22000", "50001", "13485", "20000", "17025", "37001", "22301",
             "15189", "17020", "21001", "41001", "39001", "3834", "27701"}
_ISO_RE = re.compile(r"\b(?:iec\s*/\s*)?(?:iso|ohsas)(?:\s*/\s*iec)?[\s:\-]*(\d{4,5})(?:\s*[:\-]\s*((?:19|20)\d\d))?", re.I)
_ISO_TAIL_RE = bounded(r"\s*(?:,|/|&|and|or|as\s+well\s+as)\s*(?:iso\s*)?(\d{4,5})(?:\s*[:\-]\s*((?:19|20)\d\d))?", re.I)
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
_KLASS = r"(?:super|special|(?:[ivx]{1,4}|\d{1,2})(?:\s*[-–/]?\s*[a-e])?|[a-e]\s*[-–/]?\s*\d|(?:aaa|aa|ss|[a-es])\+?)"
_CLASS_RE = bounded(rf"\b(?:class|category|grade)\s*[-–:.]*\s*[(\[]?\s*['\"‘’“”]*\s*({_KLASS})(?![\w+])['\"‘’“”]*[)\]]?|"
                       rf"(?<![\w'’])['\"‘’“”]*({_KLASS}|[1-6](?:st|nd|rd|th))['\"‘’“”]*\s*[-–]?\s*(?:class|grade|category)\b", re.I)
_WORD_CLASS_RE = re.compile(r"\b(first|second|third|fourth|fifth)\s*[-–]?\s*class\b", re.I)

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


_STATE_SHORT = {"UP": "uttar pradesh", "MP": "madhya pradesh", "HP": "himachal pradesh", "AP": "andhra pradesh", "TN": "tamil nadu", "WB": "west bengal"}
_STATE_SHORT_RE = re.compile(r"\b(UP|MP|HP|AP|TN|WB)(?=\s+(?:PWD|PHED|WRD|Public\s+Works|Jal)\b)")


def state_in(text: str) -> str:
    t = text.lower()
    short = _STATE_SHORT_RE.search(text)
    return next((s for s in STATES if re.search(rf"\b{s}\b", t)), _STATE_SHORT[short.group(1)] if short else "")


def _class_match(text: str) -> re.Match | None:
    """"Class I" before "a class": in "be a Class I contractor" the "a" is only an article."""
    found = list(_CLASS_RE.finditer(text))
    return next((m for m in found if m.group(1)), found[0] if found else None)


def classes_in(text: str) -> list[str]:
    """Every class of a list any one of which will do: "'A' class or 'Special' class", "Class I or Class II"."""
    found = [m for m in _CLASS_RE.finditer(text) if m.group(1) or not re.match(r"a\s+(?:class|category|grade)", m.group(0))]
    joined = all(re.fullmatch(r"[\s,'\"‘’“”]*(?:or|/|,)[\s,'\"‘’“”]*(?:in\s+|a\s+)?", text[x.end():y.start()], re.I) for x, y in zip(found, found[1:]))
    return list(dict.fromkeys(class_in(m.group(0)) for m in found)) if len(found) > 1 and joined else [class_in(text)]


def class_in(text: str) -> str:
    m = _class_match(text)
    raw = (m.group(1) or m.group(2)) if m else ""
    if not raw and (w := _WORD_CLASS_RE.search(text)):
        return str(("first", "second", "third", "fourth", "fifth").index(w.group(1).lower()) + 1)
    raw = re.sub(r"(?<=\d)(?:st|nd|rd|th)$", "", raw, flags=re.I)
    return re.sub(r"[\s–/-]+", "-", raw.strip()).upper()


def _class_parts(klass: str) -> tuple[str, int, str] | None:
    """(system, rank, sub-class): "I-A" is ("number", 1, "a"). None for a class whose place in the order is not known (SS, S, A+)."""
    k = klass.lower().replace("-", "")
    if k in ("super", "special"):
        return "top", 0, ""
    if k == "aa" or re.fullmatch(r"[a-e]", k):
        return "letter", 0 if k == "aa" else ord(k) - ord("a") + 1, ""
    m = re.fullmatch(r"([ivx]{1,4}|\d{1,2})([a-e]?)", k)
    if m and (m.group(1).isdigit() or m.group(1) in _ROMAN):
        return "number", int(m.group(1)) if m.group(1).isdigit() else _ROMAN[m.group(1)], m.group(2)
    return None


def compare_class(need: str, have: str) -> str:
    """same | higher | lower | unknown. Letters and numbers are different systems, and so are sub-classes (I-A, I-C)."""
    if not have:
        return "unknown"
    n, h = _class_parts(need), _class_parts(have)
    if n and h and n[0] == "top" and h[0] != "top":
        return "lower"
    if need.upper().replace("-", "") == have.upper().replace("-", "") or n and n == h:
        return "same"
    if n is None or h is None:
        return "unknown"
    if h[0] == "top":
        return "higher"
    if n[0] != h[0] or n[1] == h[1]:
        return "unknown"
    return "higher" if h[1] < n[1] else "lower"


_OR_ABOVE_RE = re.compile(r"\b(?:or|and|&)\s+(?:any\s+)?(?:above|higher|upper)(?:\s+(?:class|category|grade))?|\babove\b|\bhigher\b|\bminimum\b|\bat\s*least\b|\bnot\s+(?:below|lower)", re.I)


# The words of a Hindi registration clause, as their English names.
_HI_CLASS = {"ए": "A", "अ": "A", "बी": "B", "ब": "B", "सी": "C", "स": "C", "डी": "D", "द": "D", "प्रथम": "1", "द्वितीय": "2", "तृतीय": "3", "चतुर्थ": "4"}
_HI_LETTER = "|".join(sorted(_HI_CLASS, key=len, reverse=True))
_HI_STATES = {"उत्तर प्रदेश": "uttar pradesh", "मध्य प्रदेश": "madhya pradesh", "राजस्थान": "rajasthan", "बिहार": "bihar", "उत्तराखंड": "uttarakhand", "उत्तराखण्ड": "uttarakhand", "छत्तीसगढ़": "chhattisgarh",
              "झारखंड": "jharkhand", "झारखण्ड": "jharkhand", "हरियाणा": "haryana", "दिल्ली": "delhi", "हिमाचल प्रदेश": "himachal pradesh", "महाराष्ट्र": "maharashtra", "गुजरात": "gujarat"}
_HINDI: tuple[tuple[re.Pattern, Any], ...] = (
    (re.compile(rf"['\"‘’“”(]{{0,5}}(?<![ऀ-ॿ])({_HI_LETTER})(?![ऀ-ॿ])['\"‘’“”)]*\s*श्रेणी|श्रेणी\s*[-–:]?\s*['\"‘’“”(]*({_HI_LETTER})(?![ऀ-ॿ])['\"‘’“”)]*"), lambda m: f"Class {_HI_CLASS[m.group(1) or m.group(2)]}"),
    (re.compile("केन्?द्रीय\\s+लोक\\s+निर्माण\\s+विभाग"), lambda m: "CPWD"), (re.compile("लोक\\s+निर्माण\\s+विभाग"), lambda m: "PWD"),
    (re.compile("जल\\s+संसाधन\\s+विभाग|सिंचाई\\s+(?:एवं\\s+जल\\s+संसाधन\\s+)?विभाग"), lambda m: "WRD"),
    (re.compile("|".join(_HI_STATES)), lambda m: _HI_STATES[m.group(0)]),
    (re.compile("(?:या|अथवा)\\s+(?:उससे|इससे)?\\s*(?:उच्चतर|उच्च|ऊपर|उपर)(?:\\s+(?:की\\s+)?श्रेणी)?"), lambda m: "or above"),
    (re.compile("पंजीकृत"), lambda m: "registered"), (re.compile("पंजीयन|पंजीकरण"), lambda m: "registration"), (re.compile("ठेकेदार|संविदाकार"), lambda m: "contractor"),
)


def _english(text: str) -> str:
    """A Hindi contractor-registration clause in the words the rules below read. Other text comes back unchanged."""
    if not re.search("पंजी", text) or not re.search("विभाग|श्रेणी", text):
        return text
    for rx, name in _HINDI:
        text = rx.sub(name, text)
    found = next((k for k, rx in _AUTH_RX if rx.search(text)), None)
    return f"{text} ({found.upper()} registration)" if found else text


def parse(text: str | None) -> list[list[Credential]]:
    """
    Credentials a text names, as groups: every group is needed, any member of a group will do
    ("ISO 9001 and ISO 14001" -> two groups; "CPWD or MES registration" -> one group of two).
    """
    t = _english(re.sub(r"\s+", " ", text or ""))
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
        hits.append((elec.start(), elec.end(), Credential("electrical", klass=class_in(t), state=state_in(t), or_above=bool(_OR_ABOVE_RE.search(t)))))
    con = _CONTRACTOR_RE.search(t) or (re.search(r"\b(?:registration|registered|enlist\w*|enrol\w*)\b", t, re.I) if _class_match(t) and not elec else None)
    # "Class A electrical contractor licence" is the licence, unless a works department is named too.
    if con and elec and not any(rx.search(t) for _, rx in _AUTH_RX):
        con = None
    if con and not (elec and elec.start() <= con.start() <= elec.end()):
        auths = [(k, rx.search(t)) for k, rx in _AUTH_RX]
        named = [(k, a.start(), a.end()) for k, a in auths if a]
        klasses, state, trade, up = classes_in(t), state_in(t), trade_in(t), bool(_OR_ABOVE_RE.search(t))
        if named:
            hits += [(s, e, Credential("contractor", klass=klass, authority=k,
                                       state=state if k not in ("cpwd", "mes", "railway") else "", trade=trade, or_above=up)) for k, s, e in named for klass in klasses]
        else:
            hits += [(con.start(), con.end(), Credential("contractor", klass=klass, state=state, trade=trade, or_above=up)) for klass in klasses]
    for kind, rx in _SIMPLE_RX:
        if m := rx.search(t):
            hits.append((m.start(), m.end(), Credential(kind, state=state_in(t) if kind == "gst" else "")))
    hits.sort(key=lambda h: h[0])

    groups: list[list[Credential]] = []
    prev_end = prev_start = None
    chosen = any_of(t)
    contractors = [c for *_, c in hits if c.kind == "contractor"]
    # "CPWD, MES and Railways": the "and" speaks for the whole list.
    spans = [(s, e) for s, e, c in hits if c.kind == "contractor"]
    listed = t[spans[0][0]:spans[-1][1]] if len({c.authority for c in contractors}) > 1 else ""
    every = bool(re.search(r"\band\b(?!\s*/\s*or)|\s&\s", listed, re.I)) and not re.search(r"\bor\b|/|\bany\b|\beither\b", listed, re.I)
    for start, end, cred in hits:
        between = t[prev_end:start] if prev_end is not None else ""
        both = every or re.search(r"\band\b(?!\s*/\s*or)|\s&\s|\balso\b|\bas\s+well\s+as\b", between, re.I) and not re.search(r"\bor\b|/|\bany\b", between, re.I)
        if cred.kind == "contractor" and cred is not contractors[0] and not (both and groups[-1][0].kind == "contractor"):
            # "registered with CPWD / MES / any State PWD": one registration with any of them is enough.
            next(g for g in groups if g[0].kind == "contractor").append(cred)
            prev_end = end
            continue
        if groups and groups[-1][0].kind == cred.kind and re.fullmatch(
                r"[^.;]{0,12}?(?:\bor\b|/)[^.;]{0,12}?", between, re.I):
            groups[-1].append(cred)
        elif groups and {groups[-1][-1].kind, cred.kind} <= _QUALITY and re.search(r"(?:^|\b(?:gmp|bis|ce)\b)\s*(?:certif\w+\s*)?(?:/|,|\bor\b)[^.;&]{0,12}$", between, re.I) and not re.search(r"\band\b", between, re.I):
            groups[-1].append(cred)          # "WHO, GMP/CE certificate": any one mark of quality
        elif groups and len(groups) == 1 and re.search(r"\beither\b", t[:start], re.I) and re.search(r"\bor\b", between, re.I) and not re.search(r"\band\b", between, re.I):
            groups[-1].append(cred)          # "either ISO 9001 certification or a valid BIS licence"
        elif chosen and groups and prev_start is not None and prev_start >= chosen.start("list") and end <= chosen.end("list"):
            groups[-1].append(cred)
        elif [cred] not in groups:
            groups.append([cred])
        prev_start = start
        prev_end = end
    return groups


# "should hold any one of these: ISO 9001, BIS licence, or ZED certificate"
_ANY_OF_RE = re.compile(r"\bany\s+(?:one\s+)?of\s+(?:these|the\s+(?:following|below|undermentioned)(?:\s+\w+)?|the\s+certificates?(?:\s+\w+)?)\s*[:-]\s*(?P<list>[^.;:]+)", re.I)


def any_of(text: str | None) -> re.Match | None:
    """The list any one paper of which is enough; None when an "and" in it may ask for more than one."""
    m = _ANY_OF_RE.search(text or "")
    return m if m and not re.search(r"\b(?:and|also|with|plus)\b|&", m.group("list"), re.I) else None


def understood(text: str | None) -> list[str]:
    """The words of `text` that `parse` turned into credentials. Anything else in the clause was not checked."""
    t = re.sub(r"\s+", " ", text or "")
    creds = flat(t)
    kinds = {c.kind for c in creds}
    if _english(t) != t:
        out = [m.group(0) for rx, _ in _HINDI for m in rx.finditer(t)]
        return sorted({x for x in out if x.strip()}, key=len, reverse=True)
    out = [m.group(0) for k, rx in _SIMPLE_RX if k in kinds for m in rx.finditer(t)]
    out += [c.state for c in creds if c.state] + ([m.group(1)] if any(c.state for c in creds) and (m := _STATE_SHORT_RE.search(t)) else [])
    if "iso" in kinds:
        for m in _ISO_RE.finditer(t):
            pos = m.end()
            while (n := _ISO_TAIL_RE.match(t, pos)) and n.group(1) in _ISO_NUMS:
                pos = n.end()
            out.append(t[m.start():pos])
    if "bis" in kinds:
        out += [m.group(0) for rx in (_BIS_RE, _IS_RE) for m in rx.finditer(t)]
    if "cmmi" in kinds:
        out += [m.group(0) for m in _CMMI_RE.finditer(t)]
    if kinds & {"contractor", "electrical"}:
        out += [m.group(0) for m in (_class_match(t), _WORD_CLASS_RE.search(t)) if m][:1]
        if len(classes_in(t)) > 1:
            out += [m.group(0) for m in _CLASS_RE.finditer(t)]
        # Enlistment with any of the named departments is enough, so naming one is understood once it was matched.
        out += [m.group(0) for c in creds if c.authority for k, rx in _AUTH_RX if k == c.authority for m in rx.finditer(t)]
        out += [m.group(0) for c in creds if c.trade for k, p in _TRADES if k == c.trade for m in re.finditer(p, t, re.I)]
        if "electrical" in kinds:
            out += [m.group(0) for m in re.finditer(r"\belectrical\b|विद्युत", t, re.I)]
    return sorted({x for x in out if x.strip()}, key=len, reverse=True)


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
            if not c.klass:
                return Match("unsure", h, f"“{h.name}” does not show the class; the tender asks for Class {need.klass}")
            order = compare_class(need.klass, c.klass)
            if order == "lower" and need.kind == "electrical":     # each State orders its licence grades its own way
                return Match("unsure", h, f"yours is Class {c.klass}; the tender asks for Class {need.klass}")
            if order == "lower":
                return Match("lower_class", h, f"yours is Class {c.klass}; the tender asks for Class {need.klass}")
            if order == "unknown" or order == "higher" and not need.or_above:
                return Match("unsure", h, f"yours is Class {c.klass}; the tender asks for Class {need.klass}")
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
