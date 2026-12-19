"""AA-1446 (S316, root ADR 0006a A10e-11): the E2E pricing maker makes a draft price version of a SYNTHETIC plan and
repeats its own version of one for next year, so the two-year live check runs on Dev. The checker holds neither
write; a real plan, another person's version, a real plan's version, an unknown record or a database error are refused
403 ``e2e_synthetic_only`` before the staff row sync; a body outside the route's own fields, or ``copy_from`` naming
another version, is 403 ``e2e_read_only`` before any DB access."""

from __future__ import annotations

from typing import Any

import pytest

from app.auth import e2e_staff
from app.auth.e2e_staff_bodies import draft_create_body_ok
from tests.staff_tokens import LocalCis
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa911_preview_cap import IDENTITY_SELECT, auth
from tests.unit.test_aa1091_e2e_pricing_pair import (
    CHECKER,
    MAKER,
    PLAN_ONE,
    TOUR,
    VERSION,
    VERSION_SQL,
    _client,
    _detail,
    _guard_calls,
    _row,
    _staff_calls,
    _token,
)

CREATE_PATH = f"/booking/catalog/trip-plans/{TOUR}/price-versions"
REPEAT_PATH = f"/booking/catalog/price-versions/{VERSION}/repeat"
TWO_YEARS = {
    "copy_from": "none",
    "label": "Synthetic two-year rehearsal",
    "travel_from": "2027-02-01",
    "travel_to": "2029-01-31",
    "reason": "synthetic rehearsal",
}
CREATE = ("POST", CREATE_PATH, TWO_YEARS)
REPEAT = ("POST", REPEAT_PATH, None)


@pytest.fixture(autouse=True)
def dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "dev")


# ── the module ──────────────────────────────────────────────────────────────────────────────────


def test_only_the_maker_holds_the_two_writes_with_no_grant() -> None:
    maker, checker = e2e_staff.E2E_WRITERS[MAKER], e2e_staff.E2E_WRITERS[CHECKER]
    new = {e2e_staff.PRICE_VERSION_CREATE, e2e_staff.PRICE_VERSION_REPEAT}
    assert new <= maker.writes and not new & checker.writes
    for writer in e2e_staff.E2E_WRITERS.values():
        assert not new & set(writer.grants)
    others = {email for email, w in e2e_staff.E2E_WRITERS.items() if new & w.writes}
    assert others == {MAKER}
    assert e2e_staff.PRICE_VERSION_CREATE == ("POST", "/booking/catalog/trip-plans/{source_id}/price-versions")
    assert e2e_staff.PRICE_VERSION_REPEAT == ("POST", "/booking/catalog/price-versions/{version_id}/repeat")
    # The create is held to a synthetic plan; the repeat to the E2E maker's own version of one.
    create, repeat = e2e_staff.PRICE_VERSION_CREATE[1], e2e_staff.PRICE_VERSION_REPEAT[1]
    assert e2e_staff.SYNTHETIC_SQL[create] == ("source_id", e2e_staff.PLAN_SYNTHETIC_SQL)
    assert e2e_staff.SYNTHETIC_SQL[repeat] == ("version_id", e2e_staff.VERSION_SYNTHETIC_SQL)
    assert e2e_staff.SYNTHETIC_SQL_ARGS[repeat] == (MAKER,) and create not in e2e_staff.SYNTHETIC_SQL_ARGS
    assert e2e_staff.BODY_CHECKS[e2e_staff.PRICE_VERSION_REPEAT] is e2e_staff.bodies.no_body


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        (TWO_YEARS, True),
        ({}, True),
        ({"copy_from": "in_force"}, True),
        ({"copy_from": "none", "tariff_year": 2027}, True),
        ({"copy_from": VERSION}, False),
        ({"copy_from": None}, False),
        ({"copy_from": ""}, False),
        ({"copy_from": []}, False),
        ({"copy_from": {}}, False),
        ({"copy_from": "none", "items": []}, False),
        ({"copy_from": "none", "note": "x"}, False),
        (None, False),
        ([TWO_YEARS], False),
        ("none", False),
    ],
)
def test_the_create_body_check(body: Any, ok: bool) -> None:
    assert draft_create_body_ok(body) is ok


# ── the guard on the routes ──────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("method", "path", "body"), [CREATE, REPEAT])
def test_the_checker_never_makes_or_repeats_a_draft(method: str, path: str, body: Any) -> None:
    cis, conn = LocalCis(), ScriptedConn()
    with _client(cis, conn) as c:
        r = c.request(method, path, json=body, headers=auth(_token(cis, CHECKER)))
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_read_only")
    assert conn.calls == []


