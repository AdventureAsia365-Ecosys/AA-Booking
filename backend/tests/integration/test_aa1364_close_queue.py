"""AA-1364 scope item 2 over HTTP on a real PostgreSQL, as role ``booking``: the queue of trips waiting to close.

SYNTHETIC trips of one invented agency, all completed:

- ``bill``: the agency paid in full, a supplier bill of the trip is approved but not paid -> ``supplier_bills_open``
  with the bill's code;
- ``unpaid``: deposit and balance invoiced, nothing paid -> ``agency_invoices_open`` with both invoice numbers;
- ``never``: never invoiced -> ``agency_not_invoiced``;
- ``deposit``: only the deposit invoiced and paid -> ``agency_not_fully_invoiced``;
- ``fx``: paid in full, but a paid supplier bill is in a currency with no approved rate, so the margin cannot be
  recorded -> ``fx_missing``;
- ``nohold``: a B2B case with no confirmed agency booking -> ``not_a_b2b_booking``;
- ``ready``: paid in full, no open bill -> ready; finance closes it from the queue and it leaves the queue.

Each row's reasons equal what the case's own close preview says (one rule). The reason filter, the counts and the
case code search; only finance and admin (the close's permission) read the queue. Names are invented."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import asyncpg
import pytest

from app.agency_billing import booking_invoices as bi
from tests.integration import ops
from tests.integration import test_aa1037_agency_billing as base
from tests.integration import test_aa1364_case_close as close_it
from tests.integration.test_aa1037_agency_billing import FIN_A, SALES, Client, _entity, _hold, _ok, _partner
from tests.integration.test_aa1362_payout_gate import _ops_today
from tests.integration.test_aa1364_case_close import ADMIN_A, INVOICES, MAKER, _as, _complete, _pay_invoice
from tests.staff_tokens import LocalCis

admin = base.admin
client = base.client
pool = base.pool
world = close_it.world

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

QUEUE = "/trip-cases/close-queue"


async def _case_of(conn: asyncpg.Connection, hold: str) -> tuple[str, str]:
    row = await conn.fetchrow(
        "SELECT tc.id::text, tc.code FROM booking.b2b_holds h JOIN booking.trip_cases tc ON tc.id = h.trip_case_id"
        " WHERE h.id = $1::uuid",
        hold,
    )
    return row[0], row[1]


async def _trip(
    conn: asyncpg.Connection, pool_: asyncpg.Pool, c: Client, cis: LocalCis, ids: tuple[str, str], tag: str, **how: Any
) -> tuple[str, str]:
    """One completed agency trip: ``deposit`` invoices the deposit before the trip, ``balance`` the balance after it,
    ``pay`` pays the invoices made."""
    tid, pid = ids
    today = await _ops_today(conn)
    now = await conn.fetchval("SELECT now()")
    hold = await _hold(conn, pid, tid, total="1000.00", confirmed=now, departs=today + timedelta(days=60), tag=tag)
    case_id, code = await _case_of(conn, hold)
    if how.get("deposit"):
        await bi.run(pool_, hold_id=hold, actor=f"job:it1364q-{tag}")
    await _complete(conn, case_id, today)
    if how.get("balance"):
        await bi.run(pool_, hold_id=hold, actor=f"job:it1364q-{tag}")
    if how.get("pay"):
        for n, invoice in enumerate(await conn.fetch(INVOICES, hold)):
            await _pay_invoice(c, cis, invoice, today, f"q-{tag}-{n}")
    return case_id, code


async def _mine(c: Client, cis: LocalCis, codes: set[str], **params: Any) -> dict[str, dict[str, Any]]:
    out = await _ok(await c.get(QUEUE, params={"limit": 100, **params}, headers=_as(cis, FIN_A)))
    return {row["code"]: row for row in out["items"] if row["code"] in codes}


async def test_the_queue_lists_each_waiting_trip_with_its_reasons_and_a_ready_one_closes(
    client: Client, world: asyncpg.Connection, pool: asyncpg.Pool
) -> None:
    conn = world
    c, cis = client
    await _entity(c, cis)
    ids = await _partner(conn, "Juniper Cove Travel")
    try:
        trips = {
            "bill": await _trip(conn, pool, c, cis, ids, "1364q-bill", deposit=True, balance=True, pay=True),
            "unpaid": await _trip(conn, pool, c, cis, ids, "1364q-unpaid", deposit=True, balance=True),
            "never": await _trip(conn, pool, c, cis, ids, "1364q-never"),
            "deposit": await _trip(conn, pool, c, cis, ids, "1364q-deposit", deposit=True, pay=True),
            "fx": await _trip(conn, pool, c, cis, ids, "1364q-fx", deposit=True, balance=True, pay=True),
            "ready": await _trip(conn, pool, c, cis, ids, "1364q-ready", deposit=True, balance=True, pay=True),
        }
        nohold = await ops.b2b_case(conn, tag="1364q-nohold", status="completed")
        trips["nohold"] = (nohold["id"], nohold["code"])
        # an approved, unpaid supplier bill on the "bill" trip
        sid, booking = await close_it._dmc_booking(conn, trips["bill"][0], await _ops_today(conn))
        bill = await ops.bill(conn, sid, by=MAKER, amount="120.00", number="JC-Q1", case_id=trips["bill"][0],
                              lines=((booking, "120.00"),), tag="it-1364q-bill")  # fmt: skip
        await _ok(await c.post(f"/supplier-bills/{bill['id']}/approve", headers=_as(cis, ADMIN_A)))
        # the "fx" trip has a paid bill in a currency with no approved rate
        await _paid_bill_without_rate(conn, sid, trips["fx"][0])

        codes = {code: key for key, (_, code) in trips.items()}
        rows = await _mine(c, cis, set(codes))
        got = {codes[code]: row["reasons"] for code, row in rows.items()}
        assert got == {
            "bill": ["supplier_bills_open"],
            "unpaid": ["agency_invoices_open"],
            "never": ["agency_not_invoiced"],
            "deposit": ["agency_not_fully_invoiced"],
            "fx": ["fx_missing"],
            "nohold": ["not_a_b2b_booking"],
            "ready": [],
        }, got
        by_key = {codes[code]: row for code, row in rows.items()}
        assert [b["code"] for b in by_key["bill"]["open_bills"]] == [bill["code"]]
        assert len(by_key["unpaid"]["open_invoices"]) == 2
        assert all(i["number"] for i in by_key["unpaid"]["open_invoices"])  # issued invoices carry their number
        assert by_key["fx"]["fx_missing"] == ["NZD"]
        assert [k for k, row in by_key.items() if row["ready"]] == ["ready"]
        assert by_key["ready"]["agency_name"].endswith("Juniper Cove Travel")

        # one rule: every row says what the case's own close preview says
        for code, row in rows.items():
            preview = await _ok(await c.get(f"/trip-cases/{code}/close", headers=_as(cis, FIN_A)))
            assert preview["blockers"]["reasons"] == row["reasons"], code
            assert preview["can_close"] is row["ready"], code

        # the reason filter and the counts
        only_bills = await _mine(c, cis, set(codes), reason="supplier_bills_open")
        assert [codes[k] for k in only_bills] == ["bill"]
        ready_only = await _mine(c, cis, set(codes), reason="ready")
        assert [codes[k] for k in ready_only] == ["ready"]
        full = await _ok(await c.get(QUEUE, params={"limit": 100}, headers=_as(cis, FIN_A)))
        for reason in ("supplier_bills_open", "agency_invoices_open", "agency_not_invoiced",
                       "agency_not_fully_invoiced", "fx_missing", "not_a_b2b_booking", "ready"):  # fmt: skip
            assert full["counts"][reason] >= 1, reason
        assert full["counts"]["all"] == full["total"] >= 7
        searched = await _ok(await c.get(QUEUE, params={"q": trips["never"][1]}, headers=_as(cis, FIN_A)))
        assert [r["code"] for r in searched["items"]] == [trips["never"][1]]
        bad = await c.get(QUEUE, params={"reason": "paid"}, headers=_as(cis, FIN_A))
        assert bad.status_code == 422, bad.text

        # the ready trip closes from the queue and leaves it
        ready_code = trips["ready"][1]
        await _ok(await c.post(f"/trip-cases/{ready_code}/close", headers=_as(cis, FIN_A)))
        assert ready_code not in await _mine(c, cis, set(codes))
    finally:
        await ops.purge_ops(conn)


async def _paid_bill_without_rate(conn: asyncpg.Connection, sid: str, case_id: str) -> None:
    """A paid supplier bill of the trip in a currency with no approved FX rate and no rate of its own (an invented
    situation: the rate was never entered), so the margin cannot be worked out. Set as the owner with the bill guards
    off: the payout flow is tested in its own files."""
    bill = await ops.bill(conn, sid, by=MAKER, amount="50.00", number="JC-Q2", case_id=case_id, tag="it-1364q-fx")
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        await conn.execute("ALTER TABLE booking.supplier_bills DISABLE TRIGGER USER")
        await conn.execute(
            "UPDATE booking.supplier_bills SET status = 'paid', currency = 'NZD', fx_rate_per_usd = NULL,"
            " fx_as_of = NULL, approved_by = $2, approved_at = now(), paid_at = now()"
            " WHERE id = $1::uuid",
            bill["id"],
            ADMIN_A,
        )
        await conn.execute("ALTER TABLE booking.supplier_bills ENABLE TRIGGER USER")


async def test_only_finance_and_admin_read_the_queue(client: Client, world: asyncpg.Connection) -> None:
    c, cis = client
    for who in (SALES, MAKER):
        refused = await c.get(QUEUE, headers=_as(cis, who))
        assert refused.status_code == 403, (who, refused.text)
    for who in (FIN_A, ADMIN_A):
        seen = await c.get(QUEUE, headers=_as(cis, who))
        assert seen.status_code == 200, (who, seen.text)
        assert set(seen.json()) == {"items", "total", "limit", "offset", "counts"}
    unsigned = await c.get(QUEUE)
    assert unsigned.status_code == 401, unsigned.text
