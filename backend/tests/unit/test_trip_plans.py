"""AA-679 trip plans: the Python branches around the catalog SQL (the SQL itself runs in
tests/integration/test_aa679_trip_plans_api.py against Postgres) and the HTTP wiring of /booking/catalog."""

from __future__ import annotations

from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.auth.staff import Staff, current_staff, get_pool
from app.catalog import trip_plans
from app.errors import Conflict, Invalid, NotFound, Unavailable
from app.main import create_app
from app.settings import Settings
from app.trip_cases import versions
from tests.unit.fakes import ScriptedConn

ADMIN = Staff("a-1", None, "Admin", "admin", True, "admin")
SALES = Staff("u-1", None, "Sales One", "sales", True, "reviewer")
CONTRACTING = Staff("u-5", None, "Contracts", "contracting", True, "reviewer")
CONTENT = Staff("u-9", None, "Writer", "content_creator", True, "content")
SOURCE_ID = "aa679000-0000-4000-8000-00000000000a"


def tour_row(**over: Any) -> dict[str, Any]:
    row = {
        "source_system": "cis",
        "source_id": SOURCE_ID,
        "tour_id": "t-1",
        "sku": "BT-7D",
        "title": "Bhutan Dragon Trails",
        "country": "Bhutan",
        "duration_days": 3,
        "highlights": '["Tiger Nest"]',
        "plan_id": "p-1",
        "sellable": True,
        "trip_style": "Private",
        "default_channel": "b2c_tailor_made",
        "price_hint_amount": "2450.00",
        "price_hint_currency": "USD",
        "price_hint_basis": "per_person",
        "commercial_notes": "net",
        "supplier_id": None,
        "cover_photo_path": None,
        "created_by": "u-5",
        "created_by_name": "Contracts",
        "updated_by": None,
        "updated_by_name": None,
        "commercial_created_at": None,
        "commercial_updated_at": None,
    }
    row.update(over)
    return row


# ── Service ──────────────────────────────────────────────────────────────────


def test_items_from_days_orders_titles_and_skips_bad_days() -> None:
    days = [
        {"day_number": 2, "title": "  "},
        {"day_number": 1, "title": "Arrive"},
        {"day_number": 0, "title": "Pre-day"},
        {"day_number": 400, "title": "Out of range"},
    ]
    items = trip_plans.items_from_days(days, tour_row())
    assert [(i.title, i.day_from, i.day_to, i.source_tour_id) for i in items] == [
        ("Arrive", 1, 1, SOURCE_ID),
        ("Day 2", 2, 2, SOURCE_ID),
    ]


@pytest.mark.parametrize(("duration", "day_to"), [(None, 1), (0, 1), (12, 12), (999, 366)])
def test_items_without_days_cover_the_duration(duration: int | None, day_to: int) -> None:
    items = trip_plans.items_from_days([], tour_row(duration_days=duration, title=None))
    assert [(i.title, i.day_from, i.day_to) for i in items] == [(SOURCE_ID, 1, day_to)]


def test_shape_hides_pricing_from_staff_without_pricing_read() -> None:
    sales = trip_plans._shape(tour_row(), SALES)
    assert sales["price_hint"] == {"amount": "2450.00", "currency": "USD", "basis": "per_person"}
    assert sales["has_commercial_row"] is True and sales["default_channel"] == "b2c_tailor_made"
    content = trip_plans._shape(tour_row(), CONTENT)
    assert content["price_hint"] is None and content["default_channel"] is None and content["sellable"] is True
    untouched = trip_plans._shape(tour_row(plan_id=None, price_hint_amount=None), SALES)
    assert untouched["has_commercial_row"] is False and untouched["price_hint"] is None


def test_plan_writers_can_read_pricing() -> None:
    # PUT …/commercial replaces every field. A writer without pricing.read would get price_hint / default_channel /
    # commercial_notes as null and wipe them on the next save, so every trip_plan.write role must hold pricing.read.
    from app.auth.staff import PERMISSIONS

    assert PERMISSIONS["trip_plan.write"] <= PERMISSIONS["pricing.read"]


