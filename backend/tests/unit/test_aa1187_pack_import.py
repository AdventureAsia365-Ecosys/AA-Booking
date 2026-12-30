"""AA-1187 step 2, the supplier pack importer (:mod:`app.suppliers.pack_import`) without a database.

The service calls the importer makes are replaced by a small in-memory Booking (``tests/unit/pack_world.py``) whose
transactions restore it on rollback, so "a Check writes nothing" and "one refused row rolls back only itself" are
checked as behaviour. The real SQL and service rules run in
``tests/integration/test_aa1187_supplier_pack.py``. Invented supplier, hotel and service names only."""

from __future__ import annotations

import hashlib
from datetime import date
from typing import Any

import asyncpg
import pytest

from app.auth.staff import Staff
from app.errors import Invalid, Unavailable
from app.suppliers import pack_activation, pack_import
from app.suppliers import pack_sheet as ps
from app.suppliers import pack_template as pt
from app.suppliers import service as suppliers
from tests.unit.fakes import ScriptedConn
from tests.unit.pack_world import PackConn, World, install

MAKER = Staff("maker-1", None, "Maker", "contracting", True, "reviewer")
SUPPLIER = {
    "Company name": "Ember Ridge Travel",
    "Categories": "hotel, transport",
    "Country": "VN",
    "Website": "https://ember-ridge.example",
}
TERMS = {"Title": "Ember 2027", "Valid from": "2027-01-01", "Valid to": "2027-12-31", "Currency": "USD"}
TIERS = {**TERMS, "Cancellation tiers": "30:0, 7:50, 0:100"}


def _hotel(code: str, room: str, *, aa: str | None = None, name: str | None = "Cloudline Lodge", **kw: Any) -> tuple:
    # Hotel code, AA hotel code, Hotel name, Place, Country, Star, Style, Address, Lat, Lon, Check-in, Check-out,
    # Preferred, Not a duplicate because, Room type, Max occupancy, Bed types, Supplier room name
    return (
        code,
        aa,
        name,
        kw.get("place", "Hoi An"),
        None,
        4,
        None,
        None,
        None,
        None,
        "14:00",
        "12:00",
        kw.get("preferred", "yes"),
        kw.get("reason"),
        room,
        2,
        None,
        kw.get("alias"),
    )


HOTELS = [_hotel("ERT-01", "Deluxe", alias="Deluxe Garden"), ("ERT-01", *[None] * 13, "Suite", 3, None, None)]
SERVICES = [("AIRPORT", "transport", "Airport pick-up", "vehicle", "Hoi An", None, None, 60, None, None)]
# Hotel code, Room type, Service code, Season, Valid from, Valid to, Meal plan, Pax min, Pax max, Net, Published,
# Commission %, Pax type, Age min, Age max, Currency
RATES = [
    ("ERT-01", "Deluxe Garden", None, "All year", None, None, "BB", None, None, "55"),  # by the supplier's alias
    ("ERT-01", "Suite", None, "All year", None, None, "BB", None, None, "80"),
    (None, None, "AIRPORT", None, None, None, None, 1, 3, "20"),
]


def _pack(**kw: Any) -> bytes:
    args: dict[str, Any] = {
        "supplier": SUPPLIER,
        "hotels": HOTELS,
        "services": SERVICES,
        "rates": RATES,
        "terms": TERMS,
    }
    args.update(kw)
    return pt.build_workbook(None, **args)


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    w = World()
    install(monkeypatch, w)
    return w


async def _run(w: World, data: bytes, *, dry_run: bool = False, filename: str | None = "ember-pack.xlsx") -> Any:
    conn = PackConn(w)
    out = await pack_import.import_pack(conn, MAKER, data, dry_run=dry_run, filename=filename)  # type: ignore[arg-type]
    return out, conn


async def _refused(w: World, data: bytes, *, dry_run: bool = False) -> list[tuple[str, int | None, Any, str]]:
    before = w.snapshot()
    with pytest.raises(Invalid) as err:
        await _run(w, data, dry_run=dry_run)
    assert err.value.code == "supplier_pack_invalid"
    assert w.snapshot() == before  # nothing was written
    return [(e["sheet"], e["row"], e["column"], e["code"]) for e in err.value.extra["errors"]]


