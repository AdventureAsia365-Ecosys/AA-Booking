"""AA-1432 — the staff admin tabs each standard role sees (owner meeting 17/12/2026; bk-101): one settings row an
administrator changes in one audited action; ``GET /booking/staff/me`` carries the tabs of the caller's role (null for
admin and for a role not in the row); a non-admin can neither read nor change the row; unknown roles and tabs are
refused; a missing or unreadable row serves the migration's seed, never every tab. Scripted DB, local keys."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import role_tabs as rt
from app.auth import admin_mfa, identity_config
from app.auth.staff import PERMISSIONS, STAFF_ROLES, STANDARD_ROLES
from app.main import create_app
from tests.staff_tokens import BOOKING_STAFF_CLIENT, LocalCis
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa911_preview_cap import COG_KEY, DSN, IDENTITY_SELECT, FakeDatabase, auth, cognito_row

PATH = "/booking/role-tabs"
ME = "/booking/staff/me"
# The migration ships first in its own PR (MIG-4), so this code PR finds it by its slug once main holds it.
MIGRATIONS = sorted((Path(__file__).resolve().parents[3] / "migrations").glob("*_role_tabs_settings.sql"))


class Row:
    """The bk-101 row as the scripted database holds it."""

    def __init__(self, value: Any = None) -> None:
        self.value = json.dumps({k: list(v) for k, v in rt.SEED.items()} if value is None else value)
        self.updated = 0

    def read(self, *_: Any) -> dict[str, Any]:
        return {"value": self.value, "updated_at": datetime(2026, 12, 18, tzinfo=UTC)}

    def lock(self, *_: Any) -> str:
        return self.value

    def update(self, _key: str, value: str) -> datetime:
        self.value, self.updated = value, self.updated + 1
        return datetime(2026, 12, 18, tzinfo=UTC)


def _conn(row: Row | None, role: str = "admin") -> ScriptedConn:
    conn = ScriptedConn().on(IDENTITY_SELECT, cognito_row(role))
    if row is None:
        conn.on("FROM booking.settings WHERE key = $1", None)
        return conn
    conn.on("FROM booking.settings WHERE key = $1", row.read)
    conn.on("FROM booking.settings WHERE key = $1 FOR UPDATE", row.lock)
    conn.on("UPDATE booking.settings SET value", row.update)
    return conn


def _client(cis: LocalCis, conn: ScriptedConn) -> TestClient:
    settings = replace(cis.settings(), database_url=DSN, environment="test")
    staff = identity_config.build_staff_verifier(settings, cis.fetch)
    return TestClient(create_app(settings, FakeDatabase(settings, conn), staff))


@pytest.fixture(autouse=True)
def _clean() -> Any:
    rt.clear_cache()
    admin_mfa._switch.update(at=None, value=None)
    yield
    rt.clear_cache()


def _token(cis: LocalCis, role: str) -> dict[str, str]:
    amr = ["pwd", "otp"] if role == "admin" else ["pwd"]
    return auth(cis.workforce.token([f"booking-{role}"], client_id=BOOKING_STAFF_CLIENT, amr=amr))


# ── The catalogue and the seed ────────────────────────────────────────────────────────────────────────────────────


def test_the_standard_roles_are_admin_b2b_desk_and_product_and_operations() -> None:
    assert STANDARD_ROLES == ("admin", "sales", "contracting")
    assert set(rt.EDITED_ROLES) == set(STANDARD_ROLES) - {"admin"}
    assert set(rt.NARROWED_ROLES) == set(STAFF_ROLES) - {"admin"}


def test_the_seed_names_only_known_tabs_and_matches_the_migration() -> None:
    assert len(set(rt.TABS)) == len(rt.TABS)
    for role, tabs in rt.SEED.items():
        assert set(tabs) <= set(rt.TABS), role
    if not MIGRATIONS:
        pytest.skip("the bk-101 migration PR is not merged into this branch yet")
    text = MIGRATIONS[0].read_text(encoding="utf-8")
    block = re.search(r"'role_tabs',\s*'(\{.*?\})'::jsonb", text, re.S)
    assert block is not None
    seeded = json.loads(block.group(1))
    assert {k: tuple(v) for k, v in seeded.items()} == rt.SEED


def test_the_b2b_desk_sees_no_supplier_bills_and_holds_no_bill_capability() -> None:
    assert "billing" not in rt.SEED["sales"]
    assert "sales" not in PERMISSIONS["bill.read"]
    assert "contracting" in PERMISSIONS["bill.read"] and "billing" in rt.SEED["contracting"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({"sales": ["cases", "nope", "b2b-desk", "cases"]}, {"sales": ("b2b-desk", "cases")}),
        ({"sales": "cases"}, {"sales": ()}),
        ({"admin": ["staff"], "custom_x": ["cases"], "finance": ["billing"]}, {"finance": ("billing",)}),
        ({}, {}),
    ],
)
def test_parse_keeps_known_roles_and_tabs_in_sidebar_order(raw: Any, expected: dict[str, tuple[str, ...]]) -> None:
    assert rt.parse(json.dumps(raw)) == expected


def test_parse_of_garbage_is_the_seed() -> None:
    assert rt.parse("not json") == rt.SEED and rt.parse(None) == rt.SEED and rt.parse([1]) == rt.SEED


def test_tabs_in_never_narrows_admin_or_an_unlisted_role() -> None:
    matrix = {"sales": ("cases",)}
    assert rt.tabs_in(matrix, "admin") is None
    assert rt.tabs_in(matrix, "contracting") is None
    assert rt.tabs_in(matrix, "custom_b2b_desk") is None
    assert rt.tabs_in(matrix, "sales") == ["cases"]


def test_an_unreadable_row_serves_the_seed_and_is_not_cached() -> None:
    class Broken:
        def acquire(self) -> Any:
            raise OSError("db down")

    assert asyncio.run(rt.read(Broken())) == rt.SEED  # type: ignore[arg-type]
    assert rt._cache == {}
    assert asyncio.run(rt.tabs_for(None, "sales")) == list(rt.SEED["sales"])
    assert asyncio.run(rt.tabs_for(None, "admin")) is None


# ── GET /booking/staff/me carries the tabs ────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        ("admin", None),
        ("sales", ["b2b-desk", "cases"]),
        ("contracting", list(rt.SEED["contracting"])),
        ("finance", None),
    ],
)
def test_me_carries_the_tabs_of_the_role(role: str, expected: list[str] | None) -> None:
    cis = LocalCis()
    row = Row({"sales": ["cases", "b2b-desk"], "contracting": list(rt.SEED["contracting"])})
    with _client(cis, _conn(row, role)) as c:
        r = c.get(ME, headers=_token(cis, role))
    assert r.status_code == 200, r.text
    assert r.json()["tabs"] == expected


def test_me_without_the_row_serves_the_seed() -> None:
    cis = LocalCis()
    with _client(cis, _conn(None, "sales")) as c:
        r = c.get(ME, headers=_token(cis, "sales"))
    assert r.status_code == 200 and r.json()["tabs"] == list(rt.SEED["sales"])


# ── The editor: admin only, audited, applies at once ──────────────────────────────────────────────────────────────


def test_an_admin_reads_the_matrix() -> None:
    cis, row = LocalCis(), Row()
    with _client(cis, _conn(row)) as c:
        r = c.get(PATH, headers=_token(cis, "admin"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["tabs"] == list(rt.TABS) and body["configured"] is True
    assert body["roles"] == {k: list(v) for k, v in rt.SEED.items()}


def test_an_admin_changes_a_role_in_one_audited_action_and_the_next_me_follows() -> None:
    cis, row = LocalCis(), Row()
    conn = _conn(row)
    with _client(cis, conn) as c:
        r = c.put(PATH, json={"roles": {"sales": ["b2b-desk", "agency-billing"]}}, headers=_token(cis, "admin"))
        assert r.status_code == 200, r.text
        assert r.json()["roles"]["sales"] == ["agency-billing", "b2b-desk"]  # sidebar order
    assert row.updated == 1
    stored = json.loads(row.value)
    assert stored["sales"] == ["agency-billing", "b2b-desk"]
    assert stored["contracting"] == list(rt.SEED["contracting"])  # the other role is kept
    audit = [args for sql, args in conn.calls if "INSERT INTO booking.audit_logs" in sql]
    assert len(audit) == 1
    actor_type, _actor_id, actor_ref, action, entity_type, _eid, before, after, label, summary = audit[0]
    assert (actor_type, actor_ref, action, entity_type, label) == (
        "staff",
        COG_KEY,
        rt.AUDIT_ACTION,
        rt.AUDIT_ENTITY,
        "Tabs per role",
    )
    assert "cases" in json.loads(before)["sales"] and json.loads(after)["sales"] == ["agency-billing", "b2b-desk"]
    assert summary.startswith("sales: +agency-billing") and "-cases" in summary


def test_the_stored_legacy_roles_survive_an_edit() -> None:
    cis, row = LocalCis(), Row({**{k: list(v) for k, v in rt.SEED.items()}, "finance": ["billing"]})
    with _client(cis, _conn(row)) as c:
        r = c.put(PATH, json={"roles": {"contracting": ["suppliers"]}}, headers=_token(cis, "admin"))
    assert r.status_code == 200, r.text
    assert json.loads(row.value)["finance"] == ["billing"]


@pytest.mark.parametrize("role", ["sales", "contracting", "finance", "content_creator"])
def test_a_non_admin_can_neither_read_nor_change_the_matrix(role: str) -> None:
    cis, row = LocalCis(), Row()
    conn = _conn(row, role)
    with _client(cis, conn) as c:
        g = c.get(PATH, headers=_token(cis, role))
        p = c.put(PATH, json={"roles": {"sales": list(rt.TABS)}}, headers=_token(cis, role))
    assert (g.status_code, p.status_code) == (403, 403)
    assert row.updated == 0 and not [sql for sql, _ in conn.calls if "audit_logs" in sql]


def test_only_the_admin_role_holds_the_editor_capability() -> None:
    assert PERMISSIONS["staff.admin"] == frozenset({"admin"})


@pytest.mark.parametrize(
    "body",
    [
        {"roles": {"admin": ["staff"]}},
        {"roles": {"finance": ["billing"]}},
        {"roles": {"custom_b2b_desk": ["b2b-desk"]}},
        {"roles": {"sales": ["no-such-tab"]}},
        {"roles": {"sales": ["/b2b-desk"]}},
        {"roles": {"sales": "b2b-desk"}},
        {"roles": {}},
        {"roles": {"sales": []}, "extra": 1},
        {},
    ],
)
def test_an_unknown_role_tab_or_shape_is_422(body: dict[str, Any]) -> None:
    cis, row = LocalCis(), Row()
    with _client(cis, _conn(row)) as c:
        r = c.put(PATH, json=body, headers=_token(cis, "admin"))
    assert r.status_code == 422 and row.updated == 0


def test_an_empty_list_hides_every_tab_of_the_role() -> None:
    cis, row = LocalCis(), Row()
    with _client(cis, _conn(row)) as c:
        r = c.put(PATH, json={"roles": {"sales": []}}, headers=_token(cis, "admin"))
    assert r.status_code == 200 and json.loads(row.value)["sales"] == []


def test_a_change_without_the_row_is_503() -> None:
    cis = LocalCis()
    conn = (
        ScriptedConn()
        .on(IDENTITY_SELECT, cognito_row("admin"))
        .on("FROM booking.settings WHERE key = $1 FOR UPDATE", None)
    )
    with _client(cis, conn) as c:
        r = c.put(PATH, json={"roles": {"sales": ["cases"]}}, headers=_token(cis, "admin"))
    assert (r.status_code, r.json()["detail"]) == (503, "role_tabs_unavailable")
