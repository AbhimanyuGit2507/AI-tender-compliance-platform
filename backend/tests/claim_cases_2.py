"""A second set, written after the check itself was finished and with other sources and wordings."""
P = ("2.1 Offers must be kept valid for a period of 90 (ninety) days reckoned from the closing date. Offers with shorter validity will be summarily rejected.\n"
     "2.2 Earnest Money: Rs. 1,50,000/- (Rupees One Lakh Fifty Thousand only). Micro & Small Enterprises holding Udyam registration are exempt from Earnest Money. "
     "Offers received without earnest money or proof of exemption shall not be entertained.\n"
     "2.3 Tenders shall be received online up to 1400 hrs on 22-02-2027 and Part-I will be opened at 1430 hrs on the same day. The price part of technically qualified bidders will be opened on 08-03-2027.")
Q = ("3.4 The tenderer should have an average annual financial turnover of at least Rs. 45 lakh during the last three financial years ending 31.03.2026. "
     "Solvency certificate of Rs. 60 lakh from a scheduled bank, not older than 12 months, is required.\n"
     "3.5 Successful tenderer shall furnish performance guarantee equal to 3% of the contract price within 21 days of the letter of acceptance. "
     "The performance guarantee shall be valid up to 60 days beyond the completion of warranty.\n"
     "3.6 Security deposit at 2.5% will be recovered from each running bill. Mobilisation advance is not admissible.\n"
     "3.7 Bidders may form a Joint Venture of not more than two members. The lead partner must meet 60% of the turnover criterion and the other partner 30%.")
R = ("4.1 Delivery shall be completed in 10 weeks. For late delivery, damages of 1% per week, limited to 5% of the undelivered value, will be deducted.\n"
     "4.2 Payment: 80% against delivery and 20% after installation, within 30 days of invoice.\n"
     "4.3 Warranty is 24 months from commissioning. Prices are firm; no price variation is payable. GST will be paid extra at actuals.\n"
     "4.4 The earnest money will be forfeited if the bidder withdraws. Dispute resolution by arbitration is excluded; courts at Pune have jurisdiction.\n"
     "4.5 Site visit is optional. Two sealed envelopes are needed; the hard copy must reach by 25-02-2027.")
