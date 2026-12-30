"""AA-1489 on a real PostgreSQL: a staff member meets no test supplier (code ``TEST-``) in a list, a count or a picker;
the E2E identity of the nightly runs does; opening one by its id or code, and what already names it, still works.

One real and one test supplier with the same records (a hotel room, an activity, a contract that ends soon), read by
the same role twice: with a staff address and with an E2E address. Every name is invented."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.auth.pilot_fence import E2E_MAIL_DOMAIN
from app.b2b import departure_ops
from app.catalog import price_import
from app.db import Database
from app.suppliers import code_series, list_import
from app.supply import template_lists
from tests.integration.conftest import activate_supplier
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client are used by name
    ADMIN,
    CHECKER,
    MAKER,
    PUBLISH,
    _insert,
    _ok,
    _staff,
    admin,
    client,
)
from tests.staff_tokens import LocalCis, LocalM2M

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Database]
REAL_NAME, TEST_NAME = "Lane Cobalt Valley Travel", "ZZ Lane Cobalt Valley Travel"
TEST_CODE = "TEST-900489"
START = date(2026, 1, 1)


async def _supplier(conn: asyncpg.Connection, name: str, **cols: Any) -> dict[str, str]:
    sid = await _insert(
        conn, "suppliers", company_name=name, categories=["dmc", "guide", "hotel", "activity"], country_code="VN",
        created_by=MAKER, **cols,
    )  # fmt: skip
    await activate_supplier(conn, sid)
    hotel = await _insert(conn, "hotels", supplier_id=sid, name=f"{name} Lodge", created_by=MAKER)
    await _insert(conn, "hotel_room_types", hotel_id=hotel, name="Deluxe", max_occupancy=2, created_by=MAKER)
    await _insert(conn, "services", supplier_id=sid, service_type="activity", title=f"{name} Walk", created_by=MAKER)
    contract = await _insert(
        conn, "supplier_contracts", supplier_id=sid, title=f"{name} rates", valid_from=START,
        valid_to=date.today() + timedelta(days=10), currency="USD", created_by=MAKER,
    )  # fmt: skip
    await conn.execute(PUBLISH, contract, CHECKER)
    return {"id": sid, "code": await conn.fetchval("SELECT code FROM booking.suppliers WHERE id = $1::uuid", sid)}


@pytest_asyncio.fixture
async def pair(admin: asyncpg.Connection) -> tuple[dict[str, str], dict[str, str]]:  # noqa: F811
    return await _supplier(admin, REAL_NAME), await _supplier(admin, TEST_NAME, code=TEST_CODE)


async def _read_as(conn: asyncpg.Connection, email: str) -> None:
    await conn.execute("UPDATE booking.staff_users SET email = $2 WHERE cis_user_id = $1", ADMIN, email)


def _names(key: str) -> Callable[[dict[str, Any]], set[str]]:
    return lambda body: {i[key] for i in body["items"]}


LISTS: tuple[tuple[str, Callable[[dict[str, Any]], set[str]]], ...] = (
    ("/suppliers?q=Cobalt", _names("company_name")),
    ("/contracts/expiring", _names("supplier_name")),
    ("/contracts/without-cancellation-tiers", _names("supplier_name")),
    ("/supply/options?q=Cobalt&kind=room_type", _names("supplier_name")),
    ("/supply/options?q=Cobalt&kind=service", _names("supplier_name")),
    ("/add-ons/services?q=Cobalt", _names("supplier_name")),
)


@pytest.mark.parametrize(("path", "names"), LISTS, ids=[p.split("&q")[0] for p, _ in LISTS])
async def test_a_list_or_picker_shows_a_test_supplier_to_the_runs_only(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    pair: Any,
    path: str,
    names: Callable[[dict[str, Any]], set[str]],
) -> None:
    c, cis, _, _ = client
    await _read_as(admin, "admin@example.test")
    seen = names(await _ok(await c.get(path, headers=_staff(cis, ADMIN))))
    assert REAL_NAME in seen and TEST_NAME not in seen
    await _read_as(admin, f"e2e-any@{E2E_MAIL_DOMAIN}")
    assert {REAL_NAME, TEST_NAME} <= names(await _ok(await c.get(path, headers=_staff(cis, ADMIN))))


async def test_the_counts_leave_test_suppliers_out(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    pair: Any,
) -> None:
    c, cis, _, _ = client
    head = _staff(cis, ADMIN)
    test = await admin.fetchval("SELECT count(*) FROM booking.suppliers WHERE code LIKE 'TEST-%'")
    assert test >= 1
    await _read_as(admin, "admin@example.test")
    staff = await _ok(await c.get("/suppliers/summary", headers=head))
    listed = await _ok(await c.get("/suppliers", headers=head))
    await _read_as(admin, f"e2e-any@{E2E_MAIL_DOMAIN}")
    runs = await _ok(await c.get("/suppliers/summary", headers=head))
    assert runs["total"] - staff["total"] == test
    assert runs["contracts_ending_30d"] > staff["contracts_ending_30d"]
    assert listed["total"] == staff["total"]


async def test_a_named_test_supplier_still_opens(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    pair: tuple[dict[str, str], dict[str, str]],
) -> None:
    c, cis, _, _ = client
    head, (_, test) = _staff(cis, ADMIN), pair
    await _read_as(admin, "admin@example.test")
    for ref in (test["id"], test["code"]):
        assert (await _ok(await c.get(f"/suppliers/{ref}", headers=head)))["company_name"] == TEST_NAME
    own = await _ok(await c.get(f"/contracts/expiring?supplier={test['code']}", headers=head))
    assert _names("supplier_name")(own) == {TEST_NAME}
    bare = await _ok(await c.get(f"/contracts/without-cancellation-tiers?supplier={test['code']}", headers=head))
    assert _names("supplier_name")(bare) == {TEST_NAME}
    options = await _ok(await c.get(f"/supply/options?supplier_id={test['id']}", headers=head))
    assert _names("supplier_name")(options) == {TEST_NAME}


@pytest.mark.parametrize("include", [False, True])
async def test_the_pickers_without_a_page_of_their_own(
    admin: asyncpg.Connection,  # noqa: F811
    pair: tuple[dict[str, str], dict[str, str]],
    include: bool,
) -> None:
    """The departure guide picker, the price workbook's code list and the DMC list's duplicate check."""
    real, test = pair
    guides = {r["code"] for r in await admin.fetch(departure_ops.SUPPLIER_OPTIONS_SQL, include)}
    assert real["code"] in guides and (test["code"] in guides) is include
    codes = {
        r["code"]
        for r in await admin.fetch(template_lists.ACTIVE_SUPPLIERS_SQL, template_lists.SUPPLIER_LIST_MAX, include)
    }
    assert real["code"] in codes and (test["code"] in codes) is include
    lists = await template_lists.price_workbook_lists(admin, price_import.CHANNELS, include_test=include)
    assert (test["code"] in str(lists)) is include
    ctx = await list_import.context(admin, include_test=include)
    assert any(s["code"] == test["code"] for s in ctx.suppliers)  # a row that names the code still finds it


async def test_the_renumbering_is_seen_as_another_code_series(admin: asyncpg.Connection) -> None:  # noqa: F811
    """bk-115 brings the sequence of the test codes: files made before it hold codes of the first series."""
    tx = admin.transaction()
    await tx.start()
    try:
        await admin.execute("DROP SEQUENCE IF EXISTS booking.supplier_test_code_seq")
        assert await code_series.series(admin) == code_series.FIRST
        await admin.execute("CREATE SEQUENCE booking.supplier_test_code_seq")
        assert await code_series.series(admin) == code_series.RENUMBERED
    finally:
        await tx.rollback()


async def test_a_new_supplier_code_is_of_one_of_the_two_series(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
) -> None:
    c, cis, _, _ = client
    body = {"company_name": "Lane Cobalt Ridge Travel", "categories": ["dmc"], "country_code": "VN"}
    made = await _ok(await c.post("/suppliers", json=body, headers=_staff(cis, MAKER)), 201)
    assert made["code"].startswith("SUP-") and code_series.CODE_RE.fullmatch(made["code"])
