"""
Clauses as ordinary Indian notices print them, with a company that plainly meets (E) or plainly fails (N) them. They
measure how often the check still decides: a rule that answers "check this yourself" to everything is safe and useless.
"""
from __future__ import annotations

from tests.golden_verdict.cases import CR, GST, PAN, Case, L, R_TURN, cert, fact, req, tender, turnover, work

F = lambda k, v, **p: fact("financial", k, num=v, payload=p or None)  # noqa: E731
_t = lambda text, v=None: req("Average annual turnover", text=text, value=v)  # noqa: E731
_w = lambda text: req("Similar work experience", "experience", text)  # noqa: E731
_c = lambda title, text, cat="legal": req(title, cat, text)  # noqa: E731
HIGH, LOW = turnover(y2026=9 * CR, y2025=8 * CR, y2024=7 * CR, y2023=7 * CR, y2022=7 * CR), turnover(y2026=CR, y2025=CR, y2024=CR, y2023=CR, y2022=CR)
BIG, SMALL = [work(9 * CR)], [work(2 * CR, date="2026-10-31")]
SOLV = [F("solvency_inr", 6 * CR, issued_on="2026-11-10")]
BUILDING = tender(title="Construction of hostel building at Nagpur")
HOSTEL = [work(9 * CR, name="Construction of school building at Wardha")]


def _pair(name, r, good, bad, t=None):
    return [Case(f"{name}, met", "E", [r], good, t), Case(f"{name}, short", "N", [r], bad, t)]


