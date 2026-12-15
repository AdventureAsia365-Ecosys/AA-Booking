"""AA-1416 end to end on PostgreSQL, as role ``booking`` through the API (the AA-973 / AA-1357 / AA-1365 fixtures; all
names invented): an agency cancels a confirmed FIT booking with two DMC lines inside a fee tier.

- Both DMCs are asked to cancel: one row each in ``booking.supplier_cancel_requests`` (the DMC whose request e-mail
  went out is told by its cancellation e-mail, the other by the desk), with its contract fee and the share passed on.
- The agency is charged per the rule ``b2b_cancel_fee_rule`` (seeded: the higher of its own schedule fee and the DMC
  fees passed on): the DMC fees, as its own fee is lower. AA's net for the case is zero or more; the agency's answer
  names no supplier, net or AA figure (the FIT middle layer).
- The desk records each DMC's confirmation and fee; a fee above the DMC's contract is a contract-mismatch row for the
  business owner and the tech lead, and the watch tile lists the case. A DMC fee that cannot be computed (no tiers on
  its contract) is a contract mismatch at the cancel. Nothing ever says AA pays a supplier fee.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.b2b import cancel_mismatch
from app.db import Database
from tests.integration.test_aa1357_supplier_requests import requests_env  # noqa: F401 — fixture used by name
from tests.integration.test_aa1365_after_confirm import SUPPLIER_TIERS, _key, _owner, _tiers, env  # noqa: F401
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
    ADMIN,
    CHECKER,
    DAY1,
    MAKER,
    PUBLISH,
    TENANT,
    TODAY,
    VALID_FROM,
    VALID_TO,
    _hold_body,
    _insert,
    _m2m,
    _ok,
    _staff,
    _suppliers_yes,
    admin,
    client,
    plan,
)
from tests.integration.test_bk022_b2b import _room
from tests.staff_tokens import LocalCis, LocalM2M

FIXTURES = (admin, client, plan, requests_env, env)
pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Database]
AGENCY_KEYS = {"booking_id", "dry_run", "fee", "refundable_b2b_amount", "fee_basis", "cancelled_at"}
SECOND_DMC = "Jade Hills Transport"
FIRST_DMC = "Red River DMC"


@pytest_asyncio.fixture
async def cancel_env(admin: asyncpg.Connection, env: dict[str, str]) -> AsyncIterator[dict[str, str]]:  # noqa: F811
    """The AA-1365 env plus a second DMC (a per-person transfer of 500,000 VND, its own published contract); afterwards
    this module's DMC cancel requests and cancellations go before the shared teardown deletes holds and suppliers."""
    sid = await _insert(admin, "suppliers", company_name=SECOND_DMC, categories=["transport"], country_code="VN",
                        created_by=MAKER)  # fmt: skip
    contract = await _insert(admin, "supplier_contracts", supplier_id=sid, title="Contract 1416", valid_from=VALID_FROM,
                             valid_to=VALID_TO, currency="VND", created_by=MAKER)  # fmt: skip
    service = await _insert(admin, "services", supplier_id=sid, service_type="transfer", title="Valley shuttle",
                            created_by=MAKER)  # fmt: skip
    await _insert(admin, "supplier_rates", supplier_contract_id=contract, valid_from=VALID_FROM, valid_to=VALID_TO,
                  service_id=service, unit="person", net_amount=500_000, currency="VND", created_by=MAKER)  # fmt: skip
    await admin.execute(PUBLISH, contract, CHECKER)
    try:
        yield {**env, "service2": service, "supplier2": sid}
    finally:
        async with admin.transaction():
            await _owner(admin)
            await admin.execute("DELETE FROM booking.b2b_cancel_adjustments")  # AA-1426 (bk-099), reference them
            await admin.execute("DELETE FROM booking.supplier_cancel_requests")
            await admin.execute(
                "DELETE FROM booking.b2b_cancellations WHERE policy_id IN"
                " (SELECT id FROM booking.cancellation_policies WHERE party_tenant_id IS NOT NULL)"
            )
            await admin.execute("DELETE FROM booking.notifications WHERE type IN ($1, $2)", "supplier_cancel.asked",
                                cancel_mismatch.NOTIFY_TYPE)  # fmt: skip


async def _second_tiers(admin: asyncpg.Connection) -> None:
    """The second DMC's contract tiers (the same schedule as the first; test data past the publish guard)."""
    async with admin.transaction():
        await _owner(admin)
        await admin.execute("ALTER TABLE booking.supplier_contract_terms DISABLE TRIGGER USER")
        await admin.execute(
            "INSERT INTO booking.supplier_contract_terms (supplier_contract_id, cancellation_tiers, created_by)"
            " SELECT id, $1::jsonb, 'it-1416' FROM booking.supplier_contracts WHERE title = 'Contract 1416'",
            json.dumps(SUPPLIER_TIERS),
        )
        await admin.execute("ALTER TABLE booking.supplier_contract_terms ENABLE TRIGGER USER")


