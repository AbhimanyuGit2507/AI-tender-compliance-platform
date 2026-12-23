"""
Clauses bent on purpose around four mistakes: a place of a State read as the State, a benefit read as a bar, a line that
gives marks read as a condition, and a figure of one condition used for another. "?" also takes a careful "O"; "OE" is any
answer but a failure.
"""
from __future__ import annotations

import pytest

from app.services.clause_company import asked_places
from app.services.verdict import assess, make_context
from tests.golden_verdict.cases import GST, PAN, req
from tests.golden_verdict.crore_kit import LOC, NW, PL, REG, SOLV, TN, TO, UD, WC, C, W, flat

LETTER = {"ELIGIBLE": "E", "NOT_ELIGIBLE": "N"}
ROAD = TN("Construction of cement concrete road at Nashik", "works", "2027-01-15", 10, auth="PWD Maharashtra")
HOUSE = TN("Housekeeping services at district hospital", "services", "2027-01-15", 2, auth="District Hospital Pune")
FURN = TN("Supply of school furniture", "goods", "2027-01-15", 2, auth="Zilla Parishad Pune")


def R(v=6, d="2024-05-31", n="Construction of cement concrete road", cl="PWD Pune", **k):
    return W(v, d, n, cl, **k)


F="financial"; E="experience"; LEGAL="legal"
MED=UD("Medium","manufacturing"); MIC=UD("Micro","manufacturing"); TRD=UD("Micro","trading")
HK=lambda c,v=2,d="2024-05-31",n="Housekeeping services": W(v,d,n,c)
# reported: "City, State" is one place, "&" and "and" ask for every place
rows=[]
for text,loc,exp in [
  ("The bidder must have an office in Nagpur, Maharashtra.","Mumbai, Maharashtra","O"),
  ("The bidder must have its registered office in Nashik, Maharashtra.","Pune, Maharashtra","N"),
  ("The bidder must have service centres in Mumbai & Pune.","Pune, Maharashtra","O"),
  # invented
  ("The bidder must have service centres in Mumbai and Pune.","Pune, Maharashtra","O"),
  ("The bidder must have offices in Mumbai, Pune and Nagpur.","Pune, Maharashtra","O"),
  ("The bidder must have an office in Mumbai, Pune or Nagpur.","Pune, Maharashtra","E?"),
  ("The bidder must have an office in Nagpur, Maharashtra.","Nagpur, Maharashtra","E?"),
  ("The bidder must have an office in Nagpur, Maharashtra.","Nagpur","E?"),
  ("The bidder must have an office in Nagpur, Maharashtra.","Maharashtra","O"),
  ("The bidder must have an office in Nagpur (Maharashtra).","Mumbai, Maharashtra","O"),
  ("The bidder must have an office in Nagpur Maharashtra.","Mumbai, Maharashtra","O"),
  ("The bidder must have an office in Nagpur or Pune, Maharashtra.","Mumbai, Maharashtra","O"),
  ("The bidder must have an office in Nagpur or Pune, Maharashtra.","Pune, Maharashtra","E?"),
  ("The bidder must have an office in Nagpur or Gujarat.","Surat, Gujarat","E?"),
  ("The bidder must have an office in Maharashtra.","Mumbai, Maharashtra","E"),
  ("The bidder must have an office in Maharashtra and Gujarat.","Mumbai, Maharashtra","O"),
  ("The bidder must have an office in Maharashtra / Gujarat.","Mumbai, Maharashtra","E?"),
  ("The bidder must have offices in Delhi & Mumbai / Pune.","Pune, Maharashtra","O"),
  ("The bidder must have its registered office in Mumbai and Pune.","Surat, Gujarat","N?"),
  ("The bidder must have its registered office in Lucknow, Uttar Pradesh or Patna, Bihar.","Patna, Bihar","E?"),
  ("The bidder must have its registered office in Lucknow, Uttar Pradesh or Patna, Bihar.","Kanpur, Uttar Pradesh","N?"),
  ("The bidder must have an office in Saoner, Nagpur, Maharashtra.","Nagpur, Maharashtra","O"),
  ("The bidder must have its registered office in Thane, Navi Mumbai.","Mumbai, Maharashtra","O"),
  ("The bidder must have an office within the municipal limits of Pune, Maharashtra.","Mumbai, Maharashtra","O"),
  ("फर्म का नागपुर में कार्यालय होना आवश्यक है।","Mumbai, Maharashtra","O"),
]: rows.append((exp,"Office",LEGAL,text,[LOC(loc)],ROAD))
P="One similar work of Rs. 4 crore completed in {} during the last seven years."
for pl,wn,exp in [("Nagpur, Maharashtra","Construction of road at Pune","O"),("Nagpur, Maharashtra","Construction of road at Nagpur","E?"),("Maharashtra","Construction of road at Pune","E?"),
  ("Nagpur, Maharashtra","Construction of road at Surat","N?"),("Mumbai and Pune","Construction of road at Pune","O"),("Maharashtra and Gujarat each","Construction of road at Pune","O"),
  ("both Maharashtra and Gujarat","Construction of road at Pune","O")]:
    rows.append((exp,"Similar work",E,P.format(pl),[R(n=wn)],ROAD))
