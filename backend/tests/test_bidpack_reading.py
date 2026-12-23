"""Mistakes found on tenders we had not seen: a paper is a must only when a clause clearly asks for it with the bid, and no paper is lost because we cannot fill it."""
from datetime import date
from types import SimpleNamespace as N

import pytest

from app.services.bidpack import emd_payment, pack
from app.services.bidpack.annexures import DocPages
from tests.test_bidpack_shield import emd, fact, inputs, run, upload

HEAD = "NOTICE INVITING TENDER. Bids are invited in two covers: technical bid and price bid. The bidder shall upload copy of PAN card. "
FILL = "\nName of the bidder: ____________\nAddress: ____________\nDate: ____________\nSignature and seal of the bidder\n"


def read(*pages, i=None, corrigendum=()):
    docs = [DocPages("d1", "nit.pdf", list(pages))] + [DocPages(f"c{n}", f"corr{n}.pdf", [t], None, True) for n, t in enumerate(corrigendum, 1)]
    return pack.build_sources(i or inputs(), docs)


def items_of(*pages, i=None, **kw):
    i = i or inputs()
    s = read(*pages, i=i, **kw)
    c, items = run(i, s)
    return c, {x.id: x for x in items}


def text_of(it):
    return pack.blocks_text(it.blocks)


# ── a must-fix only on a clear ask ───────────────────────────────────

def test_a_deleted_form_is_not_in_the_file():
    _, items = items_of(HEAD, "FORM 31\nINDENTURE FOR SECURED DEPOSIT\nDeleted\n", "ANNEXURE-V\nDeleted" + FILL, "ANNEXURE-VI\nBIDDER INFORMATION" + FILL)
    assert not {"form-31", "annexure-v"} & set(items) and "annexure-vi" in items


def test_the_words_of_a_declaration_ask_for_no_other_paper():
    form = ("Form 7: Undertaking\nI confirm that We (Tenderer), ____________\na. Do not have any pending litigation during last 5 (five) years.\n"
            "b. Have not been put on defaulter's list of EPF/ESI/GST during the last 5 (five) years.\nc. Have not abandoned any work.\nSignature of the tenderer ____________\nDate ____________")
    _, items = items_of(HEAD, form)
    assert "form-7" in items and not {"doc-litigation", "doc-epf", "non_blacklisting"} & set(items)


def test_a_format_for_pre_bid_queries_is_not_a_must():
    c, items = items_of(HEAD + "The bidder shall submit all forms with the bid.", "Form 12: Performa for Clarifications / Amendments on the RFP" + FILL)
    assert items["form-12"].state == "check_need" and "before the bid" in items["form-12"].note and "missing.form-12" not in c


def test_the_names_of_the_portal_folders_are_not_papers():
    s = read(HEAD + "The bidder shall upload the following documents in the Technical e-Bid:\ni. Fee details - Details of Bid processing fee and prescribed EMD\n"
             "ii. Eligibility details - Includes copies of required documents in PDF format\niii. Technical evaluation - Details of all documents needed for Technical evaluation as mentioned in this RFP\niv. Copy of drug licence")
    assert [p["id"] for p in s["papers"] if p["id"].startswith("list-")] == ["list-copy-of-drug-licence"] and s["lines"] == []


def test_papers_only_some_bidders_need_say_so():
    guarantee = "ANNEXURE-I\nFORM OF BANK GUARANTEE FOR EMD\nWe, ____________ Bank, hereby guarantee to pay the earnest money.\nSignature of the bank ____________\nSeal ____________\nDate ____________"
    jv = "ANNEXURE-II\nJOINT BIDDING AGREEMENT FOR JOINT VENTURE\nWe hereby undertake as members of the joint venture.\nSignature ____________\nSeal ____________\nDate ____________"
    ask = HEAD + "Bidders registered with NSIC or as MSE are exempted from EMD on submission of the valid certificate with the bid."
    c, items = items_of(ask, guarantee, jv)
    assert {items[k].state for k in ("annexure-i", "annexure-ii", "doc-udyam")} == {"check_need"}
    assert "bank guarantee" in items["annexure-i"].note and "joint venture" in items["annexure-ii"].note and "exemption" in items["doc-udyam"].note
    assert not any(k.startswith("missing") and k != "missing.doc-pan" or k.startswith("third_party") for k in c)
    _, items = items_of(ask, guarantee, jv, i=inputs(instruments=[emd(mode="bg")]))
    assert items["annexure-i"].state != "check_need"


# ── no paper is lost ─────────────────────────────────────────────────

