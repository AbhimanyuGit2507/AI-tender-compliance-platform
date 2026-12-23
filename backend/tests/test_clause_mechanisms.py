"""
How single mechanisms behave when a clause is bent: whose years, whose office, which client, which figure, which way in.
Each line gives the only answers allowed. "O" beside another letter means that being careful is acceptable there.
"""
from __future__ import annotations

import pytest

from app.services import clause_weight, work_client
from app.services.verdict import assess, make_context
from tests.golden_verdict.cases import CR, GST, PAN, L, cert, req, tender
from tests.golden_verdict.fresh_seven import CHE, CIM, CRP, ISR, NISM, OUT, RKL, TIR
from tests.golden_verdict.fresh_seven import simN as NISM_WORKS
from tests.golden_verdict.lakh_kit import T, W, loc, nw, reg, solv, udy

LETTER = {"ELIGIBLE": "E", "NOT_ELIGIBLE": "N"}
CASES: list[tuple] = []
t = dict(title="Construction of cement concrete road at Nashik", kind="works", est=10 * CR, emd=None, closing="2027-01-15", publish_date="2026-12-20", years=1)
Wk = [W(900, "2025-05-31", "Construction of cement concrete road at Sangli", "PWD Sangli")]
TV, LOW = T(2026, 800, 700, 600, 500, 400), T(2026, 50, 40, 30, 20, 10)


def g(allowed, title, text, facts, cat="experience", on=t):
    CASES.append((allowed, req(title, cat, text), facts, on))


def g7(allowed, title, cat, text, facts, on, value=None):
    CASES.append((allowed, req(title, cat, text, value), [f for x in facts for f in (x if isinstance(x, list) else [x])], on))


