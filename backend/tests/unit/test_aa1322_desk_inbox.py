"""AA-1322: the B2B desk inbox without a database (scripted connections; the SQL runs in
tests/integration/test_aa1322_desk_inbox.py).

- each source maps its list's rows to inbox rows with the right kind and next action;
- a hold waiting for suppliers is AA's move only when it was never asked, a supplier declined or a DMC price hold
  lapsed (an open request is a row of its own);
- the rows are ordered by how long the agency has waited, counts cover every kind, capped sources say ``truncated``;
- the draft invoices and payments only for ``agency_billing.read``; "hold ends soon" reads the policy value and is
  ``unavailable`` (the rest still listed) when none is in force;
- an on-request line says when its service date has passed (ops time zone);
- the route: ``b2b_desk.read``, the viewer's billing permission, ``include_test``.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from app.auth.staff import Staff
from app.b2b import desk, desk_inbox, gate_desk
from app.b2b import supplier_request_desk as desk_requests
from tests.unit.fakes import POLICY_FRAGMENT, ScriptedConn, policy_rows
from tests.unit.test_b2b_desk import SALES, staff_client

NOW = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)
TODAY = date(2027, 3, 1)
ADMIN = Staff("a-1", None, "Admin One", "admin", True, "reviewer")
CREATOR = Staff("u-2", None, "Writer", "content_creator", True, "reviewer")


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def at(hours: float) -> datetime:
    return NOW + timedelta(hours=hours)


def request_row(code: str = "SR-000001", sent: float = -30) -> dict[str, Any]:
    return {
        "code": code,
        "sent_at": at(sent),
        "due_at": at(sent + 24),
        "agency_name": "Lanternfield Travel",
        "proposal_ref": "crm-proposal:1",
        "first_item": "Lotus Hotel · Deluxe",
        "supplier_name": "Lotus DMC",
        "start_date": date(2027, 4, 2),
    }


def gate_hold(hold_id: str, *lines: dict[str, Any], placed: float = -50) -> dict[str, Any]:
    return {
        "hold_id": hold_id,
        "placed_at": at(placed),
        "expires_at": at(10),
        "agency_name": "Lanternfield Travel",
        "proposal_ref": "crm-proposal:2",
        "title": "Hanoi Old Quarter Walk",
        "start_date": date(2027, 4, 5),
        "lines": list(lines),
    }


def gate_line(state: str | None, *, blocking: bool = True, lapsed: bool = False) -> dict[str, Any]:
    return {"supplier_state": state, "blocking": blocking, "price_hold_lapsed": lapsed}


def on_request_line(supplier_booking: str | None = None, passed: bool = False) -> dict[str, Any]:
    return {
        "hold_id": "h-9",
        "line_ref": "room",
        "requested_at": at(-70),
        "answer_due_at": at(-40),
        "partner": {"agency_name": "Moonbay Tours"},
        "trip_case": {"code": "TC-000040"},
        "proposal_ref": "crm-proposal:9",
        "component": {"label": "Lotus Hotel · Deluxe", "supplier": {"name": "Lotus DMC"}},
        "service_date": date(2027, 2, 27) if passed else date(2027, 4, 2),
        "service_date_passed": passed,
        "supplier_booking": supplier_booking,
    }


@pytest.fixture
def sources(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The reused desk lists, scripted: one open request, gate holds, one on-request line."""
    state: dict[str, Any] = {
        "requests": [request_row()],
        "open": 1,
        "holds": [
            gate_hold("h-1", gate_line(None)),
            gate_hold("h-2", gate_line("waiting")),
            gate_hold("h-3", gate_line("declined"), placed=-80),
        ],
        "lines": [on_request_line()],
        "line_total": 1,
        "live": 3,
        "calls": [],
        "labels": [],
    }

    async def list_requests(conn: Any, **kw: Any) -> list[dict[str, Any]]:
        state["calls"].append(("requests", kw))
        return state["requests"]

    async def counts(conn: Any, **kw: Any) -> dict[str, int]:
        return {"open": state["open"]}

    async def list_holds(conn: Any, **kw: Any) -> dict[str, Any]:
        state["calls"].append(("holds", kw))
        return {"items": state["holds"]}

    async def list_on_request(conn: Any, **kw: Any) -> dict[str, Any]:
        state["calls"].append(("lines", kw))
        return {"items": state["lines"], "total": state["line_total"]}

    async def labels(conn: Any, quote_id: str) -> tuple[dict[int, Any], dict[str, Any]]:
        state["labels"].append(quote_id)
        return {}, {"title": f"Trip of {quote_id}", "start_date": date(2027, 5, 1), "end_date": None}

    async def live_count(conn: Any, **kw: Any) -> int:
        state["calls"].append(("live", kw))
        return state["live"]

    monkeypatch.setattr(desk_requests, "list_requests", list_requests)
    monkeypatch.setattr(desk_requests, "counts", counts)
    monkeypatch.setattr(gate_desk, "list_holds", list_holds)
    monkeypatch.setattr(desk, "list_on_request", list_on_request)
    monkeypatch.setattr(gate_desk, "labels", labels)
    monkeypatch.setattr(gate_desk, "live_count", live_count)
    return state


