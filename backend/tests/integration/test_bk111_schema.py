"""AA-1479 (bk-111) on a real PostgreSQL: row level security on every booking.* table that carries an agency key.

- **Catalogue guard**: a base table with an agency key column, or with a foreign key that leads to one, has row level
  security enabled and forced with its policies, or is named here with the reason it has none. A new table fails this
  test until somebody decides.
- **Two SYNTHETIC agencies** (the AA-1476 seed: A has a booking, an open hold and an invoice, B an invoice): a session
  of one agency sees none of the other's rows in any table with NO filter in the query, and changes none; a session that
  acts for an agency but names none reads nothing; the back office (no scope) reads and writes every row.
- The views other apps read (owner bk_owner) keep every row, and a view read by an agency session is fenced.
- The five shared stock functions answer the same totals to an agency as to the back office, name no other agency, and
  leave the scope as it was.
All names are invented.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from tests.integration.test_aa1476_agency_isolation import TENANT_B, two_agencies
from tests.integration.test_bk020_b2b import TENANT, admin, client, plan
from tests.integration.test_bk021_b2b import rules

FIXTURES = (admin, client, plan, rules, two_agencies)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "111_agency_row_level_security.sql"
SCOPE_SQL = "SELECT set_config('app.agency_scope', $1, false), set_config('app.tenant_id', $2, false)"

AGENCY_KEYS = ("partner_id", "tenant_id", "party_tenant_id")
# AA's own records about an agency's trip or a supplier: an agency session reads none (back office policy only).
BACK_OFFICE_ONLY = {
    "agency_invoice_reminder", "supplier_request_links", "staff_assignments", "ops_files", "supplier_bills",
    "supplier_bill_items", "supplier_payouts", "departure_costs", "trip_case_closures",
}  # fmt: skip
# AA's defaults are visible to every agency: rows with party_tenant_id NULL, and the approvals of tier discounts.
WITH_DEFAULTS = {"billing_terms", "trip_plan_billing_terms", "cancellation_policies", "partner_price_approvals"}
# Reached by a foreign key from an agency table, but not the agency's: why there is no policy.
NO_POLICY = {
    "policy_approvals": "approval of a price rule, FX rate or cancellation policy: ids, no agency key or amount",
    "policy_row_closures": "end of a price rule, FX rate or cancellation policy: ids, no agency key or amount",
}
# The agency's own cancel ends its booking's unpaid invoices: one more policy per write, beside the read.
CANCEL_WRITES = {
    "agency_invoice": ["agency_invoice_agency_void", "agency_invoice_agency_delete"],
    "agency_invoice_line": ["agency_invoice_line_agency_void"],
}
OLDER = {"b2b_partners", "tenant_erasure_log"}  # bk-049 / bk-053 and bk-057: policy names <table>_tenant

REACHED_SQL = """
WITH RECURSIVE keyed AS (
    SELECT c.oid FROM pg_class c
     WHERE c.relnamespace = 'booking'::regnamespace AND c.relkind IN ('r', 'p')
       AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
                      AND a.attname = ANY($1::text[]))
), reached AS (
    SELECT oid FROM keyed
    UNION
    SELECT k.conrelid FROM pg_constraint k JOIN reached r ON k.confrelid = r.oid
     WHERE k.contype = 'f' AND k.connamespace = 'booking'::regnamespace
)
SELECT c.relname::text AS name, c.relrowsecurity AS enabled, c.relforcerowsecurity AS forced,
       coalesce((SELECT array_agg(p.polname::text ORDER BY p.polname) FROM pg_policy p WHERE p.polrelid = c.oid),
                '{}') AS policies,
       coalesce((SELECT bool_and(p.polroles::regrole[]::text[] @> ARRAY['booking', 'bk_owner']) FROM pg_policy p
                  WHERE p.polrelid = c.oid), false) AS both_roles
