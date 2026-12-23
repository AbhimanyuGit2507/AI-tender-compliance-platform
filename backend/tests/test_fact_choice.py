"""Which date is the deadline and which amount is this tender's. A blank that says "check" beats a wrong value."""
import pytest

from app.services.ingestion import IngestionEngine, TenderFacts
from app.services.nit_facts import find_facts

SCHEDULE = ("Bid Submission End Date 16-Jan-2027 06:00 PM\nDocument Download / Sale End Date 20-Jan-2027 05:00 PM\n"
            "Bid Opening Date 22-Jan-2027 11:00 AM\nPre Bid Meeting Date 05-Jan-2027 11:00 AM")


def settle(page, quote, **facts):
    key = {"closing_at": "closing_at", "emd_inr": "emd", "estimated_value_inr": "estimated_value"}[next(iter(facts))]
    f = TenderFacts(title="T", citations={key: {"page_number": 1, "source_snippet": quote}}, **facts)
    IngestionEngine.reconcile_facts(None, f, [page])
    return f


@pytest.mark.parametrize("quote,at", [
    ("Document Download / Sale End Date 20-Jan-2027 05:00 PM", "2027-01-20T17:00:00"),
    ("Bid Opening Date 22-Jan-2027 11:00 AM", "2027-01-22T11:00:00"),
    ("Pre Bid Meeting Date 05-Jan-2027 11:00 AM", "2027-01-05T11:00:00"),
])
def test_a_date_with_another_label_is_never_the_deadline(quote, at):
    f = settle(SCHEDULE, quote, closing_at=at)
    assert f.closing_at == "2027-01-16T18:00:00" and "Submission End Date" in f.citations["closing_at"]["source_snippet"]


@pytest.mark.parametrize("line", [
    "Last date for sale of tender forms: 20-01-2027 17:00", "Last date of submission of queries on the bid 20.01.2027",
    "Hard copy of the bid shall be submitted by 20.01.2027", "Bids shall remain valid upto 20.01.2027",
    "Site visit by intending tenderers 20.01.2027", "निविदा प्रपत्र विक्रय की अंतिम तिथि 20.01.2027", "The programme of 20.01.2027 stands",
])
def test_without_a_deadline_in_the_notice_a_misread_date_is_left_blank_with_a_note(line):
    f = settle(line, line, closing_at="2027-01-20T00:00:00")
    assert f.closing_at is None and "closing_at" in f.unverified_facts and "20 Jan 2027" in f.fact_notes["closing_at"]
    assert "closing_at" not in f.citations


def test_the_opening_time_is_not_the_closing_time():
    page = ("Tenders received upto 1.00 PM on 15-01-2027 and will be opened same day at 3.00 PM. "
            "Due date of tender 15-01-2027 opening time 3.00 PM")
    f = settle(page, "Tenders received upto 1.00 PM on 15-01-2027", closing_at="2027-01-15T13:00:00")
    assert f.closing_at == "2027-01-15T13:00:00" and f.fact_notes == {}


def test_two_times_on_the_last_day_keep_the_earlier_and_say_so():
    page = "Last date of submission of bids: 15.01.2027 at 5 PM.\nThe bids must be submitted by 3 PM on 15.01.2027."
    f = settle(page, "Last date of submission of bids: 15.01.2027 at 5 PM", closing_at="2027-01-15T17:00:00")
    assert f.closing_at == "2027-01-15T15:00:00"
    assert "15:00 and 17:00" in f.fact_notes["closing_at"] and "submitted by 3 PM" in f.citations["closing_at"]["source_snippet"]


def test_two_last_dates_are_listed_not_chosen():
    page = "Bid submission last date 15.01.2027 15:00\n\nThe tender must be submitted on or before 18.01.2027 15:00"
    f = settle(page, "Bid submission last date 15.01.2027 15:00", closing_at="2027-01-15T15:00:00")
    assert f.closing_at is None and "15 Jan 2027, 18 Jan 2027" in f.fact_notes["closing_at"]