def test_a_form_we_cannot_fill_is_listed_to_complete_by_hand():
    table = "PROFORMA - VII\nDETAILS OF VEHICLES OWNED BY THE BIDDER\nSr. No.\nType of vehicle\nRegistration number\nYear of make\nOwner\nRemarks\n1\n2\n3"
    c, items = items_of(HEAD + "The bidder shall submit details of vehicles in Proforma VII with the technical bid.", table)
    it = items["proforma-vii"]
    assert it.state == "needs_you" and "page 2" in it.note and not it.blocks and it.source["page"] == 2 and "missing.proforma-vii" in c
    # Nothing in the tender points at it: the user decides.
    c, items = items_of(HEAD, table)
    assert items["proforma-vii"].state == "check_need" and "missing.proforma-vii" not in c


def test_our_own_statement_names_the_tenders_form_we_could_not_copy():
    table = "PROFORMA - II\nDETAILS OF SIMILAR WORKS COMPLETED\nSr. No.\nName of the project\nName of the employer\nCost of the project\nDate of completion\n1\n2\n3"
    _, items = items_of(HEAD + "The bidder shall submit a list of similar works completed in Proforma II.", table)
    assert "proforma-ii" not in items and "Proforma - II" in items["similar_works"].note and "page 2" in items["similar_works"].note


@pytest.mark.parametrize("page", ["ANNEXURE A\nLIST OF APPROVED MAKES OF MATERIALS\n1. Cement: ACC, Ambuja\n2. Steel: SAIL, Tata\n3. Paint: Asian, Berger, Nerolac",
                                  "ANNEXURE H1\nBREAK UP SCHEDULE FOR PAYMENTS\nS. No.\nOn completion of item\nPercentage payable\n1\n2",
                                  "ANNEXURE-IX\nFORMAT FOR PROJECT PROGRESS STATUS\nProject name\nProgress till date\nRemarks\n"])
def test_an_annexure_that_is_no_form_for_the_bid_stays_out(page):
    _, items = items_of(HEAD, page)
    assert not any(k.startswith("annexure") for k in items)


def test_a_chapter_that_is_a_form_is_found():
    _, items = items_of(HEAD, "Chapter – 5\n\n  TECHNICAL BID\n\n1. Name of the Tenderer: ____________" + FILL, "Chapter – 12\n\nPREVIOUS SUPPLY ORDERS FORMAT\n\nName of the Firm: ____________" + FILL)
    names = {x.title.lower() for x in items.values() if x.kind == "form"}
    assert any("technical bid" in x for x in names) and any("previous supply orders" in x for x in names), names


def test_a_form_that_lists_the_other_forms_is_not_a_contents_page():
    forms = "\n".join(f"{n}\nForm {n}: Paper number {n}" for n in range(1, 16))
    _, items = items_of(HEAD + "The bidder shall submit Form 15 with the bid.", "Form 15: Bid Details\nThe following list is intended to help the tenderers in submitting offers which are complete.\nS.No.\nParticulars\nAttached Yes / No\n" + forms)
    assert "form-15" in items


def test_a_list_numbered_in_roman_without_dots_is_read_to_the_end():
    rows = ["Affidavit regarding correctness of certificates", "Copy of drug licence", "Form of bid", "Copy of PAN Card", "Affidavit for plant and machinery", "Reports on the financial standing",
            "Copy of explosives permit", "Affidavit on cash investment of 25 percent", "Authority to seek references from the bankers", "Deleted.", "Bids submitted but not finalized",
            "Self-attested copy of character certificate", "Preference for opening", "Copy of labour registration certificate", "Affidavit of not being an advocate", "Authorised address of the bidder on letter pad"]
    roman = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii", "xiii", "xiv", "xv", "xvi"]
    page = "Scanned copies of the following documents shall be uploaded on the website:\n" + "\n".join(f"{r} \n{x}\nNote:- In case of JV, each partner should submit separately." for r, x in zip(roman, rows))
    s = read(HEAD, page)
    said = " | ".join(p["title"] for p in s["papers"])
    for word in ("drug licence", "explosives", "cash investment", "references", "not finalized", "character", "labour registration", "advocate", "address"):
        assert word in said, (word, said)
    assert "Deleted" not in said


def test_the_ca_certificate_is_asked_beside_a_form_that_only_mentions_turnover():
    bid = "TECHNICAL BID\nANNEXURE-I\nDetails\nThe bidder must have turnover of Rs. 180 lakhs. Yes/No\nExperience of 3 years. Yes/No" + FILL
    _, items = items_of(HEAD + "Copy of Chartered Accountant certificate for the last three years in support of turnover is to be uploaded with the Technical Bid.", bid)
    assert "turnover" in items and "technical bid" in items["annexure-i"].title.lower()


