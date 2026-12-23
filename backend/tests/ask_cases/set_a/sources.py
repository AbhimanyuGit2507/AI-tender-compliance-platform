"""name -> (text, page, clause, kind). kind: chunk | fact | boq"""
S = {}
def s(k, text, page, clause=None, kind="chunk", quote=None): S[k] = dict(text=text.strip(), page=page, clause=clause, kind=kind, quote=quote)

s("cpwd_nit", """
1.1 Percentage rate tenders are invited on behalf of the President of India from eligible contractors for the work of Construction of 48 Nos. Type-III quarters including internal water supply, sanitary and electrical installations at Sector 19, Dwarka, New Delhi.
1.2 The work is estimated to cost Rs. 12,45,60,000/-. This estimate, however, is given merely as a rough guide.
1.3 Earnest Money Deposit: Rs. 22,45,600/-. 50% of earnest money or Rs. 20 lakh, whichever is less, shall have to be deposited in the shape of Insurance Surety Bonds, Account Payee Demand Draft, FDR or Banker's Cheque, and the balance may be deposited in the shape of Bank Guarantee.
1.4 The time allowed for carrying out the work will be 18 (Eighteen) months from the date of start, which shall be reckoned from the 15th day after the date of issue of letter of acceptance or from the first date of handing over of the site, whichever is later.
1.5 Last date and time of submission of bid: 14.10.2026 up to 15:00 hrs.
1.6 Time and date of opening of technical bid: 15.10.2026 at 15:30 hrs.
1.7 The bid for the work shall remain open for acceptance for a period of 75 days from the date of opening of technical bid.
""", 3, "1")
s("cpwd_elig", """
3.1 Contractors who fulfil the following requirements shall be eligible to apply. Joint ventures are not accepted.
3.2 Should have satisfactorily completed the works as mentioned below during the last seven years ending previous day of last date of submission of bids:
(i) Three similar works each costing not less than Rs. 498.24 lakh, or
(ii) Two similar works each costing not less than Rs. 747.36 lakh, or
(iii) One similar work costing not less than Rs. 996.48 lakh.
Similar work shall mean RCC framed structure building of at least four storeys including internal electrical and plumbing works.
3.3 The value of executed works shall be brought to current costing level by enhancing the actual value of work at simple rate of 7% per annum, calculated from the date of completion to the last date of receipt of applications for bids.
3.4 Should have had average annual financial turnover of Rs. 622.80 lakh on construction works during the last three years ending 31st March 2026.
3.5 Should not have incurred any loss in more than two years during the last five years ending 31st March 2026.
3.6 Should have a solvency of Rs. 498.24 lakh certified by his Bankers. The certificate should not be older than six months from the last date of submission of bids.
""", 5, "3")
s("cpwd_gcc", """
CLAUSE 1 (i) The contractor shall submit an irrevocable Performance Guarantee of 5% (Five percent) of the tendered amount within 15 days from the date of issue of letter of acceptance. This period can be further extended by the Engineer-in-Charge up to a maximum period of 7 days on written request of the contractor, with late fee @ 0.1% per day of Performance Guarantee amount.
(ii) The Performance Guarantee shall be initially valid up to the stipulated date of completion plus 60 days beyond that.
CLAUSE 1A The person whose bid is accepted shall permit Government to deduct a sum at the rate of 2.5% of the gross amount of each running and final bill till the sum deducted amounts to security deposit of 2.5% of the tendered value of the work.
CLAUSE 2 Compensation for delay of work shall be @ 1% per month of delay to be computed on per day basis, provided always that the total amount of compensation for delay shall not exceed 10% of the tendered value of work.
CLAUSE 10B (ii) Mobilisation advance not exceeding 10% of the tendered value may be given, if requested by the contractor in writing within one month of the order to commence the work, against a Bank Guarantee for 110% of the advance. It shall bear simple interest at the rate of 10 per cent per annum.
CLAUSE 17 The security deposit of the contractor shall not be refunded before the expiry of twelve months after the issue of the certificate of completion of work, or till the final bill has been prepared and passed, whichever is later.
CLAUSE 21 The contract shall not be assigned or sublet without the written approval of the Engineer-in-Charge.
""", 41, "1")
s("nhai_rfp", """
2.1.11 The Bidder may be a single entity or a Joint Venture. The number of members in the JV shall be limited to 3 (three).
2.1.12 The Lead Member shall itself meet at least 60% of the requirement of Bid Capacity, Technical and Financial Capacity, and each of the other JV members shall meet at least 30% individually, and the JV as a whole shall cumulatively fulfil 100% of the requirement.
2.2.2.1 The Bid Capacity of the Bidder shall be more than the total Bid value. The assessed Bid capacity will be computed as (A x N x 2.5 - B + C), where N is the number of years prescribed for completion of work and B is the value of existing commitments.
2.2.2.2 (i) For demonstrating technical capacity and experience, the Bidder shall, over the past 7 (seven) financial years preceding the Bid Due Date, have received payments for construction of Eligible Projects such that the sum total is more than Rs. 187.30 crore (the "Threshold Technical Capacity").
2.2.2.3 (i) The Bidder shall have a minimum Net Worth of Rs. 9.37 crore at the close of the preceding financial year.
(ii) The Bidder shall have a minimum Average Annual Turnover of Rs. 37.46 crore for the last 5 (five) financial years.
2.20.1 The Bidder shall furnish as part of its Bid, a Bid Security of Rs. 1.87 crore in the form of an e-Bank Guarantee, Insurance Surety Bond or through RTGS/NEFT. The Bid Security shall remain valid for a period of 180 days from the Bid Due Date.
2.20.3 Any Bid not accompanied by the Bid Security shall be summarily rejected by the Authority as non-responsive.
""", 22, "2.2")
s("nhai_sched", """
1.3 Schedule of Bidding Process. The Authority shall endeavour to adhere to the following schedule:
1. Last date for receiving queries: 05 November 2026
2. Pre-Bid meeting at venue: 09 November 2026 at 1130 hrs, NHAI HQ, Sector-10, Dwarka
3. Authority response to queries latest by: 16 November 2026
4. Last date of Request for BID Document: 30 November 2026 up to 1100 hrs
5. Bid Due Date: 30 November 2026 up to 1100 hrs
6. Physical submission of Bid Security/POA etc.: 01 December 2026 up to 1100 hrs
7. Opening of Technical Bids: 01 December 2026 at 1130 hrs
8. Validity of BID: 120 days from Bid Due Date
9. Signing of Agreement: within 28 days of issue of LOA
The cost of the RFP document is Rs. 50,000 (Rupees fifty thousand only), which is non-refundable.
""", 9, "1.3")
s("rail_pg", """
16.(4) The procedure for obtaining Performance Guarantee is outlined below:
(a) The successful bidder shall have to submit a Performance Guarantee (PG) within 21 (Twenty one) days from the date of issue of Letter of Acceptance (LOA). Extension of time for submission of PG beyond 21 (Twenty one) days and upto 60 days from the date of issue of LOA may be given by the Authority who is competent to sign the contract agreement. However, a penal interest of 12% per annum shall be charged for the delay beyond 21 (Twenty one) days, i.e. from 22nd day after the date of issue of LOA. Further, if the 60th day happens to be a declared holiday in the concerned office of the Railway, submission of PG can be accepted on the next working day.
In all other cases, if the Contractor fails to submit the requisite PG even after 60 days from the date of issue of LOA, the contract is liable to be terminated. The failed Contractor shall be debarred from participating in re-tender for that work.
(b) The successful bidder shall submit the Performance Guarantee (PG) in any of the following forms, amounting to 5% of the original contract value: (i) A deposit of Cash; (ii) Irrevocable Bank Guarantee; (iii) Government Securities including State Loan Bonds at 5% below the market value; (iv) Pay Orders and Demand Drafts tendered by any Scheduled Commercial Bank of India.
(e) The Performance Guarantee (PG) shall be released after physical completion of the work based on 'Completion Certificate' issued by the competent authority stating that the Contractor has completed the work in all respects satisfactorily.
""", 48, "16(4)")
s("rail_nit", """
NORTH WESTERN RAILWAY - JODHPUR DIVISION. E-Tender No. JU-ENGG-2026-27-064
Name of Work: Construction of Limited Height Subway in lieu of level crossing No. C-112 between Merta Road and Rain stations.
Advertised Value: Rs. 6,38,42,917.45. Bid Security: Rs. 4,69,200.00
Tender Closing Date/Time: 22/09/2026 15:00. Pre-Bid Conference Required: No
Validity of Offer: 60 days. Period of Completion: 11 months (inclusive of monsoon period).
Tender Type: Open. Bidding System: Single Packet System. Tendering Section: WORKS. Ranking Order for Bids: Lowest to Highest.
Are JV allowed to bid: No. Are Consortium allowed to bid: No.
Technical criterion: The tenderer must have successfully completed any one of the following during last 07 (seven) years, ending last day of month previous to the one in which tender is invited: three similar works each costing not less than 30% of advertised value; or two similar works each costing not less than 40%; or one similar work costing not less than 60% of advertised value of the tender.
Financial criterion: The tenderer must have minimum average annual contractual turnover of V/N or V whichever is less, where V is the advertised value of the tender in crores of Rupees and N is the number of years prescribed for completion of work.
""", 1)
s("rail_gcc", """
17A.(iv) The time for the completion of the work shall be deemed to be of the essence of the contract.
17B. Extension of Time with Liquidated Damages (LD) for delay due to Contractor: the Railway shall recover from the Contractor as agreed damages a sum equivalent to 1/2 of 1% of the contract value of the works for each week or part of the week, subject to total amount of liquidated damages not exceeding 5% of the contract value.
16.(1) The Security Deposit shall be 5% of the contract value. The Bid Security of the Contractor shall be retained as part of Security Deposit and the balance shall be recovered at the rate of 6% of the bill amount till the full Security Deposit is recovered.
16.(2) Security Deposit shall be returned to the Contractor after expiry of the maintenance period. No interest shall be payable upon the Bid Security and Security Deposit.
46A.1 Price Variation Clause shall be applicable only in tenders having advertised value above Rs. 5 crore. No price variation shall be payable where the period of completion is 12 months or less.
47. The maintenance period shall be six months from the date of issue of the certificate of completion.
63. All disputes shall be referred to the General Manager, whose decision shall be given within 120 days after receipt of the Contractor's representation.
""", 52)
s("gem", """
Bid Number: GEM/2026/B/6871204. Bid End Date/Time: 06-11-2026 19:00:00. Bid Opening Date/Time: 06-11-2026 19:30:00
Bid Offer Validity (From End Date): 90 (Days)
Ministry/State Name: Ministry of Health and Family Welfare. Item Category: Online UPS 10 KVA (V2)
Total Quantity: 64
Minimum Average Annual Turnover of the bidder (For 3 Years): 45 Lakh (s)
OEM Average Turnover (Last 3 Years): 210 Lakh (s)
Years of Past Experience Required for same/similar service: 3 Year (s)
MSE Relaxation for Years of Experience and Turnover: Yes | Complete
Startup Relaxation for Years of Experience and Turnover: No
Bid to RA enabled: No. Type of Bid: Two Packet Bid
Time allowed for Technical Clarifications during technical evaluation: 2 Days
EMD Detail - Advisory Bank: State Bank of India. EMD Amount: 128000
ePBG Detail - ePBG Percentage(%): 3.00. Duration of ePBG required (Months): 26
MII Compliance: Yes. MSE Purchase Preference: Yes. Purchase preference to MSE OEMs available upto price within L-1 + 15%.
""", 1)
s("gem_atc", """
Buyer Added Bid Specific Terms and Conditions
1. OPTION CLAUSE: The Purchaser reserves the right to increase or decrease the quantity to be ordered up to 25 percent of bid quantity at the time of placement of contract.
2. Delivery: Supply, installation and commissioning shall be completed within 45 days from the date of contract. Consignee AIIMS Jodhpur: 40 units; Consignee AIIMS Raipur: 24 units.
3. Warranty: 24 months comprehensive on-site warranty including batteries, from the date of final acceptance.
4. Bidder's offer is liable to be rejected if they do not upload any of the certificates / documents sought in the Bid document. OEM authorisation certificate is mandatory when the bidder is not the manufacturer.
5. Payment: 80% of the contract value shall be released on delivery and the remaining 20% after successful installation and acceptance.
6. Liquidated damages of 0.5% of the contract value per week of delay shall be levied subject to a maximum of 10% of the contract value.
7. Failure of any UPS shall be attended within 24 hours of complaint; otherwise penalty of Rs. 500 per day per unit shall be charged.
""", 6)
s("pwd_mh", """
GOVERNMENT OF MAHARASHTRA, PUBLIC WORKS DEPARTMENT, EXECUTIVE ENGINEER, P.W. DIVISION, SATARA
B-1 tender notice No. 37 for 2026-27. Name of work: Improvement to Medha Kelghar road SH-139 km 12/00 to 18/500.
Estimated cost (excluding GST): Rs. 4,86,20,500/-. Earnest money: Rs. 2,43,500/-. Cost of blank tender form: Rs. 5,900/- (non refundable) to be paid online.
Class of contractor: Class III and above. Time limit: 12 calendar months including monsoon.
Security deposit: 4% - 2% in the form of FDR or NSC at the time of agreement and 2% through R.A. bills.
Downloading period of tender: from 03/08/2026 10.00 hrs to 24/08/2026 17.30 hrs. Opening of technical envelope: 26/08/2026 at 12.30 hrs, if possible.
Additional performance security: If the offer is lower than 1% to 10% below the estimated cost, 1% of the estimated cost. If the offer is more than 10% below, 1% plus the difference between the quoted percentage and 10%.
The contractor must own or have a valid lease agreement for a hot mix plant situated within 60 km of the work site.
Defect liability period: 24 months from the date of completion. During this period the contractor shall repair all potholes at his own cost.
Conditional tenders shall be summarily rejected. No mobilisation advance will be paid.
""", 2)
s("hi_nit", """
कार्यालय अधिशासी अभियंता, प्रांतीय खण्ड, लोक निर्माण विभाग, बाराबंकी। अल्पकालीन ई-निविदा सूचना सं. 412
1. कार्य का नाम: हैदरगढ़-सुबेहा मार्ग के किमी 4 से 11 तक चौड़ीकरण एवं सुदृढ़ीकरण का कार्य।
2. अनुमानित लागत: रु. 318.75 लाख। धरोहर धनराशि: रु. 6.38 लाख।
3. निविदा प्रपत्र का मूल्य: रु. 3,540/- (अप्रतिदेय)।
4. कार्य पूर्ण करने की अवधि: 9 माह (वर्षा ऋतु सहित)।
5. ई-निविदा अपलोड करने की अंतिम तिथि 18.11.2026 को अपराह्न 12:00 बजे तक है। तकनीकी निविदा दिनांक 19.11.2026 को अपराह्न 12:30 बजे खोली जाएगी।
6. निविदा की वैधता 90 दिन होगी।
7. लोक निर्माण विभाग में श्रेणी 'ए' में पंजीकृत ठेकेदार ही निविदा में भाग ले सकते हैं।
8. धरोहर धनराशि राष्ट्रीय बचत पत्र अथवा सावधि जमा रसीद के रूप में अधिशासी अभियंता के पक्ष में बंधक होनी चाहिए। बिना धरोहर धनराशि के निविदा स्वीकार नहीं की जाएगी।
""", 1)
s("hi_cond", """
12. सफल निविदादाता को स्वीकृति पत्र जारी होने के 14 दिनों के भीतर अनुबंधित लागत का 5 प्रतिशत परफारमेंस सिक्योरिटी के रूप में जमा करना होगा।
13. विलम्ब की दशा में प्रति सप्ताह अनुबंधित लागत का 0.5 प्रतिशत की दर से अर्थदण्ड लगाया जाएगा, जो अधिकतम 10 प्रतिशत तक सीमित होगा।
14. निविदादाता ने विगत पांच वर्षों में अनुमानित लागत के 40 प्रतिशत मूल्य का एक समान प्रकृति का कार्य पूर्ण किया हो।
15. विगत तीन वित्तीय वर्षों का औसत वार्षिक टर्नओवर न्यूनतम रु. 160 लाख होना चाहिए।
16. अनुरक्षण अवधि कार्य पूर्ण होने की तिथि से दो वर्ष होगी, जिसमें समस्त मरम्मत ठेकेदार अपने व्यय पर करेगा।
17. संयुक्त उपक्रम (जे.वी.) को अनुमति नहीं है।
18. ठेकेदार के पास चरित्र प्रमाण पत्र एवं हैसियत प्रमाण पत्र होना अनिवार्य है। हैसियत प्रमाण पत्र जिलाधिकारी द्वारा निर्गत होना चाहिए।
19. मोबिलाइजेशन अग्रिम देय नहीं होगा।
""", 4)
s("hwb", """
1.1 Name of work: Periodical cleaning of Roads and Drains in HWP (M) Colony for the year 2026-2028.
1.2 Estimated cost put to tender: Rs. 41,54,000/-
1.3 Earnest Money Deposit of Rs. 83,080/- in the form of crossed DD/ Bankers Cheque /FDR issued by a scheduled bank in favor of Pay & Accounts Officer, HWPM drawn on SBI, HWP (M) branch. (a) EMD in the form of Cheque will not be accepted. (b) The EMD DD/ BC shall be valid for minimum 60 days from date of opening of tender. Tender/offer without valid EMD will be summarily rejected.
1.13 Defect liability period: 03 (Three calendar) Months
1.15 Validity of Tender: 120 days from the last date of submission of tenders
2.3 Should have satisfactorily completed the works of magnitude as mentioned below during the last Seven years:
(a) One similar completed work of aggregate value not less than Rs. 33.23 lakhs {80% x 41.54 Lakh} (or)
(b) Two similar completed works, each value not less than Rs. 24.92 lakhs {60% x 41.54 Lakh} (or)
(c) Three similar completed works, each value not less than Rs. 16.62 lakhs {40% x 41.54 Lakh}.
Similar work means: Road & Storm water drain cleaning works/ Civil Maintenance works/ Miscellaneous Civil Works.
For this purpose, cost of work shall mean gross value of the completed work including cost of material supplied by the Government/ Client but excluding those supplied free of cost.
""", 2, "1")
s("wii", """
17. Forfeiture of earnest money:
i) If any tenderer withdraws his tender or makes any modification in the terms & conditions of the tender which is not acceptable to the department within 7 days after last date of submission of bids, then the Government shall without prejudice to any other right or remedy, be at liberty to forfeit 50% of the earnest money absolutely irrespective of letter of acceptance for the work is issued or not.
ii) If any tenderer withdraws his tender after expiry of 7 days after last date of submission of bids, the Government shall be at liberty to forfeit 100% of the earnest money absolutely.
iii) In case of forfeiture of earnest money as prescribed above, the bidders shall not be allowed to participate in the rebidding process of the same work.
18. The successful bidder, on acceptance of his bid by the Accepting Authority shall within 15 days from the stipulated date of start of the work, sign the contract.
19. The contractor shall engage one Graduate Engineer with 5 years experience or two Diploma Engineers. In case of failure, a recovery of Rs. 30,000 per month shall be made.
20. GST @ 18% shall be paid extra by the department on submission of invoice. Labour cess at 1% shall be deducted from each bill.
21. Water shall be arranged by the contractor at his own cost. Electricity will be supplied by the department at one point on chargeable basis.
""", 11, "17")
s("corr", """
CORRIGENDUM No. 2 dated 09.10.2026
The following amendments are made in the NIT: 
Last date and time of submission of bid: For 14.10.2026 up to 15:00 hrs, read 28.10.2026 up to 15:00 hrs.
Date of opening of technical bid: For 15.10.2026, read 29.10.2026 at 15:30 hrs.
Clause 3.4: For average annual financial turnover of Rs. 622.80 lakh, read Rs. 373.68 lakh.
All other terms and conditions of the NIT remain unchanged.
""", 1)
s("jj", """
5.2 The contractor shall operate and maintain the water supply scheme for a period of 10 years after commissioning, which shall follow a trial run of 3 months.
5.3 Payment schedule for pipe laying: 70% on supply and laying, 20% on hydro-testing, 10% on commissioning.
5.4 HDPE pipes shall conform to IS 4984 and DI pipes shall be of class K-9 conforming to IS 8329. Minimum cover over pipes shall be 1.0 m.
5.5 The capacity of the elevated service reservoir shall be 250 kL with staging of 15 m. The tube well shall be drilled to a depth of 180 m.
5.6 Third party inspection charges shall be borne by the Department. Royalty and testing charges shall be borne by the contractor.
5.7 Bidders shall visit the site before quoting. A site visit certificate signed by the Assistant Engineer is mandatory.
5.8 Bids of firms blacklisted by any Government department during the last 3 years shall not be considered.
5.9 A penalty of Rs. 5,000 per day shall be levied if water supply is interrupted for more than 48 hours.
""", 17, "5")
s("boq1", "BOQ item 4.2.1: Providing and laying in position specified grade of reinforced cement concrete M-25, excluding the cost of centering, shuttering, finishing and reinforcement. Quantity: 1,486.5 cum. Department's estimated rate: ₹8,245.6 per cum.", None, "BOQ item 4.2.1", "boq")
s("boq2", "BOQ item 5.22.6: Steel reinforcement for R.C.C. work including straightening, cutting, bending, placing in position and binding all complete, Thermo-Mechanically Treated bars of grade Fe-500D or more. Quantity: 1,65,200 kg. Department's estimated rate: ₹92.35 per kg.", None, "BOQ item 5.22.6", "boq")
s("boq3", "BOQ item 11.38: Providing and laying vitrified floor tiles in size 600 x 600 mm with water absorption less than 0.08%. Quantity: 3,240 sqm. Department's estimated rate: ₹1,412 per sqm. Changed by a corrigendum.", None, "BOQ item 11.38", "boq")
s("f_emd", 'EMD (bid security): ₹22,45,600. The tender says: "Earnest Money Deposit: Rs. 22,45,600/-"', 3, "1.3", "fact", "Earnest Money Deposit: Rs. 22,45,600/-")
s("f_close", 'Last date to submit the bid: 28 October 2026, 3:00 PM. The tender says: "read 28.10.2026 up to 15:00 hrs."', 1, None, "fact", "read 28.10.2026 up to 15:00 hrs.")
s("f_pre", 'Pre-bid meeting: 09 November 2026 at 1130 hrs. The tender says: "Pre-Bid meeting at venue: 09 November 2026 at 1130 hrs"', 9, None, "fact", "Pre-Bid meeting at venue: 09 November 2026 at 1130 hrs")
