"""Rates go into the user's own Excel, in the bidder's column only; nothing is assumed for missing rates."""
import io
from types import SimpleNamespace
from uuid import uuid4

import openpyxl
from openpyxl.styles import Font

from app.services.bidpack.boq_export import fill_original, new_workbook
from app.services.bidpack.boq_pricing import compute


def item(no, desc, qty, rate, unit="cum", est="100"):
    return SimpleNamespace(id=uuid4(), item_no=no, description=desc, unit=unit, quantity=qty, estimated_rate=est, quoted_rate=rate, amount=None,
                           remarks=None, is_modified_by_corrigendum=False)


def sheet():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "BoQ1"
    ws["A1"] = "Item Rate BoQ"
    ws["A1"].font = Font(bold=True, size=16)
    ws.append([])
    ws.append(["Sl. No.", "Item Description", "Quantity", "Units", "Estimated Rate", "RATE in Figures To be entered by the Bidder", "TOTAL AMOUNT"])
    ws.append([1, "Excavation in soil", 100, "cum", 95, None, "=C4*F4"])
    ws.append([2, "PCC 1:4:8", 20.5, "cum", 4100, None, "=C5*F5"])
    ws.append([3, "Excavation in soil", 40, "cum", 95, None, "=C6*F6"])
    wb.create_sheet("Instructions")["A1"] = "Do not change"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_rates_go_into_the_original_sheet():
    out = fill_original("boq.xlsx", sheet(), [item("1", "Excavation in soil", "100", "90.5"), item("3", "Excavation in  soil", "40", "88"), item("2", "PCC 1:4:8", "20.5", None)])
    ws = openpyxl.load_workbook(io.BytesIO(out.content))["BoQ1"]
    assert (ws["F4"].value, ws["F5"].value, ws["F6"].value) == (90.5, None, 88)
    assert ws["E4"].value == 95 and ws["G4"].value == "=C4*F4" and ws["A1"].font.sz == 16
    assert out.filled == 2 and out.not_found == [] and not out.converted
    assert openpyxl.load_workbook(io.BytesIO(out.content)).sheetnames == ["BoQ1", "Instructions"]


def test_a_sheet_with_only_an_estimated_rate_is_not_overwritten():
    wb = openpyxl.load_workbook(io.BytesIO(sheet()))
    wb["BoQ1"]["F3"] = "Remarks"
    buf = io.BytesIO()
    wb.save(buf)
    assert fill_original("boq.xlsx", buf.getvalue(), [item("1", "Excavation in soil", "100", "90")]) is None


def test_new_workbook_leaves_missing_rates_empty_and_invents_no_gst():
    items = [item("1", "Excavation", "100", "90"), item("2", "=HYPERLINK(1)", "10", None)]
    c = compute(items, {}, {})
    wb = openpyxl.load_workbook(io.BytesIO(new_workbook(SimpleNamespace(title="T", reference_no=None, authority=None), items, c)))
    ws = wb["Schedule of Rates (BOQ)"]
    assert ws["G5"].value == 90 and ws["G6"].value is None
    assert ws["B6"].value.startswith("'=")
    text = " ".join(str(x.value) for r in wb["Margin Summary"].iter_rows() for x in r)
    assert "GST" not in text and "18" not in text
