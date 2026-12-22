"""
BidKaro — Bill of Quantities (BOQ) Router
GET /api/boq/{tender_id}        — View structured BOQ line items
GET /api/boq/{tender_id}/export — Download as formatted .xlsx file
"""
from __future__ import annotations

import io
import uuid

import structlog
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models import BOQItem, Tender
from app.schemas.schemas import BOQItemRead, BOQSummaryResponse

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/boq", tags=["boq"])


@router.get("/{tender_id}", response_model=BOQSummaryResponse)
async def get_boq_items(
    tender_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Retrieve all structured BOQ items for a tender."""
    tender_res = await db.execute(
        select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id)
    )
    if not tender_res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Tender not found")

    res = await db.execute(
        select(BOQItem)
        .where(BOQItem.tender_id == tender_id, BOQItem.tenant_id == user.tenant_id)
        .order_by(BOQItem.item_no.asc())
    )
    items = res.scalars().all()

    total_amount = sum(float(it.amount or 0) for it in items)
    total_quoted = sum(
        float(it.quoted_rate if it.quoted_rate is not None else (it.estimated_rate or 0)) * float(it.quantity or 0)
        if it.quantity is not None else float(it.quoted_rate or it.amount or 0)
        for it in items
    )
    return BOQSummaryResponse(
        tender_id=tender_id,
        total_items=len(items),
        total_estimated_amount=round(total_amount, 2),
        total_quoted_amount=round(total_quoted, 2),
        items=[BOQItemRead.model_validate(it) for it in items],
    )


class BOQRatePatch(BaseModel):
    item_id: uuid.UUID
    quoted_rate: float | None = Field(None, ge=0)


class BOQRatesUpdateRequest(BaseModel):
    rates: list[BOQRatePatch]


@router.put("/{tender_id}/rates")
async def update_boq_rates(
    tender_id: uuid.UUID,
    body: BOQRatesUpdateRequest,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Save contractor's own unit quoted rates on BOQ line items."""
    tender = (
        await db.execute(select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id))
    ).scalar_one_or_none()
    if not tender:
        raise HTTPException(status_code=404, detail="Tender not found")

    items = (
        await db.execute(select(BOQItem).where(BOQItem.tender_id == tender_id, BOQItem.tenant_id == user.tenant_id))
    ).scalars().all()
    by_id = {it.id: it for it in items}
    updated = 0
    for patch in body.rates:
        it = by_id.get(patch.item_id)
        if it is not None:
            it.quoted_rate = patch.quoted_rate
            updated += 1
    await db.commit()

    total_est = sum(float(it.amount or 0) for it in items)
    total_quoted = sum(
        float(it.quoted_rate if it.quoted_rate is not None else (it.estimated_rate or 0)) * float(it.quantity or 0)
        if it.quantity is not None else float(it.quoted_rate or it.amount or 0)
        for it in items
    )
    pct_diff = round(((total_quoted - total_est) / total_est) * 100, 2) if total_est > 0 else 0.0
    return {
        "updated": updated,
        "total_estimated_amount": round(total_est, 2),
        "total_quoted_amount": round(total_quoted, 2),
        "variance_pct": pct_diff,
    }


