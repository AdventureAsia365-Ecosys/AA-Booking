"""AA-1364 (S321, root ADR 0006a A10e-14): the "supplier bill paid, then close" proof with the Dev-only E2E identities
(:mod:`app.auth.e2e_staff`, :mod:`app.auth.e2e_staff_finance`, :mod:`app.auth.e2e_staff_bodies`).

- the A10e-2 pricing checker approves a synthetic bill the A10h E2E owner entered, as it approves the pricing maker's;
- the A10e finance maker records the payout of such a bill, holding ``payout.write`` for that request only, with a
  marked bank-transfer reference and nothing else;
- the A10e finance checker closes a trip case of an agency CIS marks synthetic (no grant: finance closes);
- a real record is 403 ``e2e_synthetic_only`` before the staff row sync; every other identity, and every neighbour
  write, is 403 ``e2e_read_only`` before any DB access;
- maker-checker stays the service's: an E2E session never self-approves, so the identity that entered or approved the
  bill never records its payout.

Through the real app with local RSA keys + fake JWKS and a scripted pool (no network, no DB). The SQL itself runs on
PostgreSQL in tests/integration/test_aa1175_e2e_policy_bills.py. All names are invented.
"""

from __future__ import annotations

from typing import Any

import asyncpg
import pytest
from fastapi import HTTPException

from app.auth import e2e_owner, e2e_staff, e2e_staff_finance
from app.auth.staff import PERMISSIONS, Staff
from app.errors import Forbidden
from app.ops import bill_approvals
from tests.staff_tokens import BOOKING_STAFF_CLIENT, LocalCis
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa911_preview_cap import IDENTITY_SELECT, auth, cognito_row
from tests.unit.test_aa1087_e2e_writers import CHECKER as FIN_CHECKER
from tests.unit.test_aa1087_e2e_writers import MAKER as FIN_MAKER
from tests.unit.test_aa1087_e2e_writers import STAFF
from tests.unit.test_aa1091_e2e_pricing_pair import CHECKER as PRICING_CHECKER
from tests.unit.test_aa1091_e2e_pricing_pair import MAKER as PRICING_MAKER
from tests.unit.test_aa1091_e2e_pricing_pair import _client, _detail
from tests.unit.test_aa1175_e2e_policy_bills import APPROVE_BILL, BILL, BILL_GUARD, CASE, CASE_GUARD

GROUPS = {
    FIN_MAKER: ["booking-finance"],
    FIN_CHECKER: ["booking-finance"],
    STAFF: ["booking-sales"],
    PRICING_MAKER: ["cis-customer_success", "booking-contracting"],
    PRICING_CHECKER: ["booking-contracting"],
}
ROLE = {FIN_MAKER: "finance", FIN_CHECKER: "finance", STAFF: "sales"}
PAYOUT_BODY = {"amount": "60.00", "method": "bank_transfer", "paid_on": "2031-03-20", "reference": "SYNTHETIC-PAY-1"}
IDEM = {"Idempotency-Key": "synthetic-payout-check-0001"}
PAY_BILL = ("POST", f"/booking/supplier-bills/{BILL}/payouts", PAYOUT_BODY)
CLOSE_CASE = ("POST", f"/booking/trip-cases/{CASE}/close", None)
NEW = (e2e_staff.BILL_PAYOUT, e2e_staff.CASE_CLOSE)


@pytest.fixture(autouse=True)
def dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "dev")


def _token(cis: LocalCis, email: str) -> str:
    return cis.workforce.token(GROUPS[email], email=email, client_id=BOOKING_STAFF_CLIENT)


def _row(email: str) -> dict[str, Any]:
    return {
        **cognito_row(ROLE.get(email, "contracting")),
        "email": email,
        "name": email.split("@")[0],
        "cis_role": None,
    }


def _staff_calls(conn: ScriptedConn) -> list[str]:
    return [sql for sql, _ in conn.calls if IDENTITY_SELECT in sql]


def _send(email: str, request_: tuple[str, str, Any], conn: ScriptedConn) -> Any:
    method, path, body = request_
    cis = LocalCis()
    with _client(cis, conn) as c:
        return c.request(method, path, json=body, headers={**auth(_token(cis, email)), **IDEM})


