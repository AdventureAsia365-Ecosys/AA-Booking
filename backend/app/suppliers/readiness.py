"""The supplier page's readiness strip (AA-1324; UI audit S300 P3-B08, supplier 360): one row of counts that
``GET /booking/suppliers/{ref}`` answers as ``readiness`` (:func:`app.suppliers.service.get_supplier`).

- ``rates_in_force``: rates in force today under this supplier's in-force contracts (the hotel / service lists' rule,
  ``app.supply.records.RATE_IN_FORCE_TODAY``);
- ``covered_until`` / ``covered_open``: the last day an in-force contract covers; ``None`` with no contract in force
  and with an open-ended one (``covered_open`` tells them apart). Whether that end is "soon" is the Pricing > Policy
  window ``contract_expiry_alert_days``, which the page reads through ``GET /booking/contracts/expiring``: no second
  threshold here;
- ``bookings_to_send``: the supplier bookings still ``pending`` (not yet requested, bk-026);
- ``bank``: whether an approved / pending bank account exists, only for a caller who may list the bank accounts
  (:func:`app.suppliers.bank_accounts.can_list`, AA-1393); ``None`` for anyone else, and the table is not read then.

Read only; no migration. The SQL repeats the in-force rule of :data:`app.suppliers.service.IN_FORCE` (that module
imports this one); a unit test keeps the two equal.
"""

from __future__ import annotations

from typing import Any

import asyncpg

from app.auth.staff import Staff
from app.suppliers import bank_accounts

TODAY = "(now() AT TIME ZONE 'UTC')::date"
# Published and in force today: the same text as app.suppliers.service.IN_FORCE (tests/unit/test_suppliers.py).
IN_FORCE = f"k.status = 'published' AND k.valid_from <= {TODAY} AND (k.valid_to IS NULL OR k.valid_to >= {TODAY})"

READINESS_SQL = f"""
SELECT
    (SELECT count(*) FROM booking.supplier_rates x
        JOIN booking.supplier_contracts k ON k.id = x.supplier_contract_id
     WHERE k.supplier_id = $1::uuid AND {IN_FORCE}
       AND x.valid_from <= {TODAY} AND (x.valid_to IS NULL OR x.valid_to >= {TODAY})) AS rates_in_force,
    (SELECT max(k.valid_to) FROM booking.supplier_contracts k WHERE k.supplier_id = $1::uuid AND {IN_FORCE})
        AS covered_until,
    EXISTS (SELECT 1 FROM booking.supplier_contracts k
             WHERE k.supplier_id = $1::uuid AND {IN_FORCE} AND k.valid_to IS NULL) AS covered_open,
    (SELECT count(*) FROM booking.supplier_bookings b WHERE b.supplier_id = $1::uuid AND b.status = 'pending')
        AS bookings_to_send
"""  # noqa: S608 — constants only
BANK_READINESS_SQL = """
SELECT coalesce(bool_or(a.status = 'approved'), false) AS approved,
       coalesce(bool_or(a.status = 'pending'), false) AS pending
FROM booking.supplier_bank_account a
WHERE a.supplier_id = $1::uuid AND a.status IN ('approved', 'pending')
"""


async def of(conn: asyncpg.Connection, staff: Staff | None, supplier_id: str) -> dict[str, Any]:
    """The readiness block of one supplier (see the module docstring)."""
    row = await conn.fetchrow(READINESS_SQL, supplier_id)
    out: dict[str, Any] = {
        "rates_in_force": row["rates_in_force"],
        "covered_until": None if row["covered_open"] else row["covered_until"],
        "covered_open": row["covered_open"],
        "bookings_to_send": row["bookings_to_send"],
        "bank": None,
    }
    if bank_accounts.can_list(staff):
        bank = await conn.fetchrow(BANK_READINESS_SQL, supplier_id)
        out["bank"] = {"approved": bank["approved"], "pending": bank["pending"]}
    return out
