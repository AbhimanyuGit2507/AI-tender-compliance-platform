"""
Reading a notice written in an Indian language: what the AI is asked, and how its answer is checked against the page.

The AI reads the notice in its own language, quotes its own words and explains them in English. Rules then check every
figure and date on a view of the page with its tender words in English (tender_glossary). In these languages an amount
often stands before its name ("₹5,000 as EMD"), so the rules for English notices are not used here: a value counts when
it touches its name, before or after. Where the page does not settle a value the reader is told to check it.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import replace
from datetime import datetime
from typing import Any

from app.services.citations import RELOCATED, VERIFIED, PageIndex, verify
from app.services.dates_parse import find_dates
from app.services.languages import LANGUAGES, fold_digits, name_of
from app.services.money_parse import find_money, format_inr, header_scale
from app.services.nit_facts import _LEAST, LABELS, same_amount
from app.services.tender_glossary import _CLOCK_WORDS, _PARTS, _SCALE_STEMS, _TERMS, IN_WORDS, View, english_view, to_english

GLOSSARY = hashlib.sha256(repr([sorted((k, sorted(v.items())) for k, v in t.items()) for t in (_TERMS, _SCALE_STEMS, _PARTS, _CLOCK_WORDS)]).encode()).hexdigest()[:8]
RULES = 2  # raise when the checks below change what a read says


def reader_version(standard: str, language: str) -> str:
    """Reads in a language are kept apart from ordinary ones, and are redone when the prompt, glossary or checks change."""
    asked = hashlib.sha256((header_note(language) + requirements_note(language)).encode()).hexdigest()[:6]
    return f"{language}{RULES}-{asked}{GLOSSARY[:6]}-{standard[3:]}"[:32]


def artifact_key(file_sha256: str, language: str | None) -> str:
    """Under which name a read is stored, so a reading in a language never replaces the ordinary one of the same file."""
    return hashlib.sha256(f"{file_sha256}:{language}".encode()).hexdigest() if language else file_sha256


# ── What the AI is asked ─────────────────────────────────────────────

def header_note(language: str) -> str:
    name = name_of(language)
    return f"""

THIS DOCUMENT IS WRITTEN IN {name.upper()}. In addition:
- Write title, authority, location, tender_category, evaluation_type, summary, detailed_scope, key_documents_required and
  red_flags in plain English. Write names of people, places and offices in English letters; do not translate a name's meaning.
- Every *_text field and every source_snippet stays in {name}, copied letter for letter from the page. Never translate a quote.
- Figures and dates keep their value exactly. Day comes before month. Give closing_at in 24-hour time.
- Text may come from a scanned page and hold misread letters. If a figure is unclear, use null."""


def requirements_note(language: str) -> str:
    name = name_of(language)
    return f"""

THIS DOCUMENT IS WRITTEN IN {name.upper()}. In addition:
- "title" is in plain English. "exact_snippet" and "amount_text" stay in {name}, copied letter for letter. Never translate them.
- Add one more key to every requirement: "meaning_en": a faithful English translation of exact_snippet, as a tender clause
  would say it in English ("The bidder must have an average annual turnover of Rs. 50 lakh in the last 3 years"). Keep every
  figure, condition, "or", "and" and exception. Add nothing that the {name} text does not say.
- Also list clauses that relax a rule or allow another way: exemptions for MSEs and start-ups, joint ventures, sub-contracting."""


_TEXT_OF = {"estimated_value_text": "estimated_value_inr", "emd_text": "emd_inr", "tender_fee_text": "tender_fee_inr", "amount_text": "numeric_value_inr"}


def english_amounts(raw: str, language: str) -> str:
    """The AI's answer with the amounts and dates it copied from the page in words and digits our parsers know."""
    from app.services.extraction.schemas import _load_object

    def fix(node: Any) -> Any:
        if isinstance(node, list):
            return [fix(x) for x in node]
        if isinstance(node, dict):
            # "1250.00" copied from a column headed "in lakh": a figure without Rs. or lakh says less than the AI's own amount
            for text, amount in _TEXT_OF.items():
                if node.get(amount) and isinstance(node.get(text), str) and not find_money(to_english(node[text], language)):
                    node = {**node, text: None}
            return {k: to_english(v, language) if isinstance(v, str) and (k.endswith("_text") or k in ("publish_date", "pre_bid_meeting_date", "tender_fee_display"))
                    else fix(v) for k, v in node.items()}
        return node

    return json.dumps(fix(_load_object(raw)), ensure_ascii=False)


