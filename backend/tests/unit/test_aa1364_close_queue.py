"""AA-1364 scope item 2: the queue of trips waiting to close, without a database. The reasons are the close's own check
(``case_close._evaluate``, never a second copy); the filters, counts and paging; the route sits behind the close's
permission (finance and admin only) and is matched before ``/trip-cases/{case_ref}``. Names are invented."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.routing import APIRoute

from app.auth.staff import PERMISSIONS
from app.errors import Invalid
from app.ops import case_close, close_queue
from app.routers import trip_cases as trip_cases_router

BILL = {"id": "b-1", "code": "BIL-000007", "status": "approved", "supplier_name": "Lantern Bay Travel",
        "currency": "USD", "amount": Decimal("120.00"), "due_date": date(2026, 12, 1)}  # fmt: skip
INVOICE = {"id": "i-1", "number": "AINV-0042", "status": "issued", "currency": "USD", "amount": Decimal("300.00"),
           "due_date": date(2026, 12, 5)}  # fmt: skip


def _case(code: str, end: date, currency: str | None = "USD") -> dict[str, Any]:
    return {"id": f"id-{code}", "code": code, "end_date": end, "currency": currency, "status": "completed",
            "channel": "b2b", "hold_id": f"h-{code}", "billable_total": Decimal("1000.00")}  # fmt: skip


UNBILLED = {"id": "sb-1", "code": "SB-000031", "status": "confirmed", "supplier_name": "Juniper Cove Tours",
            "amount": Decimal("30.00"), "currency": "USD"}  # fmt: skip


def _ev(
    *reasons: str,
    bills: list | None = None,
    unbilled: list | None = None,
    invoices: list | None = None,
    fx: list | None = None,
) -> dict:
    return {
        "reasons": list(reasons),
        "open_bills": bills or [],
        "unbilled_bookings": unbilled or [],
        "open_invoices": invoices or [],
        "fx_missing": fx or [],
        "settlement": None if reasons else {"margin": Decimal("10.00")},
    }


# One trip blocked by each reason of the close rule, and one ready.
EVALS = {
    "TC-000001": _ev("supplier_bills_open", bills=[BILL]),
    "TC-000002": _ev("agency_invoices_open", "agency_not_fully_invoiced", invoices=[INVOICE]),
    "TC-000003": _ev("agency_not_invoiced"),
    "TC-000004": _ev("fx_missing", fx=["NZD"]),
    "TC-000005": _ev("case_currency_missing"),
    "TC-000006": _ev(),
    "TC-000007": _ev("supplier_not_billed", unbilled=[UNBILLED]),
}


class FakeConn:
    """Answers the two queue reads: the waiting trips (oldest end date first) and the names of a page."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.calls.append((sql, args))
        if sql is close_queue.CANDIDATES_SQL:
            return [_case(code, date(2026, 12, n)) for n, code in enumerate(EVALS, start=1)]
        assert sql is close_queue.NAMES_SQL
        return [{"id": i, "agency_name": "Juniper Cove Travel", "sales_name": "Mai Linh"} for i in args[0]]


