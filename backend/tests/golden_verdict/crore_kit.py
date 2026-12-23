"""Short helpers for books that count money in crore, with the facts of one company beside each clause."""
from __future__ import annotations

from datetime import date, timedelta

from tests.golden_verdict.cases import CR, GST, PAN, Case, cert, fact, req, udyam
from tests.golden_verdict.cases import tender as _tender
from tests.golden_verdict.cases import turnover as _turnover
from tests.golden_verdict.cases import work as _work


def TO(*v, end=2026):
    """Turnover in crore, the latest year first."""
    return _turnover(**{f"y{end - i}": x * CR for i, x in enumerate(v)})


def W(v, d, name, client, **p):
    return _work(v * CR, d, name, client, **p)


def PL(years, loss=()):
    return [fact("financial", f"profit_fy{y}", payload={"year": y, "result": "loss" if y in loss else "profit"}) for y in years]


def SOLV(v, on):
    return [fact("financial", "solvency_inr", num=v * CR, payload={"issued_on": on})]


def NW(v):
    return [fact("financial", "net_worth", num=v * CR)]


def WC(v):
    return [fact("financial", "working_capital", num=v * CR)]


def LOC(s):
    return [fact("registration", "location", raw=s)]


def REG(y):
    return [fact("registration", "registration_year", num=y)]


def UD(c="Micro", a="manufacturing"):
    return [udyam(c, a)]


def DPIIT():
    return [fact("registration", "startup", "DIPP45871")]


def C(n, until="2028-01-31", **p):
    return [cert(n, until, **p)]


def TN(title, kind, closing, est=None, pub=None, years=1, auth="Tender Inviting Authority"):
    pub = pub or str(date.fromisoformat(closing) - timedelta(days=21))
    t = _tender(title=title, kind=kind, est=est * CR if est else None, emd=None, closing=closing, years=years, publish_date=pub)
    t.authority = auth
    return t


def flat(facts):
    return [f for x in facts for f in (x if isinstance(x, list) else [x])]


class CroreBook:
    def __init__(self):
        self.ordinary: list[Case] = []
        self.traps: list[Case] = []

    def _add(self, cases, ident, expect, title, cat, text, value, t, facts, why):
        cases.append(Case(f"{ident} {why}", expect, [req(title, cat, text, value * CR if value else None)], [GST, PAN, *flat(facts)], t))

    def o(self, ident, title, cat, text, value, t, facts, expect, why):
        self._add(self.ordinary, ident, expect, title, cat, text, value, t, facts, why)

    def x(self, ident, title, cat, text, t, facts, expect, why, value=None):
        self._add(self.traps, ident, expect, title, cat, text, value, t, facts, why)
