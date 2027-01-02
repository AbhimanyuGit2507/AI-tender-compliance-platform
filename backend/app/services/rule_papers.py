"""Registrations and certificates, how old a paper may be, EMD and fee, and what small enterprises and startups are spared."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any

from app.services import compliance_rules as rules
from app.services import credentials as creds
from app.services import relief_fields, relief_sentences
from app.services.clause_text import WORD_NUM, find_dates, first_date, fmt_inr, last_completed_fy, req_money, sentences
from app.services.rule_kinds import _RESERVED_RE
from app.services.rule_types import Context, Evaluation, KIND_LABEL, _SEVERITY, TenderView, _ev


@dataclass
class IssueLimit:
    label: str
    quote: str
    sure: date | None = None             # issued on or after this day: fresh enough
    failed_before: date | None = None    # issued before this day: too old


_AGE_N = r"(\d{1,2}|one|two|three|four|five|six|nine|twelve|एक|दो|तीन|छह|छः)\s*(?:\(\s*\w+\s*\)\s*)?"
_AGE_UNIT = r"(months?|years?|yrs?|माह|महीने|महीनों|वर्ष|साल)"
_AGE_FROM = (r"(?:\s+(?:old|earlier))?(?:\s*,?\s*(?:prior\s+to|before|from|as\s+on|on|of|preceding|reckoned\s+from|counted\s+from)\s+(?:the\s+)?(?:original\s+)?(?:last\s+|due\s+|closing\s+)?"
             r"(?:date|day)\s*(?:of\s+)?(?:the\s+)?(?:(?:issue|publication|submission|opening|receipt|closing|nit|notice|bids?|tenders?|of|inviting|the)\b\s*)*)?")
_AGE_RES = tuple(re.compile(p, re.I) for p in (
    rf"\b(?:which\s+)?(?:shall|should|must)?\s*not\s+(?:be\s+)?(?:(?:older|earlier|more|prior|before)\s*(?:than)?|exceed(?:ing)?)\s+(?:the\s+)?(?:last\s+|past\s+)?{_AGE_N}{_AGE_UNIT}{_AGE_FROM}",
    rf"\b(?:issued\s+|obtained\s+|dated\s+)?(?:within|during|in)\s+(?:the\s+)?(?:last\s+|past\s+|preceding\s+|previous\s+)?{_AGE_N}{_AGE_UNIT}{_AGE_FROM}",
    rf"\bless\s+than\s+{_AGE_N}{_AGE_UNIT}\s+old{_AGE_FROM}",
    rf"{_AGE_N}{_AGE_UNIT}\s+(?:से\s+)?(?:अधिक\s+|ज्यादा\s+)?(?:पुराना|पुरानी|पुराने|पूर्व)\s+(?:का\s+|की\s+)?(?:न|नहीं|ना)\s+(?:हो\w*)(?:\s+चाहिए)?"))
_ISSUED_AFTER_RE = re.compile(r"\b(?:dated|issued|obtained)?\s*(?:on\s+or\s+after|not\s+(?:be\s+)?(?:before|earlier\s+than|prior\s+to|older\s+than)|after)\s+(?:the\s+)?(?:date\s+)?(?:dated\s+)?(?=\d)[^;]{6,22}", re.I)
_AFTER_NOTICE_RE = re.compile(r"\b(?:in\s+original\s+)?(?:issued|obtained|dated)\s+(?:on\s+or\s+)?after\s+(?:the\s+)?(?:date\s+of\s+)?(?:publi\w+|issue|floating)(?:\s+(?:date|of|the|this|nit|tender|bid|notice|document)\b)*", re.I)
_THIS_FY_RE = re.compile(r"\b(?:issued\s+|obtained\s+)?(?:in|during|within|of|for)\s+(?:the\s+)?(?:current|same|running|present)\s+(?:financial\s+)?year(?:\s+only)?\b", re.I)


def issue_limit(text: str, tender: TenderView) -> IssueLimit | None:
    """How recent a clause wants a paper to be. None when it does not say, or says it in a way that was not read."""
    bid = tender.bid_date
    if (m := _ISSUED_AFTER_RE.search(text)) and (day := first_date(m.group(0))):
        return IssueLimit(f"dated on or after {day:%d %b %Y}", re.match(r".*?\d[\w ./,-]{0,200}?(?:19|20)\d\d|.*", m.group(0)).group(0), day, day)
    if tender.invited_on and (m := _AFTER_NOTICE_RE.search(text)):
        return IssueLimit("issued after the tender was published", m.group(0), tender.invited_on, tender.invited_on)
    if m := _THIS_FY_RE.search(text):
        start = date(last_completed_fy(bid), 4, 1) if bid else None
        return IssueLimit("from the current financial year", m.group(0), start, date.min)
    m = next((m for rx in _AGE_RES if (m := rx.search(text))), None)
    if not m:
        return None
    w, unit = m.group(1).lower(), m.group(2).lower()
    n = int(w) if w.isdigit() else {**WORD_NUM, "twelve": 12, "छह": 6, "छः": 6}[w]
    days = n * (365.25 if unit[0] in "yवस" else 30.5) + 1
    limit = f"not older than {n} {'year' if unit[0] in 'yवस' else 'month'}{'s' if n > 1 else ''}"
    if bid is None:
        return IssueLimit(limit, m.group(0))
    sure = bid - timedelta(days=days)
    early = re.search(r"\bnit\b|\bnotice\b|\bpublication\b|\binvit\w+|\bissue\s+of\b", m.group(0), re.I)
    return IssueLimit(limit, m.group(0), sure, (tender.invited_on or bid - timedelta(days=92)) - timedelta(days=days) if early else sure)


# ── Registrations and certificates ───────────────────────────────────

_IF_APPLICABLE_RE = re.compile(r"\bif\s+(?:applicable|any|claim\w*|registered)|\bwherever\s+applicable|\bfor\s+(?:claiming|availing)|"
                               r"\bin\s+case\s+(?:of\s+)?(?:mse|claim)", re.I)
# Conditions that a certificate alone does not prove, often tucked into the same sentence.
_LEFTOVER = tuple((re.compile(p, re.I), label) for p, label in (
    (r"\b(?:must|shall|should)\s+be\s+(?:an?\s+|the\s+)?(?:\w+\s+){0,2}?(?:manufacturer|oem|dealer|distributor)|\bmanufacturer\s+of\b", "being a manufacturer or dealer"),
    (r"\bincome\s*-?\s*tax\s+returns?|\bitrs?\b", "income tax returns"),
    (r"\breturns?\s+(?:for|of)\b|\bchallans?\b|\bno\s+dues?\b|\bclearance\s+certificate", "returns, challans or a clearance certificate"),
    (r"\b(?:for|since)\s+(?:at\s*least\s+|the\s+last\s+|a\s+minimum\s+(?:period\s+)?of\s+|last\s+|minimum\s+)?(?:\d{1,2}|three|five|two|seven|ten)\s*(?:\(\s*\w+\s*\)\s*)?years?|"
     r"\b(?:\d{1,2}|three|five|two|seven|ten)\s+years?\s+(?:old|of\s+existence|in\s+(?:business|operation))", "a number of years"),
    (r"\bfor\s+(?:\w+\s+){0,3}?testing\b|\bscope\b", "a particular scope"),
    (r"\bbalance\s+sheets?\b|\bbank\s+(?:details|statement)|\bcancelled\s+cheque", "other financial papers"),
    (r"\bin\s+the\s+name\s+of\b|\bfull\s*-?\s*time\b", "who holds it"),
))
_DOC_KINDS = {"gst_cert": ("gst",), "pan_card": ("pan",), "msme_udyam": ("udyam",), "epf_esic": ("epf", "esic", "labour"),
              "incorporation_cert": ("incorporation", "partnership"), "iso_cert": ("iso",),
              "contractor_license": ("contractor", "electrical")}


# "Civil enlistment will not be accepted", "contractors of higher class are not permitted"
_NOT_TAKEN_RE = re.compile(r"\b(?:shall|will|are|is|must)\s+not\s+(?:be\s+)?(?:accepted|considered|acceptable|permitted|allowed|eligible|entertained|valid)\b", re.I)
# "with CPWD / PWD (NCTD) / CCU of Ministry of ...": a list of departments, any of which will do once one was matched.
_DEPARTMENTS_RE = re.compile(r"\b(?-i:CPWD|PWD|MES|NHAI|PHED|WRD|CIDCO|BRO)\b(?:\s*\([A-Z ]{2,12}\))?(?:\s*/\s*(?-i:[A-Z])[\w&.()]*(?:\s+(?:of|and|the|&|\(?(?-i:[A-Z])[\w&.()]*))*)+", re.I)


def _shut_out(group: list[creds.Credential], barred: list[str], held: list[creds.HeldCredential]) -> tuple[creds.HeldCredential, str] | None:
    """The company's own paper of this kind, when the clause says that very paper will not do and it holds no other."""
    need, mine = group[0], [h for h in held if any(h.cred.kind == c.kind for c in group)]
    if not mine:
        return None
    for s in barred:
        gone = [c for c in creds.flat(s)]
        trade = creds.trade_in(s)
        if re.search(r"\bhigher\s+(?:class|category|grade)", s, re.I) and need.klass:
            if all(creds.compare_class(need.klass, h.cred.klass) == "higher" for h in mine):
                return mine[0], f"yours is Class {mine[0].cred.klass}, and the clause does not take a higher class than {need.klass}"
        elif trade and all(h.cred.trade == trade for h in mine) and need.trade != trade:
            return mine[0], f"yours is a {trade} registration, which the clause does not accept"
        elif gone and need.kind in ("iso", "bis") and all(any(h.cred.code == c.code for c in gone) for h in mine):
            return mine[0], f"the clause does not accept “{mine[0].name}”"
    return None