@pytest.fixture
def evaluated(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The close's check, replaced by the table above; records which trips the queue asked it about."""
    seen: list[str] = []

    async def fake(conn: Any, case: Any, *, lock: bool = False) -> dict:
        assert lock is False, "the queue only reads: it never locks the bills"
        seen.append(case["code"])
        return EVALS[case["code"]]

    monkeypatch.setattr(case_close, "_evaluate", fake)
    return seen


@pytest.mark.asyncio
async def test_every_waiting_trip_is_checked_by_the_close_rule_with_its_reasons(evaluated: list[str]) -> None:
    out = await close_queue.queue(FakeConn())
    assert evaluated == list(EVALS)
    assert [r["code"] for r in out["items"]] == list(EVALS)  # oldest end date first, as the SQL orders
    by_code = {r["code"]: r for r in out["items"]}
    assert by_code["TC-000001"]["open_bills"][0]["code"] == "BIL-000007"
    assert by_code["TC-000002"]["open_invoices"][0]["number"] == "AINV-0042"
    assert by_code["TC-000004"]["fx_missing"] == ["NZD"]
    assert [r["code"] for r in out["items"] if r["ready"]] == ["TC-000006"]
    assert by_code["TC-000006"]["reasons"] == [] and by_code["TC-000006"]["agency_name"] == "Juniper Cove Travel"
    assert by_code["TC-000007"]["unbilled_bookings"][0]["code"] == "SB-000031"
    assert out["total"] == 7


@pytest.mark.asyncio
async def test_the_counts_cover_every_filter_and_a_row_blocked_twice_counts_under_both(evaluated: list[str]) -> None:
    out = await close_queue.queue(FakeConn())
    assert out["counts"] == {
        "all": 7,
        "ready": 1,
        "supplier_bills_open": 1,
        "supplier_not_billed": 1,
        "agency_invoices_open": 1,
        "agency_not_invoiced": 1,
        "agency_not_fully_invoiced": 1,
        "fx_missing": 1,
        "case_currency_missing": 1,
        "not_a_b2b_booking": 0,
    }


@pytest.mark.parametrize(
    ("reason", "codes"),
    [
        ("ready", ["TC-000006"]),
        ("supplier_bills_open", ["TC-000001"]),
        ("supplier_not_billed", ["TC-000007"]),
        ("agency_invoices_open", ["TC-000002"]),
        ("agency_not_fully_invoiced", ["TC-000002"]),
        ("fx_missing", ["TC-000004"]),
        ("not_a_b2b_booking", []),
    ],
)
@pytest.mark.asyncio
async def test_the_reason_filter(evaluated: list[str], reason: str, codes: list[str]) -> None:
    out = await close_queue.queue(FakeConn(), reason=reason)
    assert [r["code"] for r in out["items"]] == codes
    assert out["total"] == len(codes)
    assert out["counts"]["all"] == 7  # the counts stay those of the whole queue


@pytest.mark.asyncio
async def test_paging_reads_names_for_the_page_only(evaluated: list[str]) -> None:
    conn = FakeConn()
    out = await close_queue.queue(conn, limit=2, offset=2)
    assert [r["code"] for r in out["items"]] == ["TC-000003", "TC-000004"]
    assert (out["total"], out["limit"], out["offset"]) == (7, 2, 2)
    names_args = [args for sql, args in conn.calls if sql is close_queue.NAMES_SQL]
    assert names_args == [(["id-TC-000003", "id-TC-000004"],)]


@pytest.mark.asyncio
async def test_q_is_a_case_code_pattern_with_wildcards_escaped(evaluated: list[str]) -> None:
    conn = FakeConn()
    await close_queue.queue(conn, q=" tc-0%1 ")
    assert conn.calls[0][1] == ("%tc-0\\%1%",)
    await close_queue.queue(conn, q="  ")
    assert conn.calls[-2][1] == (None,)


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [({"reason": "paid"}, "unknown_reason"), ({"limit": 0}, "invalid_page"), ({"limit": 101}, "invalid_page"),
     ({"offset": -1}, "invalid_page")],
)  # fmt: skip
@pytest.mark.asyncio
async def test_bad_filters_are_refused(kwargs: dict, code: str) -> None:
    with pytest.raises(Invalid) as err:
        await close_queue.queue(FakeConn(), **kwargs)
    assert err.value.code == code


def test_the_filters_are_the_close_rule_reasons_plus_ready() -> None:
    assert close_queue.FILTERS[0] == "ready"
    # every reason the close refuses with on a completed B2B case (case_not_completed never reaches the queue)
    assert set(close_queue.REASONS) == {
        "supplier_bills_open",
        "supplier_not_billed",
        "agency_invoices_open",
        "agency_not_invoiced",
        "agency_not_fully_invoiced",
        "fx_missing",
        "case_currency_missing",
        "not_a_b2b_booking",
    }


def test_the_waiting_trips_are_the_completed_b2b_cases_not_closed() -> None:
    sql = " ".join(close_queue.CANDIDATES_SQL.split())
    assert "tc.channel = 'b2b' AND tc.status = 'completed'" in sql
    assert "NOT EXISTS (SELECT 1 FROM booking.trip_case_closures c WHERE c.trip_case_id = tc.id)" in sql
    assert "tc.deleted_at IS NULL" in sql and sql.endswith("ORDER BY tc.end_date NULLS LAST, tc.code")


def _route(path: str) -> APIRoute:
    return next(r for r in trip_cases_router.router.routes if isinstance(r, APIRoute) and r.path == path)


def test_the_route_needs_the_close_permission_and_comes_before_the_case_route() -> None:
    route = _route("/booking/trip-cases/close-queue")
    gates = {getattr(d.call, "permission", None) for d in route.dependant.dependencies} - {None}
    assert gates == {case_close.CLOSE_PERMISSION}
    paths = [r.path for r in trip_cases_router.router.routes if isinstance(r, APIRoute)]
    assert paths.index("/booking/trip-cases/close-queue") < paths.index("/booking/trip-cases/{case_ref}")


@pytest.mark.parametrize("role", ["admin", "finance"])
def test_finance_and_admin_see_the_queue(role: str) -> None:
    assert role in PERMISSIONS[case_close.CLOSE_PERMISSION]


@pytest.mark.parametrize("role", ["sales", "contracting", "content_creator"])
def test_other_roles_do_not_see_the_queue(role: str) -> None:
    assert role not in PERMISSIONS[case_close.CLOSE_PERMISSION]
