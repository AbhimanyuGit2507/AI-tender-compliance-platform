"""Clause numbers, chunking, the search index and Word text: the parts of a read that no AI touches."""
import io

import pytest
from docx import Document

from app.services.clause_split import ClauseTracker, find_clause_headings, norm_ref, refs_in, split_page
from app.services.docx_text import read_docx
from app.services.search_text import query_terms, tokens, tsvector

PAGE = """SECTION III: ELIGIBILITY
4. Technical criteria
4.1 The bidder shall have an average annual turnover of Rs. 1.35 Crore.
4.2 Similar works. The bidder shall have completed:
(a) three works of 40% each, or
(b) two works of 50% each, or
(c) one work of 80%.
1.35 Crore is the minimum.
12.03.2027 is the last date.
Clause 12 Arbitration"""


def test_headings_with_sub_items_and_no_false_ones():
    assert find_clause_headings(PAGE) == ["4", "4.1", "4.2", "4.2(a)", "4.2(b)", "4.2(c)", "12"]


def test_roman_items_nest_under_letters():
    assert find_clause_headings("5.1 Documents\n(a) Legal\n(i) PAN\n(ii) GST\n(b) Financial") == [
        "5.1", "5.1(a)", "5.1(a)(i)", "5.1(a)(ii)", "5.1(b)"]


def test_roman_five_is_not_the_letter_v():
    items = "\n".join(f"({r}) item text" for r in ("i", "ii", "iii", "iv", "v", "vi", "ix"))
    assert find_clause_headings("23.5 Terms\n" + items)[1:7] == [f"23.5({r})" for r in ("i", "ii", "iii", "iv", "v", "vi")]
    letters = "\n".join(f"{c}) item text" for c in "abcdefghij")
    assert find_clause_headings("7. Terms\n" + letters)[1:] == [f"7({c})" for c in "abcdefghij"]


@pytest.mark.parametrize("text,refs", [
    ("What does clause 4.2(b) say?", ["4.2(b)"]), ("explain 4.2 (B)", ["4.2(b)"]), ("Clause 12 meaning", ["12"]),
    ("Is 1.35 crore turnover enough?", []), ("खंड ४.२ क्या है", ["4.2"]), ("due on 12.03.2027", []), ("is 2% EMD ok", []),
])
def test_clause_refs_in_a_question(text, refs):
    assert refs_in(text) == refs


def test_norm_ref():
    assert norm_ref("Clause 4.2 (B).") == "4.2(b)" and norm_ref("Annexure") is None


def test_chunks_keep_every_word_and_name_their_clause():
    tracker = ClauseTracker()
    long_clause = "4.3 " + "The contractor shall maintain the works in good order at his own cost. " * 40
    text = PAGE + "\n" + long_clause
    chunks = split_page(text, tracker)
    joined = " ".join(c.text for c in chunks)
    assert all(w in joined for w in text.split())
    assert max(len(c.text.split()) for c in chunks) <= 260
    assert chunks[-1].clause_ref == "4.3"
    assert [c.text for c in split_page("EMD Rs. 500", ClauseTracker())] == ["EMD Rs. 500"]  # short pages are not lost


def test_the_clause_in_force_carries_over_the_page():
    tracker = ClauseTracker()
    split_page("7.1 Liquidated damages", tracker)
    assert split_page("continue to apply until completion.", tracker)[0].clause_ref == "7.1"


def test_tokens_keep_hindi_words_clauses_and_amounts_whole():
    assert tokens("धरोहर राशि ₹2,08,000 per clause 4.2(b), bids") == ["धरोहर", "राशि", "208000", "per", "clause", "4.2(b)", "bid"]
    vec = tsvector("4.2(b) two works")
    assert "'cl:4.2(b)'" in vec and "'4.2(b)'" in vec and "'4.2'" in vec
    assert tsvector("O'Brien\\x")  # quoting never breaks the literal


def test_question_terms_weight_clauses_and_translate_hindi():
    terms = dict(query_terms("What does clause 4.2(b) say about bids?"))
    assert terms["'cl:4.2(b)'"] == max(terms.values())
    assert "'the'" not in terms
    assert any(t.startswith("'earnest'") for t in dict(query_terms("बयाना राशि कितनी है")))


def _docx_with_table() -> bytes:
    doc = Document()
    doc.add_paragraph("NOTICE INVITING TENDER")
    t = doc.add_table(rows=3, cols=3)
    t.cell(0, 0).merge(t.cell(0, 2)).text = "Key details"
    for i, v in enumerate(("Estimated Cost", "EMD", "Period")):
        t.cell(1, i).text = v
    for i, v in enumerate(("Rs. 83.20 Lakh", "Rs. 1,66,400", "6 months")):
        t.cell(2, i).text = v
    doc.add_paragraph("After the table")
    doc.add_paragraph("First clause", style="List Number")
    doc.add_paragraph("Second clause", style="List Number")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_docx_tables_stay_in_order_as_rows():
    pages = read_docx(_docx_with_table())
    assert len(pages) == 1
    lines = pages[0][0].splitlines()
    assert lines[:5] == ["NOTICE INVITING TENDER", "Key details", "Estimated Cost | EMD | Period",
                         "Rs. 83.20 Lakh | Rs. 1,66,400 | 6 months", "After the table"]
    assert lines[5:] == ["1. First clause", "2. Second clause"]  # Word's automatic numbers are read too


def test_estimated_cost_in_a_sentence_and_under_a_bare_cost_heading():
    from app.services.nit_facts import find_facts
    assert find_facts(["The work is estimated to cost Rs 1 crore 25 lakh."]).estimated_value_inr.value == 12_500_000
    table = "Sl | Name of Work | Cost (Rs. in Lacs) | Period\n1 | Strengthening of road | 212.45 | 6 months"
    assert find_facts([table]).estimated_value_inr.value == 21_245_000
