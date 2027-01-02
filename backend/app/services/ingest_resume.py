"""What a retry does not pay for again: pages and AI answers kept while a file is read; also the progress shown meanwhile."""
from __future__ import annotations

import json
from typing import Any

import structlog

from app.services.ingest_types import PageIR

logger = structlog.get_logger(__name__)


def checkpoint_key(sha256: str) -> str:
    return f"ingest-checkpoint/{sha256}.json"


def answers_key(sha256: str) -> str:
    return f"ingest-checkpoint/{sha256}.answers.json"


class ReadProgress:
    """The part of IngestionEngine that keeps a half-finished read and shows how far it is."""

    async def _save_checkpoint(self, sha256: str, page_irs: list[PageIR]) -> None:
        try:
            from app.services.storage import get_storage_backend
            await get_storage_backend().put(checkpoint_key(sha256), json.dumps([vars(p) for p in page_irs]).encode(),
                                            "application/json")
        except Exception as exc:  # a checkpoint is an optimisation, never a failure
            logger.warning("ingest_checkpoint_save_failed", error=str(exc)[:200])

    async def _load_checkpoint(self, sha256: str) -> list[PageIR] | None:
        try:
            from app.services.storage import get_storage_backend
            raw = await get_storage_backend().get(checkpoint_key(sha256))
            return [PageIR(**p) for p in json.loads(raw)]
        except Exception:
            return None

    async def _drop_checkpoint(self, sha256: str) -> None:
        from app.services.storage import get_storage_backend
        for key in (checkpoint_key(sha256), *([answers_key(sha256)] if self._answers is not None else [])):
            try:
                await get_storage_backend().delete(key)
            except Exception:
                pass

    async def _load_answers(self, sha256: str) -> dict[str, list]:
        try:
            from app.services.storage import get_storage_backend
            saved = json.loads(await get_storage_backend().get(answers_key(sha256)))
            return saved if isinstance(saved, dict) else {}
        except Exception:
            return {}

    async def _keep_answer(self, prompt_key: str, resp: Any) -> None:
        if self._answers is None or not self._answers_for:
            return
        self._answers[prompt_key] = [resp.content, resp.finish_reason]
        await self._save_answers()

    async def _forget_answer(self, raw: str) -> None:
        """A bad answer must not come back on the next attempt."""
        bad = [k for k, saved in (self._answers or {}).items() if saved[0] == raw]
        for key in bad:
            del self._answers[key]
        if bad and self._answers_for:
            await self._save_answers()

    async def _save_answers(self) -> None:
        try:
            from app.services.storage import get_storage_backend
            await get_storage_backend().put(answers_key(self._answers_for), json.dumps(self._answers).encode(), "application/json")
        except Exception as exc:  # an optimisation, never a failure
            logger.warning("ingest_answers_save_failed", error=str(exc)[:200])

    # ── Progress shown to the user ───────────────────────────────────

    def _plan(self, **totals: int) -> None:
        if self.progress:
            self.progress.plan(**totals)

    def _enter(self, stage: str, total: int | None = None) -> None:
        if self.progress:
            self.progress.start(stage, total)

    def _did(self, stage: str, n: int = 1) -> None:
        if self.progress:
            self.progress.step(stage, n)
