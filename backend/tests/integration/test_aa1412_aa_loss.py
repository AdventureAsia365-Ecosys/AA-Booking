"""AA-1412 end to end on PostgreSQL, as role ``booking`` through the API (the AA-973 / AA-1357 / AA-1365 fixtures; all
names invented): an agency cancel that leaves AA paying supplier fees warns AA, and changes nothing for the agency.

- The agency's own policy charges 0 %; the supplier's contract tier charges 40 % of the room (16 USD): the agency's
  cancel through the B2B path writes one ``b2b_cancellation.aa_loss`` audit row with the same amounts and supplier
  fee lines the staff dry run shows, one notification for ``audit.read`` holders, and the watch tile lists the case
  (tile count = its audit list).
- The agency's policy charges 100 %: AA keeps money, nothing is written, the tile does not list it.
- The agency's answer is the same with the warning on, or failing: the same keys and values (byte for byte once the
  booking id and time are set aside), and the cancel is never refused or slowed by the warning.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.b2b import cancel_loss
from app.db import Database
from tests.integration.test_aa1357_supplier_requests import requests_env  # noqa: F401 — fixture used by name
from tests.integration.test_aa1365_after_confirm import _book, _key, _tiers, env  # noqa: F401 — fixture env
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
    ADMIN,
    CHECKER,
    MAKER,
    TENANT,
    TODAY,
    _m2m,
    _ok,
    _staff,
    admin,
    client,
    plan,
)
from tests.staff_tokens import LocalCis, LocalM2M

FIXTURES = (admin, client, plan, requests_env, env)
pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Database]
AGENCY_KEYS = {"booking_id", "dry_run", "fee", "refundable_b2b_amount", "fee_basis", "cancelled_at"}


@pytest_asyncio.fixture
async def loss_env(admin: asyncpg.Connection, env: dict[str, str]) -> AsyncIterator[dict[str, str]]:  # noqa: F811
    """The AA-1365 env; afterwards this module's cancellations go before its teardown deletes the agency policies."""
    try:
        yield env
    finally:
        async with admin.transaction():
            owner = await admin.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'booking'")
            await admin.execute(f'SET LOCAL ROLE "{owner}"')
            await admin.execute(
                "DELETE FROM booking.b2b_cancellations WHERE policy_id IN"
                " (SELECT id FROM booking.cancellation_policies WHERE party_tenant_id IS NOT NULL)"
            )


async def _agency_policy(c: httpx.AsyncClient, cis: LocalCis, pct: int) -> str:
    body = {"title": f"Agency 973 terms {pct}", "agency_tenant_id": TENANT, "valid_from": TODAY.isoformat(),
            "tiers": [{"min_days": 0, "fee_pct": pct}]}  # fmt: skip
    made = await _ok(await c.post("/pricing/cancellation-policies", json=body, headers=_staff(cis, MAKER)), 201)
    await _ok(await c.post(f"/pricing/cancellation-policies/{made['id']}/approve", headers=_staff(cis, CHECKER)))
    return made["id"]


async def _dry_view(c: httpx.AsyncClient, cis: LocalCis, booking: dict[str, Any]) -> dict[str, Any]:
    url = f"/b2b-desk/bookings/{booking['booking_id']}/cancel?dry_run=true"
    dry = await _ok(await c.post(url, json={"reason_code": "client_cancelled"}, headers=_staff(cis, ADMIN) | _key("d")))
    return dry["aa_view"]


async def _agency_cancel(c: httpx.AsyncClient, m2m: LocalM2M, booking: dict[str, Any], key: str) -> dict[str, Any]:
    url = f"/b2b/v1/bookings/{booking['booking_id']}/cancel"
    return await _ok(await c.post(url, json={"reason_code": "client_cancelled"}, headers=_m2m(m2m, key)))


async def _loss_rows(admin: asyncpg.Connection, case_id: str) -> list[dict[str, Any]]:
    rows = await admin.fetch(
        "SELECT actor_type, actor_ref, entity_label, after::text AS after FROM booking.audit_logs"
        " WHERE action = 'b2b_cancellation.aa_loss' AND entity_id = $1::uuid",
        case_id,
    )
    return [{**dict(r), "after": json.loads(r["after"])} for r in rows]


async def _tile(c: httpx.AsyncClient, cis: LocalCis) -> dict[str, Any]:
    body = await _ok(await c.get("/my-work/summary", params={"items": 5}, headers=_staff(cis, ADMIN)))
    return next(t for t in body["tiles"] if t["key"] == "cancellations_aa_loss")


