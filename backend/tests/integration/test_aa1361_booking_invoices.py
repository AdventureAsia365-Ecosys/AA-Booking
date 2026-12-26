"""AA-1361 (bk-084; PR-33 steps 4, 5, 7, business owner decision D4c) on a real PostgreSQL, as role ``booking``: the
Linear Done-when end to end on per-booking invoices.

- a booking confirmed today, far from departure: one deposit invoice (30 % from the default terms) issued the same
  day, due ``agency_deposit_due_business_days`` (3, bk-084 seed) business days later; a re-run writes nothing;
- a booking 20 days out: one full invoice, due before departure;
- a booking found late (confirmed 60 days ago, 40 days out): its deposit and its balance in one run, the balance due
  on the balance date;
- the monthly settlement draft of this month bills none of them (fees only); the staff list finds them by the
  booking's code with their role;
- void the balance invoice: the next run writes the balance again as a draft (never a second automatic issue), which
  finance issues;
- cancel bookings: an unpaid deposit invoice is voided by the cancel (free window: nothing left to remind or to stop
  credit on; inside the fee window: the monthly draft bills the whole fee), a partly paid one stays for finance;
- decision D4c: two invented DMCs price a booking (a line's rate and a tour part's rate): its deposit takes the highest
  deposit % and the earliest deposit due day, its balance the earliest balance date, each recorded with its contract
  (``agency_invoice.terms_basis``, shown on the staff invoice and the booking's payment terms); without supplier terms
  the AA default is recorded.

Dates are relative to the database day (the job reads ``current_date``). Names are invented."""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal

import asyncpg
import pytest

from app.agency_billing import booking_invoices as bi
from app.agency_billing import drafts, reminders
from app.b2b import cancellation, desk
from app.b2b.access import TenantBoundPool
from tests.integration import ops
from tests.integration import test_aa1037_agency_billing as base
from tests.integration.test_aa1037_agency_billing import FIN_A, Client, _as, _entity, _err, _hold, _ok, _partner

# The AA-1037 fixtures (purge of the it-1037 partners, the CIS billing view stand-in, the staff client, a pool).
admin = base.admin
client = base.client
pool = base.pool

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

INVOICES_SQL = """
SELECT i.id::text AS id, i.number, i.status, i.total, i.due_date, i.issued_on, i.period_start, i.issued_by,
       i.idempotency_key, l.line_role, l.amount
  FROM booking.agency_invoice i JOIN booking.agency_invoice_line l ON l.invoice_id = i.id
 WHERE i.source_hold_id = $1::uuid ORDER BY i.created_at, l.line_no
"""


async def _invoices(admin: asyncpg.Connection, hold: str) -> list[asyncpg.Record]:
    return await admin.fetch(INVOICES_SQL, hold)


async def _deposit_due(admin: asyncpg.Connection, hold: str) -> object:
    tz = await desk.ops_timezone(admin)
    return await admin.fetchval(
        "SELECT (booking.b2b_answer_due(confirmed_at, 3, $2) AT TIME ZONE $2)::date FROM booking.b2b_holds"
        " WHERE id = $1::uuid",
        hold,
        tz,
    )