# ── the module ──────────────────────────────────────────────────────────────────────────────────


def test_the_routes_are_the_live_templates() -> None:
    assert e2e_staff.BILL_PAYOUT == ("POST", "/booking/supplier-bills/{bill}/payouts")
    assert e2e_staff.CASE_CLOSE == ("POST", "/booking/trip-cases/{case_ref}/close")


def test_the_payout_and_the_close_are_split_and_held_by_no_one_else() -> None:
    maker, checker = e2e_staff.E2E_WRITERS[FIN_MAKER], e2e_staff.E2E_WRITERS[FIN_CHECKER]
    assert maker.writes & set(NEW) == {e2e_staff.BILL_PAYOUT}
    assert checker.writes & set(NEW) == {e2e_staff.CASE_CLOSE}
    for email, writer in e2e_staff.E2E_WRITERS.items():
        if email not in (FIN_MAKER, FIN_CHECKER):
            assert not (writer.writes & set(NEW)), email
    # payout.write stays admin only: the maker holds it for the payout request alone; finance closes by its role.
    assert PERMISSIONS["payout.write"] == frozenset({"admin"})
    assert "finance" in PERMISSIONS["trip_case.approve_close"]
    assert maker.grants_for(*e2e_staff.BILL_PAYOUT) == frozenset({"payout.write"})
    assert maker.grants_for(*e2e_staff.PAYMENT_RECORD) == frozenset()
    assert maker.grants_for("GET", e2e_staff.BILL_PAYOUT[1]) == frozenset()
    assert dict(checker.grants) == {}
    # Neither finance identity enters or approves a bill; the pricing pair never pays or closes.
    for writer in (maker, checker):
        assert not writer.writes & {e2e_staff.BILL_CREATE, e2e_staff.BILL_APPROVE}
    assert {e2e_staff.BILL_PAYOUT[1], e2e_staff.CASE_CLOSE[1]} <= e2e_staff.FINANCE_CHECKED


@pytest.mark.parametrize(
    ("write", "body", "ok"),
    [
        (e2e_staff.BILL_PAYOUT, PAYOUT_BODY, True),
        (e2e_staff.BILL_PAYOUT, {**PAYOUT_BODY, "reference": " SYNTHETIC-PAY-2"}, True),
        (e2e_staff.BILL_PAYOUT, {**PAYOUT_BODY, "reference": "TT-2031-0042"}, False),
        (e2e_staff.BILL_PAYOUT, {**PAYOUT_BODY, "reference": None}, False),
        (e2e_staff.BILL_PAYOUT, {k: v for k, v in PAYOUT_BODY.items() if k != "reference"}, False),
        (e2e_staff.BILL_PAYOUT, {**PAYOUT_BODY, "method": "cash"}, False),
        (e2e_staff.BILL_PAYOUT, {**PAYOUT_BODY, "note": "paid at the lodge"}, False),
        (e2e_staff.BILL_PAYOUT, {**PAYOUT_BODY, "allow_duplicate_reference": True}, False),
        (e2e_staff.BILL_PAYOUT, None, False),
        (e2e_staff.BILL_PAYOUT, [PAYOUT_BODY], False),
        (e2e_staff.CASE_CLOSE, None, True),
        (e2e_staff.CASE_CLOSE, {}, True),
        (e2e_staff.CASE_CLOSE, {"note": "SYNTHETIC"}, False),
    ],
)
def test_the_body_checks(write: tuple[str, str], body: Any, ok: bool) -> None:
    writer = e2e_staff.E2E_WRITERS[FIN_MAKER if write == e2e_staff.BILL_PAYOUT else FIN_CHECKER]
    if ok:
        e2e_staff.check_body(writer, *write, body)
    else:
        with pytest.raises(HTTPException) as err:
            e2e_staff.check_body(writer, *write, body)
        assert err.value.detail == "e2e_read_only"


