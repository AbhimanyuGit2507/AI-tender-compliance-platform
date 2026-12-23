"""What the bid file says about the firm and the tender must be certain; anything else is a marked blank or a warning."""
import json
from datetime import date, datetime

import pytest

from app.services.bidpack import lists, pack, rules
from app.services.bidpack.annexures import DocPages
from app.services.bidpack.blocks import blocks_text, para, table
from app.services.bidpack.fields import build_profile
from app.services.bidpack.fill import Filler
from app.services.bidpack.price_leak import find_leaks
from tests.test_bidpack_shield import emd, fact, inputs, run, upload

B, O, U = "bid_validity", "opening", "unclear"
Q, D, N = "price", "doubt", None


def corpus(text):
    return rules.Corpus([DocPages("d1", "n.pdf", [text])])


EMD = [
    ("Validity of EMD shall be 45 days beyond the validity of the tender.",(45,B)),
    ("The bid security must remain valid for sixty days past the end of the bid validity period.",(60,B)),
    ("The FDR towards earnest money should be valid for at least six months from the due date of the tender.",(180,O)),
    ("Bank guarantee for EMD: validity 165 days from the date of opening of technical bid.",(165,O)),
    ("Offers shall be valid for 90 days. EMD in the form of BG should be valid for a further period of 45 days beyond that.",(45,U)),
    ("EMD of the unsuccessful bidder shall be returned within 30 days of award.",None),
    ("Bids shall remain valid for 120 days. Bid security shall have a validity of forty five (45) days beyond the final bid validity period.",(45,B)),
    ("The Bid Validity Period is 180 days and Bid Security shall be valid for a period of 225 days from the bid due date.",(225,O)),
    ("EMD shall be forfeited if the bidder withdraws the bid within 90 days of opening.",None),
    ("Performance guarantee shall be valid for 60 days beyond the completion. EMD may be paid online.",None),
    ("The EMD BG validity shall exceed the bid validity by 60 days.",(60,B)),
    ("बयाना राशि की बैंक गारंटी निविदा खुलने की तिथि से 180 दिन तक वैध होनी चाहिए।",(180,O)),
    ("Bid security (in the form of bank guarantee) shall be valid for not less than 28 days after the expiry of the validity of the bid.",(28,B)),
    ("The earnest money in form of BG valid upto 6 (six) months from last date of submission.",(180,O)),
    ("EMD: Rs 2,00,000. Validity of bid: 90 days. Validity of EMD: 135 days.",(135,O)),
    ("The bid validity shall be 120 days and EMD validity 165 days from the date of opening.",(165,O)),
    ("The bank guarantee against EMD shall be valid for 45 days in addition to the bid validity.",(45,B)),
    ("The BG for earnest money, counted from the date of opening of tender, shall be valid for 150 days.",(150,O)),
    ("The EMD submitted by bidders shall have validity of 90 days from the bid due date. Tenders shall be valid for 60 days from the date of opening of tender.",(90,O)),
    ("EMD must remain valid 45 days beyond the last day of tender validity.",(45,B)),
    ("EMD validity: Bid validity + 45 days",(45,B)),
    ("Earnest money in the form of BG valid till 30.06.2027.",(0,"date")),
]
BID = [
    ("BG towards bid security to be valid for 60 days more than the validity of the offer (i.e. 90+60 = 150 days).", None),
    ("Bid validity period: 120 days. EMD validity period: Bid validity period plus 45 days.", 120),
    ("Tender shall remain open for acceptance for a period of 75 days from the date of opening.",75),
    ("Validity of offer: 3 months.",90),
    ("The bid shall be valid for one hundred and twenty days after the deadline for submission.",120),
    ("The rates quoted shall be valid for 12 months from date of rate contract. Bids are to be kept open for 90 days.",90),
    ("The contractor shall start work within 10 days. Payment will be made within 45 days of bill.",None),
    ("EMD valid for 180 days. Bid validity 90 days.",90),
    ("Bid validity: 180 Days from the bid end date",180),
    ("Bid security valid for 28 days beyond bid validity of 180 days.",180),
    ("निविदा 90 दिन तक वैध रहेगी।",90),
    ("The price bid of the tenderer shall hold good for a period of 6 months.",180),
    ("The solvency certificate shall be valid for 365 days and submitted with the bid.",None),
    ("The bidder's validity period of digital signature must be 2 years.",None),
    ("If the validity is extended by 30 days, the bidder may refuse.",None),
]
SIZE = [
    ("The maximum size of a single PDF is 5 MB; the total size of all files in a cover shall not exceed 25 MB.",(5,"file",25)),
    ("Total upload size must not exceed 30 MB, with no individual file above 10 MB.",(10,"file",30)),
    ("Each document to be uploaded should be less than 2 MB.",(2,"file",None)),
    ("The overall size of technical bid documents should be limited to 50 MB.",(50,"total",None)),
    ("Upload scanned files, size 500 KB maximum per file.",(0.488,"file",None)),
    ("File size: maximum 7 Mb each, aggregate 70 Mb",(7,"file",70)),
    ("Internet speed of at least 2 MB is required to upload files.",(None,None,None)),
    ("Files up to 40 MB can be uploaded.",(40,"file",None)),
]
PDF = [
    ("Only PDF files are accepted for technical documents.",True),("All documents must be uploaded in PDF format only.",True),
    ("Documents may be in PDF, JPG or RAR.",False),("Upload in PDF. Not only PDF but images are accepted.",False),
    ("Scanned copies shall be in .pdf format only. The BOQ shall be uploaded in .xls format.",True),
    ("Files other than PDF will be rejected.",True),
    ("The BOQ file only is to be uploaded in excel and certificates in PDF.",False),
]
GST = [
    ("Quoted rates shall include GST at 12%.",("included","12")),
    ("GST as applicable (18 percent) shall be paid over and above the quoted amount.",("extra","18")),
    ("Rates should be inclusive of all taxes including GST and nothing extra shall be paid.",("included",None)),
    ("The quoted price shall not include GST. 2% GST TDS shall be deducted. GST rate presently 18%.",("extra","18")),
    ("Bidders to quote rates without GST. IT 1% and GST 2% will be recovered from bills.",("extra",None)),
    ("Tender fee Rs 1180 inclusive of GST 18%.",(None,None)),
    ("The price is inclusive of all duties and levies; GST at the prevailing rate shall be payable separately.",("extra",None)),
    ("GST shall not be paid extra; the quoted rates are deemed to cover it.",("included",None)),
    ("Rates are exclusive of GST which is 12% or 18% as the case may be.",("extra",None)),
]
LOW = [
    ("Additional performance security is payable when the quoted price is less than 85% of the estimated cost.","15"),
    ("If the bid is lower than the estimated cost by more than 20 per cent, additional security is needed.","20"),
    ("Where rates are more than 10% and up to 20% below the estimate, additional security of 1% is required.","10"),
    ("Tenders below fifteen percent of the estimated cost shall furnish additional security.","15"),
    ("Bids 25% or more below the estimated cost will be treated as abnormally low.","25"),
    ("Contractor quoting less than 10% below the estimate need not give additional security.","10"),
    ("Additional performance security for tenders below 50% of the estimated cost.",None),
    ("In case the L1 rate is below the departmental estimate beyond 12%, differential security shall be furnished.","12"),
]
AMOUNTS = [
    ("We can complete the entire job in sixty two lakh rupees.",Q),
    ("Our firm will carry out the road work at a cost of ₹ 1.2 crore.",Q),
    ("Consultancy charges: Rs. 7,25,000",Q),
    ("यह कार्य हम पैंतालीस लाख रुपये में पूरा करेंगे।",Q),
    ("The amount is Rs. 38,50,000.",D),
    ("Grand total Rs 98,76,543",D),
    ("Total: ₹ 45,60,000 (Rupees forty five lakh sixty thousand only)",D),
    ("Annual turnover certificate: 2024-25 Rs. 5,60,00,000",N),
    ("The firm has completed a bridge worth Rs 4.5 crore for PWD in 2023.",N),
    ("Earnest money of Rupees Two Lakh Fifty Thousand only is paid online.",N),
    ("Net worth as on 31.03.2026: Rs. 3,00,00,000",N),
    ("We hereby agree to supply and install the pumps for Rs. 12 lakhs.",Q),
    ("The bank has sanctioned an overdraft limit of Rs 50 lakh.",N),
    ("हमारी कुल राशि रु. 52,00,000 है",Q),
    ("Tender fee Rs 5,900 paid vide UTR 123.",N),
    ("We are ready to take up the job at Rs. 88 lakh all inclusive.",Q),
    ("We will finish the work in 12 months.",N),
    ("Estimated cost of the work: Rs. 12.40 crore",N),
    ("Contractor shall pay a penalty of Rs 5,000 per day.",N),
    ("Rs. 65 lakh plus taxes",Q),
    ("Our estimate for the works comes to Rs. 71,00,000",Q),
]


