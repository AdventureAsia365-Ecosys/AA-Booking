"""AA-1369 on a real PostgreSQL, as role ``booking``: a tour with a half-board night and a dinner service on day 1.

- the agency's quote answer line carries the ``double_dinner`` warning (contract 1.16 ``QuoteLine.warnings``) and the
  price is the rates' (the same as without the warning: the dinner service and the room night, nothing taken off);
- the staff booking confirmation lists it under ``line_warnings`` and the B2B desk's on-request row under ``warnings``;
  the agency's confirmation never does;
- the agency tariff row says what the price includes ("1 night HB, 1 dinner", the CIS lines) and the CSV the same;
- the price workbench flags the tour's CIS inclusions both ways (lunch listed, not priced; dinner priced, not listed).
Invented supplier, hotel, services and tour.
"""

from __future__ import annotations

import csv
import io
from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.db import Database
from tests.integration.test_aa1037_g_extras import _book
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
    CHECKER,
    DAY1,
    MAKER,
    PUBLISH,
    SALES,
    SOURCE_ID,
    VALID_FROM,
    VALID_TO,
    _insert,
    _m2m,
    _ok,
    _staff,
    admin,
    client,
    plan,
)
from tests.integration.test_bk021_b2b import rules  # noqa: F401 — fixture used by name
from tests.staff_tokens import LocalCis, LocalM2M

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Database]
WARNING = {"code": "double_dinner", "date": DAY1, "meal_plan": "HB"}
OF_QUOTE = "hold_id = (SELECT id FROM booking.b2b_holds WHERE quote_id = $1::uuid)"


async def _dinner(admin: asyncpg.Connection) -> str:  # noqa: F811
    """A per-person dinner service of another invented supplier, with a published rate."""
    sid = await _insert(
        admin, "suppliers", company_name="Invented Riverside Kitchen", categories=["meal"], country_code="VN",
        created_by=MAKER,
    )  # fmt: skip
    contract = await _insert(
        admin, "supplier_contracts", supplier_id=sid, title="Dinners 1369", valid_from=VALID_FROM, valid_to=VALID_TO,
        currency="VND", created_by=MAKER,
    )  # fmt: skip
    service = await _insert(
        admin, "services", supplier_id=sid, service_type="meal", title="Invented riverside dinner", created_by=MAKER
    )
    await _insert(
        admin, "supplier_rates", supplier_contract_id=contract, valid_from=VALID_FROM, valid_to=VALID_TO,
        service_id=service, unit="person", net_amount=200_000, currency="VND", created_by=MAKER,
    )  # fmt: skip
    await admin.execute(PUBLISH, contract, CHECKER)
    return service


@pytest_asyncio.fixture
async def matrix_clean(admin: asyncpg.Connection, rules: dict[str, str]) -> AsyncIterator[None]:  # noqa: F811
    """The plan's computed matrix and its history, removed before the bk-020 fixture deletes the plan."""
    yield
    for table in ("trip_plan_price_history", "trip_plan_prices"):
        await admin.execute(f"DELETE FROM booking.{table} WHERE trip_plan_id = $1::uuid", rules["plan"])  # noqa: S608