# ── Figures: what the page really says ───────────────────────────────

_FIGURE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_SCALES = (1, 1_000, 100_000, 10_000_000)
SPELT_OUT = 12  # a notice writes small numbers in words, and "તીન વર્ષ" may become "3 years"


def _value(figure: str) -> float:
    return float(figure.replace(",", "") or 0)


def figures_of(text: str | None) -> set[float]:
    return {_value(f) for f in _FIGURE.findall(fold_digits(text or ""))}


def unknown_figures(text: str | None, source: str) -> set[float]:
    """Figures in a translation that its source does not hold. "50 lakh" and "50,00,000" are the same figure."""
    known = figures_of(source) | {float(m.value) for m in find_money(fold_digits(source))}
    known |= {k * s for k in known for s in _SCALES if 0 < k < 10_000}
    out = set()
    for f in figures_of(text):
        if f <= SPELT_OUT and f == int(f):
            continue
        if not any(abs(f * s - k) <= 0.005 * k for k in known for s in _SCALES if k) and f not in known:
            out.add(f)
    return out


def _true_sentences(text: str | None, source: str) -> str:
    """An English text without the sentences that state a figure the document does not."""
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text or "")
    return " ".join(p for p in parts if not unknown_figures(p, source)).strip()


# ── A value and its name, side by side ───────────────────────────────

_MONEY = ("estimated", "emd", "fee", "other_money")
_DATES = ("closing", "opening", "pre_bid", "other_date")
_AFTER, _BEFORE = 80, 45
_STOP = re.compile(r"(?<!\bRs)[.।;](?=\s+\D)|\n\s*\n|>")
_LAST_STOP = re.compile(r"(?<!\bRs)[.।;]\s|\n\s*\n|>")

_NOTHING = re.compile(r"\b(?:nil|not\s+(?:required|applicable)|n\.?\s?a\.)(?!\w)|निल\b|लागू\s*(?:नहीं|नाही|नही)|नाही|नहीं|નથી|નિલ|இல்லை|లేదు|వర్తించదు|ಇಲ್ಲ|ಅನ್ವಯಿಸುವುದಿಲ್ಲ|ഇല്ല|ബാധകമല്ല|নেই|নয়|নাই|ਨਹੀਂ|ନାହିଁ|নহয়", re.I)
_PERCENT = re.compile(r"\d\s*\)?\s*(?:%|percent|per\s*cent)", re.I)
_WORDS = re.compile(r"[^\W\d_]{3,}")
_CLOCK_BEFORE = re.compile(r"(?<![\d./-])\d{1,2}(?:[.:]\d\d)?\s*\Z")


def _plain(view: View) -> str:
    """The view with clock times as the date rules know them: "PM 2.30" -> "2.30 PM", "5-00 hrs" -> "5:00 hrs"."""
    t = re.sub(r"(?<![\d./-])(\d{1,2})[-–](\d\d)(?=\s*(?:hrs|AM|PM)\b)", r"\1:\2", view.text)
    # "daytime" is before noon at 11 and after it at 3; "3.00 hrs PM" is written "3.00 PM"
    t = re.sub(r"\bdaytime(?=\s*(\d{1,2}))", lambda m: "AM" if 7 <= int(m[1]) <= 11 else "PM", t)
    t = re.sub(r"(\d{1,2}(?:[.:][0-5]\d)?)\s*hrs\s*PM\b(?!\s*\d)", r"\1 PM", t)
    # "05 PM\n12": the time is already there, and the 12 is the number of the next line of the list.
    return re.sub(r"\b(AM|PM)(\s+)(\d{1,2}(?:[.:][0-5]\d)?)(?![\d]|[./-]\d)",
                  lambda m: m[0] if _CLOCK_BEFORE.search(t, max(0, m.start() - 12), m.start()) else m[3] + m[2] + m[1], t)


def _names(text: str, keys: tuple[str, ...]) -> list[tuple[int, int, str]]:
    hits = sorted(((m.start(), m.end(), k) for k in keys for m in LABELS[k].finditer(text)), key=lambda h: (h[0], h[0] - h[1]))
    out: list[tuple[int, int, str]] = []
    for h in hits:
        if out and h[0] < out[-1][1]:
            continue
        # "earnest money deposit (earnest money deposit)": one name said twice
        if out and h[2] == out[-1][2] and not re.search(r"\w", text[out[-1][1]:h[0]]):
            out[-1] = (out[-1][0], h[1], h[2])
            continue
        out.append(h)
    return out