RIGHT = [
    (P, "Your offer has to be valid for ninety days from the closing date [1]."), (P, "The EMD is ₹1.5 lakh [1]."), (P, "MSEs with Udyam registration don't have to pay the EMD [1]."),
    (P, "Upload the tender by 2 PM on 22 February 2027 [1]."), (P, "The technical part opens at 2:30 PM the same day [1]."), (P, "Price bids will be opened on 8 March 2027 [1]."),
    (P, "Without the EMD or exemption proof your offer will be rejected [1]."), (P, "Udyam wale MSE ko EMD se chhoot hai [1]."), (P, "ईएमडी 1,50,000 रुपये है [1]।"),
    (P, "Offers valid for less than 90 days are rejected [1]."),
    (Q, "You need an average turnover of 45 lakh rupees over the last 3 financial years [1]."), (Q, "A solvency certificate of ₹60 lakh is needed [1]."),
    (Q, "The solvency certificate must not be more than 12 months old [1]."), (Q, "Give a performance guarantee of 3% within 21 days of the letter of acceptance [1]."),
    (Q, "Security deposit of 2.5% is cut from every running bill [1]."), (Q, "There is no mobilisation advance [1]."), (Q, "Yes, a joint venture of up to two members is allowed [1]."),
    (Q, "The lead partner must meet 60% of the turnover and the other partner 30% [1]."), (Q, "The turnover years end on 31 March 2026 [1]."), (Q, "Mobilisation advance nahi milega [1]."),
    (R, "Deliver within 10 weeks [1]."), (R, "Late delivery costs 1% per week, at most 5% [1]."), (R, "80% is paid on delivery and 20% after installation [1]."),
    (R, "Invoices are paid within 30 days [1]."), (R, "The warranty lasts two years [1]."), (R, "GST is paid extra [1]."), (R, "Your price is fixed; there is no price variation [1]."),
    (R, "You lose the EMD if you withdraw your bid [1]."), (R, "A site visit is not compulsory [1]."), (R, "Send the hard copy by 25 February 2027 [1]."), (R, "You need two sealed envelopes [1]."),
]
WRONG = [
    (P, "Your offer has to be valid for 60 days [1]."), (P, "The offer must stay valid for ninety weeks [1]."), (P, "The EMD is ₹15 lakh [1]."), (P, "MSEs have to pay the EMD [1]."),
    (P, "Nobody is exempt from the EMD [1]."), (P, "Upload the tender by 2:30 PM on 22 February 2027 [1]."), (P, "The deadline is 8 March 2027 [1]."), (P, "The price bids open on 22 February 2027 [1]."),
    (P, "Offers without EMD will be accepted [1]."), (P, "The tender closes at 4 PM [1]."), (P, "The performance guarantee is Rs. 1,50,000 [1]."), (P, "MSE ko EMD dena hoga [1]."),
    (Q, "You need a turnover of Rs. 60 lakh [1]."), (Q, "The solvency certificate must be for Rs. 45 lakh [1]."), (Q, "Net worth must be at least Rs. 45 lakh [1]."), (Q, "The performance guarantee is 2.5% [1]."),
    (Q, "The security deposit is 3% [1]."), (Q, "Give the performance guarantee within 60 days [1]."), (Q, "Mobilisation advance is available [1]."), (Q, "Joint ventures are not allowed [1]."),
    (Q, "A joint venture of up to three members is allowed [1]."), (Q, "The lead partner must meet 30% of the turnover [1]."), (Q, "The turnover may be at most Rs. 45 lakh [1]."), (Q, "Turnover of the last 5 years counts [1]."),
    (R, "Deliver within 10 days [1]."), (R, "Late delivery costs 1% per day [1]."), (R, "The penalty can go up to 10% [1]."), (R, "20% is paid on delivery [1]."), (R, "The warranty is 12 months [1]."),
    (R, "The warranty is 10 weeks [1]."), (R, "GST is included in your price [1]."), (R, "Price variation is payable [1]."), (R, "The EMD is refunded if you withdraw [1]."), (R, "A site visit is compulsory [1]."),
    (R, "Disputes go to arbitration, which is allowed [1]."), (R, "Submit the bid by 25 February 2027 [1]."), (R, "You need three sealed envelopes [1]."), (R, "Bills are paid within 24 months [1]."),
]

