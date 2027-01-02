"""Similar work: which of the company's works a clause counts, and whether they are enough."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from app.services import clause_residue as residue
from app.services import compliance_rules as rules
from app.services import clause_company, work_client, work_nature, work_size
from app.services.clause_text import YEARS_PRIOR_RE, find_dates, fmt_inr, named_financial_years, sentences, squash, window_years
from app.services.company_profile import CompanyWork
from app.services.money_parse import bounded
from app.services.rule_kinds import _JV_SENT_RE, _WHO_BIDS_RE
from app.services.rule_money import _PERIOD_RE, _RAISED_RE, _raising_left
from app.services.rule_types import Context, Evaluation, _short


# ── Similar work ─────────────────────────────────────────────────────

_QTY_RE = bounded(r"\b\d[\d,.]*\s*(?:km|kms|kilomet\w+|mld|kld|kva|mva|kw|kwp|mw|sq\.?\s*m\w*|sqm|cum|cu\.?\s*m|mtr?s?|met(?:re|er)s?|tpd|tph|"
                     r"kl|lakh\s+lit\w+|stor(?:ey|ied|y)\w*|nos?\.?\s+of\s+beds|beds|kv)\b", re.I)
_AGG_RE = re.compile(r"\b(?<!work of )(?<!works of )(?:aggregate|cumulative|combined|together|sum\s+of|total(?:ling)?\s+(?:value|cost|amount))\b", re.I)
_SUBSTANTIAL_RE = re.compile(r"substantial\w*\s+complet\w+", re.I)
_SUB_RE = re.compile(r"sub\s*-?\s*contract\w*|sub\s*-?\s*let|\bback\s*-?\s*to\s*-?\s*back\b|\bthrough\s+another\s+contractor\b", re.I)
_SUB_NO_RE = re.compile(r"(?:not|never)\s+(?:be\s+)?(?:merit\w*|recogni\w*|entertain\w*|taken|reckon\w*|consider\w*|accept\w*|count\w*|eligible|qualify|valid|allowed)|no\s+sub|excluding\s+sub|not\s+(?:have\s+)?(?:been\s+)?(?:got\s+)?executed\s+through\s+another", re.I)
_SUB_YES_RE = re.compile(r"\b(?:whether|either)\s+as\s+(?:an?\s+)?(?:main|prime|principal)\s+contractors?\s+or\s+(?:as\s+)?(?:an?\s+)?sub\s*-?\s*contractors?\b|(?:shall|will|may|can|also|is|are)\s+(?:also\s+)?(?:be\s+)?(?:consider\w*|accept\w*|count\w*|eligible|acceptable)|"
                         r"approved\s+sub", re.I)
_JV_WORK_RE = re.compile(r"\bjoint\s*[-–]?\s*venture|\bconsorti|\bjv\b", re.I)
_SHARE_ONLY_RE = re.compile(r"\b(?:extent|proportion\w*|share|percentage)\b", re.I)
_GOVT_ONLY_RE = re.compile(r"\b(?:works?|contracts?|experience)\b[^;]{0,120}?\b(?:for|in|with|under|of|from)\s+(?:any\s+)?(?:the\s+)?(?:central|state|"
                           r"govt|government|psu|public\s+sector|semi\s*-?\s*gov)", re.I)
_GOVT_RULE_RE = re.compile(r"\bonly\b[^.;]{0,60}\b(?:govt|government|psus?|public\s+sector)|\b(?:govt|government|psus?|public\s+sector\w*|autonomous)\b[^.;]{0,120}\bonly\b", re.I)
_GOVT_TERMS = set("""only work works means mean done under executed experience shall considered central state govt government governments psu psus public sector undertaking undertakings autonomous bodies body semi local city urban
development authority authorities municipal municipality municipalities corporation corporations cooperation of formed any act by department departments ministry organisation organisations organization organizations board boards
similar nature in for the be is are will with from company companies statutory institution institutions improvement trust trusts""".split())
_PRIVATE_NO_RE = re.compile(r"\b(?:not|never|no|non|neither|nor|excluding|except|other\s+than|exclud\w*|disregard\w*|ignor\w*|reject\w*|inadmissible|unacceptable|ineligible)\b", re.I)
_PRIVATE_OK_RE = re.compile(r"\bprivate\b[^.;]{0,80}?\b(?:tds|26\s*as|consider|accept|also)", re.I)


# "for any Central Govt. / State Govt. / PSU": a list of public bodies and nobody else.
_GOVT_LIST_RE = re.compile(r"\b(?:for|with|in|under|of|from)\s+(?:any\s+)?(?:the\s+)?(?:(?:(?:central|state|union)\s+)?(?:semi\s*-?\s*)?(?:govt|government)\.?\s*(?:/|,|or|and)\s*){1,3}(?:\w+\s+){0,2}?(?:psus?|public\s+sector|(?:govt|government)\b)", re.I)


# "ending previous day of last date of submission of tender"
_ENDS_AT_BID_RE = re.compile(r"\b(?:ending|ended|as\s+on|upto|up\s+to|till|reckoned\s+from|prior\s+to|before)\s+(?:on\s+)?(?:the\s+)?(?P<before>(?:previous\s+day|day\s+(?:before|prior\s+to|preceding))\s+(?:of\s+|to\s+)?(?:the\s+)?)?"
                             r"(?:original\s+)?(?:last\s+|closing\s+|due\s+)?(?:date|day)\s+(?:of|for)\s+(?:the\s+)?(?:(?:bid|tender|offer)s?\s+)?(?:submission|receipt|closing|opening)(?:\s+of\s+(?:the\s+)?(?:bid|tender|offer)s?)?", re.I)
_ENDS_LAST_MONTH_RE = re.compile(r"\b(?:ending|ended|upto|up\s+to|till)\s+(?:on\s+)?(?:the\s+)?last\s+day\s+of\s+(?:the\s+)?month\s+(?:immediately\s+)?(?:previous|preceding|prior)\s+(?:to\s+)?(?:the\s+)?(?:one\s+|month\s+)?"
                                 r"(?:in\s+which\s+)?(?:the\s+)?(?:(?:bids?|tenders?|applications?|offers?)\s+(?:is|are|were|was|has\s+been|have\s+been)\s+invited|(?:of\s+)?(?:invitation|publication)(?:\s+of\s+(?:the\s+)?(?:bids?|tenders?|nit))?)", re.I)


_FY_LIST = r"(?:f\.?\s*/?\s*y\.?\s*)?20\d\d\s*[-–/]\s*(?:20)?\d\d(?:\s*(?:to|till|upto|,|&|and|-|–)\s*(?:f\.?\s*/?\s*y\.?\s*)?20\d\d\s*[-–/]\s*(?:20)?\d\d)*"
# "in the last 7 financial years (2015-16 to 2021-22)", "during financial year F.Y. 2023-24"
_IN_YEARS_RE = re.compile(rf"(?:\byears?\s*[,:(\[]*\s*(?:i\.?\s*e\.?\s*[,:(\[-]*\s*)?|\b(?:in|during)\s+(?:the\s+)?(?:financial\s+)?(?:years?\s+)?){_FY_LIST}", re.I)
_THIS_YEAR_TOO_RE = re.compile(r"\bcurrent\s+(?:f\.?\s*y\b|financial\s+year)", re.I)
# "ending last day of the month of December 2020"
_MONTH_END_RE = re.compile(r"\b(?:ending|ended|upto|up\s+to|till)\s+(?:on\s+)?(?:the\s+)?last\s+day\s+of\s+(?:the\s+)?(?:month\s+of\s+)?(?P<m>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s*(?P<y>20\d\d)", re.I)


# "/the works completed up to previous day of the last date of submission of tenders shall also be considered": a later end, nothing else.
_LATE_WORKS_RE = bounded(r"/?\s*\b(?:the\s+)?works?\s+completed\s+(?:up\s*to|till)\s+(?:the\s+)?(?:previous\s+day\s+of\s+)?(?:the\s+)?last\s+date\s+(?:of|for)\s+(?:the\s+)?(?:submission|receipt)\s*(?:\([^()]*\)\s*)?(?:of\s+(?:the\s+)?(?:tenders?|bids?|applications?)\s*)?(?:shall|will)\s+also\s+be\s+considered\b", re.I)


# "completed after 01.04.2024": the period starts on a written date.
_DONE_AFTER_RE = re.compile(r"\bcomplet\w+\s+(?P<how>on\s+or\s+after|after|since)\s+(?:the\s+)?(?P<day>\d{1,2}[./-]\d{1,2}[./-]20\d\d|\d{1,2}(?:st|nd|rd|th)?\s+[a-z]{3,9}\.?,?\s+20\d\d)", re.I)


_DAY = r"(?:\d{1,2}[./-]\d{1,2}[./-]20\d\d|\d{1,2}(?:st|nd|rd|th)?\s+[a-z]{3,9}\.?,?\s+20\d\d)"
_BETWEEN_RE = re.compile(rf"\b(?:complet\w+(?:\s+works?)?|(?<=years)\s*,?|period\s+(?:shall|will|is\s+to)\s+be|works?\(?s?\)?\s+(?:shall|will)\s+be)\s+(?:between|from|during|commencing\s+(?:on|from)|starting\s+(?:on|from))\s+{_DAY}\s+(?:and|to|till|upto)\s+(?:ending\s+(?:on\s+)?)?{_DAY}(?:\s+(?:shall|will)\s+only\s+be\s+considered\b)?", re.I)
# "during the last 7 years as on November 30, 2025"
_YEARS_AS_ON_RE = re.compile(rf"\byears?\s*,?\s*(?:as\s+on|as\s+of|upto|up\s+to|till)\s+(?:the\s+)?(?P<day>{_DAY}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+20\d\d)", re.I)


# "Only road works finished on or before 31 October 2026 will be considered."
_CUTOFF_RE = re.compile(r"\b(?:works?|contracts?|projects?|orders?)\s+(?:finished|completed|done|executed)\s+(?:on\s+or\s+before|not\s+later\s+than|by|up\s*to|till|before)\s+(?:the\s+)?(?P<day>[\w.,/ -]{4,20}?20\d\d)", re.I)


_CUTOFF_SAID_RE = re.compile(r"\b(?:only\s+)?(?:\w+\s+){0,2}" + _CUTOFF_RE.pattern + r"(?:\s+(?:will|shall)\s+(?:only\s+)?be\s+(?:considered|counted|accepted|eligible))?", re.I)


def _windows(text: str, ctx: Context, years: int) -> list[tuple[date, date]]:
    """The look-back period(s), none of which runs past a last day the clause sets for the works themselves."""
    spans = _look_back(text, ctx, years)
    if not (cut := _CUTOFF_RE.search(text)) or not (day := find_dates(cut.group("day"))):
        return spans
    return [(start, min(end, day[0].date())) for start, end in spans]


def _look_back(text: str, ctx: Context, years: int) -> list[tuple[date, date]]:
    """
    The look-back period(s) to test. The period ends on the date the clause gives, or on the last day of the month
    before bids are invited. When the invitation date is unknown the period is tested for a tender invited in the
    closing month and up to three months earlier: a work must fall in both to count.
    """
    m = re.search(r"\bending\b[^;]{0,60}", text, re.I)
    dates = find_dates(m.group(0)) if m else []
    if not dates and (on := _YEARS_AS_ON_RE.search(text)):
        dates = find_dates(on.group("day"))
    if (after := _DONE_AFTER_RE.search(text)) and ctx.tender.bid_date and (day := find_dates(after.group("day"))):
        return [(day[0].date() + timedelta(days=1 if after.group("how").lower() == "after" else 0), ctx.tender.bid_date)]
    if (span := _BETWEEN_RE.search(text)) and len(ends := find_dates(span.group(0))) == 2 and ends[0] < ends[1]:
        return [(ends[0].date(), ends[1].date())]
    if not dates and ctx.tender.bid_date and (day := _ENDS_AT_BID_RE.search(text)):
        end = ctx.tender.bid_date - timedelta(days=1 if day.group("before") else 0)
        return [(date(end.year - years, end.month, min(end.day, 28)) + timedelta(days=1), end)]
    if (fys := named_financial_years(text)) and _IN_YEARS_RE.search(text) and (len(fys) == years or len(fys) == 1):
        return [(date(min(fys) - 1, 4, 1), ctx.tender.bid_date if ctx.tender.bid_date and _THIS_YEAR_TOO_RE.search(text) else date(max(fys), 3, 31))]
    if (month := _MONTH_END_RE.search(text)):
        first = datetime.strptime(f"1 {month.group('m')[:3]} {month.group('y')}", "%d %b %Y").date()
        return [rules._window(first + timedelta(days=32), years)]
    if ctx.tender.bid_date and _LATE_WORKS_RE.search(text):
        ends = [w[1] for w in _look_back(_LATE_WORKS_RE.sub(" ", text), ctx, years)]
        return [(rules._window(e, years)[0], ctx.tender.bid_date) for e in ends]
    if dates:
        end = dates[0].date()
        after = end + timedelta(days=1)
        return [(date(after.year - years, after.month, min(after.day, 28) if after.month == 2 else after.day), end)]
    if ctx.tender.bid_date is None:
        return []
    if ctx.tender.invited_on and ctx.tender.invited_on <= ctx.tender.bid_date and re.search(r"\binvit", text, re.I):
        return [rules._window(ctx.tender.invited_on, years)]
    return [rules._window(ctx.tender.bid_date, years), rules._window(ctx.tender.bid_date - timedelta(days=92), years)]


# A clause that names one of these wants that very thing, not only the same broad kind of work.
_SPECIAL = tuple(re.compile(p, re.I) for p in (
    r"\bpqc\b|pavement\s+quality", r"pre\s*-?\s*stress\w*|\bpsc\b", r"\bpil(?:e|es|ing)\b", r"\btunnel\w*", r"\bhdd\b|horizontal\s+direction\w*|trench\s*less",
    r"micro\s*-?\s*tunnel\w*", r"\bscada\b", r"\bsteel\s+(?:structure|bridge|girder)", r"pre\s*-?\s*(?:cast|engineered)|\bpeb\b", r"\bdi\s+pipe|ductile", r"\bbitumin\w*|\basphalt\w*|\bdbm\b",
    r"\bmulti\s*-?\s*stor\w+", r"\b(?:operation|o\s*&\s*m)\b", r"\bepc\b|turn\s*-?\s*key", r"\bgas\s+insulated|\bgis\b", r"\bmodular\s+(?:ot|operation)"))


def _missing_special(clause: str, work_name: str) -> str | None:
    for rx in _SPECIAL:
        m = rx.search(clause)
        if m and not rx.search(work_name):
            return m.group(0)
    return None


@dataclass
class _Counted:
    work: CompanyWork
    sure: int | None        # value that certainly counts; None when something is open
    possible: int           # value if every open point goes the company's way
    why: list[str]


# "Cement concrete roads will not be considered", "Experience of water treatment plants shall not be counted"
_BARRED_RE = re.compile(r"^(?:the\s+)?(?:experience\s+(?:of|in)\s+|works?\s+(?:of|like|such\s+as)\s+)?(?P<x>[\w\s/&()-]{3,90}?)\s+(?:works?\s+|experience\s+)?(?:shall|will|are|is)\s+not\s+(?:be\s+)?(?:considered|accepted|counted|eligible|treated|similar|covered|included|allowed)\b(?:\s+(?:as|for|towards)\s+[^.;]{0,60})?\W*$", re.I)
_BARRED_PLAIN = set("the of and or for in works work experience construction any only similar completed executed projects project such all a an type nature laying".split())
_ACRONYMS = (("wtp", "water treatment plant"), ("stp", "sewage treatment plant"), ("etp", "effluent treatment plant"), ("rob", "road over bridge"), ("rub", "road under bridge"), ("cc", "cement concrete"), ("rcc", "reinforced cement concrete"),
             ("di", "ductile iron"), ("esr", "elevated service reservoir"), ("gsr", "ground service reservoir"), ("oht", "over head tank"), ("dg", "diesel generator"), ("sitc", "supply installation testing commissioning"),
             ("vup", "vehicular underpass"), ("led", "light emitting diode"), ("o&m", "operation maintenance"), ("bt", "bituminous"))


def _spelled(text: str) -> set[str]:
    """The words of a work's name, with the usual short forms written out and the written-out ones shortened."""
    t = " ".join(re.findall(r"o&m|[a-z]{2,}|[ऀ-ॣ]{2,}", text.lower()))
    words = set(t.split())
    for short, full in _ACRONYMS:
        if short in words:
            words |= set(full.split())
        elif all(residue.singular(x) in t or x in words for x in full.split()) and full.split()[0] in words:
            words.add(short)
    return words | {residue.singular(x) for x in words}


