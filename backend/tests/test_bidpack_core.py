"""Annexure finder, covers, tender rules, filling and rendering, on a made-up works tender."""
import io
import zipfile

import pymupdf
import pytest
from docx import Document

from app.services.bidpack import annexures as ax
from app.services.bidpack import render_docx, render_pdf, rules
from app.services.bidpack.blocks import blanks_in, blocks_text, from_markdown, iter_runs
from app.services.bidpack.covers import cover_for, find_covers
from app.services.bidpack.fields import Profile, match_cue
from app.services.bidpack.fill import Filler
from app.services.bidpack.narratives import check_standards, without_prices
from tests.bidpack_fixtures import HINDI_PAGES, TENDER_NO, WORK, page_texts, tender_pdf


@pytest.fixture(scope="module")
def tender():
    pdf = tender_pdf()
    doc = ax.DocPages("d1", "nit.pdf", page_texts(pdf), pdf)
    found = ax.find_annexures([doc])
    ax.copy_forms(found, [doc])
    return doc, {a.id: a for a in found}


def profile():
    return Profile(values={"company_name": "Shree Balaji Infra Pvt Ltd", "pan": "AABCS1234K", "signatory_name": "Ramesh Patil"},
                   turnovers=[{"year": 2026, "value": "98000000"}, {"year": 2025, "value": "81000000"}],
                   projects=[{"id": "p1", "name": "Ring road", "client": "ZP Nagpur", "value": "45000000", "year": 2023}])


def fill(a, answers=None, **kw):
    p = profile()
    return Filler(a.id, {**p.values, "tender_ref": TENDER_NO, "tender_title": WORK}, answers or {}, p, third=ax.third_party(a), **kw).fill(a.blocks, a.title)


# ── finding ──

@pytest.mark.parametrize("text", [
    "A bidder shall submit only one bid in the same tendering process. A tenderer who submits more will be rejected.",
    "Each bidder shall submit only one bid for one package.", "Bids are invited on single stage bidding, as below.",
    "Single cover system. The technical bid shall be opened first and the price bid of qualified bidders later.",
    "One packet system applies to small works. This tender: two packet system.",
])
def test_the_price_never_joins_the_technical_papers_on_a_doubtful_reading(text):
    found = find_covers([ax.DocPages("d", "n", [text])], "Single Cover L1")
    assert cover_for(found["covers"], "financial") != cover_for(found["covers"], "technical")


def test_only_the_price_cover_takes_the_price():
    text = "Envelope 1: Technical bid with EMD. No price or financial detail here.\nEnvelope 2: Financial bid\n"
    covers = find_covers([ax.DocPages("d", "n", [text])])["covers"]
    assert [c["folder"] for c in covers] == ["01_Technical", "02_Financial"] and cover_for(covers, "financial") == 2


def test_a_tender_that_says_one_cover_has_one():
    for text in ("Single cover system", "Number of covers: 1", "The bid shall be submitted under single bid system in GeM."):
        assert len(find_covers([ax.DocPages("d", "n", [text])])["covers"]) == 1, text


def test_finds_every_form_once_with_its_pages(tender):
    _, found = tender
    assert {k: (a.page_start, a.page_end) for k, a in found.items()} == {
        "annexure-i": (4, 4), "annexure-ii": (5, 5), "annexure-iii": (6, 6), "annexure-iv": (7, 7), "annexure-v": (8, 8)}
    assert found["annexure-iii"].name == "Annexure-III – Details of Similar Works Completed During Last Seven Years"
    assert all(a.fillable and not a.check_original for a in found.values())


def test_contents_lines_and_mentions_in_sentences_are_not_forms():
    text = ("Contents\nAnnexure-I Tender Acceptance Letter ........ 4\nThe bidder shall submit the undertaking as per\nAnnexure-II of this document, duly signed.\n"
            "Annexure-III shall be signed by the bidder. Signature ____ seal ____ name ____")
    assert ax.find_annexures([ax.DocPages("d", "n.pdf", [text])]) == []


def test_running_title_on_the_next_page_continues_the_same_form():
    a = "ANNEXURE-B\nBIO DATA OF ENGINEERS\nName of the bidder: ______\nSignature ______\nDesignation ______"
    b = "ANNEXURE-B (Contd.)\nQualification: ______\nExperience: ______\nSeal and signature"
    found = ax.find_annexures([ax.DocPages("d", "n.pdf", [a, b])])
    assert [(x.id, x.page_start, x.page_end) for x in found] == [("annexure-b", 1, 2)]