# years: whose years?
g("O","Site engineer","The site engineer should have minimum 5 years experience in road works.",[reg(2024)])
g("O","Project manager experience","Project manager with at least 10 years of experience shall be deployed.",[reg(2024)],"other")
g("O","Key staff","Bidder should have on its rolls a structural engineer with 10 years experience.",[reg(2024)],"other")
g("O","OEM","The OEM of the offered pumps should be in existence for at least 10 years.",[reg(2024)],"other")
g("O","Product","The offered model should have been in the market for at least 3 years.",[reg(2025)],"other")
g("O","Warranty","The pumps shall carry a warranty for a period of 5 years from the date of installation.",[reg(2024)],"other")
g("O","Defect liability","Defect liability period shall be of 5 years for road works.",[reg(2024)],"other")
g("O","Experience","The bidder or its promoters should have 5 years of experience in road works.",[reg(2024)])
g("N","Experience","The bidder should have at least 5 years of experience in road works.",[reg(2024)])
g("O","Experience","The bidder should have at least 5 years of experience in road works in the North East.",[reg(2012)]+Wk)
g("NO","Existence","The bidder should have been in business for at least 5 years as on 31.03.2026.",[reg(2023)],"other")
g("E","Existence","The bidder should have been in existence for at least 5 years as on 31.03.2026.",[reg(2012)],"other")
g("O","Existence","The bidder should have been in existence for at least 5 years and have a depot in Nashik.",[reg(2012)],"other")
g("O","Blacklisting","The bidder should not have been blacklisted during the last 5 years of business.",[reg(2024)],"declaration")
# works in hand
run3=[W(100,None,f"Construction of road {i}","PWD Pune",status="ongoing") for i in range(3)]
g("O","Works in hand","The bidder should have not more than three works in hand to be eligible for relaxation.",[],"other")
# makers
g("O","Bidder","Bids are invited from manufacturers and their authorised dealers only.",[udy("Micro","trading")],"other")
g("O","Bidder","Only manufacturers or traders registered with the department can bid.",[udy("Micro","trading")],"other")
g("O","MAF","The items must be procured only from manufacturers approved by BIS.",[udy("Micro","trading")],"other")
g("O","Origin","Cement shall be purchased only from manufacturers listed by the Engineer in charge.",[udy("Micro","services")],"other")
# offices
g("O","Office","The bidder should have a branch office in Nashik.",[loc("Pune, Maharashtra")],"other")
g("O","Office","The successful bidder should open an office in Patna within 30 days of award.",[loc("Pune, Maharashtra")],"other")
g("O","Office","The registered office of the manufacturer should be in Patna or the bidder should have a service centre there.",[loc("Pune, Maharashtra")],"other")
g("O","Payment","Bills shall be submitted to the registered office in Patna.",[loc("Pune, Maharashtra")],"other")
g("O","Office","Bidders having registered office in Bihar will be given preference.",[loc("Pune, Maharashtra")],"other")
g("O","Submission","Offers must reach the head office at Mumbai before the due date.",[loc("Mumbai, Maharashtra")],"other")
# clients
S="One similar work of Rs. 6 crore completed in the last seven years. Similar work means cement concrete road. "
def road(cl): return [W(700,"2025-05-31","Construction of cement concrete road at Sangli",cl)]
g("O","Similar work",S+"Works for private clients shall not be considered.",road("Coal India Limited"))
g("O","Similar work",S+"Works for private clients shall not be considered.",road("Sahyadri Farmers Producer Company"))
g("O","Similar work",S+"Works for private clients are considered only with TDS certificate and are not rejected.",road("Lodha Developers Pvt Ltd"))
g("O","Similar work","One similar work of Rs. 6 crore of cement concrete road completed in the last seven years for an educational institute.",road("PWD Sangli"))
g("O","Similar work","One similar work of Rs. 6 crore of cement concrete road completed in the last seven years for NTPC.",road("PWD Sangli"))
# place
g("O","Similar work","One similar work of cement concrete road of Rs. 6 crore executed in Bihar in the last seven years.",[W(700,"2025-05-31","Construction of cement concrete road","PWD")])
g("NO","Similar work","One similar work of cement concrete road of Rs. 6 crore executed in Bihar in the last seven years.",Wk)
g("O","Similar work","One similar work of cement concrete road of Rs. 6 crore executed in Himalayan Region in the last seven years.",Wk)
# same thing / acts
g("O","Similar work","One similar work of Rs. 6 crore in the last seven years. Similar work means supply of steel structure.",[W(700,"2025-05-31","Fabrication and erection of steel structure at Pune","PWD Pune")])
g("O","Similar work","One similar work of Rs. 6 crore in the last seven years. Similar work means design of steel bridge.",[W(700,"2025-05-31","Construction of steel bridge at Pune","PWD Pune")])
g("O","Similar work","One similar work of Rs. 6 crore in the last seven years. Similar work means construction of steel bridge over running railway track.",[W(700,"2025-05-31","Construction of steel bridge at Pune","PWD Pune")])
g("O","Similar work","One similar work of Rs. 6 crore in the last seven years. Similar work means construction of hospital building with modular operation theatre.",[W(700,"2025-05-31","Construction of hospital building at Pune","PWD Pune")])
# count alone
g("N","Works","The bidder must have completed at least 3 separate works of road in different districts in the last 3 years.",Wk)
g("O","Works","At least three similar works must have been completed, one of them in hilly terrain.",Wk*3)
# groups
M="Average annual turnover of the last three financial years should be Rs. 3 Crore (Rs. 1 Crore for MSEs)."
g("O","Turnover",M,T(2026,200,200,200),"financial"); g("N","Turnover",M,T(2026,50,50,50)+[udy("Micro","manufacturing")],"financial")
g("NO","Turnover",M,T(2026,200,200,200)+[udy("Medium","manufacturing")],"financial"); g("E","Turnover",M,T(2026,200,200,200)+[udy("Micro","services")],"financial")
g("O","Turnover","Average annual turnover of last three financial years should be Rs. 3 Crore. For MSEs: turnover of Rs. 1 Crore from government works only.",T(2026,200,200,200)+[udy("Micro","manufacturing")],"financial")
# yearly
g("O","Turnover","Average annual turnover of last three financial years in India should be Rs. 3 Crore excluding exports.",TV,"financial")
g("NO","Turnover","The annual turnover in the last 3 financial years should be minimum of Rs. 500 lakhs p.a. or average of Rs. 400 lakhs.",T(2026,480,460,450),"financial")
g("O","Solvency","Solvency certificate of 40% of the annualised contract value.",[solv(50,"2026-09-01")],"financial",dict(t,years=None))
# papers
g("O","Turnover","Average annual turnover of last three financial years should be Rs. 3 Crore. Bidder shall furnish audited balance sheets showing no loss.",TV,"financial")
g("O","Turnover","Average annual turnover of last three financial years should be Rs. 3 Crore in each region.",TV,"financial")
g("O","Certificate","The bidder must hold either ISO 9001 or ISO 14001, and also BIS licence.",[cert("ISO 9001:2015","2028-01-01")],"certificate")
g("O","Registration","The bidder must be registered in Class II or any higher class with PWD Bihar.",[cert("CPWD Contractor Enlistment Class I (Buildings and Roads)","2028-01-01")],"registration")
# relief
R="Average annual turnover of last three financial years should be Rs. 3 Crore. "
g("O","Turnover",R+"For micro and small enterprises of this State this limit shall be relaxed by 15 percent.",T(2026,270,270,270)+[udy("Micro","manufacturing")],"financial")
g("E","Turnover",R+"For micro and small enterprises this limit shall be relaxed by 15 percent.",T(2026,270,270,270)+[udy("Micro","manufacturing")],"financial")
g("O","Turnover",R+"सूक्ष्म एवं लघु उद्यम को केवल सामान की खरीद में छूट मिलेगी।",LOW+[udy("Micro","services")],"financial")
g("NO","Turnover",R+"Where the firm was formed less than three years ago, the average shall be taken only over the financial years completed since its formation.",T(2026,200,200)+[reg(2024)],"financial")
g("O","Similar work","One similar work of Rs. 6 crore in the last seven financial years (2019-20 to 2025-26) of cement concrete road, in tribal areas.",Wk)
g("NO","Similar work","One similar work of Rs. 6 crore during financial year 2023-24 of cement concrete road.",Wk)
IW=lambda cl,v=80,d="2024-05-31",n="Supply of hostel furniture":[W(v,d,n,cl)]
g7("O","Net worth and turnover","financial","Average annual turnover of last 3 financial years should be Rs. 2 crores. Net worth should be positive in 2021-22, 2022-23 and 2023-24.",[T(2025,200,210,220),nw(50)],OUT,200*L)
g7("N","Turnover","financial","Average annual turnover of last 3 financial years should be Rs. 2 crores. (Submit audited statements for last 3 years, 2021-22, 2022-23 and 2023-24).",[T(2025,900,190,150,100)],OUT,200*L)
cl="At least one similar supply order of Rs. 70 lakh in the last three years in reputed educational institutions like IIT, NIT, IIM, IISER."
g7("EO","Similar work","experience",cl,IW("IIT Bhubaneswar"),OUT); g7("O","Similar work","experience",cl,IW("PWD Odisha"),OUT); g7("O","Similar work","experience",cl,IW("Tata Motors Ltd"),OUT)
cl="At least one similar supply order of Rs. 70 lakh in the last three years in IITs / NITs / Government Departments/ Undertakings/ public sectors."
g7("EO","Similar work","experience",cl,IW("PWD Odisha"),OUT); g7("NO","Similar work","experience",cl,IW("Shree Builders Pvt Ltd"),OUT); g7("O","Similar work","experience",cl,IW("Tata Motors Ltd"),OUT)
g7("O","Similar work","experience","One similar work of Rs. 10 lakh in the last seven years with STP, ETP and HVAC.",[W(13,"2023-05-31","Electrical wiring works in office","CPWD")],ISR)
sup="Similar supply order in last 5 years of value not less than Rs. 6 crores in a single order or of value not less than Rs. 4.5 crore for two orders."
F1=lambda *v:[W(x,f"202{i}-02-28","Supply and installation of furniture","IIT Hyderabad") for i,x in enumerate(v)]
g7("N","Similar order","experience",sup,F1(500),TIR); g7("EO","Similar order","experience",sup,F1(460,455),TIR); g7("N","Similar order","experience",sup,F1(460,400),TIR); g7("EO","Similar order","experience",sup,F1(610),TIR)
nwc="Bidder shall submit either Banker's Certificate of Rs. 128 Lakh OR Net worth Certificate of Rs. 40 Lakh"
g7("O","Net worth","financial",nwc,[nw(30)],CRP); g7("EO","Net worth","financial",nwc,[nw(50)],CRP); g7("O","Net worth","financial",nwc+", whichever is higher",[nw(50)],CRP); g7("O","Net worth","financial",nwc+" and turnover of Rs. 128 lakh",[nw(50)],CRP); g7("O","Net worth","financial",nwc.replace("OR","and"),[nw(50)],CRP)
g7("O","Net worth","financial",nwc+" issued for this work by a branch in Delhi",[nw(50)],CRP)
jv="Joint Venture is not permitted. "
g7("N","Eligibility","financial",jv+"The average annual turnover of last three years shall be Rs. 2.5 crore.",[T(2025,100,100,100)],RKL,250*L)
g7("N","Eligibility","experience",jv+"The bidder must have one similar housekeeping work of Rs. 1.3 crore in last five years.",[W(60,"2024-03-31","Housekeeping services","IIT Bhubaneswar")],RKL)
g7("O","Business","legal","The OEM should be in business for last 10 years or more.",[reg(2016)],TIR); g7("O","Business","legal","The firm should be an authorised distributor of an OEM who has been in this business for last 10 years.",[reg(2016)],TIR)
g7("O","Business","legal","The firm should be OEM / authorised distributor of OEM and the OEM must be in this business for last 10 years.",[reg(2016)],TIR)
g7("O","Business","legal","The firm should be OEM / authorised distributor and must be in this business for last 10 years or more. Startups are exempted.",[reg(2016)],TIR)
w1=lambda d:[W(41,d,"Civil maintenance of staff quarters","CPWD")]
g7("N","Similar work experience","experience",NISM_WORKS,w1("2025-12-05"),NISM); g7("N","Similar work experience","experience",NISM_WORKS,w1("2018-11-28"),NISM); g7("EO","Similar work experience","experience",NISM_WORKS,w1("2018-12-02"),NISM)
g7("N","Similar work experience","experience","One similar civil work of Rs. 40 lakh completed during the last 7 years as on 31.03.2025.",w1("2025-04-20"),NISM); g7("N","Similar work experience","experience","One similar civil work of Rs. 40 lakh completed during the last 7 years as on 31.03.2025.",w1("2018-03-30"),NISM)
hq="The Security Agency must have Head Quarters or Zonal or Regional offices in Tamil Nadu preferably at Chennai."
g7("O","Office","legal",hq,[loc("Pune, Maharashtra")],CHE); g7("N","Office","legal","The agency must have its registered office in Tamil Nadu.",[loc("Pune, Maharashtra")],CHE); g7("O","Office","legal","The agency must have its registered office and a control room in Tamil Nadu.",[loc("Chennai, Tamil Nadu")],CHE)
g7("O","PSARA","legal","The Security Agency should possess a valid PSARA license for Kerala.",[cert("PSARA licence Tamil Nadu")],CHE)
g7("O","Turnover","financial","Average annual turnover of Rs. 50 lakh (Rupees fifty lakh from security services) in last three years.",[T(2025,60,60,60)],CIM,50*L)
g7("O","Similar","experience","One similar order of Rs. 70 lakh in last 3 years. Similar order means supply of furniture.",IW("PWD Odisha",80,"2024-05-31","Supply of furniture polish"),OUT); g7("O","Similar","experience","One similar order of Rs. 70 lakh in last 3 years. Similar order means supply of furniture.",IW("PWD Odisha",80,"2024-05-31","Supply of wood for furniture"),OUT)
g7("O","Similar","experience","One similar order of Rs. 70 lakh in last 3 years. Similar order means supply of modular furniture for laboratories.",IW("PWD Odisha"),OUT)
g7("O","Turnover","financial","Average annual turnover of Rs. 50 lakh. Bidder to submit documentary evidence like audited balance sheet and ITR showing turnover from three States.",[T(2025,60,60,60)],CIM,50*L)


