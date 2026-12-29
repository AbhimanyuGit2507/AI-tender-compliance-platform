"""
BidBharo — Which credits are left from which top-up. Pure: replays the ledger, never writes.

A lot is one positive ledger row. No credit lasts longer than a year: a row without an expiry (welcome credits, an
admin's grant) ends CREDIT_DAYS after it was given. A debit uses the lot that expires first. Rows about one lot name it: an expiry and a transfer carry the lot id in their key, a payment reversal the payment id.
A debit and its refund cancel out, so refunded credits are back in the lot they came from.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable

from app.models import CreditLedgerEntry

CREDIT_DAYS = 365  # bought, free or given


@dataclass
class Lot:
    id: uuid.UUID
    operation_type: str
    amount: int
    remaining: int
    expires_at: datetime
    key: str


def _cancelled(rows: list[CreditLedgerEntry]) -> set[uuid.UUID]:
    """Ledger rows that undo each other: a refunded debit with its refund, a reversal with its return."""
    keys = {r.idempotency_key or "": r.id for r in rows}
    amounts = {r.id: int(r.credits_delta) for r in rows}
    out: set[uuid.UUID] = set()
    for key, row_id in keys.items():
        if key.startswith("refund:"):
            debit = keys.get(f"refunded:{key[len('refund:'):]}")
            if debit:
                out |= {row_id, debit}
        elif key.startswith("reversal-returned:"):
            taken = keys.get(f"reversal:{key[len('reversal-returned:'):]}")
            if taken and amounts[taken] == -amounts[row_id]:  # a part return is put back in replay()
                out |= {row_id, taken}
    return out


def _named_lot(row: CreditLedgerEntry, lots: list[Lot]) -> Lot | None:
    key = row.idempotency_key or ""
    if key.startswith(("expiry:", "transfer-out:")):
        lot_id = key.rsplit(":", 1)[-1]
        return next((lot for lot in lots if str(lot.id) == lot_id), None)
    if key.startswith(("reversal:", "reversal-returned:")):
        moved = key.split(":")[2:]
        if moved:  # taken from credits that had been moved to this company
            return next((lot for lot in lots if str(lot.id) == moved[0]), None)
        return next((lot for lot in lots if lot.key == f"rzp-{row.model_id}"), None)
    return None


def replay(rows: Iterable[CreditLedgerEntry]) -> list[Lot]:
    """Lots with something left, the first to expire first."""
    rows = sorted(rows, key=lambda r: (r.created_at, r.credits_delta < 0))
    skip = _cancelled(rows)
    lots: list[Lot] = []
    for r in rows:
        delta = int(r.credits_delta)
        if delta == 0 or r.id in skip:
            continue
        if delta > 0 and (r.idempotency_key or "").startswith("reversal-returned:") and (home := _named_lot(r, lots)):
            back = min(delta, home.amount - home.remaining)
            home.remaining += back
            if delta > back:
                lots.append(Lot(r.id, r.operation_type, delta - back, delta - back, home.expires_at, r.idempotency_key or ""))
            continue
        if delta > 0:
            lots.append(Lot(r.id, r.operation_type, delta, delta, r.expires_at or r.created_at + timedelta(days=CREDIT_DAYS), r.idempotency_key or ""))
            continue
        need, named = -delta, _named_lot(r, lots)
        for lot in ([named] if named else []) + sorted(lots, key=lambda x: x.expires_at):
            used = min(need, lot.remaining)
            lot.remaining -= used
            need -= used
            if not need:
                break
    return sorted((lot for lot in lots if lot.remaining), key=lambda x: x.expires_at)
