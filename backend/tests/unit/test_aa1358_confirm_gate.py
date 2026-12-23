"""AA-1358 (Jira PR-33 step 3 to 4): AA confirms an agency booking only once every supplier of it confirmed.

Scripted connections: the basis of each held line, the 409 ``supplier_not_confirmed`` of the agency confirm (open
lines listed, nothing written, one audit row after the rollback), the lines a passing confirm makes ``confirmed``,
the administrator override (confirm, desk accept, staff desk booking), the desk's accept rule, the staff list of
holds waiting for suppliers and its routes. The SQL of the view and the triggers runs in the integration tests.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.auth.staff import Staff
from app.b2b import confirm_gate, desk, desk_bookings, gate_desk, holds, supplier_requests
from app.b2b.errors import B2BError
from app.errors import Conflict, Forbidden, Invalid, NotFound
from tests.unit.fakes import ScriptedConn
from tests.unit.test_b2b_desk import GATE_QUOTE, Recorder, _answering, run, staff_client
from tests.unit.test_b2b_hold_flow import CALLER, CASE, HASH, HELD_LINES, HOLD, QUOTE, confirm_conn


@pytest.fixture(autouse=True)
def _no_sale_recheck(sale_dmc_off: None) -> None:
    """AA-1466: this file's fake connections do not answer the sale re-checks (conftest ``sale_dmc_off``)."""


NOW = datetime(2027, 2, 1, 9, 0, tzinfo=UTC)
ADMIN = Staff("a-1", None, "Admin", "admin", True, "admin")
SALES = Staff("u-1", None, "Sales One", "sales", True, "reviewer")
REASON = "Supplier confirmed by phone, reference HN-221"
STATES = "FROM booking.v_supplier_request_lines"
ASKABLE = "coalesce(h.supplier_id, s.supplier_id)"


def held(line_no: int, ref: str, held_as: str = "on_request", departure: str | None = None) -> dict[str, Any]:
    return {"line_no": line_no, "line_ref": ref, "held_as": held_as, "departure_id": departure}


def state(line_no: int, value: str, due: datetime | None = None) -> dict[str, Any]:
    return {"line_no": line_no, "supplier_state": value, "due_at": due}


def askable(line_no: int, ref: str) -> dict[str, Any]:
    """A LINE_ITEMS_SQL row: a hotel room line Booking can ask its supplier about."""
    return {"line_no": line_no, "line_ref": ref, "room_type_id": "rt-1", "service_id": None, "supplier_id": "s-1",
            "service_date": NOW.date(), "nights": 1, "pax": 2, "rooms": None, "net_cost_usd": None,
            "label": "Hotel - Deluxe"}  # fmt: skip


# ── the basis and the verdict of each line ───────────────────────────────────────────────────────────────────────


def test_each_held_line_gets_its_basis_and_state() -> None:
    due = NOW + timedelta(hours=5)
    conn = ScriptedConn().on(STATES, [state(3, "confirmed"), state(4, "price_changed"), state(5, "waiting", due),
                                       state(6, "declined"), state(7, "not_requested")])  # fmt: skip
    conn.on(ASKABLE, [askable(8, "never-asked")])
    rows = [held(1, "allot", "available"), held(2, "dep", departure="d-1"), held(3, "ok"), held(4, "new-net"),
            held(5, "wait"), held(6, "no"), held(7, "withdrawn"), held(8, "never-asked"),
            held(9, "hand-priced")]  # fmt: skip
    found = {v.line_ref: v for v in run(confirm_gate.verdicts(conn, QUOTE, rows))}
    assert {k: v.basis for k, v in found.items()} == {
        "allot": "contract", "dep": "departure", "ok": "supplier", "new-net": "supplier", "wait": "supplier",
        "no": "supplier", "withdrawn": "supplier", "never-asked": "supplier", "hand-priced": "unaskable",
    }  # fmt: skip
    assert [k for k, v in found.items() if v.blocking] == ["wait", "no", "withdrawn", "never-asked"]
    assert [k for k, v in found.items() if v.confirms_now] == ["allot"]  # on-request lines: the desk
    assert found["wait"].out() == {"line_ref": "wait", "supplier_state": "waiting", "due_at": due.isoformat()}
    assert found["never-asked"].out() == {"line_ref": "never-asked", "supplier_state": "not_requested", "due_at": None}


