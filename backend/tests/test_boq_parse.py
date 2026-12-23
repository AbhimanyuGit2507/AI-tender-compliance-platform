"""BOQ sheets as Indian portals ship them: title rows, two-line headers, column numbers, sub-items, totals."""
import io
import uuid

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from app.core.database import db_session
from app.models import BOQItem, Tenant, Tender, TenderDocument
from app.services.boq_parse import number, parse_sheet, read_workbook
from app.services.ingestion import IngestionEngine

GEPNIC = [
    ["Validate", "Print", "Help", "Item Rate BoQ"],
    ["Tender Inviting Authority: Executive Engineer, PWD Division Dehradun"],
    ["Name of Work: Construction of community hall"],
    ["Contract No: 12/2026-27"],
    ["Name of the Bidder/ Bidding Firm / Company :"],
    ["PRICE SCHEDULE"],
    ["NUMBER #", "TEXT #", "NUMBER #", "TEXT #", "NUMBER #", "NUMBER", "NUMBER #", "TEXT #"],
    ["Sl.\nNo.", "Item Description", "Quantity", "Units", "Estimated Rate in\nRs.  P",
     "BASIC RATE In Figures To be entered by the Bidder in Rs. P", "TOTAL AMOUNT Without Taxes in Rs. P", "TOTAL AMOUNT In Words"],
    [1, 2, 3, 4, 5, 6, 7, 8],
    [1, "Earth work in excavation by mechanical means", None, None, None, None, 0, "INR Zero Only"],
    [1.01, "All kinds of soil", 250.5, "cum", 215.35, None, 0, "INR Zero Only"],
    [1.02, "Hard rock", "1,040", "Cubic Metre", None, None, 0, "INR Zero Only"],
    [2, "Mobilisation of plant", None, None, None, None, 0, "INR Zero Only"],
    [3, "Steel reinforcement", 12000, "Kilogram", 78, None, 0, "INR Zero Only"],
    ["Total in Figures", None, None, None, None, None, 0, "INR Zero Only"],
    ["Quoted Rate in Words", "INR Zero Only"],
]


def test_gepnic_sheet():
    sheet = parse_sheet(GEPNIC, "BoQ1")
    assert sheet.style == "item_rate"
    got = [(i.item_no, i.description, i.quantity, i.unit, i.estimated_rate, i.amount) for i in sheet.items]
    head = "Earth work in excavation by mechanical means"
    assert got == [
        ("1.01", f"{head} - All kinds of soil", 250.5, "cum", 215.35, None),
        ("1.02", f"{head} - Hard rock", 1040.0, "Cubic Metre", None, None),
        ("2", "Mobilisation of plant", None, None, None, None),        # lump sum: kept, quantity unknown
        ("3", "Steel reinforcement", 12000.0, "Kilogram", 78.0, None),
    ]


def test_two_line_header_and_lettered_sub_items():
    rows = [
        ["Schedule of quantities"], [],
        ["S.No.", "Description of item", "Qty", "Unit", "Rate", None, "Amount"],
        [None, None, None, None, "In figures", "In words", "Rs."],
        ["CIVIL WORKS"],
        ["1", "Providing and laying cement concrete", None, None, None, None, None],
        ["(a)", "1:2:4 mix", 10, "cum", 5400, "Five thousand four hundred", 54000],
        ["(b)", "1:3:6 mix", 4.5, "cum", 4800, "Four thousand eight hundred", 21600],
        ["2", "Dismantling old plaster", 120, "sqm", 40, "Forty", 4800],
        [None, "including disposal of rubbish", None, None, None, None, None],
        [None, "Grand Total", None, None, None, None, 80400],
        [None, "Add GST 18%", None, None, None, None, 14472],
    ]
    items = parse_sheet(rows).items
    assert [(i.item_no, i.quantity, i.estimated_rate, i.amount) for i in items] == [
        ("(a)", 10, 5400, 54000), ("(b)", 4.5, 4800, 21600), ("2", 120, 40, 4800)]
    assert items[0].description == "Providing and laying cement concrete - 1:2:4 mix"
    assert items[2].description == "Dismantling old plaster including disposal of rubbish"


def test_percentage_rate_sheet_and_columns_in_another_order():
    rows = [
        ["Percentage BoQ"],
        ["Item No", "Unit", "Quantity", "Particulars", "Rate (Rs.)", "Amount (Rs.)"],
        ["10", "Each", "5 Nos", "Supply of manhole cover", "1,250.00", "6,250.00"],
        ["11", "Mtr", "300.00", "Laying of pipe", 85, 25500],
    ]
    sheet = parse_sheet(rows)
    assert sheet.style == "percentage"
    assert [(i.description, i.unit, i.quantity, i.estimated_rate, i.amount) for i in sheet.items] == [
        ("Supply of manhole cover", "Each", 5, 1250, 6250), ("Laying of pipe", "Mtr", 300, 85, 25500)]


def test_hindi_header_and_sheet_without_header():
    hindi = [["क्र.सं.", "कार्य का विवरण", "इकाई", "मात्रा", "दर", "राशि"], [1, "मिट्टी की खुदाई", "घन मीटर", "१००", 200, 20000]]
    assert [(i.description, i.unit, i.quantity, i.estimated_rate) for i in parse_sheet(hindi).items] == [
        ("मिट्टी की खुदाई", "घन मीटर", 100, 200)]
    bare = [[1, "Brick work in foundation", "cum", 12.5, 6000, 75000], [2, "Plaster 12 mm", "sqm", 90, 210, 18900]]
    assert [(i.item_no, i.unit, i.quantity, i.amount) for i in parse_sheet(bare).items] == [
        ("1", "cum", 12.5, 75000), ("2", "sqm", 90, 18900)]


def test_quantity_in_words_or_blank_is_unknown_not_zero():
    assert number("As per requirement") is None and number("12.03.2026") is None and number("१,२५०") == 1250
    assert number("100 cum") == 100 and number("") is None


def _xlsx() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "BoQ1"
    for row in GEPNIC:
        ws.append(row)
    ws.merge_cells("A2:H2")
    hidden = wb.create_sheet("Macros")
    hidden.append(["Description", "Qty"])
    hidden.append(["do not read", 5])
    hidden.sheet_state = "hidden"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_hidden_sheets_are_ignored():
    assert [n for n, _ in read_workbook(_xlsx(), False)] == ["BoQ1"]


@pytest.mark.asyncio
async def test_boq_upload_stores_items_and_style_and_is_repeatable():
    tenant, tid = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant, name="Boq Co", credit_balance=0))
        await db.flush()
        db.add(Tender(id=tid, tenant_id=tenant, title="T", status="ready"))
        await db.flush()
        doc = TenderDocument(tenant_id=tenant, tender_id=tid, filename="b.xlsx", doc_category="boq", processing_status="queued")
        db.add(doc)
        await db.flush()
        for _ in range(2):  # a retried job must not double the schedule
            await IngestionEngine(db).ingest_document(
                tenant_id=tenant, tender_id=tid, doc_id=doc.id, file_content=_xlsx(), filename="b.xlsx", doc_category="boq")
        items = (await db.execute(select(BOQItem).where(BOQItem.tender_id == tid))).scalars().all()
        assert len(items) == 4
        await db.refresh(await db.get(Tender, tid))
        assert (await db.get(Tender, tid)).summary_jsonb["boq_style"] == "item_rate"