@pytest.mark.parametrize("text,want", EMD)
def test_emd_validity_belongs_to_the_emd(text, want):
    v = rules.emd_rules(corpus(text)).get("validity")
    assert (v and (v["days"], v["from"])) == want


@pytest.mark.parametrize("text,want", BID)
def test_bid_validity_belongs_to_the_bid(text, want):
    assert (rules.validity_days(corpus(text)) or {}).get("days") == want


@pytest.mark.parametrize("text,want", SIZE)
def test_file_and_total_limits_are_told_apart(text, want):
    r = rules.file_rules(corpus(text))
    assert (r.get("max_mb"), r.get("scope"), r.get("total_mb")) == want


@pytest.mark.parametrize("text,want", PDF)
def test_pdf_only_means_nothing_else_is_allowed(text, want):
    assert rules.file_rules(corpus(text)).get("pdf_only") is want


@pytest.mark.parametrize("text,want", GST)
def test_gst_rate_is_not_the_tax_deducted_at_source(text, want):
    g = rules.price_rules(corpus(text)).get("gst") or {}
    assert (g.get("mode"), g.get("percent")) == want


@pytest.mark.parametrize("text,want", LOW)
def test_low_bid_threshold(text, want):
    assert (rules.price_rules(corpus(text)).get("low_bid") or {}).get("below_percent") == want


@pytest.mark.parametrize("text,want", AMOUNTS)
def test_every_amount_is_a_price_a_known_thing_or_a_doubt(text, want):
    found = find_leaks(text)
    assert (None if not found else Q if any(not x.doubt for x in found) else D) == want


# ── works, turnover, capacity ──

def work(name, num, **p):
    return fact(name, None, num, p, cat="project")


WORKS = [
    work("Drain A", 2e7, client="NMC", completion_status="completed", completion_date="2024-05-10"),
    work("Bridge B", 40e7, client="PWD", role="jv", share_pct=20, completion_status="completed", completion_date="2023-05-10"),
    work("Bridge H", 10e7, client="PWD", role="jv", completion_status="completed", completion_date="2023-06-10"),
    work("Highway D", 90e7, client="NHAI", completion_status="ongoing"),
    work("Old F", 5e7, client="ZP", completion_status="completed", completion_date="2009-03-31"),
    work("Future K", 5e7, client="ZP", completion_status="completed", completion_date="2027-06-30"),
]
ASKS = ("NOTICE INVITING TENDER. The bidder shall submit statement of similar works completed during the last seven years. The bidder shall submit bid capacity statement. "
        "Bid capacity = 2 x A x N - B. The bidder must submit list of ongoing works.")


def papers(facts, answers=None, text=ASKS):
    i = inputs(facts=facts)
    c, items = run(i, pack.build_sources(i, [DocPages("d1", "n.pdf", [text])]), answers)
    return c, {x.id: blocks_text(x.blocks) for x in items}


def test_only_finished_works_inside_the_period_are_listed_as_completed():
    c, p = papers(WORKS)
    done, running = p["similar_works"], p["works_in_hand"]
    assert "Drain A" in done and "Highway D" not in done and "Old F" not in done and "Future K" not in done
    assert "8,00,00,000 (our share)" in done and "our share 20%" in done and "40,00,00,000" not in done
    assert "[fill: Value of your own share in rupees for Bridge H]" in done and "10,00,00,000" not in done
    assert "Highway D" in running and "Drain A" not in running and "[fill: Value still to be done (Rs.) for Highway D]" in running
    assert "2009" in c["works_left_out"].detail and "Future K" in c["works_left_out"].detail and "Bridge H" in c["works_check"].detail
    assert c["works_running"].severity == "warning"


