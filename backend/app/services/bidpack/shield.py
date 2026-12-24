"""
The rejection shield: every mechanical reason a bid is thrown out, checked before the user uploads it.

All checks are rules on facts we hold; each names where the problem is, how to fix it and the tender line behind it.
"Ready to submit" means no blocker is open and the user has settled every warning a bid could be rejected for. A warning
holds the badge unless it is made with holds=False; the user settles it by fixing it, or by saying "I have checked this",
which counts only for what the check said then.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from app.core.deadlines import closes
from app.services.bidpack import pack as pk
from app.services.bidpack.blocks import blocks_text
from app.services.bidpack.emd_payment import NAMES
from app.services.bidpack.fields import real
from app.services.bidpack.money import dec, group
from app.services.bidpack.price_leak import leaks_added, scan_upload
from app.services.bidpack.works import own_value, sort_works

BLOCKER, WARNING, OK = "blocker", "warning", "ok"
_PAN = re.compile(r"\b[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z]\b")
_GSTIN = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
_PORTAL_TYPES = {"pdf", "xls", "xlsx", "jpg", "jpeg", "rar", "zip", "dwf", "dwg"}


@dataclass
class Check:
    id: str
    severity: str
    title: str
    detail: str = ""
    where: str = ""
    how_to_fix: str = ""
    citation: dict | None = None
    item_ids: list[str] = field(default_factory=list)
    holds: bool | None = None   # an open warning that a bid could be rejected for; False when made: only a note
    settle: str = ""            # the button with which the user settles it here; "" when it is settled elsewhere on the page
    settled: bool = False
    mark: str = ""              # what exactly the user confirms
    basis: str = ""             # what the mark depends on besides the words shown

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if k != "basis"}


def _cite(x: dict | None) -> dict | None:
    return {k: x.get(k) for k in ("doc_id", "page", "quote")} if x and x.get("page") else None


def _list(names: list[str], limit: int = 4) -> str:
    more = len(names) - limit
    return "; ".join(names[:limit]) + (f"; and {more} more" if more > 0 else "")


def _day(d: Any) -> str:
    return f"{d:%d %b %Y}"


def valid_gstin(g: str) -> bool:
    """The last character of a GSTIN is a checksum of the first fourteen."""
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    if not _GSTIN.fullmatch(g):
        return False
    total = 0
    for n, c in enumerate(g[:14]):
        v = chars.index(c) * (2 if n % 2 else 1)
        total += v // 36 + v % 36
    return chars[(36 - total % 36) % 36] == g[14]


def run_checks(i: pk.Inputs, sources: dict, items: list[pk.Item], price: dict, answers: dict, stale: list[str], now: datetime | None = None, options: dict | None = None) -> list[Check]:
    """`now` is Indian time without a zone, like the tender's closing time."""
    now = now or _ist_now()
    live = [x for x in items if x.state not in pk.NOT_IN_FILE]
    covers = {c["no"]: c for c in sources["covers"]["covers"]}
    out: list[Check] = []
    out += _deadline(i, now)
    out += _eligibility(i)
    out += _reading(sources)
    out += _papers(live, items, pk.reviewed(sources, options or {}) and sources.get("readable", True))
    out += _unsettled(sources, options or {})
    out += _works(i, sources, live)
    out += _leaks(i, sources, answers, live, covers, price)
    out += _emd(i, sources, live, now)
    out += _expiry(i, sources, answers, live)
    out += _identity(i, sources, answers, live)
    out += _corrigenda(i, sources, live, stale)
    out += _price(sources, price, live)
    out += _portal(sources, live, covers)
    out += _signing(live)
    for c in out:
        _hold(c, (options or {}).get("checked") or {})
    rank = {BLOCKER: 0, WARNING: 2, OK: 3}
    return sorted(out, key=lambda c: 1 if c.holds else rank[c.severity])


def _hold(c: Check, checked: dict) -> None:
    """Whether the check keeps the badge from "Ready to submit", and how the user can settle it."""
    c.holds = c.severity == WARNING and c.holds is not False
    if not c.holds:
        return
    c.mark = hashlib.sha256(repr((c.id, c.title, c.detail, c.basis, sorted(c.item_ids))).encode()).hexdigest()[:16]
    if c.id in ("lines", "unread_pages") or c.id.startswith("unsure."):
        return  # settled line by line, paper by paper
    c.settle = c.settle or "I have checked this"
    if (checked.get(c.id) or {}).get("mark") == c.mark:
        c.holds, c.settled = False, True


def _ist_now() -> datetime:
    return datetime.utcnow() + timedelta(hours=5, minutes=30)