@pytest.mark.parametrize(
    ("created", "new", "changed", "summary"),
    [
        (True, {"sellable": True}, ["sellable", "trip_style"], "Marked sellable"),
        (True, {"sellable": False}, ["sellable"], "Commercial details saved (not for sale)"),
        (False, {"sellable": False}, ["sellable"], "Marked not for sale"),
        (False, {"sellable": True}, ["sellable", "trip_style"], "Marked sellable; updated trip_style"),
        (False, {"sellable": True}, ["commercial_notes"], "Updated commercial_notes"),
    ],
)
def test_summary(created: bool, new: dict[str, Any], changed: list[str], summary: str) -> None:
    assert trip_plans._summary(created, new, changed) == summary


def first_photo() -> dict[str, Any]:
    urls = {f"cover_url_{size}": f"https://photos.example/first-{size}" for size in ("large", "medium", "small")}
    return {"key": "t-1", "path": "/p/first", **urls}


DESTINATIONS = "FROM catalog.v_tour_place_name"
FIRST_PHOTO = "FROM catalog.v_tour_photo"
FROM_PRICES = "AS u(plan_id)"


def list_conn(rows: list[dict[str, Any]], total: int = 1, **extras: Any) -> ScriptedConn:
    """A list read: the count, the page query (``ORDER BY``) and its three extras (default: nothing found)."""
    return (
        ScriptedConn()
        .on("ORDER BY", rows)
        .on("SELECT count(*)", total)
        .on(DESTINATIONS, extras.get("destinations", []))
        .on(FIRST_PHOTO, extras.get("photos", []))
        .on(FROM_PRICES, extras.get("prices", []))
    )


@pytest.mark.asyncio
async def test_list_builds_filters_and_rejects_unknown_sort() -> None:
    conn = list_conn([tour_row()])
    out = await trip_plans.list_plans(
        conn, CONTENT, q=" 50% ", country=" Bhutan ", sellable=True, trip_style="Private", sort="-updated_at", limit=500
    )
    assert out["total"] == 1 and out["limit"] == trip_plans.MAX_PAGE and out["items"][0]["price_hint"] is None
    flat, args = next((f, a) for f, a in conn.calls if "ORDER BY" in f)
    assert "t.updated_at DESC" in flat and "t.source_id = $1" in flat and "t.title ILIKE $2" in flat
    assert args[:5] == ("50%", "%50\\%%", "Bhutan", True, "Private")
    with pytest.raises(Invalid):
        await trip_plans.list_plans(ScriptedConn(), SALES, sort="price")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        asyncpg.UndefinedTableError("x"),
        asyncpg.InsufficientPrivilegeError("x"),
        asyncpg.InvalidSchemaNameError("x"),
        asyncpg.QueryCanceledError("x"),  # server statement_timeout
        TimeoutError(),  # the pool's client-side command_timeout
    ],
)
async def test_catalog_errors_are_unavailable(error: Exception) -> None:
    conn = ScriptedConn().on("catalog.v_tour", error)
    with pytest.raises(Unavailable):
        await trip_plans.facets(conn)


@pytest.mark.asyncio
async def test_facets_totals() -> None:
    conn = (
        ScriptedConn()
        .on(
            "GROUP BY t.country",
            [
                {"country": "Bhutan", "tours": 2, "sellable": 1},
                {"country": "Laos", "tours": 1, "sellable": 0},
                {"country": None, "tours": 2, "sellable": 1},  # counted in the KPIs, not a country option
            ],
        )
        .on("DISTINCT p.trip_style", [{"trip_style": "Private"}])
        .on("FROM booking.trip_plans p WHERE p.source_system = 'cis' AND NOT EXISTS", 2)
    )
    assert await trip_plans.facets(conn) == {
        "total": 5,
        "sellable": 2,
        "orphaned": 2,
        "countries": [{"country": "Bhutan", "tours": 2, "sellable": 1}, {"country": "Laos", "tours": 1, "sellable": 0}],
        "trip_styles": ["Private"],
    }
    grouped = next(flat for flat, _ in conn.calls if "GROUP BY t.country" in flat)
    assert "IS NOT NULL" not in grouped  # the NULL-country group is fetched, then left out of the options only


