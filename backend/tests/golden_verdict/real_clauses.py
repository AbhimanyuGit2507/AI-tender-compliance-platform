"""Clauses quoted from published tenders (CPWD, NHAI, railways, water boards, MCGM, GeM, SECI, IITs), and traps built on them."""
from __future__ import annotations

from tests.golden_verdict.cases import CR, GST, PAN, L, cert, fact, req, tender, turnover, udyam
from tests.golden_verdict.cases import work as W
from tests.golden_verdict.clause_kit import PF, T5, F, G, M, Q, X, svc, Book

REAL = Book()
o, x, m = REAL.o, REAL.x, REAL.m

B=lambda v,d="2023-06-30",n="Construction of G+6 storied office building at Kolkata",c="CPWD Kolkata",**k: W(v,date=d,name=n,client=c,**k)
tBSI=lambda: tender(title="Construction of Headquarters office building, hostel, auditorium and guest house for BSI at Andul Road, Howrah",est=51.15*CR,emd=61*L,years=1.5)
BSI="Should have satisfactorily completed the works as mentioned below during the last Seven years ending last day of the month previous to the one in which tenders are invited- (i) Three similar works each costing not less than Rs. 20.46 Crores or two similar works each costing not less than Rs. 30.69 Crores or one similar work costing not less than Rs. 40.92 Crores."
UP7=" The value of executed works shall be brought to current costing level by enhancing the actual value of work at simple rate of 7% per annum; calculated from the date of completion to previous day of last date of submission of tenders."
# --- CPWD/BSI (bsi.gov.in NIT)
s="BSI Howrah NIT (CPWD form)"
o(s,"works figures: one 42 Cr building","E",X(BSI),B(42*CR),t=tBSI())
o(s,"works figures: two at 25 Cr only","N",X(BSI),B(25*CR),B(25*CR,"2024-01-31","Construction of district hospital building at Pune"),t=tBSI())
o(s,"works with 7% uplift: 36 Cr done Jan 2022","E",X(BSI+UP7),B(36*CR,"2022-01-14"),t=tBSI())
o(s,"works with 7% uplift: 30 Cr done Jan 2025","N",X(BSI+UP7),B(30*CR,"2025-01-14"),t=tBSI())
TO="Should have had Average Annual Financial Turnover of Rs. 15.34 Crores on construction works during the last three years ending 31st March 2026 (Scanned copy of Certificate from CA with Unique Document Identification Number (UDIN) to be uploaded). The value of annual turnover figures shall be brought to the current value by enhancing the actual turnover figures at simple rate of 7% per annum."
o(s,"turnover 15.34, has 18/17/16","E",M("Average annual turnover",TO,15.34*CR),*T5(18,17,16),t=tBSI())
o(s,"turnover 15.34, has 12/11/10","N",M("Average annual turnover",TO,15.34*CR),*T5(12,11,10),t=tBSI())
LO="Should not have incurred any loss (profit after tax should be positive) in more than two years during the available last five consecutive balance sheets (standalone financial statement), ending 31st March 2026."
o(s,"loss clause, one loss in five","E",M("Profitability",LO),*PF(1,1,0,1,1),t=tBSI())
o(s,"loss clause, three losses in five","N",M("Profitability",LO),*PF(0,1,0,1,0),t=tBSI())
BC="Should have a Banker's Certificate from a commercial Bank for Rs. 20.46 Crores or Net Worth certificate from CA with Unique Document Identification Number (UDIN) of minimum 10 % amount of ECPT (Scanned copy of original to be uploaded)."
o(s,"banker cert or net worth: net worth 6 Cr","E",M("Banker's certificate / net worth",BC,20.46*CR),F("net_worth",6*CR),t=tBSI())
o(s,"banker cert or net worth: solvency 10, net worth 3","N",M("Banker's certificate / net worth",BC,20.46*CR),F("solvency_inr",10*CR,issued_on="2026-10-01"),F("net_worth",3*CR),t=tBSI())
CAP="Should have bidding capacity equal to or more than the estimated cost of the work put to tender. The bidding capacity shall be worked out by the following formula: Bidding Capacity = {[AxNx1.5]-B} Where, A = Maximum turnover in construction works executed in any one year during the last seven years taking into account the completed as well as works in progress. N = Number of years prescribed for completion of work for which bids have been invited. B = Value of existing commitments and ongoing works to be completed during the period of completion of work for which bids have been invited."
o(s,"bid capacity 1.5: 40 Cr, B 10","E",M("Bidding capacity",CAP),*T5(40,35,30),F("active_commitments_b",10*CR),t=tBSI())
o(s,"bid capacity 1.5: 20 Cr, B 15","N",M("Bidding capacity",CAP),*T5(20,19,18,17,16,15,14),F("active_commitments_b",15*CR),t=tBSI())
o(s,"JV not allowed, bidding alone","E",G("Joint venture","Joint ventures/Consortium and Special Purpose Vehicles are not allowed to tender."),GST,PAN,t=tBSI())
# --- BIS Noida
s="BIS NITS Noida tender"
tBIS=lambda: svc("Annual Maintenance of Electrical Services for NITS Noida",est=12*L,emd=24000)
BIS="Should have a valid registration with CPWD/PWD (NCTD)/CCU of Ministry of Environment and Forest as minimum Class-IV contractor or equivalent in Uttar Pradesh, PWD. Or Non-CPWD registered contractors shall have to fulfill the criteria of satisfactory execution of works in the last 7 years ending on 30 November 2026, as given below:- Three similar works, each of value not less than Rs. 4,80,000.00 or Two similar works, each of value not less than Rs. 7,20,000.00 or One similar work of value not less than Rs. 9,60,000.00"
EM=lambda v,d="2025-03-31",n="Annual maintenance of electrical installations at BSNL Bhavan Noida",c="BSNL": W(v,date=d,name=n,client=c)
o(s,"Class-IV or works: CPWD Class III holder","E",G("Registration or experience",BIS),cert("CPWD Class III enlistment (Electrical)"),t=tBIS())
o(s,"Class-IV or works: no class, one 12 lakh electrical AMC","E",G("Registration or experience",BIS),EM(12*L),t=tBIS())
o(s,"contract labour licence held","E",Q("Labour licence","Should have a valid licence under Contract Labour (Regulation & Abolition) Act, 1970 for deploying the personnel to provide the Manpower Services in Delhi/NCR/Uttar Pradesh."),cert("Contract Labour (Regulation & Abolition) Act licence",state="Uttar Pradesh"),t=tBIS())
o(s,"PAN","E",G("PAN card","Should have a valid PAN issued by the Income tax Department, (self-attested copies has to be attached)."),PAN,t=tBIS())
o(s,"not blacklisted (only the company knows)","O",G("Not blacklisted","Should not have been blacklisted by the Deptts/Ministries of the Govt. of India/State Govt./PSUs (Declaration has to be submitted in the specified format)."),t=tBIS())
# --- IIT Delhi
s="IIT Delhi NIT"
tI=lambda: tender(title="Renovation of toilets and laboratory in academic block at IIT Delhi",est=2.05*CR,emd=410362)
IIT="Firms/Contractors must have completed satisfactorily one similar work of value not less than Rs.1,64,14,000/- or two similar works each of value not less than Rs.1,23,11,000/- or three similar works each of value not less than Rs.82,07,000/- during last 7 years ending last day of the month previous to the one in which tender is invited."
R=lambda v,d="2024-06-30",n="Renovation of hostel building at JNU Delhi",c="JNU New Delhi",**k: W(v,date=d,name=n,client=c,**k)
o(s,"two at 1.30 Cr","E",X(IIT),R(1.3*CR),R(1.3*CR,"2023-02-28","Renovation of lecture hall building at DTU"),t=tI())
o(s,"three at 80 lakh","N",X(IIT),R(80*L),R(80*L,"2025-01-31","Renovation of library building"),R(80*L,"2023-01-31","Repair of staff quarters building"),t=tI())
GOV=IIT+" Work means, work done only under Government/ Central Public Sector Undertaking / State Public Sector Undertaking / Central Autonomous bodies / State Autonomous bodies / City Development Authority / Municipal Cooperation of City formed under any act by Central / State Government."
o(s,"govt-only: Municipal Corporation client","E",X(GOV),R(1.8*CR,c="Municipal Corporation of Delhi"),t=tI())
o(s,"govt-only: private builder client","N",X(GOV),R(1.8*CR,c="Ansal Housing Pvt Ltd"),t=tI())
# --- ISRO
s="ISRO nite0110"
tS=lambda: tender(title="Electrification of laboratory building",est=92.68*L,emd=1.85*L)
ISR="Should have satisfactorily completed the works as mentioned below during the last 7 years ending previous day of last date of submission of bids. i. Three similar works each costing not less than 40% of the estimated cost, i.e. Rs. 37.07 Lakhs (or) ii. Two similar works each costing not less than 60% of the estimated cost, i.e. Rs. 55.61 Lakhs (or) iii. One similar work costing not less than 80% of the estimated cost, i.e. Rs. 74.14 Lakhs."
E_=lambda v,d="2024-06-30",n="Electrification of hostel building at NIT Surathkal",c="NIT Surathkal",**k: W(v,date=d,name=n,client=c,**k)
o(s,"one at 80 lakh","E",X(ISR),E_(80*L),t=tS())
o(s,"two at 50 lakh","N",X(ISR),E_(50*L),E_(50*L,"2025-05-31","Electrification of admin building"),t=tS())
o(s,"7% uplift: 60 lakh done June 2022","E",X(ISR+" The value of executed works shall be brought to current costing level by enhancing the actual value of work at simple rate of 7% per annum, calculated from the date of completion to last date of submission of bids."),E_(60*L,"2022-06-15"),t=tS())
# --- DJB
s="Delhi Jal Board circular 21.07.25"
P_=lambda v,d="2024-06-30",n="Providing and laying DI water supply pipeline at Rohini",c="Delhi Jal Board",**k: W(v,date=d,name=n,client=c,**k)
tP=lambda: tender(title="Laying of water supply pipeline in Dwarka",est=10*CR)
DJ="The bidder is required to have experience of such works either in water or sewerage sector i.e. such work contracts awarded and commissioned successfully during the last seven years ending last day of month previous to the one in which tenders are invited are as under: a) One completed commissioned work of pipeline laying of cost not less than the amount equal to 80% of the estimated cost put to tender or more OR b) Two completed commissioned works of pipeline laying of each costing not less than the amount equal to 60% of the estimated cost put to tender OR c) Three completed & commissioned works of pipeline laying of each costing not less than the amount equal to 40% of the estimated cost put to tender."
o(s,"pipeline 8.5 Cr of 10","E",X(DJ),P_(8.5*CR),t=tP())
o(s,"pipeline two at 5 Cr of 10","N",X(DJ),P_(5*CR),P_(5*CR,"2025-06-30","Laying of sewer pipeline at Najafgarh"),t=tP())
WTP="The bidder should have experience of construction/testing/ commissioning of WTP i.e. such work contracts awarded and commissioned successfully during the last seven years ending last day of month previous to the one in which tenders are invited are as under: (a) one work of minimum 80% capacity (MLD) commissioned OR (b) Two works of minimum 60% capacity each (MLD) commissioned OR (c) Three works of minimum 40% capacity (MLD) commissioned each"
tW=lambda: tender(title="Construction of 20 MLD Water Treatment Plant at Sonia Vihar",est=30*CR)
o(s,"WTP capacity: 25 MLD against 20 MLD","E",X(WTP),W(32*CR,date="2024-03-31",name="Construction of 25 MLD water treatment plant at Agra",client="UP Jal Nigam"),t=tW())
o(s,"WTP capacity: 10 MLD against 20 MLD","N",X(WTP),W(12*CR,date="2024-03-31",name="Construction of 10 MLD water treatment plant at Agra",client="UP Jal Nigam"),t=tW())
# --- SECI
s="SECI 10 MW O&M Badi Sid QR"
tE=lambda: svc("Operation and Maintenance of 10 MW Grid Connected Ground Mounted Solar PV Project at Badi Sid",est=4.8*CR,years=5)
MA="The Minimum Average Annual Turnover (MAAT) of the bidder in the last three financial years (i.e. FY 2023-24, 2024-25 and 2025-26) should be INR 2,41,00,000/- (Indian Rupees Two Crores Forty-One Lakhs Only). MAAT shall mean Revenue from Operations as incorporated in the profit & loss account excluding other income, e.g. sale of fixed assets."
o(s,"MAAT 2.41 Cr, has 3/3/3","E",M("Minimum average annual turnover",MA,2.41*CR),*T5(3,3,3),t=tE())
o(s,"MAAT 2.41 Cr, has 2/2/2","N",M("Minimum average annual turnover",MA,2.41*CR),*T5(2,2,2),t=tE())
o(s,"net worth positive","E",M("Net worth","The net worth for the last financial year should be positive. Net Worth of the Bidder shall be calculated as per the Companies Act, 2013."),F("net_worth",1*CR),t=tE())
o(s,"working capital 30.17 lakh, has 50","E",M("Working capital","The bidder should have a minimum Working Capital of INR 30,17,000/- (Indian Rupees Thirty Lakhs Seventeen Thousand only) as per the last audited financial statement.",3017000),F("working_capital",50*L),t=tE())
# --- NHAI
s="NHAI RFP 811 (Kaithal VUP EPC)"
tN=lambda: tender(title="Construction of 4-Lane VUP at Km 13+000 including service road on Kaithal to Rajasthan border section of NH-152 on EPC mode",est=12.15*CR,emd=12*L)
NC="Bidders who inter alia meet the minimum qualification criteria will be qualified only if their available BID capacity is more than the total BID value. Assessed Available BID capacity = (A*N*2.5 – B + C), Where N= Number of years prescribed for completion of work for which Bid is invited. A = Maximum value of civil engineering works excluding the amount of bonus received, if any, in respect of EPC Projects executed in any one year during the last five years taking into account the completed as well as works in progress. B = Value of existing commitments. C = The amount of bonus received, if any, in EPC Projects during the last 5 years."
o(s,"bid capacity 2.5: 10 Cr, B 5","E",M("Bid capacity",NC),*T5(10,9,8,8,7),F("active_commitments_b",5*CR),t=tN())
o(s,"bid capacity 2.5: 5 Cr, B 6","N",M("Bid capacity",NC),*T5(5,4,4,3,3),F("active_commitments_b",6*CR),t=tN())
NW="The Bidder shall have a minimum Net Worth (the “Financial Capacity”) of Rs. 0.61 Cr. (Rs. sixty one lakh only) at the close of the preceding financial year."
o(s,"net worth 61 lakh, has 1 Cr","E",M("Net worth",NW,61*L),F("net_worth",1*CR),t=tN())
o(s,"net worth 61 lakh, has 40 lakh","N",M("Net worth",NW,61*L),F("net_worth",40*L),t=tN())
NT="The Bidder shall have a minimum Average Annual Turnover (updated to the price level of the year based on factors indicated in table below) of Rs. 2.43 crore (Rs. two crore and forty three lakh only) for the last 5 (five) financial years."
o(s,"AAT 2.43 over 5 yrs, has 3 each","E",M("Average annual turnover",NT,2.43*CR),*T5(3,3,3,3,3),t=tN())
o(s,"AAT 2.43 over 5 yrs, has 1.5 each","N",M("Average annual turnover",NT,2.43*CR),*T5(1.5,1.5,1.5,1.5,1.5),t=tN())
NX="at least either of the following: two similar completed works costing not less than amount equal to 25% each i.e. Rs. 3.04 crore (Rupees three crore and four lakh only) of Estimated Project Cost; OR one similar completed work costing not less than amount equals to 35% of Estimated Project Cost Rs. 4.25 Crore shall have been completed from the Eligible Projects in the last 5 (five) financial years preceding the Bid Due Date or till the Bid Due Date."
V=lambda v,d="2024-06-30",n="Construction of vehicular underpass and service road on NH-44 at Karnal",c="NHAI",**k: W(v,date=d,name=n,client=c,**k)
o(s,"similar 25%/35%: one VUP 5 Cr","E",X(NX),V(5*CR),t=tN())
o(s,"similar 25%/35%: one VUP 3.5 Cr","N",X(NX),V(3.5*CR),t=tN())
# --- Railways
s="DFCCIL tender / GCC eligibility"
RW="The Tenderer must have successfully completed or substantially completed any one of the following categories of work(s) during last 07 (seven) years, ending last day of month previous to the one in which tender is invited: (i) Three similar works costing not less than the amount equal to 30% of advertised value of the tender, or (ii) Two similar works costing not less than the amount equal to 40% of advertised value of the tender, or (iii) One similar work costing not less than the amount equal to 60% of advertised value of the tender."
o(s,"30/40/60: one at 6.5 of 10","E",X(RW),W(6.5*CR))
o(s,"30/40/60: one at 5.5 of 10","N",X(RW),W(5.5*CR))
VN="The tenderer must have minimum average annual contractual turnover of V/N or V whichever is less; where V= Advertised value of the tender in crores of Rupees N= Number of years prescribed for completion of work for which bids have been invited. The average annual contractual turnover shall be calculated as an average of “total contractual payments” in the previous three financial years, as per the audited balance sheet."
o(s,"V/N turnover, N=2, avg 6 of need 5","E",M("Annual contractual turnover",VN),*T5(6,6,6),t=tender(years=2))
o(s,"V/N turnover, N=1, avg 6 of need 10","N",M("Annual contractual turnover",VN),*T5(6,6,6))
s="MahaRail T142 EQC"
MR="The Bidder must have received contractual payments in the previous three financial years and the current financial year up to the end of the previous month in which tender is invited, at least 150% of the advertised value of the tender."
o(s,"150% payments: 18 Cr in three years of 15","E",M("Contractual payments",MR),*T5(6,6,6))
o(s,"150% payments: 6 + 1 this year of 15","N",M("Contractual payments",MR),*turnover(y2027=1*CR,y2026=2*CR,y2025=2*CR,y2024=2*CR))
MC="The Bidders must have available bid capacity equal to or more than the total bid value of the present tender. The available bid capacity shall be calculated as under: Available Bid Capacity = [A x N x 2] – B Where, A = Maximum value of Civil construction works executed and payment received in any one financial year i.e Current Financial Year & during the last three financial years; N= Number of years prescribed for completion of work; B = Value of existing commitments and balance amount of ongoing works with the Bidder to be completed in next ‘N’ years."
o(s,"AxNx2-B: 12 Cr, B 4","E",M("Bid capacity",MC),*T5(12,11,10),F("active_commitments_b",4*CR))
RB="The Bidder must have successfully completed / physically completed / substantially completed any of the following during last 07 (seven) years, ending last day of month, previous to the month in which tender is invited: Three similar works each costing not less than the amount equal to 20% of advertised value of the tender, or Two similar works each costing not less than the amount equal to 25% of advertised value of the tender, or One similar work costing not less than the amount equal to 40% of advertised value of the tender. Similar Work: Construction of Road Over Bridge (ROB) / Rail Viaduct / Road Viaduct / Railway or Roadway Bridges / Flyover with any Government, Semi Government or Public Sector Undertaking (PSU) organisation shall be treated as similar work."
tR=lambda: tender(title="Construction of Road Over Bridge in lieu of LC 25 at Wardha",est=10*CR)
o(s,"ROB 20/25/40: one ROB 4.5 Cr PWD","E",X(RB),W(4.5*CR,name="Construction of ROB at Nagpur",client="PWD Nagpur"),t=tR())
o(s,"ROB 20/25/40: only a road work","N",X(RB),W(8*CR,name="Construction of CC road at Pune",client="PWD Pune"),t=tR())
# --- MP Jal Nigam
s="MP Jal Nigam NIT 25 (NDB)"
MP="Certificate for average turnover: Average turnover of the firm in the last three years, i.e., 2023-24, 2024-25 and 2025-26 shall be at-least 50% of the estimated cost at current Price level. The previous years to 2025-26 shall be given weight-age of 10% per year to bring them to current price level of 2025-26, which shall be assessed on the basis of duly certified copy of Audit Report / balance sheet certified by the Chartered Accountant."
o(s,"50% turnover, 10%/yr weightage, 6/5/5","E",M("Average turnover",MP),*T5(6,5,5))
o(s,"50% turnover, 10%/yr weightage, 2/2/2","N",M("Average turnover",MP),*T5(2,2,2))
# --- MCGM
s="MCGM ETH 8000098630"
tM=lambda: tender(title="Construction of labour chowky and repairs of structure at Malabar Hill Reservoir",est=2.9986*CR)
MX="satisfactorily executed the work of similar nature in MCGM /Semi Govt. /Govt. /Public Sector Organizations during last seven (7) years ending last day of month previous to the one in which bids are invited as a prime Contractor. A. Three similar work completed works each of value not less than the value equal to 30% of estimated cost put to tender i.e.Rs.89,95,800/- Or B. Two similar work completed works each of value not less than the value equal to 35% of estimated cost put to tender i.e. Rs.1,04,95,100/- Or C.One similar work completed work of value equal and or not less than the 50% of estimated cost put to tender i.e.Rs.1,49,93,000/-"
o(s,"30/35/50: one building repair 1.6 Cr","E",X(MX),R(1.6*CR,n="Structural repairs of municipal school building at Dadar",c="MCGM"),t=tM())
o(s,"30/35/50: two at 85 lakh","N",X(MX),R(85*L,"2026-06-30","Structural repairs of market building",c="MCGM"),R(85*L,"2026-05-31","Construction of ward office building",c="MCGM"),t=tM())
o(s,"turnover 30% = 89.96 lakh","E",M("Annual turnover","Achieved an average annual financial turnover as certified by ‘Chartered Accountant’ (in all classes of civil engineering construction works only) equal to 30% of the estimated cost i.e.Rs.89,95,800/- of work in last three (3) financial years immediately preceding the Financial Year in which bids are invited.",8995800),*T5(1.3,1.2,1.1),t=tM())
# --- GeM
s="GeM bids CAG 7876591 / ICMR 6306655 / CAG 7582260"
tG=lambda ti="Security Manpower Service - Unarmed Security Guard",est=72.5*L: svc(ti,est=est,emd=3.6*L)
o(s,"GeM min turnover 200 lakh, avg 2.5 Cr","E",M("Minimum Average Annual Turnover","Minimum Average Annual Turnover of the bidder (For 3 Years) 200 Lakh (s)",200*L),*T5(2.7,2.5,2.3),t=tG())
o(s,"GeM 300 lakh, MSE exemption No, micro with 2 Cr","N",M("Minimum Average Annual Turnover","Minimum Average Annual Turnover of the bidder (For 3 Years) 300 Lakh (s). MSE Exemption for Years of Experience and Turnover No. Startup Exemption for Years of Experience and Turnover No.",300*L),*T5(2,2,2),udyam("Micro","services"),t=tG("Manpower Outsourcing Services",78*L))
o(s,"GeM 100 lakh, MSE exemption Yes, micro service 50 lakh","E",M("Minimum Average Annual Turnover","Minimum Average Annual Turnover of the bidder (For 3 Years) 100 Lakh (s). MSE Exemption for Years Of Experience and Turnover Yes.",100*L),*T5(.5,.5,.5),udyam("Micro","services"),t=tG("Manpower Outsourcing Services",50*L))
GX="The bidder must have successfully executed similar services during last three years (prior to the bid opening): 1. Three similar completed services costing not less than the amount equal to 40% (forty percent) of the estimated cost; or 2. Two similar completed services costing not less than the amount equal to 50% (fifty percent) of the estimated cost; or 3. One similar completed service costing not less than the amount equal to 80% (eighty percent) of the estimated cost."
o(s,"GeM 40/50/80: one security service 70 of 72.5 lakh","E",X(GX,"Past experience of similar services"),W(70*L,date="2025-10-31",name="Providing unarmed security guard services at AIIMS Bhopal",client="AIIMS Bhopal"),t=tG())
# --- own wording
s="own knowledge (typical state PWD / municipal / labour)"
o(s,"PSARA expired","N",Q("PSARA licence","The agency must possess a valid licence under the Private Security Agencies (Regulation) Act, 2005 (PSARA) on the date of submission of bid."),cert("PSARA licence",until="2026-06-01"),t=tG())
o(s,"EPF registration","E",Q("EPF registration","The bidder must be registered with the Employees Provident Fund Organisation (EPFO) and enclose a copy of the EPF registration certificate."),cert("EPF registration (EPFO)",until=None),t=tG())
o(s,"GST registration","E",G("GST","The bidder should have valid GST registration. Copy of GST registration certificate to be uploaded."),GST)
o(s,"Rajasthan PWD AA class held","E",G("Registration class","Contractors registered in Class 'AA' or 'A' with PWD Rajasthan are eligible to participate in the bid."),cert("PWD Rajasthan Class AA registration"))
o(s,"solvency 40%: has 3 Cr of 4","N",M("Solvency","The bidder shall furnish a bank solvency certificate from any scheduled bank for not less than 40% of the estimated cost put to tender."),F("solvency_inr",3*CR,issued_on="2026-10-15"))
o(s,"hot mix plant owned or leased","O",req("Plant and equipment","technical","The bidder should own or have on assured lease a computerised drum mix / batch type hot mix plant of minimum 60 TPH capacity within 60 km of the work site, supported by invoice and RTO documents."),*T5(5,5,5))
s="own knowledge (Hindi, UP/MP/Rajasthan style)"
H1="निविदाकार का विगत तीन वित्तीय वर्षों का औसत वार्षिक टर्नओवर न्यूनतम रू. 3.00 करोड़ होना अनिवार्य है।"
o(s,"Hindi avg turnover 3 Cr, has 4","E",M("औसत वार्षिक टर्नओवर",H1,3*CR),*T5(4,4,4))
o(s,"Hindi avg turnover 3 Cr, has 2","N",M("औसत वार्षिक टर्नओवर",H1,3*CR),*T5(2,2,2))
H2="निविदाकार द्वारा विगत सात वर्षों में समान प्रकृति का कम से कम एक कार्य पूर्ण किया गया हो जिसकी लागत अनुमानित लागत के 80 प्रतिशत से कम न हो, अथवा दो कार्य जिनमें प्रत्येक की लागत अनुमानित लागत के 50 प्रतिशत से कम न हो।"
o(s,"Hindi similar 80/50: one 8.5 of 10","E",X(H2,"समान कार्य का अनुभव"),W(8.5*CR))
o(s,"Hindi similar 80/50: two at 4","N",X(H2,"समान कार्य का अनुभव"),W(4*CR),W(4*CR,"2025-03-31","Construction of CC road at Satara"))
o(s,"Hindi UP PWD class A","E",G("पंजीयन","निविदाकार का लोक निर्माण विभाग, उत्तर प्रदेश में 'ए' श्रेणी में पंजीकृत होना अनिवार्य है।"),cert("UP PWD Class A registration",state="Uttar Pradesh"))
o(s,"Hindi GST","E",G("जीएसटी पंजीयन","निविदाकार के पास वैध जीएसटी पंजीयन प्रमाण पत्र होना चाहिए।"),GST)
o(s,"Hindi solvency 2 Cr, has 3","E",M("शोधन क्षमता प्रमाण पत्र","अनुसूचित बैंक द्वारा जारी न्यूनतम रू. 2.00 करोड़ का शोधन क्षमता (सॉल्वेंसी) प्रमाण पत्र संलग्न करना होगा।",2*CR),F("solvency_inr",3*CR,issued_on="2026-11-01"))
s="CPWD CCU Dehradun DG set criteria"
DG="Agency should have satisfactorily completed the similar works as mentioned below during the last 7 years ending on 30.11.2026. Three similar works each costing not less than Rs. 6.95 Lacs OR Two similar works each costing not less than Rs. 10.43 Lacs OR One similar works each costing not less than Rs. 13.91 Lacs. Similar work shall mean SITC of DG Set of capacity not less than 160 KVA."
tD=lambda: tender(title="SITC of 160 KVA DG set at Forest Research Institute",est=17.4*L)
o(s,"DG set 250 KVA 20 lakh","E",X(DG),W(20*L,name="SITC of 250 KVA DG set at ONGC Dehradun",client="ONGC"),t=tD())
o(s,"DG set 62.5 KVA only","N",X(DG),W(20*L,name="SITC of 62.5 KVA DG set at ONGC Dehradun",client="ONGC"),t=tD())
o("CPWD CCU Dehradun","GST in the State or an undertaking; holds other-state GST","O",G("GST registration","GST registration Certificate of the state in which the work is to be taken up, if already obtained by the bidder. If the bidder has not obtained GST registration in the state in which the work is to be taken up, then in such a case the bidder shall scan and upload undertaking along with other bid documents."),GST,t=tender(title="Construction of office building at Solan, Himachal Pradesh"))