async def test_deposit_on_confirm_and_one_full_invoice_for_a_late_booking(
    client: Client, admin: asyncpg.Connection, pool: asyncpg.Pool
) -> None:
    c, cis = client
    await _entity(c, cis)
    tid, pid = await _partner(admin, "Saffron Cove")
    now = await admin.fetchval("SELECT now()")
    today = await admin.fetchval("SELECT current_date")
    far = await _hold(admin, pid, tid, total="1000.00", confirmed=now, departs=today + timedelta(days=120), tag="far")
    near = await _hold(admin, pid, tid, total="400.00", confirmed=now, departs=today + timedelta(days=20), tag="near")

    out = await bi.run(pool, hold_id=far, actor="job:it1361")
    assert (out["bookings"], out["invoiced"], out["issued"], out["blocked"]) == (1, 1, 1, {})
    [dep] = await _invoices(admin, far)
    assert (dep["status"], dep["line_role"], dep["total"], dep["amount"]) == ("issued", "deposit", Decimal("300.00"),
                                                                              Decimal("300.00"))  # fmt: skip
    assert dep["number"].startswith("AAT-") and dep["issued_on"] == today and dep["period_start"] == today
    assert dep["due_date"] == await _deposit_due(admin, far) and dep["due_date"] > today
    assert dep["issued_by"] == bi.ACTOR and dep["idempotency_key"] == f"booking:{far}:deposit"
    again = await bi.run(pool, hold_id=far, actor="job:it1361")
    assert (again["not_due"], again["issued"]) == (1, 0) and len(await _invoices(admin, far)) == 1

    # Linear "done when": a booking 20 days out gets one full invoice, due before departure.
    await bi.run(pool, hold_id=near, actor="job:it1361")
    [full] = await _invoices(admin, near)
    assert (full["line_role"], full["total"]) == ("full", Decimal("400.00"))
    assert today <= full["due_date"] < today + timedelta(days=20)
    assert full["due_date"] == await _deposit_due(admin, near)

    # the monthly settlement draft of this month bills none of them (fees only)
    month = await drafts.run_settlement(pool, period=today.strftime("%Y-%m"), tenant_id=tid, actor="job:it1361")
    assert month["lines_added"] == 0

    code = await admin.fetchval(
        "SELECT tc.code FROM booking.b2b_holds h JOIN booking.trip_cases tc ON tc.id = h.trip_case_id"
        " WHERE h.id = $1::uuid",
        far,
    )
    listed = await _ok(await c.get("/agency-invoices", params={"q": code}, headers=_as(cis, FIN_A)))
    assert [(i["booking_code"], i["booking_role"], i["source_hold_id"]) for i in listed["items"]] == [
        (code, "deposit", far)
    ]


async def test_a_booking_found_late_and_a_voided_balance(
    client: Client, admin: asyncpg.Connection, pool: asyncpg.Pool
) -> None:
    c, cis = client
    await _entity(c, cis)
    tid, pid = await _partner(admin, "Larkspur Strand")
    now = await admin.fetchval("SELECT now()")
    today = await admin.fetchval("SELECT current_date")
    hold = await _hold(admin, pid, tid, total="1000.00", confirmed=now - timedelta(days=60),
                       departs=today + timedelta(days=40), tag="late")  # fmt: skip

    out = await bi.run(pool, hold_id=hold, actor="job:it1361")
    assert (out["invoiced"], out["issued"]) == (1, 2)
    dep, bal = await _invoices(admin, hold)
    assert (dep["line_role"], dep["amount"], dep["due_date"]) == ("deposit", Decimal("300.00"), today)
    assert (bal["line_role"], bal["amount"], bal["due_date"]) == ("balance", Decimal("700.00"),
                                                                  today + timedelta(days=10))  # fmt: skip
    _err(await c.post(f"/agency-invoices/{dep['id']}/payments", json={"amount": "800.00", "method": "cash",
         "received_on": today.isoformat(), "document_ref": "receipt 61"},
         headers=_as(cis, FIN_A, "pay-it1361-over")), 409, "amount_exceeds_balance")  # fmt: skip

    voided = await _ok(await c.post(f"/agency-invoices/{bal['id']}/void", json={"reason": "wrong amount"},
                                    headers=_as(cis, FIN_A)))  # fmt: skip
    assert voided["status"] == "void"
    redo = await bi.run(pool, hold_id=hold, actor="job:it1361")
    assert (redo["issued"], redo["drafted"]) == (0, 1)
    draft = (await _invoices(admin, hold))[-1]
    assert (draft["status"], draft["line_role"], draft["amount"]) == ("draft", "balance", Decimal("700.00"))
    assert (await bi.run(pool, hold_id=hold, actor="job:it1361"))["drafted"] == 0  # the draft counts as billed
    issued = await _ok(await c.post(f"/agency-invoices/{draft['id']}/issue",
                                    json={"due_date": (today + timedelta(days=10)).isoformat()},
                                    headers=_as(cis, FIN_A)))  # fmt: skip
    assert issued["status"] == "issued" and issued["booking_role"] == "balance"


async def _cancel(admin: asyncpg.Connection, pool: asyncpg.Pool, pid: str, tid: str, hold: str) -> dict[str, object]:
    """The agency's cancel, on the agency connection the route uses (AA-1479: row level security applies)."""
    case = await admin.fetchval("SELECT trip_case_id::text FROM booking.b2b_holds WHERE id = $1::uuid", hold)
    return await cancellation.cancel_booking(TenantBoundPool(pool, tid), partner_id=pid,
                                             client_id=base.CLIENT, booking_id=case,
                                             reason_code="client_cancelled", dry_run=False,
                                             idempotency_key=f"cancel-it1361-{hold[:8]}")  # fmt: skip


