"""
BidBharo — hybrid retrieval over one tender's text.

Two searches run side by side and are fused by rank (RRF, k=60):
  - meaning: pgvector cosine search on the chunk embeddings
  - words:   the full-text index of services/search_text.py; rare words count more, an exact clause number most
A local cross-encoder then orders the candidates for English questions. The chunk where an asked-for clause starts is
always kept. If embeddings are unavailable the word search alone still answers.
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.clause_split import refs_in
from app.services.embeddings import get_embedding_service
from app.services.reranker import get_reranker_service
from app.services.search_text import query_terms

logger = structlog.get_logger(__name__)

RRF_K = 60
CANDIDATES = 24


@dataclass
class RetrievedChunk:
    id: str
    content: str
    page_number: int | None
    clause_ref: str | None
    section_path: str | None
    doc_id: str | None
    rrf_score: float
    vector_rank: int | None = None
    fts_rank: int | None = None
    exact_clause: bool = False  # a clause the question names starts in this chunk
    cross_refs: list[str] = field(default_factory=list)
    bbox: list[float] | None = None
    cross_encoder_score: float | None = None


_SQL = """
WITH scope AS (
  SELECT id, search_vector, embedding FROM knowledge_chunks kc
  WHERE kc.tenant_id = :tenant_id AND kc.tender_id = :tender_id {superseded}
),
total AS (SELECT GREATEST(count(*), 1)::float AS n FROM scope),
vector_ranked AS ({vector_part}),
terms AS (
  SELECT ord, CAST(term AS tsquery) AS q, weight
  FROM unnest(CAST(:terms AS text[]), CAST(:weights AS float8[])) WITH ORDINALITY AS t(term, weight, ord)
),
hits AS (
  SELECT s.id, t.weight, ts_rank(s.search_vector, t.q) AS tf, count(*) OVER (PARTITION BY t.ord) AS df
  FROM scope s JOIN terms t ON s.search_vector @@ t.q
),
word_scores AS (
  SELECT id, sum(weight * ln(1 + (SELECT n FROM total) / df) * (1 + tf)) AS score FROM hits GROUP BY id
),
fts_ranked AS (
  SELECT id, ROW_NUMBER() OVER (ORDER BY score DESC, id) AS frank FROM word_scores ORDER BY score DESC, id LIMIT :pool
),
fused AS (
  SELECT COALESCE(v.id, f.id) AS id, v.vrank, f.frank,
         COALESCE(1.0 / (:rrf_k + v.vrank), 0.0) + COALESCE(1.0 / (:rrf_k + f.frank), 0.0) AS rrf_score
  FROM vector_ranked v FULL OUTER JOIN fts_ranked f ON v.id = f.id
),
best AS (SELECT * FROM fused ORDER BY rrf_score DESC, id LIMIT :top_k),
-- clauses that the best chunks point to ("as per clause 7.2")
linked AS (
  SELECT DISTINCT ON (target.id) target.id, b.rrf_score * 0.7 AS rrf_score
  FROM best b
  JOIN knowledge_chunks source ON source.id = b.id
  CROSS JOIN LATERAL jsonb_array_elements_text(
    CASE WHEN jsonb_typeof(source.cross_refs_jsonb) = 'array' THEN source.cross_refs_jsonb ELSE '[]'::jsonb END) AS ref(code)
  JOIN knowledge_chunks target ON target.clause_ref = ref.code AND target.tenant_id = :tenant_id
                              AND target.tender_id = :tender_id AND target.is_superseded = FALSE
  WHERE target.id NOT IN (SELECT id FROM best)
  ORDER BY target.id, b.rrf_score DESC
  LIMIT 4
),
picked AS (SELECT id, vrank, frank, rrf_score FROM best UNION ALL SELECT id, NULL, NULL, rrf_score FROM linked)
SELECT kc.id, kc.content, kc.page_number, kc.clause_ref, kc.section_path, kc.doc_id, kc.cross_refs_jsonb AS cross_refs,
       kc.bbox_jsonb AS bbox, p.vrank, p.frank, p.rrf_score,
       CASE WHEN CAST(:clause_query AS text) = '' THEN FALSE
            ELSE COALESCE(kc.search_vector @@ CAST(NULLIF(CAST(:clause_query AS text), '') AS tsquery), FALSE) END AS exact_clause
