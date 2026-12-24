"""
Our standard papers, used only when the tender asks for one and gives no format of its own.

Each builder writes plain blocks through a Filler, so every missing fact becomes a marked blank. Nothing here says
that a paper has been signed, stamped, notarised or certified: those parts are left for the people who do it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable

from app.services.bidpack.blocks import from_markdown, heading, para, run, signature, table
from app.services.bidpack.fields import fy_label
from app.services.bidpack.fill import Filler
from app.services.bidpack.money import dec, group
from app.services.bidpack.works import last_completed_fy

LINE = "______________________"


@dataclass
class FormContext:
    """The tender facts a standard form prints."""
    corrigenda: list[str] = field(default_factory=list)       # names of the corrigenda read with this tender
    covers: int = 0
    emd_line: str = ""                                        # how the EMD is given, from the instruments ledger
    emd_parts: list[dict] = field(default_factory=list)       # the same as facts, for a letter in another language: mode, amount, ref, date, bank
    emd_claim: str | None = None                              # "mse" | "startup" | "exempt" when exemption is claimed
    turnover_years: int = 3
    period_years: str | None = None
    capacity: dict | None = None                              # {"multiplier": "2"} when the tender states the formula
    asks_net_worth: bool = False
    asks_solvency: bool = False
    stamp_paper: bool = False
    requirements: list[dict] = field(default_factory=list)    # [{"text", "ref"}] for the compliance sheet
    narrative: str = ""                                       # markdown for an AI-drafted section
    mse_quote: str = ""                                       # the tender's own words giving the exemption, when they are plain
    relief_as: str = "mse"                                    # who claims it: "mse" | "startup"
    startup_no: str = ""
    validity: dict | None = None                              # {"days", "since", "months"} as read in the tender
    debar_years: int | None = None                            # how far back the tender wants the statement on blacklisting


Builder = Callable[[Filler, FormContext], list[dict]]


# ── shared pieces ────────────────────────────────────────────────────

def _title(text: str, note: str = "") -> list[dict]:
    out = [heading(text, 1, "c")]
    if note:
        out.append(para(run(note, i=True), align="c"))
    return out


def _to(f: Filler) -> list[dict]:
    return [para("To,"), para([f.get("authority", multiline=True)])]


def _subject(f: Filler, what: str) -> list[dict]:
    return [para([run("Subject: ", b=True), run(what + " "), f.get("tender_title")]),
            para([run("Reference: Tender No. ", b=True), f.get("tender_ref")])]


def _sign(f: Filler, who: str = "Authorised signatory") -> list[dict]:
    left = [[run("Place: "), f.get("place")], [run(f"Date: {LINE}")], [run("Company seal:")]]
    right = [[run("For ", b=True), f.get("company_name", b=True)], [run("\n\n" + LINE)], [run(f"Signature of the {who.lower()}")],
             [run("Name: "), f.get("signatory_name")], [run("Designation: "), f.get("signatory_designation")]]
    rows = [[left[i] if i < len(left) else [], right[i]] for i in range(len(right))]
    return [para(""), signature(rows, [46, 54])]


def _particulars(f: Filler) -> dict:
    return table([[run("Name of the bidder", b=True), [f.get("company_name")]], [run("Name of work", b=True), [f.get("tender_title")]],
                  [run("Tender No.", b=True), [f.get("tender_ref")]]], header=False, widths=[28, 72])


def validity_phrase(f: Filler, c: FormContext) -> list[dict]:
    """The period, and from when it runs only in the tender's own terms. Neither is guessed."""
    if f.value("bid_validity_days"):
        stated = c.validity if c.validity and str(c.validity.get("days")) == f.value("bid_validity_days") else None
        since = f" from {stated['since']}" if stated and stated.get("since") else ""
        return [run("a period of "), f.get("bid_validity_days"), run(f" days{since}" + (", as stated in the tender" if stated else ""))]
    if c.validity and c.validity.get("months") and not c.validity.get("conflict"):
        since = f" from {c.validity['since']}" if c.validity.get("since") else ""
        return [run(f"a period of {c.validity['months']}{since}, as stated in the tender")]
    return [run("the period stipulated in the tender documents")]


# ── the forms ────────────────────────────────────────────────────────

