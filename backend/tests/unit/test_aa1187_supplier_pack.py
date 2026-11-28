"""AA-1187 step 2 without a database: the supplier pack workbook (template, parser, upload safety), the one example-row
rule every Booking importer shares, and the pack routes' upload checks. Invented supplier, hotel and service names."""

from __future__ import annotations

import io
from datetime import date, time
from decimal import Decimal as D
from typing import Any

import pytest
from openpyxl import Workbook, load_workbook

from app.catalog import price_import
from app.errors import Invalid
from app.suppliers import pack_activation
from app.suppliers import pack_sheet as ps
from app.suppliers import pack_template as pt
from app.supply import activity_import
from app.supply import rate_sheet as rs
from app.supply.rate_sheet_cells import clean_cell, is_example_row, skip_row

SUPPLIER = {"Company name": "Ember Ridge Travel", "Categories": "hotel, transport", "Country": "VN"}
TERMS = {"Title": "Ember 2027", "Valid from": "2027-01-01", "Valid to": "2027-12-31", "Currency": "USD"}
# Hotel code, AA hotel code, Hotel name, Place, Country, Star, Style, Address, Lat, Lon, Check-in, Check-out, Preferred,
# Not a duplicate because, Room type, Max occupancy, Bed types, Supplier room name
HOTEL_ROWS = [
    ("ert-01", None, "Cloudline Lodge", "Hoi An", "VN", 4, None, None, None, None, "14:00", "12:00", "yes", None,
     "Deluxe", 2, "double, twin", "Deluxe Garden"),
    ("ERT-01", None, None, None, None, None, None, None, None, None, None, None, None, None, "Suite", 3, None, None),
]  # fmt: skip
SERVICE_ROWS = [("airport", "transport", "Airport pick-up", "vehicle", "Hoi An", None, None, 60, "Water; Driver", None)]
# Hotel code, Room type, Service code, Season, Valid from, Valid to, Meal plan, Pax min, Pax max, Net, ...
RATE_ROWS = [
    ("ERT-01", "Deluxe", None, "All year", None, None, "BB", None, None, "55"),
    (None, None, "AIRPORT", None, None, None, None, 1, 3, "20"),
]


def _pack(**kw: Any) -> bytes:
    args: dict[str, Any] = {"supplier": SUPPLIER, "hotels": HOTEL_ROWS, "services": SERVICE_ROWS, "rates": RATE_ROWS,
                            "terms": TERMS}  # fmt: skip
    args.update(kw)
    return pt.build_workbook(None, **args)


def _codes(pack: ps.Pack) -> set[tuple[str, int | None, str]]:
    return {(p.sheet, p.row, p.code) for p in pack.problems}


def _edit(data: bytes, sheet: str, cell: str, value: Any, *, text: bool = False) -> bytes:
    wb = load_workbook(io.BytesIO(data))
    wb[sheet][cell] = value
    if text:  # a text cell that merely starts with "=" (not a formula)
        wb[sheet][cell].data_type = "s"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ── The shared rules ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("row", "example"),
    [
        (("EXAMPLE-1", "Lodge"), True),
        ((None, "  EXAMPLE supplier", 3), True),
        (("SYNTHETIC Trail 1",), False),  # the Dev E2E maker's real rows carry this mark: never skipped
        (("Example Lodge",), False),  # a real name in title case is never a marker
        (("EXAMPLES",), False),
        (("HTL-000001", "EXAMPLE"), False),  # only the first filled cell counts
        ((None, None), False),
    ],
)
def test_example_row_rule(row: tuple[Any, ...], example: bool) -> None:
    assert is_example_row(row) is example
    assert skip_row(row) is (example or all(v is None for v in row))


def test_clean_cell_drops_invisible_characters_and_refuses_formula_text() -> None:
    assert clean_cell("  Cloud\x07line​  Lodge\n") == "Cloud line Lodge"
    assert clean_cell("‮\t") is None
    assert clean_cell("+84 000 000 001") == "+84 000 000 001"  # a phone keeps its plus
    assert clean_cell(12) == 12 and clean_cell(date(2027, 1, 1)) == date(2027, 1, 1)
    with pytest.raises(ValueError, match="formula"):
        clean_cell("=HYPERLINK(1)")


