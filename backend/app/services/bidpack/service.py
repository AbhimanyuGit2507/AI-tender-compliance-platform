"""Loads, makes and serves the bid pack: the only place where the pack touches the database and file storage."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.office_files import open_xlsx
from app.models import (BidPack, BidPackFile, BOQItem, CompanyDocument, CompanyFact, CorrigendumChange, Instrument, ParsedArtifact, Tenant, Tender, TenderDocument,
                        TenderRequirement)
from app.services import credits, progress
from app.services.bidpack import boq_export, files, narratives, pack, render_docx, render_pdf, rules, shield
from app.services.bidpack.annexures import DocPages, read_docx_lines
from app.services.bidpack.blocks import blocks_text
from app.services.bidpack.boq_pricing import compute, is_heading, item_sort_key
from app.services.storage import get_storage_backend

logger = structlog.get_logger(__name__)

# Field names used by the first version of the compile request.
_OLD_FIELDS = {"authorized_signatory": "signatory_name", "designation": "signatory_designation", "address": "registered_address", "company_address": "registered_address",
               "age": "signatory_age", "residential_address": "signatory_address"}


async def load_inputs(db: AsyncSession, tenant_id: uuid.UUID, tender: Tender) -> pack.Inputs:
    async def rows(model: Any, *where: Any) -> list[Any]:
        return list((await db.execute(select(model).where(model.tenant_id == tenant_id, *where))).scalars().all())

    tenant = await db.get(Tenant, tenant_id)
    boq = await rows(BOQItem, BOQItem.tender_id == tender.id)
    paid = (await credits.unlocked_stages(db, tenant_id, [tender.id])).get(tender.id, [])
    return pack.Inputs(
        verdict=(tender.summary_jsonb or {}).get("eligibility_verdict") if "eligibility" in paid else None,
        tender=tender, company_name=tenant.name if tenant else "", facts=await rows(CompanyFact),
        requirements=await rows(TenderRequirement, TenderRequirement.tender_id == tender.id, TenderRequirement.is_superseded.is_(False)),
        changes=await rows(CorrigendumChange, CorrigendumChange.tender_id == tender.id, CorrigendumChange.status != "dismissed"),
        documents=sorted(await rows(TenderDocument, TenderDocument.tender_id == tender.id), key=lambda d: (d.is_corrigendum, d.doc_category != "nit", d.created_at)),
        company_docs=await rows(CompanyDocument), instruments=await rows(Instrument, Instrument.tender_id == tender.id),
        boq=sorted(boq, key=lambda i: item_sort_key(i.item_no)), files=sorted(await rows(BidPackFile, BidPackFile.tender_id == tender.id), key=lambda f: f.created_at))


async def get_pack(db: AsyncSession, tenant_id: uuid.UUID, tender_id: uuid.UUID, create: bool = False) -> BidPack | None:
    row = (await db.execute(select(BidPack).where(BidPack.tender_id == tender_id, BidPack.tenant_id == tenant_id))).scalar_one_or_none()
    if row is None and create:
        from sqlalchemy.dialects.postgresql import insert

        # Two tabs may ask at once: the second one finds the first one's row.
        await db.execute(insert(BidPack).values(id=uuid.uuid4(), tenant_id=tenant_id, tender_id=tender_id).on_conflict_do_nothing(index_elements=[BidPack.tender_id]))
        row = (await db.execute(select(BidPack).where(BidPack.tender_id == tender_id, BidPack.tenant_id == tenant_id))).scalar_one()
    return row


async def _read(key: str | None) -> bytes | None:
    if not key:
        return None
    try:
        return await get_storage_backend().get(key)
    except Exception as exc:
        logger.warning("bid_pack_file_missing", key=key[-60:], error=str(exc)[:120])
        return None


async def load_pages(db: AsyncSession, documents: list[TenderDocument]) -> list[DocPages]:
    """The text of every tender file that can hold forms or conditions, with the original bytes when still stored."""
    out: list[DocPages] = []
    for d in documents:
        name = d.filename.lower()
        if d.doc_category in pack.SKIP_CATEGORIES or name.endswith((".xls", ".xlsx", ".csv")) or not d.file_sha256:
            continue
        art = await db.get(ParsedArtifact, d.file_sha256)
        ir = (art.document_ir_jsonb if art else None) or []
        pages = ir if isinstance(ir, list) else ir.get("pages") or []
        content = await _read(d.storage_key)
        doc = DocPages(str(d.id), d.filename, [str(p.get("text") or "") for p in pages], content, d.is_corrigendum,
                       {n for n, p in enumerate(pages, 1) if "ocr" in str(p.get("extraction_method") or "")})
        if doc.is_docx:
            try:
                doc.texts = ["\n".join(read_docx_lines(content or b""))]
            except Exception as exc:
                logger.info("bid_pack_docx_unreadable", doc_id=str(d.id), error=str(exc)[:120])
        if any(t.strip() for t in doc.texts):
            out.append(doc)
    return out


async def make(db: AsyncSession, i: pack.Inputs, row: BidPack, router: Any, fields: dict[str, str] | None = None, only: str | None = None) -> list[Exception]:
    """
    Read the tender again and store what the pack is made from. The user's answers, uploads and choices stay.
    Returns the errors of written sections that could not be drafted; the rest of the pack is still good.
    `only`: a written section to draft even when the tender does not ask for it.
    """
    live = progress.current("bid_file", i.tender.id) or progress.Progress()  # shown to the user while they wait
    live.start("forms", 1)
    docs = await load_pages(db, i.documents)
    old = row.sources_jsonb or {}
    sources = await asyncio.to_thread(pack.build_sources, i, docs)
    corpus = await asyncio.to_thread(rules.Corpus, docs)
    if only and (only not in sources["asked"] or (sources["asked"][only] or {}).get("unsure")):
        sources["asked"][only] = None  # the user wants it
    unchanged = bool(old) and all(old["basis"].get(k) == sources["basis"][k] for k in ("documents", "corrigenda"))
    changes = [f"{c.field_name}: {c.updated_text}" for c in i.changes if c.updated_text]
    errors: list[Exception] = []
    earlier = old.get("narratives") or {}
    kinds = [k for k in ("methodology", "quality_safety") if k in sources["asked"]]
    live.step("forms")
    live.start("sections", sum(not (earlier.get(k) and unchanged and only != k) for k in kinds))
    for kind in kinds:
        kept = earlier.get(kind)
        if kept and unchanged and only != kind:
            sources["narratives"][kind] = kept
            continue
        try:
            sources["narratives"][kind] = await narratives.write(kind, i.tender, i.company_name, sources["profile"]["equipment"], changes, corpus, i.tender.tenant_id, router)
        except Exception as exc:
            logger.warning("bid_pack_narrative_failed", kind=kind, tender_id=str(i.tender.id), error=str(exc)[:200])
            errors.append(exc)
            if kept:
                sources["narratives"][kind] = kept
        live.step("sections")
    live.start("papers", 1)
    await db.flush()
    await db.refresh(row, with_for_update=True)  # the drafts took a minute: what was typed, chosen or priced meanwhile stays
    answers = {**{k: v for k, v in pack.saved_company_answers(i.facts).items() if k not in sources["profile"]["values"]}, **(row.answers_jsonb or {})}
    for k, v in (fields or {}).items():
        k = _OLD_FIELDS.get(k, k)
        if v and k in pack.FIELDS:
            answers[k] = pack.clean_answer(k, v)
    items, _ = await asyncio.to_thread(pack.assemble, i, sources, {}, row.options_jsonb or {}, row.pricing_jsonb or {})
    sources["labels"] = {f["key"]: f["label"] for it in items for f in it.fields}
    row.answers_jsonb = pack.keep_matching_answers(answers, old.get("labels") or sources["labels"], items)
    row.sources_jsonb = sources
    row.compiled_at = datetime.utcnow()
    return errors


def where(i: pack.Inputs, cite: dict | None) -> dict | None:
    """The citation with its file name. `openable`: the page viewer shows this file (it holds the main tender file only)."""
    if not cite:
        return None
    main = min((d for d in i.documents if d.doc_category in ("nit", "tender")), key=lambda d: d.created_at, default=None)
    doc = next((d for d in i.documents if str(d.id) == str(cite.get("doc_id"))), None)
    return {**cite, "filename": doc.filename if doc else None, "openable": bool(doc and main and doc.id == main.id and doc.filename.lower().endswith(".pdf"))}


class View:
    """The pack as it stands now: sources plus the user's answers, choices and uploads, and the checks on all of it."""

    def __init__(self, i: pack.Inputs, row: BidPack):
        self.i, self.row = i, row
        self.sources, self.answers, self.options = row.sources_jsonb or {}, row.answers_jsonb or {}, row.options_jsonb or {}
        self.items, self.price = pack.assemble(i, self.sources, self.answers, self.options, row.pricing_jsonb or {})
        self.stale = pack.stale_reasons(self.sources.get("basis"), pack.basis(i))
        self.checks = shield.run_checks(i, self.sources, self.items, self.price, self.answers, self.stale, options=self.options)

    @property
    def covers(self) -> list[dict]:
        return self.sources["covers"]["covers"]

    def item(self, item_id: str) -> pack.Item | None:
        return next((x for x in self.items if x.id == item_id), None)

    def paper(self, it: pack.Item) -> render_docx.Paper | None:
        return pack.paper_of(it, self.i, self.sources, self.answers) if it.blocks else None

    def texts(self) -> dict[str, str]:
        return {x.id: blocks_text(x.blocks) for x in self.items if x.blocks and x.state != pack.AFTER_AWARD}

    def to_api(self) -> dict:
        live = [x for x in self.items if x.state not in pack.NOT_IN_FILE]
        return {
            "compiled": True, "compiled_at": self.row.compiled_at.isoformat() + "Z", "stale": self.stale, "covers": self.covers,
            "covers_assumed": self.sources["covers"]["assumed"], "covers_source": where(self.i, self.sources["covers"]["source"]),
            "items": [{**x.to_api(), "source": where(self.i, x.source)} for x in self.items], "checks": self.checks_api(self.checks), "ready": shield.ready(self.checks),
            "ready_count": sum(x.state == pack.READY for x in live), "total_count": len(live),
            "blank_count": len({f["key"] for x in live for f in x.blanks if not x.files and not x.signed_off}),
            "options": {"jv": bool(self.options.get("jv")), "mse_claim": any(x.id == "mse_claim" for x in self.items),
                        "letter_language": self.options.get("letter_language") or "en"},
            "reviewed": pack.reviewed(self.sources, self.options), "lines": self._lines(),
            "unread": {"id": pack.unread_id(self.sources), "files": self.sources["unread"], "read": pack.unread_id(self.sources) in (self.options.get("lines") or {})} if self.sources.get("unread") else None,
            "tender_readable": self.sources.get("readable", True),
        }

    def _lines(self) -> list[dict]:
        """Lines of the tender without a paper, and what the user said about each."""
        said = self.options.get("lines") or {}
        return [{"id": x["id"], "title": x["title"], "text": x["text"], "choice": (said.get(x["id"]) or {}).get("as"),
                 "source": where(self.i, {"doc_id": x["doc_id"], "page": x["page"], "quote": x["text"]})} for x in self.sources.get("lines") or []]

    def checks_api(self, checks: list[shield.Check]) -> list[dict]:
        return [{**c.to_dict(), "citation": where(self.i, c.citation)} for c in checks]

    # ── files ──
    async def parts(self, covers: set[int] | None = None) -> tuple[list[files.Part], list[files.Part]]:
        uploads = {str(f.id): f for f in self.i.files}
        company = {str(d.id): d for d in self.i.company_docs}
        now, later = [], []
        for it in self.items:
            if it.state in (pack.LEFT_OUT, pack.CHECK_NEED) or (covers and it.cover not in covers):
                continue
            found: list[tuple[str, bytes]] = []
            for f in it.files:
                if data := await _read(uploads[f["id"]].storage_key):
                    found.append((f["filename"], data))
            if not it.files:
                for a in it.attachments:
                    if a["has_file"] and (data := await _read(company[a["id"]].storage_key)):
                        found.append((a["filename"], data))
            (later if it.state == pack.AFTER_AWARD else now).append(files.Part(it, self.paper(it), found))
        return now, later

    @property
    def _head(self) -> tuple[str, str, str]:
        ref = str(self.answers.get("tender_ref") or self.sources["tender_values"].get("tender_ref") or "")
        return ref, self.i.company_name, self.i.tender.title

    async def zip(self) -> bytes:
        now, later = await self.parts()
        todo = files.todo_paper(self.items, self.checks, self._head[0], self._head[1])
        price = await priced_boq(self.i, self.price)
        return await asyncio.to_thread(files.build_zip, self.covers, now, later, todo, *self._head, price_file=price)

    async def pdf(self, cover_no: int) -> bytes | None:
        cover = next(c for c in self.covers if c["no"] == cover_no)
        now, _ = await self.parts({cover_no})
        return await asyncio.to_thread(files.cover_pdf, cover, now, *self._head)

    async def docx(self, cover_no: int | None = None, only: str | None = None) -> bytes:
        """Our drafts in Word: the whole pack, one cover, or one paper."""
        papers = [self.paper(x) for x in self.items if x.blocks and x.state not in pack.NOT_IN_FILE and (cover_no is None or x.cover == cover_no) and (only is None or x.id == only)]
        return await asyncio.to_thread(render_docx.render, [p for p in papers if p])

    async def item_file(self, it: pack.Item, fmt: str) -> bytes | None:
        paper = self.paper(it)
        if paper is None:
            return None
        return await asyncio.to_thread(render_docx.render, [paper]) if fmt == "docx" else await asyncio.to_thread(render_pdf.render, paper)


    async def preview(self, it: pack.Item, limit: int = 12) -> tuple[list[bytes], int] | None:
        """(PNG pages, number of pages) of one draft."""
        pdf = await self.item_file(it, "pdf")
        return await asyncio.to_thread(_pictures, pdf, limit) if pdf else None


