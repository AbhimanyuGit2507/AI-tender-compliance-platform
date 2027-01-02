"""Faults found in the third audit: amounts broken by blanks, concessions read as the rule, times without am or pm."""
from datetime import datetime

import pytest

from app.services.dates_parse import find_dates
from app.services.extraction.schemas import LegacyRequirement
from app.services.money_parse import find_amounts, parse_inr
from app.services.nit_facts import find_facts

AMOUNTS = {
    "Rs. 3, 50,00,000": 35_000_000, "Rs. 3,50,00, 000": 35_000_000, "Rs 3,50, 00,000": 35_000_000, "Rs. 1, 75,00,000/-": 17_500_000,
    "Rs 2, 40, 000": 240_000, "Rs 2,40, 000": 240_000, "₹ 18 , 40 , 000": 1_840_000, "Rs. 3, 60,000.50": 360_000,
}


@pytest.mark.parametrize("text,value", AMOUNTS.items())
def test_a_blank_at_a_comma_does_not_cut_an_amount(text, value):
    assert parse_inr(text) in (value, value + 1)


def test_a_list_of_amounts_is_not_one_amount():
    assert find_amounts("Rs. 50,000, 10,000") == [50_000]
    assert find_amounts("Rs 5, 10 and 15 lakh")[0] == 5
    assert find_amounts("Rs. 5,00,000, Rs. 200") == [500_000, 200]


@pytest.mark.parametrize("text,said,value", [
    ("Rs. 3, 50,00,000", 35_000_000, 35_000_000),
    ("Rs. 2 40 000", 240_000, 240_000),          # blanks only: the model's number has exactly these digits
    ("2 50,00,000", 25_000_000, 25_000_000),
    ("Rs. 15.00 Crore", 15, 150_000_000),        # the written amount still wins over the model's sum
    ("Rs. 5000 lakh", 5000, 500_000_000),
    ("Rs. 15,00,000", 15_000_000, 1_500_000),
])
def test_the_written_amount_wins_unless_it_was_broken(text, said, value):
    r = LegacyRequirement(title="Turnover", exact_snippet=text, amount_text=text, numeric_value_inr=said, category="financial")
    assert r.numeric_value_inr == value


def notice(line: str) -> list[str]:
    return [f"Executive Engineer PWD\nNotice inviting tender for road work\n{line}\nCompletion period: 6 months\n"]


@pytest.mark.parametrize("line,emd", [
    ("EMD: Rs. 3, 50,000", 350_000), ("EMD: Rs 2, 40, 000", 240_000), ("EMD: 2, 40,000", 240_000),
    ("EMD: Nil for MSEs. Others shall deposit Rs. 2,40,000", 240_000),
    ("EMD: Nil (for MSE bidders). Others: Rs. 2,40,000", 240_000),
    ("EMD Rs. 50,000 for MSE and Rs. 1,00,000 for others", 100_000),
    ("EMD Rs. 1,00,000 for general bidders and Rs. 50,000 for SC/ST", 100_000),
    ("EMD Rs. 1,00,000 for all bidders except MSE", 100_000),
    ("EMD: Nil", 0), ("EMD: Nil for all bidders", 0), ("EMD: Nil\nMSE registration: not needed", 0),
])
def test_what_some_bidders_pay_is_not_the_emd_of_all(line, emd):
    fact = find_facts(notice(line)).emd_inr
    assert fact and fact.value == emd


@pytest.mark.parametrize("text,hour,guessed", [
    ("15.03.2027 upto 05:00", 17, True), ("15.03.2027 by 3:00 O'clock", 15, True), ("15.03.2027 upto 03.00 hrs", 15, True),
    ("15.03.2027 at 5:00 AM", 5, False), ("15.03.2027 15:00 hrs", 15, False), ("15.03.2027 11:00", 11, False),
    ("2027-03-15 05:00", 5, False),
])
def test_an_afternoon_hour_is_not_read_as_the_night(text, hour, guessed):
    d = find_dates(text)[0]
    assert d.value == datetime(2027, 3, 15, hour) and d.afternoon is guessed


