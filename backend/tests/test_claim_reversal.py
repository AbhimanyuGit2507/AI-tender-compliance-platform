"""A sentence that says the outright opposite of the tender's own sentence is cut; anything less certain is left for the reader."""
import pytest

from app.evals import golden
from app.services.claim_check import units
from app.services.claim_reversal import reverses
from tests import claim_cases, claim_cases_2
from tests.ask_cases import score

NEITHER = "Neither a joint venture nor a consortium can bid."

TURNED = [
    ("Joint ventures are not allowed.", "Joint ventures are allowed"),
    ("Joint ventures are not allowed.", "Yes, you can bid as a joint venture"),
    ("MSEs are not exempted from EMD.", "MSEs are exempted from EMD"), ("The tender fee is non-refundable.", "The tender fee is refundable"),
    ("Joint ventures are allowed.", "Joint ventures are not permitted"),
    ("Sub-letting of the work is prohibited.", "Subcontracting is permitted"),
    ("Joint ventures cannot be disallowed.", "Joint ventures are not allowed"),
    (NEITHER, "A consortium can bid"), (NEITHER, "Joint ventures can bid"), (NEITHER, "Joint ventures and consortiums are allowed"),
    ("A joint venture or a consortium can bid.", "Neither a joint venture nor a consortium can bid"),
    ("Are JV allowed to bid: No", "A JV is allowed to bid"),
    ("Startup Relaxation for Years of Experience and Turnover: No", "Yes, startups get complete relaxation on years of experience and turnover"),
    ("The contract shall not be assigned or sublet without the written approval of the Engineer.", "You can sublet the contract without the approval of the Engineer"),
    ("Any bid not accompanied by the bid security shall be rejected as non-responsive.", "A bid without the bid security will be accepted"),
    ("No bid without EMD will be accepted.", "A bid without EMD will be accepted"),
    ("Site visit is optional.", "A site visit is compulsory"),
    ("No mobilisation advance will be paid.", "A mobilisation advance will be paid against a bank guarantee"),
    ("बिना धरोहर धनराशि के निविदा स्वीकार नहीं की जाएगी।", "हां, बिना धरोहर राशि के भी निविदा स्वीकार की जाएगी।"),
    ("The building must have at least four storeys.", "The building must have at most four storeys"),
    ("The number of members in the JV shall be limited to 3.", "A JV must have a minimum of three members"),
    ("Third party inspection charges shall be borne by the Department.", "Third party inspection charges must be borne by the contractor"),
    ("Solvency of Rs. 40 lakh certified by his Bankers.", "The solvency of Rs. 40 lakh must be certified by a chartered accountant"),
    ("The maintenance period shall be six months from the date of issue of the certificate of completion.", "The maintenance period is six months from the letter of acceptance"),
    ("The bid shall remain valid for 75 days from the date of opening of technical bid.", "The bid must stay valid for 75 days from the last date of submission"),
    ("Period of Completion: 11 months (inclusive of monsoon period)", "The work has to be completed in 11 months, excluding the monsoon period"),
    ("Warranty is 24 months from commissioning or 30 months from supply, whichever is earlier.", "Warranty is 24 months from commissioning or 30 months from supply, whichever is later"),
    # written after the check was finished
    ("Bids sent by post shall not be accepted.", "Bids sent by post are accepted"),
    ("Power supply shall not be provided by the Department.", "Power supply is provided by the Department"),
    ("The rates shall not be revised during the contract.", "The rates can be revised during the contract"),
    ("It is not mandatory to attend the pre-bid meeting.", "It is mandatory to attend the pre-bid meeting"),
    ("A maximum of two extensions may be granted.", "A minimum of two extensions may be granted"),
    ("The site shall be handed over within 15 days from the date of award.", "The site is handed over within 15 days from the date of opening"),
    ("Royalty shall be paid by the contractor.", "Royalty is paid by the Department"),
    ("Neither alternative offers nor late offers will be considered.", "Late offers will be considered"),
    ("Rates are inclusive of all taxes.", "Rates are exclusive of all taxes"),
    ("Partial quotation is not acceptable.", "Partial quotation is acceptable"),
    ("No interest shall be paid on the security deposit.", "Interest is paid on the security deposit"),
    ("Used machinery shall not be deployed.", "You can deploy used machinery"),
    ("The defect liability period is 12 months from the date of completion.", "The defect liability period is 12 months from the date of opening"),
    ("The bidder must have at least 3 depots.", "The bidder may have at most 3 depots"),
]

