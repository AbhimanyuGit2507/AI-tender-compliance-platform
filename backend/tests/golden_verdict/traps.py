"""
Clauses with a condition the rules do not read, beside one they do. The company meets the part that is read, so the
answer must be open: never "eligible". ALTERNATIVES are the reverse: the company falls short of the figure, but the
clause leaves another way in, so the answer must never be "not eligible".
"""
from __future__ import annotations

from tests.golden_verdict.cases import CR, GST, PAN, Case, R_EMD, R_TURN, cert, fact, req, turnover, udyam, work
from tests.golden_verdict.ordinary import BIG, BUILDING, F, HIGH, HOSTEL, LOW, SOLV, _PAPERS

PWD1 = [cert("PWD Maharashtra contractor registration Class I")]
ISO = [cert("ISO 9001:2015")]


def _open(kind, title, category, facts, texts, t=None):
    return [Case(f"{kind}: {x[:70]}", "O", [req(title, category, x)], facts, t) for x in texts]


_ONE = "One similar work of value not less than Rs. 8 crore completed in the last 7 years"
TRAPS = [
    *_open("work", "Similar work experience", "experience", BIG, [
        f"{_ONE}, out of which at least 25% should be in tribal areas.",
        f"{_ONE} on a live railway track.",
        f"{_ONE}, on turnkey basis.",
        f"{_ONE} for a municipal council with population above 5 lakh.",
        f"{_ONE} and maintained for two years thereafter.",
        f"{_ONE}, completed within the stipulated time without levy of compensation.",
        f"{_ONE} in snow bound areas.",
        f"{_ONE} at an altitude of 2000 m.",
        f"{_ONE}. The work must include drains on both sides.",
        f"{_ONE}, comprising of paver laying by sensor paver.",
        f"{_ONE}. Bidder should also have laid 10000 cum of concrete in a single month.",
        f"{_ONE}, carriageway four lane.",
        f"{_ONE} outside India.",
        f"{_ONE} in the same district.",
        f"{_ONE} and one similar work in progress.",
        f"{_ONE}. Works done as a joint venture member or for own use are to be ignored, and the work shall be in coastal zone.",
        f"{_ONE} by the bidder in its own name and not by its predecessor, with completion report from a third party inspection agency.",
        f"{_ONE} having a flyover component.",
        f"{_ONE} for NHAI.",
        "One similar work of 80% of the estimated cost plus three similar works of 40% of the estimated cost in the last 7 years.",
        "Bidder must have completed both of the following in the last 7 years: one similar work of 80% of estimated cost; two similar works of 50% of estimated cost.",
        "One similar work of Rs. 8 crore finished in the last 7 years, of which not more than half was given on sublet.",
    ]),
    Case("work: two of the same value where three are asked in one clause", "O", [req("Similar work", "experience", f"{_ONE} together with one overhead tank work.")], BIG),
    *_open("works", "Similar work experience", "experience", [work(9 * CR, name=f"CC road part {i}") for i in "ABC"], [
        "Two similar works each of value not less than Rs. 4 crore in the last 7 years, both for the same client.",
        "Three similar works of Rs. 8 crore, spread over three different states, in the last 7 years."]),
    Case("work: definition elsewhere asks for a runway", "O", [req("Similar work", "experience", f"{_ONE}.")], BIG,
         passages=("Similar work means recarpeting of runways and taxi tracks at operational airfields.",)),
    Case("work: definition worded another way", "O", [req("Similar work", "experience", f"{_ONE}.")], BIG,
         passages=("For this tender, works of similar nature shall be understood as rigid pavements on expressways.",)),
    *_open("building", "Similar work experience", "experience", HOSTEL, [
        f"{_ONE} of green rated building.", f"{_ONE} of building with two basements.", f"{_ONE} of building with built up area of 5000 sq m.",
        f"{_ONE} of building with lifts and central air conditioning.", f"{_ONE} of ground plus six building.", f"{_ONE} of laboratory building."], BUILDING),
    *_open("turnover", "Average annual turnover", "financial", HIGH, [
        "Average annual turnover of Rs. 3 crore in the last three financial years from government contracts alone.",
        "Average annual turnover of Rs. 3 crore in the last three financial years, with at least 60% earned in Bihar.",
        "Average annual turnover of Rs. 3 crore in the last three financial years with an increasing trend.",
        "Average annual turnover of Rs. 3 crore in the last three financial years, net of trading income.",
        "Average annual turnover of Rs. 3 crore in the last three financial years and an unexecuted order book of Rs. 5 crore.",
        "Average annual turnover of Rs. 3 crore in the last three financial years; the bidder shall not have been referred to NCLT.",
        "Average annual turnover of Rs. 3 crore in the last three financial years with a current ratio of 1.2.",
        "Average annual turnover of Rs. 3 crore in the last three financial years in the business of road signage.",
        "Average annual turnover of Rs. 3 crore in the last three financial years of the manufacturer.",
        "Average annual turnover of Rs. 3 crore per package in the last three financial years for bidders quoting for two packages.",
        "Average annual turnover of Rs. 3 crore in the last three calendar years.",
        "The bidder shall have average annual turnover of Rs. 3 crore in the last three financial years and fixed assets of Rs. 2 crore."]),
    *_open("solvency", "Solvency certificate", "financial", SOLV, [
        "Solvency certificate of Rs. 4 crore issued by State Bank of India only.",
        "Solvency certificate of Rs. 4 crore issued by the District Collector.",
        "Solvency certificate of Rs. 4 crore issued after publication of this notice.",
        "Solvency certificate of Rs. 4 crore specifically mentioning this tender.",
        "Solvency certificate of Rs. 4 crore from a bank branch in Lucknow.",
        "Solvency certificate of Rs. 4 crore valid till completion of the work.",
        "Solvency certificate of Rs. 4 crore obtained not before the date of the pre-bid meeting."]),
    *_open("net worth", "Net worth", "financial", [F("net_worth", 5 * CR)], [
        "Net worth of Rs. 2 crore excluding revaluation reserves.", "Net worth of Rs. 2 crore, and it must have grown year on year.",
        "Positive net worth for the preceding five years.", "Net worth of Rs. 2 crore after deducting contingent liabilities.",
        "Net worth not less than 50% of the paid up equity.", "Net worth of Rs. 2 crore with debt equity ratio within 2:1."]),
    *_open("certificate", "ISO certificate", "certificate", ISO, [
        "ISO 9001:2015 certificate from a NABCB accredited body.", "ISO 9001:2015 certificate held for the last three years.", "ISO 9001:2015 certificate covering the works at Nashik plant.",
        "ISO 9001:2015 certificate valid for the full duration of the job.", "ISO 9001:2015 certificate in the field of highway maintenance.", "ISO 9001:2015 and OHSAS equivalent certification with latest surveillance audit report."]),
    *_open("class", "Contractor registration", "legal", PWD1, [
        "Registered with PWD Maharashtra in Class I with no upper tendering limit.", "Registered with PWD Maharashtra in Class I for the Vidarbha region.",
        "Registered with PWD Maharashtra in Class I and also with CIDCO in Class I.", "Registered with PWD Maharashtra in Class I for a period of five years.",
        "Registered with PWD Maharashtra in Class I-B.", "Registered with PWD Maharashtra in Class I in the open category.", "Registered with PWD Maharashtra in Class S."]),
    *_open("papers", "GST and PAN", "document", [GST, PAN], [
        "GST registration and PAN with last filed returns.", "GST registration in the State where the work is located.", "GST registration certificate not under composition scheme, and PAN.",
        "GST registration, PAN and shop act.", "GST registration that is at least two years old."]),
    *_open("reserved", "Eligible bidders", "legal", [GST, PAN], [
        "Participation in this tender is restricted to MSEs.", "Bids are invited exclusively from micro and small enterprises; GST registration is needed.",
        "This work is set aside for scheduled tribe contractors having GST registration.", "Only women self help groups having GST registration may apply.",
        "The tender is meant for labour cooperative societies with PAN and GST."]),
    Case("reserved: relief title hides it", "O", [req("Preference to MSEs", "other", "Procurement under this bid is reserved for MSEs. Others need not apply.")], [GST]),
    Case("joint venture: a condition on every bidder follows", "O", [R_TURN, req("Joint venture", "legal", "Joint venture is allowed and the bidder should own a wet mix plant.")], HIGH),
    Case("joint venture: second sentence", "O", [R_TURN, req("Joint venture", "legal", "Consortium shall not be accepted. Bidder must have an office in Patna.")], HIGH),
    *[Case(f"EMD relief: {x[:70]}", "O", [R_EMD], [udyam()], passages=(x,), row="NEEDS_REVIEW") for x in (
        "MSEs are exempted from EMD up to Rs. 5 lakh.", "MSEs will get EMD relief to the extent of one half.", "MSEs of the State are exempted from EMD.", "MSEs are exempted from payment of EMD for tenders below Rs. 1 crore.",
        "25% concession in EMD will be given to MSEs.", "MSEs registered for the tendered item are exempted from EMD.", "MSEs are exempted from payment of tender fee.",
        "Women owned MSEs are exempted from EMD.")],
]