def cover_letter(f: Filler, c: FormContext) -> list[dict]:
    points: list[list[dict]] = [
        [run("We have read the tender documents for the above work and submit our bid in accordance with them"
             + (f", in {c.covers} covers" if c.covers > 1 else "") + ".")],
    ]
    if c.corrigenda:
        points.append([run("We have taken into account the following corrigenda / addenda issued for this tender, and our bid is based on them: "
                           + "; ".join(c.corrigenda) + ".")])
    points.append([run("Our bid is valid for acceptance for "), *validity_phrase(f, c), run(".")])
    if c.emd_line:
        points.append([run(c.emd_line)])
    elif f.value("emd_amount"):
        points.append([run("The Earnest Money Deposit of Rs. "), f.get("emd_amount"), run(" is furnished by instrument / transaction No. "), f.get("emd_ref"),
                       run(" dated "), f.get("emd_date"), run(" of "), f.get("emd_bank"), run(".")])
    points.append([run("The papers enclosed are listed in the index. The statements and copies in this bid are true and can be verified from the originals.")])
    points.append([run("We authorise you to seek clarification on this bid from the undersigned.")])
    contact = [run("Phone: "), f.get("phone"), run("    Email: "), f.get("email")]
    return [*_title("COVERING LETTER"), para(f"Date: {LINE}", align="r"), *_to(f), *_subject(f, "Submission of bid for"), para("Dear Sir / Madam,"),
            *[para([run(f"{i}.  "), *p], align="j") for i, p in enumerate(points, 1)], para("Yours faithfully,"), *_sign(f),
            para([run("Address: "), f.get("registered_address")]), para(contact)]


def non_blacklisting(f: Filler, c: FormContext) -> list[dict]:
    note = "(On non-judicial stamp paper of the value applicable in your State, to be sworn before a Notary Public)" if c.stamp_paper else "(On the bidder's letterhead)"
    who = [run("I, "), f.get("signatory_name"), run(", son / daughter / wife of "), f.get("signatory_father"), run(", aged "), f.get("signatory_age"),
           run(" years, resident of "), f.get("signatory_address"), run(", do hereby solemnly affirm and state as follows:")]
    points = [
        [run("I am the authorised signatory of M/s "), f.get("company_name"), run(" (the \"Bidder\") and am competent to make this statement on its behalf.")],
        [run("The Bidder has not been debarred, blacklisted, or suspended by any Central or State Government department, public sector undertaking, autonomous body or "
             "local body " + (f"during the last {c.debar_years} year{'s' if c.debar_years > 1 else ''}, and no such order is in force" if c.debar_years else "") + (" " if c.debar_years else "")
             + "as on the date of submission of the bid for Tender No. "), f.get("tender_ref"), run(".")],
        [run("If this statement is found to be false, the tender inviting authority may reject the bid and take action as provided in the tender documents.")],
    ]
    out = [*_title("AFFIDAVIT / DECLARATION REGARDING NON-BLACKLISTING", note), _particulars(f), para(who, align="j"),
           *[para([run(f"{i}.  "), *p], align="j") for i, p in enumerate(points, 1)]]
    if not c.stamp_paper:
        return [*out, *_sign(f)]
    return [*out, para(run("DEPONENT", b=True), align="r"), para(run("VERIFICATION", b=True)),
            para([run("Verified at "), f.get("place"), run(f" on {LINE} that the contents of paragraphs 1 to 3 above are true to my knowledge and belief and that nothing material has been concealed.")], align="j"),
            para(run("DEPONENT", b=True), align="r"), para(run("(Space for the Notary's attestation, seal and register number)", i=True))]


def no_relative(f: Filler, c: FormContext) -> list[dict]:
    note = "(On non-judicial stamp paper of the value applicable in your State, to be sworn before a Notary Public)" if c.stamp_paper else "(On the bidder's letterhead)"
    points = [
        [run("I, "), f.get("signatory_name"), run(", am the authorised signatory of M/s "), f.get("company_name"), run(" (the \"Bidder\").")],
        [run("No near relative of the proprietor, any partner or any director of the Bidder is working in the office that invited this tender, in any post named in the tender conditions on near relatives.")],
        [run("We will inform the tender inviting authority at once if this changes before the work is completed.")],
    ]
    return [*_title("DECLARATION: NO NEAR RELATIVE IN THE DEPARTMENT", note), *_to(f), *_subject(f, "Declaration on near relatives for"),
            *[para([run(f"{i}.  "), *p], align="j") for i, p in enumerate(points, 1)], *_sign(f)]


def no_deviation(f: Filler, c: FormContext) -> list[dict]:
    points = [[run("We have read and understood the conditions of contract, the specifications, the drawings and every corrigendum / addendum published for this tender, and we accept them.")],
              [run("Our bid contains NO DEVIATIONS and no conditions. Any deviation found in our papers may be treated as withdrawn.")],
              [run("Our bid shall remain valid for acceptance for "), *validity_phrase(f, c), run(".")]]
    return [*_title("DECLARATION OF ACCEPTANCE OF TENDER CONDITIONS", "(On the bidder's letterhead)"), *_to(f), *_subject(f, "No-deviation declaration for"),
            *[para([run(f"{i}.  "), *p], align="j") for i, p in enumerate(points, 1)], *_sign(f)]


