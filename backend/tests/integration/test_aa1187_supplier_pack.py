"""AA-1187 step 2 end to end on a real PostgreSQL (role ``booking``), the Done-when of the supplier pack:

- Check (dry run) lists what the pack does and writes nothing; Import creates the supplier pending, its hotel (with
  the supplier's own code on the DMC link), room types and alias, its service, a draft contract with its rates and
  structured terms, and the import record the publisher's review reads;
- the same file again changes nothing (no duplicate; the draft's rates are replaced by the same rates);
- a broken copy answers every problem by sheet and row, and nothing is written;
- the maker cannot activate; the second person's activation takes the pack's hotel and service live with the
  supplier, then the contract publishes;
- a pack for an active supplier links a hotel already in Booking by its AA code, never changes the supplier (a note
  says what differs), and refuses to replace a published contract.

Reuses the AA-973 fixtures (``admin``, ``client``). All supplier, hotel and service names are invented; the places are
the catalog stub's."""

from __future__ import annotations

import base64
from typing import Any

import asyncpg
import httpx
import pytest

from app.db import Database
from app.suppliers import pack_template
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client are used by name
    ADMIN,
    CHECKER,
    MAKER,
    PUBLISH,
    VALID_FROM,
    VALID_TO,
    _insert,
    _ok,
    _staff,
    admin,
    client,
)
from tests.staff_tokens import LocalCis, LocalM2M

FIXTURES = (admin, client)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Database]
SUPPLIER = {
    "Company name": "Ember Ridge Travel",
    "Categories": "hotel, transport",
    "Country": "VN",
    "Contact email": "desk@ember-ridge.example",
    "Payment basis": "prepayment",
}
TERMS = {
    "Title": "Ember 2027",
    "Valid from": VALID_FROM.isoformat(),
    "Valid to": VALID_TO.isoformat(),
    "Currency": "USD",
    "Cancellation tiers": "30:0, 7:50, 0:100",
    "Deposit %": "30",
    "Deposit due days": 7,
}
HOTELS = [
    (
        "ERT-01",
        None,
        "Cloudline Lodge",
        "Hoi An",
        None,
        4,
        None,
        None,
        None,
        None,
        "14:00",
        "12:00",
        "yes",
        None,
        "Deluxe",
        2,
        "double, twin",
        "Deluxe Garden",
    ),
    ("ERT-01", None, None, None, None, None, None, None, None, None, None, None, None, None, "Suite", 3, None, None),
]
SERVICES = [("AIRPORT", "transfer", "Airport pick-up", "vehicle", "Hoi An", None, None, 60, "Water; Driver", None)]
RATES = [
    ("ERT-01", "Deluxe Garden", None, None, None, None, "BB", None, None, "55"),  # by the supplier's alias
    ("ERT-01", "Suite", None, None, None, None, "BB", None, None, "80"),
    (None, None, "AIRPORT", None, None, None, None, 1, 3, "20"),
]
COUNTS = """
SELECT (SELECT count(*) FROM booking.suppliers)::int AS suppliers, (SELECT count(*) FROM booking.hotels)::int AS hotels,
       (SELECT count(*) FROM booking.hotel_room_types)::int AS rooms, (SELECT count(*) FROM booking.services)::int AS
       services, (SELECT count(*) FROM booking.supplier_contracts)::int AS contracts,
       (SELECT count(*) FROM booking.supplier_rates)::int AS rates, (SELECT count(*) FROM booking.audit_logs)::int AS
       audit
"""


IMPORT_ROW = (
    "SELECT file_sha256, rate_rows, imported_at FROM booking.rate_sheet_imports WHERE supplier_contract_id = $1::uuid"
)


def _upload(data: bytes) -> dict[str, Any]:
    return {"data_base64": base64.b64encode(data).decode(), "filename": "ember-ridge-pack.xlsx"}


def _pack(**kw: Any) -> bytes:
    args: dict[str, Any] = {
        "supplier": SUPPLIER,
        "hotels": HOTELS,
        "services": SERVICES,
        "rates": RATES,
        "terms": TERMS,
    }
    args.update(kw)
    return pack_template.build_workbook(None, **args)


