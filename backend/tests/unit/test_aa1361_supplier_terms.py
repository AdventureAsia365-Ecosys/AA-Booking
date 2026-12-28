"""AA-1361 rework after the business owner meeting of 04/12/2026 (decision D4c: the deposit deadline follows the DMC,
and AA applies it again to the agency) without a database: the strictest terms of the supplier contracts that priced a
booking (highest deposit %, earliest deposit due day, earliest balance date, each with the contract that set it), the
AA default for a value no contract sets, the run billing on them, and the booking page read. The same on PostgreSQL:
tests/integration/test_aa1361_booking_invoices.py. Names are invented."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.agency_billing import booking_invoices as bi
from app.agency_billing import booking_terms as bt
from app.agency_billing import invoices
from app.jobs.queue import Job
from tests.unit.test_aa1361_booking_invoices import CONFIRMED, DEPOSIT_DUE, HOLD, INV, TERMS, row, run_conn

A = bt.ContractTerms("00000000-0000-4000-8000-00000000c0a1", "Lantern Bay Journeys", "2027 rates",
                     Decimal("40.00"), 10, 21)  # fmt: skip
B = bt.ContractTerms("00000000-0000-4000-8000-00000000c0b2", "Copperleaf Tours", "Rates 2027-2028",
                     Decimal("25.00"), 5, 45)  # fmt: skip
CREDIT_ONLY = bt.ContractTerms("00000000-0000-4000-8000-00000000c0c3", "Saltmarsh Transfers", "Transfers")
DEPARTURE = date(2027, 6, 1)


def resolve(*contracts: bt.ContractTerms) -> bt.Resolved:
    return bt.resolve(contracts, confirmed_on=CONFIRMED, agency_terms=TERMS, aa_deposit_due=DEPOSIT_DUE)


# ── Which terms ──────────────────────────────────────────────────────────────


def test_one_dmc_sets_every_value() -> None:
    r = resolve(A)
    assert (r.deposit_pct, r.deposit_due, r.balance_days_before_departure) == (Decimal("0.4"), date(2027, 3, 11), 21)
    assert (r.source, r.label, r.suppliers()) == ("dmc", "DMC terms: Lantern Bay Journeys", ["Lantern Bay Journeys"])
    assert r.apply(TERMS) == {**TERMS, "deposit_pct": Decimal("0.4"), "balance_days_before_departure": 21}


def test_several_suppliers_take_the_strictest_value_each_and_record_who_set_it() -> None:
    r = resolve(B, A, CREDIT_ONLY)  # the order read never matters
    assert r == resolve(A, B)
    # highest deposit % (A 40), earliest deposit due (B: 5 days), earliest balance date (B: 45 days before departure)
    assert (r.deposit_pct, r.deposit_due, r.balance_days_before_departure) == (Decimal("0.4"), date(2027, 3, 6), 45)
    assert (r.deposit_pct_by, r.deposit_due_by, r.balance_by) == (A, B, B)
    assert r.label == "DMC terms: Copperleaf Tours, Lantern Bay Journeys"
    basis = r.basis(DEPARTURE)
    assert basis["deposit_pct"] == "40.00" and basis["deposit_due_on"] == "2027-03-06"
    assert basis["balance_due_on"] == "2027-04-17" and basis["balance_days_before_departure"] == 45
    assert basis["deposit_pct_set_by"] == {"contract_id": A.contract_id, "supplier": A.supplier, "contract": A.title}
    assert basis["deposit_due_set_by"]["supplier"] == basis["balance_set_by"]["supplier"] == "Copperleaf Tours"


def test_ties_pick_the_lowest_contract_id() -> None:
    twin = bt.ContractTerms(
        "00000000-0000-4000-8000-00000000c0a0", "Driftwood Trails", "2027", Decimal("40.00"), 10, 21
    )
    r = resolve(A, twin)
    assert r.deposit_pct_by is r.deposit_due_by is r.balance_by is twin


def test_no_supplier_terms_keep_the_aa_default() -> None:
    for r in (resolve(), resolve(CREDIT_ONLY)):  # credit after the service is how AA pays, never credit to the agency
        assert (r.deposit_pct, r.deposit_due, r.balance_days_before_departure) == (Decimal("0.3000"), DEPOSIT_DUE, 30)
        assert (r.source, r.label, r.suppliers()) == ("aa_default", "AA default", [])
    assert resolve().basis(None)["balance_due_on"] is None


def test_a_value_no_contract_sets_stays_the_aa_default() -> None:
    deposit_only = bt.ContractTerms(A.contract_id, A.supplier, A.title, Decimal("50.00"), 0)
    r = resolve(deposit_only)
    assert (r.deposit_pct, r.deposit_due, r.balance_days_before_departure) == (Decimal("0.5"), CONFIRMED, 30)
    assert (r.source, r.label) == ("mixed", "DMC terms: Lantern Bay Journeys (deposit); AA default (balance)")
    balance_only = bt.ContractTerms(B.contract_id, B.supplier, B.title, balance_due_days_before=60)
    r = resolve(balance_only)
    assert (r.deposit_pct, r.deposit_due, r.balance_days_before_departure) == (Decimal("0.3000"), DEPOSIT_DUE, 60)
    assert r.label == "AA default (deposit); DMC terms: Copperleaf Tours (balance)"


def test_a_supplier_deposit_replaces_the_agency_deposit_even_when_lower() -> None:
    low = bt.ContractTerms(A.contract_id, A.supplier, A.title, Decimal("10.00"), 14)
    r = resolve(low)
    assert r.deposit_pct == Decimal("0.1") and r.deposit_due == date(2027, 3, 15)


def test_contract_rows_read_as_terms() -> None:
    got = bt.contract_terms(contract_row(A))
    assert got == A
    assert "supplier_rate_ids" in bt.CONTRACT_TERMS_SQL and "b2b_quote_line_parts" in bt.CONTRACT_TERMS_SQL


# ── The run on supplier terms ────────────────────────────────────────────────


def contract_row(c: bt.ContractTerms) -> dict[str, Any]:
    return {"contract_id": c.contract_id, "supplier": c.supplier, "title": c.title, "deposit_pct": c.deposit_pct,
            "deposit_due_days": c.deposit_due_days, "balance_due_days_before": c.balance_due_days_before}  # fmt: skip


@pytest.mark.asyncio
async def test_the_run_bills_the_deposit_on_the_dmc_terms(monkeypatch: pytest.MonkeyPatch) -> None:
    issued: list[date] = []

    async def issue(conn: Any, ref: str, actor: str, *, due_date: date) -> None:
        issued.append(due_date)

    monkeypatch.setattr(invoices, "issue", issue)
    # confirmed late on the UTC day: 2027-03-02 in the ops time zone, so the supplier days count from there
    c = run_conn(rows=[row(confirmed_local=date(2027, 3, 2))])
    c.on("FROM booking.supplier_contract_terms", [contract_row(A), contract_row(B)])
    job = Job(id="j9", kind=bi.KIND, payload={"hold_id": HOLD}, attempt=1, max_attempts=3)
    out = await bi.HANDLERS[bi.KIND](c, job)
    assert out["issued"] == 1 and issued == [date(2027, 3, 7)]  # B: 5 days after the confirmation
    [line] = c.sql("INSERT INTO booking.agency_invoice_line")
    assert line[3] == "deposit" and line[10] == Decimal("400.00")  # A: 40 % of 1000
    [args] = c.sql("INSERT INTO booking.agency_invoice (")
    basis = json.loads(args[9])
    assert basis["source"] == "dmc" and basis["balance_due_on"] == "2027-04-17"
    assert basis["deposit_pct_set_by"]["contract_id"] == A.contract_id
    assert set(c.sql("FROM booking.supplier_contract_terms")) == {(HOLD,)}  # once per write (each role in turn)


@pytest.mark.asyncio
async def test_the_balance_follows_the_dmc_balance_date(monkeypatch: pytest.MonkeyPatch) -> None:
    issued: list[date] = []

    async def issue(conn: Any, ref: str, actor: str, *, due_date: date) -> None:
        issued.append(due_date)

    monkeypatch.setattr(invoices, "issue", issue)
    # B: balance 45 days before the 2027-06-01 departure = 2027-04-17, its invoice 14 days earlier (2027-04-03)
    c = run_conn().on("FROM booking.supplier_contract_terms", [contract_row(B)])
    c.on("SELECT current_date", date(2027, 4, 3))
    written = c.sql  # the deposit billed before, then what this run wrote
    c.on("GROUP BY line_role", lambda *_: [{"line_role": "deposit", "amount": Decimal(250)}] + [
        {"line_role": a[3], "amount": a[10]} for a in written("INSERT INTO booking.agency_invoice_line")])  # fmt: skip
    out = await bi.run(c, hold_id=None, actor="job:j10")
    assert out["issued"] == 1 and issued == [date(2027, 4, 17)]
    [line] = c.sql("INSERT INTO booking.agency_invoice_line")
    assert line[3] == "balance" and line[10] == Decimal("750.00")


# ── The booking page ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_hold_terms_shows_the_source_and_the_invoices() -> None:
    c = run_conn().on("FROM booking.supplier_contract_terms", [contract_row(A)])
    c.on("h.confirmed_at IS NOT NULL", row())
    c.on("WHERE i.source_hold_id", [{"id": INV, "number": "AAT-2027-000001", "status": "issued",
                                     "due_date": date(2027, 3, 11), "total": Decimal("400.00"), "currency": "USD ",
                                     "role": "deposit"}])  # fmt: skip
    out = await bi.hold_terms(c, HOLD, with_invoices=True, with_suppliers=True)  # type: ignore[arg-type]
    assert out is not None and out["label"] == "DMC terms: Lantern Bay Journeys"
    assert out["deposit_due_on"] == "2027-03-11" and out["balance_due_on"] == "2027-05-11"
    assert out["invoices"] == [{"id": INV, "number": "AAT-2027-000001", "status": "issued",
                                "due_date": date(2027, 3, 11), "total": "400.00", "currency": "USD",
                                "role": "deposit"}]  # fmt: skip
    unconfirmed = run_conn(rows=[]).on("h.confirmed_at IS NOT NULL", None)
    assert await bi.hold_terms(unconfirmed, HOLD, with_invoices=True, with_suppliers=True) is None  # type: ignore[arg-type]
    no_terms = run_conn().on("h.confirmed_at IS NOT NULL", row()).on("FROM booking.billing_terms", None)
    assert await bi.hold_terms(no_terms, HOLD, with_invoices=True, with_suppliers=True) is None  # type: ignore[arg-type]


def test_the_staff_booking_route() -> None:
    from tests.unit.test_aa1037_agency_billing import SALES, client

    c = run_conn().on("FROM booking.supplier_contract_terms", [contract_row(A)]).on("h.confirmed_at IS NOT NULL", row())
    booking = {"trip_case_id": "c-1", "code": "TC-000361", "status": "confirmed", "hold_id": HOLD,
               "partner_id": "p-1", "m2m_client_id": "m", "agency_name": "a"}  # fmt: skip
    c.on("FROM booking.trip_cases c", booking)
    body = client(SALES, c).get("/booking/b2b-desk/bookings/TC-000361/payment-terms").json()
    assert body["terms"]["source"] == "dmc" and body["terms"]["invoices"] == []
    missing = client(SALES, run_conn().on("FROM booking.trip_cases c", None))
    assert missing.get("/booking/b2b-desk/bookings/TC-000362/payment-terms").status_code == 404


# ── Who reads what (review S304: b2b_desk.read opens the booking page, not the agency invoices or supplier names) ──


def test_without_suppliers_keeps_the_values_and_hides_who_set_them() -> None:
    full = resolve(A, B).basis(DEPARTURE)
    out = bt.without_suppliers(full)
    assert {k: out[k] for k in ("source", "deposit_pct", "deposit_due_on", "balance_due_on")} == {
        k: full[k] for k in ("source", "deposit_pct", "deposit_due_on", "balance_due_on")
    }
    hidden = {"contract_id": None, "supplier": None, "contract": None}
    assert [out[k] for k in bt.SET_BY_KEYS] == [hidden, hidden, hidden]
    assert out["label"] == "DMC terms" and "Lantern" not in json.dumps(out) and "Copperleaf" not in json.dumps(out)
    assert full["deposit_pct_set_by"]["supplier"] == "Lantern Bay Journeys"  # the input is not changed


def test_without_suppliers_mixed_and_default_labels() -> None:
    deposit_only = bt.Resolved(Decimal("0.4"), date(2027, 3, 11), 30, A, A, None).basis(DEPARTURE)
    assert bt.without_suppliers(deposit_only)["label"] == "DMC terms (deposit); AA default (balance)"
    balance_only = bt.Resolved(Decimal("0.3"), DEPOSIT_DUE, 45, None, None, B).basis(DEPARTURE)
    assert bt.without_suppliers(balance_only)["label"] == "AA default (deposit); DMC terms (balance)"
    default = resolve().basis(DEPARTURE)
    assert bt.without_suppliers(default) == default


@pytest.mark.asyncio
async def test_hold_terms_without_invoice_or_supply_rights() -> None:
    c = run_conn().on("FROM booking.supplier_contract_terms", [contract_row(A)]).on("h.confirmed_at IS NOT NULL", row())
    c.on("WHERE i.source_hold_id", [{"id": INV, "number": "AAT-2027-000001", "status": "issued",
                                     "due_date": date(2027, 3, 11), "total": Decimal("400.00"), "currency": "USD",
                                     "role": "deposit"}])  # fmt: skip
    out = await bi.hold_terms(c, HOLD, with_invoices=False, with_suppliers=False)  # type: ignore[arg-type]
    assert out is not None and out["invoices"] == [] and not c.sql("WHERE i.source_hold_id")
    assert out["label"] == "DMC terms" and out["deposit_pct_set_by"] == {
        "contract_id": None, "supplier": None, "contract": None}  # fmt: skip


def _booking_conn() -> Any:
    c = run_conn().on("FROM booking.supplier_contract_terms", [contract_row(A)]).on("h.confirmed_at IS NOT NULL", row())
    c.on("WHERE i.source_hold_id", [{"id": INV, "number": "AAT-2027-000001", "status": "issued",
                                     "due_date": date(2027, 3, 11), "total": Decimal("400.00"), "currency": "USD",
                                     "role": "deposit"}])  # fmt: skip
    booking = {"trip_case_id": "c-1", "code": "TC-000361", "status": "confirmed", "hold_id": HOLD,
               "partner_id": "p-1", "m2m_client_id": "m", "agency_name": "a"}  # fmt: skip
    c.on("FROM booking.trip_cases c", booking)
    return c


@pytest.mark.parametrize(
    ("who", "invoices_shown", "names_shown"),
    [("admin", True, True), ("sales", False, True), ("preview_admin", False, True), ("desk_only", False, False)],
)
def test_the_booking_route_gives_each_reader_what_it_may_see(who: str, invoices_shown: bool, names_shown: bool) -> None:
    from tests.unit.test_aa1037_agency_billing import SALES, client

    admin = replace(SALES, cis_user_id="adm-1", name="Admin One", role="admin")
    staff = {
        "admin": admin,
        "sales": SALES,
        "preview_admin": replace(admin, preview=True),
        "desk_only": replace(SALES, custom_permissions=frozenset({"b2b_desk.read"}), role_label="Desk reader"),
    }[who]
    body = client(staff, _booking_conn()).get("/booking/b2b-desk/bookings/TC-000361/payment-terms").json()
    terms = body["terms"]
    assert [i["number"] for i in terms["invoices"]] == (["AAT-2027-000001"] if invoices_shown else [])
    assert (terms["deposit_pct_set_by"]["supplier"] == "Lantern Bay Journeys") is names_shown
    assert terms["deposit_pct"] == "40.00"


def test_the_invoice_routes_hide_supplier_names_without_supply_read(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.unit.test_aa1037_agency_billing import FIN, client

    basis = resolve(A).basis(DEPARTURE)

    async def get(_conn: Any, ref: str) -> dict[str, Any]:
        return {"id": ref, "terms_basis": basis}

    async def list_invoices(_conn: Any, **_: Any) -> dict[str, Any]:
        return {"items": [{"id": INV, "terms_basis": basis}, {"id": "m", "terms_basis": None}], "total": 2}

    async def status_counts(_conn: Any, **_: Any) -> dict[str, int]:
        return {"all": 2}

    monkeypatch.setattr(invoices, "status_counts", status_counts)
    monkeypatch.setattr(invoices, "get", get)
    monkeypatch.setattr(invoices, "list_invoices", list_invoices)
    billing_only = replace(FIN, custom_permissions=frozenset({"agency_billing.read"}), role_label="Billing reader")
    for staff, name in ((FIN, "Lantern Bay Journeys"), (billing_only, None)):
        c = client(staff, run_conn())
        one = c.get(f"/booking/agency-invoices/{INV}").json()
        page = c.get("/booking/agency-invoices").json()
        assert one["terms_basis"]["deposit_pct_set_by"]["supplier"] == name
        assert page["items"][0]["terms_basis"]["deposit_pct_set_by"]["supplier"] == name
        assert page["items"][1]["terms_basis"] is None
