"""AA-1389 — GET /booking/workqueue/v1/counts (root ADR 0025 decision 6, contract workqueue.counts.v1): the Booking
serve route of the cross-app open-item counts. Negative tests for the threats of ADR 0025 6.8 on the serving side (T1b
self-service scope, T2 no outbound call, T3 identity from the token only, T4 audience, T5 same tiles as My work, T6 no
parameters, T7 no writes, T10 view-as, T12 limits, T14 logs, T16 no CORS, T17 switch) and the 6.9 tests 1, 8, 9, 11.
Local RSA keys, scripted DB (every statement recorded)."""

from __future__ import annotations

import dataclasses
import json
import logging
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from app import my_work
from app import workqueue as wq
from app import workqueue_settings as ws
from app.auth import admin_mfa, identity_config
from app.auth.staff import PERMISSIONS, Staff
from app.main import create_app
from tests.staff_tokens import (
    BOOKING_STAFF_CLIENT,
    BREAKGLASS_CLIENT,
    CIS_ADMIN_CLIENT,
    WORKFORCE_SUB,
    LocalCis,
    LocalM2M,
)
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa911_preview_cap import DSN, FakeDatabase, auth

ROOT = Path(__file__).resolve().parents[3]
PATH = "/booking/workqueue/v1/counts"
CRM_STAFF_CLIENT = "crmstaffclient000000000001"
ROW_FRAGMENT = "FROM booking.staff_users WHERE cognito_iss = $1 AND cognito_sub = $2"
WRITES = ("INSERT ", "UPDATE ", "DELETE ", "MERGE ", "COPY ", "CREATE ", "ALTER ", "DROP ", "TRUNCATE ", "GRANT ")


class SpyConn(ScriptedConn):
    """ScriptedConn that records the transactions it opens (read-only or not)."""

    def __init__(self) -> None:
        super().__init__()
        self.tx: list[bool] = []

    @asynccontextmanager
    async def transaction(self, readonly: bool = False, **_: Any):
        self.tx.append(readonly)
        yield self


def _row(active: bool = True, role: str = "sales") -> dict[str, Any]:
    now = datetime(2026, 12, 1, tzinfo=UTC)
    return {
        "cis_user_id": f"cog:{WORKFORCE_SUB}",
        "email": "thu@adventure.asia",
        "name": "Thu Le",
        "role": role,
        "active": active,
        "cis_role": None,
        "created_at": now,
        "updated_at": now,
        "last_seen_at": now,
        "cognito_sub": WORKFORCE_SUB,
    }


@pytest.fixture
def counted(monkeypatch):
    seen: list[str] = []
    real = my_work.tiles_for

    def fake(staff: Staff):
        def counter(key: str):
            async def _count(conn, _staff):
                seen.append(key)
                return {"count": 3, "oldest_at": None}

            return _count

        return [dataclasses.replace(t, count=counter(t.key)) for t in real(staff)]

    monkeypatch.setattr(my_work, "tiles_for", fake)
    wq.LIMITER.clear()
    ws.clear_cache()
    admin_mfa._switch.update(at=None, value=None)
    yield seen
    wq.LIMITER.clear()
    ws.clear_cache()


def _client(cis: LocalCis, conn: ScriptedConn, environment: str = "test", **overrides: Any) -> TestClient:
    values = {
        "database_url": DSN,
        "environment": environment,
        "cognito_cis_admin_client_id": CIS_ADMIN_CLIENT,
        "cognito_crm_staff_client_id": CRM_STAFF_CLIENT,
        **overrides,
    }
    settings = replace(cis.settings(), **values)
    staff_verifier = identity_config.build_staff_verifier(settings, cis.fetch)
    wq_verifier = identity_config.build_workqueue_verifier(settings, cis.fetch)
    app = create_app(settings, FakeDatabase(settings, conn), staff_verifier, workqueue_verifier=wq_verifier)
    return TestClient(app)


SETTINGS_FRAGMENT = "FROM booking.settings WHERE key = $1"


def _settings_row(**values: Any) -> dict[str, Any]:
    return {"value": json.dumps({**ws.SEED, **values}), "updated_at": datetime(2026, 12, 8, tzinfo=UTC)}


def _person_calls(conn: SpyConn) -> list[tuple[str, tuple[Any, ...]]]:
    """The statements of a request apart from the switch read (bk-093 row, the same for every caller)."""
    return [c for c in conn.calls if SETTINGS_FRAGMENT not in c[0]]