# The state itself is matched by the credential; the office that signs for it is not a further condition.
_LICENSING_BOARD_RE = re.compile(r"\bissued\s+by\s+(?:the\s+)?(?:industries\s*,?\s*energy\s+(?:and|&)\s+labou?r\s+department\s*,?\s*)(?:the\s+)?(?:govt|government)\.?\s+of\s+maharashtra(?:\s*,\s*licensing\s+board)?", re.I)
_EPF_ESI_RE = re.compile(r"\bemployees?['’]?s?\s+(?:provident\s+fund|state\s+insurance)\s*(?:\(\s*(?:epfo?|esic?)\s*\)\s*)?(?:organi[sz]ation|corporation)?", re.I)
_FOR_STATE_RE = re.compile(r"\b(?:for|in|of)\s+the\s+state\s+of\s+([A-Z][a-z]+(?:\s+(?:&\s+|and\s+)?[A-Z][a-z]+)*)", re.I)


# "in the appropriate class": the class whose limit covers this tender. Only the highest class surely does.
_FIT_CLASS_RE = re.compile(r"\b(?:appropriate|suitable|requisite|relevant|respective|corresponding|eligible|proper|commensurate|concerned|applicable)\s+(?:class|category|grade)\b|\b(?:class|category|grade)\s+(?:suited|suitable|appropriate|commensurate|fit|eligible)\b", re.I)
_TOP_CLASSES = ("ss", "s", "super", "special", "aa", "a", "i", "1")
_LIST_OF_RE = re.compile(r"\b(?:on|in)\s+the\s+(?:approved|current|standing)\s+(?:list|panel)\s+of\b|\bany\s+(?:one\s+)?of\b(?=[^.;]{0,120}\bor\b)|\bthe\s+State(?=\s+(?:PWD|public\s+works))", re.I)
_OR_CLASS_RE = re.compile(r"\bor\s+(?:in\s+)?(?:an?\s+|any\s+|the\s+)?(?:other\s+)?(?:\w+\s+)?(?:class|category|grade)\s+(?!or\s+(?:above|higher))(?:suited|suitable|appropriate|commensurate|fit|eligible|covering|with|which|that|whose)\b|\bor\s+(?:in\s+)?(?:an?\s+|the\s+)?(?:appropriate|suitable|requisite|eligible|equal|equivalent|lower)\s+(?:class|category|grade)\b", re.I)


