"""AA-822 suppliers: route permissions and body validation (service stubbed), normalisation, and the catalog
place check failing closed on writes and soft on reads."""

from __future__ import annotations

from datetime import date
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app import catalog
from app.auth.staff import Staff, current_staff, get_pool
from app.errors import Invalid, Unavailable
from app.main import create_app
from app.settings import Settings
from app.suppliers import readiness, service
from tests.unit.fakes import ScriptedConn

ADMIN = Staff("a-1", None, "Admin", "admin", True, "admin")
SALES = Staff("u-1", None, "Sales One", "sales", True, "reviewer")
CONTRACTING = Staff("u-5", None, "Contracts", "contracting", True, "reviewer")
CONTENT = Staff("u-9", None, "Writer", "content_creator", True, "content")
SUPPLIER_ID = "11111111-1111-4111-8111-111111111111"


class Recorder:
    def __init__(self, result: Any = None) -> None:
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self.result = {"id": SUPPLIER_ID, "code": "SUP-000001"} if result is None else result

    async def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((args[1:], kwargs))  # drop the connection
        return self.result


def client(staff: Staff) -> TestClient:
    app = create_app(Settings(database_url=None, environment="test"))
    app.dependency_overrides[current_staff] = lambda: staff
    app.dependency_overrides[get_pool] = lambda: ScriptedConn()
    return TestClient(app)


@pytest.fixture
def stubs(monkeypatch: pytest.MonkeyPatch) -> dict[str, Recorder]:
    recs: dict[str, Recorder] = {}
    for name in (
        "list_suppliers",
        "summary",
        "create_supplier",
        "get_supplier",
        "update_supplier",
        "set_status",
        "list_contracts",
        "create_contract",
        "get_contract",
        "update_contract",
    ):
        recs[name] = Recorder({"items": []} if name == "list_contracts" else None)
        monkeypatch.setattr(service, name, recs[name])
    return recs


WRITES = [
    ("post", "/booking/suppliers", {"company_name": "A", "categories": ["hotel"]}),
    ("patch", f"/booking/suppliers/{SUPPLIER_ID}", {"contact_name": "B"}),
    ("post", f"/booking/suppliers/{SUPPLIER_ID}/deactivate", None),
    ("post", f"/booking/suppliers/{SUPPLIER_ID}/activate", None),
    (
        "post",
        f"/booking/suppliers/{SUPPLIER_ID}/contracts",
        {"title": "T", "valid_from": "2027-01-01", "currency": "VND"},
    ),
    ("patch", f"/booking/contracts/{SUPPLIER_ID}", {"status": "published"}),
]


@pytest.mark.parametrize(("method", "path", "body"), WRITES)
def test_writes_need_supply_write(stubs: dict[str, Recorder], method: str, path: str, body: Any) -> None:
    for staff in (SALES, CONTENT):
        assert client(staff).request(method, path, json=body).status_code == 403
    for staff in (CONTRACTING, ADMIN):
        assert client(staff).request(method, path, json=body).status_code in (200, 201)


@pytest.mark.parametrize(
    "path",
    [
        "/booking/suppliers",
        "/booking/suppliers/summary",
        f"/booking/suppliers/{SUPPLIER_ID}",
        f"/booking/suppliers/{SUPPLIER_ID}/contracts",
        f"/booking/contracts/{SUPPLIER_ID}",
    ],
)
def test_reads_are_open_to_sales_not_content(stubs: dict[str, Recorder], path: str) -> None:
    assert client(SALES).get(path).status_code == 200
    assert client(CONTRACTING).get(path).status_code == 200
    assert client(CONTENT).get(path).status_code == 403


def test_summary_is_not_read_as_a_supplier_ref(stubs: dict[str, Recorder]) -> None:
    client(SALES).get("/booking/suppliers/summary")
    assert len(stubs["summary"].calls) == 1 and not stubs["get_supplier"].calls


@pytest.mark.parametrize(
    "body",
    [
        {"company_name": "", "categories": ["hotel"]},
        {"company_name": "A", "categories": []},
        {"company_name": "A", "categories": ["spa"]},
        {"company_name": "A", "categories": ["hotel"], "website": "ftp://x"},
        {"company_name": "A", "categories": ["hotel"], "contact_email": "nope"},
        {"company_name": "A", "categories": ["hotel"], "destination_id": "not-a-uuid"},
        {"company_name": "A", "categories": ["hotel"], "country_code": "VNM"},
        {"company_name": "A", "categories": ["hotel"], "status": "inactive"},  # status has its own routes
    ],
)
def test_supplier_body_validation(stubs: dict[str, Recorder], body: dict[str, Any]) -> None:
    assert client(CONTRACTING).post("/booking/suppliers", json=body).status_code == 422
    assert not stubs["create_supplier"].calls