def test_a_body_check_binds_only_the_identity_that_holds_the_write() -> None:
    # The custom-role maker's payout probe (A10g) is answered 403 forbidden by check_probe, not by the finance maker's
    # body check (tests/unit/test_aa1155_custom_roles.py); every other identity is refused by check_session first.
    custom = e2e_staff.E2E_WRITERS[e2e_staff.E2E_CUSTOM_MAKER_EMAIL]
    e2e_staff.check_body(custom, *e2e_staff.BILL_PAYOUT, {})
    with pytest.raises(HTTPException):
        e2e_staff.check_body(e2e_staff.E2E_WRITERS[FIN_MAKER], *e2e_staff.BILL_PAYOUT, {})


@pytest.mark.asyncio
@pytest.mark.parametrize(("ref", "bound"), [(BILL, BILL), ("bil-000042", "BIL-000042")])
@pytest.mark.parametrize("route", [e2e_staff.BILL_APPROVE[1], e2e_staff.BILL_PAYOUT[1]])
async def test_the_approval_and_the_payout_read_the_same_synthetic_bill_rule(route: str, ref: str, bound: str) -> None:
    conn = ScriptedConn().on(BILL_GUARD, True)
    assert await e2e_staff.is_synthetic_record(conn, route, {"bill": ref}) is True
    # The pricing maker's or the E2E owner's bill, of the maker's synthetic supplier, on a synthetic agency's case.
    assert conn.sql(BILL_GUARD) == [(bound, e2e_staff.E2E_PRICING_MAKER_EMAIL, e2e_owner.E2E_OWNER_EMAIL)]
    assert "lower(cu.email) IN ($2, $3)" in e2e_staff_finance.BILL_SQL


@pytest.mark.asyncio
@pytest.mark.parametrize(("ref", "bound"), [(CASE, CASE), ("tc-000123", "TC-000123")])
@pytest.mark.parametrize("answer", [True, False, None])
async def test_a_close_is_one_query_on_the_case_s_agency(ref: str, bound: str, answer: Any) -> None:
    conn = ScriptedConn().on(CASE_GUARD, answer)
    assert await e2e_staff.is_synthetic_record(conn, e2e_staff.CASE_CLOSE[1], {"case_ref": ref}) is (answer is True)
    assert conn.sql(CASE_GUARD) == [(bound,)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("route", "params"),
    [
        (e2e_staff.BILL_PAYOUT[1], {"bill": "SPO-000042"}),
        (e2e_staff.BILL_PAYOUT[1], {}),
        (e2e_staff.CASE_CLOSE[1], {"case_ref": "Lotus booking 12"}),
        (e2e_staff.CASE_CLOSE[1], {"case_ref": "BIL-000042"}),
        (e2e_staff.CASE_CLOSE[1], {}),
    ],
)
async def test_a_bad_reference_counts_as_real_without_a_query(route: str, params: dict[str, Any]) -> None:
    conn = ScriptedConn().on(BILL_GUARD, True).on(CASE_GUARD, True)
    assert await e2e_staff.is_synthetic_record(conn, route, params) is False
    assert conn.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("route", "params"), [(e2e_staff.BILL_PAYOUT[1], {"bill": BILL}), (e2e_staff.CASE_CLOSE[1], {"case_ref": CASE})]
)
async def test_a_database_error_counts_as_real(route: str, params: dict[str, Any]) -> None:
    class Broken(ScriptedConn):
        async def fetchval(self, sql: str, *args: Any, **kw: Any) -> Any:
            raise asyncpg.PostgresError("down")

    assert await e2e_staff.is_synthetic_record(Broken(), route, params) is False


# ── maker-checker stays the service's ───────────────────────────────────────────────────────────────


def _payer(key: str) -> Staff:
    return Staff(
        key, FIN_MAKER, "maker", "finance", True, None, cognito_sub="sub-1364",
        e2e_grants=frozenset({"payout.write"}), e2e_writer="finance_maker",
    )  # fmt: skip


@pytest.mark.asyncio
@pytest.mark.parametrize("column", ["created_by", "facts_edited_by", "approved_by"])
async def test_the_e2e_payer_never_pays_a_bill_it_entered_edited_or_approved(column: str) -> None:
    bill = {"code": "BIL-000042", "created_by": "cog:owner", "facts_edited_by": "cog:owner", "approved_by": "cog:chk"}
    bill[column] = "cog:payer"
    conn = ScriptedConn()
    with pytest.raises(Forbidden) as err:
        await bill_approvals.payer_checks(conn, _payer("cog:payer"), bill)  # type: ignore[arg-type]
    assert err.value.code == "maker_checker"
    assert conn.calls == []  # an E2E session is never the business owner: no marker read


