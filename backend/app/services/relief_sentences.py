"""
Sentences that spare one group of bidders a condition: "MSEs need show only 50% of this figure", "startups are excused",
"CPSEs are exempted". Each is settled by the company's own confirmed facts: it is for this company, it is not, or a named
fact is missing. A sentence with anything else in it is not settled here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.services.clause_text import sentences

_MSE_RE = re.compile(r"\bmicro\s*(?:,|and|&|/|or)?\s*(?:and\s+)?small\s*(?:(?:and|&|/|or)\s*medium\s*)?(?:scale\s+)?(?:enterprises?|units?|industries)?(?:\s*\(\s*(?:mses?|msmes?)\s*\))?|\bms(?:m)?es?\b|सूक्ष्म\s+(?:एवं|और|तथा|व)\s+लघु(?:\s+उद्यम\w*)?", re.I)
_STARTUP_RE = re.compile(r"\bstart\s*-?\s*ups?\b|स्टार्ट\s*-?\s*अप", re.I)
_CPSE_RE = re.compile(r"\b(?:central\s+|state\s+)?public\s+sector\s+(?:enterprises?|undertakings?|units?)|\bcps[eu]s?\b", re.I)
_TRADER_RE = re.compile(r"\btraders?\b", re.I)
_MEDIUM_RE = re.compile(r"\bmsmes?\b|\bmedium\b", re.I)

_GIVES_RE = re.compile(r"\bneither\s+(?:condition|requirement|criteri\w+|of\s+(?:these|the\s+two)(?:\s+conditions?)?)\s+(?:shall\s+|will\s+)?appl(?:y|ies)\b(?:\s+to\b)?|\bexempt\w*|\bwaive\w*|\bexcus\w*|\bnot\s+(?:be\s+)?(?:applicable|required|insisted\s+(?:upon|on)?)\b|\b(?:does|do|shall|will)\s+not\s+apply\b|\bneed(?:s)?\s+not\s+(?:meet|satisfy|fulfil+|comply\s+with|have|show|furnish|submit)\b|\bspared\b", re.I)
_SHARE_RE = re.compile(r"(?:\bonly\s+|\bto\s+|\bbe\s+|\bup\s*to\s+)?(\d{1,2}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)\s*(?:of\s+(?:this|the|that|it|such)\s*(?:figure|amount|value|limit|requirement|turnover|above|condition)?|only)?", re.I)
_REDUCES_RE = re.compile(r"\bneed(?:s)?\s+(?:to\s+)?(?:show|meet|have|satisfy)?\s*only\b|\bneed\s+only\b|\bonly\s+need\b|\breduced\s+to\b|\brelaxed\s+to\b", re.I)
# "shall be relaxed by 15 percent": 85% of the figure is still asked
_CUT_BY_RE = re.compile(r"\b(?:relaxed|reduced|lowered|lower)\s+by\s+(\d{1,2}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)", re.I)
_HI_GIVES_RE = re.compile(r"(?:से\s+)?(?:पूर्ण\s+|पूरी\s+)?छूट\s+(?:रहेगी|दी\s+जाए?गी|मिलेगी|होगी|है|प्राप्त\s+होगी)|शिथिल\s+(?:की|रहेगी)[ऀ-ॣ\s]*")
_HI_MAKER_RE = re.compile(r"निर्माता\w*")
_REFUSES_RE = re.compile(r"\b(?:no|nor)\s+(?:\w+\s+){0,3}?(?:relaxations?|exemptions?|concessions?|waivers?|relief)\b|\b(?:relaxations?|exemptions?|concessions?|waivers?|relief)\b[^.;]{0,70}?\b(?:not|never)\s+(?:be\s+)?(?:\w+\s+)?(?:given|granted|allowed|extended|admissible|available|applicable|considered|entertained|permitted|apply)\b"
                         r"|\bnot\s+(?:be\s+)?(?:relaxed|exempted|exempt|waived|excused)\b|(?:छूट|शिथिलता|रियायत)[^।;]{0,40}?(?:नहीं|न)(?=\s|$)", re.I)

_MAKES_RE = re.compile(r"\b(?:which|who|that)\s+(?:themselves\s+)?(?:manufactur\w+|make|produce)\b[^.;,]{0,60}|\bmanufactur(?:er|ers|ing)\b(?:\s+(?:of|the|offered|tendered|items?|goods|products?|units?))*", re.I)
_OWNED_RE = re.compile(r"\b(?:owned|run|led)\s+by\s+[^.;]{0,20}?(?:sc\s*(?:/|and|or|&)?\s*st|scheduled\s+castes?|wom[ae]n)[^.;]{0,40}?(?:entrepreneurs?|persons?)?|\bsc\s*/\s*st\b(?:\s*-?\s*owned)?(?:\s+entrepreneurs?)?|\bwom[ae]n\s*-?\s*owned\b", re.I)
_STATE_RE = re.compile(r"\b(?:registered|located|situated|based)\s+(?:in|within|with)\s+(?:the\s+)?(?:state\s+of\s+)?(?P<state>[a-z]+(?:\s+(?:and\s+)?[a-z]+)?)", re.I)
# Udyam numbers carry the State: UDYAM-MH-12-0000001
_UDYAM_STATE = {"ap": "andhra pradesh", "as": "assam", "br": "bihar", "cg": "chhattisgarh", "ga": "goa", "gj": "gujarat", "hr": "haryana", "hp": "himachal pradesh", "jh": "jharkhand", "kr": "karnataka", "ka": "karnataka",
                "kl": "kerala", "mp": "madhya pradesh", "mh": "maharashtra", "od": "odisha", "or": "odisha", "pb": "punjab", "rj": "rajasthan", "tn": "tamil nadu", "ts": "telangana", "tg": "telangana", "tr": "tripura",
                "up": "uttar pradesh", "uk": "uttarakhand", "wb": "west bengal", "dl": "delhi", "jk": "jammu and kashmir"}
_PLAIN = frozenset("""a an the this that these those it its is are be been being shall will may must should can has have having hold holding for from of to in on by with and or as only all any such under over above
udyam registration registered valid certificate enterprises enterprise units unit bidders bidder firms firm companies company recognised recognized dpiit department promotion industry internal trade condition conditions requirement requirements
criterion criteria clause figure amount value limit need needs meet meeting show satisfy fulfil fulfill comply furnish submit apply applies applicable not themselves who which get gets given usual turnover experience prior net worth
solvency central state government govt here also however if per latest definition definitions msme rules rule average annual minimum past
उद्यम पंजीकृत पंजीकरण को की के से शर्त शर्तों टर्नओवर अनुभव वार्षिक औसत इस हेतु लिए""".split())
# The usual closing words of the relief: quality is judged with the technical bid.
_QUALITY_RE = re.compile(r"\bsubject\s+to\s+(?:their\s+)?(?:meeting|fulfil\w*)\s+(?:of\s+)?(?:the\s+)?quality\s+(?:and|&)\s+technical\s+specifications?", re.I)


@dataclass(frozen=True)
class Relief:
    effect: str                  # none | full | share | unknown
    who: str = ""
    share: float | None = None   # the part of the figure that is still asked, 0.5 for "only 50%"
    missing: str = ""            # the fact that would settle it


# "MSEs are excused from the turnover condition but must still meet this one"
_BUT_THIS_RE = re.compile(r"\bbut\s+(?:they\s+)?(?:must|shall|should|will\s+have\s+to)\s+(?:still\s+|also\s+)?(?:meet|satisfy|fulfil+)\s+this\b", re.I)


# "Medium enterprises are not covered by the exemption", "Contractors of lower class will not be considered even if ..."
_SHUTS_RE = re.compile(r"\b(?:may|can|shall|will|must|should|do|does)\s*not\s+(?:bid|participate|tender|quote|qualify|get|count)\b|\bcan\s*not\s+(?:be\s+)?(?:\w+\s+)?(?:added|counted|clubbed|combined|considered|taken|used|included|allowed|accepted|claimed|given|relaxed)\b|"
                       r"\b(?:shall|will|are|is|must|should|would)\s+not\s+(?:be\s+)?(?:\w+\s+)?(?:covered|considered|counted|added|clubbed|combined|aggregated|summed|looked\s+at|accepted|acceptable|eligible|entertained|allowed|permitted|admissible|recogni[sz]ed|reckoned|entitled|qualify|taken|given)\b", re.I)
# "exempted from tender fee and earnest money only": the condition at hand stands.
_FEES_ONLY_RE = re.compile(r"\bexempt\w*\s+from\s+(?:(?:payment|submission)\s+of\s+)?(?:the\s+)?(?:(?:tender|bid|document|processing|emd|earnest|money|deposit|security|fees?|cost|and|or|of|/|&|,|\(|\))[\s,/&]*)+only\b", re.I)


# "Any shortfall will not be considered a ground for rejection": two negatives, and the bidder is let in.
_NOT_SHUT_RE = re.compile(r"\breject\w*|\bdisqualif\w*|\bineligib\w*|\bdebar\w*|\bshort\s*fall\w*|\bfall\w*\s+short\b|\bdeficien\w*|\bdeviat\w*|\bnon\s*-?\s*(?:responsive|complian\w+)|\bgrounds?\b", re.I)


def refuses(sentence: str) -> bool:
    """"No relaxation to MSEs", "the usual concession will not be given": nobody is spared anything."""
    if _NOT_SHUT_RE.search(sentence):
        return bool(_REFUSES_RE.search(sentence)) and not re.search(r"\bnot\b", _REFUSES_RE.sub(" ", sentence), re.I) and not re.search(r"\b(?:but|except|unless|otherwise|provided)\b", sentence, re.I)
    rest = _SHUTS_RE.sub(" ", _FEES_ONLY_RE.sub(" ", sentence))
    if rest != sentence and not re.search(r"\b(?:but|except\w*|unless|otherwise|provided|however|relax\w*|waive\w*|also\s+be|need\s+not)\b", rest, re.I) and (_FEES_ONLY_RE.search(sentence) or not re.search(r"\bexempted\b", rest, re.I)):
        return True
    return bool(_REFUSES_RE.search(sentence)) and not re.search(r"\b(?:but|except|unless|otherwise|provided)\b", sentence, re.I)


# A sentence that takes something ("is accepted", "also counts", "may bid up to their limit") besides the one that sets the condition.
_TAKES_RE = re.compile(r"\b(?:is|are|be|being|stands?)\s+(?:also\s+|equally\s+)?(?:accept\w+|admissible|allowed|permitted|enough|sufficient|count(?:ed|able)|reckoned|recogni[sz]ed|admitted|taken\s+into\s+account)\b|\b(?:also|will|shall|may|can)\s+(?:\w+\s+)?(?:counts?|do|qualify|serve|suffice)\b|\b(?:may|can)\s+(?:\w+\s+)?(?:bid|tender|quote|apply|participate|compete|cover)\b|\bcounts?\s+(?:as|towards|too|if|when)\b|\bcounts?\W*$|"
                       r"\bleav\w+\s+out\b|\bleft\s+out\b", re.I)
_NOT_RE = re.compile(r"\b(?:not|no|never|nor|only|neither|cannot)\b|n't\b", re.I)


def lets_others_in(text: str) -> list[str]:
    """The sentences after the first that take something without a "not" or an "only": each may be another way to meet the clause."""
    return [s for s in sentences(text)[1:] if _TAKES_RE.search(s) and not _NOT_RE.search(s)]


# "... may be relaxed for startups", "running works shall also be considered", "a deposit may be given instead".
_ONLY_HELPS_RE = re.compile(
    r"\b(?:relaxed|waived|exempt(?:ed)?|excused|condoned|spared|overlooked)\b|\bneeds?\s+not\b|\b(?:shall|will|may|can)\s+also\s+(?:be\s+)?(?:accepted|considered|counted|eligible|admissible|allowed|reckoned|qualify)\b|"
    r"\b(?:is|are)\s+also\s+(?:acceptable|admissible|eligible|allowed)\b|^alternatively\b[^.;]*\b(?:may|can)\b|छूट\s+(?:दी\s+जा\w*|मिलेगी|होगी|अनुमन्य)|भी\s+(?:मान्य|स्वीकार\w*|पात्र)", re.I)
# A condition or a limit inside such a sentence can still ask something of a bidder who meets the rest.
_ASKS_TOO_RE = re.compile(
    r"\b(?:only|must|if|provided|subject|when|where|unless|but|however|except|not|no|nor|never|without|should|required|requires?|private|sub\s*-?\s*contract\w*|sub\s*-?\s*let\w*|foreign|abroad|joint|jv|consorti\w*)\b|केवल|यदि|बशर्ते|परन्तु|परंतु|लेकिन|नहीं|शर्त", re.I)


def only_helps(sentence: str) -> bool:
    """The sentence can only let more bidders in: a bidder who meets the clause without it loses nothing by it."""
    asks = re.sub(r"\bneeds?\s+not\b|\bexempt(?:ed)?\s+from\s+(?:payment\s+of\s+)?(?:emd|bid\s+security|tender\s+fee)\s+only\b", " ", sentence, flags=re.I)
    return bool(_ONLY_HELPS_RE.search(sentence.strip(" (")) and not _ASKS_TOO_RE.search(asks))


def names_group(sentence: str) -> bool:
    return any(rx.search(sentence) for rx in (_MSE_RE, _STARTUP_RE, _CPSE_RE))


def _unknown_words(sentence: str) -> list[str]:
    t = sentence
    for rx in (_MSE_RE, _STARTUP_RE, _CPSE_RE, _TRADER_RE, _MAKES_RE, _HI_MAKER_RE, _OWNED_RE, _STATE_RE, _CUT_BY_RE, _HI_GIVES_RE, _QUALITY_RE, _GIVES_RE, _REDUCES_RE, _SHARE_RE):
        t = rx.sub(" ", t)
    return [w for w in re.findall(r"[a-z]{2,}|\d+|[ऀ-ॣ]{2,}", t.lower()) if w not in _PLAIN]


def _is_member(sentence: str, c: Any) -> tuple[bool | None, str, str]:
    """(belongs, group, missing fact)."""
    if _MSE_RE.search(sentence):
        who = "micro and small enterprises"
        if c.msme_category in ("micro", "small"):
            return True, who, ""
        if c.msme_category == "medium":
            return bool(_MEDIUM_RE.search(sentence)), who, ""
        return None, who, "your Udyam number and category"
    if _STARTUP_RE.search(sentence):
        # Company › Details asks for the start year and for DPIIT recognition together: the year alone means the answer was no.
        return True if c.is_startup else None if c.registration_year is None else False, "startups", "whether you are a startup recognised by DPIIT"
    return False, "public sector enterprises", ""        # a contractor on its own account is not one


def settle(sentence: str, company: Any) -> Relief | None:
    """What the sentence does for this company; None when it is not a plain relief sentence."""
    if refuses(sentence) and (names_group(sentence) or _TRADER_RE.search(sentence)):
        return Relief("none")
    if not names_group(sentence):
        return None
    if _BUT_THIS_RE.search(sentence):
        return Relief("none")
    if _MSE_RE.search(sentence) and _STARTUP_RE.search(sentence):
        return None
    share, cut = _SHARE_RE.search(sentence) if _REDUCES_RE.search(sentence) else None, _CUT_BY_RE.search(sentence)
    if not share and not cut and not _GIVES_RE.search(sentence) and not _HI_GIVES_RE.search(sentence) or _unknown_words(sentence):
        return None
    member, who, missing = _is_member(sentence, company)
    if member is False:
        return Relief("none", who)
    if member and _STATE_RE.search(sentence) and (state := next((s for s in _UDYAM_STATE.values() if s in _STATE_RE.search(sentence).group("state").lower()), None)):
        code = re.match(r"udyam-([a-z]{2})-", (company.udyam or "").lower())
        mine = _UDYAM_STATE.get(code.group(1)) if code else None
        if mine and mine != state:
            return Relief("none", who)
        if not mine:
            member, missing = None, "the State of your Udyam registration"
    elif member and re.search(r"\b(?:of|in|from|within)\s+(?:this|that|the|our)\s+(?:state|district)\b(?!\s+(?:govt|government))", sentence, re.I):
        member, missing = None, "the State of your Udyam registration"
    elif member and _STATE_RE.search(sentence) and re.search(r"\bstate\s+of\b", sentence, re.I):
        member, missing = None, "the State of your Udyam registration"
    if member and _OWNED_RE.search(sentence):
        member, missing = None, "who owns your company (SC/ST or women entrepreneurs)"
    if member and who.startswith("micro") and company.msme_activity != "manufacturing":
        if company.msme_activity == "trading" and (_MAKES_RE.search(sentence) or _HI_MAKER_RE.search(sentence)):
            return Relief("none", who)
        if (_MAKES_RE.search(sentence) or _HI_MAKER_RE.search(sentence)) or company.msme_activity == "trading":
            member, missing = None, "whether you make the item yourself"
    if member is None:
        return Relief("unknown", who, missing=missing)
    if cut:
        return Relief("share", who, 1 - float(cut.group(1)) / 100)
    return Relief("share", who, float(share.group(1)) / 100) if share else Relief("full", who)