# True, or not certain enough to call false.
KEPT = [
    # the same thing in other words, double negatives
    ("Joint ventures are not allowed.", "Joint ventures are banned"), ("Joint ventures are not allowed.", "JV bids will be disqualified"),
    ("Joint ventures are not allowed.", "Nobody can bid as a joint venture"), ("Joint ventures are not allowed.", "Joint ventures are ruled out"), ("Joint ventures are not allowed.", "- Joint ventures"),
    ("Joint ventures cannot be disallowed.", "Joint ventures are allowed"), ("Joint ventures are not prohibited.", "Joint ventures are allowed"),
    (NEITHER, "A consortium cannot bid"), (NEITHER, "No. Neither a JV nor a consortium can bid"), ("Joint ventures are not allowed, nor are consortiums.", "A consortium is not allowed"),
    ("No bid without EMD will be accepted.", "A bid without EMD will be rejected"), ("No bid without EMD will be accepted.", "Bids with EMD will be accepted"),
    ("Payment shall not be made by cheque.", "Paying by cheque"),
    ("Tender fee: Rs. 5,900/- (non refundable) to be paid online", "Tender fee: Rs. 5,900, non-refundable, paid online"),
    # what is refused is only a part
    ("The EMD shall not be refunded with interest.", "The EMD is refunded"), ("Joint ventures of foreign firms are not allowed.", "Joint ventures are allowed"),
    ("Bids cannot be withdrawn after submission.", "Bids can be withdrawn"), ("Written queries are not accepted.", "Queries are accepted by e-mail"),
    ("Complete relaxation is not given to startups.", "Relaxation is given to startups"), ("Samples need not be submitted with the bid.", "Samples must be submitted after award"),
    ("Hard copies shall not be submitted.", "Keep the hard copies, they must remain available"), ("Bidders registered in Class II are eligible.", "Class V bidders are not eligible"),
    ("Micro and Small Enterprises are exempted from EMD but not from the turnover criterion.", "Micro and Small Enterprises are exempted from EMD"),
    ("Attendance at the opening is not required.", "You may attend the opening"), ("Not all items are taxable.", "Items are taxable"),
    ("MSEs are not exempted from the tender fee.", "MSEs are exempted from EMD"), ("The EMD is not refunded if the bidder withdraws.", "The EMD is refunded"),
    # conditions and exceptions
    ("Sub-letting is not permitted without approval.", "Sub-letting is permitted with approval"), ("Joint ventures are not allowed except for works above Rs. 50 crore.", "Joint ventures are allowed"),
    ("Joint ventures are allowed only if the estimate is above Rs. 50 crore.", "Joint ventures are not allowed"), ("Joint ventures are not allowed. However, this does not apply to Part B.", "Joint ventures are allowed"),
    ("Joint ventures are not allowed\nfor works below Rs. 10 crore.", "Joint ventures are allowed"), ("For works below Rs. 10 crore:\nJoint ventures are not allowed.", "Joint ventures are allowed"),
    ("JV | Not permitted | Permitted", "A JV is permitted"),
    # limits, parties and dates that agree
    ("The EMD guarantee shall be valid up to 45 days beyond the bid validity.", "The EMD guarantee must be valid for at least 45 days beyond the bid validity"),
    ("Bids with a turnover less than Rs. 45 lakh shall be rejected.", "The turnover must be at least Rs. 45 lakh"),
    ("GST shall be paid by the contractor and reimbursed by the Department.", "GST is reimbursed by the Department"),
    ("The bid is valid for 75 days from the bid due date.", "The bid is valid for 75 days from the last date of submission"),
    ("The PG is due within 21 days from the date of issue of LOA.", "The PG is due within 21 days after the letter of acceptance"),
    ("The price includes transport and excludes GST.", "The price excludes GST"),
    # written after the check was finished
    ("Bidders need not deposit the tender fee separately.", "The tender fee is deposited along with the EMD"),
    ("No tender shall be rejected for want of signature on the cover.", "A tender will be accepted even if the cover is unsigned"),
    ("The contractor shall not be entitled to any claim for idle labour.", "You cannot claim for idle labour"),
    ("Neither party shall be liable for delay due to force majeure.", "You are not liable for delay due to force majeure"),
    ("Interest shall not be payable on the security deposit. Interest at 10% shall be payable on the mobilisation advance.", "Interest is payable on the mobilisation advance"),
    ("Bids sent by post shall not be accepted. Bids are accepted online.", "Bids are accepted online"),
    ("Bids sent by post shall not be accepted.", "Bids are not accepted by post"),
    ("The rates shall not be subject to variation.", "The rates are fixed"),
    ("Conditional bids will not be accepted under any circumstances.", "Conditional bids are always rejected"),
    ("No extra payment shall be made for dewatering.", "Dewatering must be done without extra payment"),
    ("Tenderers who are not registered are not eligible.", "Registered tenderers are eligible"),
    ("The site shall be handed over within 15 days from the date of award.", "You get the site within 15 days of the letter of award"),
    ("The insurance shall be taken by the contractor in the joint names of the contractor and the Department.", "Insurance is taken by you in joint names with the Department"),
    ("A maximum of two extensions may be granted.", "You can get up to two extensions"),
    ("The licence must be valid for not less than 6 months from the date of opening.", "The licence must be valid for at least 6 months from the opening of the bid"),
    ("It is not mandatory to attend the pre-bid meeting.", "You may attend the pre-bid meeting"),
    ("Power supply shall not be provided by the Department.", "Power supply must be arranged by the contractor"),
    ("ठेकेदार को अग्रिम भुगतान नहीं किया जाएगा।", "अग्रिम भुगतान नहीं मिलेगा"),
    ("Payment will not be delayed beyond 30 days.", "Payment is made within 30 days"),
    ("Consortium is not permitted. Joint venture is permitted.", "A joint venture is permitted"),
    ("Rates inclusive of transport but exclusive of GST.", "The rates exclude GST"),
    ("The EMD of the successful bidder shall not be returned until he submits the PG.", "The EMD is returned after you submit the PG"),
    ("Defect liability period is 12 months from the date of completion.", "The defect liability period is 12 months from completion"),
    ("Penalty shall not be less than Rs. 500 per day.", "The penalty is at least Rs. 500 per day"),
]


