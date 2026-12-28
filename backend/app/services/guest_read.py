"""
The free read for a visitor without an account: the work, authority, dates, EMD and main requirements of one PDF.

The dates and amounts come from the same rules a customer's tender gets, and the AI's values stand only when the notice
says them. One broken AI answer is asked again of another model; when none answers, the visitor still gets what the rules
found on the pages, and is told that the rest is missing.
"""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Any

import structlog

from app.services.citations import RELOCATED, VERIFIED, PageIndex, normalize, verify
from app.services.document_classifier import tender_evidence
from app.services.money_parse import find_money
from app.services.nit_facts import amount_on_pages, damaged_hindi, date_on_pages, find_facts, labels_of_amount
from app.services.tender_brief import normalise_read

logger = structlog.get_logger(__name__)

MAX_PAGES = 60
MAX_CHARS = 12_000
TRIES = 3
PATIENCE = 75.0  # seconds a visitor waits for the AI before the rules answer alone
ANSWER_TOKENS = 3500  # some models think before they write, and that counts too: with 1,400 their answer was cut off
PARTIAL_SUMMARY = ("Our AI reader is busy, so this shows only the dates and amounts found on the pages. Your free read is still "
                   "available: try again in a few minutes for the list of requirements.")
_ASKS_RE = re.compile(
    r"eligib|qualif|turn\s*-?over|similar\s+(?:nature|work)|earnest\s+money|\bEMD\b|bid\s+security|solvency|net\s*worth|last\s+date|closing\s+date|"
    r"estimated\s+cost|registration|experience|पात्रता|धरोहर|टर्नओवर|अनुमानित|अंतिम\s*तिथि|अनुभव", re.I)


class NoText(Exception):
    """A scan or a damaged file."""


class NotATender(Exception):
    """A readable file that says nothing about a tender."""


@dataclass
class GuestRead:
    title: str | None = None
    summary: str = ""
    facts: dict[str, Any] = field(default_factory=dict)
    requirements: list[dict] = field(default_factory=list)
    key_risks: list[str] = field(default_factory=list)
    page_count: int = 0
    word_count: int = 0
    partial: bool = False  # the AI did not answer: rules only


def pages_of(pdf: bytes) -> tuple[list[str], int]:
    """(text of the first pages, with old Hindi fonts in real Hindi; number of pages in the file)"""
    import pymupdf

    from app.services import legacy_fonts
    try:
        with pymupdf.open(stream=pdf, filetype="pdf") as doc:
            if doc.needs_pass:
                raise NoText
            out = []
            for i in range(min(len(doc), MAX_PAGES)):
                text = doc[i].get_text() or ""
                try:
                    text = legacy_fonts.convert_page(doc[i], text) or text
                except Exception as exc:  # the plain text is still there
                    logger.warning("guest_old_font_failed", error=str(exc)[:200])
                out.append(text.replace("\x00", ""))
            total = len(doc)
    except NoText:
        raise
    except Exception as exc:
        raise NoText from exc
    if not re.search(r"\w", "".join(out)):
        raise NoText
    return out, total


def chosen_pages(pages: list[str]) -> str:
    """The first pages and those that speak of conditions, in order, up to what one question may hold."""
    order = sorted(range(len(pages)), key=lambda i: (i > 1, -min(6, len(_ASKS_RE.findall(pages[i]))), i))
    room, take = MAX_CHARS, {}
    for i in order:
        text = re.sub(r"[ \t]+", " ", pages[i]).strip()
        if text and room > 200:
            take[i] = text[:room]
            room -= len(take[i])
    return "\n\n".join(f"[p.{i + 1}] {take[i]}" for i in sorted(take))


def _prompt(excerpt: str) -> str:
    return f"""Read these pages of an Indian government tender and return ONLY one valid JSON object.

TENDER PAGES (each starts with its [p.N] marker):
{excerpt}

Use only what the text says; use null when a value is not stated. List up to 8 requirements a bidder must meet: turnover, similar works, registrations, EMD, bid validity.
{{
  "title": "name of the work, as written, or null",
  "summary": "2-3 plain English sentences: what the work is, where, and for whom",
  "authority": "issuing department or organisation, or null",
  "tender_ref": "tender / NIT number exactly as written, or null",
  "closing_date": "bid submission end date as YYYY-MM-DD, or null",
  "estimated_value": "estimated contract value as written, or null",
  "emd_amount": "earnest money deposit as written, or null",
  "requirements": [{{"text": "one requirement in plain English", "page": <page number>, "quote": "the tender's own words, copied exactly"}}],
  "key_risks": ["up to 3 terms in the text that could cost the bidder money"]
}}"""


