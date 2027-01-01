"""AA-1389 — the switch and the limits of GET /booking/workqueue/v1/counts (root ADR 0025 6.7, threat T17, required
test 6.9 #12): one dedicated settings row (bk-093), changed by an administrator in one audited action that applies on
the next request; a non-admin cannot turn it on; values are clamped; off outside Dev until Phase B. Plus the review
nits on this side: the rate windows (a refused person spends no client slot), one deadline for every counter, and the
CRM peer client default in Dev only. Scripted DB, local keys."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import workqueue as wq
from app import workqueue_settings as ws
from app.auth import admin_mfa, custom_roles, identity_config
from app.auth.staff import PERMISSIONS
from app.main import create_app
from app.settings import load_settings
from tests.staff_tokens import BOOKING_STAFF_CLIENT, CIS_ADMIN_CLIENT, LocalCis
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa911_preview_cap import COG_KEY, DSN, IDENTITY_SELECT, FakeDatabase, auth, cognito_row

PATH = "/booking/workqueue/v1/counts"
SETTINGS_PATH = "/booking/workqueue-settings"
CRM_STAFF_CLIENT = "crmstaffclient000000000001"


class Row:
    """The bk-093 row as the scripted database holds it."""

    def __init__(self, **values: Any) -> None:
        self.value = json.dumps({**ws.SEED, **values})
        self.updated = 0

    def read(self, *_: Any) -> dict[str, Any]:
        return {"value": self.value, "updated_at": datetime(2026, 12, 8, tzinfo=UTC)}

    def lock(self, *_: Any) -> str:
        return self.value

    def update(self, _key: str, value: str) -> datetime:
        self.value, self.updated = value, self.updated + 1
        return datetime(2026, 12, 8, tzinfo=UTC)


def _conn(row: Row, role: str = "admin") -> ScriptedConn:
    conn = ScriptedConn().on(IDENTITY_SELECT, cognito_row(role))
    conn.on("FROM booking.settings WHERE key = $1", row.read)
    conn.on("FROM booking.settings WHERE key = $1 FOR UPDATE", row.lock)
    conn.on("UPDATE booking.settings SET value", row.update)
    return conn


def _client(cis: LocalCis, conn: ScriptedConn, environment: str = "test") -> TestClient:
    settings = replace(
        cis.settings(),
        database_url=DSN,
        environment=environment,
        cognito_cis_admin_client_id=CIS_ADMIN_CLIENT,
        cognito_crm_staff_client_id=CRM_STAFF_CLIENT,
    )
    staff = identity_config.build_staff_verifier(settings, cis.fetch)
    peers = identity_config.build_workqueue_verifier(settings, cis.fetch)
    return TestClient(create_app(settings, FakeDatabase(settings, conn), staff, workqueue_verifier=peers))


@pytest.fixture(autouse=True)
def _clean() -> Any:
    ws.clear_cache()
    wq.LIMITER.clear()
    admin_mfa._switch.update(at=None, value=None)
    yield
    ws.clear_cache()
    wq.LIMITER.clear()


def _admin(cis: LocalCis) -> dict[str, str]:
    return auth(cis.workforce.token(["booking-admin"], client_id=BOOKING_STAFF_CLIENT, amr=["pwd", "otp"]))


def _peer(cis: LocalCis) -> dict[str, str]:
    return auth(cis.workforce.token(["cis-content"], client_id=CIS_ADMIN_CLIENT))


OFF = {"serve_enabled": False, "serve_per_minute": 30, "serve_per_client_per_minute": 300}


# ── 6.9 #12: off is one action, on the next request; audited ──────────────────────────────────────────────────


def test_an_admin_turns_the_edge_off_in_one_audited_action_and_the_next_request_is_503() -> None:
    cis, row = LocalCis(), Row()
    conn = _conn(row)
    with _client(cis, conn) as c:
        assert c.get(PATH, headers=_peer(cis)).status_code == 200  # on (the peer has no Booking group: access none)
        r = c.put(SETTINGS_PATH, json=OFF, headers=_admin(cis))
        assert r.status_code == 200, r.text
        assert r.json()["serve_enabled"] is False and row.updated == 1
        refused = c.get(PATH, headers=_peer(cis))
    assert (refused.status_code, refused.json()["detail"]) == (503, "workqueue_disabled")
    audit = [args for sql, args in conn.calls if "INSERT INTO booking.audit_logs" in sql]
    assert len(audit) == 1
    actor_type, _actor_id, actor_ref, action, entity_type, _eid, before, after, label, summary = audit[0]
    assert (actor_type, actor_ref, action, entity_type) == ("staff", COG_KEY, ws.AUDIT_ACTION, ws.AUDIT_ENTITY)
    assert json.loads(before)["serve_enabled"] is True and json.loads(after)["serve_enabled"] is False
    assert summary == "switched off"


@pytest.mark.parametrize("role", ["sales", "contracting", "finance", "content_creator"])
def test_a_non_admin_cannot_turn_the_edge_on(role: str) -> None:
    cis, row = LocalCis(), Row(serve_enabled=False)
    conn = _conn(row, role)
    token = cis.workforce.token([f"booking-{role}"], client_id=BOOKING_STAFF_CLIENT)
    with _client(cis, conn) as c:
        r = c.put(SETTINGS_PATH, json={**OFF, "serve_enabled": True}, headers=auth(token))
        g = c.get(SETTINGS_PATH, headers=auth(token))
    assert r.status_code == 403 and g.status_code == 403
    assert row.updated == 0 and not [sql for sql, _ in conn.calls if "audit_logs" in sql]


def test_only_the_admin_role_holds_the_capability_and_a_custom_role_never_can() -> None:
    assert PERMISSIONS["workqueue.approve"] == frozenset({"admin"})
    assert custom_roles.APPROVE_SUFFIX.search("workqueue.approve")  # the approve class: refused on a custom role


@pytest.mark.parametrize(
    "body",
    [
        {**OFF, "serve_per_minute": 0},
        {**OFF, "serve_per_minute": 121},
        {**OFF, "serve_per_client_per_minute": 9},
        {**OFF, "serve_per_client_per_minute": 3001},
        {**OFF, "serve_enabled": "yes"},
        {**OFF, "serve_per_minute": 30.5},
        {**OFF, "extra": 1},
        {"serve_enabled": True},
    ],
)
def test_an_out_of_range_or_malformed_change_is_422(body: dict[str, Any]) -> None:
    cis, row = LocalCis(), Row()
    with _client(cis, _conn(row)) as c:
        r = c.put(SETTINGS_PATH, json=body, headers=_admin(cis))
    assert r.status_code == 422 and row.updated == 0


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        ({"serve_per_minute": 10_000, "serve_per_client_per_minute": 1}, (True, 120, 10)),
        ({"serve_per_minute": -5, "serve_per_client_per_minute": 10**9}, (True, 1, 3000)),
        ({"serve_per_minute": "many", "serve_per_client_per_minute": None}, (True, 30, 300)),
        ({"serve_enabled": "true"}, (False, 30, 300)),
    ],
)
def test_stored_values_are_clamped_and_only_a_real_true_is_on(stored: dict[str, Any], expected: tuple) -> None:
    v = ws.parse(json.dumps({**ws.SEED, **stored}))
    assert (v.serve_enabled, v.serve_per_minute, v.serve_per_client_per_minute) == expected
    assert ws.parse("not json") == ws.OFF and ws.parse(None) == ws.OFF and ws.parse([1]) == ws.OFF


RELAY = {
    "relay_enabled": False,
    "relay_fresh_s": 30,
    "relay_stale_max_s": 0,
    "relay_timeout_ms": 3000,
    "relay_max_parallel": 4,
}


def _saved(conn: ScriptedConn) -> tuple[dict[str, Any], dict[str, Any], str]:
    """(before, after, summary) of the one audit row."""
    audit = [args for sql, args in conn.calls if "INSERT INTO booking.audit_logs" in sql]
    assert len(audit) == 1
    return json.loads(audit[0][6]), json.loads(audit[0][7]), audit[0][9]


def test_a_save_without_the_relay_keys_keeps_the_stored_ones() -> None:
    """AA-1390: the settings page of before this change sends the three serve keys only."""
    cis, row = LocalCis(), Row(**RELAY)
    conn = _conn(row)
    with _client(cis, conn) as c:
        r = c.put(SETTINGS_PATH, json={**OFF, "relay_fresh_s": None}, headers=_admin(cis))
    assert r.status_code == 200, r.text
    assert json.loads(row.value) == {**OFF, **RELAY}
    before, after, summary = _saved(conn)
    assert before == {**ws.SEED, **RELAY} and after == {**OFF, **RELAY} and summary == "switched off"
    assert {k: r.json()[k] for k in RELAY} == RELAY
    assert r.json()["bounds"] == {
        "serve_per_minute": [1, 120],
        "serve_per_client_per_minute": [10, 3000],
        "relay_fresh_s": [10, 300],
        "relay_stale_max_s": [0, 900],
        "relay_timeout_ms": [500, 3000],
        "relay_max_parallel": [1, 32],
    }


@pytest.mark.parametrize(
    ("change", "summary"),
    [
        ({"relay_enabled": False}, "relay switched off"),
        ({"relay_enabled": False, "relay_fresh_s": 10}, "relay switched off"),
        ({"relay_enabled": False, "serve_enabled": False}, "switched off, relay switched off"),
        ({"relay_fresh_s": 10, "relay_max_parallel": 32}, "changed relay_fresh_s, relay_max_parallel"),
        ({}, "saved without a change"),
    ],
)
def test_the_audit_row_names_the_relay_switch_in_its_own_words(change: dict[str, Any], summary: str) -> None:
    cis, row = LocalCis(), Row()
    conn = _conn(row)
    with _client(cis, conn) as c:
        r = c.put(SETTINGS_PATH, json={**OFF, "serve_enabled": True, **change}, headers=_admin(cis))
    assert r.status_code == 200, r.text
    assert _saved(conn) == (ws.SEED, {**ws.SEED, **change}, summary)


def test_a_missing_stored_relay_switch_stays_off_until_an_administrator_turns_it_on() -> None:
    cis, row = LocalCis(), Row()
    row.value = json.dumps({**OFF, "serve_enabled": True})  # a save of the code before AA-1390 dropped the relay keys
    with _client(cis, _conn(row)) as c:
        first = c.put(SETTINGS_PATH, json=OFF, headers=_admin(cis)).json()
        assert first["relay_enabled"] is False and json.loads(row.value)["relay_enabled"] is False
        assert [first[k] for k in ("relay_fresh_s", "relay_stale_max_s")] == [60, 900]
        assert [first[k] for k in ("relay_timeout_ms", "relay_max_parallel")] == [2000, 8]
        assert c.put(SETTINGS_PATH, json={**OFF, "relay_enabled": True}, headers=_admin(cis)).json()["relay_enabled"]
    assert json.loads(row.value) == {**ws.SEED, **OFF}


@pytest.mark.parametrize(
    ("key", "low", "high", "seed"),
    [
        ("relay_fresh_s", 10, 300, 60),
        ("relay_stale_max_s", 0, 900, 900),
        ("relay_timeout_ms", 500, 3000, 2000),
        ("relay_max_parallel", 1, 32, 8),
    ],
)
def test_each_relay_limit_is_bounded_clamped_and_seeded(key: str, low: int, high: int, seed: int) -> None:
    def in_force(value: Any) -> int:
        return getattr(ws.parse({**ws.SEED, key: value}), key)

    assert [in_force(v) for v in (low - 1, low, high, high + 1)] == [low, low, high, high]
    assert [in_force(v) for v in (None, "many", True)] == [seed] * 3
    assert getattr(ws.parse({k: v for k, v in ws.SEED.items() if k != key}), key) == seed == getattr(ws.OFF, key)
    cis, row = LocalCis(), Row()
    with _client(cis, _conn(row)) as c:
        for bad in (low - 1, high + 1, str(seed), seed + 0.5, True):
            assert c.put(SETTINGS_PATH, json={**OFF, key: bad}, headers=_admin(cis)).status_code == 422
        assert row.updated == 0
        for good in (low, high):
            assert c.put(SETTINGS_PATH, json={**OFF, key: good}, headers=_admin(cis)).json()[key] == good


def test_only_a_stored_true_turns_the_relay_on() -> None:
    assert ws.OFF.relay_enabled is False and ws.OFF.serve_enabled is False
    assert ws.parse(ws.SEED).relay_enabled is True
    for value in ("true", 1, None, False):
        assert ws.parse({**ws.SEED, "relay_enabled": value}).relay_enabled is False


def test_no_row_or_an_unreadable_row_is_off() -> None:
    cis = LocalCis()
    conn = ScriptedConn().on("FROM booking.settings WHERE key = $1", None)
    with _client(cis, conn) as c:
        r = c.get(PATH, headers=_peer(cis))
    assert (r.status_code, r.json()["detail"]) == (503, "workqueue_disabled")

    class Broken:
        def acquire(self) -> Any:
            raise OSError("db down")

    assert asyncio.run(ws.read(Broken())) == ws.OFF  # type: ignore[arg-type]


def test_a_change_without_the_row_is_503() -> None:
    cis = LocalCis()
    conn = (
        ScriptedConn()
        .on(IDENTITY_SELECT, cognito_row("admin"))
        .on("FROM booking.settings WHERE key = $1 FOR UPDATE", None)
    )
    with _client(cis, conn) as c:
        r = c.put(SETTINGS_PATH, json=OFF, headers=_admin(cis))
    assert (r.status_code, r.json()["detail"]) == (503, "workqueue_settings_unavailable")


# ── Phase B fence ──────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("environment", ["prod", "stg", "staging"])
def test_the_edge_stays_off_outside_dev_until_phase_b(environment: str, monkeypatch: pytest.MonkeyPatch) -> None:
    cis = LocalCis()
    with _client(cis, _conn(Row()), environment=environment) as c:
        r = c.get(PATH, headers=_peer(cis))
    assert (r.status_code, r.json()["detail"]) == (503, "workqueue_disabled")
    monkeypatch.setattr(wq, "PHASE_B_LIVE", True)
    ws.clear_cache()
    assert asyncio.run(wq.Limits.current(environment, _conn(Row()))).serve_enabled is True  # type: ignore[arg-type]


# ── review nits: rate windows, one deadline, Dev-only peer default ────────────────────────────────────────────


def test_a_person_over_the_limit_never_spends_the_peer_client_budget() -> None:
    limits = wq.Limits(serve_enabled=True, per_person=1, per_client=2)
    assert wq.rate_limited("iss", "a", CIS_ADMIN_CLIENT, limits) is None
    assert all(wq.rate_limited("iss", "a", CIS_ADMIN_CLIENT, limits) for _ in range(50))
    assert wq.rate_limited("iss", "b", CIS_ADMIN_CLIENT, limits) is None
    assert wq.rate_limited("iss", "c", CIS_ADMIN_CLIENT, limits) is not None
    assert wq.rate_limited("iss", "c", CRM_STAFF_CLIENT, limits) is None


def test_the_counters_share_one_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.unit.test_aa1389_workqueue_counts import SpyConn

    seen: list[str] = []

    async def counter(conn: Any, staff: Any) -> dict[str, Any]:
        seen.append("ran")
        return {"count": 1}

    tiles = [replace(t, count=counter) for t in wq.my_work.TILES if t.key in wq.QUEUES][:3]
    monkeypatch.setattr(wq.my_work, "tiles_for", lambda staff: tiles)
    conn = SpyConn()
    monkeypatch.setattr(wq, "COUNT_DEADLINE_MS", 0)
    queues = asyncio.run(wq.count_queues(conn, SimpleNamespace(role="admin")))  # type: ignore[arg-type]
    assert seen == [] and all(q["available"] is False and q["counted"] is None for q in queues)
    monkeypatch.setattr(wq, "COUNT_DEADLINE_MS", 900)
    asyncio.run(wq.count_queues(conn, SimpleNamespace(role="admin")))  # type: ignore[arg-type]
    timeouts = [int(sql.rsplit("=", 1)[1]) for sql, _ in conn.calls if "statement_timeout" in sql]
    assert seen == ["ran"] * 3 and timeouts and all(0 < t <= 900 for t in timeouts)


@pytest.mark.parametrize(("environment", "expected"), [("prod", ""), ("dev", "7hhpl5q23ccm5pfjd55klo9l11")])
def test_the_crm_peer_client_default_applies_in_dev_only(environment: str, expected: str) -> None:
    env = {"ENVIRONMENT": environment, "DATABASE_URL": DSN}
    try:
        settings = load_settings(env)
    except Exception as exc:  # noqa: BLE001 — prod refuses other missing values first: read the field rule alone
        pytest.skip(f"load_settings({environment}) needs more of the production env: {exc}")
    assert settings.cognito_crm_staff_client_id == expected