def _credentials(req: Any, text: str, ctx: Context, primary: bool, kind: str) -> Evaluation:
    whole, barred = text, [s for s in sentences(text) if _NOT_TAKEN_RE.search(s)]
    if barred and len(barred) < len(sentences(text)):
        text = " ; ".join(s for s in sentences(text) if s not in barred)
    groups = creds.parse(text)
    row = Evaluation("NEEDS_REVIEW", kind, need=" and ".join(" or ".join(dict.fromkeys(c.label for c in g)) for g in groups)[:240] or None,
                     read=[*creds.understood(text), _DEPARTMENTS_RE, _LICENSING_BOARD_RE, _EPF_ESI_RE, *([_LIST_OF_RE] if len(groups) == 1 else []), *([one.group(0)] if len(groups) == 1 and (one := creds.any_of(text)) else [])])
    if not groups:
        return replace(row, confirmable=True, clause_unclear=False,
                       rationale="This asks for a paper we do not check automatically.",
                       how_to_fix="Read the clause and confirm that you have this paper ready.")
    on = ctx.tender.bid_date
    ref = "the closing date"
    m = re.search(r"valid\w*[^.;]{0,80}", text, re.I)
    beyond = re.search(r"(\d{2,3})\s*days", m.group(0), re.I) if m else None
    asked = find_dates(m.group(0)) if m else []
    if asked:
        on, ref = asked[0].date(), "the date in the clause"
        row.read.append(re.compile(r"\bvalid(?:ity)?\b[^.;]{0,40}?20\d\d", re.I))
    elif beyond and on:
        on, ref = on + timedelta(days=int(beyond.group(1))), f"{beyond.group(1)} days after closing"
        row.read.append(re.compile(r"\bvalid(?:ity)?\s+(?:for|up\s*to|till)?\s*(?:at\s*least\s+|a\s+(?:minimum\s+)?period\s+of\s+)?\d{2,3}\s*days\s+(?:from|after|beyond)\s+(?:the\s+)?(?:last\s+|closing\s+|due\s+)?date"
                                   r"(?:\s+of\s+(?:bid\s+|tender\s+)?(?:submission|opening|closing|receipt))?", re.I))
    # "valid throughout the contract": the leftover check asks about it when the certificate itself does not run long enough to notice here.
    long_term = bool(m and re.search(r"bid\s+validity|contract|completion|currency|entire|throughout|execution|duration", m.group(0), re.I))
    worst, haves, whys, fixes, evidence, dq = "COMPLIANT", [], [], [], [], None
    for g in groups:
        label = " or ".join(dict.fromkeys(c.label for c in g))
        got = creds.match(g, ctx.company.held, on)
        if barred and got.result in ("absent", "unsure", "held") and (out := _shut_out(g, barred, ctx.company.held)):
            got = creds.Match("barred", *out)
        own = got.held.cred.klass if got.held else ""
        if got.result == "held" and not any(c.klass for c in g) and _FIT_CLASS_RE.search(text) and own.lower() not in _TOP_CLASSES:
            got = creds.Match("unsure", got.held, f"the clause wants the class that fits this tender, and yours is {f'Class {own}' if own else 'not shown'}")
        elif got.result == "lower_class" and _OR_CLASS_RE.search(text):
            got = creds.Match("unsure", got.held, f"{got.why}, but the clause also takes another class")
        if got.result == "held" and long_term and got.held.valid_until and on and got.held.valid_until < on + timedelta(days=365):
            got = creds.Match("unsure", got.held, f"“{got.held.name}” is valid till {got.held.valid_until:%d %b %Y} and the clause wants it valid for a longer period")
        if got.result == "held":
            till = f", valid till {got.held.valid_until:%d %b %Y}" if got.held.valid_until else ""
            haves.append(got.held.name)
            evidence.append({"kind": "certificate" if till else "registration", "label": f"{got.held.name}{till}"[:200]})
            st = "COMPLIANT"
        elif got.result == "absent":
            if all(c.kind in ("udyam", "startup", "nsic") for c in g) and _IF_APPLICABLE_RE.search(text):
                st = "NOT_APPLICABLE"
                whys.append(f"{label} is needed only to claim a benefit.")
            elif any(c.kind in _DOC_KINDS.get(d, ()) for d in ctx.company.doc_types for c in g):
                st = "NEEDS_REVIEW"
                whys.append(f"You uploaded a paper of this type, but {label} could not be read from it.")
                fixes.append("Open Company › Documents and add the details of this paper.")
            elif _IF_APPLICABLE_RE.search(text):
                st = "NEEDS_REVIEW"
                row.confirmable = True
                whys.append(f"{label} is asked only where it applies.")
                fixes.append("Check if it applies to you. If it does, add it to your papers.")
            else:
                st = "MISSING"
                whys.append(f"{label} is not in your papers.")
                fixes.append(f"Add {label} in Company › Documents.")
        elif got.result == "unsure":
            st = "NEEDS_REVIEW"
            row.confirmable = True
            haves.append(got.held.name)
            whys.append(f"{label}: {got.why}.")
            fixes.append("Add the missing detail in Company › Documents, or read the clause and confirm.")
        else:
            st = "NON_COMPLIANT"
            haves.append(got.held.name)
            whys.append(f"{label}: {got.why}.")
            dq = f"{label}: {got.why}"
            fixes.append("Get the paper the clause names. The one you have is not accepted here." if got.result == "barred" else
                         f"Renew it so that it is valid on {ref}." if got.result == "expired" else
                         "Check if a higher class or level is possible before the closing date.")
        if _SEVERITY[st] > _SEVERITY[worst]:
            worst = st
    if evidence and not whys:
        whys.append(f"You have {', '.join(haves)}." + (f" Valid on {ref} ({on:%d %b %Y})." if on and any(e["kind"] == "certificate" for e in evidence) else ""))
    if worst == "COMPLIANT":
        row.read += barred
        # The board of the very State whose licence matched: "as per the norms of Telangana State Electricity Board".
        row.read += [re.compile(rf"\b(?:(?:as\s+)?per\s+(?:the\s+)?norms\s+of|issued\s+by)\s+(?:the\s+)?{c.state}(?:\s+(?:state|electricity|electrical|board|inspectorate|inspector|licensing|department|government|govt))+\b", re.I)
                     for g in groups for c in g if c.kind == "electrical" and c.state]
        row.read += [m.group(0) for m in _FOR_STATE_RE.finditer(text) if all(m.group(1).lower() in h.lower() for h in haves)]
    mine = re.sub(r"\bin\s+the\s+name\s+of\s+(?:the\s+)?(?:bidder|tenderer|contractor|firm|agency|company|applicant)\b", " ", whole, flags=re.I)
    rest = [label for rx, label in _LEFTOVER if rx.search(mine)]
    if worst == "COMPLIANT" and rest:
        worst, row.confirmable = "NEEDS_REVIEW", True
        whys.append(f"The clause also mentions {' and '.join(rest[:2])}, which we did not check.")
        fixes.append("Read the clause. If the rest of it is also true for you, confirm it.")
    return replace(row, status=worst, have=", ".join(dict.fromkeys(haves))[:240] or None, rationale=" ".join(whys),
                   how_to_fix=" ".join(dict.fromkeys(fixes)) or None, evidence=evidence if worst == "COMPLIANT" else [],
                   disqualifier=dq, confirmable=row.confirmable and worst == "NEEDS_REVIEW")