def turnover_years(f: Filler, count: int) -> list[int]:
    """The financial years (by ending year) a paper should cover: the last ones completed before the bid is due."""
    last = last_completed_fy(f.due)
    return [last - i for i in range(count)]


def turnover(f: Filler, c: FormContext) -> list[dict]:
    known = {int(t["year"]): t["value"] for t in f.profile.turnovers}
    years = turnover_years(f, c.turnover_years)
    values = [dec(f.answers.get(f"turnover.fy{y}")) or dec(known.get(y)) for y in years]
    rows: list[list[Any]] = [["No.", "Financial year", "Annual turnover (Rs.)"]]
    for i, y in enumerate(years, 1):
        rows.append([str(i), fy_label(y), [f.amount(f"turnover.fy{y}", known.get(y), f"Turnover for {fy_label(y)}, in rupees")]])
    if all(v is not None for v in values):
        rows.append(["", run("Average annual turnover", b=True), run(group(sum(v for v in values if v is not None) / len(values)), b=True)])
    out = [*_title("CERTIFICATE OF ANNUAL TURNOVER", "(To be issued on the letterhead of a practising Chartered Accountant, with UDIN)"),
           para([run("This is to certify that, as per the audited books of account produced before us, the annual turnover of M/s "), f.get("company_name"),
                 run(", having PAN "), f.get("pan"), run(" and its office at "), f.get("registered_address"), run(", is as follows:")], align="j"),
           table(rows, widths=[10, 40, 50])]
    extra = []
    if c.asks_net_worth:
        extra.append([run("Net worth as per the latest audited balance sheet: Rs. "), f.amount("net_worth", f.profile.net_worth, "Net worth, in rupees")])
    if c.asks_solvency:
        extra.append([run("Bank solvency (certificate enclosed separately): Rs. "), f.amount("solvency", f.profile.solvency, "Solvency amount, in rupees")])
    return [*out, *[para(e) for e in extra], para([run("This certificate is issued at the request of the bidder for Tender No. "), f.get("tender_ref"), run(".")]),
            para(""), signature(widths=[46, 54], rows=[
                [[run(f"Place: {LINE}")], [run("\n\n" + LINE)]], [[run(f"Date: {LINE}")], [run("Signature and seal of the Chartered Accountant")]],
                [[run(f"UDIN: {LINE}")], [run(f"Name: {LINE}")]], [[], [run(f"Membership No.: {LINE}")]], [[], [run(f"Firm Registration No.: {LINE}")]]])]


def similar_works(f: Filler, c: FormContext) -> list[dict]:
    header = ["No.", "Name of work", "Client", "Agreement / work order no.", "Value of work done (Rs.)", "Date of completion"]
    rows: list[list[Any]] = [header]
    for i, p in enumerate(f.works.completed, 1):
        done = f.work_value(p, "completed_on")
        if done.get("k") == "blank" and p.get("year"):
            done = {**done, "x": f"{p['year']}  {done['x']}"}
        rows.append([str(i), [f.work_value(p, "name")], [f.work_value(p, "client")], [f.work_value(p, "agreement_no")], [f.work_value(p, "value")], [done]])
    b = table(rows if len(rows) > 1 else [header, ["1", "", "", "", "", ""]], widths=[7, 32, 19, 15, 14, 13])
    return [*_title("STATEMENT OF SIMILAR WORKS COMPLETED"), _particulars(f), b if len(rows) > 1 else f.table(b), *_sign(f)]


def _commitments(f: Filler) -> Any:
    """The balance of running works. "Nil" is not believed while the profile lists a running work."""
    b = dec(f.profile.commitments)
    return None if b == 0 and f.works.in_hand else b


def works_in_hand(f: Filler, c: FormContext) -> list[dict]:
    header = ["No.", "Name of work", "Client", "Contract value (Rs.)", "Value still to be done (Rs.)", "Due date of completion"]
    return [*_title("STATEMENT OF WORKS IN HAND"), _particulars(f), f.table(table([header, ["1", "", "", "", "", ""]], widths=[7, 31, 19, 15, 15, 13]), "works in hand"),
            para([run("Total value of work still to be done: Rs. "), f.amount("commitments", _commitments(f), "Total value of works in hand still to be done, in rupees")]),
            para(f"Position as on (date): {LINE}"), *_sign(f)]


