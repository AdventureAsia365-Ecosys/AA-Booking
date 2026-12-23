"""A price, rate or season without an end date (``app.dates.FOREVER`` = date.max): the day after it never overflows and
never makes two ranges look adjacent, in every module that turns an inclusive end into the next day. End to end:
``tests/integration/test_open_end_tariff.py``. Invented names only."""

from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal as D
from typing import Any

import pytest

from app.b2b import dmc_choice, tariff
from app.catalog import cost_sheet, package_sheet, price_versions
from app.dates import FOREVER, day_after, follows
from app.errors import Invalid
from app.pricing import seasons, seasons_admin
from app.supply import rate_checks
from tests.unit.test_aa1030_tariff import ON, PLAN_A, Conn, _row, wired  # noqa: F401 — fixture used by name
from tests.unit.test_aa1091_seasons_admin import CAL, MAKER, _range, calendar, db

HIGH = seasons.Calendar(id="cal-1", fixed=(seasons.Span(date(2026, 12, 1), date(2027, 2, 1), "high"),))


def test_the_day_after_an_end_saturates() -> None:
    assert day_after(date(2027, 2, 28)) == date(2027, 3, 1)
    assert day_after(date(9999, 12, 30)) == FOREVER
    assert day_after(FOREVER) == FOREVER == date.max


@pytest.mark.parametrize(
    ("end", "start", "adjacent"),
    [
        (date(2027, 1, 31), date(2027, 2, 1), True),
        (date(2027, 1, 31), date(2027, 2, 2), False),
        (date(2027, 1, 31), date(2027, 1, 31), False),
        (date(9999, 12, 30), date.max, True),
        (date.max, date(2027, 2, 1), False),
        (date.max, date.max, False),  # the saturated day is not a neighbour
    ],
)
def test_nothing_follows_a_range_without_an_end(end: date, start: date, adjacent: bool) -> None:
    assert follows(end, start) is adjacent


def _wire(monkeypatch: pytest.MonkeyPatch, refs: tuple[str, ...]) -> None:
    async def for_plans(conn: Any, plan_ids: Any) -> dict[str, seasons.Calendar]:
        return dict.fromkeys(plan_ids, HIGH)

    async def offer(conn: Any, partner_id: Any, plan_ids: Any, on: Any) -> dict[str, Any]:
        options = [dmc_choice.Option(ref, f"sup-{ref}", "", ref, ref == refs[0]) for ref in refs]
        choice = type("Choice", (), {"chosen": f"sup-{refs[0]}"})() if refs else None
        return {PLAN_A: (choice, options)} if refs else {}

    monkeypatch.setattr(seasons, "for_plans", for_plans)
    monkeypatch.setattr(dmc_choice, "offer", offer)


@pytest.mark.asyncio
@pytest.mark.parametrize("refs", [(), ("one", "two")])
async def test_the_tariff_prices_a_row_without_an_end_date(
    wired: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    refs: tuple[str, ...],
) -> None:
    """With a season calendar, and with two DMC options of the same matrix row: the first option's last entry has no
    end and the second option's first entry comes after it, so the join compares them."""
    _wire(monkeypatch, refs)
    rows = [_row(PLAN_A, "tour-a", 2, 2, valid_to=FOREVER)]
    out = await tariff.build(Conn(rows), partner_id="p", currency="USD", on=ON)
    dates = [("low", ON, date(2026, 11, 30)), ("high", date(2026, 12, 1), date(2027, 1, 31)),
             ("low", date(2027, 2, 1), FOREVER)]  # fmt: skip
    got = [(i["price_option_ref"], i["season"], i["valid_from"], i["valid_to"]) for i in out["items"]]
    assert got == [(ref, *d) for ref in (refs or (None,)) for d in dates]
    assert out["unpriced"] == []
    lines = list(csv.DictReader(io.StringIO(tariff.to_csv(out))))
    assert [r["valid_to"] for r in lines[:3]] == ["2026-11-30", "2027-01-31", tariff.NO_END_DATE]  # AA-1477


def test_tariff_entries_join_up_to_no_end_and_never_past_it() -> None:
    def entry(start: date, end: date) -> tuple[int, dict[str, Any]]:
        return 1, {"valid_from": start, "valid_to": end, "reason": "x"}

    first, last = entry(ON, date(2026, 12, 31)), entry(date(2027, 1, 1), FOREVER)
    (joined,) = tariff._joined([first, last], ("reason",))
    assert (joined["valid_from"], joined["valid_to"]) == (ON, FOREVER)
    assert len(tariff._joined([last, first], ("reason",))) == 2
    assert len(tariff._joined([last, entry(FOREVER, FOREVER)], ("reason",))) == 2