async def _agency_policy(c: httpx.AsyncClient, cis: LocalCis, pct: int) -> None:
    body = {"title": f"Agency 973 terms {pct}", "agency_tenant_id": TENANT, "valid_from": TODAY.isoformat(),
            "tiers": [{"min_days": 0, "fee_pct": pct}]}  # fmt: skip
    made = await _ok(await c.post("/pricing/cancellation-policies", json=body, headers=_staff(cis, MAKER)), 201)
    await _ok(await c.post(f"/pricing/cancellation-policies/{made['id']}/approve", headers=_staff(cis, CHECKER)))


async def _book(c: httpx.AsyncClient, m2m: LocalM2M, admin: asyncpg.Connection, env: dict[str, str], ref: str):
    """A room of the first DMC and a transfer of the second, both asked, held, both DMCs' yes, confirmed. The second
    DMC's request e-mail went out (its mail status), the first DMC's did not (the desk tells it)."""
    car = {"line_ref": "car", "component_id": f"sv:{env['service2']}", "service_date": DAY1, "pax": {"adult": 2}}
    body = {"proposal_ref": ref, "proposal_version": 1, "currency": "USD", "lines": [_room(env["room"]), car],
            "request_suppliers": True}  # fmt: skip
    quote = await _ok(await c.post("/b2b/v1/quotes", json=body, headers=_m2m(m2m)), 201)
    hold = await _ok(await c.post("/b2b/v1/holds", json=_hold_body(quote, ref), headers=_m2m(m2m, f"{ref}-h")), 201)
    assert await _suppliers_yes(admin, hold["hold_id"]) == 2  # one request per DMC
    async with admin.transaction():
        await _owner(admin)
        await admin.execute(
            "UPDATE booking.supplier_requests SET mail_status = 'sent' WHERE supplier_id = $1::uuid", env["supplier2"]
        )
    url = f"/b2b/v1/holds/{hold['hold_id']}/confirm"
    booking = await _ok(await c.post(url, json={"price_hash": quote["price_hash"]}, headers=_m2m(m2m, f"{ref}-c")), 201)
    return quote, hold, booking


async def _lines(admin: asyncpg.Connection, case_id: str) -> dict[str, dict[str, Any]]:
    rows = await admin.fetch(
        "SELECT s.company_name AS supplier, x.source, x.told_via, x.fee_basis, x.contract_fee,"
        " x.contract_fee_currency::text AS cur, x.passed_on, x.status, x.dmc_fee, x.id::text AS id"
        " FROM booking.supplier_cancel_requests x JOIN booking.suppliers s ON s.id = x.supplier_id"
        " WHERE x.trip_case_id = $1::uuid",
        case_id,
    )
    return {r["supplier"]: dict(r) for r in rows}


async def _mismatch_rows(admin: asyncpg.Connection, case_id: str) -> list[dict[str, Any]]:
    rows = await admin.fetch(
        "SELECT actor_ref, after::text AS after FROM booking.audit_logs"
        " WHERE action = 'b2b_cancellation.contract_mismatch' AND entity_id = $1::uuid",
        case_id,
    )
    return [{**dict(r), "after": json.loads(r["after"])} for r in rows]


async def _tile(c: httpx.AsyncClient, cis: LocalCis) -> dict[str, Any]:
    body = await _ok(await c.get("/my-work/summary", params={"items": 5}, headers=_staff(cis, ADMIN)))
    return next(t for t in body["tiles"] if t["key"] == "cancellations_contract_mismatch")