# ── EMD, fee, relief ─────────────────────────────────────────────────

def emd_position(ctx: Context, about: str = "emd") -> dict:
    """{"outcome", "clause", "why"}: whether this company is spared the EMD (or the tender fee) in this tender."""
    c = ctx.company
    nit = ctx.emd_relief(about)
    out = rules.mse_emd_outcome(ctx.tender.kind, c.msme_category, nit, c.msme_activity)
    clause = nit.snippet if nit else None
    if out == "unknown" and nit is not None and nit.value == "unclear" and c.msme_category in ("micro", "small"):
        return {"outcome": "unknown", "clause": clause, "why": f"The tender's line on relief for micro and small enterprises is partial or has its own conditions: “{clause[:200]}”"}
    if out == "exempt" and not c.udyam:
        return {"outcome": "unknown", "clause": clause, "why": "Your Udyam number is not in your papers."}
    if out == "exempt" and ctx.tender.kind in ("goods", "services") and c.msme_activity is None:
        return {"outcome": "unknown", "clause": clause,
                "why": "Traders do not get this exemption, and the main activity on your Udyam certificate is not in your papers."}
    if out == "unknown" and c.msme_category in ("micro", "small"):
        return {"outcome": "unknown", "clause": clause, "why": f"This exemption is for {'makers of the goods' if ctx.tender.kind == 'goods' else 'providers of the service'}. Your Udyam activity is {c.msme_activity}."}
    why = {
        "exempt": "The tender exempts micro and small enterprises." if nit else
                  "Micro and small enterprises are exempt in goods and services tenders (Public Procurement Policy for MSEs).",
        "not_stated": "This is a works tender and we found no line that exempts micro and small enterprises. The government's MSE "
                      "purchase policy covers goods and services, not works.",
        "unknown": "Your Udyam certificate must show micro or small. The category is not in your papers.",
        "not_exempt": "The tender says MSEs are not exempt." if nit and nit.value == "no" and c.msme_category else
                      "Traders do not get the MSE exemption." if c.msme_activity == "trading" else
                      "Udyog Aadhaar numbers stopped being valid on 30 June 2022. Register on Udyam to claim MSE benefits." if c.udyam_old else
                      "Your company is not a micro or small enterprise in your papers.",
    }[out]
    return {"outcome": out, "clause": clause, "why": why}