def _windows(text: str, keys: tuple[str, ...]):
    """(name, text before it, text after it, start, end), each side ending at the next name or the end of the sentence."""
    names = _names(text, keys)
    for i, (s, e, k) in enumerate(names):
        after = text[e:min(e + _AFTER, names[i + 1][0] if i + 1 < len(names) else len(text))]
        if m := _STOP.search(after):
            after = after[:m.start()]
        before = text[max(s - _BEFORE, names[i - 1][1] if i else 0):s]
        if ms := list(_LAST_STOP.finditer(before)):
            before = before[ms[-1].end():]
        yield k, before, after, s, e


Found = dict[str, list[tuple[Any, int, str]]]  # name -> (value, page number, words in the view)


def amounts_named(views: list[View]) -> Found:
    out: Found = {}
    for n, view in enumerate(views, start=1):
        text = view.text
        free = 0  # where a money name without an amount of its own last ended; 0 when there is none
        taken = 0  # an amount that follows one name is not also the amount before the next one
        for k, before, after, s, e in _windows(text, _MONEY):
            nxt, prev = find_money(after), find_money(before)
            headed, free = bool(free) and not re.search(r"\n\s*\n", text[free:s]), 0
            here = after[:nxt[0].start] if nxt else after
            if _NOTHING.search(here) or (m := re.match(r"[\s:=\-–().]*nil\b", after)):
                continue
            if _PERCENT.search(re.sub(r"\([^()\n]{0,30}\)", " ", here)):  # "EMD (2%) Rs. 2 lakh" is fine
                continue  # "1% of the estimated cost": the amount beside it is the cost, or a ceiling
            scale = header_scale(after[:40])
            if scale > 1 and (m := re.match(r"[^\d\n]{0,30}(?<![\d.,])(\d[\d,]*(?:\.\d+)?)(?![\d./-]*\d|\s*(?:%|percent))", after)):
                taken = e + m.end()  # "estimated cost (Rs. in lakh): 1250.00"
                out.setdefault(k, []).append((round(_value(m[1]) * scale), n, text[s:e + m.end()]))
                continue
            line = after.find("\n")
            if line >= 0:  # the amounts of a table stand below all its headings: which one is ours cannot be told from here
                below = after[line:nxt[0].start] if nxt and nxt[0].start > line else ""
                heads = headed or any(a != k for _, _, a in _names(text[text.rfind("\n", 0, s) + 1:s], _MONEY))
                if (nxt and nxt[0].start > line and (heads or _WORDS.search(below.replace("rupees", "")))) or (not nxt and heads):
                    nxt, after = [], after[:line]
            gap = before[prev[-1].end:] if prev else ""
            leads = prev and len(gap) <= 22 and "\n" not in gap and s - len(before) + prev[-1].start >= taken
            if leads and nxt and "+" in after[:nxt[0].start]:
                nxt = []  # "₹1,500 as tender fee + ₹270 GST"
            bare = re.match(r"[\s:=\-–().₹]*(?:Rs\.?\s*)?(\d[\d,]{2,}(?:\.\d+)?)(?![\d./-]*\d|\s*(?:percent|%|days|months|years))", after)
            if not (nxt or bare or leads):
                free = e
            if nxt and nxt[0].start <= 60:
                m = nxt[0]
                taken = e + m.end
                out.setdefault(k, []).append((m.value, n, view.text[s:e + m.end]))
            elif bare and not leads:
                taken = e + bare.end()
                out.setdefault(k, []).append((round(_value(bare.group(1))), n, view.text[s:e + bare.end()]))
            if leads:
                out.setdefault(k, []).append((prev[-1].value, n, view.text[s - len(before) + prev[-1].start:e]))
    least = {k: [x for x in v if x[0] >= _LEAST.get(k, 0)] for k, v in out.items()}  # a serial number is no amount
    return {k: v for k, v in least.items() if v}


