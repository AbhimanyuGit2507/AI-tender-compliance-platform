"""
Which language a tender is read in, and the question to the user when a file turns out to be in another one.

Nothing here runs for an English tender. A notice in an Indian language is not read before the user agreed: reading it
well costs more. Until then the file waits (document "waiting", tender "needs_language"); no AI work is done on it.

tenders.language_jsonb, NULL for a tender nobody chose or found a language for:
  chosen      what the user picked at upload (a language code)
  support     language support is on; the ledger (credits.has_language) decides what it costs
  read_as     the language the notice is, or will be, read in
  detected    what the file turned out to be written in
  ask         {"detected", "kind": "add" | "switch"} while the user has not answered
  declined    the user wants the standard reading of a notice in another language
  sure        the user keeps the chosen language although the file looks like another one
  given_back  credits returned because the file was in English after all
  reread      a finished tender is being read again in a language; if that fails the old read stays
  read        a notice of this tender was read in the language it is paid for
  before      the state a read in another language started from; it comes back if that read fails
  switches    how often the language was changed (each one is a new read we pay for)
"""
from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tender, TenderDocument
from app.services import credits, jobs
from app.services.languages import ENGLISH, LANGUAGES, name_of

WAITING = "waiting"                # a document
NEEDS_LANGUAGE = "needs_language"  # a tender
MAX_SWITCHES = 3

Step = tuple[Literal["standard", "read", "ask", "english"], str | None]


def state_of(tender: Tender | None) -> dict[str, Any]:
    return dict((tender.language_jsonb if tender is not None else None) or {})


def next_step(state: dict[str, Any], detected: str | None) -> Step:
    """What to do with the tender's notice now that its language is known (None: there was too little text to tell)."""
    if state.get("support"):
        wanted = state.get("read_as")
        if state.get("sure") or detected in (None, wanted):
            return "read", wanted
        return ("english", None) if detected == ENGLISH else ("ask", detected)
    if detected in (None, ENGLISH) or state.get("declined"):
        return "standard", None
    return "ask", detected


def named(code: str | None) -> dict[str, str] | None:
    if not code:
        return None
    return {"code": code, "name": name_of(code), "native": LANGUAGES[code].native if code in LANGUAGES else name_of(code)}


def describe(tender: Tender) -> dict[str, Any] | None:
    """What the app shows; None for a tender without anything to say about its language."""
    s = state_of(tender)
    if not s:
        return None
    ask = s.get("ask")
    return {
        "support": bool(s.get("support")),
        "read_as": named(s.get("read_as")) if s.get("support") else None,
        "detected": named(s.get("detected")),
        "ask": {"kind": ask["kind"], "detected": named(ask["detected"]), "chosen": named(s.get("read_as")),
                "credits": credits.PRODUCT_COSTS["language"] if ask["kind"] == "add" else 0} if ask else None,
        "declined": bool(s.get("declined")),
        "given_back": int(s.get("given_back") or 0),
        "reread": bool(s.get("reread")),
        "can_switch": int(s.get("switches") or 0) < MAX_SWITCHES,
        "extra_percent": credits.LANGUAGE_EXTRA_PERCENT,
    }


def check_code(code: str | None) -> str | None:
    """A code from the upload list; "auto", English and nothing at all mean: find out by yourself."""
    code = (code or "").strip().lower()
    if code in ("", "auto", ENGLISH):
        return None
    if code not in LANGUAGES:
        raise HTTPException(status_code=422, detail={"code": "unknown_language", "message": "This language is not on the list."})
    return code


def choose(tender: Tender, code: str) -> None:
    """The user picked a language before the read. The caller charges it with the read (credits.charge_read)."""
    tender.language_jsonb = {"chosen": code, "support": True, "read_as": code}


async def ask(db: AsyncSession, tender: Tender, doc_id: uuid.UUID, detected: str) -> None:
    """Park this file until the user answered."""
    s = state_of(tender)
    s.update(detected=detected, ask={"detected": detected, "kind": "switch" if s.get("support") else "add"})
    tender.language_jsonb = s
    await db.execute(update(TenderDocument).where(TenderDocument.id == doc_id).values(processing_status=WAITING, processing_error=None))
    if tender.status in ("pending", "processing", NEEDS_LANGUAGE):
        tender.status = NEEDS_LANGUAGE
    await db.flush()


async def settle(db: AsyncSession, tender_id: uuid.UUID, read_in: str | None = None) -> None:
    """
    A file was read (`read_in`: a notice, read in this language) or failed. Once no notice is left to read and none was
    read in the language, the extra goes back: all of them were in English, or the one in the language could not be read.
    In a short transaction of its own, because a refund locks the company's wallet.
    """
    tender = (await db.execute(select(Tender).where(Tender.id == tender_id).with_for_update())).scalar_one_or_none()
    s = state_of(tender)
    if not s.get("support"):
        return
    if read_in:
        s.pop("before", None)
        tender.language_jsonb = {**s, "read": True, "reread": False}
        return
    docs = (await db.execute(select(TenderDocument).where(TenderDocument.tender_id == tender_id))).scalars().all()
    statuses = [d.processing_status for d in docs if d.doc_category in _notices()] or [d.processing_status for d in docs]
    if s.get("read") or not statuses or any(x in ("queued", "processing", WAITING) for x in statuses):
        return
    if any(x != "done" for x in statuses):
        await _gave_up(db, tender, "language_read_failed")
        return
    back = await credits.refund(db, tender.tenant_id, tender.id, "language", "written_in_english")
    tender.language_jsonb = {"chosen": s.get("chosen"), "detected": ENGLISH, "given_back": back}


