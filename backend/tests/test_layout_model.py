"""On a 512 MB server the table model and the search model must never stay in memory together."""
import pymupdf

from app.services.embeddings import get_embedding_service
from app.services.layout_model import tables_model


def _page_with_table():
    doc = pymupdf.open()
    page = doc.new_page()
    for y in range(100, 221, 30):
        page.draw_line((72, y), (500, y))
    for x in (72, 280, 500):
        page.draw_line((x, 100), (x, 220))
    for i, (a, b) in enumerate([("Item", "Amount"), ("Earnest money", "98,000"), ("Tender fee", "500"), ("Period", "3 months")]):
        page.insert_text((80, 120 + 30 * i), a)
        page.insert_text((290, 120 + 30 * i), b)
    return doc


def test_the_search_model_leaves_before_and_the_table_model_after(monkeypatch):
    service = get_embedding_service()
    monkeypatch.setattr(service, "_fastembed_model", object())
    doc = _page_with_table()
    with tables_model():
        assert service._fastembed_model is None and callable(pymupdf._get_layout)
        with tables_model():
            rows = doc[0].find_tables().tables[0].extract()
        assert callable(pymupdf._get_layout)          # the outer user still needs it
    assert pymupdf._get_layout is None
    assert ["Earnest money", "98,000"] in [[c for c in r if c] for r in rows]
    with tables_model():                              # and it loads again
        assert doc[0].find_tables().tables[0].extract() == rows


def test_a_failure_still_frees_the_model():
    try:
        with tables_model():
            raise ValueError
    except ValueError:
        pass
    assert pymupdf._get_layout is None
