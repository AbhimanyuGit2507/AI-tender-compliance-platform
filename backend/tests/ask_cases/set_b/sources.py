"""Five invented notices in the usual wordings. name -> text, page, clause, kind (chunk | fact | boq), quote."""
S = {}


def s(k, text, page, clause=None, kind="chunk", quote=None):
    S[k] = dict(text=text.strip(), page=page, clause=clause, kind=kind, quote=quote)


s("hosp", """
2.1 Sealed bids are invited for mechanised housekeeping of the 300-bedded District Hospital for a period of two years, extendable by one year on mutual consent.
2.2 EMD of Rs. 3,75,000/- shall be submitted by Fixed Deposit Receipt or Bank Guarantee valid for 45 days beyond the final bid validity period.
2.3 The agency shall deploy not less than 62 workers in three shifts, of which at least 40% shall be women.
2.4 Payment shall be made within 30 days of receipt of the bill along with proof of EPF and ESI deposit for the previous month.
2.5 A deduction of Rs. 1,000 per worker per day shall be made for absence without replacement.
2.6 Cleaning material shall be supplied by the hospital. Machines and uniforms shall be arranged by the agency at its own cost.
2.7 The contract may be terminated by either party by giving 60 days' notice in writing.
""", 3, "2")
s("hosp_elig", """
4.1 The bidder must have an average annual turnover of Rs. 1.80 crore in the last three financial years.
4.2 The bidder must have three years' experience of housekeeping in a hospital of 100 beds or more.
4.3 Micro and Small Enterprises are exempted from EMD but not from the turnover criterion.
4.4 Consortium bids are not permitted. A bidder may submit only one bid.
""", 5, "4")
s("bridge", """
SECTION 1: Construction of high level bridge across river Tons at km 23.400 on EPC mode.
Contract price for bid security: Rs. 84.50 crore. Bid Security: Rs. 84.50 lakh. Cost of bid document: Rs. 25,000 plus 18% GST (non-refundable).
Bids shall be submitted online on or before 19.02.2027 up to 17:00 hrs. Technical bids shall be opened on 22.02.2027 at 11:00 hrs. Financial bids will be opened on a date to be notified.
Construction period: 30 months from the appointed date. Defects liability period: 10 years from the date of completion.
Performance security: 3% of the contract price, to be submitted within 30 days of receipt of the Letter of Acceptance. If the bid is lower than the estimated price by more than 20%, additional performance security shall be payable.
Damages for delay: 0.05% of the contract price per day, subject to a maximum of 10% of the contract price.
""", 9, "1")
s("bridge_adv", """
19.2 The Authority shall make an interest-bearing advance payment equal to 10% of the contract price for mobilisation expenses, in two instalments of 5% each. The rate of interest is bank rate plus 2% per annum.
19.3 The contractor shall not sub-contract more than 49% of the contract price. Prior approval of the Authority is required for any sub-contract above 5% of the contract price.
19.4 Price adjustment is applicable, with the base month being the month preceding the bid due date.
""", 44, "19")
s("school", """
Name of work: Supply of 1,150 dual desks to Government Senior Secondary Schools, Kota. Estimated value Rs. 57,50,000.
Bid security 2% of the estimated value i.e. Rs. 1,15,000. Small industries of Rajasthan: 0.5% of the quantity offered.
Samples of the dual desk must be deposited before the opening of the technical bid; bids without samples will not be considered.
Delivery: within 60 days from the date of the supply order. Late delivery: 2.5% for delay up to one fourth of the period, 10% for delay beyond three fourths.
Guarantee: 36 months against manufacturing defects. Payment: 90% on receipt and inspection, 10% after 6 months.
Transport and unloading charges are included in the quoted rate. GST will be paid extra.
Rates shall be valid for 120 days from the date of opening of the technical bid.
""", 2)
s("hindi", """
1. कार्य: ग्राम रामपुर में 200 किली क्षमता की ओवरहेड टंकी का निर्माण। लागत रु. 92.40 लाख।
2. अमानत राशि रु. 92,400/- ऑनलाइन जमा करनी होगी। निविदा शुल्क रु. 1,500/- वापस नहीं किया जाएगा।
3. निविदा जमा करने की अंतिम तिथि 08.03.2027 को सायं 05:00 बजे तक है। निविदा 10.03.2027 को प्रातः 11:00 बजे खोली जाएगी।
4. कार्य 10 माह में वर्षा काल को छोड़कर पूर्ण किया जाएगा। विलम्ब पर प्रतिदिन 0.1 प्रतिशत की कटौती होगी, अधिकतम 6 प्रतिशत।
5. जल एवं विद्युत की व्यवस्था ठेकेदार स्वयं करेगा। सामग्री का परीक्षण शुल्क विभाग वहन करेगा।
6. स्टार्टअप को अनुभव में छूट है, टर्नओवर में छूट नहीं है।
""", 1)
s("dg", """
7.1 Supply, installation, testing and commissioning of two nos. 250 kVA DG sets at the Regional Data Centre, Guwahati.
7.2 The OEM must have supplied at least ten DG sets of 250 kVA or above in the last five years. The bidder, if not the OEM, shall submit a Manufacturer's Authorisation Form.
7.3 Warranty shall be 24 months from commissioning or 30 months from the date of supply, whichever is earlier.
7.4 Routine tests shall be carried out at the manufacturer's works in the presence of the purchaser's representative. Travel costs of the representative shall be borne by the purchaser.
7.5 The response time for breakdown calls is 6 hours; a penalty of Rs. 2,000 per hour applies after 24 hours of downtime.
""", 12, "7")
s("dg_boq", "BOQ item 3.4: Supply and laying of 3.5 core 240 sqmm aluminium armoured cable. Quantity: 180 metre. Department's estimated rate: ₹1,265 per metre.", None, "BOQ item 3.4", "boq")
