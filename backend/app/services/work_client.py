"""Who a work was done for: a public body, a private owner, or not clear from the name."""
from __future__ import annotations

import re

from app.services.money_parse import bounded

_PRIVATE_RE = re.compile(r"\b(?:pvt|private|llp|builders?|developers?|promoters|housing\s+society|associates|& ?sons|traders|individual|shri|smt)\b", re.I)
_TRADE_NAME_RE = re.compile(r"\b(?:enterprises|industries)\b", re.I)
_PUBLIC_RE = re.compile(
    r"\b(?:pwd|cpwd|nhai|mes|railways?|municipal\w*|corporation|nigam|board|department|dept|govt|government|authority|"
    r"parishad|panchayat|palika|ministry|zila|zilla|council|mandal|vibhag|psu|ntpc|ongc|bhel|iocl|sail|water\s+resources|"
    r"p\.w\.d|pmc|bmc|nmc|mcd|dda|jal|irrigation|pradhikaran|university|police|smart\s+city|discom|mcgm|nmmc|ghmc|bbmp|kmc|iit|nit|iisc|aiims|jnu|isro|drdo|barc|csir|icar|icmr|esic|epfo|bsnl|gail|hpcl|bpcl|nhpc|sjvn|"
    r"powergrid|pgcil|seci|nbcc|hscc|rites|ircon|rvnl|dfccil|aai|bel|hal|metro|cantonment|kendriya\s+vidyalaya|cbse|nabard|rbi|lic|central|state|"
    # offices of the administration, forces, courts, and institutions the State runs
    r"commissioner(?:ate)?|collector(?:ate)?|directorate|secretariat|magistrate|election|high\s+court|district|tehsil|taluka?|block\s+development|"
    r"air\s+force|indian\s+army|navy|crpf|bsf|cisf|itbp|ssb|assam\s+rifles|india\s+post|doordarshan|prasar\s+bharati|"
    r"iim|iiser|iiit|nift|igcar|npcil|neepco|nlc|nmdc|nalco|hindustan\s+(?:petroleum|copper|aeronautics)|bharat\s+(?:petroleum|electronics|heavy|sanchar|coking)|coal\s*fields?|port\s+trust|development\s+authority|"
    r"(?:indian|national)\s+institute|navodaya|"
    # banks owned by the Central Government
    r"state\s+bank|sbi|bank\s+of\s+(?:maharashtra|india|baroda)|punjab\s+(?:national|and\s+sind|&\s+sind)\s+bank|canara\s+bank|union\s+bank|indian\s+(?:overseas\s+)?bank|uco\s+bank|"
    # State power companies
    r"m?s?[a-z]{0,4}(?:sedcl|setcl|spgcl|epdcl|npdcl|spdcl|vvnl|pvvnl|vnl)|"
    r"विभाग|निगम|परिषद|पंचायत)\b", re.I)


def is_private(client: str | None) -> bool:
    return bool(_PRIVATE_RE.search(client or "")) or bool(_TRADE_NAME_RE.search(client or "")) and not _PUBLIC_RE.search(client or "")


_INSTITUTE_RE = re.compile(r"\b(?:iits?|iims?|iisers?|nits?|iisc|iiits?|aiims|jnu|jipmer|nift|institutes?|institutions?|universit\w+|colleges?|schools?|vidyalaya|vidyapeeth|academy)\b", re.I)


def is_institute(client: str | None) -> bool:
    return bool(_INSTITUTE_RE.search(client or ""))


def is_public(client: str | None) -> bool:
    """"Metro Builders Pvt Ltd" is not a public body, whatever else its name holds."""
    return bool(_PUBLIC_RE.search(client or "")) and not _PRIVATE_RE.search(client or "")


# Kinds of client a clause may ask for by name: how the clause says it, and how the name of such a client looks.
_KINDS = (
    ("a teaching or research institution", r"institut(?:e|ion)s?|universit(?:y|ies)|colleges?|schools?", _INSTITUTE_RE),
    ("a hospital", r"hospitals?|medical\s+colleges?|health\s*care\s+(?:units?|centres?)", re.compile(r"\b(?:hospitals?|aiims|jipmer|esic|medical|health|clinic|nursing)\b", re.I)),
    ("a bank", r"banks?", re.compile(r"\b(?:bank|sbi|rbi|nabard)\b", re.I)),
    ("the railways", r"(?:indian\s+)?railways?", re.compile(r"\b(?:rail\w*|rites|ircon|rvnl|dfccil|konkan|metro)\b", re.I)),
)
_BEFORE_KIND = r"(?:(?:large|reputed|any|the|autonomous|academic|educational|research|technical|medical|central|state|national|government|govt\.?|nationali[sz]ed|scheduled|public\s+sector|private|of|other|residential)\s+)*"


# What may follow the client in such a clause. Anything else ("... or any PSU", "college building") may widen or change it.
_AFTER_KIND_RE = bounded(r"\s*(?:$|[.;:]|(?:,\s*)?(?:as\s+(?:follows|under|below|detailed)|during|within|in\s+the\s+(?:last|past)|over\s+the|costing|of\s+value|worth|valu\w+|completed|executed|each|having|with|not\s+less)\b)", re.I)


def kind_asked(text: str) -> tuple[str, re.Pattern] | None:
    """"similar works in any of the universities or colleges": the one kind of client the works must be for. None when others will do as well."""
    for name, said, looks in _KINDS:
        one = rf"{_BEFORE_KIND}(?:{said})"
        m = re.search(rf"\b(?:works?|services?|contracts?|experience)\s+(?:in|for|with|at|to)\s+{one}(?:\s*(?:/|,|&|\bor\b|\band\b)\s*{one})*(?:\s+of\s+repute)?", text, re.I)
        if m and _AFTER_KIND_RE.match(text[m.end():]):
            return name, looks
    return None
