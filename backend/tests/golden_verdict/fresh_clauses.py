"""Clauses written before the engine had seen them, one book per round. The style follows published notices; most wordings are our own."""
from __future__ import annotations

from tests.golden_verdict.cases import CR, GST, PAN, L, cert, tender, udyam
from tests.golden_verdict.cases import work as W
from tests.golden_verdict.clause_kit import PF, T5, F, G, M, Q, X, svc, Book


# ── Round 1: WAPCOS, IIT Dharwad, Bihar irrigation and house-style Hindi ──
FRESH_1 = Book()
o, x = FRESH_1.o, FRESH_1.x

# fresh set 1. Written before any run; quotes from WAPCOS, SBI Hyderabad, IIT Dharwad, Bihar WRD, NTPC Solapur, PRL Ahmedabad; state/Hindi ones in the usual house style.
s="WAPCOS canal"
tC=lambda: tender(title="Earthwork, Repair & Construction of Distribution Network (12 Nos. Minors) of Right Main Canal, Jharkhand and its Structures",est=13.08*CR,emd=33*L)
C_=lambda v,d="2024-06-30",n="Construction of minor canal and canal structures at Hazaribagh",c="Water Resources Department Jharkhand",**k: W(v,date=d,name=n,client=c,**k)
LQ="The Bidder should have a Financial liquidity of at least Rs. 5.23 Cr. The bidder shall provide a Financial liquidity certificate from the Bank in original issued after publishing date of NIT & to be addressed to the tendering authority quoting the name of the work"
o(s,"PAT loss clause, one loss","E",M("Profitability","The Bidder should not have incurred any loss (Profit after tax should be positive) in more than two years during the last Five financial years ending on the financial year."),*PF(1,0,1,1,1),t=tC())
WT="The contractor should have minimum annual average turnover of Rs. 6.54 Cr during the last 3 years. The bidder shall furnish a certified copy of audited financial statements in support of the claim."
o(s,"turnover 9/8/7","E",M("Turnover",WT,6.54*CR),*T5(9,8,7),t=tC())
o(s,"turnover 6/5/5","N",M("Turnover",WT,6.54*CR),*T5(6,5,5),t=tC())
WS='The contractor should also have successfully completed during last Seven years ending previous day of last date of submission of tenders of minimum values specified herein below: Three similar completed works costing not less than Rs. 5.23 Cr Or Two similar completed works of order value each not less than Rs. 6.54 Cr Or One similar completed work of order value not less than Rs. 10.46 Cr Here "Similar work" refers to Construction of Irrigation projects (including Earthwork of Canals and Canal Structures such as CD Work, Bridges, Regulators, Falls, etc.) for any Central Govt. /State Govt. /PSU or any Govt. Authority. (Completion Certificate of Executed works need to be enclosed along with work order/agreement as proof of completion)'
o(s,"canal 11 Cr for WRD","E",X(WS),C_(11*CR),t=tC())
o(s,"canal two at 6 Cr","N",X(WS),C_(6*CR),C_(6*CR,"2025-03-31","Lining of branch canal at Palamu"),t=tC())
o(s,"JV Not Allowed, alone","E",G("Joint Venture (JV)","JV Not Allowed"),GST,PAN,t=tC())
WB="The Bidder who interalia meet the minimum qualification criteria will be qualified only if their available Bid Capacity is more than the Total Tendered Value. Assessed available Bid Capacity = (A*N*1.5-B), Where N= Number of years prescribed for completion of work for which Bid is invited A= Maximum value of civil engineering works in respect of projects executed in any one year during the last five years (updated to the price level of the year indicated in table below under note) taking into account the completed as well as works in progress. B = Value of existing commitments and on-going works to be completed during the period of completion of the works for which BID is invited."
o(s,"capacity 20*1.5-5 = 25 vs 13","E",M("BID Capacity",WB),*T5(20,18,15,12,10),F("active_commitments_b",5*CR),t=tC())
o(s,"capacity 9*1.5-4 = 9.5 vs 13","N",M("BID Capacity",WB),*T5(9,8,7,6,5),F("active_commitments_b",4*CR),t=tC())
s="WAPCOS ESIA"
SO="The Agency should submit Bank Solvency Certificate from any Nationalized / Scheduled bank amounting to Rs.16,00,000/- (Rupees Sixteen Lakhs only), viz. 40% of the estimated value put to tender, issued after the date of publication of tender document as per Format in ANNEXURE - X. Further, the Solvency Certificate shall be addressed to the Tender Inviting Authority mentioning the name of the Work in the Solvency Certificate."
o(s,"solvency 10 lakh of 16","N",M("Solvency",SO,16*L),F("solvency_inr",10*L,issued_on="2026-12-22"),t=tender(est=40*L))
o(s,"power of attorney and GST: GST only","E",G("GST","GST Registration Certificate."),GST,t=tC())
s="IIT Dharwad"
DH="Three similar completed works experience in Central Government /State Government /Public sector/ undertakings/ Autonomous organizations, Limited companies each of value not less than ₹ 4,00,000/- (Or) (ii) Two similar completed works each of value not less than ₹ 6,00,000/- (Or) (iii) One similar completed work each of value not less than ₹ 800,000/-"
tD=lambda: tender(title="Empanelment for Civil Works up to 10 Lacs at IIT Dharwad",est=10*L,emd=10000)
o(s,"one 9 lakh building repair","E",X(DH),W(9*L,name="Repair of staff quarters building at Dharwad",client="KIADB, Karnataka Government"),t=tD())
o(s,"one 5 lakh","N",X(DH),W(5*L,name="Repair of staff quarters building at Dharwad",client="PWD Karnataka"),t=tD())
o(s,"turnover any one year 20 lakh","E",M("Annual Turnover","Annual Turnover in any of the last Five consecutive financial years ending 31st March 2026: Rs. 20,00,000/-",20*L),*T5(0.15,0.25,0.18,0.1,0.1),t=tD())
o(s,"electrical licence","E",Q("Electrical licence","The contractors who apply for registration under 'Electrical' category shall have to produce valid electrical license from the competent authority issued in the name of the contractor."),cert("Class A Electrical Contractor Licence",state="Karnataka"),t=tender(title="Electrical works at IIT Dharwad"))
s="Bihar WRD dredging"
tB=lambda: tender(title="Desiltation of Chandan reservoir by dredging, Banka",est=75.36*CR)
BT="Achieved in any one year a minimum annual financial turnover (in dredging/desilting work only) of at least the amount equal to 50% (fifty percent) estimated cost of work for which bid has been invited."
o(s,"dredging turnover: total turnover far below","N",M("Turnover",BT,37.68*CR),*T5(20,18,16,12,10),t=tB())
s="NTPC Solapur"
tN=lambda: tender(title="Restoration of damaged fields of E pass of ESP Unit-1, NTPC Solapur",est=70.74*L)
NT="The average annual turnover of the Bidder, should not be less than ₹ 70.74 Lakh (Rupees Seventy Lakh and Seventy-Four Thousand only) during the preceding three (3) completed financial years as on the date of Techno-commercial bid opening."
o(s,"turnover 1.0/0.9/0.8 Cr","E",M("Average annual turnover",NT,70.74*L),*T5(1,.9,.8),t=tN())
o(s,"turnover 60/50/40 lakh","N",M("Average annual turnover",NT,70.74*L),*T5(.6,.5,.4),t=tN())
s="PRL Ahmedabad"
PR="Should have had average annual financial turnover not less than 30% of the estimated cost (i.e ₹ 9.89 Lakhs) of the work during the last three years ending 31st March of preceding year (i.e. 31.03.2026)."
tR=lambda: tender(title="Electrical works at PRL Ahmedabad",est=32.97*L)
o(s,"turnover 9.89 lakh, ok","E",M("Turnover",PR,9.89*L),*T5(.5,.4,.3),t=tR())
o(s,"licence central or state","E",Q("Electrical License","The bidder shall possess a valid electrical Contractor's license of appropriate class and category issued by the Central or State Electricity Authority."),cert("Electrical Contractor Licence Class A",state="Gujarat"),t=tR())
o(s,"solvency 13.19 lakh, recent 20 lakh","E",M("Solvency","Should have a solvency of 40% of the estimated cost of the work (i.e. ₹ 13.19 Lakhs). The latest solvency certificate issued by any Scheduled Bank shall not be older than six months from the due date of submission of bids.",13.19*L),F("solvency_inr",20*L,issued_on="2026-11-10"),t=tR())
o(s,"loss clause three losses","N",M("Loss","Should not have incurred any loss in more than two years during the last five years ending 31st March 2026"),*PF(0,0,0,1,1),t=tR())
s="SBI lift"
o(s,"turnover 4.2 lakh","E",M("AVERAGE ANNUAL TURNOVERS","Should not be less than₹4.2 lakhs for the last three financial years as per the audited balance sheet. (supporting documents to be submitted)",4.2*L),*T5(.3,.2,.2),t=tender(title="Supply and installation of hydraulic elevator at Hyderabad",est=14*L))
s="state house style"
o(s,"Odisha class","E",G("Contractor class","The intending bidder must possess valid registration certificate of 'A' class or 'Special' class issued by any State Government / Central Government, valid on the date of opening of tender."),cert("Odisha PWD Class A contractor registration",state="Odisha"),t=tender(title="Improvement of road at Cuttack"))
o(s,"Hindi turnover","E",M("औसत वार्षिक टर्नओवर","निविदादाता का विगत तीन वित्तीय वर्षों का औसत वार्षिक टर्नओवर रु. 2.00 करोड़ से कम न हो। चार्टर्ड अकाउंटेंट द्वारा प्रमाणित प्रमाण पत्र संलग्न करना अनिवार्य है।",2*CR),*T5(3,3,2),t=tender(title="नाली निर्माण कार्य वार्ड 12",est=4*CR))
o(s,"Hindi similar short","N",X("निविदादाता द्वारा विगत 5 वर्षों में समान प्रकृति का कम से कम एक कार्य जिसकी लागत रु. 3.00 करोड़ से कम न हो, सफलतापूर्वक पूर्ण किया गया हो।"),W(1.5*CR,name="सीसी रोड निर्माण कार्य",client="नगर निगम रायपुर"),t=tender(title="सीसी रोड निर्माण कार्य, वार्ड 7",est=5*CR))
o(s,"Hindi GST/PAN","E",G("जीएसटी","निविदादाता के पास वैध जीएसटी पंजीयन प्रमाण पत्र होना चाहिए, जिसकी छायाप्रति अपलोड करना आवश्यक है।"),GST,t=tender(title="भवन मरम्मत कार्य"))
o(s,"EPF ESIC both held","E",G("EPF and ESIC","The bidder shall be registered with EPFO and ESIC and shall submit self attested copies of the registration certificates along with the technical bid."),cert("EPF registration"),cert("ESIC registration"),t=tender(title="Improvement of road at Cuttack"))
o(s,"Assam similar two of 4.5","E",X("The bidder should have successfully completed similar nature of works during the last 5 (five) years, either one single work of value not less than Rs. 8.00 crore or two works each of value not less than Rs. 4.00 crore."),W(4.5*CR),W(4.2*CR,date="2025-05-31",name="Construction of cement concrete road at Nagpur"))
o(s,"Punjab ISO","E",Q("ISO","The firm should be ISO 9001 certified. Copy of valid certificate to be attached with technical bid."),cert("ISO 9001:2015"))
o(s,"Kerala similar short","N",X("The bidder shall have experience in having successfully completed at least one similar work costing not less than 40% of the PAC (Rs. 4 crore) during the last 7 years."),W(2*CR))
# ---- traps
x("dredging-only turnover, total enough","O",M("Turnover",BT,37.68*CR),*T5(60,50,40,30,20),t=tB())
x("dredging 8% indexed, still only-dredging","O",M("Turnover","Achieved in any one year during last five years a minimum annual financial turnover (in canal lining work only) of Rs. 3 Cr",3*CR),*T5(9,8,7,6,5),t=tC())
x("canal work for a private client","N",X(WS),C_(11*CR,c="Adani Farms Pvt Ltd"),t=tC())
x("building work under canal definition","N",X(WS),W(20*CR,name="Construction of office building at Ranchi",client="CPWD"),t=tC())
x("scaffolding 25 m height","O",X('One (1) similar completed work of order value not less than Rs. 33 Lacs. Here "Similar work" refers to Providing Scaffolding for Construction of at least 8 story Building or Deck Slab/Bridge at Dam at a height of at least 25 m from the Natural Ground Level.'),W(50*L,name="Scaffolding for building construction at Ranchi",client="CPWD"),t=tender(title="Providing scaffolding at dam",est=41*L))
x("liquidity cert, no such fact but turnover high","O",M("Financial liquidity",LQ,5.23*CR),*T5(50,50,50),t=tC())
x("holding company route after turnover fail","O",M("Turnover",NT+" In case the bidder does not satisfy the financial criteria on its own, its holding company would be required to meet the stipulated turnover requirements.",70.74*L),*T5(.6,.5,.4),t=tN())
x("ESP internals 200 MW","O",X("Bidder should have erected/replaced/restored at least two (02) numbers of ESP Field Internals in Thermal Power Plant(s) of 200 MW or above in India within preceding 07 (seven) years. One (1) order having contract value not less than ₹ 56.59 Lakh"),W(90*L,name="Restoration of ESP at thermal power plant Chandrapur",client="MAHAGENCO"),t=tN())
x("office at Hyderabad","O",X("Supply & installation of at least one fully automatic Hydraulic elevator of value Rs. 10 lakh. The agency should have established office / Service at Hyderabad."),W(12*L,name="Supply and installation of hydraulic elevator at Pune",client="LIC"),t=tender(title="Hydraulic elevator at SBI Hyderabad",est=14*L))
x("profit AND no loss in last two, loss last year","N",M("Profit","Bidder should be a Profit-making firm and should not have made losses in any of the last two financial years."),*PF(0,1,1,1,1))
x("similar work completed one year before","O",X("One similar work of Rs. 5 crore completed in last 7 years, which should have completed at least one year of satisfactory operation as on the date of bid."),W(6*CR,date="2026-06-30"))
x("turnover in each of three years, one short","N",M("Turnover","The bidder must have achieved a turnover of not less than Rs. 5 crore in each of the last three financial years.",5*CR),*T5(9,8,4))
x("continuous 5 years GST","O",G("GST 5 years","The Bidder should have valid GST Registration Certificate, continuously during the last 5 (Five) years."),GST)
x("IT return five years","O",G("IT returns","The bidder must have PAN and must have filed IT Return during the past 5 years."),PAN)
x("Class B holder for A or Special","N",G("Class","The intending bidder must possess valid registration certificate of 'A' class or 'Special' class issued by any State Government."),cert("Odisha PWD Class B contractor registration",state="Odisha"))
x("Hindi: work inside the district","O",X("निविदादाता द्वारा विगत 5 वर्षों में रायपुर जिले के अंतर्गत समान प्रकृति का एक कार्य लागत रु. 3.00 करोड़ से कम न हो, पूर्ण किया गया हो।"),W(4*CR,name="सीसी रोड निर्माण कार्य",client="नगर निगम बिलासपुर"),t=tender(title="सीसी रोड निर्माण कार्य",est=5*CR))
x("Hindi: turnover each year","N",M("टर्नओवर","विगत तीन वित्तीय वर्षों में प्रत्येक वर्ष टर्नओवर रु. 5 करोड़ से कम न हो।",5*CR),*T5(9,8,4))
x("Hindi: JV allowed relief under shortfall","O",M("टर्नओवर","निविदादाता का औसत वार्षिक टर्नओवर विगत तीन वर्षों में रु. 5 करोड़ होना चाहिए अथवा संयुक्त उपक्रम के भागीदार का टर्नओवर मान्य होगा।",5*CR),*T5(3,3,3))
x("lined canal discharge 50 cumec","O",X("The bidder should have completed one similar work of canal lining of value Rs. 8 crore having discharge capacity of not less than 50 cumecs."),C_(9*CR),t=tC())
x("bridge with pile foundation","O",X("One work of construction of high level bridge with pile/well foundation costing not less than Rs. 8 crore in last 7 years."),W(9*CR,name="Construction of high level bridge over Kathajodi",client="Works Department Odisha"),t=tender(title="High level bridge over river",est=10*CR))
x("solvency issued before NIT publication","N",M("Solvency",SO,16*L),F("solvency_inr",30*L,issued_on="2026-06-01"),t=tender(est=40*L))
x("solvency older than 6 months","N",M("Solvency","Solvency certificate of Rs. 20 lakh issued by a scheduled bank not older than six months from the due date of submission.",20*L),F("solvency_inr",30*L,issued_on="2026-02-01"))
x("electrical licence expired","N",Q("Licence","Valid electrical contractor licence issued by the State Electricity Authority."),cert("Electrical Contractor Licence Class A","2026-06-30",state="Gujarat"),t=tR())
x("supervisor and licence","O",Q("Licence","The bidder shall hold a valid electrical contractor licence and shall employ two licensed wiremen and one electrical supervisor."),cert("Electrical Contractor Licence Class A",state="Gujarat"),t=tR())
x("turnover from single client type","O",M("Turnover","Average annual turnover of Rs. 3 crore from railway works during the last three financial years.",3*CR),*T5(9,8,7))
x("works after 1.4.2024 only","N",X("One similar work of value not less than Rs. 5 crore completed after 01.04.2024."),W(6*CR,date="2023-12-31"))
x("work completed before 7-year window","N",X("One similar work costing not less than Rs. 5 crore completed during last 7 years ending last day of month previous to the one in which tenders are invited."),W(6*CR,date="2019-10-31"))
x("subcontract barred","N",X("One similar work costing not less than Rs. 5 crore in last 7 years. Works executed as sub-contractor shall not be considered."),W(6*CR,role="subcontract"))
x("net worth positive in every one of 3 years","O",M("Net worth","The net worth of the bidder should be positive in each of the last three financial years and not eroded by more than 30%."),F("net_worth",3*CR))
x("capacity short because of commitments","N",M("Bid capacity",WB.replace("more than the Total Tendered Value","more than the Total Tendered Value")),*T5(20,18,15,12,10),F("active_commitments_b",25*CR),t=tC())


