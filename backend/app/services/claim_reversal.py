"""
Does a sentence of an answer say the outright opposite of the tender's own sentence? No AI.

"Joint ventures are allowed" against "Joint ventures are not allowed": the same words, one thing turned round. Four things
are read: yes or no, at least or at most, who does it, and the event a period runs from (with including or excluding, and
whichever is earlier or later). A sentence is called a reversal only when everything else in it stands in that one sentence
of the tender. A condition, an exception, a word left over, or another cited sentence that agrees: not certain, so not cut.
"""
from __future__ import annotations

import re
from typing import Iterator

from app.services.claim_check import (
    _AUDIENCE, _COMPARATOR, _NEGATIVE, _PARTIES, Figure, Unit, _bare, _bound, _content, _found, _named, _per, figures, plain, same_word, units)

_ASKED_NO = re.compile(r"\?|\bwhether\b", re.I)
# A sentence with one of these says when it holds, or where it does not: its plain reverse may be true as well.
_HEDGED = re.compile(r"\bonly\b|\bsolely\b|\bif\b|\bunless\b|\bprovided\s*(?:that|further)|\bsubject\s*to\b|\bcases?\b|\bwhere(?:ver)?\b|\bwhen(?:ever)?\b|\buntil\b|\btill\b"
                     r"|\bexcept|\bother\s*than\b|\bbarring\b|\bsave\b|\bbut\b|\bhowever\b|\balthough\b|\bthough\b|\bwhile\b|\bwhereas\b|\bnormally\b|\bgenerally\b|\busually\b|\bordinarily\b|\botherwise\b"
                     r"|\binstead\b|\brather\b|\bdiscretion|\bmay\s*not\b|\bnot\s*(?:all|every|both|necessarily|always|just|merely|only|exclusively|automatically|more|less)\b|\bsome\b|\bcertain\b|\bpartly\b|\bbeyond\b"
                     r"|\bagar\b|\bsirf\b|\blekin\b|\bparantu\b|केवल|मात्र|यदि|अगर|लेकिन|परन्तु|परंतु|किन्तु|किंतु|अलावा|सिवाय|बशर्ते|दशा\s*में|(?<![ऀ-ॿ])ही(?![ऀ-ॿ])|(?<![ऀ-ॿ])तक(?![ऀ-ॿ])", re.I)
_GOES_ON = re.compile(r"^\W*(?:\(?[a-z\d]{1,3}[.)]\s*)?(?:however|except|provided|unless|but|save|notwithstanding|this\b|these\b|the\s*(?:above|said)|such|only|लेकिन|परन्तु|परंतु|किन्तु|किंतु|यह|यदि)", re.I)
_NONE_HERE = re.compile(r"[:|]\s*(?:no|nil|नहीं)\b\W*$", re.I)

_WITHOUT = re.compile(r"\bwithout\b|\b(?:not|un)\s*-?accompanied\s*(?:by|with)\b|बिना|\bbina\b", re.I)
_REFUSED = re.compile(r"(?:\b(?:summarily|outright|straightaway)\s+)?\b(?:prohibited|barred|forbidden|disallowed|reject(?:ed)?|inadmissible|unacceptable|ignored)\b(?:\s+as\s+non-?\s*responsive)?|\bnon[-\s]*(?=refundable|transferable)"
                      r"|वर्जित|निषिद्ध|प्रतिबंधित|अमान्य|अस्वीकार(?:्य|\s*कर\s*दी)?|अस्वीकृत|निरस्त|अप्रतिदेय", re.I)
_MAY = re.compile(r"\bmay\b|\bcan(?=\b|not\b)|\ballowed\b|\bpermit(?:ted|s)?\b|\bpermissible\b|\badmissible\b|\baccept(?:ed|able|s)?\b|\bentertained\b|\bconsidered\b|\banumati\b|\bsakt[aei]\b|अनुमति|अनुमत|मान्य|स्वीकार(?:्य)?|स्वीकृत|सकत[ेाी]", re.I)
_MUST = re.compile(r"\bmust\b|\brequired?\b|\bneed(?:ed|s)?\b|\bnecessary\b|\bmandatory\b|\bcompulsory\b|\bobligatory\b|\bessential\b|\bha(?:s|ve)\s*to\b|अनिवार्य|आवश्यक|ज़रूरी|जरूरी|\bzaruri\b|\banivarya\b", re.I)
_OPTIONAL = re.compile(r"\boptional\b|\bneed(?:n't|\s*not)\b|\b(?:not|never|don't|doesn't|do\s*not|does\s*not)\s*(?:be\s*)?(?:required?|needed|need|necessary|mandatory|compulsory|obligatory|essential|have\s*to)\b"
                       r"|\bno\b[^.;]*\b(?:required|needed|necessary)\b|\b(?:required|mandatory|compulsory|needed)\s*[:|]\s*no\b|(?:अनिवार्य|आवश्यक|ज़रूरी|जरूरी)\s*नहीं", re.I)
