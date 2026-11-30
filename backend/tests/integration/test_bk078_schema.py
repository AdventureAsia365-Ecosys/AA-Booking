"""AA-1189 D3 + D4 (bk-078) on a real PostgreSQL: registration and re-run no-op, the policy switch seed, the grants,
the quote line's version columns (a version only on a trip_plan line, provisional only with a version and never
available), and the business-owner self-approval of a partner tier discount or rate card: refused for anyone without
the CIS marker, refused when the flagged approver did not create the row, accepted flagged for the business owner,
and the plain maker-checker unchanged.

The business owner is a ``staff_users`` row with a Cognito identity and a ``shared.staff_booking_grant_stub`` row with
``is_business_owner``; the tech lead the same with the marker off. All names are invented."""

from __future__ import annotations

import itertools
import uuid
from collections.abc import AsyncIterator
from datetime import date, timedelta
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from tests.integration.conftest import apply_migrations

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "078_hand_price_agency_owner_self.sql"
ISS = "https://cognito-idp.us-west-1.amazonaws.com/us-west-1_it1189"
OWNER_SUB, LEAD_SUB = "b1189000-0000-4000-8000-00000000000a", "b1189000-0000-4000-8000-00000000000b"
OWNER, LEAD = f"cog:{OWNER_SUB}", f"cog:{LEAD_SUB}"
MAKER, CHECKER = "it-1189-maker", "it-1189-checker"
DAYS = itertools.count(1)  # a new valid_from per row (one card / discount per scope and day)
TENANT = "b1189000-0000-4000-8000-0000000000c1"
APPROVE_CARD = (
    "INSERT INTO booking.partner_price_approvals (entity_type, partner_rate_card_id, approved_by, owner_self_approved)"
    " VALUES ('partner_rate_card', $1::uuid, $2, $3)"
)
APPROVE_DISCOUNT = (
    "INSERT INTO booking.partner_price_approvals (entity_type, partner_tier_discount_id, approved_by,"
    " owner_self_approved) VALUES ('partner_tier_discount', $1::uuid, $2, $3)"
)


async def _purge(conn: asyncpg.Connection) -> None:
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        people = [MAKER, CHECKER, OWNER, LEAD]
        await conn.execute("DELETE FROM booking.partner_price_approvals WHERE approved_by = ANY($1::text[])", people)
        await conn.execute("DELETE FROM booking.partner_rate_cards WHERE created_by = ANY($1::text[])", people)
        await conn.execute("DELETE FROM booking.partner_tier_discounts WHERE created_by = ANY($1::text[])", people)
        await conn.execute("DELETE FROM booking.b2b_partners WHERE tenant_id = $1::uuid", TENANT)
    await conn.execute("DELETE FROM shared.staff_booking_grant_stub WHERE cognito_sub LIKE 'b1189000-%'")


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _purge(conn)
    for key, sub, marker in ((OWNER, OWNER_SUB, True), (LEAD, LEAD_SUB, False)):
        await conn.execute(
            "INSERT INTO booking.staff_users (cis_user_id, role, active, name, cognito_iss, cognito_sub)"
            " VALUES ($1, 'admin', true, $1, $2, $3) ON CONFLICT (cis_user_id) DO UPDATE SET active = true",
            key,
            ISS,
            sub,
        )
        await conn.execute(
            "INSERT INTO shared.staff_booking_grant_stub (cognito_sub, booking_role_code, is_business_owner)"
            " VALUES ($1, NULL, $2)"
            " ON CONFLICT (cognito_sub) DO UPDATE SET is_business_owner = EXCLUDED.is_business_owner",
            sub,
            marker,
        )
    try:
        yield conn
    finally:
        await _purge(conn)
        await conn.close()


@pytest_asyncio.fixture
async def app_conn(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_booking_dsn)
    try:
        yield conn
    finally:
        await conn.close()


async def _card(conn: asyncpg.Connection, by: str) -> str:
    partner = await conn.fetchval("SELECT id::text FROM booking.b2b_partners WHERE tenant_id = $1::uuid", TENANT)
    if partner is None:
        partner = await conn.fetchval(
            "INSERT INTO booking.b2b_partners (tenant_id, agency_name, status, billing_currency, m2m_client_id)"
            " VALUES ($1::uuid, 'Invented Kestrel Travel', 'active', 'USD', 'clientbk078') RETURNING id::text",
            TENANT,
        )
    return await conn.fetchval(
        "INSERT INTO booking.partner_rate_cards (partner_id, discount_pct, valid_from, contract_ref, created_by)"
        " VALUES ($1::uuid, 0.04, $2, 'Invented contract 78', $3) RETURNING id::text",
        partner,
        date(2030, 1, 1) + timedelta(days=next(DAYS)),
        by,
    )


async def _discount(conn: asyncpg.Connection, by: str) -> str:
    return await conn.fetchval(
        "INSERT INTO booking.partner_tier_discounts (tier_code, discount_pct, valid_from, created_by)"
        " VALUES ('silver', 0.04, $1, $2) RETURNING id::text",
        date(2031, 1, 1) + timedelta(days=next(DAYS)),
        by,
    )


# ── Registration, seed, grants ──────────────────────────────────────────────────────────────────────────────────


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    before = await admin.fetchval("SELECT count(*) FROM pg_catalog.pg_constraint")
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    await apply_migrations(admin, only=[79])  # bk-079 replaces the bk-078 maker-checker body: put it back
    assert await admin.fetchval("SELECT count(*) FROM pg_catalog.pg_constraint") == before
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-078'") == 1