def _conn(row: dict | None = None, **settings: Any) -> SpyConn:
    conn = SpyConn()
    conn.on(ROW_FRAGMENT, row if row is not None else _row())
    conn.on(SETTINGS_FRAGMENT, _settings_row(**settings))
    return conn


def _token(cis: LocalCis, groups=("booking-sales", "cis-content"), client: str = CIS_ADMIN_CLIENT, **extra) -> str:
    return cis.workforce.token(list(groups), client_id=client, **extra)


def _validator() -> Draft202012Validator:
    doc = yaml.safe_load((ROOT / "docs/contracts/workqueue.counts.v1.openapi.yaml").read_text())
    schemas = doc["components"]["schemas"]
    text = json.dumps({"$defs": schemas, **schemas["WorkqueueCounts"]}).replace("#/components/schemas/", "#/$defs/")
    return Draft202012Validator(json.loads(text))


# ── happy path and contract ─────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("client", [CIS_ADMIN_CLIENT, CRM_STAFF_CLIENT])
def test_a_peer_staff_token_gets_its_booking_queues(counted, client):
    cis = LocalCis()
    conn = _conn()
    with _client(cis, conn) as c:
        r = c.get(PATH, headers=auth(_token(cis, client=client)))
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    assert not [h for h in r.headers if h.lower().startswith("access-control-")]
    body = r.json()
    assert (body["contract"], body["app"], body["access"]) == ("workqueue.counts.v1", "booking", "granted")
    sales = replace(Staff.from_row(_row()), role="sales")
    expected = [t.key for t in my_work.TILES if sales.can(t.capability)]
    assert [q["key"] for q in body["queues"]] == expected == counted
    assert not list(_validator().iter_errors(body))
    by_key = {q["key"]: q for q in body["queues"]}
    assert by_key["b2b_on_request"]["late"] is None and by_key["b2b_on_request"]["counted"] == 3


def test_an_overdue_queue_reports_every_item_late(counted):
    cis = LocalCis()
    with _client(cis, _conn(_row(role="admin"))) as c:
        body = c.get(PATH, headers=auth(_token(cis, ("booking-admin", "cis-admin"), amr=["otp"]))).json()
    q = {q["key"]: q for q in body["queues"]}["supplier_bills_overdue"]
    assert (q["band"], q["counted"], q["late"], q["due_today"]) == ("late", 3, 3, None)


def test_a_counter_that_fails_is_unavailable_not_zero(counted, monkeypatch):
    import asyncpg

    real = my_work.tiles_for

    def failing(staff):
        tiles = real(staff)

        async def boom(conn, _staff):
            raise asyncpg.QueryCanceledError("canceling statement due to statement timeout")

        return [dataclasses.replace(tiles[0], count=boom), *tiles[1:]]

    monkeypatch.setattr(my_work, "tiles_for", failing)
    cis = LocalCis()
    with _client(cis, _conn()) as c:
        body = c.get(PATH, headers=auth(_token(cis))).json()
    assert body["queues"][0] | {"key": "-"} == {
        "key": "-",
        "band": body["queues"][0]["band"],
        "counted": None,
        "late": None,
        "due_today": None,
        "available": False,
    }
    assert all(q["available"] for q in body["queues"][1:])


# ── T4 audience ──────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("client", [BOOKING_STAFF_CLIENT, BREAKGLASS_CLIENT, "academyweb0000000000000001"])
def test_the_apps_own_clients_and_others_are_wrong_audience(counted, client):
    cis = LocalCis()
    conn = _conn()
    with _client(cis, conn) as c:
        r = c.get(PATH, headers=auth(_token(cis, client=client)))
    assert r.status_code == 403 and r.json() == {"detail": "wrong_audience"}
    assert _person_calls(conn) == []


def test_a_token_of_another_pool_is_wrong_audience(counted):
    cis = LocalCis()
    with _client(cis, _conn()) as c:
        r = c.get(PATH, headers=auth(LocalM2M().token()))
    assert r.status_code == 403 and r.json()["detail"] == "wrong_audience"


@pytest.mark.parametrize("extra", [{"token_use": "id"}, {"exp_in": -60}, {"iss": "https://evil.example"}])
def test_id_expired_or_foreign_tokens_are_401(counted, extra):
    cis = LocalCis()
    conn = _conn()
    with _client(cis, conn) as c:
        r = c.get(PATH, headers=auth(_token(cis, **extra)))
    assert r.status_code == 401 and r.json()["detail"] == "invalid_token"
    assert _person_calls(conn) == []