def test_every_importer_skips_example_rows() -> None:
    contract = {"Title": "Ember 2027", "Valid from": "2027-01-01", "Currency": "USD"}
    sheet = rs.parse(rs.build_workbook(contract, [("EXAMPLE", "Deluxe", None, None, None, None, None, None, "1")]))
    assert {p.code for p in sheet.problems} == {"no_rates"} and sheet.rows == []
    wb = Workbook()
    wb.active.title = "Contract"
    wb["Contract"].append(["Title", "Ember 2027"])
    acts = wb.create_sheet("Activities")
    acts.append(list(activity_import.COLUMNS))
    acts.append(["EXAMPLE walk", "Hoi An"])
    buf = io.BytesIO()
    wb.save(buf)
    assert activity_import.parse(buf.getvalue()).rows == []
    data = _edit(price_import.build_workbook(), price_import.TOURS, "A2", "EXAMPLE-TOUR")
    sheets = price_import.parse(data)
    assert sheets.tours == [] and not [p for p in sheets.problems if p.row == 2]


# ── Template ──────────────────────────────────────────────────────────────────


def test_template_has_the_five_sheets_no_example_data_and_the_live_lists() -> None:
    data = pt.build_workbook({"Categories": ["hotel", "dmc"], "Country codes": ["VN", "LA"]})
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames == [ps.README, ps.SUPPLIER, ps.HOTELS, ps.SERVICES, ps.RATES, ps.TERMS, ps.LISTS]
    assert [c.value for c in wb[ps.HOTELS][1]] == list(ps.HOTEL_COLUMNS)
    assert [c.value for c in wb[ps.SERVICES][1]] == list(ps.SERVICE_COLUMNS)
    assert [c.value for c in wb[ps.RATES][1]] == list(ps.RATE_COLUMNS)
    for name in (ps.HOTELS, ps.SERVICES, ps.RATES):
        assert wb[name].max_row == 1  # headers only
    assert all(row[1] is None for row in wb[ps.SUPPLIER].iter_rows(values_only=True))  # no value filled in
    assert [r for r in wb[ps.LISTS].iter_rows(values_only=True)][:3] == [
        ("Categories", "Country codes"),
        ("hotel", "VN"),
        ("dmc", "LA"),
    ]
    pack = ps.parse(data)
    assert {(p.sheet, p.code) for p in pack.problems} == {(ps.SUPPLIER, "required")}  # company name, categories
    assert pack.ignored_sheets == [] and pack.contract == {} and pack.terms is None


# ── Parsing ───────────────────────────────────────────────────────────────────


def test_parse_reads_every_sheet() -> None:
    terms = {**TERMS, "Cancellation tiers": "30:0, 7:50, 0:100", "Deposit %": "30", "Deposit due days": 7}
    pack = ps.parse(_pack(terms=terms))
    assert pack.problems == []
    assert pack.supplier["company_name"] == "Ember Ridge Travel"
    assert pack.supplier["categories"] == ["hotel", "transport"]
    [hotel] = pack.hotels
    assert (hotel.code, hotel.name, hotel.place, hotel.preferred) == ("ERT-01", "Cloudline Lodge", "Hoi An", True)
    assert hotel.facts == {"star_rating": 4, "check_in_time": time(14), "check_out_time": time(12)}
    assert [(r.name, r.values.get("max_occupancy"), r.alias) for r in hotel.rooms] == [
        ("Deluxe", 2, "Deluxe Garden"),
        ("Suite", 3, None),
    ]
    assert hotel.rooms[0].values["bed_types"] == ["double", "twin"]
    [service] = pack.services
    assert service.ref == "AIRPORT"
    assert service.values == {"service_type": "transfer", "unit": "vehicle", "title": "Airport pick-up",
                              "duration_minutes": 60, "inclusions": ["Water", "Driver"]}  # fmt: skip
    assert [(r.row, r.hotel_code, r.room_type, r.service_code) for r in pack.rates] == [
        (2, "ERT-01", "Deluxe", None),
        (3, None, None, "AIRPORT"),
    ]
    assert pack.rates[0].values == {"season": "All year", "meal_plan": "BB", "net_amount": D("55")}
    assert pack.contract["title"] == "Ember 2027" and pack.contract["valid_from"] == date(2027, 1, 1)
    assert pack.terms == {
        "cancellation_tiers": [
            {"min_days": 30, "fee_pct": "0"},
            {"min_days": 7, "fee_pct": "50"},
            {"min_days": 0, "fee_pct": "100"},
        ],
        "deposit_pct": D("30"),
        "deposit_due_days": 7,
    }


