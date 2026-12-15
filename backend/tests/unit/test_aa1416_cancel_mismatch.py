"""AA-1416 — an agency cancel passes the DMC fees on (tech lead S312): the fee rule (both options, never below zero for
AA, capped at the booking total), each DMC fee in the agency's currency (rounded up), the contract-mismatch alert (when
it is written, what it holds, that it never raises into the cancel), the DMC confirmation check, the watch tile
(audit.read, watch band, in the cross-app registry) and its window. On PostgreSQL through the cancel route:
tests/integration/test_aa1416_agency_cancel.py."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import asyncpg
import pytest

from app import audit, my_work
from app import my_work_open_items as open_items
from app import workqueue as wq
from app.auth.staff import Staff
from app.b2b import cancel_charge, cancel_costs, cancel_mismatch, supplier_cancels
from app.b2b.cancel_charge import Charge, Line
from app.errors import Forbidden, Invalid, Unavailable
from app.notifications import service as notifications
from app.pricing import policy_params, policy_values
from app.supply import contract_terms
from tests.unit.fakes import ScriptedConn

D = Decimal
ADMIN = Staff("a-1", None, "Admin", "admin", True, "admin")
SALES = Staff("u-1", None, "Sales One", "sales", True, "reviewer")
FINANCE = Staff("u-7", None, "Money", "finance", True, "reviewer")
TODAY = date(2031, 4, 1)
TIERS = contract_terms.Terms(cancellation_tiers=cancel_costs.cancellation.parse_tiers(
    [{"min_days": 30, "fee_pct": 0}, {"min_days": 14, "fee_pct": 40}, {"min_days": 0, "fee_pct": 100}]
))  # fmt: skip


def _exposure(**over: Any) -> cancel_costs.Exposure:
    base = {
        "source": cancel_costs.SOURCE_BOOKING,
        "id": "sb-1",
        "ref": "SB-000901",
        "status": "confirmed",
        "supplier": "Lotus Bay DMC",
        "service_date": date(2031, 4, 21),  # 20 days before: the 14-day tier, 40 %
        "net": D("100.00"),
        "currency": "USD",
        "terms": TIERS,
        "supplier_id": "s-1",
    }
    return cancel_costs.Exposure(**(base | over))


def _line(passed: str | None, **over: Any) -> Line:
    fee = cancel_costs.supplier_fee(_exposure(**over), TODAY)
    return Line(fee, None if passed is None else D(passed))


def _charge(lines: tuple[Line, ...], *, fee: str, policy: str = "10.00", gap: str = "0") -> Charge:
    total = sum((x.passed_on for x in lines if x.passed_on is not None), start=D("0"))
    return Charge(policy_fee=D(policy), supplier_total=total, fee=D(fee), gap=D(gap), currency="USD",
                  rule=cancel_charge.RULE_MAX if total else None, lines=lines)  # fmt: skip


# ── the rule ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("rule", "policy", "suppliers", "total", "fee", "gap"),
    [
        (cancel_charge.RULE_MAX, "25.00", "64.00", "500.00", "64.00", "0"),  # the DMC fees are higher: passed on
        (cancel_charge.RULE_MAX, "125.00", "64.00", "500.00", "125.00", "0"),  # the agency's own fee covers them
        (cancel_charge.RULE_PLUS, "25.00", "64.00", "500.00", "89.00", "0"),  # DMC fees + AA's own fee
        (cancel_charge.RULE_MAX, "25.00", "640.00", "500.00", "500.00", "140.00"),  # capped: a contract gap
        (cancel_charge.RULE_PLUS, "25.00", "490.00", "500.00", "500.00", "0"),  # capped, the DMC fees all carried
        (None, "25.00", "0", "500.00", "25.00", "0"),  # no DMC fee: the schedule fee, the rule unread
    ],
    ids=["max-dmc", "max-policy", "plus", "max-capped", "plus-capped", "no-dmc-fee"],
)
def test_the_agency_fee_covers_the_dmc_fees(
    rule: str | None, policy: str, suppliers: str, total: str, fee: str, gap: str
) -> None:
    got = cancel_charge.apply_rule(rule, D(policy), D(suppliers), D(total))
    assert got == (D(fee), D(gap))
    # AA's net on the case (agency fee less the DMC fees) is never below zero unless the total cannot carry them.
    assert got[0] - D(suppliers) + got[1] >= 0


def test_an_unknown_rule_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown cancellation fee rule"):
        cancel_charge.apply_rule("aa_pays", D("1"), D("2"), D("10"))


def test_the_rule_is_an_admin_setting_with_both_options() -> None:
    param = policy_params.PARAMS[cancel_charge.RULE_KEY]
    assert (param.type, param.group, param.section) == ("code", "finance", "payments")
    assert param.choices == ("max_policy_or_supplier", "supplier_plus_policy")
    assert param.used_by == "app.b2b.cancel_charge"


@pytest.mark.parametrize(
    ("over", "currency", "quote_rate", "rates", "want"),
    [
        ({}, "USD", None, {}, "40.00"),  # same currency
        ({"net": D("1000000"), "currency": "VND"}, "VND", D("25000"), {}, "400000"),  # whole VND
        ({"net": D("1000000"), "currency": "VND", "fx_rate_per_usd": D("25000")}, "USD", None, {}, "16.00"),
        ({"net": D("100"), "currency": "EUR"}, "USD", None, {"EUR": D("0.9")}, "44.45"),  # 44.444… rounded up
        ({"net": D("100"), "currency": "EUR"}, "USD", None, {}, None),  # no rate: not passed on
        ({"net": D("100"), "currency": "USD"}, "AUD", D("1.5"), {}, "60.00"),  # USD fee to an AUD quote
        ({"net": D("100"), "currency": "USD"}, "AUD", None, {}, None),  # no quote rate
        ({"status": "requested"}, "USD", None, {}, "0"),  # never confirmed: nothing
        ({"status": "requested", "net": None, "currency": None}, "USD", None, {}, "0"),  # no net nor currency yet
        ({"terms": contract_terms.EMPTY}, "USD", None, {}, None),  # no tiers on the contract
    ],
    ids=[
        "same",
        "vnd",
        "own-rate",
        "round-up",
        "no-rate",
        "usd-to-aud",
        "no-quote-rate",
        "requested",
        "requested-no-net",
        "no-tiers",
    ],
)
def test_each_dmc_fee_in_the_agency_currency(
    over: dict[str, Any], currency: str, quote_rate: Decimal | None, rates: dict[str, Decimal], want: str | None
) -> None:
    item = cancel_costs.supplier_fee(_exposure(**over), TODAY)
    got = cancel_charge.passed_on(item, currency, quote_rate, rates)
    assert got == (None if want is None else D(want))


def test_a_requested_booking_with_no_net_is_no_mismatch() -> None:
    fee = cancel_costs.supplier_fee(_exposure(status="requested", net=None, currency=None), TODAY)
    line = Line(fee, cancel_charge.passed_on(fee, "USD", None, {}))
    assert (line.passed_on, line.basis) == (D("0"), cancel_costs.BASIS_NOT_CONFIRMED)
    assert not _charge((line,), fee="10.00").mismatch


def test_a_line_with_a_fee_but_no_rate_says_so() -> None:
    fee = cancel_costs.supplier_fee(_exposure(net=D("100"), currency="EUR"), TODAY)
    assert Line(fee, None).basis == cancel_charge.BASIS_NO_RATE
    assert Line(cancel_costs.supplier_fee(_exposure(terms=contract_terms.EMPTY), TODAY), None).basis == "no_tiers"


@pytest.mark.asyncio
async def test_compute_reads_the_rule_only_when_a_dmc_fee_is_passed_on(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _two(*_a: Any) -> list[cancel_costs.Exposure]:
        return [_exposure(), _exposure(id="sb-2", ref="SB-000902", supplier="Jade Hills Transport", supplier_id="s-2",
                                       net=D("60.00"))]  # fmt: skip

    monkeypatch.setattr(cancel_costs, "exposures", _two)
    got = await cancel_charge.compute(ScriptedConn(), case_id="c-1", quote_id="q-1", currency="USD", quote_rate=D("1"),
                                      total=D("500.00"), policy_fee=D("25.00"), today=TODAY)  # fmt: skip
    # 40 % of 100 + 40 % of 60 = 64 passed on; the seeded rule takes the higher of 25 and 64.
    assert (got.supplier_total, got.fee, got.gap) == (D("64.00"), D("64.00"), D("0"))
    assert got.rule == "max_policy_or_supplier"
    assert not got.mismatch and [x.passed_on for x in got.lines] == [D("40.00"), D("24.00")]

    async def _none(*_a: Any) -> list[cancel_costs.Exposure]:
        return []

    monkeypatch.setattr(cancel_costs, "exposures", _none)
    conn = ScriptedConn()
    none = await cancel_charge.compute(conn, case_id="c-1", quote_id="q-1", currency="USD", quote_rate=None,
                                       total=D("500.00"), policy_fee=D("25.00"), today=TODAY)  # fmt: skip
    assert (none.fee, none.rule, none.lines) == (D("25.00"), None, ())
    assert not conn.sql("FROM booking.pricing_policy p")  # the rule is not read


@pytest.mark.asyncio
async def test_no_rule_in_force_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _one(*_a: Any) -> list[cancel_costs.Exposure]:
        return [_exposure()]

    async def _load(_conn: Any, on: date) -> policy_values.Policy:
        return policy_values.Policy(on=on, values={}, versions={})

    monkeypatch.setattr(cancel_costs, "exposures", _one)
    monkeypatch.setattr(policy_values, "load", _load)
    with pytest.raises(cancel_charge.B2BError) as caught:
        await cancel_charge.compute(ScriptedConn(), case_id="c-1", quote_id="q-1", currency="USD", quote_rate=None,
                                    total=D("500.00"), policy_fee=D("25.00"), today=TODAY)  # fmt: skip
    assert caught.value.error == "unavailable"


# ── the contract mismatch at the cancel ──────────────────────────────────────


def test_no_alert_when_every_dmc_fee_was_passed_on() -> None:
    assert cancel_mismatch.reason_of(_charge((_line("40.00"),), fee="40.00")) is None
    assert cancel_mismatch.reason_of(None) is None


def test_an_unknown_dmc_fee_is_a_mismatch_naming_the_supplier() -> None:
    charge = _charge((_line("40.00"), _line(None, ref="SB-2", supplier="Jade Hills Transport",
                                            terms=contract_terms.EMPTY)), fee="40.00")  # fmt: skip
    assert charge.mismatch and cancel_mismatch.reason_of(charge) == cancel_mismatch.REASON_UNKNOWN
    after = cancel_mismatch.after_of(charge, cancel_mismatch.REASON_UNKNOWN)
    assert after["suppliers"] == ["Jade Hills Transport"] and after["gap"] is None
    assert [x["basis"] for x in after["lines"]] == ["contract_tiers", "no_tiers"]
    assert "aa_loses" not in after and "aa_net_usd" not in after  # never an AA cost
    assert "auto_rule" not in after  # never a rule decision (the bk-097 CHECK would refuse it)


def test_dmc_fees_above_the_total_are_a_gap() -> None:
    charge = _charge((_line("640.00"),), fee="500.00", gap="140.00")
    assert cancel_mismatch.reason_of(charge) == cancel_mismatch.REASON_ABOVE_TOTAL
    after = cancel_mismatch.after_of(charge, cancel_mismatch.REASON_ABOVE_TOTAL)
    assert after["gap"] == {"amount": "140.00", "currency": "USD"} and after["suppliers"] == ["Lotus Bay DMC"]


class _Tx:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_a: Any) -> bool:
        return False


class _Conn(ScriptedConn):
    def transaction(self, **_kw: Any) -> _Tx:  # type: ignore[override]
        return _Tx()


@pytest.mark.asyncio
async def test_a_mismatch_writes_one_audit_row_and_one_notification(monkeypatch: pytest.MonkeyPatch) -> None:
    written: list[tuple[str, dict[str, Any]]] = []

    async def _record(_c: Any, **kw: Any) -> None:
        written.append(("audit", kw))

    async def _notify(_c: Any, **kw: Any) -> None:
        written.append(("notify", kw))

    monkeypatch.setattr(audit, "record", _record)
    monkeypatch.setattr(notifications, "notify_staff", _notify)
    charge = _charge((_line("640.00"),), fee="500.00", gap="140.00")
    got = await cancel_mismatch.record_at_cancel(_Conn(), case_id="c-1", case_code="TC-000123", charge=charge)
    assert got == cancel_mismatch.REASON_ABOVE_TOTAL
    [(kind_a, row), (kind_n, note)] = written
    assert kind_a == "audit" and row["action"] == "b2b_cancellation.contract_mismatch"
    assert (row["actor_type"], row["actor_ref"], row["entity_label"]) == ("system", "system:cancel_charge", "TC-000123")
    assert "AA pays" not in row["summary"] and "loss" not in row["summary"].lower()
    assert kind_n == "notify" and note["type"] == "cancel_cost.contract_mismatch" and "recipient_ref" not in note
    assert "TC-000123" in note["title"] and "terms" in note["message"]


@pytest.mark.asyncio
async def test_no_mismatch_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _boom(*_a: Any, **_k: Any) -> None:
        raise AssertionError("nothing may be written")

    monkeypatch.setattr(audit, "record", _boom)
    monkeypatch.setattr(notifications, "notify_staff", _boom)
    charge = _charge((_line("40.00"),), fee="40.00")
    assert await cancel_mismatch.record_at_cancel(_Conn(), case_id="c-1", case_code="TC-1", charge=charge) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [asyncpg.DataError, asyncpg.InterfaceError, Unavailable, ArithmeticError, KeyError],
    ids=["db", "conn", "unavailable", "math", "key"],
)
async def test_a_failing_alert_never_raises_into_the_cancel(monkeypatch: pytest.MonkeyPatch, error: type) -> None:
    async def _broken(*_a: Any, **_k: Any) -> None:
        raise error("planted")

    monkeypatch.setattr(audit, "record", _broken)
    charge = _charge((_line(None, terms=contract_terms.EMPTY),), fee="10.00")
    assert await cancel_mismatch.record_at_cancel(_Conn(), case_id="c-1", case_code="TC-1", charge=charge) is None


# ── the DMC's confirmation ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("row", "fee", "currency", "mismatch"),
    [
        ({"contract_fee": D("40.00"), "contract_fee_currency": "USD"}, "40.00", "USD", False),
        ({"contract_fee": D("40.00"), "contract_fee_currency": "USD"}, "25.00", "USD", False),  # the DMC waives some
        ({"contract_fee": D("40.00"), "contract_fee_currency": "USD"}, "55.00", "USD", True),  # above its contract
        ({"contract_fee": None, "contract_fee_currency": None}, "10.00", "USD", True),  # the contract gave none
        ({"contract_fee": D("40.00"), "contract_fee_currency": "USD"}, "40.00", "EUR", True),  # another currency
        ({"contract_fee": None, "contract_fee_currency": None}, "0", "USD", False),  # no fee at all
    ],
    ids=["same", "lower", "above", "unknown", "currency", "zero"],
)
def test_a_dmc_fee_above_its_contract_is_a_mismatch(
    row: dict[str, Any], fee: str, currency: str, mismatch: bool
) -> None:
    assert cancel_mismatch.dmc_gap(row, D(fee), currency) is mismatch


@pytest.mark.asyncio
async def test_only_ops_write_with_pricing_read_records_a_dmc_fee() -> None:
    for staff in (SALES, FINANCE, Staff("u-9", None, "Reader", "reviewer", True, "reviewer")):
        if staff.can("ops.write") and staff.can("pricing.read"):
            continue
        with pytest.raises(Forbidden):
            await supplier_cancels.confirm(ScriptedConn(), staff, case_id="c-1", request_id="r-1", fee=D("1"),
                                           currency="USD")  # fmt: skip


@pytest.mark.asyncio
@pytest.mark.parametrize(("fee", "currency"), [("-1", "USD"), ("1.234", "USD"), ("1", "US"), ("1", "U1D")],
                         ids=["negative", "decimals", "short", "digit"])  # fmt: skip
async def test_a_bad_fee_or_currency_is_refused(fee: str, currency: str) -> None:
    with pytest.raises(Invalid):
        await supplier_cancels.confirm(ScriptedConn(), ADMIN, case_id="c-1", request_id="r-1", fee=D(fee),
                                       currency=currency)  # fmt: skip


def test_fees_show_only_with_pricing_read() -> None:
    row = {"id": "x-1", "ref": "SB-1", "source": "supplier_booking", "supplier": "Lotus Bay DMC", "told_via": "staff",
           "status": "asked", "fee_basis": "contract_tiers", "contract_fee": D("40"), "contract_fee_currency": "USD",
           "passed_on": D("40"), "currency": "USD", "dmc_fee": None, "dmc_fee_currency": None, "confirmed_at": None,
           "confirmed_by": None, "created_at": None}  # fmt: skip
    assert supplier_cancels.row_out(row, ADMIN)["contract_fee"] == {"amount": "40.00", "currency": "USD"}
    hidden = supplier_cancels.row_out(row, Staff("u-9", None, "Reader", "reviewer", True, "reviewer"))
    assert hidden["contract_fee"] is None and hidden["passed_on"] is None and hidden["status"] == "asked"


# ── the watch tile ───────────────────────────────────────────────────────────

KEY = "cancellations_contract_mismatch"


@pytest.mark.parametrize(
    ("after", "text"),
    [
        ({"gap": {"amount": "140.00", "currency": "USD"}, "suppliers": ["Lotus Bay DMC"]},
         "140.00 USD · Lotus Bay DMC"),
        ({"gap": None, "suppliers": ["Lotus Bay DMC"]}, "? · Lotus Bay DMC"),
        ({"dmc_fee": {"amount": "55.00", "currency": "USD"}, "suppliers": ["Jade Hills Transport"]},
         "55.00 USD · Jade Hills Transport"),
        ({"gap": None, "suppliers": ["A1", "B2", "C3", "D4", "E5"]}, "? · A1, B2, C3 +2"),
    ],
    ids=["gap", "unknown", "dmc", "many"],
)  # fmt: skip
def test_the_today_line_is_the_gap_and_the_suppliers(after: dict[str, Any], text: str) -> None:
    assert cancel_mismatch._reason_text(after) == text


def test_the_tile_is_an_audit_read_watch_row_in_the_registry() -> None:
    tile = my_work.tile_of(KEY)
    assert tile is not None and tile.capability == "audit.read" and tile.filter == {"action": cancel_mismatch.ACTION}
    assert KEY in open_items.WATCH_TILES and "cancellations_aa_loss" not in open_items.WATCH_TILES
    assert wq.QUEUES[KEY] == ("watch", False) and "cancellations_aa_loss" not in wq.QUEUES
    assert KEY not in wq.LOCAL_ONLY
    assert my_work.ITEMS[KEY] is cancel_mismatch.items
    assert KEY in [t.key for t in my_work.tiles_for(ADMIN)]
    for staff in (SALES, FINANCE):
        assert KEY not in [t.key for t in my_work.tiles_for(staff)]


def test_the_notification_shows_only_to_audit_read_holders() -> None:
    assert notifications.FAMILY_CAPABILITY["cancel_cost"] == "audit.read"
    assert notifications.can_see_type(ADMIN, cancel_mismatch.NOTIFY_TYPE)
    assert not notifications.can_see_type(SALES, cancel_mismatch.NOTIFY_TYPE)
    assert not notifications.can_see_type(FINANCE, cancel_mismatch.NOTIFY_TYPE)
    # the desk's work row of the DMC cancellations is for every staff member (no money family)
    assert notifications.can_see_type(SALES, supplier_cancels.ASKED_TYPE)


@pytest.mark.parametrize(
    ("days", "start"), [(30, date(2026, 11, 2)), (1, date(2026, 12, 1)), (7, date(2026, 11, 25))], ids=["30", "1", "7"]
)
def test_the_window_includes_today(days: int, start: date) -> None:
    assert cancel_mismatch.window_start(date(2026, 12, 1), days) == start


@pytest.mark.asyncio
async def test_no_policy_value_is_not_available(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _load(_conn: Any, on: date) -> policy_values.Policy:
        return policy_values.Policy(on=on, values={}, versions={})

    async def _today(_conn: Any) -> date:
        return date(2026, 12, 1)

    monkeypatch.setattr(policy_values, "load", _load)
    monkeypatch.setattr(policy_values, "today_utc", _today)
    with pytest.raises(Unavailable):
        await cancel_mismatch.window_days(ScriptedConn())


def test_the_window_param_is_relabelled_an_admin_security_window() -> None:
    param = policy_params.PARAMS["cancellation_aa_loss_window_days"]
    assert (param.type, param.unit, param.group, param.section) == ("integer", "days", "admin", "security")
    assert (param.minimum, param.maximum) == (Decimal("1"), Decimal("365"))
    assert param.used_by == "app.b2b.cancel_mismatch"
    assert "AA pays" not in param.label and "mismatch" in param.label
