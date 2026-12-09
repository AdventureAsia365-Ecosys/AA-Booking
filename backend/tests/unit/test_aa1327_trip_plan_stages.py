"""AA-1327 — the trip plan list's sell-ready segments: "Ready to make sellable" and "Needs prices" come from the price
workbench's next step (the same classification as Price setup and the Today card); pricing.read only."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.auth.staff import Staff, current_staff, get_pool
from app.catalog import price_workbench as wb
from app.catalog import trip_plans
from app.main import create_app
from app.settings import Settings
from tests.unit.fakes import ScriptedConn

ADMIN = Staff("a-1", None, "Admin", "admin", True, "admin")
CONTENT = Staff("u-9", None, "Writer", "content_creator", True, "content")


def test_every_setup_step_has_one_segment_and_done_or_not_served_none() -> None:
    assert wb.stage_of(wb.MAKE_SELLABLE) == wb.READY_TO_SELL
    for step in (wb.ADD_COMPONENTS, wb.FIX_INACTIVE, wb.LOAD_RATES, wb.APPROVE_FX, wb.APPROVE_RULE, wb.RECOMPUTE):
        assert wb.stage_of(step) == wb.NEEDS_PRICES, step
    assert wb.stage_of(wb.DONE) is None and wb.stage_of(wb.NOT_SERVED) is None
    covered = [s for steps in wb.STAGES.values() for s in steps]
    assert sorted(covered + [wb.DONE, wb.NOT_SERVED]) == sorted(wb.NEXT_STEPS)


@pytest.mark.asyncio
async def test_stage_keys_groups_the_workbench_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [
        {"tour_key": "k-ready", "next_step": wb.MAKE_SELLABLE},
        {"tour_key": "k-rates", "next_step": wb.LOAD_RATES},
        {"tour_key": "k-rule", "next_step": wb.APPROVE_RULE},
        {"tour_key": "k-done", "next_step": wb.DONE},
        {"tour_key": "k-gone", "next_step": wb.NOT_SERVED},
    ]

    async def fake_rows(conn: Any, on: date, *, inclusions: bool = False) -> tuple[list[dict[str, Any]], None]:
        assert inclusions is False  # the cheap read, like the Today card
        return rows, None

    monkeypatch.setattr(wb, "rows", fake_rows)
    assert await wb.stage_keys(ScriptedConn(), date(2026, 12, 9)) == {
        wb.READY_TO_SELL: ["k-ready"],
        wb.NEEDS_PRICES: ["k-rates", "k-rule"],
    }


@pytest.mark.asyncio
async def test_the_list_filters_on_the_segment_keys() -> None:
    conn = ScriptedConn().on("SELECT count(*)", 0).on("ORDER BY", [])
    await trip_plans.list_plans(conn, ADMIN, source_ids=["k-1", "k-2"])
    sql, args = next((s, a) for s, a in conn.calls if s.startswith("SELECT count(*)"))
    assert "t.source_id = ANY($1::text[])" in sql and args == (["k-1", "k-2"],)


class Recorder:
    def __init__(self, result: Any) -> None:
        self.calls: list[dict[str, Any]] = []
        self.result = result

    async def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self.result


def make_client(staff: Staff) -> TestClient:
    app = create_app(Settings(database_url=None, environment="test"))
    app.dependency_overrides[current_staff] = lambda: staff
    app.dependency_overrides[get_pool] = lambda: ScriptedConn()
    return TestClient(app)


def test_routes_segment_and_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    listing = Recorder({"items": [], "total": 0})
    monkeypatch.setattr(trip_plans, "list_plans", listing)
    monkeypatch.setattr(trip_plans, "facets", Recorder({"total": 3, "sellable": 1}))

    async def keys(conn: Any, on: date) -> dict[str, list[str]]:
        return {wb.READY_TO_SELL: ["k-ready"], wb.NEEDS_PRICES: ["k-a", "k-b"]}

    monkeypatch.setattr(wb, "stage_keys", keys)
    admin = make_client(ADMIN)
    assert admin.get("/booking/catalog/trip-plans", params={"stage": "needs_prices"}).status_code == 200
    assert listing.calls[-1]["source_ids"] == ["k-a", "k-b"]
    assert admin.get("/booking/catalog/trip-plans").status_code == 200
    assert listing.calls[-1]["source_ids"] is None
    assert admin.get("/booking/catalog/trip-plans", params={"stage": "sellable"}).status_code == 422
    assert admin.get("/booking/catalog/trip-plans/facets", params={"stages": "true"}).json()["stages"] == {
        wb.READY_TO_SELL: 1,
        wb.NEEDS_PRICES: 2,
    }
    assert "stages" not in admin.get("/booking/catalog/trip-plans/facets").json()

    # A content creator (no pricing.read) gets neither the segment nor its counts.
    content = make_client(CONTENT)
    assert content.get("/booking/catalog/trip-plans", params={"stage": "ready_to_sell"}).status_code == 403
    assert "stages" not in content.get("/booking/catalog/trip-plans/facets", params={"stages": "true"}).json()
