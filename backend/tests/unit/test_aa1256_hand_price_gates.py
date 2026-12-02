"""AA-1256 without a database: the workbook treats a tour quoted from its published hand price version like a tour with
components (the Sellable column, the Read me), and the Prices sheet takes an optional net cost per person (parsed,
checked, written to the draft version, compared on re-import). Invented tours and amounts only."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from app.b2b import hand_price
from app.catalog import cost_sheet, price_versions, sellable_gate
from app.catalog import price_import as pi
from app.pricing import engine
from tests.unit.fakes import SEED_ROUNDING
from tests.unit.test_aa1091_price_import import KEY, OTHER, TODAY, _book, _codes, _match_conn, _price


def test_the_quotable_condition_is_the_quote_s_rows() -> None:
    sql = hand_price.quotable_condition("$2")
    assert "{day}" not in sql and "r.valid_to >= $2" in sql
    assert "NOT EXISTS (SELECT 1 FROM booking.trip_plan_components" in sql
    assert "r.channel = 'b2b'" in sql and "v.status IN ('published', 'superseded')" in sql


def test_read_me_no_longer_says_components_only() -> None:
    text = " ".join(pi.README_LINES)
    assert "or a published price version" in text and "Net cost / person" in text
    assert pi.COLUMNS[pi.PRICES][-2:] == ("Net cost / person", "Net currency")
    assert "Price per person" not in pi.REQUIRED[pi.PRICES]


def _sellable_conn(*, hand: bool) -> Any:
    rows = [
        {"id": "p-1", "source_id": KEY, "sellable": False, "hand_quotable": hand},
        {"id": "p-2", "source_id": OTHER, "sellable": False, "hand_quotable": False},
    ]
    return (
        _match_conn()
        .on("SELECT p.id::text AS id, p.source_id, p.sellable, (NOT EXISTS", rows)
        .on("FROM booking.trip_plan_components WHERE trip_plan_id = ANY", [])
    )


@pytest.mark.asyncio
async def test_sellable_column_accepts_a_hand_priced_tour() -> None:
    sheets = pi.Sheets(tours=[{"_row": 2, "tour_key": KEY, "sellable": True}])
    conn = _sellable_conn(hand=True)
    plans = await pi.match(conn, sheets, TODAY)
    assert sheets.problems == [] and plans[KEY].hand_quotable and plans[KEY].sellable_after is True
    assert conn.sql("AS hand_quotable")[0][1] == TODAY  # the day the published row must still be valid on

    refused = pi.Sheets(tours=[{"_row": 2, "tour_key": KEY, "sellable": True}])
    await pi.match(_sellable_conn(hand=False), refused, TODAY)
    [problem] = refused.problems
    assert (problem.code, problem.column, problem.message) == ("no_components", "Sellable", sellable_gate.NO_BASIS)


@pytest.mark.asyncio
async def test_a_hand_priced_tour_out_of_the_catalog_is_still_refused() -> None:
    sheets = pi.Sheets(tours=[{"_row": 2, "tour_key": OTHER, "sellable": True}])  # OTHER is not in v_tour
    conn = _match_conn().on(
        "SELECT p.id::text AS id, p.source_id, p.sellable, (NOT EXISTS",
        [{"id": "p-2", "source_id": OTHER, "sellable": False, "hand_quotable": True}],
    )
    await pi.match(conn, sheets, TODAY)
    assert [p.code for p in sheets.problems] == ["not_in_catalog"]


def test_parse_reads_the_net_cost_columns() -> None:
    data = _book(
        {
            "Prices": [
                ["Tour key", "Valid from", "Valid to", "Pax min", "Net cost / person", "Net currency", "Currency"],
                [KEY, "2027-04-01", "2027-10-31", 2, "320", "vnd", "usd"],
                [KEY, "2027-04-01", "2027-10-31", 3, None, None, "usd"],  # neither a price nor a net cost
            ]
        }
    )
    sheets = pi.parse(data)
    assert sheets.problems == []
    net = sheets.prices[0]
    assert (net["amount"], net["net_amount"], net["net_currency"]) == (None, D("320"), "VND")
    pi.check_shapes(sheets, TODAY)
    assert _codes(sheets) == {("Prices", 3, "Price per person", "required")}


def test_check_shapes_on_net_rows() -> None:
    sheets = pi.Sheets(
        prices=[
            _price(amount=None, net_amount=D("300")),
            _price(_row=3, amount=None, net_amount=D("0"), pax_min=9),
            _price(_row=4, amount=None, net_amount=D("280"), pax_min=2),  # overlaps row 2 (pax 1+ open band)
        ]
    )
    pi.check_shapes(sheets, TODAY)
    assert _codes(sheets) == {
        ("Prices", 3, "Net cost / person", "invalid_value"),
        ("Prices", 4, "Valid from", "overlapping_prices"),
    }


def test_check_nets_needs_a_rule_and_an_fx_rate() -> None:
    found: list[tuple[Any, ...]] = []
    rows = [
        _price(channel="b2b", currency="USD", amount=None, net_amount=D("300")),  # USD: no FX needed
        _price(_row=3, channel="b2b", currency="USD", net_amount=D("7000000"), net_currency="VND"),
        _price(_row=4, channel="fixed_departure", currency="USD", net_amount=D("300")),
        _price(_row=5, channel="b2b", currency="USD", net_amount=D("10"), net_currency="THB"),
        _price(_row=6, channel="b2b", currency="USD"),  # no net cost: nothing to check
    ]
    pricing = cost_sheet.Pricing(TODAY, {engine.Channel.B2B: object()}, {"THB": object()})  # type: ignore[dict-item]
    pi.check_nets(rows, pricing, lambda *a: found.append(a), pi.PRICES)
    assert [(a[1]["_row"], a[2], a[3]) for a in found] == [
        (3, "Net currency", "fx_rate_missing"),
        (4, "Net cost / person", "pricing_rule_missing"),
    ]


def test_net_rows_reach_the_draft_and_the_dry_run() -> None:
    net = _price(channel="b2b", currency="USD", pax_min=1, amount=None, net_amount=D("300"))
    row = pi.draft_row(net)
    assert (row["amount"], row["net_amount"], row["net_currency"]) == (None, D("300"), "USD")
    vnd = pi.draft_row({**net, "net_currency": "VND"})
    assert (vnd["net_amount"], vnd["net_currency"]) == (D("300"), "VND")
    assert "net_amount" not in pi.draft_row(_price(channel="b2b", currency="USD", pax_min=1))  # plain: as before
    dry = pi.hand_row(net, D("0.25"), SEED_ROUNDING)
    assert dry["rrp_amount"] is None and dry["amount"] is None  # priced when the draft is written


def test_re_importing_the_same_net_is_unchanged() -> None:
    base = {
        "channel": "b2b",
        "season": None,
        "valid_from": TODAY,
        "valid_to": TODAY + timedelta(days=30),
        "pax_min": 2,
        "pax_max": 2,
        "currency": "USD",
        "child_amount": None,
        "infant_amount": None,
        "single_supplement_amount": None,
    }
    stored = {**base, "amount": "412.00", "net_amount": "300.00", "net_currency": "USD", "overridden": False}
    from_file = {**base, "amount": None, "net_amount": D("300"), "net_currency": "USD"}
    assert price_versions._row_key(stored) == price_versions._row_key(from_file)
    typed = {**stored, "amount": "450.00", "overridden": True}  # a price typed over the net is compared too
    assert price_versions._row_key(typed) == price_versions._row_key({**from_file, "amount": D("450")})
    assert price_versions._row_key(typed) != price_versions._row_key(from_file)
    plain = {**base, "amount": "400.00", "net_amount": None, "net_currency": None, "overridden": False}
    assert price_versions._row_key(plain) == price_versions._row_key({**base, "amount": D("400")})