_FORCE_WORDS = re.compile("|".join(f"(?:{rx.pattern})" for rx in (_REFUSED, _MAY, _MUST, _OPTIONAL)), re.I)

# Words that carry nothing a reversal could turn on.
_EMPTY = frozenset("tender tenders bid bids bidding bidder bidders tenderer tenderers contractor contractors agency firm submit submitted participate furnish give given pay paid payable amount value "
                   "work works strictly absolutely clearly hereby there get gets whatsoever note keep kept stay remain made make take taken available provide provided allow accept count "
                   "against counted reckoned calculated jayegi jaega jaegi निविदा जाएगी जाएगा जायेगी जायेगा किया दी राशि धनराशि".split())
# What is done, in words of _EMPTY: "need not be submitted" is no reverse of "must be kept".
_ACTS = tuple((n, re.compile(rx, re.I)) for n, rx in (
    ("hand in", r"\b(?:submit|furnish|provid|giv|upload)"), ("pay", r"\b(?:pay|paid|giv|get|got|mak|made|provid|avail)"), ("hold", r"\b(?:keep|kept|stay|remain|valid)"),
    ("take", r"\b(?:take|taken|participat)")))
# A no without a "not": "JVs are banned" agrees with "JVs are not allowed".
_HIDDEN = re.compile(r"\b(?:nobody|nothing|nowhere|hardly|refus|den(?=y|ie)|bann?(?:ed)?\b|exclu|exempt|disqual|debar|invalid|void|illegal|unlawful|ineligib|imposs|waiv|lack|absen|fail|avoid|ceas|cancel|terminat|"
                     r"forfeit|los[es]|withh|free\b|out\b|contrary|violat|nil\b|zero\b|stop)|छूट|मुक्त|रद्द", re.I)
# Granted in so many words. "- Joint ventures" under "Not allowed:" is not.
_GRANTED = re.compile(r"\b(?:get|gets|given|paid|payable|made|provided|available|eligible|applicable|submitted|exempt(?:ed)?|entitled|refund(?:ed|able)|returned)\b|[:|]\s*yes\b", re.I)
_VERB = re.compile(r"\b(?:is|are|was|were|be|will|shall|can|may|must|should|has|have|need|needs|gets?|hai|hain|hoga|hogi|do|does)\b|[:|]\s*yes\b|है|हैं|होगा|होगी|जाएगी|जाएगा", re.I)
_WHEN = re.compile(r"\b(?:after|before|during|once|upon|within|at|with|on|through|against|along|by\s+(?:post|hand|e-?mail|courier))\b|बाद|पहले|पूर्व|\bbaad\b|\bpehle\b", re.I)
_CLASS = re.compile(r"\b(?:[B-HJ-Z]|[IVX]{2,}|(?<=[Cc]lass )[AI]|(?<=[Pp]art )[AI]|(?<=[Pp]art-)[AI]|(?<=[Cc]ategory )[AI]|(?<=[Cc]over )[AI]|(?<=[Gg]rade )[AI])\b")  # Class II, Part B
_LABEL = re.compile(r"^\s*(?:\(?[ivxa-z\d]{1,4}\)|\d+(?:\.\d+)+\.?|\d+\.|note\s*:?|clause\s*[\d.]+(?:\([ivxa-z\d]+\))*)\s+", re.I)
_YES_NO = re.compile(r"^\W*(?:yes|no|haa?n|ji|nahi|हां|हाँ|नहीं|जी)\s*[,.:;।–—-]+\s*", re.I)


def _core(text: str) -> str:
    text = _YES_NO.sub("", text.strip())
    while (cut := _LABEL.sub("", text, count=1)) != text:
        text = cut
    return text


# ── One sentence, read as the simple sentences it amounts to ─────────