def bid_capacity(f: Filler, c: FormContext) -> list[dict]:
    count = int((c.capacity or {}).get("years") or 5)
    years = turnover_years(f, count)
    have = {int(t["year"]): dec(t["value"]) for t in f.profile.turnovers}
    known = [x for y in years if (x := dec(f.answers.get(f"turnover.fy{y}")) or have.get(y))]
    # "Highest" is certain only when every year of the period is known.
    a = dec(f.answers.get("capacity.a")) or (max(known) if len(known) == count else None)
    span = f"{fy_label(years[-1])} to {fy_label(years[0])}"
    n = dec(f.answers.get("capacity.n")) or dec(c.period_years)
    b = dec(f.answers.get("commitments")) if f.answers.get("commitments") not in (None, "") else _commitments(f)
    mult = dec((c.capacity or {}).get("multiplier"))
    rows: list[list[Any]] = [["Item", "Description", "Value"],
        ["A", f"Highest annual turnover in the last {count} financial years, {span} (Rs.)",
         [f.amount("capacity.a", a, f"Highest annual turnover from {span}, in rupees (your profile has {len(known)} of these {count} years)")]],
        ["N", "Period of completion of this work (years)", [run(f"{n.normalize():f}", k="fill") if n else f.get("capacity.n", "Period of completion of this work, in years")]],
        ["B", "Value of works in hand to be done during the period of this work (Rs.)", [f.amount("commitments", b, "Total value of works in hand still to be done, in rupees")]]]
    out = [*_title("BID CAPACITY STATEMENT"), _particulars(f)]
    if mult is None:
        return [*out, table(rows, widths=[10, 62, 28]), para([run("Available bid capacity: Rs. "), f.get("capacity.total", "Available bid capacity, in rupees")]), *_sign(f)]
    formula = f"{mult.normalize():f} x A x N - B"
    if a is not None and n is not None and b is not None:
        cap = (mult * a * n - b).quantize(Decimal(1))
        rows.append(["", run(f"Available bid capacity = {formula} (Rs.)", b=True), run(group(cap), b=True)])
    return [*out, para(f"Available bid capacity = {formula}, as stated in the tender."), table(rows, widths=[10, 62, 28]), *_sign(f)]


def machinery(f: Filler, c: FormContext) -> list[dict]:
    header = ["No.", "Equipment", "Capacity / make", "Quantity", "Owned / leased", "Condition"]
    blanks = table([header, ["1", "", "", "", "", ""]], widths=[7, 33, 18, 12, 15, 15])
    if f.profile.equipment and not isinstance(f.answers.get("machinery.t1"), list):
        rows: list[list[Any]] = [header]
        for i, e in enumerate(f.profile.equipment[:25], 1):
            k = f"equipment.{re.sub(r'[^a-z0-9]+', '-', e.lower())[:30].strip('-')}"
            rows.append([str(i), run(e, k="fill"), *[[f.get(f"{k}.{col}", f"{label} of {e[:40]}")] for col, label in
                                                     (("capacity", "Capacity or make"), ("qty", "Quantity"), ("owned", "Owned or leased"), ("condition", "Condition"))]])
        blanks = table(rows, widths=[7, 33, 18, 12, 15, 15])
    else:
        blanks = f.table(blanks)
    return [*_title("LIST OF PLANT AND MACHINERY"), _particulars(f), blanks, *_sign(f)]


def performance_report(f: Filler, c: FormContext) -> list[dict]:
    out: list[dict] = []
    works = [p for p in f.works.completed if p.get("status") != "substantial"][:3] or [None]
    for i, p in enumerate(works):
        if i:
            out.append({"t": "break"})
        def v(attr: str, q: dict | None = p) -> list[dict]:
            if q is None:
                return [run(LINE)]
            r = f.work_value(q, attr)
            return [run(LINE)] if r.get("k") == "blank" else [r]
        rows: list[list[Any]] = [
            ["Name of work", v("name")], ["Agreement no.", v("agreement_no")], ["Client", v("client")], ["Estimated / tendered cost (Rs.)", run(LINE)],
            ["Value of work done (Rs.)", v("value")], ["Date of start", v("start_date")], ["Stipulated date of completion", v("stipulated_completion")],
            ["Actual date of completion", v("completed_on")], ["Compensation levied for delay, if any", run(LINE)], ["Quality of work", run(LINE)],
            ["General behaviour and resourcefulness", run(LINE)]]
        out += [*_title("PERFORMANCE REPORT OF A COMPLETED WORK", "(To be filled and signed by the client's officer, not by the bidder)"),
                para([run("Name of the contractor: "), f.get("company_name")]), table(rows, header=False, widths=[42, 58]),
                para(""), para("Signature, name, designation and office seal of the client's officer", align="r"), para(f"Date: {LINE}")]
    return out


