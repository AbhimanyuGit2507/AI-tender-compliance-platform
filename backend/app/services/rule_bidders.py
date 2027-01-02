"""Conditions that differ by bidder: foreign firms, small enterprises and startups, and sentences elsewhere that let a bidder in."""
from __future__ import annotations

import re
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

from app.services import compliance_rules as rules
from app.services import relief_fields, relief_sentences
from app.services.clause_text import req_text, sentences, squash
from app.services.money_parse import bounded
from app.services.rule_kinds import _EXP_YEARS_RE, _FOREIGN_BIDDER_RE, _JV_SENT_RE, _WORDS, classify, _for_others
from app.services.rule_types import Context, Evaluation, KIND_LABEL, _stand_in


_MEASURED = ("turnover", "net_worth", "solvency", "working_capital", "similar_work", "profit", "experience_years", "bid_capacity")
_KIND_WORDS = {**_WORDS, "similar_work": r"\bworks?\s+experience|\bexperience|\bsimilar\s+(?:\w+\s+){0,2}works?|अनुभव|समान\s+कार्य", "experience_years": r"\bexperience|अनुभव", "bid_capacity": r"\bbid(?:ding)?\s+capacity"}


def _speaks_of_other(sentence: str, kind: str) -> bool:
    """"exempt from the turnover condition" inside a clause on past works."""
    return not re.search(_KIND_WORDS[kind], sentence, re.I) and any(re.search(rx, sentence, re.I) for k, rx in _KIND_WORDS.items() if k != kind)


# "Rs. 25 crore for foreign bidders and Rs. 2 crore for Indian bidders"
_FOREIGN_BAR_RE = bounded(r"(?:(?:rs\.?|₹|inr|usd|us\s*\$|\$|euro?s?)\s*)?[\d.,]*\d\s*(?:%|(?:lakhs?|lacs?|crores?|cr|millions?|mn)\b)?\s*(?:for|in\s+(?:the\s+)?case\s+of)\s+(?:the\s+)?(?:foreign|overseas|international)\s+(?:compan(?:y|ies)|bidders?|firms?|tenderers?|suppliers?|vendors?)\s*(?:,|/|;|\band\b|\bor\b)?\s*", re.I)
_INDIAN_SAID_RE = re.compile(r"(?:\b(?:for|in\s+(?:the\s+)?case\s+of)\s+)?(?:the\s+)?(?:indian|domestic|indigenous)\s+(?:compan(?:y|ies)|bidders?|firms?|tenderers?|suppliers?|vendors?)\b", re.I)


def _under_its_own_kind(req: Any) -> SimpleNamespace | None:
    """A clause headed "Turnover with MSE exemption" or "Work in joint venture" that sets a condition for everybody in its first sentence."""
    parts = sentences(squash(getattr(req, "exact_snippet", "") or ""))
    if classify(req) not in ("mse_relief", "jv_terms") or len(parts) < 2 or _JV_SENT_RE.search(parts[0]) or relief_sentences.names_group(parts[0]) or not (rules.find_amounts(parts[0]) or re.search(r"\d\s*(?:%|per\s*cent)", parts[0], re.I)):
        return None
    kind = classify(SimpleNamespace(title="", exact_snippet=parts[0], category=getattr(req, "category", "")))
    if kind not in ("turnover", "net_worth", "solvency", "working_capital", "similar_work"):
        return None
    own = _stand_in(req, " ".join(f"{s.rstrip(' .;')}." for s in parts))
    own.title = KIND_LABEL[kind]
    return own


def _without_foreign(req: Any) -> SimpleNamespace | None:
    """The clause without what it asks of foreign bidders. None when it says nothing to them, or when nothing else is left."""
    parts = sentences(squash(getattr(req, "exact_snippet", "") or ""))
    kind = classify(req)
    if kind not in _MEASURED or not any(_FOREIGN_BIDDER_RE.search(s) for s in parts):
        return None
    kept = [_INDIAN_SAID_RE.sub("the bidder", _FOREIGN_BAR_RE.sub(" ", s)) for s in parts if not _for_others(s)]
    if not kept or any(_FOREIGN_BIDDER_RE.search(s) for s in kept) or not any(rules.find_amounts(s) or re.search(r"\d", s) for s in kept):
        return None
    text = ". ".join(s.strip(" .;") for s in kept) + "."
    if not re.search(_KIND_WORDS[kind], text, re.I):       # the sentence for foreign bidders named what is asked
        text = f"{KIND_LABEL[kind]}: {text}"
        if any(re.search(r"\baverage\b", s, re.I) for s in parts):
            text = f"Average annual {text[0].lower()}{text[1:]}"
    own = _stand_in(req, text)
    own.title, own.numeric_value = KIND_LABEL[kind], None
    return own


def _let_in_elsewhere(req: Any, row: Evaluation, ctx: Context) -> str | None:
    """A sentence outside this clause that speaks of the same condition, or names this clause, and may let the bidder in."""
    if row.kind not in _KIND_WORDS:
        return None
    own, ref = squash(req_text(req)).lower(), str(getattr(req, "clause_ref", None) or "").strip(" .")
    named = re.compile(rf"\bclause\s*(?:no\.?\s*)?{re.escape(re.sub(r'^clause\s*', '', ref, flags=re.I))}(?![\d.]*\d)", re.I) if re.search(r"\d\.\d", ref) else None
    others = replace(ctx, requirements=[r for r in ctx.requirements if r is not req])
    for s in others.scan("spares", _sparing):
        if squash(s).lower() not in own and (re.search(_KIND_WORDS[row.kind], s, re.I) or named and named.search(s)):
            r = relief_sentences.settle(s, ctx.company)
            if not (r and r.effect == "none"):
                return s[:300]
    return None


def _sparing(text: str) -> list[str]:
    return [s for s in sentences(text) if (m := _SPARES_RE.search(s)) and not re.search(r"\b(?:not|no|never)\s+(?:be\s+)?$", s[:m.start()], re.I) and not _JV_SENT_RE.search(s) and not relief_fields.is_field(s) and not relief_sentences.refuses(s)]


_SPARES_RE = re.compile(r"\brelax\w*|\bexempt\w*|\bwaive\w*|\bexcus\w*|\bneed(?:s)?\s+not\s+(?:meet|satisfy|fulfil+|comply|have|possess)|\balso\s+(?:be\s+)?(?:accept\w*|consider\w*|count\w*|eligible)|\bnot\s+(?:be\s+)?(?:applicable|insisted)\b|"
                        r"\b(?:holding|parent)\s+company\b|\bin\s+lieu\s+of\b|\bbest\s+(?:two|three|2|3)\b|छूट|शिथिल|लागू\s+नहीं", re.I)


def _only_years(text: str) -> bool:
    """"Three years' experience in supplying taxies": a time is asked, and neither a value, a share nor a number of works."""
    return bool(_EXP_YEARS_RE.search(text)) and not rules.find_amounts(text) and not re.search(r"\d\s*(?:%|per\s*cent)", text, re.I) and not any(rules.count_phrases(text))