@pytest.mark.asyncio
async def test_get_plan_missing_tour_is_404() -> None:
    with pytest.raises(NotFound):
        await trip_plans.get_plan(ScriptedConn(), SALES, SOURCE_ID)


def plan_conn(tour: dict[str, Any] | None = None, stored: dict[str, Any] | None = None) -> ScriptedConn:
    return (
        ScriptedConn()
        .on("FROM catalog.v_tour t LEFT JOIN", tour or tour_row())
        .on("FROM catalog.v_tour_day", [{"day_number": 1, "title": "Arrive", "body": "", "places": None}])
        .on("FROM catalog.v_tour_photo", [])
        .on("FROM booking.trip_cases", 0)
        .on("FROM booking.trip_plans WHERE", stored)
        .on("INSERT INTO booking.trip_plans", {"id": "p-1", "inserted": stored is None})
    )


STORED = {
    "id": "p-1",
    "sellable": True,
    "trip_style": "Private",
    "default_channel": "b2c_tailor_made",
    "price_hint_amount": "2450.00",
    "price_hint_currency": "USD",
    "price_hint_basis": "per_person",
    "commercial_notes": "net",
    "supplier_id": None,
}
BODY = {
    "sellable": True,
    "trip_style": " Private ",
    "default_channel": "b2c_tailor_made",
    "price_hint": {"amount": "2450.0", "currency": "USD", "basis": "per_person"},
    "commercial_notes": "net",
}


@pytest.mark.asyncio
async def test_save_commercial_without_changes_writes_nothing() -> None:
    conn = plan_conn(stored=STORED)
    out = await trip_plans.save_commercial(conn, CONTRACTING, SOURCE_ID, BODY)
    assert out["changed"] == [] and conn.sql("INSERT INTO booking.trip_plans") == []
    assert conn.sql("INSERT INTO booking.audit_logs") == []
    assert out["days"][0]["places"] == [] and out["highlights"] == ["Tiger Nest"]


@pytest.mark.asyncio
async def test_save_commercial_update_audits_the_changed_fields() -> None:
    conn = plan_conn(stored=STORED)
    out = await trip_plans.save_commercial(conn, CONTRACTING, SOURCE_ID, {**BODY, "commercial_notes": None})
    assert out["changed"] == ["commercial_notes"]
    (audit_args,) = conn.sql("INSERT INTO booking.audit_logs")
    assert (
        audit_args[3] == "trip_plan.updated"
        and audit_args[8] == "BT-7D"
        and audit_args[9] == "Updated commercial_notes"
    )


@pytest.mark.asyncio
async def test_save_commercial_keeps_the_supplier_when_left_out() -> None:
    """AA-996: BODY has no supplier_id (the sellable toggle, an older UI): the stored supplier stays."""
    conn = plan_conn(stored={**STORED, "supplier_id": "00000000-0000-4000-8000-0000000000aa"})
    out = await trip_plans.save_commercial(conn, CONTRACTING, SOURCE_ID, BODY)
    assert out["changed"] == [] and conn.sql("INSERT INTO booking.trip_plans") == []


@pytest.mark.asyncio
async def test_save_commercial_checks_a_new_supplier() -> None:
    new = "00000000-0000-4000-8000-0000000000bb"
    inactive = plan_conn(stored=STORED).on("FROM booking.suppliers", "inactive")
    with pytest.raises(Invalid) as err:
        await trip_plans.save_commercial(inactive, CONTRACTING, SOURCE_ID, {**BODY, "supplier_id": new})
    assert err.value.code == "supplier_inactive"
    missing = plan_conn(stored=STORED).on("FROM booking.suppliers", None)
    with pytest.raises(Invalid) as err:
        await trip_plans.save_commercial(missing, CONTRACTING, SOURCE_ID, {**BODY, "supplier_id": new})
    assert err.value.code == "supplier_not_found"
    active = plan_conn(stored=STORED).on("FROM booking.suppliers", "active")
    out = await trip_plans.save_commercial(active, CONTRACTING, SOURCE_ID, {**BODY, "supplier_id": new})
    assert out["changed"] == ["supplier_id"]
    (insert,) = active.sql("INSERT INTO booking.trip_plans")
    assert insert[9] == new  # $10 = supplier_id


