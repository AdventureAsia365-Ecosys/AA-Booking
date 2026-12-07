"""AA-1381 (S307, root ADR 0006a A10e-9): the Dev-only E2E pricing maker sends Quick add DMC
(``POST /booking/suppliers/quick-add``) and the one-tour DMC package price
(``POST /booking/suppliers/{supplier_ref}/package-price``, ``?dry_run=true`` too) at the A10e-3 safety level
(:mod:`app.auth.e2e_staff`, :mod:`app.auth.e2e_staff_supply`, :mod:`app.auth.e2e_staff_bodies`).

Through the real app with local RSA keys + fake JWKS and a scripted pool (no network, no DB):

- Quick add: only the pricing maker; the body is exactly the route's five fields with the company name marked
  ``SYNTHETIC`` and the contact e-mail on ``example.invalid``, else 403 ``e2e_read_only`` before any DB access. Like the
  A10e-3 supplier create it is a new record: the body check is its whole check, and the pending DMC it makes is the
  maker's synthetic supply (so its package price, its activation by the checker and its deactivate at cleanup reach it).
- Package price: only the pricing maker; the body is the route's fields without ``notes``, else 403 ``e2e_read_only``
  before any DB access; then the path's DMC must be the maker's synthetic supply (UUID or ``SUP-`` code) AND the tour
  key a synthetic trip plan by canonical UUID AND no real supplier's component (another DMC's package, a hotel line, a
  service) on that plan, else 403 ``e2e_synthetic_only`` before the staff row sync (a SKU, any other UUID spelling, an
  unknown plan or a database error count as real).
- The checker's publish of the maker's draft checks the contract (A10e-3) and, again at publish time, every tour its
  package rates relink (same two plan rules); an expire (the cleanup) checks the contract only.

The SQL itself (SUPPLIER_SYNTHETIC_SQL, PLANS_SYNTHETIC_SQL) runs on PostgreSQL in
tests/integration/test_aa1091_e2e_synthetic_supply.py and tests/integration/test_aa1091_e2e_pricing_pair.py, and the
combination in tests/integration/test_aa1381_e2e_quick_add.py. All names are invented.
"""

from __future__ import annotations

from typing import Any

import asyncpg
import pytest

from app.auth import e2e_staff, e2e_staff_bodies, e2e_staff_supply
from tests.staff_tokens import BOOKING_STAFF_CLIENT, LocalCis
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa911_preview_cap import IDENTITY_SELECT, auth, cognito_row
from tests.unit.test_aa1091_e2e_pricing_pair import CHECKER, MAKER, _client, _detail, _staff_calls

STAFF = e2e_staff.E2E_BOOKING_STAFF_EMAIL
CUSTOM = e2e_staff.E2E_CUSTOM_MAKER_EMAIL
GROUPS = {STAFF: ["booking-sales"], MAKER: ["cis-customer_success", "booking-contracting"],
          CHECKER: ["booking-contracting"], CUSTOM: ["cis-custom", "booking-custom"]}  # fmt: skip
ROLE = {STAFF: "sales", MAKER: "contracting", CHECKER: "contracting", CUSTOM: "contracting"}
SUPPLIER = "5e6f7a8b-9c0d-4e1f-8a2b-3c4d5e6f7a8b"
TOUR = "0c35c80e-571f-45b6-8ce4-5bf63bb8972a"
SUPPLIER_GUARD = "s.company_name LIKE 'SYNTHETIC%' AS is_synthetic"
PLANS_GUARD = "tp.source_id = ANY($1::text[])"
PLAN_OPEN_GUARD = "AS plan_open"  # e2e_staff_supply.PACKAGE_PLAN_OPEN_SQL: no real supplier prices the plan
TOURS_GUARD = "AS tours_open"  # e2e_staff_supply.CONTRACT_TOURS_OPEN_SQL: the tours a publish relinks
CONTRACT = "3c4d5e6f-7a8b-4c9d-8e1f-2a3b4c5d6e7f"
QUICK = {
    "company_name": "SYNTHETIC quick DMC S307 (not real)",
    "country_code": "VN",
    "contact_email": "ops@example.invalid",
    "currency": "USD",
    "payment_terms": {"basis": "deposit_balance", "deposit_percent": 30, "due_days": 20},
}
PRICE = {
    "tour_key": TOUR,
    "currency": "USD",
    "valid_from": "2031-01-01",
    "valid_to": "2031-12-31",
    "nets": [{"pax_min": 2, "pax_max": 3, "net": 410}, {"pax_min": 4, "pax_max": None, "net": "350"}],
    "single_supplement": 90,
    "child_net": None,
}
ROUTE = e2e_staff.PACKAGE_PRICE[1]


