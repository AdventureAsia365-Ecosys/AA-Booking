"""AA-1426 end to end on PostgreSQL, as role ``booking`` through the API (the AA-1416 fixtures; all names invented): an
agency cancelled a booking of two DMCs; the second DMC's contract has no cancellation tiers, so its fee was unknown and
nothing of it was charged. The DMCs confirm their fees later:

- above what was charged: billed on the agency's settlement draft as its own cancellation fee line, AA's net is 0;
  below: a credit line; equal: nothing; a second confirmation corrects by the delta; a fee in another currency converts;
- both DMCs confirming at once are billed exactly once each (the cancellation row is locked);
- the fee of the cancel is never rewritten; a voided settlement is drafted again with both lines;
- a fee above the booking's total is billed up to it and the rest shown as not billed;
- on the Suppliers tab: a cancel with no fee given records the contract's tier of the agency's cancel day and bills
  nothing (the DMC has not answered); a typed fee bills; a cleared fee (the DMC charges nothing) credits the agency;
- an approved lower fee stays: the later DMC fee comes on top, a credit is never given twice;
- the agency reads a neutral line: no supplier, net or DMC fee (DM-6.11)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from app.agency_billing import drafts
from app.b2b import cancel_adjust
from tests.integration import ops
from tests.integration.test_aa1037_agency_billing import BILLING_TABLES, FIN_A, FIN_B, _as, _entity
from tests.integration.test_aa1357_supplier_requests import requests_env  # noqa: F401 — fixture used by name
from tests.integration.test_aa1365_after_confirm import _key, _owner, _tiers, env  # noqa: F401
from tests.integration.test_aa1416_agency_cancel import (  # noqa: F401 — cancel_env is a fixture used by name
    FIRST_DMC,
    SECOND_DMC,
    _agency_policy,
    _book,
    _lines,
    _mismatch_rows,
    _tile,
    cancel_env,
)
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
    ADMIN,
    CHECKER,
    TENANT,
    _m2m,
    _ok,
    _staff,
    admin,
    client,
    plan,
)

FIXTURES = (admin, client, plan, requests_env, env, cancel_env)
pytestmark = [pytest.mark.integration, pytest.mark.asyncio]
D = Decimal
USD = "USD"


@pytest_asyncio.fixture
async def billing(admin: asyncpg.Connection, cancel_env: dict[str, str]) -> AsyncIterator[dict[str, str]]:  # noqa: F811
    """The AA-1416 env; afterwards every invoice, billing entity, adjustment and fee-changed event of it goes."""
    try:
        yield cancel_env
    finally:
        async with admin.transaction():
            await _owner(admin)
            for table in BILLING_TABLES:
                await admin.execute(f"ALTER TABLE {table} DISABLE TRIGGER USER")
                await admin.execute(f"DELETE FROM {table}")  # noqa: S608
                await admin.execute(f"ALTER TABLE {table} ENABLE TRIGGER USER")
            await admin.execute("UPDATE booking.billing_entity SET is_default = false WHERE code LIKE 'IT1037%'")
            await admin.execute("DELETE FROM booking.billing_entity WHERE code LIKE 'IT1037%'")
            await admin.execute("DELETE FROM booking.invoice_sequence")
            await admin.execute("DELETE FROM booking.job WHERE kind = $1", drafts.SETTLEMENT_KIND)
            # The approved lower fee's event: a later replay of an older outbox CHECK (bk-046) would refuse it.
            await admin.execute("DELETE FROM booking.outbox WHERE event_type = 'booking.fee_changed'")


class Walk:
    """One cancelled booking: the first DMC's contract fee (16 USD) passed on, the second DMC's fee unknown."""

    def __init__(self, client: Any, admin: asyncpg.Connection, env: dict[str, str]) -> None:
        self.c, self.cis, self.m2m, self.db = client
        self.admin, self.env = admin, env
        self.case = self.booking = ""
        self.total = D(0)
        self.ids: dict[str, str] = {}

    async def cancelled(self, ref: str, pct: int, *, booked: bool = False) -> Walk:
        """``booked``: AA had booked the first DMC's room (a confirmed supplier booking, ``self.booking``)."""
        await _tiers(self.admin)  # only the first DMC's contract has cancellation tiers
        await _agency_policy(self.c, self.cis, pct)
        _, _, booking = await _book(self.c, self.m2m, self.admin, self.env, ref)
        self.case = booking["booking_id"]
        if booked:
            url = f"/trip-cases/{self.case}/supplier-bookings/generate"
            made = await _ok(await self.c.post(url, headers=_staff(self.cis, ADMIN)))
            [self.booking] = [x["id"] for x in made["items"] if x["supplier"]["name"] == FIRST_DMC]
            await self.tab("request")
            await self.tab("confirm", confirmation_ref="RR-1426")
        answer = await _ok(await self.c.post(f"/b2b/v1/bookings/{self.case}/cancel",
                                             json={"reason_code": "client_cancelled"},
                                             headers=_m2m(self.m2m, f"it-1426-{ref}")))  # fmt: skip
        self.answer = answer
        self.fee = D(answer["fee"]["amount"])
        self.total = self.fee + D(answer["refundable_b2b_amount"]["amount"])
        self.ids = {name: row["id"] for name, row in (await _lines(self.admin, self.case)).items()}
        return self

    async def confirm(self, dmc: str, fee: str, currency: str = USD) -> dict[str, Any]:
        url = f"/b2b-desk/bookings/{self.case}/supplier-cancels/{self.ids[dmc]}/confirm"
        return await _ok(
            await self.c.post(url, json={"fee": fee, "currency": currency}, headers=_staff(self.cis, ADMIN))
        )

    async def tab(self, action: str, **body: Any) -> dict[str, Any]:
        """One action on the first DMC's supplier booking, as the Suppliers tab sends it."""
        url = f"/supplier-bookings/{self.booking}/{action}"
        return await _ok(await self.c.post(url, json=body or None, headers=_staff(self.cis, ADMIN)))

    async def days_pass(self, days: int) -> None:
        """``days`` later: the cancel and the service are that much nearer to the past (test data past the guards)."""
        async with self.admin.transaction():
            await _owner(self.admin)
            for table in ("b2b_cancellations", "supplier_bookings"):
                await self.admin.execute(f"ALTER TABLE booking.{table} DISABLE TRIGGER USER")
            await self.admin.execute(
                "UPDATE booking.b2b_cancellations SET cancelled_at = cancelled_at - make_interval(days => $2)"
                " WHERE trip_case_id = $1::uuid", self.case, days)  # fmt: skip
            await self.admin.execute(
                "UPDATE booking.supplier_bookings SET service_date = service_date - $2::int WHERE id = $1::uuid",
                self.booking, days)  # fmt: skip
            for table in ("b2b_cancellations", "supplier_bookings"):
                await self.admin.execute(f"ALTER TABLE booking.{table} ENABLE TRIGGER USER")

    async def read(self) -> dict[str, Any]:
        url = f"/b2b-desk/bookings/{self.case}/cancellation"
        return await _ok(await self.c.get(url, headers=_staff(self.cis, ADMIN)))

    async def amounts(self) -> list[Decimal]:
        rows = await self.admin.fetch(
            "SELECT amount FROM booking.b2b_cancel_adjustments WHERE trip_case_id = $1::uuid"
            " ORDER BY created_at",  # order-ok: the clock, written one by one under the cancellation lock
            self.case,
        )
        return [r["amount"] for r in rows]

    async def settle(self) -> list[dict[str, Any]]:
        """Run the settlement jobs the confirmations queued; the live lines of the agency's settlement drafts."""
        jobs = await self.admin.fetch(
            "SELECT payload::text AS p FROM booking.job WHERE kind = $1", drafts.SETTLEMENT_KIND
        )
        for job in jobs:
            payload = json.loads(job["p"])
            assert payload["tenant_id"] == TENANT and payload["period"] == datetime.now(UTC).strftime("%Y-%m")
            await drafts.run_settlement(await self.db.pool(), period=payload["period"], tenant_id=payload["tenant_id"],
                                        actor="job:it-1426")  # fmt: skip
        rows = await self.admin.fetch(
            "SELECT l.amount, l.line_role, l.description, l.source_cancel_adjustment_id IS NOT NULL AS adjustment,"
            " i.id::text AS invoice_id, i.status, i.total FROM booking.agency_invoice_line l"
            " JOIN booking.agency_invoice i ON i.id = l.invoice_id"
            " WHERE i.party_tenant_id = $1::uuid AND i.source_hold_id IS NULL AND NOT l.voided ORDER BY l.line_no",
            TENANT,
        )
        return [dict(r) for r in rows]

    async def stored_fee(self) -> Decimal:
        return await self.admin.fetchval(
            "SELECT fee_amount FROM booking.b2b_cancellations WHERE trip_case_id = $1::uuid", self.case
        )

    async def revenue(self) -> Decimal:
        return await self.admin.fetchval(
            "SELECT revenue FROM booking.v_case_profit WHERE trip_case_id = $1::uuid", self.case
        )