_NEITHER = re.compile(r"\bneither\s+(?:an?\s+|the\s+)?(.{2,40}?)\s+nor\s+(?:an?\s+|the\s+)?((?:[\w.-]+\s+){1,3}?)(?=(?:is|are|can|may|shall|will|must|has|have|would|should)\b)(.*)$", re.I)
_PAIR = re.compile(r"^((?:[\w.-]+\s+){1,3}?)(?:and|or|/)\s+((?:[\w.-]+\s+){1,3}?)(?=(?:is|are|can|may|shall|will|must)\b)(.*)$", re.I)
_NOT_EITHER = re.compile(r"(\bnot\s+(?:be\s+)?)([\w-]+)\s+(?:or|nor)\s+([\w-]+)\b", re.I)


def _simple(text: str) -> Iterator[str]:
    """"Neither A nor B can bid" says that A cannot and that B cannot; "not assigned or sublet" is two refusals."""
    if m := _NEITHER.search(text):
        for who in m.group(1), m.group(2):
            verb, rest = m.group(3).split(" ", 1) if " " in m.group(3) else (m.group(3), "")
            yield f"{who.strip()} {verb} not {rest}"
        return
    yield text
    if m := _PAIR.match(text):
        yield from (f"{who.strip()} {m.group(3)}" for who in m.groups()[:2])
    if m := _NOT_EITHER.search(text):
        yield from (f"{text[:m.start()]}{m.group(1)}{who}{text[m.end():]}" for who in m.groups()[1:])


# ── What a sentence is about, and which way it points ────────────────

def _force(text: str) -> str | None:
    """"yes", "can", "must", "no" (it is refused, or it is not so) or "free" (it is not asked for). None: hard to tell."""
    if _OPTIONAL.search(text):
        rest = _OPTIONAL.sub(" ", text)
        return "free" if not _NEGATIVE.search(rest) and not _REFUSED.search(rest) else None
    left = _WITHOUT.sub(" ", _COMPARATOR.sub(" ", text))
    refusals = len(_REFUSED.findall(left))
    turns = len(_NEGATIVE.findall(_NONE_HERE.sub(" ", left))) + bool(_NONE_HERE.search(left)) + refusals
    if refusals > 1 or turns > 2:
        return None
    if turns == 2:  # "cannot be disallowed" is a yes; "no bid shall not ..." is nobody's sentence
        return "can" if refusals else None
    if turns:
        return "no"
    return "can" if _MAY.search(left) else "must" if _MUST.search(left) else "yes"


_AGAINST = {frozenset(p) for p in (("no", "yes"), ("no", "can"), ("no", "must"), ("free", "must"))}


def _things(text: str) -> list[str]:
    """The words that say what the sentence is about, without its figures, its yes or no and its "must"."""
    bare = _bare(text, figures(text))
    for rx in (_COMPARATOR, _WITHOUT, _FORCE_WORDS, _NEGATIVE):
        bare = rx.sub(" ", bare)
    spare = {"written", "prior"} if _WITHOUT.search(text) else set()  # "without the prior written approval"
    return [w for w in _content(bare) if w not in _EMPTY and w not in spare]


def _missing(words: list[str], other: str) -> list[str]:
    """The words the other sentence does not have, in the same form or as another name of the same thing (EMD, bid security)."""
    there, named = _content(other), {n for _, _, n in _named(other)}
    out = []
    for w in dict.fromkeys(words):
        if not any(same_word(w, o) for o in there) and not {n for _, _, n in _named(w)} & named:
            out.append(w)
    text = " ".join(words)  # "sub letting": the words are one name only together
    spans = [(s, e) for s, e, n in _named(text) if n in named]
    known = {m.group() for m in re.finditer(r"\S+", text) if any(s < m.end() and m.start() < e for s, e in spans)}
    return [w for w in out if w not in known]


def _same_figures(a: str, b: str, bounds: bool = True) -> bool:
    mine, theirs = list(figures(a)), list(figures(b))
    if len(mine) != len(theirs):
        return False
    return all(any(f.same(o) and _per(a, f) == _per(b, o) and (not bounds or _bound(a, f) == _bound(b, o)) for o in theirs) for f in mine)


def _who(text: str) -> set[str]:
    return _found(tuple(_AUDIENCE), text)


def _doers(text: str) -> set[str]:
    return {name for m in _BY.finditer(text) for name in _found(_PARTIES, m.group(1) or m.group(2))}


_BY = re.compile(r"\bby\s+(?:the\s+|an?\s+|his\s+|your\s+|its\s+)?((?:[\w'-]+\s*){1,3})|([ऀ-ॿ]+(?:\s+[ऀ-ॿ]+)?)\s+(?:द्वारा|के\s*द्वारा)", re.I)
_RIVALS = {frozenset(p) for p in (("you", "buyer"), ("you", "officer"), ("bank", "accountant"))}