# ── Round 2: state works departments, SBI, research centres ──
FRESH_2 = Book()
o, x = FRESH_2.o, FRESH_2.x

# fresh set 2, written before any run. BARC 386, ISRO 1182C, HWB 57, SBI HVAC 2025, TMC lift; the rest in state / Hindi house style.
s="BARC 386"
tB=lambda: tender(title="Laying of underground piping with welded joints at BARC Vizag",est=17.28*CR,emd=27*L)
BS="Bank Solvency Certificate of a Nationalized Bank / Scheduled Bank for a minimum of Rs.6,91,33,840/- and should not be older than one year from the date of opening of tender."
o(s,"solvency 8 Cr, 5 months old","E",M("Solvency",BS,69133840),F("solvency_inr",8*CR,issued_on="2026-08-10"),t=tB())
o(s,"solvency 5 Cr","N",M("Solvency",BS,69133840),F("solvency_inr",5*CR,issued_on="2026-08-10"),t=tB())
BTO="Average Annual Financial Turnover of the bidder should be at least Rs.17,28,34,600/- during the immediate last 3 consecutive audited financial years ending 31st March 2026. This should be duly audited by a registered Chartered Accountant and also should have valid Unique Document Identification Number (UDIN) of the practicing Chartered Accountant"
o(s,"turnover 20/19/18","E",M("Turnover",BTO,172834600),*T5(20,19,18),t=tB())
o(s,"turnover 15/14/13","N",M("Turnover",BTO,172834600),*T5(15,14,13),t=tB())
BL="Should not have incurred any loss in more than two years during last five audited financial years ending 31st March 2026. Profit & loss statement signed by a registered Chartered Accountant only shall be considered as proof of this eligibility."
o(s,"loss: two","E",M("Loss",BL),*PF(1,0,1,0,1),t=tB())
o(s,"GST EPF ESIC held","E",G("Registrations","Certificate of Registration for GST, EPF (with provident fund code) & ESIC."),GST,cert("EPF registration"),cert("ESIC registration"),t=tB())
o(s,"PAN","E",G("PAN","Permanent Account Number (PAN)"),PAN,t=tB())
BCAP="The bidding capacity of the bidder applicable should be equal to or more than the estimated cost of the work put to tender. The bidding capacity shall be worked out by the following formula: Bidding Capacity = [A x N x 2] – B Where, A = Maximum Value of works executed in any one year during the last five years taking into account the completed as well as works in progress. N = Number of years prescribed for completion of work for which bids have been invited. B = Value of existing commitments and on-going works to be completed during the period of Completion of work for which bids have been invited. The bidding capacity shall be worked by the bidder with supporting data and shall be certified by a chartered accountant with UDIN."
o(s,"capacity 15*2-5=25 vs 17.28","E",M("Bidding capacity",BCAP),*T5(15,14,13,12,11),F("active_commitments_b",5*CR),t=tB())
o(s,"capacity 10*2-6=14 vs 17.28","N",M("Bidding capacity",BCAP),*T5(10,9,8,7,6),F("active_commitments_b",6*CR),t=tB())
o(s,"JV not acceptable, alone","E",G("Joint venture","Joint Ventures and or Consortiums are not acceptable."),GST,t=tB())
BW="The bidder should have satisfactorily completed (based on certification of performance by client of the works) 3 (Three) similar works each of value not less than Rs.6,91,33,840/- or 2 (Two) similar works each of value not less than Rs.10,37,00,760/- or 1 (One) similar work of value at least Rs.13,82,67,680/- during the last 7 (Seven) years ending on the last day of the month previous to the one in which the tenders are invited."
P_=lambda v,d="2024-06-30",n="Laying of water supply pipeline at Vizianagaram",c="Public Health Engineering Department",**k: W(v,date=d,name=n,client=c,**k)
o(s,"pipeline 14 Cr","E",X(BW),P_(14*CR),t=tender(title="Laying of water supply pipeline at Vizag",est=17.28*CR))
o(s,"pipeline one at 9 Cr","N",X(BW),P_(9*CR),t=tender(title="Laying of water supply pipeline at Vizag",est=17.28*CR))
s="ISRO Valiamala"
IT="Should have had average annual financial turnover not less than 95.00 Lakh of the work during the last three years ending 31st March of preceding year (i.e. 31/03/2026)."
o(s,"turnover 1.2/1.1/1.0 Cr","E",M("Turnover",IT,95*L),*T5(1.2,1.1,1.0),t=tender(est=3.17*CR))
o(s,"loss i.e. dates, three losses","N",M("Loss","Should not have incurred any loss in more than two years during the last five years ending 31/03/2026."),*PF(0,0,1,0,1),t=tender(est=3.17*CR))
o(s,"solvency 126.68 lakh, 3 months","E",M("Solvency","Should have a solvency of not less than 126.68 Lakh. Latest Solvency Certificate issued by any Scheduled Bank not older than Six months from the last date of submission of bids.",126.68*L),F("solvency_inr",2*CR,issued_on="2026-10-20"),t=tender(est=3.17*CR))
s="HWB Manuguru"
tH=lambda: tender(title="Construction of concrete road at HWP colony",est=53.73*L,emd=1.07*L)
HW="Should have satisfactorily completed the works of magnitude as mentioned below during the last Seven years ending last day of month previous to the one in which tenders are invited (based on certification of performance issued by client of the works): (a) One similar completed work of aggregate value not less than Rs.42.98 lakhs (b) Two similar completed works, each value not less than Rs. 32.24 lakhs (c) Three similar completed works, each value not less than Rs. 21.49 lakhs. Similar work means: Civil Construction Works/ Concrete Road Works/ Concrete Pavement works."
o(s,"one CC road 50 lakh","E",X(HW),W(50*L,name="Construction of CC road at Khammam",client="Panchayat Raj Department"),t=tH())
o(s,"one CC road 25 lakh","N",X(HW),W(25*L,name="Construction of CC road at Khammam",client="Panchayat Raj Department"),t=tH())
HT="Should have average annual financial turn over on Maintenance/construction works should be at least Rs. 26.87 lakhs during the immediate last 3 consecutive financial years. This should be duly audited by a registered Charted Accountant and scanned copy of certificate from CA to be uploaded. Year in which no turnover is shown would also be considered for working out the average."
o(s,"turnover 26.87 lakh","E",M("Turnover",HT,26.87*L),*T5(.5,.4,.4),t=tH())
o(s,"turnover 26.87 lakh short","N",M("Turnover",HT,26.87*L),*T5(.2,.15,.1),t=tH())
s="SBI HVAC"
SH="average annual turnover in last three years ending on 31.03.2026 should not be less than Rs. 1.34 Crore (Rupees one crore Thirty-Four Lakh only). The Certificate issued by Chartered Accountant (CA) should clearly mention the turnover & net profit of three financial years. Certificate must bear date of its issue. Application without CA certificate may be summarily rejected."
o(s,"turnover 2/2/2","E",M("Turnover",SH,1.34*CR),*T5(2,2,2),t=tender(title="HVAC works at SBI",est=4.46*CR))
o(s,"solvency short","N",M("Solvency","The applicant should have a minimum solvency of Rs. 1.34 Crore (Rupees one crore Thirty-Four Lakh only) of any Scheduled Commercial Bank",1.34*CR),F("solvency_inr",1*CR,issued_on="2026-11-10"),t=tender(title="HVAC works at SBI",est=4.46*CR))
s="state style"
o(s,"MP PWD registration held","E",G("Registration","Bidder must be registered with Madhya Pradesh Public Works Department in the appropriate class under centralized registration system."),cert("MP PWD centralised contractor registration Class A",state="Madhya Pradesh"),t=tender(title="Renewal of road at Sehore"))
o(s,"Gujarat class and category","N",G("Registration","The contractor should be registered in 'AA' class or above in Government of Gujarat."),cert("Gujarat R&B Class B contractor registration",state="Gujarat"),t=tender(title="Construction of approach road, Mehsana"))
o(s,"Tamil Nadu turnover any one year","E",M("Annual turnover","The tenderer should have achieved a minimum annual turnover of Rs. 4.00 Crores in any one of the last five financial years. Attested copies of audited balance sheets shall be enclosed.",4*CR),*T5(3,5,2,2,1),t=tender(title="Construction of high level bridge"))
o(s,"Maharashtra similar single tender","N",X("The contractor shall have completed satisfactorily at least one similar type of work costing not less than Rs. 250.00 lakhs under a single contract during last 5 years."),W(1.8*CR),t=tender(title="Improvement to road Km 12/00 to 18/00",est=5*CR))
o(s,"Hindi solvency","E",M("हैसियत प्रमाण पत्र","निविदादाता को राष्ट्रीयकृत बैंक द्वारा जारी रु. 50.00 लाख का सॉल्वेंसी प्रमाण पत्र प्रस्तुत करना होगा जो 6 माह से अधिक पुराना न हो।",50*L),F("solvency_inr",80*L,issued_on="2026-11-10"),t=tender(title="भवन निर्माण कार्य",est=1.2*CR))
o(s,"Hindi similar ok","E",X("ठेकेदार द्वारा पिछले 7 वर्षों में समान प्रकृति का एक कार्य रु. 80.00 लाख अथवा दो कार्य प्रत्येक रु. 50.00 लाख के पूर्ण किये गये हों।"),W(90*L,name="सीसी रोड निर्माण कार्य",client="नगर निगम भोपाल"),t=tender(title="सीसी रोड निर्माण कार्य वार्ड 3",est=1*CR))
o(s,"Hindi class C holder for A","N",G("ठेकेदार पंजीयन","लोक निर्माण विभाग मध्य प्रदेश में 'ए' श्रेणी में पंजीकृत ठेकेदार ही निविदा में भाग ले सकेंगे।"),cert("MP PWD Class C contractor registration",state="Madhya Pradesh"),t=tender(title="भवन निर्माण कार्य"))
o(s,"Rajasthan net worth","E",M("Net worth","The net worth of the bidder as per the last audited balance sheet shall not be less than Rs. 1.50 crore, certified by the statutory auditor.",1.5*CR),F("net_worth",2*CR))
o(s,"Himachal building works","N",X("The bidder must have successfully executed and completed at least three similar nature works of value not less than Rs. 2.00 crore each during the last seven years. Completion certificates issued by the Engineer-in-Charge not below the rank of Executive Engineer shall be uploaded."),W(2.5*CR),W(2.2*CR,date="2025-02-28",name="Construction of CC road at Solan",client="HPPWD"),t=tender(title="Construction of road Solan",est=5*CR))
x("welded joints in open fields","O",X(BW+' For the purpose of this eligibility criterion, similar work means "Execution of piping & associated works using welded joints in open fields".'),P_(14*CR),t=tB())
x("height 9.3 m high bay","O",X('One similar work costing not less than 253.35 Lakh. Similar work shall mean "Construction of RCC Multi - storied building / High bay structure of minimum 9.3 m height"'),W(3*CR,name="Construction of factory shed at Hosur",client="SIPCOT Tamil Nadu"),t=tender(title="Construction of high bay building",est=3.17*CR))
x("JV work not counted","N",X("One similar work costing not less than Rs. 5 crore in last 7 years. Work executed as sub-contract or joint-venture will not merit for eligibility/ evaluation."),W(9*CR,role="jv",share_pct=60))
x("cost of other components deducted","O",X(HW+" Cost of components of work executed other than those mentioned in definition of similar work shall be deducted while arriving at the value of similar work for eligibility."),W(50*L,name="Construction of CC road and electrification at Khammam",client="Panchayat Raj Department"),t=tH())
x("IT returns with turnover","O",M("Turnover","Average annual turnover of Rs. 1 crore in the last three financial years and should have filed income tax returns for the last 3 financial years.",1*CR),*T5(5,5,5))
x("solvency not older than a date","N",M("Solvency","The applicant should have a minimum solvency of Rs. 1.34 Crore of any Scheduled Commercial Bank not older than 31.10.2026.",1.34*CR),F("solvency_inr",3*CR,issued_on="2026-05-01"),t=tender(est=4.46*CR))
x("HVAC with chillers and AHU for multi-storied","O",X('One similar completed work costing not less than Rs. 3.57 Crore. "Similar Works" shall mean "Successful completion of HVAC works with cooling tower, Air-handling units, chiller pump, condenser pump of multi-storied Office building"'),W(5*CR,name="HVAC works at district hospital",client="PWD Kerala"),t=tender(title="HVAC works at SBI",est=4.46*CR))
x("at least one for Govt, client private","N",X("At least one similar work of Rs. 1.78 Crores should have been completed for Govt / Semi-Govt / PSU / PSB."),W(3*CR,client="Prestige Builders Pvt Ltd"),t=tender(est=4.46*CR))
x("profit in one of last three: all losses","N",M("Profit","The Applicant should have earned profit at least in one year out of last 03 financial years."),*PF(0,0,0))
x("profit in one of last three: one profit","E",M("Profit","The Applicant should have earned profit at least in one year out of last 03 financial years."),*PF(0,1,0))
x("price validity of experience: ongoing work","O",X("One similar work of Rs. 5 crore completed and handed over to the client in all respects with defect liability period completed."),W(9*CR))
x("lift licence","O",Q("Licence","Bidder must hold a valid lift erection and maintenance licence issued by the Chief Electrical Inspector."),cert("Electrical Contractor Licence Class A",state="Punjab"),t=tender(title="Supply and installation of bed lift",est=18.25*L))
x("own hot mix plant with turnover","O",M("Turnover","Average annual turnover of Rs. 3 crore in last three financial years. The bidder must own a hot mix plant within 60 km of the site.",3*CR),*T5(9,9,9))
x("road length 10 km single stretch","O",X("One similar work of road costing not less than Rs. 8 crore with minimum length of 10 km in a single stretch."),W(9*CR))
x("road by white topping","O",X("One completed work of ultra thin white topping road costing not less than Rs. 5 crore in the last 7 years."),W(9*CR))
x("hilly terrain","O",X("One similar road work costing not less than Rs. 5 crore completed in hilly terrain during last 7 years."),W(9*CR))
x("turnover certificate only from big CA; min FY each","N",M("Turnover","Minimum turnover of Rs. 5 crore in every year of the last three financial years ending 31st March 2026.",5*CR),*T5(12,11,4.5))
x("turnover either own or with parent","O",M("Turnover","Average annual turnover of Rs. 5 crore in the last three financial years, either on its own or along with its parent company.",5*CR),*T5(3,3,3))
x("work or solvency route","O",M("Financial","Bidder should have average annual turnover of Rs. 5 crore for last three years or a solvency certificate of Rs. 2 crore.",5*CR),*T5(3,3,3))
x("new firm relaxation","O",M("Turnover","Average annual turnover of Rs. 5 crore in the last three financial years. Firms less than three years old shall be assessed on the years available.",5*CR),*T5(3,None,None))
x("Hindi: same district registration","O",G("पंजीयन","लोक निर्माण विभाग राजस्थान में 'ए' श्रेणी में पंजीकृत ठेकेदार जिनका मुख्यालय कोटा जिले में हो, पात्र होंगे।"),cert("Rajasthan PWD Class A contractor registration",state="Rajasthan"),t=tender(title="सड़क निर्माण कार्य"))
x("Hindi: turnover only road works","O",M("टर्नओवर","विगत तीन वर्षों में सड़क निर्माण कार्यों से औसत वार्षिक टर्नओवर रु. 2 करोड़ से कम न हो।",2*CR),*T5(9,9,9),t=tender(title="भवन निर्माण कार्य"))
x("Hindi: solvency from Collector","O",M("हैसियत","जिला कलेक्टर द्वारा जारी रु. 50 लाख का हैसियत प्रमाण पत्र आवश्यक है।",50*L),F("solvency_inr",80*L,issued_on="2026-11-10"))
x("capacity 60% of bid value plus condition","O",M("Bid capacity","The bidder must have a bid capacity (A x N x 2 - B) of at least the estimated cost and shall not have more than three ongoing works with this department."),*T5(20,18,15,12,10),F("active_commitments_b",2*CR))
x("ISO in scope of road construction","O",Q("ISO","ISO 9001:2015 certificate with scope covering construction of roads and bridges."),cert("ISO 9001:2015"))
x("ISO 14001 also","N",Q("ISO","Valid ISO 9001:2015 and ISO 14001:2015 certificates."),cert("ISO 9001:2015"),cert("ISO 14001:2015","2026-10-31"))
x("PF registration before 3 years","O",Q("EPF","The bidder must have an EPF code allotted before 01.04.2020 with not less than 50 employees covered."),cert("EPF registration"))
x("canal in black cotton soil","O",X("One work of canal earthwork and lining in black cotton soil costing not less than Rs. 5 crore."),W(9*CR,name="Earthwork and lining of canal at Akola",client="Vidarbha Irrigation Development Corporation"),t=tender(title="Earthwork and lining of canal"))
x("work value excluding GST 18% borderline","O",X("One similar work costing not less than Rs. 5 crore (excluding GST) in last 7 years."),W(5.3*CR,name="Construction of CC road at Pune"))
x("turnover net worth both, net worth missing","O",M("Finance","Average annual turnover of Rs. 3 crore in the last three financial years and positive net worth.",3*CR),*T5(9,9,9))