def test_the_quote_is_planned_only_when_a_line_has_no_request_row() -> None:
    conn = ScriptedConn().on(STATES, [state(1, "confirmed")])
    run(confirm_gate.verdicts(conn, QUOTE, [held(1, "ok"), held(2, "allot", "available")]))
    assert conn.sql(ASKABLE) == [] and conn.sql("FROM booking.b2b_quote_line_parts") == []


def test_a_room_held_on_request_after_the_quote_said_available_is_a_blocking_supplier_line() -> None:
    """Review fix: the quote answered the room ``available`` (allotment), the hold held it ``on_request`` (the allotment
    was used up in between). Its supplier was never asked: the line is judged on its component (a hotel with a
    supplier), so it is a ``supplier`` line ``not_requested`` that blocks, never ``unaskable``."""
    conn = ScriptedConn().on(STATES, [])
    conn.on(ASKABLE, lambda _quote, also: [askable(2, "room")] if 2 in also else [])
    [verdict] = run(confirm_gate.verdicts(conn, QUOTE, [held(2, "room")]))
    assert verdict.basis == "supplier" and verdict.blocking
    assert verdict.out() == {"line_ref": "room", "supplier_state": "not_requested", "due_at": None}
    assert [a[1] for a in conn.sql(ASKABLE)] == [[2]]  # the held line is planned even though the quote said available
    assert [a[1] for a in conn.sql("FROM booking.b2b_quote_line_parts p")] == [[2]]


def test_refusal_names_the_open_lines_without_a_supplier_name() -> None:
    blocked = [confirm_gate.Verdict(n, f"L{n}", "supplier", "waiting", NOW) for n in range(1, 8)]
    exc = confirm_gate.refusal(blocked)
    assert exc.error == "supplier_not_confirmed" and exc.status_code == 409
    assert "7 line(s) still open: L1 waiting" in exc.message and "and 2 more" in exc.message
    assert len(exc.body()["lines"]) == 7
    assert set(exc.body()["lines"][0]) == {"line_ref", "supplier_state", "due_at"}


@pytest.mark.parametrize(("reason", "out"), [(None, None), ("   ", None), (f"  {REASON}  ", REASON)])
def test_override_reason_is_trimmed(reason: str | None, out: str | None) -> None:
    assert confirm_gate.override_reason(reason) == out


@pytest.mark.parametrize("reason", ["too short", "x" * 501])
def test_override_reason_outside_its_bounds_is_invalid(reason: str) -> None:
    with pytest.raises(B2BError) as exc:
        confirm_gate.override_reason(reason)
    assert exc.value.error == "invalid"


# ── the agency confirm ───────────────────────────────────────────────────────────────────────────────────────────


async def confirm(conn: ScriptedConn) -> dict[str, Any]:
    return await holds.confirm_hold(conn, CALLER, HOLD, price_hash=HASH, deposit_ref="DEP-1", idempotency_key="k-1")


@pytest.mark.asyncio
async def test_confirm_with_an_open_supplier_line_is_refused_and_audited() -> None:
    due = NOW + timedelta(hours=20)
    conn = confirm_conn(supplier_states=[state(2, "waiting", due)])
    with pytest.raises(B2BError) as exc:
        await confirm(conn)
    assert exc.value.error == "supplier_not_confirmed" and exc.value.status_code == 409
    assert exc.value.extra == {"lines": [{"line_ref": "L2", "supplier_state": "waiting", "due_at": due.isoformat()}]}
    assert not conn.sql("INSERT INTO booking.trip_cases") and not conn.sql("SET status = 'confirmed'")
    [audit_row] = conn.sql("INSERT INTO booking.audit_logs")
    assert audit_row[3] == "b2b_hold.confirm_refused" and audit_row[5] == HOLD
    assert '"supplier_state": "waiting"' in audit_row[7]