MONTHLY_SQL = """
SELECT l.source_hold_id::text AS hold, l.line_role, l.amount FROM booking.agency_invoice_line l
  JOIN booking.agency_invoice i ON i.id = l.invoice_id
 WHERE i.party_tenant_id = $1::uuid AND i.source_hold_id IS NULL AND NOT l.voided ORDER BY l.amount
"""


async def test_a_cancelled_booking_keeps_no_open_booking_invoice(
    client: Client, admin: asyncpg.Connection, pool: asyncpg.Pool
) -> None:
    c, cis = client
    await _entity(c, cis)
    tid, pid = await _partner(admin, "Cobalt Reach")
    now = await admin.fetchval("SELECT now()")
    today = await admin.fetchval("SELECT current_date")
    free = await _hold(admin, pid, tid, total="1000.00", confirmed=now, departs=today + timedelta(days=120), tag="free")
    feed = await _hold(admin, pid, tid, total="1000.00", confirmed=now, departs=today + timedelta(days=50), tag="fee")
    paid = await _hold(admin, pid, tid, total="1000.00", confirmed=now, departs=today + timedelta(days=40), tag="paid")
    for hold in (free, feed, paid):
        await bi.run(pool, hold_id=hold, actor="job:it1361")
    [part] = await _invoices(admin, paid)
    assert (part["line_role"], part["status"]) == ("full", "issued")
    pay = await _ok(await c.post(f"/agency-invoices/{part['id']}/payments", json={"amount": "100.00",
                    "method": "cash", "received_on": today.isoformat(), "document_ref": "receipt 62"},
                    headers=_as(cis, FIN_A, "pay-it1361-part")), 201)  # fmt: skip
    await _ok(await c.post(f"/agency-payments/{pay['id']}/approve", headers=_as(cis, base.FIN_B)))

    # the free window (120 days out, fee 0): the deposit invoice is voided by the cancel, by the system
    assert (await _cancel(admin, pool, pid, tid, free))["fee"]["amount"] == "0.00"
    [dep] = await _invoices(admin, free)
    assert (dep["line_role"], dep["status"]) == ("deposit", "void")
    voided = await admin.fetchrow("SELECT voided_by, void_reason FROM booking.agency_invoice WHERE id = $1::uuid",
                                  dep["id"])  # fmt: skip
    assert (voided["voided_by"], voided["void_reason"]) == (bi.ACTOR, bi.CANCEL_VOID_REASON)
    # inside the fee window (50 days out, 25 %): the deposit is voided too, the monthly draft bills the whole fee
    assert (await _cancel(admin, pool, pid, tid, feed))["fee"]["amount"] == "250.00"
    assert [r["status"] for r in await _invoices(admin, feed)] == ["void"]
    # partly paid: finance decides, the invoice stays issued and the fee line nets what it billed
    assert (await _cancel(admin, pool, pid, tid, paid))["fee"]["amount"] == "250.00"
    assert [r["status"] for r in await _invoices(admin, paid)] == ["issued"]

    # nothing more is written for a cancelled booking, and no reminder ever picks up a voided invoice
    assert (await bi.run(pool, hold_id=free, actor="job:it1361"))["bookings"] == 0
    overdue = {r["id"] for r in await admin.fetch(reminders.OVERDUE_SQL, today + timedelta(days=400), 1000)}
    assert dep["id"] not in overdue and part["id"] in overdue
    month = await drafts.run_settlement(pool, period=today.strftime("%Y-%m"), tenant_id=tid, actor="job:it1361")
    assert month["lines_added"] == 2
    assert [(r["hold"], r["line_role"], r["amount"]) for r in await admin.fetch(MONTHLY_SQL, tid)] == [
        (paid, "cancellation_fee", Decimal("-750.00")),
        (feed, "cancellation_fee", Decimal("250.00")),
    ]


# ── Decision D4c: the terms of the supplier contracts that priced the booking ───────────────────────────────────────

SUPPLIER = "it-1361 supplier"
ADMIN = "it-1361-admin"


