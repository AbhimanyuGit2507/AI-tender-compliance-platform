"""
Backfill citation_status/page_number for requirements stored before citations were verified.

No AI calls: each requirement's exact_snippet is checked against the page text already cached in
parsed_artifacts (services/citations.py). Only rows with citation_status IS NULL are touched.

    python scripts/backfill_citations.py            # dry run: print what would change
    python scripts/backfill_citations.py --apply    # write
"""
import argparse
import asyncio
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import select  # noqa: E402

from app.core.database import get_session_factory  # noqa: E402
from app.models import ParsedArtifact, TenderDocument, TenderRequirement  # noqa: E402
from app.services.citations import PageIndex, verify  # noqa: E402


async def main(apply: bool) -> None:
    async with get_session_factory()() as db:
        rows = (await db.execute(
            select(TenderRequirement, ParsedArtifact.document_ir_jsonb)
            .outerjoin(TenderDocument, TenderDocument.id == TenderRequirement.source_doc_id)
            .outerjoin(ParsedArtifact, ParsedArtifact.file_sha256 == TenderDocument.file_sha256)
            .where(TenderRequirement.citation_status.is_(None))
        )).all()
        indexes: dict = {}  # source_doc_id -> PageIndex
        tally: Counter = Counter()
        for req, ir in rows:
            if req.source_doc_id not in indexes:
                pages = [p.get("text", "") for p in ir if isinstance(p, dict)] if isinstance(ir, list) else []
                indexes[req.source_doc_id] = PageIndex(pages)
            index = indexes[req.source_doc_id]
            cite = verify(req.exact_snippet, req.page_number, index)
            tally[cite.status or "nothing_to_check"] += 1
            if apply and cite.status:
                req.page_number, req.citation_status = cite.page_number, cite.status
        if apply:
            await db.commit()
        print(f"{'Applied' if apply else 'Dry run'}: {len(rows)} legacy requirements -> {dict(tally)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write changes (default: dry run)")
    asyncio.run(main(ap.parse_args().apply))