_INSTEAD = re.compile(r"\binstead\s+of\b|बजाय|की\s*जगह|ਦੀ\s*ਥਾਂ|બદલે|ବଦଳରେ|బదులు|ಬದಲ", re.I)
_TIME = r"\d{1,2}(?:\s?[.:]\s?[0-5]\d)?\s*(?:hrs\b\s*)?(?:AM|PM)?"
_FROM_TO = re.compile(rf"(?<![\d./-]){_TIME}\s*(?:to|ते|से|થી|முதல்|నుండి|ರಿಂದ|മുതൽ|থেকে|ਤੋਂ|ରୁ|পৰা)\s+(?=(?:AM|PM)?\s*\d{{1,2}}\s?(?:[.:]\s?[0-5]\d|hrs|AM|PM)\b)")


def _sure_of_time(when: Any, words: str) -> Any:
    """"4.00 hrs" with no word for morning or afternoon is four in the afternoon, or a misreading: only the day is kept."""
    if when.has_time and 0 < when.value.hour < 8 and not re.search(r"\bAM\b|a\.\s?m\b", words, re.I):
        return replace(when, value=when.value.replace(hour=0, minute=0), has_time=False)
    return when


def _starts_line(text: str, at: int, end: int, gap: str) -> bool:
    """A name at the start of its line has its date behind it; a day on the line above belongs to something else. Unless
    the name ends the sentence: "on 10/03/2026 at 12:00 in the office\\ntenders will be opened."."""
    return "\n" in gap and not re.match(r"\s*[.।]", text[end:end + 5]) and not _WORDS.search(text[text.rfind("\n", 0, at) + 1:at])


def dates_named(views: list[View]) -> Found:
    out: Found = {}
    for n, view in enumerate(views, start=1):
        text = _plain(view)
        taken = 0  # a day that follows one name does not belong to the next one as well
        for k, before, after, s, e in _windows(text, _DATES):
            if k == "closing":  # "from 11.00 AM to 3.00 PM" closes at three
                after = _FROM_TO.sub(lambda m: " " * len(m[0]), after)
            if nxt := find_dates(after):
                day = nxt[1] if len(nxt) > 1 and _INSTEAD.search(after[nxt[0].end:nxt[1].start]) else nxt[0]
                taken = e + day.end
                words = text[s:taken]
                out.setdefault(k, []).append((_sure_of_time(day, words), n, words))
            elif (prev := find_dates(before)) and len(before) - prev[-1].end <= 30 and s - len(before) + prev[-1].start >= taken \
                    and not _starts_line(text, s, e, before[prev[-1].end:]):
                words = text[s - len(before) + prev[-1].start:e]
                out.setdefault(k, []).append((_sure_of_time(prev[-1], words), n, words))
        # a sentence with one day and one name: "On 10/03/2026 at 12:00, if possible, in the office, the tender is opened"
        for sentence in re.split(r"(?<=[^\d][.।;])\s+(?=\D)|(?<=\d[।;])\s+|\n\s*\n", text):
            named = _names(sentence, _DATES)
            kinds = {k for _, _, k in named}
            days = find_dates(sentence)
            if len(kinds) == 1 and len({d.value.date() for d in days}) == 1 and len(sentence) < 500:
                k = kinds.pop()
                above = days[0].end <= named[0][0] and _starts_line(sentence, named[0][0], named[0][1], sentence[days[0].end:named[0][0]])
                if not above and not any(p == n for _, p, _ in out.get(k, [])):
                    out.setdefault(k, []).append((_sure_of_time(days[0], sentence), n, sentence))
    return out


# ── Settling the header facts ────────────────────────────────────────

def _pages_with(amount: float, views: list[View]) -> list[int]:
    def on(text: str) -> bool:
        if any(same_amount(m.value, amount) for m in find_money(text)):
            return True
        figures = figures_of(text)
        scale = header_scale(text)  # "Rs. in lakh" over a column
        return float(amount) in figures or (scale > 1 and any(same_amount(f * scale, amount) for f in figures))
    return [n for n, v in enumerate(views, start=1) if on(v.text)]


def _in_words(label: str, views: list[View]) -> bool:
    """The amount beside this name is written in words we cannot work out."""
    return any(k == label and IN_WORDS in before + after for v in views for k, before, after, _, _ in _windows(v.text, _MONEY))