# ── the real app ────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("email", "request_"),
    [
        # The payout and the close are the finance pair's, each one identity's only.
        (FIN_CHECKER, PAY_BILL),
        (FIN_MAKER, CLOSE_CASE),
        (STAFF, PAY_BILL),
        (STAFF, CLOSE_CASE),
        (PRICING_MAKER, PAY_BILL),
        (PRICING_MAKER, CLOSE_CASE),
        (PRICING_CHECKER, PAY_BILL),
        (PRICING_CHECKER, CLOSE_CASE),
        # The finance pair never enters or approves a bill.
        (FIN_MAKER, APPROVE_BILL),
        (FIN_CHECKER, APPROVE_BILL),
        # Bad bodies, and the neighbour money writes.
        (FIN_MAKER, ("POST", f"/booking/supplier-bills/{BILL}/payouts", {**PAYOUT_BODY, "reference": "TT-0042"})),
        (FIN_MAKER, ("POST", f"/booking/supplier-bills/{BILL}/payouts", {**PAYOUT_BODY, "note": "x"})),
        (FIN_MAKER, ("POST", f"/booking/supplier-bills/{BILL}/early-payout", {"reason": "SYNTHETIC"})),
        (FIN_MAKER, ("POST", f"/booking/supplier-bills/{BILL}/early-payout/approve", None)),
        (FIN_MAKER, ("POST", f"/booking/supplier-payouts/{BILL}/void", {"reason": "SYNTHETIC"})),
        (FIN_MAKER, ("POST", f"/booking/supplier-bills/{BILL}/cancel", {"reason": "SYNTHETIC"})),
        (FIN_CHECKER, ("POST", f"/booking/trip-cases/{CASE}/close", {"note": "x"})),
        (FIN_CHECKER, ("POST", f"/booking/trip-cases/{CASE}/status", {"status": "completed"})),
    ],
)
def test_other_identities_and_neighbour_writes_are_403_before_any_db_access(
    email: str, request_: tuple[str, str, Any]
) -> None:
    conn = ScriptedConn()
    r = _send(email, request_, conn)
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_read_only"), request_[1]
    assert conn.calls == []


@pytest.mark.parametrize("synthetic", [False, None])
@pytest.mark.parametrize(
    ("email", "request_", "guard"), [(FIN_MAKER, PAY_BILL, BILL_GUARD), (FIN_CHECKER, CLOSE_CASE, CASE_GUARD)]
)
def test_a_real_record_is_refused_before_the_staff_sync(
    email: str, request_: tuple[str, str, Any], guard: str, synthetic: Any
) -> None:
    conn = ScriptedConn().on(guard, synthetic).on(IDENTITY_SELECT, _row(email))
    r = _send(email, request_, conn)
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_synthetic_only"), request_[1]
    assert _staff_calls(conn) == [] and len(conn.calls) == 1


@pytest.mark.parametrize(
    ("email", "request_", "guard"),
    [
        (FIN_MAKER, PAY_BILL, BILL_GUARD),
        (FIN_CHECKER, CLOSE_CASE, CASE_GUARD),
        (PRICING_CHECKER, APPROVE_BILL, BILL_GUARD),  # the owner's bill reads the same rule as the maker's
    ],
)
def test_a_synthetic_record_reaches_the_route(email: str, request_: tuple[str, str, Any], guard: str) -> None:
    conn = ScriptedConn().on(guard, True).on(IDENTITY_SELECT, _row(email))
    r = _send(email, request_, conn)
    detail = _detail(r)
    assert r.status_code != 422, r.text
    assert detail != "forbidden", r.text  # the gate passed: payout.write granted, approve_close by role, bill.approve
    assert not isinstance(detail, str) or not detail.startswith("e2e_"), r.text
    flat = [sql for sql, _ in conn.calls]
    assert flat.index(next(s for s in flat if guard in s)) < flat.index(_staff_calls(conn)[0])
    assert len(flat) > flat.index(_staff_calls(conn)[0]) + 1, request_[1]  # the route ran past the staff dependency