def test_shape_hides_the_supplier_and_from_price_without_pricing_read() -> None:
    row = tour_row(
        supplier_id="s-1", supplier_code="SUP-000001", supplier_name="Red River", supplier_status="active",
        from_amount="1450.00", from_currency="USD", from_season="Low",
    )  # fmt: skip
    sales = trip_plans._shape(dict(row), SALES)
    assert sales["supplier"] == {"id": "s-1", "code": "SUP-000001", "company_name": "Red River", "status": "active"}
    assert sales["from_price"] == {"amount": "1450.00", "currency": "USD", "basis": "per_person", "season": "Low"}
    assert "supplier_code" not in sales and "from_amount" not in sales
    content = trip_plans._shape(dict(row), CONTENT)
    assert content["supplier"] is None and content["supplier_id"] is None and content["from_price"] is None


def test_list_item_falls_back_to_the_first_photo_and_caps_destinations() -> None:
    extras = {
        "destinations": {"t-1": [f"P{i}" for i in range(12)]},
        "cover_photo": {"t-1": first_photo()},
        "from_price": {"p-1": {"key": "p-1", "amount": "1450.00", "currency": "USD", "season": None}},
    }
    item = trip_plans._list_item(tour_row(), SALES, extras)
    assert item["cover_url_small"] == "https://photos.example/first-small"  # the URLs of the photo the path names
    assert item["cover_photo_path"] == "/p/first" and item["destinations"] == [f"P{i}" for i in range(8)]
    assert item["from_price"] == {"amount": "1450.00", "currency": "USD", "basis": "per_person", "season": None}
    assert "first_photo_path" not in item and "from_amount" not in item
    own = {f"cover_url_{size}": f"https://photos.example/own-{size}" for size in ("large", "medium", "small")}
    kept = trip_plans._list_item(tour_row(cover_photo_path="/p/cover", **own), SALES, extras)
    assert kept["cover_photo_path"] == "/p/cover" and own.items() <= kept.items()
    bare = trip_plans._list_item(tour_row(), SALES, {"destinations": {}, "cover_photo": {}, "from_price": {}})
    assert bare["destinations"] == [] and bare["cover_photo_path"] is None and bare["from_price"] is None
    unread = trip_plans._list_item(tour_row(), SALES, {"destinations": {"t-1": None}, "cover_photo": {}})
    assert unread["destinations"] is None  # its chunk could not be read (AA-996 S255)


def test_list_item_without_an_extra_leaves_its_field_null() -> None:
    item = trip_plans._list_item(
        tour_row(cover_photo_path="/p/cover"), SALES, {"destinations": None, "cover_photo": None, "from_price": None}
    )
    assert item["destinations"] is None and item["from_price"] is None and item["cover_photo_path"] == "/p/cover"


