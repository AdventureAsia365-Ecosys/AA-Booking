"""AA-1457 (S318, root ADR 0006a A10e-12): the E2E pricing maker sets a SYNTHETIC tour's DMC and hotel choices and a
synthetic agency's override for one, so the live checks of several DMCs per tour and hotels like DMCs no longer need
an unfenced administrator.

Through the real app with local RSA keys + fake JWKS and a scripted pool (no network, no DB): only the maker holds the
five writes; every other E2E identity is 403 ``e2e_read_only`` before any DB access; a body outside the rule (a note,
an override for every tour, an unknown field) is 403 ``e2e_read_only`` before any DB access; a real tour, a real agency,
a real DMC, a real hotel, a malformed key or a database error is 403 ``e2e_synthetic_only`` before the staff row sync;
on a synthetic record the route runs. AA-1455 (S318): the maker also removes a night hotel and an agency override,
each checked on the stored row like the matching PUT (an unknown row, an override for every tour, a real tour, agency,
DMC or hotel is 403 ``e2e_synthetic_only``). The SQL itself runs on PostgreSQL in
tests/integration/test_aa1457_e2e_tour_choices.py. All names and ids are invented.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.auth import e2e_staff, e2e_staff_bodies, e2e_staff_tours
from app.auth.staff import E2E_TEST_STAFF_EMAIL
from tests.staff_tokens import LocalCis
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa911_preview_cap import IDENTITY_SELECT, auth
from tests.unit.test_aa1091_e2e_pricing_pair import CHECKER, MAKER, TOUR, _client, _detail, _row, _staff_calls, _token

PARTNER = "6d5c4b3a-2918-4f7e-8d6c-5b4a39281706"
DMC = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
HOTEL = "2b3c4d5e-6f7a-4b8c-9d0e-1f2a3b4c5d6e"
ROOM = "3c4d5e6f-7a8b-4c9d-8e1f-2a3b4c5d6e7f"
TOUR_SQL = "AS tour_synthetic FROM booking.trip_plans tp"
PARTNER_SQL = "AS partner_synthetic"
DMC_SQL = (
    "FROM booking.suppliers s LEFT JOIN booking.staff_users su ON su.cis_user_id = s.created_by WHERE s.id = $1::uuid"
)
NIGHT_SQL = "AS night_hotel_synthetic"
NIGHT_ROW_SQL = "AS night_row_synthetic"
DMC_ROW_SQL = "FROM booking.partner_dmc_display o JOIN booking.trip_plans tp"
HOTEL_ROW_SQL = "FROM booking.partner_hotel_display o JOIN booking.trip_plans tp"
OVERRIDE = "4e5f6a7b-8c9d-4e0f-a1b2-c3d4e5f6a7b8"
GUARD_SQL = (TOUR_SQL, PARTNER_SQL, DMC_SQL, NIGHT_SQL, NIGHT_ROW_SQL, DMC_ROW_SQL, HOTEL_ROW_SQL)

TOUR_DMCS = ("PUT", f"/booking/pricing/tour-dmcs/{TOUR}", {"dmc_display": "one", "supplier_id": DMC})
TOUR_HOTELS = ("PUT", f"/booking/pricing/tour-hotels/{TOUR}", {"hotel_display": "both"})
NIGHT = ("PUT", f"/booking/pricing/tour-hotels/{TOUR}/nights/2", {"hotel_id": HOTEL, "room_type_id": ROOM})
PARTNER_DMC = (
    "PUT",
    "/booking/pricing/partner-dmc-display",
    {"partner_id": PARTNER, "source_id": TOUR, "dmc_display": "one", "supplier_id": DMC},
)
PARTNER_HOTEL = (
    "PUT",
    "/booking/pricing/partner-hotel-display",
    {"partner_id": PARTNER, "source_id": TOUR, "hotel_display": "aa"},
)
NIGHT_REMOVE = ("DELETE", NIGHT[1], None)
PARTNER_DMC_REMOVE = ("DELETE", f"/booking/pricing/partner-dmc-display/{OVERRIDE}", None)
PARTNER_HOTEL_REMOVE = ("DELETE", f"/booking/pricing/partner-hotel-display/{OVERRIDE}", None)
REMOVALS = [NIGHT_REMOVE, PARTNER_DMC_REMOVE, PARTNER_HOTEL_REMOVE]
WRITES = [TOUR_DMCS, TOUR_HOTELS, NIGHT, PARTNER_DMC, PARTNER_HOTEL, *REMOVALS]
OTHERS = {
    "e2e-booking-staff@e2e-mail.lumiguides.it.com": ["booking-sales"],
    "e2e-booking-maker@e2e-mail.lumiguides.it.com": ["booking-finance"],
    "e2e-booking-checker@e2e-mail.lumiguides.it.com": ["booking-finance"],
    CHECKER: ["booking-contracting"],
    E2E_TEST_STAFF_EMAIL: ["booking-admin"],
}


@pytest.fixture(autouse=True)
def dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "dev")


def _guard_calls(conn: ScriptedConn) -> list[tuple[str, tuple[Any, ...]]]:
    return [(sql, args) for sql, args in conn.calls if any(f in sql for f in GUARD_SQL)]


def _all_synthetic() -> ScriptedConn:
    return (
        ScriptedConn()
        .on(TOUR_SQL, True)
        .on(PARTNER_SQL, True)
        .on(DMC_SQL, True)
        .on(NIGHT_SQL, True)
        .on(NIGHT_ROW_SQL, True)
        .on(DMC_ROW_SQL, {"partner_id": PARTNER, "source_id": TOUR, "supplier_id": DMC})
        .on(HOTEL_ROW_SQL, {"partner_id": PARTNER, "source_id": TOUR})
        .on(IDENTITY_SELECT, _row(MAKER))
    )


# ── the module ──────────────────────────────────────────────────────────────────────────────────


def test_only_the_maker_holds_the_eight_writes_with_no_grant() -> None:
    assert e2e_staff.TOUR_CHOICES == (
        ("PUT", "/booking/pricing/tour-dmcs/{source_id}"),
        ("PUT", "/booking/pricing/tour-hotels/{source_id}"),
        ("PUT", "/booking/pricing/tour-hotels/{source_id}/nights/{night_no}"),
        ("PUT", "/booking/pricing/partner-dmc-display"),
        ("PUT", "/booking/pricing/partner-hotel-display"),
        # AA-1455: the removals the staff tour page offers (the issue's three DELETE routes, nothing else).
        ("DELETE", "/booking/pricing/tour-hotels/{source_id}/nights/{night_no}"),
        ("DELETE", "/booking/pricing/partner-dmc-display/{override_id}"),
        ("DELETE", "/booking/pricing/partner-hotel-display/{override_id}"),
    )
    new = set(e2e_staff.TOUR_CHOICES)
    holders = {email for email, w in e2e_staff.E2E_WRITERS.items() if new & w.writes}
    assert holders == {MAKER} and new <= e2e_staff.E2E_WRITERS[MAKER].writes
    for writer in e2e_staff.E2E_WRITERS.values():
        assert not new & set(writer.grants)  # contracting holds pricing.write itself
    assert {route for _, route in e2e_staff.TOUR_CHOICES} <= e2e_staff.RECORD_CHECKED
    assert new <= set(e2e_staff.BODY_CHECKS)
    for removal in e2e_staff.TOUR_CHOICE_REMOVALS:
        assert e2e_staff.BODY_CHECKS[removal] is e2e_staff_bodies.no_body
    # No other pricing DELETE (the tour DMC / hotel display have no removal; "every tour" overrides stay admin's).
    for writer in e2e_staff.E2E_WRITERS.values():
        deletes = {w for w in writer.writes if w[0] == "DELETE" and "/booking/pricing/" in w[1]}
        assert deletes <= set(e2e_staff.TOUR_CHOICE_REMOVALS)


@pytest.mark.parametrize(
    ("check", "body", "ok"),
    [
        (e2e_staff_bodies.tour_dmcs_body_ok, {"dmc_display": "all"}, True),
        (e2e_staff_bodies.tour_dmcs_body_ok, {"dmc_display": "one", "supplier_id": DMC}, True),
        (e2e_staff_bodies.tour_dmcs_body_ok, {"supplier_id": DMC}, False),
        (e2e_staff_bodies.tour_dmcs_body_ok, {"dmc_display": "one", "note": None}, False),
        (e2e_staff_bodies.tour_dmcs_body_ok, None, False),
        (e2e_staff_bodies.tour_hotels_body_ok, {"hotel_display": "aa"}, True),
        (e2e_staff_bodies.tour_hotels_body_ok, {"hotel_display": "aa", "x": 1}, False),
        (e2e_staff_bodies.tour_hotels_body_ok, [], False),
        (e2e_staff_bodies.night_hotel_body_ok, {"hotel_id": HOTEL, "room_type_id": ROOM}, True),
        (e2e_staff_bodies.night_hotel_body_ok, {"hotel_id": HOTEL, "room_type_id": ROOM, "note": None}, True),
        (e2e_staff_bodies.night_hotel_body_ok, {"hotel_id": HOTEL, "room_type_id": ROOM, "note": "x"}, False),
        (e2e_staff_bodies.night_hotel_body_ok, {"hotel_id": HOTEL}, False),
        (e2e_staff_bodies.partner_dmc_body_ok, PARTNER_DMC[2], True),
        (e2e_staff_bodies.partner_dmc_body_ok, {**PARTNER_DMC[2], "source_id": None}, False),
        (e2e_staff_bodies.partner_dmc_body_ok, {k: v for k, v in PARTNER_DMC[2].items() if k != "source_id"}, False),
        (e2e_staff_bodies.partner_dmc_body_ok, {**PARTNER_DMC[2], "note": "Invented note"}, False),
        (e2e_staff_bodies.partner_dmc_body_ok, {**PARTNER_DMC[2], "note": None}, True),
        (e2e_staff_bodies.partner_hotel_body_ok, PARTNER_HOTEL[2], True),
        (e2e_staff_bodies.partner_hotel_body_ok, {**PARTNER_HOTEL[2], "supplier_id": DMC}, False),
        (e2e_staff_bodies.partner_hotel_body_ok, {**PARTNER_HOTEL[2], "source_id": 7}, False),
        (e2e_staff_bodies.partner_hotel_body_ok, "aa", False),
    ],
)
def test_the_body_checks(check: Any, body: Any, ok: bool) -> None:
    assert check(body) is ok


def test_the_tour_rule_binds_the_maker_and_is_priced_only_by_its_supply() -> None:
    sql = e2e_staff_tours.TOUR_SYNTHETIC_SQL
    assert sql.endswith("WHERE tp.source_system = 'cis' AND tp.source_id = $1")
    assert "$3" not in sql and "$2" in sql
    assert "booking.trip_plan_components" in sql and "service_type = 'package'" in sql
    assert e2e_staff.PLAN_SYNTHETIC_EXPR.format(plan="tp.id") in sql  # the A10e-2 plan rule
    assert "booking.hotel_supplier_links" in sql  # every DMC of a component's hotel
    assert "WHERE rt.id = $1::uuid AND r.id = $3::uuid" in e2e_staff_tours.NIGHT_HOTEL_SQL


# ── the guard on the routes ──────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("email", sorted(OTHERS))
@pytest.mark.parametrize(("method", "path", "body"), WRITES)
def test_every_other_e2e_identity_is_refused_before_any_db_access(
    email: str, method: str, path: str, body: Any
) -> None:
    cis, conn = LocalCis(), ScriptedConn()
    with _client(cis, conn) as c:
        r = c.request(method, path, json=body, headers=auth(_token(cis, email, OTHERS[email])))
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_read_only")
    assert conn.calls == []


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("PUT", TOUR_DMCS[1], {**TOUR_DMCS[2], "note": None}),
        ("PUT", TOUR_HOTELS[1], {"hotel_display": "aa", "note": None}),
        ("PUT", NIGHT[1], {**NIGHT[2], "note": "Invented note"}),
        ("PUT", PARTNER_DMC[1], {**PARTNER_DMC[2], "source_id": None}),
        ("PUT", PARTNER_HOTEL[1], {k: v for k, v in PARTNER_HOTEL[2].items() if k != "source_id"}),
        ("DELETE", NIGHT[1], {"note": None}),  # a removal carries no body
        ("DELETE", PARTNER_DMC_REMOVE[1], {"partner_id": PARTNER}),
    ],
)
def test_a_body_or_write_outside_the_rule_is_refused_before_any_db_access(method: str, path: str, body: Any) -> None:
    cis, conn = LocalCis(), ScriptedConn()
    with _client(cis, conn) as c:
        r = c.request(method, path, json=body, headers=auth(_token(cis, MAKER)))
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_read_only")
    assert conn.calls == []


@pytest.mark.parametrize(("method", "path", "body"), WRITES)
@pytest.mark.parametrize("real", [TOUR_SQL, PARTNER_SQL, DMC_SQL, NIGHT_SQL, NIGHT_ROW_SQL, DMC_ROW_SQL, HOTEL_ROW_SQL])
def test_a_real_record_is_refused_before_the_staff_sync(method: str, path: str, body: Any, real: str) -> None:
    cis = LocalCis()
    for answer in (False, None, OSError("down")):  # a stored row: False / None = no row (unknown or every tour)
        conn = _all_synthetic().on(real, answer)
        with _client(cis, conn) as c:
            r = c.request(method, path, json=body, headers=auth(_token(cis, MAKER)))
        guard = [sql for sql, _ in _guard_calls(conn)]
        if not any(real in sql for sql in guard):  # this write does not read that record: it runs (next test)
            continue
        assert (r.status_code, r.json()["detail"]) == (403, "e2e_synthetic_only"), (path, real, answer)
        assert _staff_calls(conn) == []


@pytest.mark.parametrize(
    "tour", [TOUR.upper(), "{" + TOUR + "}", TOUR.replace("-", ""), "HAN-1D-0457", "urn:uuid:" + TOUR]
)
def test_a_tour_key_not_in_canonical_form_is_refused_without_a_query(tour: str) -> None:
    cis = LocalCis()
    for method, path, body in (
        ("PUT", f"/booking/pricing/tour-hotels/{tour}", TOUR_HOTELS[2]),
        ("PUT", PARTNER_HOTEL[1], {**PARTNER_HOTEL[2], "source_id": tour}),
    ):
        conn = _all_synthetic()
        with _client(cis, conn) as c:
            r = c.request(method, path, json=body, headers=auth(_token(cis, MAKER)))
        assert (r.status_code, r.json()["detail"]) == (403, "e2e_synthetic_only"), path
        assert not any(TOUR_SQL in sql for sql, _ in conn.calls)


@pytest.mark.parametrize(
    ("write", "expected"),
    [
        (TOUR_DMCS, [(TOUR_SQL, (TOUR, MAKER)), (DMC_SQL, (DMC, MAKER))]),
        (TOUR_HOTELS, [(TOUR_SQL, (TOUR, MAKER))]),
        (NIGHT, [(TOUR_SQL, (TOUR, MAKER)), (NIGHT_SQL, (ROOM, MAKER, HOTEL))]),
        (PARTNER_DMC, [(PARTNER_SQL, (PARTNER,)), (TOUR_SQL, (TOUR, MAKER)), (DMC_SQL, (DMC, MAKER))]),
        (PARTNER_HOTEL, [(PARTNER_SQL, (PARTNER,)), (TOUR_SQL, (TOUR, MAKER))]),
        (("PUT", TOUR_DMCS[1], {"dmc_display": "all"}), [(TOUR_SQL, (TOUR, MAKER))]),
        (NIGHT_REMOVE, [(TOUR_SQL, (TOUR, MAKER)), (NIGHT_ROW_SQL, (TOUR, MAKER, 2))]),
        (
            PARTNER_DMC_REMOVE,
            [(DMC_ROW_SQL, (OVERRIDE,)), (PARTNER_SQL, (PARTNER,)), (TOUR_SQL, (TOUR, MAKER)), (DMC_SQL, (DMC, MAKER))],
        ),
        (PARTNER_HOTEL_REMOVE, [(HOTEL_ROW_SQL, (OVERRIDE,)), (PARTNER_SQL, (PARTNER,)), (TOUR_SQL, (TOUR, MAKER))]),
    ],
)
def test_the_maker_reaches_the_route_on_synthetic_records(write: Any, expected: list[Any]) -> None:
    method, path, body = write
    cis, conn = LocalCis(), _all_synthetic()
    with _client(cis, conn) as c:
        r = c.request(method, path, json=body, headers=auth(_token(cis, MAKER)))
    detail = _detail(r)
    assert r.status_code != 422, r.text
    assert not isinstance(detail, str) or not detail.startswith("e2e_"), r.text
    guard = _guard_calls(conn)
    assert [(next(f for f in GUARD_SQL if f in sql), args) for sql, args in guard[: len(expected)]] == expected
    flat = [sql for sql, _ in conn.calls]
    first_staff = flat.index(_staff_calls(conn)[0])
    assert flat.index(guard[len(expected) - 1][0]) < first_staff
    assert len(flat) > first_staff + 1  # the route ran past the staff dependency


@pytest.mark.parametrize(
    ("path", "stored"),
    [
        (PARTNER_DMC_REMOVE[1], {"source_id": "HAN-1D-0457"}),  # a tour key the routes never match
        (PARTNER_DMC_REMOVE[1], {"partner_id": None}),  # a row with no agency id: refused without a query
        (PARTNER_DMC_REMOVE[1], {"supplier_id": "not-a-uuid"}),
        (PARTNER_HOTEL_REMOVE[1], {"source_id": TOUR.upper()}),
    ],
)
def test_a_stored_override_outside_the_rule_is_refused(path: str, stored: dict[str, Any]) -> None:
    row = {"partner_id": PARTNER, "source_id": TOUR, "supplier_id": DMC, **stored}
    cis, conn = LocalCis(), _all_synthetic().on(DMC_ROW_SQL, row).on(HOTEL_ROW_SQL, row)
    with _client(cis, conn) as c:
        r = c.request("DELETE", path, headers=auth(_token(cis, MAKER)))
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_synthetic_only")
    assert _staff_calls(conn) == []


@pytest.mark.parametrize("path", ["/booking/pricing/partner-dmc-display/not-a-uuid", f"{NIGHT[1][:-1]}x"])
def test_a_malformed_removal_key_is_refused_without_a_row_query(path: str) -> None:
    cis, conn = LocalCis(), _all_synthetic()
    with _client(cis, conn) as c:
        r = c.request("DELETE", path, headers=auth(_token(cis, MAKER)))
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_synthetic_only")
    assert not any(f in sql for sql, _ in conn.calls for f in (DMC_ROW_SQL, HOTEL_ROW_SQL, NIGHT_ROW_SQL))


@pytest.mark.asyncio
async def test_the_tour_module_refuses_a_removal_it_does_not_know_or_an_unnamed_method() -> None:
    conn = _all_synthetic()
    params = {"source_id": TOUR, "night_no": "2", "override_id": OVERRIDE}
    tours = e2e_staff_tours
    # A DELETE on a path with no removal (the tour's hotel display), even on a synthetic tour.
    assert await tours.check_record(conn, e2e_staff.TOUR_HOTELS[1], params, None, method="DELETE") is False
    # No method: an override removal path reads no row, and the night path is checked as its PUT (no hotel named).
    assert await tours.check_record(conn, e2e_staff.PARTNER_DMC_REMOVE[1], params, None) is False
    assert await tours.check_record(conn, e2e_staff.TOUR_NIGHT_HOTEL[1], params, None) is False
    assert not any(f in sql for sql, _ in conn.calls for f in (DMC_ROW_SQL, NIGHT_ROW_SQL))
    assert await tours.check_record(conn, e2e_staff.TOUR_NIGHT_HOTEL[1], params, None, method="DELETE") is True


def test_outside_dev_the_maker_cannot_write(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "prod")
    cis = LocalCis()
    for method, path, body in WRITES:
        conn = ScriptedConn()
        with _client(cis, conn) as c:
            r = c.request(method, path, json=body, headers=auth(_token(cis, MAKER)))
        assert (r.status_code, r.json()["detail"]) == (403, "e2e_not_allowed_here"), path
        assert conn.calls == []
