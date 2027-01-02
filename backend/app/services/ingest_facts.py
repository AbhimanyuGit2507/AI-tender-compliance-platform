"""Facts and conditions from the pages: asking the AI in parts, mending its answers, and choosing between rival amounts and dates."""
from __future__ import annotations

import asyncio
import re
import uuid
from datetime import datetime
from typing import Any

import structlog

from app.services.citations import normalize
from app.services.money_parse import format_inr
from app.services.nit_facts import Fact, NitFacts, amount_on_pages, date_on_pages, date_uses, labels_of_amount, same_amount
from app.services.extraction.schemas import ExtractionSchemaError, parse_header, parse_requirements
from app.services import language_read, pace, second_look
from app.services.llm_router import LLMTruncatedError, without_model
from app.services.ingest_prompts import _INSTRUCTION_TOKENS, build_header_prompt, build_requirements_prompt
from app.services.ingest_types import TenderFacts

logger = structlog.get_logger(__name__)


def split_text(text: str, limit: int) -> list[str]:
    """`text` in parts of at most `limit` characters, cut at line ends when there are any."""
    parts, rest = [], text
    while len(rest) > limit:
        at = rest.rfind("\n", limit // 2, limit)
        at = rest.rfind(" ", limit // 2, limit) if at == -1 else at
        at = limit if at == -1 else at
        parts.append(rest[:at])
        rest = rest[at:].lstrip("\n")
    return [*parts, rest] if rest or not parts else parts


def _requirement_key(title: str | None, snippet: str | None, value: Any) -> str:
    words = re.sub(r"[^0-9a-z\u0900-\u0dff]+", "", normalize(snippet))
    return words[:160] or f"{normalize(title)}|{value}"


def dedupe_requirements(rows: list[dict]) -> list[dict]:
    """Batches overlap and notices repeat themselves: the same quoted words are one requirement."""
    out: list[dict] = []
    seen: list[tuple[str, Any]] = []
    for r in rows:
        key, value = _requirement_key(r.get("title"), r.get("exact_snippet"), r.get("numeric_value")), r.get("numeric_value")
        if any(value == v and (key == k or (min(len(key), len(k)) >= 30 and (key in k or k in key))) for k, v in seen):
            continue
        seen.append((key, value))
        out.append(r)
    return out


_EARNEST = re.compile(r"earnest|\bE\.?M\.?D\b|bid\s+security|धरोहर|बयान[ाे]|बयाणा|इसारा|અર્નેસ્ટ|બાનાની", re.I)
_SECURITY = re.compile(r"perform|guarantee|\bP\.?B\.?G\b|security\s+(?:deposit|money|amount)|retention|\bSD\b|सुरक्ष|सिक्यु|सिक्यो|निष्पादन|परफॉर|गारंटी|हमी|अनामत"
                       r"|સુરક્ષા|સિક્યુ|સિક્યો|પરફોર|ગેરંટી|બાંયધરી|અનામત", re.I)


def drop_borrowed_security(facts: "TenderFacts") -> None:
    """A performance security read out of the earnest money line ("Earnest money deposit (2%)") is not one."""
    cites = facts.citations if isinstance(facts.citations, dict) else {}
    quote = (cites.get("pbg") or {}).get("source_snippet") if isinstance(cites.get("pbg"), dict) else None
    if facts.pbg_percent is not None and quote and _EARNEST.search(quote) and not _SECURITY.search(quote):
        facts.pbg_percent = None
        facts.unverified_facts.append("pbg_percent")
        cites.pop("pbg")


_ASKS = re.compile(
    r"\b(?:bidder|tenderer|contractor|agency|firm|applicant)s?\s+(?:shall|should|must|has\s+to|have\s+to)\s+(?:also\s+)?"
    r"(?:have|submit|upload|furnish|possess|produce|enclose|be\s+registered)\b|annual\s+turnover|similar\s+(?:nature\s+of\s+)?works?\b"
    r"|eligibility\s+criteria|solvency\s+certificate", re.I)


def asks_something(texts: list[str]) -> bool:
    """These pages plainly ask something of the bidder, so an answer without a single condition is a wrong one."""
    return sum(len(_ASKS.findall(t or "")) for t in texts) >= 2


async def _all_or_none(*jobs) -> list:
    """Run these side by side. One failure fails the read, so the others are stopped: nobody pays for them."""
    if len(jobs) == 1:
        return [await jobs[0]]
    tasks = [asyncio.ensure_future(j) for j in jobs]
    try:
        return await asyncio.gather(*tasks)
    except BaseException:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


class FactReading:
    """The part of IngestionEngine that asks the AI for facts and conditions and weighs them against the pages."""

    def _small_limit(self) -> int | None:
        """Tokens a minute the only AI account accepts, when that is little; None otherwise."""
        ask = getattr(getattr(self, "llm", None), "tokens_per_request", None)
        limit = ask() if callable(ask) else None
        return limit if isinstance(limit, int) else None

    def _batch_chars(self, pages: list[tuple[int, str]]) -> int:
        """Page text per AI call. On a small account the text takes under half, the answer needs the rest."""
        limit = self._small_limit()
        if not limit:
            return self.BATCH_CHARS
        chars = sum(len(t) for _, t in pages) or 1
        per_token = chars / max(1, sum(pace.tokens_of(t) for _, t in pages if t))
        return max(1_500, min(self.BATCH_CHARS, int((limit * 0.5 - _INSTRUCTION_TOKENS) * per_token)))

    @staticmethod
    def _repair_and_parse_json(raw_text: str) -> dict | None:
        """Parse a JSON object answer (code fences / a trailing comma tolerated). A truncated answer is never
        "closed" into valid JSON: that would silently drop the requirements after the cut. Returns None if invalid."""
        from app.services.extraction.schemas import _load_object
        try:
            return _load_object(raw_text)
        except ExtractionSchemaError:
            return None

    # ── Tender fact extraction via Tier 1 LLM ────────────────────────
    # Two calls: header facts, then the requirement list on its own (a long list no longer truncates the header).
    # finish_reason == "length" -> the pages are split in half and each half is asked again, once;
    # a second "length" raises LLMTruncatedError (the read fails and is refunded; nothing partial is saved).
    # An answer that is not the expected JSON is repaired once, then raises ExtractionSchemaError (same path).

    async def _extract_tender_facts(
        self,
        pages: list[tuple[int, str]],
        tenant_id: uuid.UUID | None = None,
        tender_id: uuid.UUID | None = None,
        header_pages: list[tuple[int, str]] | None = None,
    ) -> TenderFacts:
        """`pages`: every page, for the requirement list. `header_pages`: the ones that carry dates and amounts."""
        # Independent questions about the same pages: ask them together.
        head = self._cap_pages(header_pages or pages)
        self._enter("facts", len(self._batches(pages)) + len(self._header_parts(head)))
        header, requirements = await _all_or_none(
            self._extract_header(head, tenant_id, tender_id), self._extract_requirements(pages, tenant_id, tender_id))

        data = header.model_dump()
        data["category"] = None  # not a TenderFacts field
        if not data.get("detailed_scope"):
            data["detailed_scope"] = data.get("summary") or ""
        valid_fields = TenderFacts.__dataclass_fields__
        facts = TenderFacts(**{k: v for k, v in data.items() if k in valid_fields and v is not None})
        facts.raw_requirements = requirements
        return facts

    async def _look_again(self, facts: TenderFacts, page_texts: list[str], tenant_id=None, tender_id=None) -> list[str]:
        """What the header read left blank, looked for on every page (services/second_look.py). Never fails the read."""
        drop_borrowed_security(facts)

        async def ask(prompt: str) -> str:
            resp = await self._llm_json(prompt, tenant_id, tender_id)
            if resp.finish_reason == "length":
                raise LLMTruncatedError("second look answer truncated")
            return resp.content
        return await second_look.fill(facts, page_texts, ask, self.language)

    async def _extract_header(self, pages, tenant_id=None, tender_id=None):
        build, parse = build_header_prompt, parse_header
        if language := self.language:
            def build(p): return build_header_prompt(p) + language_read.header_note(language)
            def parse(raw): return parse_header(language_read.english_amounts(raw, language))
        parts = await _all_or_none(*(self._call_split_on_length(build, p, tenant_id, tender_id) for p in self._header_parts(pages)))
        answers = [a for part in parts for a in part]
        headers = [await self._parse_or_repair(a, parse, tenant_id, tender_id) for a in answers]
        merged: dict[str, Any] = {}
        for h in headers:  # first half wins; the second half only fills what the first did not state
            for k, v in h.model_dump().items():
                if merged.get(k) is None and v is not None:
                    merged[k] = v
                elif isinstance(v, list) and isinstance(merged.get(k), list):
                    merged[k] = [*merged[k], *(x for x in v if x not in merged[k])]
                elif isinstance(v, dict) and isinstance(merged.get(k), dict):
                    merged[k] = {**{x: y for x, y in v.items() if y}, **{x: y for x, y in merged[k].items() if y}}
        return type(headers[0]).model_validate(merged)

    async def _extract_requirements(
        self, pages: list[tuple[int, str]], tenant_id: uuid.UUID | None = None, tender_id: uuid.UUID | None = None,
    ) -> list[dict]:
        """Requirement list from every page: batches side by side, each split once if its answer is cut off."""
        gate = asyncio.Semaphore(self.BATCH_CONCURRENCY)
        build, parse = build_requirements_prompt, parse_requirements
        if language := self.language:
            def build(p): return build_requirements_prompt(p) + language_read.requirements_note(language)
            def parse(raw): return parse_requirements(language_read.english_amounts(raw, language))

        async def read_batch(batch: list[tuple[int, str]]) -> list[dict]:
            async with gate:
                answers = await self._call_split_on_length(build, batch, tenant_id, tender_id)
                found = [r for a in answers for r in await self._parse_or_repair(a, parse, tenant_id, tender_id)]
                if not found and asks_something(await self._all_in_english([text for _, text in batch])):
                    # Also when a repaired answer lost its list. Another model reads these pages once more.
                    logger.warning("extraction_no_conditions_asking_anew", pages=[n for n, _ in batch][:20])
                    writer = (self._asked or {}).get(answers[0], (None, None))[1]
                    for a in answers:
                        await self._forget_answer(a)
                    with without_model(writer):
                        answers = await self._call_split_on_length(build, batch, tenant_id, tender_id)
                    found = [r for a in answers for r in await self._parse_or_repair(a, parse, tenant_id, tender_id)]
                rows: list[dict] = []
                for r in found:
                    row = r.model_dump()
                    if not self.language:
                        row.pop("meaning_en", None)
                    # One numeric column is stored: rupees for money thresholds, else the plain number with its unit.
                    if r.numeric_value_inr is not None:
                        row["numeric_value"], row["unit"] = r.numeric_value_inr, "rupee"
                    rows.append(row)
                return rows

        results = await _all_or_none(*(read_batch(b) for b in self._batches(pages)))
        found = dedupe_requirements([r for rows in results for r in rows])
        return language_read.settle_requirements(found, self.language) if self.language else found

    def _header_parts(self, pages: list[tuple[int, str]]) -> list[list[tuple[int, str]]]:
        return self._batches(pages)[:self.HEADER_BATCHES] if self._small_limit() else [pages]

    def _batches(self, pages: list[tuple[int, str]]) -> list[list[tuple[int, str]]]:
        """Pages grouped to BATCH_CHARS. A page longer than that (a Word file) is cut at line ends, keeping its number."""
        batches: list[list[tuple[int, str]]] = []
        current: list[tuple[int, str]] = []
        size, most = 0, self._batch_chars(pages)
        for n, text in pages:
            for part in split_text(text or "", most):
                if current and size + len(part) > most:
                    batches.append(current)
                    last_n, last_text = current[-1]
                    tail = last_text[-self.BATCH_OVERLAP_CHARS:]
                    current, size = [(last_n, tail)], len(tail)
                current.append((n, part))
                size += len(part)
        if current:
            batches.append(current)
        return batches

    def _fit_budget(self, pages: list[tuple[int, str]], scores: dict[int, float]) -> tuple[list[tuple[int, str]], list[int]]:
        """Every page, unless the file is beyond MAX_BATCHES: then the least relevant pages are left out and named."""
        most = self.MAX_SMALL_BATCHES if self._small_limit() else self.MAX_BATCHES
        budget = most * (self._batch_chars(pages) - self.BATCH_OVERLAP_CHARS)
        total = sum(len(t) for _, t in pages)
        left_out: list[int] = []
        for n, text in sorted(pages, key=lambda p: (scores.get(p[0], 0.0), -p[0])):
            if total <= budget:
                break
            left_out.append(n)
            total -= len(text)
        gone = set(left_out)
        return [p for p in pages if p[0] not in gone], sorted(left_out)

    @staticmethod
    def _say_unreadable(facts: TenderFacts, key: str, title: str, value: Any, found: NitFacts) -> None:
        """A blank fact in a file with damaged Hindi letters: "not found" would sound as if the notice did not state it."""
        if value is None and found.unreadable and key not in facts.fact_notes:
            shown = ", ".join(map(str, found.unreadable[:6])) + (" and more" if len(found.unreadable) > 6 else "")
            facts.fact_notes[key] = (f"The Hindi text on page{'s' if len(found.unreadable) > 1 else ''} {shown} cannot be read correctly from this file. "
                                     f"Look up the {title} in the document yourself.")

    @staticmethod
    def _settle_amount(facts: TenderFacts, name: str, key: str, label: str, title: str, rule: Fact | None, found: NitFacts,
                       value: Any, quote: str | None, pages: list[str]) -> Any:
        cites = facts.citations
        if value == 0 and not quote:  # "no EMD" must be the notice's own words: a bare 0 is how the AI says it found nothing
            cites.pop(key, None)
            value = None

        def blank(note: str) -> None:
            cites.pop(key, None)
            facts.unverified_facts.append(name)
            facts.fact_notes[key] = note

        def several(values: list) -> None:
            blank(f"The notice gives several amounts for {title}: {', '.join(format_inr(v) for v in values[:6])}. Check which one applies to you.")

        if label in found.several and len(found.several[label]) == 1:
            return blank(f"We read {format_inr(found.several[label][0])} as the {title}, which cannot be right next to the EMD. Check it in the notice.")
        if label in found.several:
            return several(found.several[label])
        if value is None or not amount_on_pages(value, pages):
            if value is not None:
                facts.unverified_facts.append(name)
                cites.pop(key, None)
            if rule is None:
                return None
            cites[key] = rule.citation()
            return rule.value
        names = labels_of_amount(value, pages) if value else {label}
        if rule is not None:
            if rule.note and rule.note.startswith(f"{format_inr(value)} + "):
                cites[key] = rule.citation()
                return rule.value  # the fee before GST; the notice also gives what must be paid
            if same_amount(rule.value, value):
                if not (quote and amount_on_pages(value, [quote])):
                    cites[key] = rule.citation()
                return value
            if label in names and value not in found.not_this.get(label, ()):
                return several([rule.value, value])
            cites[key] = rule.citation()
            return rule.value
        if value in found.not_this.get(label, ()) or (names and None not in names and label not in names):
            return blank(f"We could not tell the {title} from other amounts in the notice. Check it yourself.")
        if label not in names:
            facts.fact_notes[key] = f"The notice does not clearly name this amount as the {title}. Check it before you use it."
        return value

    @staticmethod
    def _settle_closing(facts: TenderFacts, found: NitFacts, closing: datetime | None, quote: str | None, pages: list[str]) -> datetime | None:
        cites, rule = facts.citations, found.closing_at

        def blank(note: str) -> None:
            cites.pop("closing_at", None)
            facts.unverified_facts.append("closing_at")
            facts.fact_notes["closing_at"] = note

        def two_times(times: set[datetime]) -> None:
            if len(times) > 1:
                facts.fact_notes["closing_at"] = (
                    f"The notice gives {' and '.join(f'{t:%H:%M}' for t in sorted(times))} for {min(times):%d %b %Y}. We kept the earlier one. Check it.")

        if days := found.several.get("closing"):
            return blank(f"The notice gives several last dates: {', '.join(f'{d:%d %b %Y}' for d in days[:5])}. Check which one is for submitting the bid.")
        if closing is not None and not date_on_pages(closing, pages):
            facts.unverified_facts.append("closing_at")
            closing = None
        if rule is not None:
            times = {t for t in found.closing_times if t.date() == rule.value.date()}
            if closing is not None and closing.date() == rule.value.date():
                # the AI may have read a time in words the rules do not know; it counts only as the deadline's own time
                stated = {d.value for d, _, kind in date_uses([quote or ""]) if kind not in ("other", "opening") and d.has_time}
                if closing in stated:
                    times.add(closing)
            two_times(times)
            kept = min(times) if times else rule.value
            if kept == rule.value or not quote:
                cites["closing_at"] = rule.citation()
            return kept
        if closing is None:
            cites.pop("closing_at", None)
            return None
        uses = [(d, kind) for d, _, kind in date_uses(pages) if d.value.date() == closing.date()]
        if not any(kind in ("strong", "weak") for _, kind in uses):
            return blank(f"The notice mentions {closing:%d %b %Y}, but not clearly as the last date to submit the bid. Check it yourself.")
        return closing

    def _cap_pages(self, pages: list[tuple[int, str]]) -> list[tuple[int, str]]:
        budget = self.settings.max_extraction_tokens * 4
        out: list[tuple[int, str]] = []
        for n, text in pages:
            if budget <= 0:
                break
            out.append((n, (text or "")[:budget]))
            budget -= len(text or "")
        return out

    async def _call_split_on_length(self, build_prompt, pages, tenant_id, tender_id, depth: int = 0) -> list[str]:
        resp = await self._llm_json(build_prompt(pages), tenant_id, tender_id)
        self._did("facts")
        if resp.finish_reason != "length":
            return [resp.content]
        if depth >= (3 if self._small_limit() else 1):  # a small account leaves less room for each answer
            raise LLMTruncatedError(f"extraction answer truncated {'twice' if depth == 1 else 'again'} (finish_reason=length)")
        if len(pages) < 2:  # one long page (a Word file): halve its text
            n, text = pages[0]
            halves = split_text(text, max(1, len(text) // 2 + 1))
            if len(halves) < 2:
                raise LLMTruncatedError("extraction answer truncated (finish_reason=length) on a single page")
            pages = [(n, half) for half in halves]
        mid = len(pages) // 2
        logger.warning("extraction_truncated_splitting", pages=len(pages))
        if self.progress:
            self.progress.add("facts", 2)
        answers: list[str] = []
        for half in (pages[:mid], pages[mid:]):
            answers += await self._call_split_on_length(build_prompt, half, tenant_id, tender_id, depth + 1)
        return answers

    async def _parse_or_repair(self, raw: str, parse, tenant_id, tender_id):
        try:
            return parse(raw)
        except ExtractionSchemaError as first:
            logger.warning("extraction_schema_error_repairing", error=str(first)[:300])
            await self._forget_answer(raw)
            question, writer = (self._asked or {}).get(raw, (None, None))
            repair = (
                f"Your previous answer could not be parsed: {first}.\n"
                "Return the same content as ONE valid JSON object only (no prose, no code fences).\n\n"
                f"PREVIOUS ANSWER:\n{(raw or '')[:12000]}"
            )
            # A model that breaks its JSON breaks it again: another one repairs it, and if that fails too, another one
            # reads those pages anew. One bad answer must not throw the whole tender away.
            for prompt in (repair, question):
                with without_model(writer):
                    resp = await self._llm_json(prompt, tenant_id, tender_id)
                if resp.finish_reason == "length":
                    raise LLMTruncatedError("repair answer truncated (finish_reason=length)")
                try:
                    return parse(resp.content)
                except ExtractionSchemaError as again:
                    await self._forget_answer(resp.content)
                    if prompt is question or question is None:
                        raise
                    logger.warning("extraction_repair_failed_asking_anew", error=str(again)[:300], model=resp.model_id)
                    writer = resp.model_id