async def _gave_up(db: AsyncSession, tender: Tender, reason: str) -> None:
    """The read in the language did not work. A language paid for and read before stays; otherwise the extra goes back."""
    s = state_of(tender)
    if s.get("before"):
        tender.language_jsonb = {**s["before"], "failed": True}
        return
    back = await credits.refund(db, tender.tenant_id, tender.id, "language", reason)
    tender.language_jsonb = {"detected": s.get("detected"), "declined": True, "given_back": back, "failed": True}


async def answer(db: AsyncSession, tender: Tender, user_id, action: str, code: str | None) -> dict[str, Any]:
    """
    The user's answer, or a change of mind later. Charges what it costs and queues the files. Does not commit.
      add      read the notice in `code` (charged once per tender)
      switch   language support is on, but for the wrong language
      decline  leave it: the standard reading, or the language chosen before
    """
    s = state_of(tender)
    question = s.get("ask")
    docs = (await db.execute(select(TenderDocument).where(TenderDocument.tender_id == tender.id))).scalars().all()
    waiting = [d for d in docs if d.processing_status == WAITING]
    if not question and (tender.status in ("pending", "processing") or await jobs.has_pending_jobs(db, [tender.id])):
        raise HTTPException(status_code=409, detail={"code": "read_in_progress", "message": "This tender is being read. Try again when it is done."})

    if waiting and await jobs.running(db, [str(d.id) for d in waiting]):  # parked a moment ago: its job is just ending
        raise HTTPException(status_code=409, detail={"code": "read_in_progress", "message": "This tender is just being prepared. Try again in a moment."})

    charged = 0
    if action == "decline":
        if not question:
            return {"credits_charged": 0, "queued": 0}
        s["sure" if question["kind"] == "switch" else "declined"] = True
        s["ask"] = None
        again = waiting
    else:
        code = check_code(code or (question or {}).get("detected"))
        if code is None:
            raise HTTPException(status_code=422, detail={"code": "language_missing", "message": "Choose the language of the notice."})
        if s.get("support") and s.get("read_as") == code and not question:
            return {"credits_charged": 0, "queued": 0}
        before = {k: v for k, v in s.items() if k not in ("before", "ask", "failed")} if s.get("support") and s.get("read") else None
        if s.get("support"):
            if int(s.get("switches") or 0) >= MAX_SWITCHES:
                raise HTTPException(status_code=409, detail={"code": "too_many_switches", "message": "The language of this tender was changed too often. Upload it again to choose another one."})
            s["switches"] = int(s.get("switches") or 0) + 1
        charged = (await credits.charge(db, tender.tenant_id, user_id, "language", tender.id)).cost
        read_before = any(d.processing_status == "done" and d.doc_category in _notices() for d in docs)
        s.update(support=True, read_as=code, ask=None, declined=False, given_back=0, reread=read_before and not waiting,
                 sure=not question and s.get("detected") not in (None, ENGLISH, code))
        s.pop("before", None)
        if before:
            s.update(before=before, read=False)
        again = waiting or [d for d in docs if not d.filename.lower().endswith((".xls", ".xlsx"))]
    tender.language_jsonb = s
    if again:
        from app.services import progress
        tender.status = "pending"
        progress.end("read", tender.id)
        for d in again:
            d.processing_status = "queued"
            await jobs.enqueue(db, jobs.KIND_INGEST_DOCUMENT, {
                "tenant_id": str(tender.tenant_id), "tender_id": str(tender.id), "doc_id": str(d.id), "storage_key": d.storage_key,
                "filename": d.filename, "doc_category": d.doc_category, "is_corrigendum": d.is_corrigendum,
                "language": bool(s.get("support")),
            }, dedupe_key=str(d.id))
    await db.flush()
    return {"credits_charged": charged, "queued": len(again)}


def _notices() -> tuple[str, ...]:
    from app.services.ingestion import PRIMARY_DOC_CATEGORIES
    return PRIMARY_DOC_CATEGORIES


async def reread_failed(db: AsyncSession, tender: Tender, reason: str) -> None:
    """Reading a finished tender in a language did not work: the read it had stays, and an extra charged for this goes back."""
    await _gave_up(db, tender, reason)
    tender.status = "ready"
    await db.execute(update(TenderDocument).where(
        TenderDocument.tender_id == tender.id, TenderDocument.processing_status.in_(("queued", "processing", "error")),
    ).values(processing_status="done", processing_error=None))
    await db.flush()