@pytest.mark.asyncio
async def test_list_reads_the_extras_by_tour_id_once_per_page_not_per_row() -> None:
    # AA-996 hotfix: a source_id filter on catalog.v_tour_day is not pushed into the live view (every itinerary is
    # parsed on each read, ~1.5 s), so 25 per-row reads ran past the 5 s pool timeout -> 503 catalog_unavailable.
    rows = [tour_row(), tour_row(source_id="s-2", tour_id="t-2", plan_id=None, cover_photo_path="/p/own")]
    conn = list_conn(
        rows,
        total=2,
        destinations=[{"key": "t-1", "places": ["Paro", "Thimphu"]}],
        photos=[first_photo()],
        prices=[{"key": "p-1", "amount": "1450.00", "currency": "USD", "season": "Low"}],
    )
    out = await trip_plans.list_plans(conn, SALES)
    first, second = out["items"]
    assert first["destinations"] == ["Paro", "Thimphu"] and first["cover_photo_path"] == "/p/first"
    assert first["from_price"]["amount"] == "1450.00" and second["destinations"] == []
    assert second["cover_photo_path"] == "/p/own" and second["from_price"] is None and out["degraded"] == []
    page = next(f for f, _ in conn.calls if "ORDER BY" in f and "LIMIT" in f)
    assert "v_tour_day" not in page and "v_tour_photo" not in page and "LATERAL" not in page
    assert not any("v_tour_day" in f for f, _ in conn.calls)
    assert (
        conn.sql(DESTINATIONS) == [(["t-1", "t-2"],)] and "p.tour_id = ANY($1::uuid[])" in trip_plans.DESTINATIONS_SQL
    )
    assert conn.sql(FIRST_PHOTO) == [(["t-1"],)] and "ph.tour_id = ANY($1::uuid[])" in trip_plans.FIRST_PHOTO_SQL
    assert conn.sql(FROM_PRICES) == [(["p-1"],)]
    timeouts = conn.sql("SET LOCAL statement_timeout = ")
    assert len(timeouts) == 3  # each extra runs under its own short server-side budget


@pytest.mark.asyncio
async def test_list_skips_the_from_price_read_without_pricing_read() -> None:
    conn = list_conn([tour_row()])
    out = await trip_plans.list_plans(conn, CONTENT)
    assert conn.sql(FROM_PRICES) == [] and out["items"][0]["from_price"] is None and out["degraded"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        asyncpg.QueryCanceledError("canceling statement due to statement timeout"),
        TimeoutError(),
        asyncpg.InsufficientPrivilegeError("permission denied for view v_tour_place_name"),
        asyncpg.UndefinedTableError('relation "catalog.v_tour_place_name" does not exist'),
        asyncpg.UndefinedColumnError("column p.place_name does not exist"),
    ],
)
async def test_an_unreadable_extra_drops_only_that_field(error: Exception, caplog: pytest.LogCaptureFixture) -> None:
    conn = list_conn([tour_row()], destinations=error, prices=[{"key": "p-1", "amount": "9.00", "currency": "USD",
                                                                 "season": None}])  # fmt: skip
    with caplog.at_level("WARNING", logger="app.catalog.trip_plans"):
        out = await trip_plans.list_plans(conn, SALES)
    (item,) = out["items"]
    assert (
        item["destinations"] is None and item["from_price"]["amount"] == "9.00" and out["degraded"] == ["destinations"]
    )
    (line,) = [r.getMessage() for r in caplog.records if "trip_plan_list_extra_unavailable" in r.getMessage()]
    assert "extra=destinations" in line and f"error={type(error).__name__}" in line
    assert f"sqlstate={getattr(error, 'sqlstate', None) or '-'}" in line


@pytest.mark.asyncio
async def test_catalog_unavailable_is_logged_with_its_sqlstate(caplog: pytest.LogCaptureFixture) -> None:
    conn = ScriptedConn().on("SELECT count(*)", asyncpg.InsufficientPrivilegeError("permission denied for view v_tour"))
    with caplog.at_level("WARNING", logger="app.catalog.trip_plans"), pytest.raises(Unavailable):
        await trip_plans.list_plans(conn, SALES)
    (line,) = [r.getMessage() for r in caplog.records if r.getMessage().startswith("catalog_unavailable")]
    assert "error=InsufficientPrivilegeError sqlstate=42501 message=permission denied for view v_tour" in line


@pytest.mark.asyncio
async def test_detail_days_are_read_by_tour_id() -> None:
    conn = plan_conn()
    await trip_plans.get_plan(conn, SALES, SOURCE_ID)
    assert conn.sql("FROM catalog.v_tour_day") == [("t-1",)]
    assert "WHERE tour_id = $1::uuid" in next(f for f, _ in conn.calls if "FROM catalog.v_tour_day" in f)


