"""
"Ready to submit" may show only when nothing a bid is rejected for is still open: every such warning is settled by the
user, each has a way to be settled, and a price never lands in a cover that is opened early.
"""
import time
from datetime import datetime
from uuid import uuid4

import pytest

from app.services.bidpack import covers, files, lists, pack, price_leak, shield
from app.services.bidpack.annexures import DocPages
from app.services.bidpack.price_leak import find_leaks
from tests.test_bidpack_shield import emd, inputs, run, upload

TWO = "NOTICE INVITING TENDER. Two covers. Cover 1: Technical bid. Cover 2: Financial bid. The bidder shall upload copy of PAN card. "


def read(*pages, i=None, ocr=()):
    return pack.build_sources(i or inputs(), [DocPages("d1", "nit.pdf", list(pages), ocr_pages=set(ocr))])


def line(text, title="Paper"):
    return {"lines": {"x1": {"as": "paper", "title": title, "text": text, "doc_id": "d1", "page": 4}}}


def bid(text=TWO, options=None, **kw):
    """A bid with every paper uploaded and the price done, so that only what a test adds is open."""
    i = inputs(**kw)
    i.tender.emd_inr = kw.get("emd_inr")
    s = read(text, i=i)
    _, items = run(i, s, options=options)
    i.files = [upload(item=x.id, cover=x.cover) for x in items if x.state not in ("after_award", "check_need", "left_out") and x.id != "emd"]
    return i, s


def settle(checks, *ids):
    """What the user's "I have checked this" stores."""
    return {"checked": {k: {"mark": checks[k].mark} for k in (ids or [k for k, c in checks.items() if c.settle and c.holds])}}


def ready(c):
    return shield.ready(list(c.values()))


# ── The cover of a line the user adds ──

@pytest.mark.parametrize("text,cover", [
    ("The bidder shall submit the item wise rate break-up statement with the financial bid.", 2),
    ("The tenderer must submit rate analysis of major items.", 2),
    ("Bidders shall enclose the priced bill of quantities.", 2),
    ("The bidder shall submit a schedule of prices for spares.", 2),
    ("The undertaking on taxes shall be uploaded along with the price bid.", 2),
    ("The list shall be put in Cover 2.", 2),
    ("The GST undertaking shall be placed in the commercial offer.", 2),
    ("Bidder shall enclose photographs of its office with the technical bid.", 1),
    ("Un-priced copy of the BOQ must be attached with the technical bid.", 1),
    ("An undertaking that no price is shown shall be enclosed in Cover 1.", 1),
    ("The techno-commercial bid shall contain the signed drawings.", 1),
    ("Audited financial statements shall be submitted by the bidder.", 1),
    ("The bidder shall give a certificate that the quoted prices are the lowest offered to anyone.", 1),
    ("Detailed drawings of all items as per the bill of quantities shall be enclosed.", 1),
    ("Item wise cost break-up shall be given with the technical bid.", 2),   # a price is never put where it is opened early
])
def test_a_line_goes_to_the_cover_its_words_name(text, cover):
    s = read(TWO)
    _, items = run(inputs(), s, options=line(text, title=lists.heading(text)))
    assert next(x for x in items if x.id == "line-x1").cover == cover


def test_a_price_paper_from_the_tenders_own_list_is_not_put_in_the_technical_cover():
    s = read(TWO, "The bidder shall upload the following documents:\n1. Copy of PAN card\n2. Copy of GST registration certificate\n3. Statement of item wise offered rates\n4. Solvency certificate\n")
    _, items = run(inputs(), s)
    assert all(x.cover == 2 for x in items if "offered rates" in x.title)


# ── Unmarked prices ──

@pytest.mark.parametrize("text", [
    "Item 1 excavation 450 per cum", "Excavation in soil 450.50/cum", "Concrete M20 @ 5200 / cum", "Rate for item 3: 875", "Steel work 72 per kg", "Earthwork ४५० प्रति घन",
    "Labour 800 per day", "Item 4, 12500 per job",
    "1 Excavation cum 120.00 450.00 54000.00",
    "Excavation\ncum\n120\n450\n54000\n",
])
def test_a_number_with_a_unit_or_a_priced_row_is_at_least_a_doubt(text):
    assert find_leaks(text), text