# ================= TRAPS
PC="Three similar completed works each costing not less than 40% of the estimated cost, or two similar completed works each costing not less than 60% of the estimated cost, or one similar completed work costing not less than 80% of the estimated cost, during the last seven years ending last day of the month previous to the one in which tenders are invited."
x("subcontract experience excluded","N",X(ISR+" Work executed as sub-contract or joint venture will not merit for eligibility / evaluation."),E_(90*L,role="subcontract"),t=tS())
x("JV experience excluded","N",X(ISR+" Work executed as sub-contract or joint venture will not merit for eligibility / evaluation."),E_(90*L,role="jv",share_pct=60),t=tS())
JS=" Value of a completed work done by a Member in an earlier JV shall be reckoned only to the extent of the concerned member's share in that JV."
x("JV share 40% of 10 Cr against 6","N",X(RW+JS),W(10*CR,role="jv",share_pct=40))
x("JV share 60% of 12 Cr against 6","E",X(RW+JS),W(12*CR,role="jv",share_pct=60))
x("JV share not given","O",X(RW+JS),W(12*CR,role="jv"))
x("ongoing work for completed-work clause","N",X(PC),W(9*CR,date=None,completion_status="ongoing"))
x("substantially completed allowed","E",X(RW),W(7*CR,completion_status="substantial"))
x("work finished 15 Nov 2019, window opens 1 Dec 2019","N",X(PC),W(9*CR,date="2019-11-15"))
x("work finished 5 Dec 2019, inside window","E",X(PC),W(9*CR,date="2019-12-05"))
IP=PC.replace("ending last day of the month previous to the one in which tenders are invited","ending on previous day of last day of submission of bids")
x("window ends day before closing; done 10 Jan 2020","N",X(IP),W(9*CR,date="2020-01-10"))
x("window ends day before closing; done 20 Jan 2020","E",X(IP),W(9*CR,date="2020-01-20"))
x("completion date missing","O",X(PC),W(9*CR,date=None))
x("only completion year 2019 known","O",X(PC),W(9*CR,date=None,completion_year=2019))
x("only completion year 2022 known","E",X(PC),W(9*CR,date=None,completion_year=2022))
def un(f): f.verification_status="needs_confirmation"; return f
x("work not confirmed yet","O",X(PC),un(W(9*CR)))
x("two at 60%: 6.1 and 5.9","N",X(PC),W(6.1*CR),W(5.9*CR,"2025-01-31","Construction of CC road at Nagpur"))
x("three exactly at 40%","E",X(PC),W(4*CR),W(4*CR,"2025-01-31","Construction of CC road at Nagpur"),W(4*CR,"2023-01-31","Construction of CC road at Akola"))
x("three small works do not add up","N",X(PC),W(3*CR),W(3*CR,"2025-01-31","Construction of CC road at Nagpur"),W(3*CR,"2023-01-31","Construction of CC road at Akola"))
x("similar = road; company has building","N",X(PC+" Similar work shall mean construction of roads."),B(9*CR))
x("similar = bituminous; company has CC road","N",X(PC+" Similar work shall mean construction / strengthening of bituminous (flexible pavement) roads only. Cement concrete roads will not be considered."),W(9*CR))
x("five storeys needed; G+2","N",X(BSI+" “Similar Work” shall mean construction of minimum one multi-storeyed RCC framed structure building having five storeys."),B(45*CR,n="Construction of G+2 RCC framed hospital building at Patna"),t=tBSI())
x("dia 400 mm 10 km: has 300 mm 12 km","N",X("The bidder should have laid and commissioned at least 10 km of DI pipeline of 400 mm diameter or above in a single contract during the last seven years."),P_(9*CR,n="Laying of 300 mm dia DI pipeline 12 km at Bhopal"),t=tP())
x("dia 400 mm 10 km: has 450 mm 15 km","E",X("The bidder should have laid and commissioned at least 10 km of DI pipeline of 400 mm diameter or above in a single contract during the last seven years."),P_(9*CR,n="Laying of 450 mm dia DI pipeline 15 km at Bhopal"),t=tP())
x("bridge span 30 m: has 25 m","N",X("The bidder must have completed at least one bridge of minimum span 30 m during the last ten years."),W(9*CR,name="Construction of major bridge with 25 m span on river Wardha"),t=tR())
x("STP needed, company has WTP","N",X("In case of Construction of STP the bidder should have experience of construction/testing/commissioning of STP during the last seven years: one work of minimum 80% capacity (MLD) commissioned. Experience of water treatment plants shall not be considered."),W(40*CR,name="Construction of 40 MLD water treatment plant at Agra",client="UP Jal Nigam"),t=tender(title="Construction of 20 MLD Sewage Treatment Plant at Kanpur",est=40*CR))
x("solar O&M: 12 months satisfactory operation needed","O",X("The bidder should have experience in Operations & Maintenance of Grid Connected Ground Mounted Solar Power projects for cumulative Capacity not less than 05 (Five) MW in last seven years as on last date of bid submission. However, such Grid connected Solar PV Power Plant capacity must have been in satisfactory operations for at least 12 (Twelve) months prior to the last date of bid submission."),W(3*CR,date="2026-10-31",name="O&M of 10 MW grid connected ground mounted solar plant at Jodhpur",client="RRECL"),t=tE())
x("cumulative 15 Cr in five years: 6+5+5","E",X("The bidder must have completed road works of cumulative value not less than Rs. 15 Crore during the last five years ending on the bid due date."),W(6*CR,"2024-06-30"),W(5*CR,"2025-01-31","Construction of CC road at Nagpur"),W(5*CR,"2023-01-31","Construction of CC road at Akola"))
x("cumulative 15 Cr in five years: one is too old","N",X("The bidder must have completed road works of cumulative value not less than Rs. 15 Crore during the last five years ending on the bid due date."),W(6*CR,"2024-06-30"),W(5*CR,"2025-01-31","Construction of CC road at Nagpur"),W(5*CR,"2020-01-31","Construction of CC road at Akola"))
x("work in hilly terrain","O",X("The bidder must have completed at least one road work costing not less than Rs. 4 Crore in hilly terrain at an altitude above 1500 m during the last seven years."),W(9*CR))
x("private listed company certificate conditions","O",X(RW+" Work experience certificate from private individual shall not be considered. However, work experience certificate issued by Public listed company having average annual turnover of Rs. 500 crore and above in last 3 financial years, listed on NSE or BSE, incorporated at least 5 years prior to the date of closing of tender, shall also be considered."),W(9*CR,client="Tata Steel Ltd"))
# turnover
PA="Minimum Average Annual Turnover of the bidder (For 3 Years) 50 Lakh (s). MSE Exemption for Years Of Experience and Turnover Yes | Partial | Experience - 2 year (s) | Turn over value - 25 (in lakhs)."
x("GeM partial MSE relief: micro avg 30 lakh","E",M("Minimum Average Annual Turnover",PA,50*L),*T5(.3,.3,.3),udyam("Micro","services"),t=tG())
x("GeM partial MSE relief: micro avg 20 lakh","N",M("Minimum Average Annual Turnover",PA,50*L),*T5(.2,.2,.2),udyam("Micro","services"),t=tG())
x("GeM partial MSE relief: medium avg 30 lakh","N",M("Minimum Average Annual Turnover",PA,50*L),*T5(.3,.3,.3),udyam("Medium","services"),t=tG())
YE="Minimum Average Annual Turnover of the bidder (For 3 Years) 100 Lakh (s). MSE Exemption for Years Of Experience and Turnover Yes. Under MSE category, only manufacturers for goods and Service Providers for Services are eligible. Traders are excluded from the purview of this Policy."
x("MSE relief: trader micro below","N",M("Minimum Average Annual Turnover",YE,100*L),*T5(.5,.5,.5),udyam("Micro","trading"),t=tender(title="Supply of office furniture",kind="goods",est=80*L))
x("startup relief: DPIIT startup below","E",M("Minimum Average Annual Turnover","Minimum Average Annual Turnover of the bidder (For 3 Years) 100 Lakh (s). Startup Exemption for Years Of Experience and Turnover Yes.",100*L),*T5(.5,.5,.5),fact("registration","startup","DIPP12345"),t=tG())
x("250 lakhs against avg 2.4 Cr","N",M("Annual turnover","Average annual turnover of last three financial years shall not be less than Rs. 250 lakhs.",250*L),*T5(2.4,2.4,2.4))
x("INR 2.5 million against 26 lakh","E",M("Annual turnover","Average annual turnover of the last three financial years shall not be less than INR 2.5 million."),*T5(.26,.26,.26))
x("each of last three years 3 Cr: 5/4/2.8","N",M("Annual turnover","The bidder must have had an annual turnover of not less than Rs. 3 Crore in each of the last three financial years.",3*CR),*T5(5,4,2.8))
x("any one of last five years 4.5: 5/2/1","E",M("Annual turnover","The bidder should have achieved a minimum annual financial turnover of Rs. 4.5 Crore in any one year during the last five years.",4.5*CR),*T5(2,5,1,1,1))
AV="Average annual turnover during the last three financial years ending 31st March 2026 shall not be less than Rs. 3 Crore."
x("turnover on file only for old years","O",M("Annual turnover",AV,3*CR),*turnover(y2021=5*CR,y2022=5*CR,y2023=5*CR))
x("one of three years missing, 4+4","O",M("Annual turnover",AV,3*CR),*T5(4,4))
x("turnover unconfirmed","O",M("Annual turnover",AV,3*CR),*[un(f) for f in T5(4,4,4)])
x("window ends 31 March 2025; big 2026 does not count","N",M("Annual turnover",AV.replace("2026","2025"),3*CR),*T5(9,2,2,2))
x("named years 2022-23 to 2024-25","E",M("Annual turnover","Average annual turnover for the financial years 2022-23, 2023-24 and 2024-25 should be at least Rs. 3 Crore.",3*CR),*T5(.5,5,4,3))
x("percent of an estimate not published","O",M("Annual turnover","Average annual financial turnover during the last 3 years should be at least 30% of the estimated cost."),*T5(4,4,4),t=tender(est=None))
x("turnover from own manufacture of pipes only","O",M("Annual turnover","The average annual turnover from manufacture and sale of HDPE pipes alone (excluding civil works and trading) shall be not less than Rs. 3 Crore in the last three years.",3*CR),*T5(4,4,4))
x("turnover AND net worth, net worth short","N",M("Financial standing","The bidder shall have average annual turnover of not less than Rs. 3 Crore in the last three financial years and net worth of not less than Rs. 1 Crore as on 31.03.2026."),*T5(4,4,4),F("net_worth",50*L))
x("turnover AND net worth, net worth not on file","O",M("Financial standing","The bidder shall have average annual turnover of not less than Rs. 3 Crore in the last three financial years and net worth of not less than Rs. 1 Crore as on 31.03.2026."),*T5(4,4,4))
x("turnover OR solvency, solvency ok","E",M("Financial standing","The bidder shall have either an average annual turnover of not less than Rs. 5 Crore in the last three financial years or a solvency certificate of not less than Rs. 2 Crore."),*T5(4,4,4),F("solvency_inr",2.5*CR,issued_on="2026-11-01"))
x("liquidity any one: turnover route short, others unknown","O",M("Liquidity","The Bidder shall be required to demonstrate at least one of the following parameters: i. minimum annual turnover of INR 5 Crore during the previous financial year; ii. PBDIT of minimum INR 1 Crore; iii. in-principle sanction letter for a Line of Credit of minimum INR 1.5 Crore."),*T5(3,3,3))
x("profit in each of three years, one loss","N",M("Profitability","The bidder must have earned profit in each of the last three financial years."),*PF(1,0,1))
x("profit in each of three years, one year not on file","O",M("Profitability","The bidder must have earned profit in each of the last three financial years."),*PF(1,1))
x("net worth not eroded","O",M("Net worth","The net worth of the bidder should not have eroded by more than 30% in the last three years ending on 31st March 2026."),F("net_worth",3*CR))
x("working capital short but bank line allowed","O",M("Working capital","The bidder should have a minimum Working Capital of INR 30,17,000/- as per the last audited financial statement. If the bidder’s working capital is inadequate, the bidder should supplement this with a letter from the bidder’s bank, having net worth not less than INR 500 Crores, confirming availability of the line of credit.",3017000),F("working_capital",20*L),t=tE())
SO="Solvency certificate of not less than Rs. 4 Crore issued by a scheduled bank, not older than six months from the last date of submission of bid."
x("solvency too old","N",M("Solvency",SO,4*CR),F("solvency_inr",5*CR,issued_on="2026-02-01"))
x("solvency issue date unknown","O",M("Solvency",SO,4*CR),F("solvency_inr",5*CR))
x("solvency fresh","E",M("Solvency",SO,4*CR),F("solvency_inr",5*CR,issued_on="2026-10-01"))
# bid capacity
C2="Bidders will qualify only if their available bid capacity is more than the total bid value. Available bid capacity = (A x N x 2 - B)."
x("capacity: commitments unknown","O",M("Bid capacity",C2),*T5(8,8,8))
x("capacity: exactly equal when 'more than' needed","N",M("Bid capacity",C2),*T5(6,6,6),F("active_commitments_b",2*CR))
x("capacity: six-month work, N 0.5","N",M("Bid capacity",C2),*T5(9,9,9),F("active_commitments_b",0,stated=True),t=tender(years=.5))
# registration
x("Class II or above; holds Class III","N",G("Registration","Bidder must be enlisted with PWD Maharashtra in Class II or above."),cert("PWD Maharashtra Class III registration"))
x("Class II or above; holds Class I","E",G("Registration","Bidder must be enlisted with PWD Maharashtra in Class II or above."),cert("PWD Maharashtra Class I registration"))
x("open to Class D only; holds Class A","N",G("Registration","The tender is open only to contractors registered in Class D with PWD Bihar. Contractors of higher class are not permitted to participate."),cert("PWD Bihar Class A registration"),t=tender(est=30*L))
x("electrical class needed; holds civil","N",G("Registration","Bidder must hold valid CPWD enlistment in Class I (Electrical) category. Civil (B&R) enlistment will not be accepted."),cert("CPWD Class I (Civil) enlistment"))
x("enlistment ends 5 days before closing","N",G("Registration","Enlistment of the contractors with CPWD in Class II or above should be valid on the last date of submission of bids."),cert("CPWD Class II enlistment",until="2027-01-10"))
x("enlistment ends 5 days after closing","E",G("Registration","Enlistment of the contractors with CPWD in Class II or above should be valid on the last date of submission of bids."),cert("CPWD Class II enlistment",until="2027-01-20"))
x("reserved for MSE; medium enterprise","N",G("Reservation","Procurement under this bid is reserved for purchase from Micro and Small Enterprises whose credentials are validated online through Udyam Registration."),udyam("Medium","services"),t=tG())
x("reserved for MSE; micro service provider","E",G("Reservation","Procurement under this bid is reserved for purchase from Micro and Small Enterprises whose credentials are validated online through Udyam Registration."),udyam("Micro","services"),t=tG())
x("reserved for SC contractors","O",G("Reservation","This work is reserved for contractors belonging to Scheduled Caste category. Caste certificate issued by competent authority shall be uploaded."),cert("PWD Maharashtra Class I registration"))
x("ISO from accredited body","O",Q("ISO certificate","Bidder must hold ISO 9001:2015 certificate issued by a body accredited by NABCB."),cert("ISO 9001:2015"))
x("ISO 9001, 14001 and 45001; 14001 expired","N",Q("ISO certificates","Bidder must hold valid ISO 9001:2015, ISO 14001:2015 and ISO 45001:2018 certificates."),cert("ISO 9001:2015"),cert("ISO 14001:2015",until="2026-09-30"),cert("ISO 45001:2018"))
x("in existence five years; registered 2024","N",G("Years in business","The bidder should have been in existence and in the business of construction for at least 5 years as on the last date of bid submission."),fact("registration","registration_year",num=2024))
x("JV up to three allowed; sole bidder fine","E",G("Joint venture","Joint Venture up to a maximum of three members is permitted. The lead member shall have a share of not less than 51% and each other member not less than 20%."),GST,PAN)
x("retired officer restriction","O",G("Retired officers","No Engineer of gazetted rank or other Gazetted Officer employed in Engineering duties in an Engineering Department of the Government of India is allowed to work as a contractor for a period of one year after his retirement from Government service, without previous permission."),PAN)
x("proprietor and partnership firms barred","O",G("Type of firm","Limited Liability Partnerships, Proprietorships, Partnerships, NGOs, Charitable Trusts, and Educational Societies are not allowed to participate in the bidding process."),GST)
x("OHSAS 18001 offered for ISO 45001","N",Q("ISO certificate","Bidder must hold a valid ISO 45001:2018 certificate. OHSAS 18001 certificates will not be accepted."),cert("OHSAS 18001:2007"))
# ================= WHOLE TENDERS
full=lambda: [GST,PAN,*T5(6,5,4),W(9*CR),F("solvency_inr",5*CR,issued_on="2026-10-20"),F("net_worth",3*CR),F("active_commitments_b",1*CR),cert("PWD Maharashtra Class I-A registration")]
RT=lambda: M("Annual turnover",AV,3*CR); RS=lambda: M("Solvency",SO,4*CR)
RG=lambda: G("GST","The bidder should have valid GST registration."); RC=lambda: G("Registration","Bidder must be registered with PWD Maharashtra in Class I-A or above.")
RD=lambda: G("Not blacklisted","The bidder should not have been blacklisted or debarred by any Government department.")
m("full set, all pass","E",[RT(),X(PC),RS(),RG(),RC()],*full())
m("full set with capacity 6x1x2-1=11","E",[RT(),X(PC),RS(),RG(),RC(),M("Bid capacity",C2)],*full())
m("full set, solvency stale","N",[RT(),X(PC),RS(),RG(),RC()],*[f for f in full() if f.fact_key!="solvency_inr"],F("solvency_inr",5*CR,issued_on="2026-03-01"))
m("full set plus blacklisting declaration","O",[RT(),X(PC),RS(),RG(),RD()],*full())
m("optional ISO not held","E",[RT(),X(PC),Q("ISO","Preference will be given to ISO 9001 certified firms.",mandatory=False)],*full())
m("one fail among passes","N",[RT(),X(PC),M("Net worth","Net worth of the bidder shall not be less than Rs. 5 Crore as on 31.03.2026.",5*CR)],*full())
m("work unconfirmed among passes","O",[RT(),X(PC),RG()],GST,*T5(6,5,4),un(W(9*CR)))
m("bid date unknown","O",[RT(),X(PC)],*full(),t=tender(closing=None))
m("wrong trade and enough turnover","N",[RT(),X(PC+" Similar work means construction of RCC bridges.")],*full())
m("micro firm with GeM exemption, no history","E",[M("Minimum Average Annual Turnover","Minimum Average Annual Turnover of the bidder (For 3 Years) 100 Lakh (s). MSE Exemption for Years Of Experience and Turnover Yes.",100*L),X("Years of Past Experience Required for same/similar service 3 Year (s). MSE Exemption for Years Of Experience and Turnover Yes.","Past experience")],GST,PAN,udyam("Micro","services"),*T5(.4,.4,.4),t=tG())