async def view(i: pack.Inputs, row: BidPack) -> View:
    """The view, made off the event loop: it reads the text of every upload."""
    return await asyncio.to_thread(View, i, row)


def _pictures(pdf: bytes, limit: int) -> tuple[list[bytes], int]:
    import pymupdf

    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        return [doc[n].get_pixmap(dpi=110, colorspace=pymupdf.csGRAY).tobytes("png") for n in range(min(limit, len(doc)))], len(doc)


async def priced_boq(i: pack.Inputs, price: dict) -> tuple[str, bytes] | None:
    """(file name, workbook) for the financial cover, once every rate is in. The user's own sheet when it can be filled."""
    if not price["complete"] or not i.boq:
        return None
    filled = await fill_boq_file(i, price)
    if filled:
        name, out = filled
        return f"Your_BOQ_with_rates{name}", out.content
    return "Price_schedule_for_your_reference.xlsx", await asyncio.to_thread(boq_export.new_workbook, i.tender, i.boq, price)


async def fill_boq_file(i: pack.Inputs, price: dict) -> tuple[str, boq_export.Filled] | None:
    """(extension, filled workbook) from the BOQ Excel the user uploaded, or None."""
    if price["basis"] != "item":
        return None
    priced = {x.doc_id for x in i.boq if not is_heading(x) and x.quoted_rate is not None}
    if len(priced) > 1:  # rates of two files: filling one of them would leave out the others
        return None
    gone = (i.tender.summary_jsonb or {}).get("boq_replaced") or []
    for d in reversed(i.documents):
        if str(d.id) in gone:
            continue
        if d.filename.lower().endswith((".xls", ".xlsx", ".xlsm")) and (content := await _read(d.storage_key)):
            out = await asyncio.to_thread(boq_export.fill_original, d.filename, content, i.boq)
            if out and not out.not_found:  # else our own price sheet, which has every rate
                return (".xlsm" if d.filename.lower().endswith(".xlsm") else ".xlsx"), out
    return None