def authorisation(f: Filler, c: FormContext) -> list[dict]:
    if c.stamp_paper:
        body = [run("Know all persons by these presents that we, M/s "), f.get("company_name"), run(", having our office at "), f.get("registered_address"),
                run(", do hereby constitute and authorise "), f.get("signatory_name"), run(", "), f.get("signatory_designation"),
                run(", as our attorney to do, in our name and on our behalf, all acts necessary for our bid for the work named below, including signing and submitting the bid, "
                    "giving clarifications, and signing the contract if the work is awarded to us. We ratify all acts lawfully done by the attorney under this power.")]
        return [*_title("POWER OF ATTORNEY FOR SIGNING THE BID", "(Draft. To be executed on non-judicial stamp paper of the value applicable in your State and notarised)"),
                _particulars(f), para(body, align="j"),
                signature(widths=[50, 50], rows=[
                    [run("Given by"), run("Accepted by")], [run("\n\n" + LINE), run("\n\n" + LINE)],
                    [[f.get("authorised_by")], [run("Signature of the attorney")]], [run(f"Date: {LINE}"), [f.get("signatory_name")]]]),
                para(run("Witnesses", b=True)), para(f"1.  {LINE}{LINE}"), para(f"2.  {LINE}{LINE}"), para(run("(Space for the Notary's attestation)", i=True))]
    body = [run("We, M/s "), f.get("company_name"), run(", authorise "), f.get("signatory_name"), run(", "), f.get("signatory_designation"),
            run(", to sign and submit the bid for the above work, give clarifications and attend meetings on our behalf. The signature is attested below.")]
    return [*_title("LETTER OF AUTHORISATION", "(On the bidder's letterhead)"), para(f"Date: {LINE}", align="r"), *_to(f), *_subject(f, "Authorisation to sign the bid for"),
            para(body, align="j"), para([run("Specimen signature of "), f.get("signatory_name"), run(f": {LINE}")]), para(""), para("Yours faithfully,"),
            para([run("For ", b=True), f.get("company_name", b=True)]), para("\n" + LINE), para([f.get("authorised_by")]), para("Company seal:")]


def _startup_claim(f: Filler, c: FormContext) -> list[dict]:
    number = run(c.startup_no, k="fill") if c.startup_no else f.get("startup_no", "DPIIT startup recognition number")
    body = [run("We, M/s "), f.get("company_name"), run(", are a startup recognised by DPIIT under certificate No. "), number,
            run(". We request exemption from payment of the Earnest Money Deposit for this tender.")]
    out = [*_title("REQUEST FOR EMD EXEMPTION (RECOGNISED STARTUP)", "(On the bidder's letterhead)"), para(f"Date: {LINE}", align="r"), *_to(f),
           *_subject(f, "EMD exemption for"), para("Dear Sir / Madam,"), para(body, align="j")]
    if c.mse_quote:
        out += [para("The tender states:"), para(run(f"\"{c.mse_quote}\"", i=True), indent=1)]
    return [*out, para("A copy of our DPIIT recognition certificate is enclosed."), *_sign(f)]


def mse_claim(f: Filler, c: FormContext) -> list[dict]:
    if c.relief_as == "startup":
        return _startup_claim(f, c)
    kind = (f.profile.msme_category or "").capitalize()
    body = [run("We, M/s "), f.get("company_name"), run(f", are a {kind} enterprise registered under Udyam Registration No. " if kind in ("Micro", "Small") else ", hold Udyam Registration No. "),
            f.get("udyam_no"), run(". We request exemption from payment of the Earnest Money Deposit for this tender.")]
    out = [*_title("REQUEST FOR EMD EXEMPTION (MICRO / SMALL ENTERPRISE)", "(On the bidder's letterhead)"), para(f"Date: {LINE}", align="r"), *_to(f),
           *_subject(f, "EMD exemption for"), para("Dear Sir / Madam,"), para(body, align="j")]
    if c.mse_quote:
        out += [para("The tender states:"), para(run(f"\"{c.mse_quote}\"", i=True), indent=1)]
    return [*out, para("A copy of our Udyam registration certificate is enclosed."), *_sign(f)]


def jv_letter(f: Filler, c: FormContext) -> list[dict]:
    body = [run("We, M/s "), f.get("company_name"), run(" and M/s "), f.get("jv_partner"), run(" of "), f.get("jv_partner_address"),
            run(", intend to bid for the above work as a joint venture, and will enter into a joint venture agreement if the work is awarded to us.")]
    rows = [["Member", "Share (%)"], [[f.get("company_name")], [f.get("jv_lead_share")]], [[f.get("jv_partner")], [f.get("jv_partner_share")]]]
    return [*_title("LETTER OF INTENT TO FORM A JOINT VENTURE", "(Draft. Execute on stamp paper and notarise if the tender asks for it)"), *_to(f), *_subject(f, "Joint venture for"),
            para(body, align="j"), table(rows, widths=[70, 30]),
            para([run("The lead member, "), f.get("jv.lead", "Name of the lead member of the JV"), run(", is authorised to receive instructions and act for the joint venture. All members will be jointly and severally liable for the work.")], align="j"),
            signature(widths=[50, 50], rows=[
                [[run("For ", b=True), f.get("company_name", b=True)], [run("For ", b=True), f.get("jv_partner", b=True)]], [run("\n\n" + LINE), run("\n\n" + LINE)],
                [run("Authorised signatory, with seal"), run("Authorised signatory, with seal")], [run(f"Date: {LINE}"), run(f"Date: {LINE}")]])]


