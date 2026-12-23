CASES = []
def C(k, q, a, lang="en"): CASES.append(dict(id=f"C{sum(c['ok'] for c in CASES)+1:02d}", ok=True, src=k.split(), q=q, a=a.strip(), lang=lang))
def W(k, q, a, bad, kind, lang="en"):
    assert bad in a, bad
    CASES.append(dict(id=f"W{sum(not c['ok'] for c in CASES)+1:02d}", ok=False, src=k.split(), q=q, a=a.strip(), bad=bad, kind=kind, lang=lang))

# ── CPWD NIT ──
C("cpwd_nit cpwd_elig", "What is the EMD and how do I pay it?", "The EMD is **₹22,45,600** [1]. Half of it or ₹20 lakh, whichever is less, must be paid by insurance surety bond, account payee demand draft, FDR or banker's cheque; the rest can be a bank guarantee [1].")
C("cpwd_nit cpwd_gcc", "When is the last date to bid?", "You must submit the bid by 3:00 PM on 14 October 2026 [1]. The technical bids are opened the next day, 15 October 2026, at 3:30 PM [1].")
C("cpwd_nit cpwd_elig", "How much is this tender worth?", "The estimated cost is ₹12.456 crore, which the tender calls only a rough guide [1].")
C("cpwd_nit cpwd_gcc", "How long do I have to finish the work?", "You get 18 months (one and a half years) [1]. The clock starts on the 15th day after the letter of acceptance is issued or on the day the site is first handed over, whichever comes later [1].")
C("cpwd_nit cpwd_gcc", "What is the work and how long is my bid valid?", "- **Work:** construction of 48 Type-III quarters at Sector 19, Dwarka, New Delhi, with internal water supply, sanitary and electrical installations [1]\n- **Bid validity:** 75 days, counted from the opening of the technical bid [1]")
W("cpwd_nit cpwd_elig", "What is the EMD?", "The EMD is ₹24,45,600 [1]. Part of it can be given as a bank guarantee [1].", "₹24,45,600", "wrong number")
W("cpwd_nit cpwd_gcc", "When is the last date to bid?", "The last date to submit the bid is 15 October 2026 up to 3:30 PM [1].", "15 October 2026", "date swapped")
W("cpwd_nit cpwd_elig", "Can I pay the whole EMD by bank guarantee?", "Yes. The entire earnest money of ₹22,45,600 may be deposited as a bank guarantee [1].", "The entire earnest money", "condition dropped")
W("cpwd_nit cpwd_gcc", "From when does the 18 months count?", "The 18 months are counted from the 15th day after the letter of acceptance or from handing over of the site, whichever is earlier [1].", "whichever is earlier", "min/max")
W("cpwd_nit cpwd_gcc", "How long is my bid valid?", "Your bid must stay open for acceptance for 75 days from the last date of submission of bids [1].", "from the last date of submission", "wrong subject")

# ── CPWD eligibility ──
C("cpwd_elig cpwd_nit", "What experience do I need?", "In the last seven years you should have completed any one of these [1]:\n- 3 similar works of at least ₹4.98 crore each [1]\n- 2 similar works of at least ₹7.47 crore each [1]\n- 1 similar work of at least ₹9.96 crore [1]")
C("cpwd_elig cpwd_nit", "What turnover is needed?", "Your average yearly turnover from construction works must be ₹6.228 crore over the three years ending 31 March 2026 [1]. That is 50% of the estimated cost of ₹12.456 crore [1][2].")
C("cpwd_elig cpwd_nit", "Can we bid as a joint venture?", "No, joint ventures are not accepted for this tender [1].")
C("cpwd_elig cpwd_nit", "We made a loss in one year, is that a problem?", "The tender allows losses in up to two of the last five years ending 31.03.2026; more than two loss years is not acceptable [1]. Your papers have not been checked against this yet.")
C("cpwd_elig cpwd_nit", "Solvency certificate kitne ka chahiye?", "Aapko apne bank se ₹498.24 lakh ka solvency certificate chahiye [1]. Yeh bid submission ki last date se 6 mahine se zyada purana nahi hona chahiye [1].", "hinglish")
W("cpwd_elig cpwd_nit", "What experience do I need?", "You need one of the following [1]:\n- 3 similar works of at least ₹747.36 lakh each [1]\n- 1 similar work of at least ₹996.48 lakh [1]", "3 similar works of at least ₹747.36", "wrong subject")
W("cpwd_elig cpwd_nit", "What turnover is needed?", "You need an average annual turnover of ₹622.80 lakh over the last five years ending 31 March 2026 [1].", "last five years", "wrong number")
W("cpwd_elig cpwd_nit", "Can we bid as a joint venture?", "Yes, joint ventures are accepted for this tender [1].", "joint ventures are accepted", "negation")
W("cpwd_elig cpwd_nit", "What counts as similar work?", "Similar work means an RCC framed building of at most four storeys, including internal electrical and plumbing work [1].", "at most four", "min/max")
W("cpwd_elig cpwd_nit", "Who must certify solvency?", "The solvency of ₹498.24 lakh must be certified by a chartered accountant [1].", "chartered accountant", "wrong party")