def _deadline(i: pk.Inputs, now: datetime) -> list[Check]:
    closing = i.tender.closing_at
    if not closing:
        return [Check("deadline", WARNING, "Closing time not known", "We could not read the last date for this tender.", "Tender details", "Check the last date and time on the portal and enter it in the tender details.")]
    closing = closes(closing)
    left = closing - now
    if left.total_seconds() <= 0:
        return [Check("deadline", BLOCKER, "The last date has passed", f"This tender closed on {_day(closing)}.", "Tender details", "Check the portal for an extension. If there is one, add the corrigendum here.")]
    if left < timedelta(days=1):
        hours = int(left.total_seconds() // 3600)
        return [Check("deadline", WARNING, "Closes in less than a day", f"About {hours} hours are left." if hours else "Less than an hour is left.", "Portal", "Portals slow down in the last hours. Upload now.", holds=False)]
    if left < timedelta(days=3):
        return [Check("deadline", WARNING, f"Closes on {_day(closing)}", f"{left.days} day{'s' if left.days > 1 else ''} left.", "Portal", "Finish the uploads a day early.", holds=False)]
    return [Check("deadline", OK, f"Closes on {_day(closing)}", f"{left.days} days left.")]


def _eligibility(i: pk.Inputs) -> list[Check]:
    if i.verdict != "NOT_ELIGIBLE":
        return []
    return [Check("not_eligible", WARNING, "Our check says you are not eligible", "A bid that misses a must-have condition is rejected in the technical round.",
                  "Eligibility", "Open Eligibility to see what falls short, or use a joint venture if this tender allows one.")]


def _reading(sources: dict) -> list[Check]:
    """What we could not read of the tender as a whole."""
    out: list[Check] = []
    if not sources.get("readable", True):
        out.append(Check("unreadable", WARNING, "We could not read this tender", "So we do not know which papers and forms it asks for.", "Documents", "Add a clearer copy and update the bid file, or go through the tender yourself."))
    if sources["covers"].get("assumed"):
        n = len(sources["covers"]["covers"])
        out.append(Check("covers", WARNING, "Check how many covers the portal asks for", f"The tender does not clearly say it, so we used {n} cover{'' if n == 1 else 's'}. A price in a cover that is opened early gets the bid rejected.", "Portal",
                         "Look at the covers of this tender on the portal and compare them with the list below."))
    return out


def _unsettled(sources: dict, options: dict) -> list[Check]:
    """Lines that ask for something and have no paper, and pages we could not read. We warn; only the user can tell."""
    out: list[Check] = []
    if lines := pk.open_lines(sources, options):
        n, pages = len(lines), sorted({x["page"] for x in lines})
        one = n == 1
        where = f"page{'s' if len(pages) > 1 else ''} {', '.join(map(str, pages[:8]))}{' and more' if len(pages) > 8 else ''}"
        out.append(Check("lines", WARNING, f"{n} line{'' if one else 's'} of the tender we did not turn into a paper", f"{'It asks' if one else 'They ask'} for something, on {where}.", "Your papers",
                         "Read each one below. Press “Add as a paper” or “Not needed”. Until then we cannot say your bid file is complete."))
    if (unread := sources.get("unread")) and pk.unread_id(sources) not in (options.get("lines") or {}):
        out.append(Check("unread_pages", WARNING, "Some pages are hard to read", "; ".join(f"{x['filename']}: page{'s' if x['count'] > 1 else ''} {x['pages']}" for x in unread) + ". They are scans, or their text is damaged.", "Your papers",
                         "Read these pages yourself. We may have missed a paper they ask for."))
    return out


def _papers(live: list[pk.Item], items: list[pk.Item], reviewed: bool) -> list[Check]:
    out: list[Check] = []
    blank = [x for x in live if x.state == pk.NEEDS_YOU and x.blanks]
    if blank:
        n = len({f["key"] for x in blank for f in x.blanks})
        out.append(Check("blanks", BLOCKER, f"{n} blank{'s' if n > 1 else ''} to fill", _list([f"{x.title} ({len(x.blanks)})" for x in blank]), "Your papers",
                         "Fill them in the list below. Each answer is used in every paper that needs it.", item_ids=[x.id for x in blank]))
    missing = [x for x in live if x.state == pk.NEEDS_YOU and not x.blanks and x.kind not in ("price", "fee")]
    for x in missing[:12]:
        out.append(Check(f"missing.{x.id}", BLOCKER, f"Missing: {x.title}", "The tender asks for this paper and it is not in your bid file.", "Your papers", x.note, _cite(x.source), [x.id]))
    if len(missing) > 12:
        out.append(Check("missing.more", BLOCKER, f"{len(missing) - 12} more papers are missing", _list([x.title for x in missing[12:]]), "Your papers", "Upload each one or mark it as not needed.", item_ids=[x.id for x in missing[12:]]))
    for x in (x for x in live if x.state == pk.NEEDS_OTHER):
        marks = {"stamp_paper": "stamp paper", "notary": "a notary", "ca": "your CA"}
        need = " and ".join(marks[n] for n in x.needs if n in marks) or x.who or "someone else"
        fix = {"your CA": "Give the draft to your CA. Upload the certificate with its UDIN."}.get(x.who or "", "Print it, get it executed, scan it and upload it here.")
        out.append(Check(f"third_party.{x.id}", BLOCKER, f"{x.title}: needs {need}", "We prepared the draft. It counts only after it is signed by them.", "Your papers", fix, _cite(x.source), [x.id]))
    if reviewed and not any(x.state in (pk.NEEDS_YOU, pk.NEEDS_OTHER) and x.kind != "price" for x in live) and all(x.state != pk.CHECK_NEED for x in items):
        out.append(Check("complete", OK, "Every paper the tender asks for is in the file"))
    compare = [x for x in live if x.check_original and not x.files]
    if compare:
        out.append(Check("compare", WARNING, "Compare these forms with the original", _list([x.title for x in compare]), "Your papers",
                         "They were read from a scan or an unclear page. Open the tender page beside the form and check the words.", _cite(compare[0].source), [x.id for x in compare], basis=_words(compare)))
    for x in (x for x in items if x.state == pk.CHECK_NEED):
        out.append(Check(f"unsure.{x.id}", WARNING, f"Check if this is needed: {x.title}", f"The tender says: “{((x.source or {}).get('quote') or '')[:220]}”", "Your papers",
                         "Read the line. Then press “It is needed” or “Not needed”. It is not in your bid file yet.", _cite(x.source), [x.id]))
    dropped = [x for x in items if x.state == pk.LEFT_OUT]
    if dropped:
        out.append(Check("left_out", WARNING, "Papers you left out", _list([x.title for x in dropped]), "Your papers", "Make sure the tender does not need them for your firm.", item_ids=[x.id for x in dropped], holds=False))
    ai = [x for x in live if x.ai and x.blocks and not x.files and not x.signed_off]
    if ai:
        out.append(Check("read_drafts", WARNING, "Read the drafted sections", _list([x.title for x in ai]), "Your papers", "AI wrote these from the tender. Read every line before you sign, then mark them done.", item_ids=[x.id for x in ai], holds=False))  # they stay in "Sign and stamp"
    return out


def _words(items: list[pk.Item]) -> str:
    """The words of these papers: a paper that changed must be looked at again."""
    return " ".join(pk.content_digest(x) for x in items)


def _works(i: pk.Inputs, sources: dict, live: list[pk.Item]) -> list[Check]:
    """What we printed about past and running works, and what we left out."""
    projects = (sources.get("profile") or {}).get("projects") or []
    lists = [x for x in live if not x.files and x.blocks and (x.id in ("similar_works", "performance_report") or "similar_works" in x.topics)]
    running = [x for x in live if not x.files and x.blocks and (x.id in ("works_in_hand", "bid_capacity") or "works_in_hand" in x.topics)]
    if not projects or not (lists or running):
        return []
    years = sources.get("work_years")
    w = sort_works(projects, i.tender.closing_at, years)
    out: list[Check] = []
    if lists and w.left_out:
        said = "" if years else " The tender states no period that we could read, so we used seven years."
        out.append(Check("works_left_out", WARNING, "Works we did not list as completed", _list([f"{p['name'][:60]}: {why}" for p, why in w.left_out]) + "." + said, lists[0].title,
                         "If the tender counts one of them, correct it in Company, Completed works, or upload your own list.", item_ids=[x.id for x in lists], basis=repr([(p["name"], why) for p, why in w.left_out])))
    if lists and w.unsure:
        out.append(Check("works_check", WARNING, "Check these works before you sign", _list([f"{p['name'][:60]} {why}" for p, why in w.unsure]) + ".", lists[0].title,
                         "Complete the details in Company, Completed works. Read how the tender counts such works.", item_ids=[x.id for x in lists], basis=repr([(p["name"], why) for p, why in w.unsure])))
    if running:
        n = len(w.in_hand)
        out.append(Check("works_running", WARNING, "Check your works in hand", f"Your profile has {n} running work{'' if n == 1 else 's'}.", running[0].title,
                         "List every running work and the value still to be done. A work left out is treated as a false statement.", item_ids=[x.id for x in running], basis=repr([p.get("name") for p in w.in_hand])))
    return out


def _known_amounts(i: pk.Inputs, sources: dict, answers: dict) -> list[Any]:
    """Amounts that may stand in the technical part because they are something else than the price."""
    s, prof = i.tender.summary_jsonb or {}, sources.get("profile") or {}
    out = [i.tender.emd_inr, i.tender.estimated_value_inr, s.get("tender_fee_inr"), *(prof.get(k) for k in ("net_worth", "solvency", "commitments"))]
    out += [t.get("value") for t in prof.get("turnovers") or []]
    out += [x for p in prof.get("projects") or [] for x in (p.get("value"), own_value(p)[1])]
    out += [x.amount_inr for x in i.instruments]
    return [*out, *(v for k, v in answers.items() if pk.is_money(k))]


def _leaks(i: pk.Inputs, sources: dict, answers: dict, live: list[pk.Item], covers: dict, price: dict) -> list[Check]:
    early = {no for no, c in covers.items() if "financial" not in c["kinds"]}
    if not early:
        return []  # one cover: the price belongs with everything else
    totals = [price.get("quoted"), (price.get("gst") or {}).get("total")]
    texts = {str(f.id): f.text_content or "" for f in i.files}
    known = _known_amounts(i, sources, answers)
    out: list[Check] = []
    doubts: list[tuple[pk.Item, str]] = []
    for x in (x for x in live if x.cover in early):
        found = leaks_added(blocks_text(x.blocks), x.raw_text, totals, known) if x.blocks and not x.files else []
        for f in x.files:
            found += scan_upload(texts.get(f["id"], ""), totals, known)
            if re.search(r"\b(?:boq|price\s*bid|financial\s*bid|rate\s*analysis)\b", re.sub(r"[_\-.]+", " ", f["filename"]), re.I):
                out.append(Check(f"price_file.{f['id']}", BLOCKER, "A price file is in the wrong cover", f["filename"], covers[x.cover]["name"], "Remove it from this cover. It belongs in the financial cover only.", item_ids=[x.id]))
        doubts += [(x, leak.snippet) for leak in found if leak.doubt]
        found = [leak for leak in found if not leak.doubt]
        if found:
            out.append(Check(f"price_leak.{x.id}", BLOCKER, "Your price is visible in the technical part", f"\"{found[0].snippet}\" {found[0].why}", x.title,
                             "Take the amount out. A price seen before the financial cover is opened gets the bid rejected.", item_ids=[x.id]))
    if doubts:
        out.append(Check("price_check", WARNING, "Make sure these amounts are not your price", _list([f'"{text}" in {x.title}' for x, text in doubts], 8), "Technical part",
                         "We cannot tell what they are. A price seen before the financial cover is opened gets the bid rejected.", item_ids=list(dict.fromkeys(x.id for x, _ in doubts)), basis=repr([text for _, text in doubts])))
    unread = [f for x in live if x.cover in early for f in x.files if not texts.get(f["id"], "").strip()]
    if unread:
        out.append(Check("price_unread", WARNING, "Look through these scans yourself", _list([f["filename"] for f in unread], 8), "Technical part", "We cannot read scanned pages here. Make sure none of them shows your price.", basis=repr([f["id"] for f in unread])))
    return out or [Check("price_leak", OK, "No price in the technical part")]


def _emd(i: pk.Inputs, sources: dict, live: list[pk.Item], now: datetime) -> list[Check]:
    need = dec(i.tender.emd_inr)
    item = next((x for x in live if x.id == "emd"), None)
    fee = next((x for x in live if x.id == "tender-fee"), None)
    out: list[Check] = []
    if fee and fee.state == pk.NEEDS_YOU:
        out.append(Check("tender_fee", BLOCKER, f"{fee.title}: receipt missing", "", "Your papers", fee.note, item_ids=["tender-fee"]))
    if item and not need and item.state == pk.NEEDS_YOU:
        out.append(Check("emd", WARNING, "The amount of the EMD is not known", "The tender asks for an EMD, but we could not read one amount for it.", "EMD tracker", "Read the clause. Then open EMD in the list below and upload the proof, or mark it as not needed for your bid.", _cite(item.source), ["emd"], settle="I have arranged the EMD"))
    if not item:
        return out
    rules = (sources.get("rules") or {}).get("emd") or {}
    inst = pk.emd_instrument(i)
    where = "EMD tracker"
    if any(x.id == "mse_claim" for x in live) or (inst is not None and inst.mode == "exempt"):
        said = sources.get("mse") or {}
        who = "startup" if said.get("as") == "startup" else "micro / small"
        if said.get("outcome") == "exempt" and said.get("sure") == "clear":
            return [*out, Check("emd", OK, "EMD exemption claimed", "Your request and certificate go in the file." + (" Your certificate must cover this item." if said.get("item") else ""), citation=_cite(said.get("quote")))]
        maybe = said.get("outcome") == "exempt" or (said.get("outcome") == "unknown" and said.get("sure") != "denied" and (said.get("mse") or said.get("startup")))
        if maybe:
            return [*out, Check("emd_exemption", WARNING, "Check the EMD exemption", said.get("why") or "This tender does not give the exemption in clear words.", where,
                                said.get("fix") or "Read the clause and ask the department in writing, or deposit the EMD to be safe. A bid without EMD is rejected if the exemption is refused.", _cite(said.get("quote")), ["emd"])]
        return [*out, Check("emd_exemption", BLOCKER, "EMD exemption is not confirmed", said.get("why") or f"The tender does not give it, or your {who} status is not in your company profile.", where,
                            said.get("fix") or "Deposit the EMD.", _cite(said.get("quote")), ["emd"])]
    if not need:
        return out
    if inst is None:
        if item.files or item.signed_off:
            return [*out, Check("emd_unrecorded", WARNING, "EMD not recorded", "You uploaded the proof, but we cannot check its amount and validity.", where, "Add it to the EMD tracker. We also remind you to get it back.", item_ids=["emd"])]
        return [*out, Check("emd", BLOCKER, "EMD missing", f"The tender asks for Rs. {group(need)}.", where, item.note, _cite(rules.get("beneficiary")), ["emd"])]
    before = len(out)
    rows = pk.emd_rows(i)
    amounts = [dec(x.amount_inr) or 0 for x in rows]
    amount, split = sum(amounts), rules.get("parts")
    said = f"You recorded Rs. {group(amount)}" + (f" in {len(rows)} parts. " if len(rows) > 1 else ". ")
    if amount < need:
        left = list(split["values"]) if split and split["total"] == need else []
        for x in amounts:
            if x in left:
                left.remove(x)
        if split and left and sum(left) + amount == need:
            out.append(Check("emd_amount", WARNING, "Record the other part of the EMD", f"{said}The tender takes the EMD in parts. Rs. {_list([group(x) for x in left])} is still to be recorded.", where, "Pay the other part before the last date and add it to the EMD tracker.", _cite(split), ["emd"]))
        else:
            out.append(Check("emd_amount", BLOCKER, "EMD is short", f"{said}The tender asks for Rs. {group(need)}.", where, "Arrange the balance, or correct the amount if it was typed wrong.", item_ids=["emd"]))
    elif len(rows) > 1 and amount > need:
        out.append(Check("emd_amount", WARNING, "Check the parts of the EMD", f"{said}The tender asks for Rs. {group(need)}.", where, "Remove any part that was recorded twice.", item_ids=["emd"]))
    elif higher := next((x for x in rules.get("amounts") or [] if x["value"] > amount), None):
        out.append(Check("emd_amount", WARNING, "The tender also names a higher EMD", f"You recorded Rs. {group(amount)}. One line says Rs. {group(higher['value'])}.", where, "Read the line. It may be for another part of the tender.", _cite(higher), ["emd"]))
    if least := rules.get("share"):
        # "At least 50% in another form, the balance by bank guarantee."
        other = need * least["percent"] / 100
        other = min(other, least["cap"]) if least["cap"] else other
        guaranteed = sum(a for a, x in zip(amounts, rows) if x.mode == "bg")
        if guaranteed and amount >= need and amount - guaranteed < other:
            out.append(Check("emd_mode", BLOCKER, "Too much of the EMD is a bank guarantee", f"At least Rs. {group(other)} must be given in another form. You recorded Rs. {group(amount - guaranteed)}.", where,
                             "Give that part as the tender says, and only the balance as a bank guarantee.", _cite(least), ["emd"]))
    found: dict[str, Check] = {}   # one finding of a kind, the gravest of all parts
    for row in rows:
        for check in [*_emd_way(rules.get("ways"), row.mode, where, bool(rules.get("share"))), *_emd_validity(i, sources, rules, row, now, where)]:
            if check.id not in found or check.severity == BLOCKER:
                found[check.id] = check
    out += found.values()
    if item.state == pk.NEEDS_YOU:
        out.append(Check("emd_scan", BLOCKER, "Scan of the EMD missing", "", "Your papers", item.note, item_ids=["emd"]))
    if rules.get("payee_unclear") and any(x.mode in ("dd", "bg", "fdr") for x in rows):
        out.append(Check("emd_beneficiary", WARNING, "Check the payee of the EMD", "We could not read the full name in the tender.", where, "Read the EMD clause and compare the full name with the instrument.", _cite(rules["payee_unclear"]), ["emd"]))
    if rules.get("beneficiary") and any(x.mode in ("dd", "bg", "fdr") for x in rows):
        name = rules["beneficiary"]["name"]
        scan = " ".join(x.text_content or "" for x in i.files if x.item_id == "emd")
        if not (scan and _squash(name) and _squash(name) in _squash(scan)):
            seen = " We did not find this name in the scan you uploaded." if len(scan) > 60 else ""
            out.append(Check("emd_beneficiary", WARNING, "Check the name on the EMD", f"It must be in favour of {name}.{seen}", where, "Compare the name letter by letter with the instrument.", _cite(rules["beneficiary"]), ["emd"]))
    if len(out) == before:
        out.append(Check("emd", OK, f"EMD of Rs. {group(amount)} recorded"))
    return out


def _emd_validity(i: pk.Inputs, sources: dict, rules: dict, row: Any, now: datetime, where: str) -> list[Check]:
    """How long one instrument stays valid against what the tender asks for."""
    out: list[Check] = []
    if row.expires_on is None and row.mode == "bg":
        out.append(Check("emd_validity", WARNING, "EMD validity not recorded", "A bank guarantee must stay valid for the period the tender states.", where, "Enter the expiry date from the guarantee.", _cite(rules.get("validity")), ["emd"]))
    elif row.expires_on:
        until, surely, reason = _emd_until(i, sources)
        if row.expires_on < (i.tender.closing_at or now).date():
            out.append(Check("emd_validity", BLOCKER, "EMD expires before the tender closes", f"It expires on {_day(row.expires_on)}.", where, "Get it extended by the bank.", _cite(rules.get("validity")), ["emd"]))
        elif surely and row.expires_on < surely:
            out.append(Check("emd_validity", BLOCKER, "EMD validity is too short", f"It expires on {_day(row.expires_on)}. It must be valid till {_day(surely)} ({reason}).", where, "Get it extended by the bank before you submit.", _cite(rules.get("validity")), ["emd"]))
        elif until is None and row.mode in ("dd", "online") and not rules.get("validity_unread") and not rules.get("validity"):
            pass  # the tender asks for no period, and a draft is paid in at once
        elif until is None or row.expires_on < until:
            detail = f"It expires on {_day(row.expires_on)}. " + (f"By one reading of the tender it must be valid till {_day(until)}." if until else "We could not work out from the tender how long it must be valid.")
            out.append(Check("emd_validity", WARNING, "Check the EMD validity yourself", detail, where, "Read the EMD clause and count the days. Many tenders ask for 45 days beyond the bid validity.",
                             _cite(rules.get("validity") or rules.get("validity_unread")), ["emd"]))
    return out


def _emd_way(ways: dict | None, mode: str, where: str, shared: bool = False) -> list[Check]:
    """The form in which the EMD was given against the forms the tender takes."""
    if not ways:
        return []
    took, given = NAMES.get(mode, mode), ways["allowed"]
    takes = " or ".join(NAMES[x] for x in given)
    fix = f"Give the EMD by {takes} before the last date." if takes else "Read the clause and give the EMD in a form the tender takes."
    if mode in ways["refused"] and mode in given:
        return [Check("emd_mode", WARNING, "Check the form of the EMD", f"You recorded a {took}. One line of the tender takes it and another does not.", where, "Read both lines, or ask the department.", _cite(ways["no_cite"]), ["emd"])]
    if mode in ways["refused"] or (ways["only"] and mode not in given):
        return [Check("emd_mode", BLOCKER, "The tender does not take this form of EMD", f"You recorded: {took}." + (f" The tender takes: {takes}." if takes else ""), where, fix, _cite(ways["no_cite"] if mode in ways["refused"] else ways["cite"]), ["emd"])]
    if given and mode not in given:
        return [Check("emd_mode", WARNING, "Check the form of the EMD", f"You recorded: {took}. The tender names: {takes}.", where, "Read the EMD clause. Some departments refuse any other form.", _cite(ways["cite"]), ["emd"])]
    if mode in ways["part"] and not shared:
        return [Check("emd_mode", WARNING, "Only a part of the EMD may be a bank guarantee", "The tender takes it for a part of the amount, by our reading.", where, "Read the clause and check how much must be given in another form.", _cite(ways["cite"]), ["emd"])]
    return []


def _emd_until(i: pk.Inputs, sources: dict) -> tuple[Any, Any, str]:
    """
    (the latest date any reading of the tender asks for, the date it asks for beyond doubt, how that is counted).
    None where we cannot say. Counted from the closing date, since bids are opened on or after it.
    """
    emd = (sources.get("rules") or {}).get("emd") or {}
    stated = emd.get("validities") or ([emd["validity"]] if emd.get("validity") else [])
    closing = i.tender.closing_at
    if not stated or not closing:
        return None, None, ""
    low, high = pk.bid_validity_range(i.tender, sources)
    dates: list[tuple[Any, Any, str]] = []
    unclear = False
    for r in stated:
        days, most = r["days"], r.get("days_max") or r["days"]
        if r["from"] == "date":
            on = datetime.fromisoformat(r["until"]).date()
            dates.append((on, on, "the date the tender names"))
        elif r["from"] == "bid_validity" and low and high:
            dates.append(((closing + timedelta(days=days + low)).date(), (closing + timedelta(days=most + high)).date(), f"{days} days after the bid validity of {low} days"))
        elif r["from"] == "bid_validity":
            unclear = True  # how long the bid is open is not known, but the EMD must last at least this long
            dates.append(((closing + timedelta(days=days)).date(), (closing + timedelta(days=most)).date(), f"at least {days} days after the bid validity ends"))
        elif r["from"] == "opening":
            dates.append(((closing + timedelta(days=days)).date(), (closing + timedelta(days=most)).date(), f"{days} days from opening"))
        else:
            unclear = True
    if not dates:
        return None, None, ""
    sure = min(dates, key=lambda x: x[0])
    return None if unclear else max(x[1] for x in dates), sure[0], sure[2]


def _expiry(i: pk.Inputs, sources: dict, answers: dict, live: list[pk.Item]) -> list[Check]:
    out: list[Check] = []
    closing = i.tender.closing_at
    low, days = pk.bid_validity_range(i.tender, sources)
    typed = dec(answers.get("bid_validity_days"))
    if days and low and typed and low <= typed < days:
        out.append(Check("bid_validity", WARNING, "Check the bid validity", f"Your papers say {typed} days. One reading of the tender asks for {days}.", "Covering letter", "Read the validity clause and use the longer period if in doubt.",
                         _cite((sources.get("rules") or {}).get("validity"))))
    if low and typed and typed < low:
        out.append(Check("bid_validity", BLOCKER, "Bid validity is too short", f"Your papers say {typed} days. The tender asks for {low}.", "Covering letter", f"Change it to {low} days.", _cite((sources.get("rules") or {}).get("validity"))))
    if not closing:
        return out
    until = closing + timedelta(days=days or 0)
    held = {a["id"]: x for x in live for a in x.attachments}
    for d in i.company_docs:
        if not d.expiry_date or str(d.id) not in held:
            continue
        x = held[str(d.id)]
        if d.expiry_date.date() < closing.date():
            out.append(Check(f"expired.{d.id}", BLOCKER, f"{x.title} expires too early", f"{d.filename} is valid till {_day(d.expiry_date)}. The tender closes on {_day(closing)}.", x.title, "Renew it and upload the new one.", _cite(x.source), [x.id]))
        elif days and d.expiry_date < until:
            out.append(Check(f"expiring.{d.id}", WARNING, f"{x.title} expires during evaluation", f"{d.filename} is valid till {_day(d.expiry_date)}. Bids stay open till {_day(until)}.", x.title, "Start the renewal now and keep the receipt.", _cite(x.source), [x.id]))
    return out


def _squash(name: str) -> str:
    n = re.sub(r"\bprivate\b", "pvt", re.sub(r"\blimited\b", "ltd", name.lower()))
    return re.sub(r"[^a-z0-9]+", "", re.sub(r"\bm\s*/\s*s\b\.?|\band\b", "", n))


def _identity(i: pk.Inputs, sources: dict, answers: dict, live: list[pk.Item]) -> list[Check]:
    """The same firm, PAN and GSTIN everywhere."""
    values = {**(sources.get("profile") or {}).get("values", {}), **{k: v for k, v in answers.items() if isinstance(v, str)}}
    pan, gstin = re.sub(r"\s", "", values.get("pan", "")).upper(), re.sub(r"\s", "", values.get("gstin", "")).upper()
    out: list[Check] = []
    fix = "Correct it in your company profile, then update the bid file."
    if pan and not _PAN.fullmatch(pan):
        out.append(Check("pan_format", BLOCKER, "PAN looks wrong", f"{pan} is not a valid PAN.", "Company details", fix))
    if gstin and not valid_gstin(gstin):
        out.append(Check("gstin_format", BLOCKER, "GSTIN looks wrong", f"{gstin} is not a valid GSTIN.", "Company details", fix))
    elif pan and gstin and gstin[2:12] != pan:
        out.append(Check("pan_gstin", BLOCKER, "PAN and GSTIN do not match", f"The GSTIN {gstin} belongs to PAN {gstin[2:12]}, but your PAN is {pan}.", "Company details", fix))
    held = {a["id"]: x for x in live for a in x.attachments}
    name = _squash(values.get("company_name", ""))
    for d in i.company_docs:
        x = held.get(str(d.id))
        text = (d.extracted_text or "").upper()
        if x is None or d.doc_type not in ("pan_card", "gst_cert", "msme_udyam"):
            continue
        for label, rx, mine in (("PAN", _PAN, pan), ("GSTIN", _GSTIN, gstin)):
            seen = set(rx.findall(text))
            if d.doc_type == ("pan_card" if label == "PAN" else "gst_cert") and mine and seen and mine not in seen:
                out.append(Check(f"identity.{label.lower()}", BLOCKER, f"{label} on {d.filename} is different", f"The document says {sorted(seen)[0]}. Your papers say {mine}.", x.title, "Use the right document, or correct your company profile.", item_ids=[x.id]))
        theirs = real((d.extracted_facts_jsonb or {}).get("company_name"))
        if theirs and name and _squash(theirs) != name and _squash(theirs) not in name and name not in _squash(theirs):
            out.append(Check(f"name.{d.id}", WARNING, f"Firm name on {d.filename} is different", f"It says \"{theirs}\". Your papers say \"{values.get('company_name')}\".", x.title,
                             "Use one name everywhere. If the firm changed its name, enclose the proof.", item_ids=[x.id]))
    return out if out or not (pan or gstin) else [Check("identity", OK, "Name, PAN and GSTIN agree")]


def _corrigenda(i: pk.Inputs, sources: dict, live: list[pk.Item], stale: list[str]) -> list[Check]:
    out: list[Check] = []
    names = [d.filename for d in i.documents if d.is_corrigendum]
    waiting = sum(getattr(c, "status", None) == "pending" for c in i.changes)
    if waiting:
        out.append(Check("corrigendum_pending", BLOCKER, f"{waiting} corrigendum change{'s' if waiting > 1 else ''} not accepted yet",
                         "Until you accept, the bid file uses the old dates, amounts and conditions.", "Changes", "Open Changes and accept or dismiss each one. Then press Update bid file."))
    if stale:
        out.append(Check("stale", BLOCKER, "The bid file is out of date", ". ".join(stale) + ".", "Bid file", "Press Update bid file. It is free and keeps your answers."))
    if names:
        text = " ".join(blocks_text(x.blocks) for x in live if x.id in ("cover_letter", "no_deviation") or x.kind == "form").lower()
        if all(n.lower() in text for n in names):
            out.append(Check("corrigendum", OK, "Corrigenda acknowledged in your covering letter"))
        elif "corrigend" in text or "addend" in text or "शुद्धि" in text or "શુદ્ધિ" in text:
            out.append(Check("corrigendum", WARNING, "Sign and enclose the corrigenda", _list(names), "Technical part", "Your letter accepts corrigenda in general. Many departments also want each one signed and uploaded."))
        else:
            out.append(Check("corrigendum", BLOCKER, "Corrigendum not acknowledged", _list(names), "Technical part", "Press Update bid file so the covering letter names it, and enclose a signed copy."))
    return out


def _price(sources: dict, price: dict, live: list[pk.Item]) -> list[Check]:
    item = next((x for x in live if x.kind == "price"), None)
    if item is None or item.files or item.signed_off:
        return []
    out: list[Check] = []
    if not price["complete"]:
        n = len(price["missing"])
        detail = f"{n} of {price['items']} items have no rate." if price["basis"] == "item" and n else "No price entered yet."
        out.append(Check("price", BLOCKER, "Your price is not complete", detail, "BOQ tab", "Enter it in the BOQ tab, or mark the price bid done if you fill it directly on the portal.", item_ids=["price-bid"]))
    if price["zero"]:
        out.append(Check("zero_rates", WARNING, f"{len(price['zero'])} item{'s' if len(price['zero']) > 1 else ''} priced at zero", "A zero usually means you do that item free of cost.", "BOQ tab", "Check that this is what you want.", item_ids=["price-bid"], basis=repr(price["zero"])))
    low = price.get("low_bid")
    if low:
        out.append(Check("low_bid", WARNING, "Your price is low", low["message"], "BOQ tab", "Keep your rate analysis ready." if low["level"] == "note" else "Read the tender's rule and arrange what it asks.", _cite(low.get("rule")), holds=False if low["level"] == "note" else None))
    unclear = pk.price_rules(sources).get("gst_unclear")
    if unclear:
        out.append(Check("gst", WARNING, "Check whether your rates include GST", "The tender says both.", "BOQ tab", "Read the clauses and ask the department if they do not agree.", _cite(unclear), ["price-bid"]))
    if price["complete"] and not out:
        out.append(Check("price", OK, "Price complete"))
    return out


def _allowed(ext: str, formats: list[str]) -> bool:
    same = {"jpeg": "jpg", "tiff": "tif", "xlsx": "xls", "docx": "doc"}
    return same.get(ext, ext) in {same.get(x, "doc" if "word" in x else "xls" if x == "excel" else x) for x in formats}


def _portal(sources: dict, live: list[pk.Item], covers: dict) -> list[Check]:
    """The tender's own upload limits first; where it is silent, what the common government portals refuse."""
    rules = (sources.get("rules") or {}).get("files") or {}
    out: list[Check] = []
    files = [(x, f) for x in live for f in x.files]
    big = rules.get("max_mb")
    for x, f in files:
        mb = (f["size"] or 0) / 1048576
        ext = f["filename"].rsplit(".", 1)[-1].lower() if "." in f["filename"] else ""
        if big and rules.get("scope") == "file" and mb > big:
            out.append(Check(f"file_size.{f['id']}", BLOCKER, "File too large", f"{f['filename']} is {mb:.1f} MB. The tender allows {big:g} MB.", x.title, "Scan at 100 to 150 dpi in black and white, or split it.", _cite(rules.get("cite")), [x.id]))
        elif rules.get("strict_mb") and mb > rules["strict_mb"]:
            out.append(Check(f"file_size.{f['id']}", WARNING, "File may be too large", f"{f['filename']} is {mb:.1f} MB. One line of the tender allows only {rules['strict_mb']:g} MB.", x.title, "Read which files that limit is for.", _cite(rules.get("strict_cite")), [x.id]))
        elif not big and mb > 20:
            out.append(Check(f"file_size.{f['id']}", WARNING, "Very large file", f"{f['filename']} is {mb:.1f} MB. The tender states no limit that we could find.", x.title, "Check the limit shown on the portal before you upload.", item_ids=[x.id]))
        if rules.get("pdf_only") and ext != "pdf" and x.kind != "price":
            out.append(Check(f"file_type.{f['id']}", BLOCKER, "File must be a PDF", f["filename"], x.title, "Save it as PDF and upload it again.", _cite(rules.get("pdf_cite")), [x.id]))
        elif rules.get("pdf_cite") and ext != "pdf" and x.kind != "price" and not _allowed(ext, rules.get("formats") or []):
            out.append(Check(f"file_type.{f['id']}", WARNING, "Check the file type", f"{f['filename']} is not a PDF. The tender speaks of PDF files.", x.title, "Save it as PDF to be safe.", _cite(rules.get("pdf_cite")), [x.id]))
        elif ext not in _PORTAL_TYPES:
            out.append(Check(f"file_type.{f['id']}", WARNING, "The portal may refuse this file type", f["filename"], x.title, "Government portals usually take PDF, XLS, JPG and RAR.", item_ids=[x.id]))
        if ext == "pdf" and f.get("pages") == 0:
            out.append(Check(f"file_unreadable.{f['id']}", BLOCKER, "File cannot be opened", f["filename"], x.title, "It is damaged or has a password. Save a clean copy and upload it again.", item_ids=[x.id]))
    whole, cite = (big, rules.get("cite")) if rules.get("scope") == "total" else (rules.get("total_mb"), rules.get("total_cite"))
    if whole:
        for no, c in covers.items():
            total = sum((f["size"] or 0) for x, f in files if x.cover == no) / 1048576
            if total > whole:
                out.append(Check(f"cover_size.{no}", BLOCKER, f"{c['name']}: files too large together", f"{total:.1f} MB. The tender allows {whole:g} MB.", c["name"], "Reduce the scan quality.", _cite(cite)))
    if files and not out:
        out.append(Check("files", OK, "Uploaded files are within the limits"))
    return out


def _signing(live: list[pk.Item]) -> list[Check]:
    to_sign = [x for x in live if x.blocks and not x.files and not x.signed_off and x.state == pk.READY]
    out = []
    if to_sign:
        out.append(Check("sign", WARNING, f"Sign and stamp {len(to_sign)} paper{'s' if len(to_sign) > 1 else ''}", _list([x.title for x in to_sign]), "Your papers",
                         "Print, sign, put the company seal and date, then upload the scans or mark them as signed. A bid with an unsigned paper is rejected.", item_ids=[x.id for x in to_sign], settle="I have signed them all", basis=_words(to_sign)))
    out.append(Check("dsc", WARNING, "Check your digital signature", "We cannot see your DSC from here.", "Portal", "Before the last day: check it is not expired, is Class 3 with signing and encryption, and is mapped to your portal login."))
    return out


def ready(checks: list[Check]) -> bool:
    return not any(c.severity == BLOCKER or c.holds for c in checks)


def legacy_findings(checks: list[Check]) -> list[dict]:
    """The older finding shape, used by the generated-documents list and earlier clients."""
    return [{"clause_ref": c.where or c.title, "issue": f"{c.title}. {c.detail}".strip(), "severity": "critical" if c.severity == BLOCKER else "warning", "resolution": c.how_to_fix}
            for c in checks if c.severity != OK and not c.settled]