@pytest.mark.parametrize("text,emd,several", [
    ("Earnest Money Deposit: Rs. 5,00,000 by Demand Draft and Rs. 7,50,000 by Bank Guarantee (Total Rs. 12,50,000)", 1250000, None),
    ("Bid security: Rs. 3,00,000 (DD) and Rs. 9,00,000 (Bank Guarantee)", None, [300000, 900000]),
    ("Bid security of ₹ 12 lakh in all, of which ₹ 2 lakh in cash and ₹ 10 lakh as FDR", 1200000, None),
    ("EMD Rs. 2,00,000 to be paid as Rs. 50,000 online and remaining Rs. 1,50,000 through BG", 200000, None),
    ("Tenders for works costing up to Rs. 50 lakh carry an EMD of Rs. 50,000 and above Rs. 50 lakh EMD is 1%.\n"
     "For this work estimated cost is Rs. 78.00 lakh and EMD is Rs. 78,000.", 78000, None),
    ("Contracts valued above Rs. 1 crore need bid security of Rs. 2,00,000; contracts below that need Rs. 50,000. "
     "Bid security for the present contract: Rs. 1,40,000", 140000, None),
    ("Works costing more than Rs. 2 crore attract earnest money of Rs. 4,00,000.", None, None),
    ("Group A: EMD Rs. 50,000. Group B: EMD Rs. 90,000. Bidder to quote group wise.", None, [50000, 90000]),
    ("EMD: Lot-1: Rs. 40,000/-\nLot-2: Rs. 65,000/-\nLot-3: Rs. 1,10,000/-", None, [40000, 65000, 110000]),
    ("EMD for Lot-1 Rs. 40,000, Lot-2 Rs. 65,000. Total EMD for all lots Rs. 1,05,000", 105000, None),
    ("S.No | Work | Estimated Cost | EMD\n1 | Road A | Rs. 50,00,000 | Rs. 1,00,000\n2 | Road B | Rs. 80,00,000 | Rs. 1,60,000", None, [100000, 160000]),
    ("Earnest Money: General contractor Rs. 2,12,000/-; SC/ST contractors Rs. 1,06,000/-", 212000, None),
    ("बयाना राशि: सामान्य ठेकेदार ₹ 50,000, अनुसूचित जाति ₹ 25,000", 50000, None),
    ("EMD Rs. 1.73 lakh.\nEstimated Cost Rs. 86.42 lakh\n\nEarnest Money: Rs. 1,72,846", 172846, None),
])
def test_the_emd_of_this_tender_or_a_list(text, emd, several):
    f = find_facts([text])
    assert (f.emd_inr and f.emd_inr.value, f.several.get("emd")) == (emd, several)


def test_rival_amounts_are_blank_with_a_note_whatever_the_ai_chose():
    page = "Group A: EMD Rs. 50,000. Group B: EMD Rs. 90,000."
    f = settle(page, "Group A: EMD Rs. 50,000", emd_inr=50000)
    assert f.emd_inr is None and "₹50,000, ₹90,000" in f.fact_notes["emd"] and "emd" not in f.citations


@pytest.mark.parametrize("page,quote,emd,noted", [
    ("Security Deposit: Rs. 5,00,000", "Security Deposit: Rs. 5,00,000", None, True),        # another deposit
    ("Works above Rs. 50 lakh need EMD of Rs. 4,00,000.", "need EMD of Rs. 4,00,000", None, True),  # a general rule
    ("Interest free money to accompany the bid Rs. 4,00,000", "Interest free money to accompany the bid Rs. 4,00,000", 400000, True),
    ("Security Deposit: Rs. 5,00,000. EMD: Rs. 1,00,000", "Security Deposit: Rs. 5,00,000", 100000, False),
])
def test_an_amount_must_be_called_emd(page, quote, emd, noted):
    f = settle(page, quote, emd_inr=emd if emd == 400000 else 400000 if "4,00,000" in page else 500000)
    assert f.emd_inr == emd and ("emd" in f.fact_notes) is noted


@pytest.mark.parametrize("line,fee,shown", [
    ("Tender Fee: Rs. 2,000 + 18% GST = Rs. 2,360/-", 2360, "₹2,360 (₹2,000 + 18% GST)"),
    ("Cost of tender document: Rs. 2,000/- plus GST @ 18% (Total Rs. 2,360)", 2360, "₹2,360 (₹2,000 + 18% GST)"),
    ("Tender fee Rs. 2,000/- + 18% GST", 2000, "₹2,000 + 18% GST"),
    ("Tender Fee: Rs. 2,000 + 18% GST = Rs. 9,360/-", None, None),  # a sum that does not come out is not a total
])
@pytest.mark.parametrize("ai", [None, 2000, 2360])
def test_the_tender_fee_with_gst(line, fee, shown, ai):
    f = TenderFacts(title="T", tender_fee_inr=ai, citations={"tender_fee": {"page_number": 1, "source_snippet": line}} if ai else {})
    IngestionEngine.reconcile_facts(None, f, [line])
    if fee:
        assert (f.tender_fee_inr, f.tender_fee_display) == (fee, shown) or (ai == 2360 and "2,360" not in line)
    else:
        assert f.tender_fee_inr in (None, 2000) and "GST" not in (f.tender_fee_display or "")
