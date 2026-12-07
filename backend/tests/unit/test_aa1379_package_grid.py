"""AA-1379 without a database: the DMC package grid (one tour per row) is split into package rate rows, every problem
names its grid row and cell, an unpriced prefilled row is skipped, the same tour twice for overlapping dates is
refused, and the per-DMC workbook carries the group sizes in force, a currency dropdown and the DMC's tours. Invented
tour keys and names only."""

from __future__ import annotations

import io
from datetime import date
from decimal import Decimal as D
from typing import Any

import pytest
from openpyxl import load_workbook

from app.errors import Invalid
from app.supply import package_grid_export as export
from app.supply import rate_sheet as rs
from app.supply import rate_sheet_grid as grid

BANDS = ((1, 1), (2, 2), (3, 3), (4, 4), (5, 7), (8, 10), (11, None))  # the Dev policy price_pax_bands
CONTRACT = {"Title": "Package prices 2027", "Valid from": "2027-01-01", "Valid to": "2027-12-31", "Currency": "USD"}
NETS = (1500, 900, 800, 700, 650, 600, 550)


def _row(key: str | None, nets: tuple[Any, ...] = NETS, *, valid: tuple[Any, Any] = (None, None), single: Any = 250,
         child: Any = 600, ages: tuple[Any, Any] = (2, 11), notes: Any = None) -> list[Any]:  # fmt: skip
    """A full grid row in the columns' order (lead, group sizes, tail)."""
    return [key, None, None, None, valid[0], valid[1], None, *nets, single, child, ages[0], ages[1], notes]


def _book(rows: list[list[Any]], tours: list[tuple[Any, ...]] | None = None, contract: dict[str, Any] | None = None):
    return export.build_workbook(bands=BANDS, contract=contract or CONTRACT, tours=tours or [], rows=rows)


def _problems(sheet: rs.Sheet) -> list[tuple[Any, ...]]:
    return [(p.sheet, p.row, p.column, p.code) for p in sheet.problems]


def test_band_headers_round_trip() -> None:
    assert [grid.band_header(b) for b in BANDS] == [
        "Net 1 traveller", "Net 2 travellers", "Net 3 travellers", "Net 4 travellers", "Net 5-7 travellers",
        "Net 8-10 travellers", "Net 11+ travellers",
    ]  # fmt: skip
    assert all(grid.header_band(grid.band_header(b)) == b for b in BANDS)
    assert grid.header_band("net 5 – 7 pax") == (5, 7)
    assert grid.header_band("NET 12+ travellers") == (12, None)
    assert grid.header_band("Net") is None and grid.header_band("Single supplement") is None


def test_a_filled_row_splits_into_one_rate_per_cell_and_unpriced_rows_are_skipped() -> None:
    tours = [(f"INV-TOUR-{n}", None, f"Invented tour {n}", "Not priced yet") for n in range(40)]  # prefilled, empty
    sheet = rs.parse(_book([_row("inv-filled-1", notes="twin share")], tours=tours))
    assert _problems(sheet) == []
    assert sheet.ignored_sheets == []  # Read me, Tour list and Lists are the grid's own help
    rates = sheet.rows
    assert len(rates) == 9 and {r.sheet for r in rates} == {"Package grid"}
    assert {r.service_code for r in rates} == {"INV-FILLED-1"}  # tour keys match whatever their case
    adults = [r for r in rates if "pax_type" not in r.values]
    assert [(r.values["pax_min"], r.values["pax_max"], r.values["net_amount"]) for r in adults] == [
        (low, high, D(n)) for (low, high), n in zip(BANDS, NETS, strict=True)
    ]
    assert [r.column for r in adults][4] == "Net 5-7 travellers"
    single = next(r for r in rates if r.values.get("pax_type") == "single_supplement")
    child = next(r for r in rates if r.values.get("pax_type") == "child")
    assert (single.values["net_amount"], single.column) == (D(250), "Single supplement")
    assert (child.values["age_min"], child.values["age_max"], child.values["net_amount"]) == (2, 11, D(600))
    assert all(r.values["notes"] == "twin share" and r.row == 42 for r in rates)


def test_a_row_may_price_only_some_group_sizes() -> None:
    nets = (None, 900, None, None, None, None, None)
    sheet = rs.parse(_book([_row("INV-1", nets, single=None, child=None, ages=(None, None))]))
    assert _problems(sheet) == []
    assert [(r.values["pax_min"], r.values["pax_max"]) for r in sheet.rows] == [(2, 2)]


def test_every_problem_names_its_grid_row_and_cell() -> None:
    nets = (1500, 900, 800, 700, "abc", 600, 550)
    sheet = rs.parse(
        _book([
            _row("INV-1", nets),
            _row("INV-2", (None,) * 7, child=None, ages=(None, None)),  # a single supplement alone
            _row("INV-3", child=None, ages=(2, None)),  # ages without a child net
            _row("INV-4", ages=(12, 3)),  # child age max below min
            _row(None),  # no tour key
            _row("INV-5", valid=("someday", None)),
        ])
    )  # fmt: skip
    assert set(_problems(sheet)) == {
        ("Package grid", 2, "Net 5-7 travellers", "invalid_value"),
        ("Package grid", 3, "Net 1 traveller", "adult_net_required"),
        ("Package grid", 4, "Child net", "required"),
        ("Package grid", 5, "Child age max", "invalid_age_band"),
        ("Package grid", 6, "Tour key", "required"),
        ("Package grid", 7, "Valid from", "invalid_value"),
    }