async def _priced_by(admin: asyncpg.Connection, quote: str, today: object) -> tuple[str, str]:
    """Two invented DMCs price the quote: line 1 (a transfer) under contract A (40 %, due 10 days after the
    confirmation, balance 21 days before), the sold part of line 2 (a tour) under contract B (25 %, 5 days, 45 days).
    Returns (contract A id, contract B id). Drafts are enough: the terms are read whatever the contract status."""
    ids: list[str] = []
    for n, (name, pct, due, before) in enumerate((("Lantern Bay Journeys", "40", 10, 21),
                                                 ("Copperleaf Tours", "25", 5, 45)), start=1):  # fmt: skip
        sid = await admin.fetchval(
            "INSERT INTO booking.suppliers (company_name, categories, country_code, contact_email)"
            " VALUES ($1, ARRAY['dmc'], 'VN', 'desk@example.test') RETURNING id::text",
            f"{SUPPLIER} {name}",
        )
        service = await admin.fetchval(
            "INSERT INTO booking.services (supplier_id, service_type, title) VALUES ($1::uuid, 'transfer', $2)"
            " RETURNING id::text",
            sid,
            f"{name} coach day",
        )
        contract = await admin.fetchval(
            "INSERT INTO booking.supplier_contracts (supplier_id, title, valid_from, currency, status, created_by)"
            " VALUES ($1::uuid, $2, current_date - 30, 'USD', 'draft', 'it-1037-fin-a') RETURNING id::text",
            sid,
            f"{name} 2027",
        )
        await admin.execute(
            "INSERT INTO booking.supplier_contract_terms (supplier_contract_id, deposit_pct, deposit_due_days,"
            " balance_due_days_before, created_by) VALUES ($1::uuid, $2::numeric, $3, $4, 'it-1037-fin-a')",
            contract,
            pct,
            due,
            before,
        )
        rate = await admin.fetchval(
            "INSERT INTO booking.supplier_rates (supplier_contract_id, service_id, valid_from, unit, net_amount,"
            " currency, created_by) VALUES ($1::uuid, $2::uuid, current_date - 30, 'group', 100, 'USD',"
            " 'it-1037-fin-a') RETURNING id::text",
            contract,
            service,
        )
        rates = [rate] if n == 1 else []
        await admin.execute(
            "INSERT INTO booking.b2b_quote_lines (quote_id, line_no, line_ref, component_id, component_kind,"
            " service_date, pax_adult, pax_child, pax_infant, rooms, unit, availability, b2b_price, net_cost_usd,"
            " supplier_rate_ids, agency_discount_pct) VALUES ($1::uuid, $2, $3, $4, $5, $6, 2, 0, 0, '[]',"
            " 'per_line', 'available', 500, 100, $7::uuid[], 0)",
            quote,
            n,
            f"L{n}",
            f"sv:{service}" if n == 1 else "tp:00000000-0000-4000-8000-000000001361",
            "transfer" if n == 1 else "trip_plan",
            today,
            rates,
        )
        if n == 2:
            await admin.execute(
                "INSERT INTO booking.b2b_quote_line_parts (quote_id, line_no, part_no, day_no, service_date,"
                " service_id, supplier_id, quantity, nights, pax, supplier_rate_ids)"
                " VALUES ($1::uuid, 2, 1, 1, $2, $3::uuid, $4::uuid, 1, 1, 2, ARRAY[$5::uuid])",
                quote,
                today,
                service,
                sid,
                rate,
            )
        ids.append(contract)
    return ids[0], ids[1]


async def _drop_suppliers(admin: asyncpg.Connection, quote: str) -> None:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        await admin.execute("DELETE FROM booking.b2b_quote_line_parts WHERE quote_id = $1::uuid", quote)
        await admin.execute("DELETE FROM booking.b2b_quote_lines WHERE quote_id = $1::uuid", quote)
        contracts = ("SELECT c.id FROM booking.supplier_contracts c JOIN booking.suppliers s ON s.id = c.supplier_id"
                     " WHERE s.company_name LIKE 'it-1361 supplier%'")  # fmt: skip
        await admin.execute(f"DELETE FROM booking.supplier_rates WHERE supplier_contract_id IN ({contracts})")  # noqa: S608
        await admin.execute(f"DELETE FROM booking.supplier_contract_terms WHERE supplier_contract_id IN ({contracts})")  # noqa: S608
        await admin.execute(f"DELETE FROM booking.supplier_contracts WHERE id IN ({contracts})")  # noqa: S608
        suppliers = "SELECT id FROM booking.suppliers WHERE company_name LIKE 'it-1361 supplier%'"
        await admin.execute(f"DELETE FROM booking.services WHERE supplier_id IN ({suppliers})")  # noqa: S608
        await admin.execute("DELETE FROM booking.suppliers WHERE company_name LIKE 'it-1361 supplier%'")


