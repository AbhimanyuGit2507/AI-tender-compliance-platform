"""
What kind of work a contract is (road, building, water supply, ...), read from its own words.

Used to decide whether a completed work is "similar" to the tendered one. English, common Hindi and transliterated
words are covered. An unknown or partly matching work is never treated as similar: the caller asks the user.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

_T: dict[str, tuple[str, ...]] = {
    "road": (r"roads?", r"highways?", r"expressways?", r"pavements?", r"bitumin\w*", r"asphalt\w*", r"wmm", r"gsb",
             r"carriage\s*way", r"pmgsy", r"black\s*top\w*", r"paver\s+blocks?", r"interlocking\s+tiles?", r"sadak",
             r"sarak", r"सड़क", r"सड़क", r"सड़को", r"सीसी\s+रोड", r"रोड", r"[24]\s*-?\s*laning", r"four\s+lan\w+", r"two\s+lan\w+"),
    "bridge": (r"bridges?", r"fly\s*overs?", r"\brob\b", r"\brub\b", r"culverts?", r"viaducts?", r"pul(?:iya)?", r"setu",
               r"पुल", r"पुलिया", r"सेतु"),
    "building": (r"buildings?", r"hostels?", r"quarters?", r"housing", r"residential", r"(?:residential\s+)?flats?", r"tenements?", r"dwelling\s+units?", r"apartments?", r"auditoriums?", r"bhaw?v?ans?",
                 r"godowns?", r"warehouses?", r"class\s*rooms?", r"anganwadi", r"toilet\s+blocks?", r"school", r"college",
                 r"hospital", r"office\s+complex", r"rcc\s+framed", r"भवन", r"आवास", r"विद्यालय", r"अस्पताल", r"staff\s+quarters?", r"laborator(?:y|ies)", r"librar(?:y|ies)", r"academic\s+block", r"lecture\s+halls?",
                 r"toilets?", r"chowk(?:y|ies|i)", r"community\s+(?:hall|centre|center)", r"panchayat\s+ghar", r"guest\s+house", r"dormitor(?:y|ies)", r"multi\s*-?\s*stor\w+"),
    "water_supply": (r"water\s+supply", r"pipe\s*lines?", r"rising\s+mains?", r"water\s+treatment", r"\bwtp\b", r"\besr\b",
                     r"\bgsr\b", r"over\s*head\s+(?:water\s+)?tanks?", r"jal\s+jeevan", r"nal\s+jal", r"tube\s*wells?",
                     r"bore\s*wells?", r"drinking\s+water", r"peyjal", r"जल\s*आपूर्ति", r"पेयजल", r"नल\s*जल", r"जलापूर्ति"),
    "sewerage": (r"sewer\w*", r"sewage", r"\bstp\b", r"storm\s+water", r"drains?", r"drainage", r"nal[ail]s?", r"सीवर\w*",
                 r"नाली", r"नाला", r"जल\s*निकासी"),
    "irrigation": (r"irrigation", r"canals?", r"dams?", r"barrages?", r"weirs?", r"embankments?", r"distributar\w+",
                   r"nahar", r"bandh", r"सिंचाई", r"नहर", r"बांध", r"बाँध", r"anicuts?"),
    "electrical": (r"electri\w*", r"sub\s*-?\s*stations?", r"transformers?", r"transmission\s+lines?", r"street\s*lights?",
                   r"\b(?:lt|ht|ehv)(?:\s*/\s*(?:lt|ht))?\s+(?:overhead\s+|over\s+head\s+)?lines?", r"\b(?:lt|ht)\s+(?:under\s*-?\s*ground\s+)?cables?", r"\bdtcs?\b", r"wiring", r"feeders?", r"switch\s*gears?", r"d\.?\s*g\.?\s+sets?", r"diesel\s+generat\w+", r"generating\s+sets?", r"\brmu\b", r"vidyut\w*", r"विद्युत\w*", r"बिजली"),
    "steel": (r"steel\s+(?:structures?|girders?|truss\w*|sheds?|bridges?)", r"structural\s+steel", r"\bpeb\b", r"girders?"),
    "solar": (r"solar", r"photo\s*voltaic", r"सोलर", r"सौर"),
    "railway": (r"permanent\s+way", r"track\s+(?:linking|laying|renewal)", r"gauge\s+conversion", r"\bohe\b",
                r"railway\s+(?:track|siding|line)s?"),
    "hvac_mechanical": (r"hvac", r"air\s*-?\s*condition\w*", r"lifts?", r"elevators?", r"escalators?", r"fire\s*-?\s*fighting"),
    "it": (r"software", r"web\s*sites?", r"\bcctv\b", r"networking", r"computers?", r"\berp\b", r"data\s+cent(?:re|er)"),
    "facility_services": (r"house\s*keeping", r"manpower", r"security\s+(?:guards?|services?)", r"sanitation", r"cleaning",
                          r"sweeping", r"safai", r"catering", r"outsourc\w+", r"सफाई"),
    "horticulture": (r"horticultur\w*", r"landscap\w*", r"plantation", r"gardens?", r"वृक्षारोपण"),
    "supply": (r"supply\s+of", r"procurement\s+of", r"purchase\s+of", r"आपूर्ति\s+हेतु"),
    "consultancy": (r"consultan\w+", r"\bdpr\b", r"detailed\s+project\s+report", r"\bpmc\b", r"survey\w*"),
    "transport": (r"transportation\s+of", r"hiring\s+of\s+vehicles?", r"vehicle\s+hir\w+", r"logistics"),
    "civil": (r"civil\s+(?:works?|construction|engineering)", r"civil\b", r"सिविल", r"निर्माण\s+कार्य"),
}
_RX = {k: re.compile("|".join(p if p[0] in "\\[(" or ord(p[0]) > 127 else rf"\b{p}\b" for p in v), re.I)
       for k, v in _T.items()}

LABEL = {"road": "road", "bridge": "bridge", "building": "building", "water_supply": "water supply",
         "sewerage": "sewer and drainage", "irrigation": "irrigation", "electrical": "electrical", "steel": "steel structure", "solar": "solar",
         "railway": "railway track", "hvac_mechanical": "lift, AC or fire-fighting", "it": "IT",
         "facility_services": "manpower or housekeeping", "horticulture": "horticulture", "supply": "supply",
         "consultancy": "consultancy", "transport": "transport", "civil": "civil"}

CIVIL = {"road", "bridge", "building", "water_supply", "sewerage", "irrigation", "civil"}
_REPAIR_RE = re.compile(r"\brepairs?\b|\brenovation\b|\bmaintenance\b|\brehabilitation\b|\brefurbish\w*|\bwhite\s*wash\w*|"
                        r"\bpainting\b|\bmarammat\b|मरम्मत|रखरखाव", re.I)
# "Construction of school building at Ring Road, Pune": what follows the place word names the place, not the work.
_PLACE_RE = re.compile(r"\s(?:at|near|opposite|opp\.?|behind|adjacent\s+to|adjoining|along|situated|located|"
                       r"within|under)\s", re.I)
_DEF_RE = re.compile(r"similar\s*\*?\s+(?:nature\s+(?:of\s+)?)?(?:completed\s+)?(?:works?|orders?|contracts?|services?|jobs?)\b[^.;]{0,40}?\b(?:means?|(?<=similar\sworks\s)are\s+(?=construction|supply|providing|laying|execution|erection|repair|maintenance|design|installation)|shall\s+mean|"
                     r"(?:shall|will)\s+be\s+(?:considered|treated|taken|deemed)\s+as|is\s+defined\s+as|are\s+defined\s+as|refers?\s+to|includes?|:(?!\s*(?:the\s+|a\s+)?(?:bidders?|tenderers?|contractors?|agency|firm|applicants?)\b))\s*(?P<d>.{5,400})", re.I | re.S)
_PREP_RE = re.compile(r"\s(?:of|in|for|to|on)\s", re.I)
_EXTRA_RE = re.compile(r"\b(?:including|along\s+with|together\s+with|with)\b", re.I)

# What the "Type of work" list on the company page can mean. More than one entry = too broad to decide alone.
_CATEGORY = {
    "buildings": {"building"}, "roads and bridges": {"road", "bridge"},
    "water supply and sewerage": {"water_supply", "sewerage"}, "irrigation": {"irrigation"},
    "electrical": {"electrical"}, "railways": {"railway"}, "supply and installation": {"supply"},
}


@dataclass(frozen=True)
class Nature:
    kinds: frozenset[str]
    every: bool = False       # the clause asks for all of them together ("road and drain work")
    repair: bool = False

    @property
    def label(self) -> str:
        return (" and " if self.every else " or ").join(LABEL[k] for k in sorted(self.kinds)) or "not stated"


# "Road over bridge", "road viaduct", "railway or roadway bridges" are bridges, not roads.
_ROAD_BRIDGE_RE = re.compile(r"\b(?:road|rail|railway|foot)\s*-?\s*(?:over|under)\s*-?\s*bridges?\b|\b(?:railway|rail|road|roadway|highway)(?:\s+(?:or|and|/)\s+(?:railway|rail|road|roadway|highway))?\s+(?:bridges?|viaducts?|culverts?)\b", re.I)


def _kinds(text: str) -> set[str]:
    text = _ROAD_BRIDGE_RE.sub("bridge", text)
    found = {k for k, rx in _RX.items() if rx.search(text)}
    specific = found - {"civil"}
    if "water_supply" in specific and re.search(r"supply\s+of\s+(?:drinking\s+)?water", text, re.I):
        specific.discard("supply")
    return specific or found


def nature_of(text: str | None) -> Nature:
    t = re.sub(r"\s+", " ", text or "").strip()
    if not t:
        return Nature(frozenset())
    head = _PLACE_RE.split(t, maxsplit=1)[0]
    kinds: set[str] = set()
    # The first phrase that names a kind of work wins: "Internal electrification of school building" is electrical.
    for m in _PREP_RE.finditer(head):
        kinds = _kinds(head[:m.start()]) - {"civil"}
        if kinds:
            break
    kinds = kinds or _kinds(head) or _kinds(t)
    if "supply" in kinds:
        kinds = {"supply"}
    return Nature(frozenset(kinds), repair=bool(_REPAIR_RE.search(head)))


@lru_cache(maxsize=4096)
def similar_work_definition(text: str | None) -> str | None:
    m = _DEF_RE.search(re.sub(r"\s+", " ", text or ""))
    # "Similar work (1x80: 8.0 Cr)" gives a figure after the colon, not a kind of work
    return m.group("d").strip() if m and re.search(r"[a-z\u0900-\u0963]{3}", m.group("d"), re.I) else None


_OPEN_LIST_RE = re.compile(r"\b(?:others?|etc|infrastructure|engineering|allied|such\s+as|like|similar|equivalent|any\s+(?:type|kind|nature)|all\s+(?:types?|kinds?)\s+of\s+(?:works?|construction))\b", re.I)


def outside(name: str, category: str | None, definitions: list[str]) -> bool:
    """
    Whether a work is plainly of another kind than the tender's own definition of similar work. Only when every item of
    the definition was recognised, and nothing in the work's name points to one of them.
    """
    if not definitions:
        return False
    have = _kinds(name) | set(_CATEGORY.get((category or "").strip().lower(), ()))
    if not have - {"civil"}:
        return False
    for d in definitions:
        core = _EXTRA_RE.split(re.split(r"(?<=[a-z)])[.;](?:\s|$)", _ROAD_BRIDGE_RE.sub("bridge", d))[0], maxsplit=1)[0]
        items = [i for i in re.split(r",|/|\bor\b|\band\b|&", core, flags=re.I) if re.search(r"[a-z\u0900-\u0963]{3}", i, re.I) and (_kinds(i) or _things(i))]      # "launching / de-launching of": an act, no kind
        kinds = [_kinds(i) for i in items]
        if not items or _OPEN_LIST_RE.search(core) or not all(kinds) or any("civil" in k or k & have for k in kinds):
            return False
    return True


def required_nature(clause: str | None, definitions: list[str], tender_title: str | None, scope: str | None) -> Nature:
    """The tender's own definition of similar work first; otherwise the nature of the tendered work itself."""
    for d in [similar_work_definition(clause), *definitions]:
        if not d:
            continue
        core = _EXTRA_RE.split(re.split(r"(?<=[a-z)])[.;]\s", d)[0], maxsplit=1)[0]
        kinds = _kinds(core)
        if kinds:
            joined = len(kinds) > 1 and re.search(r"\band\b|&|\bas\s+well\s+as\b", core, re.I) \
                and not re.search(r"\bor\b|/|,|any\s+of", core, re.I)
            return Nature(frozenset(kinds), every=bool(joined), repair=bool(_REPAIR_RE.search(core)))
    own = nature_of(tender_title)
    return own if own.kinds else nature_of((scope or "")[:300])


