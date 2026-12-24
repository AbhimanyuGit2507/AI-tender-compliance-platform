"""
Full-text index of tender chunks, built here instead of by a Postgres dictionary.

The `english` dictionary drops Hindi and breaks clause numbers apart, so the lexemes are made in Python: words in
any script (Devanagari vowel signs kept), clause numbers whole ("4.2(b)"), amounts without grouping commas, and a
"cl:4.2(b)" lexeme on the chunk where that clause starts. Same folding for documents and questions.
"""
from __future__ import annotations

import re
import unicodedata

from sqlalchemy import event

from app.models import KnowledgeChunk
from app.services.clause_split import find_clause_headings, norm_ref, refs_in
from app.services.money_parse import fold_digits

_TOKEN = re.compile(
    r"\d{1,3}(?:\.\d{1,3})*(?:\([a-z0-9]{1,4}\))+"     # 4.2(b)
    r"|\d{1,3}(?:,\d{2,3})+(?:\.\d+)?"                 # 2,08,000
    r"|\d+(?:\.\d+)+"                                  # 4.2.1, 1.35
    r"|(?:[^\W_]|[ऀ-ॣॱ-ॿ\u0980-\u0dff])+", re.I)
_MAX_POSITION = 16_383

STOPWORDS = frozenset(
    "the a an is are was were be been being of and or for in on to at by with from as it its this that these those what which "
    "who whom how when where why do does did can could will would shall should may must has have had any all i we you my our "
    "your me us there if then than not no yes about please tell give much many also per into under tender document clause "
    "का की के को में से पर है हैं हो होगा होगी और या क्या कौन कितना कितनी कितने कब कहां कैसे यह वह इस उस ने लिए कि भी मुझे मेरा मेरी हमें "
    "ka ki ke ko mein me se par hai hain ho hoga hogi aur ya kya kaun kitna kitni kitne kab kahan kaise yeh ye woh is us liye "
    "bhi mujhe mera meri hum hume chahiye batao".split())

# What bidders type -> words tender documents use. Keys are matched as whole words of the question.
SYNONYMS: dict[str, str] = {
    "emd": "earnest money deposit bid security", "earnest": "emd bid security", "pbg": "performance bank guarantee security",
    "ld": "liquidated damages compensation delay penalty", "penalty": "liquidated damages compensation delay",
    "delay": "liquidated damages compensation penalty", "maf": "manufacturer authorization oem", "oem": "manufacturer authorization",
    "boq": "bill quantities schedule rates", "nit": "notice inviting", "dlp": "defect liability period maintenance warranty",
    "warranty": "defect liability guarantee", "mse": "msme micro small enterprises udyam exemption nsic",
    "msme": "mse micro small enterprises udyam exemption nsic", "startup": "dpiit exemption relaxation",
    "jv": "joint venture consortium", "consortium": "joint venture", "epc": "engineering procurement construction",
    "gst": "goods services tax gstin", "ra": "reverse auction", "turnover": "annual financial average",
    "experience": "similar works completed", "deadline": "last date submission closing due", "closing": "last date submission due",
    "duration": "period completion time", "period": "completion duration", "fee": "cost document", "deposit": "emd security",
    # Hindi and Hinglish
    "बयाना": "emd earnest money", "धरोहर": "emd earnest money", "अमानत": "emd earnest money", "ईएमडी": "emd earnest money",
    "टर्नओवर": "turnover annual", "कारोबार": "turnover", "अनुभव": "experience similar works completed", "कार्य": "work",
    "अंतिम": "last date submission closing", "तिथि": "date", "तारीख": "last date submission", "जुर्माना": "penalty liquidated damages",
    "छूट": "exemption relaxation", "पात्रता": "eligibility qualification criteria", "दस्तावेज": "documents upload",
    "दस्तावेज़": "documents upload", "लागत": "estimated cost", "राशि": "amount", "अवधि": "period completion", "शुल्क": "fee",
    "सुरक्षा": "security", "गारंटी": "guarantee", "भुगतान": "payment", "समान": "similar",
    "anubhav": "experience similar works completed", "tarikh": "last date submission", "chhoot": "exemption relaxation",
    "chhut": "exemption relaxation", "kagaz": "documents", "dastavez": "documents", "jurmana": "penalty liquidated damages",
    "rashi": "amount", "bhugtan": "payment", "guarantee": "bg bank",
}


def fold(text: str | None) -> str:
    return fold_digits(unicodedata.normalize("NFKC", text or "")).lower()


def _stem(word: str) -> str:
    """English plurals only: "bids" and "bid", "companies" and "company" must meet."""
    if not word.isascii() or not word.isalpha() or len(word) < 4 or word.endswith("ss"):
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    return word[:-1] if word.endswith("s") else word


def tokens(text: str | None) -> list[str]:
    out = []
    for m in _TOKEN.finditer(fold(text)):
        t = m.group()
        out.append(t.replace(",", "") if "," in t else _stem(t))
    return out


def _quote(lexeme: str) -> str:
    return "'" + lexeme.replace("\\", "\\\\").replace("'", "''") + "'"


def tsvector(content: str, headings: list[str] | None = None) -> str:
    """A tsvector literal. `headings`: clauses that start in this text (worked out from it when not given)."""
    positions: dict[str, list[int]] = {}
    for i, tok in enumerate(tokens(content), start=1):
        for lexeme in {tok, tok.split("(")[0]}:
            spots = positions.setdefault(lexeme[:200], [])
            if len(spots) < 200:
                spots.append(min(i, _MAX_POSITION))
    for ref in find_clause_headings(content) if headings is None else headings:
        positions.setdefault(f"cl:{ref}", []).append(1)
    return " ".join(f"{_quote(k)}:{','.join(map(str, sorted(set(v))))}" for k, v in positions.items() if k)


def query_terms(question: str, extra: str = "") -> list[tuple[str, float]]:
    """(tsquery literal, weight) per distinct term. An exact clause number outweighs every word."""
    terms: dict[str, float] = {}

    def add(term: str, weight: float) -> None:
        terms[term] = max(weight, terms.get(term, 0.0))

    for ref in refs_in(question):
        add(_quote(f"cl:{ref}"), 8.0)
        add(_quote(ref), 3.0)
        parent = re.sub(r"\([^)]*\)$", "", ref)
        if parent != ref:
            add(_quote(f"cl:{parent}"), 2.0)
    for source, weight in ((question, 1.0), (extra, 0.7)):
        raw = tokens(source)
        for tok in raw:
            if tok in STOPWORDS or (len(tok) < 2 and not tok.isdigit()) or norm_ref(tok) == tok and tok in refs_in(question):
                continue
            literal = _quote(tok)
            add(f"{literal}:*" if len(tok) >= 4 and tok.isalpha() else literal, weight)
        for word in set(re.findall(r"(?:[^\W_]|[ऀ-ॣ])+", fold(source))):
            for syn in tokens(SYNONYMS.get(word, "")):
                add(f"{_quote(syn)}:*" if len(syn) >= 4 else _quote(syn), 0.4 * weight)
    return sorted(terms.items(), key=lambda kv: -kv[1])[:40]


@event.listens_for(KnowledgeChunk, "before_insert")
def _fill_search_vector(_mapper, _connection, chunk: KnowledgeChunk) -> None:
    """No chunk is ever stored unsearchable, whoever creates it."""
    if chunk.search_vector is None:
        chunk.search_vector = tsvector(chunk.content or "")