async def _counts(admin: asyncpg.Connection) -> dict[str, int]:  # noqa: F811
    return dict(await admin.fetchrow(COUNTS))


async def test_check_then_import_reimport_and_two_person_activation(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
) -> None:
    c, cis, _, _ = client
    # AA-1451: an admin imports the pack, so the own-entry check is still the one that refuses its maker.
    maker, checker, contracting = _staff(cis, ADMIN), _staff(cis, CHECKER), _staff(cis, MAKER)
    template = await c.get("/supplier-packs/template", headers=maker)
    assert template.status_code == 200 and template.content[:2] == b"PK"
    pack = _upload(_pack())

    before = await _counts(admin)
    check = await _ok(await c.post("/supplier-packs?dry_run=true", json=pack, headers=maker))
    assert await _counts(admin) == before  # a Check writes nothing, audit rows included
    assert check["dry_run"] is True and check["supplier"]["action"] == "created" and check["supplier"]["code"] is None
    assert check["counts"] == {"hotel_created": 1, "room_type_added": 2, "service_created": 1, "supplier_created": 1}
    assert check["contract"]["action"] == "created" and check["contract"]["id"] is None and check["rates"] == 3

    done = await _ok(await c.post("/supplier-packs", json=pack, headers=maker))
    sup = done["supplier"]
    assert sup["status"] == "pending" and sup["code"].startswith("SUP-")
    hotel = await admin.fetchrow(
        "SELECT h.id::text AS id, h.status, h.star_rating, l.supplier_hotel_code, l.is_preferred FROM booking.hotels h"
        " JOIN booking.hotel_supplier_links l ON l.hotel_id = h.id WHERE h.supplier_id = $1::uuid",
        sup["id"],
    )
    assert dict(hotel) | {"id": None} == {
        "id": None,
        "status": "inactive",
        "star_rating": 4,
        "supplier_hotel_code": "ERT-01",
        "is_preferred": True,
    }
    rooms = await admin.fetch(
        "SELECT t.name, array_agg(a.alias) FILTER (WHERE a.alias IS NOT NULL) AS aliases"
        " FROM booking.hotel_room_types t LEFT JOIN booking.hotel_room_type_aliases a ON a.room_type_id = t.id"
        " WHERE t.hotel_id = $1::uuid"
        " GROUP BY t.name ORDER BY t.name",
        hotel["id"],
    )
    assert [(r["name"], r["aliases"]) for r in rooms] == [("Deluxe", ["Deluxe Garden"]), ("Suite", None)]
    service = await admin.fetchrow("SELECT status, unit FROM booking.services WHERE supplier_id = $1::uuid", sup["id"])
    assert dict(service) == {"status": "inactive", "unit": "vehicle"}
    k = done["contract"]["id"]
    assert done["contract"]["status"] == "draft" and done["rates"] == 3
    terms = await admin.fetchrow(
        "SELECT deposit_pct::text AS deposit, deposit_due_days FROM booking.supplier_contract_terms"
        " WHERE supplier_contract_id = $1::uuid",
        k,
    )
    assert dict(terms) == {"deposit": "30.00", "deposit_due_days": 7}
    assert (
        await admin.fetchval("SELECT rate_rows FROM booking.rate_sheet_imports WHERE supplier_contract_id = $1", k) == 3
    )

    # The same file again: nothing duplicated, the draft's rates replaced by the same three.
    imported = await _counts(admin)
    again = await _ok(await c.post("/supplier-packs", json=pack, headers=maker))
    assert again["supplier"]["action"] == "unchanged" and again["contract"] == {**again["contract"], "id": k}
    assert again["contract"]["action"] == "replaced"
    assert {r["action"] for r in again["results"] if r["kind"] != "supplier"} == {"matched"}
    after = await _counts(admin)
    assert {key: after[key] for key in after if key != "audit"} == {
        key: imported[key] for key in imported if key != "audit"
    }

    # A changed file replaces the draft's rates and its import record too (bk-077): the review reads this file.
    first = await admin.fetchrow(IMPORT_ROW, k)
    changed = _upload(_pack(rates=[RATES[0], RATES[2]]))
    assert (await _ok(await c.post("/supplier-packs", json=changed, headers=maker)))["rates"] == 2
    second = await admin.fetchrow(IMPORT_ROW, k)
    assert second["file_sha256"] != first["file_sha256"] and second["rate_rows"] == 2
    assert second["imported_at"] >= first["imported_at"]
    review = await _ok(await c.get(f"/contracts/{k}/review", headers=checker))
    assert review["import"]["rate_rows"] == 2 and review["import"]["file_sha256"] == second["file_sha256"]

    # Maker-checker: the maker never activates; the checker sees what goes live with the supplier and activates it.
    mine = await c.post(f"/suppliers/{sup['id']}/activate", headers=maker)
    assert mine.status_code == 403 and mine.json()["detail"] == "maker_checker"
    refused = await c.post(f"/suppliers/{sup['id']}/activate", headers=contracting)
    assert refused.status_code == 403 and refused.json()["detail"] == "forbidden"  # AA-1451: admin only
    seen = await _ok(await c.get(f"/suppliers/{sup['id']}", headers=checker))
    assert seen["actions"]["activate"]["with_records"] == {"hotels": 1, "services": 1}
    await _ok(await c.post(f"/suppliers/{sup['id']}/activate", headers=checker))
    live = await admin.fetchrow(
        "SELECT (SELECT status FROM booking.hotels WHERE supplier_id = $1::uuid) AS hotel,"
        " (SELECT status FROM booking.services WHERE supplier_id = $1::uuid) AS service",
        sup["id"],
    )
    assert dict(live) == {"hotel": "active", "service": "active"}
    publish = {"status": "published", "acknowledge_checks": True}
    blocked = await c.patch(f"/contracts/{k}", json=publish, headers=maker)
    assert blocked.status_code == 403
    await _ok(await c.patch(f"/contracts/{k}", json=publish, headers=checker))


