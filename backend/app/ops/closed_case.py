"""A closed trip case takes no new supplier bill (AA-1364, bk-108).

Once a trip case is closed (one row of ``booking.trip_case_closures``, :mod:`app.ops.case_close`), the database refuses
a new supplier bill on it and a new bill line on one of its supplier bookings (the bk-108 closed case guard triggers,
``check_violation``). Suppliers often bill after a trip ended, so :mod:`app.ops.supplier_bills` checks it first and
answers a staff-worded 409 ``trip_case_closed``, never a 500.

A closed case takes no new supplier cost either: :func:`refuse_cost` refuses to confirm one of its supplier bookings or
to record a supplier's cancellation fee on it. The caller holds the case row lock the close takes, so a confirm racing a
close is seen by it (``supplier_not_billed``) or refused here."""

from __future__ import annotations

import asyncpg

from app.errors import Conflict

SQL = """
SELECT min(tc.code) FROM booking.trip_case_closures c JOIN booking.trip_cases tc ON tc.id = c.trip_case_id
 WHERE c.trip_case_id = $1::uuid
    OR c.trip_case_id IN (SELECT sb.trip_case_id FROM booking.supplier_bookings sb WHERE sb.id = ANY($2::uuid[]))
"""
TEXT = "is closed and settled: a new supplier bill cannot be added to it."
COST_TEXT = "is closed and settled: a new supplier cost cannot be added to it."


async def refuse_bill(conn: asyncpg.Connection, case_id: str | None, booking_ids: list[str]) -> None:
    """Refuse a new bill naming a closed case, or with a line on one of its supplier bookings."""
    code = await conn.fetchval(SQL, case_id, booking_ids)
    if code:
        raise Conflict("trip_case_closed", f"Trip {code} {TEXT}")


async def refuse_cost(conn: asyncpg.Connection, case: asyncpg.Record | None, *, owes: bool = True) -> None:
    """Refuse a write that makes AA owe a supplier (a confirm, a cancellation fee: ``owes``) on a closed case; the
    caller has locked the case row and has already answered a repeat of the same write. None: a departure's booking, no case."""
    if owes and case is not None and (code := await conn.fetchval(SQL, case["id"], [])):
        raise Conflict("trip_case_closed", f"Trip {code} {COST_TEXT}")


def insert_conflict(exc: asyncpg.PostgresError, supplier: str, number: str) -> Conflict:
    """The refusal of the bill INSERT in staff words: the Idempotency-Key, the bill number, or (a close that landed
    after :func:`refuse_bill`) the closed trip case."""
    if isinstance(exc, asyncpg.CheckViolationError):
        return Conflict("trip_case_closed", f"This trip {TEXT}")
    if "idempotency" in (getattr(exc, "constraint_name", None) or ""):
        return Conflict("idempotency_conflict", "this Idempotency-Key was just used by another request")
    return Conflict("duplicate_bill_number", f"{supplier} already has a bill {number} that is not cancelled")
