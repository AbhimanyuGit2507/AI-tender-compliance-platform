"""
BidBharo — Everything a person and their companies have stored here, as one zip (Settings > Your data).

  README.txt            what is inside
  you.json              profile, choices, companies, agreements
  <company>/summary.xlsx  tenders, company details, papers, EMD, credits, payments, for reading
  <company>/data/*.json   every record, for a computer
  <company>/files/...     the papers and tender files themselves

Only companies the person owns are included. What must be paid for (services/credits.py) is included only for the
tenders it was paid for. The zip is written while it is sent, one file at a time: the server has little memory.
"""
from __future__ import annotations

import io
import json
import re
import uuid
import zipfile
from collections.abc import AsyncIterator
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import structlog
from sqlalchemy import func, select

from app.core.database import Base, get_session_factory
from app.models import (
    BidPackFile,
    CompanyDocument,
    ConsentEvent,
    GeneratedDocument,
    Tenant,
    TenantMembership,
    Tender,
    TenderComment,
    TenderDocument,
    User,
)
from app.services import credits as credits_svc
from app.services import memberships
from app.services.storage import get_storage_backend

logger = structlog.get_logger(__name__)

# Table -> the stage that must be paid for the tender before its rows are included (None: always).
TABLES: dict[str, str | None] = {
    "company_facts": None, "company_documents": None, "tenders": None, "tender_documents": None, "tender_comments": None,
    "conversations_and_messages": None, "saved_searches": None, "tender_watches": None, "instruments": None,
    "instrument_events": None, "notifications": None, "tenant_invites": None, "tenant_entitlements": None,
    "credit_ledger_and_ai_runs": None, "payment_orders": None, "audit_logs": None, "verdict_feedback": None,
    "tender_requirements": "read", "boq_items": "read", "corrigendum_changes": "read",
    "compliance_results": "eligibility",
    "generated_documents": "bid_file", "bid_packs": "bid_file", "bid_pack_files": None,
}
FILE_NAMES = {"credit_ledger_and_ai_runs": "credits", "conversations_and_messages": "questions_and_answers", "tenant_invites": "invites",
              "tenant_entitlements": "passes", "audit_logs": "activity", "instruments": "emd_and_guarantees"}
# Keys, places on our disks, our own AI costs, copies of a file's whole text.
HIDDEN = {"storage_key", "docx_storage_key", "token_hash", "idempotency_key", "dedupe_key", "metadata_jsonb", "model_id",
          "input_tokens", "output_tokens", "latency_ms", "cost_inr", "seen_irns", "extracted_text", "text_content"}


class _Sink(io.RawIOBase):
    """What the zip writes, until it is sent."""

    def __init__(self) -> None:
        self.parts: list[bytes] = []
        self.sent = 0

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:
        self.parts.append(bytes(data))
        return len(data)

    def take(self) -> bytes:
        out, self.parts = b"".join(self.parts), []
        return out


def _plain(v: Any) -> Any:
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return float(v) if isinstance(v, Decimal) else str(v)


def _json(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, indent=1, default=_plain)


def _name(text: str | None, fallback: str) -> str:
    """A name that is safe as a file or folder on any computer."""
    clean = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', "_", text or "").strip(" .")
    stem, dot, ext = clean.rpartition(".")
    return (f"{stem[:80]}{dot}{ext[:8]}" if stem else clean[:80]) or fallback


class _Names:
    """Never the same path twice, also on a computer that ignores capitals."""

    def __init__(self) -> None:
        self.used: set[str] = set()

    def free(self, folder: str, name: str) -> str:
        path, n = f"{folder}/{name}", 1
        stem, dot, ext = name.rpartition(".")
        while path.lower() in self.used:
            n += 1
            path = f"{folder}/{stem or name} ({n}){dot + ext if stem else ''}"
        self.used.add(path.lower())
        return path