def test_dmc_is_a_category_and_seven_is_the_most(stubs: dict[str, Recorder]) -> None:
    """AA-1148 (bk-073): a DMC that runs whole programs is a supplier category; the list stays closed."""
    c = client(CONTRACTING)
    assert c.post("/booking/suppliers", json={"company_name": "Zephyr Delta", "categories": ["dmc"]}).status_code == 201
    every = ["hotel", "transport", "guide", "entrance", "activity", "meal", "dmc"]
    assert c.post("/booking/suppliers", json={"company_name": "Quillmoor", "categories": every}).status_code == 201
    eight = [*every, "dmc"]
    assert c.post("/booking/suppliers", json={"company_name": "Ombre", "categories": eight}).status_code == 422
    assert service.normalize({"categories": ["dmc", "hotel"]})["categories"] == ["hotel", "dmc"]


def test_patch_passes_only_sent_fields(stubs: dict[str, Recorder]) -> None:
    r = client(CONTRACTING).patch(f"/booking/suppliers/{SUPPLIER_ID}", json={"website": None, "region": "North"})
    assert r.status_code == 200
    (_, ref, data), _ = stubs["update_supplier"].calls[0]
    assert ref == SUPPLIER_ID and data == {"website": None, "region": "North"}


def test_contract_body_validation(stubs: dict[str, Recorder]) -> None:
    c = client(CONTRACTING)
    path = f"/booking/suppliers/{SUPPLIER_ID}/contracts"
    base = {"title": "T", "valid_from": "2027-01-01", "currency": "VND"}
    assert c.post(path, json={**base, "valid_to": "2026-12-31"}).status_code == 422
    assert c.post(path, json={**base, "currency": "VN"}).status_code == 422
    assert c.post(path, json={"title": "T", "currency": "VND"}).status_code == 422
    assert c.patch(f"/booking/contracts/{SUPPLIER_ID}", json={"status": "draft"}).status_code == 422
    assert c.post(path, json=base).status_code == 201


def test_normalize_trims_orders_and_lowers() -> None:
    out = service.normalize(
        {
            "company_name": "  Blue Lotus ",
            "categories": ["meal", "hotel", "meal"],
            "contact_email": "A@B.Example",
            "website": "  ",
            "country_code": " vn ",
        }
    )
    assert out == {
        "company_name": "Blue Lotus",
        "categories": ["hotel", "meal"],
        "contact_email": "a@b.example",
        "website": None,
        "country_code": "VN",
    }
    with pytest.raises(Invalid):
        service.normalize({"company_name": "   "})


@pytest.mark.asyncio
async def test_catalog_fails_closed_on_writes_and_soft_on_reads() -> None:
    conn = ScriptedConn([("catalog.v_destination", asyncpg.UndefinedTableError("missing"))])
    with pytest.raises(Unavailable):
        await catalog.require_destination(conn, SUPPLIER_ID)
    assert await catalog.destinations_by_id(conn, [SUPPLIER_ID]) == {}
    with pytest.raises(Unavailable):
        await catalog.search_destinations(conn, q="han")


@pytest.mark.asyncio
async def test_picker_never_offers_a_merged_place_and_a_write_naming_one_is_422() -> None:
    """AA-997: a merged CIS place (v_destination_redirect row) is not pickable; its keeper is."""
    conn = ScriptedConn([("catalog.v_destination", [])])
    await catalog.search_destinations(conn, q="han")
    sql = conn.calls[0][0]
    assert "LEFT JOIN catalog.v_destination_redirect rd ON rd.destination_id = d.destination_id" in sql
    assert "AND rd.keeper_id IS NULL" in sql and "AS hidden_reason" in sql
    keeper = "d0000000-0000-4000-8000-0000000000aa"
    merged = {
        "destination_id": SUPPLIER_ID,
        "name": "Fictive Bay",
        "country": "Vietnam",
        "country_code": "VN",
        "hidden_from_customers": True,
        "hidden_reason": "merged",
        "merged_into": keeper,
    }
    with pytest.raises(Invalid) as exc:
        await catalog.require_destination(ScriptedConn([("catalog.v_destination", merged)]), SUPPLIER_ID)
    assert exc.value.code == "merged_destination" and exc.value.body()["merged_into"] == keeper
    # name resolution of an id a supplier already holds keeps working
    by_id = await catalog.destinations_by_id(ScriptedConn([("catalog.v_destination", [merged])]), [SUPPLIER_ID])
    assert by_id[SUPPLIER_ID]["merged_into"] == keeper


