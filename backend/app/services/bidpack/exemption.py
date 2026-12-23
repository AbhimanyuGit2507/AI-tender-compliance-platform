"""
May this firm skip the EMD, as a micro or small enterprise or as a recognised startup? The shared eligibility rule decides;
this module gives it the whole tender text and adds how sure we are and what is missing. "clear" needs a plain grant of the
EMD to a firm like this one and nothing in the documents that limits it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.services.bidpack.fields import real
from app.services.bidpack.rules import Corpus, Sentence

_EMD = re.compile(r"\bE\.?M\.?D\b|earnest\s+money|bid[\s-]*security|bid\s+bond|बयाना|धरोहर|अमानत|अग्रिम\s+धन", re.I)
_MSE = re.compile(r"\bMS(?:E|ME)s?\b|micro\b|small\s+(?:scale\s+)?(?:enterprise|industr|unit)|\bSSIs?\b|\bNSIC\b|udyam|udyog\s+aadhaar|लघु|सूक्ष्म", re.I)
_RELIEF = re.compile(r"exempt\w*|waive\w*|relax\w*|concession\w*|relief|(?:need|required?|liable)\s+not|not\s+(?:be\s+)?(?:required|liable|need\w*)|छूट|मुक्त|माफ", re.I)
_LIMIT = re.compile(r"\b(?:no|not|never|nil|none|cannot|neither|nor|only|except(?:ing|ion)?|excluding|irrespective|regardless|notwithstanding|mandatory|mandatorily|compulsor\w+|withdrawn|discontinued|"
                    r"barred|partial\w*|half|reduced|subject\s+to|provided|unless|but|however|restricted|limited)\b|\d\s*(?:%|per\s*cent)|नहीं|केवल|अनिवार्य", re.I)
_MUST_PAY = re.compile(r"\b(?:shall|must|will|should|has\s+to|have\s+to|to\s+be|is\s+to|are\s+to)\s+(?:\w+\s+){0,3}?(?:pay|paid|deposit\w*|submit\w*|furnish\w*)|\bmandatory\b|\bcompulsor\w+", re.I)
_EVERYONE = re.compile(r"\b(?:all|every|each|any)\b[^.;]{0,30}\b(?:bidder|tenderer|participant|firm|contractor|agenc|supplier|categor)\w*|without\s+(?:any\s+)?exception|irrespective|regardless|सभी", re.I)
_FIRM = re.compile(r"without\s+(?:any\s+)?exception|irrespective|regardless|including|mandatory|compulsor|also|even|no\s+exempt|अनिवार्य", re.I)


_STARTUP = re.compile(r"\bstart\s*-?\s*ups?\b|\bDPIIT\b|\bDIPP\b|स्टार्ट\s*-?\s*अप", re.I)
# The portal's standard line: "only manufacturers for goods and Service Providers for Services are eligible".
_MAKERS = re.compile(r"manufactur\w*|\bOEMs?\b|निर्माता", re.I)
_PROVIDERS = re.compile(r"service\s+provid\w*|providers?\s+of\s+(?:the\s+)?(?:\w+\s+)?services?|सेवा\s+प्रदाता", re.I)
_TRADERS = re.compile(r"\b(?:traders?|trading|resellers?|re-sellers?|dealers?|distributors?|stockists?)\b|व्यापारी", re.I)
_LEFT_OUT = re.compile(r"exclud|not\s+(?:be\s+)?(?:\w+\s+)?(?:eligible|entitled|exempt\w*|covered|applicable|allowed|considered|get|avail\w*)|\bno\b|नहीं", re.I)
_ELIGIBLE = re.compile(r"eligible|entitled|exempt|avail|छूट", re.I)


_PROOF = re.compile(r"[^.;]{0,60}?\b(?:documents?|certificates?|proof|cop(?:y|ies)|evidence|declaration)\b", re.I)


# "Udyam registration for the tendered item" says what every certificate must cover. It limits the relief to no kind of firm.
_THE_ITEM = re.compile(r"(?<=registration)\s+(?:certificate\s+)?(?:for|of)\s+(?:the\s+)?(?:tendered|quoted|offered|relevant)\s+(?:items?|goods|products?|stores?|services?)\b", re.I)


@dataclass
class _ItemLess(Sentence):
    said: str = ""

    def cite(self) -> dict:
        return {"doc_id": self.doc_id, "page": self.page, "quote": self.said[:400]}


class _Row:
    """A requirement with the words about the item left out."""
    def __init__(self, r: Any):
        self._r = r
        self.exact_snippet = _THE_ITEM.sub("", getattr(r, "exact_snippet", None) or "") or None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._r, name)


def _must_pay(text: str) -> bool:
    """The line asks for money. "Must submit the certificate to claim the exemption" does not."""
    return any(not ((p := _PROOF.match(text[m.end():])) and not _EMD.search(p.group())) for m in _MUST_PAY.finditer(text))


def _by_trade(text: str, kind: str | None, activity: str | None) -> str | None:
    """What a line that depends on the firm's trade means for this firm: "yes", "no", "ask" (trade not known), "skip" (about others)."""
    makers, providers, traders = _MAKERS.search(text), _PROVIDERS.search(text), _TRADERS.search(text)
    if (makers or providers) and _ELIGIBLE.search(text):
        if kind not in ("goods", "services"):
            return None
        if activity is None:
            return "ask"
        if activity == "manufacturing" and makers and kind == "goods" or activity == "services" and providers and kind == "services":
            return "yes"
        return "no"
    if traders and _LEFT_OUT.search(text) and not (makers or providers):
        return "ask" if activity is None else "no" if activity == "trading" else "skip"
    return None


