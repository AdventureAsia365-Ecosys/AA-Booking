"""AA-1356 (Jira PR-33 rule R1: AA tours are private, FIT; no group price, no party-size condition) with a scripted
connection.

- The party size never makes a line on request: a tour line of 10 travellers without a departure is ``on_request``
  (data: no departure), exactly like one of 2; on a departure with seats that confirms by itself it is ``available``.
- The retired parameters (``group_on_request_min_pax``, ``foc_one_per_pax``, ``group_deposit_*``) are not listed on
  Pricing > Policy and their rows, still in the table, are ignored.
- The fixed departures switch ``b2b_fixed_departures_offered`` (bk-080, seeded off): off = no departure in the B2B
  catalog (products, departures list) and a line that names one is refused.
- "Group size bands" reads "Per-person price for N travellers (private tour)".
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from app.b2b import departures, quotes
from app.b2b.errors import B2BError
from app.pricing import pax_bands, policy_guides, policy_params, policy_values
from tests.staff_tokens import LocalM2M
from tests.unit.fakes import POLICY_FRAGMENT, RETIRED_POLICY_ROWS, ScriptedConn, operable_plan, policy_rows, served_plan
from tests.unit.test_b2b_api import ROOM, SERVICE, _client, _conn, _headers, _quote_body


@pytest.fixture(autouse=True)
def _no_sale_recheck(sale_dmc_off: None) -> None:
    """AA-1466: this file's fake connections do not answer the sale re-checks (conftest ``sale_dmc_off``)."""


PLAN = "8e000000-0000-4000-8000-0000000013a1"
DEP = "7d9f8b00-0000-4000-8000-0000000013d1"
TODAY = date(2026, 12, 2)
START = date(2027, 3, 1)
OFF = {"b2b_fixed_departures_offered": "false"}


def _off(conn: ScriptedConn) -> ScriptedConn:
    return conn.on(POLICY_FRAGMENT, lambda *_: policy_rows(**OFF))


def _dep(**kw: Any) -> dict[str, Any]:
    row = {
        "id": DEP,
        "trip_plan_id": PLAN,
        "start_date": START,
        "capacity": 20,
        "status": "scheduled",
        "auto_confirm": True,
        "min_to_operate": 0,
        "sales_cutoff_days": 0,
        "decision_days_before": 21,
        "at_risk_at": None,
    }
    return {**row, **kw}


def _ask(adult: int, departure_id: str | None = DEP) -> departures.SeatAsk:
    return departures.SeatAsk("T", f"tp:{PLAN}", START, departure_id, departures.seats(adult, 0))


# ── The party size is no condition ─────────────────────────────────────────────────────────────────────────────────


def test_no_party_size_rule_is_left_in_the_quote_engine() -> None:
    assert not hasattr(quotes, "group_availability")
    assert "group_on_request_min_pax" not in policy_params.PARAMS


@pytest.mark.parametrize("adult", [2, 10])
def test_a_tour_line_on_a_departure_with_seats_is_available_whatever_the_party(adult: int) -> None:
    [(availability, dep, why)] = departures.evaluate([_ask(adult)], {DEP: _dep()}, {}, today=TODAY)
    assert (availability, dep, why) == (departures.AVAILABLE, DEP, None)


@pytest.mark.parametrize("adult", [2, 10])
def test_a_tour_line_without_a_departure_is_on_request_whatever_the_party(adult: int) -> None:
    [(availability, dep, _)] = departures.evaluate([_ask(adult, None)], {}, {}, today=TODAY)
    assert (availability, dep) == (departures.ON_REQUEST, None)


@pytest.mark.parametrize("adult", [2, 10])
def test_a_quote_for_ten_travellers_is_on_request_by_data_only(adult: int) -> None:
    """End to end through POST /quotes: no departure, so the tour line is on request for 2 and for 10 alike."""
    m2m = LocalM2M()
    conn = _off(_conn())
    conn.on("FROM booking.trip_plans WHERE id", [{"id": PLAN, "sellable": True}])
    served_plan(conn, PLAN, "src-fit")
    conn.on(
        "FROM booking.trip_plan_components WHERE trip_plan_id",
        [
            {"trip_plan_id": PLAN, "day_no": 1, "room_type_id": ROOM, "service_id": None},
            {"trip_plan_id": PLAN, "day_no": 2, "room_type_id": None, "service_id": SERVICE},
        ],
    )
    operable_plan(conn, PLAN, "src-fit", days=2, components=[(1, ROOM, None, None), (2, None, SERVICE, "transfer")])
    line = {"line_ref": "T", "component_id": f"tp:{PLAN}", "service_date": "2027-03-01", "pax": {"adult": adult}}
    resp = _client(conn, m2m).post(
        "/booking/b2b/v1/quotes", json=_quote_body(lines=[line]), headers=_headers(m2m.token())
    )
    assert resp.status_code == 201, resp.text
    [out] = resp.json()["lines"]
    assert out["availability"] == "on_request"


# ── Retired parameters ─────────────────────────────────────────────────────────────────────────────────────────────


def test_retired_parameters_are_not_listed_and_have_no_guide() -> None:
    assert set(policy_params.RETIRED) == set(RETIRED_POLICY_ROWS)
    assert not set(policy_params.RETIRED) & set(policy_params.PARAMS)
    assert not set(policy_params.RETIRED) & set(policy_guides.GUIDES)
    assert all(reason.strip() for reason in policy_params.RETIRED.values())


