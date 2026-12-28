"""
The bidder's price, in exact decimals. Item rate, percentage rate and lump sum.

Nothing is assumed: an item without a rate has no amount, and the totals say how many rates are missing. The tender's
own words decide GST and the low-bid rule; we never suggest a price.
"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.services.bidpack.money import dec, exact, group, paise, percent_words, rupees_words

BASES = ("item", "percentage", "lump_sum")
HUNDRED = Decimal(100)
COST_FIELDS = ("material", "labour", "machinery", "other")


def item_sort_key(item_no: str | None) -> tuple:
    """1, 1.1, 1.2, 1.10, 2, 10, then lettered items."""
    parts = re.findall(r"\d+|[^\W\d_]+", item_no or "")
    return (not parts, tuple((0, int(p), "") if p.isdigit() else (1, 0, p.lower()) for p in parts))


def _number(value: Any) -> Decimal | None:
    if exact(value) is not None and dec(value) is None:
        raise ValueError("This number is too large.")
    return dec(value)


def clean_pricing(raw: dict | None) -> dict:
    """Only the fields we know, as strings. Raises ValueError with a plain message for bad input."""
    raw = raw or {}
    out: dict[str, Any] = {}
    if raw.get("basis"):
        if raw["basis"] not in BASES:
            raise ValueError("Choose item rate, percentage rate or lump sum.")
        out["basis"] = raw["basis"]
    pct = _number(raw.get("percent"))
    if raw.get("percent") not in (None, "") and pct is None:
        raise ValueError("The percentage must be a number.")
    if pct is not None:
        direction = raw.get("direction") or ("below" if pct < 0 else "above")
        if direction not in ("above", "below"):
            raise ValueError("Choose above or below.")
        if direction == "below" and abs(pct) >= HUNDRED:
            raise ValueError("A percentage below the estimate must be less than 100.")
        out["percent"], out["direction"] = str(abs(pct)), direction
    for k in ("lump_sum", "estimate", "gst_percent"):
        if raw.get(k) not in (None, ""):
            v = _number(raw[k])
            if v is None or v < 0 or (k == "gst_percent" and v > HUNDRED):
                raise ValueError("Enter a positive number.")
            out[k] = str(v)
    if raw.get("gst_mode"):
        if raw["gst_mode"] not in ("extra", "included"):
            raise ValueError("Choose whether GST is extra or included.")
        out["gst_mode"] = raw["gst_mode"]
    costs = {}
    for k in (*COST_FIELDS, "overhead_percent", "margin_percent"):
        v = _number((raw.get("costs") or {}).get(k))
        if v is not None:
            if v < 0:
                raise ValueError("Costs cannot be negative.")
            costs[k] = str(v)
    if costs:
        out["costs"] = costs
    return out


def line_amount(rate: Any, quantity: Any, per: int = 1) -> Decimal | None:
    r, q = dec(rate), dec(quantity)
    return paise(r * q / per) if r is not None and q is not None else None


def rate_per(item: Any) -> int:
    """
    1, or 10 / 100 / 1000 when the department's own line shows that its rate is for so many units: 1,200 sqm at
    Rs. 25,000 "per 100 sqm" makes Rs. 3,00,000. The bidder's rate is written in the same column, so it counts the same way.
    """
    q, r, a = (dec(getattr(item, k, None)) for k in ("quantity", "estimated_rate", "amount"))
    if not q or not r or not a or min(q, r, a) <= 0:
        return 1
    return next((p for p in (1, 10, 100, 1000) if abs(q * r / p - a) <= (a / 100 if p > 1 else max(Decimal(1), a / 100))), 1)


def is_heading(item: Any) -> bool:
    """A row with no quantity and no unit only groups the rows below it."""
    return dec(item.quantity) is None and not (item.unit or "").strip() and dec(item.estimated_rate) is None and dec(item.amount) is None


def estimate_total(items: list[Any]) -> Decimal | None:
    total, seen = Decimal(0), False
    for it in items:
        a = dec(it.amount)
        if a is None:
            a = line_amount(it.estimated_rate, it.quantity)
        if a is not None:
            total, seen = total + a, True
    return total if seen else None


def default_basis(items: list[Any], rules: dict) -> str:
    stated = (rules.get("basis") or {}).get("value")
    if stated:
        return stated
    return "item" if any(not is_heading(i) for i in items) else "lump_sum"


def compute(items: list[Any], pricing: dict, rules: dict, tender_estimate: Any = None) -> dict:
    """Everything the price screen and the price papers show. Amounts are strings with two decimals."""
    basis = pricing.get("basis") or default_basis(items, rules)
    priced = [i for i in items if not is_heading(i)]
    boq_estimate = estimate_total(priced)
    estimate = dec(pricing.get("estimate")) or boq_estimate or dec(tender_estimate)
    missing: list[str] = []
    zero: list[str] = []
    quoted: Decimal | None = None
    percent: Decimal | None = None  # signed: minus is below

    if basis == "item":
        total = Decimal(0)
        for i in priced:
            rate = dec(i.quoted_rate)
            amount = line_amount(rate, i.quantity, rate_per(i)) if dec(i.quantity) is not None else rate
            if rate is None or amount is None:
                missing.append(str(i.id))
                continue
            if rate == 0:
                zero.append(str(i.id))
            total += amount
        if len(missing) < len(priced):
            quoted = total
        # Compared only with the estimate of the same, fully priced, items.
        if quoted is not None and not missing and estimate:
            percent = (quoted - estimate) * HUNDRED / estimate
    elif basis == "percentage":
        p = dec(pricing.get("percent"))
        if p is not None:
            percent = -p if pricing.get("direction") == "below" else p
            if estimate:
                quoted = paise(estimate * (HUNDRED + percent) / HUNDRED)
    else:
        quoted = dec(pricing.get("lump_sum"))
        if quoted is not None and estimate:
            percent = (quoted - estimate) * HUNDRED / estimate

    complete = quoted is not None and quoted > 0 and not missing
    stated_gst = rules.get("gst") or {}
    gst_mode = stated_gst.get("mode") or pricing.get("gst_mode")
    gst_percent = dec(stated_gst.get("percent")) if stated_gst.get("percent") else dec(pricing.get("gst_percent"))
    gst = with_gst = None
    if quoted is not None and gst_percent is not None and gst_mode == "extra":
        gst = paise(quoted * gst_percent / HUNDRED)
        with_gst = quoted + gst
    elif quoted is not None and gst_percent is not None and gst_mode == "included":
        gst = paise(quoted * gst_percent / (HUNDRED + gst_percent))
        with_gst = quoted

    return {
        "basis": basis, "basis_stated": rules.get("basis"), "items": len(priced), "missing": missing, "zero": zero, "complete": complete,
        "estimate": _s(estimate), "estimate_from": "yours" if dec(pricing.get("estimate")) else "boq" if boq_estimate else "tender" if estimate else None,
        "quoted": _s(quoted), "quoted_words": rupees_words(quoted) if quoted is not None else None,
        "percent": str(percent.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if percent is not None else None,
        "percent_text": percent_text(percent, pricing.get("percent") if basis == "percentage" else None) if percent is not None else None,
        "gst": {"mode": gst_mode, "percent": str(gst_percent.normalize().__format__("f")) if gst_percent is not None else None,
                "amount": _s(gst), "total": _s(with_gst), "stated": stated_gst or None},
        "low_bid": low_bid(percent, quoted, estimate, rules.get("low_bid")) if complete else None,
        "break_even": break_even(pricing.get("costs") or {}, quoted if complete else None, gst if gst_mode == "included" else None),
    }


def _s(v: Decimal | None) -> str | None:
    return str(paise(v)) if v is not None else None


def percent_text(percent: Decimal, exact: str | None = None) -> str:
    """'12.50% below (Twelve point Five Percent below)'."""
    if percent == 0:
        return "At par with the estimate"
    shown = abs(dec(exact)) if dec(exact) is not None else abs(percent).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    side = "below" if percent < 0 else "above"
    return f"{shown:f}% {side} ({percent_words(shown)} {side})"


def low_bid(percent: Decimal | None, quoted: Decimal | None, estimate: Decimal | None, rule: dict | None) -> dict | None:
    """The tender's own low-bid rule applied to this price, or a neutral note when it is far below the estimate."""
    if percent is None or percent >= 0 or not quoted or not estimate:
        return None
    limit = dec((rule or {}).get("below_percent"))
    if rule and limit is not None:
        if -percent <= limit:
            return None
        out = {"level": "tender_rule", "rule": rule, "limit_percent": str(limit),
               "message": f"Your price is {group(-percent, 2)}% below the estimate. The tender has a rule for bids more than {limit.normalize():f}% below."}
        share = dec(rule.get("security_from_percent"))
        if share is not None and (extra := paise(estimate * share / HUNDRED - quoted)) > 0:
            out["additional_security"] = str(extra)
            out["message"] += f" By that rule the additional security comes to Rs. {group(extra)}."
        return out
    if -percent >= 20:
        return {"level": "note", "rule": rule, "message": f"Your price is {group(-percent, 2)}% below the estimate. A department can ask you to justify a price this low. "
                                                         "Check that your rates cover the work, and keep your rate analysis ready."}
    return None