@pytest.fixture(autouse=True)
def dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "dev")


def _row(email: str) -> dict[str, Any]:
    return {**cognito_row(ROLE[email]), "email": email, "name": email.split("@")[0], "cis_role": None}


def _post(email: str, conn: ScriptedConn, path: str, body: Any) -> Any:
    cis = LocalCis()
    token = cis.workforce.token(GROUPS[email], email=email, client_id=BOOKING_STAFF_CLIENT)
    with _client(cis, conn) as c:
        return c.post(path, json=body, headers=auth(token))


def _quick(email: str, conn: ScriptedConn, body: Any = None) -> Any:
    return _post(email, conn, "/booking/suppliers/quick-add", QUICK if body is None else body)


def _price(email: str, conn: ScriptedConn, ref: str = SUPPLIER, body: Any = None, query: str = "") -> Any:
    return _post(email, conn, f"/booking/suppliers/{ref}/package-price{query}", PRICE if body is None else body)


def _reached_route(r: Any, conn: ScriptedConn) -> None:
    detail = _detail(r)
    assert r.status_code != 422 or detail == "invalid_payment_terms", r.text  # the service's own answer on the fake DB
    assert detail != "forbidden", r.text  # supply.write of the contracting role
    assert not isinstance(detail, str) or not detail.startswith("e2e_"), r.text
    flat = [sql for sql, _ in conn.calls]
    assert len(flat) > flat.index(_staff_calls(conn)[0]) + 1  # the route ran past the staff dependency


# ── the module ──────────────────────────────────────────────────────────────────────────────────


def test_both_writes_belong_to_the_pricing_maker_only_with_no_grant() -> None:
    for write in (e2e_staff.QUICK_ADD, e2e_staff.PACKAGE_PRICE):
        who = {email for email, w in e2e_staff.E2E_WRITERS.items() if write in w.writes}
        assert who == {MAKER}, write
        assert not any(write in w.grants for w in e2e_staff.E2E_WRITERS.values())  # contracting holds supply.write
    assert e2e_staff.QUICK_ADD[1] in e2e_staff.NEW_RECORD
    assert e2e_staff.PACKAGE_PRICE[1] in e2e_staff.RECORD_CHECKED
    assert e2e_staff.BODY_CHECKS[e2e_staff.QUICK_ADD] is e2e_staff_bodies.quick_add_body_ok
    assert e2e_staff.BODY_CHECKS[e2e_staff.PACKAGE_PRICE] is e2e_staff_bodies.package_price_body_ok


