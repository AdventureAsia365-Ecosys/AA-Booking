"""A closed trip case takes no new supplier bill (AA-1364, bk-108).

Once a trip case is closed (one row of ``booking.trip_case_closures``, :mod:`app.ops.case_close`), the database refuses
a new supplier bill on it and a new bill line on one of its supplier bookings (the bk-108 closed case guard triggers,
``check_violation``). Suppliers often bill after a trip ended, so :mod:`app.ops.supplier_bills` checks it first and
answers a staff-worded 409 ``trip_case_closed``, never a 500."""

from __future__ import annotations

import asyncpg

from app.errors import Conflict

SQL = """
SELECT min(tc.code) FROM booking.trip_case_closures c JOIN booking.trip_cases tc ON tc.id = c.trip_case_id
 WHERE c.trip_case_id = $1::uuid
    OR c.trip_case_id IN (SELECT sb.trip_case_id FROM booking.supplier_bookings sb WHERE sb.id = ANY($2::uuid[]))
"""
TEXT = "is closed and settled: a new supplier bill cannot be added to it."


async def refuse_bill(conn: asyncpg.Connection, case_id: str | None, booking_ids: list[str]) -> None:
    """Refuse a new bill naming a closed case, or with a line on one of its supplier bookings."""
    code = await conn.fetchval(SQL, case_id, booking_ids)
    if code:
        raise Conflict("trip_case_closed", f"Trip {code} {TEXT}")


def insert_conflict(exc: asyncpg.PostgresError, supplier: str, number: str) -> Conflict:
    """The refusal of the bill INSERT in staff words: the Idempotency-Key, the bill number, or (a close that landed
    after :func:`refuse_bill`) the closed trip case."""
    if isinstance(exc, asyncpg.CheckViolationError):
        return Conflict("trip_case_closed", f"This trip {TEXT}")
    if "idempotency" in (getattr(exc, "constraint_name", None) or ""):
        return Conflict("idempotency_conflict", "this Idempotency-Key was just used by another request")
    return Conflict("duplicate_bill_number", f"{supplier} already has a bill {number} that is not cancelled")