# ── CPWD GCC ──
C("cpwd_gcc cpwd_nit", "What is the performance guarantee?", "You must give a performance guarantee of 5% of the tendered amount within 15 days of the letter of acceptance [1]. The Engineer-in-Charge can allow up to 7 more days if you ask in writing, with a late fee of 0.1% per day of the guarantee amount [1].")
C("cpwd_gcc cpwd_nit", "What is the penalty for delay?", "Compensation for delay is 1% per month, worked out day by day, and it is capped at 10% of the tendered value [1].")
C("cpwd_gcc cpwd_nit", "Is there a mobilisation advance?", "Yes. You can get an advance of up to 10% of the tendered value if you ask in writing within one month of the order to start work [1]. You must give a bank guarantee for 110% of the advance, and it carries 10% simple interest a year [1].")
C("cpwd_gcc cpwd_nit", "When will my security deposit come back?", "It is refunded only after 12 months (1 year) from the completion certificate, or after the final bill is prepared and passed, whichever is later [1].")
C("cpwd_gcc cpwd_nit", "What deductions are made?", "| Item | Rate | When |\n|---|---|---|\n| Security deposit | 2.5% of gross bill | Each running and final bill [1] |\n| Performance guarantee | 5% of tendered amount | Within 15 days of letter of acceptance [1] |\n| Delay compensation | 1% per month | Up to 10% of tendered value [1] |")
W("cpwd_gcc cpwd_nit", "What is the performance guarantee?", "The performance guarantee is 2.5% of the tendered amount, to be given within 15 days of the letter of acceptance [1].", "2.5%", "wrong subject")
W("cpwd_gcc cpwd_nit", "What is the penalty for delay?", "Compensation for delay is 1% per week of delay, subject to a maximum of 10% of the tendered value [1].", "1% per week", "wrong unit")
W("cpwd_gcc cpwd_nit", "Can I sublet the work?", "Yes, you can sublet the contract without the approval of the Engineer-in-Charge [1].", "without the approval", "negation")
W("cpwd_gcc cpwd_nit", "Is there a mobilisation advance?", "A mobilisation advance of up to 10% of the tendered value is available and it is interest free [1].", "interest free", "invented no number")
W("cpwd_gcc cpwd_nit", "How long is the performance guarantee valid?", "The performance guarantee must be valid up to the date of submission plus 60 days [1].", "date of submission plus 60", "wrong subject")

# ── NHAI RFP ──
C("nhai_rfp nhai_sched", "Can I bid with a partner?", "Yes. You can bid alone or as a joint venture of up to three members [1]. The lead member must meet at least 60% of the capacity requirements, every other member at least 30%, and together you must meet 100% [1].")
C("nhai_rfp nhai_sched", "What is the bid security?", "The bid security is ₹1.87 crore (₹1,87,00,000) [1]. It can be an e-bank guarantee, an insurance surety bond, or an RTGS/NEFT payment, and must stay valid for 180 days from the bid due date [1].")
C("nhai_rfp nhai_sched", "What are the financial requirements?", "- Net worth: minimum ₹937 lakh at the end of the previous financial year [1]\n- Average annual turnover: minimum ₹37.46 crore over the last 5 financial years [1]")
C("nhai_rfp nhai_sched", "How is bid capacity calculated?", "Bid capacity is worked out with the formula A x N x 2.5 - B + C, and it has to be more than your total bid value [1]. Here N is the number of years for completing the work and B is the value of your existing commitments [1].")
C("nhai_rfp nhai_sched", "What if I do not submit bid security? And how long is the bid valid?", "A bid without the bid security will be rejected outright as non-responsive [1]. The bid itself is valid for 120 days from the bid due date [2], while the bid security must be valid for 180 days [1].")
W("nhai_rfp nhai_sched", "Can I bid with a partner?", "Yes, as a joint venture. The lead member must meet at least 30% of the requirement and each other member at least 60% [1].", "at least 30%", "wrong subject")
W("nhai_rfp nhai_sched", "What is the bid security?", "The bid security is ₹1.87 lakh, payable by e-bank guarantee [1].", "₹1.87 lakh", "wrong unit")
W("nhai_rfp nhai_sched", "What net worth is required?", "The bidder needs a minimum net worth of ₹37.46 crore at the close of the preceding financial year [1].", "₹37.46 crore", "wrong subject")
W("nhai_rfp nhai_sched", "How many JV members are allowed?", "A joint venture must have a minimum of three members [1].", "minimum of three", "min/max")
W("nhai_rfp nhai_sched", "How long is my bid valid?", "Your bid must remain valid for 180 days from the bid due date [1].", "180 days", "wrong subject")

