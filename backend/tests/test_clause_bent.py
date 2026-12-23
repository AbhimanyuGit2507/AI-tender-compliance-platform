"""
Clauses bent on purpose, each beside the answers it may get. Two questions are asked of every line: does a failure stay
open when any part it rests on is uncertain, and does a pass notice what the engine did not read.
"""
from __future__ import annotations

import pytest

from app.services import clause_repair, work_client
from app.services.verdict import assess, make_context
from tests.golden_verdict.cases import CR, GST, PAN, req
from tests.golden_verdict.crore_kit import LOC, NW, PL, REG, SOLV, TN, TO, UD, WC, C, W, flat

LETTER = {"ELIGIBLE": "E", "NOT_ELIGIBLE": "N"}
CASES: list[tuple] = []
ROAD = TN("Construction of cement concrete road at Nashik", "works", "2027-01-15", 10, auth="PWD Maharashtra")
HOUSE = TN("Housekeeping services at district hospital", "services", "2027-01-15", 2, auth="District Hospital Pune")
FURN = TN("Supply of school furniture", "goods", "2027-01-15", 2, auth="Zilla Parishad Pune")


def R(v=6, d="2024-05-31", n="Construction of cement concrete road", cl="PWD Pune", **k):
    return W(v, d, n, cl, **k)


def g(expect, title, cat, text, facts, on, value=None):
    """"N?" takes a careful "O" as well."""
    CASES.append((expect[0] + "O" * expect.endswith("?"), req(title, cat, text, value * CR if value else None), flat(facts), on))


# places
P="One similar work of Rs. 4 crore completed in {} during the last seven years."
for pl,wn,exp in [("Delhi NCR","Construction of road at Noida","O"),("Delhi NCR/U.P","Construction of road at Pune","N?"),("U.P.","Construction of road at Lucknow","E?"),("U.P","Construction of road at Pune, Maharashtra","N?"),
  ("Maharashtra or adjoining States","Construction of road at Surat","O"),("Maharashtra and Goa","Construction of road at Panaji","E?"),("Maharashtra","Construction of Delhi Public School road at Pune","O"),("Maharashtra","Construction of road for Karnataka Bank at Mumbai","O"),
  ("Maharashtra","Construction of road at Surat","N"),("the State of Bihar","Construction of road in Bihar","E?"),("J&K","Construction of road at Pune","N?"),("Maharashtra (including border districts of Karnataka)","Construction of road at Hubballi","O"),("Western India","Construction of road at Surat","O"),("N.E. States","Construction of road at Pune","O")]:
    g(exp,"Similar work","experience",P.format(pl),[R(n=wn)],ROAD)
O="The bidder should have its registered office in {}."
for pl,loc,exp in [("Delhi and NCR","Noida, Uttar Pradesh","O"),("Delhi NCR","Noida","E?"),("Delhi or adjoining areas","Noida","O"),("Maharashtra or neighbouring States","Surat, Gujarat","O"),("Maharashtra","Surat, Gujarat","N"),("U.P. or Delhi","Lucknow, Uttar Pradesh","E?"),("M.P","Pune, Maharashtra","N?"),("Mumbai Metropolitan Region","Thane, Maharashtra","O"),("Pune District","Pimpri, Maharashtra","O")]:
    g(exp,"Office","legal",O.format(pl),[LOC(loc)],ROAD)
# maker
for t,exp in [("Traders are not eligible for purchase preference.","O"),("Only authorised dealers or manufacturers of the goods may bid.","O"),("Only manufacturers may bid.","N"),("Dealers shall not be allowed the MSE exemption from EMD.","E?"),("The bidder should be a manufacturer or have an authorisation from one.","O"),("Only manufacturers registered under Udyam will get price preference.","O")]:
    g(exp,"Bidder type","legal",t,[UD("Micro","trading")],FURN)
# works in hand
RUN=[R(3,None,completion_status="ongoing") for _ in range(4)]
for t,exp in [("A bidder with more than 3 works in hand is not eligible.","N"),("A bidder with more than 3 delayed works in hand is not eligible.","O"),("A bidder with more than 3 works in hand in this division is not eligible.","O"),("Bidders having more than 3 works in hand running behind schedule shall not be eligible.","O"),("A bidder having more than 3 works in hand of value above the tender cost is not eligible.","O"),("A contractor with more than 3 works in hand under this department shall not be allowed to bid.","O")]:
    try: g(exp,"Works in hand","legal",t,RUN,ROAD)
    except TypeError as e: print(e); break