def test_corrigendum_version_replaces_the_original():
    page = "FORM T-1\nDECLARATION\nWe, M/s ______ hereby declare {} Signature ______ Seal ______"
    found = ax.find_annexures([ax.DocPages("a", "nit.pdf", [page.format("old words.")]), ax.DocPages("b", "corr.pdf", [page.format("new words.")], is_corrigendum=True)])
    assert len(found) == 1 and "new words" in found[0].text and found[0].doc_id == "b"


def test_hindi_forms():
    found = ax.find_annexures([ax.DocPages("h", "h.pdf", HINDI_PAGES)])
    assert [(a.id, a.page_start, a.title) for a in found] == [("prapatra-6", 2, "घोषणा पत्र"), ("parishisht-1eh", 3, "कार्य अनुभव का विवरण")] or \
        [a.page_start for a in found] == [2, 3]
    assert all(a.id.isascii() for a in found)


def test_what_kind_of_paper_it_is(tender):
    _, f = tender
    assert ax.cover_kind(f["annexure-v"]) == "after_award" and ax.cover_kind(f["annexure-i"]) == "technical"
    assert ax.third_party(f["annexure-ii"]) == "ca" and ax.third_party(f["annexure-v"]) == "bank" and ax.third_party(f["annexure-iv"]) is None
    assert ax.needs(f["annexure-iv"].text) == ["stamp_paper", "notary"]
    assert ax.topics(f["annexure-iv"]) == ["non_blacklisting"]


# ── filling ──

def test_the_tenders_words_are_never_changed(tender):
    """Taking the filled values and marks out of the copy must leave exactly the printed words."""
    _, found = tender
    for a in found.values():
        filled = fill(a)
        for r in iter_runs(filled):
            if r.get("k"):
                r["x"] = " "
        assert ax.fidelity(blocks_text(filled), blocks_text(a.blocks)) > 0.97, a.id
        assert ax.fidelity(blocks_text(a.blocks), a.text) > 0.97, a.id


def test_known_facts_are_filled_and_the_rest_is_marked(tender):
    _, f = tender
    letter = blocks_text(fill(f["annexure-i"]))
    assert f"Tender Reference No: {TENDER_NO}" in letter and WORK in letter
    assert "Date: ______" in letter, "the signing date is left for the hand"
    affidavit = fill(f["annexure-iv"])
    assert "I, Ramesh Patil S/o" in blocks_text(affidavit) and "M/s Shree Balaji Infra Pvt Ltd" in blocks_text(affidavit)
    assert [b["key"] for b in blanks_in(affidavit)] == ["signatory_father", "signatory_age", "signatory_address", "place"]


def test_turnover_in_the_unit_of_the_column_and_ca_blanks_untouched(tender):
    _, f = tender
    out = fill(f["annexure-ii"])
    text = blocks_text(out)
    assert "2025-26 | 980.00" in text and "2024-25 | 810.00" in text
    assert "UDIN: ____" in text and "[fill" not in text.split("UDIN")[1]
    assert [b["key"] for b in blanks_in(out)] == ["turnover.fy2024"]
    assert "2023-24 | 1.50" in blocks_text(fill(f["annexure-ii"], {"turnover.fy2024": "150000"}))


def test_works_table_uses_confirmed_works_only(tender):
    _, f = tender
    text = blocks_text(fill(f["annexure-iii"]))
    assert "1 | Ring road | ZP Nagpur | " in text and "450.00" in text
    assert {b["key"] for b in blanks_in(fill(f["annexure-iii"]))} == {"works.p1.agreement_no", "works.p1.completed_on"}


@pytest.mark.parametrize("cue,key", [("Name of the Bidder:", "company_name"), ("PAN No.", "pan"), ("GST Registration No.:", "gstin"), ("NIT No. ", "tender_ref"),
                                     ("NIT No. 12 dated", "tender_date"), ("Date:", "@hand"), ("Signature of the bidder", "@hand"), ("UDIN:", "@third"),
                                     ("S/o", "signatory_father"), ("निविदाकार का नाम", "company_name"), ("Rate of interest", None)])
def test_cues(cue, key):
    assert match_cue(cue) == key


# ── covers and rules ──