@pytest.mark.asyncio
async def test_list_default_sort_is_sellable_first() -> None:
    conn = list_conn([], total=0)
    await trip_plans.list_plans(conn, SALES)
    flat, _ = next((f, a) for f, a in conn.calls if "ORDER BY" in f)
    assert "coalesce(p.sellable, false) DESC, t.title ASC" in flat
    conn = list_conn([], total=0)
    await trip_plans.list_plans(conn, SALES, sort="-sellable")
    flat, _ = next((f, a) for f, a in conn.calls if "ORDER BY" in f)
    assert "coalesce(p.sellable, false) ASC, t.title ASC" in flat


@pytest.mark.asyncio
async def test_save_commercial_check_violation_is_422() -> None:
    conn = plan_conn().on("INSERT INTO booking.trip_plans", asyncpg.CheckViolationError("trip_plans_price_hint_chk"))
    with pytest.raises(Invalid):
        await trip_plans.save_commercial(conn, CONTRACTING, SOURCE_ID, {"sellable": False, "trip_style": "Private"})


@pytest.mark.asyncio
async def test_sellable_needs_an_approved_price() -> None:
    """AA-1158 Q9: false -> true needs a matrix row still valid (computed, or from a published price version)."""
    unpriced = {**STORED, "sellable": False}
    with pytest.raises(Conflict) as err:
        await trip_plans.save_commercial(plan_conn(stored=unpriced), CONTRACTING, SOURCE_ID, {"sellable": True})
    assert err.value.code == "no_approved_price"
    with pytest.raises(Conflict):  # a plan with no row yet has no price either
        await trip_plans.save_commercial(plan_conn(), CONTRACTING, SOURCE_ID, {"sellable": True})
    priced = plan_conn(stored=unpriced).on("SELECT DISTINCT r.trip_plan_id", [{"plan_id": "p-1"}])
    out = await trip_plans.save_commercial(priced, CONTRACTING, SOURCE_ID, {"sellable": True})
    assert "sellable" in out["changed"]
    # Already sellable: an edit of another field never asks again.
    kept = plan_conn(stored=STORED)
    await trip_plans.save_commercial(kept, CONTRACTING, SOURCE_ID, {"sellable": True, "commercial_notes": "x"})
    assert kept.sql("SELECT DISTINCT r.trip_plan_id") == []


@pytest.mark.asyncio
async def test_use_for_trip_case_needs_a_sellable_plan() -> None:
    with pytest.raises(Conflict):
        await trip_plans.use_for_trip_case(plan_conn(tour_row(sellable=False)), SALES, SOURCE_ID, {})


@pytest.mark.asyncio
async def test_use_for_trip_case_adds_a_version(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, Any] = {}

    async def create_version(conn: Any, staff: Staff, ref: str, notes: Any, *, seed: versions.Seed) -> dict[str, Any]:
        calls.setdefault("versions", []).append((ref, notes, seed))
        return {"version_number": 1}

    async def get_case(conn: Any, ref: str) -> dict[str, Any]:
        return {"id": ref}

    monkeypatch.setattr(trip_plans.trip_cases, "get_case", get_case)
    monkeypatch.setattr(trip_plans.versions, "create_version", create_version)
    out = await trip_plans.use_for_trip_case(
        plan_conn(tour_row(country=None, sku=None)), SALES, SOURCE_ID, {"trip_case": "TC-000001", "notes": "opt 2"}
    )
    assert out == {"mode": "new_version", "trip_case": {"id": "TC-000001"}, "version": {"version_number": 1}}
    ref, notes, seed = calls["versions"][0]
    assert (ref, notes) == ("TC-000001", "opt 2") and seed.label == "Bhutan Dragon Trails"
    assert seed.channel == "b2c_tailor_made" and [i.title for i in seed.items] == ["Arrive"]
    # AA-1046: a new staff-made case from a plan was a B2C case; the service no longer creates one
    assert not hasattr(trip_plans.trip_cases, "create_case")


# ── Routes ───────────────────────────────────────────────────────────────────