def _actions(out: dict[str, Any]) -> list[tuple[str, str, str]]:
    return [(r["kind"], r["item"], r["action"]) for r in out["results"]]


# ── Check, then Import ────────────────────────────────────────────────────────

pytestmark = pytest.mark.asyncio


async def test_a_check_runs_the_whole_import_and_writes_nothing(world: World) -> None:
    before = world.snapshot()
    out, conn = await _run(world, _pack(), dry_run=True)
    assert world.snapshot() == before and conn.outcome[-1] == ("rollback", 0)
    assert out["dry_run"] is True
    assert out["supplier"] == {
        "id": None,
        "code": None,
        "company_name": "Ember Ridge Travel",
        "status": "pending",
        "action": "created",
    }
    assert out["counts"] == {"hotel_created": 1, "room_type_added": 2, "service_created": 1, "supplier_created": 1}
    assert all(r["code"] is None for r in out["results"])  # a code a Check took from a sequence is not the import's
    assert out["contract"]["id"] is None and out["contract"]["action"] == "created" and out["rates"] == 3


async def test_import_creates_the_pending_supplier_its_records_and_a_draft(world: World) -> None:
    data = _pack(terms=TIERS)
    out, conn = await _run(world, data)
    assert conn.outcome[-1] == ("commit", 0)
    [supplier] = world.suppliers.values()
    assert (supplier["status"], supplier["created_by"], supplier["country_code"]) == ("pending", "maker-1", "VN")
    assert supplier.get("payment_terms") is None and supplier["website"] == "https://ember-ridge.example"
    assert out["supplier"]["code"] == supplier["code"] and out["supplier"]["action"] == "created"
    [hotel] = world.hotels.values()
    assert hotel["status"] == "inactive" and hotel["data"]["destination_id"] == "dest-hoi-an"
    assert hotel["data"]["country_code"] == "VN" and hotel["data"]["star_rating"] == 4
    # The run created the hotel, so the pending supplier may be its preferred DMC; its own code is on the link.
    assert world.links[(hotel["id"], supplier["id"])] == {"supplier_hotel_code": "ERT-01", "is_preferred": True}
    assert sorted(r["name"] for r in world.rooms.values()) == ["Deluxe", "Suite"]
    assert [(a["alias"], a["supplier_id"]) for a in world.aliases] == [("Deluxe Garden", supplier["id"])]
    [service] = world.services.values()
    assert (service["service_type"], service["unit"], service["status"]) == ("transfer", "vehicle", "inactive")
    [contract] = world.contracts.values()
    assert contract["status"] == "draft" and contract["has_terms"] is True
    assert contract["terms"]["cancellation_tiers"][0] == {"min_days": 30, "fee_pct": "0"}
    assert sorted(str(r["net_amount"]) for r in world.rates.values()) == ["20", "55", "80"]
    assert not any({"sheet", "row", "unit"} & set(r) for r in world.rates.values())
    assert world.imports[contract["id"]] == {
        "supplier_id": supplier["id"],
        "previous": None,
        "rows": 3,
        "by": "maker-1",
        "sha": hashlib.sha256(data).hexdigest(),
        "file_name": "ember-pack.xlsx",
    }
    assert out["contract"] == {
        "id": contract["id"],
        "action": "created",
        "terms": True,
        "title": "Ember 2027",
        "reference": None,
        "valid_from": date(2027, 1, 1),
        "valid_to": date(2027, 12, 31),
        "currency": "USD",
        "status": "draft",
    }
    assert out["notes"] == [] and out["skipped_example_rows"] == [] and out["ignored_sheets"] == []
    assert all(r["code"] for r in out["results"] if r["kind"] in ("supplier", "hotel", "service"))


