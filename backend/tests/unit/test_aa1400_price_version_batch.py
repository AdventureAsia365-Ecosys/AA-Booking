"""AA-1400: approve clean price versions from one review sheet (``app.catalog.price_version_batch``).

1. :func:`reasons` (pure): a version with changed / unchanged rows priced from a net above the floor is clean; a
   first price, a highlighted change (frozen, or above today's lower threshold), a row below the floor (frozen, or under
   today's floor), a floor that cannot be checked, removed dates, a passed travel window, the caller's own version, a
   provisional price and a missing or migrated diff are not.
2. The HTTP layer: the sheet is registered before the version id route, the batch body is validated (422), both need
   ``price_version.approve`` (403 before the service) and the import-file routes ``price_version.write``.
3. :func:`approve_batch` (service, the approve stubbed): one batch id and size, one result per item, a service error
   or a database error becomes that item's result and the loop goes on; strict maker-checker and the re-check are
   passed to the approve.

The SQL and the real approve run on PostgreSQL in tests/integration/test_aa1400_price_version_batch.py. Names and
amounts are invented."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.auth.staff import Staff, current_staff, get_pool
from app.catalog import price_version_batch as batch
from app.catalog import price_versions
from app.errors import Conflict, Forbidden, Invalid
from app.main import create_app
from app.settings import Settings
from tests.unit.fakes import ScriptedConn

TODAY = date(2031, 3, 10)
ME, MAKER = "checker-1400", "maker-1400"
RULES = batch.Rules(Decimal("10"), {"b2b": Decimal("0.10"), "b2c_tailor_made": Decimal("0.12")}, TODAY, ME)
CHECKER = Staff(ME, None, "Invented Checker", "admin", True, None)
CONTRACTING = Staff("contracting-1400", None, "Invented Buyer", "contracting", True, None)
SALES = Staff("sales-1400", None, "Invented Seller", "sales", True, None)
VID = "aa140000-0000-4000-8000-0000000000a1"
VID_2 = "aa140000-0000-4000-8000-0000000000a2"
SHA = "cd" * 32
PV = "/booking/catalog/price-versions"


def _version(**over: Any) -> dict[str, Any]:
    out = {"status": "pending", "created_by": MAKER, "source": "import", "travel_to": date(2031, 11, 1)}
    out.update(over)
    return out


def _row(position: int = 1, **over: Any) -> dict[str, Any]:
    out = {"position": position, "channel": "b2b", "kind": "changed", "change_pct": "4.0", "highlight": False}
    out["below_floor"] = False
    out.update(over)
    return out


def _diff(*rows: dict[str, Any], **over: Any) -> dict[str, Any]:
    summary = {"added": 0, "changed": len(rows), "unchanged": 0, "removed": 0, "up": 0, "down": 0, "highlighted": 0}
    out: dict[str, Any] = {"rows": list(rows) or [_row()], "removed": [], "summary": summary, "highlight_pct": "10"}
    out.update(over)
    return out


MARGINS = {1: Decimal("0.18"), 2: Decimal("0.20")}


def test_clean_changed_and_unchanged_rows_are_eligible() -> None:
    diff = _diff(_row(1), _row(2, kind="unchanged", change_pct="0.0", channel="b2c_tailor_made"))
    assert batch.reasons(_version(), diff, MARGINS, RULES) == []


def test_added_row_is_first_price() -> None:
    diff = _diff(_row(1, kind="added", change_pct=None))
    assert batch.reasons(_version(), diff, MARGINS, RULES) == ["first_price"]


@pytest.mark.parametrize(
    ("row", "summary_highlighted"),
    [(_row(highlight=True), 1), (_row(change_pct="-12.5"), 0), (_row(change_pct="10.1"), 0)],
)
def test_highlighted_by_frozen_summary_or_lower_current_threshold(
    row: dict[str, Any], summary_highlighted: int
) -> None:  # noqa: E501
    diff = _diff(row)
    diff["summary"]["highlighted"] = summary_highlighted
    assert batch.reasons(_version(), diff, MARGINS, RULES) == ["highlighted"]
    assert batch.reasons(_version(), _diff(_row(change_pct="10.0")), MARGINS, RULES) == []  # at the threshold: clean


def test_below_floor_row_excluded() -> None:
    assert batch.reasons(_version(), _diff(_row(below_floor=True)), MARGINS, RULES) == ["below_floor"]
    # Frozen above the floor, under today's floor (stricter): excluded too.
    assert batch.reasons(_version(), _diff(_row()), {1: Decimal("0.09")}, RULES) == ["below_floor"]


def test_b2b_component_margin_null_is_floor_unknown() -> None:
    diff = _diff(_row(component_margin=None, component_reason="no rate"), component_basis=True)
    assert batch.reasons(_version(), diff, MARGINS, RULES) == ["floor_unknown"]
    ok = _diff(_row(component_margin="0.21"), component_basis=True)
    assert batch.reasons(_version(), ok, {1: None}, RULES) == []  # the component margin is the check, not the net
    low = _diff(_row(component_margin="0.05"), component_basis=True)
    assert batch.reasons(_version(), low, MARGINS, RULES) == ["below_floor"]


def test_row_without_net_and_no_components_is_floor_unknown() -> None:
    assert batch.reasons(_version(), _diff(_row()), {1: None}, RULES) == ["floor_unknown"]
    assert batch.reasons(_version(), _diff(_row()), {}, RULES) == ["floor_unknown"]


def test_channel_without_floor_rule_is_floor_unknown() -> None:
    diff = _diff(_row(channel="fixed_departure"))
    assert batch.reasons(_version(), diff, MARGINS, RULES) == ["floor_unknown"]


def test_removed_rows_excluded() -> None:
    diff = _diff(_row())
    diff["summary"]["removed"] = 1
    assert batch.reasons(_version(), diff, MARGINS, RULES) == ["rows_removed"]
    assert batch.reasons(_version(), _diff(_row(), removed=[{"channel": "b2b"}]), MARGINS, RULES) == ["rows_removed"]


def test_window_passed_excluded_and_last_day_today_allowed() -> None:
    # travel_to is stored half-open: the last inclusive day is travel_to - 1.
    assert batch.reasons(_version(travel_to=TODAY), _diff(), MARGINS, RULES) == ["window_passed"]
    assert batch.reasons(_version(travel_to=date(2031, 3, 11)), _diff(), MARGINS, RULES) == []


def test_own_version_excluded() -> None:
    assert batch.reasons(_version(created_by=ME), _diff(), MARGINS, RULES) == ["own_version"]


def test_provisional_and_migrated_diff_excluded() -> None:
    assert batch.reasons(_version(source="provisional"), _diff(), MARGINS, RULES) == ["provisional"]
    for diff in (None, {"rows": [], "migrated": True}, {"rows": []}, "not a diff"):
        assert batch.reasons(_version(), diff, MARGINS, RULES) == ["no_diff"]


def test_every_reason_is_listed_in_order() -> None:
    found = batch.reasons(
        _version(status="published", created_by=ME, source="provisional", travel_to=TODAY),
        _diff(_row(kind="added", change_pct=None), removed=[{}]),
        {},
        RULES,
    )
    assert found == [r for r in batch.REASONS if r not in ("no_diff", "highlighted", "below_floor")]


def test_summary_of_a_diff() -> None:
    diff = _diff(_row(1, change_pct="-3.5"), _row(2, change_pct="6.0"), _row(3, change_pct=None, kind="unchanged"))
    out = batch.summarize(diff)
    assert (out["rows"], out["min_change_pct"], out["max_change_pct"], out["below_floor"]) == (3, "-3.5", "6.0", False)
    assert batch.summarize({"rows": [], "migrated": True})["rows"] == 0


# ── HTTP layer ─────────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, tuple[Any, ...]]]:
    seen: list[tuple[str, tuple[Any, ...]]] = []
    for name in ("review_sheet", "approve_batch", "import_file_drafts", "submit_import_file"):

        async def stub(*args: Any, _name: str = name) -> dict[str, Any]:
            seen.append((_name, args[1:]))
            return {"called": _name}

        monkeypatch.setattr(batch, name, stub)
    return seen


@pytest.fixture
def as_staff() -> Iterator[Any]:
    clients: list[TestClient] = []

    def make(staff: Staff) -> TestClient:
        app = create_app(Settings(database_url=None, environment="test"))
        app.dependency_overrides[current_staff] = lambda: staff
        app.dependency_overrides[get_pool] = lambda: ScriptedConn()
        clients.append(TestClient(app))
        return clients[-1]

    yield make
    for client in clients:
        client.close()


def test_review_sheet_route_registered_before_version_id(calls: list[Any], as_staff: Any) -> None:
    c = as_staff(CHECKER)
    assert c.get(f"{PV}/review-sheet").json() == {"called": "review_sheet"}
    items = [{"id": VID, "diff_sha256": SHA}, {"id": VID_2, "diff_sha256": SHA.upper()}]
    assert c.post(f"{PV}/approve-batch", json={"items": items}).status_code == 200
    assert calls == [("review_sheet", (CHECKER,)), ("approve_batch", (CHECKER, [(VID, SHA), (VID_2, SHA.upper())]))]


@pytest.mark.parametrize(
    "body",
    [
        {"items": []},
        {"items": [{"id": VID, "diff_sha256": "not-a-sha"}]},
        {"items": [{"id": "not-a-uuid", "diff_sha256": SHA}]},
        {"items": [{"id": VID, "diff_sha256": SHA, "surprise": 1}]},
        {"items": [{"id": VID, "diff_sha256": SHA}], "approve_all": True},
        {"items": [{"id": VID, "diff_sha256": SHA}, {"id": VID, "diff_sha256": SHA}]},
        {},
    ],
)
def test_batch_body_rejects_bad_sha_extra_fields_duplicates_and_empty(
    body: dict[str, Any], calls: list[Any], as_staff: Any
) -> None:
    assert as_staff(CHECKER).post(f"{PV}/approve-batch", json=body).status_code == 422
    assert calls == []


def _many(n: int) -> list[dict[str, str]]:
    return [{"id": f"00000000-0000-4000-8000-{i:012d}", "diff_sha256": SHA} for i in range(n)]


def test_batch_body_rejects_an_oversize_list_and_takes_the_bound(calls: list[Any], as_staff: Any) -> None:
    c = as_staff(CHECKER)
    assert c.post(f"{PV}/approve-batch", json={"items": _many(batch.BATCH_MAX + 1)}).status_code == 422
    assert calls == []
    assert c.post(f"{PV}/approve-batch", json={"items": _many(batch.BATCH_MAX)}).status_code == 200
    assert [name for name, _ in calls] == ["approve_batch"] and len(calls[0][1][1]) == batch.BATCH_MAX


def test_batch_and_sheet_need_price_version_approve(calls: list[Any], as_staff: Any) -> None:
    for staff in (SALES, CONTRACTING, CHECKER):
        c = as_staff(staff)
        expected = 200 if staff is CHECKER else 403  # AA-1451: only admin holds price_version.approve
        assert c.get(f"{PV}/review-sheet").status_code == expected
    product = as_staff(CONTRACTING)
    assert product.post(f"{PV}/approve-batch", json={"items": [{"id": VID, "diff_sha256": SHA}]}).status_code == 403
    sales = as_staff(SALES)
    assert sales.post(f"{PV}/approve-batch", json={"items": [{"id": VID, "diff_sha256": SHA}]}).status_code == 403
    assert sales.get(f"{PV}/{VID}/import-file-drafts").status_code == 403
    assert sales.post(f"{PV}/{VID}/submit-import-file", json={"reason": "Next season"}).status_code == 403
    assert [name for name, _ in calls] == ["review_sheet"]


def test_import_file_routes_reach_the_service(calls: list[Any], as_staff: Any) -> None:
    c = as_staff(CONTRACTING)
    assert c.get(f"{PV}/{VID}/import-file-drafts").status_code == 200
    assert c.post(f"{PV}/{VID}/submit-import-file", json={"reason": "Next season"}).status_code == 200
    assert c.post(f"{PV}/{VID}/submit-import-file", json={"reason": ""}).status_code == 422
    assert c.post(f"{PV}/{VID}/submit-import-file", json={}).status_code == 422
    assert calls == [
        ("import_file_drafts", (CONTRACTING, VID)),
        ("submit_import_file", (CONTRACTING, VID, "Next season")),
    ]


# ── approve_batch (the approve stubbed) ────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_batch_results_per_item_with_one_batch_id(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    async def approve(conn: Any, staff: Staff, vid: str, sha: str, *, batch: Any, recheck: Any) -> dict[str, Any]:
        seen.append({"vid": vid, "batch": batch, "recheck": recheck is not None})
        if vid == VID_2:
            raise Conflict("diff_changed", "reload", version_no=2)
        if vid == "boom":
            raise asyncpg.PostgresError("invented failure")
        return {"version_no": 1, "source_id": "tour-1"}

    monkeypatch.setattr(price_versions, "approve", approve)
    out = await batch.approve_batch(ScriptedConn(), CHECKER, [(VID, SHA), (VID_2, SHA), ("boom", SHA)])
    assert out["batch_size"] == 3 and out["approved"] == 1 and len(out["batch_id"]) == 36
    assert {s["batch"]["batch_id"] for s in seen} == {out["batch_id"]} and all(s["recheck"] for s in seen)
    assert out["items"] == [
        {"id": VID, "ok": True, "version_no": 1, "source_id": "tour-1"},
        {"id": VID_2, "ok": False, "status": 409, "code": "diff_changed", "message": "reload", "version_no": 2},
        {"id": "boom", "ok": False, "status": 500, "code": "internal_error", "message": "not approved"},
    ]


@pytest.mark.asyncio
async def test_batch_service_refuses_without_permission_empty_or_duplicates() -> None:
    with pytest.raises(Forbidden):
        await batch.approve_batch(ScriptedConn(), SALES, [(VID, SHA)])
    with pytest.raises(Invalid):
        await batch.approve_batch(ScriptedConn(), CHECKER, [])
    with pytest.raises(Invalid):
        await batch.approve_batch(ScriptedConn(), CHECKER, [(VID, SHA), (VID, SHA)])
    with pytest.raises(Invalid) as too_many:
        await batch.approve_batch(ScriptedConn(), CHECKER, [(i["id"], SHA) for i in _many(batch.BATCH_MAX + 1)])
    assert too_many.value.code == "batch_too_large"


@pytest.mark.asyncio
async def test_recheck_raises_not_eligible_with_the_reasons(monkeypatch: pytest.MonkeyPatch) -> None:
    async def rules(conn: Any, staff: Staff) -> batch.Rules:
        return RULES

    monkeypatch.setattr(batch, "_rules", rules)
    conn = (
        ScriptedConn()
        .on(
            "diff, impact FROM booking.price_list_versions",
            [{"id": VID, "diff": _diff(_row(kind="added", change_pct=None)), "impact": {}}],
        )
        .on("FROM booking.price_list_version_rows", [{"version_id": VID, "position": 1, "effective_margin": None}])
    )
    with pytest.raises(Conflict) as err:
        await batch._recheck(conn, CHECKER, {"id": VID, **_version()})  # type: ignore[arg-type]
    assert (err.value.code, err.value.extra) == ("not_eligible", {"reasons": ["first_price", "floor_unknown"]})
