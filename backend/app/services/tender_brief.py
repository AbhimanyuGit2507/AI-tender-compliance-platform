"""The one-page Word brief for a free tender read, built from the facts stored on the tender.

`normalise_read` is the single place that turns raw model output into storable facts, so the page, the
stored row and the document all agree and nothing unparseable is shown as a fact.
"""
from __future__ import annotations

import io
import re
from datetime import date, datetime
from typing import Any

from docx import Document
from docx.shared import Pt

from app.services.money_parse import parse_inr

FACT_LABELS = [
    ("authority", "Authority"), ("tender_ref", "Tender ID"), ("closing_date", "Closing date"),
    ("estimated_value", "Estimated value"), ("emd_amount", "EMD"), ("page_count", "Pages"),
]
DISCLAIMER = ("This brief is a preliminary reading of the NIT, not a legal opinion or an eligibility decision. "
              "Check every figure against the tender document. The tendering authority's decision is final.")


def _inr(n: int) -> str:
    s = str(int(n))
    if len(s) <= 3:
        return f"Rs {s}"
    head, tail = s[:-3], s[-3:]
    head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
    return f"Rs {head},{tail}"


def _iso(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()[:10]).isoformat()
    except ValueError:
        return None


def _money(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and value > 0:
        return int(value)
    if isinstance(value, str):
        n = parse_inr(value)
        return n if n and n > 0 else None
    return None


def normalise_read(raw: dict) -> dict:
    """Return {"facts": {...only values that parse...}, "requirements": [{"text", "page"}]}."""
    facts: dict[str, Any] = {}
    for key in ("authority", "tender_ref"):
        v = raw.get(key)
        if isinstance(v, str) and v.strip():
            facts[key] = v.strip()[:200]
    if (d := _iso(raw.get("closing_date"))):
        facts["closing_date"] = d
    for key in ("estimated_value", "emd_amount"):
        if (m := _money(raw.get(key))):
            facts[key] = m
    reqs: list[dict] = []
    for item in raw.get("requirements") or raw.get("key_requirements") or []:
        text = item.get("text") if isinstance(item, dict) else item
        if not isinstance(text, str) or not text.strip():
            continue
        page = item.get("page") if isinstance(item, dict) else None
        try:
            page = int(page) if page is not None and int(page) > 0 else None
        except (TypeError, ValueError):
            page = None
        reqs.append({"text": text.strip()[:400], "page": page})
    return {"facts": facts, "requirements": reqs[:12]}


def _fact_text(key: str, v: Any) -> str:
    if key in ("estimated_value", "emd_amount"):
        return _inr(v)
    if key == "closing_date":
        return datetime.strptime(v, "%Y-%m-%d").strftime("%d %b %Y")
    return str(v)


def build_brief_docx(title: str, read: dict) -> bytes:
    n = normalise_read(read)
    facts = {**(read.get("facts") or {}), **n["facts"]}
    if read.get("page_count"):
        facts.setdefault("page_count", read["page_count"])
    reqs = (read.get("requirements") if read.get("requirements") else None) or n["requirements"]
    reqs = normalise_read({"requirements": reqs})["requirements"]

    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)
    doc.add_heading(title or "Tender brief", level=1)
    doc.add_paragraph("Tender brief from BidBharo").runs[0].italic = True
    if read.get("summary"):
        doc.add_paragraph(str(read["summary"]))

    rows = [(label, _fact_text(k, facts[k])) for k, label in FACT_LABELS if facts.get(k)]
    if rows:
        doc.add_heading("Key facts", level=2)
        table = doc.add_table(rows=0, cols=2)
        table.style = "Light Grid Accent 1"
        for label, value in rows:
            cells = table.add_row().cells
            cells[0].text, cells[1].text = label, value

    if reqs:
        doc.add_heading("Main requirements", level=2)
        for r in reqs:
            doc.add_paragraph(r["text"] + (f" (p. {r['page']})" if r["page"] else ""), style="List Bullet")
    risks = [x for x in read.get("key_risks") or [] if isinstance(x, str) and x.strip()]
    if risks:
        doc.add_heading("Points to check before you bid", level=2)
        for r in risks[:6]:
            doc.add_paragraph(r, style="List Bullet")

    doc.add_heading("Next step", level=2)
    doc.add_paragraph("Add your turnover, past works and registrations in BidBharo. Each requirement above is then "
                      "checked against your papers, with the page it came from.")
    p = doc.add_paragraph(DISCLAIMER)
    p.runs[0].italic = True
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