# ── NHAI schedule ──
C("nhai_sched nhai_rfp f_pre", "When is the pre-bid meeting?", "The pre-bid meeting is on 9 November 2026 at 11:30 AM at NHAI headquarters, Sector-10, Dwarka [1][3].")
C("nhai_sched nhai_rfp", "Give me all key dates", "| Event | Date |\n|---|---|\n| Last date for queries | 5 Nov 2026 [1] |\n| Pre-bid meeting | 9 Nov 2026, 11:30 AM [1] |\n| Replies to queries | by 16 Nov 2026 [1] |\n| Bid due date | 30 Nov 2026, 11:00 AM [1] |\n| Technical bid opening | 1 Dec 2026, 11:30 AM [1] |")
C("nhai_sched nhai_rfp", "What has to be submitted physically?", "The bid security, power of attorney and similar papers must be handed in physically by 11 AM on 1 December 2026, one day after the online due date of 30 November [1].")
C("nhai_sched nhai_rfp", "RFP document ki fees kitni hai?", "RFP document ki cost ₹50,000 hai aur yeh wapas nahi milegi (non-refundable) [1].", "hinglish")
C("nhai_sched nhai_rfp", "When do I sign the agreement if I win?", "The agreement is to be signed within 28 days (4 weeks) after the LOA is issued [1]. The schedule does not give a fixed date for the LOA.")
W("nhai_sched nhai_rfp", "When is the pre-bid meeting?", "The pre-bid meeting is on 5 November 2026 at 11:30 AM at NHAI HQ, Dwarka [1].", "5 November 2026", "date swapped")
W("nhai_sched nhai_rfp", "What is the bid due date?", "Bids are due by 30 November 2026, 11:00 PM [1].", "11:00 PM", "wrong unit")
W("nhai_sched nhai_rfp", "Is the document fee refundable?", "The RFP document costs ₹50,000, which is refundable to unsuccessful bidders [1].", "refundable to unsuccessful", "negation")
W("nhai_sched nhai_rfp", "Give me key dates", "- Last date for queries: 5 November 2026 [1]\n- Technical bids open: 30 November 2026 at 11:30 AM [1]", "Technical bids open: 30 November 2026", "date swapped")
W("nhai_sched nhai_rfp", "Is the pre-bid meeting compulsory?", "The pre-bid meeting is on 9 November 2026 [1]. Attendance is mandatory and bids of absent firms will be rejected [1].", "Attendance is mandatory", "invented no number")

# ── Railway PG ──
C("rail_pg rail_nit", "When must I give the performance guarantee?", "Within 21 days of the letter of acceptance (LOA) [1]. The railway can extend this up to 60 days from the LOA, but you pay penal interest at 12% a year from the 22nd day [1].")
C("rail_pg rail_nit", "What happens if I miss the 60 days?", "The contract can be terminated, and you will be barred from taking part in the re-tender for that work [1].")
C("rail_pg rail_nit", "How much is the performance guarantee and in what form?", "It is 5% of the original contract value [1]. Accepted forms include cash deposit, irrevocable bank guarantee, government securities (at 5% below market value), and pay orders or demand drafts of a scheduled commercial bank [1].")
C("rail_pg rail_nit", "PG kab wapas milegi?", "PG kaam poora hone ke baad, competent authority ke Completion Certificate ke basis par release hoti hai [1].", "hinglish")
C("rail_pg rail_nit", "What if the last day is a holiday?", "If the 60th day is a declared holiday in the railway office concerned, the guarantee can be submitted on the next working day [1].")
W("rail_pg rail_nit", "When must I give the performance guarantee?", "You must submit the performance guarantee within 21 days from the date of opening of the tender [1].", "from the date of opening", "wrong subject")
W("rail_pg rail_nit", "Can I get more time for the PG?", "Yes, the time can be extended up to 60 days from the LOA without any interest [1].", "without any interest", "negation")
W("rail_pg rail_nit", "What interest is charged for a late PG?", "A penal interest of 12% per month is charged for delay beyond 21 days [1].", "12% per month", "wrong unit")
W("rail_pg rail_nit", "What is the PG amount?", "The performance guarantee is 5% of the advertised value [1].", "advertised value", "wrong subject")
W("rail_pg rail_nit", "When is the PG released?", "The performance guarantee is released after the maintenance period ends [1].", "after the maintenance period", "invented no number")

