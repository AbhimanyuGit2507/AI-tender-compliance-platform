"""
BidBharo — Ask router (questions about one tender)
POST   /api/rag/{tender_id}/stream       — answer as server-sent events; saved to the conversation
POST   /api/rag/{tender_id}/query        — the same answer in one JSON reply
GET    /api/rag/{tender_id}/messages     — the saved conversation
DELETE /api/rag/{tender_id}/messages     — clear it
GET    /api/rag/{tender_id}/suggestions  — starter questions from what the tender contains (free)
GET    /api/rag/{tender_id}/find         — the pages where words stand (free; no AI)

One credit is taken before the AI is called and given back when it fails or finds no answer in the documents.
"""
from __future__ import annotations

import asyncio
import json
import re
import uuid
from datetime import datetime, timedelta
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import db_session, get_db
from app.core.security import CurrentUser, get_current_user
from app.models import ConversationMessage, CreditLedgerEntry, Tenant, Tender
from app.services import ask
from app.services import credits as credits_svc
from app.services.languages import HINGLISH, LANGUAGES
from app.services.llm_router import AI_UNAVAILABLE_DETAIL, LLMUnavailableError

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/rag", tags=["rag"])

COPILOT_QUERY_COST_CREDITS = credits_svc.PRODUCT_COSTS["question"]
STILL_READING = {"code": "still_reading",
                 "message": "We are still reading this tender. Ask again when the read is finished. You were not charged."}
ANSWER_TIMEOUT_SECONDS = ask.ANSWER_SECONDS
KEEP_ALIVE_SECONDS = 15
MESSAGE_LIMIT = 100


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=2000)
    language: str = Field(default="en", pattern=f"^(en|{'|'.join([*LANGUAGES, HINGLISH])})$")

    @field_validator("question")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        v = v.replace("\x00", "").strip()
        if len(v) < 3:
            raise ValueError("Type a question first")
        return v


class QueryRequest(AskRequest):
    top_k: int = Field(default=6, ge=1, le=20)
    include_superseded: bool = False


async def _owned(db: AsyncSession, tender_id: uuid.UUID, user: CurrentUser) -> Tender:
    tender = (await db.execute(
        select(Tender).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id)
    )).scalar_one_or_none()
    if tender is None:
        raise HTTPException(status_code=404, detail="Tender not found")
    return tender


async def _reserve(db: AsyncSession, tender_id: uuid.UUID, user: CurrentUser) -> credits_svc.ChargeResult:
    """Ownership, readiness and one credit, in that order. Raises 404, 409 still_reading or 402."""
    tender = await _owned(db, tender_id, user)
    if await ask.is_still_reading(db, tender):
        raise HTTPException(status_code=409, detail=STILL_READING)
    charge = await credits_svc.charge(db, user.tenant_id, user.user_id, "question", tender_id)
    await db.commit()
    return charge


async def _refund(tenant_id: uuid.UUID, tender_id: uuid.UUID, charge: credits_svc.ChargeResult, reason: str) -> int:
    async with db_session() as db:
        return await credits_svc.refund(db, tenant_id, tender_id, "question", reason, ledger_id=charge.ledger_id)


def _message(m: ConversationMessage) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "role": m.role,
        "text": m.content,
        "language": m.language or "en",
        "citations": m.citations_jsonb or [],
        "followups": m.suggested_actions_jsonb or [],
        "answered": m.answered if m.role == "assistant" else None,
        "confidence": m.confidence if m.role == "assistant" else None,
        "created_at": m.created_at.isoformat() + "Z",
    }


async def _history(db: AsyncSession, tenant_id: uuid.UUID, tender_id: uuid.UUID, limit: int) -> list[ConversationMessage]:
    rows = (await db.execute(
        select(ConversationMessage)
        .where(ConversationMessage.tenant_id == tenant_id, ConversationMessage.tender_id == tender_id,
               ConversationMessage.role.in_(("user", "assistant")))
        .order_by(ConversationMessage.created_at.desc(), ConversationMessage.role.asc()).limit(limit)
    )).scalars().all()
    return list(reversed(rows))


