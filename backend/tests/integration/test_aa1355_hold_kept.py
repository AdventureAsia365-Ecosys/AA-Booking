"""AA-1355 (bk-093; root ADR 0024 decisions 5, 7c, 7d and 12) end to end over HTTP as role ``booking`` on PostgreSQL
(the AA-973 and AA-1357 fixtures): the agency's hold kept after a price change, and the stale-hash 409.

- A supplier's higher net makes the final quote and the hold runs on: at least the Pricing > Policy hours
  ``b2b_hold_after_price_change_hours`` (48) from now, recorded on the final quote (``hold_kept_until`` + basis), shown
  to the agency (``final_quote.hold_kept_until`` = the hold's ``expires_at``) and to staff ("Waiting for suppliers").
- The DMC's stated price hold (frozen on its request, counted from its answer) is the ceiling: AA never carries a
  gap. With two DMCs answered at different times the earlier lapse wins; a DMC price hold that already lapsed is not
  passed on (no final quote, the confirm is 409 ``supplier_not_confirmed`` with the line ``waiting``, staff see
  "lapsed"), until staff withdraw that request; the price is then passed on from the other DMC's net.
- The extension fields stay untouched, and once a price was passed on an extension never passes the DMC price hold
  that final quote was kept on (409 ``extend_limit``); before that (provisional price, suppliers pending) the DMC
  hold caps no extension.
- A confirm with the provisional hash after a rise is 409 ``final_quote_changed`` carrying the final quote; after a
  fall it still books at the final price; an expired hold is 410 ``hold_expired`` before the unseen-rise 409.

All names are invented."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import asyncpg
import httpx
import pytest

from app.db import Database
from tests.integration.test_aa1357_supplier_requests import requests_env  # noqa: F401 — fixture used by name
from tests.integration.test_aa1359_final_quote import (
    _answer_new_net,
    _quote_and_hold,
    _request_code,
    _request_code_of,
    _second_open_request,
)
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
    SALES,
    _m2m,
    _ok,
    _problem,
    _staff,
    admin,
    client,
    plan,
)
from tests.staff_tokens import LocalCis, LocalM2M

FIXTURES = (admin, client, plan, requests_env)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Database]


async def _as_owner(admin: asyncpg.Connection, *statements: tuple[str, tuple[Any, ...]]) -> None:
    async with admin.transaction():
        owner = await admin.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'booking'")
        await admin.execute(f'SET LOCAL ROLE "{owner}"')
        for sql, args in statements:
            await admin.execute(sql, *args)


async def _shorten(admin: asyncpg.Connection, hold_id: str, hours: int) -> None:
    """The hold runs out in ``hours`` (as if it was placed long ago): the kept time must then come from the rule."""
    await _as_owner(
        admin,
        ("UPDATE booking.b2b_holds SET expires_at = now() + make_interval(hours => $2) WHERE id = $1::uuid",
         (hold_id, hours)),
    )  # fmt: skip


async def _dmc_price_hold(admin: asyncpg.Connection, code: str, hours: int) -> None:
    """The request was sent under a DMC contract stating ``hours`` of price hold (its frozen terms basis)."""
    basis = {"contract_id": "00000000-0000-4000-8000-000000001355",
             "rules": {"price_hold_hours": {"value": hours, "source": "contract",
                                            "ref": "00000000-0000-4000-8000-000000001355"}}}  # fmt: skip
    await _as_owner(
        admin,
        ("ALTER TABLE booking.supplier_requests DISABLE TRIGGER supplier_requests_guard", ()),
        ("UPDATE booking.supplier_requests SET terms_basis = $2::jsonb WHERE code = $1", (code, json.dumps(basis))),
        ("ALTER TABLE booking.supplier_requests ENABLE TRIGGER supplier_requests_guard", ()),
    )


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text)


async def test_a_rise_keeps_the_hold_48_hours_and_a_stale_confirm_is_409(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "HK-UP")
    await _shorten(admin, hold["hold_id"], 2)
    before = datetime.now(UTC)
    await _answer_new_net(c, cis, await _request_code(admin, quote["quote_id"]), "1300000.00")
    url = f"/b2b/v1/holds/{hold['hold_id']}"
    held = await _ok(await c.get(url, headers=_m2m(m2m)))
    final = held["final_quote"]
    kept = _at(final["hold_kept_until"])
    assert held["expires_at"] == final["hold_kept_until"]  # the agency's hold runs exactly until the kept time
    assert before + timedelta(hours=48) - timedelta(minutes=1) <= kept <= datetime.now(UTC) + timedelta(hours=48)
    row = await admin.fetchrow(
        "SELECT h.extended_count, h.extended_at, h.extend_reason, f.terms_basis, f.hold_kept_until = h.expires_at"
        " AS same FROM booking.b2b_holds h JOIN booking.b2b_final_quotes f ON f.hold_id = h.id WHERE h.id = $1::uuid",
        hold["hold_id"],
    )
    assert (row["extended_count"], row["extended_at"], row["extend_reason"]) == (0, None, None)  # never an extension
    basis = json.loads(row["terms_basis"])
    assert row["same"] and basis["limited_by"] == "agency"
    assert basis["agency"] == {"key": "b2b_hold_after_price_change_hours", "value": 48, "source": "default",
                               "ref": None}  # fmt: skip
    assert "terms_basis" not in str(held) and "limited_by" not in str(held)  # the basis is staff only
    # Staff see the kept time and which rule set it.
    gate = await _ok(await c.get("/b2b-desk/supplier-gate?blocked=false&include_test=true", headers=_staff(cis, SALES)))
    [item] = [i for i in gate["items"] if i["hold_id"] == hold["hold_id"]]
    assert item["final_quote"]["hold_kept_until"] == final["hold_kept_until"]
    assert item["final_quote"]["hold_kept_by"] == "agency"
    # The provisional hash after a rise: 409 final_quote_changed with the final quote; nothing is booked.
    stale = await c.post(f"{url}/confirm", json={"price_hash": quote["price_hash"]}, headers=_m2m(m2m, "hk-up-stale"))
    body = _problem(stale, 409, "final_quote_changed")
    assert body["price_hash"] == final["price_hash"] and body["final_quote"] == final
    assert (await _ok(await c.get(url, headers=_m2m(m2m))))["status"] == "active"
    booked = await c.post(f"{url}/confirm", json={"price_hash": final["price_hash"]}, headers=_m2m(m2m, "hk-up-ok"))
    total = await admin.fetchval(
        "SELECT v.total_price FROM booking.trip_case_versions v WHERE v.trip_case_id = $1::uuid",
        (await _ok(booked, 201))["booking_id"],
    )
    assert Decimal(total) == Decimal(final["total_b2b_price"]["amount"])


async def test_the_dmc_price_hold_is_the_ceiling(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "HK-DMC")
    code = await _request_code(admin, quote["quote_id"])
    await _dmc_price_hold(admin, code, 12)
    await _answer_new_net(c, cis, code, "1200000.00")
    held = await _ok(await c.get(f"/b2b/v1/holds/{hold['hold_id']}", headers=_m2m(m2m)))
    kept = _at(held["final_quote"]["hold_kept_until"])
    assert kept <= datetime.now(UTC) + timedelta(hours=12)  # shorter than the 48 h hold placed a moment ago
    assert held["expires_at"] == held["final_quote"]["hold_kept_until"]
    basis = json.loads(
        await admin.fetchval(
            "SELECT terms_basis FROM booking.b2b_final_quotes WHERE hold_id = $1::uuid", hold["hold_id"]
        )  # fmt: skip
    )
    assert basis["limited_by"] == "dmc" and basis["dmc"]["value"] == 12 and basis["dmc"]["source"] == "contract"
    assert _at(basis["dmc"]["until"]) == kept and basis["dmc"]["answered_at"]
    # ADR 0024: an extension never outlasts the DMC's price hold (the hold already runs until it lapses).
    extended = await c.post(f"/b2b/v1/holds/{hold['hold_id']}/extend", json={"reason": "client_recheck"},
                            headers=_m2m(m2m, "hk-dmc-extend"))  # fmt: skip
    _problem(extended, 409, "extend_limit")
    row = await admin.fetchrow(
        "SELECT expires_at, extended_count FROM booking.b2b_holds WHERE id = $1::uuid", hold["hold_id"]
    )
    assert row["extended_count"] == 0 and row["expires_at"] == kept


async def _answered_ago(admin: asyncpg.Connection, code: str, hours: int) -> None:
    """The DMC answered ``hours`` ago (its price hold counts from then)."""
    await _as_owner(
        admin,
        ("ALTER TABLE booking.supplier_requests DISABLE TRIGGER supplier_requests_guard", ()),
        ("UPDATE booking.supplier_requests SET answered_at = now() - make_interval(hours => $2) WHERE code = $1",
         (code, hours)),
        ("ALTER TABLE booking.supplier_requests ENABLE TRIGGER supplier_requests_guard", ()),
    )  # fmt: skip


async def _two_dmcs(c: httpx.AsyncClient, cis: LocalCis, admin: asyncpg.Connection, quote: dict, ago: int,
                    first_hours: int = 24) -> tuple[str, str, Any]:  # fmt: skip
    """DMC A (``first_hours`` of price hold) confirmed a new net ``ago`` hours ago; DMC B (48 h) confirms one now.
    Returns (A's code, B's code, B's answer)."""
    second = await _second_open_request(admin, quote["quote_id"])
    first = await _request_code_of(admin, quote["quote_id"], second)
    await _dmc_price_hold(admin, first, first_hours)
    await _dmc_price_hold(admin, second, 48)
    assert (await _answer_new_net(c, cis, first, "1200000.00"))["final_quotes"] == 0  # B still open
    await _answered_ago(admin, first, ago)
    return first, second, await _answer_new_net(c, cis, second, "100000.00")


async def test_two_dmcs_answered_at_different_times_the_earlier_lapse_wins(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    """A confirmed 10 h ago with a 24 h price hold, B now with 48 h: the agency's hold ends when A's price lapses
    (14 h from now), not 24 h from now."""
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "HK-TWO")
    first, _, answered = await _two_dmcs(c, cis, admin, quote, 10)
    assert answered["final_quotes"] == 1
    held = await _ok(await c.get(f"/b2b/v1/holds/{hold['hold_id']}", headers=_m2m(m2m)))
    kept = _at(held["final_quote"]["hold_kept_until"])
    a_answered = await admin.fetchval("SELECT answered_at FROM booking.supplier_requests WHERE code = $1", first)
    assert kept == a_answered + timedelta(hours=24)
    assert datetime.now(UTC) + timedelta(hours=13) < kept < datetime.now(UTC) + timedelta(hours=15)
    basis = json.loads(
        await admin.fetchval(
            "SELECT terms_basis FROM booking.b2b_final_quotes WHERE hold_id = $1::uuid", hold["hold_id"]
        )  # fmt: skip
    )
    a_id = await admin.fetchval("SELECT id::text FROM booking.supplier_requests WHERE code = $1", first)
    assert basis["limited_by"] == "dmc" and basis["dmc"]["request_id"] == a_id
    assert _at(basis["dmc"]["answered_at"]) == a_answered
    # Staff see each new-net request's price hold.
    gate = await _ok(await c.get("/b2b-desk/supplier-gate?blocked=false&include_test=true", headers=_staff(cis, SALES)))
    [item] = [i for i in gate["items"] if i["hold_id"] == hold["hold_id"]]
    requests = {r["code"]: r for line in item["lines"] for r in line["requests"]}
    assert requests[first]["price_hold"] == "held" and _at(requests[first]["price_hold_until"]) == kept
    assert item["final_quote"]["hold_kept_by"] == "dmc" and item["final_quote"]["dmc_not_stated"] == 0


async def test_a_lapsed_dmc_price_hold_is_asked_again_before_the_price_is_passed_on(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    """The reviewer's case: A confirmed 30 h ago with a 24 h price hold, B now. A's price lapsed 6 h ago: no final
    quote, the confirm is refused (the line waits again), staff see "lapsed"; once staff withdraw A, B's net is
    passed on and the agency confirms at it."""
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "HK-LAPSE")
    first, second, answered = await _two_dmcs(c, cis, admin, quote, 30)
    assert answered["final_quotes"] == 0
    url = f"/b2b/v1/holds/{hold['hold_id']}"
    assert (await _ok(await c.get(url, headers=_m2m(m2m))))["final_quote"] is None
    refused = await c.post(f"{url}/confirm", json={"price_hash": quote["price_hash"]}, headers=_m2m(m2m, "hk-lapse-1"))
    [line] = _problem(refused, 409, "supplier_not_confirmed")["lines"]
    assert line["supplier_state"] == "waiting" and line["due_at"] is None
    assert await admin.fetchval("SELECT count(*) FROM booking.b2b_final_quotes WHERE hold_id = $1::uuid",
                                hold["hold_id"]) == 0  # fmt: skip
    # Staff: the hold waits, the line is lapsed, A's request says so.
    sales = _staff(cis, SALES)
    gate = await _ok(await c.get("/b2b-desk/supplier-gate?include_test=true", headers=sales))
    [item] = [i for i in gate["items"] if i["hold_id"] == hold["hold_id"]]
    [gline] = item["lines"]
    assert item["ready"] is False and gline["blocking"] and gline["price_hold_lapsed"]
    states = {r["code"]: r["price_hold"] for r in gline["requests"]}
    assert states == {first: "lapsed", second: "held"}
    # No price was passed on: the agency still holds the provisional price, so the extension is not capped by A's
    # lapsed hold (ADR 0024 caps only the hold after a price change), it gives AA time to ask A again.
    before = (await _ok(await c.get(url, headers=_m2m(m2m))))["expires_at"]
    extended = await _ok(await c.post(f"{url}/extend", json={"reason": "payment_claimed"},
                                      headers=_m2m(m2m, "hk-lapse-ext")))  # fmt: skip
    assert _at(extended["expires_at"]) > _at(before) > datetime.now(UTC)
    # Staff withdraw A (to ask it again): B's net is passed on at once, kept until B's price lapses.
    await _ok(await c.post(f"/b2b-desk/supplier-requests/{first}/withdraw", headers=sales))
    held = await _ok(await c.get(url, headers=_m2m(m2m)))
    assert held["final_quote"]["status"] == "applied"
    basis = json.loads(
        await admin.fetchval(
            "SELECT terms_basis FROM booking.b2b_final_quotes WHERE hold_id = $1::uuid", hold["hold_id"]
        )  # fmt: skip
    )
    b_id = await admin.fetchval("SELECT id::text FROM booking.supplier_requests WHERE code = $1", second)
    assert basis["dmc"]["request_id"] == b_id
    booked = await c.post(f"{url}/confirm", json={"price_hash": held["price_hash"]}, headers=_m2m(m2m, "hk-lapse-2"))
    await _ok(booked, 201)


async def test_an_extension_before_any_price_change_is_not_capped_by_a_dmc_hold(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    """The reviewer's case: A confirmed a new net with a 12 h price hold, B is still pending. The agency holds the
    provisional 48 h hold and has seen no price change: its extension (``payment_claimed``) moves the hold on, never
    409 ``extend_limit`` naming a price it never saw (the A-lapsed variant is in the next test)."""
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "HK-PEND")
    second = await _second_open_request(admin, quote["quote_id"])
    first = await _request_code_of(admin, quote["quote_id"], second)
    await _dmc_price_hold(admin, first, 12)
    assert (await _answer_new_net(c, cis, first, "1200000.00"))["final_quotes"] == 0  # B still open
    url = f"/b2b/v1/holds/{hold['hold_id']}"
    before = _at((await _ok(await c.get(url, headers=_m2m(m2m))))["expires_at"])
    assert before > datetime.now(UTC) + timedelta(hours=12)  # the old cap would have refused (A lapses sooner)
    extended = await _ok(await c.post(f"{url}/extend", json={"reason": "payment_claimed"},
                                      headers=_m2m(m2m, "hk-pend-ext")))  # fmt: skip
    assert extended["final_quote"] is None and _at(extended["expires_at"]) > before
    row = await admin.fetchrow("SELECT extended_count, extend_reason FROM booking.b2b_holds WHERE id = $1::uuid",
                               hold["hold_id"])  # fmt: skip
    assert (row["extended_count"], row["extend_reason"]) == (1, "payment_claimed")


async def test_an_expired_hold_is_410_even_with_the_hash_from_before_a_rise(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    """Contract 1.20: an expired or released hold stays 410 ``hold_expired``; the unseen-rise 409 is for a live hold."""
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "HK-EXP")
    await _answer_new_net(c, cis, await _request_code(admin, quote["quote_id"]), "1300000.00")
    url = f"/b2b/v1/holds/{hold['hold_id']}"
    assert (await _ok(await c.get(url, headers=_m2m(m2m))))["final_quote"]["direction"] == "higher"
    await _as_owner(
        admin,
        ("UPDATE booking.b2b_holds SET created_at = now() - interval '3 days', expires_at = now() - interval '1 minute'"
         " WHERE id = $1::uuid", (hold["hold_id"],)),
    )  # fmt: skip
    stale = await c.post(f"{url}/confirm", json={"price_hash": quote["price_hash"]}, headers=_m2m(m2m, "hk-expired"))
    _problem(stale, 410, "hold_expired")


async def test_after_a_fall_the_provisional_hash_still_books(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "HK-DOWN")
    await _answer_new_net(c, cis, await _request_code(admin, quote["quote_id"]), "900000.00")
    url = f"/b2b/v1/holds/{hold['hold_id']}"
    held = await _ok(await c.get(url, headers=_m2m(m2m)))
    assert held["final_quote"]["direction"] == "lower" and held["final_quote"]["hold_kept_until"]
    booked = await c.post(f"{url}/confirm", json={"price_hash": quote["price_hash"]}, headers=_m2m(m2m, "hk-dn-ok"))
    total = await admin.fetchval(
        "SELECT v.total_price FROM booking.trip_case_versions v WHERE v.trip_case_id = $1::uuid",
        (await _ok(booked, 201))["booking_id"],
    )
    assert Decimal(total) == Decimal(held["final_quote"]["total_b2b_price"]["amount"])