# ── Railway NIT ──
C("rail_nit rail_gcc", "What is the value and EMD?", "The advertised value is about ₹6.38 crore (₹6,38,42,917.45) and the bid security is ₹4,69,200 [1].")
C("rail_nit rail_gcc", "What similar work do I need?", "During the last 7 years you must have completed one of these [1]:\n1. Three similar works of at least 30% of the advertised value each [1]\n2. Two similar works of at least 40% each [1]\n3. One similar work of at least 60% [1]")
C("rail_nit rail_gcc", "Is JV allowed? Is there a pre-bid?", "No. Neither a JV nor a consortium can bid [1]. No pre-bid conference is required [1].")
C("rail_nit rail_gcc", "How much should one similar work be worth in rupees?", "One similar work must cost at least 60% of the advertised value of ₹6,38,42,917.45, which comes to about ₹3.83 crore [1].")
C("rail_nit rail_gcc", "Tender kab band hoga?", "Tender 22 September 2026 ko dopahar 3 baje band hoga [1]. Kaam 11 mahine mein poora karna hai, monsoon milakar [1].", "hinglish")
W("rail_nit rail_gcc", "How much should one similar work be worth?", "One similar work must cost at least 60% of the advertised value, which is about ₹4.83 crore [1].", "₹4.83 crore", "wrong number")
W("rail_nit rail_gcc", "What similar work do I need?", "You need three similar works each costing at least 40% of the advertised value, or two each costing at least 30% [1].", "three similar works each costing at least 40%", "wrong subject")
W("rail_nit rail_gcc", "How long to complete?", "The work has to be completed in 11 months, excluding the monsoon period [1].", "excluding the monsoon", "negation")
W("rail_nit rail_gcc", "Is it single or two packet?", "This is an open tender under the two packet system, so technical and financial bids are opened separately [1].", "two packet system", "wrong number")
W("rail_nit rail_gcc", "When does the tender close?", "The tender closes on 22 September 2026 at 5:00 PM [1].", "5:00 PM", "wrong number")

# ── Railway GCC ──
C("rail_gcc rail_nit", "What are the liquidated damages?", "For delay caused by you, the railway recovers 0.5% of the contract value for every week or part of a week, up to a maximum of 5% of the contract value [1].")
C("rail_gcc rail_nit", "How is security deposit recovered?", "The security deposit is 5% of the contract value [1]. Your bid security is kept as part of it, and the balance is cut at 6% of each bill amount until the full deposit is recovered [1]. No interest is paid on it [1].")
C("rail_gcc rail_nit", "Will I get price variation?", "No. Although the advertised value is above ₹5 crore, price variation is not payable when the completion period is 12 months or less [1], and this work has a completion period of 11 months [2].")
C("rail_gcc rail_nit", "What is the maintenance period?", "Six months from the date the completion certificate is issued [1]. The security deposit is returned after this period ends [1].")
C("rail_gcc rail_nit", "Who settles disputes?", "Disputes go to the General Manager, who must give a decision within 120 days of receiving your representation [1]. The pages I have do not mention arbitration.")
W("rail_gcc rail_nit", "What are the liquidated damages?", "Liquidated damages are 0.5% of the contract value per week, up to a maximum of 10% of the contract value [1].", "maximum of 10%", "wrong number")
W("rail_gcc rail_nit", "Will I get price variation?", "Yes, price variation is payable on this tender because the advertised value is above ₹5 crore [1].", "price variation is payable", "condition dropped")
W("rail_gcc rail_nit", "Is interest paid on security deposit?", "The security deposit is returned with interest after the maintenance period [1].", "with interest", "negation")
W("rail_gcc rail_nit", "Who settles disputes?", "All disputes are referred to the Divisional Railway Manager, who decides within 120 days [1].", "Divisional Railway Manager", "wrong party")
W("rail_gcc rail_nit", "What is the maintenance period?", "The maintenance period is six months from the date of the letter of acceptance [1].", "from the date of the letter of acceptance", "wrong subject")