@pytest.mark.parametrize("title,above,header,inside,outside", [
    ("Annexure B: Works in hand", None, ["No", "Name of work", "Client", "Contract value"], "Highway D", "Drain A"),
    ("Annexure C", None, ["No", "Name of work", "Employer", "Value", "Anticipated date of completion"], "Highway D", "Drain A"),
    ("Experience of the bidder", "B. Existing commitments", ["No", "Name of work", "Employer", "Value"], "Highway D", "Drain A"),
    ("Experience of the bidder", None, ["No", "Name of work", "Employer", "Value"], "Drain A", "Highway D"),
    ("Works completed and ongoing", None, ["No", "Name of work", "Employer", "Value"], "[fill: List", "Drain A"),
])
def test_the_tenders_own_lists_take_the_right_works(title, above, header, inside, outside):
    prof = build_profile("X", WORKS)
    json.dumps(prof.to_json())
    blocks = ([para(above)] if above else []) + [table([header, ["1"] + [""] * (len(header) - 1)])]
    text = blocks_text(Filler("ax", {}, {}, prof, due=datetime(2027, 1, 10)).fill(blocks, title))
    assert inside in text and outside not in text


def turnovers(*years):
    return [fact(f"turnover_fy{y}", None, v, {"year": y}, cat="turnover") for y, v in years]


def test_highest_turnover_counts_back_from_the_closing_date():
    nil = fact("active_commitments_b", None, 0, {"stated": True}, cat="financial")
    old = papers(turnovers((2015, 60e7), (2026, 10e7)) + [nil])[1]["bid_capacity"]
    assert "60,00,00,000" not in old and "your profile has 1 of these 5 years" in old and "2021-22 to 2025-26" in old
    full = turnovers((2015, 60e7), (2022, 6e7), (2023, 7e7), (2024, 9e7), (2025, 8e7), (2026, 5e7)) + [nil]
    assert "9,00,00,000" in papers(full)[1]["bid_capacity"] and "27,00,00,000" in papers(full)[1]["bid_capacity"]
    assert "27,00,00,000" not in papers([*full, WORKS[3]])[1]["bid_capacity"], "nil commitments are not believed beside a running work"


# ── EMD exemption and validity ──

def exemption(kind, text, **kw):
    udyam = fact("udyam", "UDYAM-MH-12-0000001", payload={"msme_category": "Micro", "activity": "manufacturing"})
    i = inputs(facts=[fact("pan", "AAPFU0939F"), fact("gstin", "27AAPFU0939F1ZV"), udyam])
    i.tender.summary_jsonb["procurement_kind"] = kind
    i.requirements = []
    s = pack.build_sources(i, [DocPages("d1", "n.pdf", ["NIT. EMD of Rs. 12,40,000 is required. " + text])])
    default = any(x.id == "mse_claim" for x in run(i, s)[1])
    c, _ = run(i, s, options={"mse_claim": True})
    return default, next(x.severity for k, x in c.items() if k in ("emd", "emd_exemption"))


@pytest.mark.parametrize("kind,text,want", [
    ("goods", "Micro and Small Enterprises registered under Udyam are exempted from payment of EMD.", (True, "ok")),
    ("goods", "सूक्ष्म एवं लघु उद्योगों को बयाना राशि से छूट है।", (True, "ok")),
    ("goods", "", (False, "warning")),
    ("goods", "MSE bidders get 50% concession in EMD.", (False, "warning")),
    ("goods", "MSEs located in Maharashtra only are exempted from EMD.", (False, "warning")),
    ("services", "Exemption from EMD for MSEs stands withdrawn.", (False, "blocker")),
    ("goods", "MSE Exemption for EMD: No", (False, "blocker")),
    ("goods", "केवल राजस्थान के लघु उद्योगों को बयाना राशि से छूट है।", (False, "warning")),
    ("goods", "लघु उद्योगों को बयाना राशि में 50% की छूट है।", (False, "warning")),
    ("goods", "MSEs are exempted from tender fee. EMD is compulsory for everyone.", (False, "warning")),
    ("goods", "Exemption from EMD is not applicable to MSEs in this tender.", (False, "blocker")),
    ("goods", "MSEs are exempted from payment of EMD. All bidders shall compulsorily submit EMD without exception.", (False, "blocker")),
    ("works", "MSEs are exempted from tender fee. EMD shall be deposited by all bidders without exception.", (False, "blocker")),
    ("goods", "EMD is to be paid by all categories of bidders including MSEs and startups.", (False, "blocker")),
])
def test_exemption_is_ok_only_on_a_plain_grant(kind, text, want):
    assert exemption(kind, text) == want


@pytest.mark.parametrize("text,expires,want", [
    ("Bid security shall be valid for 45 days after bid validity. The bid shall be valid for 90 days.", date(2027, 3, 26), "blocker"),
    ("Bid security shall be valid for 45 days after bid validity. The bid shall be valid for 90 days.", date(2027, 5, 25), None),
    ("EMD shall be valid for four months beyond bid validity.", date(2027, 3, 1), "blocker"),
    ("EMD shall be valid for four months beyond bid validity.", date(2027, 6, 1), "warning"),
    ("EMD in the form of BG shall be valid for 6 months from the date of opening.", date(2027, 7, 11), "warning"),
    ("The EMD shall be valid as per the policy of the department.", date(2027, 7, 11), "warning"),
])
def test_emd_expiry_is_passed_only_when_the_period_is_known(text, expires, want):
    i = inputs(instruments=[emd(expires_on=expires)], files=[upload(item="emd", cover=1)])
    i.tender.summary_jsonb = {}
    c, _ = run(i, pack.build_sources(i, [DocPages("d1", "n.pdf", ["NIT. " + text])]))
    assert (c["emd_validity"].severity if "emd_validity" in c else None) == want


def test_an_unexplained_amount_in_the_technical_part_is_a_warning_and_a_known_one_is_not():
    i = inputs(facts=[*WORKS], files=[upload(text="Total Rs. 38,50,000")])
    s = pack.build_sources(i, [DocPages("d1", "n.pdf", ["Two covers. Cover 1: Technical bid. Cover 2: Financial bid. EMD Rs. 12,40,000."])])
    i.files[0].cover_no = 1
    c, _ = run(i, s)
    assert c["price_check"].severity == "warning" and "price_leak" not in c
    i.files[0].text_content = "Total Rs. 2,00,00,000"  # the value of a work in the profile
    assert run(i, s)[0]["price_leak"].severity == "ok"
    i.files[0].text_content = "We shall do this work for Rupees Forty Five Lakh only"
    assert run(i, s)[0][f"price_leak.file-{i.files[0].id}"].severity == "blocker"