@pytest_asyncio.fixture
async def walk(client: Any, admin: asyncpg.Connection, billing: dict[str, str]) -> Walk:  # noqa: F811
    return Walk(client, admin, billing)


async def test_an_unknown_fee_confirmed_later_is_billed_and_aa_keeps_zero(walk: Walk) -> None:
    w = await walk.cancelled("CF-ABOVE", 0)
    assert w.fee == D("16.00")  # policy 0: only the first DMC's contract fee was passed on
    before = await w.read()
    assert before["aa_side"]["aa_net"] is None and not before["aa_side"]["complete"]

    got = await w.confirm(SECOND_DMC, "10.00")
    assert got["adjusted"] == {"amount": "10.00", "currency": USD}
    lines = await w.settle()
    assert [(x["line_role"], x["amount"], x["adjustment"]) for x in lines] == [
        ("cancellation_fee", D("16.00"), False),
        ("cancellation_fee", D("10.00"), True),
    ]
    assert len({x["invoice_id"] for x in lines}) == 1 and lines[0]["total"] == D("26.00")
    text = lines[1]["description"]
    assert text.startswith("Cancellation fee adjustment") and SECOND_DMC not in text and "supplier" not in text.lower()

    side = (await w.read())["aa_side"]
    assert (side["charged"]["amount"], side["supplier_fees"]["amount"], side["aa_net"]["amount"]) == (
        "26.00", "26.00", "0.00")  # fmt: skip
    assert await w.stored_fee() == D("16.00")  # the fee of the cancel is history
    assert await w.revenue() == D("26.00")  # the profit view counts the adjustment

    # The alert stays and says what the agency was billed, in the audit row, the notification and My work.
    rows = [r for r in await _mismatch_rows(w.admin, w.case) if r["after"]["reason"] == "dmc_fee_above_contract"]
    assert [r["after"]["billed"] for r in rows] == [{"amount": "10.00", "currency": USD}]
    assert any("Billed to the agency 10.00 USD" in i["reason"] for i in (await _tile(w.c, w.cis))["items"])
    audit = await w.admin.fetchval(
        "SELECT count(*) FROM booking.audit_logs WHERE action = $1 AND entity_id = $2::uuid", cancel_adjust.ACTION,
        w.case)  # fmt: skip
    assert audit == 1

    # The same confirmation again, and another run: nothing is billed twice.
    await w.confirm(SECOND_DMC, "10.00")
    assert await w.amounts() == [D("10.00")] and len(await w.settle()) == 2
    # A second confirmation of the same request corrects by the delta only; the first DMC confirms its contract fee.
    again = await w.confirm(SECOND_DMC, "7.50")
    assert again["adjusted"]["amount"] == "7.50" and await w.amounts() == [D("10.00"), D("-2.50")]
    await w.confirm(FIRST_DMC, "16.00")
    assert await w.amounts() == [D("10.00"), D("-2.50")]
    assert [x["amount"] for x in await w.settle()] == [D("16.00"), D("10.00"), D("-2.50")]
    assert (await w.read())["aa_side"]["aa_net"]["amount"] == "0.00"

    # The agency's own answer of the cancel is unchanged, and it never sees a supplier.
    replay = await _ok(await w.c.post(f"/b2b/v1/bookings/{w.case}/cancel", json={"reason_code": "client_cancelled"},
                                      headers=_m2m(w.m2m, "it-1426-CF-ABOVE")))  # fmt: skip
    assert replay == w.answer