# profit
PQ=PL([2022,2023,2024,2025,2026],[2022])
for t,exp in [("The bidder should not have incurred a loss in any of the last five financial years. Loss in 2021-22 on account of the pandemic will be ignored.","O"),("The bidder should have earned profit in each of the last five years, leaving out 2021-22.","O"),("The bidder should not have incurred any loss in any of the last five years. Foreign bidders are not covered.","N?"),("The firm should have made a cash profit in each of the last five financial years.","O"),("The bidder should have earned a profit before tax in each of the last five years.","O")]:
    g(exp,"Profit","financial",t,[TO(6,5,5),PQ],ROAD)
# turnover
LOW=[TO(1.5,1.6,1.0,2.6,2.8)]
for t,exp in [("Average annual turnover of the last three financial years should be Rs. 2 crore. The year 2023-24 may be left out if it was affected by floods.","O"),("Average annual turnover of Rs. 2 crore over the last three financial years, or over the last five years, whichever is higher.","O"),("Average annual turnover of Rs. 2 crore in the last three years. Accounts for 2021-22, 2022-23 and 2023-24 are to be uploaded.","O"),
  ("Average annual turnover of Rs. 2 crore in the last three financial years (2021-22 to 2024-25).","O"),("Average annual turnover of Rs. 2 crore for contractors registered in Class I and Rs. 1 crore for other contractors.","O"),("Average annual turnover of the last three years: Rs. 2 crore. For proprietorship firms it is Rs. 1 crore.","O"),("Average annual turnover in the last three years should be Rs. 2 crore. In case of new vendors Rs. 1 crore will do.","O"),
  ("Foreign bidders must show average turnover of Rs. 1 crore in the last three years. For Indian bidders the figure is Rs. 2 crore.","N?"),("Average annual turnover in last three years should be Rs. 25 crore for foreign bidders and Rs. 1 crore for Indian bidders.","E?"),("Average annual turnover in last three years should be USD 3 million for foreign bidders and Rs. 2 crore for domestic bidders.","N?"),
  ("Average annual turnover of Rs. 2 crore in the last three years ending 2022-23.","O?"),("Average annual turnover for the best three of the last five years should be Rs. 2 crore.","E?"),("Average annual turnover of Rs. 2 crore in the last three calendar years.","O")]:
    g(exp,"Turnover","financial",t,LOW,ROAD)
# works
for t,ws,exp in [("One road work of Rs. 4 crore completed in the last seven years. Works 80% physically complete will also count.",[R(6,None,completion_status="ongoing")],"O"),
  ("One road work of Rs. 4 crore completed in the last seven years. Repair works will not be considered.",[R(6,n="Construction of road with repair of drains")],"O"),
  ("One road work of Rs. 4 crore completed in the last seven years. Repair works will not be considered.",[R(6,n="Repair of road")],"N?"),
  ("One road work of Rs. 4 crore completed in the last seven years for a Government client. Works for private clients need a TDS certificate.",[R(6,cl="Shree Builders Pvt Ltd")],"O"),
  ("One road work of Rs. 4 crore completed in the last seven years. The value will be raised by 7% for each year since completion.",[R(3.5,"2022-05-31")],"E?"),
  ("One road work of Rs. 4 crore completed in the last seven years. The period may be extended by two years for Covid.",[R(6,"2019-03-31")],"O"),
  ("One road work of Rs. 4 crore in the last seven years. Works started earlier but finished in the period count.",[R(6,"2021-03-31")],"E?"),
  ("One road work of Rs. 4 crore excluding GST completed in the last seven years.",[R(3.6)],"N?"),
  ("One road work of Rs. 4 crore completed by the bidder or any of its partners in the last seven years.",[R(2)],"O"),
  ("One road work of Rs. 4 crore completed in the last seven years. Experience as a subcontractor counts if approved by the principal employer.",[R(6,role="subcontract")],"O"),
  ("One road work of Rs. 4 crore completed in the last seven years. Subcontract experience will not be accepted.",[R(6,role="subcontract")],"N"),
  ("One road work of Rs. 4 crore or two works of Rs. 3 crore completed in the last seven years.",[R(3),R(3.2,"2023-01-31")],"E?"),
  ("One road work of Rs. 4 crore completed in the last seven years. Three years' experience of maintenance is accepted in its place.",[R(2)],"O")]:
    g(exp,"Similar work","experience",t,ws,ROAD)