async def test_the_same_file_twice_gives_the_same_state(world: World) -> None:
    first, _ = await _run(world, _pack(terms=TIERS))
    state = world.counts()
    [cid] = world.contracts
    second, _ = await _run(world, _pack(terms=TIERS), filename="  ember-pack-v2.xlsx ")
    assert world.counts() == state  # nothing duplicated: the draft's rates were replaced by the same rates
    assert second["supplier"]["action"] == "unchanged" and second["supplier"]["code"] == first["supplier"]["code"]
    assert second["counts"] == {
        "hotel_matched": 1,
        "room_type_matched": 2,
        "service_matched": 1,
        "supplier_unchanged": 1,
    }
    assert second["contract"]["action"] == "replaced" and second["contract"]["id"] == cid
    assert world.imports[cid]["file_name"] == "ember-pack-v2.xlsx"  # the draft's import record is this file's
    assert len(world.aliases) == 1  # the supplier's room name is added once


async def test_a_pending_supplier_takes_the_files_values_an_empty_label_clears(world: World) -> None:
    await _run(world, _pack())
    edited = {k: v for k, v in SUPPLIER.items() if k != "Website"} | {"Contact email": "desk@ember-ridge.example"}
    out, _ = await _run(world, _pack(supplier=edited))
    [supplier] = world.suppliers.values()
    assert out["supplier"]["action"] == "updated"
    assert supplier["website"] is None and supplier["contact_email"] == "desk@ember-ridge.example"


async def test_a_terms_sheet_without_tiers_clears_the_drafts_terms(world: World) -> None:
    await _run(world, _pack(terms=TIERS))
    [cid] = world.contracts
    assert world.contracts[cid]["has_terms"] is True
    out, _ = await _run(world, _pack())
    assert world.contracts[cid]["has_terms"] is False and world.contracts[cid]["terms"] == {}
    assert out["contract"]["terms"] is False


async def test_a_pack_without_rates_or_terms_makes_no_contract(world: World) -> None:
    out, _ = await _run(world, _pack(rates=[], terms={}))
    assert out["contract"] is None and out["rates"] == 0 and world.contracts == {}
    assert out["counts"]["supplier_created"] == 1


# ── An active supplier ────────────────────────────────────────────────────────


async def test_an_active_supplier_is_never_changed_and_links_a_hotel_by_its_aa_code(world: World) -> None:
    sup = world.add_supplier(company_name="Ember Ridge Travel", categories=["hotel"], website=None)
    shared = world.add_hotel("Harbour Lantern Inn", rooms=("Deluxe",))
    other = world.add_supplier(company_name="Quiet Fern Tours")
    world.links[(shared["id"], other["id"])] = {"supplier_hotel_code": "QF-9", "is_preferred": True}
    hotels = [
        _hotel("ERT-07", "Deluxe", aa=shared["code"], name=None),
        ("ERT-07", *[None] * 13, "Suite", 2, None, None),
    ]
    rates_ = [
        ("ERT-07", "Deluxe", None, None, None, None, "BB", None, None, "60"),
        ("ERT-07", "Suite", None, None, None, None, "BB", None, None, "90"),
    ]
    supplier = {**SUPPLIER, "Supplier code": sup["code"]}
    out, _ = await _run(world, _pack(supplier=supplier, hotels=hotels, services=[], rates=rates_))
    assert world.suppliers[sup["id"]]["website"] is None  # untouched
    assert out["supplier"] == {
        "id": sup["id"],
        "code": sup["code"],
        "company_name": "Ember Ridge Travel",
        "status": "active",
        "action": "unchanged",
    }
    assert ("hotel", f"ERT-07 {shared['name']}", "linked") in _actions(out)
    # An active supplier may take the preferred flag: the other DMC's flag moves (the hotel master's rule).
    assert world.links[(shared["id"], sup["id"])] == {"supplier_hotel_code": "ERT-07", "is_preferred": True}
    [differ, waiting] = out["notes"]
    assert differ.startswith(f"Supplier {sup['code']} is active") and "categories" in differ and "website" in differ
    assert waiting.startswith("1 room type(s) or service(s)")  # the new Suite waits for its activation


