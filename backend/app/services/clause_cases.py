"""
Clauses that ask different things of tenders of different size: "needed only where the estimated cost is above Rs. 50
lakh", "30 per cent for tenders up to Rs. 5 crore, and 50 per cent for tenders above that". The estimated cost of this
tender picks the part that applies. The same is done for a percentage beside a fixed sum, "whichever is higher", and for
one figure per size of enterprise. Anything less plain is left as it stands.
"""
from __future__ import annotations

import re

from app.services.clause_text import sentences
from app.services.money_parse import bounded, find_amounts

_COST = r"(?:estimated\s+(?:cost|value)|tender(?:ed)?\s+(?:value|cost|amount)|value\s+of\s+(?:the\s+)?(?:work|tender)|cost\s+of\s+(?:the\s+)?work|(?:tenders?|works?|contracts?|bids?)(?:\s+(?:costing|valued|of\s+value))?)"
_OVER = r"(?:above|over|exceed\w*|more\s+than|beyond|greater\s+than)"
_UNDER = r"(?:up\s*to|not\s+(?:above|exceeding|more\s+than)|less\s+than|below|under|within)"
_FIGURE = r"(?:rs\.?|₹|inr)?\s*[\d.,]*\d\s*(?:lakhs?|lacs?|crores?|cr)\b\.?"
_ONLY_OVER_RE = re.compile(rf"\b(?:need(?:ed)?|required|applicable|applies|apply|asked|insisted(?:\s+(?:upon|on))?|necessary)\s+only\s+(?:where|when|if|for|in\s+(?:the\s+)?case\s+of)\s+(?:the\s+)?{_COST}\s+(?:is\s+|are\s+)?{_OVER}\s+(?P<bar>{_FIGURE})", re.I)
_BAND_LOW_RE = bounded(rf"(?<![^,;])(?P<said>[^,;]*?)\s+(?:for|where|when|if|in\s+(?:the\s+)?case\s+of)\s+(?:the\s+)?{_COST}\s+(?:is\s+|are\s+)?{_UNDER}\s+(?P<bar>{_FIGURE})", re.I)
_BAND_HIGH_RE = bounded(rf"^\s*(?:[,;]\s*)?(?:and\s+|but\s+)?(?P<said>[^,;]*?)\s+(?:for|where|when|if|in\s+(?:the\s+)?case\s+of)\s+(?:the\s+)?{_COST}\s+(?:is\s+|are\s+)?{_OVER}\s+(?P<bar>that(?:\s+(?:amount|limit|value))?|this|it|{_FIGURE})\s*[.;]?\s*$", re.I)


def not_needed(text: str, estimated_inr: float | None) -> str | None:
    """The words that make the whole clause apply to bigger tenders only, when this tender is not one of them."""
    parts = sentences(text)
    if not estimated_inr or not parts or not (m := _ONLY_OVER_RE.search(parts[0])):
        return None
    bar = find_amounts(m.group("bar"))
    # A further sentence with a figure or a duty of its own may bind small tenders as well.
    rest = [s for s in parts[1:] if not re.search(r"^\s*no\s+\w+(?:\s+\w+){0,3}\s+is\s+(?:asked|required|needed|insisted)\b", s, re.I)]
    if re.search(r"\b(?:or|and|but|also)\b", parts[0][m.end():], re.I):
        return None
    return m.group(0) if len(bar) == 1 and estimated_inr <= bar[0] and not rest else None