def test_covers_and_rules_come_with_page_and_quote(tender):
    doc, _ = tender
    c = find_covers([doc])
    assert [x["folder"] for x in c["covers"]] == ["01_Fee_EMD", "02_Technical", "03_Financial"] and not c["assumed"] and c["source"]["page"] == 2
    corpus = rules.Corpus([doc])
    emd = rules.emd_rules(corpus)
    assert emd["validity"]["days"] == 45 and emd["validity"]["from"] == "bid_validity"
    assert emd["beneficiary"]["name"] == "Executive Engineer, PWD Division No. 2, Nagpur"
    assert rules.file_rules(corpus)["max_mb"] == 5 and rules.file_rules(corpus)["pdf_only"] is True
    assert rules.validity_days(corpus)["days"] == 120
    price = rules.price_rules(corpus)
    assert price["basis"]["value"] == "percentage" and price["gst"]["mode"] == "extra" and price["low_bid"]["below_percent"] == "15"


@pytest.mark.parametrize("text,folders", [
    ("Single cover system", ["01_Bid"]), ("Two bid system.", ["01_Technical", "02_Financial"]),
    ("Cover 1 EMD. Cover 2 pre-qualification documents. Cover 3 Technical proposal. Cover 4 Price bid", ["01_Fee_EMD", "02_Eligibility", "03_Technical", "04_Financial"])])
def test_cover_counts(text, folders):
    assert [c["folder"] for c in find_covers([ax.DocPages("d", "n", [text])])["covers"]] == folders


def test_unstated_covers_are_said_to_be_assumed():
    c = find_covers([ax.DocPages("d", "n", ["Tender for a road."])])
    assert c["assumed"] and len(c["covers"]) == 2 and cover_for(c["covers"], "financial") == 2


# ── output ──

def test_word_file_has_real_structure_and_no_markdown():
    md = "## 1.0 Method\nWe use **M25** concrete.\n\n| Work | Test |\n|---|---|\n| Slab | `Cube` |\n\n- One\n- Two\n\nEngineer: [[ACTION REQUIRED: Name of engineer]]"
    data = render_docx.render([render_docx.Paper("Method", from_markdown(md, "m"), "T/1", "ACME", {"enabled": True, "header_text": "ACME LTD"})])
    doc = Document(io.BytesIO(data))
    xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()
    assert not any(x in xml for x in ("**", "|---", "## ", "`", "[["))
    assert [p.style.name for p in doc.paragraphs if p.style.name.startswith("Heading")] == ["Heading 2"] and len(doc.tables) == 1
    assert "ACME LTD" in doc.sections[0].header.paragraphs[0].text and "[fill: Name of engineer]" in "\n".join(p.text for p in doc.paragraphs)
    footer = doc.sections[0].footer._element.xml
    assert "PAGE" in footer and "NUMPAGES" in footer


def test_pdf_keeps_tables_inside_the_page_and_shows_hindi():
    from app.services.bidpack.blocks import para, table
    blocks = [para("निविदाकार का नाम"), table([["No.", "Name", "Value"], ["1", "Work " * 30, "12,34,567"]])]
    with pymupdf.open(stream=render_pdf.render(render_docx.Paper("T", blocks, "T/1", "ACME")), filetype="pdf") as doc:
        text = doc[0].get_text()
        assert "Page 1 of 1" in text and "12,34,567" in text
        right = max(d["rect"].x1 for d in doc[0].get_drawings())
        assert right <= doc[0].rect.width - 50


# ── AI drafts ──

def test_a_standard_the_tender_does_not_name_becomes_a_question():
    out = check_standards("Test as per IS 516 and IS 9999:2015.", "Cubes are tested to IS:516.")
    assert "per IS 516 and [[ACTION REQUIRED: Check that IS 9999:2015 applies" in out


def test_price_lines_are_dropped_from_drafts():
    assert without_prices("We will start in week one.\nOur rate is Rs. 450 per cum.") == "We will start in week one."


def test_a_fact_waiting_for_confirmation_never_fills_a_form():
    from types import SimpleNamespace as N

    from app.services.bidpack.fields import build_profile

    def fact(status):
        return N(fact_key="pan", fact_category="registration", raw_value="ABCDE1234F", numeric_value=None, json_payload=None, verification_status=status)
    assert build_profile("M/s A", [fact("verified")]).values.get("pan") == "ABCDE1234F"
    for status in ("needs_confirmation", "unverified", "rejected"):
        prof = build_profile("M/s A", [fact(status)])
        assert "pan" not in prof.values and prof.unconfirmed == 1