_UNITS = frozenset("mld mw kw kva kv km kms lane tph tpd tph mtr mm cum sqm nos no".split())


def _mainly(name: str, words: list[str]) -> bool:
    """The name opens with one of the words: "Repair of road" is repair, "Construction of road with repair of drains" is not."""
    first = next((x for x in re.findall(r"[a-z]{2,}", name.lower()) if x not in _BARRED_PLAIN and x not in _UNITS), "")
    spelled = {first, *next((full.split() for short, full in _ACRONYMS if short == first), ())}
    return bool({residue.singular(x) for x in spelled} & {residue.singular(w) for w in words})


def _barred(text: str, name: str) -> bool:
    """The clause says that works of this very kind do not count."""
    mine = _spelled(name)
    for s in sentences(text):
        if (m := _BARRED_RE.match(s)) and (named := [x for x in re.findall(r"[a-z]{2,}", m.group("x").lower()) if x not in _BARRED_PLAIN]):
            if all(x in mine or residue.singular(x) in mine for x in named) and _mainly(name, named):
                return True
            # "cement concrete roads and paver block works are not similar": each of the two is shut out
            for kind in re.split(r",|\band\b", m.group("x"), flags=re.I):
                own = [x for x in re.findall(r"[a-z]{2,}", kind.lower()) if x not in _BARRED_PLAIN]
                if len(own) > 1 and "/" not in kind and all(x in mine or residue.singular(x) in mine for x in own) and _mainly(name, own):
                    return True
    return False