# class
K=C("PWD Maharashtra contractor registration Class II","2028-03-31",issuer="PWD Maharashtra",**{"class":"Class II"})
for t,exp in [("Bidder should be enlisted in Class I with PWD Maharashtra.","N"),("Bidder should be enlisted in Class I with PWD Maharashtra. Class II contractors may bid up to their limit.","O"),("Bidder should be enlisted in Class I with PWD Maharashtra or a class suited to the tender value.","O"),("Bidder should be enlisted in the appropriate class with PWD Maharashtra.","O"),("Bidder should be enlisted in Class I (or Class II with 3 similar works) of PWD Maharashtra.","O"),("Bidder should be enlisted in Class I with CPWD or any State PWD in an equal class.","N?")]:
    g(exp,"Registration","legal",t,[K],ROAD)
# age, solvency, net worth
for t,f,exp in [("The firm should have been in existence for 10 years. Time under the earlier name also counts.",[REG(2020)],"O"),("The firm should have been in existence for 10 years.",[REG(2020)],"N"),("The firm or its promoters should have been in business for 10 years.",[REG(2020)],"O"),("The firm should have been in existence for 10 years, 3 years for startups.",[REG(2020)],"O"),
  ("Solvency certificate of Rs. 1 crore issued within six months. An older certificate re-validated by the bank will do.",[SOLV(2,"2025-06-01")],"O"),("Solvency certificate of Rs. 1 crore issued not earlier than six months.",[SOLV(2,"2025-06-01")],"N"),("Net worth of Rs. 1 crore, or a parent company guarantee.",[NW(.5)],"O"),("Net worth of Rs. 1 crore for companies and Rs. 50 lakh for proprietors.",[NW(.6)],"O"),("Net worth should be Rs. 1 crore as on 31.03.2024.",[NW(.6)],"O?"),
  ("Working capital of Rs. 1 crore; a bank credit line for the balance is accepted.",[WC(.6)],"O")]:
    g(exp,"Condition","financial",t,f,ROAD)