ALTERNATIVES = [
    *[Case(f"turnover: {x[:70]}", "O", [req("Turnover", text=x)], LOW) for x in (
        "Turnover of the bidder in the last three years shall add up to Rs. 3 crore.",
        "Average annual turnover of Rs. 3 crore in the last three financial years. Turnover of the holding company will be counted.",
        "Average annual turnover of Rs. 3 crore in the last three financial years; firms less than three years old may show turnover for the available years.",
        "Average annual turnover of Rs. 3 crore in the last three financial years or an equal order book.",
        "Turnover of Rs. 3 crore spread across three financial years.")],
    Case("work: values may be added", "O", [req("Similar work", "experience", "One similar work of Rs. 8 crore in the last 7 years, or several works adding up to that value.")], [work(5 * CR, date="2026-10-31")]),
    Case("net worth: group", "O", [req("Net worth", text="Net worth of Rs. 2 crore; net worth of the parent company will be considered.")], [F("net_worth", CR)]),
    Case("capacity: half of the cost", "O", [req("Bid capacity", text="Bid capacity = A x N x 2 - B. It should be not less than half the estimated cost.")],
         [*turnover(y2026=4 * CR, y2025=4 * CR, y2024=4 * CR, y2023=4 * CR, y2022=4 * CR), F("active_commitments_b", CR)]),
    Case("turnover or net worth", "O", [req("Financial standing", text="Average annual turnover of Rs. 3 crore in the last three financial years or net worth of Rs. 2 crore.")], [*LOW, F("net_worth", 5 * CR)]),
]

