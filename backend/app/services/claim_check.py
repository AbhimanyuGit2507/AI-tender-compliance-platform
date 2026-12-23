"""
Does the cited text say what a sentence of an answer says? No AI.

Code can be sure of two things, and claims no more than that:
  - a figure (date, clock time, amount, percentage, duration, rate, count) that the cited source does not hold, and that
    is not a sum done from its figures, is wrong: the sentence is cut (as is an outright reversal: services/claim_reversal.py)
  - a sentence made of the tender's own words, with the same figures, limits, conditions and parties, is right: "close"
Everything between is "open": it is shown next to the tender's words and as less certain, unless the second reader
(services/second_reader.py) proves it. `objection` holds that reader's proof to the same figures and the same yes or no.
Numbers in words and in Hindi or Hinglish count too.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

from app.services.clause_split import find_clause_headings, norm_ref, refs_in
from app.services.dates_parse import _DATE_RE, _MON, _MONTHS, find_dates
from app.services.money_parse import _SMALL, _hi, find_money, fold_digits, header_scale
from app.services.search_text import STOPWORDS, tokens

# ── Numbers in words ─────────────────────────────────────────────────

_ROMAN_HINDI = dict(zip(
    "ek do teen char paanch chhe saat aath nau das gyarah barah terah chaudah pandrah solah satrah atharah unnees bees".split(), range(1, 21)))
_ROMAN_HINDI |= {"chaar": 4, "panch": 5, "paanch": 5, "chhah": 6, "cheh": 6, "pachees": 25, "pachis": 25, "tees": 30, "tis": 30, "paintalis": 45, "chalis": 40,
                 "chaalis": 40, "pachas": 50, "pachaas": 50, "saath": 60, "sath": 60, "sattar": 70, "pachhattar": 75, "assi": 80, "nabbe": 90, "bis": 20}
_WORDS = {**_SMALL, **_ROMAN_HINDI}
_HUNDREDS = {"hundred", "sau", "सौ"}
_HALVES = {"डेढ़": 1.5, "डेढ": 1.5, "dedh": 1.5, "ढाई": 2.5, "dhai": 2.5, "dhaai": 2.5}
_UNITS = {
    "days": r"days?|din|दिनों|दिन|दिवस", "weeks": r"weeks?|hafte|hafta|saptah|सप्ताह|हफ्ते", "months": r"months?|mahine|mahina|maheene|maah|mah|माह|महीने|महीनों|मास",
    "years": r"years?|yrs?|saal|sal|varsh|वर्षों|वर्ष|साल|सालों", "hours": r"hours?|hrs?|ghante|घंटे|घण्टे", "minutes": r"minutes?|mins?|मिनट",
}
_ANY_UNIT = "|".join(_UNITS.values())
_NEEDS_NUMBER = re.compile(
    rf"^\W*(?:\(\s*\d+\s*\)\s*)?(?:(?:calendar|working|consecutive|financial|full|more|further|additional|वित्तीय|similar|completed|single|sealed|समान)\s+)*(?:{_ANY_UNIT}|baje|बजे|o'?\s*clock|am\b|pm\b|a\.m|p\.m|%|per\s*cent|percent|pratishat|प्रतिशत|"
    r"lakhs?|lacs?|crores?|thousand|hazaa?r|लाख|करोड़|हजार|हज़ार|works?|kaam|कार्य|copies|cop(?:y|ies)|sets?|members?|partners?|bidders?|envelopes?|covers?|bids?|projects?|contracts?|orders?|times)(?![a-zऀ-ॿ])", re.I)
_ENGLISH = {w for w in _SMALL if re.fullmatch(r"[a-z]+", w)} - {"one", "zero"}  # never anything but a number
_ONE_THING = re.compile(r"\s+(?!(?:of|or|and|who|whose|which|that|more|another|such|the|can|may|must|should|shall|will|is|has|by|time|to|in|on|for)\b)[a-z]{3,}", re.I)
_WORD = re.compile(r"[a-z]+|[ऀ-ॿ]+", re.I)


@lru_cache(maxsize=512)
def plain(text: str) -> str:
    """Devanagari digits and number words as digits: "one hundred and twenty days" -> "120 days", "पाँच" -> "5"."""
    text = re.sub(r"[*_`]+(?=\S)|(?<=\S)[*_`]+", " ", fold_digits(text)).replace("\u00a0", " ")
    words = [(m, _hi(m.group().lower())) for m in _WORD.finditer(text)]
    out, pos, i = [], 0, 0
    while i < len(words):
        m, w = words[i]
        if m.group() in _HALVES or w in _HALVES:
            value: float = _HALVES.get(m.group(), _HALVES.get(w, 0))
            j = i + 1
        elif w in _WORDS or w == "hundred":
            total, j = 0, i
            while j < len(words):
                w2 = words[j][1]
                if j > i and re.search(r"[^\s-]", text[words[j - 1][0].end():words[j][0].start()]):
                    break
                if w2 in _WORDS:
                    if total and (total % 10 or _WORDS[w2] >= 10) and not (total % 100 == 0):
                        break
                    total += _WORDS[w2]
                elif w2 in _HUNDREDS:
                    total = (total or 1) * 100
                elif w2 == "and" and total >= 100 and j + 1 < len(words) and words[j + 1][1] in _WORDS:
                    pass
                else:
                    break
                j += 1
            value = total
        else:
            i += 1
            continue
        end = words[j - 1][0].end()
        if (j - i > 1 and value >= 20 and w not in ("no", "so")) or (w in _ENGLISH and re.match(r"\s*\(?\s*[a-z]", text[end:], re.I)) \
                    or (w == "one" and j - i == 1 and _ONE_THING.match(text[end:])) or _NEEDS_NUMBER.match(text[end:end + 60]):
            out += [text[pos:m.start()], f"{value:g}"]
            pos = end
        i = max(j, i + 1)
    return "".join(out) + text[pos:]


# ── What a figure is about ───────────────────────────────────────────

_CONCEPTS: tuple[tuple[str, str], ...] = (
    ("opening", r"\bopen(?:ed|ing|s)?\b|\bunseal|\bkhul|\bkhol|खुल|खोल"),
    ("closing", r"\bsubmi(?:t|ssion)|\breceipt\s*of|\breceiv|\bclos(?:e|es|ing|ure)\b|\bdue\s*date|\b(?:last|end|final)\s*(?:date|day)|\bdeadline|\bupload|\bhand(?:ed)?\s*(?:in|over)|\bsend\b|\breach\b|जमा|प्रस्तुत|अंतिम|आखिरी|\bjama|\bantim|\baakh?iri|\bakhri|\blast\s*(?:tareekh|tarikh)"),
    ("prebid", r"pre-?\s*bid|\bmeeting|\bconference|बैठक|प्री\s*-?\s*बिड"),
    ("sale", r"\bdownload|\bsale\b|\bsold\b|\bissue[ds]?\b|\bpublish|\bpublication|विक्रय|बिक्री|डाउनलोड|प्रकाशन|\bbikri"),
    ("queries", r"\bquer(?:y|ies)|\bclarification|\bquestions?\b|स्पष्टीकरण|पूछताछ|\bsawaal"),
    ("start", r"\bstart|\bcommenc|\bbegin|प्रारंभ|शुरू|\bshuru"),
    ("aside", r"hard\s*cop|\bphysical|\boriginals?\b|हार्ड\s*कॉपी"),
    ("visit", r"site\s*visit|\binspection|स्थल\s*निरीक्षण"),
    ("validity", r"\bvalid|वैध|मान्य\s*रह|\b(?:keep|kept|remain|hold)\b[^.;]{0,30}\bopen\b|\bvaidh"),
    ("completion", r"\bcomplet(?:e|ion|ing)\b|\bperiod\s*of\s*(?:contract|work)|\bcontract\s*period|\btime\s*(?:allowed|limit)|\bfinish|\bexecution\s*period|\bcompleted\s*(?:in|within)|पूर्णता|कार्य\s*अवधि|पूर्ण\s*कर|कार्य\s*पूर्ण|पूरा\s*कर|\bpoora\s*kar|\bpura\s*kar"),
    ("validity", r"\b(?:runs?|lasts)\b|\b(?:holds?|held|stays?|remains?)\s+(?:\w+\s+)?for\b"),
    ("completion", r"(?<!\bof )(?<!\bon )(?<!\bafter )(?<!\bfrom )(?<!\bagainst )(?<!\bupon )\b(?:deliver(?:y|ed)?|suppl(?:y|ied))\b|डिलीवरी|आपूर्ति"),
    ("dlp", r"defects?\s*liabilit|\bdlp\b|\bmaintenance|\bwarranty|\bguarantee\s*period|दोष\s*दायित्व|अनुरक्षण|रखरखाव|वारंटी|\bdefects?\b"),
    ("emd", r"\be\.?\s?m\.?\s?d\b|\bearnest(?:\s*money(?:\s*deposit)?)?|\bbid\s*security|बयाना|धरोहर|अमानत|अग्रिम\s*धन|ईएमडी|\bbayana"),
    ("pbg", r"\bguarantee\s*for\s*performance|\bperformance\s*(?:bank\s*)?(?:security|guarantee)|\be?-?pbg\b|\bpbg|निष्पादन\s*(?:गारंटी|सुरक्षा|प्रतिभूति)|परफॉर्मेंस"),
    ("sd", r"\bsecurity\s*deposit|\bretention|\bs\.?d\.?\b|सुरक्षा\s*(?:जमा|निधि|राशि)"),
    ("fee", r"\b(?:tender|bid|document|form|processing|registration)\s*(?:document\s*)?(?:fees?|cost|charges?)\b|\bfees?\b|\bcost\s*of\s*(?:the\s*)?(?:tender|bid)\s*(?:document|form|paper)|शुल्क|फीस"),
    ("estimate", r"\bestimat|\badvertised\s*(?:cost|value)|\btender\s*value|\bproject\s*cost|\bput\s*to\s*tender|\bcost\s*of\s*(?:the\s*)?work|अनुमानित|प्राक्कलित|लागत|\blaagat"),
    ("turnover", r"\bturn\s*-?\s*over|टर्न\s*ओवर|कारोबार|\bsales\s*revenue"),
    ("networth", r"\bnet\s*-?\s*worth|नेट\s*वर्थ|निवल\s*(?:मूल्य|संपत्ति)"),
    ("solvency", r"\bsolvenc|सॉल्वेंसी|शोधन\s*क्षमता|हैसियत"),
    ("working_capital", r"\bworking\s*capital|\bliquid\s*asset|\bline\s*of\s*credit|\bcredit\s*facilit|कार्यशील\s*पूंजी"),
    ("capacity", r"\bbid(?:ding)?\s*capacity|बोली\s*क्षमता"),
    ("similar", r"\bsimilar|\bexperience|\bworks?\s*(?:of|costing|worth)|समान|समरूप|अनुभव|\banubhav"),
    ("on_delivery", r"\b(?:on|against|after|upon|before)\s+(?:\w+\s+)?(?:deliver|suppl|dispatch|receipt\s*of\s*(?:goods|material))"),
    ("on_installation", r"\b(?:on|against|after|upon|before)\s+(?:\w+\s+){0,2}?(?:install|commission|erection)"),
    ("on_completion", r"\b(?:on|against|after|upon)\s+(?:\w+\s+){0,2}?(?:completion|handing\s*over|final\s*bill)"),
    ("ld", r"\bliquidated|\bpenalt|\bdelay|\blate\s*completion|\bl\.?d\.?\b|\bcompensation|जुर्माना|विलंब|विलम्ब|देरी|\bjurmana|\bderi\b"),
    ("payment", r"\bpa(?:yment|id)\s*(?:of\s*)?(?:bills?|within|terms)|\bbills?\b|\bpayments?\b|\breleas|भुगतान|\bbhugtan|बिल"),
    ("advance", r"\bmobili[sz]ation|\badvance\b"),
    ("refund", r"\brefund|\breturn(?:ed)?\b|\b(?:gets?|comes?|given?|paid)\b[^.;]{0,20}\bback\b|वापस|\bwapas|लौटा"),
    ("insurance", r"\binsur|बीमा"),
    ("tax", r"\bgst\b|\btds\b|\btax|\bcess\b|जीएसटी|कर\s*(?:की\s*)?दर"),
    ("interest", r"\binterest\b|ब्याज|\bbyaa?j"),
    ("sublet", r"\bsub-?\s*(?:let|contract)|उप-?\s*(?:ठेक|संविदा)"),
    ("agreement", r"\bagreement|\bletter\s*of\s*(?:award|acceptance)|\bloa\b|अनुबंध"),
    # not about a figure
    ("jv", r"\bjoint\s*ventures?|\bj\.?\s?v\.?s?\b|संयुक्त\s*उद्यम|संयुक्त\s*उपक्रम|जेवी"),
    ("consortium", r"\bconsorti|कंसोर्टियम|\bassociation\s*of\s*persons"),
    ("variation", r"\bprice\s*(?:variation|escalation|adjustment)|\bescalation|मूल्य\s*(?:वृद्धि|समायोजन)"),
    ("partial", r"\bpartial|\bpart\s*(?:bid|quot|suppl)|आंशिक"),
    ("conditional", r"\bconditional|\bdeviation|सशर्त"),
    ("alternative", r"\balternat"),
    ("foreign", r"\bforeign|\bglobal|विदेशी"),
    ("arbitration", r"\barbitrat|मध्यस्थ"),
    ("startup", r"\bstart\s*-?\s*ups?\b|स्टार्ट\s*-?\s*अप"),
    ("without", r"\bwithout\b|\bnot\s*accompan|\bके\s*बिना|\bbina\b|बिना"),
)
_RX = [(name, re.compile(rx, re.I)) for name, rx in _CONCEPTS]
_AUDIENCE = [(name, re.compile(rx, re.I)) for name, rx in (
    ("mse", r"\bmses?\b|\bmsmes?\b|\bmicro\b|\bsmall\s*(?:and|&|enterprise|scale)|\bnsic\b|\budyam|सूक्ष्म|लघु|एमएसएमई"),
    ("startup", r"\bstart\s*-?\s*ups?\b|स्टार्ट\s*-?\s*अप"), ("scst", r"\bsc\s*/?\s*st\b|scheduled\s*(?:caste|tribe)|अनुसूचित"),
    ("oem", r"\boems?\b|\bmanufacturer"), ("women", r"\bwom[ae]n\b|महिला"), ("lead", r"\blead\s*(?:member|partner)"), ("member", r"\b(?:other|each|any)\s*(?:member|partner)"))]
_AT_LEAST = re.compile(r"\bat\s*-?least|\bminimum|\bnot\s*(?:be\s*)?(?:less|lower|below)|\bor\s*(?:more|above)|\bno\s*less|\bmore\s*than|\bexceed(?:s|ing)?\b|\babove\b|कम\s*से\s*कम|न्यूनतम|से\s*कम\s*(?:नहीं|न)|\bkam\s*se\s*kam|\bnot\s*fall\s*below", re.I)
_AT_MOST = re.compile(r"\bat\s*-?most|\bmaximum|\bmax\b|\bnot\s*(?:be\s*)?(?:more|greater|exceed)|\bnot\s*exceed|\bno\s*more|\bup\s*-?to\b|\bwithin\b|के\s*(?:भीतर|अंदर)|\bke\s*andar\b|\bless\s*than|\bbelow\b|\bcapped|\blimit(?:ed)?\s*to|\bsubject\s*to\s*a\s*(?:max|limit)|\bceiling|अधिकतम|से\s*अधिक\s*(?:नहीं|न)|\bzyada\s*se\s*zyada|\badhiktam", re.I)
_PER = re.compile(r"^\W{0,3}(?:of\s+[\w\s]{0,30}?)?(?:per\s+(?!day|week|month|year|hour)\w+\s+)?(?:per|/|for\s*(?:each|every)|every|each|a|प्रति|prati|har)\s*(?:(?:complete|completed|calendar)\s*)?(day|week|month|year|annum|hour|kg|tonne|mt\b|quintal|cum|sqm|sqft|km|metre|meter|unit|nos?\b|item|bag|litre|din|hafte|mahine|saal|दिन|सप्ताह|माह|वर्ष|lot|member|bill)", re.I)
_PER_BEFORE = re.compile(r"(?:प्रति|prati|har|per)\s*(din|hafte|hafta|saptah|mahine|saal|दिन|सप्ताह|हफ्ते|माह|महीने|वर्ष|day|week|month|year|hour)[^\d,;.]{0,12}$", re.I)
_PER_SAME = {"din": "day", "दिन": "day", "hafte": "week", "hafta": "week", "saptah": "week", "सप्ताह": "week", "हफ्ते": "week", "mahine": "month", "माह": "month",
             "महीने": "month", "saal": "year", "वर्ष": "year", "annum": "year"}


@dataclass
class Figure:
    kind: str           # "date" | "time" | "money" | "percent" | "duration" | "number" | "code"
    value: Any
    start: int
    end: int
    unit: str = ""      # duration: "days" | "months" | "hours" | "minutes"; number: the word it counts
    loose: bool = False  # a clock time without am/pm

    def same(self, other: "Figure") -> bool:
        if self.kind != other.kind:
            return False
        if self.kind == "time":
            return self.value == other.value or ((self.loose or other.loose) and self.value % 720 == other.value % 720)
        if self.kind == "date":
            return self.value == other.value or (None in (self.value[0], other.value[0]) and self.value[1:] == other.value[1:])
        if self.kind == "money":
            return _same_money(self.value, other.value, self.unit)
        if self.kind == "duration":
            return self.unit == other.unit and self.value == other.value
        return self.value == other.value


def _same_money(claimed: float, stated: float, shown: str) -> bool:
    """Equal as written, or rounded no more than the claim's own digits show ("Rs. 3.46 crore" for 3,45,67,890)."""
    decimals = re.search(r"\.(\d+)\s*(?:lakh|lac|cr|लाख|करोड)", shown, re.I)
    scale = 10_000_000 if re.search(r"cr|करोड", shown, re.I) else 100_000 if re.search(r"la(?:kh|c)|लाख", shown, re.I) else 1
    step = scale / 10 ** len(decimals.group(1)) if decimals else scale
    return abs(claimed - stated) <= max(0.5, min(step / 2, 0.005 * stated))