async def test_an_agency_cancel_cancels_every_dmc_and_passes_their_fees_on(
    client: Client, admin: asyncpg.Connection, cancel_env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    await _tiers(admin)
    await _second_tiers(admin)
    await _agency_policy(c, cis, 10)  # the agency's own schedule: 10 %, below what the DMCs charge
    _, _, booking = await _book(c, m2m, admin, cancel_env, "AC-TWO-DMC")
    case_id = booking["booking_id"]
    total = Decimal(await admin.fetchval(
        "SELECT q.total_b2b_price FROM booking.b2b_holds h JOIN booking.b2b_quotes q ON q.id = h.quote_id"
        " WHERE h.trip_case_id = $1::uuid", case_id))  # fmt: skip
    policy_fee = (total * Decimal("0.10")).quantize(Decimal("0.01"))
    # Each DMC: 1,000,000 VND asked at its USD net (40 USD), 30 days before = the 20-day tier, 40 % = 16 USD.
    dmc_fees = Decimal("32.00")
    assert policy_fee < dmc_fees <= total

    # The staff dry run: the agency fee is the DMC fees passed on, AA keeps zero or more, no mismatch.
    url = f"/b2b-desk/bookings/{case_id}/cancel?dry_run=true"
    dry = await _ok(await c.post(url, json={"reason_code": "client_cancelled"},
                                 headers=_staff(cis, ADMIN) | _key("dry")))  # fmt: skip
    view = dry["aa_view"]
    assert dry["fee"] == {"amount": "32.00", "currency": "USD"} and dry["fee_basis"]["fee_pct"] == "10.00"
    assert view["fee_rule"] == "max_policy_or_supplier" and view["policy_fee"]["amount"] == format(policy_fee, "f")
    assert view["supplier_fees_passed_on"] == {"amount": "32.00", "currency": "USD"}
    assert view["complete"] and not view["contract_mismatch"] and Decimal(view["aa_net_usd"]) >= 0
    assert "aa_loses" not in view

    # The agency cancels: charged the DMC fees, told nothing about suppliers.
    answer = await _ok(await c.post(f"/b2b/v1/bookings/{case_id}/cancel", json={"reason_code": "client_cancelled"},
                                    headers=_m2m(m2m, "it-1416-two")))  # fmt: skip
    assert set(answer) == AGENCY_KEYS and answer["fee"] == {"amount": "32.00", "currency": "USD"}
    assert Decimal(answer["refundable_b2b_amount"]["amount"]) == total - dmc_fees
    assert "supplier" not in json.dumps(answer) and "aa_" not in json.dumps(answer)  # FIT middle layer
    stored = await admin.fetchrow(
        "SELECT id::text AS id, fee_amount, fee_pct FROM booking.b2b_cancellations WHERE trip_case_id = $1::uuid",
        case_id,
    )
    assert stored["fee_amount"] == dmc_fees and stored["fee_pct"] == Decimal("10.00")

    # Both DMCs asked to cancel, one row each: the e-mailed one by its request's cancellation e-mail.
    lines = await _lines(admin, case_id)
    assert set(lines) == {FIRST_DMC, SECOND_DMC}
    assert lines[SECOND_DMC]["told_via"] == "request_mail" and lines[FIRST_DMC]["told_via"] == "staff"
    for line in lines.values():
        assert (line["source"], line["fee_basis"], line["status"]) == ("supplier_request", "contract_tiers", "asked")
        assert (line["contract_fee"], line["cur"].strip()) == (Decimal("16.00"), "USD")
        assert line["passed_on"] == Decimal("16.00")
    mails = await admin.fetch(
        "SELECT payload::text AS p FROM booking.job WHERE kind = 'bk_supplier_request_mail' AND payload ->> 'notice' ="
        " 'withdrawn' AND payload ->> 'request_id' IN (SELECT id::text FROM booking.supplier_requests"
        " WHERE supplier_id = $1::uuid)",
        cancel_env["supplier2"],
    )
    assert len(mails) == 1  # the DMC whose request e-mail went out gets the cancellation e-mail
    asked = await admin.fetchval(
        "SELECT count(*) FROM booking.notifications WHERE type = 'supplier_cancel.asked' AND entity_id = $1::uuid",
        case_id,
    )
    assert asked == 1
    # AA's net: what the agency pays less what the DMCs charge by contract.
    assert stored["fee_amount"] - sum(x["contract_fee"] for x in lines.values()) >= 0
    assert await _mismatch_rows(admin, case_id) == []  # every DMC fee was passed on

    # The case shows the state per DMC; the desk records each DMC's confirmation.
    read = await _ok(await c.get(f"/b2b-desk/bookings/{case_id}/cancellation", headers=_staff(cis, ADMIN)))
    shown = {x["supplier"]: x for x in read["supplier_cancels"]}
    assert shown[SECOND_DMC]["passed_on"] == {"amount": "16.00", "currency": "USD"}
    assert {x["status"] for x in shown.values()} == {"asked"}
    confirm = f"/b2b-desk/bookings/{case_id}/supplier-cancels/{{}}/confirm"
    ok = await _ok(await c.post(confirm.format(lines[SECOND_DMC]["id"]), json={"fee": "16.00", "currency": "USD"},
                                headers=_staff(cis, ADMIN)))  # fmt: skip
    assert ok["status"] == "confirmed" and ok["dmc_fee"] == {"amount": "16.00", "currency": "USD"}
    assert await _mismatch_rows(admin, case_id) == []
    # The first DMC charges more than its contract says: a contract mismatch to fix, never an AA cost.
    above = await _ok(await c.post(confirm.format(lines[FIRST_DMC]["id"]), json={"fee": "20.00", "currency": "USD"},
                                   headers=_staff(cis, ADMIN)))  # fmt: skip
    assert above["status"] == "confirmed"
    [row] = await _mismatch_rows(admin, case_id)
    assert row["actor_ref"] == "system:cancel_charge" and row["after"]["reason"] == "dmc_fee_above_contract"
    assert row["after"]["suppliers"] == [FIRST_DMC]
    assert (await admin.fetchval("SELECT fee_amount FROM booking.b2b_cancellations WHERE id = $1::uuid",
                                 stored["id"])) == dmc_fees  # the fee of the cancel stays as charged  # fmt: skip
    # AA-1426: the 4 USD above the estimate are billed to the agency as an adjustment, and the alert says so.
    assert above["adjusted"] == {"amount": "4.00", "currency": "USD"}
    assert row["after"]["billed"] == {"amount": "4.00", "currency": "USD"}
    tile = await _tile(c, cis)
    assert tile["band"] == "watch" and tile["filter"]["action"] == "b2b_cancellation.contract_mismatch"
    code = await admin.fetchval("SELECT code FROM booking.trip_cases WHERE id = $1::uuid", case_id)
    assert code in {i["label"] for i in tile["items"]}

    # A repeat of the cancel answers the stored result and asks no DMC twice.
    again = await _ok(await c.post(f"/b2b/v1/bookings/{case_id}/cancel", json={"reason_code": "client_cancelled"},
                                   headers=_m2m(m2m, "it-1416-two")))  # fmt: skip
    assert again == answer and len(await _lines(admin, case_id)) == 2


async def test_a_dmc_fee_the_contract_cannot_give_is_a_contract_mismatch(
    client: Client, admin: asyncpg.Connection, cancel_env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    await _tiers(admin)  # only the first DMC's contract has cancellation tiers
    await _agency_policy(c, cis, 10)
    _, _, booking = await _book(c, m2m, admin, cancel_env, "AC-NO-TIERS")
    case_id = booking["booking_id"]
    answer = await _ok(await c.post(f"/b2b/v1/bookings/{case_id}/cancel", json={"reason_code": "client_cancelled"},
                                    headers=_m2m(m2m, "it-1416-unknown")))  # fmt: skip
    total = Decimal(answer["fee"]["amount"]) + Decimal(answer["refundable_b2b_amount"]["amount"])
    assert Decimal(answer["fee"]["amount"]) == max((total * Decimal("0.10")).quantize(Decimal("0.01")), Decimal("16"))
    lines = await _lines(admin, case_id)
    assert lines[SECOND_DMC]["fee_basis"] == "no_tiers" and lines[SECOND_DMC]["contract_fee"] is None
    [row] = await _mismatch_rows(admin, case_id)
    assert row["after"]["reason"] == "fee_unknown" and row["after"]["suppliers"] == [SECOND_DMC]
    note = await admin.fetchrow(
        "SELECT recipient_ref, title FROM booking.notifications WHERE type = $1 AND entity_id = $2::uuid",
        cancel_mismatch.NOTIFY_TYPE,
        case_id,
    )
    assert note is not None and note["recipient_ref"] is None and "Contract mismatch" in note["title"]
    assert not await admin.fetchval(
        "SELECT count(*) FROM booking.audit_logs WHERE entity_id = $1::uuid AND action = 'b2b_cancellation.aa_loss'",
        case_id,
    )  # the AA-loss row is no longer written


async def test_the_agency_answer_is_the_same_when_the_mismatch_alert_fails(
    client: Client, admin: asyncpg.Connection, cancel_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    c, cis, m2m, _ = client
    await _tiers(admin)
    await _agency_policy(c, cis, 10)
    _, _, booking = await _book(c, m2m, admin, cancel_env, "AC-ALERT-FAIL")

    async def _broken(*_a: Any, **_k: Any) -> None:
        raise asyncpg.DataError("planted failure")

    monkeypatch.setattr(cancel_mismatch, "_write", _broken)
    url = f"/b2b/v1/bookings/{booking['booking_id']}/cancel"
    reason = {"reason_code": "client_cancelled"}
    answer = await _ok(await c.post(url, json=reason, headers=_m2m(m2m, "it-1416-fail")))
    assert set(answer) == AGENCY_KEYS
    status = await admin.fetchval("SELECT status FROM booking.trip_cases WHERE id = $1::uuid", booking["booking_id"])
    assert status == "cancelled" and await _mismatch_rows(admin, booking["booking_id"]) == []
    assert len(await _lines(admin, booking["booking_id"])) == 2  # both DMCs are still asked