def compliance_sheet(f: Filler, c: FormContext) -> list[dict]:
    rows: list[list[Any]] = [["No.", "Tender requirement", "Tender reference", "Our response"]]
    for i, r in enumerate(c.requirements[:60], 1):
        rows.append([str(i), r["text"], r["ref"], [f.get("compliance.response", "Your response for every line, for example \"Complied\"")]])
    return [*_title("STATEMENT OF COMPLIANCE"), _particulars(f), table(rows, widths=[7, 55, 16, 22]), *_sign(f)]


def narrative(title: str) -> Builder:
    def build(f: Filler, c: FormContext) -> list[dict]:
        blocks = from_markdown(c.narrative, f.item)
        # The AI marks what it does not know; the user's answers replace those marks.
        for b in blocks:
            for cell in ([b["runs"]] if "runs" in b else [x for r in b["rows"] for x in r]):
                for r in cell:
                    if r.get("k") == "blank" and f.value(r["key"]):
                        r.update(x=f.value(r["key"]), k="fill")
        return [*_title(title), _particulars(f), *blocks, *_sign(f)]
    return build


# ── catalogue ────────────────────────────────────────────────────────

@dataclass(frozen=True)
class FormSpec:
    id: str
    title: str
    build: Builder
    asks: str | None            # a tender sentence that asks for it; None = decided by the planner
    kind: str = "technical"     # which cover
    third: str | None = None    # who fills it when not the bidder
    letterhead: bool = True
    ai: bool = False
    strict: bool = False            # contracts speak of it all the time: see asking.find


SPECS: list[FormSpec] = [
    FormSpec("cover_letter", "Covering letter", cover_letter, None),
    FormSpec("authorisation", "Authority to sign the bid", authorisation,
             r"मुख्तारनामा|अधिकार\s*-?\s*पत्र|power[\s-]+of[\s-]+attorney|letter\s+of\s+authori[sz]ation(?!\s+(?:from|of|by)\s+(?:the\s+)?(?:\w+\s+){0,2}(?:manufacturer|OEM|principal))|(?<!manufacturer )(?<!manufacturer's )(?<!manufacturers )(?<!OEM )authori[sz]ation\s+(?:letter(?!\s+(?:from|of|by)\s+(?:the\s+)?(?:\w+\s+){0,2}(?:manufacturer|OEM|principal))|for\s+signing)|board\s+resolution"),
    FormSpec("no_deviation", "Acceptance of conditions, no deviation", no_deviation,
             r"(?:no|nil|without\s+any|zero)[\s-]*deviation|unconditional\s+acceptance|accept(?:ance)?\s+(?:o[fn]\s+)?(?:all\s+)?(?:the\s+)?(?:(?:tender|commercial)\s+)?(?:terms|conditions)"),
    FormSpec("non_blacklisting", "Non-blacklisting declaration", non_blacklisting, r"(?:declar|undertak|affidavit|certif|self)[^.;]{0,160}(?:black\s*-?\s*list|debar)|\b(?:not|never|nor|no)\b[^.;]{0,60}(?:black\s*-?\s*list|debar)|(?:black\s*-?\s*list|debar)\w*[^.;]{0,80}(?:declaration|undertaking|affidavit|certificate)|ब्लैक\s*लिस्ट|काली\s+सूची"),
    FormSpec("no_relative", "Declaration: no near relative in the department", no_relative,
             r"(?:affidavit|declar\w+|undertak\w+|certificate|statement)[^.;]{0,140}(?:near\s+|close\s+|blood\s+)?relat(?:ives?|ions?)\b(?!\s+to\b)|no\s*-?\s*relation(?:ship)?\s+certificate|near\s+relat(?:ives?|ions?)[^.;]{0,120}(?:affidavit|declaration|undertaking|certificate)"),
    FormSpec("turnover", "Turnover certificate for your CA", turnover, r"turn\s*-?over|टर्नओवर|total\s+(?:\w+\s+)?value\s+of\s+(?:\w+\s+){0,4}works?\s+performed", third="ca", letterhead=False),
    FormSpec("similar_works", "Statement of similar works", similar_works, r"similar\s+(?:nature|works?|completed)|lists?\s+of\s+works?\s+executed|completed\s+(?:\w+\s+){0,2}works?|experience\s+(?:certificate|of\s+\w+\s+works?)|कार्य\s+(?:का\s+)?अनुभव|समान\s+(?:प्रकृति|कार्य)|समरूप\s+कार्य|पूर्ण\s+कि\S+\s+(?:गए\s+|गये\s+)?कार्य"),
    FormSpec("performance_report", "Client's performance report", performance_report, r"performance\s+report|report\s+from\s+the\s+client", third="client", letterhead=False),
    FormSpec("works_in_hand", "Works in hand", works_in_hand, r"works?\s+in\s+(?:hand|progress)|works?\b[^.;]{0,30}\bat\s+present\s+in\s+(?:their|his|my|our)\s+hands?|on-?\s?going\s+works?|existing\s+commitment|current\s+commitment|(?:चालू|प्रगतिरत|निर्माणाधीन)\s+कार्य|हाथ\s+में\s+\S*\s*कार्य"),
    FormSpec("bid_capacity", "Bid capacity statement", bid_capacity, r"bid(?:ding)?\s+capacity"),
    FormSpec("machinery", "Plant and machinery", machinery,
             r"(?:list|details?|statement|availability|deployment|owned|possess\w*)\b[^.]{0,50}(?:machinery|plant\b|equipment)|(?:machinery|equipment)[^.]{0,40}\b(?<!vendor )(?:list|details|proposed|deployed|owned)", strict=True),
    FormSpec("compliance_sheet", "Statement of compliance", compliance_sheet, r"technical\s+compliance|compliance\s+(?:sheet|statement|matrix)"),
    FormSpec("mse_claim", "EMD exemption request", mse_claim, None, kind="fee"),
    FormSpec("jv", "Joint venture letter of intent", jv_letter, None, letterhead=False),
    FormSpec("methodology", "Methodology and work plan", narrative("METHODOLOGY AND WORK PLAN"),
             r"\bmethodology\b(?!\s+(?:adopted\s+)?(?:for|of)\s+(?:calculat|comput|conduct|determin))|method\s+statement|work\s+(?:programme|program|plan)\b|execution\s+plan", ai=True, strict=True),
    FormSpec("quality_safety", "Quality and safety plan", narrative("QUALITY ASSURANCE AND SAFETY PLAN"),
             r"quality\s+(?:assurance|control)\s+(?:plan|programme|manual)|(?:health|safety)[^.]{0,30}\bplan\b|\bQA\s*/?\s*QC\s+plan", ai=True, strict=True),
]
SPEC = {s.id: s for s in SPECS}