def test_retired_rows_still_in_the_table_are_ignored() -> None:
    policy = policy_values.from_rows(TODAY, policy_rows(**RETIRED_POLICY_ROWS))
    assert not set(RETIRED_POLICY_ROWS) & set(policy.values)
    with pytest.raises(KeyError):
        policy.get("group_on_request_min_pax")


def test_a_retired_parameter_cannot_be_proposed_again() -> None:
    with pytest.raises(policy_params.PolicyValueError):
        policy_params.normalise("foc_one_per_pax", 15)


# ── The fixed departures switch ────────────────────────────────────────────────────────────────────────────────────


def test_the_switch_is_a_departures_parameter_read_by_the_departure_code() -> None:
    param = policy_params.PARAMS["b2b_fixed_departures_offered"]
    assert (param.type, param.section, param.group, param.used_by) == (
        policy_params.BOOLEAN,
        "departures",
        policy_params.PRICING,
        "app.b2b.departures",
    )
    assert policy_params.normalise("b2b_fixed_departures_offered", True) is True
    assert policy_guides.guide("b2b_fixed_departures_offered") is not None


def _quote_on_departure(conn: ScriptedConn) -> Any:
    m2m = LocalM2M()
    line = {
        "line_ref": "T",
        "component_id": f"tp:{PLAN}",
        "service_date": "2027-03-01",
        "pax": {"adult": 2},
        "departure_id": DEP,
    }
    return _client(conn, m2m).post(
        "/booking/b2b/v1/quotes", json=_quote_body(lines=[line]), headers=_headers(m2m.token())
    )


def test_off_refuses_an_agency_quote_line_that_names_a_departure() -> None:
    conn = _off(_conn())
    resp = _quote_on_departure(conn)
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"] == "invalid" and "fixed departures are not offered" in resp.json()["message"]
    assert not conn.sql("FROM booking.departures d WHERE d.id = ANY")
    assert not conn.sql("INSERT INTO booking.b2b_quotes")


@pytest.mark.asyncio
async def test_the_gate_reads_the_switch_only_when_a_line_names_a_departure() -> None:
    conn = _off(ScriptedConn())
    await departures.require_offered(conn, [("A", None), ("B", None)], TODAY)
    assert not conn.sql(POLICY_FRAGMENT)
    with pytest.raises(B2BError) as exc:
        await departures.require_offered(conn, [("A", None), ("B", DEP)], TODAY)
    assert exc.value.error == "invalid" and exc.value.message.startswith("line B:")
    await departures.require_offered(ScriptedConn(), [("B", DEP)], TODAY)  # on (the scripted default): no refusal


@pytest.mark.asyncio
async def test_the_shared_seat_check_still_evaluates_a_departure_for_the_staff_desk() -> None:
    """AA's own sale (the staff desk prices through quotes.quote_in) is not refused: the seat check is unchanged."""
    conn = _off(ScriptedConn())
    conn.on("FROM booking.departures d WHERE d.id = ANY", [_dep()])
    assert await departures.availability(conn, [_ask(10)], today=TODAY) == [(departures.AVAILABLE, DEP, None)]
    assert await departures.availability(conn, [_ask(2, None)], today=TODAY) == [(departures.ON_REQUEST, None, None)]


@pytest.mark.asyncio
async def test_without_an_approved_switch_the_departures_are_aas_side() -> None:
    rows = [r for r in policy_rows() if "fixed_departures" not in r["param_key"]]
    conn = ScriptedConn().on(POLICY_FRAGMENT, lambda *_: rows)
    with pytest.raises(B2BError) as exc:
        await departures.offered(conn, TODAY)
    assert exc.value.error == "unavailable"


def test_off_hides_departures_from_the_products_and_the_departures_list() -> None:
    m2m = LocalM2M()
    now = datetime.now(UTC)
    conn = _off(_conn())
    product = {
        "trip_plan_id": PLAN,
        "source_system": "cis",
        "source_id": "src-fit",
        "sellable": True,
        "has_fixed_departures": True,  # the plan has upcoming departures
        "updated_at": now,
    }
    conn.on("WHERE (p.sellable OR $2::timestamptz IS NOT NULL)", [product])
    conn.on("WHERE c.trip_plan_id = ANY", [])
    upcoming = _dep(start_date=now.date() + timedelta(days=30))
    conn.on("JOIN booking.trip_plans p ON p.id = d.trip_plan_id", [upcoming])
    client = _client(conn, m2m)
    read = _headers(m2m.token("booking.b2b/read"))
    resp = client.get("/booking/b2b/v1/products", headers=read)
    assert resp.status_code == 200, resp.text
    assert [i["has_fixed_departures"] for i in resp.json()["items"]] == [False]
    resp = client.get("/booking/b2b/v1/departures?source_system=cis&source_id=src-fit", headers=read)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"items": []}
    assert not conn.sql("FROM booking.b2b_hold_lines l")  # nothing counted for a list it does not show


# ── Wording ────────────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_bands_read_as_a_per_person_price_of_a_private_tour() -> None:
    param = policy_params.PARAMS[pax_bands.KEY]
    assert param.label == "Per-person price for N travellers (private tour)"
    texts = [param.label, param.help, pax_bands.workbook_line([[1, 1], [2, None]]), pax_bands.workbook_line(None)]
    texts += list(policy_guides.GUIDES[pax_bands.KEY]["en"].values())
    assert not [t for t in texts if "group size" in t.lower() or "group quoted" in t.lower()]