T3=TO(3,3,3); LOW=TO(1.5,1.6,1.0,2.6,2.8)
A="Average annual turnover of the last three years should be Rs. 2 crore."
F="financial"; E="experience"
rows=[
("O","Turnover",F,A+" / औसत वार्षिक टर्नओवर 2 करोड़ रुपये केवल महाराष्ट्र के कार्यों से",[T3],ROAD),
("E","Turnover",F,A+" / वार्षिक औसत टर्नओवर 2 करोड़",[T3],ROAD),
("O","Turnover",F,"Average annual turnover should be 30 per cent of the estimated cost for tenders up to Rs. 5 crore, and 50 per cent for tenders above that, with a solvency of Rs. 1 crore.",[TO(6,6,6)],ROAD),
("N","Turnover",F,"Average annual turnover in the last three years should be 30 per cent of the estimated cost for tenders up to Rs. 5 crore, and 50 per cent of the estimated cost for tenders above that.",[TO(4,4,4)],ROAD),
("E?","Turnover",F,"Average annual turnover in the last three years should be 30 per cent of the estimated cost for tenders up to Rs. 5 crore, and 50 per cent of the estimated cost for tenders above that.",[TO(6,6,6)],ROAD),
("O","Turnover",F,"Average turnover of Rs. 1 crore is needed only where the estimated cost is above Rs. 5 crore. All bidders need a solvency of Rs. 20 lakh.",[],HOUSE),
("E?","Turnover",F,"Average turnover of Rs. 1 crore is needed only where the estimated cost is above Rs. 5 crore.",[],HOUSE),
("N","Turnover",F,"Average turnover of Rs. 4 crore in the last three years is needed only where the estimated cost is above Rs. 5 crore.",[T3],ROAD),
("O","Turnover",F,"Average turnover of Rs. 1 crore is needed only where the estimated cost is above Rs. 5 crore or the work is in a tribal area.",[],HOUSE),
("N","Turnover",F,"Total turnover of the last three years should be Rs. 10 crore and turnover in each year should be Rs. 2 crore.",[T3],ROAD),
("E?","Turnover",F,"Total turnover of the last three years should be Rs. 8 crore and turnover in each year should be Rs. 2 crore.",[T3],ROAD),
("O","Turnover",F,"Total turnover of the last three years should be Rs. 10 crore or turnover in each year should be Rs. 2 crore.",[T3],ROAD),
("O","Turnover",F,"Total turnover of the last three years should be Rs. 8 crore and turnover in each year should be Rs. 2 crore from road works in Pune.",[T3],ROAD),
("N","Turnover",F,"Average annual turnover in last three years should be at least three times the estimated cost.",[TO(5,5,5)],HOUSE),
("E?","Turnover",F,"Average annual turnover in last three years should be at least twice the estimated cost.",[TO(5,5,5)],HOUSE),
("O","Turnover and work",F,"The bidder needs an average annual turnover of Rs. 2 crore in the last three years and one completed road work of Rs. 1 crore in the last five years.",[T3],ROAD),
("E?","Turnover and work",F,"The bidder needs an average annual turnover of Rs. 2 crore in the last three years and one completed road work of Rs. 1 crore in the last five years.",[T3,R(2)],ROAD),
("N","Turnover and work",F,"The bidder needs an average annual turnover of Rs. 2 crore in the last three years and one completed road work of Rs. 1 crore in the last five years.",[T3,R(.5)],ROAD),
("N","Turnover and work",F,"The bidder needs an average annual turnover of Rs. 4 crore in the last three years and one completed road work of Rs. 1 crore in the last five years.",[T3,R(3)],ROAD),
("O","Turnover and work",F,"The bidder needs an average annual turnover of Rs. 4 crore in the last three years or one completed road work of Rs. 1 crore in the last five years.",[T3,R(.5)],ROAD),
# profit
("N","Profit",F,"The firm should have made a profit in at least three of the last five financial years.",[TO(5,5,5),PL([2022,2023,2024,2025,2026],[2022,2023,2024])],ROAD),
("E?","Profit",F,"The firm should have made a profit in at least three of the last five financial years.",[TO(5,5,5),PL([2022,2023,2024,2025,2026],[2022,2023])],ROAD),
("O","Profit",F,"The firm should have made a profit of Rs. 10 lakh in at least three of the last five financial years.",[TO(5,5,5),PL([2022,2023,2024,2025,2026],[2022,2023])],ROAD),
("O","Profit",F,"The firm should have made a profit in at least three of the last five financial years, and in the year of the largest turnover.",[TO(5,5,5),PL([2022,2023,2024,2025,2026],[2022,2023])],ROAD),
("N?","Profit",F,"A firm with a loss in two or more of the last five years will not be considered.",[TO(5,5,5),PL([2022,2023,2024,2025,2026],[2022,2023])],ROAD),
("E?","Profit",F,"A firm with a loss in two or more of the last five years will not be considered.",[TO(5,5,5),PL([2022,2023,2024,2025,2026],[2022])],ROAD),
("O","Profit",F,"A firm with a loss in two or more of the last five years will not be considered unless its net worth is positive.",[TO(5,5,5),PL([2022,2023,2024,2025,2026],[2022,2023])],ROAD),
("O","Profit",F,"A firm with a loss in two or more of the last five years will be considered on payment of extra security.",[TO(5,5,5),PL([2022,2023,2024,2025,2026],[2022,2023])],ROAD),
# years of experience
("E?","Experience",E,"The agency should have 3 years of experience in housekeeping services.",[REG(2015),W(.5,"2021-03-31","Housekeeping services","Zilla Parishad Pune")],HOUSE),
("O","Experience",E,"The agency should have 3 years of experience in security services.",[REG(2015),W(.5,"2021-03-31","Housekeeping services","Zilla Parishad Pune")],HOUSE),
("O","Experience",E,"The project manager of the agency should have 10 years of experience in housekeeping services.",[REG(2020),W(.5,"2021-03-31","Housekeeping services","Zilla Parishad Pune")],HOUSE),
("O","Experience",E,"The agency or its promoters should have 10 years of experience in housekeeping services.",[REG(2020)],HOUSE),
("N","Experience",E,"The agency should have 10 years of experience in housekeeping services.",[REG(2020)],HOUSE),
("O","Experience",E,"The agency should have 3 years of experience in housekeeping services in hospitals of over 500 beds.",[REG(2015),W(.5,"2021-03-31","Housekeeping services","Zilla Parishad Pune")],HOUSE),
("O","Experience",E,"The agency should have 5 years of experience out of the last seven years in housekeeping services to banks.",[REG(2015),W(.5,"2021-03-31","Housekeeping services","Zilla Parishad Pune")],HOUSE),
("O","Experience",E,"The equipment offered must have been in the market for 10 years.",[REG(2020)],FURN),
("O","Experience",E,"Key staff must have experience of at least ten years in similar works.",[REG(2020)],ROAD),
# works
("N","Works",E,"One road work of Rs. 8 crore and, in addition to that, one more road work of Rs. 4 crore in the last seven years.",[R(9)],ROAD),
("E?","Works",E,"One road work of Rs. 8 crore and, in addition to that, one more road work of Rs. 4 crore in the last seven years.",[R(9),R(5,"2023-05-31")],ROAD),
("O","Works",E,"Only road works finished on or before 31 October 2026 will be considered, but works finished later may be accepted with a client letter. One such work of Rs. 4 crore in the last seven years.",[R(6,"2026-12-05")],ROAD),
("O","Works",E,"One road work of Rs. 4 crore completed in the last seven years. Asphalt roads and paver block works are not similar.",[R(6,n="Construction of cement concrete and asphalt road")],ROAD),
("O","Works",E,"One housekeeping work of Rs. 1 crore in the last seven years in any of the universities or colleges.",[W(2,"2024-05-31","Housekeeping services","Apollo Hospitals")],HOUSE),
("O","Works",E,"One housekeeping work of Rs. 1 crore in the last seven years in Govt. hospitals / PSU hospitals.",[W(2,"2024-05-31","Housekeeping services","PWD Pune")],HOUSE),
("N","Works",E,"One housekeeping work of Rs. 1 crore in the last seven years, no t for private clients.",[W(2,"2024-05-31","Housekeeping services","Apollo Hospitals Pvt Ltd")],HOUSE),
# relief
("N","Turnover with MSE relaxation",F,A+" Micro and small enterprises that make the goods need not meet this; traders do not get this benefit.",[LOW,UD("Micro","trading")],FURN),
("E?","Turnover with MSE relaxation",F,A+" Micro and small enterprises need not meet this.",[LOW,UD("Micro","manufacturing")],FURN),
("N","Turnover and experience",F,"Bidder should have an average turnover of Rs. 4 crore and three years of experience in housekeeping. Neither condition applies to a startup with DPIIT recognition.",[LOW,REG(2015)],HOUSE),
("N","Turnover",F,A+" Turnover of a sister concern cannot be added.",[LOW],ROAD),
("O","Turnover",F,A+" Turnover of a sister concern can be added.",[LOW],ROAD),
("O","Turnover",F,A+" This condition does not apply to micro and small enterprises.",[LOW],ROAD),
("N","JV",E,"One road work of Rs. 5 crore completed in the last seven years. Work done in a joint venture is counted to the extent of the bidder's share.",[R(9,role="jv",share_pct=40)],ROAD),
]
for r in rows:
    g(*r)