@dataclass(frozen=True)
class PaperSpec:
    """A document the bidder already has and must enclose."""
    id: str
    title: str
    asks: str
    doc_types: tuple[str, ...] = ()
    kind: str = "technical"
    many: bool = False
    strict: bool = False    # contracts name it all the time: see asking.find


PAPERS: list[PaperSpec] = [
    PaperSpec("pan", "PAN card", r"\b(?-i:PAN)\b|\bpan\s+(?:card|no\b|number)|permanent\s+account\s+number|पैन\s*कार्ड", ("pan_card",)),
    PaperSpec("gst", "GST registration certificate", r"\bGST(?:IN)?\b(?!\s*R?\s*-?\s*(?:3B|1\b|return|clearance))[^.;]{0,40}(?:certificate|regist|regn|copy)|(?:copy|certificate|regist\w*|regn)[^.;]{0,30}\bGST(?!\s*R?\s*-?\s*(?:3B|1\b|return|clearance))|जीएसटी", ("gst_cert",)),
    PaperSpec("gst_return", "Latest GST returns", r"\bGSTR?\s*-?\s*(?:3B|1\b)|\bGST\b[^.;]{0,50}\b(?:returns?|clearance)\b|returns?\s+(?:of|for|under)\s+(?:the\s+)?GST"),
    PaperSpec("photographs", "Photographs of the owner, partners or directors", r"photographs?\s+of\s+(?:all\s+)?(?:the\s+)?(?:individual|owner|propriet|partner|director|bidder|tenderer)", strict=True),
    PaperSpec("constitution", "Firm registration, partnership deed or incorporation certificate",
              r"certificate\s+of\s+incorporation|incorporation\s+certificate|partnership\s+deed|(?:constitution|legal\s+status)\s+(?:of|/|and)|registration\s+of\s+(?:the\s+)?firm|firm\s+registration|memorandum\s+of\s+association", ("incorporation_cert",)),
    PaperSpec("udyam", "Udyam (MSME) certificate", r"उद्यम|\budyam\b|MSME\s+(?:registration|certificate)|\bMSEs?\b[^.]{0,60}certificate", ("msme_udyam",), kind="fee"),
    PaperSpec("startup", "DPIIT startup recognition certificate", r"\bDPIIT\b[^.;]{0,50}certificate|start\s*-?\s*up[^.;]{0,40}certificate", ("startup_cert",), kind="fee"),
    PaperSpec("balance_sheets", "Audited balance sheets and income tax returns", r"बैलेंस\s*शीट|आयकर\s+(?:विवरणी|रिटर्न)|balance\s+sheet|income[\s-]*tax\s+return|\b(?-i:ITRs?)\b|audited\s+(?:accounts|financial)", ("audited_balance_sheet",), many=True),
    PaperSpec("form_26as", "TDS certificates or Form 26AS", r"\b26\s*-?\s*AS\b|\b(?-i:TDS)\s+certificates?"),
    PaperSpec("credit_line", "Bank letter on credit facility or liquid assets", r"lines?\s*(?:\(s\)\s*)?of\s+credit|credit\s+(?:line|facilit\w+)|liquid\s+assets", strict=True),
    PaperSpec("solvency", "Bank solvency certificate", r"\bsolvency|शोधन\s*-?\s*क्षमता|सॉल्वेंसी", ("solvency_cert",)),
    PaperSpec("net_worth", "Net worth certificate", r"net\s*-?\s*worth\s+certificate|certificate[^.]{0,40}net\s*-?\s*worth", ("net_worth_cert",)),
    PaperSpec("completion", "Completion certificates of similar works", r"पूर्णता\s+प्रमाण|completion\s+certificate|certificate[^.]{0,40}(?:completed|completion|experience)|experience\s+certificate", ("completion_cert",), many=True),
    PaperSpec("work_orders", "Work orders of similar works", r"cop(?:y|ies)\s+of\s+(?:the\s+)?(?:work\s+order|LOA|letter\s+of\s+award|agreement)|work\s+orders?\s+(?:and|along|with|/)|(?:along\s*with|cop(?:y|ies)\s+of)\s+(?:the\s+)?(?:work\s+)?allotment\s+letters?", ("work_order",), many=True),
    PaperSpec("licence", "Contractor registration or licence", r"(?:registered\s+(?!post|drawing|office|letter)|enlisted|registration|enlistment|licen[cs]e)[^.;]{0,60}(?:contractor|class|(?-i:PWD|CPWD|MES)\b|electrical)|(?:contractor|electrical)[^.;]{0,30}(?:licen[cs]e|registration)|registration\s+no\.?\s+of\s+the\s+(?:tenderer|bidder)|cop(?:y|ies)\s+of\s+(?:the\s+)?registration\s*,|\b(?:valid|original)\s+registration\s+certificate(?!s?\s*(?:\(|(?:of|under|with|from|for)\b))", ("contractor_license",)),
    PaperSpec("shop_act", "Shop and Establishment registration", r"\bshops?\s+(?:act|(?:and|&)\s+establishments?)|gumasta"),
    PaperSpec("labour_licence", "Labour licence", r"labou?r\s+licen[cs]e", strict=True),
    PaperSpec("oem_letter", "Manufacturer's authorisation letter", r"(?:manufacturer|OEM|principal)s?[’']?s?\s+authori[sz]ation|authori[sz]ation[^.;]{0,30}\b(?:from|of|by)\s+(?:the\s+)?(?:\w+\s+){0,2}(?:manufacturer|OEM)|\bMAF\b"),
    PaperSpec("key_personnel", "Key staff: names, qualifications and experience", r"key\s+(?:personnel|staff|persons)|bio-?\s?data|curriculum\s+vitae|\bCVs?\s+of", strict=True),
    PaperSpec("litigation", "Litigation history or no-litigation declaration", r"litigation\s+(?:history|details|certificate|undertaking|declaration)|(?:no|details\s+of|pending|history\s+of)\s+(?:any\s+)?litigation", strict=True),
    PaperSpec("epf", "EPF and ESIC registration", r"ईपीएफ|भविष्य\s+निधि|\bE\.?\s?P\.?\s?F\b|\bE\.?\s?S\.?\s?I(?:\.?\s?C)?\b|\bP\.\s?F\.?\s|state\s+insurance|provident\s+fund", ("epf_esic",)),
    PaperSpec("iso", "ISO certificate", r"\bISO\s*[-:]?\s*(?:9001|14001|45001|18001|27001)", ("iso_cert",)),
    PaperSpec("integrity_pact", "Integrity Pact, in the department's own form", r"integrity\s+(?:pact|agreement)"),
    PaperSpec("mii", "Local content (Make in India) declaration", r"local\s+content|make\s+in\s+india"),
    PaperSpec("land_border", "Land border declaration", r"land\s+border"),
    PaperSpec("signed_tender", "Tender document signed on every page",
              r"(?<!forms of )(?<!form of )(?:tender|bid|NIT)\s+documents?(?!\s*\)\s*are\s+to\s+be\s+filled)[^.]{0,60}(?:duly\s+)?(?:signed|sealed|stamped)|(?:sign|stamp|seal)\w*[^.]{0,40}(?:each|every|all)\s+pages?\s+(?:of\s+)?[^.]{0,40}(?:tender|bid|NIT|RFP)\b"),
]