def _maybe_barred(text: str, name: str) -> str | None:
    """The clause leaves out several kinds ("temporary / semi permanent works") and the name shows one of them."""
    mine = _spelled(name)
    for s in sentences(text):
        if m := _BARRED_RE.match(s):
            for kind in re.split(r"/|,|&|\band\b|\bor\b", m.group("x"), flags=re.I):
                named = [x for x in re.findall(r"[a-z]{2,}", kind.lower()) if x not in _BARRED_PLAIN]
                if named and all(x in mine or residue.singular(x) in mine for x in named):
                    return squash(kind)
    return None


def _count_work(w: CompanyWork, text: str, spec: Any, windows: list[tuple[date, date]], need: work_nature.Nature,
                ctx: Context, sub_rule: str, definitions: list[str], sizes: work_size.Needed, jv_rule: str) -> _Counted | None:
    """None when the work can never count: still running, outside a stated period, too small, or of a kind the clause shuts out."""
    why: list[str] = []
    if w.status == "ongoing":
        return None
    if not w.hypothetical and (_barred(text, w.name) or work_nature.outside(w.name, w.category, definitions)):
        return None
    if sizes.sizes and not sizes.unclear and not w.hypothetical:
        big, reason = work_size.compare(sizes.sizes, w.name)
        if big is False:
            return None
        if big is None:
            why.append(reason)
    if not w.hypothetical and (word := _maybe_barred(text, w.name)):
        why.append(f"the clause does not count “{word}” works and the name of this work mentions it")
    if w.status == "substantial" and not _SUBSTANTIAL_RE.search(text):
        why.append("it is substantially complete, not complete")
    value = full = float(w.value_inr)
    if w.role == "jv":
        if jv_rule == "no":
            return None
        if w.share_pct and 0 < w.share_pct <= 100:
            value = full * w.share_pct / 100
        else:
            why.append("it was done in a joint venture and your share is not entered")
        if jv_rule == "stated":
            why.append("it was done in a joint venture and the clause has its own terms for such works")
        if jv_rule == "share" and w.share_pct:
            full = value
    elif w.role == "subcontract":
        if sub_rule == "no":
            return None
        if sub_rule != "yes":
            why.append("it was done as a subcontractor and the tender does not say if that counts")
    if w.latest is None:
        why.append("its completion date is not entered")
    elif not windows:
        why.append("the closing date was not found, so the period cannot be checked")
    else:
        inside = [s <= d <= e for s, e in windows for d in (w.earliest, w.latest)]
        if not any(inside) and not any(w.earliest < s and w.latest > e for s, e in windows):
            if spec.window_stated or _DONE_AFTER_RE.search(text) or _BETWEEN_RE.search(text):
                return None
            why.append(f"it was completed more than {spec.window_years} years ago")
        elif not all(inside):
            why.append("its completion is close to the edge of the period; add the exact date")
    similar, reason = work_nature.compare(w.name, w.category, need, bool(work_nature.nature_of(ctx.tender.title).repair) and not re.search(r"\bnew\b", " ".join(definitions), re.I))
    if not similar and (not need.kinds or not work_nature.nature_of(w.name).kinds - {"civil"}) and work_nature.same_words(w.name, definitions[0] if definitions else ctx.tender.title):
        similar = True
    if not similar and work_nature.same_thing(w.name, definitions[0] if definitions else ctx.tender.title, ctx.tender.title):
        similar = True
    if not similar and not w.hypothetical:
        why.append(reason)
    elif not w.hypothetical and (word := _missing_special(text, w.name)):
        why.append(f"the clause asks for “{word}” and the name of this work does not show it")
    if not w.hypothetical and (asked := work_client.kind_asked(text)) and not asked[1].search(w.client or ""):
        why.append(f"the clause counts work done for {asked[0]} and the client's name does not show that")
    if not w.hypothetical and (place := clause_company.work_place(text)) is not None:
        inside_it = place.takes(clause_company.known_place(w.name, w.client))
        if inside_it is False:
            return None
        if inside_it is None:
            named = " or ".join(p.title() for p in sorted(place.states or place.near))
            why.append(f"the clause counts works done in {named}{'' if place.whole else ' and other places it names'}, and we cannot tell that this work was done there")
    private = " ; ".join(s for s in sentences(text) if re.search(r"\bprivate\b", s, re.I))
    refused = bool(private) and bool(_PRIVATE_NO_RE.search(private)) and not _PRIVATE_OK_RE.search(re.sub(r"\bnot\s+(?:be\s+)?\w+", " ", private))
    if not w.hypothetical and not work_client.is_public(w.client):
        listed = any(_GOVT_LIST_RE.search(s) for s in sentences(text)) and not re.search(r"\bprivate|\bcompan|\breputed|\bprefer|\blimited\b|\borgani[sz]ation|\binstitution", text, re.I)
        if (refused or listed or _GOVT_RULE_RE.search(text)) and (refused or not _PRIVATE_OK_RE.search(text)) and work_client.is_private(w.client):
            return None
        if refused or (_GOVT_ONLY_RE.search(text) and not _PRIVATE_OK_RE.search(text)):
            why.append("the clause counts government work and the client does not look like a government body")
        elif private:
            why.append("the clause sets terms for private works, such as tax papers, and the client does not look like a government body")
    sure, possible = value, full
    if w.latest and ctx.tender.bid_date:
        if spec.escalation_stated:
            sure = rules.escalate(int(value), w.latest, ctx.tender.bid_date, spec.escalation_pct, spec.escalation_kind)
            possible = rules.escalate(int(full), w.earliest or w.latest, ctx.tender.bid_date, spec.escalation_pct, spec.escalation_kind)
    return _Counted(w, None if why else int(round(sure)), int(round(max(possible, full))), why)


_AND_RE = r"\b(?:and(?!\s*/\s*or)|as\s+well\s+as|plus|along\s+with|together\s+with|in\s+addition\s+to|besides|coupled\s+with|both)\b|&"
_OR_RE = re.compile(r"\bor\b|/|\beither\b|\bany\s+(?:one\s+)?of\b|\bone\s+of\s+the\b|\balternativ", re.I)


_NUMBER = r"(?:0?(\d)(?:\s*\(\s*\w+\s*\))?|(one|two|three|four|five))"


# "and, besides that, one more road work of Rs. 4 crore": both are wanted, beyond doubt
_ONE_MORE_RE = re.compile(r"\band\b[\s,]*(?:(?:besides|in\s+addition(?:\s+to)?|over\s+and\s+above|apart\s+from)\s*(?:that|this|it)?[\s,]*)?(?:at\s*least\s+)?(?:one|another|a)\s+(?:more|other|further|separate|second)\b", re.I)
_OR_NEXT_RE = re.compile(r"\bor\b[\s,:;)\]-]*(?:\(?[ivxa-d\d]{1,3}[.)]\s*)?(?:at\s*least\s+)?(?:one|two|three|four|[1-4])\b(?!\s*(?:years?|months?|days?|%))", re.I)


def _joined(text: str, spec: Any) -> bool:
    """The clause wants every listed option, or may want it: "one work of 80% AND at least two works of 40%"."""
    if spec.assumed or len(spec.options) < 2:
        return False
    if len(_OR_NEXT_RE.findall(text)) >= len(spec.options) - 1:       # "a. One order ... OR b. Two orders ... OR c. Three orders"
        return False
    text = re.sub(r"\(\s*(?:rs\.?|rupees|inr|indian)[^()]*\)", " ", text, flags=re.I)       # "(Rupees three crore and four lakh only)"
    if re.search(rf"(?:{_AND_RE})[\s,]*(?:\(?[ivxa-d\d]{{1,3}}\)\s*)?(?:[a-z]+\s+){{0,6}}?(?:one|two|three|four|single|[1-4])\b(?!\s*\)?\s*(?:of\s+the|(?:[a-z]+\s+){{0,2}}years?|months?))", text, re.I):
        return True
    # The usual ladder (three smaller, two middling, one large) is a choice even when the word "or" is missing.
    ladder = sorted(spec.options, key=lambda o: o.count)
    bars = [o.threshold(spec.base_inr) for o in ladder]
    return not _OR_RE.search(text) and not (len({o.count for o in ladder}) == len(ladder) and bars == sorted(bars, reverse=True))


_ALONE_RE = re.compile(rf"\b(?:at\s*least|minimum(?:\s+of)?|not\s+less\s+than)\s+{_NUMBER}\s+(?:separate|different|distinct|such|similar|nos?\.?|numbers?\s+of)?\s*(?:similar\s+)?(?:works?|contracts?|orders?|projects?|assignments?)\b(?!\s+(?:each|of\s+(?:value|rs)|costing|valu))", re.I)