def settle(facts: Any, pages: list[str], language: str, doubtful: dict[int, list[str]] | None = None) -> None:
    """Check the AI's header facts against the pages, in place. What the page contradicts goes; what it leaves open is said."""
    views = [english_view(p or "", language) for p in pages]
    index = PageIndex(pages)
    source = "\n".join(v.text for v in views)
    cites = facts.citations = facts.citations if isinstance(facts.citations, dict) else {}
    amounts, dates = amounts_named(views), dates_named(views)

    def cite(key: str, page: int, words: str) -> None:
        quote = views[page - 1].source(words)
        cites[key] = {"page_number": page, "clause_ref": None, "source_snippet": quote[:300]} if quote else None
        if not quote:
            cites.pop(key)

    def quoted(key: str) -> bool:
        c = cites.get(key)
        return isinstance(c, dict) and verify(c.get("source_snippet"), c.get("page_number"), index).status in (VERIFIED, RELOCATED)

    def drop(name: str, key: str, note: str | None) -> None:
        cites.pop(key, None)
        facts.unverified_facts.append(name)
        if note:
            facts.fact_notes[key] = note

    for name, key, label, title in (("estimated_value_inr", "estimated_value", "estimated", "estimated cost"),
                                    ("emd_inr", "emd", "emd", "EMD"), ("tender_fee_inr", "tender_fee", "fee", "tender fee")):
        value, own = getattr(facts, name), amounts.get(label, [])
        if value and not _pages_with(value, views):
            if value >= _LEAST[label] and not own and _in_words(label, views):
                facts.fact_notes[key] = f"The notice writes the {title} in words. Compare it before you use it."
                setattr(facts, name, value)
                continue
            drop(name, key, None)
            value = None
        if value and not any(same_amount(v, value) for v, _, _ in own):
            others = {k for k in _MONEY if k != label for v, _, _ in amounts.get(k, []) if same_amount(v, value)}
            if others and not quoted(key):
                drop(name, key, f"We could not tell the {title} from other amounts in the notice. Check it yourself.")
                value = None
            elif own or others:
                facts.fact_notes[key] = f"Check the {title} in the notice: another amount stands next to these words."
            elif not quoted(key):
                facts.fact_notes[key] = f"The notice does not clearly name this amount as the {title}. Check it before you use it."
        elif value is None and own and key not in facts.fact_notes:
            different: list[float] = []
            for v, _, _ in own:
                if not any(same_amount(v, d) for d in different):
                    different.append(v)
            if len(different) == 1:
                value = own[0][0]
            else:
                facts.fact_notes[key] = f"The notice gives several amounts for {title}: {', '.join(format_inr(v) for v in different[:6])}. Check which one applies to you."
        if value and not quoted(key) and (hit := next(((p, w) for v, p, w in own if same_amount(v, value)), None)):
            cite(key, *hit)
        if name == "tender_fee_inr" and value != facts.tender_fee_inr:
            facts.tender_fee_display = None
        setattr(facts, name, value)

    _settle_closing(facts, views, dates, cites, quoted, cite, drop)
    if not facts.pre_bid_meeting_date and dates.get("pre_bid"):
        when, page, words = dates["pre_bid"][0]
        facts.pre_bid_meeting_date = when.value.strftime("%d %b %Y, %H:%M" if when.has_time else "%d %b %Y")
        cite("pre_bid_meeting", page, words)
    opens = dates.get("opening", [])
    if opens and len({w.value.date() for w, _, _ in opens}) == 1:
        when, page, words = max(opens, key=lambda o: o[0].has_time)
        facts.bid_opening_date = when.value.isoformat(timespec="minutes")
        cite("bid_opening", page, words)

    # what is explained in English must not state a figure the notice does not
    facts.summary = _true_sentences(facts.summary, source)
    facts.detailed_scope = _true_sentences(facts.detailed_scope, source)
    facts.red_flags = [r for r in facts.red_flags or [] if not unknown_figures(r, source)]
    facts.key_documents_required = [r for r in facts.key_documents_required or [] if not unknown_figures(r, source)]
    _say_doubtful(facts, cites, doubtful or {})


_UNTIL = re.compile(r"^[^\n.।;]{0,30}?\b(?:up to)\b")


