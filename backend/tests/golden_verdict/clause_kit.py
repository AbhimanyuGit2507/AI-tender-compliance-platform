"""Short helpers for the clause sets in `real_clauses.py` and `fresh_clauses.py`: one line per clause."""
from __future__ import annotations

from tests.golden_verdict.cases import CR, Case, fact, req, tender, turnover


def F(key, value, **payload):
    return fact("financial", key, num=value, payload=payload or None)


def X(text, title="Similar work experience", **k):
    return req(title, "experience", text, **k)


def M(title, text, value=None, **k):
    return req(title, "financial", text, value=value, **k)


def G(title, text, **k):
    return req(title, "legal", text, **k)


def Q(title, text, **k):
    return req(title, "certificate", text, **k)


def T5(*crores):
    """Turnover of the years ending 2026, 2025, ... in crore."""
    return turnover(**{f"y{2026 - i}": v * CR for i, v in enumerate(crores) if v is not None})


def PF(*results):
    """Profit (1) or loss (0) of the years ending 2026, 2025, ..."""
    return [fact("financial", f"profit_fy{2026 - i}", payload={"year": 2026 - i, "result": "profit" if r else "loss"}) for i, r in enumerate(results)]


def svc(title, **k):
    return tender(title=title, kind="services", **k)


class Book:
    """Collects ordinary clauses (`o`), trap clauses (`x`) and small whole tenders (`m`)."""

    def __init__(self) -> None:
        self.ordinary: list[Case] = []
        self.traps: list[Case] = []
        self.tenders: list[Case] = []

    @staticmethod
    def _case(name, expect, reqs, facts, t) -> Case:
        return Case(name, expect, reqs if isinstance(reqs, list) else [reqs], list(facts), t or tender())

    def o(self, source, name, expect, reqs, *facts, t=None) -> None:
        self.ordinary.append(self._case(f"{source}: {name}", expect, reqs, facts, t))

    def x(self, name, expect, reqs, *facts, t=None) -> None:
        self.traps.append(self._case(name, expect, reqs, facts, t))

    def m(self, name, expect, reqs, *facts, t=None) -> None:
        self.tenders.append(self._case(name, expect, reqs, facts, t))