async def _run(tenant_id: uuid.UUID, tender_id: uuid.UUID, charge: credits_svc.ChargeResult, body: AskRequest,
               top_k: int = 8, include_superseded: bool = False, on_event: ask.OnEvent | None = None) -> tuple[ask.Answer, dict[str, Any]]:
    """Write, check, save and settle one answer in its own session (it outlives the request). Refunds on any failure."""
    asked_at = datetime.utcnow()
    try:
        async with db_session() as db:
            tender = await db.get(Tender, tender_id)
            if tender is None:
                raise LookupError("the tender was deleted")
            past = [{"role": m.role, "text": m.content} for m in await _history(db, tenant_id, tender_id, ask.HISTORY_TURNS)]
            answer = await asyncio.wait_for(ask.answer_question(
                db, question=body.question, language=body.language, tender=tender, history=past, top_k=top_k,
                include_superseded=include_superseded, on_event=on_event), ANSWER_TIMEOUT_SECONDS)
            db.add(ConversationMessage(tenant_id=tenant_id, tender_id=tender_id, role="user", content=body.question,
                                       language=body.language, created_at=asked_at))
            reply = ConversationMessage(
                id=uuid.uuid4(), tenant_id=tenant_id, tender_id=tender_id, role="assistant", content=answer.text, language=body.language,
                answered=answer.answered, confidence=answer.confidence, citations_jsonb=answer.citations, suggested_actions_jsonb=answer.followups,
                created_at=max(datetime.utcnow(), asked_at + timedelta(milliseconds=1)))
            db.add(reply)
            entry = await db.get(CreditLedgerEntry, charge.ledger_id)
            if entry is not None and answer.llm is not None:  # AI-run metadata on the debit row
                entry.model_id = answer.llm.model_id
                entry.cost_inr = answer.llm.cost_inr or 0.0
                entry.latency_ms = answer.llm.latency_ms
            await db.flush()
            refunded = 0
            if not answer.answered:
                refunded = await credits_svc.refund(db, tenant_id, tender_id, "question", "no_answer_in_documents", ledger_id=charge.ledger_id)
            balance = (await db.execute(select(Tenant.credit_balance).where(Tenant.id == tenant_id))).scalar_one()
    except BaseException as exc:  # includes cancellation at shutdown: nobody pays for an answer that was not kept
        reason = "ai_unavailable" if isinstance(exc, (LLMUnavailableError, TimeoutError)) else "rag_failed"
        await asyncio.shield(_refund(tenant_id, tender_id, charge, reason))
        raise
    return answer, {
        "message_id": str(reply.id),
        "answer": answer.text,
        "answered": answer.answered,
        "confidence": answer.confidence,
        "citations": answer.citations,
        "followups": answer.followups,
        "credits_deducted": charge.cost - refunded,
        "available_credits": int(balance),
    }


_running: set[asyncio.Task] = set()  # keeps a reference: a task nobody holds can be garbage-collected mid-answer


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def start_answer(tenant_id: uuid.UUID, tender_id: uuid.UUID, charge: credits_svc.ChargeResult, body: AskRequest) -> asyncio.Queue:
    """Start answering in the background. The queue carries SSE frames, then None. Nothing waits for a reader."""
    queue: asyncio.Queue = asyncio.Queue()

    async def on_event(kind: str, data: dict) -> None:
        queue.put_nowait(_sse(kind, data))

    async def work() -> None:
        try:
            _, done = await _run(tenant_id, tender_id, charge, body, on_event=on_event)
            queue.put_nowait(_sse("done", done))
        except (LLMUnavailableError, TimeoutError):
            queue.put_nowait(_sse("error", {"code": "ai_unavailable", "detail": AI_UNAVAILABLE_DETAIL["message"], "refunded": True}))
        except Exception as exc:
            logger.error("ask_stream_failed", tender_id=str(tender_id), error=str(exc)[:300])
            queue.put_nowait(_sse("error", {"code": "ask_failed", "refunded": True,
                                            "detail": "Something went wrong while answering. You were not charged. Please ask again."}))
        finally:
            queue.put_nowait(None)

    task = asyncio.create_task(work())
    _running.add(task)
    task.add_done_callback(_running.discard)
    return queue