async def test_an_inactive_supplier_is_refused(world: World) -> None:
    world.add_supplier(company_name="Ember Ridge Travel", status="inactive")
    assert await _refused(world, _pack()) == [(ps.SUPPLIER, 2, "Company name", "supplier_inactive")]


async def test_an_unknown_supplier_code_names_its_label(world: World) -> None:
    refused = await _refused(world, _pack(supplier={**SUPPLIER, "Supplier code": "SUP-999999"}))
    assert refused == [(ps.SUPPLIER, 1, "Supplier code", "supplier_not_found")]


async def test_a_code_that_names_another_company_is_refused(world: World) -> None:
    other = world.add_supplier(company_name="Quiet Fern Tours", status="pending")
    refused = await _refused(world, _pack(supplier={**SUPPLIER, "Supplier code": other["code"]}))
    assert refused == [(ps.SUPPLIER, 1, "Supplier code", "supplier_name_mismatch")]
    assert world.suppliers[other["id"]]["company_name"] == "Quiet Fern Tours"


async def test_a_code_of_the_sister_company_in_another_country_is_refused(world: World) -> None:
    sister = world.add_supplier(company_name="Ember Ridge Travel Co., Ltd", country_code="LA", status="pending")
    pack = _pack(supplier={**SUPPLIER, "Supplier code": sister["code"]})
    out, _ = await _run(world, pack, dry_run=True)
    assert out["supplier"]["code"] == sister["code"]  # nobody else has the name: the country is a change
    world.add_supplier(company_name="Ember Ridge Travel")
    assert await _refused(world, pack) == [(ps.SUPPLIER, 1, "Supplier code", "supplier_name_mismatch")]


async def test_a_published_contract_is_never_replaced(world: World) -> None:
    sup = world.add_supplier(company_name="Ember Ridge Travel")
    world.add_contract(sup, "published")
    refused = await _refused(world, _pack())
    assert (ps.TERMS, 1, "Title", "contract_not_draft") in refused
    # The rates could not go anywhere; the hotel and service rows were still checked (and rolled back).
    assert {r[3] for r in refused} == {"contract_not_draft"}


async def test_an_expired_contract_is_refused_on_a_check_too(world: World) -> None:
    sup = world.add_supplier(company_name="Ember Ridge Travel")
    world.add_contract(sup, "expired")
    assert await _refused(world, _pack(), dry_run=True) == [(ps.TERMS, 1, "Title", "contract_not_draft")]


# ── The pending supplier and another DMC's preferred flag ────────────────────


async def test_a_pending_supplier_never_takes_another_dmcs_preferred_flag(world: World) -> None:
    shared = world.add_hotel("Harbour Lantern Inn", rooms=("Deluxe",))
    other = world.add_supplier(company_name="Quiet Fern Tours")
    world.links[(shared["id"], other["id"])] = {"supplier_hotel_code": "QF-9", "is_preferred": True}
    hotels = [_hotel("ERT-07", "Deluxe", aa=shared["code"], name=None)]
    rates_ = [("ERT-07", "Deluxe", None, None, None, None, "BB", None, None, "60")]
    out, _ = await _run(world, _pack(hotels=hotels, services=[], rates=rates_))
    [sup] = [s for s in world.suppliers.values() if s["status"] == "pending"]
    assert world.links[(shared["id"], sup["id"])] == {"supplier_hotel_code": "ERT-07", "is_preferred": False}
    assert world.links[(shared["id"], other["id"])]["is_preferred"] is True  # the live flag stays
    assert out["notes"] and out["notes"][0].startswith("ERT-07: Preferred is not set while supplier SUP-")
    assert out["notes"] == [n for n in out["notes"] if "pending activation" in n]  # no waiting note while pending
    # Again with the supplier's code changed on the link: the link takes the code, never the flag.
    renamed = [_hotel("ert-7b", "Deluxe", aa=shared["code"], name=None)]
    again, _ = await _run(
        world,
        _pack(
            hotels=renamed, services=[], rates=[("ERT-7B", "Deluxe", None, None, None, None, "BB", None, None, "60")]
        ),
    )
    assert world.links[(shared["id"], sup["id"])] == {"supplier_hotel_code": "ERT-7B", "is_preferred": False}
    assert ("hotel", f"ERT-7B {shared['name']}", "matched") in _actions(again)
    assert any(n.startswith("ERT-7B: Preferred is not set") for n in again["notes"])