FROM picked p JOIN knowledge_chunks kc ON kc.id = p.id
ORDER BY p.rrf_score DESC, kc.chunk_index
"""
_VECTOR = """
  SELECT id, ROW_NUMBER() OVER (ORDER BY embedding <=> CAST(:embedding AS vector)) AS vrank
  FROM scope WHERE embedding IS NOT NULL ORDER BY embedding <=> CAST(:embedding AS vector) LIMIT :pool"""
_NO_VECTOR = "SELECT CAST(NULL AS uuid) AS id, CAST(NULL AS bigint) AS vrank WHERE FALSE"


class HybridRAGService:
    """Finds the parts of a tender that bear on a question."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.embedder = get_embedding_service()
        self.reranker = get_reranker_service()

    async def retrieve(
        self,
        *,
        question: str,
        tenant_id: uuid.UUID,
        tender_id: uuid.UUID,
        top_k: int = 8,
        include_superseded: bool = False,
        extra_terms: str = "",
    ) -> list[RetrievedChunk]:
        """The `top_k` chunks that best match. `extra_terms`: the same question in the document's language."""
        expanded = self._rewrite_query(extra_terms or question)
        embedding = None
        try:
            embedding = await self.embedder.embed_query(expanded)
        except Exception as exc:
            logger.warning("query_embedding_failed_words_only", error=str(exc)[:200])
        found = await self._candidates(question, extra_terms, embedding, tenant_id, tender_id, max(CANDIDATES, top_k * 2), include_superseded)
        if len(found) <= 1:
            return found
        exact = [c for c in found if c.exact_clause][:3]
        rest = [c for c in found if c not in exact]
        latin = extra_terms or question
        if rest and latin.isascii():  # the cross-encoder only knows English
            ranked = await self.reranker.rerank(latin, [{"id": c.id, "text": c.content, "chunk": c} for c in rest])
            for item in ranked:
                item["chunk"].cross_encoder_score = item.get("cross_encoder_score")
            by_model = [item["chunk"] for item in ranked]
            # fuse both orders: a small model may rank a table of figures low that both searches put first
            place = {c.id: 1 / (RRF_K + i) for i, c in enumerate(by_model)}
            for i, c in enumerate(rest):
                place[c.id] = place.get(c.id, 0.0) + 1 / (RRF_K + i)
            rest.sort(key=lambda c: -place[c.id])
        return (exact + rest)[:top_k]

    async def _candidates(self, question, extra_terms, embedding, tenant_id, tender_id, top_k, include_superseded) -> list[RetrievedChunk]:
        terms = query_terms(question, extra_terms)
        clause_query = " | ".join(f"'cl:{r}'" for r in refs_in(question))
        params = {
            "tenant_id": str(tenant_id), "tender_id": str(tender_id), "terms": [t for t, _ in terms],
            "weights": [w for _, w in terms], "pool": top_k * 2, "top_k": top_k, "rrf_k": RRF_K, "clause_query": clause_query,
        }
        if embedding is not None:
            params["embedding"] = f"[{','.join(str(x) for x in embedding)}]"
        sql = _SQL.replace("{superseded}", "" if include_superseded else "AND kc.is_superseded = FALSE").replace(
            "{vector_part}", _VECTOR if embedding is not None else _NO_VECTOR)
        rows = (await self.db.execute(text(sql), params)).fetchall()
        return [RetrievedChunk(
            id=str(r.id), content=r.content, page_number=r.page_number, clause_ref=r.clause_ref, section_path=r.section_path,
            doc_id=str(r.doc_id) if r.doc_id else None, rrf_score=float(r.rrf_score), vector_rank=r.vrank, fts_rank=r.frank,
            exact_clause=bool(r.exact_clause), cross_refs=r.cross_refs if isinstance(r.cross_refs, list) else [],
            bbox=r.bbox if isinstance(r.bbox, list) and len(r.bbox) == 4 else None,
        ) for r in rows]

    # ── Helpers ──────────────────────────────────────────────────────

    @staticmethod
    def _rewrite_query(question: str) -> str:
        """Lightweight query rewriting: expand Indian procurement abbreviations."""
        expansions = {
            "emd": "earnest money deposit EMD bid security",
            "pbg": "performance bank guarantee PBG security deposit",
            "ld": "liquidated damages LD penalty compensation delay",
            "maf": "manufacturer authorization MAF OEM certificate",
            "boq": "bill of quantities BOQ schedule of rates",
            "nit": "notice inviting tender NIT RFP",
            "dlp": "defect liability period DLP warranty maintenance",
            "msme": "MSME Udyam exemption GFR Rule 170",
            "epc": "engineering procurement construction turnkey",
            "gst": "goods and services tax GSTIN registration",
        }
        q_lower = re.sub(r"[^a-z0-9]+", " ", question.lower())
        for abbr, expansion in expansions.items():
            if f" {abbr} " in f" {q_lower} ":
                question = f"{question} ({expansion})"
        return question

    @staticmethod
    def _build_context(chunks: list[RetrievedChunk]) -> str:
        """Format chunks with clear hierarchical identifiers and page references."""
        parts = []
        for i, c in enumerate(chunks, 1):
            header = []
            if c.page_number:
                header.append(f"Page {c.page_number}")
            if c.clause_ref:
                header.append(f"Clause {c.clause_ref}")
            if c.section_path:
                header.append(f"Section: {c.section_path}")
            loc_str = " · ".join(header) if header else "Tender Clause"

            score_str = f" [Relevance: {c.cross_encoder_score:.2f}]" if c.cross_encoder_score is not None else ""
            parts.append(f"--- [Source {i} · {loc_str}{score_str}] ---\n{c.content.strip()}")
        return "\n\n".join(parts)