async def _you(db, user: User) -> dict[str, Any]:
    roles = [{"company": t.name, "role": role} for t, role in await memberships.companies_of(db, user.id)]
    consents = (await db.execute(select(ConsentEvent).where(ConsentEvent.user_id == user.id).order_by(ConsentEvent.created_at))).scalars()
    notes = (await db.execute(select(TenderComment).where(TenderComment.user_id == user.id).order_by(TenderComment.created_at))).scalars()
    return {
        "name": user.display_name, "email": user.email, "email_confirmed": user.email_verified, "joined": user.created_at,
        "whatsapp_number": user.whatsapp_phone, "language": user.preferred_language,
        "messages": {"tender_alerts": user.tender_alerts_opt_in, "weekly_summary": user.weekly_summary_opt_in, "tips_and_offers": user.marketing_opt_in,
                     "newsletter": user.newsletter_opt_in, "whatsapp": user.whatsapp_opt_in, **(user.message_prefs or {})},
        "companies": roles,
        "agreements": [{"what": c.purpose, "how": c.channel, "yes": c.granted, "when": c.created_at, "where": c.source} for c in consents],
        "your_notes_on_tenders": [{"when": n.created_at, "clause": n.clause_ref, "note": n.body} for n in notes],
    }


async def _summary(db, tenant: Tenant) -> bytes:
    """The same records as an Excel file a person can read."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell

    book = Workbook(write_only=True)
    tables = Base.metadata.tables
    facts, papers, tenders = tables["company_facts"], tables["company_documents"], tables["tenders"]
    emd, ledger, orders = tables["instruments"], tables["credit_ledger_and_ai_runs"], tables["payment_orders"]
    sheets = (
        ("Tenders", tenders, {"Title": "title", "Reference": "reference_no", "Authority": "authority", "Closes": "closing_at", "Value Rs": "estimated_value_inr",
                              "EMD Rs": "emd_inr", "Stage": "bid_stage", "Notes": "notes", "Added": "created_at"}),
        ("Company details", facts, {"Kind": "fact_category", "What": "fact_key", "Value": "raw_value", "Valid until": "valid_until", "Checked": "verification_status"}),
        ("Papers", papers, {"File": "filename", "Kind": "doc_type", "Valid until": "expiry_date", "Added": "created_at"}),
        ("EMD and guarantees", emd, {"Kind": "kind", "Amount Rs": "amount_inr", "Reference": "reference_no", "Bank": "bank", "Issued": "issued_on",
                                     "Valid until": "expires_on", "Status": "status", "Notes": "notes"}),
        ("Credits", ledger, {"When": "created_at", "What": "operation_type", "Credits": "credits_delta", "Valid until": "expires_at"}),
        ("Payments", orders, {"When": "created_at", "Pack": "plan_name", "Rs": "amount_inr", "Status": "status", "Invoice": "invoice_no",
                              "Payment": "payment_id", "Company": "buyer_company", "GSTIN": "buyer_gstin"}),
    )
    for title, table, columns in sheets:
        sheet = book.create_sheet(title)
        sheet.append(list(columns))
        rows = await db.execute(select(*(table.c[c] for c in columns.values())).where(table.c.tenant_id == tenant.id).order_by(table.c.created_at))
        for row in rows:
            cells = []
            for v in row:
                cell = WriteOnlyCell(sheet, value=float(v) if isinstance(v, Decimal) else
                                     re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", v)[:32000] if isinstance(v, str) else v)
                if isinstance(v, str):
                    cell.data_type = "s"  # text that begins with "=" stays text
                cells.append(cell)
            sheet.append(cells)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


async def _paid(db, tenant_id) -> dict[uuid.UUID, list[str]]:
    ids = (await db.execute(select(Tender.id).where(Tender.tenant_id == tenant_id))).scalars().all()
    return await credits_svc.unlocked_stages(db, tenant_id, ids)


async def _rows(db, name: str, tenant_id, paid: dict[uuid.UUID, list[str]]) -> AsyncIterator[dict[str, Any]]:
    table, stage = Base.metadata.tables[name], TABLES[name]
    columns = [c for c in table.c if c.name not in HIDDEN and c.name != "tenant_id"]
    order = table.c.created_at if "created_at" in table.c else table.c.id
    async for row in await db.stream(select(*columns).where(table.c.tenant_id == tenant_id).order_by(order).execution_options(yield_per=200)):
        record = dict(row._mapping)
        tender = record["id"] if name == "tenders" else record.get("tender_id")
        if stage and stage not in paid.get(tender, []):
            continue
        if name == "tenders" and "read" not in paid.get(tender, []):
            record.pop("summary_jsonb")
        yield record


async def _files(db, tenant_id, paid: dict[uuid.UUID, list[str]]) -> list[tuple[str, str, str]]:
    """(folder, name, storage key) of every file the company may have."""
    out = [("company papers", _name(n, "paper"), key) for n, key in (await db.execute(
        select(CompanyDocument.filename, CompanyDocument.storage_key).where(CompanyDocument.tenant_id == tenant_id))).all() if key]
    tenders = {t.id: t for t in (await db.execute(select(Tender.id, Tender.title, Tender.summary_jsonb["itr_irn"].astext.label("irn"))
                                                  .where(Tender.tenant_id == tenant_id))).all()}

    def folder(tender_id) -> str:
        t = tenders.get(tender_id)
        return "tenders/" + _name((t.title if t else "")[:60], "tender").rstrip(" .") + f" {str(tender_id)[:4]}"

    for tender_id, name, key in (await db.execute(select(TenderDocument.tender_id, TenderDocument.filename, TenderDocument.storage_key)
                                                  .where(TenderDocument.tenant_id == tenant_id))).all():
        t = tenders.get(tender_id)
        if key and (t is None or not t.irn or "read" in paid.get(tender_id, [])):  # files from the portal come with the paid read
            out.append((folder(tender_id), _name(name, "document"), key))
    for tender_id, kind, version, key in (await db.execute(select(
            GeneratedDocument.tender_id, GeneratedDocument.doc_type, GeneratedDocument.version_num, GeneratedDocument.docx_storage_key)
            .where(GeneratedDocument.tenant_id == tenant_id))).all():
        if key and "bid_file" in paid.get(tender_id, []):
            out.append((folder(tender_id) + "/bid file", _name(f"{kind} v{version}.docx", "bid.docx"), key))
    for tender_id, name, key in (await db.execute(select(BidPackFile.tender_id, BidPackFile.filename, BidPackFile.storage_key)
                                                  .where(BidPackFile.tenant_id == tenant_id))).all():
        if key:
            out.append((folder(tender_id) + "/added to the bid", _name(name, "file"), key))
    return out


README = """Your data from BidBharo, made on {when} (Indian time).

