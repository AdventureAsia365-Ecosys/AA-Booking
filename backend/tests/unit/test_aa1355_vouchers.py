"""AA-1355 (root ADR 0024 decision 13, AA-1363 scope 1; contract booking.b2b.v1 1.22) without a database: the agency
gets its traveller vouchers only once the booking is paid in full, every supplier confirmed and the first service is
``b2b_voucher_release_days_before`` days away or fewer; a voucher names the place of service, never the DMC; staff
always preview them with the agency's release state. Names and places are invented."""

from __future__ import annotations

from datetime import date, time
from decimal import Decimal as D
from typing import Any

import pytest

from app.b2b import vouchers
from app.pricing import policy_params, policy_values
from tests.unit.fakes import POLICY_SEED, ScriptedConn
from tests.unit.test_aa1037_g_extras import CASE, NOW, confirmation_conn

FIRST = date(2027, 3, 1)
VOUCHER_ROWS = [
    {"code": "SB-000101", "line_ref": "L2", "item_description": "Lantern Cove Inn - Garden room", "service_date": FIRST,
     "service_time": time(14, 0), "pickup_point": None, "dropoff_point": None, "voucher_note": None,
     "confirmation_ref": "INN-77", "pax": 2, "place_name": " Lantern  Cove Inn ", "place_address": "1 Harbour Rd"},
    {"code": "SB-000102", "line_ref": "L1", "item_description": "Ridge walk with a guide", "service_date": FIRST,
     "service_time": None, "pickup_point": "Inn lobby", "dropoff_point": None, "voucher_note": "Bring boots",
     "confirmation_ref": "RW-9", "pax": 2, "place_name": None, "place_address": None},
]  # fmt: skip


def _conn(*, today: date, paid: tuple[str, ...] = ("full",), open_lines: int = 0, policy: Any = None) -> ScriptedConn:
    conn = confirmation_conn()
    conn.on("SELECT quote_id::text FROM booking.b2b_holds", "30000000-0000-4000-8000-000000000003")
    conn.on("LEFT JOIN booking.hotels h", VOUCHER_ROWS)
    conn.on(
        "FROM booking.v_trip_case_supply_blockers x WHERE x.trip_case_id", {"open": open_lines, "first_service": FIRST}
    )
    conn.on("SELECT (now() AT TIME ZONE", today)
    conn.on(
        "FROM booking.agency_invoice_line l",
        [{"hold_id": "h", "line_role": r, "amount": D("10"), "status": "paid", "number": "AAT-1", "due_date": None}
         for r in paid],
    )  # fmt: skip
    if policy is not None:
        conn.on("FROM booking.pricing_policy p JOIN booking.pricing_policy_events a", policy)
    return conn


def test_the_release_days_are_a_policy_parameter_read_by_the_vouchers() -> None:
    p = policy_params.PARAMS["b2b_voucher_release_days_before"]
    assert (p.type, p.unit, p.group, p.section, p.used_by) == ("integer", "days", "pricing", "operations",
                                                               "app.b2b.vouchers")  # fmt: skip
    assert (p.minimum, p.maximum) == (D("0"), D("60")) and not p.pending
    assert POLICY_SEED["b2b_voucher_release_days_before"] == "7"
    assert vouchers.RELEASE_DAYS == p.key


@pytest.mark.parametrize(
    ("kw", "status", "waiting"),
    [
        ({}, "issued", []),
        ({"paid": False}, "waiting", ["payment"]),
        ({"open_lines": 1}, "waiting", ["suppliers"]),
        ({"today": date(2027, 2, 21)}, "waiting", ["date"]),
        ({"first_service": None}, "waiting", ["date"]),
        ({"cancelled": True, "paid": False}, "waiting", ["cancelled", "payment"]),
    ],
)
def test_release_state(kw: dict[str, Any], status: str, waiting: list[str]) -> None:
    base: dict[str, Any] = {"cancelled": False, "paid": True, "open_lines": 0, "first_service": FIRST,
                            "today": date(2027, 2, 22), "days_before": 7}  # fmt: skip
    out = vouchers.release_state(**{**base, **kw})
    assert out["status"] == status and out["waiting_for"] == waiting and out["days_before"] == 7
    assert out["from_date"] == (None if kw.get("first_service", FIRST) is None else date(2027, 2, 22))