def test_no_bearer_and_a_forged_signature_are_401(counted):
    cis = LocalCis()
    with _client(cis, _conn()) as c:
        assert c.get(PATH).json()["detail"] == "missing_bearer_token"
        forged = LocalCis().workforce.token(["booking-sales"], client_id=CIS_ADMIN_CLIENT)
        assert c.get(PATH, headers=auth(forged)).status_code == 401


def test_peer_clients_never_reach_the_staff_routes(counted):
    cis = LocalCis()
    with _client(cis, _conn()) as c:
        r = c.get("/booking/my-work/summary", headers=auth(_token(cis, client=CRM_STAFF_CLIENT)))
    assert r.status_code == 401
    staff_clients = {cid for cfg in identity_config.booking_staff_issuers(cis.settings()) for cid in cfg.client_ids}
    assert not staff_clients & {CIS_ADMIN_CLIENT, CRM_STAFF_CLIENT}


def test_no_peer_client_configured_is_503(counted):
    cis = LocalCis()
    with _client(cis, _conn(), cognito_crm_staff_client_id="") as c:
        c.app.state.workqueue_verifier = None
        r = c.get(PATH, headers=auth(_token(cis)))
    assert r.status_code == 503 and r.json()["detail"] == "auth_unavailable"


# ── T1b scope, T10 view-as, T6 parameters, methods, T3 headers ───────────────────────────────────────────────


def test_the_self_service_scope_is_refused(counted):
    cis = LocalCis()
    conn = _conn()
    with _client(cis, conn) as c:
        r = c.get(PATH, headers=auth(_token(cis, scope="openid aws.cognito.signin.user.admin")))
    assert r.status_code == 403 and r.json()["detail"] == "scope_refused"
    assert _person_calls(conn) == []


@pytest.mark.parametrize("header", ["x-booking-view-as", "x-staff-view-as"])
def test_a_view_as_header_is_refused(counted, header):
    cis = LocalCis()
    conn = _conn()
    with _client(cis, conn) as c:
        r = c.get(PATH, headers={**auth(_token(cis)), header: "s-1"})
    assert r.status_code == 403 and r.json()["detail"] == "view_as_refused" and _person_calls(conn) == []


def test_a_query_string_is_400_and_other_methods_405(counted):
    cis = LocalCis()
    with _client(cis, _conn()) as c:
        assert c.get(PATH + "?agency=x", headers=auth(_token(cis))).json() == {"detail": "no_params"}
        assert c.post(PATH, headers=auth(_token(cis))).status_code == 405


# ── 6.4 who gets what ────────────────────────────────────────────────────────────────────────────────────────


def test_no_booking_group_is_200_none(counted, caplog):
    cis = LocalCis()
    conn = _conn()
    with caplog.at_level(logging.INFO), _client(cis, conn) as c:
        r = c.get(PATH, headers=auth(_token(cis, ("cis-admin",))))
    assert r.status_code == 200 and r.json()["access"] == "none" and r.json()["queues"] == []
    assert "workqueue_counts_refused" not in caplog.text and counted == [] and _person_calls(conn) == []


def test_never_signed_in_to_booking_is_link_required_and_nothing_is_written(counted):
    cis = LocalCis()
    conn = SpyConn().on(SETTINGS_FRAGMENT, _settings_row())  # no staff row
    with _client(cis, conn) as c:
        body = c.get(PATH, headers=auth(_token(cis))).json()
    assert body["access"] == "link_required" and body["queues"] == []
    assert not [sql for sql, _ in conn.calls if sql.lstrip().upper().startswith(WRITES)]


def test_an_inactive_row_is_none(counted):
    cis = LocalCis()
    with _client(cis, _conn(_row(active=False))) as c:
        assert c.get(PATH, headers=auth(_token(cis))).json()["access"] == "none"
    assert counted == []


def test_the_admin_mfa_rule_answers_mfa_required(counted, monkeypatch):
    async def on(_pool):
        return True

    monkeypatch.setattr(admin_mfa, "required", on)
    cis = LocalCis()
    with _client(cis, _conn(_row(role="admin"))) as c:
        body = c.get(PATH, headers=auth(_token(cis, ("booking-admin", "cis-admin"), amr=["pwd"]))).json()
        assert body["access"] == "mfa_required" and counted == []
        ok = c.get(PATH, headers=auth(_token(cis, ("booking-admin", "cis-admin"), amr=["pwd", "otp"]))).json()
    assert ok["access"] == "granted"


