"""How the tender wants the bid split: which covers (envelopes, packets) there are and what goes in each."""
from __future__ import annotations

import re

from app.services.bidpack.annexures import DocPages

_COUNT_WORDS = {"single": 1, "one": 1, "two": 2, "double": 2, "three": 3, "four": 4}
_COUNT_RES = [
    re.compile(r"(?:no\.?|number)\s+of\s+(?:covers?|envelopes?|packets?|bids?)\s*[:\-–=]?\s*(?P<n>[1-5])\b", re.I),
    re.compile(r"\b(?P<w>single|one|two|double|three|four)\s*(?:\(\s*\d\s*\)\s*)?[-\s]?(?:cover|envelope|packet|bid|part|stage)s?\b"
               r"(?=[\s-]*(?:system|bid|basis|method|process|e-?tender|separate|:|\.|,|in\b))", re.I),
    re.compile(r"\bin\s+(?P<w>two|three|four)\s*(?:\(\s*\d\s*\)\s*)?(?:separate\s+)?(?:covers|envelopes|packets|parts)\b", re.I),
]
# "single stage two envelope", "submit only one bid in the same process", "one bid per bidder" do not say that there is one cover.
_ONE_COVER = re.compile(r"\b(?:single|one)\s*(?:\(\s*\d\s*\)\s*)?[-\s]?(?:(?:cover|envelope|packet)s?\b|(?:bid|part)\s*[-\s]?(?:system|basis|method)\b)|\b(?:no\.?|number)\s+of\s+(?:covers?|envelopes?|packets?)\b", re.I)
_TECH_PART = re.compile(r"\b(?:techn?ical|techno[-\s]*commercial|pre-?\s?qualification)\s*[-\s]?(?:e-?)?(?:bid|cover|envelope|packet|part|offer|proposal)s?\b|तकनीकी\s+(?:बिड|बोली|निविदा|लिफाफ|प्रस्ताव)", re.I)
_PRICE_PART = re.compile(r"\b(?:financial|price|commercial)\s*[-\s]?(?:e-?)?(?:bid|cover|envelope|packet|part|offer|proposal)s?\b|वित्तीय\s+(?:बिड|बोली|निविदा|लिफाफ|प्रस्ताव)", re.I)
_DEF = re.compile(r"\b(?:cover|envelope|packet)\s*[-–]?\s*(?:no\.?\s*)?[\"'“(]?\s*(?P<no>\d|I{1,3}|IV|[A-D])\b[\"'”)]*\s*[:\-–=(]*\s*(?=(?P<what>[^\n]{0,160}(?:\n[^\n]{0,120})?))", re.I)
# "PACKET - A" on a line of its own, or "The Packet 'A' shall contain": a packet the tender really has.
_HEADED = re.compile(r"(?m)(?:^[ \t]*(?:cover|envelope|packet)\s*[-–:]*\s*(?:no\.?\s*)?[\"'“‘(]?\s*(?P<a>\d|I{1,3}|IV|[A-D])\b[\"'”’)]*\s*:?[ \t]*$|\b(?:cover|envelope|packet)\s*[-–]?\s*(?:no\.?\s*)?[\"'“‘(]?\s*(?P<b>\d|I{1,3}|IV|[A-D])\b[\"'”’)]*\s*(?:shall|should|must|will)\s+(?:contain|compris|includ|consist))", re.I)
_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "A": 1, "B": 2, "C": 3, "D": 4}
_KINDS = [("financial", re.compile(r"financ|price|commercial|\bBOQ\b|rate|वित्तीय", re.I)),
          ("prequal", re.compile(r"pre-?\s?qual|eligib|qualification", re.I)),
          ("technical", re.compile(r"techn|तकनीकी", re.I)),
          ("fee", re.compile(r"\bfees?\b|\bEMD\b|earnest|bid\s+security|बयाना", re.I))]
_NAME = {"fee": "Fee and EMD", "prequal": "Eligibility", "technical": "Technical", "financial": "Financial"}
_FOLDER = {"fee": "Fee_EMD", "prequal": "Eligibility", "technical": "Technical", "financial": "Financial"}
_STANDARD = {1: [["fee", "prequal", "technical", "financial"]], 2: [["fee", "prequal", "technical"], ["financial"]],
             3: [["fee"], ["prequal", "technical"], ["financial"]], 4: [["fee"], ["prequal"], ["technical"], ["financial"]]}


def _cover(no: int, kinds: list[str]) -> dict:
    main = [k for k in kinds if k in ("technical", "financial")] or kinds[:1]
    if set(kinds) >= {"technical", "financial"}:
        return {"no": no, "kinds": kinds, "name": "Complete bid (one cover)", "folder": f"{no:02d}_Bid"}
    return {"no": no, "kinds": kinds, "name": _NAME[main[0]] if len(kinds) == 1 or "financial" in kinds else
            ("Technical, with fee and EMD" if "fee" in kinds else "Technical"), "folder": f"{no:02d}_{_FOLDER[main[0]]}"}


def _quote(text: str, start: int, end: int) -> str:
    a = max(text.rfind("\n", 0, start), text.rfind(". ", 0, start)) + 1
    ends = [x for x in (text.find("\n", end), text.find(". ", end)) if x != -1]
    return re.sub(r"\s+", " ", text[a:min(ends, default=len(text))]).strip()[:300]