@pytest.mark.asyncio
async def test_the_agency_gets_no_voucher_until_paid_in_full() -> None:
    conn = _conn(today=date(2027, 2, 25), paid=("deposit",))
    doc = await vouchers.load(conn, CASE, partner_id="p-1", now=NOW)
    assert doc is not None and doc["vouchers"] == []
    assert doc["release"] == {"status": "waiting", "waiting_for": ["payment"], "from_date": date(2027, 2, 22),
                              "days_before": 7}  # fmt: skip
    page = vouchers.render_html(doc)
    assert "not paid in full" in page and "22 Feb 2027" in page and 'class="voucher"' not in page
    # deposit + balance paid counts as paid in full
    paid = await vouchers.load(_conn(today=date(2027, 2, 25), paid=("deposit", "balance")), CASE, partner_id="p-1",
                               now=NOW)  # fmt: skip
    assert paid is not None and paid["release"]["status"] == "issued" and len(paid["vouchers"]) == 2


@pytest.mark.asyncio
async def test_the_agency_waits_for_the_date_and_the_suppliers() -> None:
    early = await vouchers.load(_conn(today=date(2027, 2, 1), open_lines=1), CASE, partner_id="p-1", now=NOW)
    assert early is not None and early["vouchers"] == []
    assert early["release"]["waiting_for"] == ["suppliers", "date"]
    # the policy value moves the day (Pricing > Policy)
    wider = await vouchers.load(_conn(today=date(2027, 2, 1), policy=_policy(30)), CASE, partner_id="p-1", now=NOW)
    assert wider is not None and wider["release"]["status"] == "issued"
    assert wider["release"]["from_date"] == date(2027, 1, 30)


def _policy(days: int) -> list[dict[str, Any]]:
    from tests.unit.fakes import policy_rows

    return policy_rows(b2b_voucher_release_days_before=str(days))


@pytest.mark.asyncio
async def test_a_voucher_names_the_place_never_the_supplier() -> None:
    doc = await vouchers.load(_conn(today=date(2027, 2, 28)), CASE, partner_id="p-1", now=NOW)
    assert doc is not None
    inn, walk = doc["vouchers"]
    assert (
        inn["place"] == {"name": "Lantern Cove Inn", "address": "1 Harbour Rd"} and inn["confirmation_ref"] == "INN-77"
    )
    assert walk["place"] is None and "supplier" not in inn and "supplier" not in walk
    body = vouchers.public(doc)
    assert "_staff" not in body and body["release"]["status"] == "issued"
    page = vouchers.render_html(doc)
    assert "Lantern Cove Inn" in page and "1 Harbour Rd" in page and "Supplier" not in page
    assert page.index("<dt>Booking reference</dt>") < page.index("<dt>Service</dt>")  # AA's reference comes first
    sql = " ".join(vouchers.VOUCHERS_SQL.split())
    assert "booking.suppliers" not in sql and "company_name" not in sql and "hotel_confirmation_ref" in sql


@pytest.mark.asyncio
async def test_staff_preview_the_vouchers_before_the_agency_gets_them() -> None:
    doc = await vouchers.load(_conn(today=date(2027, 2, 1), paid=()), CASE, partner_id=None, now=NOW, staff=True)
    assert doc is not None and len(doc["vouchers"]) == 2 and doc["release"]["waiting_for"] == ["payment", "date"]
    page = vouchers.render_html(doc)
    assert "Preview: not yet issued to the agency" in page and page.count('class="voucher"') == 2


@pytest.mark.asyncio
async def test_a_refused_preview_cannot_stand_in_for_a_voucher() -> None:
    # AA-1363 scope 1: while the download is refused (unpaid), the preview withholds every confirmation number and
    # marks every voucher page not valid, so it cannot be printed and sent before the agency pays.
    doc = await vouchers.load(_conn(today=date(2027, 2, 28), paid=()), CASE, partner_id=None, now=NOW, staff=True)
    assert doc is not None and vouchers.refusal(doc["release"]) is not None
    void = vouchers.not_valid(doc)
    body = vouchers.public(void)
    assert body["not_valid"] is True and len(body["vouchers"]) == 2
    assert all(v["confirmation_ref"] is None and v["not_valid"] is True for v in body["vouchers"])
    assert [v["confirmation_ref"] for v in doc["vouchers"]] == ["INN-77", "RW-9"]  # the loaded doc is untouched
    page = vouchers.render_html(void)
    assert "INN-77" not in page and "RW-9" not in page
    assert page.count('<section class="voucher void">') == 2
    assert page.count(f'<p class="stamp">{vouchers.NOT_VALID}:') == 2  # on every voucher page, not only the first
    plain = vouchers.render_html(doc)  # a download that is not refused stays unmarked
    assert 'class="voucher void"' not in plain and 'class="stamp"' not in plain and "INN-77" in plain


@pytest.mark.asyncio
async def test_a_missing_release_value_is_unavailable() -> None:
    conn = _conn(today=date(2027, 2, 28), policy=[r for r in _policy(7) if r["param_key"] != vouchers.RELEASE_DAYS])
    with pytest.raises(policy_values.PolicyUnavailable):
        await vouchers.load(conn, CASE, partner_id="p-1", now=NOW)