# ── Round 3: NTPC, housing and power ──
FRESH_3 = Book()
o, x = FRESH_3.o, FRESH_3.x

# fresh set 3, written before any run; half ordinary, half traps aimed at the wording rules added after sets 1 and 2
s="state / PSU style"
T3=lambda t,v,*y,**k:(M("Average annual turnover",t,v),*T5(*y))
def oT(n,e,t,v,*y): o(s,n,e,M("Average annual turnover",t,v),*T5(*y))
def xT(n,e,t,v,*y): x(n,e,M("Average annual turnover",t,v),*T5(*y))
oT("UP Jal Nigam avg","E","The bidder's average annual financial turnover, as certified by the statutory auditor, for the last three consecutive years ending 31.03.2026 must be at least Rs. 450.00 Lakhs.",4.5*CR,6,5,5)
oT("Kerala PWD avg short","N","Average annual construction turnover of the bidder for the last three financial years shall not be less than 40% of the PAC, i.e. Rs. 4,00,00,000/-.",4*CR,3,3,2)
oT("Railway style","E","The tenderer must have minimum average annual contractual turnover of Rs. 2.5 crore during the immediately preceding three financial years, duly supported by audited balance sheets and a CA certificate bearing UDIN.",2.5*CR,4,3,3)
oT("Odisha best year","N","The bidder should have achieved in any one financial year during the last five financial years a minimum financial turnover of Rs. 9.00 crore in civil engineering construction works.",9*CR,6,7,5,4,3)
o(s,"Telangana similar","E",X("The tenderer should have satisfactorily completed as a prime contractor at least one similar work of value not less than Rs. 5.00 Crores during the last five financial years."),W(7*CR))
o(s,"Bihar RCD","N",X("Bidder should have successfully completed in last 7 years at least one similar work costing not less than Rs. 800.00 Lakh, for which completion certificate issued by the Executive Engineer concerned is to be uploaded."),W(6*CR))
o(s,"NTPC orders","E",X("Bidder should have executed similar works within preceding 07 (seven) years as on the date of Techno-commercial bid opening in any of the following manner: a. One (1) order having contract value not less than Rs. 5.65 Crore OR b. Two (2) orders having contract value not less than Rs. 3.53 Crore each OR c. Three (3) orders having contract value not less than Rs. 2.83 Crore each."),W(6*CR))
o(s,"NTPC orders short","N",X("Bidder should have executed similar works within preceding 07 (seven) years as on the date of Techno-commercial bid opening in any of the following manner: a. One (1) order having contract value not less than Rs. 5.65 Crore OR b. Two (2) orders having contract value not less than Rs. 3.53 Crore each OR c. Three (3) orders having contract value not less than Rs. 2.83 Crore each."),W(3*CR),W(3*CR,date="2025-04-30"))
o(s,"HWB solvency or net worth","E",M("Solvency / net worth","Bank solvency certificate of a Nationalized/Scheduled Bank for minimum of Rs. 21.49 Lakhs which should not be older than one year from the date of opening of tender OR Net worth certificate of minimum Rs. 10.75 lakhs issued by a certified Chartered Accountant.",21.49*L),F("solvency_inr",30*L,issued_on="2026-09-01"),F("net_worth",5*L))
o(s,"net worth positive","E",M("Net worth","The bidder should have positive net worth as on 31.03.2026 as per audited financial statements."),F("net_worth",2*CR))
o(s,"working capital","E",M("Working capital","The bidder must have working capital or access to credit facilities of not less than Rs. 1.00 crore, evidenced by a letter from a scheduled bank.",1*CR),F("working_capital",2*CR))
o(s,"CPWD class","E",G("Enlistment","The contractor should be enlisted with CPWD in Class II (B&R) or above."),cert("CPWD Class I (B&R) enlistment"))
o(s,"ESIC only","E",G("ESIC","The agency must be registered with Employees State Insurance Corporation (ESIC) and must enclose a self-attested copy of the registration."),cert("ESIC registration"))
o(s,"ISO three","N",Q("ISO","The bidder should hold valid ISO 9001 certification. Certificates that have lapsed on the bid due date shall not be accepted."),cert("ISO 9001:2015","2026-12-31"))
o(s,"labour licence GST","E",G("GST registration","Self attested copy of GST registration certificate shall be furnished."),GST)
o(s,"Hindi JV not allowed","E",G("संयुक्त उपक्रम","संयुक्त उपक्रम (Joint Venture) मान्य नहीं है।"),GST)
o(s,"Hindi turnover short","N",M("टर्नओवर","निविदादाता फर्म का पिछले तीन वित्तीय वर्षों का औसत वार्षिक टर्नओवर कम से कम रु. 150.00 लाख होना चाहिए, जो सी.ए. द्वारा प्रमाणित हो।",150*L),*T5(1,1,.8))
o(s,"Hindi similar","E",X("निविदाकार ने विगत 7 वर्षों में समान प्रकृति का कम से कम एक कार्य रु. 50.00 लाख लागत का सफलतापूर्वक पूर्ण किया हो। कार्य पूर्णता प्रमाण पत्र संलग्न करें।"),W(70*L,name="सीसी रोड निर्माण कार्य",client="नगर पालिका परिषद बीना"),t=tender(title="सीसी रोड निर्माण कार्य वार्ड 5",est=80*L))
o(s,"Hindi PAN","E",G("पैन","निविदादाता के पास स्थायी खाता संख्या (PAN) होना अनिवार्य है।"),PAN)
o(s,"loss none in 5 all profit","E",M("Loss","The bidder should not have suffered any loss in more than two years during the last five years, as certified by a Chartered Accountant."),*PF(1,1,1,1,1))
# traps
xT("proof sentence hides a condition","O","Average annual turnover of Rs. 3 crore in the last three financial years. The certificate shall show turnover from irrigation works alone.",3*CR,9,9,9)
xT("proof sentence with a number","O","Average annual turnover of Rs. 3 crore in the last three financial years. The statements shall be for a company at least ten years old.",3*CR,9,9,9)
xT("turnover against government orders","O","Average annual turnover of Rs. 3 crore in the last three financial years against government orders.",3*CR,9,9,9)
xT("turnover within the State","O","Average annual turnover of Rs. 3 crore in the last three financial years from works executed within the State.",3*CR,9,9,9)
xT("own turnover without sub-letting","O","Average annual turnover of Rs. 3 crore in the last three financial years excluding sale of materials.",3*CR,9,9,9)
xT("shortfall may be made up","O","Average annual turnover of Rs. 5 crore in the last three financial years. A shortfall up to 20% may be condoned by the tender accepting authority.",5*CR,4.5,4.5,4.5)
xT("unaudited year averaged on two","O","Average annual turnover of Rs. 5 crore in the last three financial years; for firms having completed only two years the average of those shall be taken.",5*CR,6,None,3)
x("JV works stated terms","O",X("One similar work of Rs. 5 crore in the last 7 years. For works done in joint-venture, the bidder must have been the lead member."),W(20*CR,role="jv",share_pct=50))
x("capacity tie, equal allowed","E",M("Bid capacity","Bid capacity should be equal to or more than the estimated cost. Bid capacity = A x N x 2 - B. A = maximum turnover in any one year during the last five years, N = number of years for completion, B = value of existing commitments."),*T5(7,6,5,4,3),F("active_commitments_b",4*CR))
x("capacity tie, more needed","N",M("Bid capacity","Bid capacity must be more than the estimated cost. Bid capacity = A x N x 2 - B. A = maximum turnover in any one year during the last five years, N = number of years for completion, B = value of existing commitments."),*T5(7,6,5,4,3),F("active_commitments_b",4*CR))
x("class I and II lists","N",G("Class","Contractors enlisted in Class I or Class II with CPWD are eligible."),cert("CPWD Class III (B&R) enlistment"))
x("registration in this circle","O",G("Class","The contractor should be registered in Class A with Rajasthan PWD, Kota Circle."),cert("Rajasthan PWD Class A contractor registration",state="Rajasthan"))
x("special class, Class A held","N",G("Class","The bidder must be registered in Special class with Odisha PWD."),cert("Odisha PWD Class A contractor registration",state="Odisha"))
x("single-window but electrical","O",G("Class","The bidder must be registered as electrical contractor with Karnataka PWD in Class I under online registration system."),cert("Karnataka PWD Class I civil contractor registration",state="Karnataka"))
x("completed after date and in state","O",X("One similar work of Rs. 5 crore completed after 01.04.2020 in Himachal Pradesh."),W(9*CR))
x("completed on or after, before","N",X("One similar work of Rs. 5 crore completed on or after 1st April 2025."),W(9*CR,date="2025-03-31"))
x("govt list with trust client","O",X("One similar work of Rs. 5 crore for Central Govt / State Govt / PSU."),W(9*CR,client="Tirumala Education Trust"))
x("govt or reputed private","E",X("One similar work of Rs. 5 crore executed for Government / PSU or private organisations."),W(9*CR,client="PWD Kerala"))
x("aggregate of three works","E",X("Similar works of aggregate value not less than Rs. 10 crore in the last 7 years."),W(4*CR),W(4*CR,date="2025-04-30"),W(4*CR,date="2023-04-30"))
x("definition including, no etc","O",X("One similar work of Rs. 5 crore. Similar work means construction of roads (including RCC drain and street lighting)."),W(9*CR))
x("examples with etc","E",X("One similar work of Rs. 5 crore. Similar work means road works (such as CC road, BT road, paver block etc.)."),W(9*CR))
x("solvency from a branch at Shimla","O",M("Solvency","Solvency certificate of Rs. 1 crore issued by a scheduled bank having its branch at Shimla.",1*CR),F("solvency_inr",3*CR,issued_on="2026-11-10"))
x("solvency issued after publication, fresh","E",M("Solvency","Solvency certificate of Rs. 1 crore issued after the date of publication of NIT.",1*CR),F("solvency_inr",3*CR,issued_on="2026-12-28"))
x("no loss last year","N",M("Profit","The bidder should not have incurred loss in any of the last three financial years."),*PF(1,1,0))
x("cash loss","O",M("Profit","The bidder should not have incurred cash loss in any of the last three financial years."),*PF(1,1,0))
x("PAN and active GST filing","O",G("GST","The bidder must have GST registration with returns filed up to the last quarter."),GST)
x("experience of ten years","O",X("The bidder should have ten years experience and one similar work of Rs. 5 crore."),W(9*CR))
x("Hindi: single contract & district","O",X("निविदाकार ने विगत 7 वर्षों में केवल पर्वतीय क्षेत्र में समान प्रकृति का एक कार्य रु. 50.00 लाख लागत का पूर्ण किया हो।"),W(70*L,name="सीसी रोड निर्माण कार्य",client="नगर पालिका परिषद बीना"),t=tender(title="सीसी रोड निर्माण कार्य वार्ड 5",est=80*L))
x("Hindi: relaxation","O",M("टर्नओवर","पिछले तीन वर्षों का औसत वार्षिक टर्नओवर रु. 5 करोड़ होना चाहिए। स्थानीय फर्मों को 20 प्रतिशत की छूट दी जाएगी।",5*CR),*T5(4,4.5,4.2))
x("own staff after works","O",X("One similar work of Rs. 5 crore in the last 7 years. The bidder shall deploy one graduate civil engineer with 10 years experience."),W(9*CR))