_SINCE = re.compile(r"\b(from|after|of|since|following|beyond|before)\s+(.{3,80}?)(?=[,;()]|\band\b|$)", re.I)
_EVENTS = tuple((n, re.compile(rx, re.I)) for n, rx in (
    ("opening", r"\bopen(?:ing|ed)\b"), ("closing", r"\b(?:submission|closing|close|due\s*date|receipt)\b"),
    ("award", r"\bletter\s*of\s*(?:acceptance|award)\b|\bloa\b|\baward\b"), ("completion", r"\bcompletion\b"),
    ("order", r"\b(?:supply|purchase)\s*order\b"), ("start", r"\bappointed\s*date\b|\bcommencement\b|\bdate\s*of\s*start\b"),
    ("other", r"\bvalidity\b|\bexpiry\b|\bend\b|\bdeliver|\bcommission|\binstall|\bhand|\binvoice\b|\bagreement\b|\bwhichever\b|\bnotice\b|\bmaintenance\b|\bwarranty\b|\bliability\b")))
_RIVAL_EVENTS = {frozenset(p) for p in (("opening", "closing"), ("opening", "award"), ("closing", "award"), ("opening", "completion"), ("closing", "completion"), ("award", "completion"),
                                        ("start", "completion"), ("opening", "order"), ("closing", "order"), ("completion", "order"))}


def _since(text: str, fig: Figure) -> tuple[bool, str, str] | None:
    """(whether it counts back, the event a period is counted from, the words that name it), when they name one event."""
    m = _SINCE.search(text[fig.end:])
    if not m or m.start() > 45:
        return None
    named = _found(_EVENTS, m.group(2))
    return (m.group(1).lower() == "before", named.pop(), m.group()) if len(named) == 1 else None


_SIDES = tuple((re.compile(a, re.I), re.compile(b, re.I)) for a, b in (
    (r"\binclud(?:ing|es?|ed)\b|\binclusive\s*of\b|सहित", r"\bexclud(?:ing|es?|ed)\b|\bexclusive\s*of\b|को\s*छोड़\s*कर|छोड़कर"),
    (r"\bwhichever\s*(?:is\s*)?(?:the\s*)?(?:later|more|higher)\b", r"\bwhichever\s*(?:is\s*)?(?:the\s*)?(?:earlier|less|lower)\b")))


# ── The four ways round ──────────────────────────────────────────────

def _denied(claim: str, unit: str) -> bool:
    ways = _force(claim), _force(unit)
    if frozenset(ways) not in _AGAINST or not _same_figures(claim, unit) or _who(claim) != _who(unit) or bool(_WITHOUT.search(claim)) != bool(_WITHOUT.search(unit)):
        return False
    refused, granted = (claim, unit) if ways[0] in ("no", "free") else (unit, claim)
    about, acts = _things(refused), (_found(_ACTS, refused), _found(_ACTS, granted))
    if not about or _missing(about, granted) or {w.lower() for w in _WHEN.findall(refused)} - {w.lower() for w in _WHEN.findall(granted)}:
        return False  # what is refused is narrower than what is granted: both can be true
    if not _VERB.search(granted) or not (_MAY.search(granted) or _MUST.search(granted) or _GRANTED.search(granted)) or all(acts) and not acts[0] & acts[1]:
        return False
    if {w.lower() for w in _HIDDEN.findall(claim)} != {w.lower() for w in _HIDDEN.findall(unit)}:
        return False
    extra = _missing(_things(granted), refused)
    return not extra or len(extra) <= 2 and len(set(about)) >= 2 and len(extra) < len(set(_things(granted)))


def _same_but(claim: str, unit: str) -> bool:
    """Same yes or no, same audience, and nothing in the claim that the tender's sentence does not have."""
    return _force(claim) in ("yes", "must", "can") and _force(unit) in ("yes", "must", "can") and _who(claim) == _who(unit) and not _missing(_things(claim), unit) \
        and {w.lower() for w in _HIDDEN.findall(claim)} == {w.lower() for w in _HIDDEN.findall(unit)}


_LOOSE_LIMIT = re.compile(r"\bup\s*-?to\b|\bwithin\b", re.I)  # "valid up to 45 days beyond" is a least, "pay within 45 days" a most
_LIMITS = re.compile(r"\bat\s*-?(?:least|most)\b|\bminimum\b|\bmaximum\b|\bup\s*-?to\b|\bwithin\b|\blimited\s*to\b|\bor\s*(?:more|above)\b|\b(?:more|less)\s*than\b", re.I)