async def test_a_broken_copy_lists_every_problem_and_writes_nothing(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
) -> None:
    c, cis, _, _ = client
    maker = _staff(cis, MAKER)
    services = [*SERVICES, ("CITY", "guide", "City walk", "day", "Nowhere Town")]
    rates = [
        *RATES,
        ("ERT-99", "Deluxe", None, None, None, None, "BB", None, None, "10"),
        ("ERT-01", "Penthouse", None, None, None, None, "BB", None, None, "10"),
    ]
    before = await _counts(admin)
    for dry in ("?dry_run=true", ""):
        res = await c.post(f"/supplier-packs{dry}", json=_upload(_pack(services=services, rates=rates)), headers=maker)
        assert res.status_code == 422 and res.json()["detail"] == "supplier_pack_invalid", res.text
        found = {(e["sheet"], e["row"], e["code"]) for e in res.json()["errors"]}
        assert found == {
            ("Services", 3, "unknown_place"),
            ("Rates", 5, "unknown_item"),
            ("Rates", 6, "unknown_item"),
        }
        assert await _counts(admin) == before
    only = pack_template.build_workbook(None, supplier={**SUPPLIER, "Payment basis": "no_such_basis"})
    res = await c.post("/supplier-packs?dry_run=true", json=_upload(only), headers=maker)
    assert res.status_code == 422  # the payment basis is checked against the admin's choices (bk-067)
    assert [(e["sheet"], e["column"]) for e in res.json()["errors"]] == [("Supplier", "Payment basis")]