async def test_the_deposit_and_the_balance_follow_the_strictest_dmc_terms(
    client: Client, admin: asyncpg.Connection, pool: asyncpg.Pool
) -> None:
    c, cis = client
    await _entity(c, cis)
    tid, pid = await _partner(admin, "Tamarind Quay")
    now = await admin.fetchval("SELECT now()")
    today = await admin.fetchval("SELECT current_date")
    hold = await _hold(admin, pid, tid, total="1000.00", confirmed=now, departs=today + timedelta(days=120), tag="dmc")
    quote = await admin.fetchval("SELECT quote_id::text FROM booking.b2b_holds WHERE id = $1::uuid", hold)
    try:
        a, b = await _priced_by(admin, quote, today)
        out = await bi.run(pool, hold_id=hold, actor="job:it1361")
        assert (out["issued"], out["blocked"]) == (1, {})
        [dep] = await _invoices(admin, hold)
        # A's 40 % (the highest), B's 5 days (the earliest due), counted from the confirmation day in the ops zone
        tz = await desk.ops_timezone(admin)
        confirmed_local = await admin.fetchval(
            "SELECT (confirmed_at AT TIME ZONE $2)::date FROM booking.b2b_holds WHERE id = $1::uuid", hold, tz
        )
        assert (dep["line_role"], dep["amount"]) == ("deposit", Decimal("400.00"))
        assert dep["due_date"] == confirmed_local + timedelta(days=5)
        basis = await admin.fetchval("SELECT terms_basis FROM booking.agency_invoice WHERE id = $1::uuid", dep["id"])
        basis = basis if isinstance(basis, dict) else json.loads(basis)
        assert basis["source"] == "dmc" and basis["deposit_pct"] == "40.00"
        assert (basis["deposit_pct_set_by"]["contract_id"], basis["deposit_due_set_by"]["contract_id"],
                basis["balance_set_by"]["contract_id"]) == (a, b, b)  # fmt: skip
        assert basis["balance_due_on"] == (today + timedelta(days=120 - 45)).isoformat()

        # staff see it on the invoice and on the booking; the agency's own invoice API never carries it
        inv = await _ok(await c.get(f"/agency-invoices/{dep['id']}", headers=_as(cis, FIN_A)))
        assert inv["terms_basis"]["label"] == f"DMC terms: {SUPPLIER} Copperleaf Tours, {SUPPLIER} Lantern Bay Journeys"
        code = await admin.fetchval(
            "SELECT tc.code FROM booking.b2b_holds h JOIN booking.trip_cases tc ON tc.id = h.trip_case_id"
            " WHERE h.id = $1::uuid",
            hold,
        )
        # sales open the booking page (b2b_desk.read) but agency invoices are finance data (agency_billing.read)
        page = await _ok(await c.get(f"/b2b-desk/bookings/{code}/payment-terms", headers=_as(cis, base.SALES)))
        assert page["terms"]["source"] == "dmc" and page["terms"]["deposit_pct"] == "40.00"
        assert page["terms"]["invoices"] == []
        assert page["terms"]["deposit_pct_set_by"]["contract_id"] == a  # sales hold supply.read
        await ops.staff(admin, (ADMIN, "admin"))
        as_admin = {"Authorization": f"Bearer {cis.token(sub=ADMIN, cis_role='reviewer')}"}
        page = await _ok(await c.get(f"/b2b-desk/bookings/{code}/payment-terms", headers=as_admin))
        assert [(i["role"], i["status"], i["total"]) for i in page["terms"]["invoices"]] == [
            ("deposit", "issued", "400.00")
        ]
    finally:
        await _drop_suppliers(admin, quote)


async def test_without_supplier_terms_the_aa_default_is_recorded(
    client: Client, admin: asyncpg.Connection, pool: asyncpg.Pool
) -> None:
    c, cis = client
    await _entity(c, cis)
    tid, pid = await _partner(admin, "Juniper Mews")
    now = await admin.fetchval("SELECT now()")
    today = await admin.fetchval("SELECT current_date")
    hold = await _hold(admin, pid, tid, total="1000.00", confirmed=now, departs=today + timedelta(days=120), tag="aa")
    await bi.run(pool, hold_id=hold, actor="job:it1361")
    [dep] = await _invoices(admin, hold)
    assert dep["due_date"] == await _deposit_due(admin, hold)
    inv = await _ok(await c.get(f"/agency-invoices/{dep['id']}", headers=_as(cis, FIN_A)))
    assert (inv["terms_basis"]["source"], inv["terms_basis"]["label"]) == ("aa_default", "AA default")
    assert inv["terms_basis"]["deposit_pct_set_by"] is None