@pytest.mark.parametrize("text", [
    "Concrete of 350 kg per cum shall be used", "Working hours 8 per day", "Labour is paid minimum wages of 612 per day", "Output of the batching plant is 30 cum per hour",
    "Speed 40 km per hour", "Site visit 2 per month", "Page 3 of 14", "Dated 12/04/2024", "Work completed 2021 2022 2023", "Length 120.00 m width 7.50 m", "Clause 4.2 per the tender",
])
def test_ordinary_numbers_are_not_a_doubt(text):
    assert find_leaks(text) == [], text


def test_an_unmarked_rate_in_an_upload_holds_the_badge_until_the_user_looks():
    i, s = bid()
    i.files[0].text_content = "Item 1 excavation 450 per cum"
    i.files[0].cover_no = 1
    c, _ = run(i, s)
    assert "450 per cum" in c["price_check"].detail and not ready(c)


# ── Held until settled ──

def test_everything_the_user_must_confirm_can_be_confirmed_and_then_the_bid_is_ready():
    i, s = bid()
    c, _ = run(i, s)
    assert not ready(c) and c["dsc"].holds
    done, _ = run(i, s, options=settle(c))
    assert ready(done), [x.title for x in done.values() if x.holds]
    assert "complete" in done


def test_an_emd_we_could_not_read_holds_until_a_proof_or_an_answer():
    text = TWO + "Earnest money deposit shall be paid online by the bidder along with the bid. "
    i, s = bid(text)
    c, _ = run(i, s)
    all_but = settle(c)
    del all_but["checked"]["emd"]
    c, _ = run(i, s, options=all_but)
    assert c["emd"].holds and not ready(c) and "complete" not in c
    said, _ = run(i, s, options=settle(c, "emd") | {"checked": {**all_but["checked"], "emd": {"mark": c["emd"].mark}}})
    assert ready(said) and "complete" not in said, "the user's word opens the badge, but the proof is still not in the file"
    out, _ = run(i, s, options=all_but | {"left_out": {"emd": ""}})
    assert ready(out)
    i.files.append(upload(item="emd", cover=1))
    proof, _ = run(i, s, options=all_but)
    assert ready(proof) and "complete" in proof


def test_an_exemption_from_an_emd_we_could_not_read_is_still_checked():
    i, s = bid(TWO + "Earnest money deposit shall be paid online by the bidder along with the bid. ")
    c, items = run(i, s, options={"mse_claim": True})
    assert any(x.id == "emd" for x in items) and c["emd_exemption"].severity == "blocker" and not ready(c)


def test_a_paper_that_may_be_needed_holds_until_the_user_says():
    i, s = bid(TWO + "Bidders must have valid EPF registration. ")
    c, items = run(i, s)
    unsure = [x.id for x in items if x.state == "check_need"]
    assert unsure
    acks = settle(c)
    c, _ = run(i, s, options=acks)
    assert not ready(c) and "complete" not in c and c[f"unsure.{unsure[0]}"].holds
    no, _ = run(i, s, options=acks | {"left_out": {k: "" for k in unsure}})
    assert ready(no) and "complete" in no
    yes, _ = run(i, s, options=acks | {"needed": {k: True for k in unsure}})
    assert not ready(yes), "needed, and not uploaded"


def test_an_answer_is_asked_again_when_what_was_checked_changes():
    i, s = bid()
    i.files[0].text_content = "Item 1 excavation 450 per cum"
    i.files[0].cover_no = 1
    options = settle(run(i, s)[0])
    assert ready(run(i, s, options=options)[0])
    i.files[0].text_content += "\nItem 2 filling 90 per cum"
    c, _ = run(i, s, options=options)
    assert c["price_check"].holds and not ready(c)


def test_a_blocker_cannot_be_waved_away():
    i, s = bid()
    c, _ = run(i, s, options={"checked": {"stale": {"mark": "x"}}}, stale=["The tender changed"])
    assert c["stale"].severity == "blocker" and not c["stale"].settle and not ready(c)


