"""A long tender must not hold up the others: how often the text is read, where the rules run, and patterns that crawl on junk."""
from __future__ import annotations

import asyncio
import importlib
import re
import threading
import time
from collections import Counter
from pathlib import Path

import pytest

from app.services import eligibility, verdict, work_nature
from app.services.requirement_rules import Passage
from tests.golden_verdict.cases import GST, PAN, req
from tests.golden_verdict.crore_kit import NW, TN, TO, W, flat

SERVICES = Path(verdict.__file__).parent
ROAD = TN("Construction of road", "works", "2027-01-15", 10)
FACTS = [GST, PAN, *flat([TO(4, 4, 4), NW(1), W(2, "2024-05-31", "Construction of road", "PWD Pune")])]


def _long_tender():
    asked = ["One similar work of Rs. {} lakh completed during the last seven years.", "Average annual turnover of Rs. {} lakh in the last three years.",
             "Net worth must be positive and solvency of Rs. {} lakh is required."]
    reqs = [req(f"Condition {i}", "financial", asked[i % 3].format(100 + i), None) for i in range(60)]
    said = ["Micro and small enterprises are exempt from bid security, as page {} says.", "Joint venture is not allowed for item {}.",
            "Similar work means road work of item {}.", "Works done as sub contractor will not count as experience for item {}."]
    return verdict.make_context(ROAD, reqs, FACTS, [], [Passage(said[i % 4].format(i), i) for i in range(500)])


def test_each_line_of_a_long_tender_is_read_once_for_a_question(monkeypatch):
    seen: Counter = Counter()
    real = work_nature.similar_work_definition

    def counted(text):
        seen[text] += 1
        return real(text)

    monkeypatch.setattr(work_nature, "similar_work_definition", counted)
    ctx, everything = _long_tender()
    verdict.assess(ctx, everything)
    # Once for each question, not once more for each of the 20 rows on works. Lines on similar works are kept and asked again.
    assert max(seen[p.text] for p in ctx.passages if "imilar work" not in p.text) <= 3


@pytest.mark.asyncio
async def test_the_rules_run_off_the_event_loop(monkeypatch):
    ctx, everything = _long_tender()
    where = []
    real = verdict.assess

    def noted(ctx, *args, **kwargs):
        where.append(threading.current_thread())
        return real(ctx, *args, **kwargs)

    monkeypatch.setattr(verdict, "assess", noted)
    data = eligibility.Loaded(None, ctx.requirements, [], [], {}, 0, ctx, everything)
    a = await data.assess()
    assert where and where[0] is not threading.main_thread()
    assert [r.req for r in a.rows] == ctx.requirements      # the rows point at the stored requirements again
    assert (await data.what_if(verdict.WhatIf(net_worth_inr=1)))["verdict_now"] == a.verdict


@pytest.mark.asyncio
async def test_the_loop_stays_free_while_a_long_tender_is_checked():
    ctx, everything = _long_tender()
    data = eligibility.Loaded(None, ctx.requirements, [], [], {}, 0, ctx, everything)
    job, turns = asyncio.create_task(data.assess()), 0
    while not job.done():
        await asyncio.sleep(0.001)
        turns += 1
    assert turns > 5


def _patterns():
    def inside(o, depth=0):
        if isinstance(o, re.Pattern):
            yield o
        elif depth < 3 and isinstance(o, (dict, list, tuple, set, frozenset)):
            for v in o.values() if isinstance(o, dict) else o:
                yield from inside(v, depth + 1)

    found: dict[re.Pattern, str] = {}
    for glob in ("clause_*.py", "requirement_rules.py", "rule_*.py", "relief_*.py", "work_*.py", "nit_facts.py", "money_parse.py"):
        for f in SERVICES.glob(glob):
            for name, value in vars(importlib.import_module(f"app.services.{f.stem}")).items():
                for rx in inside(value):
                    found.setdefault(rx, f"{f.stem}.{name}")
    return found


@pytest.mark.parametrize("junk", ["1", " ", "\n", "1 ", ",", "Rs. " + " " * 100])
def test_no_pattern_crawls_on_a_broken_page(junk):
    """Time grows with the length, not its square. 3,000 characters here; the limit is for a busy machine."""
    text, slow = (junk * 3000)[:3000], []
    for rx, name in _patterns().items():
        began = time.process_time()
        for _ in rx.finditer(text):
            pass
        if (took := time.process_time() - began) > 0.4:
            slow.append((name, round(took, 2)))
    assert not slow