@pytest.mark.parametrize("allowed, asked, facts, on", CASES, ids=[f"{i} {c[1].exact_snippet[:60]}" for i, c in enumerate(CASES)])
def test_a_bent_clause_gets_only_an_allowed_answer(allowed, asked, facts, on):
    a = assess(*make_context(tender(**on), [asked], [GST, PAN, *facts], [], []))
    assert LETTER.get(a.verdict, "O") in allowed, (a.rows[0].ev.status, a.rows[0].ev.rationale)


@pytest.mark.parametrize("piece, holds", [
    ("should have good", False), ("No", False), ("p", False), ("furnish last 3 years", False), ("works executed in India", False), ("balance sheets including profit and loss accounts", False),
    ("in coastal areas", True), ("only", True), ("each year", True), ("not", True), ("turnover in India", True), ("120 beds", True), ("एनआईटी के जिले में", True)])
def test_a_leftover_holds_a_pass_only_when_it_can_carry_a_condition(piece, holds):
    assert clause_weight.carries(piece) is holds


@pytest.mark.parametrize("name, public, private", [
    ("Bank of Maharashtra", True, False), ("Coal India Limited", False, False), ("IIT Bombay", True, False), ("Lodha Developers Pvt Ltd", False, True), ("Metro Builders Pvt Ltd", False, True), ("Shree Enterprises", False, True), ("District Collectorate Nashik", True, False)])
def test_who_a_work_was_done_for(name, public, private):
    assert (work_client.is_public(name), work_client.is_private(name)) == (public, private)


def test_one_figure_kept_for_a_clause_with_two_conditions_is_not_used_for_the_wrong_one():
    asked = req("Net worth and turnover", "financial", "Average annual turnover of last 3 financial years should be Rs. 2 crore. Net worth should be positive.", 2 * CR)
    a = assess(*make_context(tender(), [asked], [*T(2026, 210, 210, 210), nw(50)], [], []))
    assert a.verdict == "ELIGIBLE", a.rows[0].ev.rationale