def test_the_quick_added_dmc_is_reachable_by_the_cleanup_and_the_checker() -> None:
    # A Quick add DMC is created by the maker with a marked name: the A10e-3 supplier rule then covers its deactivate
    # (maker) and its activation (checker); its draft's publish / expire is record checked (CONTRACT_SYNTHETIC_SQL
    # follows the supplier, and a publish checks the tours it relinks: see the contract tests below).
    maker, checker = e2e_staff.E2E_WRITERS[MAKER], e2e_staff.E2E_WRITERS[CHECKER]
    assert e2e_staff.SUPPLIER_DEACTIVATE in maker.writes
    assert {e2e_staff.SUPPLIER_ACTIVATE, e2e_staff.CONTRACT_STATUS} <= checker.writes
    for write in (e2e_staff.SUPPLIER_DEACTIVATE, e2e_staff.SUPPLIER_ACTIVATE):
        assert e2e_staff.SYNTHETIC_SQL[write[1]][1] == e2e_staff.SUPPLIER_SYNTHETIC_SQL
        assert e2e_staff.SYNTHETIC_SQL_ARGS[write[1]] == (MAKER,)
    assert e2e_staff.CONTRACT_STATUS[1] in e2e_staff.RECORD_CHECKED
    assert e2e_staff.CONTRACT_STATUS[1] not in e2e_staff.SYNTHETIC_SQL


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        (QUICK, True),
        ({**QUICK, "payment_terms": {"basis": "prepayment"}}, True),
        ({**QUICK, "contact_email": "OPS@Example.Invalid "}, True),
        ({**QUICK, "company_name": "Saigon Lotus Travel"}, False),  # an unmarked name
        ({**QUICK, "company_name": "synthetic lower case"}, False),
        ({**QUICK, "contact_email": "ops@example.com"}, False),  # a deliverable domain
        ({**QUICK, "contact_email": "ops@mail.example.invalid"}, False),
        ({**QUICK, "contact_email": "ops@example.invalid.com"}, False),
        ({**QUICK, "contact_email": "@example.invalid"}, False),
        ({**QUICK, "contact_email": None}, False),
        ({k: v for k, v in QUICK.items() if k != "contact_email"}, False),
        ({**QUICK, "internal_notes": "x"}, False),
        ({**QUICK, "payment_terms": {"basis": "prepayment", "note": "x"}}, False),
        ({**QUICK, "payment_terms": {"due_days": 20}}, False),
        ({**QUICK, "payment_terms": "net 20"}, False),
        (None, False),
        ([QUICK], False),
    ],
)
def test_the_quick_add_body(body: Any, ok: bool) -> None:
    assert e2e_staff_bodies.quick_add_body_ok(body) is ok


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        (PRICE, True),
        ({"tour_key": TOUR}, True),
        ({**PRICE, "notes": None}, True),
        ({**PRICE, "notes": "call the DMC"}, False),  # no free text
        ({**PRICE, "tour_key": 7}, False),
        ({k: v for k, v in PRICE.items() if k != "tour_key"}, False),
        ({**PRICE, "status": "published"}, False),
        (None, False),
    ],
)
def test_the_package_price_body(body: Any, ok: bool) -> None:
    assert e2e_staff_bodies.package_price_body_ok(body) is ok


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("ref", "sql_end", "key"),
    [(SUPPLIER, "WHERE s.id = $1::uuid", SUPPLIER), ("sup-000381", "WHERE s.code = $1", "SUP-000381")],
)
async def test_the_package_price_checks_the_dmc_and_the_plan(ref: str, sql_end: str, key: str) -> None:
    conn = ScriptedConn().on(SUPPLIER_GUARD, True).on(PLANS_GUARD, True).on(PLAN_OPEN_GUARD, True)
    assert await e2e_staff.is_synthetic_record(conn, ROUTE, {"supplier_ref": ref}, PRICE) is True
    [(supplier_sql, supplier_args)] = [(sql, args) for sql, args in conn.calls if SUPPLIER_GUARD in sql]
    assert supplier_sql.endswith(sql_end) and supplier_args == (key, MAKER)
    assert conn.sql(PLANS_GUARD) == [([TOUR], 1)]
    assert conn.sql(PLAN_OPEN_GUARD) == [(TOUR, MAKER)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("dmc", "plan", "open_"),
    [
        (False, True, True),
        (None, True, True),
        (True, False, True),
        (True, None, True),
        (True, True, False),  # a real DMC's package or a real supplier's component prices the tour today
        (True, True, None),
    ],
)
async def test_a_real_dmc_or_a_real_tour_is_refused(dmc: Any, plan: Any, open_: Any) -> None:
    conn = ScriptedConn().on(SUPPLIER_GUARD, dmc).on(PLANS_GUARD, plan).on(PLAN_OPEN_GUARD, open_)
    assert await e2e_staff.is_synthetic_record(conn, ROUTE, {"supplier_ref": SUPPLIER}, PRICE) is False