def test_the_same_tour_twice_for_overlapping_dates_is_refused() -> None:
    rows = [
        _row("INV-1", valid=("2027-01-01", "2027-04-30")),
        _row("INV-1", valid=("2027-05-01", None)),  # empty Valid to = the contract's: no overlap with row 2
        _row("INV-1", valid=("2027-06-01", "2027-06-30")),  # inside row 3
        _row("INV-2"),
        _row("INV-2", valid=("2027-03-01", None)),  # empty dates = the whole contract: overlaps
    ]
    sheet = rs.parse(_book(rows))
    assert _problems(sheet) == [
        ("Package grid", 4, "Valid from", "tour_twice"),
        ("Package grid", 6, "Valid from", "tour_twice"),
    ]
    assert "row 3" in sheet.problems[0].message


def test_the_header_needs_the_tour_key_and_group_sizes_that_do_not_overlap() -> None:
    from openpyxl import Workbook

    def book(header: list[str]) -> bytes:
        wb = Workbook()
        wb.active.title = "Contract"
        for label, value in CONTRACT.items():
            wb.active.append([label, value])
        ws = wb.create_sheet("Package grid")
        ws.append(header)
        ws.append(["INV-1", 900, 800])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    assert ("Package grid", 1, "Tour key", "missing_column") in _problems(rs.parse(book(["SKU", "Net 2 travellers"])))
    clash = rs.parse(book(["Tour key", "Net 1-3 travellers", "Net 3-5 travellers"]))
    assert ("Package grid", 1, "Net 3-5 travellers", "invalid_band_column") in _problems(clash)
    none = rs.parse(book(["Tour key", "Notes", "Price"]))
    assert ("Package grid", 1, "Net 1 traveller", "missing_column") in _problems(none)


def test_an_older_file_imports_with_its_own_group_sizes() -> None:
    """The group size is read from each header, so a file made before a policy change still imports."""
    data = export.build_workbook(bands=((1, 2), (3, None)), contract=CONTRACT, rows=[
        ["INV-1", None, None, None, None, None, None, 1000, 700, None, None, None, None, None],
    ])  # fmt: skip
    sheet = rs.parse(data)
    assert _problems(sheet) == []
    assert [(r.values["pax_min"], r.values["pax_max"]) for r in sheet.rows] == [(1, 2), (3, None)]


def test_the_grid_rows_count_against_the_row_cap() -> None:
    rows = [_row(f"INV-{n}") for n in range(3)]  # 9 rates each
    with pytest.raises(Invalid) as exc:
        rs.parse(_book(rows), max_rows=20)
    assert exc.value.code == "rate_sheet_too_many_rows"
    assert len(rs.parse(_book(rows), max_rows=27).rows) == 27


def test_the_templates_own_help_sheets_are_never_listed_as_not_read() -> None:
    # AA-1382: every rate sheet template has a Read me and a Lists sheet; a Tour list is only the grid's help.
    assert grid.not_read(["Read me", "Notes", "Lists", "Tour list"], {"contract": "Contract"}) == ["Notes", "Tour list"]
    assert grid.not_read(["Read me", "Notes", "Lists"], {"package grid": "Package grid"}) == ["Notes"]


def test_the_workbook_has_the_dmc_tours_a_currency_dropdown_and_number_checks() -> None:
    tours = [("INV-1", "SKU-9", "Invented loop", "Hotels and services")]
    data = export.build_workbook(
        bands=BANDS,
        contract={"Title": "Package prices 2027", "Valid from": date(2027, 1, 1), "Currency": "THB"},
        tours=tours,
        tour_list=[{"source_id": "INV-1", "sku": "SKU-9", "title": "Invented loop", "country": "Vietnam"}],
        currencies=["USD", "THB", "VND"],
    )
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["Read me", "Contract", "Package grid", "Tour list", "Lists"]
    contract = {r[0]: r[1] for r in wb["Contract"].iter_rows(values_only=True)}
    assert (contract["Valid from"], contract["Currency"]) == ("2027-01-01", "THB")
    picks = wb["Contract"].data_validations.dataValidation
    assert [(p.type, p.formula1, str(p.sqref)) for p in picks] == [("list", "=Lists!$A$2:$A$4", "B5")]
    ws = wb["Package grid"]
    header = [c.value for c in ws[1]]
    assert header == list(grid.columns(BANDS)) and "Net 11+ travellers" in header
    assert [c.value for c in ws[2]][:4] == list(tours[0])
    kinds = {p.type for p in ws.data_validations.dataValidation}
    assert kinds == {"decimal", "whole", "date"}
    assert [c.value for c in wb["Lists"]["A"]] == ["Currency", "USD", "THB", "VND"]
    assert "1, 2, 3, 4, 5–7, 8–10, 11+" in wb["Read me"]["A4"].value
    # The prefilled workbook imports back with nothing to price: no rate, so the Check says so (nothing written).
    assert {p.code for p in rs.parse(data).problems} == {"no_rates"}


def test_the_price_source_today_column() -> None:
    def row(pkg: str | None, code: str | None, comps: bool) -> dict[str, Any]:
        return {
            "source_id": "INV-1",
            "package_supplier_id": pkg,
            "package_supplier_code": code,
            "has_components": comps,
        }

    assert export._tour_row(row("dmc", "SUP-1", True), None, "dmc")[3] == "This DMC's package"
    assert export._tour_row(row("other", "SUP-2", False), None, "dmc")[3] == "Package of SUP-2"
    assert export._tour_row(row(None, None, True), {"sku": "S", "title": "T"}, "dmc") == (
        "INV-1", "S", "T", "Hotels and services",
    )  # fmt: skip
    assert export._tour_row(row(None, None, False), None, "dmc")[3] == "Not priced yet"