def _count_alone(solo: str, own: str, texts: list[str]) -> int | None:
    """"At least 3 separate works for ...", with no value here or in any other line on past works: the count is the condition."""
    m = _ALONE_RE.search(solo)
    others = [s for t in texts for s in sentences(t) if s not in own and re.search(r"\bsimilar\b|\bworks?\s+experience\b", s, re.I)]
    if not m or rules.find_amounts(own) or re.search(r"\d\s*%|per\s*cent", own, re.I) or any(rules.find_amounts(s) or re.search(r"\d\s*%", s) for s in others):
        return None
    return clause_company.number(m.group(1) or m.group(2))


def _every_option(values: list[tuple[CompanyWork, int]], spec: Any, strict: int) -> list[list[tuple[CompanyWork, int]]]:
    """The works that cover each option, no work used twice; an empty list for an option that is not covered."""
    left, out = sorted(values, key=lambda v: -v[1]), []
    for o in sorted(spec.options, key=lambda o: -o.threshold(spec.base_inr)):
        bar = o.threshold(spec.base_inr) + strict
        ok = [v for v in left if v[1] >= bar][:o.count] if bar > strict else []
        out.append(ok if len(ok) == o.count else [])
        left = [v for v in left if not any(v is x for x in ok)]
    return out


_GENERIC = {"road": "road roads", "bridge": "bridge bridges", "building": "building buildings", "water_supply": "water supply", "sewerage": "sewer sewerage drainage",
            "irrigation": "irrigation", "electrical": "electrical electrification electric", "solar": "solar", "railway": "railway track", "hvac_mechanical": "", "it": "",
            "facility_services": "", "horticulture": "horticulture", "supply": "supply supplies supplied", "consultancy": "consultancy", "transport": "transport transportation", "civil": ""}
_SIMILAR_WORDS = {"construction", "testing", "laid", "constructed", "providing", "laying", "execution", "new", "sitc", "treated"}
_KIND_WORDS = "|".join(sorted({x for v in _GENERIC.values() for x in v.split()} | {"civil", "highway", "highways", "culvert", "culverts", "flyover", "flyovers"}, key=len, reverse=True))
_ANY_KIND_RE = re.compile(rf"\b(?:{_KIND_WORDS})\b(?:\s+works?)?(?:\s*(?:,|/|\bor\b|,\s*or\b)\s*(?:{_KIND_WORDS})\b(?:\s+works?)?)+(?!\s*(?:,\s*)?(?:and\b|&))", re.I)
_GOVT_WORDS_RE = re.compile(r"\b(?:for|in|with|under|of|from|by)\s+(?:any\s+)?(?:the\s+)?(?:(?:central|state|semi|local|public|sector|govt|government|governments|psus?|undertakings?|autonomous|departments?|bod(?:y|ies)|"
                            r"organi[sz]ations?|authorit(?:y|ies))\b[\s,./&()-]*(?:(?:or|and)\s+)?(?:any\s+(?:other\s+)?(?=govt|government|public))?(?!of\b)){1,14}", re.I)
# "in MCGM / Semi Govt. / Govt.": the buyer's own name at the head of such a list.
_NAMED_GOVT_RE = re.compile(r"\b(?:in|with|for|under|of)\s+(?-i:[A-Z]{3,8})\s*[/,]\s*(?=(?:semi|govt|government|public|central|state|psu))", re.I)
_NAMED_GOVT_LIST_RE = re.compile(_NAMED_GOVT_RE.pattern + r"(?:(?:central|state|semi|local|public|sector|govt|government|psus?|undertakings?|departments?|bod(?:y|ies)|organi[sz]ations?)\b[\s,./&()-]*(?:or\s+)?)+", re.I)
_CLIENT_OF = r"any|other|central|state|semi|public|sector|local|autonomous|reputed|leading|premier|national|educational|research|academic|technical|scientific|govt\.?|government"
_CLIENT = (rf"(?:(?:{_CLIENT_OF})(?:\s*[-/]\s*|\s+))*(?:(?:govt|government)s?\b\.?(?:\s+of\s+(?:india|nct\s+of\s+delhi)\b)?|municipalit(?:y|ies)\b|psus?\b|sebs?\b|undertakings?\b|sectors?\b|bod(?:y|ies)\b|departments?\b|organi[sz]ations?\b|institut(?:e|ion)s?\b|universit(?:y|ies)\b|colleges?\b|private\s+(?:sector\s+)?compan(?:y|ies)\b|public\s+sector\s+(?:compan(?:y|ies)|enterprises?|units?|corporations?)\b|banks?\b|(?-i:[A-Z]{{3,8}}[a-z]?)\b)"
           r"(?:\s+of\s+repute\b)?(?:\s+of\s+(?:the\s+)?(?:govt|government)s?\b\.?(?:\s+of\s+(?:india|nct\s+of\s+delhi)\b)?)?"
           r"(?:\s+(?:departments?|bod(?:y|ies)|organi[sz]ations?|undertakings?|institutions?)\b)*")
# "for any project/station of NTPC/SEBs/Govt./Semi-Govt./PSU", "BMC /Semi Govt. /Govt. & Public Sector Organizations"
_CLIENT_LIST_RE = re.compile(rf"(?:\b(?:for|in|to|with|of|at|under)\s+)?(?:any\s+)?(?:(?:project|station|unit|site)s?(?:\s*/\s*(?:project|station|unit|site)s?)*\s+(?:of|in)\s+)?{_CLIENT}(?:(?:\s*(?:/|,|&|\band\b|\bor\b|\b(?:like|such\s+as|viz\.?|namely)\b))+\s*(?:{_CLIENT}|(?:any\s+)?(?:(?:large|big|reputed)\s+)?hospitals?\b|R\s*&\s*D\s+organi[sz]ations?\b))+(?<=[a-zA-Z.])(?:\s*,?\s*etc\b\.?)?", re.I)
_INSTITUTE = r"(?:(?:large|reputed|big|size|sized|educational|research|academic|autonomous|residential|technical|medical|central|state|government|govt)\s+)*(?:institut(?:e|ion)s?|universit(?:y|ies)|colleges?|schools?|autonomous\s+bod(?:y|ies))"
_INSTITUTES_RE = re.compile(rf"\b(?:at|in|for|with|of)\s+(?:an?\s+|any\s+)?{_INSTITUTE}(?:\s*(?:/|,|\bor\b|\band\b|&)\s*{_INSTITUTE})*", re.I)
_ANY_PUBLIC_RE = re.compile(r"\b(?:govt|government|psus?|sebs?|undertakings?|public\s+sector|departments?|bod(?:y|ies))\b", re.I)


def _client_lists(text: str, works: list[CompanyWork]) -> list[str]:
    """
    Lists of clients that every counted work answers. A list that takes any public body is answered by a public client; one
    that holds teaching and research institutes only is answered by such an institute. Capital letters alone ("STP, ETP")
    are no client.
    """
    out = []
    for m in _CLIENT_LIST_RE.finditer(text):
        said = m.group(0)
        if _ANY_PUBLIC_RE.search(said) or work_client.is_institute(said) and all(work_client.is_institute(w.client) for w in works):
            out.append(said)
    return out


_BARE_COUNT_RE = re.compile(r"\b(?:one|two|three|four|five|1|2|3|4|5)\b", re.I)


def _name_words(w: CompanyWork) -> set[str]:
    """What the name and the kind of a work show about it."""
    kinds = work_nature.nature_of(w.name).kinds or work_nature.nature_of(w.category).kinds
    if w.hypothetical:
        return {x for v in _GENERIC.values() for x in v.split()} | {"civil"}
    words = _spelled(w.name)
    words |= {x for k in kinds for x in _GENERIC.get(k, "").split()}
    if kinds & work_nature.CIVIL:
        words.add("civil")
    return {residue.singular(x) for x in words} | words


# "(including Earthwork of Canals and structures such as CD works, Falls, etc.)": an open list of examples widens a definition.
_EXAMPLES_RE = re.compile(r"\((?:including|such\s+as|like|e\.?\s*g\.?|viz\.?)\b(?:[^()]|\([^()]*\))*\betc\b[^()]*\)|\b(?:such\s+as|like)\b[^().;]*\betc\b\.?", re.I)


_E_AND_M_RE = re.compile(r"\b(?:and\s+|&\s*)?(?:e\s*&\s*m|electrical\s*(?:&|and)\s*mechanical)\b", re.I)