@pytest.mark.asyncio
async def test_an_upper_case_tour_key_is_checked_in_its_canonical_form() -> None:
    conn = ScriptedConn().on(SUPPLIER_GUARD, True).on(PLANS_GUARD, True).on(PLAN_OPEN_GUARD, True)
    body = {**PRICE, "tour_key": TOUR.upper()}
    assert await e2e_staff.is_synthetic_record(conn, ROUTE, {"supplier_ref": SUPPLIER}, body) is True
    assert conn.sql(PLANS_GUARD) == [([TOUR], 1)]
    assert conn.sql(PLAN_OPEN_GUARD) == [(TOUR, MAKER)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tour",
    [
        "TOUR-SKU-0381",
        "",
        "not-a-uuid",
        # uuid.UUID reads these as TOUR, the route's tour lookup does not (it would try them as a CIS SKU)
        "{" + TOUR + "}",
        "urn:uuid:" + TOUR,
        TOUR.replace("-", ""),
        " " + TOUR,
        TOUR + "\n",
    ],
)
async def test_a_tour_key_that_is_not_a_plan_uuid_counts_as_real(tour: str) -> None:
    conn = ScriptedConn().on(SUPPLIER_GUARD, True).on(PLANS_GUARD, True).on(PLAN_OPEN_GUARD, True)
    body = {**PRICE, "tour_key": tour}
    assert await e2e_staff.is_synthetic_record(conn, ROUTE, {"supplier_ref": SUPPLIER}, body) is False
    assert conn.sql(PLANS_GUARD) == [] and conn.sql(PLAN_OPEN_GUARD) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("ref", ["SUP-12", "Saigon Lotus Travel", "", None, "x" * 70])
async def test_a_bad_supplier_reference_counts_as_real_without_a_query(ref: Any) -> None:
    conn = ScriptedConn()
    assert await e2e_staff.is_synthetic_record(conn, ROUTE, {"supplier_ref": ref}, PRICE) is False
    assert conn.calls == []


# ── the checker's publish of the maker's draft (CONTRACT_STATUS, record checked since A10e-9) ─────────────────


STATUS = e2e_staff.CONTRACT_STATUS[1]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("contract", "tours", "ok"),
    [(True, True, True), (True, False, False), (True, None, False), (False, True, False), (None, True, False)],
)
async def test_a_publish_checks_the_contract_and_the_tours_it_relinks(contract: Any, tours: Any, ok: bool) -> None:
    conn = ScriptedConn().on(SUPPLIER_GUARD, contract).on(TOURS_GUARD, tours)
    body = {"status": "published"}
    assert await e2e_staff.is_synthetic_record(conn, STATUS, {"contract_id": CONTRACT}, body) is ok
    assert conn.sql(SUPPLIER_GUARD) == [(CONTRACT, MAKER)]
    assert conn.sql(TOURS_GUARD) == ([(CONTRACT, MAKER)] if contract else [])


@pytest.mark.asyncio
@pytest.mark.parametrize("contract", [True, False])
async def test_an_expire_checks_the_contract_only(contract: bool) -> None:
    # The cleanup ends the maker's draft even when a tour of it is now priced elsewhere.
    conn = ScriptedConn().on(SUPPLIER_GUARD, contract).on(TOURS_GUARD, False)
    body = {"status": "expired"}
    assert await e2e_staff.is_synthetic_record(conn, STATUS, {"contract_id": CONTRACT}, body) is contract
    assert conn.sql(TOURS_GUARD) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("ref", ["SUP-000381", "", None, "{" + CONTRACT + "}x"])