async def _ask(excerpt: str) -> dict | None:
    from app.services.extraction.schemas import _load_object
    from app.services.llm_router import LLMTier, LLMUnavailableError, get_llm_router, without_model

    prompt, writer = _prompt(excerpt), None
    for attempt in range(TRIES):
        try:
            with without_model(writer):
                resp = await get_llm_router().generate(
                    tier=LLMTier.FAST_TEXT, system_prompt="You read tender documents. Output only one valid JSON object.",
                    prompt=prompt, user_prompt=prompt, response_json=True, max_tokens=ANSWER_TOKENS, temperature=0.1, operation_type="guest_read")
            data = _load_object(resp.content)
            if isinstance(data.get("summary"), str) and data["summary"].strip():
                return data
            reason = "no summary"
        except LLMUnavailableError as exc:
            reason, resp = str(exc)[:200], None
        except (ValueError, json.JSONDecodeError) as exc:
            reason = str(exc)[:200]
        logger.warning("guest_read_asking_again", attempt=attempt + 1, reason=reason)
        writer = getattr(resp, "model_id", None)
    return None


def _on_pages(value: Any, index: PageIndex) -> bool:
    bare = re.sub(r"\W+", "", normalize(str(value or "")))
    return len(bare) >= 3 and any(bare in re.sub(r"\W+", "", page) for page in index.norm)


def _legible(pages: list[str]) -> PageIndex:
    """Without the pages whose Hindi letters came out of the file damaged: a name copied from there is no name."""
    return PageIndex([p for p in pages if not damaged_hindi(p)])


def _requirement(item: Any, pages: list[str], index: PageIndex) -> dict | None:
    """The requirement with the page it was found on; None when it names money the notice never does."""
    if isinstance(item, str):
        item = {"text": item}
    if not isinstance(item, dict) or not isinstance(item.get("text"), str) or not item["text"].strip():
        return None
    text = item["text"].strip()
    if any(not amount_on_pages(m.value, pages) for m in find_money(text)):
        return None
    place = verify(item.get("quote") or text, item.get("page"), index)
    return {"text": text, "page": place.page_number if place.status in (VERIFIED, RELOCATED) else None}


def settle(data: dict | None, pages: list[str]) -> tuple[dict, list[dict]]:
    """Facts and requirements: the rules' values first, the AI's only where the notice says them."""
    from datetime import datetime

    data, index, found, clear = data or {}, PageIndex(pages), find_facts(pages), _legible(pages)
    said = normalise_read(data)["facts"]
    facts: dict[str, Any] = {k: said[k] for k in ("authority", "tender_ref") if said.get(k) and _on_pages(said[k], clear)}
    if found.closing_at:
        at = found.closing_at.value
        facts["closing_date"] = at.date().isoformat()
        if at.hour or at.minute:
            facts["closing_at"] = at.replace(tzinfo=None).isoformat(timespec="minutes") + "+05:30"
    elif "closing" not in found.several and (d := said.get("closing_date")) and date_on_pages(datetime.fromisoformat(d), pages):
        facts["closing_date"] = d
    for key, label, rule in (("estimated_value", "estimated", found.estimated_value_inr), ("emd_amount", "emd", found.emd_inr)):
        if rule and rule.value:
            facts[key] = int(rule.value)
        elif rule is None and label not in found.several and (v := said.get(key)) and label in labels_of_amount(v, pages):
            facts[key] = v  # an amount of the notice, and called by this name there
    listed = data.get("requirements") if isinstance(data.get("requirements"), list) else []
    reqs = [r for item in listed if (r := _requirement(item, pages, index))][:12]
    if not reqs:
        for rule in (found.turnover_inr or found.turnover_percent, found.similar_work):
            if rule:
                reqs.append({"text": " ".join(rule.snippet.split())[:300], "page": rule.page_number})
    return facts, reqs


async def read(pdf: bytes) -> GuestRead:
    """Raises NoText for a file without words, NotATender for another kind of file, LLMUnavailableError when neither the AI nor the rules found anything."""
    from app.services.llm_router import LLMUnavailableError

    pages, total = await asyncio.to_thread(pages_of, pdf)
    try:
        data = await asyncio.wait_for(_ask(chosen_pages(pages)), PATIENCE)
    except asyncio.TimeoutError:
        logger.warning("guest_read_ai_too_slow")
        data = None
    facts, reqs = await asyncio.to_thread(settle, data, pages)
    if not facts and not any(r["page"] for r in reqs) and not tender_evidence("\n".join(pages)):
        raise NotATender
    if data is None and sum(k in facts for k in ("closing_date", "estimated_value", "emd_amount")) < 2:
        raise LLMUnavailableError("tier1", "AI returned no usable analysis")
    title = " ".join(str((data or {}).get("title") or "").split())
    risks = (data or {}).get("key_risks")
    return GuestRead(
        title=title[:512] if title and _on_pages(title[:60], _legible(pages)) else None,
        summary=str(data["summary"]).strip() if data else PARTIAL_SUMMARY, facts=facts, requirements=reqs,
        key_risks=[r.strip()[:300] for r in risks if isinstance(r, str) and r.strip()][:4] if isinstance(risks, list) else [],
        page_count=total, word_count=sum(len(p.split()) for p in pages), partial=data is None)
