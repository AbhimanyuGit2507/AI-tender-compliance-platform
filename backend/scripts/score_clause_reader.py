"""
Score the clause reader with the REAL model on the 40 open clauses in tests/clause_reader_cases.py. Needs an AI key in .env
and costs four small calls. Run it from backend/:

    .venv/bin/python -m scripts.score_clause_reader [--limit 10] [--batch 10]

The number that matters is "called harmless": an extra condition read as proof or as the same condition, which could make
a contractor confirm a row too quickly. Target: none. Until this has been run, how well the reader works is unknown.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter

from app.services import clause_reader as reader
from app.services.llm_router import get_llm_router
from tests.clause_reader_cases import CASES

HARMLESS = (reader.PROOF, reader.SAME)


def outcome(want: tuple[str, ...], got: reader.Reading | None) -> str:
    if got is None:
        return "no reading"
    if got.role in want:
        return "right"
    if got.role in HARMLESS and not set(want) & set(HARMLESS):
        return "called harmless"
    return "unclear" if got.role == reader.UNCLEAR else "wrong role"


async def score(llm, cases: list, batch: int) -> Counter:
    tally: Counter = Counter()
    for at in range(0, len(cases), batch):
        part = cases[at:at + batch]
        found = await reader.read(llm, [c[3] for c in part], tenant_id=None, tender_id=None)
        for i, (source, title, want, _) in enumerate(part, 1):
            got = (found or {}).get(i)
            said = "no answer" if found is None else outcome(want, got)
            tally[said] += 1
            print(f"{said:16} {source} | {title} | want {'/'.join(want)} got {got.role if got else '-'} | {got.check if got else ''}")
    return tally


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="only the first N clauses")
    parser.add_argument("--batch", type=int, default=10, choices=range(1, reader.MAX_ROWS + 1), metavar=f"1-{reader.MAX_ROWS}")
    args = parser.parse_args()
    tally = await score(get_llm_router(), CASES[:args.limit] if args.limit else CASES, args.batch)
    print(dict(tally))
    if tally["no answer"] == sum(tally.values()):
        print("The model answered nothing: check the key and eligibility_clause_reader.")


if __name__ == "__main__":
    asyncio.run(main())