def _emd(req: Any, text: str, ctx: Context, primary: bool, kind: str = "emd") -> Evaluation:
    amt = float((req_money(req) if primary else None) or (ctx.tender.emd_inr if kind == "emd" else ctx.tender.summary.get("tender_fee_inr")) or 0)
    name = KIND_LABEL[kind]
    row = Evaluation("COMPLIANT", kind, need=f"{fmt_inr(amt)} with the bid" if amt else f"{name} as stated in the tender")
    pos = emd_position(ctx, kind)
    if pos["outcome"] == "not_exempt":       # who else is spared does not matter to a company that pays
        row.read = [s for s in sentences(text) if re.search(rules._RELIEF, s, re.I) and (rules._MSE_RE.search(s) or re.search(r"\bstart\s*-?\s*ups?\b", s, re.I))]
    pay = f"Keep {fmt_inr(amt) if amt else f'the {name}'} ready before the closing date."
    if pos["outcome"] == "exempt":
        return replace(row, status="EXEMPTION_AVAILABLE", have="Exempt as a micro or small enterprise", rationale=pos["why"],
                       how_to_fix="Attach your Udyam certificate to claim it.", evidence=_ev("registration", f"Udyam {ctx.company.udyam}"))
    startup = ctx.emd_relief(kind, _STARTUP_WORD_RE) if ctx.company.is_startup else None
    if startup is not None and startup.value == "yes":
        return replace(row, status="EXEMPTION_AVAILABLE", have="Exempt as a recognised startup", how_to_fix="Attach your DPIIT certificate to claim it.",
                       rationale="The tender exempts startups recognised by DPIIT.", evidence=_ev("registration", "DPIIT startup recognition"))
    if pos["outcome"] == "not_stated":
        return replace(row, status="NEEDS_REVIEW", have="Plan to pay it", rationale=pos["why"], confirmable=True, clause_unclear=True,
                       how_to_fix=f"{pay} You can ask in the pre-bid meeting whether MSEs are exempt.")
    if pos["outcome"] == "unknown":
        known = ctx.company.udyam and ctx.company.msme_category in ("micro", "small")
        return replace(row, status="NEEDS_REVIEW", have="May be exempt", rationale=pos["why"], confirmable=True, how_to_fix=(
            f"Read the clause to see what it gives you. If you are not sure, pay in full. {pay}" if known and pos["clause"] else
            "Add your Udyam number, category and main activity in Company › Details, or plan to pay."))
    return replace(row, have="To be paid", rationale=f"{pos['why'] if ctx.company.msme_category or ctx.company.udyam_old else ''} You will pay this with the bid. It does not "
                   "decide eligibility.".strip(), how_to_fix=pay)