async def test_a_lower_confirmed_fee_is_credited_down_to_the_agency_fee(walk: Walk) -> None:
    w = await walk.cancelled("CF-BELOW", 5)
    policy_fee = (w.total * D("0.05")).quantize(D("0.01"))
    assert w.fee == D("16.00") > policy_fee
    got = await w.confirm(FIRST_DMC, "1.00")
    assert D(got["adjusted"]["amount"]) == policy_fee - D("16.00")
    lines = await w.settle()
    assert [x["amount"] for x in lines] == [D("16.00"), policy_fee - D("16.00")]
    assert lines[1]["description"].startswith("Cancellation fee credit")


async def test_a_fee_the_agency_fee_covers_changes_nothing(walk: Walk) -> None:
    w = await walk.cancelled("CF-COVERED", 60)
    assert w.fee > D("26.00")  # the agency's own fee is above both DMC fees together
    got = await w.confirm(SECOND_DMC, "10.00")
    assert got["adjusted"] is None and await w.amounts() == []
    assert await w.admin.fetchval("SELECT count(*) FROM booking.job WHERE kind = $1", drafts.SETTLEMENT_KIND) == 0
    assert (D((await w.read())["aa_side"]["aa_net"]["amount"])) == w.fee - D("26.00")


async def test_a_supplier_booking_cancelled_with_no_fee_never_bills_the_agency(walk: Walk) -> None:
    """The desk cancels the booking on the Suppliers tab with a reason only, 15 days after the agency cancelled and in
    the 100 % tier: the fee recorded is the contract's of the agency's cancel day, and it is not the DMC's answer."""
    w = await walk.cancelled("CF-TAB-ASK", 0, booked=True)
    line = (await _lines(w.admin, w.case))[FIRST_DMC]
    assert (line["source"], line["passed_on"], w.fee) == ("supplier_booking", D("16.00"), D("16.00"))
    await w.days_pass(15)
    url = f"/supplier-bookings/{w.booking}/cancel-fee-estimate"
    estimate = await _ok(await w.c.get(url, headers=_staff(w.cis, ADMIN)))
    assert (estimate["fee_pct"], estimate["fee"]["amount"]) == ("40.00", "16.00")
    done = await w.tab("cancel", reason="Told the DMC by phone")
    assert done["status"] == "cancelled" and D(done["supplier_cancel_fee"]) == D("16.00")
    line = (await _lines(w.admin, w.case))[FIRST_DMC]
    assert (line["status"], line["dmc_fee"]) == ("asked", None) and await w.amounts() == []
    # The DMC then answers: that moves the charge.
    await w.tab("cancel-fee", supplier_cancel_fee="40.00", supplier_cancel_fee_currency=USD)
    assert await w.amounts() == [D("24.00")]
    assert (await _lines(w.admin, w.case))[FIRST_DMC]["status"] == "confirmed"