def test_a_pack_without_rates_or_terms_has_no_contract() -> None:
    pack = ps.parse(_pack(rates=[], terms={}))
    assert pack.problems == [] and pack.contract == {} and pack.terms is None


def test_bank_details_are_refused_anywhere() -> None:
    data = _edit(_pack(), ps.SUPPLIER, "A30", "IBAN")
    data = _edit(data, ps.SUPPLIER, "B30", "an account")
    data = _edit(data, ps.HOTELS, "S1", "Bank account number")
    data = _edit(data, ps.RATES, "R1", "SWIFT")
    pack = ps.parse(data)
    refused = {(p.sheet, p.row) for p in pack.problems if p.code == "bank_detail_refused"}
    assert refused == {(ps.SUPPLIER, 30), (ps.HOTELS, 1), (ps.RATES, 1)}
    assert not any(p.code == "unknown_field" for p in pack.problems)  # refused, not also "unknown"


def test_unknown_labels_formula_text_and_example_rows() -> None:
    data = _edit(_pack(), ps.SUPPLIER, "A30", "Contact e-mail")
    data = _edit(data, ps.HOTELS, "C2", "=cmd|' /C calc'!A0", text=True)
    data = _edit(data, ps.SERVICES, "C2", '=UPPER("never run")')  # a real formula: read values only, never run
    data = _edit(data, ps.SERVICES, "A3", "EXAMPLE-SVC")
    data = _edit(data, ps.SERVICES, "B3", "nonsense")
    pack = ps.parse(data)
    assert (ps.SUPPLIER, 30, "unknown_field") in _codes(pack)
    assert (ps.HOTELS, 2, "formula_text") in _codes(pack)
    assert (ps.SERVICES, 2, "required") in _codes(pack)  # the formula cell has no stored value: it reads empty
    assert pack.examples == [{"sheet": ps.SERVICES, "row": 3}]  # skipped, never read
    assert len(pack.services) == 1


def test_rate_rows_name_one_target_and_their_own_columns() -> None:
    rows = [
        ("ERT-01", "Deluxe", "AIRPORT", None, None, None, None, None, None, "10"),
        (None, None, None, None, None, None, None, None, None, "10"),
        (None, None, "AIRPORT", None, None, None, "HB", None, None, "10"),
        ("ERT-01", "Deluxe", None, None, None, None, None, None, None, "10", None, None, "child", 2, 11),
        ("ERT-01", "Deluxe", None, None, None, None, None, None, None, None, "70"),
    ]
    pack = ps.parse(_pack(rates=rows))
    assert {(r, c) for _, r, c in _codes(pack)} >= {
        (2, "rate_target"),
        (3, "rate_target"),
        (4, "not_for_this_rate"),
        (6, "commission_pair"),
    }
    assert sum(1 for p in pack.problems if p.row == 5 and p.code == "not_for_this_rate") == 3
    assert all(p.sheet == ps.RATES for p in pack.problems)


def test_terms_problems_name_their_label() -> None:
    bad = {**TERMS, "Cancellation tiers": "30 days free", "Deposit %": "30"}
    pack = ps.parse(_pack(terms=bad))
    found = {(p.column, p.code) for p in pack.problems}
    assert ("Cancellation tiers", "invalid_value") in found
    assert ("Deposit %", "deposit_pair") in found or (None, "deposit_pair") in found
    missing = ps.parse(_pack(terms={}))
    assert (ps.TERMS, "required") in {(p.sheet, p.code) for p in missing.problems}  # rates need a contract