_PM = re.compile(r"p\.?\s?m|shaa?m\b|dopahar|\braat\b|evening|afternoon|night|दोपहर|अपराह्न|शाम|सायं|रात", re.I)
_AM = re.compile(r"a\.?\s?m\b|subah|morning|प्रातः|पूर्वाह्न|सुबह", re.I)
_PART_OF_DAY = r"subah|dopahar|shaa?m|raat|morning|afternoon|evening|प्रातः|पूर्वाह्न|सुबह|दोपहर|अपराह्न|शाम|सायं|रात"
_CLOCK = re.compile(
    rf"(?<![\d./,-])(?:(?P<pre>{_PART_OF_DAY})\s*(?:ke\s*|के\s*|को\s*)?)?(?:(?P<mil>[0-2]\d[0-5]\d)\s*(?:hrs?|hours)\b"
    rf"|(?P<h>\d{{1,2}})(?:\s*(?P<sep>[:.])\s*(?P<m>[0-5]\d)(?::[0-5]\d)?)?(?![\d])\s*"
    rf"(?P<post>a\.?\s?m\b\.?|p\.?\s?m\b\.?|noon\b|baje|बजे|o'?\s*clock|hrs?\b|hours\b|ist\b)?(?:\s*(?:in\s*the\s*)?(?P<tail>{_PART_OF_DAY}))?)|\b(?P<noon>noon|midnight)\b", re.I)