SINCE = [
    ("Bids shall remain valid for 120 days from the last date of submission of bids.", "the last date of submission of bids"),
    ("The offer shall be valid for 120 days after the bid due date.", "the last date of submission of bids"),
    ("Tenders shall be open for acceptance for 120 days from the date of opening of technical bids.", "the date of opening of technical bids"),
    ("From the date of opening of price bids, the tender shall remain valid for 120 days.", "the date of opening of price bids"),
    ("Bid Offer Validity (From End Date) 120 (Days)", "the last date of submission of bids"),
]


def test_letters_name_the_validity_only_when_the_tender_is_consistent():
    def letter(text):
        i = inputs()
        s = pack.build_sources(i, [DocPages("d1", "n.pdf", ["NIT. " + text])])
        return next(blocks_text(x.blocks) for x in run(i, s)[1] if x.id == "cover_letter")
    # An earlier version of this test expected "from the date of opening", which this tender does not say.
    assert "a period of 120 days, as stated in the tender." in letter("Bids shall be valid for 120 days.")
    for said, wanted in SINCE:
        assert f"120 days from {wanted}, as stated in the tender" in letter(said)
    assert "the period stipulated in the tender documents" in letter("Bids shall be valid for 90 days.")


# Papers asked for in a list: the opening line belongs to every item, over a page break too.
LISTS = [
    (["The bidder shall submit the following:\n1. PAN card\n2. Bank solvency certificate\n3. List of plant and equipment"], {"doc-pan", "doc-solvency", "machinery"}, set()),
    (["12. Cover-I shall contain the following:\n a) PAN Card\n b) GST certificate", "NIT No 12/2026-27, PWD Raipur\nPage 12 of 60\n c) EPF registration\n d) Affidavit that the firm is not blacklisted"],
     {"doc-pan", "doc-gst", "doc-epf", "non_blacklisting"}, set()),
    (["निविदाकार को निम्नलिखित दस्तावेज अपलोड करना अनिवार्य है:\n(क) पैन कार्ड\n(ख) जीएसटी पंजीयन प्रमाण पत्र"], {"doc-pan", "doc-gst"}, set()),
    (["CHECK LIST OF DOCUMENTS\n• PAN Card\n• Udyam Registration Certificate\n• ISO 9001 certificate"], {"doc-pan", "doc-udyam", "doc-iso"}, set()),
    (["Technical bid shall comprise the following:\n1. Proof of experience\n (a) Completion certificates\n2. Financial capacity\n (a) Net worth certificate"], {"doc-completion", "doc-net_worth"}, set()),
    (["The successful bidder shall submit the following within 15 days of issue of LOA:\n1. List of machinery\n2. Methodology and work programme"], set(), {"machinery", "methodology"}),
    (["The bidder shall furnish the following documents:\n1. PAN card\n8. Machinery list and equipment log will be kept at site by the Engineer."], {"doc-pan"}, {"machinery"}),
    (["The contractor whose bid is accepted shall furnish EPF registration."], set(), {"doc-epf"}),
    (["The floor shall have an enclosed bottom pan. Submit test reports. Old work, two coats applied @ 1.67 Itr/10 sqm, copies of invoice attached. Insolvency: the contractor shall be liable."],
     set(), {"doc-pan", "doc-balance_sheets", "doc-solvency"}),
]


@pytest.mark.parametrize("pages,wanted,never", LISTS)
def test_papers_asked_for_in_a_list_are_made(pages, wanted, never):
    i = inputs()
    made = {x.id for x in run(i, pack.build_sources(i, [DocPages("d1", "n.pdf", pages)]))[1]}
    assert wanted <= made and not never & made


@pytest.mark.parametrize("text,mode,want", [
    ("EMD shall be paid online only through the e-tendering portal.", "dd", "blocker"),
    ("The EMD is to be remitted by NEFT/RTGS to the account given below. No other mode of payment shall be entertained.", "dd", "blocker"),
    ("Earnest money: Bank guarantee will not be accepted towards EMD. Only DD or FDR of a nationalised bank is acceptable.", "bg", "blocker"),
    ("The Bid Security shall be deposited either in cash through e-payment gateway or submitted as Bank Guarantee bond from a scheduled bank.", "dd", "warning"),
    ("Tender fee shall be paid online through the portal. EMD shall be submitted in the form of Demand Draft or FDR.", "dd", None),
    ("EMD shall be in the form of bank guarantee or demand draft. EMD of unsuccessful bidders will be refunded through RTGS.", "bg", None),
    ("EMD shall be paid by demand draft. Cheques and cash will not be accepted.", "dd", None),
])
def test_the_form_of_the_emd_is_compared_with_the_tender(text, mode, want):
    i = inputs(instruments=[emd(mode=mode)])
    found = run(i, pack.build_sources(i, [DocPages("d1", "n.pdf", ["Name of work: road. " + text])]))[0].get("emd_mode")
    assert (found.severity if found else None) == want


@pytest.mark.parametrize("text,want", [
    ("Earnest money in the form of Demand draft drawn in favor of Registrar, I.I.T. Delhi. No relaxation will be allowed.", "Registrar, I.I.T. Delhi"),
    ("EMD as FDR pledged in favour of the Ex. Engr., P.W.D. (B&R) Divn. No. II, Hisar valid for six months.", "Ex. Engr., P.W.D. (B&R) Divn. No. II, Hisar"),
    ("EMD by Demand Draft in favour of 'Bureau of Indian Standards' payable at 'Noida' or a Bank Guarantee.", "Bureau of Indian Standards"),
    ("Bid security by Bank Guarantee in favour of the Authority in the format at Appendix-II.", None),
])
def test_the_payee_is_the_whole_name_or_nothing(text, want):
    assert (rules.emd_rules(corpus(text)).get("beneficiary") or {}).get("name") == want


@pytest.mark.parametrize("text,days", [
    ("Bids shall remain valid for a period of not less than one eighty (180) days after the deadline date for bid submission.", 180),
    ("Bids shall be valid for 75 days from the date of opening of technical bids.\nIf any tenderer withdraws his tender after expiry of 7 days after last date of submission of bids, the earnest money is forfeited.", 75),
    ("Validity of Bids: 90 days from opening of technical bid.\nPrices shall be valid for a period of one year.", 90),
])
def test_other_periods_are_not_the_bid_validity(text, days):
    i = inputs()
    v = pack.build_sources(i, [DocPages("d1", "n.pdf", [text])])["rules"]["validity"]
    assert v["days"] == days and not v.get("conflict")


