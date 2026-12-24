"""
The bid pack of one tender: what goes in, in which cover, what state each paper is in.

`build_sources` reads the tender once (when the user makes the pack) and stores what it found. `assemble` puts the
user's answers, uploads and choices on top of that every time the pack is shown or downloaded, so filling a blank
costs nothing and never needs the AI again.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import structlog

from app.services.bidpack import annexures as ax
from app.services.bidpack import asking, exemption, forms_local, leftovers, lists
from app.services.bidpack import rules as tr
from app.services.bidpack.blocks import blocks_text, fields_in
from app.services.bidpack.boq_pricing import compute, price_values
from app.services.bidpack.covers import cover_for, find_covers
from app.services.bidpack.fields import FIELDS, Profile, build_profile, real, tender_values
from app.services.bidpack.fill import Filler
from app.services.bidpack.forms import PAPERS, SPEC, SPECS, FormContext
from app.services.bidpack.money import dec, group
from app.services.bidpack.render_docx import Paper
from app.services.bidpack.validity import amended
from app.services.bidpack.works import last_years
from app.services.languages import name_of

logger = structlog.get_logger(__name__)

READY, NEEDS_YOU, NEEDS_OTHER, AFTER_AWARD, LEFT_OUT = "ready", "needs_you", "needs_other", "after_award", "left_out"
CHECK_NEED = "check_need"  # the tender may not ask for it: the user says so, or uploads it, before it counts
NOT_IN_FILE = (AFTER_AWARD, LEFT_OUT, CHECK_NEED)
SKIP_CATEGORIES = {"boq", "prebid", "company"}
ANSWERS_FACT = "bid_pack_answers"
# The code that reads the tender for a bid file. When it changes, older bid files ask for a (free) update by themselves.
_READING = ("annexures.py", "asking.py", "covers.py", "emd_payment.py", "exemption.py", "forms.py", "leftovers.py", "lists.py", "pack.py", "rules.py", "validity.py", "works.py")
READER = hashlib.sha256(b"".join((Path(__file__).parent / name).read_bytes() for name in _READING)).hexdigest()[:12]
_MONEY_KEY = re.compile(r"^(?:turnover\.fy\d{4}|works\.\w+\.(?:value|share_value)|net_worth|solvency|commitments|capacity\.(?:a|total)|emd_amount)$")
_REUSED = re.compile(r"^(?:turnover\.|works\.|equipment\.|net_worth$|solvency$|commitments$)")


class BadAnswer(ValueError):
    """An answer we cannot store; the message is for the user."""


# Papers in which the firm itself declares something we cannot know.
_DECLARES = {
    "non_blacklisting": "Sign this only if it is true for your firm. If you were ever debarred, state it and take advice.",
    "no_deviation": "Sign this only after you have read the conditions and every corrigendum on the portal.",
    "no_relative": "Sign this only if it is true. If a near relative works there, name the person in your own words instead.",
    "works_in_hand": "Check that every running work is listed and the values are today's.",
}
# Papers only some bidders give.
_ONLY_FOR = {
    "bg": "Only if you give the EMD as a bank guarantee.",
    "jv": "Only if you bid as a joint venture.",
    "query": "This is for questions before the bid. It is not part of the bid itself.",
    "relief": "Only if you claim the exemption from the EMD.",
    "some": "The tender asks this of some bidders only. Read the line, then say if you need it.",
}
WHO = {"ca": "your CA", "notary": "a notary", "bank": "your bank", "client": "your client", "oem": "the manufacturer"}


@dataclass
class Inputs:
    """Everything the pack is made from, already loaded for one tenant and one tender."""
    tender: Any
    company_name: str
    facts: list[Any] = field(default_factory=list)
    requirements: list[Any] = field(default_factory=list)
    changes: list[Any] = field(default_factory=list)       # corrigendum changes
    verdict: str | None = None                             # our eligibility verdict, when that check is paid
    documents: list[Any] = field(default_factory=list)     # tender documents (rows)
    company_docs: list[Any] = field(default_factory=list)
    instruments: list[Any] = field(default_factory=list)
    boq: list[Any] = field(default_factory=list)
    files: list[Any] = field(default_factory=list)         # the user's uploads into this pack


@dataclass
class Item:
    id: str
    kind: str                       # "form" (the tender's own) | "standard" | "paper" | "fee" | "price" | "extra"
    title: str
    cover: int
    state: str = READY
    note: str = ""
    who: str | None = None          # who must act when the state is needs_other
    needs: list[str] = field(default_factory=list)
    source: dict | None = None      # {"doc_id", "page", "page_end", "quote"}
    blocks: list[dict] = field(default_factory=list)
    fields: list[dict] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)         # what a form of the tender's own is about
    attachments: list[dict] = field(default_factory=list)   # company documents enclosed here
    files: list[dict] = field(default_factory=list)         # final files the user uploaded for it
    check_original: bool = False
    on_letterhead: bool = False
    signed_off: bool = False
    raw_text: str = ""              # the form as the tender prints it, before filling
    ai: bool = False

    @property
    def blanks(self) -> list[dict]:
        return [f for f in self.fields if f["blank"]]

    def to_api(self) -> dict:
        return {k: getattr(self, k) for k in ("id", "kind", "title", "cover", "state", "note", "who", "needs", "source", "fields", "attachments",
                                              "files", "check_original", "signed_off", "ai")} | {"has_document": bool(self.blocks), "blank_count": len(self.blanks)}


# ── What changed since the pack was made ─────────────────────────────

def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:16]


def content_digest(it: Item) -> str:
    return _digest(blocks_text(it.blocks))


def basis(i: Inputs) -> dict[str, str]:
    s = i.tender.summary_jsonb or {}
    return {
        "company": _digest([i.company_name, sorted([f.fact_key, f.raw_value, str(f.numeric_value), f.json_payload, getattr(f, "verification_status", None)] for f in i.facts
                                                   if f.fact_key not in (ANSWERS_FACT, "company_letterhead_config")).__repr__()]),
        "tender": _digest([i.tender.title, i.tender.reference_no, i.tender.authority, str(i.tender.emd_inr), str(i.tender.closing_at), s.get("bid_validity_days")]),
        "documents": _digest(sorted(f"{d.id}{d.file_sha256}" for d in i.documents if d.doc_category not in SKIP_CATEGORIES)),
        "corrigenda": _digest(sorted(f"{c.id}{c.status}{c.new_value_jsonb}" for c in i.changes)),
        "reader": READER,
    }


_CHANGED = {"company": "Your company details changed", "tender": "The tender details changed", "documents": "A tender file was added or removed",
            "corrigenda": "A corrigendum changed the tender", "reader": "We now read tenders more carefully"}


def stale_reasons(stored: dict | None, now: dict) -> list[str]:
    return [_CHANGED[k] for k in _CHANGED if (stored or {}).get(k) != now[k]]


# ── Reading the tender ───────────────────────────────────────────────

def _supported(corpus: tr.Corpus, name: str) -> tr.Sentence | None:
    """A sentence of the tender that carries the words of a document name the AI listed. None = not in the tender."""
    words = {w for w in re.findall(r"[a-z]{4,}", name.lower())} - {"copy", "certificate", "document", "documents", "valid", "proof", "with", "from", "details", "letter"}
    if not words:
        return None
    for s in corpus.items:
        text = s.text.lower()
        if sum(w[:7] in text for w in words) >= max(1, round(len(words) * 0.75)):
            return s
    return None


# "Work orders and completion certificates to show experience": the papers themselves, no statement to write.
_PROOF_ONLY = re.compile(r"^(?!.*(?:\blists?\b|statement|\bdetails?\b|particulars|pro-?forma|\bforms?\b|\bformat\b|annexure|schedule|सूची|विवरण|प्रपत्र|प्रारूप))"
                         r".*(?:cop(?:y|ies)\s+of\s+[^.;]{0,40}(?:work\s+orders?|completion|experience)|completion\s+certificates?|experience\s+certificates?|work\s+orders?\s+(?:and|with)|कार्य\s*आदेश|पूर्णता\s*-?\s*प्रमाण)", re.I | re.S)


# "The tender document need not be signed and uploaded", "no need to submit separate signed copy of tender document"
_NO_SIGNED_TENDER = re.compile(r"(?:tender|bid)\s+documents?\s+(?:need\s+not|(?:is|are)\s+not\s+(?:required\s+)?to)\s+be\s+(?:signed|uploaded)|no\s+need\s+(?:to|of)\s+(?:submit|upload|enclos|attach)\w*\s+(?:\w+\s+){0,3}signed\s+(?:copy|copies)\s+of\s+(?:the\s+)?(?:tender|bid)", re.I)


_ELECTRICAL = re.compile(r"electrical[^.;]{0,30}licen[cs]e", re.I)


def _named(title: str, topics: list[str]) -> str:
    """"Form-I" says nothing in an index: "Form-I: Statement of similar works"."""
    if not re.fullmatch(r"\W*(?:form|annexure|appendix|pro\s?-?forma|profoma|schedule|exhibit)\s*[-–:]?\s*(?:no\.?\s*)?[\w\s'\"“”‘’()./–-]{0,8}", title, re.I):
        return title
    about = [t for k in topics if (t := (SPEC[k].title if k in SPEC else next((p.title for p in PAPERS if p.id == k), None)))]
    return f"{title.strip(' -–:')}: {about[0]}" if about else title


def _licence_title(papers: list[dict], corpus: tr.Corpus) -> None:
    """The name the tender uses, where ours covers several papers."""
    named = next((x for x in corpus.listed if lists.for_the_bid(x.lead) and _ELECTRICAL.search(x.text)), None)
    for p in papers:
        if p["id"] == "doc-licence" and named:
            p["source"] = {"doc_id": named.doc_id, "page": named.page, "quote": named.text[:400], "unsure": False}
        if p["id"] == "doc-licence" and _ELECTRICAL.search((p["source"] or {}).get("quote") or ""):
            p["title"] = "Electrical contractor licence"


def _from_lists(corpus: tr.Corpus, forms: list[dict], asked: dict, papers: list[dict], prescribed: set[str], assumed: bool) -> dict[str, str]:
    """
    Adds every paper the tender's own lists name and we did not have yet, in the tender's words when we do not know it.
    Gives {item id: cover number}, from the packet each list belongs to.
    """
    known = {**{x.id: re.compile(x.asks, re.I) for x in SPECS if x.asks}, **{f"doc-{x.id}": re.compile(x.asks, re.I) for x in PAPERS}}
    paper_of_id = {f"doc-{x.id}": x for x in PAPERS}
    places: dict[str, str] = {}

    def topics_in(text: str) -> list[str]:
        return [k for k, rx in known.items() if rx.search(text)]

    listed = lists.read(corpus, lambda text: bool(topics_in(text)))
    claimed: dict[tuple[str, str], str] = {}      # (list, topic) -> the item that stands for it there
    own: list[dict] = [x for x in papers if x["spec"] is None]
    for x in listed:
        ids = []
        here = lists.labels(x.said)
        for f in forms:
            if here & lists.labels(f["title"]) or lists.alike(x.title, f["title"]):
                ids.append(f["id"])
        for k in topics_in(x.said):
            topic = k.removeprefix("doc-")
            if k == "similar_works" and k not in asked and _PROOF_ONLY.search(x.said):
                continue
            holders = [f for f in forms if topic in f["topics"] and f["kind"] != "after_award"]
            # A form with no title is only guessed to be about this; a list that names another number says it is not.
            guessed = topic in prescribed and here and not any(here & lists.labels(f["title"]) or f["titled"] for f in holders)
            if topic in prescribed and not guessed:
                ids += [f["id"] for f in forms if topic in f["topics"] and f["kind"] != "after_award"]
                continue
            there = asked if k in SPEC else {p["id"]: p for p in papers}
            source = (asked.get(k) if k in SPEC else (there.get(k) or {}).get("source")) or {}
            if x.asks and (k not in there or source.get("unsure")):
                cite = {**x.cite, "unsure": False}
                if k in SPEC:
                    asked[k] = {**cite, "stamp_paper": "stamp_paper" in ax.needs(x.said), "notary": "notary" in ax.needs(x.said)}
                elif k in there:
                    there[k]["source"] = cite
                else:
                    papers.append({"id": k, "spec": topic, "title": paper_of_id[k].title, "kind": paper_of_id[k].kind, "source": cite})
                there = {**there, k: True}
            if k in there:
                ids.append(k)
        mine = [k for k in ids if k in SPEC or claimed.setdefault((x.lead, k), x.title) == x.title]
        on_form = any(f["source"]["doc_id"] == x.cite["doc_id"] and f["source"]["page"] <= x.cite["page"] <= (f["source"]["page_end"] or 0) for f in forms)
        if x.own_line and not (on_form and not re.search(r"check\s*-?\s*list|documents|whether\s+(?:attached|enclosed|submitted|uploaded)", x.lead, re.I)) and (not ids or not mine and "doc-epf" not in ids):
            # Not known, or the list already has another line for the only paper it could be.
            twin = next((p for p in own if lists.alike(p["title"], x.title)), None)
            if twin is None and not any(lists.alike(claimed.get((x.lead, k), ""), x.title) for k in ids):
                pid = "list-" + (re.sub(r"[^a-z0-9]+", "-", x.title.lower()).strip("-")[:40] or _digest(x.title))
                if all(p["id"] != pid for p in papers):
                    twin = {"id": pid, "spec": None, "title": x.title, "kind": "financial" if x.financial or lists.shows_price(x.title) else "technical", "source": {**x.cite, "unsure": not x.sure} | ({"only": "some"} if lists.DEPENDS.search(x.title) else {})}
                    papers.append(twin)
                    own.append(twin)
            ids = ids or ([twin["id"]] if twin else [])
            mine = [twin["id"]] if twin else mine
        if x.cover and not assumed:
            for k in mine:
                places.setdefault(k, x.cover)
    if not assumed:
        # "The solvency certificate shall be uploaded in Packet A": said in a sentence of its own.
        for k, source in [*asked.items(), *((p["id"], p["source"]) for p in papers)]:
            found = re.findall(r"\b(?:in|into|under|with)\s+(?:the\s+)?((?:cover|envelope|packet)\s*[-–:]?\s*(?:no\.?\s*)?[\"'“”‘’(]?\s*(?:\d|I{1,3}|IV|[A-D])\b)", (source or {}).get("quote") or "", re.I)
            if len(set(found)) == 1:
                places.setdefault(k, lists.stated_cover(found[0]) or "")
        if m := next((x for x in corpus.listed if x.lead and re.match(r"\W*(?:(?:scan(?:ned)?\s+)?copy\s+of\s+)?(?:EMD|earnest\s+money)\b", x.text, re.I) and lists.stated_cover(x.lead)), None):
            places.setdefault("emd", lists.stated_cover(m.lead) or "")
    return places


_CA_TURNOVER = r"(?:chartered\s+accountant|\b(?-i:CA)\b)[^;]{0,220}turn\s*-?over|turn\s*-?over[^;]{0,220}(?:chartered\s+accountant|\b(?-i:CA)\b)"
_RELIEF_LINE = re.compile(r"exempt|waive|relax|छूट", re.I)
_SMALL_FIRM = re.compile(r"\bMS(?:E|ME)s?\b|micro\b|\bNSIC\b|udyam|\bSSI\b", re.I)
_DEPOSIT = re.compile(r"\bE\.?M\.?D\b|earnest|bid\s+security|tender\s+(?:\w+\s+)?(?:fee|cost)|cost\s+of\s+(?:the\s+)?(?:tender|bid)", re.I)


def _relief_proof(corpus: tr.Corpus, papers: list[dict], prescribed: set[str]) -> None:
    """The MSE certificate that comes with a claim not to pay the EMD: shown, but only for the firm that claims."""
    line = next((s for s in corpus.items if _RELIEF_LINE.search(s.text) and _SMALL_FIRM.search(s.text) and (_DEPOSIT.search(s.context))
                 and not re.search(r"\b(?:no|not)\b[^.;]{0,40}exempt|exempt\w*[^.;]{0,40}\bnot\b", s.text, re.I)), None)
    own = next((p for p in papers if p["id"] == "doc-udyam"), None)
    if own is None and line and "mse_claim" not in prescribed:
        papers.append({"id": "doc-udyam", "spec": "udyam", "title": "Udyam (MSME) or NSIC certificate", "kind": "fee", "source": {**line.cite(), "unsure": True, "only": "relief"}})
    elif own and _RELIEF_LINE.search(own["source"]["quote"]):
        own["source"] |= {"unsure": True, "only": "relief"}


def _to_complete_by_hand(corpus: tr.Corpus, hand: list[dict], asked: dict, papers: list[dict], places: dict[str, str]) -> list[dict]:
    """
    The forms we could not copy. One for a paper we make ourselves is named there, so that the figures go into the tender's
    own form; the rest are papers of their own. A must only when a clause or a list outside the form points at it.
    """
    out = []
    by_spec = {**{x.id: re.compile(x.asks, re.I) for x in SPECS if x.asks}, **{f"doc-{x.id}": re.compile(x.asks, re.I) for x in PAPERS}}
    for f in hand:
        about = set(f["topics"] if f["titled"] else ()) | {k for k, rx in by_spec.items() if rx.search(f["title"])}
        mine = [asked[k] for k in about if asked.get(k)] + [p for p in papers if p["id"] in about or p["id"] == "doc-key_personnel" and re.search(r"personnel|\bstaff\b|bio-?\s?data", f["title"], re.I)]
        mine = [x for x in mine if "own_form" not in x]     # a second form is a paper of its own
        if mine:
            for x in mine:
                x["own_form"] = {"title": f["title"], "label": f["label"], "page": f["source"]["page"]}
            continue
        num = re.search(r"\bT\s*-?\s*\d\b", f["label"])
        name = re.compile((re.escape(num.group()) if num else r"\W*".join(re.findall(r"[A-Za-z]+|\d+", f["label"]))) + r"(?![A-Za-z0-9])", re.I) if f["label"] else None
        here = range(f["source"]["page"], (f["source"]["page_end"] or f["source"]["page"]) + 1)
        said = next((s for s in corpus.items if name and name.search(s.text) and not (s.doc_id == f["source"]["doc_id"] and s.page in here) and not asking.not_now(s.text)
                     and (asking.gives(s.text) or s.lead and lists.for_the_bid(s.lead))), None)
        out.append({**f, "asked_by": said.cite() if said else None, "source": {**f["source"], "unsure": said is None}})
    return out


# Other words for a paper of the pack: read only to tell that a line is already covered.
_ALSO_CALLED = [({k for k in names.split()}, re.compile(rx, re.I)) for names, rx in (
    ("turnover", r"chartered\s+accountant|\b(?-i:CA)\s+certificate"), ("balance_sheets turnover", r"\bprofit\s+loss|\baudit|annual\s+(?:reports?|accounts)|\bIT\s+returns?|income\s*-?\s*tax|financial\s+(?:statement|information|standing|capa)"),
    ("constitution", r"memorandum|articles\s+of|partnership|legal\s+status|incorporat|registrar\s+of\s+compan|bye-?laws"),
    ("similar_works completion work_orders", r"\bexperience|work\s+orders?|completion|similar|performance\s+(?:certificate|report)|works?\s+(?:done|executed|carried)|\bTDS\b"),
    ("licence", r"\bregistration\b|\benlist|electrical\s+licen"), ("epf", r"\bP\.?F\.?\b|state\s+insurance|\bchallan"),
    ("machinery", r"\bequipment|machiner|\bplants?\b|\bT\s*&\s*P\b|\btools\b"), ("key_personnel", r"\bpersonnel|\bstaff\b|\bmanpower|\bemployees\b|\bengineers?\b"),
    ("authorisation", r"authori[sz]|\battorney"), ("non_blacklisting", r"black\s*-?\s*list|debar"), ("no_deviation", r"\bdeviation|\baccept"),
    ("methodology", r"\bprogramme|\bbar\s*chart|\bmethod|\bwork\s+plan"), ("signed_tender", r"\ball\s+pages|\bevery\s+page|\bsigned\s+(?:copy|tender)"), ("compliance_sheet", r"\bcomplian"),
    ("litigation", r"litigat"), ("performance_report", r"\bperformance"), ("works_in_hand bid_capacity", r"works?\s+in\s+(?:hand|progress)|committed"))]


def _leftovers(corpus: tr.Corpus, docs: list[ax.DocPages], forms: list[dict], asked: dict, papers: list[dict]) -> dict:
    """The lines that ask for something we made no paper of, and the pages we could not read well."""
    have = {t for f in forms for t in f["topics"]} | set(asked) | {p["spec"] for p in papers}
    known = [re.compile(x.asks, re.I) for x in (*SPECS, *PAPERS) if x.asks and x.id in have] + [ax.TOPICS[t] for t in have if t in ax.TOPICS]
    known += [rx for names, rx in _ALSO_CALLED if have & names]
    quotes = [*asked.values(), *(p["source"] for p in papers)]
    return leftovers.find(corpus, docs, forms, [x["title"] for x in (*forms, *papers)], known, quotes, [p["source"] for p in papers if p["spec"] is None and p["source"]])


def build_sources(i: Inputs, docs: list[ax.DocPages]) -> dict:
    """Everything the pack needs from the tender, as JSON. No AI."""
    tender, s = i.tender, i.tender.summary_jsonb or {}
    corpus = tr.Corpus(docs)
    corpus.add_meanings(i.requirements)
    found = ax.find_annexures(docs)
    ax.copy_forms(found, docs)
    forms, hand, prescribed = [], [], set()
    for a in found:
        kind, tops = ax.cover_kind(a), ax.topics(a)
        if not a.fillable or not a.blocks:
            if ax.by_hand(a) or a.fillable and kind != "after_award":
                hand.append({"id": a.id, "title": ax.shown_name(a), "label": a.label, "blocks": [], "check_original": False, "kind": kind, "topics": tops, "titled": bool(a.title), "by_hand": True, "third": None, "needs": [],
                             "stated_cover": ax.stated_cover(a.text), "is_corrigendum": a.is_corrigendum, "letterhead": False,
                             "source": {"doc_id": a.doc_id, "page": a.page_start, "page_end": a.page_end, "filename": a.filename}})
            continue
        if kind != "after_award":
            prescribed |= set(tops)
        forms.append({"id": a.id, "title": _named(a.name, tops), "blocks": a.blocks, "check_original": a.check_original, "kind": kind, "topics": tops, "titled": bool(a.title),
                      "third": ax.third_party(a), "needs": ax.needs(a.text), "stated_cover": ax.stated_cover(a.text), "is_corrigendum": a.is_corrigendum,
                      "letterhead": bool(re.search(r"letter\s*-?\s*head", a.text, re.I)), "only": ax.only_for(a),
                      "source": {"doc_id": a.doc_id, "page": a.page_start, "page_end": a.page_end, "filename": a.filename}})

    # A form that only names the turnover does not replace the certificate of the chartered accountant.
    if "turnover" in prescribed and not any("turnover" in f["topics"] and (f["third"] == "ca" or "ca" in f["needs"]) for f in forms) and asking.find(corpus, _CA_TURNOVER):
        prescribed.discard("turnover")

    asked: dict[str, dict | None] = {}
    for spec in SPECS:
        if spec.asks and spec.id not in prescribed and (found_ask := asking.find(corpus, spec.asks, spec.strict, _PROOF_ONLY if spec.id == "similar_works" else None)):
            hit, unsure = found_ask
            needs = ax.needs(next((x.text for x in corpus.items if x.original and x.cite() == hit), hit["quote"]))
            asked[spec.id] = {**hit, "unsure": unsure, "stamp_paper": "stamp_paper" in needs, "notary": "notary" in needs}
    if "cover_letter" not in prescribed:
        asked["cover_letter"] = None

    papers: list[dict] = []
    waived = {"signed_tender"} if corpus.find(_NO_SIGNED_TENDER) else set()
    for p in PAPERS:
        if p.id not in prescribed | waived and (found_ask := asking.find(corpus, p.asks, p.strict)):
            hit, unsure = found_ask
            papers.append({"id": f"doc-{p.id}", "spec": p.id, "title": p.title, "kind": p.kind, "source": {**hit, "unsure": unsure}})
    _relief_proof(corpus, papers, prescribed)
    known = [re.compile(x.asks, re.I) for x in (*PAPERS, *SPECS) if x.asks] + list(ax.TOPICS.values()) + [re.compile(r"\bEMD\b|earnest|tender\s+fee|cost\s+of\s+tender|\bBOQ\b|price\s+bid", re.I)]
    for name in (s.get("key_documents_required") or [])[:25]:
        name = re.sub(r"\s+", " ", str(name)).strip()[:120]
        if name and not any(rx.search(name) for rx in known) and (hit := _supported(corpus, name)):
            pid = "doc-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]
            if all(x["id"] != pid for x in papers):
                papers.append({"id": pid, "spec": None, "title": name[:1].upper() + name[1:], "kind": lists.place_said(hit.text, name)[0], "source": hit.cite()})

    covers = find_covers(docs, tender.evaluation_type)
    if not dec(s.get("tender_fee_inr")) and (fee := next((x for x in corpus.listed if lists.for_the_bid(x.lead) and lists.is_fee(x.text)), None)):
        papers.append({"id": "doc-tender_fee", "spec": None, "title": "Proof of tender fee payment", "kind": "fee", "source": {"doc_id": fee.doc_id, "page": fee.page, "quote": fee.text[:400], "unsure": False}})
    places = _from_lists(corpus, [*forms, *hand], asked, papers, prescribed, assumed=covers["assumed"])
    forms += _to_complete_by_hand(corpus, hand, asked, papers, places)
    _licence_title(papers, corpus)

    rest = _leftovers(corpus, docs, forms, asked, papers)

    mse = exemption.read(tender, i.facts, i.requirements, corpus)
    # The look-back for similar works: the shortest is not safer, so take the longest the tender names.
    spans = [n for x in corpus.items if re.search(r"similar|(?:works?|contracts?)\s+(?:\w+\s+){0,3}(?:completed|executed)|(?:completed|executed)\s+(?:\w+\s+){0,4}works?|कार्य", x.text, re.I)
             and not re.search(r"turn\s*-?over|blacklist|debar|litigation|capacity", x.text, re.I) and (n := last_years(x.text))]
    years = next((n for x in corpus.items if re.search(r"turn\s*-?over|टर्नओवर", x.text, re.I) and (n := last_years(x.text)) and n <= 10), None)
    # How far back the statement on blacklisting must go: the longest period named for it.
    debar = max((n for x in corpus.items if re.search(r"black\s*-?\s*list|debar", x.text, re.I) and (n := last_years(x.text))), default=None)
    validity = _validity(docs, corpus)
    prof = build_profile(i.company_name, i.facts)
    # Papers a corrigendum was read from, by file, and the changes themselves for the narrative sections.
    names = [d.filename for d in i.documents if d.is_corrigendum]
    return {
        "covers": covers, "places": places, "forms": forms, "asked": asked, "papers": papers, "lines": rest["lines"], "unread": rest["unread"],
        "rules": {"emd": tr.emd_rules(corpus), "files": tr.file_rules(corpus), "validity": validity,
                  "capacity": tr.bid_capacity_formula(corpus), "price": tr.price_rules(corpus)},
        "mse": mse, "work_years": max(spans, default=None), "turnover_years": years or 3, "debar_years": debar,
        "corrigenda": names, "profile": prof.to_json(), "tender_values": tender_values(tender),
        "requirements": [{"text": (r.exact_snippet or r.title)[:400], "ref": r.clause_ref or (f"Page {r.page_number}" if r.page_number else "")}
                         for r in i.requirements if (r.category or "") == "technical" and r.is_mandatory and not r.is_superseded
                         and getattr(r, "citation_status", None) in ("verified", "relocated")][:60],
        "basis": basis(i), "readable": bool(corpus.items), "narratives": {},
    }


def _validity(docs: list[ax.DocPages], corpus: tr.Corpus) -> dict | None:
    """The period of bid validity, as the corrigenda leave it."""
    return amended([tr.Corpus([d]).items for d in docs if d.is_corrigendum]) or tr.validity_days(corpus)


def bid_validity_range(tender: Any, sources: dict) -> tuple[int | None, int | None]:
    """(least, most) days the bid must stay open by what the tender says. They differ when it says two things, or says months."""
    s = getattr(tender, "summary_jsonb", None) or {}
    changed = ((s.get("corrigendum_values") or {}).get("bid_validity_days") or {}).get("new")
    if changed and dec(changed):
        return int(dec(changed)), int(dec(changed))
    rule = (sources.get("rules") or {}).get("validity") or {}
    days = [int(d) for x in [None if rule.get("changed") else s.get("bid_validity_days"), rule.get("days"), rule.get("days_max"), *(rule.get("conflict") or [])] if (d := dec(x)) and d > 0]
    return (min(days), max(days)) if days else (None, None)


def price_rules(sources: dict | None) -> dict:
    return ((sources or {}).get("rules") or {}).get("price") or {}


# ── The user's answers ───────────────────────────────────────────────

def clean_answer(key: str, value: Any) -> Any:
    """A storable answer. None or '' removes it. Raises BadAnswer with a plain message."""
    if value is None or value == "" or value == []:
        return None
    if isinstance(value, list):
        rows = [[str(c or "").strip()[:500] for c in r][:20] for r in value[:100] if isinstance(r, list)]
        return [r for r in rows if any(r)] or None
    text = str(value).strip()[:4000]
    if is_money(key):
        d = dec(re.sub(r"(?i)^(?:rs\.?|₹|inr)\s*|/-$", "", text))
        if d is None or d < 0:
            raise BadAnswer("Enter the amount in rupees, digits only. For example 45000000.")
        return str(d) if key != "emd_amount" else group(d)
    return text or None


def is_money(key: str) -> bool:
    return bool(_MONEY_KEY.match(key))


def reusable(answers: dict) -> dict:
    """The answers about the company, kept for the next tender too."""
    return {k: v for k, v in answers.items() if (k in FIELDS and FIELDS[k].scope == "company") or _REUSED.match(k)}


def saved_company_answers(facts: list[Any]) -> dict:
    return next((dict(f.json_payload or {}) for f in facts if f.fact_key == ANSWERS_FACT), {})


def keep_matching_answers(answers: dict, labels: dict, items: list[Item]) -> dict:
    """After the tender changed, an answer to a numbered blank stays only if the same blank is still there."""
    now = {f["key"]: f["label"] for it in items for f in it.fields}
    own = tuple(f"{it.id}." for it in items)
    return {k: v for k, v in answers.items() if not re.search(r"\.[bt]\d+$", k) or (k.startswith(own) and now.get(k) is not None and labels.get(k, now[k]) == now[k])}


# ── Putting it together ──────────────────────────────────────────────

def _file_api(f: Any) -> dict:
    return {"id": str(f.id), "filename": f.filename, "size": f.size_bytes, "pages": f.page_count, "created_at": f.created_at.isoformat() if f.created_at else None}


def emd_instrument(i: Inputs) -> Any | None:
    """The live EMD recorded for this tender, newest first."""
    rows = [x for x in i.instruments if x.kind in ("emd", "bsd") or (x.kind == "bg" and x.mode == "bg")]
    rows = [x for x in rows if x.status == "active"]
    return max(rows, key=lambda x: (x.kind == "emd", x.created_at), default=None)


def emd_rows(i: Inputs) -> list[Any]:
    """The live EMD, as one instrument or as the parts that make it up. A single one that covers the whole amount stands alone."""
    inst, need = emd_instrument(i), dec(i.tender.emd_inr)
    if inst is None or inst.mode == "exempt" or not need or (dec(inst.amount_inr) or 0) >= need:
        return [inst] if inst else []
    more = sorted((x for x in i.instruments if x is not inst and x.kind == "emd" and x.status == "active" and x.mode != "exempt"), key=lambda x: x.created_at, reverse=True)
    whole = next((x for x in more if (dec(x.amount_inr) or 0) >= need), None)
    return [whole] if whole else [inst, *more]


def _emd_line(i: Inputs) -> str:
    rows = emd_rows(i)
    if len(rows) < 2:
        return _emd_words(rows[0], i) if rows else ""
    if not all(real(x.reference_no) for x in rows):
        return ""
    return "The Earnest Money Deposit is furnished in parts. " + " ".join(_emd_words(x, i).replace("The Earnest Money Deposit of Rs.", "Rs.") for x in rows)


def _emd_facts(i: Inputs) -> list[dict]:
    """The EMD as recorded, for a letter in another language; nothing while a reference is missing."""
    rows = [x for x in emd_rows(i) if x.mode != "exempt"]
    if not all(real(x.reference_no) for x in rows):
        return []
    return [{"mode": x.mode, "amount": x.amount_inr, "ref": real(x.reference_no), "date": f"{x.issued_on:%d-%m-%Y}" if x.issued_on else "", "bank": real(x.bank) or ""} for x in rows]


def _emd_words(inst: Any, i: Inputs) -> str:
    if inst.mode == "exempt":
        return ""  # said with the claim itself, see assemble
    if not real(inst.reference_no):
        return ""
    how = {"online": "online transfer", "dd": "demand draft", "bg": "bank guarantee", "fdr": "fixed deposit receipt"}[inst.mode]
    when = f" dated {inst.issued_on:%d-%m-%Y}" if inst.issued_on else ""
    bank = f" of {real(inst.bank)}" if real(inst.bank) else ""
    return f"The Earnest Money Deposit of Rs. {group(inst.amount_inr)} is furnished by {how} No. {real(inst.reference_no)}{when}{bank}."


def unread_id(sources: dict) -> str:
    """The mark for "I have read the pages you could not read": asked again when other pages are unclear."""
    return "pages-" + leftovers.key(" ".join(f"{x['filename']} {x['pages']}" for x in sources.get("unread") or []))


def open_lines(sources: dict, options: dict) -> list[dict]:
    """The lines the user has not settled yet."""
    settled = options.get("lines") or {}
    return [x for x in sources.get("lines") or [] if x["id"] not in settled]


def reviewed(sources: dict, options: dict) -> bool:
    """Every line without a paper is settled and the unclear pages are read. A bid file from before this list never is."""
    return "lines" in sources and not open_lines(sources, options) and (not sources.get("unread") or unread_id(sources) in (options.get("lines") or {}))


def assemble(i: Inputs, sources: dict, answers: dict, options: dict, pricing: dict) -> tuple[list[Item], dict]:
    """(papers of the pack in order, computed price)."""
    covers = sources["covers"]["covers"]
    prof = Profile.from_json(sources.get("profile"))
    rows = emd_rows(i)
    inst = rows[0] if rows else None
    values = {**prof.values, **sources.get("tender_values", {}), **{k: v for k, v in tender_values(i.tender, inst).items() if k.startswith("emd_")}}
    low, high = bid_validity_range(i.tender, sources)
    if low and low == high:
        values["bid_validity_days"] = str(low)
    else:
        values.pop("bid_validity_days", None)  # the letters then say "the period stipulated in the tender documents"
    answers = {**answers}
    price = compute(i.boq, pricing, price_rules(sources), i.tender.estimated_value_inr)
    places: dict[str, str] = sources.get("places") or {}

    def place(item_id: str, kind: str, stated: str | None = None) -> int:
        """The cover the tender's own list puts it in, else the one its form names, else the usual one for its kind."""
        return cover_for(covers, kind, places.get(item_id) or stated)

    out_ids: dict = options.get("left_out") or {}
    needed: dict = options.get("needed") or {}
    signed: dict = options.get("signed_off") or {}
    uploads: dict[str, list[Any]] = {}
    for f in i.files:
        uploads.setdefault(f.item_id or "", []).append(f)
    summary = i.tender.summary_jsonb or {}
    mse = sources.get("mse") or {}
    claim_mse = options["mse_claim"] if "mse_claim" in options else (mse.get("outcome") == "exempt" and mse.get("sure") == "clear" and (inst is None or inst.mode == "exempt"))
    items: list[Item] = []

    def finish(it: Item, third: str | None = None) -> None:
        """Decide the state from what is still missing. The order matters: blanks first, then other people's part."""
        it.files = [_file_api(f) for f in uploads.pop(it.id, [])]
        # Marked done, and still the same words the user signed.
        it.signed_off = it.id in signed and signed[it.id].get("digest") == content_digest(it)
        if it.blocks:
            it.fields = [{**f, "long": FIELDS[f["key"]].long if f["key"] in FIELDS else False, "money": is_money(f["key"]),
                          "value": answers.get(f["key"], values.get(f["key"], ""))} for f in fields_in(it.blocks)]
        if it.id in out_ids:
            it.state, it.note = LEFT_OUT, str(out_ids[it.id] or "")
        elif it.state == AFTER_AWARD or it.files or it.signed_off:
            it.state = it.state if it.state == AFTER_AWARD else READY
        elif (it.source or {}).get("unsure") and it.id not in needed and not (it.attachments and it.state == READY):
            it.state, it.note = CHECK_NEED, _ONLY_FOR.get(it.source.get("only") or "") or "We are not sure the tender asks for this paper. Read the line, then say if you need it."
        elif it.state == READY and it.blanks:
            it.state = NEEDS_YOU
        elif it.state == READY and (third or "notary" in it.needs or "stamp_paper" in it.needs):
            it.state, it.who = NEEDS_OTHER, WHO.get(third or "notary")
        items.append(it)

    applies = {"bg": any(x.mode == "bg" for x in rows), "jv": bool(options.get("jv")), "query": False}

    # The tender's own forms
    for f in sources["forms"]:
        cover = place(f["id"], "technical" if f["kind"] == "after_award" else f["kind"], f.get("stated_cover"))
        if f.get("by_hand"):
            finish(Item(f["id"], "form", f["title"], cover, NEEDS_YOU, f"Complete the form on page {f['source']['page']} of the tender by hand, sign it and upload it. We could not copy it.", source=f["source"], topics=f["topics"]))
            continue
        filler = Filler(f["id"], values, answers, prof, third=f["third"], price=price_values(price) if f["kind"] == "financial" else None, due=i.tender.closing_at, work_years=sources.get("work_years"))
        after = f["kind"] == "after_award"
        blocks = f["blocks"] if after else filler.fill(f["blocks"], f["title"])
        note = "Give this only if you win the work." if after else ""
        if f["check_original"] and not after:
            note = "Read from a scan or an unclear page. Compare it with the original before signing."
        finish(Item(f["id"], "form", f["title"], cover, AFTER_AWARD if after else READY, note, needs=f["needs"], blocks=blocks,
                    source={**f["source"], "unsure": True, "only": f["only"]} if f.get("only") and not after and not applies[f["only"]] else f["source"],
                    check_original=f["check_original"], raw_text=blocks_text(f["blocks"]), topics=f["topics"],
                    on_letterhead=not f["third"] and "stamp_paper" not in f["needs"] and (f["letterhead"] or "all")), f["third"])

    # Standard papers, only for what the tender asks without giving a form
    prescribed = {t for f in sources["forms"] if f["kind"] != "after_award" and not f.get("by_hand") for t in f["topics"]}
    want = dict(sources["asked"]) | {k: None for k in options.get("extra") or [] if k in SPEC and k not in sources["asked"]}
    if options.get("jv") and "jv" not in prescribed:
        want["jv"] = None
    if claim_mse and "mse_claim" not in prescribed:
        want["mse_claim"] = mse.get("quote")
    ctx = FormContext(
        corrigenda=sources["corrigenda"], covers=0 if sources["covers"].get("assumed") else len(covers), validity=(sources["rules"] or {}).get("validity"), debar_years=sources.get("debar_years"), emd_line=_emd_line(i), turnover_years=sources.get("turnover_years", 3),
        period_years=str(i.tender.contract_period_years) if i.tender.contract_period_years else None, capacity=(sources["rules"] or {}).get("capacity"),
        asks_net_worth=any(p["id"] == "doc-net_worth" and not (p["source"] or {}).get("unsure") for p in sources["papers"]), asks_solvency=False, requirements=sources.get("requirements") or [],
        mse_quote=(mse.get("quote") or {}).get("quote", "") if mse.get("sure") == "clear" else "", relief_as=mse.get("as") or "mse", startup_no=mse.get("startup_no") or "")
    ctx.emd_claim = ctx.relief_as if claim_mse else "exempt" if inst is not None and inst.mode == "exempt" else None
    ctx.emd_parts = _emd_facts(i)
    letters_in = options.get("letter_language")
    if claim_mse:
        ctx.emd_line = "We claim exemption from the Earnest Money Deposit as a " + ("recognised startup. Our request and DPIIT certificate are enclosed." if ctx.relief_as == "startup" else
                                                                                   "Micro / Small Enterprise. Our request and Udyam certificate are enclosed.")
    elif inst is not None and inst.mode == "exempt":
        ctx.emd_line = "We claim exemption from the Earnest Money Deposit."
    for spec in SPECS:
        if spec.id not in want or (spec.id == "compliance_sheet" and not ctx.requirements):
            continue
        cite = want[spec.id]
        formal = [k for k in ("stamp_paper", "notary") if (cite or {}).get(k)]
        if spec.id == "authorisation" and re.search(r"power[\s-]+of[\s-]+attorney", (cite or {}).get("quote", ""), re.I):
            formal = ["stamp_paper", "notary"]  # a power of attorney is always executed that way
        ctx.stamp_paper = bool(formal)
        note, state = "", READY
        if spec.ai:
            ctx.narrative = (sources.get("narratives") or {}).get(spec.id, "")
            if not ctx.narrative:
                finish(Item(spec.id, "standard", spec.title, place(spec.id, spec.kind), NEEDS_YOU,
                            "The writing service was busy. Press Update bid file to try again, free, or upload your own.", source=cite, ai=True))
                continue
            note = "Drafted by AI from the tender. Read it and correct it before you sign."
        elif spec.id in _DECLARES:
            note = _DECLARES[spec.id]
        note = _own_form(cite, note)
        filler = Filler(spec.id, values, answers, prof, third=spec.third if spec.third == "client" else None, due=i.tender.closing_at, work_years=sources.get("work_years"))
        if letters_in in forms_local.LETTER_LANGUAGES and spec.id in forms_local.LETTERS:
            blocks = forms_local.build(spec.id, letters_in, filler, ctx)
            note = f"{note} {forms_local.WORDING_NOTE.format(language=name_of(letters_in))}".strip()
        else:
            blocks = spec.build(filler, ctx)
        title = "Power of attorney to sign the bid" if spec.id == "authorisation" and "stamp_paper" in formal and "notary" in formal else spec.title
        if label := ((cite or {}).get("own_form") or {}).get("label"):
            title = f"{title} ({label})"
        finish(Item(spec.id, "standard", title, place(spec.id, spec.kind), state, note, needs=formal, source=cite, blocks=blocks, ai=spec.ai,
                    on_letterhead=spec.letterhead and not formal and ("all" if spec.id != "cover_letter" else True)), spec.third)

    # Fee and EMD
    if i.tender.emd_inr:
        it = Item("emd", "fee", f"EMD of Rs. {group(i.tender.emd_inr)}", place("emd", "fee"), source=_cite((sources["rules"]["emd"] or {}).get("beneficiary") or (sources["rules"]["emd"] or {}).get("validity")))
        if claim_mse or (inst is not None and inst.mode == "exempt"):
            it.note = "You are claiming exemption."
        elif inst is None:
            it.state, it.note = NEEDS_YOU, "Record your EMD in the EMD tracker and upload its scan here."
            if mse.get("outcome") == "exempt":
                it.note += " Your firm may be exempt, but this tender does not say so clearly. Ask the department before you rely on it."
        elif any(x.mode != "online" or not real(x.reference_no) for x in emd_rows(i)):
            it.state, it.note = NEEDS_YOU, "Upload the scan of the EMD instrument."
        finish(it)
    elif (sources["rules"]["emd"] or {}).get("asked"):
        it = Item("emd", "fee", "EMD", place("emd", "fee"), source=_cite(sources["rules"]["emd"]["asked"]))
        if claim_mse or (inst is not None and inst.mode == "exempt"):
            it.note = "You are claiming exemption."
        else:
            it.state, it.note = NEEDS_YOU, "The tender asks for an EMD, but we could not read one amount for it. Read the clause and upload the proof here."
        finish(it)
    fee = dec(summary.get("tender_fee_inr"))
    if fee:
        finish(Item("tender-fee", "fee", f"Tender fee of Rs. {group(fee)}", cover_for(covers, "fee"), NEEDS_YOU, "Pay it as the tender says and upload the receipt."))

    # Papers the company already has
    by_type: dict[str, list[Any]] = {}
    for d in i.company_docs:
        by_type.setdefault(d.doc_type, []).append(d)
    specs = {p.id: p for p in PAPERS}
    papers = list(sources["papers"])
    proof = "startup" if ctx.relief_as == "startup" else "udyam"
    if claim_mse and all(p["id"] != f"doc-{proof}" for p in papers):
        papers.append({"id": f"doc-{proof}", "spec": proof, "title": specs[proof].title, "kind": "fee", "source": mse.get("quote")})
    for p in papers:
        if claim_mse and p["id"] == f"doc-{proof}":
            p = {**p, "source": {**p["source"], "unsure": False} if p["source"] else None}
        spec = specs.get(p.get("spec") or "")
        docs = sorted((d for t in (spec.doc_types if spec else ()) for d in by_type.get(t, [])), key=lambda d: d.created_at, reverse=True)
        docs = docs if spec and spec.many else docs[:1]
        it = Item(p["id"], "paper", (p.get("own_form") or p)["title"], place(p["id"], p["kind"]), source=p["source"], attachments=[
            {"id": str(d.id), "filename": d.filename, "has_file": bool(d.storage_key), "expires_on": d.expiry_date.date().isoformat() if d.expiry_date else None} for d in docs])
        if not docs:
            it.state = NEEDS_YOU
            it.note = "Upload it here, or once in your company profile to reuse it in every bid." if spec and spec.doc_types else "Upload the signed copy here."
        elif not all(d.storage_key for d in docs):
            it.state, it.note = NEEDS_YOU, "We read this file earlier but did not keep a copy. Upload it once more."
        it.note = _own_form(p, it.note)
        finish(it)

    # Lines of the tender the user turned into a paper
    for key, x in (options.get("lines") or {}).items():
        if x.get("as") == "paper":
            kind, number = lists.place_said(x["text"], x["title"])
            finish(Item(f"line-{key}", "paper", x["title"], cover_for(covers, kind, number), NEEDS_YOU, "You added this from the tender. Upload it here."
                        + (" It shows your price, so it goes with the price bid." if kind == "financial" and len(covers) > 1 else ""),
                        source={"doc_id": x["doc_id"], "page": x["page"], "page_end": None, "quote": x["text"]}))

    # The price
    it = Item("price-bid", "price", "Price bid (BOQ)", cover_for(covers, "financial"), READY if price["complete"] else NEEDS_YOU,
              "Fill the same figures in the department's own BOQ file on the portal." if price["complete"] else "Enter your price in the BOQ tab.")
    finish(it)

    # Anything else the user added
    for f in uploads.pop("", []) + [x for rest in uploads.values() for x in rest]:
        cover = f.cover_no if any(c["no"] == f.cover_no for c in covers) else cover_for(covers, "technical")
        items.append(Item(f"file-{f.id}", "extra", f.filename, cover, READY, "Added by you.", files=[_file_api(f)]))

    order = {"fee": 0, "form": 2, "standard": 3, "paper": 4, "price": 5, "extra": 6}
    first = {"cover_letter": -1}
    items.sort(key=lambda x: (x.cover, x.state == AFTER_AWARD, first.get(x.id, order[x.kind]), x.ai))
    return items, price


def _own_form(x: dict | None, note: str) -> str:
    """The tender prints a form of its own for this paper, which we could not copy."""
    own = (x or {}).get("own_form")
    return f"The tender has its own form: {own['title']}, page {own['page']}. Copy the figures into it. {note}".strip() if own else note


def _cite(x: dict | None) -> dict | None:
    return {k: x.get(k) for k in ("doc_id", "page", "quote")} if x else None


def letterhead_of(facts: list[Any]) -> dict | None:
    return next((f.json_payload for f in facts if (f.fact_key or "") == "company_letterhead_config" and f.json_payload), None)


def paper_of(it: Item, i: Inputs, sources: dict, answers: dict) -> Paper:
    """The item ready for the Word / PDF writer, on letterhead when the paper and the user's setting call for it."""
    cfg = letterhead_of(i.facts)
    use = it.on_letterhead is True or (it.on_letterhead == "all" and (cfg or {}).get("apply_mode") != "rfp_only")
    ref = str(answers.get("tender_ref") or sources.get("tender_values", {}).get("tender_ref") or "")
    return Paper(it.title, it.blocks, ref, i.company_name, cfg if use else None)