# ── the price keeps to its own cover ─────────────────────────────────

def test_a_form_headed_financial_bid_goes_with_the_price():
    a = "FINANCIAL BID\nAnnexure – A\n(To be signed on Bidder's Letter Head and uploaded with Technical Bid)\nForm of Quotation" + FILL
    b = "Form of Bid for Part II of the Bid\nFinancial Part II of Bid\nThe Bidder shall fill in this form for Part II of Bid" + FILL
    c = "Form of Bid for Part I of the Bid\nTechnical Part\nPart II with the price will be opened later" + FILL
    _, items = items_of(HEAD, a)
    assert items["annexure-a"].cover == items["price-bid"].cover == 2
    _, items = items_of(HEAD, b, c)
    assert items["form-of-bid-for-part-ii-of-the-bid"].cover == 2 and items["form-of-bid-for-part-i-of-the-bid"].cover == 1


# ── what our letters say ─────────────────────────────────────────────

def test_the_declaration_states_the_period_the_tender_asks():
    _, items = items_of(HEAD + "The bidder shall submit a declaration that it has not been blacklisted or debarred by any Government department during the last five years.")
    assert "during the last 5 years" in text_of(items["non_blacklisting"])
    _, items = items_of(HEAD + "The bidder shall submit a declaration that it has not been blacklisted by any Government department. The bidder shall have done similar works in the last seven years.")
    assert "during the last" not in text_of(items["non_blacklisting"])


def test_an_affidavit_of_no_near_relative_is_made_and_left_to_the_user():
    _, items = items_of(HEAD + "Joint venture and consortium are not allowed. The bidder shall upload an affidavit that none of his near relatives is working in the department.")
    it = items["no_relative"]
    assert it.cover == 1 and "near relative" in text_of(it) and "only if it is true" in it.note and "jv" not in items


def test_validity_in_months_is_repeated_in_months():
    i = inputs()
    i.tender.summary_jsonb = {}
    _, items = items_of(HEAD + "The offer shall remain valid for six months from the last date for submission of tenders.", i=i)
    assert "six months from the last date of submission of bids" in text_of(items["cover_letter"])


def test_a_corrigendum_changes_the_validity():
    i = inputs()
    i.tender.summary_jsonb = {"bid_validity_days": 90}
    first = HEAD + "The bid shall remain valid for 90 days from the date of opening of bids."
    for said in ('CORRIGENDUM No. 1\nClause 14 of the NIT: For "90 days" read "120 days" as the period of bid validity.', "CORRIGENDUM No. 1\nThe bid validity shall be 120 days instead of 90 days."):
        _, items = items_of(first, i=i, corrigendum=[said])
        said = text_of(items["cover_letter"])
        assert "120" in said and "90 days" not in said, said
    _, items = items_of(first, i=i, corrigendum=["The bid validity is 120 days.", "The bid validity is 150 days."])
    assert "stipulated in the tender documents" in text_of(items["cover_letter"])


# ── the EMD ──────────────────────────────────────────────────────────

def item(text):
    return [N(text=text, lead="", context=text, doc_id="d1", page=1, detail=False, cite=lambda: {"doc_id": "d1", "page": 1, "quote": text})]


@pytest.mark.parametrize("text,part", [
    ("EMD may be given as a bank guarantee, which shall be valid for 45 days beyond the final bid validity period.", False),
    ("EMD may be given as a bank guarantee valid for at least 180 days.", False),
    ("EMD beyond Rs. 5 lakh may be given as a bank guarantee.", True),
    ("The balance of the EMD may be given as a bank guarantee.", True),
])
def test_a_period_is_not_a_part_of_the_emd(text, part):
    assert emd_payment.read(item(text))["part"] == (["bg"] if part else [])


HALF = "The bid shall remain valid for 120 days. Earnest money is Rs. 12,40,000/-. At least 50 per cent of the earnest money shall be in the form of demand draft and the balance may be in the form of bank guarantee. "