def break_even(costs: dict, quoted: Decimal | None, gst_inside: Decimal | None) -> dict | None:
    """The bidder's own cost plus overhead and margin. Shown only when they entered a cost."""
    direct = sum((dec(costs.get(k)) or Decimal(0) for k in COST_FIELDS), Decimal(0))
    if direct <= 0:
        return None
    overhead = paise(direct * (dec(costs.get("overhead_percent")) or Decimal(0)) / HUNDRED)
    floor = direct + overhead
    target = paise(floor * (HUNDRED + (dec(costs.get("margin_percent")) or Decimal(0))) / HUNDRED)
    out = {"direct": _s(direct), "overhead": _s(overhead), "break_even": _s(floor), "target": _s(target)}
    if quoted is not None:
        income = quoted - (gst_inside or Decimal(0))  # GST collected is not the bidder's money
        out |= {"profit": _s(income - floor), "profit_percent": str(((income - floor) * HUNDRED / income).quantize(Decimal("0.01"))) if income else None,
                "below_break_even": income < floor}
    return out


def price_values(c: dict) -> dict[str, str]:
    """What a price form of the tender may be filled with."""
    out: dict[str, str] = {}
    if c["complete"] and c["quoted"]:
        out = {"figures": group(c["quoted"], 2), "words": c["quoted_words"]}
        if c["basis"] == "percentage" and c["percent_text"]:
            out["percent"] = c["percent_text"]
    return out