def inbox_conn(**rows: list[dict[str, Any]]) -> ScriptedConn:
    conn = ScriptedConn()
    conn.on("SELECT (now() AT TIME ZONE $1)::date", TODAY)
    conn.on("FROM booking.b2b_final_quotes f", rows.get("price", []))
    conn.on("FROM booking.supplier_bookings sb", rows.get("bookings", []))
    conn.on("FROM booking.agency_invoice i JOIN booking.b2b_holds h", rows.get("invoices", []))
    conn.on("FROM booking.agency_payment ap", rows.get("payments", []))
    conn.on("FROM booking.b2b_desk_bookings d", rows.get("approvals", []))
    conn.on("FROM booking.b2b_holds h JOIN booking.b2b_partners p ON p.id = h.partner_id WHERE h.status = 'active'",
            rows.get("ending", []))  # fmt: skip
    return conn


PRICE = {
    "hold_id": "h-5",
    "quote_id": "q-5",
    "proposal_ref": "crm-proposal:5",
    "expires_at": at(30),
    "agency_name": "Moonbay Tours",
    "created_at": at(-5),
    "currency": "USD",
    "provisional_total": Decimal("1000.00"),
    "final_total": Decimal("1080.00"),
    "on_gate": True,
    "total": 1,
}
BOOKING = {
    "code": "SB-000012",
    "item_description": "Airport transfer",
    "service_date": date(2027, 2, 20),
    "supplier_name": "Hanoi Cars",
    "confirmed_at": at(-100),
    "case_code": "TC-000041",
    "agency_name": "Moonbay Tours",
    "total": 1,
}
INVOICE = {
    "invoice_id": "i-1",
    "created_at": at(-3),
    "currency": "USD",
    "total": Decimal("300.00"),
    "case_code": "TC-000041",
    "agency_name": "Moonbay Tours",
    "line_role": "deposit",
    "total_rows": 1,
}
PAYMENT = {
    "payment_id": "p-1",
    "recorded_at": at(-2),
    "amount": Decimal("300.00"),
    "currency": "USD",
    "received_on": TODAY,
    "invoice_id": "i-2",
    "invoice_number": "AAT-2027-000004",
    "case_code": "TC-000041",
    "agency_name": "Moonbay Tours",
    "total": 1,
}
ENDING = {
    "hold_id": "h-6",
    "quote_id": "q-6",
    "proposal_ref": "crm-proposal:6",
    "created_at": at(-20),
    "expires_at": at(3),
    "agency_name": "Lanternfield Travel",
    "suppliers_open": True,
    "on_gate": True,
    "total": 1,
}
APPROVAL = {
    "desk_id": "d-1",
    "agency_ref": "desk-ref-7",
    "entered_at": at(-4),
    "quote_id": "q-7",
    "hold_id": "h-7",
    "expires_at": at(40),
    "agency_name": "Moonbay Tours",
    "case_code": None,
    "on_gate": False,
    "total": 1,
}


# ── rows ─────────────────────────────────────────────────────────────────────────────────────────────────────────


def test_an_inbox_row_has_every_field_and_refuses_an_unknown_one() -> None:
    row = desk_inbox.item("price_changed", "follow_up_price", "k", hold_id="h")
    assert row["hold_id"] == "h" and row["case_code"] is None and row["service_date_passed"] is False
    with pytest.raises(KeyError):
        desk_inbox.item("price_changed", "follow_up_price", "k", margin=1)