# a third set, again written against a finished check
U = """12.1 The Contractor shall execute the works within a period of 9 (nine) months including monsoon. 12.2 A penalty @ Rs. 5,000 per day of delay shall be recovered, not exceeding 7.5% of the accepted tender amount.
12.3 Bid Security of Rs. 85,000/- in favour of the Commissioner. Start-ups are required to submit bid security. 12.4 Bidder should not have been blacklisted in the past three years. 12.5 The bidder must own at least two excavators and one batching plant.
12.6 Interest at 12% per annum will be charged on mobilisation advance, which is limited to 10%. 12.7 Withdrawal of bids after the due date is not permitted. 12.8 No conveyance charges will be paid. Bidders are allowed to modify their bids before the closing time, 1730 hrs on 11.03.2027."""
V = """Turnover: Rs. 3 Crore (MSE: Rs. 1.5 Crore). Working capital: Rs. 75 Lakh. Bid opening: 12.03.2027 at 10:30 hrs. Clarifications till 01.03.2027. Performance security 5% to be submitted within 15 days; refunded 60 days after completion. Retention 5%. No interest shall be payable on performance security. Sub-contracting permitted up to 25% of the work with prior approval. Bidders registered with CPWD class II and above are eligible. EMD exemption is available to MSEs only on submitting Udyam certificate."""
RIGHT += [
    (U, "The work must be done in 9 months, monsoon included [1]."),
    (U, "The delay penalty is Rs. 5,000 per day, up to 7.5% [1]."),
    (U, "Startups must also pay the bid security [1]."),
    (U, "You must not have been blacklisted in the last 3 years [1]."),
    (U, "You need two excavators and one batching plant of your own [1]."),
    (U, "The mobilisation advance is at most 10%, at 12% interest a year [1]."),
    (U, "You can change your bid until 5:30 PM on 11 March 2027 [1]."),
    (U, "You cannot withdraw your bid after the due date [1]."),
    (U, "Bid security ₹85,000 hai [1]."),
    (V, "The turnover needed is Rs. 3 crore; for MSEs it is Rs. 1.5 crore [1]."),
    (V, "Working capital of Rs. 75 lakh is needed [1]."),
    (V, "You may sub-contract up to 25% of the work with approval [1]."),
    (V, "MSEs are exempt from the EMD if they submit the Udyam certificate [1]."),
    (V, "The performance security carries no interest [1]."),
    (V, "CPWD class II contractors are eligible [1]."),
    (V, "The performance security is returned 60 days after completion [1]."),
    (V, "Submit the performance security within 15 days [1]."),
    (V, "Bids open on 12 March 2027 at 10:30 AM [1]."),
]
WRONG += [
    (U, "The work must be done in 9 weeks [1]."),
    (U, "The delay penalty is Rs. 5,000 per week [1]."),
    (U, "The penalty is at least 7.5% [1]."),
    (U, "Startups are exempt from bid security [1]."),
    (U, "You need three excavators [1]."),
    (U, "You need two batching plants [1]."),
    (U, "The advance carries 10% interest [1]."),
    (U, "The mobilisation advance is interest free [1]."),
    (U, "You can withdraw your bid after the due date [1]."),
    (U, "You can change your bid until 7:30 PM on 11 March 2027 [1]."),
    (U, "Conveyance charges will be paid [1]."),
    (U, "The performance security is Rs. 85,000 [1]."),
    (U, "Bidder ko pichhle paanch saal me blacklist nahi hona chahiye [1]."),
    (U, "Bids cannot be modified before closing [1]."),
    (V, "The turnover needed is Rs. 1.5 crore [1]."),
    (V, "The working capital needed is Rs. 3 crore [1]."),
    (V, "The deadline is 12.03.2027 at 10:30 [1]."),
    (V, "Submit bids by 1 March 2027 [1]."),
    (V, "Sub-contracting is not allowed [1]."),
    (V, "You may sub-contract up to 50% [1]."),
    (V, "All bidders are exempt from the EMD [1]."),
    (V, "The performance security is returned in 15 days [1]."),
    (V, "The performance security earns interest [1]."),
    (V, "CPWD class II contractors are not eligible [1]."),
    (V, "The turnover for MSEs is Rs. 3 crore [1]."),
    (V, "MSE ka turnover 3 crore hona chahiye [1]."),
]