_WEAK_WORDS = frozenset("""work works construction supply supplying installation installing testing commissioning providing laying erection maintenance repair repairs operation annual rate contract new old various
different other all any kind type nature similar system systems service services project the of for and in at on with to including from by up under gradation upgradation upgrade कार्य कार्यों का की के में एवं और हेतु लिए नए नया निर्माण""".split())


def _named(text: str) -> list[str]:
    return [w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w for w in re.findall(r"[a-z]+|[ऀ-ॣ]+", _PLACE_RE.split(re.sub(r"[“”\"‘’']", "", text.lower()), maxsplit=1)[0])]


def same_words(name: str, wanted: str | None) -> bool:
    """
    The work and the wanted kind share a name of their own: "security audit", "water recycling", "सम्मेलन कक्ष". Two words
    side by side in both, neither of them a word every contract uses, and nothing in the name that points elsewhere.
    """
    a, b = _named(name), _named(wanted or "")
    pairs = {(x, y) for x, y in zip(b, b[1:]) if x not in _WEAK_WORDS and y not in _WEAK_WORDS}
    return any(p in pairs for p in zip(a, a[1:]))


# What was done to the thing. "Supply of steel structure" is not "erection of steel structure".
_ACTS = {"build": r"construct\w*|erect\w*|fabricat\w*|lay(?:ing)?\b|install\w*|launch\w*|execut\w*|commission\w*|provid\w*|fix\w*|sitc|\bsetc\b|work\b|works\b|निर्माण",
         "supply": r"suppl\w*|procure\w*|purchase\w*|sitc|आपूर्ति", "mend": r"repair\w*|renovat\w*|maint\w*|refurbish\w*|rehabilit\w*|paint\w*|upgrad\w*|up\s*-?\s*gradation|रखरखाव|मरम्मत|अनुरक्षण",
         "advise": r"consult\w*|design\w*|survey\w*|\bdpr\b|audit\w*|inspect\w*|supervis\w*", "hire": r"hir(?:e|ing)|rent\w*|lease\w*"}