async def test_a_hotel_the_supplier_already_sells_is_matched_by_its_own_code(world: World) -> None:
    sup = world.add_supplier(company_name="Ember Ridge Travel")
    known = world.add_hotel("Harbour Lantern Inn", rooms=("Deluxe",))
    world.links[(known["id"], sup["id"])] = {"supplier_hotel_code": "ERT-01", "is_preferred": False}
    hotels = [_hotel("ERT-01", "Deluxe", preferred="no")]
    rates_ = [("ERT-01", "Deluxe", None, None, None, None, "BB", None, None, "60")]
    out, _ = await _run(world, _pack(hotels=hotels, services=[], rates=rates_))
    assert ("hotel", f"ERT-01 {known['name']}", "matched") in _actions(out)
    assert len(world.hotels) == 1 and not any("ERT-01" in n for n in out["notes"])  # its facts are never changed
    assert world.links[(known["id"], sup["id"])] == {"supplier_hotel_code": "ERT-01", "is_preferred": False}
    # An active supplier's link takes the file's preferred flag.
    await _run(world, _pack(hotels=[_hotel("ERT-01", "Deluxe", preferred="yes")], services=[], rates=rates_))
    assert world.links[(known["id"], sup["id"])] == {"supplier_hotel_code": "ERT-01", "is_preferred": True}


# ── Row refusals: every problem by sheet, row and column, nothing written ────


async def test_refused_rows_are_named_and_the_next_rows_are_still_checked(world: World) -> None:
    world.near_hotels.add("Cloudline Lodge")
    other = world.add_supplier(company_name="Quiet Fern Tours")
    foreign = world.add_service(other, "Boat transfer", "group")
    services = [*SERVICES, (foreign["code"], None, None, None, None, None, None, None, None, None)]
    rates_ = [
        *RATES,
        (None, None, "NOPE", None, None, None, None, 1, 3, "20"),
        (None, None, "AIRPORT", None, None, None, None, 4, 6, "30", None, None, None, None, None, "EUR"),
    ]
    refused = await _refused(world, _pack(services=services, rates=rates_))
    assert refused == [
        (ps.HOTELS, 2, "Hotel code", "hotel_possible_duplicate"),
        (ps.SERVICES, 3, "Service code", "service_other_supplier"),
        (ps.RATES, 2, "Hotel code", "unknown_item"),  # its hotel was refused above
        (ps.RATES, 3, "Hotel code", "unknown_item"),
        (ps.RATES, 5, "Service code", "unknown_item"),
        (ps.RATES, 6, "Currency", "currency_mismatch"),
    ]


async def test_a_near_hotel_with_a_reason_is_created(world: World) -> None:
    world.near_hotels.add("Cloudline Lodge")
    hotels = [_hotel("ERT-01", "Deluxe", alias="Deluxe Garden", reason="another street, same owner"), *HOTELS[1:]]
    out, _ = await _run(world, _pack(hotels=hotels))
    [hotel] = world.hotels.values()
    assert hotel["data"]["not_duplicate_reason"] == "another street, same owner"
    assert out["counts"]["hotel_created"] == 1


async def test_places_and_countries(world: World) -> None:
    unknown_place = await _refused(world, _pack(supplier={**SUPPLIER, "Place": "Nowhere Bay"}))
    assert unknown_place == [(ps.SUPPLIER, None, None, "unknown_place")]
    unknown_country = await _refused(world, _pack(supplier={**SUPPLIER, "Country": "Atlantis"}))
    assert unknown_country == [(ps.SUPPLIER, 4, "Country", "unknown_country")]
    # A country by name, and a place whose country fills an empty Country cell.
    named = {**SUPPLIER, "Country": "Viet Nam", "Place": "Hoi An"}
    await _run(world, _pack(supplier=named, rates=[], terms={}))
    [sup] = world.suppliers.values()
    assert (sup["country_code"], sup["destination_id"]) == ("VN", "dest-hoi-an")
    no_country = {k: v for k, v in SUPPLIER.items() if k != "Country"} | {
        "Company name": "Lotus Bend",
        "Place": "Hoi An",
    }
    await _run(world, _pack(supplier=no_country, rates=[], terms={}))
    assert {s["country_code"] for s in world.suppliers.values()} == {"VN"}