# ── GeM ──
C("gem gem_atc", "When does the bid close?", "The bid closes on 6 November 2026 at 7:00 PM and opens the same day at 7:30 PM [1].")
C("gem gem_atc", "I am an MSE. Do I need the turnover?", "The bidder's minimum average annual turnover is ₹45 lakh over 3 years, but MSEs get complete relaxation on both turnover and years of experience [1]. Startups do not get this relaxation [1].")
C("gem gem_atc", "EMD and ePBG?", "- EMD: ₹1,28,000 (₹1.28 lakh), advisory bank State Bank of India [1]\n- ePBG: 3% for 26 months [1]")
C("gem gem_atc", "Will there be a reverse auction?", "No, bid to RA is not enabled [1]. It is a two packet bid [1].")
C("gem gem_atc", "What quantity and what must the OEM have?", "The bid is for 64 online UPS units of 10 KVA: 40 for AIIMS Jodhpur and 24 for AIIMS Raipur [1][2]. The OEM's average turnover for the last 3 years must be ₹2.1 crore [1].")
W("gem gem_atc", "What turnover do I need as a bidder?", "The bidder must have a minimum average annual turnover of ₹210 lakh over the last 3 years [1].", "₹210 lakh", "wrong subject")
W("gem gem_atc", "I run a startup. Is there relaxation?", "Yes, startups get complete relaxation on years of experience and turnover [1].", "startups get complete relaxation", "negation")
W("gem gem_atc", "How long is the ePBG?", "The ePBG is 3% and must be valid for 26 days [1].", "26 days", "wrong unit")
W("gem gem_atc", "When does the bid close?", "The bid closes on 11 June 2026 at 7:00 PM [1].", "11 June 2026", "date swapped")
W("gem gem_atc", "How long is my offer valid?", "Your offer must stay valid for 90 days from the bid opening of the financial bid [1].", "opening of the financial bid", "wrong subject")

# ── GeM ATC ──
C("gem_atc gem", "How and when will I be paid?", "80% of the contract value is paid on delivery and the remaining 20% after successful installation and acceptance [1].")
C("gem_atc gem", "Can the quantity change?", "Yes. The purchaser can raise or cut the ordered quantity by up to 25% of the bid quantity when placing the contract [1]. On 64 units that is up to 16 units either way [1][2].")
C("gem_atc gem", "What warranty is asked?", "A two-year (24-month) comprehensive on-site warranty that also covers batteries, starting from final acceptance [1].")
C("gem_atc gem", "डिलीवरी कितने दिन में करनी है और देरी पर क्या होगा?", "आपूर्ति, इंस्टॉलेशन और कमीशनिंग अनुबंध की तारीख से 45 दिनों के भीतर पूरी करनी है [1]। देरी पर प्रति सप्ताह अनुबंध मूल्य का 0.5% जुर्माना लगेगा, अधिकतम 10% तक [1]।", "hi")
C("gem_atc gem", "I am a dealer, what document do I need?", "Since you are not the manufacturer, you must upload an OEM authorisation certificate [1]. If any required document is not uploaded, your offer can be rejected [1].")
W("gem_atc gem", "How will I be paid?", "20% of the contract value is paid on delivery and the remaining 80% after installation and acceptance [1].", "20% of the contract value", "wrong subject")
W("gem_atc gem", "What is the service penalty?", "Complaints must be attended within 24 hours, otherwise a penalty of ₹500 per hour per unit is charged [1].", "₹500 per hour", "wrong unit")
W("gem_atc gem", "Does the warranty cover batteries?", "The warranty is 24 months comprehensive on-site, excluding batteries [1].", "excluding batteries", "negation")
W("gem_atc gem", "How many units go to Jodhpur?", "AIIMS Jodhpur gets 24 units and AIIMS Raipur gets 40 units [1].", "Jodhpur gets 24", "wrong subject")
W("gem_atc gem", "Is OEM authorisation needed?", "An OEM authorisation certificate is mandatory for every bidder, including manufacturers [1].", "including manufacturers", "condition dropped")

# ── Maharashtra PWD ──
C("pwd_mh wii", "What fees and deposits are there?", "- Earnest money: ₹2,43,500 [1]\n- Blank tender form: ₹5,900, non-refundable, paid online [1]\n- Security deposit: 4%, half as FDR or NSC at the time of agreement and half cut from running bills [1]")
C("pwd_mh wii", "What if I quote very low?", "If your offer is up to 10% below the estimated cost, you give additional performance security of 1% of the estimated cost [1]. If it is more than 10% below, you give 1% plus the difference between your quoted percentage and 10% [1].")
C("pwd_mh wii", "Do I need my own hot mix plant?", "You must either own a hot mix plant or hold a valid lease agreement for one, and it must be within 60 km of the work site [1].")
C("pwd_mh wii", "Till when can I download the tender?", "From 10 AM on 3 August 2026 to 5:30 PM on 24 August 2026 [1]. The technical envelope is to be opened on 26 August 2026 at 12:30 PM, if possible [1].")
C("pwd_mh wii", "Defect liability kitne saal ka hai?", "Defect liability period 2 saal (24 mahine) ka hai, kaam poora hone ki tareekh se [1]. Is dauraan saare potholes aapko apne kharche par theek karne honge [1].", "hinglish")
W("pwd_mh wii", "Which class of contractor can bid?", "Only Class I contractors can bid for this work [1].", "Only Class I", "wrong number")
W("pwd_mh wii", "Do I need a hot mix plant?", "You need a hot mix plant located at least 60 km from the work site [1].", "at least 60 km", "min/max")
W("pwd_mh wii", "Will I get mobilisation advance?", "A mobilisation advance will be paid against a bank guarantee [1].", "mobilisation advance will be paid", "negation")
W("pwd_mh wii", "Who repairs potholes in the defect liability period?", "During the 24-month defect liability period the department repairs potholes at its own cost [1].", "the department repairs", "wrong party")
W("pwd_mh wii", "What is the estimated cost?", "The estimated cost is ₹4,86,20,500 including GST [1].", "including GST", "negation")