def _startup_no(facts: list[Any]) -> str | None:
    """The confirmed recognition number of a startup. An empty string: a startup whose number is not entered. None: not a startup."""
    from app.services.compliance_rules import UNCONFIRMED

    for f in facts:
        if (f.fact_key or "").lower() in ("startup", "dpiit") and (getattr(f, "verification_status", None) or "verified") not in UNCONFIRMED:
            return real(f.raw_value)
    return None


def read(tender: Any, facts: list[Any], requirements: list[Any], corpus: Corpus) -> dict:
    """
    {"outcome", "sure": "clear" | "doubtful" | "denied", "as": "mse" | "startup", "mse": a confirmed micro or small firm, "why", "fix", "quote"}.
    `why` and `fix` say in plain words what stands in the way. A denial anywhere in the documents wins.
    """
    from app.services.compliance_rules import company_msme_activity, company_msme_category, nit_mse_emd_relaxation, tender_procurement_kind

    requirements = [_Row(r) for r in requirements]
    items = [_ItemLess(s.doc_id, s.page, _THE_ITEM.sub("", s.text), s.lead, s.detail, s.text) if _THE_ITEM.search(s.text) else s for s in corpus.items]
    rows = [s for s in items if _EMD.search(s.context) or ((_MSE.search(s.text) or _STARTUP.search(s.text)) and _RELIEF.search(s.text))]
    # The requirement rows can come from a page we could not read ourselves.
    seen = [*rows, *(Sentence(str(getattr(r, "source_doc_id", None) or ""), getattr(r, "page_number", None) or 0, r.exact_snippet) for r in requirements if getattr(r, "exact_snippet", None))]
    texts = [s.context for s in rows]
    kind, category, activity = tender_procurement_kind(tender), company_msme_category(facts), company_msme_activity(facts)
    is_mse, startup_no = category in ("micro", "small"), _startup_no(facts)

    denied = next((s for s in seen if _EMD.search(s.context) and _must_pay(s.text) and _EVERYONE.search(s.text) and _FIRM.search(s.text)), None)
    mse = _for_mse(tender, facts, requirements, texts, seen, kind, activity, denied)
    if not is_mse:
        mse = {**mse, **_not_an_mse(category, facts, bool(startup_no is not None))}
    best = mse
    if startup_no is not None:
        rel = nit_mse_emd_relaxation([*texts, *(s.text for s in seen)], who=_STARTUP)
        said = next((s for s in seen if rel and rel.snippet and rel.snippet[:80] in s.context), None) or next((s for s in seen if _STARTUP.search(s.text)), None)
        if denied or (rel and rel.value == "no"):
            own = {"outcome": "not_exempt", "sure": "denied", "said": denied or said, "why": "The tender asks every bidder for the EMD, or refuses the exemption."}
        elif rel and rel.value == "yes":
            own = {"outcome": "exempt", "sure": "clear" if startup_no else "doubtful", "said": said,
                   "why": "" if startup_no else "The tender exempts recognised startups, but your DPIIT certificate number is not in your company profile.",
                   "fix": "" if startup_no else "Add the number in Company, Details, and enclose the certificate."}
        elif rel:
            own = {"outcome": "unknown", "sure": "doubtful", "said": said, "why": "The tender gives startups some relief, but part of it or only to some firms."}
        elif kind in ("goods", "services"):
            own = {"outcome": "exempt", "sure": "doubtful", "said": None, "why": "By the general rule a recognised startup need not pay it, but this tender does not say so."}
        else:
            own = {"outcome": "not_stated", "sure": "doubtful", "said": None, "why": "The tender does not give startups an exemption from the EMD."}
        rank = lambda x: (x["outcome"] == "exempt", x["sure"] == "clear", x["outcome"] == "unknown")  # noqa: E731
        if rank(own) > rank(mse) or not is_mse:
            best = {**own, "as": "startup"}
    said = best.pop("said", None)
    return {"as": "mse", "why": "", "fix": "", **best, "mse": is_mse, "startup": startup_no is not None, "startup_no": startup_no or "", "quote": said.cite() if said and said.page else None,
            "item": best.get("sure") == "clear" and isinstance(said, _ItemLess)}