GEM_LINE = ("EMD EXEMPTION: The bidder seeking EMD exemption, must submit the valid supporting document for the relevant category as per GeM GTC with the bid. "
            "Under MSE category, only manufacturers for goods and Service Providers for Services are eligible for exemption from EMD. Traders are excluded.")


@pytest.mark.parametrize("text,trade,kind,want", [
    (GEM_LINE, "manufacturing", "goods", "ok"),
    (GEM_LINE, "services", "goods", "blocker"),
    (GEM_LINE, "services", "services", "ok"),
    ("MSEs and Startups recognized by DPIIT are exempted from payment of EMD subject to submission of relevant certificate.", None, "works", "ok"),
    ("Startups shall not be given any exemption from Earnest Money Deposit.", None, "works", "blocker"),
])
def test_exemption_by_trade_and_for_startups(text, trade, kind, want):
    from tests.golden_verdict.cases import GST, PAN, udyam
    from tests.golden_verdict.cases import fact as own
    i = inputs(facts=[GST, PAN, udyam("Micro", trade) if trade else own("registration", "startup", "DIPP88421")], instruments=[emd(mode="exempt", reference_no=None)])
    i.tender.summary_jsonb = {"procurement_kind": kind}
    checks = run(i, pack.build_sources(i, [DocPages("d1", "n.pdf", ["EMD of Rs. 10,00,000. " + text])]))[0]
    assert (checks.get("emd_exemption") or checks["emd"]).severity == want


def test_rate_of_each_item_is_an_item_rate():
    i = inputs()
    rate = pack.build_sources(i, [DocPages("d1", "n.pdf", ["The bidder shall quote the rate of each item in the price bid."])])["rules"]["price"]["basis"]
    assert rate["value"] == "item"


# A paper is asked for only when a clause asks the bidder to give it with the bid. "maybe" shows a warning, never a blocker.
@pytest.mark.parametrize("text,paper,want", [
    ("The contractor shall comply with the EPF Act and all labour laws.", "doc-epf", None),
    ("The contractor shall submit monthly ESIC and EPF challans along with the running bill.", "doc-epf", None),
    ("No running account bill shall be paid till the registration with EPFO, ESIC and BOCW Welfare Board is submitted by the contractor to the Engineer-in-charge.", "doc-epf", None),
    ("Bidders shall upload the EPF and ESIC registration certificates along with the bid.", "doc-epf", "asked"),
    ("Bidders must have valid EPF registration.", "doc-epf", "maybe"),
    ("List of machinery, tools and plants to be deployed by the contractor at site.", "machinery", None),
    ("The bidder shall furnish a list of machinery owned with the technical bid.", "machinery", "asked"),
    ("If any information is found incorrect, he shall be liable to be debarred from tendering.", "non_blacklisting", None),
    ("The bidder shall enclose an affidavit that the firm has not been blacklisted.", "non_blacklisting", "asked"),
    ("A method statement for dismantling of scaffolding shall be submitted by the contractor to the Engineer-in-charge.", "methodology", None),
    ("There is no need to upload the entire balance sheet.", "doc-balance_sheets", None),
    ("The bidder should have satisfactorily completed three similar works in the last seven years.", "similar_works", "maybe"),
    ("PAN Card issued by Income Tax Department Mandatory", "doc-pan", "maybe"),
    ("Tenderers shall enclose self-attested copy of PAN Card along with their tender.", "doc-pan", "asked"),
    ("10. Integrity Pact ................................ 45", "doc-integrity_pact", None),
])
def test_a_mention_is_not_an_ask(text, paper, want):
    i = inputs()
    s = pack.build_sources(i, [DocPages("d1", "n.pdf", [text])])
    found = {**s["asked"], **{p["id"]: p["source"] for p in s["papers"]}}
    assert (None if paper not in found else "maybe" if found[paper]["unsure"] else "asked") == want


def test_a_paper_that_may_not_be_needed_warns_and_stays_out_until_the_user_says():
    i = inputs()
    s = pack.build_sources(i, [DocPages("d1", "n.pdf", ["Bidders must have valid EPF registration. The bidder should have completed three similar works in the last seven years."])])

    def state(options):
        checks, items = run(i, s, options=options)
        return {x.id: x.state for x in items}, checks
    states, checks = state({})
    assert states["doc-epf"] == states["similar_works"] == pack.CHECK_NEED
    ask = checks["unsure.doc-epf"]
    assert ask.severity == "warning" and "EPF registration" in ask.detail and ask.citation["page"] == 1
    assert "missing.doc-epf" not in checks and "similar_works" not in checks.get("blanks", ask).item_ids
    states, checks = state({"needed": {"doc-epf": True}})
    assert states["doc-epf"] == pack.NEEDS_YOU and checks["missing.doc-epf"].severity == "blocker"
    states, checks = state({"left_out": {"doc-epf": ""}})
    assert states["doc-epf"] == pack.LEFT_OUT and "unsure.doc-epf" not in checks


@pytest.mark.parametrize("text,name", [
    ("Demand Draft towards EMD in favour of Executive Engineer as mentioned in NIT.\nEarnest Money by Demand Draft (drawn in favour of Executive\nEngineer, CED-I, CCU, MoEF&CC, New Delhi) shall be scanned.", "Executive Engineer, CED-I, CCU, MoEF&CC, New Delhi"),
    ("EMD by Demand Draft in favour of Executive Engineer as mentioned in NIT.", None),
    ("EMD in favour of Director of\nDD, FDR, BG", None),
])
def test_a_cut_payee_is_completed_or_left_to_the_user(text, name):
    i = inputs(instruments=[emd(mode="dd")])
    s = pack.build_sources(i, [DocPages("d1", "n.pdf", [text])])
    said = run(i, s)[0]["emd_beneficiary"]
    assert (s["rules"]["emd"].get("beneficiary") or {}).get("name") == name
    assert (name in said.detail) if name else (said.title == "Check the payee of the EMD" and said.citation)


# ── The tender's own lists of papers ─────────────────────────────────

def listed(*pages: str) -> list:
    return rules.Corpus([DocPages("d", "nit.pdf", list(pages))]).listed