TW="Two similar works of Rs. 2 crore each completed in {} during the last seven years."
rows+=[("O","Similar work",E,TW.format("Mumbai & Pune"),[R(n="Construction of road at Pune"),R(5,"2023-05-31",n="Construction of road at Pune")],ROAD),
 ("O","Similar work",E,"One similar work of Rs. 1 crore for a hospital and one for a university in the last seven years.",[HK("Pune University")],HOUSE)]
# registrations and class lists
CPWD=C("CPWD contractor registration, Class II, Civil"); PWDM=C("PWD Maharashtra contractor registration, Class I")
rows+=[
 ("O","Registration",LEGAL,"The bidder must be registered with CPWD and MES.",[CPWD],ROAD),
 ("O","Registration",LEGAL,"The bidder must be registered with CPWD & MES.",[CPWD],ROAD),
 ("O","Registration",LEGAL,"The bidder must be registered with CPWD and PWD Maharashtra.",[CPWD],ROAD),
 ("E?","Registration",LEGAL,"The bidder must be registered with CPWD or MES.",[CPWD],ROAD),
 ("O","Registration",LEGAL,"The bidder must be registered with CPWD, MES and Railways.",[CPWD],ROAD),
 ("O","Registration",LEGAL,"The bidder must be registered in PWD, Gujarat in Class I.",[PWDM],ROAD),
 ("O","Registration",LEGAL,"The bidder must be registered with CPWD in Class I (Civil) and Class II (Electrical).",[C("CPWD contractor registration, Class I, Civil")],ROAD),
 ("O","Certificates","technical","The bidder must hold ISO 9001 & ISO 14001.",[C("ISO 9001:2015")],FURN),
 ("O","Certificates","technical","The bidder must hold ISO 9001, ISO 14001 and ISO 45001.",[C("ISO 9001:2015")],FURN),
 ("O","Certificates","technical","The bidder must hold ISO 9001, ISO 14001.",[C("ISO 9001:2015")],FURN),
]
# MSE wording
M="Who may bid"
for text in ["Tender is open to all bidders including MSMEs.","The bid security exemption is limited to micro and small enterprises.","Purchase preference is restricted to MSEs.","The tender is meant for MSMEs only.",
  "The tender is open to all, and MSEs will get purchase preference.","Tender fee waiver under this tender is limited to MSEs.","This tender is open to MSMEs and large firms alike.","Relaxation of experience in this bid is restricted to MSEs.",
  "The bid is open to MSEs and others.","Price matching in this tender is limited to MSEs within L1+15%.","This tender is reserved for MSMEs.","Only MSMEs may participate in this tender.","EMD exemption in the tender is meant only for micro and small enterprises.",
  "The tender is not restricted to MSEs.","Participation is open to large, medium, small and micro enterprises.","Only MSEs are eligible to claim exemption from bid security.","Work orders from MSEs in this tender are limited to 25% of the quantity.",
  "The tender is open to micro, small and medium enterprises only."]:
    rows.append(("OE",M,LEGAL,text,[MED],FURN)); rows.append(("OE",M,LEGAL,text,[TRD],FURN))