def price_of(i: pack.Inputs, row: BidPack | None, price_rules: dict) -> dict:
    shown = {k: where(i, v) for k, v in price_rules.items()}
    return compute(i.boq, (row.pricing_jsonb if row else None) or {}, shown, i.tender.estimated_value_inr)


async def price_rules_for(db: AsyncSession, i: pack.Inputs, row: BidPack | None) -> dict:
    """What the tender says about pricing: from the pack when it is current, else read from the tender text."""
    src = row.sources_jsonb if row else None
    if src and src["basis"].get("documents") == pack.basis(i)["documents"]:
        return pack.price_rules(src)
    docs = []
    for d in i.documents:
        art = await db.get(ParsedArtifact, d.file_sha256) if d.file_sha256 and d.doc_category not in pack.SKIP_CATEGORIES else None
        ir = (art.document_ir_jsonb if art else None) or []
        pages = ir if isinstance(ir, list) else ir.get("pages") or []
        docs.append(DocPages(str(d.id), d.filename, [str(p.get("text") or "") for p in pages]))
    return await asyncio.to_thread(lambda: rules.price_rules(rules.Corpus(docs)))


def read_upload(filename: str, content: bytes) -> tuple[int | None, str]:
    """(pages, text) of a file the user uploads: 0 pages when a PDF is damaged or locked, None when it has no pages."""
    name = filename.lower()
    if b"%PDF" in content[:1024] or name.endswith(".pdf"):
        import pymupdf

        try:
            with pymupdf.open(stream=content, filetype="pdf") as doc:
                if doc.needs_pass or not len(doc):
                    return 0, ""
                return len(doc), "\n".join(p.get_text("text") for p in list(doc)[:80])[:200_000].replace("\x00", "")
        except Exception:
            return 0, ""
    if name.endswith((".xlsx", ".xlsm")):
        try:
            wb = open_xlsx(content, read_only=True, data_only=True)
            lines, size = [], 0
            for r in (r for ws in wb.worksheets[:10] for r in ws.iter_rows(max_row=2000, max_col=40, values_only=True)):
                line = " ".join(str(c)[:2000] for c in r if c is not None)  # one long shared text can sit in every cell
                lines.append(line)
                size += len(line)
                if size > 200_000:
                    break
            return None, "\n".join(x for x in lines if x)[:200_000]
        except Exception:
            return None, ""
    if name.endswith(".docx"):
        try:
            return None, "\n".join(read_docx_lines(content))[:200_000]
        except Exception:
            return None, ""
    return (1 if name.endswith(files.IMAGES) else None), ""
