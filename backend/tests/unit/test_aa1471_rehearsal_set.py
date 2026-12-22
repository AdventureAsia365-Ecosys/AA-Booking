"""AA-1471 (root ADR 0006a A10e-13): the pilot rehearsal set's fence, routes and label, without a database. The SQL
runs in ``tests/integration/test_aa1471_rehearsal_set.py``. All names are invented."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app import rehearsal_set, simulated
from app.auth import e2e_staff, e2e_staff_bodies, e2e_staff_pricing, e2e_staff_sql, e2e_staff_tours
from app.errors import Forbidden, Invalid, Unavailable
from tests.staff_tokens import LocalCis
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa911_preview_cap import auth
from tests.unit.test_aa1091_e2e_pricing_pair import CHECKER, MAKER, TOUR, _client, _token

PLAN = "7c1e5a90-2b3d-4f68-8a7c-9d0e1f2a3b4c"
PLAN_2 = "7c1e5a90-2b3d-4f68-8a7c-9d0e1f2a3b4d"
ROOM = "0b9f8e7d-6c5b-4a39-8271-605f4e3d2c1b"
SET_URL = "/booking/rehearsal-set"
PUT_BODY = {"plan_ids": [PLAN], "reason": "The pilot list approved for the rehearsal"}
COMPONENTS_URL = f"/booking/catalog/trip-plans/{TOUR}/components"


@pytest.fixture(autouse=True)
def dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "dev")


# ── the fence ───────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("email", [MAKER, CHECKER])
def test_the_e2e_pricing_pair_never_changes_the_set(email: str) -> None:
    cis, conn = LocalCis(), ScriptedConn()
    with _client(cis, conn) as c:
        r = c.put(SET_URL, json=PUT_BODY, headers=auth(_token(cis, email)))
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_read_only")
    assert conn.calls == []


def test_the_reach_binds_no_argument_and_reads_the_set() -> None:
    reach = e2e_staff_sql.PLAN_REACH_EXPR
    assert "$" not in reach  # callers splice it into statements with their own arguments
    assert "rs.key = 'rehearsal_set'" in reach and e2e_staff_sql.MAKER_LITERAL in reach
    # Another person's price version keeps a tour closed, on the price writes and the tour choices alike.
    assert e2e_staff_sql.literal(e2e_staff_sql.VERSIONS_OK) in reach
    assert e2e_staff_sql.VERSIONS_OK in e2e_staff_tours.TOUR_SYNTHETIC_SQL
    for sql in (e2e_staff.PLAN_SYNTHETIC_SQL, e2e_staff.PLANS_SYNTHETIC_SQL, e2e_staff.VERSION_SYNTHETIC_SQL):
        assert reach in sql
    assert reach not in e2e_staff.VERSION_END_SQL  # ending a version prices nothing
    for route in (e2e_staff.PRICE_VERSION_REJECT[1], e2e_staff.PRICE_VERSION_WITHDRAW[1]):
        assert e2e_staff.SYNTHETIC_SQL[route] == ("version_id", e2e_staff.VERSION_END_SQL)
        assert e2e_staff.SYNTHETIC_SQL_ARGS[route] == (MAKER,)


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        ({"items": []}, True),
        ({"items": [{"day_no": 1, "service_id": ROOM}]}, True),
        ({"items": ["x"]}, False),
        ({"items": None}, False),
        ({"items": [], "note": "x"}, False),
        ([], False),
    ],
)
def test_the_component_body_rule(body: Any, ok: bool) -> None:
    assert e2e_staff_bodies.components_body_ok(body) is ok


@pytest.mark.parametrize(
    ("in_reach", "items_ok", "items", "status"),
    [
        (False, True, [], 403),
        (True, False, [{"day_no": 1, "hotel_room_type_id": ROOM}], 403),
        (True, True, [{"day_no": 1, "hotel_room_type_id": "not-a-uuid"}], 403),
    ],
)
def test_a_component_write_needs_the_plan_and_every_item(
    in_reach: bool, items_ok: bool, items: list[dict[str, Any]], status: int
) -> None:
    cis = LocalCis()
    conn = ScriptedConn().on("AS is_synthetic FROM booking.trip_plans tp", in_reach).on("AS items_synthetic", items_ok)
    with _client(cis, conn) as c:
        r = c.put(COMPONENTS_URL, json={"items": items}, headers=auth(_token(cis, MAKER)))
    assert (r.status_code, r.json()["detail"]) == (status, "e2e_synthetic_only")


@pytest.mark.asyncio
async def test_the_item_check_binds_distinct_ids_and_an_empty_list_asks_nothing() -> None:
    route, params = e2e_staff.PLAN_COMPONENTS[1], {"source_id": TOUR}
    conn = ScriptedConn().on("AS is_synthetic", True).on("AS items_synthetic", True)
    items = [{"day_no": d, "hotel_room_type_id": ROOM} for d in (1, 2)] + [{"day_no": 2, "service_id": PLAN}]
    assert await e2e_staff_pricing.check_record(conn, route, params, {"items": items}) is True
    assert conn.sql("AS items_synthetic") == [([ROOM], [PLAN])]
    assert await e2e_staff_pricing.check_record(conn, route, params, {"items": []}) is True
    assert len(conn.sql("AS items_synthetic")) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [True, False, None, OSError("down")])
async def test_a_workbook_naming_a_real_supplier_code_is_refused(answer: Any) -> None:
    sheets = SimpleNamespace(tours=[{"supplier_code": "SUP-000007"}, {"supplier_code": None}],
                             components=[{"hotel_code": "HTL-000001"}, {"service_code": "SVC-000002"}])  # fmt: skip
    conn = ScriptedConn().on("AS codes_synthetic", answer)
    assert await e2e_staff_pricing.codes_synthetic(conn, sheets) is (answer is True)
    assert conn.sql("AS codes_synthetic") == [(["HTL-000001"], ["SVC-000002"], ["SUP-000007"])]
    none = SimpleNamespace(tours=[{"supplier_code": None}], components=[])
    assert await e2e_staff_pricing.codes_synthetic(ScriptedConn(), none) is True


# ── the set ─────────────────────────────────────────────────────────────────────────────────────


def _row(plan: str, **over: Any) -> dict[str, Any]:
    return {"plan_id": plan, "source_id": TOUR, "sellable": False, "dmc_ok": True, "components_ok": True,
            "packages_ok": True, "versions_ok": True, "simulated": False, **over}  # fmt: skip


def _conn(stored: Any = '{"plan_ids": []}', known: tuple[str, ...] = (PLAN,)) -> ScriptedConn:
    return (
        ScriptedConn()
        .on("SELECT value, updated_at FROM booking.settings", {"value": stored, "updated_at": None})
        .on("SELECT value FROM booking.settings", stored)
        .on("AS packages_ok", lambda ids: [_row(p) for p in known if p in ids])
    )


@pytest.mark.parametrize(
    ("raw", "ids"),
    [
        ('{"plan_ids": ["a", 1]}', ["a"]),
        ({"plan_ids": ["a"]}, ["a"]),
        ({"plan_ids": "a"}, []),
        ("not json", []),
        (None, []),
        ([], []),
    ],
)
def test_anything_but_a_list_of_ids_is_an_empty_set(raw: Any, ids: list[str]) -> None:
    assert rehearsal_set.parse(raw) == ids


async def _write(conn: ScriptedConn, *plans: str) -> dict[str, Any]:
    return await rehearsal_set.write(conn, actor_ref="cog:it", plan_ids=plans, reason="an invented reason")


@pytest.mark.asyncio
async def test_a_write_is_deduplicated_and_audited() -> None:
    conn = _conn()
    await _write(conn, PLAN, PLAN)
    assert conn.sql("UPDATE booking.settings") == [("rehearsal_set", f'{{"plan_ids": ["{PLAN}"]}}')]
    (audited,) = conn.sql("INSERT INTO booking.audit_logs")
    assert "rehearsal_set.updated" in audited and "1 added, 0 removed, 1 in all" in audited


@pytest.mark.asyncio
async def test_an_unknown_plan_over_the_cap_or_outside_dev_changes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    many = [f"7c1e5a90-2b3d-4f68-8a7c-{n:012d}" for n in range(51)]
    for plans, error in (((PLAN, PLAN_2), Invalid), (many, Invalid)):
        conn = _conn()
        with pytest.raises(error):
            await _write(conn, *plans)
        assert conn.sql("UPDATE booking.settings") == []
    monkeypatch.setenv("ENVIRONMENT", "prod")
    conn = _conn()
    with pytest.raises(Forbidden):
        await _write(conn, PLAN)
    assert conn.sql("UPDATE booking.settings") == []
    await _write(conn)  # emptying it works everywhere
    assert len(conn.sql("UPDATE booking.settings")) == 1


@pytest.mark.asyncio
async def test_without_the_row_the_set_is_empty_and_a_write_is_unavailable() -> None:
    assert (await rehearsal_set.details(ScriptedConn()))["configured"] is False
    with pytest.raises(Unavailable):
        await _write(ScriptedConn(), PLAN)


@pytest.mark.asyncio
async def test_the_view_says_what_blocks_a_plan() -> None:
    conn = _conn(f'{{"plan_ids": ["{PLAN}"]}}').on(
        "AS packages_ok", [_row(PLAN, dmc_ok=False, versions_ok=False, simulated=True)]
    )
    (item,) = (await rehearsal_set.details(conn))["items"]
    assert (
        item["blocked_by"] == ["real_operating_dmc", "real_price_version"]
        and item["simulated_label"] == simulated.LABEL
    )


# ── the label ───────────────────────────────────────────────────────────────────────────────────


def test_the_label_text_is_the_agreed_one() -> None:
    assert simulated.LABEL == "simulated - rehearsal"
    assert f"THEN '{simulated.LABEL}' END AS simulated_label" in simulated.VERSION_LABEL_SQL


@pytest.mark.asyncio
async def test_labels_ask_once_and_nothing_for_no_tour() -> None:
    conn = ScriptedConn().on("tp.source_id = ANY", [{"plan_id": PLAN, "source_id": TOUR}])
    rows: list[dict[str, Any]] = [{"key": TOUR}, {"key": "other"}, {"key": TOUR}]
    await simulated.label_tours(conn, rows, lambda r: r["key"])
    assert [r["simulated_label"] for r in rows] == [simulated.LABEL, None, simulated.LABEL]
    assert len(conn.calls) == 1
    assert await simulated.plan_labels(ScriptedConn(), []) == {}


@pytest.mark.asyncio
async def test_a_row_that_names_its_price_version_is_labelled_by_it() -> None:
    conn = ScriptedConn().on("tp.source_id = ANY", [{"plan_id": PLAN, "source_id": TOUR}])
    conn.on("v.id = ANY", lambda ids: [{"id": i} for i in ids if i == PLAN])
    rows: list[dict[str, Any]] = [{"price_version_id": v} for v in (PLAN, PLAN_2, None)]
    await simulated.label_tours(conn, rows, lambda _: TOUR)
    assert [r["simulated_label"] for r in rows] == [simulated.LABEL, None, simulated.LABEL]
    assert await simulated.item_labels(ScriptedConn(), [], []) == {}