FROM pg_class c JOIN reached USING (oid) ORDER BY 1
"""


@pytest_asyncio.fixture
async def app(migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    """A login of role booking, unbound; each test sets the scope it needs."""
    conn = await asyncpg.connect(migrated_booking_dsn)
    try:
        yield conn
    finally:
        await conn.close()


async def _rows(conn: asyncpg.Connection, tables: list[str], scope: str, tenant: str) -> dict[str, set[str]]:
    """The physical rows (ctid) a session of this scope sees in each table, with no filter at all."""
    await conn.execute(SCOPE_SQL, scope, tenant)
    try:
        return {
            t: {r["at"] for r in await conn.fetch(f"SELECT ctid::text AS at FROM booking.{t}")}  # noqa: S608
            for t in tables
        }
    finally:
        await conn.execute(SCOPE_SQL, "", "")


async def _policy_tables(conn: asyncpg.Connection) -> list[str]:
    return [r["name"] for r in await conn.fetch(REACHED_SQL, AGENCY_KEYS) if r["name"] not in NO_POLICY]


async def test_registered_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:  # noqa: F811
    text = MIGRATION.read_text(encoding="utf-8")
    assert not any(line.startswith("-- migrate:") for line in text.splitlines())
    query = (
        "SELECT tablename, policyname, cmd, qual, with_check FROM pg_policies"
        " WHERE schemaname = 'booking' ORDER BY tablename, policyname"
    )
    before = [dict(r) for r in await admin.fetch(query)]
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(text)
    finally:
        await admin.execute("RESET ROLE")
    assert [dict(r) for r in await admin.fetch(query)] == before
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-111'") == 1


async def test_every_agency_table_is_fenced_or_named_with_a_reason(admin: asyncpg.Connection) -> None:  # noqa: F811
    found = {r["name"]: r for r in await admin.fetch(REACHED_SQL, AGENCY_KEYS)}
    assert BACK_OFFICE_ONLY | WITH_DEFAULTS | OLDER | set(NO_POLICY) <= set(found)
    for name, r in found.items():
        if name in NO_POLICY:
            assert not r["enabled"], name
            continue
        assert r["enabled"] and r["forced"], f"booking.{name} carries an agency's rows and has no row level security"
        agency = [] if name in BACK_OFFICE_ONLY else [f"{name}_tenant" if name in OLDER else f"{name}_agency"]
        assert r["policies"] == sorted([f"{name}_back_office", *agency, *CANCEL_WRITES.get(name, [])]), name
        assert r["both_roles"], name


async def test_an_unfiltered_read_shows_only_the_sessions_own_agency(
    app: asyncpg.Connection,
    admin: asyncpg.Connection,  # noqa: F811
    two_agencies: dict[str, Any],  # noqa: F811
) -> None:
    tables = await _policy_tables(admin)
    office = await _rows(app, tables, "", "")
    a, b = await _rows(app, tables, "agency", TENANT), await _rows(app, tables, "agency", TENANT_B)
    for t in tables:
        assert a[t] <= office[t] and b[t] <= office[t], t
        if t in WITH_DEFAULTS:
            continue
        assert not a[t] & b[t], f"booking.{t}: a row is visible to two agencies"
        if t in BACK_OFFICE_ONLY:
            assert not a[t] and not b[t], t
    # Positive control: the seed is visible to its own agency, so an empty answer above is a fence, not a missing row.
    for t in ("b2b_quotes", "b2b_quote_lines", "b2b_quote_line_parts", "b2b_holds", "b2b_hold_lines", "trip_cases",
              "trip_case_versions", "trip_case_version_itinerary", "version_item_costs", "trip_case_checks",
              "trip_case_status_history", "outbox", "agency_invoice", "agency_invoice_line"):  # fmt: skip
        assert a[t], f"booking.{t}: agency A does not see its own rows"
    assert len(b["b2b_partners"]) == 1 and len(b["agency_invoice"]) == 1 and b["agency_invoice_line"]
    assert not b["b2b_quotes"] and not b["trip_cases"] and not b["outbox"]


async def test_a_scope_without_a_tenant_reads_nothing(
    app: asyncpg.Connection,
    admin: asyncpg.Connection,  # noqa: F811
    two_agencies: dict[str, Any],  # noqa: F811
) -> None:
    tables = await _policy_tables(admin)
    seen = await _rows(app, tables, "agency", "")
    assert {t: n for t, n in seen.items() if n and t not in WITH_DEFAULTS} == {}
    unknown = await _rows(app, tables, "agency", str(uuid.UUID(int=1479)))
    assert {t: n for t, n in unknown.items() if n and t not in WITH_DEFAULTS} == {}


async def test_defaults_are_shared_and_an_agencys_own_terms_are_not(
    app: asyncpg.Connection,
    admin: asyncpg.Connection,  # noqa: F811
    two_agencies: dict[str, Any],  # noqa: F811
) -> None:
    insert = (
        "INSERT INTO booking.billing_terms (party_tenant_id, deposit_pct, balance_days_before_departure, saas_due_days,"
        " settlement_due_days, warn_after_days, suspend_after_days) VALUES ($1::uuid, 0.3, 30, 14, 14, 11, 41)"
    )
    await admin.execute(insert, TENANT)
    try:
        keys = "SELECT DISTINCT party_tenant_id::text AS t FROM booking.billing_terms"
        await app.execute(SCOPE_SQL, "agency", TENANT)
        assert TENANT in {r["t"] for r in await app.fetch(keys)}
        await app.execute(SCOPE_SQL, "agency", TENANT_B)
        assert {r["t"] for r in await app.fetch(keys)} <= {None}
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await app.execute(insert, TENANT_B)
    finally:
        await admin.execute("DELETE FROM booking.billing_terms WHERE party_tenant_id = $1::uuid", TENANT)


async def test_an_unfiltered_write_never_touches_the_other_agency(
    app: asyncpg.Connection,
    admin: asyncpg.Connection,  # noqa: F811
    two_agencies: dict[str, Any],  # noqa: F811
) -> None:
    booking = two_agencies["booking"]
    partner_a = await admin.fetchval("SELECT id FROM booking.b2b_partners WHERE tenant_id = $1::uuid", TENANT)
    await app.execute(SCOPE_SQL, "agency", TENANT_B)
    for sql in (
        "UPDATE booking.b2b_holds SET expires_at = now()",
        "UPDATE booking.b2b_hold_lines SET seats = 1",
        "UPDATE booking.trip_cases SET pax = 1",
        "UPDATE booking.trip_case_versions SET notes = 'x'",
        "UPDATE booking.outbox SET sequenced_at = now()",
        "UPDATE booking.agency_invoice SET currency = 'EUR'",
    ):
        assert await app.execute(sql) == "UPDATE 0", sql
    refused = (
        ("INSERT INTO booking.outbox (stream, event_type, partner_id, hold_id) VALUES ('b2b', 'hold.expired',"
         " $1::uuid, $2::uuid)", (partner_a, booking["hold_id"])),
        ("INSERT INTO booking.trip_case_checks (trip_case_id, code, title, status) VALUES ($1::uuid, 'custom', 'Call',"
         " 'open')", (booking["booking_id"],)),
        ("INSERT INTO booking.trip_cases (status, channel, party_tenant_id) VALUES ('confirmed', 'b2b', $1::uuid)",
         (TENANT,)),
    )  # fmt: skip
    for sql, args in refused:
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await app.execute(sql, *args)
    # The same statements as the back office pass the policies (rolled back): AA staff and the jobs are unchanged.
    await app.execute(SCOPE_SQL, "", "")
    tx = app.transaction()
    await tx.start()
    try:
        assert await app.execute("UPDATE booking.trip_cases SET pax = pax") != "UPDATE 0"
        await app.execute(*(refused[1][0], *refused[1][1]))
    finally:
        await tx.rollback()


async def test_an_agency_only_ends_the_unpaid_invoices_of_its_own_bookings(
    app: asyncpg.Connection,
    admin: asyncpg.Connection,  # noqa: F811
    two_agencies: dict[str, Any],  # noqa: F811
) -> None:
    """The write its cancel needs (void an issued booking invoice with its lines, delete a draft one) and no other."""
    holds = [two_agencies["booking"]["hold_id"], two_agencies["open_hold"]["hold_id"]]
    ids = []
    for hold, key in zip(holds, ("issued", "draft"), strict=True):
        inv = await admin.fetchval(
            "INSERT INTO booking.agency_invoice (party_tenant_id, invoice_kind, period_start, period_end, currency,"
            " subtotal, total, source, created_by, idempotency_key, source_hold_id)"
            " SELECT party_tenant_id, invoice_kind, period_start, period_end, currency, subtotal, total, 'job',"
            " 'job:test', $2, $3::uuid FROM booking.agency_invoice WHERE party_tenant_id = $1::uuid"
            " AND source_hold_id IS NULL RETURNING id::text",
            TENANT, f"it-1479:{key}", hold,
        )  # fmt: skip
        await admin.execute(
            "INSERT INTO booking.agency_invoice_line (invoice_id, invoice_kind, line_no, line_role, description,"
            " unit_price, amount, source_hold_id, created_by)"
            " VALUES ($1::uuid, 'settlement', 1, 'deposit', 'Deposit', 120, 120, $2::uuid, 'job:test')",
            inv, hold,
        )  # fmt: skip
        ids.append(inv)
    issued, draft = ids
    await admin.execute(
        "UPDATE booking.agency_invoice i SET status = 'issued', number = 'AAT-2026-991479', issued_at = now(),"
        " issued_by = 'it-1479', issued_on = m.issued_on, due_date = m.due_date,"
        " billing_entity_id = m.billing_entity_id, issuer = m.issuer, bill_to = m.bill_to"
        " FROM booking.agency_invoice m"
        " WHERE i.id = $1::uuid AND m.party_tenant_id = i.party_tenant_id AND m.source_hold_id IS NULL",
        issued,
    )
    void = ("UPDATE booking.agency_invoice SET status = 'void', voided_at = now(), voided_by = 'it-1479',"
            " void_reason = 'cancelled' WHERE status = 'issued'")  # fmt: skip
    lines = "UPDATE booking.agency_invoice_line SET voided = true"
    delete = "DELETE FROM booking.agency_invoice"
    monthly = "SELECT count(*) AS n FROM booking.agency_invoice WHERE source_hold_id IS NULL AND status = 'issued'"
    office = await admin.fetchval(monthly)

    await app.execute(SCOPE_SQL, "agency", TENANT_B)
    assert [await app.execute(sql) for sql in (void, lines, delete)] == ["UPDATE 0", "UPDATE 0", "DELETE 0"]
    assert await admin.fetchval("SELECT count(*) AS n FROM booking.agency_invoice WHERE id = ANY($1::uuid[])", ids) == 2

    await app.execute(SCOPE_SQL, "agency", TENANT)
    # A booking that is not cancelled keeps its invoices, whatever the query forgets.
    assert [await app.execute(sql) for sql in (void, delete)] == ["UPDATE 0", "DELETE 0"]
    async with admin.transaction():
        await admin.execute("SET LOCAL session_replication_role = replica")  # an open hold has no trip case to name
        await admin.execute(
            "INSERT INTO booking.b2b_cancellations (hold_id, trip_case_id, partner_id, m2m_client_id, policy_id,"
            " reason_code, idempotency_key, departure_date, days_before_departure, fee_pct, currency,"
            " total_b2b_price, fee_amount, refundable_amount)"
            " SELECT h.id, gen_random_uuid(), h.partner_id, 'it1479', gen_random_uuid(), 'agency_cancelled',"
            " 'it-1479-' || h.id, current_date + 60, 60, 0, 'USD', 0, 0, 0"
            " FROM booking.b2b_holds h WHERE h.id = ANY($1::uuid[])",
            holds,
        )
    assert await app.execute(lines) == "UPDATE 0"  # not while the invoice still counts
    for sql in (
        "UPDATE booking.agency_invoice SET staff_note = 'x'",
        "UPDATE booking.agency_invoice SET status = 'issued', number = 'AAT-2026-991480' WHERE status = 'draft'",
    ):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await app.execute(sql)
    # With no filter: only the cancelled booking's invoice, never the agency's monthly one.
    assert await app.execute(void) == "UPDATE 1"
    assert await app.execute(lines) == "UPDATE 1"
    with pytest.raises(asyncpg.RestrictViolationError):  # the bk-042 guard answers before the policy
        await app.execute("UPDATE booking.agency_invoice_line SET voided = false")
    assert await app.execute(delete) == "DELETE 1"
    assert await admin.fetchval("SELECT status FROM booking.agency_invoice WHERE id = $1::uuid", issued) == "void"
    assert not await admin.fetchval("SELECT count(*) AS n FROM booking.agency_invoice_line WHERE invoice_id = $1::uuid",
                                    draft)  # fmt: skip
    assert await admin.fetchval(monthly) == office


async def test_the_running_code_before_the_code_pr_is_unchanged(
    app: asyncpg.Connection,
    two_agencies: dict[str, Any],  # noqa: F811
) -> None:
    """Code that binds app.tenant_id only (before the scope exists) reads the new tables as before: no deploy window."""
    tables = ["b2b_quotes", "b2b_holds", "b2b_hold_lines", "trip_cases", "agency_invoice", "outbox"]
    assert await _rows(app, tables, "", TENANT_B) == await _rows(app, tables, "", "")


async def test_views_keep_their_rows_for_other_apps_and_are_fenced_for_an_agency(
    app: asyncpg.Connection,
    admin: asyncpg.Connection,  # noqa: F811
    two_agencies: dict[str, Any],  # noqa: F811
) -> None:
    status = "SELECT tenant_id::text AS t FROM booking.v_tenant_billing_status"
    tx = admin.transaction()
    await tx.start()
    try:
        await admin.execute("SET LOCAL ROLE cis_app")
        assert {TENANT, TENANT_B} <= {r["t"] for r in await admin.fetch(status)}
        assert await admin.fetchval("SELECT sum(n) AS n FROM booking.v_ops_case_status") >= 1
    finally:
        await tx.rollback()
    supply = "SELECT count(*) AS n FROM booking.v_trip_case_supply_state"
    assert await app.fetchval(supply) >= 1
    await app.execute(SCOPE_SQL, "agency", TENANT_B)
    assert {r["t"] for r in await app.fetch(status)} == {TENANT_B}
    assert await app.fetchval(supply) == 0


async def test_shared_stock_counts_every_agency_and_names_none(
    app: asyncpg.Connection,
    admin: asyncpg.Connection,  # noqa: F811
    two_agencies: dict[str, Any],  # noqa: F811
) -> None:
    dep = await admin.fetchval(
        "SELECT departure_id FROM booking.b2b_hold_lines WHERE hold_id = $1::uuid", two_agencies["booking"]["hold_id"]
    )
    await admin.execute(
        "INSERT INTO booking.departure_allotments (departure_id, partner_id, seats, release_days_before, created_by)"
        " SELECT $1::uuid, id, 2, 1, 'it-1479-maker' FROM booking.b2b_partners WHERE tenant_id = ANY($2::uuid[])",
        dep, [TENANT, TENANT_B],
    )  # fmt: skip
    await admin.execute(
        "UPDATE booking.departure_allotments SET approved_by = 'it-1479-checker', approved_at = now()"
        " WHERE departure_id = $1::uuid", dep,
    )  # fmt: skip
    seats = "SELECT held, sold FROM booking.departure_seat_usage(ARRAY[$1::uuid], NULL, NULL)"
    allots = "SELECT partner_id, seats, used FROM booking.departure_allotment_usage(ARRAY[$1::uuid], NULL)"
    every, both = tuple(await app.fetchrow(seats, dep)), await app.fetch(allots, dep)
    assert every[0] >= 1 and every[1] >= 1  # A's open hold and its booking
    assert len({r["partner_id"] for r in both}) == 2 and None not in {r["partner_id"] for r in both}

    await app.execute(SCOPE_SQL, "agency", TENANT_B)
    own = await app.fetchval("SELECT id FROM booking.b2b_partners")
    assert tuple(await app.fetchrow(seats, dep)) == every
    theirs = await app.fetch(allots, dep)
    assert {r["partner_id"] for r in theirs} == {own, None}
    assert sorted((r["seats"], r["used"]) for r in theirs) == sorted((r["seats"], r["used"]) for r in both)
    # The scope is back after each call, in autocommit and inside a transaction, also for the rooms and seats counts.
    async with app.transaction():
        await app.fetch(seats, dep)
        for fn in ("supply_rooms_booked", "supply_seats_booked"):
            await app.fetch(f"SELECT * FROM booking.{fn}('{{}}', current_date, current_date)")  # noqa: S608
        await app.fetch("SELECT * FROM booking.supply_rooms_held('{}', current_date, current_date, NULL)")
        assert await app.fetchval("SELECT count(*) AS n FROM booking.b2b_holds") == 0
    assert await app.fetchval("SELECT current_setting('app.agency_scope') AS v") == "agency"
    assert await app.fetchval("SELECT count(*) AS n FROM booking.b2b_holds") == 0


async def test_a_booking_of_an_allotment_line_is_counted_by_its_line_only(admin: asyncpg.Connection) -> None:  # noqa: F811
    """The rule the application SQL held before bk-111 (AA-1153): the booking of a B2B line held from the allotment is
    left out of the rooms booked, because the rooms held count that line with its real room count."""
    body = await admin.fetchval(
        "SELECT pg_get_functiondef('booking.supply_rooms_booked(uuid[], date, date)'::regprocedure)"
    )
    flat = " ".join(body.split())
    assert "AND NOT EXISTS ( SELECT 1 FROM booking.trip_case_version_itinerary" in flat
    assert "l.held_as = 'available' AND l.status = 'confirmed'" in flat
