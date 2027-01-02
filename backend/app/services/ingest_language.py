"""Which language a file is read in, and its pages with their tender words in English."""
from __future__ import annotations

import asyncio
import uuid

from app.models import Tender
from app.services import language_pages, language_read, tender_language


class LanguageChoice:
    """The part of IngestionEngine that settles the language of a file."""

    # ── Notices in Indian languages ──────────────────────────────────

    async def _settle_language(self, tender: Tender | None, doc_id: uuid.UUID, found: str | None, is_notice: bool) -> bool:
        """
        Decide how this file is read, given the language it is in; sets self.language. False when the user is asked first.
        Only the notice asks. Another file of a tender with language support is read in its own language.
        """
        self.language = None
        if tender is not None and (tender.language_jsonb or found not in (None, language_pages.ENGLISH)):
            # The user may have answered while this file was being looked at. Kept locked only until the commit below.
            await self.db.refresh(tender, ["language_jsonb", "status"], with_for_update=True)
            try:
                return await self._choose_language(tender, doc_id, found, is_notice)
            finally:
                await self.db.commit()
        return await self._choose_language(tender, doc_id, found, is_notice)

    async def _choose_language(self, tender: Tender | None, doc_id: uuid.UUID, found: str | None, is_notice: bool) -> bool:
        state = tender_language.state_of(tender)
        if not is_notice:
            if state.get("support") and found in language_pages.LANGUAGES:
                self.language = found
            return True
        step, code = tender_language.next_step(state, found)
        if tender is None or step == "standard":
            if tender is not None and state and state.get("detected") != found and found:
                tender.language_jsonb = {**state, "detected": found}
            return True
        if step == "ask":
            await tender_language.ask(self.db, tender, doc_id, code)
            return False
        if step == "english":  # read as usual; tender_language.settle returns the extra if no other notice needs it
            return True
        self.language = code
        if found and state.get("detected") != found:
            tender.language_jsonb = {**state, "detected": found}
        return True

    async def _all_in_english(self, texts: list[str]) -> list[str]:
        """Page texts with their tender words in English, for rules that look for them. An English file passes unchanged."""
        if not self.language:
            return texts
        for text in texts:
            if (self.language, text) not in self._views:  # away from the event loop: a long page takes a while
                self._views[self.language, text] = (await asyncio.to_thread(language_read.english_view, text, self.language)).text
        return [self._views[self.language, t] for t in texts]
