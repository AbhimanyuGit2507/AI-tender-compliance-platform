"""
Accuracy of the reader on the golden set (backend/tests/golden/synthetic), field by field.

    python -m app.evals.golden            rules only: free, no network, what the test suite checks
    python -m app.evals.golden --llm      also runs the full AI extraction (needs an AI key; costs a few rupees)
    python -m app.evals.golden --misses   prints every wrong field

In gold.json a field that is absent is not scored; `null` means the notice does not state it, so any value is wrong.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from app.services.citations import PageIndex, verify
from app.services.document_classifier import classify_document
from app.services.nit_facts import find_facts

DEFAULT_DIR = Path(__file__).resolve().parents[2] / "tests" / "golden" / "synthetic"
MONEY = ("estimated_value_inr", "emd_inr", "tender_fee_inr", "turnover_inr")
DATES = ("closing_at", "opening_at", "pre_bid_at")
FIELDS = ("doc_type", *MONEY, "turnover_percent", *DATES, "similar_work", "clause_refs")


@dataclass
class Score:
    right: dict[str, int] = field(default_factory=dict)
    total: dict[str, int] = field(default_factory=dict)
    misses: list[str] = field(default_factory=list)

    def add(self, name: str, fieldname: str, ok: bool, expected: Any, got: Any) -> None:
        self.total[fieldname] = self.total.get(fieldname, 0) + 1
        self.right[fieldname] = self.right.get(fieldname, 0) + int(ok)
        if not ok:
            self.misses.append(f"{name}: {fieldname}: expected {expected!r}, got {got!r}")

    def accuracy(self, fieldname: str | None = None) -> float:
        if fieldname:
            return self.right.get(fieldname, 0) / max(1, self.total.get(fieldname, 0))
        return sum(self.right.values()) / max(1, sum(self.total.values()))

    def table(self) -> str:
        rows = [f"{f:22} {self.right[f]:>4}/{self.total[f]:<4} {self.accuracy(f):>6.1%}" for f in (*FIELDS, "quote_on_page") if f in self.total]
        return "\n".join([*rows, f"{'ALL':22} {sum(self.right.values()):>4}/{sum(self.total.values()):<4} {self.accuracy():>6.1%}"])


def load(directory: Path = DEFAULT_DIR) -> list[tuple[str, list[str], dict]]:
    gold = json.loads((directory / "gold.json").read_text(encoding="utf-8"))
    return [(name, (directory / f"{name}.txt").read_text(encoding="utf-8").split("\f"), g) for name, g in sorted(gold.items())]


def _same(fieldname: str, expected: Any, got: Any) -> bool:
    if expected is None or got is None:
        return expected is None and got is None
    if fieldname in MONEY:
        return abs(float(expected) - float(got)) <= 1
    if fieldname in DATES:
        return datetime.fromisoformat(expected) == got
    if fieldname == "similar_work":
        return True if expected == "any" else [tuple(p) for p in expected] == [tuple(p) for p in got]
    if fieldname == "clause_refs":
        return set(expected) <= set(got)
    return expected == got


def score_rules(directory: Path = DEFAULT_DIR) -> Score:
    """Everything that is decided without AI: classification, money, dates, requirement clauses, clause numbers."""
    score = Score()
    for name, pages, gold in load(directory):
        facts, index = find_facts(pages), PageIndex(pages)
        got: dict[str, Any] = {"doc_type": classify_document("\n".join(pages), "upload.pdf").doc_type, "clause_refs": facts.clause_refs}
        for f in (*MONEY, "turnover_percent", *DATES, "similar_work"):
            fact = getattr(facts, f)
            got[f] = fact.value if fact else None
            if fact:
                on_page = verify(fact.snippet, fact.page_number, index).status == "verified"
                score.add(name, "quote_on_page", on_page, "a quote found on its page", fact.snippet)
        for f in FIELDS:
            if f in gold:
                score.add(name, f, _same(f, gold[f], got[f]), gold[f], got[f])
    return score


async def score_llm(directory: Path = DEFAULT_DIR) -> Score:
    """The real AI extraction followed by the same checks an upload goes through."""
    from app.services.ingestion import IngestionEngine

    score = Score()
    engine = IngestionEngine(None)  # extraction itself never touches the database
    for name, pages, gold in load(directory):
        if not gold["doc_type"].startswith("tender"):
            continue
        facts = await engine._extract_tender_facts([(i, p) for i, p in enumerate(pages, start=1)])
        engine.reconcile_facts(facts, pages)
        closing = datetime.fromisoformat(facts.closing_at).replace(tzinfo=None) if facts.closing_at else None
        got = {"estimated_value_inr": facts.estimated_value_inr, "emd_inr": facts.emd_inr, "tender_fee_inr": facts.tender_fee_inr, "closing_at": closing}
        for f, value in got.items():
            if f in gold:
                score.add(name, f, _same(f, gold[f], value), gold[f], value)
        stated = [r.get("numeric_value") for r in facts.raw_requirements if "turnover" in (r.get("title") or "").lower()]
        if gold.get("turnover_inr"):
            score.add(name, "turnover_inr", any(v and abs(v - gold["turnover_inr"]) <= 1 for v in stated), gold["turnover_inr"], stated)
        if gold.get("similar_work"):
            score.add(name, "similar_work", any(r.get("category") == "experience" for r in facts.raw_requirements), "an experience requirement", None)
        index = PageIndex(pages)
        for r in facts.raw_requirements:
            on_page = verify(r.get("exact_snippet"), r.get("page_number"), index).page_number is not None
            score.add(name, "quote_on_page", on_page, "a quote found in the notice", r.get("exact_snippet"))
    return score


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    ap.add_argument("--llm", action="store_true", help="also run the full AI extraction (costs money)")
    ap.add_argument("--misses", action="store_true", help="print every wrong field")
    args = ap.parse_args()
    if not (args.dir / "gold.json").exists():
        print(f"No golden set at {args.dir}")
        return 2
    results = [("Rules (no AI)", score_rules(args.dir))]
    if args.llm:
        from app.core.config import get_settings
        s = get_settings()
        if not (s.openrouter_api_key or s.groq_api_key or s.gemini_api_key):
            print("--llm needs OPENROUTER_API_KEY, GROQ_API_KEY or GEMINI_API_KEY")
            return 2
        results.append(("Full AI extraction", asyncio.run(score_llm(args.dir))))
    for title, score in results:
        print(f"\n{title}\n{score.table()}")
        if args.misses and score.misses:
            print("\n".join(score.misses))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
