"""Who a work was done for: a public body, a private owner, or not clear from the name."""
from __future__ import annotations

import re

_PRIVATE_RE = re.compile(r"\b(?:pvt|private|llp|builders?|developers?|promoters|housing\s+society|associates|& ?sons|traders|individual|shri|smt)\b", re.I)
_TRADE_NAME_RE = re.compile(r"\b(?:enterprises|industries|limited|ltd|infra\w*|constructions?|engineers)\b", re.I)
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