async def test_a_refusal_of_the_supplier_names_the_label_it_is_about(world: World) -> None:
    world.fail["create_supplier"] = Invalid("invalid_contact_email", "not an e-mail address")
    refused = await _refused(world, _pack(supplier={**SUPPLIER, "Contact email": "nobody"}))
    assert refused == [(ps.SUPPLIER, 12, "Contact email", "invalid_contact_email")]
    world.fail["create_supplier"] = Invalid("something_else", "no label for this one")
    assert await _refused(world, _pack()) == [(ps.SUPPLIER, None, None, "something_else")]
    # A pending supplier's update is refused the same way (a re-import of a pending supplier).
    del world.fail["create_supplier"]
    await _run(world, _pack(rates=[], terms={}))
    world.fail["update_supplier"] = Invalid("invalid_website", "not a web address")
    assert await _refused(world, _pack(rates=[], terms={})) == [(ps.SUPPLIER, 6, "Website", "invalid_website")]


async def test_supplier_sheet_payment_terms_go_on_the_contract(world: World) -> None:
    """AA-1362 (bk-086): payment terms live on the contract; the Supplier sheet's columns fill a Terms sheet that sets
    no payment term, never the supplier profile."""
    supplier = {**SUPPLIER, "Payment basis": "deposit_balance", "Deposit %": "30", "Payment due days": 14}
    out, _ = await _run(world, _pack(supplier=supplier, terms=TIERS))
    [sup] = world.suppliers.values()
    assert sup.get("payment_terms") is None
    [contract] = world.contracts.values()
    terms = contract["terms"]
    assert (terms["deposit_pct"], terms["deposit_due_days"], terms["balance_due_days_before"]) == ("30", 0, 14)
    assert any("Supplier sheet's payment terms were written" in n for n in out["notes"])


async def test_the_terms_sheet_wins_and_no_contract_keeps_no_terms(world: World) -> None:
    supplier = {**SUPPLIER, "Payment basis": "after_service", "Payment due days": 30}
    await _run(world, _pack(supplier=supplier, terms={**TERMS, "Credit days after": 7}))
    [contract] = world.contracts.values()
    assert contract["terms"]["credit_days_after"] == 7
    world.contracts.clear()
    out, _ = await _run(world, _pack(supplier=supplier, rates=[], terms={}))
    assert out["contract"] is None and any("fill the Terms sheet" in n for n in out["notes"])


async def test_a_supplier_sheet_basis_not_offered_by_an_administrator_is_refused(world: World) -> None:
    """Review S305: the import checks the basis against the administrator's active choices, like the profile did."""
    supplier = {**SUPPLIER, "Payment basis": "barter_club"}  # never added
    refused = await _refused(world, _pack(supplier=supplier))
    assert [(r[0], r[2], r[3]) for r in refused] == [(ps.SUPPLIER, "Payment basis", "invalid_payment_terms")]
    world.bases.discard("after_service")  # retired by an administrator: no longer offered, no longer accepted
    retired = {**SUPPLIER, "Payment basis": "after_service", "Payment due days": 30}
    refused = await _refused(world, _pack(supplier=retired, terms=TIERS))
    assert [(r[0], r[2], r[3]) for r in refused] == [(ps.SUPPLIER, "Payment basis", "invalid_payment_terms")]