def test_cost_sheet_windows_and_rows_without_an_end() -> None:
    spans = [cost_sheet.Span("svc", date(2026, 1, 1), date(2026, 12, 31)),
             cost_sheet.Span("svc", date(2027, 1, 1), FOREVER)]  # fmt: skip
    part = cost_sheet.Part(2, None, "svc")  # day 2: the cuts move one day back
    wins = cost_sheet.windows(ON, [part], spans, HIGH)
    assert [(w.start, w.end) for w in wins] == [
        (date(2025, 12, 31), date(2026, 11, 30)),
        (date(2026, 12, 1), date(2026, 12, 30)),
        (date(2026, 12, 31), date(2027, 1, 31)),
        (date(2027, 2, 1), FOREVER),
    ]
    cell = cost_sheet.Cell()
    cell.add(D("10"), "USD", None)
    rows, unpriced = cost_sheet.net_rows(wins, [[cell]] * 4, {"USD": D("1")}, bands=((2, 2),))
    assert unpriced == 0 and [(r.valid_from, r.valid_to) for r in rows] == [(date(2025, 12, 31), FOREVER)]


def test_a_computed_row_without_an_end_starts_after_an_ended_hand_row() -> None:
    key = {"channel": "b2b", "currency": "USD", "pax_min": 2, "pax_max": 2}
    row = {**key, "valid_from": date(2026, 1, 1), "valid_to": FOREVER}
    ended = {**key, "valid_from": date(2026, 1, 1), "valid_to": date(2026, 6, 30)}
    fitted = cost_sheet.fit(row, [ended], ON)
    assert fitted is not None and (fitted["valid_from"], fitted["valid_to"]) == (date(2026, 7, 1), FOREVER)
    assert cost_sheet.fit(row, [{**ended, "valid_to": FOREVER}], ON) is None  # a hand row without an end wins


def test_package_entries_merge_up_to_no_end_and_never_past_it() -> None:
    def entry(start: date, end: date) -> package_sheet.Entry:
        row = cost_sheet.NetRow(start, end, 2, 2, D("90"), "USD", None, False, None, "low")
        return package_sheet.Entry(row, None, None)

    first, last = entry(date(2026, 1, 1), date(2026, 12, 31)), entry(date(2027, 1, 1), FOREVER)
    assert first.same(last)
    assert not last.same(first)
    assert not last.same(entry(FOREVER, FOREVER))


def test_price_version_dates_typed_as_no_end_never_overflow() -> None:
    body = {"travel_from": date(2027, 1, 1), "travel_to": FOREVER, "sale_from": None, "sale_to": FOREVER,
            "label": "Invented"}  # fmt: skip
    facts = price_versions._window(body, "01-01")
    assert (facts["travel_to"], facts["sale_to"]) == (FOREVER, FOREVER)  # then refused as too long by the policy
    base = {"channel": "b2b", "currency": "USD", "pax_min": 2, "pax_max": 2, "amount": D("1")}
    rows = [{**base, "valid_from": date(2027, 1, 1), "valid_to": FOREVER},
            {**base, "valid_from": date(2028, 1, 1), "valid_to": FOREVER}]  # fmt: skip
    assert price_versions._merge_pieces(rows) == rows


@pytest.mark.asyncio
async def test_a_season_range_typed_as_no_end_is_refused_not_an_error() -> None:
    with pytest.raises(Invalid) as err:
        await seasons_admin.propose_range(db(cal=calendar()), MAKER, CAL, _range(date_to=FOREVER))
    assert err.value.code == "range_too_long"


@pytest.mark.parametrize("contract_end", [None, FOREVER, date(2027, 12, 31)])
def test_a_contract_season_without_an_end_leaves_no_gap_after_it(contract_end: date | None) -> None:
    ranges = [{"name": "Green", "date_from": date(2027, 1, 1), "date_to": date(2027, 5, 31)},
              {"name": "Gold", "date_from": date(2027, 7, 1), "date_to": FOREVER}]  # fmt: skip
    found = rate_checks.season_findings(ranges, date(2027, 1, 1), contract_end)
    assert [f["code"] for f in found] == ["season_gap"]  # June only
    assert "2027-06-01" in found[0]["message"] and "2027-06-30" in found[0]["message"]
