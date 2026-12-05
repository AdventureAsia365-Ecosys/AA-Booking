"""AA-1362 (bk-086) the supplier payment schedule without a database: the strictest contract terms of a supplier's
bookings of one agency booking give the deposit and balance due days (credit terms after the last service), the
amounts follow the net in one currency, a bill's due date comes from the contract when it is entered without one, and
the schedule read masks nets and contract titles by permission. The SQL runs on a real PostgreSQL in
tests/integration/test_aa1362_payout_gate.py. All names are invented."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.auth.staff import Staff
from app.errors import Invalid
from app.ops import lifecycle
from app.ops import supplier_schedule as sched
from tests.unit.fakes import ScriptedConn

ADMIN = Staff("a-1", None, "Admin", "admin", True, "admin")
WRITER = Staff("w-1", None, "Writer", "content_creator", True, "content")  # no pricing.read, no supply.read
HOLD = "00000000-0000-4000-8000-00000000a001"
SUP = "00000000-0000-4000-8000-00000000b001"
OTHER_SUP = "00000000-0000-4000-8000-00000000b002"


def bk(**over: Any) -> sched.Booking:
    base = {
        "id": "sb-1",
        "supplier_id": SUP,
        "hold_id": HOLD,
        "trip_case_code": "TC-000101",
        "service_date": date(2027, 3, 10),
        "nights": 2,
        "net_amount": Decimal("400.00"),
        "net_currency": "USD",
        "confirmed_on": date(2027, 1, 5),
    }
    return sched.Booking(**{**base, **over})


def terms(cid: str, **over: Any) -> sched.ContractTerms:
    return sched.ContractTerms(contract_id=cid, title=f"Contract {cid}", **over)


@pytest.fixture(autouse=True)
def fixed_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    async def tz(conn: Any) -> str:
        return "Asia/Ho_Chi_Minh"

    monkeypatch.setattr(lifecycle, "ops_timezone", tz)


def test_deposit_after_confirmation_and_balance_before_the_first_service() -> None:
    s = sched.build(
        [bk(), bk(id="sb-2", service_date=date(2027, 3, 12), net_amount=Decimal("100.00"))],
        [terms("c-1", deposit_pct=Decimal("30"), deposit_due_days=7, balance_due_days_before=21)],
    )
    assert (s.deposit_due, s.balance_due, s.balance_rule) == (date(2027, 1, 12), date(2027, 2, 17), "before_service")
    assert (s.net_total, s.deposit_amount, s.balance_amount) == (Decimal("500.00"), Decimal("150.00"), Decimal("350"))
    assert s.due_for("deposit") == date(2027, 1, 12) and s.due_for("balance") == s.due_for("full") == s.balance_due


def test_the_strictest_value_of_each_field_wins_and_balance_before_beats_credit() -> None:
    s = sched.build(
        [bk()],
        [
            terms("c-2", deposit_pct=Decimal("20"), deposit_due_days=3, credit_days_after=30),
            terms("c-1", deposit_pct=Decimal("40"), deposit_due_days=10, balance_due_days_before=14),
        ],
    )
    assert s.deposit_pct == Decimal("40") and s.set_by["deposit_pct"].contract_id == "c-1"
    assert s.deposit_due == date(2027, 1, 8) and s.set_by["deposit_due"].contract_id == "c-2"
    assert s.balance_rule == "before_service" and s.set_by["balance"].contract_id == "c-1"


def test_credit_terms_fall_due_after_the_last_check_out() -> None:
    s = sched.build(
        [bk(), bk(id="sb-2", service_date=date(2027, 3, 20), nights=3)], [terms("c-1", credit_days_after=15)]
    )
    assert (s.balance_due, s.balance_rule, s.deposit_due) == (date(2027, 4, 7), "credit_after", None)
    assert s.due_for("full") == date(2027, 4, 7) and s.due_for("deposit") is None


def test_no_date_before_the_supplier_confirms_and_no_amount_across_currencies() -> None:
    s = sched.build(
        [bk(confirmed_on=None), bk(id="sb-2", confirmed_on=None, net_currency="VND", net_amount=Decimal("1000000"))],
        [terms("c-1", deposit_pct=Decimal("50"), deposit_due_days=0)],
    )
    assert s.deposit_due is None and s.net_total is None and s.deposit_amount is None and s.balance_amount is None
    full_only = sched.build([bk()], [terms("c-1", deposit_pct=Decimal("50"), deposit_due_days=2)])
    assert full_only.due_for("full") == date(2027, 1, 7)  # a deposit but no balance rule: the deposit day
    assert sched.build([bk()], []).out(see_net=True, see_contract=True)["source"] == "none"


def test_out_masks_nets_and_contract_titles() -> None:
    s = sched.build([bk()], [terms("c-1", deposit_pct=Decimal("30"), deposit_due_days=7, balance_due_days_before=21)])
    full = s.out(see_net=True, see_contract=True)
    assert full["deposit_amount"] == "120.00"
    assert full["set_by"]["balance"] == {"contract_id": "c-1", "contract": "Contract c-1"}
    masked = s.out(see_net=False, see_contract=False)
    assert masked["deposit_amount"] is None and masked["net_total"] is None
    assert masked["set_by"]["balance"] == {"contract_id": None} and masked["deposit_due"] == "2027-01-12"


def _row(**over: Any) -> dict[str, Any]:
    b = bk(**over)
    return {**b.__dict__}


def _terms_row(cid: str, **over: Any) -> dict[str, Any]:
    base = {"contract_id": cid, "title": f"Contract {cid}", "deposit_pct": None, "deposit_due_days": None,
            "balance_due_days_before": None, "credit_days_after": None}  # fmt: skip
    return {**base, **over}


def conn(bookings: list[dict], quote: list[dict], published: list[dict]) -> ScriptedConn:
    return (
        ScriptedConn()
        .on("WHERE sb.id = ANY($1::uuid[])", bookings)
        .on("FROM rates x JOIN booking.supplier_rates", quote)
        .on("WHERE c.supplier_id = ANY($1::uuid[]) AND c.status = 'published'", published)
    )


@pytest.mark.asyncio
async def test_quote_contracts_first_then_the_published_contract_in_force() -> None:
    quote = [{**_terms_row("c-q", deposit_pct="25", deposit_due_days=5), "hold_id": HOLD, "supplier_id": SUP}]
    published = [
        {**_terms_row("c-p", balance_due_days_before=30), "supplier_id": OTHER_SUP,
         "valid_from": date(2027, 1, 1), "valid_to": None},
        {**_terms_row("c-old", balance_due_days_before=60), "supplier_id": OTHER_SUP,
         "valid_from": date(2025, 1, 1), "valid_to": date(2025, 12, 31)},
    ]  # fmt: skip
    rows = [_row(), _row(id="sb-9", supplier_id=OTHER_SUP, hold_id=None, trip_case_code=None)]
    out = await sched.schedules(conn(rows, quote, published), ["sb-1", "sb-9"])
    by_sup = {s.supplier_id: s for s in out}
    assert by_sup[SUP].set_by["deposit_pct"].contract_id == "c-q" and by_sup[SUP].deposit_due == date(2027, 1, 10)
    assert by_sup[OTHER_SUP].set_by["balance"].contract_id == "c-p"  # the expired contract is not in force
    assert await sched.schedules(ScriptedConn(), []) == []


@pytest.mark.asyncio
async def test_contract_due_fills_a_bill_and_never_lies_before_its_issue_day() -> None:
    quote = [{**_terms_row("c-q", deposit_pct="25", deposit_due_days=5, balance_due_days_before=10),
              "hold_id": HOLD, "supplier_id": SUP}]  # fmt: skip
    c = conn([_row()], quote, [])
    assert await sched.contract_due(c, ["sb-1"], "deposit", date(2027, 1, 2)) == date(2027, 1, 10)
    assert await sched.contract_due(c, ["sb-1"], "balance", date(2027, 3, 5)) == date(2027, 3, 5)  # passed: now
    with pytest.raises(Invalid) as err:
        await sched.contract_due(conn([_row()], [], []), ["sb-1"], "deposit", date(2027, 1, 2))
    assert err.value.code == "due_date_required"


@pytest.mark.asyncio
async def test_the_schedule_read_names_a_case_or_bookings_and_masks_by_permission() -> None:
    quote = [{**_terms_row("c-q", deposit_pct="25", deposit_due_days=5), "hold_id": HOLD, "supplier_id": SUP}]
    c = conn([_row()], quote, []).on("FROM booking.supplier_bookings sb JOIN booking.trip_cases tc", [["sb-1"]])
    out = await sched.for_request(c, ADMIN, supplier=SUP, case="tc-000101", bookings=None)
    assert out["items"][0]["deposit_amount"] == "100.00" and out["items"][0]["set_by"]["deposit_pct"]["contract"]
    masked = await sched.for_request(c, WRITER, supplier=SUP, case=None, bookings=["sb-1"])
    assert masked["items"][0]["deposit_amount"] is None and masked["items"][0]["deposit_due"] == "2027-01-10"
    with pytest.raises(Invalid):
        await sched.for_request(c, ADMIN, supplier=SUP, case=None, bookings=None)
    empty = ScriptedConn().on("FROM booking.supplier_bookings sb JOIN booking.trip_cases tc", [])
    assert await sched.for_request(empty, ADMIN, supplier=SUP, case="TC-1", bookings=None) == {"items": []}
