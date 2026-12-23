"""
Score Ask's second reader with the REAL model on the hand-written answers in tests/ask_cases. Needs an AI key in .env
and costs one small call per answer. Run it from backend/:

    .venv/bin/python -m scripts.score_second_reader [set_a set_b ...] [--limit 20]

The target: no wrong answer left as HIGH, no correct answer damaged. Until this has been run, how well the second
reader works is unknown; the tests only cover what happens around it.
"""
from __future__ import annotations

import argparse
import asyncio

from app.services import ask, second_reader
from app.services.llm_router import get_llm_router
from tests.ask_cases import score


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("sets", nargs="*", default=[])
    parser.add_argument("--limit", type=int, default=0, help="only the first N answers of each set")
    args = parser.parse_args()
    llm = get_llm_router()
    for name in args.sets or score.SETS:
        texts, cases = score.load(name)
        cases = cases[:args.limit] if args.limit else cases
        answers, asked, silent = [], 0, 0
        for case in cases:
            found, sources = score.draft(case, texts)
            verdicts = {}
            if statements := found.to_read():
                asked += 1
                verdicts = await second_reader.read(llm, statements, {n: sources[n - 1].text for s in statements for n in s.sources}, case["q"],
                                                    tenant_id=None, tender_id=None)
                silent += not verdicts
            answers.append(ask.settle(found, sources, case["lang"], verdicts=verdicts))
            got = score.outcome(case, answers[-1])
            if got == "damaged" or (not case["ok"] and got == "HIGH"):
                print(f"{name} {case['id']} {'correct' if case['ok'] else 'wrong'} -> {got}: {case['a'][:160]!r}")
        print(f"{name}: {score.tally(cases, answers)}; read {asked}, no usable verdict {silent}")
        if asked and silent == asked:
            print("The model answered nothing usable: check the key. These figures are those of the code alone.")


if __name__ == "__main__":
    asyncio.run(main())