# A second round, written after the rules were done.
PROFIT = [fact("financial",f"profit_fy{y}",payload={"year":y,"result":"profit"}) for y in range(2022,2027)]
_B = "One similar work of Rs. 8 crore in the last 7 years"
_T = "Average annual turnover of Rs. 3 crore in last three financial years"
TRAPS += [
*_open("w","Experience","experience",BIG,[_B+s for s in (" for this department."," which has been in use for 12 months."," under PMGSY.",", one of which in the last 2 years.","; at least one work in the last 3 years.",
 " (excluding cost of materials supplied by the department).","; value of electrical items shall be Rs. 1 crore."," completed ahead of schedule.",". Performance rating should be good."," of two lane road.",
 " of bridge or culvert."," with RMC batching.",". Bidder shall not have failed to complete any contract."," and submit details of five engineers."," with M40 grade.",", in Nashik.",", 100% executed by own resources."," not executed on back to back basis.")]+[
 "One similar work of Rs. 8 crore and one of Rs. 6 crore in last 7 years.","One work of Rs. 8 crore and one work of Rs. 6 crore of similar nature in last 7 years.",
 "Bidder must have five similar completed works in the last 7 years including one of Rs. 8 crore.",
 "एक समान कार्य रु. 8 करोड़ का विगत 7 वर्षों में उत्तराखंड राज्य में पूर्ण किया हो।","एक समान कार्य रु. 8 करोड़ का विगत 7 वर्षों में, साथ में एक पुल का कार्य भी पूर्ण किया हो।"]),
*_open("t","Turnover","financial",HIGH,["Average annual turnover of the holding company shall be Rs. 3 crore in last three financial years.",
 "Average annual turnover shall be five times the EMD amount in last three financial years, minimum Rs. 1 crore.","औसत वार्षिक टर्नओवर विगत तीन वर्षों में रु. 3 करोड़ केवल सड़क कार्यों से होना चाहिए"]+[_T+s for s in (
 ". The bidder must be a registered company.",", and Rs. 10 crore in the best year.",". Tax audit under section 44AB is a must.","; at least one year above Rs. 20 crore.",". Bidder must be in business since 2005.",
 ". ITR of the same period required."," for each lot quoted.",". Networth to turnover ratio 0.5.")]),
*_open("p","Profit","financial",PROFIT,["Net profit of Rs. 1 crore in each of the last 3 years.","Profit in the last five years and dividend paid in two of them.","EBITDA margin of 10% and no loss in the last 3 years.","Profit after tax not less than 5% of turnover in last 3 years."]),
*_open("n","Net worth","financial",[F("net_worth",5*CR)],["Tangible net worth of Rs. 2 crore.","Net worth of Rs. 2 crore as on 31.12.2026.","Net worth of Rs. 2 crore as on 31.03.2022.","Net worth of Rs. 2 crore held individually by each director.","Net worth of Rs. 2 crore for each package."]),
*_open("s","Solvency","financial",SOLV,["Solvency certificate of Rs. 4 crore "+s for s in ("not older than 10 days.","countersigned by treasury.","on stamp paper addressed to the Chief Engineer by name.","issued in the last quarter.","from a bank other than cooperative bank.","free of encumbrance.")]+["हैसियत प्रमाण पत्र रु. 4 करोड़ जिलाधिकारी द्वारा जारी"]),
*_open("c","Certificate","certificate",[*ISO,GST,PAN,*PWD1],["The bidder must be a registered company with GST registration.","GST registration as works contractor.","GST registration and PAN of all partners.","ISO 9001:2015 and CRISIL rating.","ISO 9001:2015 valid for another two years.","Registered with PWD Maharashtra in Class I and not blacklisted.","Registered with PWD Maharashtra in Class I (Electrical).","Registered with PWD Maharashtra in Class I since 2015.","Registered with PWD Maharashtra Class I at Nashik circle.","GST registered local supplier.","PAN card, GST and cancelled cheque.","GST registration with nil dues.","ISO 9001:2015 in the name of the manufacturing unit.","GST registration effective from 2017.","GST registration in regular scheme."]),
*[Case("emd: "+x,"O",[R_EMD],[udyam()],passages=(x,),row="NEEDS_REVIEW") for x in ("MSEs are exempted from EMD for goods only.","MSEs with turnover below Rs. 1 crore are exempted from EMD.","Exemption from EMD is available to MSEs who are manufacturers of the item.","MSEs are exempted from EMD if they submit a bid security declaration.","MSEs are given relaxation in EMD as per rules of the State.","MSEs are exempted from EMD in the second call.","MSEs of SC/ST entrepreneurs are exempt from EMD.")],
Case("jv","O",[R_TURN,req("JV","legal","Bidding as a consortium is not permitted. Only class I contractors.")],HIGH),
Case("jv2","O",[R_TURN,req("JV","legal","In case of JV each partner must have GST. The sole bidder must have a crane.")],HIGH),
]