_SHORT_DATE = re.compile(rf"(?<![\d.,/-])(\d{{1,2}})\s*(?:st|nd|rd|th)?\s*(?:of\s*)?({_MON})(?![a-zऀ-ॿ])|\b({_MON})\s*(\d{{1,2}})(?:st|nd|rd|th)?(?!\d|,?\s*\d)", re.I)
_PERCENT = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:\(\s*[\d.]+\s*\)\s*)?(?:%|per[\s-]+cent|percent(?!age)|pratishat|प्रतिशत|फीसदी)", re.I)
_BETWEEN = r"(?:(?:calendar|working|consecutive|financial|more|further|additional|clear|full|whole|complete[d]?|last|preceding|previous|वित्तीय|कार्य)\s+)*"
_DURATION = re.compile(rf"(?<![\w.,/])(\d+(?:\.\d+)?)\s*(?:\(\s*\d+(?:\.\d+)?[^)\d]{{0,20}}\)\s*)?[-–]?\s*\(?\s*{_BETWEEN}({_ANY_UNIT})(?![a-zऀ-ॿ])", re.I)
_UNIT_FIRST = re.compile(rf"(?:\bin\s+|\(\s*(?:in\s+)?|\b)({_ANY_UNIT})\s*\)?\s*[:|=-]+\s*(\d+)(?![\d.,/-])", re.I)
_NUMBER = re.compile(r"(?<![\w.,/-])\d[\d,]*(?:\.\d+)?(?![\w/-]|[.,]\d)")
_CODE = re.compile(r"(?<![\w./-])\d+(?:\.\d+){2,}(?![\w/-])|(?<![\w/-])(?=[\w./-]*\d)(?=[\w./-]*[a-zA-Z/-])[\w][\w./-]*[\w](?![\w/-])")
_CLAUSE_MENTION = re.compile(r"\b(?:clause|cl\.|section|para(?:graph)?|page|पृष्ठ|खंड|धारा|बिंदु|item\s*no\.?|item)\s*(?:no\.?\s*)?[\d][\w.()/-]*", re.I)


