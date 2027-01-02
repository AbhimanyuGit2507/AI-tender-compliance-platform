"""Writing what was read: the tender's own fields, its conditions, its BOQ, its searchable passages, and the reusable read of a file."""
from __future__ import annotations

import asyncio
import gc
import re
import uuid
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.boq_parse import boq_key, parse_workbook, read_workbook, same_boq, typed_rates
from app.services.citations import PageIndex, verify
from app.services.clause_split import ClauseTracker, norm_ref, split_page
from app.models import BOQItem, KnowledgeChunk, ParsedArtifact, Tender, TenderDocument, TenderRequirement
from app.services.lexical_sieve import score_page
from app.services.office_files import OfficeFileTooLarge
from app.services.search_text import tsvector
from app.services import language_read, tender_language
from app.services.lexical_sieve import extract_cross_refs
from app.services.ingest_facts import drop_borrowed_security, _requirement_key
from app.services.ingest_pages import clean_text
from app.services.ingest_prompts import reader_version
from app.services.ingest_types import IngestionUserError, PageIR, PRIMARY_DOC_CATEGORIES, TenderFacts

logger = structlog.get_logger(__name__)


def _rupees(val: Any) -> float | None:
    """A stored amount as rupees. Values are already rupees: never rescaled by size (no crore guessing)."""
    if val is None:
        return None
    try:
        num = float(str(val).replace(",", "").strip())
    except (ValueError, TypeError):
        return None
    return round(num, 2) if num > 0 else 0.0


def normalize_tender_value_to_inr(val: Any) -> float | None:
    """Estimated tender value in rupees (already rupees; kept for callers)."""
    return _rupees(val)


def normalize_emd_to_inr(val: Any, estimated_inr: float | None = None) -> float | None:
    """EMD in rupees (already rupees; `estimated_inr` is ignored: a small EMD is never read as crores)."""
    return _rupees(val)


def procurement_kind(tender_category: str | None) -> str | None:
    """"works" | "goods" | "services" from the category the NIT states; None when it does not say."""
    c = (tender_category or "").strip().lower()
    if not c:
        return None
    if any(w in c for w in ("work", "civil", "construction", "epc")):
        return "works"
    if any(w in c for w in ("good", "supply", "purchase", "procurement of material")):
        return "goods"
    if any(w in c for w in ("service", "consult", "manpower", "maintenance")):
        return "services"
    return None


def chunk_bbox(text: str, blocks: list[dict] | None) -> list[float] | None:
    """The rectangle around the page blocks this text came from; None when that is not known."""
    body = "".join(text.lower().split())
    boxes = []
    for b in blocks or []:
        words = "".join((b.get("text") or "").lower().split())
        if len(words) >= 8 and (words in body or body in words):
            boxes.append(b["bbox"])
    if not boxes:
        return None
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


async def hold_tender(db: AsyncSession, tender: Tender) -> None:
    """
    Take the tender as it stands now and hold it until the commit. Reading a file waits minutes for the AI, and
    `summary_jsonb` is written whole: without this, a corrigendum accepted meanwhile is put back to the old value.
    """
    await db.flush()
    await db.refresh(tender, with_for_update={"key_share": True})  # not in the way of rows that only point to the tender


def _is_revision(doc: TenderDocument) -> bool:
    return doc.is_corrigendum or bool(re.search(r"corrig|addend|revis|amend|शुद्धि", doc.filename or "", re.I))


def _boq_age(doc: TenderDocument) -> tuple:
    """Which of two files with the same BOQ stands: the later one; of files sent together a revision, then the Excel sheet."""
    return doc.created_at, _is_revision(doc), (doc.filename or "").lower().endswith((".xls", ".xlsx", ".xlsm"))


async def _primary_doc_id(db: AsyncSession, tender_id: uuid.UUID) -> uuid.UUID | None:
    """Primary = earliest NIT/tender-type document of the tender (else the earliest document)."""
    res = await db.execute(
        select(TenderDocument.id, TenderDocument.doc_category, TenderDocument.processing_status)
        .where(TenderDocument.tender_id == tender_id)
        .order_by(TenderDocument.created_at.asc(), TenderDocument.id.asc())
    )
    rows = res.all()
    main = [r.id for r in rows if r.doc_category in PRIMARY_DOC_CATEGORIES and r.processing_status != "rejected_invalid_doc"]
    main = main or [r.id for r in rows if r.doc_category in PRIMARY_DOC_CATEGORIES]
    return main[0] if main else (rows[0].id if rows else None)