def _other_limit(claim: str, unit: str) -> bool:
    claim, unit = (_LOOSE_LIMIT.sub(" ", t) for t in (claim, unit))
    mine, theirs = figures(claim), figures(unit)
    if len(mine) != 1 or not _same_but(_LIMITS.sub(" ", claim), unit) or not _things(_LIMITS.sub(" ", claim)):
        return False
    same = [o for o in theirs if mine[0].same(o)]
    return len(same) == 1 and _per(claim, mine[0]) == _per(unit, same[0]) and {_bound(claim, mine[0]), _bound(unit, same[0])} == {"most", "least"}


def _other_doer(claim: str, unit: str) -> bool:
    a, b = _doers(claim), _doers(unit)
    if len(a) != 1 or len(b) != 1 or frozenset(a | b) not in _RIVALS or not _same_figures(claim, unit):
        return False
    return _same_but(_BY.sub(" ", claim), unit) and not _missing(_things(_BY.sub(" ", unit)), claim)


def _other_start(claim: str, unit: str) -> bool:
    periods = [f for f in figures(claim) if f.kind == "duration"]
    if len(periods) != 1 or not (mine := _since(claim, periods[0])):
        return False
    same = [o for o in figures(unit) if periods[0].same(o)]
    if len(same) != 1 or not (its := _since(unit, same[0])) or mine[0] != its[0] or frozenset((mine[1], its[1])) not in _RIVAL_EVENTS:
        return False
    rest = claim.replace(mine[2], " ")
    subjects = [{n for _, _, n in _named(_bare(t, figures(t)))} - {"closing"} for t in (rest, unit.replace(its[2], " "))]
    return bool(_things(rest)) and subjects[0] == subjects[1] and _same_but(rest, unit)


def _other_side(claim: str, unit: str) -> bool:
    for one, two in _SIDES:
        mine, its = (bool(one.search(claim)), bool(two.search(claim))), (bool(one.search(unit)), bool(two.search(unit)))
        if sorted(mine) == [False, True] and its == mine[::-1]:
            left, right = (two.sub(" ", one.sub(" ", t)) for t in (claim, unit))
            return _same_figures(claim, unit) and _same_but(left, right) and not _missing(_things(right), left)
    return False


# ── The whole claim against everything it cites ──────────────────────

def _whole(cited: tuple[Unit, ...]) -> Iterator[Unit]:
    """The sentences of a source that are whole and stand by themselves."""
    for i, u in enumerate(cited):
        nxt = cited[i + 1] if i + 1 < len(cited) else None
        joined_on = nxt is not None and nxt.raw != u.raw and nxt.raw.startswith(u.raw)
        tail = i > 0 and cited[i - 1].raw != u.raw and cited[i - 1].raw.endswith(u.raw)
        after = cited[i + 2] if joined_on and i + 2 < len(cited) else nxt
        if joined_on or tail or "|" in u.raw or u.before.rstrip().endswith((":", ":-", ",", " -")):
            continue
        if after is not None and _GOES_ON.match(after.raw):
            continue
        yield u


def reverses(sentence: str, sources: list[str]) -> str | None:
    """The tender's own words that say the opposite of the sentence, when that is certain."""
    claim = _core(plain(sentence).strip())
    if _HEDGED.search(claim) or _ASKED_NO.search(claim):
        return None
    of_class = set(_CLASS.findall(claim))
    cited = [units(t) for t in sources]
    said = list(_simple(claim))
    ways = _denied, _other_limit, _other_doer, _other_start, _other_side
    for u in (u for src in cited for u in _whole(src)):
        text = _core(u.text)
        if _HEDGED.search(text) or _ASKED_NO.search(text) or of_class != set(_CLASS.findall(text)):
            continue
        if any(way(a, b) for a in said for b in _simple(text) for way in ways) and not any(_agrees(claim, o) for src in cited for o in src if o is not u):
            return u.raw
    return None


def _agrees(claim: str, other: Unit) -> bool:
    """Another sentence that may be the one the claim was taken from: it has the claim's words and does not say the opposite."""
    words, text = _things(claim), _core(other.text)
    if _missing(words, text) or not all(any(f.same(o) for o in other.figures) for f in figures(claim)):
        return False
    return not any(way(a, b) for a in _simple(claim) for b in _simple(text) for way in (_denied, _other_limit, _other_doer, _other_start, _other_side))