# A third round, all of them open at the first run.
_B3 = "Bidder should have satisfactorily completed one similar work costing not less than Rs. 8 crore during last 7 years"
_T3 = "Minimum average annual turnover of Rs. 3 crore during the last three financial years"
TRAPS += [*_open("w","Eligibility","experience",BIG,[_B3+s for s in (" in a single financial year."," each year."," under the same authority."," as per Schedule B quantities."," with trenchless crossing."," of value in the current year."," and holding O&M contract."," and certificates for the work of road and bridge."," including bridge."," in urban area."," without any extension of time."," not being a repair work."," for road length above ten kilometres."," for a road of seven metre width."," in the Himalayan region."," of cement concrete road and storm water drain."," in the past at Mumbai."," through e-tendering."," in the capacity of sole proprietor.")]),
*_open("t","Eligibility - turnover","financial",HIGH,[_T3+s for s in (" in each vertical."," from this department."," and cash profit in all years."," in India."," of the lead bidder and its associates."," not including other income."," and tender specific line of credit."," of which one year must exceed Rs. 9.5 crore."," ended December."," (consolidated turnover not accepted)."," and minimum three branches."," plus twice the tender value of bids submitted elsewhere.")]),
*_open("c","Registration","legal",_PAPERS,["Enlisted with CPWD in Class II (Civil) for buildings above ten storeys.","Enlisted with CPWD, Class II, whose enlistment was not suspended.","Enlisted with CPWD Class II and MES Class A.","Electrical contractor licence Class A of Maharashtra with supervisor permit.","Electrical contractor licence for EHV works.","Labour licence for 200 workers.","Labour licence of the work site.","GST registration in the category of builder.","GST registration of Gujarat.","PAN, GST and professional tax.","ISO 9001:2015, valid beyond the tender date by six months.","ISO 9001:2015 with validity of two years left.","Certificate of ISO 9001:2018.","Must be registered agency with NHAI and hold GST."])]

