"""AA-1400 on a real PostgreSQL, as role ``booking``: approve clean price versions from one review sheet, and submit
every draft of one workbook import.

1. Three clean pending versions (rows priced from a net, a small change, above the floor) are eligible on the sheet and
   published by one batch: each its own approval by the checker and its own ``price_version.approved`` audit row with
   the same ``batch_id`` and ``batch_size``.
2. Not clean: a first price, a row without a net (the floor cannot be checked), removed dates and a passed window are
   greyed on the sheet and refused by the batch (409 ``not_eligible`` with the reasons); a stale diff 409
   ``diff_changed``; the maker's own version 403 ``maker_checker``, also when the business owner may approve her own
   work; a version approved in between 409 ``not_pending``. Each refused version stays pending, the others publish.
3. A database error in one row rolls back that row only (still pending, no audit row).
4. "Submit all drafts of this import file": every open draft of the caller's file is submitted with one reason;
   another maker's draft of the same file is untouched (one open import draft per tour and maker: a second file
   withdraws the first); a clash is reported per draft; a hand draft or another person's draft is refused.

Names, places and amounts are invented."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import asyncpg
import pytest

from app.auth import self_approval
from app.catalog import price_version_batch, price_versions, trip_plan_sync
from app.errors import Conflict, Forbidden
from tests.integration.price_versions_helper import publish_prices
from tests.integration.test_aa1029_price_chain import (  # noqa: F401 — fixtures used by name
    CHECKER,
    MAKER,
    STAFF_TOUR,
    TODAY,
    TOUR,
    _rule,
    _staff,
    _tours,
    admin,
    pool,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Y = TODAY.year + 2  # a future year: nothing of today's data prices it
OTHER_MAKER = "it-1400-other-maker"
FILE_SHA = "1a" * 32


def _d(month: int, day: int, year: int = Y) -> date:
    return date(year, month, day)


def _net(first: date, last: date, net: str, **over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "channel": "b2b",
        "season": None,
        "valid_from": first,
        "valid_to": last,
        "pax_min": 2,
        "pax_max": 2,
        "currency": "USD",
        "amount": None,
        "net_amount": Decimal(net),
        "net_currency": "USD",
    }
    row.update(over)
    return row


def _both(first: date, last: date, net: str) -> list[dict[str, Any]]:
    """The two bands of the plan (2 and 3 people), priced from the same net."""
    return [_net(first, last, net), _net(first, last, net, pax_min=3, pax_max=3)]


async def _world(admin: asyncpg.Connection, pool: asyncpg.Pool) -> str:  # noqa: F811
    """The plan of STAFF_TOUR with a first price (net 400) over the whole year Y, approved one by one."""
    await _tours(admin)
    await trip_plan_sync.run(pool)
    await _rule(pool)
    async with pool.acquire() as conn, conn.transaction():
        await publish_prices(
            conn, STAFF_TOUR, _both(_d(1, 1), _d(12, 31), "400"), maker=_staff(MAKER), checker=_staff(CHECKER, "admin")
        )
    return str(await admin.fetchval("SELECT id FROM booking.trip_plans WHERE source_id = $1", STAFF_TOUR))


async def _pending(
    pool: asyncpg.Pool,  # noqa: F811
    first: date,
    last: date,
    rows: list[dict[str, Any]],
    maker: str = MAKER,
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        draft = await price_versions.create_draft(
            conn, _staff(maker), STAFF_TOUR, {"copy_from": "none", "travel_from": first, "travel_to": last}
        )
        await price_versions.save_draft(
            conn, _staff(maker), draft["id"], {"travel_from": first, "travel_to": last, "items": rows}
        )
        return await price_versions.submit(conn, _staff(maker), draft["id"], "Supplier rates moved a little")


async def _approved_audits(admin: asyncpg.Connection, ids: list[str]) -> list[dict[str, Any]]:  # noqa: F811
    rows = await admin.fetch(
        "SELECT entity_id::text AS id, actor_ref, after FROM booking.audit_logs WHERE action = 'price_version.approved'"
        " AND entity_id = ANY($1::uuid[]) ORDER BY created_at",
        ids,
    )
    return [{"id": r["id"], "actor": r["actor_ref"], **_json(r["after"])} for r in rows]


def _json(value: Any) -> Any:
    import json

    return json.loads(value) if isinstance(value, str) else value


async def _status(admin: asyncpg.Connection, vid: str) -> tuple[str, str | None]:  # noqa: F811
    row = await admin.fetchrow("SELECT status, approved_by FROM booking.price_list_versions WHERE id = $1::uuid", vid)
    return row["status"], row["approved_by"]


def _sheet_item(sheet: dict[str, Any], vid: str) -> dict[str, Any]:
    return next(i for i in sheet["items"] if i["id"] == vid)


async def test_batch_approves_three_versions_with_one_batch_id(admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:  # noqa: F811
    await _world(admin, pool)
    versions = [await _pending(pool, _d(m, 1), _d(m, 28), _both(_d(m, 1), _d(m, 28), "410")) for m in (2, 3, 4)]
    async with pool.acquire() as conn:
        sheet = await price_version_batch.review_sheet(conn, _staff(CHECKER, "admin"))
    for v in versions:
        item = _sheet_item(sheet, v["id"])
        assert (item["eligible"], item["reasons"], item["diff_sha256"]) == (True, [], v["diff_sha256"]), item
        assert item["diff"]["rows"] and item["impact"] is not None and item["summary"]["rows"] == 2
    items = [(v["id"], _sheet_item(sheet, v["id"])["diff_sha256"]) for v in versions]
    async with pool.acquire() as conn:
        out = await price_version_batch.approve_batch(conn, _staff(CHECKER, "admin"), items)
    assert (out["approved"], out["batch_size"], [i["ok"] for i in out["items"]]) == (3, 3, [True, True, True])
    for v in versions:
        assert await _status(admin, v["id"]) == ("published", CHECKER)
    audits = await _approved_audits(admin, [v["id"] for v in versions])
    assert sorted(a["id"] for a in audits) == sorted(v["id"] for v in versions)
    assert {(a["batch_id"], a["batch_size"], a["actor"]) for a in audits} == {(out["batch_id"], 3, CHECKER)}
    assert not any(a.get("owner_self_approved") for a in audits)


async def test_unclean_stale_own_and_decided_rows_are_refused_and_the_rest_publish(
    admin: asyncpg.Connection,  # noqa: F811
    pool: asyncpg.Pool,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _world(admin, pool)
    clean = await _pending(pool, _d(2, 1), _d(2, 28), _both(_d(2, 1), _d(2, 28), "410"))
    stale = await _pending(pool, _d(3, 1), _d(3, 31), _both(_d(3, 1), _d(3, 31), "405"))
    first = await _pending(pool, _d(1, 1, Y + 1), _d(1, 31, Y + 1), _both(_d(1, 1, Y + 1), _d(1, 31, Y + 1), "420"))
    hand_rows = [
        {**r, "net_amount": None, "net_currency": None, "amount": Decimal("520")}
        for r in _both(_d(5, 1), _d(5, 31), "1")
    ]  # noqa: E501
    hand = await _pending(pool, _d(5, 1), _d(5, 31), hand_rows)
    removed = await _pending(pool, _d(6, 1), _d(6, 30), [_net(_d(6, 1), _d(6, 30), "410")])  # no 3-people row
    passed = await _pending(pool, TODAY - timedelta(days=40), TODAY - timedelta(days=10),
                            _both(TODAY - timedelta(days=40), TODAY - timedelta(days=10), "410"))  # fmt: skip
    decided = await _pending(pool, _d(7, 1), _d(7, 31), _both(_d(7, 1), _d(7, 31), "410"))
    own = await _pending(pool, _d(8, 1), _d(8, 31), _both(_d(8, 1), _d(8, 31), "410"), maker=CHECKER)
    async with pool.acquire() as conn:
        sheet = await price_version_batch.review_sheet(conn, _staff(CHECKER, "admin"))
    expected = {
        clean["id"]: [],
        first["id"]: ["first_price"],
        hand["id"]: ["floor_unknown"],
        removed["id"]: ["rows_removed"],
        passed["id"]: ["first_price", "window_passed"],
        own["id"]: ["own_version"],
    }
    for vid, found in expected.items():
        assert _sheet_item(sheet, vid)["reasons"] == found, vid
    async with pool.acquire() as conn, conn.transaction():  # a single approve between the sheet and the batch
        await price_versions.approve(conn, _staff(CHECKER, "admin"), decided["id"], decided["diff_sha256"])

    async def owner_may(*_: Any, **__: Any) -> bool:  # the business owner with owner_self_approval_allowed on
        return True

    monkeypatch.setattr(self_approval, "may_self_approve", owner_may)
    items = [(v["id"], v["diff_sha256"]) for v in (clean, first, hand, removed, passed, decided, own)]
    items.insert(1, (stale["id"], "0" * 64))
    async with pool.acquire() as conn:
        out = await price_version_batch.approve_batch(conn, _staff(CHECKER, "admin"), items)
    by_id = {i["id"]: i for i in out["items"]}
    assert out["approved"] == 1 and by_id[clean["id"]]["ok"] is True and out["batch_size"] == 8
    assert (by_id[stale["id"]]["status"], by_id[stale["id"]]["code"]) == (409, "diff_changed")
    assert (by_id[decided["id"]]["status"], by_id[decided["id"]]["code"]) == (409, "not_pending")
    assert (by_id[own["id"]]["status"], by_id[own["id"]]["code"]) == (403, "maker_checker")
    for v in (first, hand, removed, passed):
        assert (by_id[v["id"]]["code"], by_id[v["id"]]["reasons"]) == ("not_eligible", expected[v["id"]])
    for v in (stale, first, hand, removed, passed, own):
        assert await _status(admin, v["id"]) == ("pending", None)
    audits = await _approved_audits(admin, [v["id"] for v in (clean, stale, first, hand, removed, passed, own)])
    assert [a["id"] for a in audits] == [clean["id"]] and audits[0]["batch_id"] == out["batch_id"]


async def test_failed_row_leaves_no_partial_state(
    admin: asyncpg.Connection,  # noqa: F811
    pool: asyncpg.Pool,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _world(admin, pool)
    a = await _pending(pool, _d(2, 1), _d(2, 28), _both(_d(2, 1), _d(2, 28), "410"))
    b = await _pending(pool, _d(3, 1), _d(3, 31), _both(_d(3, 1), _d(3, 31), "410"))
    rebuild = price_versions._rebuild

    async def failing(conn: asyncpg.Connection, staff: Any, plan_id: str, action: str, version_id: str) -> dict:
        if version_id == a["id"]:
            raise asyncpg.PostgresError("invented failure")
        return await rebuild(conn, staff, plan_id, action, version_id)

    monkeypatch.setattr(price_versions, "_rebuild", failing)
    async with pool.acquire() as conn:
        out = await price_version_batch.approve_batch(
            conn, _staff(CHECKER, "admin"), [(a["id"], a["diff_sha256"]), (b["id"], b["diff_sha256"])]
        )
    assert [(i["ok"], i.get("code")) for i in out["items"]] == [(False, "internal_error"), (True, None)]
    assert await _status(admin, a["id"]) == ("pending", None)
    assert await _status(admin, b["id"]) == ("published", CHECKER)
    assert [x["id"] for x in await _approved_audits(admin, [a["id"], b["id"]])] == [b["id"]]


async def test_submit_import_file_submits_all_own_drafts_of_that_file_with_reason(
    admin: asyncpg.Connection,  # noqa: F811
    pool: asyncpg.Pool,  # noqa: F811
) -> None:
    await _world(admin, pool)
    plans = {
        r["source_id"]: str(r["id"])
        for r in await admin.fetch("SELECT id, source_id FROM booking.trip_plans WHERE source_id = ANY($1::text[])",
                                   [TOUR, STAFF_TOUR])
    }  # fmt: skip
    rows = _both(_d(9, 1), _d(9, 30), "410")
    clash = await _pending(pool, _d(9, 10), _d(9, 20), _both(_d(9, 10), _d(9, 20), "415"))  # STAFF_TOUR, pending
    async with pool.acquire() as conn, conn.transaction():
        mine = [
            await price_versions.import_draft(conn, _staff(MAKER), plans[key], key, rows, FILE_SHA)
            for key in (TOUR, STAFF_TOUR)
        ]
        other_maker = await price_versions.import_draft(conn, _staff(OTHER_MAKER), plans[TOUR], TOUR, rows, FILE_SHA)
        hand = await price_versions.create_draft(
            conn, _staff(MAKER), STAFF_TOUR, {"copy_from": "none", "travel_from": _d(11, 1), "travel_to": _d(11, 30)}
        )
    tour_draft, staff_draft = (m["version_id"] for m in mine)
    async with pool.acquire() as conn:
        listed = await price_version_batch.import_file_drafts(conn, _staff(MAKER), tour_draft)
        assert sorted(i["id"] for i in listed["items"]) == sorted([tour_draft, staff_draft])
        with pytest.raises(Forbidden) as err:
            await price_version_batch.submit_import_file(conn, _staff(MAKER), other_maker["version_id"], "x")
        assert err.value.code == "not_the_maker"
        with pytest.raises(Conflict) as err:
            await price_version_batch.submit_import_file(conn, _staff(MAKER), hand["id"], "x")
        assert err.value.code == "not_an_import_draft"
        out = await price_version_batch.submit_import_file(conn, _staff(MAKER), tour_draft, "SYNTHETIC autumn rates")
    by_id = {i["id"]: i for i in out["items"]}
    assert out["submitted"] == 1 and by_id[tour_draft]["ok"] is True
    assert (by_id[staff_draft]["code"], by_id[staff_draft]["version_no"]) == ("pending_exists", clash["version_no"])
    reason = await admin.fetchrow(
        "SELECT status, reason FROM booking.price_list_versions WHERE id = $1::uuid", tour_draft
    )
    assert (reason["status"], reason["reason"]) == ("pending", "SYNTHETIC autumn rates")
    for vid in (staff_draft, other_maker["version_id"]):
        assert (await _status(admin, vid))[0] == "draft", vid