@lru_cache(maxsize=1024)
def figures(text: str) -> tuple[Figure, ...]:
    """Every figure of an already `plain` text, in order, each read once in its most specific sense."""
    out: list[Figure] = []
    buf = list(text)

    def take(kind: str, value: Any, m_start: int, m_end: int, unit: str = "", loose: bool = False) -> None:
        out.append(Figure(kind, value, m_start, m_end, unit, loose))
        buf[m_start:m_end] = "\x00" * (m_end - m_start)

    def rest() -> str:
        return "".join(buf)

    for m in (*_CLAUSE_MENTION.finditer(text), *_CLAUSE_NUMBER.finditer(text)):
        buf[m.start():m.end()] = "\x00" * (m.end() - m.start())
    for m in _DATE_RE.finditer(rest()):
        if d := find_dates(m.group()):
            v = d[0].value
            take("date", (v.year, v.month, v.day), m.start(), m.end())
    for m in _SHORT_DATE.finditer(rest()):
        day, mon = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        if 1 <= int(day) <= 31:
            take("date", (None, _MONTHS[mon.lower()], int(day)), m.start(), m.end())
    for m in _PERCENT.finditer(rest()):
        take("percent", float(m.group(1)), m.start(), m.end())
    for m in _CLOCK.finditer(rest()):
        if m.group("noon"):
            take("time", 720 if m.group("noon").lower() == "noon" else 0, m.start(), m.end())
            continue
        if m.group("mil"):
            if int(m.group("mil")) < 2400:
                take("time", int(m.group("mil")[:2]) * 60 + int(m.group("mil")[2:]), m.start(), m.end())
            continue
        post, half = m.group("post") or "", " ".join(filter(None, (m.group("pre"), m.group("post"), m.group("tail"))))
        if not m.group("m") and (not post or re.match(r"h", post, re.I)):
            continue  # a bare number, or "48 hours"
        if m.group("sep") == "." and not (post or m.group("pre")):
            continue  # "3.30" may be a decimal
        h, mins = int(m.group("h")), int(m.group("m") or 0)
        pm, am = bool(_PM.search(half)), bool(_AM.search(half))
        if h > 24:
            continue
        if pm and h < 12:
            h += 12
        if am and h == 12:
            h = 0
        take("time", h * 60 + mins, m.start(), m.end(), loose=not pm and not am and 1 <= h <= 7 and not re.match(r"h", post, re.I)
             or bool(re.match(r"baje|बजे|o", post, re.I)) and not pm and not am and h <= 12)
    for a in find_money(rest().replace("\x00", "\x01")):
        take("money", float(a.value), a.start, a.end, text[a.start:a.end])
    for rx, number, unit in ((_DURATION, 1, 2), (_UNIT_FIRST, 2, 1)):
        for m in rx.finditer(rest()):
            name = next(k for k, u in _UNITS.items() if re.fullmatch(u, m.group(unit), re.I))
            v = float(m.group(number))
            name, v = {"years": ("months", v * 12), "weeks": ("days", v * 7)}.get(name, (name, v))
            take("duration", v, m.start(), m.end(), name)
    for m in _CODE.finditer(rest()):
        take("code", re.sub(r"\W", "", m.group()).lower(), m.start(), m.end())
    for m in _NUMBER.finditer(rest()):
        near = re.split(r"\d|[,;.()|]|\b(?:and|or|each|of|in)\b", text[m.end():m.end() + 45])[0]
        after = [w for w in tokens(near) if w not in STOPWORDS][:3]
        take("number", float(m.group().replace(",", "")), m.start(), m.end(), " ".join(after))
    return tuple(sorted(out, key=lambda f: f.start))


# ── The text of a source, cut into statements ────────────────────────

@dataclass
class Unit:
    text: str
    raw: str
    before: str = ""  # the lines above, which may hold the label or the table heading
    figures: tuple[Figure, ...] = field(default_factory=tuple)


_SPLIT = re.compile(r"\n+|;|।|(?<=/-)\.(?=\s)|(?<![\d\s](?=\.))(?<!\bRs)(?<!\brs)(?<!\bNo)(?<!\bno)(?<!\bM/s)(?<!\bi\.e)(?<!\bviz)(?<!\bcl)(?<!\bCl)\.(?=\s+[A-Zऀ-ॿ(\"\[]|\s*$)|(?<=\d)\.(?=\s+[A-Zऀ-ॿ(\"\[]|\s*$)|(?<=[:|-]\s[Nn]o)\.(?=\s+[A-Zऀ-ॿ])|(?<=\w\w\w)(?<!\b[Ii][Nn][Rr])\.(?=\s+\d+(?:\.\d+)+\s+[A-Zऀ-ॿ(])")
_CLAUSE_NUMBER = re.compile(r"^\s*\d+\.\d+(?=\s+[A-Zऀ-ॿ(])(?!\s+(?:Crore|Cr|Lakh|Lac|Percent|Per|Month|Year|Day|Week|करोड़|लाख|प्रतिशत|माह|वर्ष|दिन))|^\s*\d+\.\s*\(\d+\)(?=\s+[A-Zऀ-ॿ])")


def _pieces(text: str) -> list[str]:
    return [p.strip() for p in _SPLIT.split(text) if p and p.strip()]


def _lines(text: str) -> list[tuple[str, bool]]:
    """(statement, whether it ends only because its line does)."""
    out = []
    for line in filter(str.strip, text.split("\n")):
        parts = _pieces(line)
        ended = bool(re.search(r"[.;।:]\s*$", line))
        out += [(p, i == len(parts) - 1 and not ended) for i, p in enumerate(parts)]
    return out