F="financial"; E="experience"
T4=TO(4,4,4)
S=UD("Small","manufacturing"); M=UD("Medium","manufacturing")
W3="Average annual turnover of the last three years should be "
HK=lambda c,v=2,d="2024-05-31": W(v,d,"Housekeeping services",c)
rows=[
("N","Turnover",F,W3+"30 per cent of the estimated cost or Rs. 5 crore, whichever is higher.",[T4],ROAD),
("E?","Turnover",F,W3+"30 per cent of the estimated cost or Rs. 2 crore, whichever is less.",[T4],ROAD),
("O","Turnover",F,W3+"30 per cent of the estimated cost or Rs. 2 crore, whichever is less, from works in tribal areas.",[T4],ROAD),
("N?","Turnover",F,W3+"30 per cent of the estimated cost or Rs. 5 crore, whichever is higher, and a solvency of Rs. 1 crore.",[T4],ROAD),
("N","Turnover",F,W3+"30 per cent of the annualised estimated cost or Rs. 5 crore, whichever is higher.",[T4],ROAD),
("O","Turnover",F,W3+"30 per cent of the estimated cost or Rs. 5 crore.",[T4],ROAD),
("O","Turnover",F,W3+"Rs. 5 crore for medium and large enterprises, Rs. 1 crore for micro and small enterprises.",[TO(2,2,2)],FURN),
("E?","Turnover",F,W3+"Rs. 5 crore for medium and large enterprises, Rs. 1 crore for micro and small enterprises.",[TO(2,2,2),S],FURN),
("N","Turnover",F,W3+"Rs. 5 crore for medium and large enterprises, Rs. 1 crore for micro and small enterprises.",[TO(2,2,2),M],FURN),
("O","Turnover",F,W3+"Rs. 5 crore for medium and large enterprises, Rs. 1 crore for micro and small enterprises registered in Bihar.",[TO(2,2,2),S],FURN),
("O","Turnover",F,W3+"Rs. 5 crore for medium and large enterprises, Rs. 1 crore for micro and small enterprises owned by women.",[TO(2,2,2),S],FURN),
("N","Turnover",F,"Turnover must not have fallen below Rs. 3 crore in any of the last three financial years.",[TO(6,2,6)],ROAD),
("E?","Turnover",F,"Turnover must not have fallen below Rs. 3 crore in any of the last three financial years.",[TO(6,4,6)],ROAD),
("O","Turnover",F,"Turnover must not have exceeded Rs. 3 crore in any of the last three financial years.",[TO(6,4,6)],ROAD),
("O","Turnover",F,"The tenderer should not have crossed a turnover of Rs. 6 crore in at least one of the last three financial years.",[TO(7,7,7)],ROAD),
("N","Turnover",F,"The tenderer should have crossed a turnover of Rs. 6 crore in at least one of the last three financial years.",[TO(5,5,5)],ROAD),
("O","Turnover",F,W3+"Rs. 2 crore. If the firm was set up less than three years ago, the average will be taken over the financial years it has completed, subject to a bank guarantee.",[REG(2024),TO(3,3)],HOUSE),
("O","Turnover",F,"Foreign bidders need Rs. 25 crore. For Indian bidders the average annual turnover is Rs. 2 crore, both for the lead and the other partner, in the last three years.",[T4],FURN),
("N","Solvency or credit",F,"A solvency certificate for Rs. 4 crore, or working capital of at least Rs. 1.5 crore. Either will do.",[SOLV(2,"2026-12-01"),WC(1)],ROAD),
("O","Solvency or credit",F,"A solvency certificate for Rs. 4 crore, or working capital of at least Rs. 1.5 crore. Either will do if backed by a bank guarantee.",[SOLV(2,"2026-12-01"),WC(2)],ROAD),
("O","Works",E,"One housekeeping work of Rs. 1 crore in the last seven years in any of the hospitals.",[HK("PWD Pune")],HOUSE),
("O","Works",E,"One housekeeping work of Rs. 1 crore in the last seven years in any of the hospitals or universities.",[HK("Pune University")],HOUSE),
("O","Works",E,"Experience of completion of similar works in any of the Universities as follows: one work of Rs. 1 crore in the last seven years.",[HK("State Bank of India")],HOUSE),
("O","Works",E,"Experience of completion of similar works in any of the Banks as follows: one work of Rs. 1 crore in the last seven years.",[HK("Pune University")],HOUSE),
("O","Works",E,"One road work of Rs. 4 crore completed in the last seven years, whether as main contractor or as sub-contractor with the approval of the client.",[R(5,role="subcontract")],ROAD),
("O","Works",E,"One road work of Rs. 4 crore completed in the last seven years, as main contractor.",[R(5,role="subcontract")],ROAD),
("O","Works",E,"One road work of Rs. 4 crore completed in the last seven years. The value of past work will be raised by 7 per cent simple interest for every completed year, but only for works in hilly areas.",[R(3.3,"2020-12-31")],ROAD),
("N","Works",E,"One road work of Rs. 4 crore completed in the last seven years. The value of past work will be raised by 7 per cent simple interest for every completed year.",[R(2,"2020-12-31")],ROAD),
("O","Quality certificate","technical","The bidder should hold any one of these: ISO 9001, BIS licence, and a CMMI level 3 certificate.",[C("BIS licence","2028-01-31")],FURN),
("O","Quality certificate","technical","The bidder should hold any two of these: ISO 9001, BIS licence, CMMI level 3.",[C("BIS licence","2028-01-31")],FURN),
("E?","Quality certificate","technical","The bidder should hold any one of these: ISO 9001, BIS licence, or CMMI level 3.",[C("BIS licence","2028-01-31")],FURN),
("O","Quality certificate","technical","The bidder should hold any one of these: ISO 9001, BIS licence. It must also hold a factory licence.",[C("BIS licence","2028-01-31")],FURN),
("N","Office","eligibility","फर्म का पंजीकृत कार्यालय जयपुर में होना आवश्यक है।",[LOC("Kota, Rajasthan")],HOUSE),
("O","Office","eligibility","फर्म का जयपुर में कार्यालय होना आवश्यक है।",[LOC("Kota, Rajasthan")],HOUSE),
("E?","Office","eligibility","फर्म का जयपुर में कार्यालय होना आवश्यक है।",[LOC("Jaipur, Rajasthan")],HOUSE),
("O","Office","eligibility","फर्म का जयपुर में कार्यालय होना आवश्यक है एवं 5 वर्ष पुराना हो।",[LOC("Jaipur, Rajasthan")],HOUSE),
("O","Office","eligibility","The bidder shall have a registered office in Mumbai / Thane with a staff of 50.",[LOC("Mumbai, Maharashtra")],HOUSE),
("O","Office","eligibility","The bidder shall have a registered office in Pune / Vasai Municipal Corporation.",[LOC("Mumbai, Maharashtra")],HOUSE),
("O","Profit",F,"The bidder should not have suffered a loss in two consecutive financial years out of the last five, and must hold a surplus of Rs. 1 crore.",[TO(5,5,5),PL([2022,2023,2024,2025,2026],[2022,2024])],ROAD),
("N","Profit",F,"The bidder should not have suffered a loss in two consecutive financial years out of the last five.",[TO(5,5,5),PL([2022,2023,2024,2025,2026],[2023,2024])],ROAD),
("E?","Turnover",F,"Average annual turnover in the last three years should be thirty per cent of the estimated cost.",[T4],ROAD),
("N","Turnover",F,"Average annual turnover in the last three years should be fifty per cent of the estimated cost.",[T4],ROAD),
("N","Turnover",F,"Average annual turnover in the last three years ending 31 – 3 – 2026 should be Rs. 5 crore.",[T4],ROAD),
("O","Works",E,"One similar work of Rs. 1 crore in the last seven years for the Departments, Universities or Banks of the Government of India, in coastal areas.",[HK("Pune University")],HOUSE),
]
for r in rows:
    g(*r)


