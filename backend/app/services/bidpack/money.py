"""Rupees as an Indian bid writes them: 12,34,567.00 and 'Rupees Twelve Lakh Thirty Four Thousand ... Only'."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

PAISA = Decimal("0.01")
MAX_VALUE = Decimal("1e15")
_ONES = ("Zero One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen Fourteen Fifteen Sixteen "
         "Seventeen Eighteen Nineteen").split()
_TENS = "- - Twenty Thirty Forty Fifty Sixty Seventy Eighty Ninety".split()


def exact(value: Any) -> Decimal | None:
    """An exact Decimal of any size, or None for empty / unreadable input."""
    if value is None or value == "":
        return None
    try:
        d = value if isinstance(value, Decimal) else Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def dec(value: Any) -> Decimal | None:
    """The same for a value we calculate with: beyond MAX_VALUE it is no price, and would break every sum it is part of."""
    d = exact(value)
    return d if d is not None and d.copy_abs() <= MAX_VALUE else None


def paise(value: Decimal) -> Decimal:
    return value.quantize(PAISA, rounding=ROUND_HALF_UP)


def group(value: Any, decimals: int = 0) -> str:
    """1234567.5 -> 12,34,568 (or 12,34,567.50 with decimals=2)."""
    d = dec(value) or Decimal(0)
    d = d.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    sign, digits = ("-" if d < 0 else ""), f"{abs(d):f}"
    whole, _, frac = digits.partition(".")
    head, tail = whole[:-3], whole[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return sign + ",".join([*parts, tail]) + (f".{frac}" if frac else "")


def rupees(value: Any, decimals: int = 0) -> str:
    return f"Rs. {group(value, decimals)}"


def _below_hundred(n: int) -> str:
    return _ONES[n] if n < 20 else _TENS[n // 10] + (f" {_ONES[n % 10]}" if n % 10 else "")


def number_words(n: int) -> str:
    if n < 0:
        return "Minus " + number_words(-n)
    parts: list[str] = []
    if n >= 10_000_000:
        parts.append(f"{number_words(n // 10_000_000)} Crore")
        n %= 10_000_000
    for size, name in ((100_000, "Lakh"), (1_000, "Thousand"), (100, "Hundred")):
        if n >= size:
            parts.append(f"{_below_hundred(n // size)} {name}")
            n %= size
    if n or not parts:
        parts.append(_below_hundred(n))
    return " ".join(parts)


def rupees_words(value: Any) -> str:
    """'Rupees Forty Five Lakh and Paise Fifty Only'."""
    d = paise(abs(dec(value) or Decimal(0)))
    whole = int(d)
    p = int((d - whole) * 100)
    return f"Rupees {number_words(whole)}" + (f" and Paise {_below_hundred(p)}" if p else "") + " Only"


def percent_words(value: Any) -> str:
    """'Five point Two Five Percent' (digits after the point are read one by one)."""
    d = (dec(value) or Decimal(0)).normalize()
    whole, _, frac = f"{abs(d):f}".partition(".")
    return number_words(int(whole)) + (f" point {' '.join(_ONES[int(c)] for c in frac)}" if frac else "") + " Percent"
