"""The schedule of quantities printed on the last pages of the notice is the tender's BOQ until the BOQ file comes."""
import pymupdf
import pytest

from app.services.boq_parse import may_start_schedule, parse_schedule, schedule_rows
from tests.test_audit2_tender import CONCRETE, NIT_TEXT, PAINT, STEEL, _add, _book, cheap, pdf  # noqa: F401

HEAD = ["S.No.", "Description", "Qty", "Unit", "Rate", "Amount"]


def notice(*tables) -> bytes:
    """The notice, then one page for each table."""
    with pymupdf.open(stream=pdf(NIT_TEXT), filetype="pdf") as doc:
        for rows in tables:
            page = doc.new_page()
            for i, row in enumerate(rows):
                for j, cell in enumerate(row):
                    box = pymupdf.Rect(40 + j * 85, 80 + i * 30, 125 + j * 85, 110 + i * 30)
                    page.draw_rect(box)
                    page.insert_text((box.x0 + 3, box.y0 + 18), str(cell), fontsize=7)
        return doc.tobytes()


SCHEDULE = [[HEAD, ["1", "Cement concrete 1:2:4", "100", "cum", "", ""], ["2", "Steel reinforcement", "2000", "kg", "", ""]],
            [HEAD, ["3", "Painting two coats", "500", "sqm", "", ""], ["4", "Steel door", "12", "each", "", ""], ["", "Civil works", "21330323", "", "", ""]]]


async def _lines(shop, tid):
    return {(i["description"], i["quantity"], i["quoted_rate"]) for i in (await shop.http.get(f"/api/boq/{tid}")).json()["items"]}


@pytest.mark.asyncio
async def test_the_schedule_in_the_notice_is_read_and_gives_way_to_the_boq_file(cheap):  # noqa: F811
    from tests.test_audit_tender_path import Shop, drain
    shop = await Shop().open()
    tid = await shop.read(("NIT.pdf", notice(*SCHEDULE)))
    items = (await shop.http.get(f"/api/boq/{tid}")).json()["items"]
    assert [(i["description"], i["quantity"], i["unit"]) for i in items] == [
        ("Cement concrete 1:2:4", 100.0, "cum"), ("Steel reinforcement", 2000.0, "kg"), ("Painting two coats", 500.0, "sqm"), ("Steel door", 12.0, "each")]
    assert len((await shop.http.get(f"/api/tenders/{tid}")).json()["summary"]["boq_inside"]) == 1  # the app says where they come from
    await shop.http.put(f"/api/boq/{tid}/rates", json={"rates": [{"item_id": items[0]["id"], "quoted_rate": "6100"}]})

    await _add(shop, tid, "BOQ.xlsx", _book(CONCRETE, STEEL, PAINT))
    only_the_file = {("Cement concrete 1:2:4", 100.0, 6100.0), ("Steel reinforcement", 2000.0, None), ("Painting two coats", 500.0, None)}
    assert await _lines(shop, tid) == only_the_file
    assert (await shop.http.get(f"/api/tenders/{tid}")).json()["summary"]["boq_inside"] == []
    # Reading every file again does not count the notice's lines beside them.
    assert (await shop.http.post(f"/api/tenders/{tid}/process")).status_code == 200
    await drain(tid)
    assert await _lines(shop, tid) == only_the_file
    await shop.http.aclose()


@pytest.mark.parametrize("rows", [
    [HEAD, ["1", "", "", "", "", ""], ["2", "", "", "", "", ""]],                                        # a form to fill in
    [["S.No.", "Description", "Qty"], ["1", "Concrete mixer", "2"], ["2", "Road roller", "1"], ["3", "Tipper", "4"]],  # plant to own
    [["Description", "Unit", "Rate"], ["Water", "kl", "20"], ["Cement", "bag", "400"], ["Steel", "kg", "80"]],         # recovery rates
])
def test_other_tables_are_no_bill_of_quantities(rows):
    found, _ = schedule_rows([{"rows": rows}])
    assert not parse_schedule([(1, found)]).items


def test_the_table_goes_on_over_the_page_without_its_head():
    first, width = schedule_rows([{"rows": [HEAD, ["1", "Providing brick work", "5", "cum", "", ""]]}])
    second, _ = schedule_rows([{"rows": [["", "in cement mortar", "", "", "", ""], ["2", "Plaster", "9", "sqm", "", ""], ["3", "Paint", "9", "sqm", "", ""]]}, {"rows": [["Name", "Post"]]}], width)
    assert [(i.description, i.quantity) for i in parse_schedule([(1, first), (2, second)]).items] == [("Providing brick work in cement mortar", 5), ("Plaster", 9), ("Paint", 9)]


def test_only_a_page_with_the_head_of_a_schedule_is_searched():
    assert may_start_schedule("PART C SCHEDULE OF QUANTITY\nS.No.\nDescription\nQty\nUnit\nRate\nAmount\n1.")
    assert may_start_schedule("अ.क्र. तपशील परिमाण एकक दर रक्कम")
    assert not may_start_schedule("The quantity may vary. The contractor shall submit the rate analysis. " * 20)