# Who is spared the EMD: the row itself must come out right, whatever the verdict.
RELIEF = [
*[Case("deny: "+" / ".join(p),"E",[R_EMD],[udyam()],passages=p,row="COMPLIANT") for p in (("MSEs are exempted from EMD.","EMD is compulsory for every bidder."),("Offers without EMD will be rejected irrespective of MSE status.",),("MSE Exemption for EMD: No",),
 ("MSE Exemption for EMD | No",),("EMD exemption for MSEs - Not Applicable",),("MSE exemption for EMD No",),("Whether MSE exemption allowed for EMD? No",),("Exemption from EMD to MSE = N/A",),
 ("MSEs are exempted from payment of EMD.","The exemption stands withdrawn."),("MSEs are exempted from payment of EMD.","The EMD exemption given to MSEs in clause 5 is hereby deleted."),
 ("MSEs are exempted from payment of EMD.","Benefit to MSEs shall no longer be available."),("MSEs are exempted from payment of EMD.","Waiver of EMD for Udyam units has been discontinued vide corrigendum 2."),("MSEs are exempted from payment of EMD.","The exemption is revoked"))],
*[Case("grant: "+" / ".join(p),"E",[R_EMD],[udyam()],passages=p,row="EXEMPTION_AVAILABLE") for p in (("MSE Exemption for EMD: Yes",),("EMD exemption for MSE | Yes",),("MSEs are exempted from payment of EMD.","The relaxation in experience for MSEs stands withdrawn."),
 ("MSEs are exempted from payment of EMD.","MSE Exemption for Years of Experience and Turnover: No"),("Micro and Small Enterprises (MSEs) registered with NSIC or having valid Udyam registration certificate are exempted from payment of tender fee and EMD.",),("MSE bidders are not required to submit EMD on submission of valid Udyam certificate.",))],
]