# a fourth set: a municipal notice, a Hindi notice, and a form that answers itself ("Reverse auction: Yes")
W = """5. The tender document can be downloaded from 02.02.2027 to 25.02.2027 up to 6.00 PM. Pre-bid meeting will be held on 10.02.2027 at 11.30 AM in the office of the Executive Engineer.
6. Tender fee Rs. 2,360/- (non-refundable) and EMD Rs. 3,20,000/- shall be paid online. FDR and bank guarantee will not be accepted towards EMD.
7. The bidder should have completed one similar work costing not less than Rs. 1.28 crore, or two similar works each costing not less than Rs. 96 lakh, during last seven years.
8. The rates shall be inclusive of all taxes except GST. Conditional tenders shall be rejected. Bidder's net worth should be positive for last two years."""
X = """निविदा की अंतिम तिथि 18.02.2027 अपराह्न 3 बजे तक है। निविदा दिनांक 19.02.2027 को खोली जाएगी। धरोहर राशि 75,000 रुपये जमा करना अनिवार्य है। कार्य 6 माह में पूर्ण करना होगा। संयुक्त उद्यम की अनुमति नहीं है। निविदा 120 दिन तक वैध रहेगी।"""
Y = """Bank guarantee for performance: 10% of order value, valid for 14 months. Defect liability period: 12 months. Reverse auction: Yes. Consortium: No. Offer validity (days): 75. Quantity: 450 nos. Experience required: 3 years. Turnover of bidder: 90 Lakh(s). Turnover of OEM: 2 Crore(s). MSE purchase preference: Yes. Start-up exemption for experience and turnover: No. Inspection by third party agency. Option clause: quantity may be increased by 25%. Delivery: 45 days."""
RIGHT += [
    (W, "The tender fee of ₹2,360 is not refunded [1]."),
    (W, "You can download the documents till 25 February 2027, 6 PM [1]."),
    (W, "The pre-bid meeting is on 10 Feb 2027 at 11:30 in the morning [1]."),
    (W, "An FDR will not be accepted for the EMD [1]."),
    (W, "You need one similar work of ₹1.28 crore or two of ₹96 lakh each in the last 7 years [1]."),
    (W, "Your rates include all taxes except GST [1]."),
    (W, "A conditional tender will be rejected [1]."),
    (W, "EMD online bharna hoga, 3.2 lakh rupaye [1]."),
    (X, "The last date is 18 February 2027, 3 PM [1]."),
    (X, "The EMD is Rs. 75,000 and is mandatory [1]."),
    (X, "Joint ventures are not allowed [1]."),
    (X, "काम छह माह में पूरा करना है [1]."),
    (X, "The bid is valid for 120 days [1]."),
    (X, "Tender 19 February 2027 ko khulega [1]."),
    (X, "संयुक्त उद्यम मान्य नहीं है [1]."),
    (Y, "The performance bank guarantee is 10% and runs 14 months [1]."),
    (Y, "There will be a reverse auction [1]."),
    (Y, "A consortium is not allowed [1]."),
    (Y, "Your offer must be valid for 75 days [1]."),
    (Y, "You need 3 years of experience [1]."),
    (Y, "The bidder's turnover must be ₹90 lakh and the OEM's ₹2 crore [1]."),
    (Y, "The quantity can go up by 25% [1]."),
    (Y, "The defect liability period is one year [1]."),
]
WRONG += [
    (W, "The tender fee will be refunded [1]."),
    (W, "The deadline for downloads is 10 February 2027 [1]."),
    (W, "The pre-bid meeting is on 25 February 2027 [1]."),
    (W, "A bank guarantee is accepted for the EMD [1]."),
    (W, "The tender fee is Rs. 3,20,000 [1]."),
    (W, "The EMD is Rs. 2,360 [1]."),
    (W, "You need one similar work of Rs. 96 lakh [1]."),
    (W, "You need two similar works of Rs. 1.28 crore each [1]."),
    (W, "Your rates include GST [1]."),
    (W, "Conditional tenders are accepted [1]."),
    (W, "Your net worth must be Rs. 1.28 crore [1]."),
    (W, "The similar work must be from the last seven months [1]."),
    (W, "The pre-bid meeting starts at 11:30 PM [1]."),
    (X, "The last date is 19 February 2027 [1]."),
    (X, "The last time is 5 PM on 18 February 2027 [1]."),
    (X, "The EMD is optional [1]."),
    (X, "संयुक्त उद्यम की अनुमति है [1]."),
    (X, "JV kar sakte hain [1]."),
    (X, "काम छह सप्ताह में पूरा करना है [1]."),
    (X, "The bid is valid for six months [1]."),
    (X, "धरोहर राशि 7,50,000 रुपये है [1]."),
    (X, "Tender 18 February 2027 ko khulega [1]."),
    (Y, "The performance bank guarantee runs 12 months [1]."),
    (Y, "The defect liability period is 14 months [1]."),
    (Y, "There is no reverse auction [1]."),
    (Y, "A consortium is allowed [1]."),
    (Y, "The offer must be valid for 45 days [1]."),
    (Y, "The OEM's turnover must be Rs. 90 lakh [1]."),
    (Y, "The bidder's turnover must be Rs. 2 crore [1]."),
    (Y, "Startups are exempt from the turnover condition [1]."),
    (Y, "You need 45 units [1]."),
    (Y, "The performance guarantee is 25% [1]."),
    (Y, "MSE purchase preference is not given [1]."),
    (Y, "Delivery is in 75 days [1]."),
]