async def frames(queue: asyncio.Queue):
    """SSE frames for the reader. If the reader leaves, only this stops; the answer is still finished and saved."""
    while True:
        try:
            frame = await asyncio.wait_for(queue.get(), KEEP_ALIVE_SECONDS)
        except TimeoutError:
            yield ": keep-alive\n\n"
            continue
        if frame is None:
            return
        yield frame


@router.post("/{tender_id}/stream")
async def rag_stream(
    tender_id: uuid.UUID,
    body: AskRequest,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """Events: status {stage}, delta {text}, then done {...} (its answer replaces the streamed text) or error {code, detail, refunded}."""
    charge = await _reserve(db, tender_id, user)
    queue = start_answer(user.tenant_id, tender_id, charge, body)
    return StreamingResponse(frames(queue), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


@router.post("/{tender_id}/query")
async def rag_query(
    tender_id: uuid.UUID,
    body: QueryRequest,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """The same answer without streaming. Every citation carries words that are on the cited page."""
    charge = await _reserve(db, tender_id, user)
    try:
        answer, done = await _run(user.tenant_id, tender_id, charge, body, top_k=body.top_k, include_superseded=body.include_superseded)
    except (LLMUnavailableError, TimeoutError):
        raise HTTPException(status_code=503, detail=AI_UNAVAILABLE_DETAIL)
    except Exception as e:
        logger.error("rag_query_failed", error=str(e))
        raise HTTPException(status_code=500, detail="RAG query failed")

    def legacy(c: dict[str, Any]) -> dict[str, Any]:
        number = re.match(r"\d+(?:\.\d+)*", c["clause_ref"] or "")
        return {
            **c,
            "clause_number": number.group() if number else None,
            "title": c["clause_ref"] if c.get("where") == "boq" else f"Clause {c['clause_ref']}" if c["clause_ref"] else f"Page {c['page_number']}",
            "exact_snippet": c["snippet"],
        }

    llm = answer.llm
    return {
        **done,
        "citations": [legacy(c) for c in answer.citations],
        "structured_citations": [
            {"source_index": i, "page_number": c["page_number"], "clause_ref": c["clause_ref"], "section_path": None, "snippet": c["snippet"]}
            for i, c in enumerate(answer.citations, start=1)
        ],
        "model_id": llm.model_id if llm else "none",
        "cost_inr": round(llm.cost_inr, 6) if llm else 0.0,
        "latency_ms": llm.latency_ms if llm else 0,
    }


@router.get("/{tender_id}/messages")
async def rag_messages(
    tender_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user),
):
    """The last 100 messages of this tender's conversation, oldest first."""
    await _owned(db, tender_id, user)
    return {"items": [_message(m) for m in await _history(db, user.tenant_id, tender_id, MESSAGE_LIMIT)]}


@router.delete("/{tender_id}/messages")
async def rag_clear_messages(
    tender_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user),
):
    await _owned(db, tender_id, user)
    res = await db.execute(delete(ConversationMessage).where(
        ConversationMessage.tenant_id == user.tenant_id, ConversationMessage.tender_id == tender_id))
    await db.commit()
    return {"deleted": res.rowcount}


@router.get("/{tender_id}/find")
async def find_in_tender(
    tender_id: uuid.UUID, q: str = Query(..., min_length=2, max_length=120),
    db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user),
):
    """Where these words stand in the tender's files, in page order. Free; no AI."""
    await _owned(db, tender_id, user)
    return await ask.find_words(db, user.tenant_id, tender_id, q.replace("\x00", ""))


@router.get("/{tender_id}/suggestions")
async def rag_suggestions(
    tender_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(get_current_user),
):
    """Up to six starter questions this tender can answer. Free; no AI."""
    return {"items": await ask.suggestions(db, await _owned(db, tender_id, user))}