@router.get("/{tender_id}/export")
async def export_boq_xlsx(
    tender_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Export the tender BOQ to an Excel (.xlsx) file with professional formatting."""
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    tender_res = await db.execute(
        select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id)
    )
    tender = tender_res.scalar_one_or_none()
    if not tender:
        raise HTTPException(status_code=404, detail="Tender not found")

    res = await db.execute(
        select(BOQItem)
        .where(BOQItem.tender_id == tender_id, BOQItem.tenant_id == user.tenant_id)
        .order_by(BOQItem.item_no.asc())
    )
    items = res.scalars().all()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Schedule of Rates (BOQ)"

    # Header styling
    title_font = Font(name="Arial", size=14, bold=True, color="0B1F33")
    sub_font = Font(name="Arial", size=10, italic=True, color="64748B")
    hdr_font = Font(name="Arial", size=11, bold=True, color="FFFFFF")
    hdr_fill = PatternFill(start_color="0B1F33", end_color="0B1F33", fill_type="solid")
    corrigendum_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")  # Light amber

    thin_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    # Document Header
    ws.merge_cells("A1:G1")
    ws["A1"] = f"BILL OF QUANTITIES (BOQ) — {tender.title}"
    ws["A1"].font = title_font

    ws.merge_cells("A2:G2")
    ws["A2"] = f"Tender Ref: {tender.reference_no or 'N/A'} | Authority: {tender.authority or 'N/A'}"
    ws["A2"].font = sub_font

    headers = [
        "Item No.",
        "Description of Work / Item",
        "Unit",
        "Quantity",
        "Estimated Rate (INR)",
        "Estimated Amount (INR)",
        "Quoted Rate (INR)",
        "Quoted Amount (INR)",
        "Corrigendum / Remarks",
    ]

    ws.append([])  # blank row 3
    ws.append(headers)  # row 4

    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=4, column=col_idx)
        cell.font = hdr_font
        cell.fill = hdr_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    start_row = 5
    total_est = 0.0
    total_q = 0.0
    for idx, item in enumerate(items, start=start_row):
        qty = float(item.quantity) if item.quantity else 0.0
        est_rate = float(item.estimated_rate) if item.estimated_rate else 0.0
        est_amt = float(item.amount) if item.amount else (qty * est_rate)
        q_rate = float(item.quoted_rate) if item.quoted_rate is not None else est_rate
        q_amt = qty * q_rate if qty else est_amt
        total_est += est_amt
        total_q += q_amt
        row_data = [
            item.item_no or str(idx - start_row + 1),
            item.description,
            item.unit or "Each",
            qty,
            est_rate,
            est_amt,
            q_rate,
            q_amt,
            item.remarks or ("Modified by Corrigendum" if item.is_modified_by_corrigendum else ""),
        ]
        ws.append(row_data)

        for c_idx in range(1, 10):
            cell = ws.cell(row=idx, column=c_idx)
            cell.border = thin_border
            if item.is_modified_by_corrigendum:
                cell.fill = corrigendum_fill
            if c_idx in (4, 5, 6, 7, 8):
                cell.number_format = "#,##0.00"

    # Total row
    last_row = start_row + len(items)
    ws.cell(row=last_row, column=2, value="TOTAL TENDER VALUE:").font = Font(bold=True)
    ws.cell(row=last_row, column=6, value=f"=SUM(F{start_row}:F{last_row - 1})")
    ws.cell(row=last_row, column=6).font = Font(bold=True)
    ws.cell(row=last_row, column=6).number_format = "₹#,##0.00"
    ws.cell(row=last_row, column=8, value=f"=SUM(H{start_row}:H{last_row - 1})")
    ws.cell(row=last_row, column=8).font = Font(bold=True)
    ws.cell(row=last_row, column=8).number_format = "₹#,##0.00"

    # Auto-adjust column widths
    for col in ws.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        col_letter = get_column_letter(col[0].column)
        ws.column_dimensions[col_letter].width = max(min(max_len + 3, 50), 12)

    # Tab 2: Internal Margin & Estimate Comparison Summary
    ws2 = wb.create_sheet("Margin Summary")
    variance_inr = total_q - total_est
    variance_pct = ((variance_inr / total_est) * 100) if total_est > 0 else 0.0
    ws2.append(["Metric", "Value"])
    ws2["A1"].font = hdr_font
    ws2["A1"].fill = hdr_fill
    ws2["B1"].font = hdr_font
    ws2["B1"].fill = hdr_fill
    ws2.append(["Tender Title", tender.title])
    ws2.append(["Reference No.", tender.reference_no or "N/A"])
    ws2.append(["Total Estimated Value (INR)", round(total_est, 2)])
    ws2.append(["Total Quoted Value (INR)", round(total_q, 2)])
    ws2.append(["Difference (INR)", round(variance_inr, 2)])
    ws2.append(["% Above / Below Estimate", f"{variance_pct:+.2f}%"])
    ws2.append(["Total GST (18% Indicative)", round(total_q * 0.18, 2)])
    ws2.append(["Quoted Total Incl. 18% GST", round(total_q * 1.18, 2)])
    ws2.column_dimensions["A"].width = 32
    ws2.column_dimensions["B"].width = 36

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    filename = f"BOQ_{tender.reference_no or str(tender_id)[:8]}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