def test_money_needs_a_currency_and_a_value() -> None:
    assert desk_inbox.money(None, Decimal("1")) is None
    assert desk_inbox.money("USD", None) is None
    assert desk_inbox.money("USD", Decimal("2"), Decimal("1")) == {
        "currency": "USD",
        "value": Decimal("2"),
        "before": Decimal("1"),
    }


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        ([gate_line("waiting")], None),
        ([gate_line("confirmed", blocking=False)], None),
        ([gate_line(None)], ("quote_requested", "ask_suppliers")),
        ([gate_line("not_requested")], ("quote_requested", "ask_suppliers")),
        ([gate_line("declined"), gate_line(None)], ("supplier_answered", "offer_alternative")),
        ([gate_line("declined"), gate_line("price_changed", lapsed=True)], ("supplier_answered", "ask_again")),
        ([gate_line("declined", blocking=False)], None),
    ],
)
def test_a_waiting_hold_is_aa_s_move_only_when_a_supplier_must_be_asked_or_replaced(
    lines: list[dict[str, Any]], expected: tuple[str, str] | None
) -> None:
    assert desk_inbox.gate_action({"lines": lines}) == expected


def test_service_date_passed_is_before_today_in_the_ops_zone() -> None:
    assert desk.service_date_passed(date(2027, 2, 28), TODAY) is True
    assert desk.service_date_passed(TODAY, TODAY) is False
    assert desk.service_date_passed(None, TODAY) is False
    assert desk.service_date_passed(date(2027, 2, 28), None) is False


def test_ops_today_is_none_when_the_database_gives_no_date() -> None:
    assert run(desk.ops_today(ScriptedConn())) is None
    assert run(desk.ops_today(ScriptedConn().on("SELECT (now() AT TIME ZONE $1)::date", TODAY))) == TODAY


# ── the list ─────────────────────────────────────────────────────────────────────────────────────────────────────


def test_every_source_maps_to_its_kind_and_action_longest_wait_first(sources: dict[str, Any]) -> None:
    conn = inbox_conn(
        price=[PRICE], bookings=[BOOKING], invoices=[INVOICE], payments=[PAYMENT], ending=[ENDING], approvals=[APPROVAL]
    )
    out = run(desk_inbox.inbox(conn, billing=True))
    got = [(r["kind"], r["action"], r["key"]) for r in out["items"]]
    assert got == [
        ("agency_confirmed", "send_supplier_booking", "supplier-booking:SB-000012"),  # confirmed 100 h ago
        ("supplier_answered", "offer_alternative", "hold:h-3:offer_alternative"),  # placed 80 h ago
        ("agency_confirmed", "answer_line", "line:h-9:room"),  # 70 h
        ("quote_requested", "ask_suppliers", "hold:h-1:ask_suppliers"),  # 50 h
        ("quote_requested", "chase_supplier", "request:SR-000001"),  # 30 h
        ("hold_ends_soon", "chase_suppliers_hold", "ends:h-6"),  # 20 h
        ("price_changed", "follow_up_price", "price:h-5"),  # 5 h
        ("quote_requested", "approve_price", "desk-entry:d-1"),  # 4 h
        ("agency_confirmed", "issue_invoice", "invoice:i-1"),  # 3 h
        ("payment_received", "approve_payment", "payment:p-1"),  # 2 h
    ]
    assert out["counts"] == {
        "quote_requested": 3,
        "supplier_answered": 1,
        "price_changed": 1,
        "agency_confirmed": 3,
        "payment_received": 1,
        "hold_ends_soon": 1,
    }
    assert out["total"] == 10 and out["truncated"] is False and out["unavailable"] == []
    assert out["billing"] is True and out["hold_ends_soon_hours"] == 24 and out["time_zone"] == "Asia/Ho_Chi_Minh"
    by_key = {r["key"]: r for r in out["items"]}
    price = by_key["price:h-5"]
    assert price["amount"] == {"currency": "USD", "value": Decimal("1080.00"), "before": Decimal("1000.00")}
    assert price["title"] == "Trip of q-5" and price["due_at"] == at(30)
    assert by_key["supplier-booking:SB-000012"]["service_date_passed"] is True  # 20 Feb, before 1 Mar
    assert by_key["invoice:i-1"]["detail"] == "deposit" and by_key["invoice:i-1"]["invoice_id"] == "i-1"
    assert by_key["payment:p-1"]["invoice_number"] == "AAT-2027-000004"
    assert by_key["request:SR-000001"]["detail"] == "Lotus DMC" and by_key["request:SR-000001"]["due_at"] == at(-6)
    assert by_key["line:h-9:room"]["case_code"] == "TC-000040"
    approval = by_key["desk-entry:d-1"]
    assert approval["proposal_ref"] == "desk-ref-7" and approval["title"] == "Trip of q-7"
    assert approval["due_at"] == at(40)
    assert approval["on_gate"] is False and by_key["hold:h-1:ask_suppliers"]["on_gate"] is True
    assert by_key["price:h-5"]["on_gate"] is True and by_key["ends:h-6"]["hold_ends_soon"] is True
    # the ends-soon query gets the cap and the policy hours
    assert conn.sql("FROM booking.b2b_holds h JOIN booking.b2b_partners p")[-1] == (desk_inbox.SOURCE_CAP, 24)