def own_band(text: str, estimated_inr: float | None) -> str | None:
    """The clause with only the band this tender falls in; None when it has no two plain bands that meet at one figure."""
    if not estimated_inr:
        return None
    parts = sentences(text)
    for i, s in enumerate(parts):
        low = _BAND_LOW_RE.search(s)
        high = _BAND_HIGH_RE.match(s[low.end():]) if low else None
        if not high or not re.search(r"\d", low.group("said")) or not re.search(r"\d", high.group("said")):
            continue
        bar, other = find_amounts(low.group("bar")), find_amounts(high.group("bar"))
        if len(bar) != 1 or other and other != bar:
            continue
        figure = bounded(r"(?:(?:rs\.?|₹|inr)\s*)?[\d.,]*\d\s*(?:%|per\s*cent|percent|lakhs?|lacs?|crores?|cr)\b.*$|(?:(?:rs\.?|₹|inr)\s*)?[\d.,]*\d\s*%.*$", re.I)
        first, second = figure.search(low.group("said")), figure.search(high.group("said"))
        if not first or not second:
            continue
        said = first.group(0) if estimated_inr <= bar[0] else second.group(0)
        return " ".join([*(f"{p.rstrip(' .;')}." for p in parts[:i]), f"{s[:low.start('said') + first.start()]}{said}.", *(f"{p.rstrip(' .;')}." for p in parts[i + 1:])])
    return None


_PCT_OF_COST = r"(?P<pct>\d{1,3}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)\s*(?:of\s+)?(?:the\s+)?(?:estimated\s+(?:cost|value)|tender(?:ed)?\s+(?:value|cost|amount)|amount\s+put\s+to\s+tender)(?:\s+(?:of\s+(?:the\s+)?(?:work|tender|contract)|put\s+to\s+tender))?"
_SUM = r"(?P<sum>(?:rs\.?|₹|inr)\s*[\d.,]*\d\s*(?:(?:lakhs?|lacs?|crores?|cr)\b\.?|/-)?)"
_WHICH = r"\s*[,(]?\s*which\s*ever\s+(?:is|of\s+the\s+two\s+is)\s+(?:the\s+)?(?P<way>higher|more|greater|less|lower|lesser)\b\s*\)?"
_WHICHEVER_RES = (re.compile(rf"{_PCT_OF_COST}\s*,?\s*or\s+{_SUM}{_WHICH}", re.I), re.compile(rf"{_SUM}\s*,?\s*or\s+{_PCT_OF_COST}{_WHICH}", re.I))


def one_of_two(text: str, estimated_inr: float | None) -> str | None:
    """"30 per cent of the estimated cost or Rs. 5 crore, whichever is higher" with the one that applies to this tender."""
    if not estimated_inr:
        return None
    for rx in _WHICHEVER_RES:
        m = rx.search(text)
        sums = find_amounts(m.group("sum")) if m else []
        if not m or len(sums) != 1 or re.search(r"which\s*ever", text[:m.start()] + text[m.end():], re.I):
            continue
        share, more = estimated_inr * float(m.group("pct")) / 100, m.group("way").lower() in ("higher", "more", "greater")
        bar = max(share, sums[0]) if more else min(share, sums[0])
        return f"{text[:m.start()]}Rs. {int(round(bar))}/-{text[m.end():]}"
    return None


_SIZES = r"(?:micro|small|medium|large)(?:\s*(?:,|/|&|and|or)\s*(?:micro|small|medium|large)){0,3}\s+(?:scale\s+)?(?:enterprises?|units?|industries|firms?|bidders?|compan(?:y|ies))"
_FOR_SIZE_RE = re.compile(rf"(?P<sum>(?:rs\.?|₹|inr)\s*[\d.,]*\d\s*(?:lakhs?|lacs?|crores?|cr)\b\.?)\s+(?:for|in\s+(?:the\s+)?case\s+of)\s+(?P<who>{_SIZES})", re.I)


def own_size(text: str, category: str | None) -> str | None:
    """"Rs. 5 crore for medium and large enterprises, Rs. 1 crore for micro and small enterprises": the figure for this company's size."""
    found = list(_FOR_SIZE_RE.finditer(text))
    if not category or len(found) < 2 or len(find_amounts(text)) != len(found) or re.search(r"\d\s*(?:%|per\s*cent)", text, re.I):
        return None
    mine = [m for m in found if re.search(rf"\b{re.escape(category)}\b", m.group("who"), re.I)]
    # The figures stand side by side, with nothing between them that could be a further condition.
    if len(mine) != 1 or any(not re.fullmatch(r"\s*(?:,|;|and|but|\s)*\s*", text[a.end():b.start()], re.I) for a, b in zip(found, found[1:])):
        return None
    return f"{text[:found[0].start()]}{mine[0].group('sum')}{text[found[-1].end():]}"