async def test_an_agency_cancel_that_costs_aa_is_recorded_and_shown(
    client: Client, admin: asyncpg.Connection, loss_env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    await _tiers(admin)
    await _agency_policy(c, cis, 0)
    _, _, booking = await _book(c, m2m, admin, loss_env, "AL-LOSS")
    view = await _dry_view(c, cis, booking)
    assert view["aa_loses"] and view["complete"]

    answer = await _agency_cancel(c, m2m, booking, "it-1412-loss")
    assert set(answer) == AGENCY_KEYS and answer["fee"]["amount"] in ("0", "0.00")
    assert "supplier" not in json.dumps(answer) and "aa_" not in json.dumps(answer)  # FIT middle layer

    [row] = await _loss_rows(admin, booking["booking_id"])
    after = row["after"]
    assert (row["actor_type"], row["actor_ref"]) == ("system", "system:cancel_costs")
    assert after["reason"] == "aa_loses" and after["aa_loses"] is True
    # the same amounts the staff dry run shows
    for key in ("aa_net_usd", "agency_fee", "agency_fee_usd", "supplier_fee_total_usd", "policy_scope"):
        assert after[key] == view[key], key
    assert [(f["ref"], f["supplier"], f["fee"], f["fee_usd"]) for f in after["supplier_fees"]] == [
        (f["ref"], f["supplier"], f["fee"], f["fee_usd"]) for f in view["supplier_fees"]
    ]
    assert after["policy_scope"] == "agency" and after["suppliers"]
    note = await admin.fetchrow(
        "SELECT recipient_ref, data::text AS data FROM booking.notifications"
        " WHERE type = 'cancel_cost.aa_loss' AND entity_id = $1::uuid",
        booking["booking_id"],
    )
    assert note is not None and note["recipient_ref"] is None  # the shared queue, shown to audit.read only
    assert json.loads(note["data"])["aa_net_usd"] == view["aa_net_usd"]

    # The watch tile lists the case; its count equals the audit list it opens.
    tile = await _tile(c, cis)
    assert tile["band"] == "watch" and tile["counts_toward_total"] is False and tile["late"] is None
    assert tile["days"] == 30 and tile["filter"]["action"] == "b2b_cancellation.aa_loss"
    listed = await _ok(await c.get("/audit-logs", params={**tile["filter"], "limit": 200}, headers=_staff(cis, ADMIN)))
    assert len(listed["items"]) == tile["count"] >= 1
    code = row["entity_label"]
    [item] = [i for i in tile["items"] if i["label"] == code]
    assert item["href"] == f"/cases/{code}" and item["reason"].startswith(f"{view['aa_net_usd']} USD")
    assert after["suppliers"][0] in item["reason"]

    # A repeat of the cancel answers the stored result and writes no second row.
    again = await _agency_cancel(c, m2m, booking, "it-1412-loss")
    assert again == answer
    assert len(await _loss_rows(admin, booking["booking_id"])) == 1


async def test_a_cancel_where_aa_keeps_money_writes_nothing(
    client: Client, admin: asyncpg.Connection, loss_env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    await _tiers(admin)
    await _agency_policy(c, cis, 100)
    _, _, booking = await _book(c, m2m, admin, loss_env, "AL-KEEP")
    assert not (await _dry_view(c, cis, booking))["aa_loses"]
    await _agency_cancel(c, m2m, booking, "it-1412-keep")
    assert await _loss_rows(admin, booking["booking_id"]) == []
    assert not await admin.fetchval(
        "SELECT count(*) FROM booking.notifications WHERE type = 'cancel_cost.aa_loss' AND entity_id = $1::uuid",
        booking["booking_id"],
    )
    tile = await _tile(c, cis)
    codes = {i["label"] for i in tile.get("items", [])}
    case_code = await admin.fetchval("SELECT code FROM booking.trip_cases WHERE id = $1::uuid", booking["booking_id"])
    assert case_code not in codes


async def test_the_agency_answer_is_the_same_with_the_warning_on_or_failing(
    client: Client, admin: asyncpg.Connection, loss_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    c, cis, m2m, _ = client
    await _tiers(admin)
    await _agency_policy(c, cis, 0)
    _, _, on = await _book(c, m2m, admin, loss_env, "AL-WARN-ON")
    _, _, failing = await _book(c, m2m, admin, loss_env, "AL-WARN-FAIL")
    with_warning = await _agency_cancel(c, m2m, on, "it-1412-on")

    from app.b2b import cancel_costs  # noqa: PLC0415

    async def _broken(*_a: Any, **_k: Any) -> dict[str, Any]:
        raise asyncpg.DataError("planted failure")

    monkeypatch.setattr(cancel_costs, "aa_view", _broken)
    without = await _agency_cancel(c, m2m, failing, "it-1412-fail")

    def _bare(answer: dict[str, Any]) -> str:
        return json.dumps({k: v for k, v in answer.items() if k not in ("booking_id", "cancelled_at")}, sort_keys=True)

    assert set(with_warning) == set(without) == AGENCY_KEYS
    assert _bare(with_warning) == _bare(without)
    # the failing warning never stopped the cancel, and wrote nothing
    status = await admin.fetchval("SELECT status FROM booking.trip_cases WHERE id = $1::uuid", failing["booking_id"])
    assert status == "cancelled"
    assert await _loss_rows(admin, failing["booking_id"]) == []
    assert len(await _loss_rows(admin, on["booking_id"])) == 1
    assert cancel_loss.ACTION == "b2b_cancellation.aa_loss"