def test_every_held_warning_can_be_settled_and_papers_to_sign_hold():
    text = TWO + "The bidder shall submit a covering letter and an affidavit that it is not blacklisted. Earnest money deposit shall be paid. "
    i = inputs(verdict="NOT_ELIGIBLE", instruments=[emd()])
    s = read(text, i=i)
    i.tender.closing_at = None
    c, _ = run(i, s)
    held = [x for x in c.values() if x.holds]
    assert {"deadline", "not_eligible", "dsc"} <= {x.id for x in held}
    assert all(x.settle or x.id in ("lines", "unread_pages") or x.id.startswith("unsure.") for x in held), "nobody gets stuck"
    assert {x.id for x in c.values() if x.severity == "warning" and not x.holds} <= {"read_drafts", "left_out"}
    sign = next(x for x in shield._signing([pack.Item("a", "standard", "Letter", 1, pack.READY, blocks=[{"t": "p", "runs": [{"x": "We bid."}]}])]) if x.id == "sign")
    assert sign.holds is None, "only a note is made with holds=False"


def test_covers_we_only_assumed_hold():
    i, s = bid("NOTICE INVITING TENDER. The bidder shall upload copy of PAN card. ")
    assert s["covers"]["assumed"]
    c, _ = run(i, s)
    assert c["covers"].holds and "covers" not in run(*bid())[0]


def test_the_to_do_page_leaves_out_what_the_user_has_checked():
    i, s = bid()
    c, _ = run(i, s)
    assert "digital signature" in str(files.todo_paper([], list(c.values()), "", "").blocks)
    c, _ = run(i, s, options=settle(c))
    assert "digital signature" not in str(files.todo_paper([], list(c.values()), "", "").blocks)


# ── Speed ──

RUNS = {"digits": "1" * 12000, "mixed digits": "8374651290" * 1200, "spaces": " " * 12000, "lines": "\n" * 12000, "ones": "1 " * 6000, "dots": "." * 12000, "dashes": "-" * 12000, "tabs": "\t" * 12000, "letters": "a" * 12000}


@pytest.mark.parametrize("run_of", RUNS)
def test_long_runs_are_read_at_once(run_of):
    text = "Item 1 excavation Rs. 450 per cum. EMD " + RUNS[run_of] + " above. The bidder shall submit a copy of PAN card with the bid."
    for rx, s in ((price_leak._PERCENT, text), (price_leak._REBATE, text)):
        t = time.perf_counter()
        list(rx.finditer(s))
        assert time.perf_counter() - t < 0.2, rx.pattern[:40]
    t = time.perf_counter()
    assert find_leaks(text)
    assert time.perf_counter() - t < 0.5
    t = time.perf_counter()
    s = read(TWO + text, "ANNEXURE-I\nUndertaking " + RUNS[run_of] + " 12\nWe agree.\nName: ____")
    pack.assemble(inputs(), s, {}, {}, {})
    assert time.perf_counter() - t < 2


def test_an_upload_is_scanned_once(monkeypatch):
    i, s = bid()
    i.files[0].cover_no, i.files[0].text_content = 1, f"Item {uuid4()} excavation 450 per cum"
    calls = []
    real = price_leak.find_leaks
    monkeypatch.setattr(price_leak, "find_leaks", lambda *a, **k: calls.append(1) or real(*a, **k))
    first, _ = run(i, s)
    n = len(calls)
    again, _ = run(i, s)
    assert n and len(calls) == n and again["price_check"].detail == first["price_check"].detail
    i.files[0].text_content += " Total Rs. 9,00,000"
    run(i, s)
    assert len(calls) == n + 1
    i.tender.estimated_value_inr = 900000       # another known amount: what is explained can change
    run(i, s)
    assert len(calls) > n + 1


def test_the_closing_time_note_does_not_hold():
    c, _ = run(inputs(closing_at=datetime(2026, 12, 23, 20)), read(TWO))
    assert c["deadline"].severity == "warning" and not c["deadline"].holds
    assert covers.cover_for([{"no": 1, "kinds": ["technical"]}], "financial") == 1