@pytest.mark.parametrize(
    ("path", "body"),
    [
        (CREATE_PATH, {"copy_from": VERSION}),
        (CREATE_PATH, {**TWO_YEARS, "items": []}),
        (CREATE_PATH, [TWO_YEARS]),
        (REPEAT_PATH, {"label": "x"}),
        (REPEAT_PATH, {"years": 2}),
    ],
)
def test_a_body_outside_the_rule_is_refused_before_any_db_access(path: str, body: Any) -> None:
    cis, conn = LocalCis(), ScriptedConn()
    with _client(cis, conn) as c:
        r = c.post(path, json=body, headers=auth(_token(cis, MAKER)))
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_read_only")
    assert conn.calls == []


@pytest.mark.parametrize("synthetic", [False, None])
def test_a_draft_of_a_real_plan_is_refused_before_the_staff_sync(synthetic: Any) -> None:
    cis = LocalCis()
    conn = ScriptedConn().on(PLAN_ONE, synthetic).on(IDENTITY_SELECT, _row(MAKER))
    with _client(cis, conn) as c:
        r = c.post(CREATE_PATH, json=TWO_YEARS, headers=auth(_token(cis, MAKER)))
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_synthetic_only")
    assert [args for _, args in _guard_calls(conn)] == [(TOUR,)]
    assert _staff_calls(conn) == [] and len(conn.calls) == 1


def test_a_database_error_on_the_plan_counts_as_real() -> None:
    cis = LocalCis()
    conn = ScriptedConn().on(PLAN_ONE, OSError("down")).on(IDENTITY_SELECT, _row(MAKER))
    with _client(cis, conn) as c:
        r = c.post(CREATE_PATH, json=TWO_YEARS, headers=auth(_token(cis, MAKER)))
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_synthetic_only")
    assert _staff_calls(conn) == []


@pytest.mark.parametrize("synthetic", [False, None])
def test_repeating_another_persons_or_a_real_plans_version_is_refused(synthetic: Any) -> None:
    cis = LocalCis()
    conn = ScriptedConn().on(VERSION_SQL, synthetic).on(IDENTITY_SELECT, _row(MAKER))
    with _client(cis, conn) as c:
        r = c.post(REPEAT_PATH, headers=auth(_token(cis, MAKER)))
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_synthetic_only")
    # The version must be the E2E maker's own (its address bound as $2).
    assert [args for _, args in _guard_calls(conn)] == [(VERSION, MAKER)]
    assert _staff_calls(conn) == [] and len(conn.calls) == 1


@pytest.mark.parametrize(("method", "path", "body"), [CREATE, ("POST", CREATE_PATH, {}), REPEAT])
def test_the_maker_reaches_the_route_on_a_synthetic_record(method: str, path: str, body: Any) -> None:
    cis = LocalCis()
    conn = ScriptedConn().on(PLAN_ONE, True).on(VERSION_SQL, True).on(IDENTITY_SELECT, _row(MAKER))
    with _client(cis, conn) as c:
        r = c.request(method, path, json=body, headers=auth(_token(cis, MAKER)))
    detail = _detail(r)
    assert r.status_code != 422, r.text
    assert not isinstance(detail, str) or not detail.startswith("e2e_"), r.text
    flat = [sql for sql, _ in conn.calls]
    first_staff = flat.index(_staff_calls(conn)[0])
    assert flat.index(_guard_calls(conn)[0][0]) < first_staff
    assert len(flat) > first_staff + 1  # the route ran past the staff dependency


def test_outside_dev_the_maker_cannot_make_or_repeat(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "prod")
    cis = LocalCis()
    for method, path, body in (CREATE, REPEAT):
        conn = ScriptedConn()
        with _client(cis, conn) as c:
            r = c.request(method, path, json=body, headers=auth(_token(cis, MAKER)))
        assert (r.status_code, r.json()["detail"]) == (403, "e2e_not_allowed_here"), path
        assert conn.calls == []


@pytest.mark.parametrize(
    ("permission", "approve"),
    [
        ("price_version.approve", True),
        ("season.approve_removal", True),
        ("supplier.activate", True),
        ("supplier_bank.read", True),
        ("price_version.write", False),
        ("pricing.read", False),
        ("approve", False),
    ],
)
def test_the_split_approve_class_is_the_custom_role_rule(permission: str, approve: bool) -> None:
    # S316: the A10g approve class moved to app.auth.e2e_staff_approve (the 800-line limit of e2e_staff.py).
    from app.auth import custom_roles, e2e_staff_approve

    assert e2e_staff_approve.approve_class(permission) is approve
    assert custom_roles.is_approve_class(permission) is approve
    assert e2e_staff.route_permissions is e2e_staff_approve.route_permissions