_NOT_BELOW_RE = re.compile(r"\b(must|shall|should)\s+(?:not|never)\s+(?:have\s+)?(?:fall(?:en)?|gone?|dropp?(?:ed)?|dipp?(?:ed)?|slipp?(?:ed)?)\s+(?:below|under)\s+", re.I)
_IN_ANY_RE = re.compile(r"\b(?:in|during)\s+any\s+(?:one\s+)?(?:year\s+)?(?=(?:of|out\s+of|during)\s+(?:the\s+)?(?:last|past|preceding|previous))", re.I)


def never_below(text: str) -> str | None:
    """"Turnover must not have fallen below Rs. 2 crore in any of the last three years" asks for that much in each of them."""
    if not (m := _NOT_BELOW_RE.search(text)) or not (n := _IN_ANY_RE.search(text, m.end())) or re.search(r"[.;]", re.sub(r"\brs\.|\d\.\d", "", text[m.end():n.start()], flags=re.I)):
        return None
    return f"{text[:m.start()]}{m.group(1)} be at least {text[m.end():n.start()]}in each {text[n.end():]}"


_CITY_HI = {"जयपुर": "Jaipur", "जोधपुर": "Jodhpur", "कोटा": "Kota", "उदयपुर": "Udaipur", "अजमेर": "Ajmer", "भोपाल": "Bhopal", "इंदौर": "Indore", "इन्दौर": "Indore", "जबलपुर": "Jabalpur", "ग्वालियर": "Gwalior", "लखनऊ": "Lucknow",
            "कानपुर": "Kanpur", "वाराणसी": "Varanasi", "आगरा": "Agra", "प्रयागराज": "Prayagraj", "मेरठ": "Meerut", "पटना": "Patna", "गया": "Gaya", "रांची": "Ranchi", "राँची": "Ranchi", "धनबाद": "Dhanbad", "जमशेदपुर": "Jamshedpur",
            "रायपुर": "Raipur", "बिलासपुर": "Bilaspur", "देहरादून": "Dehradun", "हरिद्वार": "Haridwar", "शिमला": "Shimla", "दिल्ली": "Delhi", "नई दिल्ली": "New Delhi", "मुंबई": "Mumbai", "पुणे": "Pune", "नागपुर": "Nagpur"}
_OFFICE_HI_RE = bounded(rf"\s*(?:(?:फर्म|निविदादाता|बोलीदाता|संवेदक|ठेकेदार|एजेंसी|बिडर)\s+(?:का|के|की)\s+)?(?:(?P<reg>पंजीकृत)\s+)?(?P<a>कार्यालय\s+)?(?P<city>{'|'.join(sorted(_CITY_HI, key=len, reverse=True))})\s+(?:शहर\s+)?में\s+(?:(?P<reg2>पंजीकृत\s+)?(?P<b>कार्यालय)\s+)?(?:स्थित\s+)?(?:होना|हो)\s*(?:आवश्यक|अनिवार्य|चाहिए|चाहिये|जरूरी|ज़रूरी)?\s*(?:है|होगा)?\s*[।.]?\s*")


def office_in_english(text: str) -> str | None:
    """"फर्म का जयपुर में कार्यालय स्थित होना आवश्यक है", when the whole clause says that and nothing more."""
    m = _OFFICE_HI_RE.fullmatch(text)
    if not m or not (m.group("a") or m.group("b")):
        return None
    return f"The firm must have {'a registered' if m.group('reg') or m.group('reg2') else 'an'} office in {_CITY_HI[m.group('city')]}."