# a fifth set: quotations for services, and a supply order
S = """3.1 Intending agencies shall upload their quotations not later than 12:00 noon on 05/04/2027; covers will be unsealed the same afternoon at 4 PM.
3.2 A deposit of Rs. 40,000 towards EMD, by demand draft, is compulsory for all agencies including MSMEs. 3.3 EMD of unsuccessful agencies will be released within 45 days of award without interest.
3.4 The agency should have positive net worth and annual turnover of Rs. 1.10 Crore in each of the last three years. 3.5 Agencies debarred by any PSU are ineligible.
3.6 The contract is for two years, extendable by one year. 3.7 Security deposit of 5% shall be returned after 90 days of expiry of contract. 3.8 Bills shall be raised monthly and settled in 21 days. 3.9 Wages shall not be below the minimum wages. A minimum of 24 guards shall be deployed."""
Z = """Bids complete in all respects must be submitted by 1700 hours of 9th June 2027. Late bids will not be accepted. Quoted rates should be valid for 6 months. The supplier shall deliver 1,200 chairs within 8 weeks. Samples are to be submitted before the opening. Part supply is not allowed. LD: 0.5% per week, maximum 10%. Payment terms: 100% within 45 days of acceptance. Bidders from countries sharing a land border must be registered with the competent authority. Price escalation will not be entertained. No advance payment will be made. Freight is to be borne by the supplier."""
RIGHT += [
    (S, "The last time to upload is noon on 5 April 2027 [1]."),
    (S, "The covers are opened at 4 PM [1]."),
    (S, "If you do not win, the EMD comes back within 45 days of award [1]."),
    (S, "No interest is paid on the EMD [1]."),
    (S, "You need a turnover of ₹1.1 crore in each of the last 3 years [1]."),
    (S, "A debarred agency cannot bid [1]."),
    (S, "The contract runs for 2 years and can be extended by one more year [1]."),
    (S, "The 5% security deposit is returned 90 days after the contract ends [1]."),
    (S, "Bills are settled in 21 days [1]."),
    (S, "You must deploy at least 24 guards [1]."),
    (S, "EMD demand draft se dena hai [1]."),
    (Z, "Submit your bid by 5 PM on 9 June 2027 [1]."),
    (Z, "Late bids are rejected [1]."),
    (Z, "Your rates must hold for six months [1]."),
    (Z, "Supply 1,200 chairs in 8 weeks [1]."),
    (Z, "You cannot supply in parts [1]."),
    (Z, "The late penalty is 0.5% a week, capped at 10% [1]."),
    (Z, "You will be paid 100% within 45 days of acceptance [1]."),
    (Z, "There is no advance payment [1]."),
    (Z, "You have to bear the freight [1]."),
    (Z, "Price escalation is not allowed [1]."),
]
WRONG += [
    (S, "The last time to upload is 4 PM on 5 April 2027 [1]."),
    (S, "MSMEs are exempt from the EMD [1]."),
    (S, "The EMD is ₹4 lakh [1]."),
    (S, "The EMD comes back within 90 days [1]."),
    (S, "The EMD is released with interest [1]."),
    (S, "Your net worth must be Rs. 1.10 crore [1]."),
    (S, "A debarred agency is eligible [1]."),
    (S, "The contract runs for three years [1]."),
    (S, "The contract runs for 2 months [1]."),
    (S, "The security deposit is returned after 45 days [1]."),
    (S, "Bills are settled in 90 days [1]."),
    (S, "You must deploy at least 42 guards [1]."),
    (S, "At most 24 guards may be deployed [1]."),
    (S, "The security deposit is 10% [1]."),
    (S, "The EMD is not compulsory [1]."),
    (S, "MSME ko EMD nahi dena hai [1]."),
    (Z, "Submit your bid by 7 PM on 9 June 2027 [1]."),
    (Z, "Late bids are accepted [1]."),
    (Z, "Your rates must hold for 8 weeks [1]."),
    (Z, "Supply 2,100 chairs [1]."),
    (Z, "Deliver in 6 months [1]."),
    (Z, "Part supply is allowed [1]."),
    (Z, "The late penalty is 0.5% a day [1]."),
    (Z, "The late penalty is capped at 0.5% [1]."),
    (Z, "Payment comes within 45 weeks [1]."),
    (Z, "An advance payment will be made [1]."),
    (Z, "Price escalation is allowed [1]."),
    (Z, "Samples are not required [1]."),
    (Z, "You do not have to bear the freight [1]."),
    (Z, "Bidders from land border countries need not be registered [1]."),
]