async def test_active_supplier_links_an_existing_hotel_and_keeps_its_data(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
) -> None:
    c, cis, _, _ = client
    maker, boss = _staff(cis, MAKER), _staff(cis, ADMIN)
    sup = await _insert(
        admin,
        "suppliers",
        company_name="Harbour Lantern DMC",
        categories=["hotel", "transport"],
        country_code="VN",
        contact_email="old@harbour-lantern.example",
        created_by=ADMIN,
    )
    code = await admin.fetchval("SELECT code FROM booking.suppliers WHERE id = $1::uuid", sup)
    other = await _insert(
        admin, "suppliers", company_name="Quiet Bay DMC", categories=["hotel"], country_code="VN", created_by=ADMIN
    )
    hotel = await _ok(
        await c.post(
            "/hotels", json={"supplier_id": other, "name": "Saltmarsh Inn", "country_code": "VN"}, headers=boss
        ),
        201,
    )
    await _ok(await c.post(f"/hotels/{hotel['id']}/room-types", json={"name": "Garden Double"}, headers=boss), 201)
    supplier = {
        "Supplier code": code,
        "Company name": "Harbour Lantern DMC",
        "Categories": "hotel, transport",
        "Country": "VN",
        "Contact email": "new@harbour-lantern.example",
    }
    hotels = [
        (
            "HL-SALT",
            hotel["code"],
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            "Garden Double",
            None,
            None,
            "Double Garden View",
        )
    ]
    rates = [("HL-SALT", "Double Garden View", None, None, None, None, "BB", None, None, "40")]
    data = _pack(supplier=supplier, hotels=hotels, services=[], rates=rates)
    done = await _ok(await c.post("/supplier-packs", json=_upload(data), headers=maker))
    assert done["supplier"] == {**done["supplier"], "action": "unchanged", "status": "active", "code": code}
    assert any("contact_email" in n for n in done["notes"])
    assert await admin.fetchval("SELECT contact_email FROM booking.suppliers WHERE id = $1::uuid", sup) == (
        "old@harbour-lantern.example"
    )
    assert [r["action"] for r in done["results"] if r["kind"] in ("hotel", "room_type")] == ["linked", "matched"]
    assert await admin.fetchval("SELECT count(*) FROM booking.hotels") == 1  # linked, not created
    assert done["rates"] == 1
    await admin.execute(PUBLISH, done["contract"]["id"], CHECKER)
    res = await c.post("/supplier-packs?dry_run=true", json=_upload(data), headers=maker)
    assert res.status_code == 422
    assert [(e["sheet"], e["code"]) for e in res.json()["errors"]] == [("Terms", "contract_not_draft")]


async def test_reimport_into_an_active_supplier_accepts_inactive_records(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
) -> None:
    """The same file twice gives the same state for an active supplier too: a record that is still inactive (a maker
    without supplier.activate creates it so; here the hotel and service are set inactive after the first import) takes
    its draft rates again, and a note counts the records waiting for their activation."""
    c, cis, _, _ = client
    maker = _staff(cis, MAKER)
    sup = await _insert(
        admin, "suppliers", company_name="Ember Ridge Travel", categories=["hotel", "transport"], country_code="VN",
        created_by=ADMIN,
    )  # fmt: skip
    code = await admin.fetchval("SELECT code FROM booking.suppliers WHERE id = $1::uuid", sup)
    data = _upload(_pack(supplier={**SUPPLIER, "Supplier code": code}))
    first = await _ok(await c.post("/supplier-packs", json=data, headers=maker))
    assert first["supplier"]["status"] == "active" and first["rates"] == 3
    await admin.execute("UPDATE booking.hotels SET status = 'inactive' WHERE supplier_id = $1::uuid", sup)
    await admin.execute("UPDATE booking.services SET status = 'inactive' WHERE supplier_id = $1::uuid", sup)
    again = await _ok(await c.post("/supplier-packs", json=data, headers=maker))
    assert again["contract"]["action"] == "replaced" and again["rates"] == 3
    assert any(n.startswith("3 room type(s) or service(s)") for n in again["notes"]), again["notes"]


