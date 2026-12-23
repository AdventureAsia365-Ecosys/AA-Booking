"""AA-1477 sturdier agency tariff, without a database: one plan whose rows raise is left out (logged with its plan id,
counted in ``skipped``, one Sentry event per build) while the other plans still answer; a row without an end date
(9999-12-31) reaches the agency as ``valid_to: null`` (JSON) and "no end date" (CSV), never as "9999"; the four "to"
date filters accept 9999-12-31 without adding a day to it. Reuses the AA-1030 fakes; every name is invented."""

from __future__ import annotations

import csv
import io
import json
import logging
from datetime import date
from typing import Any

import asyncpg
import pytest

from app.audit import _record_filters
from app.b2b import funnel_lists, tariff, tariff_guard
from app.b2b.components import LineAsk, LineCost
from app.b2b.errors import B2BError
from app.dates import FOREVER, end_bound, is_open_ended
from app.routers.b2b_tariff import Tariff
from app.trip_cases.service import case_filter
from app.trip_cases.versions import list_versions
from tests.unit.test_aa1030_tariff import ON, PLAN_A, PLAN_B, Conn, _row, wired  # noqa: F401 — fixture by name

PLAN_C = "33333333-3333-4333-8333-333333333333"


@pytest.fixture
def sentry_events(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    events: list[str] = []
    monkeypatch.setattr(tariff_guard.sentry_sdk, "capture_message", lambda message, **kw: events.append(message))
    return events


def _grid() -> list[dict[str, Any]]:
    return [_row(PLAN_A, "tour-a", 2, 2), _row(PLAN_B, "tour-b", 2, 2), _row(PLAN_C, "tour-c", 3, 4)]


def _sources(out: dict[str, Any]) -> list[str]:
    return [i["tour"]["source_id"] for i in out["items"]]


@pytest.mark.asyncio
async def test_a_plan_that_raises_while_its_rows_are_cut_is_left_out_and_the_others_answer(
    wired: dict[str, Any],  # noqa: F811
    sentry_events: list[str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    real = tariff._row_cells

    def row_cells(row: Any, *args: Any) -> bool:
        if row["plan_id"] == PLAN_B:
            raise OverflowError("date value out of range")
        return real(row, *args)

    monkeypatch.setattr(tariff, "_row_cells", row_cells)
    with caplog.at_level(logging.WARNING, logger=tariff_guard.log.name):
        out = await tariff.build(Conn(_grid()), partner_id="p", currency="USD", on=ON)

    assert _sources(out) == ["tour-a", "tour-c"]
    assert out["skipped"] == 1
    assert out["skipped_plans"] == [{"plan_id": PLAN_B, "reason": "OverflowError: date value out of range"}]
    assert PLAN_B in caplog.text  # the Booking log names the plan
    assert sentry_events == ["agency tariff: 1 plan(s) left out"]
    view = tariff.agency_view(out)
    assert view["skipped"] == 1 and PLAN_B not in json.dumps(view, default=str)  # the agency gets the count only
    Tariff.model_validate(view)


@pytest.mark.asyncio
async def test_plans_that_raise_while_priced_or_joined_are_left_out_with_one_sentry_event(
    wired: dict[str, Any],  # noqa: F811
    sentry_events: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    price_cell, joined = tariff._price_cell, tariff._joined

    def failing_price(basis: Any, cell: Any, *args: Any) -> Any:
        if cell.row["plan_id"] == PLAN_A:
            raise KeyError("invented")
        return price_cell(basis, cell, *args)

    def failing_join(pieces_of: Any, same: Any) -> Any:
        if any(entry["tour"]["source_id"] == "tour-c" for _, entry in pieces_of):
            raise ValueError("cannot join")
        return joined(pieces_of, same)

    monkeypatch.setattr(tariff, "_price_cell", failing_price)
    monkeypatch.setattr(tariff, "_joined", failing_join)
    out = await tariff.build(Conn(_grid()), partner_id="p", currency="USD", on=ON)

    assert _sources(out) == ["tour-b"]
    assert [s["plan_id"] for s in out["skipped_plans"]] == sorted([PLAN_A, PLAN_C]) and out["skipped"] == 2
    assert out["tours_priced"] == 1
    assert sentry_events == ["agency tariff: 2 plan(s) left out"]  # one event per build, never one per plan


@pytest.mark.asyncio
async def test_a_costing_error_that_is_not_a_refusal_leaves_only_that_plan_out(
    wired: dict[str, Any],  # noqa: F811
    sentry_events: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def price_lines(conn: Any, asks: list[LineAsk], **kw: Any) -> list[LineCost]:
        if any(ask.adult == 3 for ask in asks):  # the band of tour-c only
            raise ArithmeticError("invented")
        return [LineCost(kind="trip_plan", costs=[(82 * ask.adult, "USD")]) for ask in asks]

    monkeypatch.setattr(tariff, "price_lines", price_lines)
    out = await tariff.build(Conn(_grid()), partner_id="p", currency="USD", on=ON)
    assert _sources(out) == ["tour-a", "tour-b"]
    assert out["skipped_plans"] == [{"plan_id": PLAN_C, "reason": "ArithmeticError: invented"}]
    assert out["unpriced"] == []  # a plan left out is not listed as unpriced either
    assert len(sentry_events) == 1


@pytest.mark.asyncio
async def test_a_lost_connection_still_fails_the_whole_tariff(
    wired: dict[str, Any],  # noqa: F811
    sentry_events: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def price_lines(conn: Any, asks: list[LineAsk], **kw: Any) -> list[LineCost]:
        raise ConnectionResetError("invented")

    monkeypatch.setattr(tariff, "price_lines", price_lines)
    with pytest.raises(ConnectionResetError):
        await tariff.build(Conn(_grid()), partner_id="p", currency="USD", on=ON)
    assert sentry_events == []


@pytest.mark.asyncio
async def test_every_plan_left_out_answers_unavailable_never_an_empty_tariff(
    wired: dict[str, Any],  # noqa: F811
    sentry_events: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def row_cells(row: Any, *args: Any) -> bool:
        raise KeyError("invented")  # the same failure on every plan: AA's side, not one plan's data

    monkeypatch.setattr(tariff, "_row_cells", row_cells)
    with pytest.raises(B2BError) as caught:
        await tariff.build(Conn(_grid()), partner_id="p", currency="USD", on=ON)
    assert (caught.value.error, caught.value.status_code) == ("unavailable", 503)
    assert sentry_events == ["agency tariff: 3 plan(s) left out"]  # AA still hears which plans


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        asyncpg.InsufficientPrivilegeError,
        asyncpg.UndefinedColumnError,
        asyncpg.QueryCanceledError,
        asyncpg.PostgresConnectionError,
        asyncpg.InFailedSQLTransactionError,
    ],
)
async def test_a_systemic_database_error_fails_the_whole_tariff(
    wired: dict[str, Any],  # noqa: F811
    sentry_events: list[str],
    monkeypatch: pytest.MonkeyPatch,
    error: type[Exception],
) -> None:
    async def price_lines(conn: Any, asks: list[LineAsk], **kw: Any) -> list[LineCost]:
        raise error("invented")

    monkeypatch.setattr(tariff, "price_lines", price_lines)
    with pytest.raises(error):
        await tariff.build(Conn(_grid()), partner_id="p", currency="USD", on=ON)
    assert sentry_events == []


@pytest.mark.asyncio
async def test_a_tariff_without_errors_skips_nothing_and_sends_no_event(
    wired: dict[str, Any],  # noqa: F811
    sentry_events: list[str],
) -> None:
    out = await tariff.build(Conn(_grid()), partner_id="p", currency="USD", on=ON)
    assert _sources(out) == ["tour-a", "tour-b", "tour-c"]
    assert (out["skipped"], out["skipped_plans"], sentry_events) == (0, [], [])
    assert tariff.agency_view(out)["skipped"] == 0


@pytest.mark.asyncio
async def test_an_open_ended_row_never_reaches_the_agency_as_9999(
    wired: dict[str, Any],  # noqa: F811
    sentry_events: list[str],
) -> None:
    rows = [_row(PLAN_A, "tour-a", 2, 2, valid_to=FOREVER), _row(PLAN_B, "tour-b", 2, 2)]
    out = await tariff.build(Conn(rows), partner_id="p", currency="USD", on=ON)

    assert out["items"][0]["valid_to"] == FOREVER  # the staff JSON keeps the stored date
    view = tariff.agency_view(out)
    assert [i["valid_to"] for i in view["items"]] == [None, date(2027, 3, 31)]
    body = Tariff.model_validate(view).model_dump_json()  # what GET /booking/b2b/v1/tariff sends
    assert "9999" not in body and '"valid_to":null' in body
    text = tariff.to_csv(out)
    assert "9999" not in text
    lines = list(csv.DictReader(io.StringIO(text)))
    assert [line["valid_to"] for line in lines] == [tariff.NO_END_DATE, "2027-03-31"]
    assert out["items"][0]["valid_to"] == FOREVER  # the views copy, never change the build's rows


def test_the_date_helpers_never_add_a_day_to_forever() -> None:
    assert end_bound(FOREVER) is None
    assert end_bound(date(2026, 12, 31)) == date(2027, 1, 1)
    assert is_open_ended(FOREVER) and not is_open_ended(date(2026, 12, 31)) and not is_open_ended(None)


def _audit_where(date_to: date, tz: str | None = None) -> list[tuple[str, Any]]:
    got: list[tuple[str, Any]] = []
    _record_filters(lambda fragment, value: got.append((fragment, value)), actor=None, entity_type=None,
                    entity_id=None, date_from=None, date_to=date_to, tz=tz)  # fmt: skip
    return got


def test_filter_audit_log_to_forever_has_no_upper_bound() -> None:
    assert _audit_where(FOREVER) == []
    assert _audit_where(FOREVER, tz="Asia/Ho_Chi_Minh") == []
    (fragment, value), = _audit_where(date(2026, 12, 30))  # fmt: skip
    assert fragment.startswith("l.created_at <") and value.date() == date(2026, 12, 31)


def test_filter_quote_and_hold_lists_to_forever_has_no_upper_bound() -> None:
    assert funnel_lists.period_args(None, FOREVER) == [None, None]
    assert funnel_lists.period_args(None, date(2026, 12, 30))[1].date() == date(2026, 12, 31)


def test_filter_trip_cases_created_to_forever_has_no_upper_bound() -> None:
    where, args = case_filter(created_to=FOREVER)
    assert "created_at <" not in where and args == []
    where, args = case_filter(created_to=date(2026, 12, 30))
    assert "tc.created_at < $1" in where and args[0].date() == date(2026, 12, 31)


class _ListConn:
    def __init__(self) -> None:
        self.args: list[tuple[str, tuple[Any, ...]]] = []

    async def fetchval(self, sql: str, *args: Any) -> int:
        self.args.append((sql, args))
        return 0

    async def fetch(self, sql: str, *args: Any) -> list[Any]:
        self.args.append((sql, args))
        return []


@pytest.mark.asyncio
async def test_filter_proposals_updated_to_forever_has_no_upper_bound() -> None:
    conn = _ListConn()
    await list_versions(conn, updated_to=FOREVER)  # type: ignore[arg-type]
    count_sql, count_args = conn.args[0]
    assert "updated_at <" not in count_sql and count_args == ()
    conn = _ListConn()
    await list_versions(conn, updated_to=date(2026, 12, 30))  # type: ignore[arg-type]
    count_sql, count_args = conn.args[0]
    assert "v.updated_at <" in count_sql and count_args[-1].date() == date(2026, 12, 31)
