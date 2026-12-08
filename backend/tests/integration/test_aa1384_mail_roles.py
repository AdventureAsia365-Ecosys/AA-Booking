"""AA-1384 (S308): the role mailboxes read of AA-Booking (:mod:`app.mail_roles`) on real PostgreSQL, as role
``booking``.

``catalog.v_mail_role_mailboxes_v1`` (CIS 530) is the stub's plain table (tests/integration/stub_catalog.sql: one row,
the CIS 529 default, version 0). Covers: the default reads admin@ / sales@ / info@ with copies of agency and supplier
mail; a changed row is read on the next load; no row or no grant reads None (the mail then goes out without Reply-To).
The stub row is always put back.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import asyncpg
import pytest
import pytest_asyncio

from app import mail_roles

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

STUB = "catalog.v_mail_role_mailboxes_v1"
DEFAULT = (
    '{"technical": "admin@adventure.asia", "agency": "sales@adventure.asia", "supplier": "info@adventure.asia", '
    '"copy_roles": ["agency", "supplier"]}'
)
RESTORE = (
    f"DROP TABLE IF EXISTS {STUB}; "
    f"CREATE TABLE {STUB} (mailboxes jsonb NOT NULL, version integer NOT NULL, "
    "effective_from timestamptz NOT NULL DEFAULT now()); "
    f"INSERT INTO {STUB} (mailboxes, version) VALUES ('{DEFAULT}'::jsonb, 0); "
    f"GRANT SELECT ON {STUB} TO booking;"
)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        yield conn
    finally:
        await conn.execute(RESTORE)
        await conn.close()


@pytest_asyncio.fixture
async def booking(migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_booking_dsn)
    try:
        yield conn
    finally:
        await conn.close()


async def test_the_default_reads_the_d16_mailboxes(admin: asyncpg.Connection, booking: asyncpg.Connection) -> None:
    assert await booking.fetchval("SELECT current_user AS who") == "booking"
    boxes = await mail_roles.load(booking)
    assert boxes is not None and boxes.version == 0
    assert boxes.addresses == {
        "technical": "admin@adventure.asia",
        "agency": "sales@adventure.asia",
        "supplier": "info@adventure.asia",
    }
    assert boxes.copy_roles == {"agency", "supplier"}


async def test_a_changed_value_is_read_on_the_next_load(admin: asyncpg.Connection, booking: asyncpg.Connection) -> None:
    await admin.execute(
        f"UPDATE {STUB} SET version = 2, mailboxes = jsonb_set(mailboxes, '{{supplier}}', '\"dmc@example.test\"')"
    )
    boxes = await mail_roles.load(booking)
    assert boxes is not None and boxes.version == 2 and boxes.addresses["supplier"] == "dmc@example.test"


async def test_no_row_or_no_grant_reads_none(admin: asyncpg.Connection, booking: asyncpg.Connection) -> None:
    await admin.execute(f"DELETE FROM {STUB}")
    assert await mail_roles.load(booking) is None
    await admin.execute(RESTORE)
    await admin.execute(f"REVOKE SELECT ON {STUB} FROM booking")
    assert await mail_roles.load(booking) is None