@pytest.mark.asyncio
async def test_a_place_with_an_unconfirmed_point_stays_pickable() -> None:
    suspect = {
        "destination_id": SUPPLIER_ID,
        "name": "Fictive Bay",
        "country": "Vietnam",
        "country_code": "VN",
        "hidden_from_customers": True,
        "hidden_reason": "location_unconfirmed",
        "merged_into": None,
    }
    place = await catalog.require_destination(ScriptedConn([("catalog.v_destination", suspect)]), SUPPLIER_ID)
    assert place["hidden_reason"] == "location_unconfirmed"


@pytest.mark.asyncio
async def test_unknown_place_is_422() -> None:
    conn = ScriptedConn([("catalog.v_destination", None)])
    with pytest.raises(Invalid) as exc:
        await catalog.require_destination(conn, SUPPLIER_ID)
    assert exc.value.code == "unknown_destination"


def test_contracts_list_carries_payment_terms_and_the_aa_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """AA-1355 (S307 finding): a DMC added by Quick add has structured terms but no free-text payment terms, so the
    Contracts tab showed "-". The list now carries each contract's structured payment fields and the AA default an
    agency booking takes for every value a contract leaves empty."""
    contract = "22222222-2222-4222-8222-222222222222"
    monkeypatch.setattr(service, "list_contracts", Recorder({"items": [{"id": contract, "payment_terms": None}]}))
    conn = ScriptedConn()
    conn.on(
        "FROM booking.supplier_contract_terms WHERE supplier_contract_id = ANY",
        [{"contract_id": contract, "cancellation_tiers": None, "deposit_pct": "30", "deposit_due_days": 0,
          "balance_due_days_before": 14, "credit_days_after": None, "child_pct": None, "created_by": "u",
          "updated_by": None, "updated_at": None}],
    )  # fmt: skip
    conn.on("FROM booking.billing_terms", {"id": "t", "party_tenant_id": None, "deposit_pct": "0.3000",
                                           "balance_days_before_departure": 30})  # fmt: skip
    app = create_app(Settings(database_url=None, environment="test"))
    app.dependency_overrides[current_staff] = lambda: SALES
    app.dependency_overrides[get_pool] = lambda: conn
    body = TestClient(app).get(f"/booking/suppliers/{SUPPLIER_ID}/contracts").json()
    assert body["items"][0]["payment"] == {"deposit_pct": "30", "deposit_due_days": 0, "balance_due_days_before": 14,
                                           "credit_days_after": None}  # fmt: skip
    assert body["aa_default_payment"] == {"deposit_pct": "30", "deposit_due_business_days": 3,
                                          "balance_days_before_departure": 30}  # fmt: skip


READINESS_ROW = {"rates_in_force": 7, "covered_until": None, "covered_open": False, "bookings_to_send": 2}


@pytest.mark.asyncio
async def test_readiness_counts_and_hides_the_bank_from_who_may_not_list_it() -> None:
    """AA-1324: the supplier page's readiness strip. The bank item is read only for a caller who may list the bank
    accounts (AA-1393); anyone else gets ``None`` and the bank table is never queried."""

    row = {**READINESS_ROW, "covered_until": date(2027, 3, 31)}
    conn = ScriptedConn(
        [("AS bookings_to_send", row), ("FROM booking.supplier_bank_account a", {"approved": True, "pending": False})]
    )
    out = await readiness.of(conn, ADMIN, SUPPLIER_ID)
    assert out == {
        "rates_in_force": 7,
        "covered_until": date(2027, 3, 31),
        "covered_open": False,
        "bookings_to_send": 2,
        "bank": {"approved": True, "pending": False},
    }
    assert conn.sql("AS bookings_to_send") == [(SUPPLIER_ID,)]

    hidden = ScriptedConn([("AS bookings_to_send", READINESS_ROW)])
    assert (await readiness.of(hidden, None, SUPPLIER_ID))["bank"] is None
    assert not hidden.sql("supplier_bank_account")


@pytest.mark.asyncio
async def test_readiness_open_ended_contract_has_no_end_date() -> None:
    """An open-ended contract in force covers with no end: ``covered_until`` is None and ``covered_open`` says why."""

    conn = ScriptedConn(
        [("AS bookings_to_send", {**READINESS_ROW, "covered_until": date(2027, 1, 1), "covered_open": True})]
    )
    out = await readiness.of(conn, None, SUPPLIER_ID)
    assert out["covered_until"] is None and out["covered_open"] is True


def test_readiness_sql_counts_only_in_force_rates_and_pending_bookings() -> None:
    assert readiness.IN_FORCE == service.IN_FORCE  # the strip and the deactivate rule agree on "in force"
    flat = " ".join(readiness.READINESS_SQL.split())
    assert readiness.IN_FORCE in flat
    assert "x.valid_from <= (now() AT TIME ZONE 'UTC')::date" in flat
    assert "b.status = 'pending'" in flat
    assert "status IN ('approved', 'pending')" in readiness.BANK_READINESS_SQL