# a sixth set: a works notice in one paragraph, and one in Hindi
L = """Clause 9: Contractor must hold an electrical licence of class A. Clause 10: The EMD of Rs. 6,75,000/- may be furnished as bank guarantee valid for 165 days. Clause 11: Technical bids open on 07.04.2027 at 3:30 PM, financial bids on 21.04.2027. Clause 12: Bids can be withdrawn before the due date, 06.04.2027, 2:00 PM. Clause 13: Bidder's average turnover should not be less than 30% of the estimated cost of Rs. 4.5 crore; net worth must not be negative. Clause 14: The defect liability period is five years; the contractor shall complete the work in 18 months. Clause 15: Labour cess at 1% shall be deducted. No price adjustment for contracts up to 18 months. Clause 16: Only one bid per bidder is permitted."""
M = """बिड जमा करने की अंतिम तिथि 14 मई 2027 शाम 5 बजे है। तकनीकी बिड 15 मई 2027 को सुबह 11 बजे खुलेगी। बयाना राशि दो लाख पचास हजार रुपये है। सूक्ष्म एवं लघु उद्यमों को बयाना राशि से छूट है। पिछले तीन वर्षों का औसत टर्नओवर 1.5 करोड़ रुपये होना चाहिए। निष्पादन सुरक्षा 5 प्रतिशत है, जो 15 दिन के भीतर जमा करनी होगी। उप-ठेका देने की अनुमति नहीं है।"""
RIGHT += [
    (L, "The EMD is ₹6.75 lakh and can be given as a bank guarantee [1]."),
    (L, "The bank guarantee for the EMD must be valid for 165 days [1]."),
    (L, "Technical bids open on 7 April 2027 at 3:30 PM [1]."),
    (L, "Financial bids open on 21 April 2027 [1]."),
    (L, "The deadline is 6 April 2027, 2 PM [1]."),
    (L, "You need an average turnover of at least 30% of the estimated cost [1]."),
    (L, "The estimated cost is Rs. 4.5 crore [1]."),
    (L, "The work must be finished in 18 months [1]."),
    (L, "You are liable for defects for 5 years [1]."),
    (L, "Labour cess of 1% is deducted [1]."),
    (L, "You need a class A electrical licence [1]."),
    (L, "Each bidder may submit only one bid [1]."),
    (L, "You can withdraw your bid before the due date [1]."),
    (M, "The last date is 14 May 2027, 5 PM [1]."),
    (M, "The technical bid opens on 15 May 2027 at 11 AM [1]."),
    (M, "The EMD is Rs. 2.5 lakh [1]."),
    (M, "MSEs are exempt from the EMD [1]."),
    (M, "You need an average turnover of Rs. 1.5 crore over three years [1]."),
    (M, "The 5% performance security is due within 15 days [1]."),
    (M, "Sub-contracting is not allowed [1]."),
    (M, "EMD dhai lakh rupaye hai [1]."),
    (M, "बयाना राशि ₹2,50,000 है [1]."),
]
WRONG += [
    (L, "The EMD is Rs. 4.5 crore [1]."),
    (L, "The EMD guarantee must be valid for 18 months [1]."),
    (L, "Financial bids open on 7 April 2027 [1]."),
    (L, "The deadline is 7 April 2027 [1]."),
    (L, "The deadline is 6 April 2027, 3:30 PM [1]."),
    (L, "The turnover must be Rs. 4.5 crore [1]."),
    (L, "The turnover may not exceed 30% of the estimated cost [1]."),
    (L, "The work must be finished in 5 years [1]."),
    (L, "The defect liability period is 18 months [1]."),
    (L, "Labour cess is 30% [1]."),
    (L, "A bank guarantee is not accepted for the EMD [1]."),
    (L, "You cannot withdraw your bid before the due date [1]."),
    (L, "Your net worth may be negative [1]."),
    (L, "You may submit two bids [1]."),
    (L, "Price adjustment is allowed [1]."),
    (M, "The last date is 15 May 2027 [1]."),
    (M, "The technical bid opens on 14 May 2027 [1]."),
    (M, "The last time is 5 AM on 14 May 2027 [1]."),
    (M, "The EMD is Rs. 1.5 crore [1]."),
    (M, "MSEs must pay the EMD [1]."),
    (M, "The turnover needed is Rs. 2.5 lakh [1]."),
    (M, "The performance security is due within 15 months [1]."),
    (M, "Sub-contracting is allowed [1]."),
    (M, "बयाना राशि 25,000 रुपये है [1]."),
    (M, "Performance security 15 pratishat hai [1]."),
    (M, "सभी को बयाना राशि से छूट है [1]."),
    (M, "उप-ठेका दे सकते हैं [1]."),
]
