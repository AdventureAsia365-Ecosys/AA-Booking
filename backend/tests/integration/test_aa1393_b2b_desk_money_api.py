"""AA-1393 (bk-092, S308 security review) over HTTP on a real PostgreSQL, as role ``booking``: the "B2B desk" custom
role (Sales without ``bill.read``) never reaches supplier bill money.

- The staff notification feed: the shared-queue rows ``supplier_bill.approved`` / ``.due`` /
  ``.early_payout_requested`` (bill code, amount, currency, supplier name) are not in the desk's feed, not in its bell
  count and not marked read by its mark-all; a bill reader (built-in Product & operations) sees and counts them, and the
  same for a supplier cost / net rate family. A money family the map does not know shows to nobody (default deny). The
  desk keeps its own work rows (and a family with "net" inside a word).
- Every supplier bill read is 403 for the desk: the bill list, one bill, the KPIs, a payout, the case cost vs billed
  panel, the departure costs and the download of a bill document or a payout bank slip.

All names, numbers and codes are invented."""

from __future__ import annotations

import base64
import uuid
from collections.abc import AsyncIterator
from datetime import date
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.auth import custom_roles
from app.db import Database
from app.main import create_app
from app.notifications import service as notifications
from app.settings import Settings
from tests.integration import ops
from tests.staff_tokens import LocalCis

pytestmark = [pytest.mark.integration, pytest.mark.asyncio, pytest.mark.usefixtures("b2c_guard_off")]

DESK_SUB, READER_SUB = "d1393000-0000-4000-8000-0000000000d1", "d1393000-0000-4000-8000-0000000000d2"
DESK, READER = f"cog:{DESK_SUB}", f"cog:{READER_SUB}"
ADMIN, CHECKER, PAYER = "it-1393-admin", "it-1393-checker", "it-1393-payer"
TAG = "it-1393"
PAYOUT_IDEM = f"{TAG}-desk-payout"
BILL_TYPES = ("supplier_bill.approved", "supplier_bill.due", "supplier_bill.early_payout_requested")
COST_TYPES = ("supplier_cost.changed", "supplier_net.changed")
PDF = b"%PDF-1.7\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


class FakeOpsStore:
    bucket = "aa-booking-dev-ops-docs-000000000000"

    async def put(self, key: str, data: bytes, content_type: str, sha256: str) -> None:
        return None

    async def download_url(self, key: str, file_name: str, content_type: str) -> str:
        return f"https://signed.example/{key}"


async def _purge(conn: asyncpg.Connection) -> None:
    await ops.purge_ops(conn)  # supplier bills, payouts, ops files and every supplier_bill.* row
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        await conn.execute(f"DELETE FROM booking.notifications WHERE title LIKE '{TAG} %'")  # noqa: S608 — constant
    await conn.execute("DELETE FROM shared.staff_booking_grant_stub WHERE cognito_sub LIKE 'd1393000-%'")
    custom_roles.forget()


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _purge(conn)
    await ops.staff(conn, (ADMIN, "admin"), (CHECKER, "admin"), (PAYER, "admin"))
    await conn.execute(
        "INSERT INTO shared.staff_booking_grant_stub (cognito_sub, booking_role_code) VALUES ($1, 'custom_b2b_desk')",
        DESK_SUB,
    )
    try:
        yield conn
    finally:
        await _purge(conn)
        await conn.close()