async def test_a_fee_cleared_on_the_suppliers_tab_credits_the_agency(walk: Walk) -> None:
    w = await walk.cancelled("CF-TAB-CLEAR", 0, booked=True)
    await w.tab("cancel", reason="Told the DMC", supplier_cancel_fee="40.00", supplier_cancel_fee_currency=USD)
    assert await w.amounts() == [D("24.00")]  # a typed fee is the DMC's answer
    none = {"supplier_cancel_fee": None, "supplier_cancel_fee_currency": None}
    done = await w.tab("cancel-fee", **none)  # "Leave it empty when it charges nothing"
    assert done["supplier_cancel_fee"] is None
    line = (await _lines(w.admin, w.case))[FIRST_DMC]
    assert (line["status"], line["dmc_fee"]) == ("confirmed", D("0.00"))
    assert await w.amounts() == [D("24.00"), D("-40.00")]
    side = (await w.read())["aa_side"]
    assert (side["charged"]["amount"], side["supplier_fees"]["amount"]) == ("0.00", "0.00")
    assert [x["amount"] for x in await w.settle()] == [D("16.00"), D("24.00"), D("-40.00")]
    await w.tab("cancel-fee", **none)  # the same answer again
    assert len(await w.amounts()) == 2


async def test_the_first_answer_no_fee_credits_the_estimate(walk: Walk) -> None:
    w = await walk.cancelled("CF-TAB-NONE", 0, booked=True)
    await w.tab("cancel", reason="Told the DMC")
    await w.tab("cancel-fee", supplier_cancel_fee=None, supplier_cancel_fee_currency=None)
    assert await w.amounts() == [D("-16.00")]