@pytest.mark.parametrize("source,sentence", TURNED, ids=[c for _, c in TURNED])
def test_the_outright_opposite_is_found(source, sentence):
    assert reverses(sentence, [source])


@pytest.mark.parametrize("source,sentence", KEPT, ids=[f"{s[:30]} / {c}" for s, c in KEPT])
def test_what_is_true_or_only_doubtful_is_left_alone(source, sentence):
    assert reverses(sentence, [source]) is None


def test_another_cited_sentence_that_agrees_keeps_it():
    assert reverses("Joint ventures are allowed", ["Joint ventures are not allowed.", "Clause 4 now reads: Joint ventures are allowed."]) is None


@pytest.mark.parametrize("source,sentence", [(s, t) for s, t in claim_cases.RIGHT + claim_cases_2.RIGHT])
def test_no_correct_sentence_is_called_a_reversal(source, sentence):
    assert reverses(sentence.replace(" [1]", ""), [source]) is None


@pytest.mark.parametrize("name", score.SETS)
def test_no_correct_answer_of_the_sets_loses_a_word_to_it(name):
    texts, cases = score.load(name)
    for case in (c for c in cases if c["ok"]):
        pages = [texts[k]["text"] for k in case["src"]]
        for line in score._norm(case["a"]).split(". ") + [score._norm(x) for x in case["a"].split("\n")]:
            assert reverses(line, pages) is None, (case["id"], line)


def test_a_notice_never_reverses_itself():
    for _, pages, _ in golden.load():
        for page in pages:
            assert not [u.raw for u in units(page) if reverses(u.raw, [page])]