def test_the_emd_split_by_percentage_is_counted():
    def check(*rows, text=HALF):
        i = inputs(instruments=list(rows), files=[upload(item="emd", cover=1)])
        return run(i, read(HEAD + text, i=i))[0]
    far = date(2028, 1, 1)
    good = check(emd(amount_inr=620000), emd(mode="bg", amount_inr=620000, reference_no="B1", expires_on=far))
    assert "emd_mode" not in good and "emd_amount" not in good
    bad = check(emd(amount_inr=240000), emd(mode="bg", amount_inr=1000000, reference_no="B1", expires_on=far))
    assert bad["emd_mode"].severity == "blocker" and "6,20,000" in bad["emd_mode"].detail
    assert check(emd(mode="bg", expires_on=far))["emd_mode"].severity == "blocker"
    # CPWD: 50% or Rs. 20 lakh, whichever is less. A smaller cap lowers what must be paid in the other form.
    capped = check(emd(amount_inr=240000), emd(mode="bg", amount_inr=1000000, reference_no="B1", expires_on=far),
                   text=HALF.replace("50 per cent of the earnest money", "50% of the earnest money or Rs. 2 lakh, whichever is less,"))
    assert "emd_mode" not in capped


def test_an_emd_without_one_amount_is_still_in_the_file():
    i = inputs()
    i.tender.emd_inr = None
    c, items = items_of(HEAD + "Earnest money as shown against each work shall be deposited online and the receipt shall be uploaded with the technical bid.", i=i)
    assert items["emd"].state == "needs_you" and "amount" in items["emd"].note and c["emd"].severity == "warning"
    _, items = items_of(HEAD + "Earnest money deposit: NIL. No earnest money is required.", i=i)
    assert "emd" not in items


def test_a_plain_exemption_for_the_item_is_taken():
    i = inputs(facts=[fact("udyam_registration_no", "UDYAM-MH-12-0000001"), fact("msme_category", "Micro"), fact("msme_activity", "manufacturing")])
    i.tender.summary_jsonb = {"procurement_kind": "goods"}
    s = read("EMD of Rs. 12,40,000/- is to be deposited online. Micro and Small Enterprises holding valid Udyam registration for the tendered item are exempted from payment of EMD on uploading the Udyam certificate.", i=i)
    c, items = run(i, s, options={"mse_claim": True})
    assert c["emd"].severity == "ok" and "this item" in c["emd"].detail and any(x.id == "doc-udyam" for x in items)


# ── the lines left over ──────────────────────────────────────────────

@pytest.mark.parametrize("text,word", [
    ("The quoting party should give a certificate to the effect that the quoted prices are the minimum.", "minimum"),
    ("Bidders must submit duly stamped envelope with complete postal address for refund of EMD documents.", "envelope"),
    ("The printed literature and brochure giving full technical details should be included with the technical bid.", "brochure"),
])
def test_an_ask_in_other_words_is_listed(text, word):
    assert any(word in x["text"] for x in read(HEAD, text)["lines"])


@pytest.mark.parametrize("text", [
    "Note- In case of JV, each partner shall submit the above certificate separately.",
    "Failure to produce the required certificates shall make the bid non-responsive.",
    "Original documents must match the scanned copies submitted along with the bids online.",
    "The bidder must ensure the submission of all required documents for qualification.",
])
def test_a_rule_about_the_papers_is_not_a_paper(text):
    s = read(HEAD, "The bidder shall upload the following documents:\n1. Copy of PAN card\n2. " + text, text)
    assert s["lines"] == [] and not [p for p in s["papers"] if p["id"].startswith("list-")]


def test_what_happens_to_a_bidder_who_fails_is_no_ask():
    s = read(HEAD + "If the bidder fails to submit the certified copy of all uploaded documents within the time specified, he shall be blacklisted or debarred for one year.")
    assert "non_blacklisting" not in s["asked"]


def test_a_paper_for_one_case_only_is_not_a_must():
    _, items = items_of(HEAD + "In case work is executed for a private client the bidder shall upload TDS certificates for the payments received.")
    assert items["doc-form_26as"].state == "check_need"


def test_a_form_is_named_after_the_title_in_its_body():
    _, items = items_of(HEAD, "Annexure-V\nName of the Contractor/Firm/Agency.\n\nLIST OF VEHICLES\nS.No\nMake of vehicle ____________\nWe accept all terms and conditions." + FILL)
    assert "vehicles" in items["annexure-v"].title.lower()


def test_a_checklist_table_names_papers():
    s = read(HEAD, "S. No. Details Whether attached Page No.\n1. An undertaking on the letter head that the drivers have no criminal record\n2. Copy of PAN card\n")
    assert any(p["id"].startswith("list-") and "drivers" in p["title"].lower() for p in s["papers"])


def test_a_list_that_helps_the_bidder_submit_his_offer_is_read():
    s = read(HEAD, "The following list is intended to help the tenderers in submitting offer which are complete.\n1. Copy of PAN card\n2. Proof of functional branch office located in Delhi NCR\n3. Self-attested copy of the RFP\n")
    assert any("branch office" in x["text"].lower() for x in [*s["lines"], *({"text": p["title"]} for p in s["papers"])])