async def test_a_contract_that_is_not_a_uuid_counts_as_real_without_a_query(ref: Any) -> None:
    conn = ScriptedConn().on(SUPPLIER_GUARD, True).on(TOURS_GUARD, True)
    body = {"status": "published"}
    assert await e2e_staff.is_synthetic_record(conn, STATUS, {"contract_id": ref}, body) is False
    assert conn.calls == []


@pytest.mark.asyncio
async def test_a_database_error_counts_as_real() -> None:
    class Broken(ScriptedConn):
        async def fetchval(self, sql: str, *args: Any, **kw: Any) -> Any:
            raise asyncpg.PostgresError("down")

    assert await e2e_staff_supply.check_record(Broken(), ROUTE, {"supplier_ref": SUPPLIER}, PRICE) is False


# ── the real app: Quick add ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("email", [CHECKER, STAFF, CUSTOM])
def test_other_identities_never_quick_add(email: str) -> None:
    conn = ScriptedConn()
    r = _quick(email, conn)
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_read_only")
    assert conn.calls == []


@pytest.mark.parametrize(
    "body",
    [
        {**QUICK, "company_name": "Saigon Lotus Travel"},
        {**QUICK, "contact_email": "ops@example.com"},
        {**QUICK, "payment_terms": {"basis": "prepayment", "note": "x"}},
    ],
)
def test_another_quick_add_body_is_403_before_any_db_access(body: Any) -> None:
    conn = ScriptedConn()
    r = _quick(MAKER, conn, body)
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_read_only")
    assert conn.calls == []


def test_a_marked_quick_add_reaches_the_route_without_a_record_lookup() -> None:
    conn = ScriptedConn().on(IDENTITY_SELECT, _row(MAKER))
    r = _quick(MAKER, conn)
    _reached_route(r, conn)
    assert conn.sql(SUPPLIER_GUARD) == []  # a new record: the body check was the whole check


# ── the real app: package price ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("email", [CHECKER, STAFF, CUSTOM])
def test_other_identities_never_save_a_package_price(email: str) -> None:
    conn = ScriptedConn()
    r = _price(email, conn)
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_read_only")
    assert conn.calls == []


def test_a_package_price_with_notes_is_403_before_any_db_access() -> None:
    conn = ScriptedConn()
    r = _price(MAKER, conn, body={**PRICE, "notes": "call the DMC"})
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_read_only")
    assert conn.calls == []


@pytest.mark.parametrize("query", ["", "?dry_run=true"])
@pytest.mark.parametrize(
    ("dmc", "plan", "open_"), [(False, True, True), (True, False, True), (True, True, False), (None, None, None)]
)
def test_a_real_dmc_or_tour_is_refused_before_the_staff_sync(query: str, dmc: Any, plan: Any, open_: Any) -> None:
    conn = ScriptedConn().on(SUPPLIER_GUARD, dmc).on(PLANS_GUARD, plan).on(PLAN_OPEN_GUARD, open_)
    conn.on(IDENTITY_SELECT, _row(MAKER))
    r = _price(MAKER, conn, query=query)
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_synthetic_only")
    assert _staff_calls(conn) == []


@pytest.mark.parametrize("query", ["", "?dry_run=true"])
def test_a_synthetic_dmc_and_tour_reach_the_route(query: str) -> None:
    conn = ScriptedConn().on(SUPPLIER_GUARD, True).on(PLANS_GUARD, True).on(PLAN_OPEN_GUARD, True)
    conn.on(IDENTITY_SELECT, _row(MAKER))
    r = _price(MAKER, conn, query=query)
    _reached_route(r, conn)
    assert conn.sql(SUPPLIER_GUARD) == [(SUPPLIER, MAKER)]
    assert conn.sql(PLANS_GUARD) == [([TOUR], 1)]
    assert conn.sql(PLAN_OPEN_GUARD) == [(TOUR, MAKER)]