ORDINARY = [
    *_pair("turnover: CPWD", _t("Average annual financial turnover on construction works should be at least 50% of the estimated cost during the immediate last three consecutive "
           "financial years ending 31st March 2026."), HIGH, LOW),
    *_pair("turnover: CA certificate", _t("The bidder should have a minimum average annual turnover of Rs. 3.00 Crore during the last three financial years (2023-24, 2024-25 and 2025-26), "
           "duly certified by a Chartered Accountant with UDIN.", 3 * CR), HIGH, LOW),
    *_pair("turnover: 30 percent", _t("Average Annual financial turnover during the last 3 years, ending 31st March of the previous financial year, should be at least 30% of the estimated cost."), HIGH, LOW),
    *_pair("turnover: audited", _t("The bidder must have average annual turnover of not less than Rs. 400 lakhs in the last 3 (three) financial years as per audited balance sheets.", 4 * CR), HIGH, LOW),
    *_pair("turnover: words", _t("Average annual turnover shall not be less than Rs. 3,00,00,000/- (Rupees Three Crore only) in the preceding three financial years. Copies of audited balance "
           "sheets and profit and loss accounts shall be submitted.", 3 * CR), HIGH, LOW),
    *_pair("turnover: any one year", _t("Achieved in any one year a minimum financial turnover of Rs. 6 Crore during the last five years.", 6 * CR), HIGH, LOW),
    *_pair("turnover: total", _t("Total turnover of the bidder during the last three financial years should be minimum Rs. 15 crore.", 15 * CR), HIGH, LOW),
    *_pair("turnover: put together", req("Turnover", text="Turnover of Rs. 15 crore taken together for the last three financial years.", value=15 * CR), HIGH, LOW),
    *_pair("turnover: each year", _t("Annual turnover of the bidder in each of the last three financial years should be at least Rs. 5 crore.", 5 * CR), HIGH, LOW),
    *_pair("turnover: GeM", req("Minimum Average Annual Turnover of the bidder (For 3 Years)", text="Minimum Average Annual Turnover of the bidder (For 3 Years) 300 Lakh (s)", value=3 * CR), HIGH, LOW),
    *_pair("turnover: Hindi", req("औसत वार्षिक टर्नओवर", text="निविदाकार का विगत तीन वित्तीय वर्षों का औसत वार्षिक टर्नओवर न्यूनतम रु. 3.00 करोड़ होना चाहिए।", value=3 * CR), HIGH, LOW),
    *_pair("turnover: clause number", _t("4.2.1 The Bidder shall have an average annual turnover of Rs. 3 Crores or more over the last three completed financial years. Supporting documents to be "
           "uploaded as per Annexure-III.", 3 * CR), HIGH, LOW),
    *_pair("net worth: figure", req("Net worth", text="Net worth of the bidder as on 31.03.2026 should not be less than Rs. 2 Crore as per audited balance sheet, certified by the statutory auditor.",
           value=2 * CR), [F("net_worth", 3 * CR)], [F("net_worth", CR)]),
    *_pair("net worth: positive", req("Net worth", text="The net worth of the bidder shall be positive as per the latest audited balance sheet."), [F("net_worth", 3 * CR)], [F("net_worth", -CR)]),
    *_pair("solvency: bankers", req("Solvency", text="Solvency certificate of Rs. 4,00,00,000/- (Rupees Four Crore only) issued by a Nationalised or Scheduled Bank.", value=4 * CR), SOLV,
           [F("solvency_inr", CR)]),
    *_pair("solvency: six months", req("Solvency", text="Bank solvency certificate for a minimum of 40% of the estimated cost, not older than six months from the last date of submission of bid."),
           SOLV, [F("solvency_inr", 6 * CR, issued_on="2025-11-01")]),
    *_pair("solvency: one year", req("Solvency", text="Certificate of solvency for Rs. 4 crore from any scheduled commercial bank issued within one year of the date of submission of tender.", value=4 * CR),
           SOLV, [F("solvency_inr", 6 * CR, issued_on="2025-06-01")]),
    *_pair("working capital", req("Working capital", text="The bidder should have access to liquid assets and credit facilities of not less than Rs. 1 Crore, certified by the bank.", value=CR),
           [F("working_capital", 2 * CR)], [F("working_capital", 50 * L)]),
    *_pair("capacity: MoRTH", req("Bid capacity", text="Available bid capacity = (A x N x 2 - B), where A = maximum value of civil engineering works executed in any one year during the last five years, "
           "N = number of years prescribed for completion of the works for which bids are invited, B = value of existing commitments and on-going works to be completed during the next N years. "
           "The bid capacity should be more than the estimated cost."), [*HIGH, F("active_commitments_b", CR)], [*LOW, F("active_commitments_b", CR)]),
    *_pair("similar: CPWD ladder", _w("Experience of having successfully completed works during the last 7 years ending previous day of last date of submission of bids: Three similar works each of value "
           "not less than Rs. 400 lakhs, or two similar works each of value not less than Rs. 600 lakhs, or one similar work of value not less than Rs. 800 lakhs."), BIG, SMALL),
    *_pair("similar: percentages", _w("The bidder should have satisfactorily completed three similar works each costing not less than 40% of the estimated cost put to tender, or two similar works each costing "
           "not less than 60%, or one similar work costing not less than 80% of the estimated cost during the last seven years ending last day of the month previous to the one in which tenders are invited."),
           BIG, SMALL),
    *_pair("similar: one work", _w("The contractor must have completed at least one similar work of Rs. 8 crore during the last five years."), BIG, SMALL),
    *_pair("similar: road", _w("Bidder should have completed one similar work of road construction costing not less than Rs. 8 crore in the last 7 years. Completion certificate shall be enclosed."), BIG, SMALL),
    *_pair("similar: definition", _w("One similar completed work costing not less than Rs. 8 crore in the last 7 years. Similar work means construction of roads."), BIG, SMALL),
    *_pair("similar: definition list", _w("One similar completed work costing not less than Rs. 8 crore in the last 7 years. Similar work means construction of buildings, roads or bridges."), BIG, SMALL),
    *_pair("similar: government", _w("Experience of one similar work of value not less than Rs. 8 crore executed in Central / State Government departments or PSUs or autonomous bodies in the last 7 years."),
           BIG, SMALL),
    *_pair("similar: seven percent", _w("One similar work costing not less than 80% of the estimated cost in the last 7 years. The value of executed works shall be brought to current costing level by enhancing the "
           "actual value of work at simple rate of 7% per annum, calculated from the date of completion to the last date of receipt of bids."), BIG, SMALL),
    *_pair("similar: officer", _w("One similar work of Rs. 8 crore in last 7 years. Completion certificates issued by an officer not below the rank of Executive Engineer shall be submitted."), BIG, SMALL),
    *_pair("similar: building", _w("One similar work of building construction costing not less than Rs. 8 crore during the last 7 years."), HOSTEL,
           [work(2 * CR, name="Construction of school building at Wardha", date="2026-10-31")], BUILDING),
    *_pair("similar: Hindi", req("समान कार्य का अनुभव", "experience", "विगत 5 वर्षों में एक समान कार्य जिसकी लागत रु. 6 करोड़ से कम न हो, पूर्ण किया हो।"), BIG, SMALL),
    *_pair("ISO", _c("ISO certificate", "The bidder should possess valid ISO 9001:2015 certificate as on the last date of submission of bid.", "certificate"), [cert("ISO 9001:2015")],
           [cert("ISO 9001:2015", "2026-12-01")]),
    *_pair("class or above", _c("Registration", "The contractor should be registered in Class II or above with PWD Maharashtra."), [cert("PWD Maharashtra contractor registration Class II")],
           [cert("PWD Maharashtra contractor registration Class IV")]),
    *_pair("CPWD enlistment", _c("Enlistment", "Contractors enlisted with CPWD in Class I (Civil) are eligible to submit bids."), [cert("CPWD Class I Civil enlistment")],
           [cert("CPWD Class III Civil enlistment")]),
    *_pair("labour licence", _c("Labour licence", "Valid labour licence issued by the competent authority."), [cert("Labour licence")], [cert("Labour licence", "2026-12-01")]),
    Case("GST and PAN copies", "E", [_c("GST and PAN", "Self attested copies of GST registration certificate and PAN card shall be uploaded.", "document")], [GST, PAN]),
    Case("GST registration number", "E", [_c("GST", "The bidder must have a valid GST registration number (GSTIN).", "document")], [GST]),
    Case("EPF and ESIC", "E", [_c("EPF and ESIC", "The bidder shall be registered with EPFO and ESIC. Copy of registration certificates to be enclosed.", "certificate")],
         [fact("certification", "EPF registration"), fact("certification", "ESIC registration")]),
    Case("EMD by any mode", "E", [req("Earnest Money Deposit", text="EMD of Rs. 10,00,000/- shall be deposited in the form of Demand Draft, FDR or Bank Guarantee from a scheduled bank in favour of the Executive "
         "Engineer, PWD Division Nashik. Bids without EMD shall be summarily rejected.", value=10 * L)], [GST]),
    Case("EMD online and refund", "E", [req("EMD", text="Earnest money of Rs. 10 lakh to be paid online through net banking or RTGS/NEFT. EMD of unsuccessful bidders will be refunded within 30 days.",
         value=10 * L)], [GST]),
    Case("tender fee", "E", [req("Tender fee", text="Tender fee of Rs. 5,900/- (non-refundable) to be paid online.", value=5900)], [GST]),
    Case("no losses", "E", [req("Profitability", text="The bidder should not have incurred any loss in more than two years during the last five years ending 31st March 2026.")],
         [fact("financial", f"profit_fy{y}", payload={"year": y, "result": "profit"}) for y in range(2022, 2027)]),
    Case("joint venture not allowed", "E", [R_TURN, _c("Joint venture", "Joint ventures / consortium are not allowed.")], HIGH),
    Case("joint venture allowed with limit", "E", [R_TURN, _c("Joint venture", "Joint Venture is permitted with maximum of three partners. The lead partner shall hold at least 51% share.")], HIGH),
]