def _stated_count(docs: list[DocPages]) -> tuple[int | None, dict | None]:
    """
    How many covers the tender says there are. One cover is believed only when nothing speaks for a separate price cover:
    a price put into a needless second cover costs nothing, a price among the technical papers gets the bid thrown out.
    """
    found: list[tuple[int, dict]] = []
    for d in docs:
        for pno, text in enumerate(d.texts, 1):
            for rx in _COUNT_RES:
                for m in rx.finditer(text or ""):
                    g = m.groupdict()
                    n = int(g["n"]) if g.get("n") else _COUNT_WORDS[g["w"].lower()]
                    if n > 1 or _ONE_COVER.match(text, m.start()):
                        found.append((n, {"doc_id": d.doc_id, "page": pno, "quote": _quote(text, m.start(), m.end())}))
    if not found:
        return None, None
    if found[0][0] > 1:
        return found[0]
    if any(n > 1 for n, _ in found):  # it says both: keep the price apart, and say that this is assumed
        return None, None
    texts = [t or "" for d in docs for t in d.texts]
    if any(_TECH_PART.search(t) for t in texts) and any(_PRICE_PART.search(t) for t in texts):
        return None, None
    return found[0]


def find_covers(docs: list[DocPages], evaluation_type: str | None = None) -> dict:
    """{"covers": [...], "source": {...} | None, "assumed": bool}. The usual two-cover split is used, and said to be
    assumed, when the tender text does not state one."""
    defs: dict[int, tuple[list[str], dict]] = {}
    count, source = _stated_count(docs)
    headed: set[int] = set()
    for d in docs:
        for pno, text in enumerate(d.texts, 1):
            headed |= {int(v) if v.isdigit() else _ROMAN[v] for m in _HEADED.finditer(text or "") for v in [(m["a"] or m["b"]).upper()]}
            for m in _DEF.finditer(text or ""):
                v = m["no"].upper()
                no = int(v) if v.isdigit() else _ROMAN[v]
                what = re.split(r"(?i)\b(?:cover|envelope|packet)\s*[-–]?\s*(?:no\.?\s*)?[\"'“(]?\s*(?:\d|I{1,3}|IV|[A-D])\b", m["what"])[0]
                head = what[:70]
                kinds = [k for k, rx in _KINDS if rx.search(head)] or [k for k, rx in _KINDS if rx.search(what)]
                if "financial" in kinds and len(kinds) > 1 and re.match(r"\W*(?:the\s+)?(?:price|financ|commercial|BOQ)", what, re.I):
                    kinds = ["financial"]
                if kinds and 1 <= no <= 5 and no not in defs:
                    defs[no] = (kinds, {"doc_id": d.doc_id, "page": pno, "quote": _quote(text, m.start(), m.end("what") - len(what) + min(len(what), 90))})
    if count is None and evaluation_type:
        m = re.search(r"\b(single|two|three|four)[\s-]*(?:cover|envelope|packet|bid|stage)", evaluation_type, re.I)
        count = _COUNT_WORDS[m.group(1).lower()] if m else None
        if count == 1:  # an AI reading alone does not put the price with the rest
            count = None
    last = max((n for n in defs if defs[n][0] == ["financial"]), default=0)
    if last in _STANDARD and last > 1 and last == max(headed | set(defs)) and count in (None, last) and headed | set(defs) == set(range(1, last + 1)):
        # "Packet A shall contain the following documents" does not say what kind they are: the usual kind for that place.
        for n in range(1, last):
            # "Packet B" printed on a rate form does not make it a price packet.
            if n not in defs or defs[n][0] == ["financial"] and not re.search(r"financ|price|commercial|BOQ", defs[n][1]["quote"], re.I):
                defs[n] = (list(_STANDARD[last][n - 1]), defs[last][1])
    numbers = sorted(defs)
    if len(numbers) >= 2 and numbers == list(range(1, len(numbers) + 1)) and any("financial" in defs[n][0] for n in numbers):
        kinds = {n: [k for k in ("fee", "prequal", "technical", "financial") if k in defs[n][0]] for n in numbers}
        if ["financial"] in kinds.values():  # a cover that also mentions prices ("no price here") is not a second price cover
            kinds = {n: v if v == ["financial"] else [k for k in v if k != "financial"] for n, v in kinds.items()}
        used = {k for v in kinds.values() for k in v}
        # What no cover names goes where it usually does: eligibility papers with the technical bid.
        host = next((n for n in numbers if "technical" in kinds[n]), next((n for n in numbers if "prequal" in kinds[n]), numbers[0]))
        for k in ("fee", "prequal", "technical"):
            if k not in used:
                kinds[host].append(k)
        return {"covers": [_cover(n, kinds[n]) for n in numbers], "source": source or defs[numbers[0]][1], "assumed": False}
    if count in _STANDARD:
        return {"covers": [_cover(i, k) for i, k in enumerate(_STANDARD[count], 1)], "source": source, "assumed": False}
    return {"covers": [_cover(i, k) for i, k in enumerate(_STANDARD[2], 1)], "source": None, "assumed": True}


def cover_for(covers: list[dict], kind: str, stated: str | None = None) -> int:
    """The number of the cover a paper of this kind belongs in."""
    if stated and stated.isdigit():
        own = next((c for c in covers if c["no"] == int(stated)), None)
        # A price never goes into a cover opened before the price cover, whatever a heading seems to say.
        if own and (kind != "financial" or "financial" in own["kinds"] or not any("financial" in c["kinds"] for c in covers)):
            return own["no"]
    for k in ([kind] if kind == "financial" else [kind, "technical", "prequal", "fee"]):
        for c in covers:
            if k in c["kinds"]:
                return c["no"]
    return covers[-1 if kind == "financial" else 0]["no"]