def _definition_left(text: str, words: set[str]) -> list[str]:
    """What a definition of similar work asks for that the matched works do not show. One item of an "or" list is enough."""
    text = _EXAMPLES_RE.sub(" ", text)
    # The object of the definition only: what follows the first full stop is another sentence.
    text = bounded(r"\s+(?:shall|will)\s+(?:only\s+)?be\s+(?:treated|considered|taken|deemed)\s+as\s+similar\s+works?\b", re.I).sub("", text)
    first = re.sub(r"\b(?:any|all)\s+(?:(?:type|kind)s?\s+of\s+)?(?=\w+\s+works?\b)", "", (sentences(text) or [text])[0], flags=re.I)
    # “Security audit of websites / mobile applications” in coastal areas: what follows the quoted kind goes with all of it.
    first, _, after = first.partition("”") if "”" in first else (first, "", "")
    parts = re.split(r"\b(?:including|along\s+with|together\s+with|with|having)\b", first, maxsplit=1, flags=re.I)
    head = parts[0]
    left = lambda s: residue.leftover(s, ["similar_work"], words=words | _SIMILAR_WORDS)  # noqa: E731
    items = [i for i in re.split(r",|/|\bor\b|\band/or\b", head, flags=re.I) if i.strip()]
    # "roads / drains / culverts works in this district": what trails the list goes with every item of it.
    trail = re.search(r"\bworks?\s+((?:in|for|from|under|using|through|against|on|to|exclusively|at|by|after|with|as|of\s+(?:an?\s+)?\w+\s+nature)\b.*)$", items[-1], re.I) or re.search(r"\w[”\"’']?\s+((?:in|at|under|using|through|exclusively|from|done|executed)\b.*)$", items[-1], re.I) if len(items) > 1 else None
    if trail:
        items[-1] = items[-1][:trail.start(1)]
    if len(items) > 1:
        items = [j for i in items for j in re.split(r"\band\b|&", i, flags=re.I) if j.strip()]
    shown = {residue.singular(x) for x in words}
    out = [] if any(not left(i) and any(residue.singular(x) in shown for x in re.findall(r"[a-zऀ-ॣ]{2,}", i.lower())) for i in items) else (left(head) or [squash(head)[:120]])
    if trail:
        out += left(trail.group(1))
    if after.strip(" .,;:)"):
        out += left(after)
    if len(parts) > 1:
        out += residue.leftover(first[len(head):], ["similar_work"], words=words | _SIMILAR_WORDS)
    return out


# "Works of similar nature shall be understood as ...": a definition in other words than the usual "similar work means".
_DEFINES_RE = re.compile(r"\bsimilar\b[^.;]{0,50}?\b(?:means?|meant|mean|defin\w*|denot\w*|refers?|includes?|compris\w*|constru\w*(?!ction)|impl(?:y|ies)|signif\w*|understood|interpret\w*|covers?|consists?|"
                         r"are\s+those|i\.?\s?e|viz|shall\s+be\s+(?:taken|treated|deemed|considered\s+(?:as|to))|only\s+those)\b", re.I)


def _size_words(text: str, s: work_size.Size) -> re.Pattern:
    """The words around a size the matched works were compared with: "having capacity of not less than 160 KVA"."""
    quote = r"\s+".join(re.escape(x) for x in text[s.start:s.end].split()) if text[s.start:s.end].strip() else r"(?!)"
    return re.compile(rf"(?:\b(?:of|with|having|a|an|the|and|for|in|total|minimum|min|at\s*least|not\s+less\s+than|no\s+less\s+than|capacity|span|length|dia|diameter|size|area|built\s*-?\s*up|plinth|rated|rating)\b[\s.]*)*{quote}"
                      r"(?:[\s,]*\b(?:or\s+(?:above|more|higher)|and\s+(?:above|more)|dia(?:meter)?|span|length|long|capacity|in\s+length|size|each)\b)*", re.I)


_ONE_GOVT_RE = bounded(r",?\s*\b(?:(?:out\s+)?of\s+which|and|both|them)?\s*,?\s*(?:at\s*least\s+)?one\s+(?:work\s+)?(?:must|should|shall)\s+(?:be|have\s+been)\s+(?:for|with|in)\s+(?:a\s+|any\s+)?(?:government|govt\.?)(?:\s+(?:department|body|organi[sz]ation|client))?", re.I)
# "no enhancement for later years is allowed"
_NO_RAISE_RE = re.compile(r"\b(?:and\s+)?no\s+(?:enhancement|escalation|updation|indexation)\b[^.;]*", re.I)


_PERIOD_OF_RE = re.compile(rf"\b(?:the\s+)?(?:said\s+)?period\s+of\s+{clause_company._N}\s*years\b", re.I)
_AND_THIS_YEAR_RE = re.compile(r"(?:\bi\.?\s*e\.?,?\s*)?\bthe\s+current\s+(?:financial\s+)?year\s+and\s+(?:the\s+)?(?:last|previous|preceding)\s+(?P<n>\d|one|two|three|four|five|six|seven)\s+(?:financial\s+)?years?(?:\s*\(\s*ending\s+(?:month\s+of\s+)?march(?:\s+prior\s+to\s+(?:the\s+)?(?:bid|tender)\s+opening)?\s*\))?", re.I)


def _client_words(text: str, works: list[CompanyWork]) -> list[Any]:
    """What a clause says of the clients the works were done for, as far as every one of these works answers it."""
    out: list[Any] = []
    if works and all(work_client.is_public(w.client) for w in works):
        out += [re.compile(r"(?:शासकीय|सरकारी)(?:\s*/\s*अर्[धद्]*\s*-?\s*(?:शासकीय|सरकारी))?\s+विभाग(?:ों)?(?:\s+में)?"), _GOVT_WORDS_RE, _NAMED_GOVT_LIST_RE, *_client_lists(text, works), _OR_PRIVATE_RE]
    if works and all(work_client.is_institute(w.client) for w in works):
        out.append(_INSTITUTES_RE)
    return out


_OR_PRIVATE_RE = re.compile(r"\b(?:or|/|and/or)\s*(?:any\s+|for\s+|in\s+)?(?:reputed\s+)?private\s+(?:limited\s+|ltd\s+)?(?:organi[sz]ations?|compan(?:y|ies)|sector|firms?|bod(?:y|ies)|clients?|parties)\b", re.I)


def _answered(row: Evaluation, solo: str, own: str, texts: list[str], spec: Any, sub_text: list[str], works: list[CompanyWork], sizes: work_size.Needed) -> None:
    """Tell the leftover check what the matched works answer, and add what a definition elsewhere in the tender still asks."""
    row.words, row.unread = set.intersection(*(_name_words(w) for w in works)) if works else set(), []
    row.read = [_CUTOFF_SAID_RE, _MONTH_END_RE, _LATE_WORKS_RE, _WHO_BIDS_RE, _ENDS_AT_BID_RE, _ENDS_LAST_MONTH_RE, _BETWEEN_RE, _NO_RAISE_RE, _DONE_AFTER_RE, re.compile(r"\bending\s+(?:on\s+)?(?:the\s+)?\d{1,2}(?:[./-]\d{1,2}[./-]|(?:st|nd|rd|th)?\s*(?:of\s+)?(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[\s.,]*)20\d\d", re.I), _ANY_KIND_RE if any(
        x in row.words for m in _ANY_KIND_RE.finditer(solo) for x in re.findall(r"[a-z]+", m.group(0).lower()) if x not in ("work", "works", "or")) else ""]
    for m in _PERIOD_RE.finditer(solo):
        if window_years(m.group(0)) == spec.window_years:
            row.read.append(m.group(0))
    row.read += [m.group(0) for m in _PERIOD_OF_RE.finditer(solo) if clause_company.number(m.group(1)) == spec.window_years]
    row.read += [re.sub(r"^\w+\s*,?\s*", "", m.group(0)) for m in _YEARS_AS_ON_RE.finditer(solo)]
    if (fys := named_financial_years(solo)) and _IN_YEARS_RE.search(solo) and (len(fys) == spec.window_years or len(fys) == 1):
        row.read += [re.compile(r"\b(?:in|during)\s+(?:the\s+)?financial\s+years?\s+(?=f\.?\s*y|20)", re.I), bounded(rf"(?:\bi\.?\s*e\.?\s*,?\s*)?[(\[]?\s*{_FY_LIST}", re.I)]
    # "over the last three years i.e. the current financial year and the last three financial years"
    row.read += [m.group(0) for m in _AND_THIS_YEAR_RE.finditer(solo) if clause_company.number(m.group("n")) == spec.window_years]
    row.read += [bounded(r"\s+\S+$").sub("", m.group(0)) for m in YEARS_PRIOR_RE.finditer(solo) if window_years(m.group(0)) == spec.window_years]
    for s in sentences(own):
        if rules._ESC_RE.search(s) and spec.escalation_stated:
            row.read.append(s)
            row.unread += _raising_left(s) if not rules.find_amounts(s) else []
        elif re.search(r"\bprivate\b", s, re.I) and not _BARE_COUNT_RE.search(s) and not rules.find_amounts(s) and len(sentences(own)) > 1:
            row.read.append(s)              # a government client answers any term for private works
        elif s in sub_text and all(w.role == "prime" or w.role == "jv" and w.share_pct for w in works) and not _BARE_COUNT_RE.search(s):
            row.read.append(s)
        elif works and _BARRED_RE.match(s):
            row.read.append(s)              # none of the counted works is of the kind it shuts out
        elif _GOVT_RULE_RE.search(s) and set(re.findall(r"[a-z]+", s.lower())) <= _GOVT_TERMS and all(work_client.is_public(w.client) for w in works):
            row.read.append(s)
    row.read.append(bounded(r",?\s*\b(?:whether|either)\s+as\s+(?:an?\s+)?(?:main|prime|principal)\s+contractors?\s+or\s+(?:as\s+)?(?:an?\s+)?sub\s*-?\s*contractors?\b", re.I))       # lets more works in
    if any(work_client.is_public(w.client) for w in works):
        row.read.append(_ONE_GOVT_RE)
    if works and not sizes.unclear:
        row.read += [_size_words(solo, s) for s in sizes.sizes]
    if not works:       # a list of clients only narrows what counts, so it cannot undo a failure
        row.read += [_GOVT_WORDS_RE, _NAMED_GOVT_LIST_RE, *_client_lists(solo, works)]
    row.read += _client_words(solo, works)
    if works and all(work_client.is_public(w.client) for w in works):
        blank_govt = lambda d: _GOVT_WORDS_RE.sub(" ", _NAMED_GOVT_LIST_RE.sub(" ", d))  # noqa: E731
    else:
        blank_govt = lambda d: d  # noqa: E731
    # The counts that carry a figure were tested. A further count without one ("and one flyover work") was not.
    counted, bare = rules.count_phrases(solo)
    row.read += [re.compile(rf"\b0?(?:{'|'.join(re.escape(c) for c in counted)})(?![\w.])(?!\s+of\s+the\b)(?:\s*\(\s*\w+\s*\))?", re.I)] if counted and not bare else []
    row.unread += bare
    row.read.append(rules._RULE_RE)
    if not works:       # a definition only narrows what counts, so it cannot undo a failure
        row.read += [s for s in sentences(own) if work_nature.similar_work_definition(s) and not rules.find_amounts(s)]
        return
    definitions = []
    blank = lambda d: re.sub("|".join(_size_words(d, s).pattern for s in work_size.sizes(d)) or r"(?!)", " ", d, flags=re.I) if not sizes.unclear else d  # noqa: E731
    for t in texts:
        for s in sentences(t):
            d = work_nature.similar_work_definition(s)
            if d and s in own and (rules.find_amounts(d) or re.search(r"\d\s*%", d)):
                continue        # "Similar work: 1 x 80% ..." states the figures; the whole sentence is checked as a clause
            if d:
                definitions.append(d)
                if s in own:
                    row.read.append(d)
            elif s not in own and _DEFINES_RE.search(s) and not rules.find_amounts(s) and not re.search(r"\d\s*%", s):
                row.unread += residue.leftover(s, ["similar_work"], words=row.words | _SIMILAR_WORDS)
    for d in dict.fromkeys(definitions):
        for w in works:         # one work may show one item of an "or" list and the next work another
            row.unread += _definition_left(blank_govt(blank(_E_AND_M_RE.sub(" ", d) if _E_AND_M_RE.search(w.name) else d)), _name_words(w))
        row.read.append(re.compile(r"\bsimilar\s+(?:nature\s+(?:of\s+)?)?(?:completed\s+)?works?\b[^.;]{0,40}?\b(?:means?|shall\s+mean|(?:is|are)\s+defined\s+as|refers?\s+to|includes?|:)", re.I))
    row.words |= _SIMILAR_WORDS