async def test_policy_switch_seeded_on_and_approved(admin: asyncpg.Connection) -> None:
    row = await admin.fetchrow(
        "SELECT p.value::text AS value, p.created_by,"
        " EXISTS (SELECT 1 FROM booking.pricing_policy_events e WHERE e.policy_id = p.id AND e.event = 'approved')"
        " AS approved FROM booking.pricing_policy p"
        " WHERE p.param_key = 'owner_self_approval_partner_prices_allowed' AND p.version_no = 1"
    )
    assert (row["value"], row["created_by"], row["approved"]) == ("true", "seed:bk-078", True)


async def test_grants_stay_narrow(admin: asyncpg.Connection) -> None:
    def col(table: str, column: str, priv: str) -> object:
        return admin.fetchval("SELECT has_column_privilege('booking', $1, $2, $3)", f"booking.{table}", column, priv)

    assert await col("b2b_quote_lines", "price_version_id", "INSERT") is True
    assert await col("b2b_quote_lines", "provisional", "INSERT") is True
    assert await col("b2b_quote_lines", "price_version_id", "UPDATE") is False
    assert await col("partner_price_approvals", "owner_self_approved", "INSERT") is True
    assert await col("partner_price_approvals", "owner_self_approved", "UPDATE") is False


# ── Quote line version columns ──────────────────────────────────────────────────────────────────────────────────


async def test_quote_line_version_check(admin: asyncpg.Connection) -> None:
    """The CHECK copied onto a temp table (no FK): a version only on a trip_plan line, provisional only with a version
    and never available."""
    async with admin.transaction():
        await admin.execute(
            "CREATE TEMP TABLE ql (LIKE booking.b2b_quote_lines INCLUDING DEFAULTS INCLUDING CONSTRAINTS)"
        )
        insert = (
            "INSERT INTO ql (quote_id, line_no, line_ref, component_id, component_kind, service_date, pax_adult,"
            " pax_child, pax_infant, rooms, unit, availability, b2b_price, net_cost_usd, supplier_rate_ids,"
            " agency_discount_pct, price_version_id, provisional) VALUES (gen_random_uuid(), $1, $2, 'tp:x', $3,"
            " DATE '2030-01-01', 2, 0, 0, '[]'::jsonb, 'per_line', $4, 100, 0, '{}', 0, $5::uuid, $6)"
        )
        version = str(uuid.uuid4())
        await admin.execute(insert, 1, "a", "trip_plan", "on_request", None, False)  # as before bk-078
        await admin.execute(insert, 2, "b", "trip_plan", "available", version, False)
        await admin.execute(insert, 3, "c", "trip_plan", "on_request", version, True)
        await admin.execute(insert, 4, "d", "trip_plan", "sold_out", version, True)
        default = await admin.fetchval("SELECT provisional FROM ql WHERE line_ref = 'a'")
        assert default is False
        for n, (kind, availability, ver, provisional) in enumerate(
            [
                ("hotel_room", "available", version, False),  # a version prices only a tour line
                ("trip_plan", "on_request", None, True),  # provisional needs a version
                ("trip_plan", "available", version, True),  # a provisional line is never available
            ],
            start=10,
        ):
            with pytest.raises(asyncpg.CheckViolationError):
                async with admin.transaction():
                    await admin.execute(insert, n, f"x{n}", kind, availability, ver, provisional)


# ── Business-owner self-approval of partner prices ──────────────────────────────────────────────────────────────


async def test_plain_maker_checker_is_unchanged(app_conn: asyncpg.Connection) -> None:
    card = await _card(app_conn, MAKER)
    with pytest.raises(asyncpg.CheckViolationError):  # the maker approves their own row, unflagged
        await app_conn.execute(APPROVE_CARD, card, MAKER, False)
    await app_conn.execute(APPROVE_CARD, card, CHECKER, False)


async def test_the_business_owner_approves_her_own_row_flagged(app_conn: asyncpg.Connection) -> None:
    card = await _card(app_conn, OWNER)
    with pytest.raises(asyncpg.CheckViolationError):  # unflagged: still the maker-checker
        await app_conn.execute(APPROVE_CARD, card, OWNER, False)
    await app_conn.execute(APPROVE_CARD, card, OWNER, True)
    flagged = await app_conn.fetchval(
        "SELECT owner_self_approved FROM booking.partner_price_approvals WHERE partner_rate_card_id = $1::uuid", card
    )
    assert flagged is True
    discount = await _discount(app_conn, OWNER)
    await app_conn.execute(APPROVE_DISCOUNT, discount, OWNER, True)


async def test_a_forged_flag_is_refused(app_conn: asyncpg.Connection) -> None:
    lead_card = await _card(app_conn, LEAD)
    with pytest.raises(asyncpg.CheckViolationError):  # the tech lead has no business-owner marker
        await app_conn.execute(APPROVE_CARD, lead_card, LEAD, True)
    maker_card = await _card(app_conn, MAKER)
    with pytest.raises(asyncpg.CheckViolationError):  # the flag on someone else's row: not a self-approval
        await app_conn.execute(APPROVE_CARD, maker_card, OWNER, True)
    await app_conn.execute(APPROVE_CARD, maker_card, OWNER, False)  # the owner as an ordinary second person