def test_a_list_goes_on_after_a_list_inside_it_and_over_a_page():
    found = listed("The bidder shall upload the following documents:\n1) Solvency certificate\n2) Valid certificates of\na. PAN\nb. Labour licence\n", "3) Undertaking on stamp paper\n4. Site visit report\n")
    assert [(x.text, x.detail) for x in found] == [("Solvency certificate", False), ("Valid certificates of", False), ("PAN", True), ("Labour licence", True),
                                                   ("Undertaking on stamp paper", False), ("Site visit report", False)]


def test_a_contents_page_opens_no_list():
    assert listed("11. Check List 105\nPART II\n1. Notice Inviting Tender 9\n2. General Conditions 24\n") == []


def test_a_table_read_cell_by_cell_is_a_list():
    found = listed("CHECK LIST OF DOCUMENTS SUBMITTED:\nSr No.\nParticulars\nSubmitted\n1 \nCopy of PAN card\n2 \nDetailed tentative BAR Chart\n3\nCopies of work orders with\ncompletion certificate\n")
    assert [x.text for x in found] == ["Copy of PAN card", "Detailed tentative BAR Chart", "Copies of work orders with completion certificate"]


IN_PARTS = ("Earnest Money Deposit of Rs.1,98,900/- (Rupees One Lakh Ninety Eight Thousand & Nine Hundred only; includes Rs.19,890/- to be paid online & Rs.1,79,010/- to be paid by DD only "
            "before the due date & time of the tender).")


def in_parts(*rows):
    i = inputs(instruments=list(rows))
    i.tender.emd_inr = 198900
    checks, items = run(i, pack.build_sources(i, [DocPages("d", "nit.pdf", [IN_PARTS])]))
    return {k: c for k, c in checks.items() if k.startswith("emd")}, items


def test_emd_recorded_in_two_parts_is_added_up():
    checks, items = in_parts(emd(amount_inr=179010, mode="dd"), emd(amount_inr=19890, mode="online", reference_no="UTR99"))
    assert "emd_amount" not in checks and "emd_mode" not in checks
    letter = blocks_text(next(x for x in items if x.id == "cover_letter").blocks)
    assert "1,79,010" in letter and "19,890" in letter and "UTR99" in letter


def test_one_part_of_the_emd_asks_for_the_other_part():
    checks, _ = in_parts(emd(amount_inr=179010, mode="dd"))
    assert checks["emd_amount"].severity == "warning" and "19,890" in checks["emd_amount"].detail


def test_an_emd_that_is_no_stated_part_is_still_short():
    checks, _ = in_parts(emd(amount_inr=150000, mode="dd"))
    assert checks["emd_amount"].severity == "blocker"
    checks, _ = in_parts(emd(amount_inr=100000, mode="dd"), emd(amount_inr=50000, mode="online"))
    assert checks["emd_amount"].severity == "blocker" and "1,50,000" in checks["emd_amount"].detail


# ── Forms for after the award, and what never goes in the technical cover ──

def forms_of(*pages: str) -> dict[str, dict]:
    i = inputs()
    return {f["id"]: f for f in pack.build_sources(i, [DocPages("d", "nit.pdf", list(pages))])["forms"]}


def test_a_numbered_heading_names_the_form_and_the_stamp_paper_line_does_not():
    blank = "\nThis agreement made on this ____ day of ____ between M/s. __________ and the Institute.\nSignature of the Contractor ________\nSeal ________\nWitness ________\n"
    found = forms_of("ANNEXURE- II\n9.10. ARTICLES OF AGREEMENT\n(ON NON-JUDICIAL STAMP PAPER OF RS. 500/-)" + blank,
                     "ANNEXURE- I\n9.9.\nFORM OF BANK GUARANTEE\nIn consideration of the Director having agreed to the bank guarantee of Rs. ______ as security from the contractor(s) for compliance of his obligations under the said agreement ______\n"
                     "Signature ________\nSeal ________\nWitness ________\n")
    assert "Agreement" in found["annexure-ii"]["title"] and found["annexure-ii"]["kind"] == "after_award"
    assert found["annexure-i"]["kind"] == "after_award"


THREE = ("PACKET – A\nThe Packet ‘A’ shall contain scanned certified copies of the following documents\n a) Valid Bank Solvency Certificate.\n b) A document in support of Registration under GST Act 2017.\n"
         " c) Certified copies of valid ‘PAN’ documents.\nPACKET – ‘B’\nThe Packet ‘B’ shall contain the following technical documents-\n a) Annual financial turnover certified by a Chartered Accountant.\n"
         " b) Drawings of the pump house in triplicate.\n c) Rate analysis of major items.\nPACKET – C\n Financial bid. Percentage quoted by the bidder.\n")


def test_the_packet_list_decides_the_cover_but_never_for_a_price():
    i = inputs()
    src = pack.build_sources(i, [DocPages("d", "nit.pdf", [THREE])])
    items, _ = pack.assemble(i, src, {}, {}, {})
    cover = {x.id: x.cover for x in items}
    assert [cover[k] for k in ("doc-solvency", "doc-gst", "doc-pan")] == [1, 1, 1]
    assert cover["turnover"] == 2 and cover["price-bid"] == 3
    assert next(x for x in items if x.title.startswith("Drawings of the pump house")).cover == 2
    assert next(x for x in items if x.title.startswith("Rate analysis")).cover == 3


def test_a_rate_analysis_form_goes_with_the_price():
    form = "ANNEXURE - D\nRATE ANALYSIS\nPacket B\nItem ______ Material Rs. ______ Labour Rs. ______ Total rate Rs. ______\nSignature of the bidder ________\nSeal ________\n"
    i = inputs()
    src = pack.build_sources(i, [DocPages("d", "nit.pdf", [THREE, form])])
    items, _ = pack.assemble(i, src, {}, {}, {})
    assert next(x for x in items if x.id == "annexure-d").cover == 3


# ── Every item of a list of papers appears ───────────────────────────

def papers_for(*pages: str) -> dict[str, dict]:
    src = pack.build_sources(inputs(), [DocPages("d", "nit.pdf", list(pages))])
    return {**{p["title"]: p["source"] or {} for p in src["papers"]}, **{k: v or {} for k, v in src["asked"].items()}}