rows+=[("N",M,LEGAL,"This tender is reserved for micro and small enterprises only.",[MED],FURN),("N",M,LEGAL,"Only micro and small enterprises are eligible to bid.",[MED],FURN),("E",M,LEGAL,"This tender is reserved for micro and small enterprises only.",[MIC],FURN)]
# scoring
LOWT=TO(1,1,1)
for ti,cat,text,f in [
 ("Average turnover",F,"Average annual turnover of Rs. 5 crore or more in the last three years: 10 marks.",[LOWT]),
 ("Turnover score",F,"Average annual turnover above Rs. 5 crore in the last three years will get 20 points.",[LOWT]),
 ("Net worth",F,"Net worth of Rs. 5 crore and above carries 5 marks.",[NW(1)]),
 ("Net worth",F,"Net worth of Rs. 5 crore: weightage 10%.",[NW(1)]),
 ("Similar work",E,"One similar work of Rs. 8 crore in the last seven years: 15 marks; Rs. 4 crore: 10 marks.",[R(2)]),
 ("Similar work",E,"Technical score: one similar work of Rs. 8 crore completed in the last seven years = 20.",[R(2)]),
 ("Solvency",F,"Solvency of Rs. 5 crore: 10 marks.",[SOLV(1,"2026-12-01")]),
 ("Experience",E,"Experience of 15 years in road works: 10 marks.",[REG(2020)]),
 ("Turnover evaluation",F,"Maximum marks 20: average annual turnover of Rs. 5 crore in the last three years.",[LOWT]),
 ("Similar work",E,"Marks will be awarded for similar works of Rs. 8 crore in the last seven years.",[R(2)]),
 ("Turnover",F,"Bidders scoring below 60 marks will be rejected. Average annual turnover of Rs. 5 crore in the last three years: 10 marks.",[LOWT]),
 ("Office",LEGAL,"Registered office in Nagpur: 5 marks. The bidder shall have registered office in Nagpur for these marks.",[LOC("Surat, Gujarat")]),
 ("Profit",F,"Profit in each of the last three years: 5 marks.",[TO(3,3,3),PL([2024,2025,2026],[2025])])]:
    rows.append(("O",ti,cat,text,f,ROAD))
rows+=[("N","Turnover",F,"The bidder must have a minimum average annual turnover of Rs. 5 crore in the last three years to qualify. 2 marks will be given for each further crore.",[LOWT],ROAD),
 ("E?","Turnover",F,"The bidder must have a minimum average annual turnover of Rs. 5 crore in the last three years to qualify. 2 marks will be given for each further crore.",[TO(6,6,6)],ROAD),
 ("N?","Net worth",F,"Net worth should be at least Rs. 5 crore, failing which the bid will be rejected. More net worth carries 5 marks.",[NW(1)],ROAD),
 ("N","Turnover",F,"Average annual turnover in the last three years should be Rs. 5 crore. Balance sheets shall bear the marks and seal of the auditor.",[LOWT],ROAD)]
# one figure per condition
S="Net worth must be positive and average annual turnover of the last three years should be Rs. 5 crore."
rows+=[("E","Financial capacity",F,S,[NW(1),TO(6,6,6)],ROAD),("N","Financial capacity",F,S,[NW(1),TO(3,3,3)],ROAD),("N","Financial capacity",F,S,[NW(-1),TO(6,6,6)],ROAD),("O","Financial capacity",F,S,[NW(1)],ROAD),("O","Financial capacity",F,S,[TO(6,6,6)],ROAD),
 ("E","Net worth",F,S,[NW(1),TO(6,6,6)],ROAD),("N","Net worth",F,S,[NW(1),TO(3,3,3)],ROAD),("E","Turnover",F,S,[NW(1),TO(6,6,6)],ROAD),("N","Turnover",F,S,[NW(-1),TO(6,6,6)],ROAD)]