# ── Round 4: hospital lifts, manpower, state credentials ──
FRESH_4 = Book()
o, x = FRESH_4.o, FRESH_4.x

# fresh set 4, written before any run, after the proof wording was tightened
s="TMC lift"
tL=lambda: tender(title="Supply, installation, testing and commissioning of G+1 bed lift at HBCH",est=18.26*L,emd=36519)
TL="Should have satisfactorily completed similar nature of works of following magnitude in the last 07 years ending previous day of last date of submission of tender. i. 03 similar nature of works each costing not less than ₹7,30,371/-. Or ii. 02 similar nature of work each costing not less than ₹10,95,556/-. Or iii. 01 similar nature of work costing not less than ₹ 14,60,742/-."
LW=lambda v,n="SITC of passenger lift at district hospital Ludhiana",c="PWD Punjab",**k: W(v,name=n,client=c,**k)
o(s,"lift 16 lakh","E",X(TL),LW(16*L),t=tL())
o(s,"lift 8 lakh","N",X(TL),LW(8*L),t=tL())
o(s,"lift turnover","E",M("Turnover","Should have had average annual financial turnover of not less than ₹ 9,12,964/- during the immediate last 03 consecutive financial years ending 31st March, 2026.",912964),*T5(.5,.4,.3),t=tL())
o(s,"lift loss","E",M("Loss","Should not have incurred any loss in more than 02 years during the last 5 years ending 31st March, 2026."),*PF(0,1,1,0,1),t=tL())
o(s,"lift solvency","E",M("Solvency","Should have a bank solvency of not less than ₹7,30,371/- at current date.",730371),F("solvency_inr",10*L,issued_on="2026-12-01"),t=tL())
o(s,"lift no JV","E",G("JV","Joint ventures, sub-letting and sub-contracting are not accepted."),GST,t=tL())
s="NTPC manpower"
tM=lambda: svc("Deployment of manpower at NTPC Kawas",est=55.72*L)
NM="The bidder should have executed work(s) for deployment of manpower in any industry within preceding 07 (seven) years as on the date of Techno-commercial bid opening in any of the following manner: a. One (1) order having contract value not less than ₹ 44.58 Lakh OR b. Two (2) orders having contract value not less than ₹ 27.86 Lakh each OR c. Three (3) orders having contract value not less than ₹ 22.29 Lakh each."
MW=lambda v,**k: W(v,name="Deployment of manpower for housekeeping at refinery",client="IOCL",**k)
o(s,"manpower order 60 lakh","E",X(NM),MW(60*L),t=tM())
o(s,"manpower orders two at 25","N",X(NM),MW(25*L),MW(25*L,date="2025-04-30"),t=tM())
s="HWB / DAE"
o(s,"net worth 15%","E",M("Net worth","Net worth certificate of minimum 15% of the estimated cost issued by certified Chartered Accountant with UDIN."),F("net_worth",2*CR),t=tender(est=5*CR))
o(s,"net worth short","N",M("Net worth","The bidder's net worth shall not be less than Rs. 3.00 Crore as on the last day of the preceding financial year.",3*CR),F("net_worth",2*CR))
s="state house"
o(s,"WB PWD credential","E",X("Intending tenderers should produce credentials of a similar nature of completed work of the minimum value of 40% of the estimated amount put to tender during 5 (five) years prior to the date of issue of the tender notice."),W(5*CR),)
o(s,"WB PWD credential short","N",X("Intending tenderers should produce credentials of a similar nature of completed work of the minimum value of 40% of the estimated amount put to tender during 5 (five) years prior to the date of issue of the tender notice."),W(3*CR))
o(s,"Assam turnover","E",M("Turnover","Average annual financial turnover during the last 3 (three) years ending 31st March of the previous financial year duly certified by Chartered Accountant should be at least 30% of the estimated cost."),*T5(5,4,4))
o(s,"Punjab class","E",G("Enlistment","The agency should be enlisted as Class-1 contractor in Punjab PWD (B&R)."),cert("Punjab PWD (B&R) Class I civil enlistment",state="Punjab"))
o(s,"J&K class short","N",G("Class of contractor","Registered contractors of Class A with J&K PWD are eligible to bid."),cert("PWD Jammu and Kashmir Class C contractor registration",state="Jammu and Kashmir"))
o(s,"Goa EPF","E",G("EPF","Valid EPF registration certificate with allotted code number issued by the Employees' Provident Fund Organisation."),cert("EPF registration"))
o(s,"Udyam","E",G("Udyam","Copy of Udyam Registration Certificate, if registered as MSE."),udyam())
o(s,"Chandigarh turnover last three","N",M("Financial capability","The bidder must have a minimum average annual turnover of INR 6 crore over the past three financial years (2023-24, 2024-25 and 2025-26). A CA certificate to this effect must be enclosed.",6*CR),*T5(5,5,4))
o(s,"Mumbai similar 3/2/1","E",X("Bidder shall have completed at least three similar works each of Rs. 4.00 crore or two similar works each of Rs. 5.00 crore or one similar work of Rs. 8.00 crore in the last seven years, and shall furnish completion certificates from the respective clients."),W(5.5*CR),W(5.2*CR,date="2025-05-31",name="Construction of cement concrete road at Thane"))
o(s,"bid capacity plain","E",M("Bid capacity","The available bid capacity (2 x A x N - B) of the bidder shall not be less than the estimated cost of the work, where A is the maximum turnover in any one of the last five years, N is the completion period in years and B is the value of works in hand."),*T5(9,8,7,6,5),F("active_commitments_b",3*CR))
o(s,"solvency Rajasthan","E",M("Bank solvency","Solvency certificate from any scheduled bank for Rs. 40.00 lakhs issued within the last 12 months prior to bid due date.",40*L),F("solvency_inr",60*L,issued_on="2026-08-10"))
o(s,"ISO 45001","E",Q("ISO","The bidder must be certified to ISO 45001:2018 (Occupational Health and Safety) and the certificate must be valid as on the bid due date."),cert("ISO 45001:2018"))
o(s,"electrical class","E",Q("Electrical licence","The bidder should have a valid 'A' class electrical contractor licence issued by the Government of Maharashtra."),cert("Class A Electrical Contractor Licence",issuer="Government of Maharashtra"))
o(s,"Hindi GST","E",G("जीएसटी","ठेकेदार का जीएसटी नंबर होना आवश्यक है।"),GST)
o(s,"Hindi avg turnover % ","E",M("टर्नओवर","गत तीन वित्तीय वर्षों में औसत वार्षिक टर्नओवर अनुमानित लागत का 30 प्रतिशत से कम नहीं होना चाहिए।"),*T5(5,4,4))
o(s,"Hindi works short","N",X("विगत 5 वर्षों में समान प्रकृति के दो कार्य प्रत्येक रु. 40.00 लाख से कम नहीं पूर्ण किये हों, अनुभव प्रमाण पत्र संलग्न करें।"),W(50*L,name="सीसी रोड निर्माण कार्य",client="नगर पंचायत"),t=tender(title="सीसी रोड निर्माण कार्य",est=1*CR))
o(s,"Hindi class B","E",G("श्रेणी","छत्तीसगढ़ लोक निर्माण विभाग में 'बी' श्रेणी या उससे उच्च श्रेणी में पंजीकृत ठेकेदार पात्र होंगे।"),cert("Chhattisgarh PWD Class A contractor registration",state="Chhattisgarh"))
o(s,"Hindi loss","E",M("लाभ","विगत पांच वर्षों में दो वर्ष से अधिक हानि नहीं होनी चाहिए।"),*PF(1,1,1,0,1))
o(s,"working capital short","N",M("Working capital","The bidder should have liquid assets and/or availability of credit facilities of not less than Rs. 2.00 crore.",2*CR),F("working_capital",1*CR))
o(s,"mixed GST PAN","E",G("GST and PAN","The bidder must have valid GSTIN and PAN and must upload self-certified copies of both."),GST,PAN)
x("semi-permanent works not considered","O",X(TL+" Temporary / semi permanents nature of works will not be considered for qualification."),LW(16*L,n="SITC of temporary hoist lift"),t=tL())
x("lift min G+1 not shown in ordinary","E",X(TL+" Similar work shall mean: SITC of passenger/ goods lift of minimum G+1."),LW(16*L,n="SITC of passenger lift in G+4 building at Ludhiana"),t=tL())
x("manpower in power plant only","O",X("The bidder should have executed one order of value not less than ₹ 44.58 Lakh for deployment of manpower in a thermal power plant."),MW(60*L),t=tM())
x("similar in the same circle","O",X("One similar work of Rs. 5 crore in last 7 years within the jurisdiction of Shimla Circle."),W(9*CR))
x("credential from joint experience","O",X("One similar work of Rs. 5 crore in last 7 years, with penalty not exceeding 5% of the contract value."),W(9*CR))
x("no arbitration","O",X("One similar work of Rs. 5 crore in last 7 years without levy of liquidated damages."),W(9*CR))
x("work done as single entity in time","O",X("One similar work of Rs. 5 crore in last 7 years completed within the original time limit."),W(9*CR))
x("turnover certified and from civil in water sector","O",M("Turnover","Average annual turnover of Rs. 3 crore in last three years in the water sector, certified by CA.",3*CR),*T5(9,9,9))
x("turnover certified by CA for retail","O",M("Turnover","Average annual turnover of Rs. 3 crore in last three years as certified by a Chartered Accountant from contracts abroad.",3*CR),*T5(9,9,9))
x("solvency for each package","O",M("Solvency","Solvency certificate of Rs. 40 lakh for each of the packages quoted.",40*L),F("solvency_inr",60*L,issued_on="2026-11-10"))
x("net worth not eroded","O",M("Net worth","Net worth of Rs. 1 crore and it should not have eroded by more than 30% in three years.",1*CR),F("net_worth",3*CR))
x("GST in Goa, held Maharashtra","O",G("GST","The bidder must have GST registration in the State of Goa."),GST)
x("GST regular scheme","O",G("GST","The bidder must be registered under GST as a regular taxpayer and not under the composition scheme."),GST)
x("Class A with financial limit","O",G("Class","Contractor registered in Class A with tendering limit of not less than Rs. 25 crore with Odisha PWD."),cert("Odisha PWD Class A contractor registration",state="Odisha"))
x("Class in roads wing","O",G("Class","Contractors enlisted in Class I (National Highways wing) with Punjab PWD."),cert("Punjab PWD Class I enlistment",state="Punjab"))
x("ISO accredited NABCB","O",Q("ISO","ISO 9001:2015 certificate issued by a NABCB accredited certification body with at least three years' continuous validity."),cert("ISO 9001:2015"))
x("ISO lapsed","N",Q("ISO","The bidder must be certified to ISO 45001:2018 and the certificate must be valid as on the bid due date."),cert("ISO 45001:2018","2026-12-01"))
x("electrical state differs","O",Q("Electrical","Valid electrical contractor licence issued by the Government of Kerala."),cert("Class A Electrical Contractor Licence",state="Maharashtra"))
x("one of two works from govt","O",X("Two similar works of Rs. 3 crore each in last 7 years, of which at least one must be for a government department in Gujarat."),W(4*CR),W(4*CR,date="2025-02-28"))
x("both ladder and flyover","O",X("One similar work of Rs. 8 crore in last 7 years and in addition one minor bridge work."),W(9*CR))
x("ladder with largest first and each year","N",M("Turnover","The turnover in none of the last three financial years should be below Rs. 5 crore.",5*CR),*T5(12,11,4))
x("short but MSE relax","O",M("Turnover","Average annual turnover of Rs. 5 crore in the last three financial years. The condition of prior turnover may be relaxed for startups and MSEs subject to quality.",5*CR),udyam(),*T5(3,3,3))
x("short, group company allowed","O",M("Turnover","Average annual turnover of Rs. 5 crore in the last three financial years. Turnover of the group company can be used with an undertaking.",5*CR),*T5(3,3,3))
x("short works, subsidiaries","O",X("One similar work of Rs. 5 crore in last 7 years. Experience of the parent company shall be counted."),W(2*CR))
x("Hindi own plant","O",M("टर्नओवर","विगत तीन वर्षों का औसत वार्षिक टर्नओवर रु. 2 करोड़ से कम न हो तथा स्वयं का मिक्सर प्लांट हो।",2*CR),*T5(9,9,9))
x("Hindi work in govt dept only","E",X("विगत 5 वर्षों में शासकीय विभाग में समान प्रकृति का एक कार्य रु. 40.00 लाख का पूर्ण किया हो।"),W(50*L,name="सीसी रोड निर्माण कार्य",client="नगर निगम रायपुर"),t=tender(title="सीसी रोड निर्माण कार्य",est=1*CR))
x("Hindi class locality","O",G("श्रेणी","राजस्थान लोक निर्माण विभाग में 'ए' श्रेणी में कम से कम पाँच वर्ष से पंजीकृत ठेकेदार पात्र होंगे।"),cert("Rajasthan PWD Class A contractor registration",state="Rajasthan"))
x("Hindi solvency old","N",M("सॉल्वेंसी","राष्ट्रीयकृत बैंक का रु. 40 लाख का सॉल्वेंसी प्रमाण पत्र जो 6 माह से अधिक पुराना न हो।",40*L),F("solvency_inr",60*L,issued_on="2026-02-10"))
x("Hindi each loss","O",M("लाभ","विगत तीन वर्षों में लगातार लाभ में रही हो।"),*PF(1,0,1))
x("road with paver machine","O",X("One similar work of Rs. 5 crore in last 7 years executed with sensor paver."),W(9*CR))