def _not_an_mse(category: str | None, facts: list[Any], startup: bool) -> dict:
    waiting = any(k in f"{f.fact_key or ''} {f.fact_category or ''}".lower() for f in facts for k in ("udyam", "msme"))
    if category == "medium":
        why, fix = "Your Udyam registration says medium. The exemption is for micro and small enterprises.", "Deposit the EMD."
    elif category == "unknown":
        why, fix = "Your company profile has a Udyam number but not whether you are micro or small.", "Enter the category in Company, Details."
    elif waiting:
        why, fix = "Your Udyam registration is not confirmed yet.", "Confirm it in Company, Details."
    else:
        why, fix = "Your company profile has no Udyam registration" + ("." if startup else " and no DPIIT startup recognition."), "Add the registration in Company, Details, or deposit the EMD."
    return {"why": why, "fix": fix}


def _for_mse(tender: Any, facts: list[Any], requirements: list[Any], texts: list[str], seen: list[Sentence], kind: str | None, activity: str | None, denied: Sentence | None) -> dict:
    from app.services.compliance_rules import company_msme_category, emd_exemption_outcome

    limited = grant = trade = None
    ask = False
    general: list[str] = []
    for s in seen:
        t = s.text
        emd, mse, relief = _EMD.search(s.context), _MSE.search(s.context), _RELIEF.search(t)
        by = _by_trade(t, kind, activity) if emd or mse else None
        if by == "yes":
            trade = trade or s
        elif by == "no":
            return {"outcome": "not_exempt", "sure": "denied", "said": s, "why": _TRADE_WHY.get(activity or "", "The exemption does not cover your type of business."),
                    "fix": "Deposit the EMD, or correct the type of business in Company, Details."}
        elif by == "ask":
            ask, limited = True, limited or s
        if by:
            continue
        if s in seen[:len(texts)]:
            general.append(s.context)
        if _STARTUP.search(t) and not _MSE.search(t):
            continue  # about startups alone
        limit = _LIMIT.search(re.sub(_RELIEF, " ", t))
        if relief and (emd or mse) and (limit or (emd and _must_pay(t))):
            limited = limited or s
        elif emd and mse and _must_pay(t) and not relief:
            limited = limited or s
        elif emd and re.search(r"\b(?:mandatory|compulsor\w+)\b|अनिवार्य", t, re.I):
            limited = limited or s
        elif emd and mse and relief:
            grant = grant or s
    # The trade line is settled above, so the shared rule reads the rest of the text without it.
    rest = [r for r in requirements if not _by_trade(getattr(r, "exact_snippet", None) or "", kind, activity)]
    outcome = emd_exemption_outcome(tender, facts, rest, extra_texts=general)
    is_mse = company_msme_category(facts) in ("micro", "small")
    if trade and is_mse and not denied and outcome in ("unknown", "not_stated"):
        outcome = "exempt"
    grant = grant or trade
    if outcome == "exempt" and denied:
        outcome = "not_exempt"
    sure = "denied" if denied or (outcome == "not_exempt" and is_mse) else "clear" if outcome == "exempt" and grant and not limited else "doubtful"
    why = fix = ""
    if ask:
        why, fix = "The exemption depends on your trade, and your company profile does not say whether you manufacture, provide services or trade.", "Enter it in Company, Details."
    elif sure == "denied":
        why = "The tender refuses the exemption or asks every bidder for the EMD."
    elif outcome == "not_stated":
        why = "The tender does not give micro and small firms an exemption from the EMD."
    elif outcome == "unknown":
        why = "The tender gives micro and small firms some relief, but part of it or only to some firms."
    elif outcome == "exempt" and sure != "clear":
        why = "By the general rule your firm need not pay it, but this tender does not give the exemption in clear words."
    return {"outcome": outcome, "sure": sure, "said": denied or limited or grant, "why": why, "fix": fix}


_TRADE_WHY = {
    "trading": "Your company profile says you trade. The exemption is not for traders.",
    "manufacturing": "The exemption for this tender is for service providers, and your company profile says you manufacture.",
    "services": "The exemption for this tender is for manufacturers, and your company profile says you provide services.",
}
