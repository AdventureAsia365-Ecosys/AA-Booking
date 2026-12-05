"""S305 (root ADR 0006a A10e-7): the record check of an E2E supplier answer (:mod:`app.auth.e2e_staff_supply`) on real
PostgreSQL, as role ``booking``.

``catalog.v_tenant_account_v1`` (CIS 357 + 401) is stood in by a plain table around each test. A request answers True
only when its supplier is the E2E pricing maker's synthetic supply (created by it, marked name) AND its agency is
synthetic in CIS; a real agency, a supplier someone else created (even with a marked name), an unmarked supplier of the
maker, an agency missing from the view, or an unknown request answer False. By id and by ``SR-`` code. All names are
invented.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from app.auth import e2e_staff

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

CIS_401_COLUMNS = (
    "tenant_id uuid, name text, account_status text, suspend_reason text, in_service boolean, kind text, "
    "is_pilot boolean, trade_book boolean, is_synthetic boolean"
)
DROP = "DROP TABLE IF EXISTS catalog.v_tenant_account_v1"
SYNTHETIC = uuid.UUID("00000000-0000-4000-8000-0000000a1355")
REAL = uuid.UUID("00000000-0000-4000-8000-0000000b1355")
MISSING = uuid.UUID("00000000-0000-4000-8000-0000000c1355")  # an agency CIS does not list
MAKER_KEY, OTHER_KEY = "it-1355e-maker", "it-1355e-other"
TAG = "it-1355e"
ROUTE = e2e_staff.SUPPLIER_REQUEST_ANSWER[1]
CLIENT = "aa1355eclient"


async def _purge(conn: asyncpg.Connection) -> None:
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        await conn.execute("DELETE FROM booking.supplier_requests WHERE created_by = $1", TAG)
        await conn.execute("DELETE FROM booking.b2b_quotes WHERE m2m_client_id = $1", CLIENT)
        await conn.execute(f"DELETE FROM booking.suppliers WHERE company_name LIKE '%{TAG} %'")  # noqa: S608
        await conn.execute(f"DELETE FROM booking.b2b_partners WHERE agency_name LIKE '{TAG} %'")  # noqa: S608
        await conn.execute(
            "DELETE FROM booking.staff_users WHERE cis_user_id = ANY($1::text[])", [MAKER_KEY, OTHER_KEY]
        )
    await conn.execute(DROP)


async def _request(conn: asyncpg.Connection, partner: str, supplier: str, n: int) -> dict[str, str]:
    quote = await conn.fetchval(
        "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
        " fx_rate_per_usd, fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct,"
        " rounding, priced_on, total_b2b_price, price_hash, valid_until)"
        " VALUES ($1::uuid, $2, $3, 1, 'USD', 1, 0, current_date, 'base', current_date, 0.2, 0, 'cent', current_date,"
        " 900, repeat('b', 64), now() + interval '7 days') RETURNING id::text",
        partner,
        CLIENT,
        f"crm-line:{TAG}-{n}",
    )
    row = await conn.fetchrow(
        "INSERT INTO booking.supplier_requests (partner_id, proposal_ref, supplier_id, fingerprint, first_quote_id,"
        " sent_at, due_at, answer_hours, created_by)"
        " VALUES ($1::uuid, $2, $3::uuid, repeat($4, 64), $5::uuid, now(), now() + interval '24 hours', 24, $6)"
        " RETURNING id::text, code",
        partner,
        f"crm-line:{TAG}-{n}",
        supplier,
        format(n % 16, "x"),
        quote,
        TAG,
    )
    return dict(row)


async def _seed(conn: asyncpg.Connection) -> dict[str, Any]:
    await conn.execute(DROP)
    await conn.execute(f"CREATE TABLE catalog.v_tenant_account_v1 ({CIS_401_COLUMNS})")
    await conn.execute("GRANT SELECT ON catalog.v_tenant_account_v1 TO booking")
    for tid, synthetic in ((SYNTHETIC, True), (REAL, False)):
        await conn.execute(
            "INSERT INTO catalog.v_tenant_account_v1 VALUES ($1, 'Kestrelmoor Trips', 'active', NULL, true,"
            " 'agency', false, true, $2)",
            tid,
            synthetic,
        )
    out: dict[str, Any] = {}
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        for key, email in ((MAKER_KEY, e2e_staff.E2E_PRICING_MAKER_EMAIL), (OTHER_KEY, "orin@adventure.asia")):
            await conn.execute(
                "INSERT INTO booking.staff_users (cis_user_id, role, active, name, email)"
                " VALUES ($1, 'contracting', true, $1, $2)",
                key,
                email,
            )
        suppliers = {}
        for case, name, creator in (
            ("synthetic", f"SYNTHETIC {TAG} Reed DMC", MAKER_KEY),
            ("marked_by_other", f"SYNTHETIC {TAG} Copy DMC", OTHER_KEY),
            ("unmarked_by_maker", f"{TAG} Plain DMC", MAKER_KEY),
        ):
            suppliers[case] = await conn.fetchval(
                "INSERT INTO booking.suppliers (company_name, categories, country_code, created_by, updated_by)"
                " VALUES ($1, ARRAY['hotel'], 'VN', $2, $2) RETURNING id::text",
                name,
                creator,
            )
        partners = {}
        for label, tid in (("synthetic", SYNTHETIC), ("real", REAL), ("missing", MISSING)):
            partners[label] = await conn.fetchval(
                "INSERT INTO booking.b2b_partners (tenant_id, agency_name, status, billing_currency, m2m_client_id)"
                " VALUES ($1, $2, 'active', 'USD', $3) RETURNING id::text",
                tid,
                f"{TAG} {label}",
                CLIENT,
            )
        cases = (
            ("ok", "synthetic", "synthetic"),
            ("real_agency", "real", "synthetic"),
            ("missing_agency", "missing", "synthetic"),
            ("marked_by_other", "synthetic", "marked_by_other"),
            ("unmarked_by_maker", "synthetic", "unmarked_by_maker"),
        )
        for n, (case, partner, supplier) in enumerate(cases, start=1):
            out[case] = await _request(conn, partners[partner], suppliers[supplier], n)
    return out


@pytest_asyncio.fixture
async def seeded(migrated_admin_dsn: str) -> AsyncIterator[dict[str, Any]]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _purge(conn)
    try:
        yield await _seed(conn)
    finally:
        await _purge(conn)
        await conn.close()


@pytest_asyncio.fixture
async def booking(seeded: dict[str, Any], migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_booking_dsn)
    try:
        yield conn
    finally:
        await conn.close()


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("ok", True),
        ("real_agency", False),
        ("missing_agency", False),
        ("marked_by_other", False),
        ("unmarked_by_maker", False),
    ],
)
async def test_only_a_synthetic_supplier_of_a_synthetic_agency_passes(
    booking: asyncpg.Connection, seeded: dict[str, Any], case: str, expected: bool
) -> None:
    request = seeded[case]
    for ref in (request["id"], request["code"], request["code"].lower()):
        assert await e2e_staff.is_synthetic_record(booking, ROUTE, {"ref": ref}, None) is expected, (case, ref)


async def test_an_unknown_request_is_real(booking: asyncpg.Connection, seeded: dict[str, Any]) -> None:
    assert await e2e_staff.is_synthetic_record(booking, ROUTE, {"ref": str(uuid.uuid4())}, None) is False
    assert await e2e_staff.is_synthetic_record(booking, ROUTE, {"ref": "SR-999999999"}, None) is False
