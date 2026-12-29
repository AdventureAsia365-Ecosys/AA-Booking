"""AA-1390 — GET /booking/today/peers: the relay that asks another app for the signed-in person's counts with the
person's own access token (root ADR 0025 decision 6; relay tests 2, 5, 6, 7, 10 and 11 of 6.9).

- who may be asked for: view-as, preview, break-glass, another client, the self-service scope, no verified token and
  the switch give their state with ZERO calls, also when the person's own answer is in the cache;
- what goes out: exactly Authorization, Accept and a constant User-Agent (Sentry on), no query, no redirect
  followed, no cookie;
- what each answer becomes, the cache rules, the limits; log lines without token, name, e-mail or count.
httpx MockTransport, a fake clock, local RSA keys: no network."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest
import sentry_sdk
from fastapi.testclient import TestClient

from app import workqueue as wq
from app import workqueue_peers as wp
from app import workqueue_settings as ws
from app.auth import admin_mfa, identity_config, view_as
from app.auth.identity_verifier import Principal
from app.auth.staff import Staff
from app.main import create_app
from app.observability import sentry
from app.settings import SettingsError, load_settings
from tests.staff_tokens import (
    BOOKING_STAFF_CLIENT,
    BOOKING_STAFF_PREVIEW_CLIENT,
    BREAKGLASS_CLIENT,
    CIS_ADMIN_CLIENT,
    WORKFORCE_ISSUER,
    LocalCis,
    LocalWorkforce,
)
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa911_preview_cap import DSN, IDENTITY_SELECT, FakeDatabase, auth, cognito_row

ROOT = Path(__file__).resolve().parents[3]
PATH = "/booking/today/peers"
ORIGIN = "https://api-cis.lumiguides.it.com"
CIS_URL = ORIGIN + "/workqueue/v1/counts"
PERSON = "Quynh Example"
EMAIL = "quynh@example.test"
ON = ws.Values(**ws.SEED)
SETTINGS = LocalCis().settings()
KEYS = LocalWorkforce()  # one RSA key for the relay tests: a token is signed, never verified, there


def queue(key: str = "review_waiting", counted: Any = 7, **extra: Any) -> dict[str, Any]:
    band = wp.CIS.queues.get(key, "do")
    return {"key": key, "band": band, "counted": counted, "late": None, "due_today": None, "available": True, **extra}


def counts(*queues: dict[str, Any], access: str = "granted", **extra: Any) -> dict[str, Any]:
    return {
        "contract": "workqueue.counts.v1",
        "app": "cis",
        "checked_at": "2026-12-29T01:12:00Z",
        "access": access,
        "queues": list(queues),
        **extra,
    }


class FakePeer:
    """The CIS serve route: answers ``self.answer`` (a body, a (status, body, headers) or a handler), keeps requests."""

    def __init__(self, answer: Any = None) -> None:
        self.answer = counts(queue()) if answer is None else answer
        self.requests: list[httpx.Request] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answer
        if isinstance(answer, Exception):
            raise answer
        if callable(answer):
            return await answer(request)
        status, body, headers = answer if isinstance(answer, tuple) else (200, answer, {})
        if isinstance(body, dict):
            return httpx.Response(status, json=body, headers=headers)
        return httpx.Response(status, content=body, headers=headers)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make_relay(peer: Any, clock: Callable[[], float] | None = None, **settings: Any) -> wp.Relay:
    values = {"workqueue_peer_cis_origin": ORIGIN, **settings}
    return wp.Relay(replace(SETTINGS, **values), transport=httpx.MockTransport(peer), clock=clock or Clock())


def session(sub: str = "sub-a", amr: tuple[str, ...] = ("pwd", "otp"), **claims: Any) -> tuple[Principal, str]:
    client = claims.pop("client_id", BOOKING_STAFF_CLIENT)
    token = KEYS.token(["booking-admin"], sub=sub, email=EMAIL, client_id=client, amr=list(amr), **claims)
    return Principal(WORKFORCE_ISSUER, sub, client, ("booking-admin",), EMAIL, None, sub), token


STAFF = Staff("cog:sub-a", EMAIL, PERSON, "admin", True, None)


async def cis(relay: wp.Relay, who: Any = None, staff: Staff = STAFF, values: ws.Values = ON) -> wp.PeerCounts:
    out = await relay.fetch_peers(session() if who is None else who, staff, values)
    assert [p.app for p in out.peers] == ["cis", "partner"]
    assert out.peers[1] == wp.PeerCounts(app="partner", state="none")  # no registry keys yet: never asked
    return out.peers[0]


def counted(p: wp.PeerCounts) -> dict[str, int | None]:
    return {q.key: q.counted for q in p.queues}


# ── the registry ──────────────────────────────────────────────────────────────────────────────────────────────


def test_the_peer_keys_are_the_registry_blocks() -> None:
    apps = json.loads((ROOT / "docs/contracts/rules/workqueue.registry.v1.json").read_text())["apps"]
    for peer in wp.PEERS:
        assert list(peer.queues.items()) == [(k, q["band"]) for k, q in apps[peer.app]["queues"].items()]
    assert {p.app for p in wp.PEERS} | {wq.APP} == set(apps)


# ── zero calls, also with a warm cache ────────────────────────────────────────────────────────────────────────

VIEW = view_as.ViewAs("s", "sales", "Sales", "admin", "2026-12-29T02:00:00Z")
SCOPE = "openid aws.cognito.signin.user.admin"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("who", "staff", "values", "state"),
    [
        ({}, replace(STAFF, view_as=VIEW), ON, "view_as"),
        ({}, replace(STAFF, preview=True), ON, "unavailable"),
        ({"client_id": BREAKGLASS_CLIENT}, STAFF, ON, "unavailable"),
        ({"client_id": BOOKING_STAFF_PREVIEW_CLIENT}, STAFF, ON, "unavailable"),
        ({"client_id": CIS_ADMIN_CLIENT}, STAFF, ON, "unavailable"),
        ({"scope": SCOPE}, STAFF, ON, "unavailable"),
        ({"scope": ["openid"]}, STAFF, ON, "unavailable"),
        (None, STAFF, ON, "unavailable"),
        ({}, STAFF, replace(ON, relay_enabled=False), "disabled"),
        ({}, STAFF, ws.OFF, "disabled"),
        # both: the person's own token is behind a view whatever client it came from
        ({"client_id": BREAKGLASS_CLIENT}, replace(STAFF, view_as=VIEW), ON, "view_as"),
    ],
    ids=["view_as", "preview", "breakglass", "preview_client", "other_client", "admin_scope", "odd_scope", "no_token",
         "relay_off", "unreadable", "view_as_breakglass"],
)  # fmt: skip
async def test_nothing_is_sent_and_no_kept_count_is_shown(who, staff, values, state) -> None:
    peer = FakePeer()
    relay = make_relay(peer)
    refused = None if who is None else session(**who)
    for warm in (False, True):
        if warm:
            assert (await cis(relay)).state == "ok" and len(peer.requests) == 1
        out = (await relay.fetch_peers(refused, staff, values)).peers[0]
        assert out == wp.PeerCounts(app="cis", state=state)
        assert len(peer.requests) == int(warm)


@pytest.mark.asyncio
@pytest.mark.parametrize("environment", ["prod", "stg", ""])
async def test_the_relay_is_off_outside_dev_until_phase_b(environment: str, monkeypatch) -> None:
    peer = FakePeer()
    relay = make_relay(peer, environment=environment)
    assert (await cis(relay)).state == "disabled" and peer.requests == []
    monkeypatch.setattr(wq, "PHASE_B_LIVE", True)
    assert (await cis(relay)).state == "ok"


@pytest.mark.asyncio
async def test_no_origin_is_unavailable_without_a_call() -> None:
    peer = FakePeer()
    assert (await cis(make_relay(peer, workqueue_peer_cis_origin=""))).state == "unavailable" and peer.requests == []


# ── what goes out ─────────────────────────────────────────────────────────────────────────────────────────────


class _Capture(sentry_sdk.transport.Transport):
    def capture_envelope(self, envelope: Any) -> None:
        pass


@pytest.mark.asyncio
async def test_exactly_three_headers_leave_with_sentry_on() -> None:
    who = session()
    peer = FakePeer((200, counts(queue()), {"Set-Cookie": "track=1; Domain=lumiguides.it.com; Path=/"}))
    clock = Clock()
    settings = replace(SETTINGS, sentry_dsn="https://public@o1.ingest.example.test/1")
    real_init = sentry_sdk.init
    with patch("sentry_sdk.init", lambda **kw: real_init(**{**kw, "traces_sample_rate": 1.0}, transport=_Capture)):
        assert sentry.init_sentry(settings)
    try:
        assert sentry_sdk.get_client().get_integration("httpx") is not None  # it starts by itself
        with sentry_sdk.start_transaction(name="today"):
            relay = make_relay(peer, clock)
            await cis(relay, who)
            clock.now += 61  # a second call: a cookie the peer set must not come back
            await cis(relay, who)
    finally:
        sentry_sdk.get_client().close()
        real_init()  # back to a disabled client for the rest of the run
    assert len(peer.requests) == 2
    for request in peer.requests:
        assert (request.method, str(request.url), request.content) == ("GET", CIS_URL, b"")
        assert dict(request.headers) == {
            "host": "api-cis.lumiguides.it.com",
            "authorization": f"Bearer {who[1]}",
            "accept": "application/json",
            # Required: the web ACL of the peer's API blocks a request without one (AWSManagedRulesCommonRuleSet,
            # sub-rule NoUserAgent_HEADER) with a 403 before the app sees it. MockTransport has no web ACL.
            "user-agent": "aa-booking-relay",
        }


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
async def test_a_redirect_is_refused(status: int) -> None:
    peer = FakePeer((status, b"", {"Location": "https://elsewhere.example.test/"}))
    assert (await cis(make_relay(peer))).state == "unavailable"
    assert [str(r.url) for r in peer.requests] == [CIS_URL]


@pytest.mark.asyncio
async def test_the_environment_adds_no_proxy_and_no_netrc(monkeypatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.test:3128")
    relay = make_relay(FakePeer())
    await cis(relay)
    assert relay._client is not None and relay._client.trust_env is False and relay._client._mounts == {}
    await relay.aclose()
    assert relay._client is None


# ── what each answer becomes ──────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_good_answer_is_kept_for_the_fresh_window() -> None:
    peer, clock = FakePeer(counts(queue("content_to_publish", 0), queue("review_waiting", 4))), Clock()
    relay = make_relay(peer, clock)
    first = await cis(relay)
    assert (first.state, first.age_s, counted(first)) == ("ok", 0, {"review_waiting": 4, "content_to_publish": 0})
    assert [q.key for q in first.queues] == ["review_waiting", "content_to_publish"]  # the registry's order
    clock.now += 59
    again = await cis(relay)
    assert (again.state, again.age_s, len(peer.requests)) == ("ok", 59, 1)
    assert again.checked_at == first.checked_at and first.checked_at.tzinfo is not None
    clock.now += 1
    assert (await cis(relay)).age_s == 0 and len(peer.requests) == 2
    clock.now += 11
    await cis(relay, values=replace(ON, relay_fresh_s=10))  # the setting in force decides, also for a kept answer
    assert len(peer.requests) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("hole", [{"counted": None}, {"available": False}, {"available": False, "counted": None}])
async def test_a_queue_without_a_number_is_partial_never_zero(hole: dict[str, Any]) -> None:
    peer = FakePeer(counts(queue("review_waiting", 4), queue("supply_drafts", **{"counted": 9, **hole})))
    relay = make_relay(peer)
    out = await cis(relay)
    assert out.state == "partial" and counted(out) == {"review_waiting": 4, "supply_drafts": None}
    assert [q.available for q in out.queues] == [True, False]
    assert await cis(relay) == out and len(peer.requests) == 1


BAD = {
    "timeout": httpx.ReadTimeout("slow"),
    "network": httpx.ConnectError("no route"),
    "odd_error": RuntimeError("boom"),
    "500": (500, {"detail": "x"}, {}),
    "503": (503, {"detail": "unavailable"}, {}),
    "503_list": (503, b"[]", {}),
    "503_html": (503, b"<html></html>", {}),
    "404": (404, {"detail": "Not Found"}, {}),
    "302": (302, b"", {"Location": CIS_URL}),
    "204": (204, b"", {}),
    "html": (200, b"<html><body>Sign in</body></html>", {"Content-Type": "text/html"}),
    "empty": (200, b"", {}),
    "nan": (200, json.dumps(counts(queue(counted=float("nan")))).encode(), {}),
    "infinity": (200, json.dumps(counts(queue(counted=float("inf")))).encode(), {}),
    "fraction": counts(queue(counted=1.5)),
    "float": counts(queue(counted=3.0)),
    "text": counts(queue(counted="3")),
    "bool": counts(queue(counted=True)),
    "negative": counts(queue(counted=-1)),
    "too_big": counts(queue(counted=100_001)),
    "late_too_big": counts(queue(late=100_001)),
    "missing_field": counts({"key": "review_waiting", "band": "decide", "counted": 1}),
    "odd_available": counts(queue(available="yes")),
    "duplicate": counts(queue(counted=1), queue(counted=2)),
    "too_many": counts(*[queue(f"made_up_{n}") for n in range(65)]),
    "other_app": counts(queue(), app="partner"),
    "other_contract": counts(queue(), contract="workqueue.counts.v2"),
    "odd_access": counts(queue(), access="admin"),
    "odd_time": counts(queue(), checked_at="soon"),
    "list": (200, b"[]", {}),
    "deep": (200, b"[" * 60_000, {}),
    "too_long": counts(queue(), note="x" * 70_000),
    "encoded": (200, b"x", {"Content-Encoding": "br"}),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", list(BAD))
async def test_a_failure_shows_the_last_counts_as_stale_then_unavailable(bad: str) -> None:
    peer, clock = FakePeer(BAD[bad]), Clock()
    relay = make_relay(peer, clock)
    assert await cis(relay) == wp.PeerCounts(app="cis", state="unavailable")  # nothing kept: no number at all
    peer.answer = counts(queue(counted=7))
    good = await cis(relay)
    assert good.state == "ok" and len(peer.requests) == 2  # the failure itself was not kept
    peer.answer = BAD[bad]
    clock.now += 900
    old = await cis(relay)
    assert (old.state, old.age_s, counted(old)) == ("stale", 900, {"review_waiting": 7})
    assert old.checked_at == good.checked_at
    clock.now += 1  # the age runs from the last good answer, not from the last try
    assert await cis(relay) == wp.PeerCounts(app="cis", state="unavailable")
    assert len(peer.requests) == 4


@pytest.mark.asyncio
async def test_stale_max_zero_never_shows_an_old_count() -> None:
    peer, clock = FakePeer(), Clock()
    relay, values = make_relay(peer, clock), replace(ON, relay_stale_max_s=0)
    await cis(relay, values=values)
    peer.answer, clock.now = BAD["500"], clock.now + 61
    assert (await cis(relay, values=values)).state == "unavailable"


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [(401, {}, {}), (403, {}, {}), (503, {"detail": "workqueue_disabled"}, {})])
async def test_a_refusal_or_the_serve_switch_drops_the_kept_counts(answer: Any) -> None:
    peer, clock = FakePeer(), Clock()
    relay = make_relay(peer, clock)
    await cis(relay)
    peer.answer, clock.now = answer, clock.now + 61
    assert await cis(relay) == wp.PeerCounts(app="cis", state="unavailable")
    peer.answer = BAD["500"]
    assert (await cis(relay)).state == "unavailable"  # dropped: a later failure has nothing to show as stale


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("header", "wait"),
    [("5", 5), ("0", 1), ("60", 60), ("99999", 60), ("9" * 5000, 60), ("-1", 60), ("²", 60), (None, 60),
     ("Wed, 30 Dec 2026 00:00:00 GMT", 60)],
)  # fmt: skip
async def test_rate_limited_waits_for_retry_after(header: str | None, wait: int) -> None:
    peer, clock = FakePeer(), Clock()
    relay = make_relay(peer, clock)
    await cis(relay)
    headers = {} if header is None else {"Retry-After": header.encode()}
    peer.answer, clock.now = (429, {"detail": "rate_limited"}, headers), clock.now + 100
    first = await cis(relay)
    assert (first.state, first.age_s, counted(first)) == ("rate_limited", 100, {"review_waiting": 7})
    clock.now += wait - 0.5
    assert (await cis(relay)).state == "rate_limited" and len(peer.requests) == 2  # no call while told to wait
    peer.answer, clock.now = counts(queue(counted=1)), clock.now + 1
    assert counted(await cis(relay)) == {"review_waiting": 1} and len(peer.requests) == 3


@pytest.mark.asyncio
async def test_rate_limited_without_a_young_count_has_no_number() -> None:
    peer, clock = FakePeer((429, {}, {"Retry-After": "60"})), Clock()
    relay = make_relay(peer, clock)
    assert await cis(relay) == wp.PeerCounts(app="cis", state="rate_limited") == await cis(relay)
    assert len(peer.requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("access", ["none", "link_required", "mfa_required"])
async def test_an_access_state_is_kept_without_counts(access: str) -> None:
    peer, clock = FakePeer(), Clock()
    relay = make_relay(peer, clock)
    await cis(relay)
    peer.answer, clock.now = counts(queue(counted=9), access=access), clock.now + 61
    out = await cis(relay)
    assert (out.state, out.queues) == (access, [])
    assert (await cis(relay)).state == access and len(peer.requests) == 2  # one call per fresh window
    peer.answer, clock.now = BAD["500"], clock.now + 61
    assert await cis(relay) == wp.PeerCounts(app="cis", state="unavailable")  # the old counts are gone


@pytest.mark.asyncio
async def test_unknown_keys_and_fields_are_dropped_and_logged_without_their_text(caplog) -> None:
    peer = FakePeer(counts(queue(counted=2, title="Secret Tour"), queue("made_up_key", 5), owner_name="Secret Person"))
    with caplog.at_level(logging.DEBUG):
        out = await cis(make_relay(peer))
    assert out.state == "ok" and counted(out) == {"review_waiting": 2}
    assert "unknown_queues=1 unknown_fields=2" in caplog.text
    assert "Secret" not in caplog.text + out.model_dump_json() and "made_up_key" not in caplog.text


# ── who shares an answer ──────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_another_person_or_other_factors_never_share_an_answer() -> None:
    peer = FakePeer()
    relay = make_relay(peer)
    people = [
        session("sub-a", ("pwd", "otp")),
        session("sub-a", ("email_otp",)),
        session("sub-a", ()),
        session("sub-b", ("pwd", "otp")),
    ]
    await asyncio.gather(*(cis(relay, who) for who in people))  # together: no shared call either
    assert [r.headers["authorization"] for r in peer.requests] == [f"Bearer {token}" for _, token in people]
    await cis(relay, session("sub-a", ("otp", "pwd"), exp_in=800))  # a renewed token, the same person and factors
    assert len(peer.requests) == 4


def test_an_e2e_identity_has_its_own_key() -> None:
    principal, token = session()
    e2e = replace(principal, email="e2e-owner@e2e-mail.lumiguides.it.com")
    keys = [wp.caller_or_refusal(SETTINGS, STAFF, (p, token)) for p in (principal, e2e)]
    assert all(isinstance(k, wp._Caller) for k in keys) and keys[0].identity != keys[1].identity
    assert token not in repr(keys[0])


@pytest.mark.asyncio
async def test_loads_that_arrive_together_share_one_call_and_survive_a_closed_browser() -> None:
    gate = asyncio.Event()

    async def held(_: httpx.Request) -> httpx.Response:
        await gate.wait()
        return httpx.Response(200, json=counts(queue()))

    peer = FakePeer(held)
    relay = make_relay(peer)
    loads = [asyncio.create_task(cis(relay)) for _ in range(5)]
    await asyncio.sleep(0.01)
    loads[0].cancel()  # the one that started the call goes away
    gate.set()
    done = await asyncio.gather(*loads, return_exceptions=True)
    assert isinstance(done[0], asyncio.CancelledError) and [p.state for p in done[1:]] == ["ok"] * 4
    assert len(peer.requests) == 1 and relay._flights == {}


@pytest.mark.asyncio
async def test_the_cache_is_bounded(monkeypatch) -> None:
    monkeypatch.setattr(wp, "MAX_ENTRIES", 3)
    peer = FakePeer()
    relay = make_relay(peer)
    for n in range(5):
        await cis(relay, session(f"sub-{n}"))
    assert len(relay._entries) == 3 and {k[2] for k in relay._entries} == {"sub-2", "sub-3", "sub-4"}


# ── limits ────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [8, 3])
async def test_fifty_people_at_once_stay_within_the_limit(limit: int) -> None:
    out, most = 0, 0

    async def slow(_: httpx.Request) -> httpx.Response:
        nonlocal out, most
        out += 1
        most = max(most, out)
        await asyncio.sleep(0.005)
        out -= 1
        return httpx.Response(200, json=counts(queue()))

    peer = FakePeer(slow)
    relay, values = make_relay(peer), replace(ON, relay_max_parallel=limit)
    people = [session(f"sub-{n}") for n in range(50)]
    got = await asyncio.gather(*(cis(relay, who, values=values) for who in people))
    assert [p.state for p in got] == ["ok"] * 50 and (most, len(peer.requests)) == (limit, 50)


class Drip(httpx.AsyncByteStream):
    """A body that never ends: each byte arrives in time, the whole never does."""

    async def __aiter__(self):
        while True:
            await asyncio.sleep(0.02)
            yield b" "


@pytest.mark.asyncio
async def test_a_slow_body_and_the_wait_for_a_slot_stop_at_the_total_limit(caplog) -> None:
    async def drip(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=Drip())

    peer = FakePeer(drip)
    relay, values = make_relay(peer), replace(ON, relay_timeout_ms=500, relay_max_parallel=1)
    loop = asyncio.get_running_loop()
    started = loop.time()
    with caplog.at_level(logging.INFO):
        got = await asyncio.gather(*(cis(relay, session(f"sub-{n}"), values=values) for n in range(3)))
    assert [p.state for p in got] == ["unavailable"] * 3
    assert 0.4 < loop.time() - started < 1.4  # the waiting ones did not get a limit of their own after the first
    assert caplog.text.count("reason=timeout") == 3


# ── logs ──────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_log_line_holds_no_token_name_email_count_or_body(caplog) -> None:
    who = session()
    peer, clock = FakePeer(counts(queue(counted=73_519))), Clock()
    relay = make_relay(peer, clock)
    with caplog.at_level(logging.DEBUG):
        await cis(relay, who)
        for answer in (httpx.ConnectError(who[1]), (401, {"detail": "body text"}, {}), (200, b"body text", {})):
            peer.answer, clock.now = answer, clock.now + 61
            await cis(relay, who)
        await cis(relay, who, staff=replace(STAFF, view_as=VIEW))
    lines = [r.getMessage() for r in caplog.records if r.name == wp.__name__]
    assert "workqueue_peer_read app=cis state=ok status=200 reason=- " in lines[0]
    assert "queues=1 stale=False staff=cog:sub-a" in lines[0]
    assert "state=stale status=- reason=ConnectError" in lines[1] and "stale=True" in lines[1]
    assert "state=unavailable status=401 reason=refused" in lines[2]
    assert "status=200 reason=bad_body_not_json" in lines[3]
    assert "workqueue_peer_not_asked app=cis state=view_as" in lines[4]
    for secret in (who[1], who[1].split(".")[2], "Bearer", PERSON, EMAIL, "73519", "body text"):
        assert secret not in caplog.text


# ── origins ───────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", ["workqueue_peer_cis_origin", "workqueue_peer_crm_origin"])
@pytest.mark.parametrize(
    "origin",
    [
        "http://api-cis.lumiguides.it.com",
        "https://api-cis.lumiguides.it.com/",
        "https://api-cis.lumiguides.it.com/x",
        "https://api-cis.lumiguides.it.com:8443",
        "https://api-cis.lumiguides.it.com?x=1",
        "https://api-cis.lumiguides.it.com#x",
        "https://api-cis.lumiguides.it.com\n",
        "https://user@api-cis.lumiguides.it.com",
        "https://api-cis.lumiguides.it.com@evil.example",
        "https://api-cis.lumiguides.it.com.evil.example",
        "https://evil.example/.lumiguides.it.com",
        "https://evillumiguides.it.com",
        "https://lumiguides.it.com",
        "https://api-cis-lumiguides-it-com",
        "api-cis.lumiguides.it.com",
    ],
)
def test_a_bad_origin_stops_start_up(name: str, origin: str) -> None:
    with pytest.raises(SettingsError, match=name.upper()):
        replace(SETTINGS, **{name: origin})


def test_a_bad_origin_in_the_environment_stops_load_settings() -> None:
    with pytest.raises(SettingsError, match="WORKQUEUE_PEER_CIS_ORIGIN"):
        load_settings({"ENVIRONMENT": "dev", "WORKQUEUE_PEER_CIS_ORIGIN": "https://evil.example"})


@pytest.mark.parametrize(
    ("environment", "cis_origin", "crm_origin"),
    [
        ("dev", ORIGIN, "https://partner-dev.lumiguides.it.com"),
        ("test", ORIGIN, "https://partner-dev.lumiguides.it.com"),
        ("local", ORIGIN, "https://partner-dev.lumiguides.it.com"),
        ("prod", "", ""),
        ("staging", "", ""),
    ],
)
def test_the_origins_have_defaults_in_dev_only(environment: str, cis_origin: str, crm_origin: str) -> None:
    s = load_settings({"ENVIRONMENT": environment})
    assert (s.workqueue_peer_cis_origin, s.workqueue_peer_crm_origin) == (cis_origin, crm_origin)
    named = load_settings({"ENVIRONMENT": environment, "WORKQUEUE_PEER_CIS_ORIGIN": "https://cis2.lumiguides.it.com"})
    assert named.workqueue_peer_cis_origin == "https://cis2.lumiguides.it.com"


# ── the route, through the real staff sign-in ─────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _clean() -> Any:
    ws.clear_cache()
    admin_mfa.reset()
    yield
    ws.clear_cache()
    admin_mfa.reset()


def _conn(role: str = "admin", **values: Any) -> ScriptedConn:
    row = {"value": json.dumps({**ws.SEED, **values}), "updated_at": datetime(2026, 12, 29, tzinfo=UTC)}
    return ScriptedConn().on(IDENTITY_SELECT, cognito_row(role)).on("FROM booking.settings WHERE key = $1", row)


def _app(cis_pool: LocalCis, conn: ScriptedConn, peer: FakePeer) -> TestClient:
    settings = replace(cis_pool.settings(), database_url=DSN, workqueue_peer_cis_origin=ORIGIN)
    relay = wp.Relay(settings, transport=httpx.MockTransport(peer))
    verifier = identity_config.build_staff_verifier(settings, cis_pool.fetch)
    return TestClient(create_app(settings, FakeDatabase(settings, conn), verifier, workqueue_relay=relay))


def _own(pool: LocalCis, role: str = "admin", **claims: Any) -> str:
    return pool.workforce.token([f"booking-{role}"], amr=["pwd", "otp"], **claims)


@pytest.mark.parametrize("role", ["admin", "sales", "contracting", "finance", "content_creator"])
def test_any_staff_member_gets_the_counts_with_the_token_of_this_request(role: str) -> None:
    pool, peer = LocalCis(), FakePeer()
    token = _own(pool, role)
    with _app(pool, _conn(role), peer) as c:
        r = c.get(PATH, headers=auth(token))
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    first, second = r.json()["peers"]
    assert set(first) == {"app", "state", "checked_at", "age_s", "queues"}
    assert (first["app"], first["state"], first["queues"]) == ("cis", "ok", [queue()])
    assert (second["app"], second["state"], second["queues"]) == ("partner", "none", [])
    assert [x.headers["authorization"] for x in peer.requests] == [f"Bearer {token}"]


def test_a_query_string_never_reaches_the_peer() -> None:
    pool, peer = LocalCis(), FakePeer()
    with _app(pool, _conn(), peer) as c:
        assert c.get(PATH + "?origin=https://evil.example&app=x", headers=auth(_own(pool))).status_code == 200
    assert [str(r.url) for r in peer.requests] == [CIS_URL]


def test_no_or_a_bad_token_is_401_and_nothing_is_sent() -> None:
    pool, peer = LocalCis(), FakePeer()
    with _app(pool, _conn(), peer) as c:
        assert c.get(PATH).status_code == 401
        assert c.get(PATH, headers=auth("not.a.token")).status_code == 401
        assert c.get(PATH, headers=auth(_own(pool, client_id=CIS_ADMIN_CLIENT))).status_code == 401
    assert peer.requests == []


def test_a_view_a_break_glass_and_a_preview_session_send_nothing_after_the_persons_own_load(monkeypatch) -> None:
    pool, peer = LocalCis(), FakePeer()

    async def apply(_pool, _app, staff, _sub, _ref):
        return replace(staff, role="sales", view_as=VIEW)

    monkeypatch.setattr(view_as, "apply", apply)
    with _app(pool, _conn(), peer) as c:
        own = auth(_own(pool))
        assert c.get(PATH, headers=own).json()["peers"][0]["state"] == "ok"
        for headers, state in (
            ({**own, view_as.HEADER: "11111111-1111-4111-8111-111111111111"}, "view_as"),
            (auth(_own(pool, client_id=BREAKGLASS_CLIENT)), "unavailable"),
            (auth(_own(pool, client_id=BOOKING_STAFF_PREVIEW_CLIENT)), "unavailable"),
            (auth(_own(pool, scope=SCOPE)), "unavailable"),
        ):
            r = c.get(PATH, headers=headers)
            assert r.status_code == 200, r.text
            assert r.json()["peers"][0] == {
                "app": "cis", "state": state, "checked_at": None, "age_s": None, "queues": [],
            }  # fmt: skip
    assert len(peer.requests) == 1


def test_the_token_never_comes_from_the_raw_header() -> None:
    """A route reached without current_staff's verified pair (here: the dependency replaced) sends nothing."""
    from app.auth.staff import current_staff

    pool, peer = LocalCis(), FakePeer()
    c = _app(pool, _conn(), peer)
    c.app.dependency_overrides[current_staff] = lambda: STAFF
    with c:
        r = c.get(PATH, headers=auth(_own(pool)))
    assert r.json()["peers"][0]["state"] == "unavailable" and peer.requests == []


@pytest.mark.parametrize("missing", ["row", "relay_enabled", "off"])
def test_the_switch_off_or_missing_sends_nothing(missing: str) -> None:
    pool, peer, conn = LocalCis(), FakePeer(), _conn(relay_enabled=False)
    if missing == "row":
        conn.on("FROM booking.settings WHERE key = $1", None)
    elif missing == "relay_enabled":
        value = json.dumps({k: v for k, v in ws.SEED.items() if k != "relay_enabled"})
        conn.on("FROM booking.settings WHERE key = $1", {"value": value, "updated_at": None})
    with _app(pool, conn, peer) as c:
        assert c.get(PATH, headers=auth(_own(pool))).json()["peers"][0]["state"] == "disabled"
    assert peer.requests == []
