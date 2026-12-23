"""20 correct and 20 wrong answers, written after the guard was finished and first run once."""
CASES = []


def C(k, q, a, lang="en"):
    CASES.append(dict(id=f"C{sum(c['ok'] for c in CASES) + 1:02d}", ok=True, src=k.split(), q=q, a=a.strip(), lang=lang))


def W(k, q, a, bad, kind, lang="en"):
    assert bad in a, bad
    CASES.append(dict(id=f"W{sum(not c['ok'] for c in CASES) + 1:02d}", ok=False, src=k.split(), q=q, a=a.strip(), bad=bad, kind=kind, lang=lang))


C("hosp hosp_elig", "What is the EMD and how do I give it?", "The EMD is ₹3.75 lakh [1]. You can give it as an FDR or a bank guarantee, which must run 45 days past the end of the bid validity [1].")
C("hosp hosp_elig", "How many people must I put on the job?", "At least 62 workers over three shifts, and no fewer than 40% of them women [1]. That means about 25 women [1].")
C("hosp hosp_elig", "Do MSEs get any relief?", "Partly. Micro and small enterprises do not have to pay the EMD, but they must still meet the turnover condition of ₹1.8 crore [2].")
C("hosp hosp_elig", "Who provides materials and machines?", "- Cleaning material: the hospital [1]\n- Machines and uniforms: you, at your own cost [1]")
C("bridge bridge_adv", "What are the key dates?", "| Event | Date |\n|---|---|\n| Last date to submit | 19 February 2027, 5 PM [1] |\n| Technical bid opening | 22 February 2027, 11 AM [1] |\n\nThe date for the financial bids will be announced later [1].")
C("bridge bridge_adv", "What does the bid document cost?", "It costs ₹25,000 plus 18% GST, so ₹29,500 in all, and it is not refunded [1].")
C("bridge bridge_adv", "What is the delay penalty in rupees?", "It is 0.05% of the contract price for each day, which on ₹84.50 crore is ₹4.225 lakh a day [1]. The total cannot go above 10% of the contract price [1].")
C("bridge bridge_adv", "Is there any advance?", "Yes, a mobilisation advance of 10% of the contract price, paid in two parts of 5% [2]. It is not free: interest is charged at the bank rate plus 2% a year [2].")
C("bridge bridge_adv", "Can I give part of the work to a subcontractor?", "Yes, up to 49% of the contract price [2]. For any subcontract above 5% you first need the Authority's approval [2].")
C("bridge", "How long is the defects liability period?", "The defects liability period is 10 years from the date of completion [1].")
C("school", "What bid security applies to a Rajasthan small industry?", "The normal bid security is ₹1,15,000, which is 2% of the estimated value [1]. For small industries of Rajasthan it is 0.5% of the quantity they offer [1].")
C("school", "When do I get paid?", "90% is paid once the desks are received and inspected, and the remaining 10% after 6 months [1].")
C("school", "Rate mein kya kya shamil hai?", "Quoted rate mein transport aur unloading shamil hai [1]. GST alag se milega [1].", "hinglish")
C("school", "Are samples needed?", "Yes. Bids without samples will not be considered [1]. The sample must be deposited before the technical bid is opened [1].")
C("hindi", "अमानत राशि कितनी है?", "अमानत राशि ₹92,400 है, जो ऑनलाइन जमा करनी होगी [1]।", "hi")
C("hindi", "When is the last date and what does the form cost?", "Submit by 5 PM on 8 March 2027 [1]. The tender fee is ₹1,500 and it is not returned [1].")
C("hindi", "Startup ko kya chhoot hai?", "Startup ko anubhav mein chhoot hai, lekin turnover mein nahi [1].", "hinglish")
C("dg dg_boq", "How long is the warranty?", "24 months (2 years) from commissioning or 30 months from the supply date, whichever comes first [1].")
C("dg dg_boq", "What does the cable cost in total?", "The BOQ has 180 metre of 3.5 core 240 sqmm cable at ₹1,265 per metre [2]. The tender does not give the total.")
C("dg dg_boq", "What if a DG set breaks down?", "You must respond within 6 hours [1]. If the set stays down for more than 24 hours, a penalty of ₹2,000 an hour applies [1].")

W("hosp hosp_elig", "How long is the bank guarantee valid?", "The bank guarantee for the EMD must be valid for 45 days from the date of opening [1].", "from the date of opening", "wrong start")
W("hosp hosp_elig", "Do MSEs get any relief?", "Micro and Small Enterprises are exempted from both the EMD and the turnover criterion [2].", "both the EMD and the turnover", "exception dropped")
W("hosp hosp_elig", "Who supplies cleaning material?", "Cleaning material shall be supplied by the agency at its own cost [1].", "by the agency", "wrong party")
W("hosp hosp_elig", "What is deducted for absence?", "A deduction of Rs. 1,000 per worker per month shall be made for absence without replacement [1].", "per month", "wrong unit")
W("hosp hosp_elig", "How many workers?", "The agency shall deploy not more than 62 workers in three shifts [1].", "not more than 62", "min/max")
W("hosp hosp_elig", "Can I bid in a consortium?", "Yes, consortium bids are permitted [2].", "consortium bids are permitted", "negation")
W("bridge bridge_adv", "What is the bid security?", "The bid security is Rs. 84.50 crore [1].", "84.50 crore", "wrong subject")
W("bridge bridge_adv", "When is the technical bid opened?", "Technical bids will be opened on 19 February 2027 at 5 PM [1].", "19 February 2027", "date swapped")
W("bridge bridge_adv", "How long is construction?", "You have 36 months from the appointed date to build the bridge [1].", "36 months", "wrong number")
W("bridge bridge_adv", "Is the advance interest free?", "The Authority gives an interest-free advance of 10% of the contract price [2].", "interest-free", "negation")
W("bridge bridge_adv", "When is additional performance security needed?", "Additional performance security is payable by every bidder [1].", "every bidder", "condition dropped")
W("bridge", "How long is the defects liability period?", "The defects liability period is 10 years from the appointed date [1].", "from the appointed date", "wrong start")
W("school", "How long are my rates valid?", "Rates shall be valid for 120 days from the date of the supply order [1].", "from the date of the supply order", "wrong start")
W("school", "What is the guarantee?", "The guarantee against manufacturing defects is 6 months [1].", "6 months", "wrong subject")
W("hindi", "कार्य कितने समय में पूरा करना है?", "कार्य 10 माह में वर्षा काल सहित पूर्ण करना होगा [1]।", "सहित", "negation", "hi")
W("hindi", "Testing charges kaun dega?", "Material testing ka shulk thekedar ko dena hoga [1].", "thekedar ko dena", "wrong party", "hinglish")
W("hindi", "What is the delay penalty?", "The deduction for delay is 0.1% per week, up to 6% [1].", "0.1% per week", "wrong unit")
W("dg dg_boq", "How long is the warranty?", "Warranty shall be 24 months from commissioning or 30 months from the date of supply, whichever is later [1].", "whichever is later", "min/max")
W("dg dg_boq", "What experience is needed?", "The bidder must have supplied at least ten DG sets of 250 kVA or above in the last five years [1].", "The bidder must have supplied", "wrong party")
W("dg dg_boq", "How much cable is needed?", "The cable quantity is 240 metre at ₹1,265 per metre [2].", "240 metre", "wrong subject")