_RELAX_RE = re.compile(r"\brelax\w*|\bexempt\w*", re.I)
_PRIOR_RE = re.compile(r"\bprior\s+(?:turnover|experience)|\bexperience\b|\bturnover\b", re.I)


_STARTUP_WORD_RE = re.compile(r"\bstart\s*-?\s*ups?\b", re.I)


def experience_relief(ctx: Context) -> str | None:
    """The tender's own line relaxing turnover / experience for MSEs or startups, when this company is one."""
    c = ctx.company
    for s in ctx.scan("relaxed", _relaxed_for_some):
        who = (c.is_mse and c.msme_activity != "trading" and rules._MSE_RE.search(s)) or (c.is_startup and _STARTUP_WORD_RE.search(s))
        if who and not ((r := relief_sentences.settle(s, c)) and r.effect in ("none", "share")):
            return s[:300]
    return None


def _relaxed_for_some(text: str) -> list[str]:
    return [s for s in sentences(text) if _RELAX_RE.search(s) and _PRIOR_RE.search(s) and not relief_fields.is_field(s) and not rules._denies(s) and not re.search(r"[:|\-–]\s*no\b", s, re.I)]


# "Reserved", "only women entrepreneurs", "others are not eligible": such a line decides who may bid at all.
_SHUTS_OUT_RE = re.compile(r"(?<!\bbe )\breserved\s+(?:only\s+|exclusively\s+)?for\b|\brestricted\s+to\b|\bset\s+aside\b|\bearmarked\b|\bexclusiv\w*|\bmeant\s+(?:only\s+)?for\b|\blimited\s+to\b|\bopen\s+(?:only\s+)?to\b|"
                           r"\bonly\b[^.;]{0,120}\b(?:participat\w*|eligible|bid|quote|apply|allowed|permitted|considered)\b|\b(?:others?|other\s+\w+)\b[^.;]{0,60}\bnot\b", re.I)