@pytest_asyncio.fixture
async def client(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[tuple[httpx.AsyncClient, Any]]:
    settings = Settings(database_url=migrated_booking_dsn, db_ssl="disable", environment="test", git_sha="ci")
    db, cis = Database(settings), LocalCis()
    app = create_app(settings, db, cis.verifier(), ops_store=FakeOpsStore())
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://booking/booking") as c:
            yield c, cis
    finally:
        await db.close()


@pytest_asyncio.fixture
async def app_conn(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    """The ``booking`` login, the role the services write notifications as."""
    conn = await asyncpg.connect(migrated_booking_dsn)
    try:
        yield conn
    finally:
        await conn.close()


def _desk(cis: LocalCis) -> dict[str, str]:
    return {"Authorization": "Bearer " + cis.workforce.token(["cis-custom", "booking-custom"], sub=DESK_SUB)}


def _reader(cis: LocalCis) -> dict[str, str]:
    return {"Authorization": "Bearer " + cis.workforce.token(["booking-contracting"], sub=READER_SUB)}


def _admin(cis: LocalCis) -> dict[str, str]:
    return {"Authorization": f"Bearer {cis.token(sub=ADMIN, cis_role='admin')}"}


async def _ok(response: httpx.Response, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json()


def _forbidden(response: httpx.Response) -> None:
    assert response.status_code == 403, response.text
    assert response.json()["detail"] == "forbidden", response.json()


async def _feed(c: httpx.AsyncClient, headers: dict[str, str], **params: Any) -> dict[str, Any]:
    return await _ok(await c.get("/notifications", params={"q": TAG, "limit": 100, **params}, headers=headers))


async def test_the_desk_never_sees_nor_counts_supplier_bill_rows(
    client: tuple[httpx.AsyncClient, LocalCis], admin: asyncpg.Connection, app_conn: asyncpg.Connection
) -> None:
    c, cis = client
    desk, reader = _desk(cis), _reader(cis)
    # Both rows exist before the rows below, so their read state starts empty.
    me_desk = await _ok(await c.get("/staff/me", headers=desk))
    assert me_desk["role"] == "custom_b2b_desk" and "bill.read" not in me_desk["permissions"]
    await _ok(await c.get("/staff/me", headers=reader))

    before_desk = (await _feed(c, desk))["unread_count"]
    before_reader = (await _feed(c, reader))["unread_count"]

    bill_id = str(uuid.uuid4())
    for type_ in BILL_TYPES:  # the shapes app.ops.supplier_bills / lifecycle / early_payout write
        await notifications.notify_staff(
            app_conn,
            type=type_,
            title=f"{TAG} Pay BIL-990001: 1250.00 USD to Kestrel Lodges Invented Co",
            message="Approved by Checker; due 2026-12-30. An admin records the payout with the bank slip.",
            entity_type="supplier_bill",
            entity_id=bill_id,
            data={"code": "BIL-990001", "due_date": "2026-12-30", "status": "approved"},
        )
    # Addressed to the desk person: still money, still hidden.
    await notifications.notify_staff(
        app_conn,
        type="supplier_bill.approved",
        title=f"{TAG} Pay BIL-990002: 80.00 USD to Kestrel Lodges Invented Co",
        message=None,
        entity_type="supplier_bill",
        entity_id=bill_id,
        recipient_ref=DESK,
    )
    # A money family the map does not know: nobody sees it (default deny).
    await notifications.notify_staff(
        app_conn,
        type="refund.issued",
        title=f"{TAG} Refund 99.00 USD",
        message=None,
        entity_type=None,
        entity_id=None,
    )
    # A future supplier cost / net rate family reads with the bills; "net" inside a word ("network") is not money.
    for type_ in COST_TYPES + ("network.restored",):
        await notifications.notify_staff(
            app_conn,
            type=type_,
            title=f"{TAG} {type_}: Kestrel Lodges Invented Co net 410.00 USD",
            message=None,
            entity_type=None,
            entity_id=None,
        )
    # The desk's own work row.
    await notifications.notify_staff(
        app_conn,
        type="b2b.on_request",
        title=f"{TAG} BK-990003 has on-request lines",
        message=None,
        entity_type=None,
        entity_id=None,
    )

    desk_feed, reader_feed = await _feed(c, desk), await _feed(c, reader)
    assert sorted(i["type"] for i in desk_feed["items"]) == ["b2b.on_request", "network.restored"]
    assert sorted(i["type"] for i in reader_feed["items"]) == sorted(
        ("b2b.on_request", "network.restored", *BILL_TYPES, *COST_TYPES)
    )
    assert "BIL-990001" not in str(desk_feed) and "1250.00" not in str(desk_feed)
    # The bell count: the desk counts its two rows, the bill reader its seven.
    assert desk_feed["unread_count"] == before_desk + 2
    assert reader_feed["unread_count"] == before_reader + 7
    # A type filter cannot reach a hidden row.
    for type_ in BILL_TYPES + COST_TYPES:
        assert (await _feed(c, desk, type=type_))["items"] == []
        assert len((await _feed(c, reader, type=type_))["items"]) == 1
    assert (await _feed(c, reader, type="refund.issued"))["items"] == []

    # Mark-read of the hidden rows by id marks nothing; mark-all marks only the visible rows.
    hidden_ids = [i["id"] for i in reader_feed["items"] if i["type"] in BILL_TYPES + COST_TYPES]
    marked = await _ok(await c.post("/notifications/read", json={"ids": hidden_ids}, headers=desk))
    assert marked["marked"] == 0
    await _ok(await c.post("/notifications/read", json={"all": True}, headers=desk))
    read_types = await admin.fetch(
        "SELECT n.type FROM booking.notification_reads r JOIN booking.notifications n ON n.id = r.notification_id"
        " WHERE r.cis_user_id = $1 AND n.title LIKE $2",
        DESK,
        f"{TAG} %",
    )
    assert sorted(r["type"] for r in read_types) == ["b2b.on_request", "network.restored"]
    assert (await _feed(c, desk))["unread_count"] == 0


async def test_the_desk_is_refused_every_supplier_bill_read(
    client: tuple[httpx.AsyncClient, LocalCis], admin: asyncpg.Connection
) -> None:
    c, cis = client
    desk, boss = _desk(cis), _admin(cis)
    sup = await ops.supply(admin, "it-1393 Kestrel")
    case = await ops.sold_case(admin, sup, tag="aa1393")
    booking = await ops.confirmed_booking(admin, case, sup["supplier"], item=case["room_item"], net="400.00")
    bill = await ops.bill(
        admin, sup["supplier"], by=ADMIN, case_id=case["id"], lines=((booking, "400.00"),), tag="aa1393-bill"
    )

    def upload(kind: str, entity_type: str, entity_id: str) -> dict[str, Any]:
        return {
            "kind": kind,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "file_name": f"{kind}.pdf",
            "content_type": "application/pdf",
            "data_base64": base64.b64encode(PDF + kind.encode()).decode(),
        }

    bill_file = await _ok(
        await c.post("/ops-files", json=upload("supplier_bill", "supplier_bill", bill["id"]), headers=boss), 201
    )
    await ops.approve_bill(admin, bill["id"], by=CHECKER)
    payout = await ops.payout(admin, bill["id"], "100.00", by=PAYER, tag="aa1393-payout")
    slip = await _ok(
        await c.post("/ops-files", json=upload("payout_evidence", "supplier_payout", payout), headers=boss), 201
    )

    # The bill reader opens them (so a 403 below is the capability, not a missing row).
    await _ok(await c.get(f"/supplier-bills/{bill['id']}", headers=boss))
    await _ok(await c.get(f"/ops-files/{bill_file['id']}/download", headers=boss))

    _forbidden(await c.get("/supplier-bills", headers=desk))
    _forbidden(await c.get(f"/supplier-bills/{bill['id']}", headers=desk))
    _forbidden(await c.get(f"/supplier-bills/{bill['code']}", headers=desk))
    _forbidden(await c.get("/supplier-bills/summary", headers=desk))
    pay = {"amount": "50.00", "method": "bank_transfer", "paid_on": date.today().isoformat(), "reference": "TT-1393"}
    headers = {**desk, "Idempotency-Key": PAYOUT_IDEM}
    _forbidden(await c.post(f"/supplier-bills/{bill['id']}/payouts", json=pay, headers=headers))
    _forbidden(await c.get(f"/trip-cases/{case['code']}/supplier-costs", headers=desk))
    _forbidden(await c.get(f"/departures/{uuid.uuid4()}/costs", headers=desk))
    _forbidden(await c.get(f"/ops-files/{bill_file['id']}/download", headers=desk))
    _forbidden(await c.get(f"/ops-files/{slip['id']}/download", headers=desk))
    # Nothing moved: one payout, no download recorded for the desk.
    assert (
        await admin.fetchval("SELECT count(*) FROM booking.supplier_payouts WHERE bill_id = $1::uuid", bill["id"]) == 1
    )
    downloads = await admin.fetchval(
        "SELECT count(*) FROM booking.audit_logs WHERE action = 'ops_file.downloaded' AND actor_ref = $1", DESK
    )
    assert downloads == 0