@pytest.mark.parametrize("text", [
    "Bidders shall submit offers that fully comply with the requirements of the bidding documents, including the drawings.",
    "Sl. No. Section Particulars Volume No. 1 2 3 4 1",
    "Drawings Volume IV",
])
def test_the_contents_of_the_bidding_documents_are_no_papers(text):
    s = read(HEAD, "CHECK LIST OF DOCUMENTS\nThe set of papers is as follows.\n\n" + text + "\n")
    assert s["lines"] == []


def test_forms_for_after_the_work_are_not_for_the_bid():
    _, items = items_of(HEAD, "Annexure-V\nFORMAT OF NO DEMAND CERTIFICATE\nWe have received all payments due to us under the contract. Name ________ Signature ________" + FILL)
    assert all(x.state == "after_award" for x in items.values() if "no demand" in x.title.lower())


# ── second set of real tenders ───────────────────────────────────────

def test_a_list_under_contents_of_the_proposal_is_read():
    s = read(HEAD, "(d) Content of the Proposal\nl. Cover A (Technical Proposal)\nThe bidders are requested to submit a detailed technical proposal.\n1. Bid document cost of Rs. 1,500 by demand draft\n2. Photocopy of PAN\n"
                   "3. Photocopy of GST, EPF, ESI and Labour Registration certificate\n4. Photocopy of the valid licence to engage in the business of private security agency\n")
    named = " ".join([*(p["title"] for p in s["papers"]), *(x["text"] for x in s["lines"])]).lower()
    assert "tender fee" in named and "security agency" in named and "labour" in named


def test_a_new_list_after_a_long_one_is_not_part_of_it():
    s = read(HEAD, "The technical cover shall contain the following documents:\ni. Copy of PAN card\nii. Copy of GST registration\niii. Bank solvency certificate\niv. Copy of drug licence\n",
             "Opening of Technical Proposal:\n(i) Technical proposals will be opened by the authority.\n(ii) Intending tenderers may remain present.\n(iii) Documents of the cover will be downloaded and handed over to the committee.\n"
             "(iv) Decrypted documents will be handed over.\n(v) Summary list of technically qualified tenderers will be uploaded online.\n(vi) During evaluation the committee may summon the tenderers and seek additional documents.\n")
    assert [p["id"] for p in s["papers"] if p["id"].startswith("list-")] == ["list-copy-of-drug-licence"]


def test_the_name_of_a_cover_is_not_a_paper():
    s = read(HEAD, "The technical proposal should contain scanned copies of the following in two covers:\n(a) Statutory Cover Containing the following documents:\n1) Copy of PAN card\n2) Copy of drug licence\n"
                   "3) Certificate(s) Certificate(s)\n4) Bidder should upload their documents from Original copy, uploading photo copy will not be accepted.\n")
    assert [p["id"] for p in s["papers"] if p["id"].startswith("list-")] == ["list-copy-of-drug-licence"]


def test_registrations_written_with_full_stops_are_known():
    s = read(HEAD, "The bidder shall upload the following documents:\n1. E.P.F.O. Registration certificate with paid challan\n2. E.S.I. Registration certificate with paid challan\n")
    assert {p["id"] for p in s["papers"]} == {"doc-pan", "doc-epf"} and s["lines"] == []


def test_a_form_with_a_title_in_small_letters_and_a_note_below_is_a_form():
    s = read(HEAD, "Bid-Security Declaration\n(To be submitted for EMD exemption)\nTo,\nThe Deputy General Manager\nI/We irrevocably declare as under. Name ____________ Signature of the bidder ____________" + FILL)
    assert any("security declaration" in f["title"].lower() for f in s["forms"])


def test_a_form_with_a_letter_and_a_number_is_one_form():
    from app.services.bidpack import lists

    assert lists.labels("Form T2") == lists.labels("Form - T2 – Profile") == {("form", "T2")}
    assert lists.labels("Form T4A, T4B & T4C - Relevant experience") == {("form", "T4A"), ("form", "T4B"), ("form", "T4C")}


def test_a_page_with_words_run_together_is_named_as_hard_to_read():
    good = "The security agency shall deploy trained guards at the hospital and keep a register of attendance for each shift. " * 6
    bad = good + "TheselectedsecurityaSencyisrequired tocommencethesecurityserviceinthe rrrr.-no, or.n.e t.'curity ourproposaldocument;andallthepapers " * 2
    s = read(HEAD, good, bad)
    assert [u["pages"] for u in s["unread"]] == ["3"]
