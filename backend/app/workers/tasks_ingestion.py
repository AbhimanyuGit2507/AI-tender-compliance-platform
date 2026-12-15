"""
BidKaro — Celery Ingestion Tasks (fast queue)
"""
from __future__ import annotations

import asyncio

import structlog

from app.services.ingestion import run_direct_ingestion
from app.workers.celery_app import celery_app

logger = structlog.get_logger(__name__)


@celery_app.task(
    name="app.workers.tasks_ingestion.ingest_document",
    bind=True,
)
def ingest_document_task(
    self,
    *,
    tenant_id: str,
    tender_id: str,
    doc_id: str,
    storage_key: str,
    filename: str,
    doc_category: str,
    is_corrigendum: bool = False,
):
    """
    Celery task: runs the same pipeline as the in-process path (run_direct_ingestion), which owns
    status transitions, progress events, and the automatic "read" credit refund on failure.
    """
    logger.info("task_start", task="ingest_document", doc_id=doc_id, tender_id=tender_id)
    return asyncio.run(run_direct_ingestion(
        tenant_id=tenant_id,
        tender_id=tender_id,
        doc_id=doc_id,
        storage_key=storage_key,
        filename=filename,
        doc_category=doc_category,
        is_corrigendum=is_corrigendum,
    ))