async def test_an_administrator_added_basis_with_no_contract_mapping_asks_for_the_terms_sheet(world: World) -> None:
    world.bases.add("barter_club")  # an administrator added it; no contract field maps it
    supplier = {**SUPPLIER, "Payment basis": "barter_club", "Payment method": "transfer", "Payment note": "net 30"}
    out, _ = await _run(world, _pack(supplier=supplier, terms=TIERS))
    [contract] = world.contracts.values()
    assert not any(contract["terms"].get(k) for k in ("deposit_pct", "balance_due_days_before", "credit_days_after"))
    assert any("barter_club has no contract payment fields" in n for n in out["notes"])
    assert any("Payment method and Payment note are not stored" in n for n in out["notes"])


async def test_a_rate_check_error_stops_the_import_before_any_rate(world: World) -> None:
    world.findings = [
        {"severity": "error", "row": 3, "code": "rate_overlap", "message": "two rates overlap"},
        {"severity": "warning", "row": 2, "code": "rate_jump", "message": "a big change"},
    ]
    assert await _refused(world, _pack()) == [(ps.RATES, 3, None, "rate_overlap")]


async def test_a_db_refusal_becomes_a_problem_and_a_503_stops_the_run(world: World) -> None:
    world.fail["create_rate"] = asyncpg.CheckViolationError("new row violates check constraint\nDETAIL: more")
    refused = await _refused(world, _pack())
    assert refused == [(ps.RATES, n, None, "refused") for n in (2, 3, 4)]
    world.fail = {"create_hotel": Unavailable("catalog_unavailable", "try again later")}
    before = world.snapshot()
    with pytest.raises(Unavailable):
        await _run(world, _pack())
    assert world.snapshot() == before


async def test_a_parse_problem_is_a_422_before_any_read(world: World) -> None:
    conn = PackConn(world)
    with pytest.raises(Invalid) as err:
        await pack_import.import_pack(conn, MAKER, _pack(supplier={"Company name": "Ember"}), dry_run=True)  # type: ignore[arg-type]
    assert err.value.code == "supplier_pack_invalid" and conn.outcome == []
    assert err.value.extra["errors"][0]["code"] == "required"


# ── Services ──────────────────────────────────────────────────────────────────


async def test_services_by_code_by_key_and_a_new_unit_is_a_new_service(world: World) -> None:
    sup = world.add_supplier(company_name="Ember Ridge Travel")
    boat = world.add_service(sup, "Boat transfer", "group")
    airport = world.add_service(sup, "Airport pick-up", "person")
    services = [(boat["code"].lower(), None, None, None, None, None, None, None, None, None)]
    # A rate may name an SVC- code of the supplier that is not on the Services sheet.
    rates_ = [
        (None, None, boat["code"], None, None, None, None, 1, 3, "20"),
        (None, None, airport["code"], None, None, None, None, 1, 3, "25"),
    ]
    out, _ = await _run(world, _pack(hotels=[], services=services, rates=rates_))
    assert ("service", f"{boat['code']} Boat transfer", "matched") in _actions(out)
    assert {r["service_id"] for r in world.rates.values()} == {boat["id"], airport["id"]}
    refused = await _refused(world, _pack(hotels=[], rates=[]))  # Airport pick-up per vehicle: per person today
    assert refused == [(ps.SERVICES, 2, "Service code", "unit_differs")]


async def test_an_inactive_service_of_an_active_supplier_is_counted_as_waiting(world: World) -> None:
    sup = world.add_supplier(company_name="Ember Ridge Travel")
    world.add_service(sup, "Airport pick-up", "vehicle", status="inactive")
    out, _ = await _run(world, _pack(hotels=[], rates=[RATES[2]]))
    assert out["counts"] == {"service_matched": 1, "supplier_unchanged": 1}
    assert out["notes"][-1].startswith("1 room type(s) or service(s) the rates price are inactive")