class Recorder:
    def __init__(self, result: Any) -> None:
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self.result = result

    async def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((args[1:], kwargs))
        return self.result


def make_client(staff: Staff, **settings: Any) -> TestClient:
    app = create_app(Settings(database_url=None, environment="test", **settings))
    app.dependency_overrides[current_staff] = lambda: staff
    app.dependency_overrides[get_pool] = lambda: ScriptedConn()
    return TestClient(app)


def test_routes_map_arguments_and_permissions(monkeypatch: pytest.MonkeyPatch) -> None:
    listing = Recorder({"items": [], "total": 0})
    monkeypatch.setattr(trip_plans, "list_plans", listing)
    monkeypatch.setattr(trip_plans, "facets", Recorder({"total": 0}))
    monkeypatch.setattr(trip_plans, "get_plan", Recorder({"source_id": SOURCE_ID}))
    save = Recorder({"changed": ["sellable"]})
    monkeypatch.setattr(trip_plans, "save_commercial", save)
    use = Recorder({"mode": "new_case"})
    monkeypatch.setattr(trip_plans, "use_for_trip_case", use)

    content = make_client(CONTENT)
    r = content.get("/booking/catalog/trip-plans", params={"q": "bt", "sellable": "false", "limit": 50, "offset": 50})
    assert r.status_code == 200
    assert listing.calls[0][1] == {
        "q": "bt",
        "country": None,
        "sellable": False,
        "trip_style": None,
        "sort": None,
        "limit": 50,
        "offset": 50,
        "source_ids": None,
    }
    assert content.get("/booking/catalog/trip-plans", params={"limit": 101}).status_code == 422
    assert content.get("/booking/catalog/trip-plans/facets").status_code == 200
    assert content.get(f"/booking/catalog/trip-plans/{SOURCE_ID.upper()}").json() == {"source_id": SOURCE_ID}
    assert content.get("/booking/catalog/trip-plans/BT-7D").status_code == 422

    body = {"sellable": True, "price_hint": {"amount": "10", "currency": "USD"}}
    url = f"/booking/catalog/trip-plans/{SOURCE_ID}/commercial"
    assert make_client(SALES).put(url, json=body).status_code == 403
    assert content.put(url, json=body).status_code == 403
    assert make_client(CONTRACTING).put(url, json=body).status_code == 200
    data = save.calls[0][0][2]
    assert data["price_hint"]["basis"] == "per_person" and data["trip_style"] is None
    bad_hint = {"sellable": True, "price_hint": {"amount": "0", "currency": "USD"}}
    assert make_client(ADMIN).put(url, json=bad_hint).status_code == 422
    assert make_client(ADMIN).put(url, json={"trip_style": "x"}).status_code == 422  # sellable is required

    use_url = f"/booking/catalog/trip-plans/{SOURCE_ID}/trip-cases"
    # AA-1046: a new case here was a traveller customer (B2C) case: 410 b2b_only before the service is called.
    assert make_client(SALES).post(use_url, json={}).status_code == 410
    assert use.calls == []
    assert make_client(SALES).post(use_url, json={"trip_case": "TC-000001", "notes": "opt 2"}).status_code == 201
    assert use.calls[0][0][2] == {"trip_case": "TC-000001", "notes": "opt 2"}
    assert make_client(CONTRACTING).post(use_url, json={"trip_case": "TC-000001"}).status_code == 403
    for invalid in ({"customer_id": "55555555-5555-4555-8555-555555555555"}, {"trip_case": ""}):
        assert make_client(SALES).post(use_url, json=invalid).status_code == 422


def test_use_needs_version_write(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(trip_plans_permissions(), "version.write", frozenset({"admin"}))
    r = make_client(SALES).post(f"/booking/catalog/trip-plans/{SOURCE_ID}/trip-cases", json={"trip_case": "TC-000001"})
    assert r.status_code == 403


def trip_plans_permissions() -> dict[str, frozenset[str]]:
    from app.auth import staff

    return staff.PERMISSIONS