# "80% capacity (MLD)", "60% of the length": a share of the size of this work.
_SIZE_SHARE_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)\s*(?:of\s+)?(?:the\s+)?(?:(?:plant|design|designed|installed|total|proposed|tendered|required)\s+){0,2}(capacity|length|quantity|area|size)\b", re.I)


def _by_size(req: Any, solo: str, own: str, ctx: Context, spec: Any, unit: work_size.Size, texts: list[str], definitions: list[str]) -> Evaluation:
    """Similar work measured by size: the same options and period, with each work's size in the place of its value."""
    k = 1000        # whole numbers: litres of an MLD, watts of a KW
    works = [replace(w, value_inr=max((s.value for s in work_size.sizes(w.name) if s.what == unit.what), default=0) * k) for w in ctx.company.works]
    options = [rules.SimilarWorkOption(o.count, amount_inr=int(round(unit.value * k * o.pct / 100))) for o in spec.options if o.pct]
    size = lambda v: work_size.Size(unit.what, v / k).label  # noqa: E731
    row = Evaluation("NEEDS_REVIEW", "similar_work", confirmable=True, need="; or ".join(
        f"{o.count} work{'s' if o.count > 1 else ''} of {size(o.amount_inr)}{' each' if o.count > 1 else ''}" for o in sorted(options, key=lambda o: o.count)))
    if not ctx.company.works:
        return replace(row, status="MISSING", confirmable=False, rationale="No completed works are in your papers.", how_to_fix="Add your completed works in Company › Completed works.")
    if not options or spec.assumed:
        return replace(row, need="See clause", clause_unclear=True, rationale="The clause compares sizes in a way we could not read.", how_to_fix="Compare the size on your completion certificates with the clause.")
    at = rules.SimilarWorkSpec(options, window_years=spec.window_years, base_inr=1, window_stated=spec.window_stated)
    need = work_nature.required_nature(solo, definitions, ctx.tender.title, ctx.tender.scope)
    none = work_size.Needed([])
    counted = [c for w in works if (c := _count_work(w, solo, at, _windows(solo, ctx, at.window_years), need, ctx, "?", definitions, none, "?"))]
    row.have = f"Largest: {size(max((c.work.value_inr for c in counted), default=0))}" if any(c.work.value_inr for c in counted) else "No size shown"
    row.rationale = f"The tender asks for {row.need}, completed in the last {at.window_years} years. This work is {unit.label}."
    for o in sorted(options, key=lambda o: o.count):
        ok = [c for c in counted if c.sure is not None and c.work.value_inr >= o.amount_inr]
        if len(ok) >= o.count:
            _answered(row, solo, own, texts, at, [], [c.work for c in ok[:o.count]], none)
            row.read = [*row.read, _SIZE_SHARE_RE, re.compile(r"\(\s*(?:mld|kva|kw|mw|km|tph|tpd)\s*\)", re.I)]
            return replace(row, status="COMPLIANT", confirmable=False, rationale=f"{row.rationale} You have {o.count}.",
                           evidence=[{"kind": "work", "label": f"{c.work.name} ({size(c.work.value_inr)}, completed {c.work.latest:%Y})"[:200]} for c in ok[:o.count]])
    for o in options:
        if sum(1 for c in counted if c.work.value_inr >= o.amount_inr or not c.work.value_inr) >= o.count:
            why = next((f"“{c.work.name}”: {c.why[0]}" for c in counted if c.why and c.work.value_inr >= o.amount_inr), "the names of your works do not show their size")
            return replace(row, rationale=f"{row.rationale} You may meet it, but {why}.", how_to_fix="Compare the size on your completion certificates with the clause.")
    _answered(row, solo, own, texts, at, [], [], none)
    row.read = [*row.read, _SIZE_SHARE_RE]
    return replace(row, status="NON_COMPLIANT", confirmable=False, disqualifier=f"Similar work: {row.need} needed", shortfall={"text": f"{row.need} needed"},
                   rationale=f"{row.rationale} Your listed works are smaller or of another kind.",
                   how_to_fix="If you have finished a larger work that is not listed, add it. Otherwise a joint venture partner with that work is the usual route, if this tender allows one.")


_ADD_UP_RE = re.compile(r"\b(?:cumulative|aggregate|combined|total)\s+(?:value|cost|amount|worth)\b", re.I)


def _cumulative(text: str, spec: Any) -> int | None:
    """The bar when a clause adds the values of all works up and names no number of works."""
    figures = set(rules.find_amounts(text))
    if not (spec.assumed and _ADD_UP_RE.search(text) and len(figures) == 1 and not re.search(r"\d\s*%", text)) or rules._COUNT_RE.search(text):
        return None
    return figures.pop()


def _added_up(row: Evaluation, counted: list[_Counted], bar: int, spec: Any, solo: str, own: str, texts: list[str], sub_text: list[str], limits: work_size.Needed) -> Evaluation:
    sure, most = sum(k.sure or 0 for k in counted), sum(k.possible for k in counted)
    row.need, row.have = f"Works adding up to {fmt_inr(bar)}", f"{fmt_inr(sure)} in all"
    row.rationale = f"The tender asks for works adding up to {fmt_inr(bar)} in the last {spec.window_years} years. Yours add up to {fmt_inr(sure)}."
    works = [k.work for k in counted if k.sure is not None]
    _answered(row, solo, own, texts, spec, sub_text, works if sure >= bar else [], limits)
    row.read.append(re.compile(rf"\bof\s+{_ADD_UP_RE.pattern}|{_ADD_UP_RE.pattern}", re.I))
    if sure >= bar:
        return replace(row, status="COMPLIANT", confirmable=False, evidence=[{"kind": "work", "label": f"{w.name} ({fmt_inr(w.value_inr)}, completed {w.latest:%Y})"[:200]} for w in works[:8]])
    if most >= bar:
        why = next((f"“{k.work.name}”: {k.why[0]}" for k in counted if k.why), "one of your works is right at the limit")
        return replace(row, rationale=f"{row.rationale} You may meet it, but {why}.", how_to_fix="Open the clause and your completion certificates, then confirm.")
    gap = _short(sure, bar)
    return replace(row, status="NON_COMPLIANT", confirmable=False, shortfall=gap, disqualifier=f"Similar work: {gap['text'].lower()}",
                   how_to_fix="If you have finished other works in this period that are not listed, add them.")