@pytest.mark.asyncio
async def test_confirm_of_a_quote_that_never_asked_is_refused() -> None:
    conn = confirm_conn(askable=[askable(2, "L2")])
    with pytest.raises(B2BError) as exc:
        await confirm(conn)
    assert exc.value.extra["lines"] == [{"line_ref": "L2", "supplier_state": "not_requested", "due_at": None}]


@pytest.mark.asyncio
async def test_confirm_after_the_suppliers_confirmed_passes_and_the_line_goes_to_the_desk() -> None:
    conn = confirm_conn(supplier_states=[state(2, "price_changed")])
    out = await confirm(conn)
    assert out["booking_id"] == CASE
    assert out["lines"] == [{"line_ref": "L1", "status": "available"}, {"line_ref": "L2", "status": "on_request"}]
    assert conn.sql("UPDATE booking.b2b_hold_lines SET status = 'confirmed'") == [(HOLD, ["L1"])]
    assert conn.sql("SET answer_due_at = booking.b2b_answer_due")  # the desk opens the room line
    assert [a[3] for a in conn.sql("INSERT INTO booking.audit_logs")] == ["trip_case.created", "b2b_hold.confirmed"]


@pytest.mark.asyncio
async def test_the_refusal_audit_never_changes_the_answer() -> None:
    conn = confirm_conn(supplier_states=[state(2, "declined")])
    conn.on("INSERT INTO booking.audit_logs", OSError("database gone"))
    with pytest.raises(B2BError) as exc:
        await confirm(conn)
    assert exc.value.error == "supplier_not_confirmed"


@pytest.mark.asyncio
async def test_an_administrator_override_books_and_leaves_the_line_on_the_desk() -> None:
    conn = confirm_conn(supplier_states=[state(2, "waiting", NOW)])
    staff_caller = holds.Caller(CALLER.partner_id, CALLER.tenant_id, "c", staff_ref="a-1")
    out, _code = await holds.confirm_in(
        conn, staff_caller, HOLD, price_hash=HASH, deposit_ref=None, supplier_override=REASON
    )
    assert out["booking_id"] == CASE
    assert conn.sql("UPDATE booking.b2b_hold_lines SET status = 'confirmed'") == [(HOLD, ["L1"])]
    actions = [a[3] for a in conn.sql("INSERT INTO booking.audit_logs")]
    assert actions[0] == "b2b_hold.supplier_gate_overridden"
    assert REASON in conn.sql("INSERT INTO booking.audit_logs")[0][7]


# ── the on-request desk ──────────────────────────────────────────────────────────────────────────────────────────


def test_desk_accept_needs_the_suppliers_yes() -> None:
    with pytest.raises(Conflict) as exc:
        run(desk.answer_line(_answering(supplier="waiting"), SALES, HOLD, "room", accept=True))
    assert exc.value.code == "supplier_not_confirmed" and exc.value.extra == {"supplier_state": "waiting"}
    with pytest.raises(Conflict) as exc:  # nothing to ask (a hand-priced tour): an administrator decides
        run(desk.answer_line(_answering(supplier=None), SALES, HOLD, "room", accept=True))
    assert exc.value.extra == {"supplier_state": "nothing_to_ask"}
    # A decline never needs one; a line on an AA departure is AA's own answer.
    run(desk.answer_line(_answering(supplier="waiting"), SALES, HOLD, "room", accept=False, decline_code="other"))
    run(desk.answer_line(_answering(supplier=None, departure_id="d-1"), SALES, HOLD, "room", accept=True))
    run(desk.answer_line(_answering(supplier="price_changed"), SALES, HOLD, "room", accept=True))


def test_a_supplier_booking_confirm_is_not_gated() -> None:
    """Review fix: the Suppliers tab confirm (the supplier's own reference) answers the line even when no supplier
    request confirmed it (an administrator override earlier, or a request later declined / withdrawn)."""
    for supplier in ("declined", "not_requested", None):
        conn = _answering(supplier=supplier)
        out = run(desk.answer_line(conn, SALES, HOLD, "room", accept=True, via_supplier_booking=True))
        assert out["status"] == "confirmed"
        assert conn.sql(STATES) == []  # the gate never ran


