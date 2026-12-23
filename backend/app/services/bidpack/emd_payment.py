"""
How the tender lets the EMD be given (online, draft, bank guarantee, deposit receipt) and the amounts it names for it.

Each way is read together with the thing it pays for: "tender fee online and EMD by demand draft" says nothing against
a draft for the EMD, and "EMD will be refunded by RTGS" says nothing about how to pay it.
"""
from __future__ import annotations

import re
from typing import Any

from app.services.money_parse import find_money

NAMES = {"online": "online payment", "dd": "demand draft or banker's cheque", "bg": "bank guarantee", "fdr": "fixed deposit receipt"}
_WAY = re.compile(
    r"(?P<online>\bon-?\s?line\b(?!\s+(?:bid|tender|portal|mode\s+of\s+tender))|net\s*-?\s*banking|\bNEFT\b|\bRTGS\b|\bIMPS\b|\bUPI\b|e-?\s?payment|payment\s+gateway|electronic(?:ally)?|(?:debit|credit)\s+card|ऑनलाइन)|"
    r"(?P<dd>demand\s+drafts?|\bDDs?\b|banker'?s?[’']?s?\s+cheque|pay\s+order|डिमांड\s+ड्राफ्ट|बैंक\s+ड्राफ्ट)|"
    r"(?P<bg>(?<!performance )bank\s+guarantees?|\be?-?BGs?\b|बैंक\s+गारंटी)|"
    r"(?P<fdr>\bFDRs?\b|\bTDRs?\b|\bCDRs?\b|(?:fixed|term)\s+deposits?(?:\s+receipts?)?|deposit\s+at\s+call|एफ\.?\s?डी\.?\s?आर|सावधि\s+जमा)", re.I)
_SUBJECT = re.compile(r"(?P<emd>\bE\.?M\.?D\b|earnest\s+money|bid[\s-]*security|बयाना|धरोहर|अमानत)|"
                      r"(?P<fee>(?:tender|bid|document|processing|application|form)\s+(?:document\s+)?(?:fees?|cost|price)|cost\s+of\s+(?:the\s+)?(?:tender|bid|form)|शुल्क)|"
                      r"(?P<other>performance\s+(?:\w+\s+)?(?:security|guarantee)|\be?PBG\b|security\s+deposit|mobili[sz]ation|retention|running\s+bill|payment\s+(?:to|of)\s+(?:the\s+)?(?:contractor|bills?))", re.I)
_BACK = re.compile(r"refund|return(?:ed|ing)?\b|releas|वापस", re.I)
_NO = re.compile(r"\bnot\s+(?:be\s+)?(?:\w+\s+)?(?:accept\w*|allow\w*|permit\w*|permissible|entertain\w*|acceptable|valid|consider\w*|submit\w*|furnish\w*)|\bno\b[^.;,]{0,60}\b(?:accept|allow|entertain|permit)\w*|shall\s+be\s+(?:summarily\s+)?rejected|"
                 r"\bcannot\b|\bneither\b|स्वीकार\s+नहीं|मान्य\s+नहीं|स्वीकार्य\s+नहीं", re.I)
_OTHER_THAN = re.compile(r"\b(?:other\s+than|except(?:\s+for)?|apart\s+from)\b|\bany\s+other\s+(?:form|mode|manner|means)|के\s+अलावा", re.I)
_ONLY = re.compile(r"\b(?:only|exclusively|solely|mandatorily|compulsorily)\b|केवल|मात्र|\bही\b", re.I)
_NO_OTHER = re.compile(r"\b(?:no|any)\s+other\s+(?:\w+\s+)?(?:form|mode|manner|means|method|instrument)|अन्य\s+(?:किसी\s+)?(?:माध्यम|रूप|प्रकार)", re.I)
_PART = re.compile(r"\b(?:balance|remaining|remainder|rest|part\s+of|excess|(?<!days\s)(?<!months\s)beyond(?!\s+(?:\w+\s+){0,4}?(?:validity|expiry))|over\s+and\s+above|(?:minimum\s+of|at\s+least)(?!\s+\(?\w+\)?\s*(?:\(\w+\s*\)\s*)?(?:days|months)))\b|\d+\s*%|शेष", re.I)
_CLAUSE = re.compile(r"[;।]|\.\s+(?=[A-Z])|\b(?:but|however|whereas|while)\b|,?\s+and\s+(?=(?:the\s+)?(?:EMD|earnest|bid\s+security|tender\s+fee|such|no\b))", re.I)


