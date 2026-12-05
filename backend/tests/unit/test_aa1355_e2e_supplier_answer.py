"""S305 (root ADR 0006a A10e-7): the Dev-only E2E staff identity and the pricing maker record a supplier's answer to a
booking request (``POST /booking/b2b-desk/supplier-requests/{ref}/answer``) only for a synthetic supplier of the E2E
pricing maker AND a synthetic agency (:mod:`app.auth.e2e_staff`, :mod:`app.auth.e2e_staff_supply`,
:mod:`app.auth.e2e_staff_bodies`).

Through the real app with local RSA keys + fake JWKS and a scripted pool (no network, no DB):

- the body is the route's own fields with a marked supplier reference (a decline: none), else 403 ``e2e_read_only``
  before any DB access; the finance and checker identities never answer;
- a request whose supplier or agency is not synthetic, an unknown request, a bad reference or a database error is 403
  ``e2e_synthetic_only`` before the staff row sync (one query, by id or ``SR-`` code);
- a synthetic request reaches the route (the ``b2b_desk.write`` gate of the identity's own role), whose audit row and
  ``answered_by`` name the identity.

The SQL itself runs on PostgreSQL in tests/integration/test_aa1355_e2e_supplier_answer.py. All names are invented.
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
FINANCE = e2e_staff.E2E_FINANCE_MAKER_EMAIL
GROUPS = {STAFF: ["booking-sales"], MAKER: ["cis-customer_success", "booking-contracting"],
          CHECKER: ["booking-contracting"], FINANCE: ["booking-finance"]}  # fmt: skip
ROLE = {STAFF: "sales", MAKER: "contracting", CHECKER: "contracting", FINANCE: "finance"}
REQUEST = "2d3e4f5a-6b7c-4d8e-9f0a-1b2c3d4e5f6a"
GUARD = "FROM booking.supplier_requests r JOIN booking.suppliers s"
ANSWER = {"outcome": "confirmed_new_net", "supplier_ref": "SYNTHETIC-R3-0001", "new_net_amount": "1500000.00",
          "new_net_currency": "VND"}  # fmt: skip
ROUTE = e2e_staff.SUPPLIER_REQUEST_ANSWER[1]


@pytest.fixture(autouse=True)
def dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "dev")


def _token(cis: LocalCis, email: str) -> str:
    return cis.workforce.token(GROUPS[email], email=email, client_id=BOOKING_STAFF_CLIENT)


def _row(email: str) -> dict[str, Any]:
    return {**cognito_row(ROLE[email]), "email": email, "name": email.split("@")[0], "cis_role": None}


def _post(email: str, conn: ScriptedConn, ref: str = REQUEST, body: Any = None) -> Any:
    cis = LocalCis()
    with _client(cis, conn) as c:
        return c.post(f"/booking/b2b-desk/supplier-requests/{ref}/answer", json=ANSWER if body is None else body,
                      headers=auth(_token(cis, email)))  # fmt: skip


# ── the module ──────────────────────────────────────────────────────────────────────────────────


def test_the_answer_is_a_record_checked_write_of_the_staff_identity_and_the_pricing_maker() -> None:
    who = {email for email, w in e2e_staff.E2E_WRITERS.items() if e2e_staff.SUPPLIER_REQUEST_ANSWER in w.writes}
    assert who == {STAFF, MAKER}
    assert ROUTE in e2e_staff.RECORD_CHECKED
    assert e2e_staff.BODY_CHECKS[e2e_staff.SUPPLIER_REQUEST_ANSWER] is e2e_staff_bodies.answer_body_ok
    assert not any(e2e_staff.SUPPLIER_REQUEST_ANSWER in w.grants for w in e2e_staff.E2E_WRITERS.values())  # no grant


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        (ANSWER, True),
        ({"outcome": "confirmed", "supplier_ref": "SYNTHETIC-OK-7"}, True),
        ({"outcome": "declined", "decline_code": "sold_out"}, True),
        ({"outcome": "confirmed", "supplier_ref": "LODGE-REF-7"}, False),  # an unmarked reference
        ({"outcome": "confirmed"}, False),
        ({"outcome": "declined", "decline_code": "other", "supplier_ref": "SYNTHETIC-X"}, False),
        ({**ANSWER, "note": "call back"}, False),
        ({"outcome": "accepted", "supplier_ref": "SYNTHETIC-1"}, False),
        (None, False),
    ],
)
def test_the_answer_body(body: Any, ok: bool) -> None:
    assert e2e_staff_bodies.answer_body_ok(body) is ok


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("ref", "sql_end", "key"),
    [(REQUEST, "WHERE r.id = $1::uuid", REQUEST), ("sr-001355", "WHERE r.code = $1", "SR-001355")],
)
async def test_the_check_is_one_query_by_id_or_code(ref: str, sql_end: str, key: str) -> None:
    conn = ScriptedConn().on(GUARD, True)
    assert await e2e_staff.is_synthetic_record(conn, ROUTE, {"ref": ref}, ANSWER) is True
    [(sql, args)] = conn.calls
    assert sql.endswith(sql_end) and args == (key, MAKER)
    assert "t.is_synthetic IS TRUE" in sql and "LIKE 'SYNTHETIC%'" in sql  # both the agency and the supplier


@pytest.mark.asyncio
@pytest.mark.parametrize("ref", ["SR-12", "Invented Lodge", "", None, "x" * 70])
async def test_a_bad_reference_counts_as_real_without_a_query(ref: Any) -> None:
    conn = ScriptedConn()
    assert await e2e_staff.is_synthetic_record(conn, ROUTE, {"ref": ref}, ANSWER) is False
    assert conn.calls == []


@pytest.mark.asyncio
async def test_a_database_error_counts_as_real() -> None:
    class Broken(ScriptedConn):
        async def fetchval(self, sql: str, *args: Any, **kw: Any) -> Any:
            raise asyncpg.PostgresError("down")

    assert await e2e_staff_supply.check_record(Broken(), ROUTE, {"ref": REQUEST}, ANSWER) is False


# ── the real app ────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("email", [CHECKER, FINANCE])
def test_other_identities_never_answer(email: str) -> None:
    conn = ScriptedConn()
    r = _post(email, conn)
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_read_only")
    assert conn.calls == []


@pytest.mark.parametrize("body", [{"outcome": "confirmed", "supplier_ref": "LODGE-REF-7"}, {**ANSWER, "x": 1}])
def test_another_body_is_403_before_any_db_access(body: Any) -> None:
    conn = ScriptedConn()
    r = _post(STAFF, conn, body=body)
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_read_only")
    assert conn.calls == []


@pytest.mark.parametrize("email", [STAFF, MAKER])
@pytest.mark.parametrize("synthetic", [False, None])
def test_a_real_supplier_or_agency_is_refused_before_the_staff_sync(email: str, synthetic: Any) -> None:
    conn = ScriptedConn().on(GUARD, synthetic).on(IDENTITY_SELECT, _row(email))
    r = _post(email, conn)
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_synthetic_only")
    assert _staff_calls(conn) == [] and len(conn.calls) == 1


@pytest.mark.parametrize("email", [STAFF, MAKER])
def test_a_synthetic_request_reaches_the_route(email: str) -> None:
    conn = ScriptedConn().on(GUARD, True).on(IDENTITY_SELECT, _row(email))
    r = _post(email, conn)
    detail = _detail(r)
    assert r.status_code != 422, r.text
    assert detail != "forbidden", r.text  # b2b_desk.write of the identity's own role
    assert not isinstance(detail, str) or not detail.startswith("e2e_"), r.text
    flat = [sql for sql, _ in conn.calls]
    assert len(flat) > flat.index(_staff_calls(conn)[0]) + 1  # the route ran past the staff dependency