_PORTION_RE = re.compile(r"\d\s*%|\bper\s*cent|\bportion\b|\bpart\s+of\b|\bquantity\b", re.I)


# "The bid security exemption is limited to MSEs", "Only MSEs are eligible to claim exemption": a benefit is kept for some bidders, not the tender.
_BENEFIT = r"(?:exempt\w*|preferen\w*|relax\w*|benefits?|waive\w*|concession\w*|rebates?|price\s+match\w*|matching)"
_BENEFIT_KEPT_RE = re.compile(rf"\b{_BENEFIT}\b[^.;]{{0,80}}?\b(?:reserved|restricted|limited|open|set\s+aside|earmarked|meant|available|applicable|only)\b|"
                              rf"\b(?:eligible|allowed|permitted|entitled)\s+(?:to\s+(?:claim|get|avail|seek|have)|for)\s+[^.;]{{0,60}}?\b{_BENEFIT}\b", re.I)
_OPEN_TO_ALL_RE = re.compile(r"\bopen\s+to\s+(?:all|every|any)\b(?!\s+(?:registered\s+|eligible\s+)?(?:mse|msme|micro|small))", re.I)
# Words that leave a doubt whether anybody is kept out.
_DOUBT_RE = re.compile(rf"\b{_BENEFIT}\b|\b(?:all|others?|including|includes|large|alike|as\s+well|also|both|if|unless|except|not|emd|security|fees?|start\s*-?\s*ups?)\b", re.I)
_WITH_MEDIUM_RE = re.compile(r"\bmsmes?\b|\bmedium\b", re.I)


def _keeps_nobody_out(s: str) -> bool:
    return bool(_OPEN_TO_ALL_RE.search(s) or _BENEFIT_KEPT_RE.search(s)) and not re.search(r"\bonly\b[^.;]{0,80}\b(?:participate|bid|quote|apply)\b|\b(?:tender|bid|procurement|participation|work|contract|nit)\s+(?:is|are|shall\s+be|will\s+be)\s+(?:reserved|restricted|limited|set\s+aside|earmarked|meant)\b", s, re.I)


