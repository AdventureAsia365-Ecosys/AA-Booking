"""AA-1362 (bk-086) on a real PostgreSQL: registration and re-run no-op; ``supplier_bills.bill_kind`` (deposit /
balance / full, default full, fixed once the bill leaves received); the early payout columns (request and approval
all or none, maker-checker, fixed once approved, an open bill only; the bill's kind, amount, currency, scope and
lines fixed from the request on); the supplier profile payment terms copied into
the draft and published contracts that set none, each copy audited, never over terms a contract already states.

All names are invented."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "086_supplier_payout_gate.sql"
PREFIX = "it-bk086"
MAKER, CHECKER = "it-bk086-maker", "it-bk086-checker"


async def _purge(conn: asyncpg.Connection) -> None:
    suppliers = "SELECT id FROM booking.suppliers WHERE company_name LIKE 'it-bk086%'"
    contracts = f"SELECT id FROM booking.supplier_contracts WHERE supplier_id IN ({suppliers})"  # noqa: S608
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        await conn.execute(f"DELETE FROM booking.audit_logs WHERE entity_id IN ({contracts})")  # noqa: S608
        # A published contract's terms are fixed (bk-060): the cleanup steps past that guard, in this transaction only.
        await conn.execute("ALTER TABLE booking.supplier_contract_terms DISABLE TRIGGER supplier_contract_terms_guard")
        await conn.execute(f"DELETE FROM booking.supplier_contract_terms WHERE supplier_contract_id IN ({contracts})")  # noqa: S608
        await conn.execute("ALTER TABLE booking.supplier_contract_terms ENABLE TRIGGER supplier_contract_terms_guard")
        await conn.execute("DELETE FROM booking.supplier_bills WHERE bill_number LIKE 'it-bk086%'")
        await conn.execute(f"DELETE FROM booking.supplier_contracts WHERE supplier_id IN ({suppliers})")  # noqa: S608
        await conn.execute("DELETE FROM booking.suppliers WHERE company_name LIKE 'it-bk086%'")


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _purge(conn)
    for staff_id, role in ((MAKER, "contracting"), (CHECKER, "admin")):
        await conn.execute(
            "INSERT INTO booking.staff_users (cis_user_id, role, active, name) VALUES ($1, $2, true, $1)"
            " ON CONFLICT (cis_user_id) DO NOTHING",
            staff_id,
            role,
        )
    try:
        yield conn
    finally:
        await _purge(conn)
        await conn.close()


async def _rerun(conn: asyncpg.Connection) -> None:
    await conn.execute("SET ROLE bk_owner")
    try:
        await conn.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await conn.execute("RESET ROLE")


async def _supplier(conn: asyncpg.Connection, name: str, terms: dict | None) -> str:
    return await conn.fetchval(
        "INSERT INTO booking.suppliers (company_name, categories, country_code, payment_terms)"
        " VALUES ($1, ARRAY['dmc'], 'VN', $2::jsonb) RETURNING id::text",
        f"{PREFIX} {name}",
        json.dumps(terms) if terms is not None else None,
    )


async def _contract(conn: asyncpg.Connection, supplier: str, title: str, *, published: bool = False) -> str:
    cid = await conn.fetchval(
        "INSERT INTO booking.supplier_contracts (supplier_id, title, valid_from, currency, status, created_by)"
        " VALUES ($1::uuid, $2, DATE '2027-01-01', 'USD', 'draft', $3) RETURNING id::text",
        supplier,
        title,
        MAKER,
    )
    if published:
        await conn.execute(
            "UPDATE booking.supplier_contracts SET status = 'published', published_by = $2, published_at = now()"
            " WHERE id = $1::uuid",
            cid,
            CHECKER,
        )
    return cid


async def _terms(conn: asyncpg.Connection, contract: str) -> dict | None:
    row = await conn.fetchrow(
        "SELECT deposit_pct::text AS deposit_pct, deposit_due_days, balance_due_days_before, credit_days_after,"
        " child_pct::text AS child_pct, created_by FROM booking.supplier_contract_terms"
        " WHERE supplier_contract_id = $1::uuid",
        contract,
    )
    return dict(row) if row else None


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    before = await admin.fetchval("SELECT count(*) FROM pg_catalog.pg_constraint")
    await _rerun(admin)
    assert await admin.fetchval("SELECT count(*) FROM pg_catalog.pg_constraint") == before
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-086'") == 1
    enabled = await admin.fetchval(
        "SELECT tgenabled FROM pg_catalog.pg_trigger WHERE tgrelid = 'booking.supplier_contract_terms'::regclass"
        " AND tgname = 'supplier_contract_terms_guard'"
    )
    assert enabled == b"O"


async def test_profile_terms_move_into_contracts_that_state_none(admin: asyncpg.Connection) -> None:
    dep = await _supplier(admin, "Saffron Ferry", {"basis": "deposit_balance", "deposit_percent": "30", "due_days": 21})
    pre = await _supplier(admin, "Moonwell Lodge", {"basis": "prepayment", "due_days": 14})
    after = await _supplier(admin, "Ridgeway Coaches", {"basis": "after_service", "due_days": 30})
    odd = await _supplier(admin, "Quillon Guides", {"basis": "barter_club"})
    draft = await _contract(admin, dep, "Saffron 2027")
    published = await _contract(admin, pre, "Moonwell 2027", published=True)
    child_only = await _contract(admin, after, "Ridgeway 2027")
    await admin.execute(  # a row with a child % only: no payment term yet, so it is filled in, the child % kept
        "INSERT INTO booking.supplier_contract_terms (supplier_contract_id, child_pct, created_by)"
        " VALUES ($1::uuid, 50, $2)",
        child_only,
        MAKER,
    )
    stated = await _contract(admin, after, "Ridgeway 2028")
    await admin.execute(
        "INSERT INTO booking.supplier_contract_terms (supplier_contract_id, credit_days_after, created_by)"
        " VALUES ($1::uuid, 7, $2)",
        stated,
        MAKER,
    )
    untouched = await _contract(admin, odd, "Quillon 2027")

    await _rerun(admin)

    assert await _terms(admin, draft) == {
        "deposit_pct": "30.00", "deposit_due_days": 0, "balance_due_days_before": 21, "credit_days_after": None,
        "child_pct": None, "created_by": "migration:bk-086",
    }  # fmt: skip
    got = await _terms(admin, published)
    assert (got["balance_due_days_before"], got["deposit_pct"]) == (14, None)
    got = await _terms(admin, child_only)
    assert (got["credit_days_after"], got["child_pct"], got["created_by"]) == (30, "50.00", MAKER)
    assert (await _terms(admin, stated))["credit_days_after"] == 7  # a contract's own terms always win
    assert await _terms(admin, untouched) is None  # an unknown basis code is never guessed
    audits = await admin.fetch(
        "SELECT entity_id::text AS id, actor_type, after FROM booking.audit_logs WHERE actor_ref = 'migration:bk-086'"
        " AND entity_id = ANY($1::uuid[])",
        [draft, published, child_only, stated, untouched],
    )
    assert sorted(a["id"] for a in audits) == sorted([draft, published, child_only])
    assert {a["actor_type"] for a in audits} == {"system"}
    assert all("copied_from_supplier_profile" in json.loads(a["after"]) for a in audits)

    await _rerun(admin)  # the copied contracts now state terms: nothing is copied or audited twice
    assert await admin.fetchval(
        "SELECT count(*) FROM booking.audit_logs WHERE actor_ref = 'migration:bk-086' AND entity_id = ANY($1::uuid[])",
        [draft, published, child_only],
    ) == 3  # fmt: skip
    with pytest.raises(asyncpg.ObjectNotInPrerequisiteStateError):  # the published terms are fixed again
        await admin.execute(
            "UPDATE booking.supplier_contract_terms SET balance_due_days_before = 3"
            " WHERE supplier_contract_id = $1::uuid",
            published,
        )


async def _bill(conn: asyncpg.Connection, supplier: str, number: str) -> str:
    return await conn.fetchval(
        "INSERT INTO booking.supplier_bills (supplier_id, bill_number, currency, amount, issue_date, due_date,"
        " idempotency_key, request_sha256, created_by, facts_edited_by)"
        " VALUES ($1::uuid, $2, 'USD', 100, DATE '2027-01-05', DATE '2027-01-20', $3, $4, $5, $5) RETURNING id::text",
        supplier,
        number,
        f"key-{number}",
        "a" * 64,
        MAKER,
    )


async def test_bill_kind_defaults_to_full_and_is_a_received_fact(admin: asyncpg.Connection) -> None:
    sid = await _supplier(admin, "Tidepool Rafting", None)
    bill = await _bill(admin, sid, "it-bk086-1")
    assert await admin.fetchval("SELECT bill_kind FROM booking.supplier_bills WHERE id = $1::uuid", bill) == "full"
    await admin.execute("UPDATE booking.supplier_bills SET bill_kind = 'deposit' WHERE id = $1::uuid", bill)
    with pytest.raises(asyncpg.CheckViolationError):
        await admin.execute("UPDATE booking.supplier_bills SET bill_kind = 'advance' WHERE id = $1::uuid", bill)
    await admin.execute(
        "UPDATE booking.supplier_bills SET status = 'cancelled', cancelled_at = now(), cancelled_by = $2,"
        " cancel_reason = 'entered twice', updated_by = $2 WHERE id = $1::uuid",
        bill,
        CHECKER,
    )
    with pytest.raises(asyncpg.CheckViolationError):
        await admin.execute("UPDATE booking.supplier_bills SET bill_kind = 'full' WHERE id = $1::uuid", bill)


async def test_the_early_payout_is_maker_checker_and_final(admin: asyncpg.Connection) -> None:
    sid = await _supplier(admin, "Lotus Bend Cruises", None)
    bill = await _bill(admin, sid, "it-bk086-2")
    ask = (
        "UPDATE booking.supplier_bills SET early_payout_requested_by = $2, early_payout_requested_at = now(),"
        " early_payout_reason = $3 WHERE id = $1::uuid"
    )
    approve = (
        "UPDATE booking.supplier_bills SET early_payout_approved_by = $2, early_payout_approved_at = now()"
        " WHERE id = $1::uuid"
    )
    with pytest.raises(asyncpg.CheckViolationError):  # an approval needs a request
        await admin.execute(approve, bill, CHECKER)
    with pytest.raises(asyncpg.CheckViolationError):  # the request columns go together
        await admin.execute(
            "UPDATE booking.supplier_bills SET early_payout_requested_by = $2 WHERE id = $1::uuid", bill, MAKER
        )
    await admin.execute(ask, bill, MAKER, "season opening deal with the DMC")
    with pytest.raises(asyncpg.CheckViolationError):  # maker-checker: the requester never approves (no owner flag)
        await admin.execute(approve, bill, MAKER)
    with pytest.raises(asyncpg.CheckViolationError):  # the owner flag needs the business-owner marker
        await admin.execute(
            "UPDATE booking.supplier_bills SET early_payout_approved_by = $2, early_payout_approved_at = now(),"
            " early_payout_owner_self = true WHERE id = $1::uuid",
            bill,
            MAKER,
        )
    await admin.execute(approve, bill, CHECKER)
    with pytest.raises(asyncpg.CheckViolationError):  # an approved early payout is fixed
        await admin.execute(
            "UPDATE booking.supplier_bills SET early_payout_requested_by = NULL, early_payout_requested_at = NULL,"
            " early_payout_reason = NULL, early_payout_approved_by = NULL, early_payout_approved_at = NULL"
            " WHERE id = $1::uuid",
            bill,
        )
    with pytest.raises(asyncpg.CheckViolationError):  # a bill never starts with a request
        await admin.execute(
            "INSERT INTO booking.supplier_bills (supplier_id, bill_number, currency, amount, issue_date, due_date,"
            " idempotency_key, request_sha256, created_by, facts_edited_by, early_payout_requested_by,"
            " early_payout_requested_at, early_payout_reason) VALUES ($1::uuid, 'it-bk086-3', 'USD', 1,"
            " DATE '2027-01-05', DATE '2027-01-20', 'key-it-bk086-3', $2, $3, $3, $3, now(), 'x')",
            sid,
            "b" * 64,
            MAKER,
        )


async def test_what_an_early_payout_covers_is_fixed_from_the_request(admin: asyncpg.Connection) -> None:
    """Review S305: the second admin approves the bill as it stands. From the request on, the bill's kind, amount,
    currency and scope never change and no line is added or deleted; a withdrawn request frees them again."""
    sid = await _supplier(admin, "Copperleaf Treks", None)
    bill = await _bill(admin, sid, "it-bk086-4")
    await admin.execute(
        "UPDATE booking.supplier_bills SET bill_kind = 'deposit', early_payout_requested_by = $2,"
        " early_payout_requested_at = now(), early_payout_reason = 'first booking of a new partner'"
        " WHERE id = $1::uuid",
        bill,
        MAKER,
    )
    for change in ("bill_kind = 'full'", "amount = 900", "currency = 'EUR'"):
        with pytest.raises(asyncpg.CheckViolationError, match="early payout is asked"):
            await admin.execute(
                f"UPDATE booking.supplier_bills SET {change}, updated_by = $2 WHERE id = $1::uuid",  # noqa: S608
                bill,
                CHECKER,
            )
    with pytest.raises(asyncpg.CheckViolationError, match="lines are fixed once an early payout is asked"):
        await admin.execute(
            "INSERT INTO booking.supplier_bill_items (bill_id, supplier_booking_id, amount, created_by)"
            " VALUES ($1::uuid, gen_random_uuid(), 10, $2)",
            bill,
            MAKER,
        )
    # Non-fact edits still pass (notes, the bill number), and the request can be approved.
    await admin.execute("UPDATE booking.supplier_bills SET notes = 'paid early on purpose' WHERE id = $1::uuid", bill)
    await admin.execute(  # withdraw: the facts are free again
        "UPDATE booking.supplier_bills SET early_payout_requested_by = NULL, early_payout_requested_at = NULL,"
        " early_payout_reason = NULL WHERE id = $1::uuid",
        bill,
    )
    await admin.execute(
        "UPDATE booking.supplier_bills SET amount = 120, updated_by = $2 WHERE id = $1::uuid", bill, MAKER
    )
    await admin.execute(
        "UPDATE booking.supplier_bills SET early_payout_requested_by = $2, early_payout_requested_at = now(),"
        " early_payout_reason = 'asked again', early_payout_approved_by = $3, early_payout_approved_at = now()"
        " WHERE id = $1::uuid",
        bill,
        MAKER,
        CHECKER,
    )
    with pytest.raises(asyncpg.CheckViolationError, match="early payout is asked"):  # approved: fixed for good
        await admin.execute(
            "UPDATE booking.supplier_bills SET amount = 150, updated_by = $2 WHERE id = $1::uuid", bill, MAKER
        )
    enabled = await admin.fetchval(
        "SELECT tgenabled FROM pg_catalog.pg_trigger WHERE tgrelid = 'booking.supplier_bill_items'::regclass"
        " AND tgname = 'supplier_bill_items_early_payout_guard'"
    )
    assert enabled == b"O"
