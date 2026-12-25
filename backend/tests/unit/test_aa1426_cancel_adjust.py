"""AA-1426 — the agency's cancellation charge follows the fees its DMCs confirm: the worked examples of the tech lead
(recompute by the cancellation's rule, never a per-line difference), the booking total as the upper bound, the waive
limit, an approved lower fee, the conversion of a confirmed fee, what is written (one adjustment row, one audit row, one
settlement run), the settlement line and the payout gate. On PostgreSQL through the routes, with two DMCs confirming at
once: tests/integration/test_aa1426_cancel_fee_catchup.py."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.agency_billing import drafts
from app.auth.staff import Staff
from app.b2b import amendments, cancel_adjust, cancel_charge, cancel_mismatch, supplier_cancels
from app.b2b.cancel_adjust import Part
from app.ops import payout_gate, supplier_bookings
from app.pricing import policy_params
from tests.unit import test_aa682_supplier_bookings_flows as flows
from tests.unit.fakes import ScriptedConn

D = Decimal
ADMIN = Staff("a-1", None, "Admin", "admin", True, "admin")
READER = Staff("u-9", None, "Reader", "reviewer", True, "reviewer")
CANCEL_DAY, CONFIRM_DAY = date(2031, 4, 1), date(2031, 4, 9)
MAX, PLUS = cancel_charge.RULE_MAX, cancel_charge.RULE_PLUS


def _part(estimate: str, now: str, **over: Any) -> Part:
    return Part(**({"request_id": "r-1", "estimate": D(estimate), "now": D(now), "known": True} | over))


# ── the recomputed charge ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("rule", "policy", "fee", "parts", "total", "target", "not_billed"),
    [
        # policy 0, DMC A 864 passed on, DMC B unknown then confirms 150
        (MAX, "0", "864", [("864", "864"), ("0", "150")], "5000", "1014", "0"),
        # policy 1000, DMC estimate 800 confirms 900: the agency's own fee covers it
        (MAX, "1000", "1000", [("800", "900")], "5000", "1000", "0"),
        # policy 100, DMC 864 confirms 50: the agency's own fee stays
        (MAX, "100", "864", [("864", "50")], "5000", "100", "0"),
        # policy 1000, DMC 800 confirms 1200: only what is above the own fee is added
        (MAX, "1000", "1000", [("800", "1200")], "5000", "1200", "0"),
        (PLUS, "100", "964", [("864", "900")], "5000", "1000", "0"),  # the own fee comes on top
        (PLUS, "100", "100", [("0", "0")], "5000", "100", "0"),  # the DMC charges nothing
        # above what is left of the booking's total: the rest is a contract mismatch, not billed
        (MAX, "0", "864", [("864", "864"), ("0", "150")], "900", "900", "114"),
    ],
    ids=["unknown-then-150", "policy-covers", "lower", "above-policy", "plus", "plus-zero", "capped"],
)
def test_the_charge_is_recomputed_by_the_rule(
    rule: str, policy: str, fee: str, parts: list[tuple[str, str]], total: str, target: str, not_billed: str
) -> None:
    got = cancel_adjust.target_of(
        rule=rule, policy_fee=D(policy), total=D(total), fee=D(fee), lowered=False, parts=[_part(*p) for p in parts]
    )
    assert (got.fee, got.not_billed) == (D(target), D(not_billed))
    assert got.fee + got.not_billed >= got.supplier_total  # AA never pays a DMC fee the booking could carry


@pytest.mark.parametrize(
    ("fee", "parts", "target"),
    [
        ("0", [("864", "864"), ("0", "150")], "150"),  # waived in full: the later DMC fee is billed on top
        ("500", [("864", "864")], "500"),  # nothing new: the lowered fee stays
        ("500", [("864", "600")], "500"),  # still above the lowered fee
        ("500", [("864", "50")], "100"),  # below it: the charge by the rule
    ],
    ids=["waived-then-more", "same", "less", "much-less"],
)
def test_an_approved_lower_fee_is_kept(fee: str, parts: list[tuple[str, str]], target: str) -> None:
    got = cancel_adjust.target_of(
        rule=MAX, policy_fee=D("100"), total=D("5000"), fee=D(fee), lowered=True, parts=[_part(*p) for p in parts]
    )
    assert got.fee == D(target)


@pytest.mark.parametrize(
    ("delta", "rate", "currency", "limit", "waived"),
    [
        ("150", None, "USD", "0", False),  # the default bills everything
        ("5.00", None, "USD", "5", True),
        ("5.01", None, "USD", "5", False),
        ("-3", None, "USD", "5", False),  # a credit is always given
        ("100000", "25000", "VND", "5", True),  # 4 USD at the booking's rate
        ("150000", "25000", "VND", "5", False),
        ("1", None, "AUD", "5", False),  # no rate: never waived by guess
    ],
    ids=["zero", "at", "above", "credit", "vnd", "vnd-above", "no-rate"],
)
def test_the_waive_limit(delta: str, rate: str | None, currency: str, limit: str, waived: bool) -> None:
    assert cancel_adjust.waive(D(delta), None if rate is None else D(rate), currency, D(limit)) is waived


def test_the_waive_limit_is_a_finance_setting_that_starts_at_bill_everything() -> None:
    param = policy_params.PARAMS[cancel_adjust.WAIVE_KEY]
    assert (param.type, param.unit, param.group, param.section) == ("decimal", "USD", "finance", "payments")
    assert param.minimum == 0 and param.used_by == "app.b2b.cancel_adjust"


# ── a confirmed fee in the agency's currency ─────────────────────────────────


def _line(**over: Any) -> dict[str, Any]:
    return {
        "id": "r-1", "ref": "SB-000901", "status": "confirmed", "fee_basis": "contract_tiers",
        "contract_fee": D("800.00"), "contract_fee_currency": "USD", "passed_on": D("800.00"),
        "dmc_fee": D("900.00"), "dmc_fee_currency": "USD", "confirmed_on": CONFIRM_DAY, "booking_currency": None,
        "booking_rate": None,
    } | over  # fmt: skip


EUR = {"dmc_fee": D("90.00"), "dmc_fee_currency": "EUR"}


@pytest.mark.parametrize(
    ("over", "rates", "now", "known"),
    [
        ({}, {}, "900.00", True),
        ({"status": "asked", "dmc_fee": None, "dmc_fee_currency": None}, {}, "800.00", True),  # keeps its estimate
        ({"status": "asked", "fee_basis": "no_net", "passed_on": D("0")}, {}, "0", False),  # no figure yet
        ({"dmc_fee": D("0.00")}, {}, "0", True),  # the DMC charges nothing
        (EUR, {CANCEL_DAY: {"EUR": D("0.9")}, CONFIRM_DAY: {"EUR": D("0.8")}}, "100.00", True),  # the cancel day's rate
        (EUR, {CONFIRM_DAY: {"EUR": D("0.8")}}, "112.50", True),  # else the confirmation day's
        (EUR | {"booking_currency": "EUR", "booking_rate": D("0.75")}, {CANCEL_DAY: {"EUR": D("0.9")}}, "120.00", True),
        # the booking's rate is in its own net currency: another currency never takes it
        (EUR | {"booking_currency": "VND", "booking_rate": D("25000")}, {CANCEL_DAY: {"EUR": D("0.9")}}, "100", True),
        (EUR, {}, "800.00", False),  # no rate: the estimate stays, shown as not billed
        # confirmed exactly as the contract said: the figure of the cancel, whatever the rates are now
        ({"contract_fee": D("90.00"), "contract_fee_currency": "EUR", "passed_on": D("99.00"), **EUR},
         {CANCEL_DAY: {"EUR": D("0.9")}}, "99.00", True),
    ],
    ids=["usd", "asked", "unknown", "zero", "cancel-rate", "confirm-rate", "own-rate", "other-rate", "no-rate", "same"],
)  # fmt: skip
def test_a_confirmed_fee_in_the_agency_currency(
    over: dict[str, Any], rates: dict[date, dict[str, Decimal]], now: str, known: bool
) -> None:
    got = cancel_adjust._part(_line(**over), "USD", None, rates, CANCEL_DAY)
    assert (got.now, got.known) == (D(now), known)
    assert got.no_rate is (not known and _line(**over)["status"] == "confirmed")


# ── what a confirmation writes ───────────────────────────────────────────────


def _cancellation(**over: Any) -> dict[str, Any]:
    return {
        "id": "k-1", "trip_case_id": "c-1", "case_code": "TC-000901", "tenant_id": "t-1", "currency": "USD",
        "total_b2b_price": D("5000.00"), "fee_pct": D("0"), "fee_amount": D("864.00"), "fee_rule": MAX,
        "cancelled_on": CANCEL_DAY, "override_approved_at": None, "quote_rate": None,
    } | over  # fmt: skip


A = _line(id="r-a", ref="SB-A", status="asked", passed_on=D("864.00"), dmc_fee=None, dmc_fee_currency=None)
B = _line(id="r-b", ref="SR-B", fee_basis="no_net", contract_fee=None, contract_fee_currency=None, passed_on=D("0"),
          dmc_fee=D("150.00"))  # fmt: skip
ROW_B = {"id": "r-b", "cancellation_id": "k-1", "supplier": "Jade Hills Transport", "ref": "SR-B"}


def _conn(k: dict[str, Any], lines: list[dict[str, Any]], rows: list[dict[str, Any]]) -> ScriptedConn:
    return (
        ScriptedConn()
        .on("FROM booking.b2b_cancellations k", k)
        .on("FROM booking.supplier_cancel_requests x LEFT JOIN booking.supplier_bookings", lines)
        .on("FROM booking.b2b_cancel_adjustments WHERE cancellation_id", rows)
        .on("INSERT INTO booking.b2b_cancel_adjustments", "adj-1")
        .on("SELECT (now() AT TIME ZONE 'UTC')::date", CONFIRM_DAY)
    )


def _adjustment(amount: str, waived: str = "0", not_billed: str = "0") -> dict[str, Any]:
    return {"amount": D(amount), "waived_amount": D(waived), "not_billed_amount": D(not_billed)}


INSERT = "INSERT INTO booking.b2b_cancel_adjustments"


@pytest.mark.asyncio
async def test_an_increase_is_billed_once_with_its_audit_row_and_a_settlement_run() -> None:
    conn = _conn(_cancellation(), [A, B], [])
    out = await cancel_adjust.on_confirmed(conn, ADMIN, ROW_B)  # type: ignore[arg-type]
    assert out.amount == D("150.00") and out.out()["billed"] == {"amount": "150.00", "currency": "USD"}
    [row] = conn.sql(INSERT)
    assert row[:6] == ("k-1", "c-1", "r-b", "dmc_confirmed", MAX, "USD")
    assert row[6:12] == (D("0.00"), D("1014.00"), D("864.00"), D("150.00"), D("0"), D("0"))
    flat = [sql for sql, _ in conn.calls]
    lock = next(i for i, sql in enumerate(flat) if "booking.b2b_cancellation:" in sql)
    assert lock < next(i for i, sql in enumerate(flat) if "FROM booking.supplier_cancel_requests x" in sql)
    assert lock < next(i for i, sql in enumerate(flat) if "FROM booking.b2b_cancel_adjustments" in sql)
    [audit] = conn.sql("INSERT INTO booking.audit_logs")
    assert audit[3] == "b2b_cancellation.fee_adjusted"
    [job] = conn.sql("INSERT INTO booking.job")
    assert job[0] == drafts.SETTLEMENT_KIND and json.loads(job[1])["tenant_id"] == "t-1" and job[2].endswith(":adj-1")
    assert not conn.sql("UPDATE booking.b2b_cancellations")  # the fee of the cancel is history

    # The same confirmation again: everything is charged, nothing is written.
    again = _conn(_cancellation(), [A, B], [_adjustment("150.00")])
    assert (await cancel_adjust.on_confirmed(again, ADMIN, ROW_B)).amount == 0  # type: ignore[arg-type]
    assert not again.sql(INSERT) and not again.sql("INSERT INTO booking.job")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("k", "line", "rows", "amount"),
    [
        ({"fee_pct": D("20"), "fee_amount": D("1000.00")}, {}, [], None),  # policy 1000, 800 -> 900: nothing
        ({"fee_pct": D("2"), "fee_amount": D("864.00")},
         {"contract_fee": D("864.00"), "passed_on": D("864.00"), "dmc_fee": D("50.00")}, [], "-764.00"),
        ({"fee_amount": D("800.00")}, {"dmc_fee": D("950.00")}, [_adjustment("100.00")], "50.00"),  # the second: delta
        ({"fee_amount": D("800.00")}, {"dmc_fee": D("820.00")}, [_adjustment("100.00")], "-80.00"),
    ],
    ids=["policy-covers", "credit", "second-more", "second-less"],
)  # fmt: skip
async def test_the_adjustment_is_the_charge_less_what_was_charged(
    k: dict[str, Any], line: dict[str, Any], rows: list[dict[str, Any]], amount: str | None
) -> None:
    conn = _conn(_cancellation(**k), [_line(**line)], rows)
    out = await cancel_adjust.on_confirmed(conn, ADMIN, ROW_B | {"id": "r-1"})  # type: ignore[arg-type]
    if amount is None:
        assert out.amount == 0 and not conn.sql(INSERT) and not conn.sql("INSERT INTO booking.audit_logs")
        return
    [row] = conn.sql(INSERT)
    assert out.amount == row[9] == D(amount)
    assert (out.out()["credited"] is not None) is (D(amount) < 0)


@pytest.mark.asyncio
async def test_an_increase_under_the_limit_is_waived_and_counts_again_later() -> None:
    limit = [{"param_key": key, "value": value, "version_no": 1, "id": "p", "effective_from": CANCEL_DAY}
             for key, value in ((cancel_adjust.WAIVE_KEY, '"200"'), (cancel_charge.RULE_KEY, f'"{MAX}"'))]  # fmt: skip
    conn = _conn(_cancellation(), [A, B], []).on("FROM booking.pricing_policy p", limit)
    out = await cancel_adjust.on_confirmed(conn, ADMIN, ROW_B)  # type: ignore[arg-type]
    [row] = conn.sql(INSERT)
    assert (out.amount, out.waived) == (D("0"), D("150.00")) and row[9:11] == (D("0"), D("150.00"))
    assert not conn.sql("INSERT INTO booking.job")  # nothing to bill
    assert "waive limit" in cancel_adjust.text(out.out())
    again = _conn(_cancellation(), [A, B], [_adjustment("0", "150.00")]).on("FROM booking.pricing_policy p", limit)
    await cancel_adjust.on_confirmed(again, ADMIN, ROW_B)  # type: ignore[arg-type]
    assert not again.sql(INSERT)  # recorded once
    more = _conn(_cancellation(), [A, B | {"dmc_fee": D("210.00")}], [_adjustment("0", "150.00")])
    more.on("FROM booking.pricing_policy p", limit)
    assert (await cancel_adjust.on_confirmed(more, ADMIN, ROW_B)).amount == D("210.00")  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_what_the_booking_cannot_carry_is_recorded_as_not_billed() -> None:
    conn = _conn(_cancellation(total_b2b_price=D("900.00")), [A, B], [])
    out = await cancel_adjust.on_confirmed(conn, ADMIN, ROW_B)  # type: ignore[arg-type]
    assert (out.amount, out.not_billed) == (D("36.00"), D("114.00"))
    assert cancel_adjust.text(out.out()) == (
        "Billed to the agency 36.00 USD, Not billed 114.00 USD (above the booking total)"
    )


@pytest.mark.asyncio
async def test_a_cancel_with_no_stored_rule_uses_the_one_in_force_on_the_cancel_day() -> None:
    conn = _conn(_cancellation(fee_rule=None), [A, B], [])
    assert (await cancel_adjust.on_confirmed(conn, ADMIN, ROW_B)).amount == D("150.00")  # type: ignore[arg-type]
    assert (CANCEL_DAY,) in conn.sql("FROM booking.pricing_policy p")


@pytest.mark.asyncio
async def test_a_lower_fee_approved_after_a_credit_never_credits_twice() -> None:
    """864 charged, 764 credited (100 left); then a waiver to 0: the agency owes 0, so 764 of the credit comes back."""
    line = _line(contract_fee=D("864.00"), passed_on=D("864.00"), dmc_fee=D("50.00"))
    k = _cancellation(fee_pct=D("2"), fee_amount=D("0.00"), override_approved_at=CONFIRM_DAY)
    conn = _conn(k, [line], [_adjustment("-764.00")])
    await cancel_adjust.on_fee_lowered(conn, ADMIN, "k-1")  # type: ignore[arg-type]
    [row] = conn.sql(INSERT)
    assert row[2:4] == (None, "fee_lowered") and row[8:10] == (D("-764.00"), D("764.00"))
    untouched = _conn(k, [line], [])
    await cancel_adjust.on_fee_lowered(untouched, ADMIN, "k-1")  # type: ignore[arg-type]
    assert not untouched.sql("booking.b2b_cancellation:") and not untouched.sql(
        INSERT
    )  # never adjusted: nothing to check


# ── what staff see ───────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_case_shows_the_charge_in_all_and_aa_net() -> None:
    conn = _conn(_cancellation(), [A, B], [_adjustment("150.00")])
    got = await cancel_adjust.case_view(conn, ADMIN, "c-1")  # type: ignore[arg-type]
    assert got is not None and got["complete"]
    assert got["charged"]["amount"] == "1014.00" and got["adjusted"]["amount"] == "150.00"
    assert got["supplier_fees"]["amount"] == "1014.00" and got["aa_net"]["amount"] == "0.00"
    open_line = B | {"status": "asked", "dmc_fee": None, "dmc_fee_currency": None}
    waiting = await cancel_adjust.case_view(_conn(_cancellation(), [A, open_line], []), ADMIN, "c-1")  # type: ignore[arg-type]
    assert waiting is not None and waiting["aa_net"] is None and not waiting["complete"]
    assert await cancel_adjust.case_view(conn, READER, "c-1") is None  # supplier fees need pricing.read


def test_the_alert_and_the_my_work_row_say_what_the_agency_was_billed() -> None:
    money = {"amount": "150.00", "currency": "USD"}
    after = {"reason": cancel_mismatch.REASON_DMC_ABOVE, "suppliers": ["Jade Hills Transport"], "gap": None,
             "dmc_fee": money, "billed": money}  # fmt: skip
    assert cancel_mismatch._reason_text(after) == (
        "150.00 USD · Jade Hills Transport · Billed to the agency 150.00 USD"
    )
    summary = cancel_mismatch._summary("TC-000901", after)
    assert "Billed to the agency 150.00 USD" in summary
    covered = cancel_mismatch._summary("TC-000901", after | {"billed": None})
    assert "already covers it" in covered
    assert "no exchange rate" in cancel_mismatch._summary("TC-000901", after | {"billed": None, "no_rate": True})


def test_the_dmc_line_shows_its_adjustment_only_with_pricing_read() -> None:
    row = {"id": "x-1", "ref": "SB-1", "source": "supplier_booking", "supplier": "Lotus Bay DMC", "told_via": "staff",
           "status": "confirmed", "fee_basis": "no_net", "contract_fee": None, "contract_fee_currency": None,
           "passed_on": D("0"), "currency": "USD", "dmc_fee": D("150"), "dmc_fee_currency": "USD", "confirmed_at": None,
           "confirmed_by": "a-1", "created_at": None, "adjusted": D("150")}  # fmt: skip
    assert supplier_cancels.row_out(row, ADMIN)["adjusted"] == {"amount": "150.00", "currency": "USD"}
    assert supplier_cancels.row_out(row, READER)["adjusted"] is None
    assert supplier_cancels.row_out(row | {"adjusted": None}, ADMIN)["adjusted"] is None


def test_the_cancellation_read_names_the_charge_in_all() -> None:
    row = {"id": "x1", "currency": "USD", "total_b2b_price": D("5000"), "fee_pct": D("0"), "fee_amount": D("864"),
           "refundable_amount": D("4136"), "fee_override_pct": None, "waive_reason": None, "override_by": None,
           "override_at": None, "override_approved_by": None, "override_approved_at": None, "entered_via": "api",
           "reason_code": "client_cancelled", "cancelled_at": None, "adjusted": D("150")}  # fmt: skip
    out = amendments.cancellation_out(row, READER)
    assert out["fee"]["amount"] == "864.00" and out["adjusted"]["amount"] == "150.00"
    assert out["charged"]["amount"] == "1014.00" and out["refundable"]["amount"] == "3986.00"
    plain = amendments.cancellation_out(row | {"adjusted": None}, READER)
    assert plain["adjusted"] is None and plain["charged"] == plain["fee"]


# ── the settlement line and the payout gate ──────────────────────────────────


@pytest.mark.parametrize(
    ("amount", "start"),
    [("150.00", "Cancellation fee adjustment"), ("-764.00", "Cancellation fee credit")],
    ids=["billed", "credited"],
)
def test_the_settlement_line_is_neutral(amount: str, start: str) -> None:
    row = {"adjustment_id": "adj-1", "amount": D(amount), "hold_id": "h-1", "proposal_ref": "AG-1",
           "trip_case_code": "TC-000901", "departure": date(2031, 5, 1)}  # fmt: skip
    line = drafts.adjustment_line(row)
    assert line["line_role"] == "cancellation_fee" and line["unit_price"] == D(amount)
    assert (line["source_hold_id"], line["source_cancel_adjustment_id"]) == ("h-1", "adj-1")
    assert line["description"].startswith(start) and "TC-000901" in line["description"]
    for word in ("supplier", "DMC", "net"):  # the agency reads it (DM-6.11)
        assert word not in line["description"]


def _inv(role: str, amount: str, status: str, adjustment: bool = False) -> dict[str, Any]:
    return {"hold_id": "h-1", "line_role": role, "amount": D(amount), "status": status, "number": None,
            "due_date": None, "adjustment": adjustment}  # fmt: skip


@pytest.mark.parametrize(
    ("lines", "fee", "settled"),
    [
        ([_inv("cancellation_fee", "864", "paid"), _inv("cancellation_fee", "150", "unbilled", True)], "1014", False),
        ([_inv("cancellation_fee", "864", "paid"), _inv("cancellation_fee", "150", "issued", True)], "1014", False),
        ([_inv("cancellation_fee", "864", "paid"), _inv("cancellation_fee", "150", "paid", True)], "1014", True),
        # an adjustment's line is not the fee line: the deposit must still cover the fee
        ([_inv("deposit", "500", "paid"), _inv("cancellation_fee", "150", "paid", True)], "1014", False),
        ([_inv("deposit", "864", "paid"), _inv("cancellation_fee", "150", "paid", True)], "1014", True),
        ([_inv("deposit", "864", "paid"), _inv("cancellation_fee", "-764", "draft", True)], "100", True),
    ],
    ids=["not-invoiced", "unpaid", "paid", "fee-open", "deposit-covers", "credit"],
)
def test_the_dmc_is_paid_once_the_agency_settled_the_adjustment(
    lines: list[dict[str, Any]], fee: str, settled: bool
) -> None:
    assert payout_gate.cancel_settled(lines, D(fee)) is settled
    gate = payout_gate.evaluate("full", [{"hold_id": "h-1", "trip_case_code": "TC-000901"}], lines, False,
                                {"h-1": D(fee)})  # fmt: skip
    assert gate.blocks is not settled
    if lines[-1]["status"] == payout_gate.UNBILLED:
        assert "not invoiced yet" in (gate.message or "")


# ── the supplier's answer on the Suppliers tab ───────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fee", "currency", "line", "confirmed"),
    [
        (D("40.00"), "EUR", {}, (D("40.00"), "EUR")),
        (None, None, {"dmc_fee_currency": "VND"}, (D("0"), "VND")),  # a correction: the DMC charges nothing
        (None, None, {"contract_fee_currency": "VND"}, (D("0"), "VND")),  # its first answer
        (None, None, {}, (D("0"), "USD")),  # no estimate either: the cancellation's currency
    ],
    ids=["typed", "cleared", "first-answer-none", "no-estimate"],
)
async def test_the_suppliers_tab_answer_confirms_the_line(
    monkeypatch: pytest.MonkeyPatch, fee: Decimal | None, currency: str | None, line: dict[str, Any], confirmed: tuple
) -> None:
    got: list[tuple[Any, ...]] = []

    async def _set(_conn: Any, _staff: Staff, row: Any, value: Decimal, own: str, *, via: str) -> None:
        got.append((row["id"], value, own, via))

    monkeypatch.setattr(supplier_cancels, "_set", _set)
    row = {"id": "r-1", "dmc_fee_currency": None, "contract_fee_currency": None, "currency": "USD"} | line
    conn = ScriptedConn().on("WHERE x.supplier_booking_id", row)
    await supplier_cancels.sync_from_booking(conn, ADMIN, "b-1", fee, currency)  # type: ignore[arg-type]
    assert got == [("r-1", *confirmed, "supplier_booking")]
    # A booking with no line of an agency cancellation: nothing.
    await supplier_cancels.sync_from_booking(ScriptedConn(), ADMIN, "b-2", fee, currency)  # type: ignore[arg-type]
    assert len(got) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fee", "answered", "synced"),
    [(D("40"), True, 1), (D("40"), False, 0), (None, True, 0)],
    ids=["the-supplier-said", "computed-from-the-contract", "not-known-yet"],
)
async def test_only_the_suppliers_own_fee_confirms_the_line_at_the_cancel(
    monkeypatch: pytest.MonkeyPatch, fee: Decimal | None, answered: bool, synced: int
) -> None:
    calls: list[tuple[Any, ...]] = []

    async def _sync(*args: Any) -> None:
        calls.append(args)

    monkeypatch.setattr(supplier_cancels, "sync_from_booking", _sync)
    row = flows.booking_row(status="confirmed", supplier_cancel_fee=None)
    conn = flows.write_conn(row, flows.case_row(channel="b2b"), live=0)
    await supplier_bookings.cancel(
        conn, ADMIN, flows.SB_ID, reason="Told the DMC", supplier_cancel_fee=fee,
        supplier_cancel_fee_currency=None if fee is None else "USD", fee_confirmed=answered,
    )  # fmt: skip
    assert len(calls) == synced and len(conn.sql(flows.SET_STATUS)) == 1