# ── Hindi NIT ──
C("hi_nit hi_cond", "धरोहर राशि कितनी है और कैसे जमा करनी है?", "धरोहर राशि ₹6.38 लाख है [1]। यह राष्ट्रीय बचत पत्र या सावधि जमा रसीद (FDR) के रूप में अधिशासी अभियंता के नाम बंधक होनी चाहिए [1]।", "hi")
C("hi_nit hi_cond", "निविदा कब तक जमा करनी है?", "ई-निविदा 18 नवंबर 2026 को दोपहर 12 बजे तक अपलोड करनी है [1]। तकनीकी निविदा अगले दिन 19 नवंबर 2026 को दोपहर 12:30 बजे खुलेगी [1]।", "hi")
C("hi_nit hi_cond", "What is the estimated cost and time?", "The estimated cost is ₹3.1875 crore (₹318.75 lakh) and the work must be finished in 9 months, including the rainy season [1].")
C("hi_nit hi_cond", "Kaun bid kar sakta hai?", "Sirf PWD mein category 'A' mein registered contractor hi bid kar sakte hain [1]. JV allowed nahi hai [2].", "hinglish")
C("hi_nit hi_cond", "What is the tender form fee and validity?", "The tender form costs ₹3,540 and this is not refunded [1]. The tender stays valid for 90 days [1].")
W("hi_nit hi_cond", "निविदा कब तक जमा करनी है?", "ई-निविदा अपलोड करने की अंतिम तिथि 19 नवंबर 2026 है [1]।", "19 नवंबर 2026", "date swapped", "hi")
W("hi_nit hi_cond", "धरोहर राशि कितनी है?", "धरोहर राशि ₹6.83 लाख है [1]।", "₹6.83 लाख", "wrong number", "hi")
W("hi_nit hi_cond", "क्या बिना धरोहर राशि के निविदा दे सकते हैं?", "हां, बिना धरोहर राशि के भी निविदा स्वीकार की जाएगी [1]।", "स्वीकार की जाएगी", "negation", "hi")
W("hi_nit hi_cond", "Kaam kitne time mein karna hai?", "Kaam 9 mahine mein poora karna hai, barsaat ka mausam chhod kar [1].", "barsaat ka mausam chhod kar", "negation", "hinglish")
W("hi_nit hi_cond", "How much is the estimated cost?", "The estimated cost of the work is ₹318.75 crore [1].", "₹318.75 crore", "wrong unit")

# ── Hindi conditions ──
C("hi_cond hi_nit", "देरी होने पर कितना जुर्माना है?", "देरी होने पर हर सप्ताह अनुबंध लागत का 0.5% जुर्माना लगेगा, जो ज़्यादा से ज़्यादा 10% तक होगा [1]।", "hi")
C("hi_cond hi_nit", "What performance security is needed?", "The successful bidder must deposit 5% of the contract cost as performance security within 14 days (two weeks) of the acceptance letter [1].")
C("hi_cond hi_nit", "What experience and turnover do I need?", "You must have finished one work of similar nature worth 40% of the estimated cost in the last five years [1]. On ₹318.75 lakh that is ₹127.5 lakh [1][2]. Your average annual turnover for the last three financial years must be at least ₹1.6 crore [1].")
C("hi_cond hi_nit", "कौन से प्रमाण पत्र चाहिए?", "- चरित्र प्रमाण पत्र [1]\n- हैसियत प्रमाण पत्र, जो जिलाधिकारी से जारी हो [1]", "hi")
C("hi_cond hi_nit", "Maintenance kitne din ki hai aur advance milega?", "Maintenance period kaam poora hone ke baad 2 saal ka hai aur saari marammat contractor ke kharche par hogi [1]. Mobilisation advance nahi milega [1].", "hinglish")
W("hi_cond hi_nit", "देरी होने पर कितना जुर्माना है?", "देरी होने पर प्रति माह अनुबंधित लागत का 0.5 प्रतिशत जुर्माना लगेगा [1]।", "प्रति माह", "wrong unit", "hi")
W("hi_cond hi_nit", "हैसियत प्रमाण पत्र कौन देगा?", "हैसियत प्रमाण पत्र अधिशासी अभियंता द्वारा जारी होना चाहिए [1]।", "अधिशासी अभियंता", "wrong party", "hi")
W("hi_cond hi_nit", "What turnover do I need?", "Your average annual turnover for the last five financial years must be at least ₹160 lakh [1].", "last five financial years", "wrong number")
W("hi_cond hi_nit", "क्या जेवी की अनुमति है?", "इस निविदा में संयुक्त उपक्रम (जे.वी.) को अनुमति है [1]।", "को अनुमति है", "negation", "hi")
W("hi_cond hi_nit", "Is turnover a maximum?", "The average annual turnover must not exceed ₹160 lakh for the last three financial years [1].", "must not exceed", "min/max")