_ACT_RX = {k: re.compile(rf"\b(?:{v})", re.I) for k, v in _ACTS.items()}
_PLAIN_WORDS = _WEAK_WORDS | frozenset("""empanelment empanel empanelled contractor contractors agency agencies vendor vendors engagement selection annual rate civil general other others etc building's fabrication fabricating erecting erect launching de execution executing executed successful successfully mean means composite consisting comprising
running over under open field fields job jobs contract contracts order orders carried out done completed including any all or and associated allied related miscellaneous misc misc. minor major small big main area areas premises campus
mentioned technical qualification above below said this that it its government govt department state central public sector undertaking nature""".split())


def _acts(text: str) -> set[str]:
    return {k for k, rx in _ACT_RX.items() if rx.search(text)}


def _things(text: str) -> list[str]:
    return [w for w in _named(text) if w not in _PLAIN_WORDS and len(w) > 1]


def same_thing(name: str, wanted: str | None, tender_title: str | None = None) -> bool:
    """
    The work names the very thing the tender's words name: one item of an "or" list is enough, every word of an item is
    needed. "Erection of steel structure for farm house" is "fabrication and erection of steel structure".
    """
    text = re.sub(r"[“”\"‘’'*]", " ", re.split(r"(?<=[a-z)])[.;](?:\s|$)", wanted or "", maxsplit=1)[0])
    text = re.split(r"\b(?:including|along\s+with|together\s+with|with|having|mentioned|as\s+per|carried\s+out|executed|done|(?:of|having)\s+(?:a\s+)?(?:value|cost)|costing|valu(?:ed|ing))\b", text, maxsplit=1, flags=re.I)[0]
    if not text.strip():
        return False
    # "HT/LT overhead lines" is "HT overhead lines / LT overhead lines".
    text = re.sub(r"\b([A-Z]{2,4})/([A-Z]{2,4})\s+((?:[a-z]+\s+)?[a-z]+)", r"\1 \3 / \2 \3", text)
    have, seen = set(_named(name)), set(_things(name))
    acts, asked = _acts(name), _acts(text) or _acts(tender_title or "")
    if asked and acts and not acts & asked and not (asked == {"mend"} and "build" in acts):
        return False
    if "mend" in acts and "build" not in acts and "mend" not in asked | _acts(tender_title or ""):
        return False
    # In a supply the goods are the last word: "supply of hostel furniture" is a supply of furniture.
    goods = _things(name)[-1:] if "supply" in acts & asked and not re.search(r"\b(?:for|to|with|of)\b", re.split(r"\bof\b", name, maxsplit=1, flags=re.I)[-1], re.I) else None
    for item in re.split(r",|/|;|\bor\b", text, flags=re.I):
        words = _things(item)
        # One word alone is enough only when it is what the work's own name starts from.
        if words and all(w in have for w in words) and (len(words) > 1 or _things(name)[:1] == words or goods == words) and seen:
            return True
    return False


def compare(name: str, category: str | None, need: Nature, work_is_repair: bool = False) -> tuple[bool, str]:
    """(is_similar, reason). False means "cannot count this work without a person looking", with the reason."""
    have = nature_of(name)
    kinds, from_list = set(have.kinds), False
    if not kinds - {"civil"}:
        listed = _CATEGORY.get((category or "").strip().lower())
        kinds, from_list = (set(listed), True) if listed else (set(nature_of(category).kinds) or kinds, False)
    if not need.kinds:
        return False, "the tender does not say what counts as similar work"
    if not kinds:
        return False, "its type of work is not clear from the name"
    if need.kinds == {"civil"}:
        ok = bool(kinds & CIVIL) and not kinds - CIVIL
    elif need.every:
        ok = need.kinds <= kinds
    else:
        ok = kinds <= need.kinds if from_list else bool(kinds & need.kinds)
    if not ok:
        if kinds & need.kinds:
            return False, f"it is listed as {Nature(frozenset(kinds)).label} work and the tender needs {need.label} work"
        return False, f"it is {Nature(frozenset(kinds)).label} work and the tender needs {need.label} work"
    if have.repair and not need.repair and not work_is_repair:
        return False, "it is a repair or maintenance work and the tender is for new work"
    return True, ""
