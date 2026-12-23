"""The lines of the tender we did not turn into a paper: nothing that asks for a paper is lost in silence."""
import pytest

from app.services.bidpack import files, pack, shield
from app.services.bidpack.annexures import DocPages
from tests.test_bidpack_shield import inputs, run, upload

HEAD = "NOTICE INVITING TENDER. The bidder shall upload copy of PAN card. "


def read(*pages, ocr=()):
    return pack.build_sources(inputs(), [DocPages("d1", "nit.pdf", list(pages), ocr_pages=set(ocr))])


@pytest.mark.parametrize("text,word", [
    ("The bidder shall furnish satisfactory evidence of authority of the person signing for a consortium with the bid.", "consortium"),
    ("The tenderer must submit an undertaking along with the bid for local content of the offered goods.", "local content"),
    ("Bidder shall enclose photographs of its office with the technical bid.", "photographs"),
    ("To become eligible, the bidders shall have to furnish an affidavit as under:- I/We undertake that the quarry is ours.", "affidavit"),
    ("निविदाकार को तकनीकी बोली के साथ खनन विभाग का अनापत्ति प्रमाण पत्र संलग्न करना अनिवार्य है।", "खनन"),
])
def test_a_line_that_asks_for_an_unknown_paper_is_in_the_pack_or_in_the_list(text, word):
    s = read(HEAD, text)
    said = [(x["text"], x["page"]) for x in s["lines"]] + [(p["title"] + (p["source"] or {}).get("quote", ""), 2) for p in s["papers"]]
    assert any(word in t and page == 2 for t, page in said), said


@pytest.mark.parametrize("text", [
    "The bidder shall upload copy of PAN card with the technical bid.",                                       # already a paper
    "The successful bidder shall submit a labour licence before the start of work.",                          # after the award
    "The contractor shall submit weekly progress reports to the Engineer-in-charge.",                         # during the work
    "The department shall furnish drawings to the contractor.",                                               # the department's part
    "The panel shall be totally enclosed and provided with a certificate holder.",                            # hardware
    "Bids shall be submitted online only.",
    "Earnest money in the form of a demand draft shall be submitted along with the bid.",                     # the fee has its own item
])
def test_lines_that_ask_for_nothing_new_are_not_listed(text):
    assert read(HEAD, text)["lines"] == []


def test_the_same_ask_is_listed_once_and_keeps_its_id_when_the_page_moves():
    ask = "Bidder shall enclose photographs of its office with the technical bid."
    a, b = read(HEAD, ask, ask)["lines"], read(HEAD, "Foreword.", ask.replace("office with", "office  with"))["lines"]
    assert [x["page"] for x in a] == [2] and [x["page"] for x in b] == [3] and a[0]["id"] == b[0]["id"]


def test_pages_we_could_not_read_well_are_named():
    s = read(HEAD, "Clear page read from a scan. The bidder must sign.", "", ocr=[2])
    assert [(x["filename"], x["pages"]) for x in s["unread"]] == [("nit.pdf", "2–3")]


def done(s, options=None):
    """The pack with every paper uploaded."""
    i = inputs()
    i.files = [upload(item=x.id, cover=x.cover) for x in run(i, s, options=options)[1] if x.state != "after_award"]
    return run(i, s, options=options)


ASK = "Bidder shall enclose photographs of its office with the technical bid."


def test_the_file_is_not_called_complete_while_lines_are_unread():
    s = read(HEAD, ASK, "", ocr=[3])
    line, scan = s["lines"][0]["id"], pack.unread_id(s)
    c, _ = done(s)
    assert "complete" not in c and {c["lines"].severity, c["unread_pages"].severity} == {"warning"}
    assert "page 2" in c["lines"].detail and "3" in c["unread_pages"].detail
    assert not pack.reviewed(s, {})
    c, _ = done(s, {"lines": {line: {"as": "not_needed"}}})
    assert "lines" not in c and "complete" not in c
    settled = {"lines": {line: {"as": "not_needed"}, scan: {"as": "read"}}}
    c, items = done(s, settled)
    assert "complete" in c and pack.reviewed(s, settled) and not any(x.id.startswith("line-") for x in items)


def test_a_line_added_as_a_paper_needs_a_file_and_stays_when_the_reader_changes():
    s = read(HEAD, ASK)
    line = s["lines"][0]
    options = {"lines": {line["id"]: {"as": "paper", **{k: line[k] for k in ("title", "text", "doc_id", "page")}}}}
    for src in (s, s | {"lines": []}):
        c, items = run(inputs(), src, options=options)
        it = next(x for x in items if x.id == f"line-{line['id']}")
        assert (it.kind, it.state, it.source["page"], it.source["quote"]) == ("paper", "needs_you", 2, line["text"]) and "hotographs" in it.title
        assert c[f"missing.line-{line['id']}"].severity == "blocker"
    c, _ = done(s, options)
    assert "complete" in c


def test_a_bid_file_made_before_the_list_existed_is_not_called_complete():
    s = read(HEAD)
    assert "complete" in done(s)[0]
    assert "complete" not in done({k: v for k, v in s.items() if k not in ("lines", "unread")})[0]


def test_the_to_do_page_says_the_lines_are_unread():
    s = read(HEAD, ASK)
    c, items = done(s)
    said = str(files.todo_paper(items, list(c.values()), "", "").blocks)
    assert "not turn into a paper" in said and "Nothing." not in said