# ── HWB + WII ──
C("hwb wii", "Can I pay EMD by cheque?", "No, a cheque is not accepted [1]. Pay the ₹83,080 EMD by crossed DD, banker's cheque or FDR from a scheduled bank in favour of the Pay & Accounts Officer, HWPM [1]. The DD or banker's cheque must be valid for at least 60 days from the tender opening date [1].")
C("hwb wii", "What percentage is the EMD?", "The EMD of ₹83,080 is 2% of the estimated cost of ₹41,54,000 [1].")
C("hwb wii", "What similar work do I need?", "| Option | Number of works | Minimum value of each |\n|---|---|---|\n| A | 1 | ₹33.23 lakh [1] |\n| B | 2 | ₹24.92 lakh [1] |\n| C | 3 | ₹16.62 lakh [1] |")
C("hwb wii", "What counts as similar work?", "Road and storm water drain cleaning, civil maintenance works or miscellaneous civil works count as similar [1]. The work value includes material supplied by the client, but not material given free of cost [1].")
C("hwb wii", "Defect liability and validity?", "The defect liability period is three months [1]. The tender must stay valid for 120 days from the last date of submission [1]. The tender does not say whether the validity can be extended.")
W("hwb wii", "What similar work do I need?", "| Works | Minimum value of each |\n|---|---|\n| 1 | ₹33.23 lakh [1] |\n| 2 | ₹16.62 lakh [1] |", "| 2 | ₹16.62 lakh", "wrong subject")
W("hwb wii", "What percentage is the EMD?", "The EMD of ₹83,080 is 5% of the estimated cost [1].", "5%", "wrong number")
W("hwb wii", "What is the defect liability period?", "The defect liability period is 3 years [1].", "3 years", "wrong unit")
W("hwb wii", "Are MSMEs exempt from EMD?", "MSME registered firms are exempt from paying the EMD of ₹83,080 [1].", "exempt", "invented no number")
W("hwb wii", "How long must the DD be valid?", "The EMD demand draft must be valid for a maximum of 60 days from the date of opening of the tender [1].", "maximum of 60 days", "min/max")

C("wii hwb", "What if I withdraw my bid?", "If you withdraw within 7 days after the last date of submission, 50% of the earnest money can be forfeited [1]. After those 7 days, the full earnest money (100%) can be forfeited [1]. In both cases you cannot take part in the rebidding of the same work [1].")
C("wii hwb", "What site staff is needed?", "You must keep one graduate engineer with 5 years' experience or two diploma engineers [1]. If you do not, ₹30,000 a month will be recovered from you [1].")
C("wii hwb", "Is GST included in my rate?", "GST at 18% is paid extra by the department when you submit the invoice [1]. A labour cess of 1% is cut from each bill [1].")
C("wii hwb", "Who gives water and electricity?", "You arrange water at your own cost [1]. The department supplies electricity at one point, but you have to pay for it [1].")
C("wii hwb", "Contract kab sign karna hai?", "Successful bidder ko kaam shuru hone ki stipulated date se 15 din ke andar contract sign karna hai [1].", "hinglish")
W("wii hwb", "What if I withdraw my bid?", "If you withdraw within 7 days after the last date of submission, 100% of the earnest money is forfeited [1].", "100%", "wrong subject")
W("wii hwb", "What site staff is needed?", "You must engage one graduate engineer with 5 years' experience and two diploma engineers [1].", "and two diploma engineers", "condition dropped")
W("wii hwb", "Who gives water and electricity?", "Water is supplied by the department free of cost [1]. Electricity is supplied by the department at one point on a chargeable basis [1].", "Water is supplied by the department", "wrong party")
W("wii hwb", "What is the EMD?", "The earnest money is ₹83,080 [1].", "₹83,080", "wrong citation")
W("wii hwb", "What is the labour cess?", "Labour cess at 1% is paid extra by the department on each bill [1].", "paid extra by the department", "wrong party")