def test_an_unknown_item_of_a_list_keeps_the_tenders_words():
    got = papers_for("The bidder shall upload the following documents:\n1. PAN Card\n2. Structure and Organization of the\nAgency\n3. CPWD - 7\n4. TIN Registration Certificate\n5. Accreditation certificate, if any\n6. Any other documents\n")
    assert {"PAN card", "Structure and Organization of the Agency", "CPWD - 7", "TIN Registration Certificate"} <= set(got)
    assert got["Accreditation certificate, if any"]["unsure"] and not got["CPWD - 7"]["unsure"]
    assert not any("ny other" in t for t in got)


@pytest.mark.parametrize("text", [
    "The Contractor must submit the following to Engineer-In-Charge before commencement of work:\n1. Safety plan\n2. List of workers\n",
    "The bid submitted shall become invalid if:\n1. The bidder does not upload all the documents\n2. Copies of certificates are not legible\n",
    "The contractor shall submit the following documents with each running bill:\n1. Test report\n2. Measurement sheet copy\n",
    "Bidder shall meet the following eligibility criteria:\n1. The firm should not have a loss in two years\n2. Tipper 02\n",
])
def test_other_lists_add_no_paper(text):
    assert not [t for t in papers_for(text) if t != "cover_letter"]


def test_work_orders_as_proof_are_not_a_statement_to_write():
    got = papers_for("निविदाकर्ताओं को निम्नलिखित दस्तावेज जमा करने चाहिए:\n1. कार्य अनुभव के लिए कार्य आदेश और पूर्णता प्रमाणपत्र।\n2. पैन कार्ड\n")
    assert "similar_works" not in got and "Completion certificates of similar works" in got


@pytest.mark.parametrize("text,absent", [
    ("No power of attorney need be uploaded with the bid; the lowest bidder shall produce it before signing the agreement.", "authorisation"),
    ("Bidder shall procure equipment from the approved vendor list of the company for individual items.", "machinery"),
    ("Data in Formats Form A to F (Section VII of Tender Document) are to be filled, signed, scanned and uploaded.", "Tender document signed on every page"),
    ("The bidder should submit valid authorization letter from manufacturer of the transformer.", "authorisation"),
])
def test_not_asked(text, absent):
    assert absent not in papers_for(text)


def test_a_method_statement_during_the_work_is_only_a_maybe():
    got = papers_for("The quality assurance plan and method statement to be followed shall be furnished in the form of a manual.")
    assert all(got[k]["unsure"] for k in ("methodology", "quality_safety") if k in got)


# ── Third set of real tenders: covers printed as a table, schedules, forms in curly quotes ──

COVER_TABLE = """HELP PAGE FOR COVER-WISE UPLOADING THE TENDER DOCUMENTS
Cover Details, No. Of Covers - 3
Cover
No
Document
Type
Description
Remarks
1
Fee
.pdf
EMD (Earnest Money Deposit)
Scan copy of the receipt
2
Pre-Qual/ Technical
.pdf
Declaration by the firm that it has never
been black-listed
Self-declaration by the firm duly
signed & stamped
.pdf
Details are to be furnished by the
Contractor.
Duly filled and signed and stamped
Checklist for Bid / Tender
.pdf
Technical Bid
Tender Document & Tender
Related Documents
3
Finance
.xls
Price Bid (BoQ)
Duly filled in Price Bid Excel file
.pdf
Scanned copy of item-wise breakup of
price bid.
OID Bid (Other Important Documents to be uploaded)
S.No Category Sub Category
1
Certificate
Details
Permanent Account Number
.pdf
Scanned Copy of the Original PAN CARD of the firm.
2
Certificate
Details
Bidders Address Format
.pdf
Bidder Complete Profile (To be provided by the
bidder on their business letterhead)
"""


def test_the_portals_cover_table_is_a_list_of_papers():
    i = inputs()
    src = pack.build_sources(i, [DocPages("d", "nit.pdf", [COVER_TABLE])])
    items, _ = pack.assemble(i, src, {}, {}, {})
    cover = {x.id: x.cover for x in items}
    assert cover["non_blacklisting"] == 2 and "doc-pan" in cover
    assert next(x for x in items if "Checklist" in x.title).cover == 2
    assert next(x for x in items if x.title.startswith("Bidder Complete Profile"))
    assert next(x for x in items if "breakup" in x.title).cover == 3
    assert not [x.title for x in items if "Related Documents" in x.title]


def forms_of(*pages: str) -> dict[str, dict]:
    return {f["id"]: f for f in pack.build_sources(inputs(), [DocPages("d", "nit.pdf", list(pages))])["forms"]}


NO_RELATION = "I/We hereby certify that I/We am/are not related to any officer of the Department. ______\nSignature of the Tenderer ______\nDate ______\n"


def test_schedules_with_a_letter_are_forms():
    got = forms_of(f"SCHEDULE – A\nCERTIFICATE OF NO RELATIONSHIP\n{NO_RELATION}"
                   f"SCHEDULE-”E”\nINFORMATION REGARDING CURRENT LITIGATION\n1. Is the tenderer in any litigation? Yes / No ______\nI/We certify the above is true.\nSignature of the Tenderer ______\n",
                   f"CERTIFICATE OF LIST OF WORKS IN HAND\nSCHEDULE-B\nI/We do hereby certify that the following works are in my/our hand. ______\nSignature of the Tenderer ______\nDate ______\n")
    assert set(got) == {"schedule-a", "schedule-e", "schedule-b"}
    assert "No Relationship" in got["schedule-a"]["title"] and "Works in Hand" in got["schedule-b"]["title"]


def test_a_schedule_of_the_contract_is_no_form():
    assert not forms_of("SCHEDULE A\nSCOPE OF WORK\nThe Contractor shall certify ______ the work.\nSignature of the Engineer ______\nSeal ______\n")


def test_a_form_letter_in_curly_quotes_is_a_heading():
    got = forms_of(f"FORM ‘E’\nSTRUCTURE AND ORGANISATION\nName of the bidder ______\nLegal status ______\n{NO_RELATION}", f"FORM ’C’\nDETAILS OF ALL WORKS OF SIMILAR NATURE\nName of the bidder ______\n{NO_RELATION}")
    assert set(got) == {"form-e", "form-c"}


def test_instructions_registers_and_security_deposit_guarantees_are_not_papers_for_the_bid():
    got = forms_of("ANNEXURE – IV\nINSTRUCTIONS FOR ONLINE BID SUBMISSION\nBidders are required to certify ______ and use the seal ______\nSignature ______\n",
                   "ANNEXURE – II\nBANK GUARANTEE FOR SECURITY DEPOSIT\nWe, the bank, hereby undertake to pay ______\nSignature of the bank ______\nSeal ______\n",
                   "ENCLOSURE – II\nMAINTENANCE COMPLAINT REGISTER\nComplaint ______\nI/We certify the work is done ______\nSignature ______\nSeal ______\n")
    assert {k for k, f in got.items() if f["kind"] != "after_award"} == set()


