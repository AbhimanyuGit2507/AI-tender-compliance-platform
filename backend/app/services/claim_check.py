"""
Does the cited text say what a sentence of an answer says? No AI.

A sentence is compared with the source it cites in two ways:
  - figures: every date, clock time, amount, percentage, duration and count must stand in the source, in the same unit
    and about the same thing (opening is not closing, turnover is not net worth, an MSE's relief is not everyone's rule)
  - yes or no: allowed / exempt / required / refundable ... must not be turned round
Numbers in words and in Hindi or Hinglish count too. The verdict is "ok", "weak" (nothing contradicts it, but the
source does not plainly say it) or "bad". What cannot be compared (free wording without a figure or a yes/no) is not
judged here; that is why every answer also shows the quoted words.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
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

_D, _M, _P, _T, _C = "date", "money", "percent", "duration", "count"
_CONCEPTS: tuple[tuple[str, str, str], ...] = (
    ("opening", _D, r"\bopen(?:ed|ing|s)?\b|\bunseal|\bkhul|\bkhol|खुल|खोल"),
    ("closing", _D, r"\bsubmi(?:t|ssion)|\breceipt\s*of|\breceiv|\bclos(?:e|es|ing|ure)\b|\bdue\s*date|\b(?:last|end|final)\s*(?:date|day)|\bdeadline|\bupload|\bhand(?:ed)?\s*(?:in|over)|\bsend\b|\breach\b|जमा|प्रस्तुत|अंतिम|आखिरी|\bjama|\bantim|\baakh?iri|\bakhri|\blast\s*(?:tareekh|tarikh)"),
    ("prebid", _D, r"pre-?\s*bid|\bmeeting|\bconference|बैठक|प्री\s*-?\s*बिड"),
    ("sale", _D, r"\bdownload|\bsale\b|\bsold\b|\bissue[ds]?\b|\bpublish|\bpublication|विक्रय|बिक्री|डाउनलोड|प्रकाशन|\bbikri"),
    ("queries", _D, r"\bquer(?:y|ies)|\bclarification|\bquestions?\b|स्पष्टीकरण|पूछताछ|\bsawaal"),
    ("start", _D, r"\bstart|\bcommenc|\bbegin|प्रारंभ|शुरू|\bshuru"),
    ("aside", _D, r"hard\s*cop|\bphysical|\boriginals?\b|हार्ड\s*कॉपी"),
    ("visit", _D, r"site\s*visit|\binspection|स्थल\s*निरीक्षण"),
    ("validity", _D + _T, r"\bvalid|वैध|मान्य\s*रह|\b(?:keep|kept|remain|hold)\b[^.;]{0,30}\bopen\b|\bvaidh"),
    ("completion", _D + _T, r"\bcomplet(?:e|ion|ing)\b|\bperiod\s*of\s*(?:contract|work)|\bcontract\s*period|\btime\s*(?:allowed|limit)|\bfinish|\bexecution\s*period|\bcompleted\s*(?:in|within)|पूर्णता|कार्य\s*अवधि|पूर्ण\s*कर|कार्य\s*पूर्ण|पूरा\s*कर|\bpoora\s*kar|\bpura\s*kar"),
    ("validity", _T, r"\b(?:runs?|lasts)\b|\b(?:holds?|held|stays?|remains?)\s+(?:\w+\s+)?for\b"),
    ("completion", _T, r"(?<!\bof )(?<!\bon )(?<!\bafter )(?<!\bfrom )(?<!\bagainst )(?<!\bupon )\b(?:deliver(?:y|ed)?|suppl(?:y|ied))\b|डिलीवरी|आपूर्ति"),
    ("dlp", _M + _P + _T, r"defects?\s*liabilit|\bdlp\b|\bmaintenance|\bwarranty|\bguarantee\s*period|दोष\s*दायित्व|रखरखाव|वारंटी|\bdefects?\b"),
    ("emd", _M + _P + _T, r"\be\.?\s?m\.?\s?d\b|\bearnest|\bbid\s*security|बयाना|धरोहर|अमानत|अग्रिम\s*धन|ईएमडी|\bbayana"),
    ("pbg", _M + _P + _T, r"\bguarantee\s*for\s*performance|\bperformance\s*(?:bank\s*)?(?:security|guarantee)|\be?-?pbg\b|\bpbg|निष्पादन\s*(?:गारंटी|सुरक्षा|प्रतिभूति)|परफॉर्मेंस"),
    ("sd", _M + _P, r"\bsecurity\s*deposit|\bretention|\bs\.?d\.?\b|सुरक्षा\s*(?:जमा|निधि|राशि)"),
    ("fee", _M, r"\b(?:tender|bid|document|form|processing|registration)\s*(?:document\s*)?(?:fees?|cost|charges?)\b|\bfees?\b|\bcost\s*of\s*(?:the\s*)?(?:tender|bid)\s*(?:document|form|paper)|शुल्क|फीस"),
    ("estimate", _M, r"\bestimat|\badvertised\s*(?:cost|value)|\btender\s*value|\bproject\s*cost|\bput\s*to\s*tender|\bcost\s*of\s*(?:the\s*)?work|अनुमानित|प्राक्कलित|लागत|\blaagat"),
    ("turnover", _M + _P + _T, r"\bturn\s*-?\s*over|टर्न\s*ओवर|कारोबार|\bsales\s*revenue"),
    ("networth", _M + _P, r"\bnet\s*-?\s*worth|नेट\s*वर्थ|निवल\s*(?:मूल्य|संपत्ति)"),
    ("solvency", _M + _P, r"\bsolvenc|सॉल्वेंसी|शोधन\s*क्षमता|हैसियत"),
    ("working_capital", _M + _P, r"\bworking\s*capital|\bliquid\s*asset|\bline\s*of\s*credit|\bcredit\s*facilit|कार्यशील\s*पूंजी"),
    ("capacity", _M + _P, r"\bbid(?:ding)?\s*capacity|बोली\s*क्षमता"),
    ("similar", _M + _P + _T + _C, r"\bsimilar|\bexperience|\bworks?\s*(?:of|costing|worth)|समान|समरूप|अनुभव|\banubhav"),
    ("on_delivery", _P, r"\b(?:on|against|after|upon|before)\s+(?:\w+\s+)?(?:deliver|suppl|dispatch|receipt\s*of\s*(?:goods|material))"),
    ("on_installation", _P, r"\b(?:on|against|after|upon|before)\s+(?:\w+\s+){0,2}?(?:install|commission|erection)"),
    ("on_completion", _P, r"\b(?:on|against|after|upon)\s+(?:\w+\s+){0,2}?(?:completion|handing\s*over|final\s*bill)"),
    ("ld", _M + _P + _T, r"\bliquidated|\bpenalt|\bdelay|\blate\s*completion|\bl\.?d\.?\b|\bcompensation|जुर्माना|विलंब|विलम्ब|देरी|\bjurmana|\bderi\b"),
    ("payment", _M + _P + _T, r"\bpa(?:yment|id)\s*(?:of\s*)?(?:bills?|within|terms)|\bbills?\b|\bpayments?\b|\breleas|भुगतान|\bbhugtan|बिल"),
    ("advance", _M + _P, r"\bmobili[sz]ation|\badvance\b"),
    ("refund", _T, r"\brefund|\breturn(?:ed)?\b|\b(?:gets?|comes?|given?|paid)\b[^.;]{0,20}\bback\b|वापस|\bwapas|लौटा"),
    ("insurance", _M + _P, r"\binsur|बीमा"),
    ("tax", _P + _M, r"\bgst\b|\btds\b|\btax|\bcess\b|जीएसटी|कर\s*(?:की\s*)?दर"),
    ("interest", _P, r"\binterest\b|ब्याज|\bbyaa?j"),
    ("sublet", _P + _C, r"\bsub-?\s*(?:let|contract)|उप-?\s*(?:ठेक|संविदा)"),
    ("agreement", _D + _T, r"\bagreement|\bletter\s*of\s*(?:award|acceptance)|\bloa\b|अनुबंध"),
    # only for yes/no statements
    ("jv", "", r"\bjoint\s*ventures?|\bj\.?\s?v\.?s?\b|संयुक्त\s*उद्यम|संयुक्त\s*उपक्रम|जेवी"),
    ("consortium", "", r"\bconsorti|कंसोर्टियम|\bassociation\s*of\s*persons"),
    ("variation", "", r"\bprice\s*(?:variation|escalation|adjustment)|\bescalation|मूल्य\s*(?:वृद्धि|समायोजन)"),
    ("partial", "", r"\bpartial|\bpart\s*(?:bid|quot|suppl)|आंशिक"),
    ("conditional", "", r"\bconditional|\bdeviation|सशर्त"),
    ("alternative", "", r"\balternat"),
    ("foreign", "", r"\bforeign|\bglobal|विदेशी"),
    ("arbitration", "", r"\barbitrat|मध्यस्थ"),
    ("startup", "", r"\bstart\s*-?\s*ups?\b|स्टार्ट\s*-?\s*अप"),
    ("without", "", r"\bwithout\b|\bnot\s*accompan|\bके\s*बिना|\bbina\b|बिना"),
)
_RX = [(name, kinds, re.compile(rx, re.I)) for name, kinds, rx in _CONCEPTS]
_AUDIENCE = [(name, re.compile(rx, re.I)) for name, rx in (
    ("mse", r"\bmses?\b|\bmsmes?\b|\bmicro\b|\bsmall\s*(?:and|&|enterprise|scale)|\bnsic\b|\budyam|सूक्ष्म|लघु|एमएसएमई"),
    ("startup", r"\bstart\s*-?\s*ups?\b|स्टार्ट\s*-?\s*अप"), ("scst", r"\bsc\s*/?\s*st\b|scheduled\s*(?:caste|tribe)|अनुसूचित"),
    ("oem", r"\boems?\b|\bmanufacturer"), ("women", r"\bwom[ae]n\b|महिला"), ("lead", r"\blead\s*(?:member|partner)"), ("member", r"\b(?:other|each|any)\s*(?:member|partner)"))]
_LOT = re.compile(r"\b(?:group|lot|package|schedule|part|cover|envelope)\s*(?:no\.?\s*)?[-:(]?\s*([A-Z]|\d{1,3}|[ivx]+)\b", re.I)
_JOIN = re.compile(r"[,;:|]|\b(?:and|while|whereas|but|aur)\b|और|तथा|एवं", re.I)
_PLAIN_LINK = re.compile(r"(?:[\s:|()₹.=@-]|of|is|was|at|for|the|a|amount|value|shall|will|be|equal|to|rs|inr|worth|की|का|है|राशि|hai|ka|ki)*", re.I)
_AT_LEAST = re.compile(r"\bat\s*-?least|\bminimum|\bnot\s*(?:be\s*)?(?:less|lower|below)|\bor\s*(?:more|above)|\bno\s*less|\bmore\s*than|\bexceed(?:s|ing)?\b|\babove\b|कम\s*से\s*कम|न्यूनतम|से\s*कम\s*(?:नहीं|न)|\bkam\s*se\s*kam|\bnot\s*fall\s*below", re.I)
_AT_MOST = re.compile(r"\bat\s*-?most|\bmaximum|\bmax\b|\bnot\s*(?:be\s*)?(?:more|greater|exceed)|\bnot\s*exceed|\bno\s*more|\bup\s*-?to\b|\bless\s*than|\bbelow\b|\bcapped|\blimit(?:ed)?\s*to|\bsubject\s*to\s*a\s*(?:max|limit)|\bceiling|अधिकतम|से\s*अधिक\s*(?:नहीं|न)|\bzyada\s*se\s*zyada|\badhiktam", re.I)
_PER = re.compile(r"^\W{0,3}(?:of\s+[\w\s]{0,30}?)?(?:per|/|for\s*(?:each|every)|every|each|a|प्रति|prati|har)\s*(?:(?:complete|completed|calendar)\s*)?(day|week|month|year|annum|din|hafte|mahine|saal|दिन|सप्ताह|माह|वर्ष|lot|member|bill)", re.I)
_PER_BEFORE = re.compile(r"(?:प्रति|prati|har|per)\s*(din|hafte|hafta|saptah|mahine|saal|दिन|सप्ताह|हफ्ते|माह|महीने|वर्ष|day|week|month|year)[^\d,;.]{0,12}$", re.I)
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
_DURATION = re.compile(rf"(?<![\w.,/])(\d+(?:\.\d+)?)\s*(?:\(\s*\d+(?:\.\d+)?\s*\)\s*)?[-–]?\s*\(?\s*{_BETWEEN}({_ANY_UNIT})(?![a-zऀ-ॿ])", re.I)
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


_SPLIT = re.compile(r"\n+|;|।|(?<![\d\s](?=\.))(?<!\bRs)(?<!\brs)(?<!\bNo)(?<!\bno)(?<!\bM/s)(?<!\bi\.e)(?<!\bviz)(?<!\bcl)(?<!\bCl)\.(?=\s+[A-Zऀ-ॿ(\"\[]|\s*$)|(?<=\d)\.(?=\s+[A-Zऀ-ॿ(\"\[]|\s*$)|(?<=[:|-]\s[Nn]o)\.(?=\s+[A-Zऀ-ॿ])|(?<=\w\w\w)(?<!\b[Ii][Nn][Rr])\.(?=\s+\d+(?:\.\d+)+\s+[A-Zऀ-ॿ(])")
_CLAUSE_NUMBER = re.compile(r"^\s*\d+\.\d+(?=\s+[A-Zऀ-ॿ(])(?!\s+(?:Crore|Cr|Lakh|Lac|Percent|Per|Month|Year|Day|Week|करोड़|लाख|प्रतिशत|माह|वर्ष|दिन))")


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


_KIND_OF = {"date": _D, "time": _D, "money": _M, "percent": _P, "duration": _T, "number": _C}


def _named(text: str, kinds: str | None = None) -> list[tuple[int, int, str]]:
    hits = [(m.start(), m.end(), name) for name, ks, rx in _RX if (kinds is None or kinds in ks) for m in rx.finditer(text)]
    # "tender fee opening ..." : the longest reading of the same words wins
    return sorted((h for h in hits if not any(o is not h and o[0] <= h[0] and h[1] <= o[1] and o[1] - o[0] > h[1] - h[0] for o in hits)))


def _segment(text: str, fig: Figure, figs: tuple[Figure, ...]) -> tuple[int, int]:
    """The words around a figure that no other figure of its kind claims."""
    group = ("date", "time") if fig.kind in ("date", "time") else (fig.kind,)
    left = max((f.end for f in figs if f.kind in group and f.end <= fig.start and not (fig.kind != f.kind)), default=0)
    right = min((f.start for f in figs if f.kind in group and f.start >= fig.end and f.kind == fig.kind), default=len(text))
    return left, right


def about(text: str, fig: Figure, figs: tuple[Figure, ...]) -> tuple[str | None, set[str]]:
    """(what the figure is about, every subject named around it)."""
    kinds = _KIND_OF.get(fig.kind)
    if kinds is None:
        return None, set()
    left, right = _segment(text, fig, figs)
    best: tuple[float, str] | None = None
    seen: set[str] = set()
    for s, e, name in _named(text, kinds):
        if s >= left and e <= fig.start:
            gap = text[e:fig.start]
            cost = 0.5 if _PLAIN_LINK.fullmatch(gap) else len(gap) * 0.5 + (25 if _JOIN.search(gap) and not re.fullmatch(r"(?:[\s:|()₹.=-]|rs|inr|is)*", gap, re.I) else 0)
        elif s >= fig.end and e <= right:
            gap = text[fig.end:s]
            cost = len(gap) + (12 if gap.strip() else 0) + (60 if _JOIN.search(gap) else 0)
        else:
            continue
        seen.add(name)
        if best is None or cost < best[0]:
            best = (cost, name)
    if best is None and left > 0:  # "EMD Rs. 5 lakh by DD and Rs. 7 lakh by BG": still the EMD
        prev = max((f for f in figs if f.kind == fig.kind and f.end <= fig.start), key=lambda f: f.end, default=None)
        if prev is not None:
            return about(text, prev, figs)
    if "aside" in seen and best and best[1] == "closing":
        best = (0, "aside")
    if best and best[1] == "closing" and fig.kind in ("date", "time") and re.search(r"\b(?:emd|earnest|fees?|sample)\b[^.;]{0,40}\bsubmi", text[left:fig.start], re.I) \
            and not re.search(r"\b(?:bids?|tenders?)\b", re.sub(r"tender\s*fees?|bid\s*security", "", text[left:fig.start], flags=re.I), re.I):
        best = (0, "aside")
    return (best[1] if best else None), seen


def _audience(text: str, fig: Figure, figs: tuple[Figure, ...]) -> set[str]:
    left, right = _segment(text, fig, figs)
    before = text[left:fig.start]
    hits = {name for name, rx in _AUDIENCE if rx.search(before)}
    after = re.split(r"[,;|]|\b(?:and|but|while|whereas)\b", text[fig.end:right])[0][:60]
    if ":" in after or "=" in after:  # "Rs. 3 crore (MSE: Rs. 1.5 crore)": those words belong to the next figure
        return hits
    return hits or {name for name, rx in _AUDIENCE if rx.search(after)}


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


_HAVE = re.compile(r"\byou(?:r|\s+(?:have|had|show|hold|own))\b|\bcompany\b|\bhas\b|\baapk|आपक|आपके", re.I)
_COUNTED = {"work": "similar", "project": "similar", "contract": "similar", "order": "similar", "kaam": "similar", "कार्य": "similar", "similar": "similar"}


def _pairs(text: str, figs: tuple[Figure, ...]) -> list[tuple[float, Figure]]:
    """"two works of 50%": the count together with the size it goes with."""
    out = []
    for a, b in zip(figs, figs[1:]):
        if a.kind == "number" and b.kind in ("percent", "money") and b.start - a.end < 90 and any(w in _COUNTED for w in a.unit.split()):
            out.append((a.value, b))
    return out


_SENTENCE = re.compile(r"\b(?:is|are|was|were|shall|will|may|must|should|has|have|can)\b|(?:है|हैं|होगा|होगी|होंगे|चाहिए)", re.I)


_STAGE = re.compile(r"\b(?P<price>financial|price|commercial|part\s*-?\s*(?:ii|2|b))\b|(?P<x>वित्तीय|मूल्य)|\b(?P<tech>technical|techno|part\s*-?\s*(?:i|1|a))\b|(?P<y>तकनीकी)", re.I)


def _stage(text: str, fig: Figure) -> str | None:
    """Which envelope a date is about: "technical bids open on ..., financial bids on ..."."""
    found = [m for m in _STAGE.finditer(text) if m.start() < fig.start] or list(_STAGE.finditer(text))[:1]
    return ("price" if found[-1].group("price") or found[-1].group("x") else "tech") if found else None


def _judge(fig: Figure, text: str, figs: tuple[Figure, ...], topic: str | None, others: set[str], hearers: set[str], unit: Unit, other: Figure) -> str | None:
    """How well one figure of a source backs one figure of the claim: "ok", "weak" or None."""
    subject, seen = about(unit.text, other, unit.figures)
    if subject is None and unit.before and not _SENTENCE.search(unit.text):  # a cell or a line under its heading
        above = _named(unit.before, _KIND_OF.get(other.kind))
        subject = above[-1][2] if above else None
        seen = {subject} if subject else set()
    pair = {topic, subject}
    deposits = {"emd", "sd", "pbg"}
    if (mine := deposits & others) and (theirs := deposits & seen or deposits & {n for _, _, n in _named(unit.text)}) and not mine & theirs:
        return None  # "the EMD is returned in 90 days" when that is the security deposit
    # "the EMD comes back in 30 days": the return and the deposit are named together
    together = any(x in seen and (x in others or x == topic) for x in ("refund", "payment")) and (topic in seen or subject in others)
    released = pair == {"refund", "payment"} and bool(deposits & others & seen)  # "the EMD will be released"
    together = together or released
    if not released and "refund" in others | {topic} and other.kind == "duration" and "refund" not in seen:
        return None  # "returned in 15 days" when it is to be submitted in 15 days
    staged = "payment" in {topic, subject} and any(x and x.startswith("on_") and x in seen and x in others for x in (topic, subject))
    # "the guarantee runs 14 months" / "guarantee, valid for 14 months", but not "within 14 months"
    lasting = "validity" in pair and other.kind == "duration" and (topic in seen or subject in others) and not any(
        re.search(r"\b(?:within|by|in)\s*(?:\w+\s+)?$", t[:f.start], re.I) for t, f in ((text, fig), (unit.text, other)))
    if topic and subject and topic != subject and not (topic in seen and subject in others) and not together and not staged and not lasting:
        return None
    if fig.kind in ("date", "time") and (a := _stage(text, fig)) and (b := _stage(unit.text, other)) and a != b:
        return None
    a, b = _per(text, fig), _per(unit.text, other)
    if a and a != b and fig.kind in ("percent", "money"):
        return None
    if fig.kind not in ("date", "time"):
        a, b = _bound(text, fig), _bound(unit.text, other)
        if a and b and a != b:
            return None
        if a and not b and any(o is not other and o.kind == other.kind and _bound(unit.text, o) == a for o in unit.figures):
            return None  # "capped at 0.5%" when 0.5% is the rate and 10% the cap
    mine, theirs = _audience(text, fig, figs), _audience(unit.text, other, unit.figures)
    if theirs - {"member", "lead"} and not (theirs & (mine | hearers)) or (mine and theirs and not mine & theirs):
        return None
    lots = [{m.group(1).lower() for m in _LOT.finditer(t)} for t in (text, unit.text)]
    if lots[0] and lots[1] and not lots[0] & lots[1]:
        return None
    if topic and subject:
        return "weak" if mine and not theirs else "ok"
    shared = {t for t in tokens(text) if t not in STOPWORDS and not t[0].isdigit()} & set(tokens(f"{unit.before} {unit.text}"))
    return "ok" if shared else "weak"


def _check_figures(text: str, sources: list[tuple[Unit, ...]], whole: str, question: str, context: str, refs: set[str],
                   own: list[Unit] | None = None) -> tuple[str, list[Unit]]:
    figs = figures(text)
    result, used = "ok", []
    asked = figures(plain(question))
    hearers = {name for name, rx in _AUDIENCE if rx.search(f"{text} {question}")}
    for ref in refs_in(text):
        base = ref.split("(")[0]
        if not any(r == ref or r.split("(")[0] == base or r.startswith(base + ".") or base.startswith(r + ".") for r in refs):
            return "bad", []
    for fig in figs:
        if fig.kind == "number" and fig.start == 0 and re.match(r"\s*[.)]", text[fig.end:]):
            continue  # "1." of a list
        topic, others = about(text, fig, figs)
        for wider in (context, question):  # "- 15.01.2027" under "Last date", "120 days" to "how long is it valid?"
            if topic is None and wider:
                named = {n for _, _, n in _named(plain(wider), _KIND_OF.get(fig.kind))} if fig.kind in _KIND_OF else set()
                if len(named) == 1:
                    topic = next(iter(named))
        verdicts, rival = [], False
        for u in (u for src in sources for u in src):
            for other in u.figures:
                if fig.same(other) and fig.kind != "number":
                    v = _judge(fig, text, figs, topic, others, hearers, u, other)
                elif fig.kind == "money" and other.kind == "number" and (
                        _same_money(fig.value, other.value, fig.unit) or (s := header_scale(whole)) > 1 and _same_money(fig.value, other.value * s, fig.unit)):
                    v = _judge(fig, text, figs, topic, others, hearers, u, Figure("money", fig.value, other.start, other.end))
                elif {fig.kind, other.kind} <= {"number", "duration", "percent"} and fig.kind == "number" and fig.value == other.value:
                    alike = _meet(set(fig.unit.split()), set(other.unit.split()))
                    v = "ok" if other.kind == "number" and (not fig.unit or not other.unit or alike) else "weak"
                    if v == "weak" and other.kind == "number" and any(
                            o.kind == "number" and o.value != fig.value and _meet(set(fig.unit.split()), set(o.unit.split())) for src in sources for x in src for o in x.figures):
                        v, rival = None, True  # "three excavators": the source counts excavators, and there are two
                    if other.kind != "number" and fig.unit:
                        v = None  # "120 trees" is not backed by "120 days"
                    if other.kind == "number" and v and _judge(fig, text, figs, topic, others, hearers, u, other) is None:
                        v = None
                elif fig.kind == "percent" and other.kind == "number" and fig.value == other.value and re.search(
                        r"%|percent|प्रतिशत", u.text[max(0, other.start - 40):other.start] + u.before[-60:], re.I):
                    v = "ok"
                else:
                    continue
                if v == "weak" and (mine := _audience(text, fig, figs)) and any(
                        o.kind == fig.kind and not fig.same(o) and mine & _audience(x.text, o, x.figures) and about(x.text, o, x.figures)[0] in (topic, None)
                        for src in sources for x in src for o in x.figures):
                    v = None  # the source has another figure for exactly these bidders
                if v:
                    verdicts.append((v, u))
        if fig.kind == "code" and re.sub(r"\W", "", fig.value) in re.sub(r"\W", "", whole.lower()):
            continue
        if fig.kind == "code" and re.fullmatch(r"(?:fy)?(?:20)?\d\d(?:20)?\d\d", fig.value):
            result = "weak"
            continue
        if not verdicts and fig.kind == "number" and not rival and (fig.value == 1 or fig.value <= 12 and text.rstrip().endswith(":")):
            result = "weak"  # "one bidder", "there are three ways to pay:"
            continue
        if not verdicts and own and any(fig.same(o) for u in own for o in u.figures):
            left, _ = _segment(text, fig, figs)
            if _HAVE.search(text[left:]) and not re.search(r"\b(?:need|require|must|ask|minimum)|चाहिए|chahiye", text[left:fig.start], re.I):
                continue
        if not verdicts:
            if any(fig.same(q) for q in asked) and _NEGATIVE.search(text):
                result = "weak"  # "no, it is not Rs. 50 lakh"
                continue
            return "bad", []
        if topic and fig.kind in ("percent", "money", "date") and not any(v == "ok" for v, _ in verdicts) and any(
                o.kind == fig.kind and not fig.same(o) and about(x.text, o, x.figures)[0] == topic for src in sources for x in src for o in x.figures):
            return "bad", []  # 25% stands somewhere, but the performance guarantee is 10%
        if any(v == "ok" for v, _ in verdicts):
            used.append(next(u for v, u in verdicts if v == "ok"))
        else:
            result = "weak"
            used.append(verdicts[0][1])
    every = [u for src in sources for u in src]
    for count, size in _pairs(text, figs):  # "three works of 50%" when the source says two of 50%, three of 40%
        stated = [(c, s) for u in every for c, s in _pairs(u.text, u.figures) if s.kind == size.kind]
        if any(c == count or size.same(s) for c, s in stated) and not any(c == count and size.same(s) for c, s in stated):
            return "bad", []
    for a, b in zip(figs, figs[1:]):  # the hour must belong to that day
        if {a.kind, b.kind} == {"date", "time"} and b.start - a.end < 30:
            day, at = (a, b) if a.kind == "date" else (b, a)
            stated = [(x, y) if x.kind == "date" else (y, x) for u in every for x, y in zip(u.figures, u.figures[1:])
                      if {x.kind, y.kind} == {"date", "time"} and y.start - x.end < 45]
            same_day = [t for d, t in stated if day.same(d)]
            if same_day and not any(at.same(t) for t in same_day):
                return "bad", []
    return result, used


# ── Yes or no ────────────────────────────────────────────────────────

_NEGATIVE = re.compile(r"(?<!\bs\.)(?<!\bsr\.)\bno\b(?!\s*[.:])(?!\s*\d)|\b(?:not|never|nor|neither|none|cannot|can't|won't|isn't|aren't|don't|doesn't|nahi|nahin|nahee|mat)\b|n't\b|नहीं|नही|(?<![ऀ-ॿ])ना?(?![ऀ-ॿ])", re.I)
_AXES: tuple[tuple[str, int, re.Pattern], ...] = tuple((axis, sign, re.compile(rx, re.I)) for axis, sign, rx in (
    ("permit", 1, r"\ballow(?:ed|s|able)?\b|\bpermi(?:t|ts|tted|ssible|ssion)\b|\baccept(?:ed|able|s)?\b|\bentertain(?:ed)?\b|\badmissible\b|\bconsidered\b|\bmay\b|\bcan\b|\bwelcome\b|\bavailable\b|\bpayable\b|\bgranted\b|\bprovided\b|\bapplicable\b|\boffered\b|\bgets?\b"
                  r"|अनुमति|अनुमत|मान्य(?!\s*रह)|स्वीकार|स्वीकृत|\banumati|\bmanya\b|\bsakt[aei]\b|सकत[ाेी]|\bchalega|\bmileg[ai]|मिलेग[ाी]|उपलब्ध|देय"),
    ("permit", -1, r"\bcannot\b|\bcan't\b|\bprohibit\w*|\bbarred\b|\bdebarred\b|\bforbid\w*|\bdisallow\w*|\breject\w*|\bdisqualif\w*|\binadmissible|\binvalid\b|\bineligible|\bexcluded\b|\brefused?\b|\bnon-?\s*responsive|\brule[ds]?\s*out|\bignored\b"
                   r"|वर्जित|निषिद्ध|प्रतिबंधित|अमान्य|अस्वीकार|अस्वीकृत|निरस्त|मनाही|\bmana\b|\bradd\b"),
    ("burden", -1, r"\bexempt\w*|\bwaive[drs]?\b|\bwaiver\b|\brelax(?:ed|ation)\b|\bfree\s*of\s*(?:cost|charge)|\boptional\b|\bnil\b|\bno\s+(?:emd|earnest\s*money|bid\s*security|(?:tender\s*)?fees?|security\s*deposit)\b"
                   r"|छूट|मुक्त|\bchhoo?t\b|\bchhut\b|\bchoot\b|\bmaaf\b|\bmukt\b|माफ"),
    ("burden", 1, r"\bmandatory\b|\bcompulsor(?:y|ily)\b|\brequired\b|\brequires?\b|\bmust\b|\bneed(?:s|ed)?\b|\bhave\s*to\b|\bhas\s*to\b|\bnecessary\b|\bessential\b|\bobligatory\b|\bshall\s+(?:\w+\s+){0,2}?(?:pay|paid|deposit(?:ed)?|furnish(?:ed)?|submit(?:ted)?)\b"
                  r"|अनिवार्य|आवश्यक|ज़?रूरी|देन[ाी]\s*ह[ोै]|जमा\s*करन[ाी]\s*हो|\bza?roori|\bjaroori|\banivarya|\bden[ai]\s*h(?:o|ai)|\bbharn[ai]\s*ho"),
    ("eligible", 1, r"\beligible\b|\bqualif(?:y|ied|ies)\b|\bcompliant\b|\bmeets?\b|\bsatisf(?:y|ies)\b|(?<!अ)पात्र(?!ता)"),
    ("eligible", -1, r"\bineligible\b|\bdisqualified\b|अपात्र"),
    ("tax_in", 1, r"\binclu(?:sive|ding|ded|des?)\b|सहित|शामिल|\bshamil"),
    ("tax_in", -1, r"\bexclu(?:sive|ding|ded|des?)\b|\bextra\b|\bover\s*and\s*above|अतिरिक्त|\balag\s*se"),
    ("refund", 1, r"\brefund(?:able|ed|s)?\b|\breturn(?:ed|able)\b|वापस|\bwapas"),
    ("refund", -1, r"\bforfeit\w*|\blos(?:e|es|t|ing)\b|जब्त|ज़ब्त|\bzabt|\bjabt"),
    ("interest", 1, r"\binterest\b(?!\s*-?\s*free)|ब्याज|\bbyaa?j"),
    ("interest", -1, r"\binterest\s*-?\s*free"),
))
_COMPARATOR = re.compile(r"\bnot\s*(?:be\s*)?(?:less|more|later|lower|greater|earlier|exceed\w*|below|above|beyond)\b(?:\s*than)?|\bnot\s*only\b|\bno\s*(?:less|more|later)\s*than|से\s*(?:कम|अधिक)\s*(?:नहीं|न)(?:\s*हो\S*)?", re.I)
_CONDITION = re.compile(r"\b(?:without|not\s*accompan\w*\s*(?:by|with)|in\s*(?:the\s*)?absence\s*of|failing|if\s+(?:[\w\s]{0,30}?)not)\b[^,;]{0,45}?(?=\b(?:shall|will|is|are|would|must|may|can)\b|[,;]|$)|\S+\s+\S*\s*(?:के\s*बिना)|\bunless\b[^,;]*,?", re.I)
_SOFT = re.compile(r"may|can|sak|सक|shall|must|need|requires?$|have|has|available|payable|granted|provided|applicable|offered|gets?|mileg|मिले|देय|उपलब्ध")
_EXCEPT = re.compile(r"\b(?:except(?:ing)?|unless|other\s*than|save\s+(?:for|in|as)|excluding|only\s+(?:if|when|for|in|where)|for\s+(?:works?|tenders?|bids?|contracts?)\b)|को\s*छोड़कर|के\s*अलावा|सिवाय", re.I)
_TURN = re.compile(r"\b(?:but|however|whereas|while|although|lekin|magar)\b|लेकिन|परन्तु|परंतु|किन्तु|किंतु|मगर|,\s*(?=not\b)|\band\s+(?=not\b)", re.I)
_YES = re.compile(r"^\W*(?:yes|yeah|haan?|ji\s*haan?|हाँ|हां|जी\s*हाँ|जी\s*हां)(?![a-zऀ-ॿ])[\s,.:;–-]*", re.I)
_NO = re.compile(r"^\W*(?:no|nope|nahi|nahin|ji\s*nahi|नहीं|जी\s*नहीं)(?:(?=\s*[,.:;–-])[\s,.:;–-]*|\s*$)", re.I)
_AUDIENCE_NAMES = {name for name, _ in _AUDIENCE}


@dataclass
class Claim:
    axis: str
    sign: int
    topics: set[str]
    audience: set[str]
    words: set[str]
    text: str
    strong: bool = True
    raw: str = ""  # the statement as the source prints it
    exception: set[str] = field(default_factory=set)  # words of an "except for ..." tail


def _content(text: str) -> set[str]:
    return {t for t in tokens(text) if t not in STOPWORDS and len(t) > 1 and not any(rx.fullmatch(t) for _, _, rx in _AXES)}


def _axis_claims(text: str, inherited: Claim | None = None) -> list[Claim]:
    topics = {n for _, _, n in _named(text)} - _AUDIENCE_NAMES
    audience = {name for name, rx in _AUDIENCE if rx.search(text)}
    bare = _CONDITION.sub(lambda m: " " if not any(rx.search(m.group()) for _, _, rx in _AXES) else m.group(), _COMPARATOR.sub(" ", text))
    cut = _EXCEPT.search(bare)
    tail = _content(bare[cut.start():]) if cut and cut.start() > 8 else set()
    hits = sorted((m.start(), m.end(), axis, sign, m.group().lower()) for axis, sign, rx in _AXES for m in rx.finditer(bare))
    hits = [h for h in hits if not any(o is not h and o[0] <= h[0] and h[1] <= o[1] and o[1] - o[0] > h[1] - h[0] for o in hits)]
    if not re.search(r"\bgst\b|\btax|\bcess\b|\bdut(?:y|ies)\b|जीएसटी|कर\b", bare, re.I):
        hits = [h for h in hits if h[2] != "tax_in"]
    if len(hits) > 1:  # "may be rejected", "can be exempted", "is not permitted to": the main word decides
        hits = [h for h in hits if not (h[2] == "permit" and _SOFT.match(h[4]))] or hits[:1]
    out = []
    for i, (s, e, axis, sign, word) in enumerate(hits):
        left = max(hits[i - 1][1] if i else 0, s - 60)
        right = min(hits[i + 1][0] if i + 1 < len(hits) else len(bare), e + 40)
        before, after = bare[left:s], bare[e:right]
        negated = len(_NEGATIVE.findall(before)) + bool(re.search(r"\bnon\s*-?\s*$|\bwithout\s+(?:any\s+)?$", before, re.I))
        negated += bool(re.search(r"^[^.;,]{0,30}?(?:नहीं|नही|\bnahi\w*|(?<![ऀ-ॿ])न(?![ऀ-ॿ]))|^\s*[:|–-]*\s*(?:no|not\s*applicable|n/?a)\b|^\s+not\b", after, re.I))
        if re.match(r"no\s", word):
            negated = 0
        if re.search(r"\bwithout\s+(?:any\s+)?$", before, re.I):
            topics = topics - {"without"}
        if axis == "burden" and negated % 2 and re.match(r"must|shall", word):  # "must not": a ban, not a relief
            axis, sign, negated = "permit", -1, 0
        if axis == "tax_in" and "tax" not in topics:
            topics = topics | {"tax"}
        out.append(Claim(axis, -sign if negated % 2 else sign, topics, audience, _content(bare), text,
                         strong=not _SOFT.match(word), exception=tail))
    if not out and (m := re.search(r"[:|–-]\s*(yes|no|nil|not\s*applicable|n/?a|हाँ|हां|नहीं)\s*$", text, re.I)):  # "Joint venture: No"
        sign = 1 if re.match(r"yes|हा", m.group(1), re.I) else -1
        out = [Claim(axis, sign, topics, audience, _content(text), text) for axis in ("permit", "burden")]
    if not out and inherited and re.match(r"\s*(?:not|never)\b", text, re.I):  # "exempt from the fee but not from the EMD"
        out = [Claim(inherited.axis, -inherited.sign, topics, audience or inherited.audience, _content(text) | inherited.words, text)]
    return out


def statements(text: str, raw: str = "") -> list[Claim]:
    out: list[Claim] = []
    for part in _TURN.split(text):
        if part and part.strip():
            more = _axis_claims(part, out[-1] if out else None)
            for c in more:
                if not c.topics and out:
                    c.topics = out[-1].topics
                if not c.audience and out and not re.search(r"\b(?:all|others?|every)\b|सभी|अन्य", part, re.I) and out[-1].text != text:
                    c.audience = out[-1].audience
            out += more
    for c in out:
        c.raw = raw
    return out


def _check_claim(claim: Claim, said: list[Claim], whole: str, used: list[str]) -> str:
    objects = claim.topics
    best: list[tuple[float, Claim]] = []
    for s in said:
        if s.axis != claim.axis or ("without" in s.topics) != ("without" in objects):
            continue
        if claim.audience and s.audience and not claim.audience & s.audience:
            continue
        if s.audience - claim.audience and not claim.audience and s.axis != "permit":
            continue  # what holds for MSEs says nothing about everyone
        shared = (objects & s.topics) - {"without"}
        overlap = _meet(claim.words, s.words) / max(1, len(claim.words))
        if (objects - {"without"}) and not shared or not (objects - {"without"}) and overlap < 0.34 and not claim.axis == "eligible":
            continue
        best.append((len(shared) + bool(claim.audience & s.audience) + overlap, s))
    if best:
        top = max(score for score, _ in best)
        tier = [s for score, s in best if score >= top - 0.15]
        if all(s.sign == claim.sign and s.exception and not claim.exception and 2 * len(s.exception & claim.words) >= len(s.exception) for s in tier):
            return "bad"  # "inclusive of all taxes except GST" does not say that GST is included
        if any(s.sign == claim.sign for s in tier):
            used.append(next(s.raw for s in tier if s.sign == claim.sign))
            return "ok" if all(s.sign == claim.sign for s in tier) else "weak"
        if any(s.exception and s.exception & (claim.words - s.words | claim.exception) for s in tier):
            return "weak"  # it states the exception, not the rule
        return "bad"
    if claim.axis == "burden" and claim.sign < 0:
        return "bad"  # a relief the source does not give
    if not claim.strong or claim.axis in ("burden", "refund", "interest"):
        return "ok"
    near = [u for u in _pieces(whole) if objects & {n for _, _, n in _named(plain(u))} or _meet(claim.words, _content(plain(u))) >= 2]
    if not near:
        return "bad"
    return "bad" if claim.sign > 0 and any(_NEGATIVE.search(_COMPARATOR.sub(" ", plain(u))) for u in near) else "weak"


_LABELLED = re.compile(r"^(?P<label>.{3,160}?)(?:\s*[:|–-]+\s*(?P<a>yes|no|हाँ|हां|नहीं)|\s(?P<b>(?-i:Yes|No)))\s*[|.]*\s*$", re.I)
_RELIEF = next(rx for axis, sign, rx in _AXES if axis == "burden" and sign < 0)
_REFUSAL = next(rx for axis, sign, rx in _AXES if axis == "permit" and sign < 0)


def _check_labels(body: str, sources: list[tuple[Unit, ...]]) -> tuple[str, str] | None:
    """A form that answers itself: "Reverse auction: Yes", "Start-up exemption for turnover | No"."""
    topics, words = {n for _, _, n in _named(body)}, _content(body)
    if not topics and not words:
        return None
    found = None
    for u in (u for src in sources for u in src):
        if not (m := _LABELLED.match(u.text)):
            continue
        label = m.group("label")
        named, wanted = {n for _, _, n in _named(label)}, _content(label)
        relief = bool(_RELIEF.search(label))
        if relief and not _RELIEF.search(body) or any(rx.search(label) and not rx.search(body) for _, rx in _AUDIENCE):
            continue
        same_topics = bool(topics) and topics <= named and 2 * len(topics) >= len(named)
        if not (same_topics or wanted and _meet(wanted, words) >= max(1, 0.6 * len(wanted))):
            continue
        bare = _CONDITION.sub(" ", _COMPARATOR.sub(" ", body))
        against = len(_NEGATIVE.findall(bare)) + len(_REFUSAL.findall(re.sub(r"\bcan(?:no|')t\b", " ", bare)))
        against += 0 if relief else len(_RELIEF.findall(re.sub(r"\bno\s+", "no ", bare)))
        says_yes = bool(re.match(r"yes|हा", m.group("a") or m.group("b"), re.I))
        if says_yes == (against % 2 == 0):
            return "ok", u.raw
        found = "bad", ""
    return found


def _check_yes_no(text: str, sources: list[tuple[Unit, ...]], whole: str, question: str, own: list[Unit] | None = None) -> tuple[str, list[str]]:
    said = [c for src in sources for u in src for c in statements(u.text, u.raw)]
    verdicts = [c for u in own or [] for c in statements(u.text) if c.axis == "eligible"]
    if verdicts and re.search(r"\b(?:you|your|company|aap|aapk[aei])\b|आप", text, re.I):
        said = [c for c in said if c.axis != "eligible"] + verdicts
    used: list[str] = []
    yes, no = _YES.match(text), _NO.match(text)
    body = text[(yes or no).end():] if yes or no else text
    claims = statements(body)
    if (yes or no) and question:
        asked = statements(plain(question))
        if len({(c.axis, c.sign) for c in asked}) == 1 and "without" not in asked[0].topics:
            claims.append(Claim(asked[0].axis, asked[0].sign if yes else -asked[0].sign, asked[0].topics, asked[0].audience,
                                asked[0].words, question, strong=asked[0].strong))
    if len(_TURN.split(body)) == 1 and not figures(body) and (form := _check_labels(body, sources)):
        return form[0], [form[1]] if form[1] else []
    result = "ok"
    for claim in claims:
        verdict = _check_claim(claim, said, whole, used)
        if verdict == "bad":
            return "bad", []
        result = "weak" if verdict == "weak" else result
    if not claims:  # the same words, except that one side says "not"
        words = _content(body)
        turned = False
        for u in (u for src in sources for u in src):
            if len(words) >= 3 and _meet(words, _content(u.text)) >= 0.7 * len(words):
                a, b = (bool(_NEGATIVE.search(_CONDITION.sub(" ", _COMPARATOR.sub(" ", t)))) for t in (body, u.text))
                if a == b:
                    return result, [u.raw]
                turned = True
        if turned:
            return "bad", []
    return result, list(filter(None, used))


def has_subject(text: str) -> bool:
    return bool(_named(plain(text)))


# ── The whole sentence ───────────────────────────────────────────────

def check(sentence: str, sources: list[tuple[str, str | None]], question: str = "", context: str = "",
          own: list[str] | None = None) -> tuple[str, list[str]]:
    """
    (verdict, the source statements that back it) for one sentence and the (text, clause reference) pairs it cites.
    `context`: the heading or lead-in line the sentence stands under. `own`: what is known about the asker's company; it
    backs only words about the company ("you have ..."), never what the tender asks for.
    """
    text = plain(sentence).strip()
    if not re.search(r"\w", text):
        return "ok", []
    cut = [units(t) for t, _ in sources]
    whole = "\n".join(t for t, _ in sources)
    refs = {r for t, c in sources for r in (*find_clause_headings(t), *refs_in(t), *filter(None, (norm_ref(c),)))}
    mine = [u for t in own or [] for u in units(t.replace("_", " "))]
    verdict, used = _check_figures(text, cut, whole, question, context, refs, mine)
    if verdict == "bad":
        return "bad", []
    said, stated = _check_yes_no(text, cut, plain(whole), question, mine)
    if said == "bad":
        return "bad", []
    if not used and not stated and not text.rstrip().endswith((":", "**")):  # nothing to compare: do the words at least meet?
        words = _content(text)
        if words and max((_meet(words, _content(u.text)) for src in cut for u in src), default=0) < 0.5 * len(words):
            return "weak", []
    return ("weak" if "weak" in (verdict, said) else "ok"), [*(u.raw for u in used), *stated]