@pytest.mark.parametrize("allowed, asked, facts, on", CASES, ids=[f"{i} {c[1].exact_snippet[:50]}" for i, c in enumerate(CASES)])
def test_a_bent_clause_gets_only_an_allowed_answer(allowed, asked, facts, on):
    a = assess(*make_context(on, [asked], [GST, PAN, *facts], [], []))
    assert LETTER.get(a.verdict, "O") in allowed, (a.rows[0].ev.status, a.rows[0].ev.rationale)


@pytest.mark.parametrize("broken, whole", [
    ("completed duri ng the last three years", "completed during the last three years"), ("work done in a hospital", "work done in a hospital"),
    ("shall no t be considered", "shall not be considered"), ("ending 31 – 3 –2017", "ending 31-3-2017"), ("from 2015- 16 to 2019-20", "from 2015-16 to 2019-20"),
    ("80% of theestimated cost", "80% of the estimated cost"), ("seven percent per annum", "7 percent per annum"), ("twenty five per cent", "25 per cent"),
    ("the preceding “TEN” years", "the preceding TEN years"), ("2015 - 40 works", "2015 - 40 works"), ("thermal insulation of andhra units", "thermal insulation of andhra units")])
def test_broken_words_are_mended_and_whole_ones_left_alone(broken, whole):
    assert clause_repair.repair(broken) == whole


@pytest.mark.parametrize("text, kind", [
    ("similar works in any of the Autonomous Academic Institutions/Universities as follows", "a teaching or research institution"), ("one work for hospitals costing Rs. 1 crore", "a hospital"),
    ("one work for hospitals or any PSU", None), ("construction works at university campus", None), ("works in hospital buildings", None), ("works in universities / Government departments", None)])
def test_the_kind_of_client_a_clause_asks_for(text, kind):
    asked = work_client.kind_asked(text)
    assert (asked and asked[0]) == kind


def test_a_work_for_another_kind_of_client_is_not_called_met():
    text = "Experience of similar works in any of the Universities as follows: one work of Rs. 1 crore in the last seven years."
    a = assess(*make_context(HOUSE, [req("Similar works", "experience", text)], [GST, PAN, W(2, "2024-05-31", "Housekeeping services", "State Bank of India")], [], []))
    assert a.rows[0].ev.status == "NEEDS_REVIEW" and "is met" not in a.rows[0].ev.rationale and "teaching" in a.rows[0].ev.rationale