# Written after the rules were done, to see how they take wordings nobody tuned them for.
_PAPERS = [cert("CPWD Class II Civil enlistment"),cert("Electrical contractor licence Class A Maharashtra"),cert("Labour licence"),GST,PAN,cert("ISO 9001:2015")]
ok = lambda e, ti, ca, f, x, t=None: Case(x, e, [req(ti, ca, x)], f, t)  # noqa: E731
ORDINARY += [ok("E","Average Annual Turnover","financial",HIGH,x) for x in ("The average annual turnover of the bidder during the last 3 financial years should not be less than Rs. 3 Crores. (Audited balance sheets for the last three years to be submitted)",
"Bidder's average annual financial turnover for last three years ending 31.03.2026 must be Rs. 300 lakhs or above. CA certificate required.","Average Annual Turnover for last three financial years (FY 2023-24, FY 2024-25, FY 2025-26) : Rs. 3.00 Cr","Should have had average annual financial turnover of 30% of estimated cost put to tender during the last three years ending 31st March 2026, duly audited by CA. Year in which no turnover is shown would also be considered for working out the average.")]
ORDINARY += [ok("E","Experience of similar works","experience",BIG,x) for x in ("The bidder must have successfully completed at least one similar work of value not less than Rs. 8.00 Crore in the last seven years as on the last date of submission of bid. Work order and completion certificate to be submitted.","Three similar completed works costing not less than Rs. 4 crore each; OR two similar completed works costing not less than Rs. 5 crore each; OR one similar completed work costing not less than Rs. 8 crore during last 7 years ending 31.12.2026.","1 x 80%, 2 x 50% or 3 x 40% of the estimated cost in the last 7 years","(a) Three similar works each costing not less than 40% of the estimated cost or (b) Two similar works each costing not less than 50% of the estimated cost or (c) One similar work costing not less than 80% of the estimated cost. Period: last 7 years.","Similar work means any road work. Bidder should have completed one such similar work of Rs. 8 crore in the last 7 years.","Bidder should have completed one similar nature of work costing Rs. 8 crore in the last 7 years in any Central Government / State Government / PSU.")]
ORDINARY += [ok("E","Solvency","financial",SOLV,x) for x in ("Bank solvency certificate of minimum Rs. 4 Crore issued by any Nationalized Bank / Scheduled Bank, issued not earlier than 6 months from the date of submission.","The bidder should submit solvency certificate for 40% of the estimated cost from their banker.")]
ORDINARY += [ok("E","Documents","legal",_PAPERS + [fact("certification","EPF registration")],x) for x in ("Copy of valid GST registration certificate.","PAN card of the firm.","Scanned copy of PAN and GSTIN.","Valid ISO 9001 certificate.","The contractor should have valid electrical contractor licence of Class A issued by Government of Maharashtra.","Bidder must have EPF registration with EPFO under EPF Act 1952.","The bidder should have valid registration under GST and possess PAN.")]
CAP = [*HIGH,F("active_commitments_b",CR)]
ORDINARY += [ok("E","Average annual turnover","financial",HIGH,x) for x in ("Average Annual Financial Turnover of the bidder during the last three years ending 31/03/2026 shall be at least 30 percent of the estimated cost.","The tenderer shall have minimum average annual turnover of Rs. 3 crore in last 3 years. The turnover certificate shall be issued by a Chartered Accountant with UDIN number.","Bidder should have achieved a minimum annual turnover of Rs. 5 Crore in any one of the last five financial years.","Average annual turnover of last three financial years shall be minimum Rs. 300.00 Lakhs. Bids of bidders not meeting this criteria shall be rejected.")]
ORDINARY += [ok("E","Work experience","experience",BIG,x) for x in ("The bidder should have experience of completing one similar work of minimum value Rs. 8 crore in the last 7 (seven) years. Documentary evidence such as work order and completion certificate from the client is to be submitted.","Should have satisfactorily completed as a prime contractor at least one similar work of value not less than Rs. 800.00 lakhs in the last five years.","The bidder must have completed at least one work of road costing Rs. 8 crore or more in last seven financial years.","One similar completed work costing not less than the amount equal to 80% of the estimated cost during the last 7 years ending last day of month previous to the one in which applications are invited.")]
ORDINARY += [ok("E","Bid capacity","financial",CAP,x) for x in ("The bidder should have bid capacity equal to or more than the estimated cost of the work, calculated by the formula: Bid Capacity = [A x N x 2] - B.","Assessed Available Bid Capacity = (A*N*2.5 - B), where A = Maximum value of works executed in any one year during last five years (updated to current price level), N = Number of years prescribed for completion, B = Value of existing commitments at current price level.")]
ORDINARY += [ok("E","Net worth","financial",[F("net_worth",3*CR)],x) for x in ("Net worth of the bidder should be positive as on 31.03.2026.","The bidder should have a minimum net worth of Rs. 2 Crore as per last audited balance sheet. CA certificate to be enclosed.")]
ORDINARY += [ok("E","Statutory documents","legal",_PAPERS + [fact("certification","EPF registration"),fact("certification","ESIC registration")],x) for x in ("Valid PAN, GST registration certificate.","The bidder should be registered with GST and should have PAN.","EPF & ESIC registration certificates.","The bidder must be registered under GST Act and have valid GSTIN. Copy to be uploaded.","The contractor shall possess valid labour license under Contract Labour (Regulation and Abolition) Act, 1970.")]
ORDINARY += [ok("E","EMD","financial",[GST],x) for x in ("The bidder shall furnish EMD of Rs. 10 lakh in the form of an account payee demand draft, fixed deposit receipt, banker's cheque or bank guarantee from any commercial bank.","EMD: Rs. 10,00,000 (Rupees Ten Lakh only). EMD shall be valid for 45 days beyond the bid validity period.","Bid Security of Rs 10 lakh through online payment gateway only. No interest shall be paid on EMD.")]
ORDINARY += [ok("E","Tender fee","financial",[GST],"Cost of tender document Rs. 11,800/- (including GST 18%), non-refundable, to be paid through e-payment gateway.")]