async def _is_primary_doc(db: AsyncSession, tender_id: uuid.UUID, doc_id: uuid.UUID) -> bool:
    return await _primary_doc_id(db, tender_id) == doc_id


class ReadStorage:
    """The part of IngestionEngine that writes to the database."""

    async def _reject_document(self, classification, tenant_id, tender_id, doc_id, filename, page_irs, _report) -> dict[str, Any]:
        """Not a tender. The file is refused; the tender itself is only marked when no other file can stand for it."""
        logger.warning("non_tender_document_rejected", doc_id=str(doc_id), tender_id=str(tender_id),
                       doc_type=classification.doc_type, reason=classification.reason)
        stands = await self._other_primary_doc(tender_id, doc_id)
        if not stands:
            tender = await self.db.get(Tender, tender_id)
            if tender is not None:
                tender.status = "invalid_document"
                tender.readiness_score = 0
                tender.title = f"{classification.human_readable_type} ({filename})"[:512]
                tender.summary_jsonb = {
                    "is_invalid_doc": True,
                    "doc_type": classification.doc_type,
                    "human_readable_type": classification.human_readable_type,
                    "issuing_entity": classification.issuing_entity,
                    "identified_subject": classification.identified_subject,
                    "reason": classification.reason,
                    "suggested_action": classification.suggested_action,
                    "filename": filename,
                }
                await self.db.flush()
        await self._update_doc_status(doc_id, status="rejected_invalid_doc", error=classification.reason)
        info = {
            "is_invalid_doc": True,
            "doc_type": classification.doc_type,
            "error": classification.reason,
            "suggested_action": classification.suggested_action,
        }
        if not stands:
            _report(f"Classification Alert: {classification.human_readable_type}", 100, info)
        return {
            **info,
            "human_readable_type": classification.human_readable_type,
            "tender_kept": stands,
            "pages": len(page_irs),
            "chunks": 0,
            "requirements": 0,
        }

    async def _other_primary_doc(self, tender_id: uuid.UUID, doc_id: uuid.UUID) -> bool:
        """Another tender-type file of this tender was read, or is still waiting to be read."""
        q = select(TenderDocument.id).where(
            TenderDocument.tender_id == tender_id, TenderDocument.id != doc_id,
            TenderDocument.doc_category.in_(PRIMARY_DOC_CATEGORIES),
            TenderDocument.processing_status.in_(("queued", "processing", "done", tender_language.WAITING)),
        ).limit(1)
        return (await self.db.execute(q)).first() is not None

    async def _clear_earlier_attempt(self, doc_id: uuid.UUID) -> None:
        """Reading a file again replaces what the last read stored; it never adds a second copy."""
        await self.db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.doc_id == doc_id))
        await self.db.execute(delete(TenderRequirement).where(TenderRequirement.source_doc_id == doc_id))

    async def _record_coverage(self, tender_id: uuid.UUID, doc_id: uuid.UUID, filename: str, coverage: dict) -> None:
        """summary_jsonb.read_coverage is the main notice; read_coverage_by_doc has every file."""
        tender = await self.db.get(Tender, tender_id)
        if tender is None:
            return
        await hold_tender(self.db, tender)
        summary = dict(tender.summary_jsonb or {})
        summary["read_coverage_by_doc"] = {**(summary.get("read_coverage_by_doc") or {}), str(doc_id): {"filename": filename, **coverage}}
        if not summary.get("read_coverage") or await _primary_doc_id(self.db, tender_id) == doc_id:
            summary["read_coverage"] = coverage
        tender.summary_jsonb = summary
        await self.db.flush()

    # ── XLSX / XLS BOQ extraction ─────────────────────────────────────

    async def _ingest_boq(
        self,
        content: bytes,
        tenant_id: uuid.UUID,
        tender_id: uuid.UUID,
        doc_id: uuid.UUID,
        legacy_xls: bool = False,
        replace: bool = False,
    ) -> int:
        try:
            sheets = await asyncio.to_thread(read_workbook, content, legacy_xls)
        except OfficeFileTooLarge as exc:
            raise IngestionUserError(str(exc)) from exc
        return await self._store_boq(parse_workbook(sheets), tenant_id, tender_id, doc_id, replace=replace)

    async def _store_boq(self, boq, tenant_id: uuid.UUID, tender_id: uuid.UUID, doc_id: uuid.UUID, replace: bool = False,
                         inside: bool = False) -> int:
        """
        Store this file's BOQ lines; note on the tender whether bidders quote item rates or one percentage. Lines of the same
        BOQ in another file are not counted twice: the later file stands, and the rates the user typed move to its lines.
        `inside`: the lines were printed in the notice itself. They give way to any BOQ file, which is what the portal takes.
        """
        tender = await self.db.get(Tender, tender_id)
        if tender is None:
            return 0
        await hold_tender(self.db, tender)
        stored = (await self.db.execute(select(BOQItem).where(BOQItem.tender_id == tender_id).order_by(BOQItem.created_at))).scalars().all()
        files = {d.id: d for d in (await self.db.execute(select(TenderDocument).where(TenderDocument.tender_id == tender_id))).scalars()}
        replaced = set((tender.summary_jsonb or {}).get("boq_replaced") or [])
        mine = files.get(doc_id)
        others = {i.doc_id for i in stored} - {doc_id}
        printed = set((tender.summary_jsonb or {}).get("boq_inside") or [])
        if inside and any(str(o) not in printed for o in others):
            return 0
        gone: list[uuid.UUID] = [] if inside else [o for o in others if str(o) in printed]
        notices = {str(g) for g in gone}  # a notice is no replaced file: read again without the BOQ, its lines count again
        if boq.items and mine is not None and str(doc_id) not in replaced:
            for other in others - set(gone):
                theirs = files.get(other)
                before = theirs is None or _boq_age(theirs) < _boq_age(mine)
                if (replace and before and theirs is not None and theirs.created_at < mine.created_at) or same_boq(
                        boq.items, [i for i in stored if i.doc_id == other], revised=_is_revision(mine if before or theirs is None else theirs)):
                    if not before:
                        replaced.add(str(doc_id))
                        break
                    gone.append(other)
        stands = str(doc_id) not in replaced
        gone = gone if stands else []
        printed = (printed | {str(doc_id)} if inside else printed) - {str(g) for g in gone}
        old = [i for i in stored if i.doc_id == doc_id or i.doc_id in gone]
        rates = typed_rates(old)
        known = {boq_key(i) for i in old}
        await self.db.execute(delete(BOQItem).where(BOQItem.tender_id == tender_id, BOQItem.doc_id.in_([doc_id, *gone])))
        if stands:
            self.db.add_all([BOQItem(
                id=uuid.uuid4(), tenant_id=tenant_id, tender_id=tender_id, doc_id=doc_id, item_no=i.item_no,
                description=clean_text(i.description), unit=i.unit, quantity=i.quantity, estimated_rate=i.estimated_rate, amount=i.amount,
                quoted_rate=rates.get(boq_key(i)[:3], rates.get(boq_key(i)[1:3])),
                is_modified_by_corrigendum=bool(gone) and _is_revision(mine) and boq_key(i) not in known,
            ) for i in boq.items])
        summary = dict(tender.summary_jsonb or {})
        if gone or not stands:
            summary["boq_replaced"] = sorted(replaced | ({str(g) for g in gone} - notices))
        if printed or summary.get("boq_inside"):
            summary["boq_inside"] = sorted(printed)
        if stands and boq.items and boq.style:
            summary["boq_style"] = boq.style
        if summary != (tender.summary_jsonb or {}):
            tender.summary_jsonb = summary
        await self.db.flush()
        return len(boq.items)

    # ── Chunking with cross-references ───────────────────────────────

    async def _chunk_and_embed(
        self,
        page_irs: list[PageIR],
        tenant_id: uuid.UUID,
        tender_id: uuid.UUID,
        doc_id: uuid.UUID,
        is_corrigendum: bool,
    ) -> int:
        """Split every page at its clauses, embed, index for full-text search, and store."""
        chunks: list[KnowledgeChunk] = []
        scores: list[float] = []
        in_english: dict[uuid.UUID, str] = {}
        tracker = ClauseTracker()
        for page_ir in page_irs:
            if not page_ir.text.strip():
                continue
            page_score = score_page(page_ir.page_number, (await self._all_in_english([page_ir.text]))[0]).score
            for part in split_page(page_ir.text, tracker):
                refs = extract_cross_refs(part.text)
                english = await asyncio.to_thread(language_read.searchable, part.text, self.language) if self.language else ""
                chunks.append(KnowledgeChunk(
                    id=uuid.uuid4(),
                    tenant_id=tenant_id,
                    tender_id=tender_id,
                    doc_id=doc_id,
                    chunk_index=len(chunks),
                    page_number=page_ir.page_number,
                    clause_ref=(part.clause_ref or "")[:128] or None,
                    content=part.text,
                    # a notice in another language is also found by its tender words in English
                    search_vector=tsvector(f"{part.text}\n{english}" if english else part.text, part.headings),
                    # "Clause 4.2" as written, plus the bare "4.2" that clause_ref holds
                    cross_refs_jsonb=sorted({*refs, *(r for r in map(norm_ref, refs) if r)}),
                    bbox_jsonb=chunk_bbox(part.text, page_ir.bboxes),
                    # Corrigendum text is the newest truth: keep it searchable. Superseding the
                    # ORIGINAL clauses is done by POST /api/corrigendum/{id}/apply.
                    is_superseded=False,
                ))
                scores.append(page_score)
                if english:
                    in_english[chunks[-1].id] = english

        if not chunks:
            return 0

        # Every chunk is stored and found by its words. In a very long file only the most relevant pages also get
        # an embedding, so the read stays within a small server's CPU and memory.
        to_embed = chunks
        if len(chunks) > self.MAX_EMBEDDED_CHUNKS:
            best = sorted(range(len(chunks)), key=lambda i: -scores[i])[:self.MAX_EMBEDDED_CHUNKS]
            to_embed = [chunks[i] for i in sorted(best)]
            logger.info("embedding_limited", chunks=len(chunks), embedded=len(to_embed))

        # Micro-batch embed to keep RAM well under 512MB container limits
        BATCH_SIZE = 16
        self._enter("index", -(-len(to_embed) // BATCH_SIZE))
        try:
            for start_idx in range(0, len(to_embed), BATCH_SIZE):
                batch_chunks = to_embed[start_idx : start_idx + BATCH_SIZE]
                batch_texts = [f"{in_english[c.id]}\n{c.content}" if c.id in in_english else c.content for c in batch_chunks]
                embeddings = await self.embedder.embed_texts(batch_texts)
                for chunk, emb in zip(batch_chunks, embeddings):
                    chunk.embedding = emb
                gc.collect()
                self._did("index")
        except Exception as e:
            logger.warning("embedding_failed_proceeding_without", error=str(e))

        # Upsert to DB
        self.db.add_all(chunks)
        await self.db.flush()
        return len(chunks)

    # ── Requirement persistence ───────────────────────────────────────

    async def _persist_requirements(
        self,
        raw_requirements: list[dict],
        tenant_id: uuid.UUID,
        tender_id: uuid.UUID,
        doc_id: uuid.UUID,
        pages: PageIndex | None = None,
    ) -> int:
        # The same clause read from another file of this tender is not a second requirement.
        known = (await self.db.execute(
            select(TenderRequirement.title, TenderRequirement.exact_snippet, TenderRequirement.numeric_value)
            .where(TenderRequirement.tender_id == tender_id, TenderRequirement.is_superseded.is_(False)))).all()
        seen = {_requirement_key(t, sn, None if v is None else float(v)) for t, sn, v in known}
        reqs: list[TenderRequirement] = []
        for r in raw_requirements:
            if not isinstance(r, dict) or not r.get("title"):
                continue
            value = r.get("numeric_value")
            if _requirement_key(r["title"], r.get("exact_snippet"), None if value is None else float(value)) in seen:
                continue
            # Only a page the snippet was actually found on is stored (services/citations.py).
            cite = verify(r.get("exact_snippet"), r.get("page_number"), pages)
            reqs.append(TenderRequirement(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                tender_id=tender_id,
                category=r.get("category", "other"),
                title=str(r["title"])[:512],
                exact_snippet=r.get("exact_snippet"),
                meaning_en=r.get("meaning_en"),
                comparator=r.get("comparator"),
                numeric_value=r.get("numeric_value"),
                unit=r.get("unit"),
                is_mandatory=r.get("is_mandatory", True),
                source_doc_id=doc_id,
                clause_ref=(str(r["clause_ref"]).strip()[:128] or None) if r.get("clause_ref") else None,
                page_number=cite.page_number,
                citation_status=cite.status,
            ))
        if reqs:
            self.db.add_all(reqs)
            await self.db.flush()
        return len(reqs)

    # ── DB helpers ────────────────────────────────────────────────────

    def _reader_version(self) -> str:
        standard = reader_version()
        return language_read.reader_version(standard, self.language) if self.language else standard

    async def _get_cached_read(self, sha256: str, wants_facts: bool) -> tuple[list[PageIR], TenderFacts | None] | None:
        """
        An earlier complete read of the same file. The cache is shared by all customers, so it only ever holds what
        the file itself says, and only reads that covered every page and were made by today's prompts.
        """
        row = (await self.db.execute(
            select(ParsedArtifact).where(ParsedArtifact.file_sha256 == sha256, ParsedArtifact.is_complete.is_(True),
                                         ParsedArtifact.reader_version == self._reader_version())
        )).scalar_one_or_none()
        if row is None or not row.document_ir_jsonb:
            return None
        meta = row.extracted_metadata_jsonb
        if wants_facts and not (isinstance(meta, dict) and meta.get("title")):
            return None  # it was first uploaded as an annexure: its facts were never read
        try:
            pages = [PageIR(**p) for p in row.document_ir_jsonb]
            facts = TenderFacts(**{k: v for k, v in meta.items() if v is not None}) if wants_facts else None
        except TypeError:
            return None
        return pages, facts

    async def _save_artifact(
        self,
        file_sha256: str,
        mime_type: str,
        page_irs: list[PageIR],
        tender_facts: TenderFacts | None,
        page_scores: list,
        complete: bool = False,
    ):
        """The page count always (documents link to it); the content only when the read is complete."""
        values = dict(
            mime_type=mime_type,
            page_count=len(page_irs),
            document_ir_jsonb=[vars(p) for p in page_irs] if complete else None,
            extracted_metadata_jsonb=vars(tender_facts) if complete and tender_facts else None,
            page_scores_jsonb=[vars(s) for s in page_scores] if complete else None,
            reader_version=self._reader_version(),
            is_complete=complete,
        )
        stmt = pg_insert(ParsedArtifact).values(file_sha256=file_sha256, **values)
        if complete:
            # never swap a read that has facts for one that has none
            keep = ParsedArtifact.is_complete & (ParsedArtifact.reader_version == values["reader_version"]) & (
                ParsedArtifact.extracted_metadata_jsonb.is_not(None))
            stmt = stmt.on_conflict_do_update(index_elements=["file_sha256"], set_=values,
                                              where=None if tender_facts else ~keep)
        else:
            stmt = stmt.on_conflict_do_nothing()
        await self.db.execute(stmt)

    async def _link_artifact(self, doc_id: uuid.UUID, sha256: str):
        await self.db.execute(
            update(TenderDocument)
            .where(TenderDocument.id == doc_id)
            .values(file_sha256=sha256)
        )

    async def _update_tender_from_facts(
        self, tender_id: uuid.UUID, facts: TenderFacts, doc_category: str = "nit", doc_id: uuid.UUID | None = None,
    ):
        """
        Write the facts the document states (None is never written). Once a notice of this tender has been read, a
        later file only fills fields that are still empty: it never overwrites what the first read established.
        """
        from datetime import datetime
        closing = None
        if facts.closing_at:
            try:
                closing = datetime.fromisoformat(facts.closing_at)
                if closing.tzinfo is not None:
                    closing = closing.replace(tzinfo=None)
            except (ValueError, Exception):
                pass

        drop_borrowed_security(facts)
        est_inr = normalize_tender_value_to_inr(facts.estimated_value_inr)
        emd_inr = normalize_emd_to_inr(facts.emd_inr, est_inr)

        tender = await self.db.get(Tender, tender_id)
        if tender is None:
            return
        await hold_tender(self.db, tender)
        authoritative = not await self._tender_has_read(tender_id, doc_id, doc_category)
        again = authoritative and self.language and (tender.language_jsonb or {}).get("reread")

        # Calculate initial readiness score based on completeness
        score = 0
        if facts.title and facts.title not in ("Tender Document", "Untitled Tender"):
            score += 25
        if facts.authority:
            score += 20
        if est_inr:
            score += 20
        if emd_inr is not None:
            score += 15
        if facts.closing_at:
            score += 10
        if facts.raw_requirements:
            score += 10
        score = max(0, min(95, score - ((facts.red_flag_count or 0) * 5)))

        summary_payload = {
            "summary": facts.summary or facts.detailed_scope or None,
            "detailed_scope": facts.detailed_scope or facts.summary or None,
            "location": facts.location,
            "tender_category": facts.tender_category,
            "procurement_kind": procurement_kind(facts.tender_category),
            "tender_fee_inr": facts.tender_fee_inr,
            "tender_fee_display": facts.tender_fee_display or (
                "NIL" if facts.tender_fee_inr == 0 else (f"₹{facts.tender_fee_inr:,.0f}" if facts.tender_fee_inr else None)),
            "publish_date": facts.publish_date,
            "pre_bid_meeting_date": facts.pre_bid_meeting_date,
            "bid_opening_date": facts.bid_opening_date,
            "closing_date_text": facts.closing_at,
            "bid_validity_days": facts.bid_validity_days,
            "defect_liability_months": facts.defect_liability_months,
            "key_documents_required": facts.key_documents_required or None,
            "red_flags": facts.red_flags or None,
            "red_flag_count": facts.red_flag_count,
            "extraction_failed": facts.extraction_failed,
            "unverified_facts": facts.unverified_facts or None,
            "fact_notes": facts.fact_notes or {},
            "stated": facts.stated or None,
            "looked": facts.looked,
            "citations": facts.citations if isinstance(facts.citations, dict) and facts.citations else None,
        }
        columns = {
            "title": facts.title or None,
            "authority": facts.authority or None,
            "reference_no": facts.reference_no or None,
            "closing_at": closing,
            "estimated_value_inr": est_inr,
            "emd_inr": emd_inr,
            "pbg_percent": facts.pbg_percent,
            "contract_period_years": facts.contract_period_years,
            "evaluation_type": facts.evaluation_type,
        }

        summary = dict(tender.summary_jsonb or {})
        # What an accepted corrigendum changed stays changed: the original notice still states the old value.
        amended = set(summary.get("corrigendum_values") or {})
        for key in amended:
            columns.pop(key, None)
            summary_payload.pop(key, None)
        if "closing_at" in amended:
            summary_payload.pop("closing_date_text")
        if "tender_fee_inr" in amended:
            summary_payload.pop("tender_fee_display")
        if summary_payload["citations"]:
            kept = {k: c for k, c in (summary.get("citations") or {}).items() if isinstance(c, dict) and c.get("source") == "corrigendum"}
            summary_payload["citations"] = {**summary_payload["citations"], **kept}
        if again:  # what the first reading made of a notice it could not read well does not stay
            for k in [*summary_payload, "localized"]:
                summary.pop(k, None)
            for k in columns.keys() - {"title", "authority"}:
                setattr(tender, k, None)
        for k, v in summary_payload.items():
            if v is None:
                summary.setdefault(k, None)
            elif authoritative or summary.get(k) in (None, "", []):
                summary[k] = v
        notes = dict(summary.get("fact_notes") or {})
        for k, v in columns.items():
            if v is not None and (authoritative or getattr(tender, k) is None):
                setattr(tender, k, v)
                if not authoritative:  # a second file settled what the notice left open
                    notes.pop(k.removesuffix("_inr"), None)
        for k in amended:
            notes.pop(k.removesuffix("_inr"), None)
        summary["fact_notes"] = notes
        if authoritative or not tender.readiness_score:
            tender.readiness_score = score
        for stale in ("error", "is_invalid_doc", "doc_type", "human_readable_type", "issuing_entity", "identified_subject",
                      "reason", "suggested_action"):  # left by a refused file or a failed attempt
            summary.pop(stale, None)
        tender.summary_jsonb = summary
        tender.status = "ready"
        await self.db.flush()

    async def _tender_has_read(self, tender_id: uuid.UUID, doc_id: uuid.UUID | None, doc_category: str) -> bool:
        """Another file already spoke for this tender: a notice that was read, or (for a non-notice) one still to come."""
        states = ("done",) if doc_category == "nit" else ("done", "queued", "processing", tender_language.WAITING)
        q = select(TenderDocument.id).where(TenderDocument.tender_id == tender_id, TenderDocument.doc_category == "nit",
                                            TenderDocument.processing_status.in_(states))
        if doc_id is not None:
            q = q.where(TenderDocument.id != doc_id)
        return (await self.db.execute(q.limit(1))).first() is not None

    async def _update_doc_status(
        self, doc_id: uuid.UUID, status: str, error: str | None = None
    ):
        await self.db.execute(
            update(TenderDocument)
            .where(TenderDocument.id == doc_id)
            .values(processing_status=status, processing_error=error)
        )

    @staticmethod
    def _mime(filename: str) -> str:
        ext = Path(filename).suffix.lower()
        return {
            ".pdf": "application/pdf",
            ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ".zip": "application/zip",
        }.get(ext, "application/octet-stream")
