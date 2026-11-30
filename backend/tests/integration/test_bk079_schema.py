"""AA-1189 D2 (bk-079) on a real PostgreSQL: registration and re-run no-op, the grants (role booking appends rule rows,
never rewrites them; cis_app reads the contract view and nothing behind it), the maker-checker on an assortment rule
approval (the maker is refused, a second person is accepted, the entity CHECK keeps one target per approval), and the
contract view booking.v_tenant_assortment_v1 (booking.assortment.v1): no row for an unrestricted tenant, one row per
rule in force, the approved row created last wins, 'inherit' removes a rule, an allow-list tenant without a rule has
one row with scope NULL, a pending row is not in force.

All names are invented."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "079_partner_assortment.sql"
MAKER, CHECKER = "it-1189d2-maker", "it-1189d2-checker"
TENANT = "b1189d20-0000-4000-8000-0000000000c1"
SOURCE_ID = "b1189d20-0000-4000-8000-0000000000a1"
APPROVE = (
    "INSERT INTO booking.partner_price_approvals (entity_type, partner_assortment_rule_id, approved_by)"
    " VALUES ('partner_assortment_rule', $1::uuid, $2)"
)
VIEW = (
    "SELECT mode, scope, country_code, source_id, effect FROM booking.v_tenant_assortment_v1"
    " WHERE tenant_id = $1::uuid ORDER BY scope NULLS FIRST, country_code, source_id"
)


async def _purge(conn: asyncpg.Connection) -> None:
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        await conn.execute(
            "DELETE FROM booking.partner_price_approvals WHERE partner_assortment_rule_id IN"
            " (SELECT r.id FROM booking.partner_assortment_rules r JOIN booking.b2b_partners p ON p.id = r.partner_id"
            " WHERE p.tenant_id = $1::uuid)",
            TENANT,
        )
        await conn.execute(
            "DELETE FROM booking.partner_assortment_rules WHERE partner_id IN"
            " (SELECT id FROM booking.b2b_partners WHERE tenant_id = $1::uuid)",
            TENANT,
        )
        await conn.execute("DELETE FROM booking.b2b_partners WHERE tenant_id = $1::uuid", TENANT)
        await conn.execute("DELETE FROM booking.trip_plans WHERE source_id = $1", SOURCE_ID)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _purge(conn)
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


async def _partner(conn: asyncpg.Connection) -> str:
    found = await conn.fetchval("SELECT id::text FROM booking.b2b_partners WHERE tenant_id = $1::uuid", TENANT)
    if found:
        return str(found)
    return str(
        await conn.fetchval(
            "INSERT INTO booking.b2b_partners (tenant_id, agency_name, status, billing_currency, m2m_client_id)"
            " VALUES ($1::uuid, 'Invented Egret Travel', 'active', 'USD', 'clientbk079') RETURNING id::text",
            TENANT,
        )
    )


async def _rule(
    conn: asyncpg.Connection,
    scope: str,
    effect: str,
    *,
    country: str | None = None,
    plan: str | None = None,
    approve: bool = True,
) -> str:
    rule = await conn.fetchval(
        "INSERT INTO booking.partner_assortment_rules (partner_id, scope, country_code, trip_plan_id, effect,"
        " created_by) VALUES ($1::uuid, $2, $3, $4::uuid, $5, $6) RETURNING id::text",
        await _partner(conn),
        scope,
        country,
        plan,
        effect,
        MAKER,
    )
    if approve:
        await conn.execute(APPROVE, rule, CHECKER)
    return str(rule)


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    before = await admin.fetchval("SELECT count(*) FROM pg_catalog.pg_constraint")
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert await admin.fetchval("SELECT count(*) FROM pg_catalog.pg_constraint") == before
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-079'") == 1


async def test_grants_stay_narrow(admin: asyncpg.Connection) -> None:
    def table(role: str, name: str, priv: str) -> object:
        return admin.fetchval("SELECT has_table_privilege($1, $2, $3)", role, name, priv)

    assert await table("booking", "booking.partner_assortment_rules", "INSERT") is True
    assert await table("booking", "booking.partner_assortment_rules", "UPDATE") is False
    assert await table("booking", "booking.partner_assortment_rules", "DELETE") is False
    assert await table("cis_app", "booking.v_tenant_assortment_v1", "SELECT") is True
    assert await table("cis_app", "booking.v_tenant_assortment_v1", "INSERT") is False
    assert await table("cis_app", "booking.partner_assortment_rules", "SELECT") is False
    assert await table("cis_app", "booking.partner_price_approvals", "SELECT") is False


async def test_shape_check_and_maker_checker(app_conn: asyncpg.Connection) -> None:
    partner = await _partner(app_conn)
    for scope, country, effect in (("mode", "VN", "all"), ("country", None, "deny"), ("country", "VN", "all"),
                                   ("mode", None, "deny"), ("country", "vn", "deny")):  # fmt: skip
        with pytest.raises(asyncpg.CheckViolationError):
            await app_conn.execute(
                "INSERT INTO booking.partner_assortment_rules (partner_id, scope, country_code, effect, created_by)"
                " VALUES ($1::uuid, $2, $3, $4, $5)",
                partner,
                scope,
                country,
                effect,
                MAKER,
            )
    rule = await _rule(app_conn, "country", "deny", country="VN", approve=False)
    with pytest.raises(asyncpg.CheckViolationError):  # the maker approves their own rule
        await app_conn.execute(APPROVE, rule, MAKER)
    with pytest.raises(asyncpg.CheckViolationError):  # one approval names one target
        await app_conn.execute(
            "INSERT INTO booking.partner_price_approvals (entity_type, partner_assortment_rule_id, approved_by)"
            " VALUES ('partner_rate_card', $1::uuid, $2)",
            rule,
            CHECKER,
        )
    await app_conn.execute(APPROVE, rule, CHECKER)
    with pytest.raises(asyncpg.UniqueViolationError):  # approved once
        await app_conn.execute(APPROVE, rule, "it-1189d2-third")
    with pytest.raises(asyncpg.InsufficientPrivilegeError):  # append-only
        await app_conn.execute("UPDATE booking.partner_assortment_rules SET effect = 'allow' WHERE id = $1", rule)


async def test_the_contract_view(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    async def view() -> list[tuple[object, ...]]:
        async with admin.transaction():
            await admin.execute("SET LOCAL ROLE cis_app")
            return [tuple(r) for r in await admin.fetch(VIEW, TENANT)]

    await _partner(app_conn)
    assert await view() == []  # an agency with no rule sees every tour: no row
    await _rule(app_conn, "country", "deny", country="LA", approve=False)
    assert await view() == []  # a pending rule is not in force

    plan = str(uuid.uuid4())
    await admin.execute(
        "INSERT INTO booking.trip_plans (id, source_system, source_id, sellable) VALUES ($1::uuid, 'cis', $2, false)",
        plan,
        SOURCE_ID,
    )
    await _rule(app_conn, "country", "deny", country="VN")
    await _rule(app_conn, "trip_plan", "allow", plan=plan)
    assert await view() == [
        ("all", "country", "VN", None, "deny"),
        ("all", "trip_plan", None, SOURCE_ID, "allow"),
    ]
    await _rule(app_conn, "country", "allow", country="VN")  # created last: wins
    await _rule(app_conn, "trip_plan", "inherit", plan=plan)  # removes the tour rule
    assert await view() == [("all", "country", "VN", None, "allow")]
    await _rule(app_conn, "country", "inherit", country="VN")
    assert await view() == []
    await _rule(app_conn, "mode", "allow_list")
    assert await view() == [("allow_list", None, None, None, None)]
    await _rule(app_conn, "country", "allow", country="TH")
    assert await view() == [("allow_list", "country", "TH", None, "allow")]
