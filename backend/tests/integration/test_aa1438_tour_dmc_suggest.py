"""AA-1438 on a real PostgreSQL (role ``booking``): the operating DMC suggested from the CIS tour-supplier link.

``catalog.v_tour_supplier_v1`` (CIS 557) is stood in by a table with its exact columns and the booking-only grant.

- Without the view: the list says ``view_ready: false`` and a confirm is 503; the price file prefill is empty.
- The list: a linked active DMC (``cis_link``), an old hidden DMC merged into a new one (the new one,
  ``merged_from_hidden``), and never a hidden, inactive or hotel-only supplier; a plan staff already set is ``set``.
- Confirm every pending plan: fills only the empty suppliers, one audit row each (before / after, reason, batch),
  capped (the rest is ``remaining``); a supplier staff set is never overwritten; an explicit item that is not the
  suggestion any more is skipped.
- Undo the batch: the suppliers are empty again (audited), except a plan changed since.
- The seeded cap (bk-105) is in force.

All names are invented."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from app.auth.staff import Staff
from app.catalog import liveness, price_import_pack
from app.catalog import tour_dmc_suggest as sug
from app.errors import Invalid, Unavailable
from tests.integration.conftest import activate_supplier, as_booking_owner

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

# Copied from the CIS 557 view (AA-1438, contract catalog.tour_supplier.v1): its four columns in order.
CIS_557_COLUMNS = "source_system text, source_id text, supplier_id uuid, updated_at timestamp with time zone"
STAFF = Staff("it-1438-admin", None, "Invented Admin", "admin", True, None)
KEYS = [f"it-1438-{c}" for c in "abcdefgh"]
TODAY = date(2027, 3, 1)


async def _supplier(admin: asyncpg.Connection, name: str, categories: list[str], *, active: bool = True) -> str:
    sid = await admin.fetchval(
        "INSERT INTO booking.suppliers (company_name, categories, country_code) VALUES ($1, $2, 'VN')"
        " RETURNING id::text",
        f"it-1438 {name}",
        categories,
    )
    if active:
        await activate_supplier(admin, sid)
    else:
        await admin.execute("UPDATE booking.suppliers SET status = 'inactive' WHERE id = $1::uuid", sid)
    return sid


async def _hide(admin: asyncpg.Connection, sid: str, merged_into: str | None = None) -> None:
    await admin.execute(
        "UPDATE booking.suppliers SET hidden_at = now(), hidden_by = 'it-1438', hidden_reason = 'Invented old DMC',"
        " merged_into = $2::uuid WHERE id = $1::uuid",
        sid,
        merged_into,
    )


async def _purge(admin: asyncpg.Connection) -> None:
    async with as_booking_owner(admin):
        await admin.execute(
            "DELETE FROM booking.audit_logs WHERE action = ANY($1::text[]) AND after->>'source_id' LIKE 'it-1438-%'",
            [sug.CONFIRMED, sug.UNDONE],
        )
        await admin.execute("DELETE FROM booking.trip_plans WHERE source_id LIKE 'it-1438-%'")
        await admin.execute("UPDATE booking.suppliers SET merged_into = NULL WHERE company_name LIKE 'it-1438 %'")
        await admin.execute("DELETE FROM booking.suppliers WHERE company_name LIKE 'it-1438 %'")
    await admin.execute("DELETE FROM catalog.v_tour WHERE source_id LIKE 'it-1438-%'")
    await admin.execute("DROP TABLE IF EXISTS catalog.v_tour_supplier_v1")
    liveness.reset_cache()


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
async def pool(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Pool]:
    p = await asyncpg.create_pool(migrated_booking_dsn, min_size=1, max_size=2)
    try:
        yield p
    finally:
        await p.close()


@pytest_asyncio.fixture
async def world(admin: asyncpg.Connection) -> dict[str, Any]:
    """Eight plans a..h; the stand-in view links a..g (g to nothing), h is not in the catalog."""
    s = {
        "luma": await _supplier(admin, "Luma Trails", ["dmc"]),
        "old": await _supplier(admin, "Old Fen Tours", ["dmc"]),
        "gone": await _supplier(admin, "Gone Reed Travel", ["dmc"]),
        "idle": await _supplier(admin, "Idle Marsh Tours", ["dmc"], active=False),
        "inn": await _supplier(admin, "Quiet Heron Inn", ["hotel"]),
        "own": await _supplier(admin, "Own Pick Travel", ["dmc"]),
    }
    await admin.execute(
        "INSERT INTO booking.staff_users (cis_user_id, role, active, name) VALUES ($1, 'admin', true, $1)"
        " ON CONFLICT DO NOTHING",
        STAFF.cis_user_id,
    )
    await _hide(admin, s["old"], merged_into=s["luma"])
    await _hide(admin, s["gone"])
    for key in KEYS:
        await admin.execute(
            "INSERT INTO booking.trip_plans (source_system, source_id, sellable) VALUES ('cis', $1, false)", key
        )
    await admin.execute("UPDATE booking.trip_plans SET supplier_id = $2::uuid WHERE source_id = $1", KEYS[5], s["own"])
    await admin.execute(f"CREATE TABLE catalog.v_tour_supplier_v1 ({CIS_557_COLUMNS})")
    await admin.execute("GRANT SELECT ON catalog.v_tour_supplier_v1 TO booking")
    links = [s["luma"], s["old"], s["gone"], s["idle"], s["inn"], s["luma"], None]
    for key, sid in zip(KEYS, links, strict=False):
        await admin.execute("INSERT INTO catalog.v_tour_supplier_v1 VALUES ('cis', $1, $2::uuid, now())", key, sid)
    await admin.execute(
        "INSERT INTO catalog.v_tour (source_id, sku, title) VALUES ($1, 'IT-1438-A', 'Invented Lantern Valley')",
        KEYS[0],
    )
    assert set(sug.VIEW.columns) == {c.split(" ", 1)[0] for c in CIS_557_COLUMNS.split(", ")}
    liveness.reset_cache()
    return s


async def _items(pool: asyncpg.Pool) -> dict[str, dict[str, Any]]:
    async with pool.acquire() as conn:
        out = await sug.suggestions(conn)
    assert out["view_ready"] is True
    return {it["source_id"]: it for it in out["items"] if it["source_id"].startswith("it-1438-")}


async def test_without_the_cis_view_nothing_is_suggested(admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:
    liveness.reset_cache()
    async with pool.acquire() as conn:
        assert await sug.suggestions(conn) == {"view_ready": False, "items": [], "totals": sug.totals(())}
        assert await sug.suggested_codes(conn, ["it-1438-a"]) == {}
        with pytest.raises(Unavailable):
            async with conn.transaction():
                await sug.confirm(conn, STAFF, None, TODAY)


async def test_the_list_suggests_only_a_dmc_that_can_operate(world: dict[str, Any], pool: asyncpg.Pool) -> None:
    items = await _items(pool)
    a, b, c, d, e, f, g, h = (items[k] for k in KEYS)
    assert (a["state"], a["suggested"]["id"], a["reason"]) == (sug.PENDING, world["luma"], sug.CIS_LINK)
    assert (a["sku"], a["title"]) == ("IT-1438-A", "Invented Lantern Valley")
    assert (b["state"], b["suggested"]["id"], b["reason"]) == (sug.PENDING, world["luma"], sug.MERGED)
    assert b["cis_supplier_id"] == world["old"]
    assert [(x["state"], x["skip_reason"]) for x in (c, d, e, g, h)] == [
        (sug.NONE, "supplier_hidden"),
        (sug.NONE, "supplier_inactive"),
        (sug.NONE, "not_dmc"),
        (sug.NONE, "not_linked"),
        (sug.NONE, "not_in_catalog"),
    ]
    assert (f["state"], f["supplier_id"], f["matches"]) == (sug.SET, world["own"], False)
    async with pool.acquire() as conn:
        luma = await conn.fetchval("SELECT code FROM booking.suppliers WHERE id = $1::uuid", world["luma"])
        assert await sug.suggested_codes(conn, KEYS) == {KEYS[0]: luma, KEYS[1]: luma}
        facts = await price_import_pack.export_facts(conn, KEYS)
    assert facts[KEYS[0]]["suggested_supplier_code"] == luma and facts[KEYS[0]]["supplier_code"] is None
    assert "suggested_supplier_code" not in facts[KEYS[5]]  # a supplier staff set is never prefilled over
    async with pool.acquire() as conn:  # AA-1455: one tour (the tour page's DMC panel), its own totals
        one = await sug.suggestions(conn, sug.PENDING, KEYS[0])
    assert [i["source_id"] for i in one["items"]] == [KEYS[0]] and one["totals"][sug.PENDING] == 1


async def test_confirm_fills_empty_suppliers_audited_capped_and_undoable(
    world: dict[str, Any], admin: asyncpg.Connection, pool: asyncpg.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with pool.acquire() as conn:
        assert await sug.confirm_cap(conn, TODAY) == 500  # bk-105 seed in force

    async def cap_one(*_: Any) -> int:
        return 1

    monkeypatch.setattr(sug, "confirm_cap", cap_one)
    async with pool.acquire() as conn, conn.transaction():
        first = await sug.confirm(conn, STAFF, None, TODAY)
    assert (first["confirmed"], first["remaining"], first["max_items"]) == (1, 1, 1)
    async with pool.acquire() as conn, conn.transaction():
        with pytest.raises(Invalid):
            await sug.confirm(conn, STAFF, [{"source_id": k, "supplier_id": world["luma"]} for k in KEYS[:2]], TODAY)
    monkeypatch.undo()
    async with pool.acquire() as conn, conn.transaction():
        wrong = await sug.confirm(conn, STAFF, [{"source_id": KEYS[1], "supplier_id": world["own"]}], TODAY)
    assert wrong["confirmed"] == 0 and wrong["results"][0]["reason"] == "suggestion_changed"
    async with pool.acquire() as conn, conn.transaction():
        second = await sug.confirm(conn, STAFF, None, TODAY)
    assert (second["confirmed"], second["remaining"]) == (1, 0)

    rows = {
        r["source_id"]: r["supplier_id"]
        for r in await admin.fetch(
            "SELECT source_id, supplier_id::text FROM booking.trip_plans WHERE source_id LIKE 'it-1438-%'"
        )
    }
    assert rows[KEYS[0]] == rows[KEYS[1]] == world["luma"]
    assert rows[KEYS[5]] == world["own"]  # never overwritten
    assert all(rows[k] is None for k in (KEYS[2], KEYS[3], KEYS[4], KEYS[6], KEYS[7]))
    audit = await admin.fetch(
        "SELECT entity_id::text, before, after, summary FROM booking.audit_logs WHERE action = $1"
        " AND after->>'source_id' LIKE 'it-1438-%' ORDER BY after->>'source_id'",
        sug.CONFIRMED,
    )
    assert len(audit) == 2
    merged = next(r for r in audit if '"merged_from_hidden"' in r["after"])
    assert '"supplier_id": null' in merged["before"] and world["old"] in merged["after"]

    # A plan changed since the confirm keeps its supplier on undo.
    await admin.execute("UPDATE booking.trip_plans SET supplier_id = $2::uuid WHERE source_id = $1", KEYS[0],
                        world["own"])  # fmt: skip
    async with pool.acquire() as conn, conn.transaction():
        undone = await sug.undo(conn, STAFF, first["batch_id"])
        undone_second = await sug.undo(conn, STAFF, second["batch_id"])
    assert (undone["undone"], undone["results"][0]["reason"]) == (0, "changed_since")
    assert undone_second["undone"] == 1
    after = await admin.fetchval("SELECT supplier_id FROM booking.trip_plans WHERE source_id = $1", KEYS[1])
    assert after is None
    assert (
        await admin.fetchval(
            "SELECT count(*) FROM booking.audit_logs WHERE action = $1 AND after->>'batch_id' = $2",
            sug.UNDONE,
            second["batch_id"],
        )
        == 1
    )
