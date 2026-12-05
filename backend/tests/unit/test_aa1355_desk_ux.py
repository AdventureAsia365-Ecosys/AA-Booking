"""B2B desk UX, phase 1 (the approval-UX advisory of 05/12/2026): scripted connections for the new desk modules.

- auto-accept on the suppliers' confirmation (tech lead decision 2): only lines whose every supplier said yes, only on
  a confirmed booking, with a system audit row;
- the answer preview: the final-quote pricing with the typed answer, nothing written;
- test data off by default (synthetic agencies, superseded requests), the view feature-detected;
- what each supplier request asks on its row, the counts per state filter, "Remind selected" with a result per request;
- the desk header's numbers from the lists' own queries;
- a pending / requested supplier booking of an auto-accepted line is still cancelled by staff.

The SQL itself runs in tests/integration/test_aa1355_desk_ux.py.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from app.b2b import (
    answer_preview,
    auto_accept,
    confirm_gate,
    desk_counts,
    desk_filters,
    final_quote,
)
from app.b2b import supplier_request_desk as desk_requests
from app.b2b import supplier_requests as sr
from app.catalog import liveness
from app.errors import Conflict, Invalid, NotFound, Unavailable
from app.ops import supplier_bookings
from tests.unit import test_aa682_supplier_bookings_flows as flows
from tests.unit.fakes import ScriptedConn
from tests.unit.test_b2b_desk import SALES, staff_client

NOW = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)
HOLD = "7b000000-0000-4000-8000-000000000001"
QUOTE = "7c000000-0000-4000-8000-000000000001"
REQ = "7d000000-0000-4000-8000-000000000001"
OTHER = "7d000000-0000-4000-8000-000000000002"
FIND = "FROM booking.supplier_requests r JOIN booking.suppliers s"
STATES = "FROM booking.v_supplier_request_lines"


@pytest.fixture(autouse=True)
def _fresh_detection() -> None:
    liveness.reset_cache()


def _line(no: int, ref: str) -> dict[str, Any]:
    return {"line_no": no, "line_ref": ref, "held_as": "on_request", "departure_id": None}


def _state(no: int, value: str) -> dict[str, Any]:
    return {"line_no": no, "supplier_state": value, "due_at": None}


def _hold(status: str = "confirmed") -> dict[str, Any]:
    return {"id": HOLD, "status": status, "quote_id": QUOTE, "trip_case_id": "case-1", "code": "TC-0007"}


# ── auto-accept ──────────────────────────────────────────────────────────────────────────────────────────────────


def test_only_lines_whose_suppliers_all_said_yes_are_ready() -> None:
    found = [
        confirm_gate.Verdict(1, "yes", "supplier", "confirmed"),
        confirm_gate.Verdict(2, "new-net", "supplier", "price_changed"),
        confirm_gate.Verdict(3, "partial", "supplier", "waiting"),
        confirm_gate.Verdict(4, "no", "supplier", "declined"),
        confirm_gate.Verdict(5, "dep", "departure"),
        confirm_gate.Verdict(6, "nothing", "unaskable"),
        confirm_gate.Verdict(7, "never", "supplier", None),
    ]
    assert auto_accept.ready_lines(found) == ["yes", "new-net"]


def test_an_auto_accepted_line_has_no_staff_member() -> None:
    assert auto_accept.is_auto_accepted({"status": "confirmed", "answered_at": NOW, "answered_by": None})
    assert not auto_accept.is_auto_accepted({"status": "confirmed", "answered_at": NOW, "answered_by": "u-1"})
    assert not auto_accept.is_auto_accepted({"status": "confirmed", "answered_at": None, "answered_by": None})
    assert not auto_accept.is_auto_accepted({"status": "cancelled", "answered_at": NOW, "answered_by": None})


@pytest.mark.asyncio
async def test_a_confirmed_booking_line_is_accepted_with_a_system_audit_row() -> None:
    conn = ScriptedConn().on("FROM booking.b2b_holds h LEFT JOIN booking.trip_cases", _hold())
    conn.on("FROM booking.b2b_hold_lines l", [_line(1, "room"), _line(2, "tour")])
    conn.on(STATES, [_state(1, "confirmed"), _state(2, "waiting")])
    conn.on("UPDATE booking.b2b_hold_lines SET status = 'confirmed'", [{"line_ref": "room"}])
    assert await auto_accept.accept_confirmed_lines(conn, HOLD, cause="agency_confirm") == ["room"]
    [(_, refs)] = conn.sql("UPDATE booking.b2b_hold_lines SET status = 'confirmed'")
    assert refs == ["room"]
    [audit] = conn.sql("INSERT INTO booking.audit_logs")
    assert "system" in audit and "b2b_line.accepted" in audit


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["active", "released"])
async def test_a_hold_not_confirmed_accepts_nothing(status: str) -> None:
    conn = ScriptedConn().on("FROM booking.b2b_holds h LEFT JOIN booking.trip_cases", _hold(status))
    assert await auto_accept.accept_confirmed_lines(conn, HOLD, cause="x") == []
    assert conn.sql("FROM booking.b2b_hold_lines l") == []


@pytest.mark.asyncio
async def test_no_open_line_or_no_ready_line_writes_nothing() -> None:
    none_open = ScriptedConn().on("FROM booking.b2b_holds h LEFT JOIN booking.trip_cases", _hold())
    assert await auto_accept.accept_confirmed_lines(none_open, HOLD, cause="x") == []
    partial = ScriptedConn().on("FROM booking.b2b_holds h LEFT JOIN booking.trip_cases", _hold())
    partial.on("FROM booking.b2b_hold_lines l", [_line(1, "room")]).on(STATES, [_state(1, "waiting")])
    assert await auto_accept.accept_confirmed_lines(partial, HOLD, cause="x") == []
    assert partial.sql("UPDATE booking.b2b_hold_lines") == []
    missing = ScriptedConn()
    assert await auto_accept.accept_confirmed_lines(missing, HOLD, cause="x") == []


@pytest.mark.asyncio
async def test_a_supplier_answer_accepts_on_every_confirmed_booking(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    async def accept(conn: Any, hold_id: str, *, cause: str) -> list[str]:
        seen.append(f"{hold_id}:{cause}")
        return ["a", "b"] if hold_id == "h1" else []

    monkeypatch.setattr(auto_accept, "accept_confirmed_lines", accept)
    conn = ScriptedConn().on("WHERE h.status = 'confirmed'", [{"id": "h1"}, {"id": "h2"}])
    assert await auto_accept.accept_for_request(conn, REQ) == 2
    assert seen == ["h1:supplier_answer", "h2:supplier_answer"]


@pytest.mark.asyncio
async def test_the_answer_reports_the_lines_it_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    async def accept(conn: Any, request_id: str) -> int:
        return 1

    async def settle(conn: Any, request_id: str, actor: str) -> int:
        return 0

    monkeypatch.setattr(auto_accept, "accept_for_request", accept)
    monkeypatch.setattr(final_quote, "settle_for_request", settle)
    row = {"id": REQ, "code": "SR-000009", "status": "open", "supplier_name": "Lotus Bay DMC", "reminder_count": 0}
    conn = ScriptedConn().on(FIND, row)
    out = await sr.answer(conn, "staff-1", "SR-000009", outcome="confirmed", supplier_ref="LB-1")
    assert out["auto_accepted"] == 1
    declined = ScriptedConn().on(FIND, row)
    out = await sr.answer(declined, "staff-1", "SR-000009", outcome="declined", decline_code="sold_out")
    assert out["auto_accepted"] == 0


# ── a supplier booking of an auto-accepted line ──────────────────────────────────────────────────────────────────

LINE_OF = "FROM booking.b2b_hold_lines WHERE hold_id = $1::uuid AND line_ref = $2"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "answered_by", "allowed"),
    [
        ("requested", None, True),  # the system accepted the line on the supplier request's yes
        ("pending", None, True),
        ("requested", "u-7", False),  # a staff member accepted it: answered once
        ("confirmed", None, False),  # the booking's own confirm: the supplier is booked
    ],
)
async def test_staff_cancel_a_pending_or_requested_booking_of_an_auto_accepted_line(
    status: str, answered_by: str | None, allowed: bool
) -> None:
    """The line stays confirmed (no answer_line call, nothing new for the agency); otherwise 409 b2b_line_answered."""
    row = flows.booking_row(status=status, b2b_hold_id=HOLD, b2b_line_ref="room", b2b_line_status="confirmed")
    line = {"status": "confirmed", "answered_at": NOW, "answered_by": answered_by}
    conn = flows.write_conn(row, flows.case_row(channel="b2b"), live=0).on(LINE_OF, line)
    if not allowed:
        with pytest.raises(Conflict) as exc:
            await supplier_bookings.cancel(conn, flows.SALES, flows.SB_ID, reason="duplicate booking")
        assert exc.value.code == "b2b_line_answered" and conn.sql(flows.SET_STATUS) == []
        return
    await supplier_bookings.cancel(conn, flows.SALES, flows.SB_ID, reason="duplicate booking")
    (args,) = conn.sql(flows.SET_STATUS)
    assert args[:4] == (flows.SB_ID, "cancelled", "u-1", "duplicate booking")
    assert conn.sql("UPDATE booking.b2b_hold_lines") == []


@pytest.mark.asyncio
async def test_a_booking_of_a_missing_line_is_not_withdrawable() -> None:
    booking = {"status": "requested", "b2b_hold_id": HOLD, "b2b_line_ref": "gone"}
    assert await auto_accept.withdrawable(ScriptedConn(), booking) is False


# ── answer preview ───────────────────────────────────────────────────────────────────────────────────────────────


def test_own_rows_add_the_typed_new_net_to_each_item() -> None:
    items = [{"line_no": 1, "item_no": 1, "net_amount": Decimal("100"), "net_currency": "USD", "request_id": REQ,
              "trip_plan_id": None}]  # fmt: skip
    [row] = answer_preview.own_rows(items, Decimal("120.00"), "USD", NOW)
    assert row["new_net_amount"] == Decimal("120.00") and row["answered_at"] == NOW and row["line_no"] == 1
    assert answer_preview.own_rows(items, None, None, NOW) == []


def test_change_and_outcome() -> None:
    assert answer_preview.change_pct(Decimal("1240"), Decimal("1310")) == Decimal("5.6")
    assert answer_preview.change_pct(Decimal("0"), Decimal("10")) is None
    quote = {"total_b2b_price": Decimal("1240.00"), "currency": "USD"}
    line = {"b2b_price": Decimal("1240.00")}
    up = answer_preview.outcome(quote, [(line, Decimal("1310.00"), Decimal("1"))])
    assert up == {"currency": "USD", "current_total": "1240.00", "new_total": "1310.00", "change": "70.00",
                  "change_pct": "5.6", "direction": "higher"}  # fmt: skip
    same = answer_preview.outcome(quote, None)
    assert same["new_total"] == "1240.00" and same["direction"] == "unchanged" and same["change_pct"] == "0.0"


def _preview_conn(status: str = "open") -> ScriptedConn:
    row = {"id": REQ, "code": "SR-000009", "status": status, "supplier_name": "Lotus Bay DMC", "reminder_count": 0}
    return ScriptedConn().on(FIND, row)


@pytest.mark.asyncio
async def test_preview_prices_each_live_hold_with_the_typed_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    priced_with: list[list[Any]] = []

    async def price(conn: Any, quote_id: str, rows: list[Any]) -> Any:
        priced_with.append(rows)
        quote = {"total_b2b_price": Decimal("1240.00"), "currency": "USD"}
        return quote, [({"b2b_price": Decimal("1240.00")}, Decimal("1310.00"), Decimal("1"))], [], {}

    monkeypatch.setattr(final_quote, "price_quote", price)
    conn = _preview_conn().on("ORDER BY h.expires_at, h.id", [{"id": HOLD, "quote_id": QUOTE}])
    conn.on(
        "i.supplier_request_id = $2::uuid",
        [
            {
                "line_no": 1,
                "item_no": 1,
                "net_amount": Decimal("100"),
                "net_currency": "USD",
                "request_id": REQ,
                "trip_plan_id": None,
            }
        ],
    )
    conn.on("r.status = 'open' AND r.id <> $2::uuid", True)  # another supplier still open
    out = await answer_preview.preview(conn, "SR-000009", new_net=Decimal("120"), currency="usd", now=NOW)
    [quote] = out["quotes"]
    assert quote["hold_id"] == HOLD and quote["new_total"] == "1310.00" and quote["waits_for_others"] is True
    assert quote["kept"] is None
    [rows] = priced_with
    assert rows[0]["new_net_currency"] == "USD" and rows[0]["new_net_amount"] == Decimal("120.00")
    assert conn.sql("INSERT") == [] and conn.sql("UPDATE") == []  # a dry run


@pytest.mark.asyncio
async def test_preview_without_a_hold_uses_the_newest_quote_and_keeps_an_unpriced_tour() -> None:
    conn = _preview_conn().on("LIMIT 1", QUOTE)
    tour = {"line_no": 1, "item_no": 1, "net_amount": None, "net_currency": None, "request_id": REQ,
            "trip_plan_id": "plan-1"}  # fmt: skip
    conn.on("i.supplier_request_id = $2::uuid", [tour])
    conn.on("FROM booking.b2b_quotes WHERE id = $1::uuid", {"total_b2b_price": Decimal("900"), "currency": "USD"})
    out = await answer_preview.preview(conn, "SR-000009", new_net=Decimal("50"), currency="USD", now=NOW)
    [quote] = out["quotes"]
    assert quote["hold_id"] is None and quote["kept"] == "unpriced_tour" and quote["new_total"] == "900"


@pytest.mark.asyncio
async def test_preview_refusals(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(Conflict):
        await answer_preview.preview(_preview_conn("confirmed"), "SR-000009", new_net=None, currency=None)
    with pytest.raises(Invalid):
        await answer_preview.preview(_preview_conn(), "SR-000009", new_net=Decimal("5"), currency=None)
    with pytest.raises(NotFound):
        await answer_preview.preview(ScriptedConn(), "SR-404", new_net=None, currency=None)

    async def no_rate(conn: Any, quote_id: str, rows: list[Any]) -> Any:
        from app.b2b.errors import B2BError

        raise B2BError("unavailable", "no approved FX rate for EUR")

    monkeypatch.setattr(final_quote, "price_quote", no_rate)
    conn = _preview_conn().on("LIMIT 1", QUOTE)
    conn.on(
        "i.supplier_request_id = $2::uuid",
        [
            {
                "line_no": 1,
                "item_no": 1,
                "net_amount": Decimal("10"),
                "net_currency": "USD",
                "request_id": REQ,
                "trip_plan_id": None,
            }
        ],
    )
    with pytest.raises(Unavailable) as exc:
        await answer_preview.preview(conn, "SR-000009", new_net=Decimal("12"), currency="EUR")
    assert exc.value.code == "final_quote_unavailable"
    empty = await answer_preview.preview(_preview_conn(), "SR-000009", new_net=None, currency=None)
    assert empty["quotes"] == []


# ── test data filter ─────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_synthetic_agencies_are_hidden_only_when_the_view_is_readable() -> None:
    ready = ScriptedConn().on("has_schema_privilege", True)
    assert "is_synthetic IS TRUE" in await desk_filters.agency_filter(ready, "p", False)
    assert await desk_filters.agency_filter(ready, "p", True) == "true"
    liveness.reset_cache()
    assert await desk_filters.agency_filter(ScriptedConn(), "p", False) == "true"  # no view: never hide real work


# ── supplier request rows, counts, bulk reminders ────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_list_hides_test_data_and_says_what_is_asked() -> None:
    conn = ScriptedConn().on("has_schema_privilege", True).on("LEFT JOIN LATERAL", [{"code": "SR-000009"}])
    assert await desk_requests.list_requests(conn, status="open", limit=10) == [{"code": "SR-000009"}]
    [sql] = [flat for flat, _ in conn.calls if "LEFT JOIN LATERAL" in flat]
    assert "first_item" in sql and "party_size" in sql and "is_synthetic IS TRUE" in sql
    assert desk_filters.NOT_SUPERSEDED in sql and "AS test_data" in sql
    liveness.reset_cache()
    shown = ScriptedConn().on("LEFT JOIN LATERAL", [])
    await desk_requests.list_requests(shown, status="all", limit=10, include_test=True)
    [sql] = [flat for flat, _ in shown.calls if "LEFT JOIN LATERAL" in flat]
    assert "superseded" not in sql and "false AS test_data" in sql


@pytest.mark.asyncio
async def test_counts_use_the_list_conditions() -> None:
    conn = ScriptedConn().on("count(*) FILTER", {"open": 3, "overdue": 1, "answered": 2, "all": 6})
    assert await desk_requests.counts(conn) == {"open": 3, "overdue": 1, "answered": 2, "all": 6}
    [sql] = [flat for flat, _ in conn.calls if "count(*) FILTER" in flat]
    for where in desk_requests.STATUS_WHERE.values():
        assert where in sql
    assert await desk_requests.counts(ScriptedConn()) == {"open": 0, "overdue": 0, "answered": 0, "all": 0}
    with pytest.raises(Invalid):
        await desk_requests.list_requests(ScriptedConn(), status="late", limit=5)


@pytest.mark.asyncio
async def test_remind_selected_checks_each_request_again(monkeypatch: pytest.MonkeyPatch) -> None:
    async def remind(pool: Any, staff_ref: str, ref: str) -> dict[str, Any]:
        if ref == "SR-2":
            raise Conflict("supplier_request_closed", "SR-2 is confirmed")
        if ref == "SR-3":
            raise Conflict("reminder_limit", "SR-3 had 6")
        if ref == "SR-4":
            raise NotFound("supplier_request_not_found", "no SR-4")
        if ref == "SR-5":
            raise Unavailable("unavailable", "limit not set")
        return {"code": ref, "status": "open"}

    monkeypatch.setattr(sr, "remind_now", remind)
    out = await desk_requests.remind_many(ScriptedConn(), "staff-1", ["SR-1", "SR-2", "SR-3", "SR-4", "SR-5", " SR-1 "])
    assert (out["reminded"], out["skipped"]) == (1, 4)
    assert [(r["ref"], r["outcome"], r["reason"]) for r in out["results"]] == [
        ("SR-1", "reminded", None),
        ("SR-2", "skipped", "closed"),
        ("SR-3", "skipped", "reminder_limit"),
        ("SR-4", "skipped", "not_found"),
        ("SR-5", "skipped", "unavailable"),
    ]
    with pytest.raises(Invalid):
        await desk_requests.remind_many(ScriptedConn(), "staff-1", ["  "])
    with pytest.raises(Invalid):
        too_many = [f"SR-{i}" for i in range(desk_requests.BULK_MAX + 1)]
        await desk_requests.remind_many(ScriptedConn(), "staff-1", too_many)


# ── desk header ──────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_header_reads_each_tab_from_its_list(monkeypatch: pytest.MonkeyPatch) -> None:
    async def base(conn: Any, *, now: Any = None, include_test: bool = False) -> dict[str, Any]:
        return {"on_request": {"open": 2, "overdue": 0, "due_soon": 1}, "open_incidents": 0}

    async def counts(conn: Any, *, include_test: bool = False) -> dict[str, int]:
        return {"open": 4, "overdue": 1, "answered": 0, "all": 4}

    async def waiting(conn: Any, *, include_test: bool = False) -> int:
        return 3

    async def awaiting(conn: Any, rows_sql: Any = None, *, include_test: bool = False) -> int:
        return 5

    monkeypatch.setattr(desk_counts.desk, "summary", base)
    monkeypatch.setattr(desk_counts.desk_requests, "counts", counts)
    monkeypatch.setattr(desk_counts.gate_desk, "waiting_count", waiting)
    monkeypatch.setattr(desk_counts.desk_bookings, "awaiting_count", awaiting)
    out = await desk_counts.summary(ScriptedConn(), include_test=True)
    assert out["supplier_requests"]["overdue"] == 1 and out["supplier_gate"] == {"waiting": 3}
    assert out["agency_bookings"] == {"awaiting_approval": 5} and out["include_test"] is True


@pytest.mark.asyncio
async def test_gate_waiting_count_is_the_list_length() -> None:
    from app.b2b import gate_desk

    assert await gate_desk.waiting_count(ScriptedConn()) == 0


def test_supplier_request_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    async def previewed(conn: Any, ref: str, *, new_net: Any, currency: Any) -> dict[str, Any]:
        return {"code": ref, "quotes": []}

    async def reminded(pool: Any, staff_ref: str, refs: list[str]) -> dict[str, Any]:
        return {"reminded": len(refs), "skipped": 0, "results": [
            {"ref": r, "code": r, "outcome": "reminded", "reason": None, "message": None} for r in refs]}  # fmt: skip

    monkeypatch.setattr(answer_preview, "preview", previewed)
    monkeypatch.setattr(desk_requests, "remind_many", reminded)
    sales = staff_client(SALES)
    base = "/booking/b2b-desk/supplier-requests"
    ok = sales.get(f"{base}/SR-000009/preview", params={"new_net_amount": "120.50", "new_net_currency": "USD"})
    assert ok.status_code == 200 and ok.json() == {"code": "SR-000009", "quotes": []}
    assert sales.get(f"{base}/SR-000009/preview", params={"new_net_amount": "-1"}).status_code == 422
    assert sales.get(f"{base}/SR-000009/preview").status_code == 200  # confirmed as asked
    out = sales.post(f"{base}/remind", json={"refs": ["SR-1", "SR-2"]})
    assert out.status_code == 200 and out.json()["reminded"] == 2
    assert sales.post(f"{base}/remind", json={"refs": []}).status_code == 422