@pytest.mark.parametrize("text", [
    "The Tender document need not be signed and uploaded. Only the declaration shall be uploaded.\nTENDERERS should fill in the blank spaces in the tender documents and all pages duly signed shall be uploaded with the bid.",
    "There is no need to submit separate signed copy of tender document.\nThe tender documents duly signed on all pages shall be uploaded with the bid.",
])
def test_a_signed_tender_is_not_asked_when_the_tender_waives_it(text):
    assert "Tender document signed on every page" not in papers_for(text)


def test_followings_opens_a_list_of_papers():
    got = papers_for("147. ELIGIBILITY CRITERIA FOR QUALIFICATION : Applicants shall furnish the followings.\na. Required E.M.D as per Clause 2.\nb. Money Receipt towards cost of tender paper.\nc. Scanned copy of valid Registration Certificate, valid GST clearance certificate, PAN card along with the tender\n"
                     "d. Information regarding current litigation, debarring of the applicant.\ne. Deleted\nf. Deleted\ng. Experience in Building works and details of works in progress with certificates\nh. Evidence of ownership of construction equipment\ni. Details of the technical personnel proposed to be employed for the Contract\n")
    assert {"PAN card", "Contractor registration or licence", "works_in_hand", "Proof of tender fee payment"} <= set(got)
    assert any("technical personnel" in t for t in got) and any("litigation" in t.lower() for t in got) and not any("eleted" in t for t in got)


def test_a_checklist_goes_on_after_a_row_that_was_glued():
    got = papers_for("Check list to be filled and uploaded by the bidder:\n5\nNature of Business\n6\nYear of Commencement\n7\nLocation\n", "")
    assert isinstance(got, dict)
    got = papers_for("Bidder shall upload the following documents (check list):\n1\nPAN card copy\n2\nStatus of firm\n3\nYear of commencement of business\n4\nDetails of Manpower available with the bidder\n5\nLabour license\n")
    assert any("Manpower" in t for t in got) and "Labour licence" in got


@pytest.mark.parametrize("text,has", [
    ("The Envelope 1 shall contain scanned copies of the following documents:\n1. The power of Attorney or Board Resolution for Authorized person of bidder as a signing authority to participate in tender.\n", "authorisation"),
    ("The Envelope 1 shall contain scanned copies of the following documents:\n1. Certified copies of valid PAN documents and photographs of the individuals, owners, partners.\n", "Photographs of the owner, partners or directors"),
    ("Total value of Civil Engineering construction work performed in the last five years is to be furnished for which certificate from Chartered Accountant is to be furnished.", "turnover"),
    ("The Tenderer should furnish along with their tender a list of works, which are at present in their hand.", "works_in_hand"),
    ("The tenders should furnish along with their tender a list of works executed during the last three years duly certified by the Engineer.", "similar_works"),
    ("In case of works for private parties the bidder shall upload TDS certificates with the completion certificates.", "TDS certificates or Form 26AS"),
    ("The tenderer should also submit the copy of registration, PAN, GST along with the technical bid.", "Contractor registration or licence"),
])
def test_asked_in_the_tenders_own_way(text, has):
    assert has in papers_for(text)


def test_a_proforma_named_in_brackets_is_a_mention_not_a_heading():
    got = forms_of("12. Annual financial turnover certified by CA\n(Proforma –V).\n13. Details of works in hand\nI/We certify ______ signature ______ seal ______ Name of the bidder ______\n" * 2)
    assert "proforma-v" not in got


def test_form_of_tender_is_part_of_the_bid():
    got = forms_of("SECTION 11\nAPPENDIX\n(Form of Tender, Agreement Form)\nFORM OF TENDER\nTo, Director\nI/We hereby offer to do the work ______\nSignature of the Tenderer ______\nSeal ______\n")
    assert [f["kind"] for f in got.values()] == ["technical"]


def test_a_form_of_questions_or_a_named_table_is_a_form():
    got = forms_of("SCHEDULE – E\nINFORMATION REGARDING CURRENT LITIGATION\n1. a) Is the tenderer currently involved\nYes / No\nin any litigation relating to the works.\nb) If yes: give details:\nSignature of Tenderers\n",
                   "FORM ‘D’\nPERFORMANCE REPORT FOR WORKS REFERRED TO IN FORM ‘C’\n1. Name of the work\n2. Agreement No.\n3. Date of completion\nSignature of the Executive Engineer\n")
    assert set(got) == {"schedule-e", "form-d"}


def test_facts_money_and_conditions_in_a_checklist_are_no_papers():
    got = papers_for("Bidder shall upload the following documents (check list):\n1. Name and complete postal address of the firm\n2. Status of the tenderer\n3. Location of the registered office\n4. Nature of the business\n5. Required E.M.D as per Clause 2\n"
                     "6. Submission of original bid security and tender paper cost\n7. The bidder of higher class shall upload the order of the court\n8. Employees State Insurance certificate\n9. Test equipment calibration report\n")
    assert {t for t in got if t not in ("cover_letter", "Proof of tender fee payment")} == {"The bidder of higher class shall upload the order of the court", "EPF and ESIC registration", "Test equipment calibration report"}
    assert got["The bidder of higher class shall upload the order of the court"]["unsure"]


def test_the_electrical_licence_is_named_when_a_list_names_it():
    got = papers_for("The Contractor (licensed) shall promptly furnish every document required for registration of the contractor with the bid.\nThe bidder shall upload the following documents:\n1. PAN card\n2. Self-attested copy of the electrical license\n")
    assert "Electrical contractor licence" in got


def test_one_shared_word_does_not_make_two_papers_one():
    assert not lists.alike("Sign the Agreement; and/or", "(Form of Tender, Agreement Form)")
    assert lists.alike("Declaration about Site Inspection", "Site inspection declaration as per 5.6")


def test_signing_the_agreement_is_no_paper():
    got = papers_for("The Envelope 2 shall contain the following documents:\n1. Priced offer letter\n2. Sign the Agreement; and/or\n3. Furnish the required Security Deposits.\n")
    assert not [t for t in got if "Agreement" in t]