def test_hotel_and_service_rows_are_consistent() -> None:
    hotels = [*HOTEL_ROWS, ("ERT-01", None, "Another Name", None, None, None, None, None, None, None, None, None, None,
                            None, "Deluxe", None, None, None)]  # fmt: skip
    services = [*SERVICE_ROWS, ("AIRPORT", "guide", "Guide", "day"), ("CITY", None, "City walk", "person")]
    pack = ps.parse(_pack(hotels=hotels, services=services))
    found = _codes(pack)
    assert (ps.HOTELS, 4, "conflicting_hotel") in found
    assert (ps.HOTELS, 4, "duplicate_room_type") in found
    assert (ps.SERVICES, 3, "duplicate_service") in found
    assert (ps.SERVICES, 4, "required") in found  # a new service needs its type


def test_too_many_rows_is_one_422() -> None:
    with pytest.raises(Invalid) as err:
        ps.parse(_pack(), max_rows=3)
    assert err.value.code == "supplier_pack_too_many_rows"


def test_a_far_away_cell_never_makes_the_reader_pad_the_sheet() -> None:
    # One cell at the last column of a near row: read inside twice the known columns, the pack still parses.
    wide = _edit(_pack(), ps.RATES, "XFD2", "stray")
    pack = ps.parse(wide, max_rows=50)
    assert not pack.problems and len(pack.rates) == 2
    # One cell at the last row and column (a 5 KB file): refused at twice the policy rows, before any padding.
    for cell in ("XFD1048576", "A1048576"):
        with pytest.raises(Invalid) as err:
            ps.parse(_edit(_pack(), ps.RATES, cell, "stray"), max_rows=50)
        assert err.value.code == "supplier_pack_too_many_rows" and "101 rows" in err.value.message
    # The label / value sheets read two columns, so a far cell there is ignored too.
    assert not ps.parse(_edit(_pack(), ps.SUPPLIER, "XFD3", "stray"), max_rows=50).problems


def test_not_a_workbook_is_refused() -> None:
    with pytest.raises(Invalid) as err:
        ps.parse(b"PK not really")
    assert err.value.code == "rate_sheet_not_xlsx"


@pytest.mark.asyncio
async def test_activation_takes_nothing_along_unless_pending_to_active() -> None:
    supplier = {"id": "00000000-0000-4000-8000-000000000001", "code": "SUP-000001", "status": "active"}
    assert await pack_activation.waiting(None, supplier, ["maker"]) == {"hotels": 0, "services": 0}  # type: ignore[arg-type]
    pending = {**supplier, "status": "pending"}
    for target, makers in (("inactive", ["maker"]), ("active", [])):
        moved = await pack_activation.activate_with(None, None, pending, target, makers)  # type: ignore[arg-type]
        assert moved == {"hotels": 0, "services": 0}


# ── Routes ────────────────────────────────────────────────────────────────────


def _client() -> Any:
    from fastapi.testclient import TestClient

    from app.auth.staff import Staff, current_staff
    from app.main import create_app
    from app.settings import Settings
    from tests.unit.fakes import ScriptedConn
    from tests.unit.test_pricing_api import ScriptedDatabase

    app = create_app(Settings(database_url=None, environment="test"), ScriptedDatabase(ScriptedConn()))
    app.dependency_overrides[current_staff] = lambda: Staff("9", None, "C", "contracting", True, "reviewer")
    return TestClient(app)


def test_upload_route_refuses_bad_base64_before_any_read() -> None:
    with _client() as client:
        res = client.post("/booking/supplier-packs?dry_run=true", json={"data_base64": "not base64!"})
        too_big = client.post("/booking/supplier-packs", json={"data_base64": "A" * 3_000_000})
    assert res.status_code == 422 and res.json()["detail"] == "rate_sheet_not_xlsx"
    assert too_big.status_code == 422