async def test_a_pending_supplier_never_takes_the_preferred_flag_of_a_shared_hotel(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
) -> None:
    c, cis, _, _ = client
    maker, boss = _staff(cis, MAKER), _staff(cis, ADMIN)
    incumbent = await _insert(
        admin, "suppliers", company_name="Quiet Bay DMC", categories=["hotel"], country_code="VN", created_by=ADMIN
    )
    hotel = await _ok(
        await c.post(
            "/hotels", json={"supplier_id": incumbent, "name": "Saltmarsh Inn", "country_code": "VN"}, headers=boss
        ),
        201,
    )
    await _ok(await c.post(f"/hotels/{hotel['id']}/room-types", json={"name": "Garden Double"}, headers=boss), 201)
    await admin.execute(
        "UPDATE booking.hotel_supplier_links SET is_preferred = true WHERE hotel_id = $1::uuid", hotel["id"]
    )
    row = ("ERT-SALT", hotel["code"], *([None] * 10), "yes", None, "Garden Double", None, None, None)
    rates = [("ERT-SALT", "Garden Double", None, None, None, None, "BB", None, None, "40")]
    for dry in ("?dry_run=true", ""):
        done = await _ok(
            await c.post(f"/supplier-packs{dry}", json=_upload(_pack(hotels=[row], rates=rates)), headers=maker)
        )
        assert any("ERT-SALT: Preferred is not set" in n for n in done["notes"]), done["notes"]
    links = await admin.fetch(
        "SELECT supplier_id::text AS supplier_id, is_preferred FROM booking.hotel_supplier_links"
        " WHERE hotel_id = $1::uuid ORDER BY is_preferred DESC",
        hotel["id"],
    )
    assert [(r["supplier_id"] == incumbent, r["is_preferred"]) for r in links] == [(True, True), (False, False)]


async def test_a_pack_into_someone_elses_pending_supplier_makes_its_importer_a_maker(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
) -> None:
    """A pack that changes none of a pending supplier's fields leaves bk-064 writers as they are; its importer still
    made the hotels and services that go live with the supplier: never its activator, and those records go live."""
    c, cis, _, _ = client
    # AA-1451: Product & operations entered the supplier and an admin imports the pack, so the importer is an
    # admin the own-entry check refuses; Product & operations itself activates nothing.
    maker, checker, contracting = _staff(cis, ADMIN), _staff(cis, CHECKER), _staff(cis, MAKER)
    sup = await _insert(
        admin, "suppliers", company_name="Ember Ridge Travel", categories=["hotel", "transport"], country_code="VN",
        contact_email="desk@ember-ridge.example", status="pending", created_by=MAKER,
    )  # fmt: skip
    code = await admin.fetchval("SELECT code FROM booking.suppliers WHERE id = $1::uuid", sup)
    supplier = {k: v for k, v in SUPPLIER.items() if k != "Payment basis"} | {"Supplier code": code}
    done = await _ok(await c.post("/supplier-packs", json=_upload(_pack(supplier=supplier)), headers=maker))
    assert done["supplier"]["action"] == "unchanged" and done["supplier"]["status"] == "pending"
    assert await admin.fetchval("SELECT writers FROM booking.suppliers WHERE id = $1::uuid", sup) == [MAKER]

    mine = await _ok(await c.get(f"/suppliers/{sup}", headers=maker))
    assert "maker_checker" in mine["actions"]["activate"]["blockers"]
    listed = await _ok(await c.get("/suppliers?status=pending&approvable=me", headers=maker))
    assert sup not in {s["id"] for s in listed["items"]}
    refused = await c.post(f"/suppliers/{sup}/activate", headers=maker)
    assert refused.status_code == 403 and refused.json()["detail"] == "maker_checker"
    entered = await c.post(f"/suppliers/{sup}/activate", headers=contracting)
    assert entered.status_code == 403 and entered.json()["detail"] == "forbidden"  # AA-1451: admin only

    seen = await _ok(await c.get(f"/suppliers/{sup}", headers=checker))
    assert seen["actions"]["activate"]["with_records"] == {"hotels": 1, "services": 1}
    await _ok(await c.post(f"/suppliers/{sup}/activate", headers=checker))
    live = await admin.fetchrow(
        "SELECT (SELECT status FROM booking.hotels WHERE supplier_id = $1::uuid) AS hotel,"
        " (SELECT status FROM booking.services WHERE supplier_id = $1::uuid) AS service,"
        " (SELECT owner_self_approved FROM booking.suppliers WHERE id = $1::uuid) AS flagged",
        sup,
    )
    assert dict(live) == {"hotel": "active", "service": "active", "flagged": False}
