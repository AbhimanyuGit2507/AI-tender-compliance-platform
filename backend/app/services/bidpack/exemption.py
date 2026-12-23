"""
May this firm skip the EMD as a micro or small enterprise? The shared eligibility rule decides; this module gives it the
whole tender text and adds how sure we are. "clear" needs a plain grant for the EMD and nothing in the documents that limits it.
"""
from __future__ import annotations

import inspect
import re
from types import SimpleNamespace
from typing import Any

from app.services.bidpack.rules import Corpus

_EMD = re.compile(r"\bE\.?M\.?D\b|earnest\s+money|bid[\s-]*security|bid\s+bond|बयाना|धरोहर|अमानत|अग्रिम\s+धन", re.I)
_MSE = re.compile(r"\bMS(?:E|ME)s?\b|micro\b|small\s+(?:scale\s+)?(?:enterprise|industr|unit)|\bSSIs?\b|\bNSIC\b|udyam|udyog\s+aadhaar|लघु|सूक्ष्म", re.I)
_RELIEF = re.compile(r"exempt\w*|waive\w*|relax\w*|concession\w*|relief|(?:need|required?|liable)\s+not|not\s+(?:be\s+)?(?:required|liable|need\w*)|छूट|मुक्त|माफ", re.I)
_LIMIT = re.compile(r"\b(?:no|not|never|nil|none|cannot|neither|nor|only|except(?:ing|ion)?|excluding|irrespective|regardless|notwithstanding|mandatory|mandatorily|compulsor\w+|withdrawn|discontinued|"
                    r"barred|partial\w*|half|reduced|subject\s+to|provided|unless|but|however|restricted|limited)\b|\d\s*(?:%|per\s*cent)|नहीं|केवल|अनिवार्य", re.I)
_MUST_PAY = re.compile(r"\b(?:shall|must|will|should|has\s+to|have\s+to|to\s+be|is\s+to|are\s+to)\s+(?:\w+\s+){0,3}?(?:pay|paid|deposit\w*|submit\w*|furnish\w*)|\bmandatory\b|\bcompulsor\w+", re.I)
_EVERYONE = re.compile(r"\b(?:all|every|each|any)\b[^.;]{0,30}\b(?:bidder|tenderer|participant|firm|contractor|agenc|supplier|categor)\w*|without\s+(?:any\s+)?exception|irrespective|regardless|सभी", re.I)
_FIRM = re.compile(r"without\s+(?:any\s+)?exception|irrespective|regardless|including|mandatory|compulsor|also|even|no\s+exempt|अनिवार्य", re.I)


def read(tender: Any, facts: list[Any], requirements: list[Any], corpus: Corpus) -> dict:
    """{"outcome", "sure": "clear" | "doubtful" | "denied", "mse": a confirmed micro or small firm, "quote"}. A denial anywhere in the documents wins."""
    from app.services.compliance_rules import company_msme_category, emd_exemption_outcome

    rows = [s for s in corpus.items if _EMD.search(s.text) or (_MSE.search(s.text) and _RELIEF.search(s.text))]
    texts = [s.text for s in rows]
    if "extra_texts" in inspect.signature(emd_exemption_outcome).parameters:
        outcome = emd_exemption_outcome(tender, facts, requirements, extra_texts=texts)
    else:
        outcome = emd_exemption_outcome(tender, facts, [*requirements, *(SimpleNamespace(exact_snippet=t, title=None) for t in texts)])

    # The requirement rows can come from a page we could not read ourselves.
    from app.services.bidpack.rules import Sentence
    seen = [*rows, *(Sentence(str(getattr(r, "source_doc_id", None) or ""), getattr(r, "page_number", None) or 0, r.exact_snippet) for r in requirements if getattr(r, "exact_snippet", None))]
    denied = limited = grant = None
    for s in seen:
        t = s.text
        emd, mse, relief, limit = _EMD.search(t), _MSE.search(t), _RELIEF.search(t), _LIMIT.search(re.sub(_RELIEF, " ", t))
        if emd and _MUST_PAY.search(t) and _EVERYONE.search(t) and _FIRM.search(t):
            denied = denied or s
        elif relief and (emd or mse) and (limit or (emd and _MUST_PAY.search(t))):
            limited = limited or s
        elif emd and mse and _MUST_PAY.search(t) and not relief:
            limited = limited or s
        elif emd and re.search(r"\b(?:mandatory|compulsor\w+)\b|अनिवार्य", t, re.I):
            limited = limited or s
        elif emd and mse and relief:
            grant = grant or s
    if outcome == "exempt" and denied:
        outcome = "not_exempt"
    sure = "denied" if denied or outcome == "not_exempt" else "clear" if outcome == "exempt" and grant and not limited else "doubtful"
    said = denied or limited or grant
    return {"outcome": outcome, "sure": sure, "mse": company_msme_category(facts) in ("micro", "small"), "quote": said.cite() if said and said.page else None}