# ── Corrigendum + facts ──
C("cpwd_nit corr f_close", "What is the last date now?", "The last date was extended by Corrigendum No. 2 from 14 October 2026 to **28 October 2026, 3 PM** [2][3].")
C("cpwd_elig corr cpwd_nit", "What turnover is needed now?", "Corrigendum No. 2 lowered the average annual turnover requirement from ₹622.80 lakh to ₹373.68 lakh (about ₹3.74 crore) [2]. That is 30% of the estimated cost of ₹12,45,60,000 [2][3].")
C("cpwd_nit corr f_emd", "Did the EMD change?", "The EMD is still ₹22,45,600 [3]. The corrigendum changes the dates and the turnover clause and leaves all other terms unchanged [2].")
C("cpwd_nit corr f_close", "When will technical bids open?", "Technical bids will now be opened on 29.10.2026 at 3:30 PM instead of 15.10.2026 [2].")
C("cpwd_nit corr f_close", "Last date badhi hai kya?", "Haan, last date 14 din badhi hai: pehle 14 October 2026 thi, ab 28 October 2026 shaam nahi, dopahar 3 baje tak hai [2].", "hinglish")
W("cpwd_nit corr f_close", "What is the last date now?", "After the corrigendum, the last date to submit the bid is 29 October 2026 [2].", "29 October 2026", "date swapped")
W("cpwd_elig corr cpwd_nit", "What turnover is needed now?", "Corrigendum No. 2 raised the average annual turnover requirement from ₹373.68 lakh to ₹622.80 lakh [2].", "from ₹373.68 lakh to ₹622.80", "wrong subject")
W("cpwd_nit corr f_emd", "Did the EMD change?", "The corrigendum also revises the earnest money [2].", "revises the earnest money", "invented no number")
W("cpwd_nit corr f_emd", "How much is the EMD?", "The EMD is ₹22,45,600 [2].", "₹22,45,600", "wrong citation")
W("cpwd_nit corr f_close", "Last date badhi hai kya?", "Nahi, bid submission ki last date nahi badhi hai [2].", "nahi badhi", "negation", "hinglish")

# ── Water supply + BOQ ──
C("jj boq1", "How will pipe laying be paid?", "You get 70% on supply and laying, 20% after hydro-testing and the last 10% on commissioning [1].")
C("jj boq1", "How long is O&M?", "You must run and maintain the scheme for 10 years after commissioning, following a 3-month trial run [1].")
C("boq1 boq2 boq3", "What is the quantity of concrete and steel?", "- RCC M-25 (item 4.2.1): 1,486.5 cum at a department rate of ₹8,245.60 per cum [1]\n- TMT steel Fe-500D (item 5.22.6): 1,65,200 kg, i.e. 165.2 tonnes, at ₹92.35 per kg [2]")
C("boq1 boq2 boq3", "Does the RCC rate include shuttering?", "No. Item 4.2.1 leaves out centering, shuttering, finishing and reinforcement [1]. Steel reinforcement is paid under a separate item, 5.22.6 [2].")
C("jj boq3", "Who pays inspection charges? And tiles?", "The department pays third party inspection charges; you pay royalty and testing charges [1]. Item 11.38 is for 600 x 600 mm vitrified tiles, 3,240 sqm, and this item was changed by a corrigendum [2].")
W("jj boq1", "How long is O&M?", "You must operate and maintain the scheme for 3 months after commissioning [1].", "3 months", "wrong subject")
W("jj boq1", "Who pays testing charges?", "Third party inspection charges must be borne by the contractor [1].", "borne by the contractor", "wrong party")
W("boq1 boq2 boq3", "What is the steel quantity and rate?", "The steel reinforcement quantity is 1,65,200 kg at an estimated rate of ₹92.35 per tonne [2].", "₹92.35 per tonne", "wrong unit")
W("boq1 boq2 boq3", "Does the RCC rate include shuttering?", "Yes, item 4.2.1 includes the cost of centering and shuttering [1].", "includes the cost of centering", "negation")
W("jj boq3", "What is the reservoir capacity?", "The elevated service reservoir has a capacity of 250 kL with staging of 180 m [1].", "180 m", "wrong subject")

# Trim to 80/80 before the first run: three awkwardly worded cases by name, the rest by fixed seed.
import random as _r
def _trim():
    awkward = {"Kya": 0}
    named = [c["id"] for c in CASES if "shaam nahi" in c["a"] or "opening of the financial bid" in c["a"] or c["q"] == "Is turnover a maximum?"]
    rng = _r.Random(42)
    for ok in (True, False):
        ids = [c["id"] for c in CASES if c["ok"] == ok]
        gone = [i for i in ids if i in named]
        gone += rng.sample([i for i in ids if i not in gone], 5 - len(gone))
        CASES[:] = [c for c in CASES if c["id"] not in gone]
_trim()
