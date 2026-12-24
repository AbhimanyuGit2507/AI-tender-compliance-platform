"""BidBharo — Removes a tender together with its files."""
from __future__ import annotations

import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BidPackFile, ComplianceResult, GeneratedDocument, KnowledgeChunk, Tender, TenderDocument, TenderRequirement
from app.services.storage import get_storage_backend

logger = structlog.get_logger(__name__)


async def delete_with_files(db: AsyncSession, tender: Tender) -> None:
    """Delete a tender, its rows, then its files. Commits first: a file is removed only once nothing points to it."""
    keys = [k for column in (TenderDocument.storage_key, GeneratedDocument.docx_storage_key, BidPackFile.storage_key)
            for k in (await db.execute(select(column).where(column.class_.tender_id == tender.id))).scalars() if k]
    for model in (KnowledgeChunk, ComplianceResult, GeneratedDocument, TenderRequirement, TenderDocument):
        await db.execute(delete(model).where(model.tender_id == tender.id))  # children first: foreign keys
    await db.delete(tender)
    await db.commit()

    still_used = set((await db.execute(select(TenderDocument.storage_key).where(TenderDocument.storage_key.in_(keys)))).scalars())
    storage = get_storage_backend()
    for key in set(keys) - still_used:
        try:
            await storage.delete(key)
        except Exception as exc:  # the tender is gone either way; the key is logged so the file can be removed
            logger.error("storage_delete_failed", key=key, error=str(exc)[:200])
