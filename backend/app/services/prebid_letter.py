"""
The pre-bid query letter. It asks the department neutral, professional questions about its own clauses. It never says
or hints how the bidder stands against them: every bidder can read a pre-bid query.
"""
from __future__ import annotations

import base64
import io
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.services.requirement_rules import classify

_FAIR = "This would widen competition while keeping the capacity check, in line with the principles of transparency, competition and fairness."
_CLEAR = "A clear condition lets all bidders prepare on the same basis (GFR 2017, Rule 173: the bidding document should be free of ambiguity)."

# kind -> (query, general reason)
_ASK: dict[str, tuple[str, str]] = {
    "turnover": ("Please consider a lower average annual turnover requirement, or allow the turnover of joint venture partners to be counted "
                 "together. Please also confirm the financial years to be considered.", _FAIR),
    "similar_work": ("Please consider a lower value for each similar work, or a larger number of works of smaller value, or counting the experience "
                     "of joint venture partners. Please also confirm which works will be treated as similar.", _FAIR),
    "bid_capacity": ("Please confirm the formula for bid capacity, the multiplier and the years to be considered, and whether the capacity of joint "
                     "venture partners can be added.", _FAIR),
    "net_worth": ("Please consider a lower net worth requirement, or allow the net worth of joint venture partners to be counted together.", _FAIR),
    "solvency": ("Please consider a lower solvency amount, and confirm the oldest date of issue that will be accepted.", _FAIR),
    "working_capital": ("Please confirm whether a bank certificate of available credit facilities will be accepted for working capital.", _FAIR),
    "profit": ("Please confirm the years to be considered, and whether a loss in one of those years will be accepted.", _FAIR),
    "experience_years": ("Please consider a shorter period of experience, or allow relevant completed works to be accepted in place of it.", _FAIR),
    "certificate": ("Please confirm whether an equivalent certificate, or one under renewal on the date of submission, will be accepted.", _FAIR),
    "registration": ("Please confirm whether registration in an equivalent class with another government department will be accepted, and whether "
                     "it can be obtained before the award of work.", _FAIR),
    "oem_authorisation": ("Please confirm the format of the manufacturer's authorisation, and whether an authorised distributor's letter will be "
                          "accepted.", _FAIR),
    "equipment": ("Please confirm whether leased or hired machinery with a valid agreement will be accepted.", _FAIR),
    "manpower": ("Please confirm whether the key staff may be engaged after the award of work, on an undertaking given with the bid.", _FAIR),
    "location": ("Please confirm whether an undertaking to open the office after the award of work will be accepted.", _FAIR),
    "local_content": ("Please confirm the minimum local content and the format of the certificate to be submitted.", _CLEAR),
    "emd": ("Please confirm whether micro and small enterprises registered on Udyam are exempt from the EMD in this tender.", _CLEAR),
    "tender_fee": ("Please confirm whether micro and small enterprises registered on Udyam are exempt from the tender fee.", _CLEAR),
}
_UNCLEAR = {
    "turnover": "Please confirm the minimum average annual turnover and the financial years to be considered.",
    "similar_work": "Please confirm the minimum value and number of similar works, the period to be considered, which works will be treated as "
                    "similar, and whether past values will be brought to the current price level.",
    "net_worth": "Please confirm the minimum net worth and the date on which it will be measured.",
    "solvency": "Please confirm the minimum solvency amount and the oldest date of issue that will be accepted.",
    "profit": "Please confirm the years to be considered and how many years of loss, if any, will be accepted.",
}
_DEFAULT = ("Please clarify how compliance with this clause will be assessed and which documents will be accepted.", _CLEAR)
# Asking to relax these would tell every other bidder something about the one who asks, or has no fair ground.
_NEVER = {"declaration", "jv_terms", "mse_relief"}
FLAGGED = ("NON_COMPLIANT", "NEEDS_REVIEW", "CONFLICTING")


def query_for(req: Any, status: str, details: dict | None) -> dict | None:
    """The question to ask about one requirement, or None when there is nothing fit to ask."""
    if status not in FLAGGED or getattr(req, "citation_status", None) == "unverified":
        return None
    if details is not None and status == "NEEDS_REVIEW" and not details.get("clause_unclear"):
        return None
    kind = (details or {}).get("kind") or classify(req)
    if kind in _NEVER:
        return None
    ask, why = _ASK.get(kind, _DEFAULT)
    if status != "NON_COMPLIANT" and kind in _UNCLEAR:
        ask, why = _UNCLEAR[kind], _CLEAR
    return {"clause_ref": getattr(req, "clause_ref", None) or "Not numbered", "page": getattr(req, "page_number", None),
            "existing_provision": getattr(req, "exact_snippet", None) or getattr(req, "title", "") or "", "requested_relaxation": ask,
            "justification": why}


