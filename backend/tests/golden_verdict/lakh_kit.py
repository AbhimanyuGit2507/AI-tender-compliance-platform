"""Helpers for clause books whose money is in lakh and whose tender dates are the ones the notice carried."""
from __future__ import annotations

from tests.golden_verdict.cases import GST, PAN, Case, L, fact, req, tender, turnover, work


class LakhBook:
    def __init__(self) -> None:
        self.ordinary: list[Case] = []
        self.traps: list[Case] = []
        self._n = 0

    def _add(self, to, src, exp, title, cat, text, facts, t, value=None, unit=None, grp="", note=""):
        self._n += 1
        flat = [f for x in facts for f in (x if isinstance(x, list) else [x])]
        to.append(Case(f"{self._n} {src} {title}", exp, [req(title, cat, text, value, unit)], [GST, PAN, *flat], tender(**t)))

    def o(self, *a, **k):
        self._add(self.ordinary, *a, **k)

    def x(self, *a, **k):
        self._add(self.traps, *a, **k)


def T(y, *v): return turnover(**{f"y{y - i}": x * L for i, x in enumerate(v)})          # noqa: E704  newest first
def loc(s): return fact("registration", "location", s)          # noqa: E704
def reg(y): return fact("registration", "registration_year", str(y), num=y)          # noqa: E704
def nw(v): return fact("financial", "net_worth", num=v * L)          # noqa: E704
def solv(v, on): return fact("financial", "solvency_inr", num=v * L, payload={"issued_on": on})          # noqa: E704
def pl(**k): return [fact("financial", f"profit_fy{y[1:]}", payload={"year": int(y[1:]), "result": "profit" if r == "P" else "loss"}) for y, r in k.items()]          # noqa: E704
def W(v, date, name, client, **p): return work(v * L, date, name, client, **p)          # noqa: E704
def udy(cat, act): return fact("registration", "udyam", f"UDYAM-MH-12-0000001 ({cat})", payload={"activity": act, "msme_category": cat})          # noqa: E704
def startup(): return fact("registration", "startup", "DIPP45821")          # noqa: E704
def A(v): return fact("financial", "max_turnover_a", num=v * L)          # noqa: E704
def B(v): return fact("financial", "active_commitments_b", num=v * L, payload={"stated": True})          # noqa: E704
def TD(title, kind, est, closing, pub, years=1): return dict(title=title, kind=kind, est=est * L, closing=closing, publish_date=pub, years=years, emd=None)          # noqa: E704