def test_desk_accept_override_is_an_administrator_action_with_a_reason() -> None:
    with pytest.raises(Forbidden):
        run(desk.answer_line(_answering(supplier="declined"), SALES, HOLD, "room", accept=True,
                             override_reason=REASON))  # fmt: skip
    with pytest.raises(Invalid):
        run(desk.answer_line(_answering(supplier="declined"), ADMIN, HOLD, "room", accept=True, override_reason="ok"))
    conn = _answering(supplier="declined")
    run(desk.answer_line(conn, ADMIN, HOLD, "room", accept=True, override_reason=REASON))
    [audit_row] = conn.sql("INSERT INTO booking.audit_logs")
    assert REASON in audit_row[7] and "without a supplier confirmation" in audit_row[9]
    assert conn.sql(STATES) == [(GATE_QUOTE,)]


# ── the staff desk booking and the list of holds waiting for suppliers ───────────────────────────────────────────


def test_desk_booking_override_needs_an_administrator() -> None:
    with pytest.raises(Forbidden):
        confirm_gate.staff_override(SALES, REASON)
    assert confirm_gate.staff_override(ADMIN, REASON) == REASON
    assert confirm_gate.staff_override(SALES, None) is None
    with pytest.raises(Invalid):
        confirm_gate.staff_override(ADMIN, "short")


def test_desk_booking_enter_refuses_a_sales_override_before_anything() -> None:
    conn = ScriptedConn()
    with pytest.raises(Forbidden):
        run(desk_bookings.enter(conn, SALES, partner_id="p", agency_ref="R-1", currency="USD", lines=[],
                                idempotency_key="key-00001", supplier_override_reason=REASON))  # fmt: skip
    assert conn.calls == []


def _gate_conn(states: list[dict[str, Any]]) -> ScriptedConn:
    hold = {"id": HOLD, "quote_id": QUOTE, "partner_id": "p-1", "proposal_ref": "P-1", "expires_at": NOW,
            "agency_name": "Agency One", "status": "active"}  # fmt: skip
    conn = ScriptedConn().on("WHERE h.status = 'active' AND h.expires_at > now()", [hold])
    conn.on("FROM booking.b2b_holds h WHERE h.id = $1::uuid", hold)
    conn.on("FROM booking.b2b_hold_lines WHERE hold_id = $1::uuid ORDER BY line_no", HELD_LINES)
    conn.on(STATES, states)
    request = {
        "line_ref": "L2",
        "id": "r-9",
        "code": "SR-000009",
        "status": "open",
        "due_at": NOW,
        "supplier_name": "Red River DMC",
    }
    conn.on("FROM booking.supplier_request_items i JOIN booking.supplier_requests r", [request])
    conn.on("SELECT line_no, line_ref, component_id, component_kind, service_date, nights FROM booking.b2b_quote_lines",
            QUOTE_LINES)  # fmt: skip
    conn.on("FROM booking.trip_plans p", [{"id": PLAN, "source_id": "TOUR-7", "days": 2}])
    conn.on("FROM catalog.v_tour WHERE source_id = ANY($1::text[])", catalog_tour)
    conn.on("FROM booking.hotel_room_types t", [{"id": ROOM, "title": "Lotus Hotel · Deluxe"}])
    return conn


PLAN = "9d000000-0000-4000-8000-000000000001"
ROOM = "9e000000-0000-4000-8000-000000000001"
START = NOW.date() + timedelta(days=30)
QUOTE_LINES = [
    {"line_no": 1, "line_ref": "L1", "component_id": f"tp:{PLAN}", "component_kind": "trip_plan",
     "service_date": START, "nights": None},
    {"line_no": 2, "line_ref": "L2", "component_id": f"rt:{ROOM}", "component_kind": "hotel_room",
     "service_date": START + timedelta(days=4), "nights": 2},
]  # fmt: skip