def reserved_for_mse(text: str) -> str | None:
    """The line that keeps this tender for micro and small enterprises. A reserved share of the quantity is not that."""
    for s in sentences(text):
        if (m := _RESERVED_RE.search(s)) and not _PORTION_RE.search(s) and not re.search(r"\bnot\b", m.group(0), re.I) and not _keeps_nobody_out(s):
            return m.group(0)
    return None


def _relief(req: Any, text: str, ctx: Context, primary: bool) -> Evaluation:
    c = ctx.company
    row = Evaluation("NOT_APPLICABLE", "mse_relief", need="Optional benefit")
    if m := reserved_for_mse(text):
        row = replace(row, need="A micro or small enterprise", read=[re.compile(rf"{re.escape(m)}(?:\s+only)?", re.I)])
        if c.msme_category in ("micro", "small") and c.udyam and c.msme_activity not in ("trading",):
            return replace(row, status="COMPLIANT", have=f"{c.msme_category.title()} enterprise, Udyam {c.udyam}", evidence=_ev("registration", f"Udyam {c.udyam}"),
                           rationale="This tender is open only to micro and small enterprises, and your Udyam registration shows you are one.")
        line = next(s for s in sentences(text) if m in s)
        # MSME takes in medium enterprises, and a line that also speaks of others or of a benefit may keep nobody out.
        unsure = bool(_WITH_MEDIUM_RE.search(line) or _DOUBT_RE.search(line))
        if unsure and (c.msme_category == "medium" or c.msme_activity == "trading"):
            return replace(row, status="NEEDS_REVIEW", confirmable=True, clause_unclear=True, have=f"{c.msme_category.title()} enterprise in your Udyam registration" if c.msme_category else None,
                           rationale=f"This may limit who can bid: “{line[:200]}”. Your Udyam registration shows a {'medium enterprise' if c.msme_category == 'medium' else 'trader'}.", how_to_fix="Read the clause to see if your company may take part, or ask the department.")
        if c.msme_category == "medium" or c.msme_activity == "trading" and c.msme_category:
            what = "medium enterprise" if c.msme_category == "medium" else "trader"
            return replace(row, status="NON_COMPLIANT", have=f"A {what} in your Udyam registration", disqualifier=f"Open only to micro and small enterprises; you are a {what}",
                           rationale=f"This tender is open only to micro and small enterprises, and your Udyam registration shows a {what}.", how_to_fix="You cannot bid here unless your Udyam registration changes.")
        return replace(row, status="NEEDS_REVIEW" if c.msme_category or c.udyam else "MISSING", confirmable=bool(c.msme_category or c.udyam),
                       rationale="This tender is open only to micro and small enterprises. Your papers do not show clearly that you are one.",
                       how_to_fix="Add your Udyam number, category and main activity in Company › Details. If you are not a micro or small enterprise, you cannot bid.")
    limits = [s for s in sentences(text) if _SHUTS_OUT_RE.search(s) and not _keeps_nobody_out(s)]
    if limits:
        return replace(row, status="NEEDS_REVIEW", need="See clause", confirmable=True, rationale=f"This may limit who can bid: “{limits[0][:200]}”",
                       how_to_fix="Read the clause to see if your company may take part.")
    if not (c.is_mse or c.is_startup):
        return replace(row, rationale="This benefit is for micro and small enterprises or startups. It is not a condition to bid.")
    if any(rules._denies(s) for s in sentences(text)):
        return replace(row, rationale="The tender says this benefit does not apply.")
    if c.msme_activity == "trading" and not c.is_startup:
        return replace(row, rationale="Traders do not get this benefit. It is not a condition to bid.")
    return replace(row, status="PREFERENCE_AVAILABLE", have="You may claim this", rationale="The tender gives this benefit to companies like yours. "
                   "It is not a condition to bid.", how_to_fix="Attach your Udyam or DPIIT certificate to claim it.",
                   evidence=_ev("registration", f"Udyam {c.udyam}" if c.udyam else "MSE or startup status in Company › Details"))