async def test_a_half_board_night_with_a_dinner_service(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    rules: dict[str, str],  # noqa: F811
    matrix_clean: None,
) -> None:
    c, cis, m2m, _ = client
    maker, sales = _staff(cis, MAKER), _staff(cis, SALES)
    dinner = await _dinner(admin)
    items = {
        "items": [
            {"day_no": 1, "hotel_room_type_id": rules["room"], "meal_plan": "HB"},
            {"day_no": 1, "service_id": rules["service"]},
            {"day_no": 1, "service_id": dinner},
        ]
    }
    await _ok(await c.put(f"/catalog/trip-plans/{SOURCE_ID}/components", json=items, headers=maker))
    await admin.execute(
        "UPDATE catalog.v_tour SET inclusions = $2, exclusions = $3 WHERE source_id = $1",
        SOURCE_ID,
        "• Hotel accommodation\n• Daily breakfast\n• Lunch on day 1",
        "Drinks; tips",
    )

    # The quote line: the warning, and the price of the room night, the transfer and the dinner (never changed by it).
    booked = await _book(c, cis, m2m, rules["plan"], "DD-1369")
    (line,) = booked["quote"]["lines"]
    assert line["warnings"] == [WARNING]
    stored = await admin.fetchrow(
        "SELECT b2b_price, price_note FROM booking.b2b_quote_lines WHERE quote_id = $1::uuid",
        booked["quote"]["quote_id"],
    )
    assert str(stored["b2b_price"]) == line["b2b_price"]["amount"]

    # Staff see it on the booking; the agency's confirmation (the contract body) does not carry it.
    code = booked["booking"]["trip_case_code"]
    staff_doc = await _ok(
        await c.get(f"/b2b-desk/bookings/{code}/confirmation", params={"format": "json"}, headers=maker)
    )
    assert staff_doc["line_warnings"] == {"tour": [WARNING]}
    agency_doc = await _ok(
        await c.get(f"/b2b/v1/bookings/{booked['booking']['booking_id']}/confirmation", headers=_m2m(m2m))
    )
    assert "line_warnings" not in agency_doc

    # The B2B desk's on-request queue shows it on the line too (staff check with the supplier before answering). The
    # line is put on request for this check only, then set back (other tests read the open queue).
    quote_id = booked["quote"]["quote_id"]
    was = await admin.fetchrow(f"SELECT held_as, status FROM booking.b2b_hold_lines WHERE {OF_QUOTE}", quote_id)  # noqa: S608
    await admin.execute(
        f"UPDATE booking.b2b_hold_lines SET held_as = 'on_request', status = 'on_request' WHERE {OF_QUOTE}",  # noqa: S608
        quote_id,
    )
    try:
        queue = await _ok(await c.get("/b2b-desk/on-request", params={"state": "all"}, headers=maker))
        (queued,) = [i for i in queue["items"] if i["trip_case"]["code"] == code]
        assert queued["warnings"] == [WARNING]
    finally:
        await admin.execute(
            f"UPDATE booking.b2b_hold_lines SET held_as = $2, status = $3 WHERE {OF_QUOTE}",  # noqa: S608
            quote_id, was["held_as"], was["status"],
        )  # fmt: skip

    # The tariff: what the price includes, on every row, and in the CSV.
    await _ok(await c.post(f"/catalog/trip-plans/{SOURCE_ID}/prices/recompute", headers=maker))
    tariff = await _ok(await c.get("/b2b/v1/tariff", headers=_m2m(m2m)))
    assert tariff["items"], tariff
    includes = tariff["items"][0]["includes"]
    assert includes == {
        "source": "components",
        "summary": "1 night HB, 1 dinner",
        "hotel_nights": [{"meal_plan": "HB", "nights": 1}],
        "meal_services": {"breakfast": 0, "lunch": 0, "dinner": 1, "other": 0},
        "inclusions": ["Hotel accommodation", "Daily breakfast", "Lunch on day 1"],
        "exclusions": ["Drinks", "tips"],
    }
    assert all(i["includes"] == includes for i in tariff["items"])
    res = await c.get("/b2b/v1/tariff", params={"format": "csv"}, headers=_m2m(m2m))
    rows = list(csv.DictReader(io.StringIO(res.text)))
    assert rows[0]["includes"] == "1 night HB, 1 dinner"
    assert rows[0]["cis_inclusions"] == "Hotel accommodation | Daily breakfast | Lunch on day 1"
    assert rows[0]["cis_exclusions"] == "Drinks | tips"

    # The price workbench: the tour is flagged with its reasons; the next step is not moved by it.
    bench = await _ok(await c.get("/catalog/price-workbench", params={"missing": "inclusions"}, headers=sales))
    row = _row(bench, SOURCE_ID)
    check = row["checks"]["inclusions"]
    assert check["ok"] is False and check["compared"] is True
    assert [(r["code"], r["item"]) for r in check["reasons"]] == [
        ("inclusion_not_priced", "lunch"),
        ("priced_not_included", "dinner"),
    ]
    assert "inclusions" in row["missing"] and bench["summary"]["by_missing"]["inclusions"] >= 1
    assert row["next_step"] != "inclusions"


def _row(bench: dict[str, Any], key: str) -> dict[str, Any]:
    found = [r for r in bench["items"] if r["tour_key"] == key]
    assert found, [r["tour_key"] for r in bench["items"]]
    return found[0]