S2="Net worth must be positive and solvency of Rs. 2 crore is required."
rows+=[("E","Net worth",F,S2,[NW(1),SOLV(3,"2026-12-01")],ROAD),("N","Net worth",F,S2,[NW(1),SOLV(1,"2026-12-01")],ROAD),("O","Net worth",F,S2,[NW(3)],ROAD),("N","Solvency",F,S2,[NW(-1),SOLV(3,"2026-12-01")],ROAD)]
S3="The bidder must have solvency of Rs. 2 crore, positive net worth and working capital of Rs. 1 crore."
rows+=[("E?","Solvency",F,S3,[NW(1),SOLV(3,"2026-12-01"),WC(1.5)],ROAD),("N","Solvency",F,S3,[NW(1),SOLV(3,"2026-12-01"),WC(.5)],ROAD),("N","Solvency",F,S3,[NW(1),SOLV(1.5,"2026-12-01"),WC(1.5)],ROAD),("O","Solvency",F,S3,[SOLV(3,"2026-12-01"),WC(1.5)],ROAD)]
S4="Net worth of Rs. 1 crore and turnover of Rs. 5 crore on average in the last three years."
rows+=[("N","Net worth",F,S4,[NW(2),TO(3,3,3)],ROAD),("N","Net worth",F,S4,[NW(.5),TO(6,6,6)],ROAD),("E?","Net worth",F,S4,[NW(2),TO(6,6,6)],ROAD),("O","Net worth",F,"Net worth should be positive or solvency should be Rs. 2 crore.",[NW(-1)],ROAD)]
S5="The net worth should not be negative and the bidder should have completed one similar work of Rs. 4 crore in the last seven years."
rows+=[("E?","Net worth",F,S5,[NW(1),R(5)],ROAD),("N","Net worth",F,S5,[NW(1),R(2)],ROAD),("O","Net worth",F,S5,[NW(1)],ROAD),("O","Net worth",F,"Net worth must be positive and not less than 20 per cent of the bid cost.",[NW(1)],ROAD),("N","Net worth",F,"Net worth must be positive and not less than Rs. 5 crore.",[NW(1)],ROAD)]


@pytest.mark.parametrize("allowed, title, cat, text, facts, on", rows, ids=[f"{i} {r[3][:50]}" for i, r in enumerate(rows)])
def test_each_clause_gets_only_an_allowed_answer(allowed, title, cat, text, facts, on):
    a = assess(*make_context(on, [req(title, cat, text, None)], [GST, PAN, *flat(facts)], [], []))
    assert LETTER.get(a.verdict, "O") in allowed.replace("?", "O"), (a.rows[0].ev.status, a.rows[0].ev.rationale)


def test_a_city_with_its_state_is_one_place_and_and_asks_for_all():
    one, both, either = asked_places("Nagpur, Maharashtra"), asked_places("Mumbai & Pune"), asked_places("Mumbai or Pune")
    assert one.places == (("nagpur", "maharashtra"),)
    assert (both.how, len(both.places)) == ("all", 2)
    assert (either.how, len(either.places)) == ("any", 2)


@pytest.mark.parametrize("text,want", [
    ("The successful bidder shall maintain annual turnover of Rs. 5 crore during the contract.", "NEEDS_REVIEW"),
    ("The selected agency must have an average annual turnover of Rs. 5 crore in each year of the contract.", "NEEDS_REVIEW"),
    ("Average annual turnover of last three financial years shall be Rs. 5 crore. The successful bidder shall maintain it.", "NON_COMPLIANT"),
    ("Average annual turnover of last three financial years shall be Rs. 5 crore.", "NON_COMPLIANT"),
])
def test_a_duty_of_the_winner_is_no_condition_to_bid(text, want):
    from tests.golden_verdict.cases import tender, turnover
    facts = turnover(y2026=1e7, y2025=1e7, y2024=1e7)
    row = assess(*make_context(tender(), [req("Average annual turnover", "financial", text)], facts, [], [])).rows[0].ev
    assert row.status == want, row.rationale
