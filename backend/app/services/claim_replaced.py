"""
Figures that a corrigendum replaced. "Closing 05/01" is word for word in the notice and still wrong once another page says
"05/01 is extended to 12/01". Finds the sentence that replaces a figure an answer still gives, so that the answer is
lowered and that sentence is shown beside it.
"""
from __future__ import annotations

import re

from app.services.claim_check import Figure, _content, _meet, _named, figures, plain, units

_CHANGED = r"(?:extended|revised|changed|amended|modified|reduced|increased|enhanced|raised|lowered|postponed|preponed|rescheduled|shifted|corrected|substituted|replaced)"
# new ... marker ... old
_INSTEAD = re.compile(r"\b(?:in\s*(?:place|lieu)\s*of|instead\s*of)\b", re.I)
# old ... marker ... new
_THEN = re.compile(rf"\b{_CHANGED}\b[^;]{{0,60}}?\b(?:to|as|till|upto|by|with)\b|\b(?:be|is|to\s*be)\s*read\s*as\b|\bnow\s*(?:be\s*)?read\b"
                   r"|के\s*(?:स्थान|बजाय|बदले)\s*(?:पर|में)?|की\s*जगह|\bke\s*(?:sthan|badle)\s*(?:par|mein?)?\b|\bki\s*jagah\b|बढ़ाकर|घटाकर|\bbadhakar\b|\bghatakar\b", re.I)
_POSSIBLE = re.compile(r"\b(?:may|can|could|might|if|unless|request)\b|सकत|यदि|अगर", re.I)  # "may be extended to 45 days" replaces nothing yet
_ONCE = re.compile(r"\b(?:earlier|original(?:ly)?|previous(?:ly)?|old|was|were|pehle|pahle|purana)\b|पहले|पूर्व|मूल|\bthi\b|\btha\b|था|थी", re.I)


def _pair(old: list[Figure], new: list[Figure]) -> tuple[Figure, Figure] | None:
    """The two figures nearest to the marker that measure the same thing."""
    return next(((o, n) for n in new for o in old if o.kind == n.kind and o.kind != "code" and not o.same(n)), None)


def changes(text: str) -> list[tuple[Figure, Figure]]:
    """(old, new) for each figure this sentence replaces."""
    figs = figures(text)
    if len(figs) < 2 or _POSSIBLE.search(text):
        return []
    out = []
    for marker, old_first in ((_INSTEAD, False), (_THEN, True)):
        for m in marker.finditer(text):
            before, after = [f for f in figs if f.end <= m.start()][::-1], [f for f in figs if f.start >= m.end()]
            if old_first:  # "revised from 12 to 9": the old figure stands inside the marker
                before = [f for f in figs if m.start() <= f.start and f.end <= m.end()][::-1] + before
            pair = _pair(before, after) if old_first else _pair(after, before)
            if pair:
                out.append(pair)
    return out


def replaced_by(claim: str, source: str, question: str = "") -> str | None:
    """The source's sentence that replaces a figure this claim still states as valid."""
    text = plain(claim)
    figs = figures(text)
    if not figs or _ONCE.search(text):
        return None
    asked = f"{text} {plain(question)}"
    words, subjects = {w for w in _content(asked) if not re.search(r"\d", w)}, {n for _, _, n in _named(asked)}
    for u in units(source):
        for old, new in changes(u.text):
            if not any(f.same(old) for f in figs) or any(f.same(new) for f in figs):
                continue
            theirs = {n for _, _, n in _named(u.text)}  # "tender fee" and "EMD" may share a figure
            if subjects & theirs if subjects and theirs else _meet(words, set(_content(u.text))) >= 2:
                return u.raw
    return None