# "6 करोड़ रुपये का एक समान कार्य"
_HI_MONEY_FIRST_RE = bounded(r"((?:(?:न्यूनतम|कम\s+से\s+कम)\s+)?(?:रु\.?\s*|₹\s*)?\d+(?:\.\d+)?\s*(?:करोड़|लाख)\s+(?:रुपये|रुपए|रु\.?)?\s*(?:मूल्य\s+|लागत\s+)?का)\s+((?:एक|1)\s+समान\s+(?:प्रकृति\s+का\s+)?कार्य)")
_HI_VALUE_FIRST_RE = re.compile(r"((?:अनुमानित|प्राक्कलित)\s+लागत\s+(?:का|के|की)\s+\d{1,3}\s*(?:%|प्रतिशत))\s+(?:मूल्य\s+|राशि\s+)?(?:का|के)\s+((?:एक|दो|तीन)\s+(?:समान\s+)?(?:प्रकृति\s+(?:का|के)\s+)?कार्य)")


_QUOTED_KIND_RE = re.compile(r"\b(?:works?|contracts?|jobs?|orders?|experience)\s+(?:of|in|for)\s+[“\"”](?P<d>[^“”\"]{5,200})[”\"“]", re.I)


# "similar services of providing Manpower (Sanitation/ Housekeeping) services, over the last three years"
_SIMILAR_OF_RE = re.compile(r"\bsimilar\s+(?:completed\s+)?(?:works?|services?)\s+of\s+(?P<d>(?:providing|construction|supply|supplying|laying|execution|installation)\b[^.;,]{5,120}?)(?=,|;|\.\s|\s+(?:of\s+value|costing|worth|valu\w+|during|within|in\s+the\s+last|over\s+the)\b)", re.I)


def _on_similar_works(text: str) -> list[str]:
    """The sentences that say what a similar work is, or ask for some: all that the count and the leftover check look at."""
    return [s for s in sentences(text) if re.search(r"\bsimilar\b|\bworks?\s+experience\b", s, re.I) or _DEFINES_RE.search(s) or work_nature.similar_work_definition(s)]


def _works_raised(text: str) -> list[re.Match]:
    return [m for s in sentences(text) if _RAISED_RE.search(s) and re.search(r"\bworks?\b", s, re.I) and not re.search(r"turn\s*-?\s*over", s, re.I) and (m := rules._ESC_RE.search(s))]


def _on_sub_contracts(text: str) -> list[str]:
    return [s for s in sentences(text) if _SUB_RE.search(s) and re.search(r"experience|work", s, re.I)]


def _on_jv_works(text: str) -> list[str]:
    return [s for s in sentences(text) if _JV_WORK_RE.search(s) and re.search(r"\b(?:experience|works?)\b", s, re.I) and re.search(r"\b(?:executed|done|completed|experience|earlier|past|previous)\b", s, re.I)]


