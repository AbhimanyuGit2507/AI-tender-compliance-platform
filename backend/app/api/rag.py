"""
BidKaro — RAG / Copilot Chat Router
POST /api/rag/{tender_id}/query   — Single Q&A query
POST /api/rag/{tender_id}/stream  — SSE streaming answer
"""
from __future__ import annotations

import re
import uuid

import structlog
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models import CreditLedgerEntry, Tender
from app.services import credits as credits_svc
from app.services.llm_router import AI_UNAVAILABLE_DETAIL, LLMUnavailableError
from app.services.rag_hybrid import HybridRAGService

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/rag", tags=["rag"])

COPILOT_QUERY_COST_CREDITS = credits_svc.PRODUCT_COSTS["question"]


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=2000)
    top_k: int = Field(default=6, ge=1, le=20)
    include_superseded: bool = False
    language: str = Field(default="en", pattern="^(en|hi|hinglish)$")


@router.post("/{tender_id}/query")
async def rag_query(
    tender_id: uuid.UUID,
    body: QueryRequest,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """
    Run a hybrid RAG query against the tender's knowledge base.
    Charges the "question" stage (1 credit) atomically before the LLM call; refunded if the AI fails.
    Returns the grounded answer + source citations.
    """
    owned = await db.execute(
        select(Tender.id).where(Tender.id == tender_id, Tender.tenant_id == user.tenant_id)
    )
    if owned.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Tender not found")

    # Reserve the credit atomically BEFORE the LLM call (raises 402 when short).
    charge = await credits_svc.charge(db, user.tenant_id, user.user_id, "question", tender_id)
    await db.commit()

    rag = HybridRAGService(db)
    try:
        result = await rag.query(
            question=body.question,
            tenant_id=user.tenant_id,
            tender_id=tender_id,
            top_k=body.top_k,
            include_superseded=body.include_superseded,
            language=body.language,
        )
    except LLMUnavailableError:
        await db.rollback()
        await credits_svc.refund(db, user.tenant_id, tender_id, "question", "ai_unavailable", ledger_id=charge.ledger_id)
        await db.commit()
        raise HTTPException(status_code=503, detail=AI_UNAVAILABLE_DETAIL)
    except Exception as e:
        logger.error("rag_query_failed", error=str(e))
        await db.rollback()
        await credits_svc.refund(db, user.tenant_id, tender_id, "question", "rag_failed", ledger_id=charge.ledger_id)
        await db.commit()
        raise HTTPException(status_code=500, detail="RAG query failed")

    # Attach AI-run metadata to the debit ledger row.
    entry = await db.get(CreditLedgerEntry, charge.ledger_id)
    if entry is not None:
        entry.model_id = result.model_id
        entry.cost_inr = result.cost_inr or 0.0
        entry.latency_ms = result.latency_ms
        await db.commit()

    def format_chunk_citation(c):
        content = c.content or ""
        clean_content = re.sub(r"\s+", " ", content).strip()
        clause_ref = c.clause_ref
        clause_number = None
        if not clause_ref or clause_ref.strip() in ("Cited Clause", "Clause", "None"):
            m = re.search(r'(?:Clause|Cl\.?|Section|Sec\.?)\s*(\d+(?:\.\d+)*)', clean_content[:180], re.IGNORECASE)
            if m:
                clause_number = m.group(1)
                clause_ref = f"Clause {clause_number}"
            else:
                m2 = re.search(r'^(\d+\.\d+(?:\.\d+)*)\b', clean_content[:60])
                if m2:
                    clause_number = m2.group(1)
                    clause_ref = f"Clause {clause_number}"
                else:
                    clause_ref = f"Clause (Page {c.page_number or 1})"
        else:
            num_m = re.search(r'(\d+(?:\.\d+)*)', clause_ref)
            if num_m:
                clause_number = num_m.group(1)

        title = c.section_path or (f"{clause_ref}" if clause_ref else f"Official Specification (Page {c.page_number or 1})")
        exact_snippet = clean_content[:260] + ("..." if len(clean_content) > 260 else "")
        bbox = c.bbox if (c.bbox and len(c.bbox) == 4) else [0.08, 0.20, 0.92, 0.45]

        return {
            "id": c.id,
            "page_number": c.page_number or 1,
            "clause_ref": clause_ref,
            "clause_number": clause_number,
            "section_path": c.section_path,
            "doc_id": c.doc_id,
            "rrf_score": round(c.rrf_score, 4),
            "relevance_score": round(c.cross_encoder_score, 4) if c.cross_encoder_score is not None else round(c.rrf_score, 4),
            "title": title,
            "exact_snippet": exact_snippet,
            "snippet": exact_snippet,
            "content_preview": clean_content[:300],
            "content": content,
            "bbox": bbox,
            "cross_refs": c.cross_refs,
        }

    return {
        "answer": result.answer,
        "confidence": result.confidence,
        "citations": [format_chunk_citation(c) for c in result.chunks],
        "structured_citations": [
            {
                "source_index": cit.source_index,
                "page_number": cit.page_number,
                "clause_ref": cit.clause_ref,
                "section_path": cit.section_path,
                "snippet": cit.snippet,
                "relevance_score": cit.relevance_score,
            }
            for cit in result.citations
        ],
        "model_id": result.model_id,
        "cost_inr": round(result.cost_inr, 6),
        "latency_ms": result.latency_ms,
        "credits_deducted": charge.cost,
        "available_credits": charge.balance,
    }