async def test_lists_shows_the_live_codes() -> None:
    conn = ScriptedConn()
    conn.on("FROM booking.countries WHERE active", [{"iso2": "LA", "name": "Laos"}, {"iso2": "VN", "name": "Viet Nam"}])
    conn.on(
        "FROM booking.supplier_profile_option",
        [
            {"kind": "terms_basis", "code": "prepayment"},
            {"kind": "terms_basis", "code": "barter_club"},  # active, but the import maps no contract field to it
            {"kind": "terms_method", "code": "transfer"},
        ],
    )
    out = await pack_import.lists(conn)  # type: ignore[arg-type]
    assert out["Country codes"] == ["LA", "VN"] and out["Country names"] == ["Laos", "Viet Nam"]
    assert out["Payment basis"] == ["prepayment"] and out["Payment method"] == ["transfer"]
    assert out["Categories"] == list(suppliers.CATEGORIES) and "transfer" in out["Service types"]


# ── The maker rules of the activation (pack_activation, service.activation) ──


def _activation_conn(creators: list[str], waiting: dict[str, int] | None = None) -> ScriptedConn:
    conn = ScriptedConn()
    conn.on("SELECT created_by FROM booking.hotels", [{"created_by": c} for c in creators])
    conn.on("SELECT (SELECT count(*) FROM booking.hotels h", waiting or {"hotels": 1, "services": 1})
    conn.on("UPDATE booking.hotels SET status = 'active'", [{"id": "htl-1", "code": "HTL-000001", "name": "Inn"}])
    conn.on("UPDATE booking.services SET status = 'active'", [])
    return conn


PENDING = {
    "id": "00000000-0000-4000-8000-000000000001",
    "code": "SUP-000001",
    "status": "pending",
    "created_by": "creator-1",
    "writers": ["creator-1", "editor-2"],
}


async def test_the_records_creators_are_makers_of_a_pending_suppliers_activation() -> None:
    conn = _activation_conn(["editor-2", "maker-1"])
    own = suppliers.supplier_makers(PENDING)
    assert await pack_activation.makers(conn, PENDING, own) == ["creator-1", "editor-2", "maker-1"]  # type: ignore[arg-type]
    assert await pack_activation.waiting(conn, PENDING, own) == {"hotels": 1, "services": 1}  # type: ignore[arg-type]
    [(_, makers)] = conn.sql("FROM booking.hotels h WHERE h.supplier_id")
    assert makers == ["creator-1", "editor-2", "maker-1"]
    active = {**PENDING, "status": "active"}
    assert await pack_activation.makers(conn, active, own) == own  # type: ignore[arg-type]


async def test_activation_takes_the_waiting_records_live_with_one_audit_row_each(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows: list[dict[str, Any]] = []

    async def record(_c: Any, **kw: Any) -> None:
        rows.append(kw)

    monkeypatch.setattr(pack_activation.audit, "record", record)
    conn = _activation_conn([])
    checker = Staff("checker-9", None, "Checker", "admin", True, "reviewer")
    moved = await pack_activation.activate_with(conn, checker, PENDING, "active", ["maker-1"])  # type: ignore[arg-type]
    assert moved == {"hotels": 1, "services": 0}
    [row] = rows
    assert (row["action"], row["entity_id"], row["actor_ref"]) == ("hotel.activated", "htl-1", "checker-9")
    assert row["after"] == {"status": "active", "with_supplier": "SUP-000001"}
    [args] = conn.sql("UPDATE booking.hotels SET status = 'active'")
    assert args == (PENDING["id"], ["maker-1"], "checker-9")


async def test_the_importer_cannot_activate_the_supplier_it_filled(monkeypatch: pytest.MonkeyPatch) -> None:
    async def no(*_: Any, **__: Any) -> bool:
        return False

    monkeypatch.setattr(suppliers.self_approval, "may_self_approve", no)
    importer = Staff("maker-1", None, "Maker", "admin", True, "reviewer")
    conn = _activation_conn(["maker-1"])
    answer = await suppliers.activation(conn, importer, PENDING)  # type: ignore[arg-type]
    assert answer == {"allowed": False, "self_approval": False, "blockers": ["maker_checker"]}
    second = Staff("checker-9", None, "Checker", "admin", True, "reviewer")
    assert (await suppliers.activation(conn, second, PENDING))["allowed"] is True  # type: ignore[arg-type]