async def test_a_fee_in_another_currency_converts_at_the_cancel_day_rate(walk: Walk) -> None:
    w = await walk.cancelled("CF-VND", 0)
    got = await w.confirm(SECOND_DMC, "250100", "VND")  # 25,000 VND per USD: 10.004, rounded up
    assert got["adjusted"] == {"amount": "10.01", "currency": USD} and got["dmc_fee"]["currency"] == "VND"
    assert await w.amounts() == [D("10.01")]
    # A currency with no approved rate: nothing is guessed, the alert says it was not billed.
    none = await w.confirm(SECOND_DMC, "10.00", "CHF")
    assert none["adjusted"]["amount"] == "0.00"  # back to the estimate of the cancel (unknown = nothing)
    rows = [r["after"] for r in await _mismatch_rows(w.admin, w.case)]
    assert any(a.get("no_rate") for a in rows)


async def test_two_dmcs_confirming_at_once_never_bill_twice(walk: Walk) -> None:
    w = await walk.cancelled("CF-RACE", 0)
    await asyncio.gather(
        w.confirm(FIRST_DMC, "20.00"), w.confirm(SECOND_DMC, "10.00"),
        w.confirm(FIRST_DMC, "20.00"), w.confirm(SECOND_DMC, "10.00"),
    )  # fmt: skip
    amounts = await w.amounts()
    assert sorted(amounts) == [D("4.00"), D("10.00")]
    side = (await w.read())["aa_side"]
    assert side["charged"]["amount"] == "30.00" and side["aa_net"]["amount"] == "0.00"
    assert sum(x["amount"] for x in await w.settle()) == D("30.00")


async def test_the_cancellation_lock_is_what_serialises_the_adjustments(walk: Walk) -> None:
    """Without the case lock of the route, and as the app role (no UPDATE on b2b_cancellations): a second writer waits
    for the first (the cancellation's advisory lock) and then sees its adjustment."""
    w = await walk.cancelled("CF-LOCK", 0)
    row = {"id": w.ids[SECOND_DMC], "cancellation_id": await w.admin.fetchval(
        "SELECT id::text FROM booking.b2b_cancellations WHERE trip_case_id = $1::uuid", w.case),
        "supplier": SECOND_DMC, "ref": "SR"}  # fmt: skip
    await w.admin.execute(
        "UPDATE booking.supplier_cancel_requests SET status = 'confirmed', dmc_fee = 10, dmc_fee_currency = 'USD',"
        " confirmed_at = now(), confirmed_by = 'it-1426' WHERE id = $1::uuid",
        row["id"],
    )
    staff = type("S", (), {"cis_user_id": ADMIN, "can": lambda self, _p: True})()
    pool = await w.db.pool()
    async with pool.acquire() as first, pool.acquire() as second:
        tx = first.transaction()
        await tx.start()
        assert (await cancel_adjust.on_confirmed(first, staff, row)).amount == D("10.00")

        async def other() -> Decimal:
            async with second.transaction():
                return (await cancel_adjust.on_confirmed(second, staff, row)).amount

        waiting = asyncio.create_task(other())
        await asyncio.sleep(0.3)
        assert not waiting.done()  # held by the cancellation lock
        await tx.commit()
        assert await waiting == 0
    assert await w.amounts() == [D("10.00")]


async def test_above_the_booking_total_the_rest_is_not_billed(walk: Walk) -> None:
    w = await walk.cancelled("CF-CAP", 0)
    await w.confirm(SECOND_DMC, format(w.total, "f"))
    assert await w.amounts() == [w.total - D("16.00")]
    side = (await w.read())["aa_side"]
    assert side["not_billed"]["amount"] == "16.00" and side["charged"]["amount"] == format(w.total, "f")
    assert side["aa_net"]["amount"] == "-16.00"  # a contract mismatch, in plain sight
    [after] = [r["after"] for r in await _mismatch_rows(w.admin, w.case) if r["after"].get("not_billed")]
    assert after["not_billed"] == {"amount": "16.00", "currency": USD}