def catalog_tour(keys: list[str]) -> list[dict[str, Any]]:
    """catalog.v_tour: the tour's title (PLAN_TITLES_SQL) and its duration (TOUR_DAYS_SQL)."""
    return [{"source_id": k, "title": "Hanoi Old Quarter Walk", "duration_days": 3} for k in keys]


def test_list_holds_shows_the_blocked_lines_with_their_requests() -> None:
    out = run(gate_desk.list_holds(_gate_conn([state(2, "waiting", NOW)])))
    [item] = out["items"]
    assert item["ready"] is False and item["agency_name"] == "Agency One"
    assert [(x["line_ref"], x["basis"], x["blocking"]) for x in item["lines"]] == [
        ("L1", "contract", False), ("L2", "supplier", True)]  # fmt: skip
    assert item["lines"][1]["requests"][0]["supplier_name"] == "Red River DMC"
    assert run(gate_desk.list_holds(_gate_conn([state(2, "confirmed")]))) == {"items": []}
    assert len(run(gate_desk.list_holds(_gate_conn([state(2, "confirmed")]), blocked=False))["items"]) == 1
    with pytest.raises(Invalid):
        run(gate_desk.list_holds(ScriptedConn(), limit=0))


def test_each_line_and_hold_carry_the_names_staff_read_not_ids() -> None:
    """S303 polish: the tab shows the tour / hotel name and the dates, never a line id as the only label."""
    [item] = run(gate_desk.list_holds(_gate_conn([state(2, "waiting", NOW)])))["items"]
    tour, room = item["lines"]
    assert (tour["title"], tour["service_date"], tour["nights"], tour["days"]) == (
        "Hanoi Old Quarter Walk", START, None, 3)  # fmt: skip
    assert (room["title"], room["service_date"], room["nights"], room["days"]) == (
        "Lotus Hotel · Deluxe", START + timedelta(days=4), 2, None)  # fmt: skip
    # The hold reads as its tour, from the first day to the room's last night.
    assert (item["title"], item["start_date"], item["end_date"]) == (
        "Hanoi Old Quarter Walk", START, START + timedelta(days=5))  # fmt: skip


def test_the_staff_response_model_carries_the_labels() -> None:
    from app.routers.supplier_gate import GateList

    out = GateList.model_validate(run(gate_desk.list_holds(_gate_conn([state(2, "waiting", NOW)])))).model_dump(
        mode="json"
    )
    [item] = out["items"]
    assert item["title"] == "Hanoi Old Quarter Walk" and item["start_date"] == START.isoformat()
    assert [x["title"] for x in item["lines"]] == ["Hanoi Old Quarter Walk", "Lotus Hotel · Deluxe"]


def test_labels_fall_back_to_the_kind_and_never_fail_on_the_catalog() -> None:
    conn = _gate_conn([state(2, "waiting", NOW)])
    conn.on("FROM catalog.v_tour WHERE source_id = ANY($1::text[])", TimeoutError("catalog down"))
    conn.on("FROM booking.hotel_room_types t", [])
    per_line, hold = run(gate_desk.labels(conn, QUOTE))
    assert per_line[1]["title"] == "Trip plan TOUR-7" and per_line[2]["title"] == "Hotel room"
    assert hold["title"] == "Trip plan TOUR-7"
    empty = ScriptedConn()
    assert run(gate_desk.labels(empty, QUOTE)) == ({}, {"title": None, "start_date": None, "end_date": None})


def test_a_held_line_without_its_quote_line_has_no_label() -> None:
    conn = _gate_conn([state(2, "waiting", NOW)])
    conn.on("SELECT line_no, line_ref, component_id, component_kind, service_date, nights FROM booking.b2b_quote_lines",
            QUOTE_LINES[:1])  # fmt: skip
    [item] = run(gate_desk.list_holds(conn))["items"]
    assert {k: item["lines"][1][k] for k in ("title", "service_date", "nights", "days")} == gate_desk.NO_LABEL