def _settle_closing(facts, views, dates, cites, quoted, cite, drop) -> None:
    said = None
    if facts.closing_at:
        try:
            said = datetime.fromisoformat(facts.closing_at).replace(tzinfo=None)
        except ValueError:
            pass
    own = dates.get("closing", [])
    texts = [_plain(v) for v in views]
    written = [(d, n, texts[n - 1]) for n, t in enumerate(texts, start=1) for d in (_sure_of_time(x, t[max(0, x.start - 12):x.end + 12]) for x in find_dates(t))]
    days = sorted({w.value.date() for w, _, _ in own})
    if said and 0 < said.hour < 8 and not any(w.has_time and w.value == said for w, _, _ in own):
        said = said.replace(hour=0, minute=0)  # nobody closes a tender at four in the morning
        facts.fact_notes["closing_at"] = "The notice does not clearly say the closing time. Check it yourself."
    if said and not any(d.value.date() == said.date() for d, _, _ in written):
        drop("closing_at", "closing_at", None)
        said = None
    if said is None:
        if len(days) == 1:
            times = sorted(w.value for w, _, _ in own if w.has_time)
            said = times[0] if times else own[0][0].value
        elif days:
            drop("closing_at", "closing_at", f"The notice gives several last dates: {', '.join(f'{d:%d %b %Y}' for d in days[:5])}. Check which one is for submitting the bid.")
    else:
        same_day = [(d, n, t) for d, n, t in written if d.value.date() == said.date()]
        until = [1 for d, _, t in same_day if _UNTIL.search(t[d.end:d.end + 45])]
        if days and said.date() not in days:
            facts.fact_notes["closing_at"] = f"The notice also gives {', '.join(f'{d:%d %b %Y}' for d in days[:3])} as a last date. Check which one is for submitting the bid."
        elif not days and not until:
            facts.fact_notes["closing_at"] = f"The notice mentions {said:%d %b %Y}, but not clearly as the last date to submit the bid. Check it yourself."
        times = sorted({w.value for w, _, _ in own if w.has_time and w.value.date() == said.date()}) or sorted({d.value for d, _, _ in same_day if d.has_time})
        if not (said.hour or said.minute) and len(times) == 1:
            said = times[0]
        elif (said.hour or said.minute) and times and said not in times and not any(
                t.hour < 8 and t.replace(hour=t.hour + 12) == said for t in times):  # "5-00 hrs" for 17:00
            facts.fact_notes.setdefault("closing_at", f"Check the closing time in the notice: we read {said:%H:%M}, and {times[0]:%H:%M} also stands beside this date.")
            said = min(said, times[0]) if times[0].hour >= 9 else said
    facts.closing_at = said.isoformat() if said else None
    if said and not quoted("closing_at") and (hit := next(((n, w) for d, n, w in own if d.value.date() == said.date()), None)):
        cite("closing_at", *hit)


_TITLES = {"emd": "EMD", "estimated_value": "estimated cost", "tender_fee": "tender fee", "closing_at": "last date", "bid_opening": "opening date"}


def _say_doubtful(facts, cites: dict, doubtful: dict[int, list[str]]) -> None:
    """A figure two readings of the picture disagree on is never shown without a word."""
    for key, title in _TITLES.items():
        c = cites.get(key)
        if not isinstance(c, dict):
            continue
        said = figures_of(c.get("source_snippet"))
        if said & {f for d in doubtful.get(c.get("page_number") or 0, []) for f in figures_of(d) if f > 9}:
            facts.fact_notes.setdefault(key, f"The {title} was read from a picture and one figure is unclear. Compare it with page {c['page_number']}.")


# ── Clauses ──────────────────────────────────────────────────────────

LEAST_THRESHOLD = 100  # rupees; no clause asks for less


def settle_requirements(rows: list[dict], language: str) -> list[dict]:
    """
    A meaning line whose figures are not in the clause is dropped, and so is a threshold the clause does not state: the
    clause then waits for the reader instead of being decided on a wrong figure.
    """
    for r in rows:
        quote = english_view(r.get("exact_snippet") or "", language).text
        if r.get("meaning_en") and unknown_figures(r["meaning_en"], quote):
            r["meaning_en"] = None
        value = r.get("numeric_value")
        if value and float(value) > SPELT_OUT and unknown_figures(f"{float(value):.2f}".rstrip("0").rstrip("."), quote):
            r["numeric_value"], r["unit"] = None, None
        if r.get("unit") == "rupee" and r.get("numeric_value") is not None and 0 < float(r["numeric_value"]) < LEAST_THRESHOLD:
            r["numeric_value"], r["unit"] = None, None  # "50 lakh" of which only the 50 was understood
    return rows


def searchable(text: str, language: str) -> str:
    """The English words of a passage, so that a question in English finds it."""
    return " ".join(re.findall(r"[A-Za-z0-9][\w./()-]*", english_view(text, language).text))


assert set(LANGUAGES) <= {code for by in _TERMS.values() for code in by}