def test_the_role_comes_from_the_group_not_the_row_or_headers(counted):
    cis = LocalCis()
    with _client(cis, _conn(_row(role="admin"))) as c:
        body = c.get(
            PATH, headers={**auth(_token(cis, ("booking-sales",))), "x-admin-role": "admin", "x-booking-role": "admin"}
        ).json()
    keys = [q["key"] for q in body["queues"]]
    assert "supplier_bills_to_pay" not in keys and "b2b_on_request" in keys
    assert "payout.write" in PERMISSIONS


# ── T7 no writes, read-only transaction; T2 no outbound HTTP ─────────────────────────────────────────────────


def test_a_serve_request_never_writes_and_counts_read_only(counted):
    cis = LocalCis()
    conn = _conn(_row(role="admin"))
    with _client(cis, conn) as c:
        assert c.get(PATH, headers=auth(_token(cis, ("booking-admin", "cis-admin"), amr=["otp"]))).status_code == 200
    statements = [sql for sql, _ in conn.calls] + [sql for sql, _ in conn.fence_calls]
    assert not [s for s in statements if s.lstrip().upper().startswith(WRITES)], statements
    assert conn.tx and conn.tx[0] is True
    assert "SET LOCAL statement_timeout = 1500" in statements


def test_the_serve_route_makes_no_outbound_call(counted, monkeypatch):
    calls: list = []

    async def no_send(self, request, **kw):
        calls.append(request.url)
        raise AssertionError("outbound call")

    monkeypatch.setattr(httpx.AsyncClient, "send", no_send)
    cis = LocalCis()
    with _client(cis, _conn()) as c:
        assert c.get(PATH, headers=auth(_token(cis))).status_code == 200
    assert calls == []


# ── T14 logs ─────────────────────────────────────────────────────────────────────────────────────────────────


def test_logs_carry_no_token_email_or_name(counted, caplog):
    cis = LocalCis()
    token = _token(cis)
    with caplog.at_level(logging.DEBUG), _client(cis, _conn()) as c:
        c.get(PATH, headers=auth(token))
        c.get(PATH, headers=auth(_token(cis, client=BOOKING_STAFF_CLIENT)))
    text = caplog.text
    assert token not in text and "eyJ" not in text and "@" not in text and "Thu Le" not in text
    assert "workqueue_counts_served app=booking client=cis-admin" in text
    assert "reason=wrong_audience" in text


# ── T12 limits, T17 switch ───────────────────────────────────────────────────────────────────────────────────


def test_the_person_limit_answers_429(counted):
    cis = LocalCis()
    token = _token(cis)
    with _client(cis, _conn(serve_per_minute=2)) as c:
        assert [c.get(PATH, headers=auth(token)).status_code for _ in range(2)] == [200, 200]
        r = c.get(PATH, headers=auth(token))
    assert r.status_code == 429 and r.json()["detail"] == "rate_limited" and int(r.headers["retry-after"]) >= 1


@pytest.mark.parametrize("environment", ["prod", "staging"])
def test_the_switch_is_off_outside_dev(counted, environment):
    cis = LocalCis()
    with _client(cis, _conn(), environment=environment) as c:
        r = c.get(PATH, headers=auth(_token(cis)))
    assert r.status_code == 503 and r.json()["detail"] == "workqueue_disabled"


# ── registry parity ──────────────────────────────────────────────────────────────────────────────────────────


def test_the_booking_keys_match_the_registry_and_my_work():
    registry = json.loads((ROOT / "docs/contracts/rules/workqueue.registry.v1.json").read_text())
    booking = registry["apps"]["booking"]["queues"]
    assert list(booking) == list(wq.QUEUES)
    # AA-1405: a Booking-only tile (LOCAL_ONLY) is never in the registry and never served to a peer
    assert not set(wq.QUEUES) & wq.LOCAL_ONLY
    assert set(wq.QUEUES) | wq.LOCAL_ONLY == {t.key for t in my_work.TILES}
    for key, (band, all_late) in wq.QUEUES.items():
        assert booking[key]["band"] == band and (booking[key]["due"] == "overdue") is all_late
