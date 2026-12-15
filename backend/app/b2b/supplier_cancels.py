"""AA-1416 — every DMC of an agency-cancelled booking is asked to cancel, and its confirmation and fee are recorded.

``booking.supplier_cancel_requests`` (bk-098) holds one row per DMC exposure of an agency cancellation (the lines of
:class:`app.b2b.cancel_charge.Charge`: a supplier booking asked for or confirmed, or a confirmed supplier request with
no booking yet):

- **Opened** (:func:`open_for_cancel`, in the cancel's transaction, after the supplier cascade): one row per line with
  the fee its contract tiers gave on the cancel day and the share charged on to the agency. **How the DMC is told**:
  ``request_mail`` when a supplier request of that DMC that this cancel withdrew had reached it by e-mail (the job
  then sends it the cancellation e-mail asking to confirm and state its fee: :mod:`app.b2b.supplier_request_mail`),
  else ``staff`` (the desk tells the DMC). One staff notification ``supplier_cancel.asked`` lists both, one audit row
  ``supplier_cancel.asked``.
- **Confirmed** (:func:`confirm`, ``POST /booking/b2b-desk/bookings/{ref}/supplier-cancels/{id}/confirm``; ``ops.write``
  and ``pricing.read``): the DMC's fee as it confirmed it (0 = none). A supplier booking behind the line is cancelled
  with that fee (or, already cancelled, gets the fee): the profit views count it until the DMC's bill is approved.
  A later confirmation replaces the fee (audited). **The agency's charge follows** (AA-1426,
  :mod:`app.b2b.cancel_adjust`): what the recomputed charge adds or takes off is billed or credited on its settlement
  draft. A fee above the contract's is also a contract mismatch (:func:`app.b2b.cancel_mismatch.record_at_confirm`),
  with the amount billed.
- **Synced from the Suppliers tab** (:func:`sync_from_booking`): staff who cancel the supplier booking with the DMC's
  fee there (or record the fee; none = it charges nothing, 0) confirm its line the same way. A fee the system filled in
  from the contract's tiers is not the DMC's answer: the line stays asked at its estimate.
- **Read** (:func:`list_for_case`): the case shows the state per DMC (asked / confirmed, how told, fees with
  ``pricing.read`` only).

No personal data: ids, codes, supplier names, amounts.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.b2b import cancel_adjust, cancel_mismatch, cancellation
from app.b2b.cancel_charge import Charge
from app.errors import Forbidden, Invalid, NotFound
from app.notifications import service as notifications

log = logging.getLogger(__name__)

ASKED_TYPE = "supplier_cancel.asked"
TOLD_MAIL, TOLD_STAFF = "request_mail", "staff"
BOOKING_REASON = "Cancelled with the supplier after the agency cancelled"
MAX_FEE = Decimal("99999999999999.99")  # technical-constant: numeric(16,2) of the fee columns

# The DMCs whose supplier request this cancel withdrew had reached them by e-mail ($1: the request codes).
MAILED_SQL = """
SELECT DISTINCT supplier_id::text AS supplier_id FROM booking.supplier_requests
WHERE code = ANY($1::text[]) AND mail_status = 'sent'
"""
INSERT_SQL = """
INSERT INTO booking.supplier_cancel_requests
    (cancellation_id, trip_case_id, supplier_id, source, supplier_booking_id, supplier_request_id, ref, told_via,
     fee_basis, contract_fee, contract_fee_currency, passed_on)