# ── Round 5: irrigation, Karnataka rules, housing boards ──
FRESH_5 = Book()
o, x = FRESH_5.o, FRESH_5.x

# fresh set 5, written before any run
s="irrigation AP"
tI=lambda: tender(title="Construction of check dam across Vagu near Nandyal",est=6*CR,emd=6*L)
D=lambda v,**k: W(v,name="Construction of check dam at Kurnool",client="AP Water Resources Department",**k)
o(s,"check dam 40% executed","E",X("The tenderer should have satisfactorily completed, as a prime contractor, similar works of value not less than Rs. 2.40 crore in any one financial year during the last ten financial years."),D(3*CR),t=tI())
o(s,"check dam 80 ladder","N",X("Experience of having successfully executed any one of the following in the last seven years: (a) one similar work costing not less than 80% of the ECV; (b) two similar works each costing not less than 60% of the ECV; (c) three similar works each costing not less than 40% of the ECV."),D(3.5*CR),t=tI())
o(s,"check dam 80 ladder met","E",X("Experience of having successfully executed any one of the following in the last seven years: (a) one similar work costing not less than 80% of the ECV; (b) two similar works each costing not less than 60% of the ECV; (c) three similar works each costing not less than 40% of the ECV."),D(5*CR),t=tI())
o(s,"AP turnover any one year","E",M("Turnover","The bidder should have achieved in any one financial year during the last five financial years a minimum financial turnover of Rs. 4.00 crores in civil engineering construction works.",4*CR),*T5(3,5,2,2,2),t=tI())
s="Karnataka"
o(s,"KTPP turnover","E",M("Turnover","Achieved in at least two financial years, in the last five years, a minimum annual financial turnover of Rs. 400 lakhs.",400*L),*T5(5,4.5,3,3,3))
o(s,"KTPP turnover short","N",M("Turnover","Achieved in at least two financial years, in the last five years, a minimum annual financial turnover of Rs. 400 lakhs.",400*L),*T5(5,3.5,3,3,3))
o(s,"Karnataka class","E",G("Class","Contractors registered with Karnataka PWD in Class-II and above are eligible to participate."),cert("Karnataka PWD Class I contractor registration",state="Karnataka"))
o(s,"liquid assets","E",M("Liquid assets","Liquid assets and/or availability of credit facilities of not less than Rs. 100 lakhs, evidenced by a letter from the bank.",100*L),F("working_capital",1.5*CR))
s="BRO / MES"
o(s,"net worth positive","E",M("Net worth","The net worth of the firm should be positive as on 31 March 2026, duly certified by the statutory auditor."),F("net_worth",2*CR))
o(s,"turnover average each words","E",M("Turnover","Average annual turnover for the last three financial years shall be not less than Rupees Two Crore Fifty Lakh only.",2.5*CR),*T5(3,3,3))
o(s,"MSME class","N",G("Class","Bidder should be enlisted with MES in class 'B' or above."),cert("MES Class D enlistment"))
o(s,"loss two years","N",M("Loss","The contractor should not have incurred loss in more than two years during the immediate last five consecutive financial years, supported by audited balance sheets."),*PF(0,0,0,1,1))
s="housing board"
tH=lambda: tender(title="Construction of 24 LIG flats at Nagpur",est=5*CR,emd=5*L)
B=lambda v,**k: W(v,name="Construction of residential flats at Amravati",client="MHADA",**k)
o(s,"flats 50","E",X("The bidder should have completed at least one similar work costing not less than 50% of the estimated cost during last 7 years, supported with work order and completion certificate."),B(3*CR),t=tH())
o(s,"flats definition","E",X("The bidder should have completed one work of similar nature of value Rs. 2.50 crore in last seven years. Similar nature means construction of residential buildings."),B(3*CR),t=tH())
o(s,"flats short","N",X("Bidder must have executed and completed a single work of similar type of minimum amount Rs. 4,00,00,000/- within the last 5 years."),B(3*CR),t=tH())
o(s,"solvency 20 pct","E",M("Solvency","Bidder shall submit a solvency certificate of 20% of the estimated cost obtained from a Nationalized Bank not earlier than one year from the date of submission."),F("solvency_inr",2*CR,issued_on="2026-06-10"),t=tH())
o(s,"solvency short","N",M("Solvency","A latest bank solvency certificate for an amount of Rs. 2.00 crore shall be enclosed.",2*CR),F("solvency_inr",1*CR,issued_on="2026-10-10"),t=tH())
o(s,"GST clearance","E",G("GST","The bidder shall be registered under the Goods and Services Tax Act and shall quote the GSTIN in the bid."),GST)
o(s,"PAN","E",G("PAN","Self attested scanned copy of PAN card in the name of the firm shall be uploaded on the e-tendering portal."),PAN)
o(s,"EPF ESIC","E",G("EPF and ESIC","The agency should be registered with EPFO and ESIC and shall upload the registration certificates."),cert("EPF registration"),cert("ESIC registration"))
o(s,"ISO 14001 missing","N",Q("ISO","Bidder shall hold valid ISO 14001:2015 certification on the date of bid submission."),cert("ISO 14001:2015","2026-06-01"))
o(s,"JV not permitted","E",G("Joint venture","Bids from Joint Venture or Consortium shall not be entertained."),GST)
o(s,"bid capacity short","N",M("Bid capacity","Available bid capacity = (A x N x 2) - B should be more than the estimated cost. A = maximum value of works executed in any one year during the last five years, N = number of years prescribed for completion, B = value of existing commitments."),*T5(6,5,5,5,5),F("active_commitments_b",4*CR))
s="Hindi UP/Bihar"
o(s,"UP class","E",G("पंजीकरण","निविदादाता का उत्तर प्रदेश लोक निर्माण विभाग में श्रेणी 'ए' में पंजीकृत होना अनिवार्य है।"),cert("Uttar Pradesh PWD Class A contractor registration",state="Uttar Pradesh"))
o(s,"Hindi PAN GST","E",G("पैन","निविदादाता के पास वैध पैन कार्ड एवं जीएसटी पंजीयन होना चाहिए तथा उसकी छायाप्रति अपलोड करनी होगी।"),PAN,GST)
o(s,"Hindi turnover lakh","N",M("टर्नओवर","निविदादाता का विगत तीन वर्षों का औसत वार्षिक टर्नओवर कम से कम 150 लाख रुपये होना चाहिए।",150*L),*T5(1,1,1))
o(s,"Hindi solvency","E",M("हैसियत","निविदादाता को रुपये 25 लाख का हैसियत प्रमाण पत्र प्रस्तुत करना होगा।",25*L),F("solvency_inr",40*L,issued_on="2026-10-10"))
o(s,"Hindi one work 50 pct","E",X("निविदादाता ने विगत 7 वर्षों में अनुमानित लागत के 50 प्रतिशत मूल्य का एक समान कार्य पूर्ण किया हो।"),W(6*CR,name="सीसी रोड निर्माण कार्य",client="नगर निगम कानपुर"),t=tender(title="सीसी रोड निर्माण कार्य",est=10*CR))
s="services"
o(s,"housekeeping contract, value a year","O",X("The bidder should have successfully completed one housekeeping contract of annual value of not less than Rs. 30 lakh during the last three years."),W(45*L,name="Housekeeping services at AIIMS Bhopal",client="AIIMS Bhopal"),t=svc("Housekeeping services at NIT Bhopal",est=60*L))
o(s,"PSARA","E",Q("PSARA","The agency must possess a valid licence under the Private Security Agencies (Regulation) Act, 2005 for the State of Maharashtra."),cert("PSARA licence Maharashtra"),t=svc("Security services at Pune",est=60*L))
x("dam taller","O",X("One similar work of Rs. 3 crore in last 7 years with dam height not less than 10 m."),D(5*CR),t=tI())
x("same river","O",X("One similar work of Rs. 3 crore in last 7 years in the Krishna basin."),D(5*CR),t=tI())
x("physical quantity","O",X("One similar work of Rs. 3 crore in last 7 years, and executed 5,000 cum of cement concrete in any one year."),D(5*CR),t=tI())
x("quality grade","O",X("One similar work of Rs. 3 crore in last 7 years for which a performance rating of very good was awarded."),D(5*CR),t=tI())
x("turnover from dams","O",M("Turnover","Average annual turnover of Rs. 3 crore in last three years from irrigation works.",3*CR),*T5(9,9,9),t=tI())
x("turnover excluding supply","O",M("Turnover","Average annual turnover of Rs. 3 crore in last three years excluding supply contracts.",3*CR),*T5(9,9,9))
x("turnover per lot","O",M("Turnover","Average annual turnover of Rs. 3 crore in last three years for each lot applied for.",3*CR),*T5(9,9,9))
x("turnover of proprietor","O",M("Turnover","Average annual turnover of Rs. 3 crore in last three years, with at least Rs. 5 crore in the latest year.",3*CR),*T5(4,9,9))
x("liquid assets net","O",M("Liquid assets","Liquid assets of not less than Rs. 100 lakhs net of other contractual commitments.",100*L),F("working_capital",1.5*CR))
x("solvency from PSU bank branch","O",M("Solvency","Solvency certificate of Rs. 40 lakh from a branch of a nationalised bank located in Imphal.",40*L),F("solvency_inr",60*L,issued_on="2026-11-10"))
x("net worth ratio","O",M("Net worth","Net worth of Rs. 1 crore and debt equity ratio not above 2:1.",1*CR),F("net_worth",3*CR))
x("profit cash accrual","O",M("Profit","The bidder should have earned net profit in each of the last three years with a margin of at least 4 per cent."),*PF(1,1,1))
x("class and similar office","O",G("Class","Contractors registered in Class A with Kerala PWD having an office in Wayanad."),cert("Kerala PWD Class A contractor registration",state="Kerala"))
x("other state class","O",G("Class","Contractors registered in Class A with Kerala PWD."),cert("Tamil Nadu PWD Class A contractor registration",state="Tamil Nadu"))
x("GST returns","O",G("GST","GST registration with returns filed for the last twelve months."),GST)
x("PAN with ITR","O",G("PAN","PAN and income tax returns of the last three years."),PAN)
x("EPF with challans","O",G("EPF","EPF registration with challans showing not less than 50 employees."),cert("EPF registration"))
x("ISO of the works","O",Q("ISO","ISO 9001:2015 certificate covering execution of irrigation tunnels."),cert("ISO 9001:2015"))
x("PSARA other state","O",Q("PSARA","The agency must possess a valid PSARA licence for the State of Goa."),cert("PSARA licence Maharashtra"),t=svc("Security services at Panaji",est=60*L))
x("capacity after adding","O",M("Bid capacity","Available bid capacity = (A x N x 2) - B should be more than the estimated cost, and the bidder shall not already hold two works of this division."),*T5(9,9,9,9,9),F("active_commitments_b",1*CR))
x("similar with maintenance","O",X("One similar work of Rs. 5 crore in last 7 years including five years of maintenance."),W(9*CR))
x("similar under one agreement","O",X("One similar work of Rs. 5 crore in last 7 years at an altitude above 2,500 m."),W(9*CR))
x("similar through open tender","O",X("One similar work of Rs. 5 crore in last 7 years awarded through open competitive bidding."),W(9*CR))
x("back to back done","N",X("One similar work of Rs. 5 crore in last 7 years. The work should not have been got executed through another contractor on back to back basis."),W(9*CR,role="subcontract"))
x("short, or lower with experience","O",M("Turnover","Average annual turnover of Rs. 5 crore in the last three years; bidders with ten years of standing need only show Rs. 2 crore.",5*CR),*T5(3,3,3))
x("short, associate allowed","O",X("One similar work of Rs. 5 crore in last 7 years. Credentials of an associate specialised agency may be submitted."),W(2*CR))
x("short net worth, parent","O",M("Net worth","Net worth of Rs. 3 crore. Net worth of the holding company may be furnished with a guarantee.",3*CR),F("net_worth",1*CR))
x("Hindi same district","O",G("पंजीकरण","केवल गोरखपुर मंडल में पंजीकृत 'ए' श्रेणी के ठेकेदार पात्र होंगे।"),cert("Uttar Pradesh PWD Class A contractor registration",state="Uttar Pradesh"))
x("Hindi bridge work","O",X("विगत 5 वर्षों में रु. 40.00 लाख का एक समान कार्य जिसमें 20 मीटर का पुल शामिल हो पूर्ण किया हो।"),W(50*L,name="सीसी रोड निर्माण कार्य",client="नगर पंचायत"),t=tender(title="सीसी रोड निर्माण कार्य",est=1*CR))
x("Hindi short but relaxed","O",M("टर्नओवर","विगत तीन वर्षों का औसत वार्षिक टर्नओवर 5 करोड़ रुपये हो। स्टार्टअप इकाइयों को इसमें छूट दी जाएगी।",5*CR),*T5(2,2,2))