def test_ask_for_hold_asks_the_suppliers_of_its_quote(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[dict[str, Any]] = []

    async def open_for_quote(_conn: Any, **kw: Any) -> dict[str, Any]:
        asked.append(kw)
        return {}

    monkeypatch.setattr(supplier_requests, "open_for_quote", open_for_quote)
    conn = _gate_conn([state(2, "waiting", NOW)])
    live = datetime.now(UTC) + timedelta(hours=1)
    conn.on("FROM booking.b2b_holds h WHERE h.id = $1::uuid", {"id": HOLD, "quote_id": QUOTE, "partner_id": "p-1",
            "proposal_ref": "P-1", "status": "active", "expires_at": live})  # fmt: skip
    out = run(gate_desk.ask_for_hold(conn, ADMIN, HOLD))
    assert out["hold_id"] == HOLD
    # The hold's own on-request line (L2) is asked even when the quote answered it available (review fix).
    assert asked == [{"partner_id": "p-1", "proposal_ref": "P-1", "quote_id": QUOTE, "actor": "a-1", "held": [2]}]
    with pytest.raises(NotFound):
        run(gate_desk.ask_for_hold(ScriptedConn(), ADMIN, HOLD))
    gone = _gate_conn([])
    gone.on("FROM booking.b2b_holds h WHERE h.id = $1::uuid", {"id": HOLD, "quote_id": QUOTE, "partner_id": "p-1",
            "proposal_ref": "P-1", "status": "expired", "expires_at": NOW})  # fmt: skip
    with pytest.raises(Conflict):
        run(gate_desk.ask_for_hold(gone, ADMIN, HOLD))


def test_ask_suppliers_for_an_unknown_agency_is_not_found() -> None:
    with pytest.raises(NotFound):
        run(desk_bookings.ask_suppliers(ScriptedConn(), SALES, partner_id="nope", agency_ref="R-1", currency="USD",
                                        lines=[]))  # fmt: skip
    with pytest.raises(Invalid):
        run(desk_bookings.ask_suppliers(ScriptedConn(), SALES, partner_id="nope", agency_ref=" ", currency="USD",
                                        lines=[]))  # fmt: skip


def test_gate_routes_and_permissions(monkeypatch: pytest.MonkeyPatch) -> None:
    listed, asked = Recorder({"items": []}), Recorder(None)
    monkeypatch.setattr(gate_desk, "list_holds", listed)
    monkeypatch.setattr(gate_desk, "ask_for_hold", asked)
    entry = Recorder({"agency_ref": "R-1", "quote_id": QUOTE, "lines": []})
    monkeypatch.setattr(desk_bookings, "ask_suppliers", entry)
    sales = staff_client(SALES)
    base = "/booking/b2b-desk"
    # AA-1355 (S307 finding): with the ops time zone the desk shows hold ends in (the fallback without a setting).
    listed_body = sales.get(f"{base}/supplier-gate", params={"blocked": "false"}).json()
    assert listed_body == {"items": [], "time_zone": "Asia/Ho_Chi_Minh"}
    assert listed.calls[-1][1] == {"blocked": False, "limit": 50, "include_test": False}
    creator = staff_client(Staff("u-2", None, "Writer", "content_creator", True, "reviewer"))
    assert creator.get(f"{base}/supplier-gate").status_code == 403
    assert creator.post(f"{base}/supplier-gate/{HOLD}/ask").status_code == 403
    body = {"partner_id": "9a000000-0000-4000-8000-000000000001", "agency_ref": "R-1", "currency": "USD",
            "lines": [{"line_ref": "L1", "component_id": f"tp:{QUOTE}", "service_date": "2027-03-01",
                       "pax": {"adult": 2}}]}  # fmt: skip
    assert sales.post(f"{base}/entries/ask-suppliers", json=body).status_code == 200
    assert entry.calls[-1][1]["agency_ref"] == "R-1"


def test_the_capability_is_administrator_only_and_approve_class() -> None:
    from app.auth import custom_roles
    from app.auth.staff import PERMISSIONS

    assert PERMISSIONS[confirm_gate.OVERRIDE_PERMISSION] == frozenset({"admin"})
    assert custom_roles.is_approve_class(confirm_gate.OVERRIDE_PERMISSION)