VALUES ($1::uuid, $2::uuid, $3::uuid, $4, $5::uuid, $6::uuid, $7, $8, $9, $10, $11, $12)
ON CONFLICT DO NOTHING
"""
COLUMNS = """
x.id::text AS id, x.cancellation_id::text AS cancellation_id, x.trip_case_id::text AS trip_case_id,
c.code AS case_code, x.supplier_id::text AS supplier_id, s.company_name AS supplier, x.source,
x.supplier_booking_id::text AS supplier_booking_id, x.supplier_request_id::text AS supplier_request_id, x.ref,
x.told_via, x.fee_basis, x.contract_fee, x.contract_fee_currency::text AS contract_fee_currency, x.passed_on,
k.currency::text AS currency, x.status, x.dmc_fee, x.dmc_fee_currency::text AS dmc_fee_currency, x.confirmed_at,
x.confirmed_by, x.created_at,
(SELECT sum(a.amount) FROM booking.b2b_cancel_adjustments a WHERE a.supplier_cancel_request_id = x.id) AS adjusted
"""
FROM = """
FROM booking.supplier_cancel_requests x
JOIN booking.trip_cases c ON c.id = x.trip_case_id
JOIN booking.suppliers s ON s.id = x.supplier_id
JOIN booking.b2b_cancellations k ON k.id = x.cancellation_id
"""
LIST_SQL = f"SELECT {COLUMNS} {FROM} WHERE x.trip_case_id = $1::uuid ORDER BY x.ref, x.id"  # noqa: S608 — constants
ONE_SQL = f"SELECT {COLUMNS} {FROM} WHERE x.id = $1::uuid AND x.trip_case_id = $2::uuid FOR UPDATE OF x"  # noqa: S608
BY_BOOKING_SQL = f"SELECT {COLUMNS} {FROM} WHERE x.supplier_booking_id = $1::uuid ORDER BY x.created_at DESC LIMIT 1"  # noqa: S608
CANCEL_DAY_SQL = """
SELECT (k.cancelled_at AT TIME ZONE 'UTC')::date
FROM booking.supplier_cancel_requests x JOIN booking.b2b_cancellations k ON k.id = x.cancellation_id
WHERE x.supplier_booking_id = $1::uuid ORDER BY x.created_at DESC, x.id LIMIT 1
"""
HOLD_LOCK_SQL = "SELECT 1 FROM booking.b2b_holds WHERE trip_case_id = $1::uuid ORDER BY id FOR UPDATE"
CASE_LOCK_SQL = "SELECT 1 FROM booking.trip_cases WHERE id = $1::uuid FOR UPDATE"
CONFIRM_SQL = """
UPDATE booking.supplier_cancel_requests
SET status = 'confirmed', dmc_fee = $2, dmc_fee_currency = $3, confirmed_at = $4, confirmed_by = $5
WHERE id = $1::uuid
"""


def _money(amount: Any, currency: str | None) -> dict[str, str] | None:
    if amount is None or not currency:
        return None
    return cancellation.money(Decimal(amount), currency.strip())


def row_out(row: Any, staff: Staff) -> dict[str, Any]:
    """One DMC line for the case page; fees only with ``pricing.read`` (supplier nets and fees)."""
    fees = staff.can("pricing.read")
    return {
        "id": row["id"],
        "ref": row["ref"],
        "source": row["source"],
        "supplier": row["supplier"],
        "told_via": row["told_via"],
        "status": row["status"],
        "fee_basis": row["fee_basis"],
        "contract_fee": _money(row["contract_fee"], row["contract_fee_currency"]) if fees else None,
        "passed_on": _money(row["passed_on"], row["currency"]) if fees else None,
        "dmc_fee": _money(row["dmc_fee"], row["dmc_fee_currency"]) if fees else None,
        "adjusted": _money(row.get("adjusted"), row["currency"]) if fees else None,  # AA-1426: billed / credited (-)
        "confirmed_at": row["confirmed_at"],
        "confirmed_by": row["confirmed_by"],
        "asked_at": row["created_at"],
    }


async def open_for_cancel(
    conn: asyncpg.Connection,
    *,
    cancellation_id: str,
    case_id: str,
    case_code: str,
    charge: Charge,
    withdrawn: list[str],
    actor_type: str,
    actor_ref: str,
) -> int:
    """One row per DMC line of ``charge`` (see the module docstring); returns how many. ``withdrawn``: the supplier
    request codes this cancel ended (:func:`app.b2b.supplier_request_hold_end.withdraw_for_hold`)."""
    if not charge.lines:
        return 0
    mailed = {r["supplier_id"] for r in await conn.fetch(MAILED_SQL, withdrawn)} if withdrawn else set()
    told: dict[str, list[str]] = {TOLD_MAIL: [], TOLD_STAFF: []}
    lines = []
    for line in charge.lines:
        x, fee = line.fee.exposure, line.fee.fee
        how = TOLD_MAIL if x.supplier_id in mailed else TOLD_STAFF
        told[how].append(f"{x.supplier} ({x.ref})")
        await conn.execute(
            INSERT_SQL,
            cancellation_id,
            case_id,
            x.supplier_id,
            x.source,
            x.id if x.source == "supplier_booking" else None,
            x.id if x.source == "supplier_request" else None,
            x.ref,
            how,
            line.basis,
            fee if fee is not None and x.currency else None,
            x.currency if fee is not None and x.currency else None,
            line.passed_on or Decimal("0"),
        )
        lines.append({"ref": x.ref, "supplier": x.supplier, "told_via": how, "basis": line.basis})
    parts = []
    if told[TOLD_MAIL]:
        parts.append(f"E-mailed: {', '.join(told[TOLD_MAIL])}.")
    if told[TOLD_STAFF]:
        parts.append(f"Tell by hand: {', '.join(told[TOLD_STAFF])}.")
    parts.append("Record each supplier's confirmation and fee on the case.")
    await notifications.notify_staff(
        conn,
        type=ASKED_TYPE,
        title=f"{case_code} cancelled by the agency: {len(lines)} supplier cancellation(s) to confirm",
        message=" ".join(parts)[:500],
        entity_type="trip_case",
        entity_id=case_id,
        data={"code": case_code, "lines": len(lines), "by_hand": len(told[TOLD_STAFF])},
    )
    await audit.record(
        conn,
        actor_type=actor_type,
        actor_ref=actor_ref,
        action="supplier_cancel.asked",
        entity_type="trip_case",
        entity_id=case_id,
        after={"lines": lines, "rule": charge.rule},
        entity_label=case_code,
        summary=f"Asked {len(lines)} supplier(s) to cancel {case_code} ({len(told[TOLD_MAIL])} by e-mail)",
    )
    return len(lines)


async def list_for_case(conn: asyncpg.Connection, staff: Staff, case_id: str) -> list[dict[str, Any]]:
    return [row_out(r, staff) for r in await conn.fetch(LIST_SQL, case_id)]


def _check(fee: Decimal, currency: str) -> str:
    currency = (currency or "").strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise Invalid("invalid_currency", "the currency is a 3-letter code")
    if not fee.is_finite() or fee < 0 or fee > MAX_FEE or fee != fee.quantize(Decimal("0.01")):
        raise Invalid("invalid_fee", "the fee is 0 or more, with at most 2 decimals")
    return currency


async def _set(
    conn: asyncpg.Connection, staff: Staff, row: Any, fee: Decimal, currency: str, *, via: str
) -> dict[str, Any]:
    """Confirm (or re-confirm) the DMC line ``row`` with ``fee``; audit, the agency's charge brought in line (AA-1426),
    and the mismatch row when above contract."""
    same = row["status"] == "confirmed" and Decimal(row["dmc_fee"]) == fee and row["dmc_fee_currency"] == currency
    if same:  # nothing new from the DMC; the charge is still checked (a rate approved since, an older confirmation)
        moved = await cancel_adjust.on_confirmed(conn, staff, dict(row))
        return {**dict(row), "adjusted": _adjusted(row, moved)}
    now = datetime.now(UTC)
    await conn.execute(CONFIRM_SQL, row["id"], fee, currency, now, staff.cis_user_id)
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="supplier_cancel.confirmed",
        entity_type="trip_case",
        entity_id=row["trip_case_id"],
        before={"status": row["status"], "dmc_fee": row["dmc_fee"], "currency": row["dmc_fee_currency"]},
        after={"ref": row["ref"], "status": "confirmed", "dmc_fee": fee, "currency": currency, "via": via},
        entity_label=row["case_code"],
        summary=f"{row['supplier']} confirmed the cancel of {row['ref']}, fee {fee} {currency}",
    )
    moved = await cancel_adjust.on_confirmed(conn, staff, dict(row))
    await cancel_mismatch.record_at_confirm(conn, row=dict(row), fee=fee, currency=currency, agency=moved.out())
    return {**dict(row), "status": "confirmed", "dmc_fee": fee, "dmc_fee_currency": currency, "confirmed_at": now,
            "confirmed_by": staff.cis_user_id, "adjusted": _adjusted(row, moved)}  # fmt: skip


def _adjusted(row: Any, moved: cancel_adjust.Outcome) -> Decimal | None:
    """The line's adjustments after ``moved`` (None while it has none)."""
    before = row.get("adjusted")
    return before if moved.amount == 0 else Decimal(before or 0) + moved.amount