@lru_cache(maxsize=256)
def units(text: str) -> tuple[Unit, ...]:
    out: list[Unit] = []
    lines = _lines(text)
    raws = [p for p, _ in lines]
    texts = [plain(r) for r in raws]
    for i, (raw, t) in enumerate(zip(raws, texts)):
        out.append(Unit(t, raw, " \n ".join(texts[max(0, i - 2):i]), figures(t)))
        # a sentence that the page breaks over two lines
        if i + 1 < len(raws) and lines[i][1] and "|" not in raw and re.search(r"[a-z,ऀ-ॿ]$", raw) and re.match(r"[a-z\d(ऀ-ॿ₹]|Rs", raws[i + 1]):
            joined = plain(f"{raw} {raws[i + 1]}")  # "last three" / "financial years"
            out.append(Unit(joined, f"{raw} {raws[i + 1]}", " \n ".join(texts[max(0, i - 2):i]), figures(joined)))
    return tuple(out)


def _meet(a: set[str], b: set[str]) -> int:
    """How many words of `a` are in `b`, give or take their endings (withdraw, withdrawal)."""
    return sum(1 for x in a if x in b or len(x) >= 5 and any(len(y) >= 5 and x[:5] == y[:5] for y in b))


_ENDING = re.compile(r"(?:ations?|ments?|ions?|ings?|ed|es|e|s|ly)$")


def same_word(a: str, b: str) -> bool:
    """One word, give or take its ending (sign, signed, signing)."""
    if a == b:
        return True
    x, y = _ENDING.sub("", a), _ENDING.sub("", b)
    return len(x) >= 3 and x == y or min(len(x), len(y)) >= 5 and (x.startswith(y) or y.startswith(x))


def _named(text: str) -> list[tuple[int, int, str]]:
    hits = [(m.start(), m.end(), name) for name, rx in _RX for m in rx.finditer(text)]
    # "tender fee opening ..." : the longest reading of the same words wins
    return sorted((h for h in hits if not any(o is not h and o[0] <= h[0] and h[1] <= o[1] and o[1] - o[0] > h[1] - h[0] for o in hits)))


def _per(text: str, fig: Figure) -> str | None:
    m = _PER.match(text[fig.end:fig.end + 60]) or _PER_BEFORE.search(text[:fig.start])
    return _PER_SAME.get(m.group(1).lower(), m.group(1).lower()) if m else None


def _bound(text: str, fig: Figure) -> str | None:
    near = re.split(r"[,;|]", text[max(0, fig.start - 45):fig.start])[-1]
    after = re.split(r"[,;|.]", text[fig.end:fig.end + 28])[0]
    zone = f"{near} # {after}"
    most, least = _AT_MOST.search(zone), _AT_LEAST.search(zone)
    if most and least:
        return "least" if re.search(r"not\s*(?:be\s*)?(?:less|below)|से\s*कम\s*(?:नहीं|न)", zone, re.I) else "most" if re.search(
            r"not\s*(?:be\s*)?(?:more|exceed)|से\s*अधिक\s*(?:नहीं|न)", zone, re.I) else None
    return "most" if most else "least" if least else None


# ── Does the source hold the figure at all? ──────────────────────────

_HAVE = re.compile(r"\byou(?:r|\s+(?:have|had|show|hold|own))\b|\bcompany\b|\bhas\b|\baapk|आपक|आपके", re.I)
_ASKED = re.compile(r"\b(?:need|require|must|ask|minimum)|चाहिए|chahiye", re.I)
_NEGATIVE = re.compile(r"(?<!\bs\.)(?<!\bsr\.)\bno\b(?!\s*[.:])(?!\s*\d)|\b(?:not|never|nor|neither|none|cannot|can't|won't|isn't|aren't|don't|doesn't|nahi|nahin|nahee|mat)\b"
                       r"|n't\b|नहीं|नही|(?<![ऀ-ॿ])ना?(?![ऀ-ॿ])", re.I)
_COMPARATOR = re.compile(r"\bnot\s*(?:be\s*)?(?:less|more|later|lower|greater|earlier|older|exceed\w*|below|above|beyond)\b(?:\s*than)?|\bnot\s*only\b"
                         r"|\bno\s*(?:less|more|later)\s*than|से\s*(?:कम|अधिक)\s*(?:नहीं|न)(?:\s*हो\S*)?", re.I)
_IN_PERCENT = re.compile(r"(?:%|percent(?:age)?|प्रतिशत)\s*\)?\s*[:|=-]+\s*$", re.I)


def _days(d: tuple) -> date | None:
    try:
        return date(*d) if d[0] else None
    except ValueError:
        return None