def test_no_payment_column_beyond_amount_currency_and_dates_is_read() -> None:
    sql = " ".join(desk_inbox.PAYMENTS_SQL.split())
    assert "reference" not in sql and "document_ref" not in sql and "note" not in sql


def test_without_billing_the_invoices_and_payments_are_not_read(sources: dict[str, Any]) -> None:
    conn = inbox_conn(invoices=[INVOICE], payments=[PAYMENT])
    out = run(desk_inbox.inbox(conn, billing=False))
    assert out["billing"] is False
    assert not conn.sql("FROM booking.agency_payment ap") and not conn.sql("FROM booking.agency_invoice i")
    assert out["counts"]["payment_received"] == 0


def test_no_policy_value_leaves_hold_ends_soon_out_and_lists_the_rest(sources: dict[str, Any]) -> None:
    conn = inbox_conn(ending=[ENDING])
    rows = [r for r in policy_rows() if r["param_key"] != "b2b_desk_hold_ends_soon_hours"]
    conn.on(POLICY_FRAGMENT, lambda *_: rows)
    out = run(desk_inbox.inbox(conn, billing=False))
    assert out["unavailable"] == ["hold_ends_soon"] and out["hold_ends_soon_hours"] is None
    assert not conn.sql("FROM booking.b2b_holds h JOIN booking.b2b_partners p")
    assert out["counts"]["quote_requested"] == 2


def test_a_capped_source_counts_its_full_total_and_says_truncated(sources: dict[str, Any]) -> None:
    sources["open"] = 140
    sources["line_total"] = 7
    sources["lines"] = [on_request_line(supplier_booking="SB-000001", passed=True)]
    out = run(desk_inbox.inbox(inbox_conn(), billing=False))
    assert out["counts"]["quote_requested"] == 140 + 1  # the requests' total and one hold never asked
    assert out["total"] == 140 + 1 + 1 + 7  # with the declined hold
    assert out["counts"]["agency_confirmed"] == 7
    assert out["truncated"] is True
    line = next(r for r in out["items"] if r["kind"] == "agency_confirmed")
    assert line["action"] == "answer_on_suppliers_tab" and line["supplier_booking"] == "SB-000001"
    assert line["service_date_passed"] is True


def test_an_empty_desk_is_an_empty_inbox_and_test_data_reaches_every_list(sources: dict[str, Any]) -> None:
    sources.update(requests=[], open=0, holds=[], lines=[], line_total=0)
    out = run(desk_inbox.inbox(inbox_conn(), billing=True, include_test=True))
    assert out["items"] == [] and out["total"] == 0 and set(out["counts"].values()) == {0}
    assert all(kw.get("include_test") is True for _, kw in sources["calls"])


def test_a_hold_that_ends_with_nothing_open_reminds_the_agency(sources: dict[str, Any]) -> None:
    sources.update(requests=[], open=0, holds=[], lines=[], line_total=0)
    out = run(desk_inbox.inbox(inbox_conn(ending=[{**ENDING, "suppliers_open": False}]), billing=False))
    assert [r["action"] for r in out["items"]] == ["remind_agency"]


def test_order_key_puts_rows_without_a_wait_last() -> None:
    a = desk_inbox.item("price_changed", "follow_up_price", "a", waiting_since=at(-1))
    b = desk_inbox.item("price_changed", "follow_up_price", "b")
    c = desk_inbox.item("price_changed", "follow_up_price", "c", waiting_since=at(-1), due_at=at(1))
    assert sorted([b, a, c], key=desk_inbox.order_key) == [c, a, b]


# ── the route ────────────────────────────────────────────────────────────────────────────────────────────────────


class InboxRecorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, conn: Any, **kw: Any) -> dict[str, Any]:
        self.calls.append(kw)
        return {
            "items": [desk_inbox.item("quote_requested", "chase_supplier", "request:SR-1", request_code="SR-1")],
            "counts": dict.fromkeys(desk_inbox.KINDS, 0) | {"quote_requested": 1},
            "total": 1,
            "truncated": False,
            "unavailable": [],
            "billing": kw["billing"],
            "hold_ends_soon_hours": 24,
            "time_zone": "Asia/Ho_Chi_Minh",
        }


def test_the_route_passes_the_viewer_s_billing_permission_and_test_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = InboxRecorder()
    monkeypatch.setattr(desk_inbox, "inbox", rec)
    sales = staff_client(SALES).get("/booking/b2b-desk/inbox")
    assert sales.status_code == 200, sales.text
    assert sales.json()["items"][0]["request_code"] == "SR-1"
    admin = staff_client(ADMIN).get("/booking/b2b-desk/inbox", params={"include_test": "true"})
    assert admin.status_code == 200
    assert rec.calls == [{"billing": False, "include_test": False}, {"billing": True, "include_test": True}]
    assert staff_client(CREATOR).get("/booking/b2b-desk/inbox").status_code == 403


# ── review fixes: one row per hold, the gate page bound, cached titles ───────────────────────────────────────────


def test_a_hold_ending_soon_that_already_has_a_row_is_one_row_with_the_flag(sources: dict[str, Any]) -> None:
    sources.update(requests=[], open=0, lines=[], line_total=0, holds=[gate_hold("h-5", gate_line(None))])
    ending = {**ENDING, "hold_id": "h-5", "quote_id": "q-5"}
    out = run(desk_inbox.inbox(inbox_conn(price=[PRICE], ending=[ending]), billing=False))
    assert [r["key"] for r in out["items"]] == ["hold:h-5:ask_suppliers", "price:h-5"]
    assert all(r["hold_ends_soon"] for r in out["items"])
    assert out["counts"]["hold_ends_soon"] == 1 and out["total"] == 2  # three rows in the counts, two listed
    assert sources["labels"] == ["q-5"]  # the price change and the ending hold share one title read


def test_merge_ending_keeps_a_lone_ending_row_and_rows_without_a_hold() -> None:
    lone = desk_inbox.item("hold_ends_soon", "remind_agency", "ends:h-1", hold_id="h-1", hold_ends_soon=True)
    other = desk_inbox.item("quote_requested", "chase_supplier", "request:SR-1")
    rows, merged = desk_inbox.merge_ending([lone, other])
    assert rows == [lone, other] and merged == 0 and other["hold_ends_soon"] is False


def test_more_live_holds_than_the_gate_page_says_truncated(sources: dict[str, Any]) -> None:
    sources.update(requests=[], open=0, lines=[], line_total=0, live=gate_desk.MAX_HOLDS + 1)
    out = run(desk_inbox.inbox(inbox_conn(), billing=False))
    assert out["truncated"] is True
    assert ("live", {"include_test": False}) in sources["calls"]


def test_the_titles_cache_reads_each_quote_once(sources: dict[str, Any]) -> None:
    titles: desk_inbox.Titles = {}
    first = run(desk_inbox._hold_title(ScriptedConn(), "q-1", titles))
    again = run(desk_inbox._hold_title(ScriptedConn(), "q-1", titles))
    assert first == again == ("Trip of q-1", date(2027, 5, 1)) and sources["labels"] == ["q-1"]
    run(desk_inbox._hold_title(ScriptedConn(), "q-1", None))
    assert sources["labels"] == ["q-1", "q-1"]


def test_a_price_approval_reads_no_floor_or_margin() -> None:
    sql = " ".join(desk_inbox.PRICE_APPROVALS_SQL.split())
    assert "floor" not in sql and "override_total" not in sql and "quoted_total" not in sql


def test_live_count_counts_the_gate_query_without_its_bound() -> None:
    conn = ScriptedConn().on("SELECT count(*) FROM (", 7)
    assert run(gate_desk.live_count(conn)) == 7
    flat, args = conn.calls[-1]
    assert "x.held_as = 'on_request'" in flat and args == (None,)
    assert run(gate_desk.live_count(ScriptedConn().on("SELECT count(*) FROM (", None))) == 0