async def test_a_voided_settlement_is_drafted_again_with_both_lines(walk: Walk) -> None:
    w = await walk.cancelled("CF-VOID", 0)
    await ops.staff(w.admin, (FIN_A, "finance"), (FIN_B, "finance"))
    await _entity(w.c, w.cis)
    await w.settle()
    period = datetime.now(UTC).strftime("%Y-%m")
    run = {"period": period, "tenant_id": TENANT, "actor": "job:it-1426"}
    await drafts.run_settlement(await w.db.pool(), **run)
    [line] = await w.settle()
    issued = await _ok(await w.c.post(f"/agency-invoices/{line['invoice_id']}/issue", headers=_as(w.cis, FIN_A)))
    # The fee of the cancel is already invoiced: the adjustment waits for the next open draft, the invoice stays.
    await w.confirm(SECOND_DMC, "10.00")
    assert [x["amount"] for x in await w.settle()] == [D("16.00")]
    next_month = (datetime.now(UTC).date().replace(day=1) + (datetime(2026, 2, 2) - datetime(2026, 1, 1))).strftime(
        "%Y-%m"
    )
    await drafts.run_settlement(await w.db.pool(), **(run | {"period": next_month}))
    billed = sorted((x["amount"], x["status"]) for x in await w.settle())
    assert billed == [(D("10.00"), "draft"), (D("16.00"), "issued")]
    # The agency reads its invoice: the line is neutral.
    agency = await _ok(await w.c.get(f"/b2b/v1/invoices/{issued['number']}", headers=_m2m(w.m2m)))
    assert FIRST_DMC not in json.dumps(agency) and "supplier" not in json.dumps(agency["lines"])
    # Finance voids the issued invoice: the next run bills its line again, the adjustment stays billed once.
    await _ok(await w.c.post(f"/agency-invoices/{line['invoice_id']}/void", json={"reason": "wrong address"},
                             headers=_as(w.cis, FIN_A)))  # fmt: skip
    await drafts.run_settlement(await w.db.pool(), **run)
    assert sorted(x["amount"] for x in await w.settle()) == [D("10.00"), D("16.00")]


# bk-047's column grant on b2b_cancellations (the override / waive route), word for word.
BK047_OVERRIDE_GRANT = (
    "GRANT UPDATE (fee_override_pct, waive_reason, override_by, override_at, override_approved_by,"
    " override_approved_at, fee_amount, refundable_amount) ON booking.b2b_cancellations TO booking"
)


async def test_an_approved_waiver_stays_and_a_credit_is_never_given_twice(walk: Walk) -> None:
    w = await walk.cancelled("CF-WAIVE", 5)
    # The override route locks the cancellation through bk-047's column UPDATE grant, as on Dev. Tests that replay
    # bk-021 (REVOKE UPDATE ON the table) drop that column grant in the shared CI database, so restore it here.
    await w.admin.execute(BK047_OVERRIDE_GRANT)
    await w.confirm(FIRST_DMC, "1.00")  # credited down to the agency's own fee
    url = f"/b2b-desk/bookings/{w.case}/cancellation/override"
    ask = {"fee_override_pct": 0, "waive_reason": "Goodwill for a regular agency"}
    await _ok(await w.c.post(url, json=ask, headers=_staff(w.cis, ADMIN)))
    second = await w.admin.fetchval("SELECT cis_user_id FROM booking.staff_users WHERE cis_user_id = $1", CHECKER)
    out = await _ok(await w.c.post(f"{url}/approve", json={"fee_override_pct": 0}, headers=_staff(w.cis, second)))
    assert out["fee"]["amount"] == "0.00" and out["charged"]["amount"] == "0.00"  # waived: nothing owed, no credit left
    assert sum(await w.amounts()) == 0
    # The waiver covers the 16 USD charged at the cancel: DMC fees of 26 USD in all leave 10 to bill on top of it.
    await w.confirm(SECOND_DMC, "25.00")
    assert sum(await w.amounts()) == D("10.00")
