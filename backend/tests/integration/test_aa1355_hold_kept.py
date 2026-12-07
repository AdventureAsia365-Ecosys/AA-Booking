"""AA-1355 (bk-093; root ADR 0024 decisions 5, 7c, 7d and 12) end to end over HTTP as role ``booking`` on PostgreSQL
(the AA-973 and AA-1357 fixtures): the agency's hold kept after a price change, and the stale-hash 409.

- A supplier's higher net makes the final quote and the hold runs on: at least the Pricing > Policy hours
  ``b2b_hold_after_price_change_hours`` (48) from now, recorded on the final quote (``hold_kept_until`` + basis), shown
  to the agency (``final_quote.hold_kept_until`` = the hold's ``expires_at``) and to staff ("Waiting for suppliers").
- The DMC's stated price hold (frozen on its request) is the ceiling: AA never carries a gap.
- The extension fields stay untouched (the hold can still be extended once by the agency).
- A confirm with the provisional hash after a rise is 409 ``final_quote_changed`` carrying the final quote; after a
  fall it still books at the final price.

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
from tests.integration.test_aa1359_final_quote import _answer_new_net, _quote_and_hold, _request_code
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
    # The agency may still extend its hold once (the extension fields were never used).
    extended = await c.post(f"/b2b/v1/holds/{hold['hold_id']}/extend", json={"reason": "client_recheck"},
                            headers=_m2m(m2m, "hk-dmc-extend"))  # fmt: skip
    assert extended.status_code == 200, extended.text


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