def read(items: list[Any]) -> dict | None:
    """{"allowed": [...], "refused": [...], "only": bool, "part": [ways allowed for a part only], "cite", "no_cite"} or None when nothing is said."""
    allowed: set[str] = set()
    refused: set[str] = set()
    part: set[str] = set()
    only: set[str] = set()
    yes = no = nothing_else = None
    before: str | None = None
    doc = None
    for s in items:
        text = s.text
        lead = [m.lastgroup for m in _SUBJECT.finditer(s.lead)] if s.lead else []
        # "The same shall be paid online": the subject of the sentence before.
        subject = lead[-1] if lead else before if doc == s.doc_id and re.match(r"\s*(?:it|the\s+same|such|this|these|payment|the\s+(?:amount|payment|instrument)|mode\s+of\s+payment|(?:any\s+)?other\s+(?:form|mode)|no\s+other|(?:demand|cheque|DD|bank|offline))\b", text, re.I) else None
        start = 0
        named = None
        for end in [*(m.start() for m in _CLAUSE.finditer(text)), len(text)]:
            clause, start = text[start:end], end
            own = [(m.lastgroup, m.start()) for m in _SUBJECT.finditer(clause)]
            named = own[-1][0] if own else named
            ways = list(_WAY.finditer(clause))
            if not ways and _NO_OTHER.search(clause) and _NO.search(clause) and (own[-1][0] if own else subject) == "emd":
                nothing_else = no = no or s
            if not ways or _BACK.search(clause):
                subject = own[-1][0] if own else subject
                continue
            turned_down, others, sole = _NO.search(clause), _OTHER_THAN.search(clause), _ONLY.search(clause)
            for m in ways:
                near = [k for k, at in own if at < m.start()] or ([own[0][0]] if own else [])
                if (near[-1] if near else subject) != "emd":
                    continue
                way = m.lastgroup
                far = turned_down and min(abs(turned_down.start() - m.end()), abs(m.start() - turned_down.end())) > 90 and not turned_down.start() < m.start() < turned_down.end()
                if turned_down and not far and not (others and others.start() < m.start()):
                    refused.add(way)
                    no = no or s
                    continue
                if turned_down and not far:
                    only.add(way)       # "in any form other than online will not be accepted"
                elif re.search(r"\bE\.?M\.?D|earnest|security|deposit|paid|pay\b|payment|form\b|submit|furnish|accept|through|जमा|भुगतान", clause, re.I):
                    if sole and (sole.start() - m.end() < 60 and m.start() - sole.end() < 60):
                        only.add(way)
                    if way == "bg" and _PART.search(clause):
                        part.add(way)
                else:
                    continue
                allowed.add(way)
                yes = yes or s
            subject = own[-1][0] if own else subject
        kinds = [m.lastgroup for m in _SUBJECT.finditer(text)]
        if kinds or lead:
            doc, before = s.doc_id, (kinds or lead)[-1]
    if not allowed and not refused:
        return None
    return {"allowed": sorted(allowed), "refused": sorted(refused), "only": bool(allowed) and (allowed <= only or nothing_else is not None), "part": sorted(part & allowed),
            "cite": yes.cite() if yes else None, "no_cite": no.cite() if no else None}


# Between the word EMD and its figure only words that say "amount" may stand: not "50% of EMD or Rs. 20 lakh".
_AMOUNT_OF = re.compile(r"^(?:[\s:,\-–=/().]|\b(?:of|is|the|an?|for|to|sum|amount\w*|deposit|EMD|tender|bid|security|shall|be|will|rs|inr|value|fixed|at|as|money|required|payable|in|figures)\b|राशि|की|₹)*$", re.I)


def amounts(items: list[Any]) -> list[dict]:
    """[{"value", ...cite}]: every different rupee amount the tender states for the EMD, largest first."""
    out: dict[int, dict] = {}
    for s in items:
        for m in find_money(s.text):
            head = s.text[:m.start]
            said = list(_SUBJECT.finditer(head))
            if not said or said[-1].lastgroup != "emd" or not _AMOUNT_OF.match(head[said[-1].end():]):
                continue
            around = head[said[-1].end():] + s.text[m.end:m.end + 30]
            if m.value < 1000 or re.search(r"estimat|cost|turnover|maximum|minimum|limit|subject|more\s+than|less\s+than|up\s*to|exceed|above|below|penalt|per\s+(?:lakh|crore)|works?\s+(?:cost|valu)", around, re.I):
                continue
            out.setdefault(m.value, {"value": m.value, **s.cite()})
    return sorted(out.values(), key=lambda x: -x["value"])


# "minimum 50% of earnest money or Rs. 20 lakh, whichever is less, in the shape prescribed above, and balance in the shape of a bank guarantee"
_SHARE = re.compile(r"(?:at\s+least|minimum(?:\s+of)?|not\s+less\s+than|atleast)\s+(?P<n>\d{1,2})\s*(?:%|per\s*cent)\s+(?:of\s+)?(?:the\s+)?(?:amount\s+of\s+)?(?:the\s+)?(?:E\.?M\.?D\b\.?|earnest\s+money(?:\s+deposit)?|bid\s+security)(?P<rest>.{0,320})", re.I | re.S)


def share(items: list[Any]) -> dict | None:
    """{"percent": 50, "cap": 2000000 or None, ...cite}: the least part of the EMD that must be given in a form other than a bank guarantee."""
    for s in items:
        if not (m := _SHARE.search(s.text)):
            continue
        balance = re.search(r"\b(?:balance|remaining|rest)\b", m["rest"], re.I)
        if not balance or any(w.lastgroup == "bg" for w in _WAY.finditer(m["rest"][:balance.start()])) or not any(w.lastgroup == "bg" for w in _WAY.finditer(m["rest"][balance.start():])):
            continue
        cap = next(iter(find_money(m["rest"][:balance.start()])), None)
        if cap and not re.search(r"whichever\s+is\s+(?:less|lower|minimum)", m["rest"][:balance.start()], re.I):
            continue
        return {"percent": int(m["n"]), "cap": int(cap.value) if cap else None, **s.cite()}
    return None


def parts(items: list[Any]) -> dict | None:
    """{"total", "values": [...], ...cite} when one clause splits the EMD: "Rs. 1,98,900; includes Rs. 19,890 online and Rs. 1,79,010 by DD"."""
    for s in items:
        if not any(m.lastgroup == "emd" for m in _SUBJECT.finditer(s.text)):
            continue
        sums = list(dict.fromkeys(m.value for m in find_money(s.text) if m.value >= 100 and re.search(r"\d", s.text[m.start:m.end])))
        for total in sums:
            rest = [v for v in sums if v < total]
            if 2 <= len(rest) <= 4 and sum(rest) == total:
                return {"total": total, "values": rest, **s.cite()}
    return None