async def confirm(
    conn: asyncpg.Connection, staff: Staff, *, case_id: str, request_id: str, fee: Decimal, currency: str
) -> dict[str, Any]:
    """The DMC confirmed the cancel of line ``request_id`` of the case with ``fee`` (see the module docstring)."""
    if not (staff.can("ops.write") and staff.can("pricing.read")):
        raise Forbidden("forbidden", "recording a supplier's cancellation fee needs ops.write and pricing.read")
    currency = _check(fee, currency)
    # The hold and the case first, in the order of every supplier booking write (its cancel below, the Suppliers tab):
    # two confirmations of a case run one after the other and never deadlock.
    await conn.execute(HOLD_LOCK_SQL, case_id)
    await conn.execute(CASE_LOCK_SQL, case_id)
    row = await conn.fetchrow(ONE_SQL, request_id, case_id)
    if row is None:
        raise NotFound("supplier_cancel_not_found", "no supplier cancellation with this id on this booking")
    out = await _set(conn, staff, row, fee, currency, via="desk")
    if row["supplier_booking_id"]:
        from app.ops import supplier_bookings  # noqa: PLC0415 — supplier_bookings calls sync_from_booking here

        status = await conn.fetchval(
            "SELECT status FROM booking.supplier_bookings WHERE id = $1::uuid", row["supplier_booking_id"]
        )
        if status in supplier_bookings.LIVE:
            await supplier_bookings.cancel(
                conn, staff, row["supplier_booking_id"], reason=BOOKING_REASON,
                supplier_cancel_fee=fee, supplier_cancel_fee_currency=currency,
            )  # fmt: skip
        elif status == "cancelled":
            await supplier_bookings.record_cancel_fee(
                conn, staff, row["supplier_booking_id"], fee=fee, currency=currency
            )
    return row_out(out, staff)


async def cancel_day(conn: asyncpg.Connection, booking_id: str) -> date | None:
    """The day the agency cancelled, for a supplier booking with a line of an agency cancellation (else None): its
    contract fee is the one of that day, whenever staff cancel the booking on the Suppliers tab."""
    return await conn.fetchval(CANCEL_DAY_SQL, booking_id)


async def sync_from_booking(
    conn: asyncpg.Connection, staff: Staff, booking_id: str, fee: Decimal | None, currency: str | None
) -> None:
    """Staff recorded the DMC's answer on the Suppliers tab: the booking's line of an agency cancellation is confirmed
    with that fee. ``fee`` None: the DMC charges nothing, confirmed as 0 so the agency is credited. Nothing when the
    booking has no such line. Call it only with the DMC's answer, never with a fee computed from its contract."""
    row = await conn.fetchrow(BY_BOOKING_SQL + " FOR UPDATE OF x", booking_id)
    if row is None:
        return
    own = currency or row["dmc_fee_currency"] or row["contract_fee_currency"] or row["currency"]
    await _set(conn, staff, row, Decimal(fee or 0), own.strip(), via="supplier_booking")