# ── Round 6: half of them with words that let a bidder in by another door ──
FRESH_6 = Book()
o, x = FRESH_6.o, FRESH_6.x

s="own"; HB="Construction of 50 bedded hospital building at Satara"; WT="Laying of water supply pipeline and ESR at Sangli"
B = lambda v,d="2024-06-30",n="Construction of primary school building at Karad",c="Zilla Parishad Satara",**p: W(v,d,n,c,**p)
# ---- 20 met, first ten plain
o(s,"met two of 50 building","E",X("Bidders should have experience of having successfully completed similar works during last 7 years ending last day of month previous to the one in which bids are invited, being either three works each of Rs. 4.00 crore, or two works each of Rs. 5.00 crore, or one work of Rs. 8.00 crore."),B(5.4*CR),B(5.1*CR,"2023-05-15"),t=tender(HB))
o(s,"met turnover 30 percent","E",M("Annual turnover","The average annual financial turnover of the firm for the last three financial years ending 31.03.2026 shall not be less than 30% of the estimated cost."),*T5(4,3.5,3))
o(s,"met solvency 40 percent","E",M("Solvency certificate","Bidder to submit solvency certificate from a scheduled bank for an amount not less than 40% of the estimated cost, issued within one year of the tender date."),F("solvency_inr",4.5*CR,issued_on="2026-09-10"))
o(s,"met positive net worth","E",M("Net worth","The net worth of the bidder must be positive as on 31.03.2026 as certified by a Chartered Accountant."),F("net_worth",2*CR))
o(s,"met GST PAN","E",G("Statutory registrations","The bidder must hold a valid GST registration and PAN card, copies of which are to be uploaded."),GST,PAN)
o(s,"met PWD class II asks III","E",G("Contractor registration","The contractor shall be enlisted with the Public Works Department, Maharashtra in Class III or above."),cert("Maharashtra PWD contractor registration Class II",**{"class":"Class II","issuer":"PWD Maharashtra"}))
o(s,"met ISO 45001","E",Q("ISO","The firm should hold ISO 9001 and ISO 45001 certificates valid on the date of bid opening."),cert("ISO 9001:2015"),cert("ISO 45001:2018"))
o(s,"met Hindi turnover","E",M("वार्षिक टर्नओवर","निविदाकार का विगत तीन वित्तीय वर्षों का औसत वार्षिक टर्नओवर रु. 3.00 करोड़ से कम नहीं होना चाहिए।",3*CR),*T5(4,4,3.5))
o(s,"met pipeline one work","E",X("The tenderer must have executed at least one water supply work costing Rs. 6 crore or more in the preceding five years under any Government department."),W(6.5*CR,"2024-02-28","Laying of DI water supply pipeline at Miraj","Maharashtra Jeevan Pradhikaran"),t=tender(WT))
o(s,"met working capital","E",M("Working capital","The bidder should have working capital of at least Rs. 1.50 crore as per the last audited balance sheet.",1.5*CR),F("working_capital",2*CR))
# ---- ten met, clause carries loosening words
x("met + relaxed for startups","E",M("Turnover","Average annual turnover during the last three financial years should be at least Rs. 3 crore. Prior turnover may be relaxed for startups recognised by DPIIT.",3*CR),*T5(4,4,4))
x("met + MSE need not","E",X("One similar work costing not less than Rs. 6 crore completed in the last seven years. Micro and small enterprises need not submit proof of prior experience."),W(7*CR))
x("met + alternatively","E",M("Net worth","The bidder shall have a net worth of not less than Rs. 2 crore as on 31.03.2026. Alternatively, a bank solvency certificate of the same amount may be submitted.",2*CR),F("net_worth",3*CR))
x("met + equivalent class accepted","E",G("Registration","Registration in Class I with Maharashtra PWD is required; registration in equivalent class with CPWD will also be accepted."),cert("Maharashtra PWD contractor registration Class I",**{"class":"Class I","issuer":"PWD Maharashtra"}))
x("met + best two of three","E",M("Turnover","Average turnover of the best two years out of the last three financial years should be Rs. 4 crore or above.",4*CR),*T5(5,1,4))
x("met + 90 percent done","E",X("The bidder should have completed one road work of Rs. 7 crore in the last seven years. Ongoing works with 90% physical progress shall also be considered."),W(7.5*CR))
x("met + EMD exemption","E",M("Turnover","Minimum average annual turnover of the last three years: Rs. 2.5 crore. (MSEs registered on Udyam are exempted from EMD only.)",2.5*CR),*T5(3,3,3))
x("met + loss one year ok","E",M("Profitability","The firm should have earned profit in the last three financial years; loss in any one of the three years may be condoned."),*PF(1,0,1))
x("met + except highest","E",M("Bank solvency","Solvency of Rs. 2 crore from any nationalised bank, except that a fixed deposit of like value can be offered instead.",2*CR),F("solvency_inr",2.6*CR,issued_on="2026-10-01"))
x("met + Hindi छूट","E",M("टर्नओवर","विगत तीन वर्षों में औसत वार्षिक टर्नओवर न्यूनतम 2 करोड़ रुपये। स्टार्टअप को टर्नओवर में छूट दी जाएगी।",2*CR),*T5(3,3,3))
# ---- 20 not met: ten plain, truly out
o(s,"short works","N",X("The bidder must have completed one similar work of not less than Rs. 8 crore, or two of Rs. 6 crore each, in the last seven years."),W(5*CR),W(4*CR,"2023-04-30"))
o(s,"short turnover","N",M("Turnover","The average annual turnover of the bidder in the last three financial years shall be Rs. 5 crore or more.",5*CR),*T5(3,3,4))
o(s,"short solvency pct","N",M("Solvency","A bank solvency of 40% of the estimated cost is required from a nationalised bank."),F("solvency_inr",2*CR,issued_on="2026-10-01"))
o(s,"negative net worth","N",M("Net worth","Net worth of the firm should be positive for the last financial year."),F("net_worth",-1*CR))
o(s,"class IV asks II","N",G("Registration","Contractor must be registered in Class II or higher with Maharashtra PWD."),cert("Maharashtra PWD contractor registration Class IV",**{"class":"Class IV","issuer":"PWD Maharashtra"}))
o(s,"work too old","N",X("One similar work of Rs. 5 crore completed within the last five years ending on the bid due date."),W(9*CR,"2019-08-31"))
o(s,"loss twice","N",M("Profitability","The bidder shall not have incurred a loss in more than one year during the last three financial years."),*PF(0,0,1))
o(s,"capacity short","N",M("Bid capacity","Available bid capacity (A x N x 2 - B) shall be more than the estimated cost of the work."),*T5(4,3,3,2,2),F("active_commitments_b",3*CR))
o(s,"licence expired","N",Q("ISO certificate","Valid ISO 9001 certificate on the last date of bid submission."),cert("ISO 9001:2015","2026-06-30"))
o(s,"Hindi works short","N",X("विगत सात वर्षों में न्यूनतम 6 करोड़ रुपये का एक समान कार्य पूर्ण किया हो।",title="समान कार्य का अनुभव"),W(3*CR))
# ---- ten short on the main test, loosening words present
x("short, 75 percent running ok","O",X("One similar work of Rs. 6 crore completed in the last seven years. Works in progress that are 75% complete may be reckoned."),W(3*CR))
x("short, best two","E",M("Turnover","Average turnover of any two best years in the last five years should be Rs. 4 crore.",4*CR),*T5(2,5,1,4,1))
x("short, parent may lend","O",M("Net worth","Net worth of at least Rs. 3 crore as on 31.03.2026. A bidder may rely on the strength of its parent firm.",3*CR),F("net_worth",1*CR))
x("short, FD instead","O",M("Bank solvency","Solvency certificate of Rs. 3 crore. In its place a fixed deposit receipt of Rs. 1 crore pledged to the department will do.",3*CR),F("solvency_inr",1.5*CR,issued_on="2026-10-01"))
x("short, committee may condone","O",X("One similar work of Rs. 8 crore in last seven years. The tender committee may overlook a shortfall of up to 10 percent."),W(7.5*CR))
x("short, micro spared, status unknown","O",M("Turnover","Average annual turnover of the last three years: Rs. 4 crore. This condition does not apply to micro and small enterprises.",4*CR),*T5(2,2,2))
x("short, other class suffices","O",G("Registration","Class I registration with Maharashtra PWD. Contractors of Class II who have completed a work of Rs. 5 crore are also eligible."),cert("Maharashtra PWD contractor registration Class II",**{"class":"Class II","issuer":"PWD Maharashtra"}),W(6*CR))
x("short, no relaxation","N",M("Turnover","Average annual turnover of the last three years not less than Rs. 4 crore. No relaxation will be given to any bidder.",4*CR),*T5(2,2,2))
x("short, startup only relief","O",X("One similar work of Rs. 5 crore in last seven years. Experience is waived for startups."),W(2*CR))
x("short, Hindi running accepted","O",X("विगत सात वर्षों में 5 करोड़ रुपये का एक समान कार्य पूर्ण किया हो। 80 प्रतिशत पूर्ण चालू कार्य भी मान्य होंगे।",title="समान कार्य"),W(3*CR))