def _later(d: date, fig: Figure, sign: int) -> date | None:
    """The day a duration before or after another day."""
    if fig.unit == "days":
        return d + timedelta(days=sign * int(fig.value)) if fig.value < 20_000 else None
    if fig.unit == "months" and fig.value == int(fig.value) and fig.value < 600:
        at = d.year * 12 + d.month - 1 + sign * int(fig.value)
        try:
            return date(at // 12, at % 12 + 1, d.day)
        except ValueError:
            return None
    return None


def _computed(fig: Figure, near: list[Figure], stated: list[Figure]) -> bool:
    """
    A sum that can be done again from the figures of the source, with at least one of them shown beside the result:
    a share of an amount, an amount plus or minus a share, two counts added, a day so many days after another.
    """
    near = [f for f in near if f is not fig and any(f.same(s) for s in stated)]
    if fig.kind in ("money", "number"):
        def equal(x: float) -> bool:
            return _same_money(fig.value, x, fig.unit) if fig.kind == "money" else abs(fig.value - x) < 0.01
        for shown, rest in ((near, stated), (stated, near)):
            for p in (f for f in shown if f.kind == "percent"):
                for b in (f.value for f in rest if f.kind == fig.kind):
                    if fig.kind == "number" and fig.value > 1 and abs(fig.value - b * p.value / 100) < 1 and fig.value == int(fig.value):
                        return True  # 40% of 62 workers is "about 25"
                    if any(equal(x) for x in (b * p.value / 100, b * (1 + p.value / 100), b * (1 - p.value / 100))):
                        return True
        both = [f.value for f in near if f.kind == fig.kind]
        return any(equal(a + b) or equal(abs(a - b)) for i, a in enumerate(both) for b in both[i + 1:])
    if fig.kind == "percent":
        sizes = [[f.value for f in group if f.kind == "money" and f.value] for group in (near, stated)]
        return any(abs(100 * a / b - fig.value) < 0.05 for x, y in (sizes, sizes[::-1]) for a in x for b in y if a != b)
    if fig.kind in ("date", "duration"):
        spans = [(d, near_d) for near_d, group in ((True, near), (False, stated)) for d in group]
        dates = [(v, n) for f, n in spans if f.kind == "date" and (v := _days(f.value))]
        if fig.kind == "duration":
            return any((n1 or n2) and any(_later(a, fig, s) == b for s in (1, -1)) for a, n1 in dates for b, n2 in dates)
        want = fig.value
        return any((n1 or n2) and (x := _later(d, f, s)) and (x.month, x.day) == want[1:] and want[0] in (None, x.year)
                   for d, n1 in dates for f, n2 in spans if f.kind == "duration" for s in (1, -1))
    return False


def _stands(fig: Figure, text: str, figs: tuple[Figure, ...], stated: list[tuple[Unit, Figure]], whole: str,
            before: tuple[Figure, ...] = ()) -> str:
    """"yes": the source holds this figure in this unit; "calc": it follows from its figures; "unsure"; or "no"."""
    same = [(u, o) for u, o in stated if fig.same(o)]
    if not same and fig.kind == "money":
        scale = header_scale(whole)
        same = [(u, o) for u, o in stated if o.kind == "number" and (
            _same_money(fig.value, o.value, fig.unit) or scale > 1 and _same_money(fig.value, o.value * scale, fig.unit))]
    if not same and fig.kind == "percent":
        same = [(u, o) for u, o in stated if o.kind == "number" and o.value == fig.value and _IN_PERCENT.search(u.text[:o.start])]
    if same:
        rate = _per(text, fig) if fig.kind in ("money", "percent") else None
        rates = {_per(u.text, o) for u, o in same}
        return "no" if rate and None not in rates and rate not in rates else "unsure" if rate and rate not in rates else "yes"
    if fig.kind == "code":
        return "yes" if re.sub(r"\W", "", fig.value) in re.sub(r"\W", "", whole.lower()) else "unsure"
    if fig.kind == "duration" and fig.unit in ("days", "months"):  # "one month" for 30 days: near enough not to call it wrong
        low, high = (28, 31) if fig.unit == "months" else (1 / 31, 1 / 28)
        if any(o.kind == "duration" and o.unit in ("days", "months") and o.unit != fig.unit and fig.value * low <= o.value <= fig.value * high
               for _, o in stated):
            return "unsure"
    if fig.kind == "duration" and any(o.kind == "duration" and _hours(o) == _hours(fig) for _, o in stated):
        return "yes"
    if _computed(fig, [*figs, *before], [o for _, o in stated]):
        return "calc"
    if fig.kind == "number":
        if any(o.value == fig.value for _, o in stated if o.kind in ("duration", "percent")):
            return "unsure"  # "3" of something else
        counted = set(fig.unit.split())
        rival = any(o.kind == "number" and _meet(counted, set(o.unit.split())) for _, o in stated)
        return "no" if rival or fig.value > 12 else "unsure"  # "both envelopes", "three ways to pay" count the text itself
    return "no"


def _hours(fig: Figure) -> tuple[str, float]:
    return ("hours", fig.value * 24) if fig.unit == "days" else (fig.unit, fig.value)


# ── Is it nearly the tender's own sentence? ──────────────────────────

# Words that change what a sentence means. A claim and the tender's sentence must carry the same ones.
_TURNS: tuple[tuple[str, re.Pattern], ...] = tuple((name, re.compile(rx, re.I)) for name, rx in (
    ("only", r"\bonly\b|\bsolely\b|\bhi\b|(?<![ऀ-ॿ])ही(?![ऀ-ॿ])|केवल|\bsirf\b|मात्र"),
    ("if", r"\bif\b|\bunless\b|\bprovided\b|\bsubject\s*to\b|\bin\s*(?:the\s*)?case\b|\bwhere\b|\bwhen\b|\bagar\b|यदि|अगर|बशर्ते|दशा\s*में|\bliable\b"),
    ("except", r"\bexcept|\bexclud|\bexclusive|\bother\s*than|\bbarring|\bchhod|छोड़|अलावा|सिवाय|रहित|को\s*छोड़"),
    ("incl", r"\bincluding\b|\binclu(?:sive|ded?s?)\b|सहित|शामिल|\bshamil|\bmilakar|मिलाकर"),
    ("without", r"\bwithout\b|\bnot\s*accompan|बिना|\bbina\b"),
    ("later", r"\bwhichever\s*(?:is\s*|comes\s*)?(?:the\s*)?(?:later|more|higher)|\blatest\b"), ("earlier", r"\bwhichever\s*(?:is\s*|comes\s*)?(?:the\s*)?(?:earlier|less|lower)|\bearliest\b"),
    ("or", r"\bor\b|अथवा|(?<![ऀ-ॿ])या(?![ऀ-ॿ])|\bya\b|\beither\b"), ("may", r"\bmay\b|\bcan\b|\boptional|\bliberty|\bsak[at]|सकत"),
    ("half", r"\bhalf\b|\bpart\b|\bpartly\b|\bbalance\b|\brest\b|\bremaining\b|\bentire\b|\bwhole\b|\bfull\b"),
    ("refuse", r"\bprohibit|\bbarred|\bdebar|\bforbid|\bdisallow|\breject|\bdisqualif|\binadmissible|\binvalid\b|\bineligible|\brefus|\bnon-?\s*responsive|\bignored\b"
               r"|वर्जित|निषिद्ध|प्रतिबंध|अमान्य|अस्वीकार|अस्वीकृत|निरस्त|अपात्र|\bradd\b"),
    ("relief", r"\bexempt|\bwaive|\brelax|\bfree\b|\bnil\b|छूट|मुक्त|\bchhoo?t\b|\bchhut\b|\bmaaf\b|माफ"),
    ("refund", r"\brefund|\breturn|\breleas|वापस|\bwapas|लौटा"), ("forfeit", r"\bforfeit|\blose\b|जब्त|ज़ब्त"),
    ("non", r"\bnon\b|अप्रतिदेय|गैर"), ("before", r"\bbefore\b|\bprior\b|\bbeyond\b|\bpreceding\b|पूर्व|पहले|\bpehle"), ("after", r"\bafter\b|\bfollowing\b|\bfrom\b|\bsince\b|बाद|\bbaad\b|(?<![ऀ-ॿ])से(?![ऀ-ॿ])"),
    ("each", r"\beach\b|\bevery\b|\bper\b|प्रति|प्रत्येक"), ("average", r"\baverage|औसत"),
    ("approx", r"\babout\b|\bapprox|\brough|लगभग"),
))
_PARTIES: tuple[tuple[str, re.Pattern], ...] = tuple((name, re.compile(rx, re.I)) for name, rx in (
    ("you", r"\byou(?:r|rs|rself)?\b|\bbidders?\b|\btenderers?\b|\bcontractors?\b|\bapplicants?\b|\bagenc(?:y|ies)\b|\bsuppliers?\b|\bsellers?\b|\bfirms?\b|ठेकेदार|निविदादाता|बोलीदाता|\baap(?:ko|k[aei])?\b|आप"),
    ("buyer", r"\bdepartment|\bemployer|\brailway|\bauthorit(?:y|ies)\b|\bgovernment|\bpurchaser|\bbuyer|\bclient|\bowner\b|\bcorporation\b|विभाग"),
    ("officer", r"\bengineer|\bofficer|\bmanager|\bcommissioner|\bmagistrate|अभियंता|अधिकारी"), ("bank", r"\bbank(?:er)?'?s?\b(?!\s*guarantee)|बैंक"),
    ("accountant", r"\baccountant|\bauditor"), ("oem", r"\boems?\b|\bmanufacturer"),
))
_FILLER = frozenset("must need needed required requirement give given furnish submit submitted get pay paid payable amount value tender bid work set total number "
                    "counted reckoned rupee rs inr lakh lac crore karna karni karne chahiye dena kitna rupaye".split())


def _found(table: tuple[tuple[str, re.Pattern], ...], text: str) -> set[str]:
    return {name for name, rx in table if rx.search(text)}


def _turns(text: str) -> int:
    return len(_NEGATIVE.findall(_COMPARATOR.sub(" ", text)))


def _turned(text: str) -> bool:
    return _turns(text) % 2 == 1


def _bare(text: str, figs: tuple[Figure, ...]) -> str:
    out = list(text)
    for f in figs:
        out[f.start:f.end] = " " * (f.end - f.start)
    return "".join(out)


def _content(text: str) -> list[str]:
    return [t for t in tokens(text) if t not in STOPWORDS and len(t) > 1]


def _own_words(text: str, unit: Unit) -> bool:
    """Everything the claim says stands in this one sentence, in any order, and the sentence says nothing more that would change it."""
    figs = figures(text)
    pairs = [next((o for o in unit.figures if f.same(o) and _per(text, f) == _per(unit.text, o) and _same_bound(text, f, unit.text, o)), None) for f in figs]
    if None in pairs or not (figs or _content(text)):
        return False
    if any(_bound(unit.text, o) and o.kind not in ("date", "time") and not any(o.same(f) for f in figs) for o in unit.figures):
        return False  # "5%, not exceeding Rs. 10 lakh" without its limit
    said, stated = (_SINCE_DATE.sub(" from ", t) for t in (_bare(text, figs), re.sub(r"\W*\bor\W*$", " ", _bare(unit.text, unit.figures))))  # "(i) ..., or" of a list
    if not {"emd", "pbg", "sd"} & {n for _, _, n in _named(f"{said} {stated}")}:  # a bill is released, that is paid; a deposit is released, that is given back
        said, stated = (_RELEASED.sub("paid", t) for t in (said, stated))
    if _turns(said) != _turns(stated) or _turns(stated) and re.search(r"\b(?:who|whose|which|that)\b", stated, re.I):
        return False  # "those who are not registered are eligible": which part is it that is denied?
    if _found(_TURNS, said) != _found(_TURNS, stated):
        return False
    if _found(tuple(_AUDIENCE), said) != _found(tuple(_AUDIENCE), stated) or _found(_PARTIES, stated) - _found(_PARTIES, said) - {"you"}:
        return False
    mine, theirs = _named(said), _named(stated)
    timed = any(f.kind in ("date", "time") for f in (*figs, *unit.figures))
    both_pay = all(re.search(r"\bpa(?:y|id|yable|yment)\b", t, re.I) for t in (said, stated))
    if len({frozenset(n for s, e, n in names if (timed or n != "closing" or not _HANDS_IN.match(t[s:e])) and not (both_pay and n == "payment"))
            for t, names in ((said, mine), (stated, theirs))}) > 1:
        return False
    you = {t for m in _PARTIES[0][1].finditer(said) for t in _content(m.group())}
    if any(w not in _FILLER and w not in you for w in _unmatched(said, mine, stated, theirs)):
        return False
    have = set(_content(stated)) - _FILLER
    if 2 * len(set(_unmatched(stated, theirs, said, mine)) - _FILLER) > len(have):
        return False  # most of the tender's sentence is not in the claim: something was left out
    kinds, told = ([f.kind for i, f in enumerate(of) if f.kind != "code" and not any(f.same(o) for o in of[:i])] for of in (unit.figures, figs))  # "5% (five percent)" is one
    if len(kinds) != len(set(kinds)) or len(_found(_PARTIES, stated)) > 1:  # which figure goes with which word, who does what
        return len(kinds) == len(told) and (_in_order(text, unit.text) or _in_parts(text, figs, unit))
    return True


_SINCE_DATE = re.compile(r"(?:\bfrom|\bafter|\bof|\bwithin\s+of)\s+(?:the\s+)?date\s+of\s+(?:the\s+)?(?:issue\s+of\s+)?|(?<=\bwithin)\s+of\b", re.I)  # "15 days of the award"
_RELEASED = re.compile(r"\breleased\b", re.I)
_ALIKE = {"cut": "deduct", "deducted": "deduct", "yearly": "annual", "finished": "complet", "finish": "complet", "completed": "complet"}
_HANDS_IN = re.compile(r"submit|hand|send|upload|receiv", re.I)  # what is done with any paper; it is about the deadline only beside a date


def _same_bound(a: str, f: Figure, b: str, o: Figure) -> bool:
    """A day is a limit by itself: "by 3 PM on 14 October" and "14.10.2026 up to 15:00"."""
    return f.kind in ("date", "time") or _bound(a, f) == _bound(b, o)


def _unmatched(text: str, names: list[tuple[int, int, str]], other: str, others: list[tuple[int, int, str]]) -> list[str]:
    """The words of a text the other one lacks, both as a word and as a name of the same thing ("EMD", "earnest money deposit")."""
    there, shared = _content(other), {n for _, _, n in others}
    out = list(text)
    for s, e, n in names:
        if n in shared:
            while e < len(text) and text[e].isalnum():
                e += 1
            out[s:e] = " " * (e - s)
    return [w for w in _content("".join(out)) if not any(same_word(w, x) or _meet({w}, {x}) or _ALIKE.get(w, w) == _ALIKE.get(x, x) for x in there)]


_PARTS = re.compile(r"[,;]\s|\band\b|\bor\b|\bतथा\b|और|एवं|अथवा", re.I)


def _in_parts(text: str, figs: tuple[Figure, ...], unit: Unit) -> bool:
    """
    "20% after installation and 80% on delivery" for "80% on delivery and 20% after installation": each figure keeps the
    words that only its own part of the tender's sentence has, and none of another part's.
    """
    def parts(t: str, own: tuple[Figure, ...]) -> list[tuple[list[Figure], set[str]]]:
        edges = [0, *(m.start() for m in _PARTS.finditer(t) if not any(f.start <= m.start() < f.end for f in own)), len(t)]
        cut = [([f for f in own if a <= f.start < b], set(_content(_bare(t, own)[a:b])) - _FILLER) for a, b in zip(edges, edges[1:])]
        return [c for c in cut if c[0] or c[1]]
    mine, theirs = parts(text, figs), parts(unit.text, unit.figures)
    if len(_found(_PARTIES, unit.text)) > 1 or len(mine) != len(theirs) or any(len(f) != 1 for f, _ in (*mine, *theirs)):
        return False
    for (f,), words in mine:
        home = [w for (o,), w in theirs if f.same(o)]
        if len(home) != 1:
            return False
        rest = set().union(*(w for (o,), w in theirs if not f.same(o)))
        special = {w for w in home[0] if not _meet({w}, rest)}
        if not special or not _meet(special, words) or _meet({w for w in rest if not _meet({w}, home[0])}, words):
            return False
    return True


def _in_order(text: str, source: str) -> bool:
    have, at = _content(source), 0
    for w in (w for w in _content(text) if w not in _FILLER):
        nxt = next((i for i in range(at, len(have)) if _meet({w}, {have[i]})), None)
        if nxt is None:
            if _meet({w}, set(have)):
                return False
        else:
            at = nxt + 1
    return True


def has_subject(text: str) -> bool:
    return bool(_named(plain(text)))


# ── The whole sentence ───────────────────────────────────────────────

@dataclass
class Review:
    level: str  # "no": a figure the source does not hold | "open" | "close": nearly the tender's own sentence
    support: list[str] = field(default_factory=list)  # the source's statement nearest to the claim, one per source
    delicate: bool = False  # a yes/no, a party or a condition: worth a second reading even when it is close


_VERDICT = re.compile(r"(?<!\bif )\b(?:eligible|compliant|qualif(?:y|ied|ies))\b", re.I)
_YOU = re.compile(r"\b(?:you|your|company|aap|aapk[aei])\b|आप", re.I)


def _against_own_verdict(text: str, own: list[str]) -> bool:
    """"You are eligible" when the check this company paid for says it is not. That verdict is ours, not the tender's."""
    result = next((m.group(1).upper() for t in own if (m := re.search(r"eligibility check:\s*(NOT_ELIGIBLE|ELIGIBLE)\b", t, re.I))), None)
    if not result or not _YOU.search(text) or not (m := _VERDICT.search(text)) or "?" in text:
        return False
    return (_turned(text[:m.end()]) or bool(re.search(r"\bnon\W*$", text[:m.start()], re.I))) != (result == "NOT_ELIGIBLE")


def review(sentence: str, sources: list[tuple[str, str | None]], question: str = "", own: list[str] | None = None,
           before: str = "") -> Review:
    """
    One sentence against the (text, clause reference) pairs it cites. `own`: what is known about the asker's company; it
    backs only words about the company ("you have ..."), never what the tender asks for. `before`: the sentence before
    it, whose figures a sum may use ("40% of 62 workers. That is about 25.").
    """
    text = plain(sentence).strip()
    if not re.search(r"\w", text):
        return Review("close")
    cut = [units(t) for t, _ in sources]
    whole = "\n".join(t for t, _ in sources)
    stated = [(u, f) for src in cut for u in src for f in u.figures]
    mine = [f for t in own or [] for f in figures(plain(t.replace("_", " ")))]
    figs, asked = figures(text), figures(plain(question))
    for fig in figs:
        if fig.kind == "number" and fig.start == 0 and re.match(r"\s*[.)]", text[fig.end:]):
            continue  # "1." of a list
        if _stands(fig, text, figs, stated, whole, figures(plain(before))) != "no":
            continue
        if any(fig.same(o) for o in mine) and _HAVE.search(text[:fig.start]) and not _ASKED.search(re.split(r"\bbut\b|,", text[:fig.start])[-1]):
            continue
        if any(fig.same(q) for q in asked) and _NEGATIVE.search(text):
            continue  # "no, it is not Rs. 50 lakh"
        return Review("no")
    if _against_own_verdict(text, own or []):
        return Review("no")
    words, asked_for = set(_content(_bare(text, figs))), set(_content(plain(question)))
    subjects = {n for _, _, n in _named(f"{text} {plain(question)}")}  # also what joins a Hindi answer to an English page

    def nearness(u: Unit) -> float:
        held = sum(any(f.same(o) for o in u.figures) for f in figs)
        there = set(_content(u.text))
        return (2 * held / max(1, len(figs)) + _meet(words, there) / max(1, len(words)) + 0.2 * _meet(asked_for, there) / max(1, len(asked_for))
                + 0.4 * len(subjects & {n for _, _, n in _named(u.text)}) / max(1, len(subjects)))

    best = [max(src, key=nearness) for src in cut if src]
    support = [u.raw for u in best if nearness(u) >= 0.15]  # to compare with, not a proof
    delicate = bool(_turned(text) or _found(_TURNS, text) - {"after", "average", "each"} or _found(_PARTIES, text) - {"you"} or _found(tuple(_AUDIENCE), text))
    known = {r for t, c in sources for r in (*find_clause_headings(t), *refs_in(t), *filter(None, (norm_ref(c),)))}
    close = all(r in known for r in refs_in(text)) and next((u for src in cut for u in src if _own_words(text, u)), None)
    return Review("close", [close.raw], delicate) if close else Review("open", support, delicate)


# ── What the second reader may not wave through ──────────────────────

_OPPOSITES = (("earlier", "later"), ("incl", "except"), ("refund", "forfeit"))
_ANSWERED_NO = re.compile(r"[:|]\s*(?:no|nil|नहीं)\b", re.I)


_OR_NOT = re.compile(r"\bor\s*not\b|\bya\s*(?:nahi|nahin|na)\b|या\s*(?:नहीं|न)(?![ऀ-ॿ])", re.I)  # "whether it is paid or not" denies nothing


def _denies(text: str, turns: set[str]) -> bool:
    text = _OR_NOT.sub(" ", text)
    return bool({"refuse", "non", "without", "except"} & turns or _NEGATIVE.search(_COMPARATOR.sub(" ", text)) or _ANSWERED_NO.search(text))


def objection(sentence: str, proof: str, sources: list[str] | None = None) -> str | None:
    """Why the words offered as proof cannot prove the sentence, as far as code can tell. None: nothing found."""
    text, shown = re.sub(r"^\W*(?:yes|no)\b[\s.,:;]*", "", plain(sentence), flags=re.I), plain(proof)
    figs, held = figures(text), figures(shown)
    unit, whole = Unit(shown, proof, "", held), "\n".join(sources or [proof])
    stated = [(u, f) for t in sources or [] for u in units(t) for f in u.figures]
    said, there = _found(_TURNS, text), _found(_TURNS, shown)
    denied = _denies(text, said), _denies(shown, there)
    for fig in figs:
        if _stands(fig, text, figs, [(unit, o) for o in held], shown) == "no" and _stands(fig, text, figs, stated, whole) == "yes":
            return "figure"  # the source holds it, but not in the words that are said to prove it
        same = [o for o in held if fig.same(o)]
        if len(same) == 1 and not any(denied) and {_bound(text, fig), _bound(shown, same[0])} == {"most", "least"}:
            return "limit"
    for a, b in _OPPOSITES:
        if {a, b} & said and {a, b} & there and not {a, b} & said & there:
            return "opposite"
    if denied[0] != denied[1] and not {"only", "if", "relief"} & (said | there):
        return "negation"
    return None