def _similar_work(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    own = " ; ".join(s for s in sentences(text) if not re.search(r"turn\s*-?\s*over|net\s*-?\s*worth|solvency", s, re.I)) or text
    solo = " ; ".join(s for s in sentences(own) if not _JV_SENT_RE.search(s)) or own
    # "credentials of a similar nature of completed work of the minimum value of 40%": one work
    solo = re.sub(r"\b(?:a|any)\s+(?=(?:similar\s+nature\s+of\s+(?:completed\s+)?|similar\s+(?:completed\s+)?)works?\s+of\b)", "one ", solo, flags=re.I)
    # "road work of Rs. 8 Crore under one single agreement": one work
    if re.search(r"\b(?:under|in|through)\s+(?:one\s+|a\s+)?single\s+(?:agreement|contract|work\s*order|order)\b", solo, re.I) and not rules.count_phrases(solo)[0]:
        solo = re.sub(r"\b(completed|executed)\s+(?=(?:[a-z]+\s+){0,3}work\s+(?:of|costing)\b)", r"\1 one ", solo, count=1, flags=re.I)
    # "अनुमानित लागत के 50 प्रतिशत मूल्य का एक समान कार्य": the count is written after its figure
    solo = _HI_MONEY_FIRST_RE.sub(r"\2 \1", solo)
    solo = _HI_VALUE_FIRST_RE.sub(r"\2 \1", solo)
    pseudo = SimpleNamespace(title="", exact_snippet=solo, numeric_value=getattr(req, "numeric_value", None) if primary else None,
                             unit=getattr(req, "unit", None))
    spec = rules.similar_work_spec_from_requirement(pseudo, estimated_inr=ctx.tender.estimated_inr, authority=ctx.tender.authority)
    texts = ctx.scan("kinds", _on_similar_works)
    definitions = ctx.scan("defines", lambda t: [d] if (d := work_nature.similar_work_definition(t)) else [])
    # “the work of "Supply, Installation and Commissioning of High Mast Lighting system"”: the quoted words are the kind asked for.
    if not definitions and (quoted := _QUOTED_KIND_RE.search(own) or _SIMILAR_OF_RE.search(own)):
        definitions = [quoted.group("d").strip(" .,")]
    if spec is not None and not spec.escalation_stated and (raised := next(iter(ctx.scan("raised", _works_raised)), None)):
        spec.escalation_stated, spec.escalation_pct = True, float(raised.group(1))
    plain = _SIZE_SHARE_RE.sub(" ", solo)
    limits = work_size.needed(" ; ".join([plain, *(d for d in definitions if d not in solo)]))
    show = fmt_inr
    if spec is not None and (share := _SIZE_SHARE_RE.search(solo)):
        # "one work of 80% capacity (MLD)": the share is of the size of this work, not of its cost.
        unit = next((s for s in work_size.sizes(ctx.tender.title) if s.what in ("mld", "kva", "kw", "km", "tph", "tpd", "beds")), None)
        if unit is None or rules.find_amounts(solo):
            return replace(Evaluation("NEEDS_REVIEW", "similar_work", confirmable=True, clause_unclear=True), need="See clause",
                           rationale=f"The clause compares the {share.group(2).lower()} of your past work with this work, and we could not read the size of this work.",
                           how_to_fix="Compare the size on your completion certificates with the clause.")
        return _by_size(req, solo, own, ctx, spec, unit, texts, definitions)
    if limits.sizes and (spec is None or spec.assumed) and not limits.unclear and not re.search(r"\d\s*%", solo) and not rules.find_amounts(solo) and not _AGG_RE.search(solo):
        # Only a size is asked: every work that shows it counts, whatever it cost.
        one = rules._COUNT_RE.search(re.sub(r"\b(?:in|under|through)\s+(?:a\s+|one\s+)?single\s+\w+", " ", plain, flags=re.I))
        n = rules._COUNT_WORDS[next(g for g in one.groups() if g).lower()] if one else 1
        window = window_years(solo)
        spec = rules.SimilarWorkSpec([rules.SimilarWorkOption(n, amount_inr=1)], window_years=window or rules.DEFAULT_WINDOW_YEARS, base_inr=1, window_stated=window is not None)
        show = lambda v: ", ".join(s.label for s in limits.sizes)  # noqa: E731
    need = work_nature.required_nature(solo, definitions, ctx.tender.title, ctx.tender.scope)
    row = Evaluation("NEEDS_REVIEW", "similar_work", confirmable=True)
    if spec is not None and not spec.assumed:
        row.need = "; or ".join(f"{o.count} work{'s' if o.count > 1 else ''} of {show(o.threshold(spec.base_inr))}"
                                f"{' each' if o.count > 1 else ''}" for o in sorted(spec.options, key=lambda o: o.count)
                                if o.threshold(spec.base_inr))
    if not ctx.company.works:
        return replace(row, status="MISSING", confirmable=False, rationale="No completed works are in your papers.",
                       how_to_fix="Add your completed works in Company › Completed works.")
    if spec is None:
        return replace(row, clause_unclear=True, how_to_fix="Read the clause and compare it with your completed works.",
                       rationale="The clause gives no value we could use, and the estimated cost was not found.")
    sub_text = [*_on_sub_contracts(own), *ctx.scan("sub", _on_sub_contracts)]
    sub_rule = "no" if any(_SUB_NO_RE.search(s) for s in sub_text) else "yes" if any(_SUB_YES_RE.search(s) for s in sub_text) else "?"
    jv_text = [*_on_jv_works(own), *ctx.scan("jv works", _on_jv_works)]
    jv_rule = "no" if any(_SUB_NO_RE.search(s) for s in jv_text) else "share" if any(_SHARE_ONLY_RE.search(s) for s in jv_text) else "stated" if jv_text else "?"
    # A sentence with a second "shall" may ask for something else as well.
    sub_text = [s for s in [*sub_text, *jv_text] if len(re.findall(r"\b(?:shall|should|must|will|(?:are|is)\s+to)\b", s, re.I)) < 2]
    windows = _windows(solo, ctx, spec.window_years)
    _answered(row, solo, own, texts, spec, sub_text, [], limits)
    counted = [k for w in ctx.company.works if (k := _count_work(w, solo, spec, windows, need, ctx, sub_rule, definitions, limits, jv_rule))]
    if (bar := _cumulative(solo, spec)) is not None:
        return _added_up(row, counted, bar, spec, solo, own, texts, sub_text, limits)
    joined = _joined(solo, spec)
    strict = 1 if re.search(r"\b(?:more\s+than|exceeding)\b", solo, re.I) and not re.search(r"not\s+less|at\s*least|minimum|or\s+more", solo, re.I) else 0

    def meets(values: list[tuple[CompanyWork, int]], low: bool):
        for o in sorted(spec.options, key=lambda o: o.count):
            bar = o.low_threshold(spec.base_inr) if low and o.low_threshold(spec.base_inr) != o.threshold(spec.base_inr) else o.threshold(spec.base_inr) + strict
            ok = sorted((v for v in values if v[1] >= bar), key=lambda v: -v[1])
            if bar > strict and len(ok) >= o.count:
                return o, ok[:o.count]
        return None, []

    sure = [(k.work, k.sure) for k in counted if k.sure is not None]
    maybe = [(k.work, k.possible) for k in counted]
    best = max(sure, key=lambda v: v[1], default=None) or max(maybe, key=lambda v: v[1], default=None)
    row.have = f"Best: {fmt_inr(best[1] if sure else best[0].value_inr)}" if best else "No work in the period"
    rule_text = row.need or "the usual rule"
    period = f"completed in the last {spec.window_years} years"

    if spec.assumed and (n := _count_alone(solo, own, texts)):
        spec, period = rules.SimilarWorkSpec([rules.SimilarWorkOption(n, amount_inr=1)], window_years=spec.window_years, base_inr=1, window_stated=spec.window_stated), period
        rule_text = row.need = f"{n} work{'s' if n > 1 else ''} of any value"
    if spec.assumed:
        opt, _ = meets(maybe, True)
        has_figures = bool(rules.find_amounts(solo) or re.search(r"\d\s*%", solo))
        first = ("The clause has figures we could not match to a number of works." if has_figures
                 else "The clause does not state a value.")
        usual = "; or ".join(f"{o.count} of {fmt_inr(o.threshold(spec.base_inr))}" for o in sorted(spec.options, key=lambda o: o.count))
        return replace(row, need="See clause", clause_unclear=True, how_to_fix="Read the clause for the value it needs, or ask in the pre-bid meeting.",
                       rationale=f"{first} The usual rule (assumed, not from this tender) is {usual}. By that rule you would "
                                 f"{'have enough' if opt else 'fall short'}.")
    unresolved = [o for o in spec.options if not o.threshold(spec.base_inr)]
    opt, matched = meets(sure, False)
    if joined and spec.options:
        opt = None
        each = _every_option(sure, spec, strict)
        if not all(each) and _ONE_MORE_RE.search(solo) and not _OR_RE.search(solo) and not all(_every_option(maybe, spec, strict)):
            o = next(o for o, got in zip(sorted(spec.options, key=lambda o: -o.threshold(spec.base_inr)), _every_option(maybe, spec, strict)) if not got)
            txt = f"{o.count} more work{'s' if o.count > 1 else ''} of {fmt_inr(o.threshold(spec.base_inr))} or above needed"
            return replace(row, status="NON_COMPLIANT", confirmable=False, disqualifier=f"Similar work: {txt}", shortfall={"text": txt[0].upper() + txt[1:], "works_needed": o.count}, read=[*row.read, _ONE_MORE_RE],
                           rationale=f"The tender asks for all of these: {rule_text.replace('; or ', '; and ')}, {period}. {txt[0].upper() + txt[1:]}.", how_to_fix="If you have finished more works of this kind in the period, add them in Company › Completed works.")
        if not all(each):
            return replace(row, clause_unclear=True, how_to_fix="Read the clause and check that you have every work it asks for.",
                           rationale=f"The clause seems to ask for all of these together, not any one: {rule_text.replace('; or ', '; and ')}. "
                                     "Your listed works do not clearly cover all of them.")
        opt, matched = max(spec.options, key=lambda o: o.count), [w for ws in each for w in ws]
    if (wants := _ONE_GOVT_RE.search(solo)) and (opt or meets(maybe, True)[0]) and counted and not any(work_client.is_public(k.work.client) or not k.work.client or k.work.hypothetical for k in counted) and all(work_client.is_private(k.work.client) for k in counted):
        return replace(row, status="NON_COMPLIANT", confirmable=False, disqualifier="Similar work: none is for a government client", shortfall={"text": "One work for a government client needed", "works_needed": 1}, read=[*row.read, wants.group(0)],
                       rationale=f"The tender asks for {rule_text}, {period}, and at least one of them for a government client. Your works of this size are all for private clients.",
                       how_to_fix="If you have finished such a work for a government client that is not listed, add it.")
    if opt:
        row.rationale = f"The tender asks for {rule_text}, {period}. You have {opt.count}."
        row.evidence = [{"kind": "work", "label": f"{w.name} ({fmt_inr(w.value_inr)}, completed {w.latest:%Y})"[:200]} for w, _ in matched]
        _answered(row, solo, own, texts, spec, sub_text, [w for w, _ in matched], limits)
        extra = _QTY_RE.search(solo) if limits.unclear or not limits.sizes else None
        if extra or _AGG_RE.search(solo):
            what = f"a size ({extra.group(0)})" if extra else "a combined value"
            return replace(row, evidence=[], rationale=row.rationale + f" The clause also mentions {what}, which your papers do not show.",
                           how_to_fix="Check the size or quantity on your completion certificate against the clause.")
        return replace(row, status="COMPLIANT", confirmable=False)

    opt, matched = meets(maybe, True)
    if opt or unresolved:
        reasons = []
        for k in counted:
            if any(k.work is w for w, _ in matched):
                reasons += [f"“{k.work.name}”: {r}" for r in k.why]
        if not reasons and opt:
            reasons.append("the clause gives more than one figure, or your work is right at the limit")
        fix = "Open the clause and your completion certificate, then confirm."
        if any("date" in r for r in reasons):
            fix = "Add the exact completion date in Company › Completed works."
        elif any("share" in r for r in reasons):
            fix = "Add your share in the joint venture in Company › Completed works."
        return replace(row, how_to_fix=fix, clause_unclear=not any("not entered" in r or "exact date" in r for r in reasons),
                       rationale=f"The tender asks for {rule_text}, {period}. You may meet it, but " + "; ".join(reasons[:3] or ["part of the clause could not be read"]) + ".")
    gaps = []
    for o in spec.options:
        bar = o.threshold(spec.base_inr) + strict
        gaps.append((o.count - sum(1 for _, v in sure if v >= bar), bar, o))
    short, bar, o = min(gaps, key=lambda g: (g[0], g[1]))
    # The works that fall under the bar: name the best of them, so the size of the gap is plain.
    if show is not fmt_inr:
        txt = f"{short} work{'s' if short > 1 else ''} of {show(bar)} or above needed, and your listed works do not show it"
        return replace(row, status="NON_COMPLIANT", have=row.have, confirmable=False, disqualifier=f"Similar work: {txt}", shortfall={"text": txt[0].upper() + txt[1:], "works_needed": short},
                       rationale=f"The tender asks for {rule_text}, {period}. {txt[0].upper() + txt[1:]}.",
                       how_to_fix="If you have finished a work of this size that is not listed, or its name leaves the size out, add it. Otherwise a joint venture partner is the usual route.")
    under = max((v for _, v in (sure or maybe) if v < bar), default=0)
    if spec.base_inr == 1:      # only a number of works is asked
        txt = f"{short} more work{'s' if short > 1 else ''} needed"
        return replace(row, status="NON_COMPLIANT", have=f"{o.count - short} works in the period", confirmable=False, disqualifier=f"Similar work: {txt}", shortfall={"text": txt[0].upper() + txt[1:], "works_needed": short},
                       rationale=f"The tender asks for {rule_text}, {period}. {txt[0].upper() + txt[1:]}.", how_to_fix="If you have finished more works of this kind in the period, add them in Company › Completed works.")
    more = f"{short} more work{'s' if short > 1 else ''}" if short < o.count else f"{short} work{'s' if short > 1 else ''}"
    txt = f"{more} of {fmt_inr(bar)} or above needed" + (f"; your best below that is {fmt_inr(under)}" if under and short < o.count else
                                                          f"; your best is {fmt_inr(under)}" if under else "")
    return replace(row, status="NON_COMPLIANT", confirmable=False, disqualifier=f"Similar work: {txt}",
                   shortfall={"text": txt[0].upper() + txt[1:], "amount_inr": int(bar - under) if under and short == 1 else None, "works_needed": short,
                              "work_value_inr": int(bar)},
                   rationale=f"The tender asks for {rule_text}, {period}. {txt[0].upper() + txt[1:]}.",
                   how_to_fix="If you have finished a larger work that is not listed, add it. Otherwise a joint venture partner with that work is the "
                              "usual route, if this tender allows one.")