@dataclass
class Sender:
    company: str
    signatory: str = ""
    designation: str = ""
    address: str = ""
    letterhead: dict = field(default_factory=dict)

    @classmethod
    def of(cls, tenant: Any, facts: list[Any]) -> "Sender":
        out = cls(company=getattr(tenant, "name", None) or "Bidder")
        for f in facts:
            key = (f.fact_key or "").lower()
            if key == "company_letterhead_config" and isinstance(f.json_payload, dict):
                out.letterhead = f.json_payload
            elif f.raw_value:
                if key == "signatory_name":
                    out.signatory = out.signatory or f.raw_value
                elif key == "signatory_designation":
                    out.designation = out.designation or f.raw_value
                elif key == "location":
                    out.address = out.address or f.raw_value
        return out


def _picture(data_url: str | None) -> io.BytesIO | None:
    try:
        return io.BytesIO(base64.b64decode(data_url.split(",", 1)[1])) if data_url and "," in data_url else None
    except ValueError:
        return None


def build_docx(tender: Any, sender: Sender, queries: list[dict], today: date | None = None) -> bytes:
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(2)
    sec.top_margin = sec.bottom_margin = Cm(2)
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Calibri", Pt(11)
    normal.paragraph_format.space_after = Pt(6)

    cfg = sender.letterhead
    for part, area, fallback, size in (("header", sec.header, sender.company, 13), ("footer", sec.footer, sender.address, 9)):
        para = area.paragraphs[0]
        pic = _picture(cfg.get(f"{part}_image_data_url")) if cfg.get(f"{part}_mode") == "image" else None
        if pic:
            try:
                para.add_run().add_picture(pic, width=Cm(17))
                continue
            except Exception:       # an unreadable picture falls back to the text letterhead
                pass
        text = cfg.get(f"{part}_text") or fallback
        if text:
            run = para.add_run(text)
            run.bold, run.font.size = part == "header", Pt(size)

    def line(text: str, bold: bool = False, after: float = 6):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(after)
        p.add_run(text).bold = bold
        return p

    line(f"Date: {(today or date.today()):%d %B %Y}", after=10)
    line("To,", after=0)
    line(tender.authority or "The Tender Inviting Authority", after=10)
    ref = f"Tender No. {tender.reference_no}: " if getattr(tender, "reference_no", None) else ""
    line(f"Subject: Pre-bid queries. {ref}{tender.title}", bold=True, after=10)
    line("Sir / Madam,")
    line("We have read the bidding document of the above tender. We request your clarification on the points below, so that we can prepare a "
         "complete and responsive bid.")

    if queries:
        widths = (Cm(1.1), Cm(2.7), Cm(5.8), Cm(7.4))
        table = doc.add_table(rows=1, cols=4)
        table.style, table.alignment, table.autofit = "Table Grid", WD_TABLE_ALIGNMENT.CENTER, False

        def put(cell, text: str, bold: bool = False):
            p = cell.paragraphs[0] if not cell.text else cell.add_paragraph()
            p.paragraph_format.space_after = Pt(3)
            run = p.add_run(text)
            run.bold, run.font.size = bold, Pt(10)

        for cell, head in zip(table.rows[0].cells, ("Sl.", "Clause and page", "Existing provision", "Query")):
            put(cell, head, bold=True)
            shade = OxmlElement("w:shd")
            shade.set(qn("w:val"), "clear")
            shade.set(qn("w:fill"), "E7EBF2")
            cell._tc.get_or_add_tcPr().append(shade)
        repeat = OxmlElement("w:tblHeader")
        repeat.set(qn("w:val"), "true")
        table.rows[0]._tr.get_or_add_trPr().append(repeat)
        for n, q in enumerate(queries, 1):
            row = table.add_row()
            keep = OxmlElement("w:cantSplit")
            row._tr.get_or_add_trPr().append(keep)
            put(row.cells[0], str(n))
            put(row.cells[1], q["clause_ref"])
            if q.get("page"):
                put(row.cells[1], f"Page {q['page']}")
            put(row.cells[2], q["existing_provision"])
            put(row.cells[3], q["requested_relaxation"])
            put(row.cells[3], q["justification"])
        for col, w in zip(table.columns, widths):
            col.width = w
        for row in table.rows:
            for cell, w in zip(row.cells, widths):
                cell.width = w
        doc.add_paragraph().paragraph_format.space_after = Pt(0)
    else:
        line("No clause needs a clarification at this stage.")
    line("We request you to issue your reply to all bidders, by corrigendum where a clause is changed.")
    line("Thanking you,", after=14)
    line(f"For {sender.company}", bold=True, after=26)
    line(sender.signatory or "Authorised Signatory", after=0)
    if sender.designation:
        line(sender.designation)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