def _pdf(pages: int, text: str = "") -> bytes:
    import pymupdf
    with pymupdf.open() as doc:
        for n in range(pages):
            page = doc.new_page()
            page.insert_text((50, 60), text or f"Page {n + 1}")
            for i in range(4):
                for j in range(3):
                    page.draw_rect(pymupdf.Rect(50 + j * 150, 100 + i * 30, 200 + j * 150, 130 + i * 30))
                    page.insert_text((55 + j * 150, 120 + i * 30), f"{n}{i}{j}")
        return doc.tobytes()


def test_every_page_of_a_bill_of_quantities_is_looked_at(monkeypatch):
    from app.services import ingestion
    engine = ingestion.IngestionEngine.__new__(ingestion.IngestionEngine)
    tables, total = engine._pdf_tables(_pdf(30))
    assert total == 30 and sum(bool(t) for t in tables) == 30  # only the first 15 were read before
    monkeypatch.setattr(ingestion, "BOQ_TABLE_SECONDS", 0)
    tables, total = engine._pdf_tables(_pdf(30))
    assert len(tables) < total == 30  # out of time: the file's note says how far it came


def test_a_page_full_of_drawing_is_not_searched_for_tables(monkeypatch):
    import pymupdf

    from app.services import ingestion
    monkeypatch.setattr(ingestion, "MAX_DRAWN_LINES", 5)
    with pymupdf.open(stream=_pdf(1)) as doc:
        assert ingestion.IngestionEngine._tables_of(doc[0]) == []


@pytest.mark.asyncio
async def test_scanned_pages_read_before_a_restart_are_not_paid_for_again(monkeypatch):
    from types import SimpleNamespace

    from app.services import ingestion
    asked = []

    async def ocr_page(img, **kw):
        asked.append(kw["ocr_page_index"])
        return f"text of picture {kw['ocr_page_index']}"
    engine = ingestion.IngestionEngine.__new__(ingestion.IngestionEngine)
    engine.settings, engine.llm, engine.progress = SimpleNamespace(ocr_max_pages=50), SimpleNamespace(ocr_page=ocr_page), None
    engine._answers, engine._answers_for = {"ocr:1": ["first page", "stop"]}, None
    monkeypatch.setattr(ingestion.IngestionEngine, "_has_ocr_key", lambda self: True)
    pages = [ingestion.PageIR(page_number=n, text="", char_count=0, needs_ocr=True) for n in (1, 2)]
    out = await engine._ocr_scanned_pages(pages, [1, 2], _pdf(2))
    assert asked == [2] and [p.text for p in out] == ["first page", "text of picture 2"]
    assert engine._answers["ocr:2"][0] == "text of picture 2"


def test_a_page_picture_marks_the_quote_and_knows_its_pages():
    from fastapi import HTTPException

    from app.api.tenders import _page_picture
    raw = _pdf(2, "Clause 4.3 Average annual turnover")
    plain = _page_picture(raw, 1, None, None)
    assert plain[:4] == b"\x89PNG" and _page_picture(raw, 1, None, "Average  annual turnover") != plain
    with pytest.raises(HTTPException) as e:
        _page_picture(raw, 3, None, None)
    assert e.value.status_code == 404


def test_a_figure_in_full_rupees_under_a_lakh_heading():
    assert parse_inr("(Rs. in Lakh) 24550000") == 24_550_000
    assert parse_inr("(Rs. in Lakh) 245.50") == 24_550_000


def test_what_a_viewer_and_a_member_may_change_for_themselves():
    from fastapi import HTTPException

    from app.core.security import _enforce_role
    _enforce_role("viewer", "PATCH", "/api/messages/preferences")
    _enforce_role("viewer", "POST", "/api/whatsapp/link")
    _enforce_role("member", "DELETE", "/api/alerts/watches/ITR-1")
    for role, method, path in (("viewer", "DELETE", "/api/alerts/watches/ITR-1"), ("member", "DELETE", "/api/tenders/x"), ("viewer", "POST", "/api/alerts/searches")):
        with pytest.raises(HTTPException):
            _enforce_role(role, method, path)
