"""
(company, clause set) -> the verdict a careful tender consultant would give. The expected answers were written from
the clause text, before running the engine. E = eligible, N = not eligible, O = open (something is still to be settled).

Default tender: road work of Rs 10 Cr for 1 year, closing 15 Jan 2027, so the last finished financial year is 2025-26.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from types import SimpleNamespace as NS

CR, L = 1_00_00_000, 1_00_000


def req(title, category="financial", text=None, value=None, unit=None, mandatory=True, cite="verified"):
    return NS(id=uuid.uuid4(), title=title, category=category, numeric_value=value, unit=unit, exact_snippet=text or title,
              clause_ref="4.2", page_number=7, is_mandatory=mandatory, citation_status=cite)


def fact(cat, key, raw=None, num=None, payload=None, status="verified", until=None):
    return NS(id=uuid.uuid4(), fact_category=cat, fact_key=key, raw_value=raw, numeric_value=num, json_payload=payload,
              verification_status=status, valid_from=None, valid_until=until)


def turnover(**by_year):
    return [fact("turnover", f"turnover_fy{y[1:]}", num=v, payload={"year": int(y[1:])}) for y, v in by_year.items()]


def work(value, date="2024-06-30", name="Construction of CC road at Pune", client="PWD Pune", **p):
    d = {"client": client, **({"completion_date": date} if date else {}), **p}
    return fact("project", name, num=value, payload=d)


def cert(name, until="2028-01-31", **payload):
    return fact("certification", name, payload=payload or None, until=datetime.fromisoformat(until) if until else None)


def udyam(cat="Micro", activity="manufacturing"):
    return fact("registration", "udyam", f"UDYAM-MH-12-0000001 ({cat})", payload={"activity": activity})


def tender(title="Construction of cement concrete road at Nashik", kind="works", est=10 * CR, emd=10 * L, closing="2027-01-15", years=1,
           **summary):
    return NS(title=title, authority="PWD Maharashtra", estimated_value_inr=est, emd_inr=emd, contract_period_years=years, pbg_percent=5,
              closing_at=datetime.fromisoformat(closing) if closing else None, readiness_score=0,
              summary_jsonb={"procurement_kind": kind, "publish_date": "2026-12-20", **summary})


GST = fact("registration", "gstin", "27ABCDE1234F1Z5")
PAN = fact("registration", "pan", "ABCDE1234F")
T3 = dict(y2026=5 * CR, y2025=4 * CR, y2024=3 * CR)      # average 4 Cr

R_TURN = req("Average annual turnover", text="Average annual financial turnover during the last three years ending 31st March of the previous "
             "financial year should be at least Rs. 3 Crore.", value=3 * CR)
R_WORK = req("Similar work experience", "experience", "Experience of having successfully completed similar works during last 7 years ending last day "
             "of month previous to the one in which bids are invited: three similar completed works each costing not less than 40% of the estimated "
             "cost, or two similar completed works each costing not less than 50%, or one similar completed work costing not less than 80%.")
R_CAP = req("Bid capacity", text="Bidders who meet the minimum criteria will qualify only if their available bid capacity is more than the total bid "
            "value. Available bid capacity = (A x N x 2 - B).")
R_ISO = req("ISO 9001:2015 certificate", "certificate", "Bidder must hold a valid ISO 9001:2015 certificate.")
R_CLASS = req("Contractor registration", "legal", "Bidder must be registered with PWD Maharashtra in Class I-A or above.")
R_EMD = req("Earnest Money Deposit", text="EMD of Rs. 10,00,000 shall be paid online.", value=10 * L)
R_SOLV = req("Solvency certificate", text="Solvency certificate of Rs. 4 Crore from a scheduled bank, not older than 6 months.", value=4 * CR)


@dataclass
class Case:
    name: str
    expect: str                       # E | N | O
    reqs: list
    facts: list = field(default_factory=list)
    t: object = None
    passages: tuple = ()
    row: str | None = None            # expected status of the first row, where it matters
    pending: int = 0


CASES = [
    # turnover
    Case("turnover above", "E", [R_TURN], turnover(**T3)),
    Case("turnover exactly equal", "E", [R_TURN], turnover(y2026=3 * CR, y2025=3 * CR, y2024=3 * CR)),
    Case("turnover one rupee short", "N", [R_TURN], turnover(y2026=3 * CR, y2025=3 * CR, y2024=3 * CR - 3)),
    Case("turnover missing one year", "O", [R_TURN], turnover(y2026=9 * CR, y2025=9 * CR), row="MISSING"),
    Case("turnover from older years only", "O", [R_TURN], turnover(y2021=9 * CR, y2020=9 * CR, y2019=9 * CR), row="MISSING"),
    Case("high old year cannot lift the average", "N", [R_TURN], turnover(y2026=2 * CR, y2025=2 * CR, y2024=2 * CR, y2023=50 * CR)),
    Case("closing 2 April: the year just ended counts", "O", [R_TURN], turnover(y2026=9 * CR, y2025=9 * CR, y2024=9 * CR),
         tender(closing="2027-04-02", publish_date="2027-03-10"), row="MISSING"),
    Case("closing 30 March: running year does not count", "E", [R_TURN], turnover(**T3), tender(closing="2027-03-30", publish_date="2027-03-01")),
    Case("named years differ from the last three", "N", [req("Turnover", text="Average annual turnover of Rs. 3 Crore in the financial years 2021-22, "
         "2022-23 and 2023-24.", value=3 * CR)], turnover(y2024=2 * CR, y2023=2 * CR, y2022=2 * CR, y2025=30 * CR, y2026=30 * CR)),
    Case("turnover as a share of the cost, short", "N", [req("Turnover", text="Average annual turnover for the last 3 years shall not be less than 50% "
         "of the estimated cost.", value=50, unit="percent")], turnover(**T3)),
    Case("turnover as a share of the cost, enough", "E", [req("Turnover", text="Average annual turnover for the last 3 years shall not be less than "
         "30% of the estimated cost.", value=30, unit="percent")], turnover(**T3)),
    Case("turnover without any figure", "O", [req("Average annual turnover", text="Bidder shall have adequate average annual turnover.")], turnover(**T3)),
    Case("every year, not the average", "N", [req("Turnover", text="Annual turnover of at least Rs. 4 Crore in each of the last three financial years.",
         value=4 * CR)], turnover(**T3)),
    Case("turnover and net worth in one clause", "N", [req("Financial capacity", text="Average annual turnover of Rs. 3 Crore in the last three financial "
         "years. Net worth shall be not less than Rs. 2 Crore.", value=3 * CR)], [*turnover(**T3), fact("financial", "net_worth", num=1 * CR)]),
    Case("turnover met, net worth clause not answered", "O", [req("Financial capacity", text="Average annual turnover of Rs. 3 Crore in the last three "
         "financial years. Net worth shall be not less than Rs. 2 Crore.", value=3 * CR)], turnover(**T3)),
    Case("turnover not confirmed yet", "O", [R_TURN], [fact(f.fact_category, f.fact_key, num=f.numeric_value, payload=f.json_payload,
         status="needs_confirmation") for f in turnover(**T3)], row="NEEDS_REVIEW"),
    Case("turnover quote not found in the tender", "O", [req("Turnover", text="Average annual turnover of Rs. 3 Crore in the last three years.",
         value=3 * CR, cite="unverified")], turnover(**T3)),

    # similar work
    Case("one work at exactly 80 percent", "E", [R_WORK], [work(8 * CR)]),
    Case("one work clearly under 80 percent", "N", [R_WORK], [work(7.5 * CR, date="2026-10-31")]),
    Case("one work a rupee under, tender silent on price rise", "N", [R_WORK], [work(8 * CR - 1, date="2026-10-31")]),
    Case("two works at 50 percent", "E", [R_WORK], [work(5 * CR), work(5 * CR, name="CC road at Satara")]),
    Case("two works at 45 percent", "N", [R_WORK], [work(4.5 * CR, date="2026-08-31"), work(4.5 * CR, date="2026-09-30", name="CC road at Satara")]),
    Case("three works at 40 percent", "E", [R_WORK], [work(4 * CR, name=f"CC road part {i}") for i in "ABC"]),
    Case("work finished eight years ago", "N", [R_WORK], [work(20 * CR, date="2018-10-31")]),
    Case("work finished on the last day of the period", "E", [R_WORK], [work(9 * CR, date="2026-11-30")]),
    Case("work finished on the first day of the period", "E", [R_WORK], [work(9 * CR, date="2019-12-01")]),
    Case("work finished one day before the period", "N", [R_WORK], [work(9 * CR, date="2019-11-30")]),
    Case("only the year is known, at the edge", "O", [R_WORK], [work(9 * CR, date=None, completion_year=2019)]),
    Case("completion date not known", "O", [R_WORK], [work(9 * CR, date=None)]),
    Case("work is still running", "N", [R_WORK], [work(20 * CR, completion_status="ongoing")]),
    Case("work of another kind", "O", [R_WORK], [work(20 * CR, name="Supply of office computers", client="NIC department")]),
    Case("building work for a road tender", "O", [R_WORK], [work(20 * CR, name="Construction of hostel building")]),
    Case("work of unknown kind", "O", [R_WORK], [work(20 * CR, name="Package 7 for M/s Sharma")]),
    Case("joint venture work, our share is too small", "O", [R_WORK], [work(20 * CR, role="jv")]),
    Case("joint venture work, share-adjusted value short", "O", [R_WORK], [work(12 * CR, role="jv", share_pct=40)]),
    Case("joint venture work, share-adjusted value enough", "E", [R_WORK], [work(20 * CR, role="jv", share_pct=60)]),
    Case("subcontract, tender silent", "O", [R_WORK], [work(20 * CR, role="subcontract")]),
    Case("subcontract, tender refuses", "N", [R_WORK], [work(20 * CR, role="subcontract")],
         passages=("Experience as a sub-contractor shall not be considered.",)),
    Case("old value raised at 7 percent when the tender says so", "E", [req("Similar work", "experience", "One similar completed work of value not less "
         "than 80% of the estimated cost in the last 7 years. The value of works shall be brought to current costing level by enhancing at simple rate "
         "of 7% per annum.")], [work(7 * CR, date="2023-12-31")]),
    Case("old value short, tender silent on price rise", "N", [R_WORK], [work(7 * CR, date="2023-12-31")]),
    Case("rupee figures beat percentages of cost", "N", [req("Similar work", "experience", "One work >= Rs 38.88 Cr (80%) / two >= Rs 24.30 Cr (50%) / "
         "three >= Rs 19.44 Cr (40%) of similar nature in the last 7 years.")], [work(18 * CR, date="2026-06-30")], tender(est=48.6 * CR)),
    Case("rupee figures met", "E", [req("Similar work", "experience", "One work >= Rs 38.88 Cr (80%) / two >= Rs 24.30 Cr (50%) / three >= Rs 19.44 Cr "
         "(40%) of similar nature in the last 7 years.")], [work(39 * CR)], tender(est=48.6 * CR)),
    Case("clause gives no value", "O", [req("Similar work", "experience", "Bidder should have experience of similar work.")], [work(50 * CR)]),
    Case("size in km also asked", "O", [req("Similar work", "experience", "One similar completed work of 12 km road costing at least Rs. 8 Crore in the "
         "last 7 years.")], [work(9 * CR)]),
    Case("no works listed", "O", [R_WORK], turnover(**T3), row="MISSING"),

    # bid capacity
    Case("capacity enough by the tender's formula", "E", [R_CAP], [*turnover(y2026=8 * CR), fact("financial", "active_commitments_b", num=2 * CR)]),
    Case("capacity short", "N", [R_CAP], [*turnover(y2026=5 * CR, y2025=5 * CR, y2024=5 * CR, y2023=5 * CR, y2022=5 * CR),
         fact("financial", "active_commitments_b", num=2 * CR)]),
    Case("capacity: works in hand not known", "O", [R_CAP], turnover(y2026=20 * CR), row="MISSING"),
    Case("capacity: multiplier in the clause is 1.5", "N", [req("Bid capacity", text="Available bid capacity = A x N x 1.5 - B, evaluated over the last "
         "five years.")], [*turnover(y2026=6 * CR, y2025=6 * CR, y2024=6 * CR, y2023=6 * CR, y2022=6 * CR),
         fact("financial", "active_commitments_b", num=0, payload={"stated": True})]),
    Case("no capacity clause: low capacity must not fail the bid", "E", [R_TURN], [*turnover(y2026=3 * CR, y2025=3 * CR, y2024=3 * CR),
         fact("financial", "active_commitments_b", num=50 * CR)]),

    # certificates and registrations
    Case("ISO 9001 held", "E", [R_ISO], [cert("ISO 9001:2015")]),
    Case("ISO 9001 does not cover ISO 14001", "O", [req("ISO 14001 certificate", "certificate", "Valid ISO 14001:2015 certificate.")],
         [cert("ISO 9001:2015")], row="MISSING"),
    Case("ISO valid up to the closing day", "E", [R_ISO], [cert("ISO 9001:2015", "2027-01-15")]),
    Case("ISO expired the day before closing", "N", [R_ISO], [cert("ISO 9001:2015", "2027-01-14")]),
    Case("ISO without an expiry date", "O", [R_ISO], [cert("ISO 9001:2015", None)]),
    Case("both ISO standards asked, one held", "O", [req("ISO certificates", "certificate", "Bidder must hold ISO 9001 and ISO 45001 certificates.")],
         [cert("ISO 9001:2015")], row="MISSING"),
    Case("contractor class lower than asked", "N", [R_CLASS], [cert("PWD Maharashtra contractor registration Class III")]),
    Case("contractor class higher than asked", "E", [req("Contractor registration", "legal", "Bidder must be registered with PWD Maharashtra in Class II "
         "or above.")], [cert("PWD Maharashtra contractor registration Class I")]),
    Case("registered with another department", "O", [R_CLASS], [cert("CPWD contractor registration Class I")]),
    Case("GST and PAN", "E", [req("GST registration and PAN", "legal")], [GST, PAN]),
    Case("GST held, PAN missing", "O", [req("GST registration and PAN", "legal")], [GST], row="MISSING"),
    Case("solvency fresh and enough", "E", [R_SOLV], [fact("financial", "solvency_inr", num=4 * CR, payload={"issued_on": "2026-11-01"})]),
    Case("solvency too old", "N", [R_SOLV], [fact("financial", "solvency_inr", num=9 * CR, payload={"issued_on": "2026-01-10"})]),
    Case("solvency date unknown", "O", [R_SOLV], [fact("financial", "solvency_inr", num=9 * CR)]),

    # EMD and MSE
    Case("EMD to be paid is not a bar", "E", [R_EMD], [GST]),
    Case("works tender silent on MSE", "O", [R_EMD], [udyam()], row="NEEDS_REVIEW"),
    Case("works tender grants MSE", "E", [R_EMD], [udyam()], passages=("MSEs registered on Udyam are exempted from payment of EMD.",),
         row="EXEMPTION_AVAILABLE"),
    Case("tender denies MSE", "E", [R_EMD], [udyam()], passages=("EMD exemption not applicable for works / MSEs not exempted.",), row="COMPLIANT"),
    Case("goods tender, small manufacturer", "E", [R_EMD], [udyam("Small")], tender("Supply of LED street lights", "goods"), row="EXEMPTION_AVAILABLE"),
    Case("goods tender, trader", "E", [R_EMD], [udyam("Small", "trading")], tender("Supply of LED street lights", "goods"), row="COMPLIANT"),
    Case("goods tender, tender denies MSE", "E", [R_EMD], [udyam("Small")], tender("Supply of LED street lights", "goods"),
         passages=("No exemption from EMD shall be allowed to any bidder.",), row="COMPLIANT"),
    Case("goods tender, medium enterprise", "E", [R_EMD], [udyam("Medium")], tender("Supply of LED street lights", "goods"), row="COMPLIANT"),

    # what no paper can answer
    Case("declaration is never passed silently", "O", [req("Not blacklisted", "legal", "Bidder should not have been blacklisted or debarred by any "
         "government department.")], [GST, PAN]),
    Case("unknown condition is never passed silently", "O", [req("Site visit certificate", "other", "Bidder shall submit a site visit certificate signed "
         "by the engineer.")], [GST, PAN]),
    Case("manufacturer's letter", "O", [req("OEM authorisation", "technical", "Manufacturer's Authorisation Form (MAF) from the OEM is mandatory.")], [GST]),
    Case("one open row among many met rows", "O", [R_TURN, R_WORK, R_EMD, req("GST registration", "legal"), req("Hot mix plant", "technical",
         "Bidder must own a hot mix plant of 60 TPH.")], [*turnover(**T3), work(9 * CR), GST, PAN]),
    Case("everything met", "E", [R_TURN, R_WORK, R_CAP, R_EMD, R_ISO, req("GST registration", "legal")], [*turnover(y2026=8 * CR, y2025=7 * CR, y2024=6 * CR),
         work(9 * CR), GST, PAN, cert("ISO 9001:2015"), fact("financial", "active_commitments_b", num=1 * CR)]),
    Case("optional condition not met", "E", [R_TURN, req("ISO 14001 certificate", "certificate", "ISO 14001 certificate is desirable.", mandatory=False)],
         turnover(**T3)),
    Case("joint venture terms do not bind a sole bidder", "E", [R_TURN, req("Joint venture", "legal", "In case of joint venture the lead partner shall "
         "meet 60% of the turnover.")], turnover(**T3)),

    # two conditions in one sentence, or a condition hidden behind an easy one
    Case("higher of two figures decides", "O", [req("Turnover", text="Average annual turnover shall be at least 30% of the estimated cost or Rs. 5 Crore "
         "whichever is higher during last 3 years.")], turnover(**T3)),
    Case("turnover only from road works", "O", [req("Turnover", text="Average annual turnover from road works in the last three years shall be Rs. 3 "
         "Crore.")], turnover(**T3)),
    Case("Hindi turnover clause", "E", [req("औसत वार्षिक टर्नओवर", text="विगत तीन वर्षों में औसत वार्षिक टर्नओवर रु. 3 करोड़ होना चाहिए")], turnover(**T3)),
    Case("must be a manufacturer, only GST held", "O", [req("Eligibility", "technical", "Bidder must be a manufacturer of the offered item with GST "
         "registration.")], [GST]),
    Case("PAN held, tax returns also asked", "O", [req("PAN and ITR", "legal", "Copy of PAN and Income Tax Returns of last three years.")], [GST, PAN]),
    Case("company must be five years old", "O", [req("Registered company", "legal", "Bidder should be a registered company for at least 5 years with GST "
         "registration.")], [GST, PAN]),
    Case("similar work means bridges, road held", "N", [R_WORK], [work(9 * CR)], passages=("Similar work means construction of RCC bridges.",)),
    Case("special technique not shown", "O", [req("Similar work", "experience", "One completed work of Pavement Quality Concrete (PQC) of Rs. 8 Crore in "
         "last 7 years.")], [work(9 * CR)]),
    Case("government works only, private client", "O", [req("Similar work", "experience", "One similar work costing Rs. 8 Crore in last 7 years in Central "
         "or State Government departments.")], [work(9 * CR, client="ABC Builders Pvt Ltd")]),
    Case("work met but five years' experience also asked", "O", [req("Experience", "experience", "Bidder must have 5 years experience and one similar "
         "completed work of Rs. 8 Crore in the last 7 years.")], [work(9 * CR)]),
    Case("civil class asked, electrical class held", "O", [req("Registration", "legal", "Bidder shall be enlisted in Class-I (B&R) with CPWD.")],
         [cert("CPWD Class I (Electrical)")]),
    Case("net worth in each of three years", "O", [req("Net worth", text="Net worth of Rs. 2 Crore, positive in each of the last 3 years.")],
         [fact("financial", "net_worth", num=4 * CR)]),
    Case("state PWD class one step lower", "N", [req("Registration", "legal", "Bidder shall be enlisted in Class AA with PWD Rajasthan.")],
         [cert("PWD Rajasthan Class A")]),

    Case("solvency certificate older than the notice", "N", [req("Solvency certificate", text="Solvency certificate of Rs. 4 crore issued after publication of this "
         "notice.")], [fact("financial", "solvency_inr", num=6 * CR, payload={"issued_on": "2026-11-10"})]),

    # what was not read
    Case("pages that could not be read", "O", [R_TURN], turnover(**T3), tender(read_coverage={"pages_total": 90, "pages_read": 84, "pages_scanned": 10,
         "pages_unreadable": 6})),
    Case("every page read", "E", [R_TURN], turnover(**T3), tender(read_coverage={"pages_total": 90, "pages_read": 90, "pages_scanned": 10,
         "pages_unreadable": 0})),
    Case("no conditions found", "O", [], turnover(**T3)),
    Case("extraction failed", "O", [R_TURN], turnover(**T3), tender(extraction_failed=True)),
    Case("corrigendum waiting", "O", [R_TURN], turnover(**T3), pending=2),
    Case("closing date unknown", "O", [R_TURN], turnover(**T3), tender(closing=None)),
    Case("unread pages do not hide a failure", "N", [R_TURN], turnover(y2026=CR, y2025=CR, y2024=CR), tender(read_coverage={"pages_total": 9,
         "pages_read": 8, "pages_unreadable": 1})),
]