you.json                 your name, email, choices and agreements
<company>/summary.xlsx   tenders, company details, papers, EMD, credits and payments
<company>/data           the same records and more, for a computer
<company>/files          your papers and tender files

Only companies you own are included. Results of a check that was not bought are not.
"""


async def export(user_id: uuid.UUID) -> AsyncIterator[bytes]:
    from app.services.scheduler import ist_date

    sink, names, missing = _Sink(), _Names(), []
    session, storage = get_session_factory(), get_storage_backend()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", README.format(when=f"{ist_date(datetime.utcnow()):%d %b %Y}"))
        async with session() as db:
            user = await db.get(User, user_id)
            z.writestr("you.json", _json(await _you(db, user)))
            owned = [t for t, role in await memberships.companies_of(db, user_id) if role == "owner"]
            yield sink.take()
            for tenant in owned:
                root = names.free("x", _name(tenant.name, "company").replace(".", " ").strip()).removeprefix("x/")
                z.writestr(f"{root}/summary.xlsx", await _summary(db, tenant))
                yield sink.take()
                paid = await _paid(db, tenant.id)
                for table in TABLES:
                    entry = zipfile.ZipInfo(f"{root}/data/{FILE_NAMES.get(table, table)}.json", date_time=datetime.utcnow().timetuple()[:6])
                    entry.compress_type = zipfile.ZIP_DEFLATED
                    with z.open(entry, "w") as out:
                        first = True
                        async for record in _rows(db, table, tenant.id, paid):
                            out.write(((("[\n" if first else ",\n")) + _json(record)).encode())
                            first = False
                        out.write(b"[]" if first else b"\n]")
                    yield sink.take()
                team = (await db.execute(select(User.display_name, User.email, func.coalesce(TenantMembership.role, User.role)).outerjoin(
                    TenantMembership, (TenantMembership.user_id == User.id) & (TenantMembership.tenant_id == tenant.id))
                    .where(memberships.works_in(tenant.id), User.is_anonymous.is_(False)))).all()
                z.writestr(f"{root}/data/people.json", _json([{"name": n, "email": e, "role": r} for n, e, r in team]))
                files = await _files(db, tenant.id, paid)
                await db.commit()  # the connection is not held while files are fetched
                for folder, name, key in files:
                    path = names.free(f"{root}/files/{folder}", name)
                    try:
                        content = await storage.get(key)
                    except Exception as exc:
                        logger.warning("export_file_missing", key=key, error=str(exc)[:200])
                        missing.append(path)
                        continue
                    z.writestr(path, content, zipfile.ZIP_STORED)
                    del content
                    yield sink.take()
        if missing:
            z.writestr("MISSING.txt", "These files could not be added. Download them in the app:\n" + "\n".join(missing))
    yield sink.take()
