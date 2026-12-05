"""AA-1359 (bk-083, Jira PR-33 rule R3): the pure parts of the final quote from the suppliers' confirmed nets.

- the net change of a request is shared over its lines by their priced net (by item count when it was priced at 0);
- a line keeps its own price-to-net ratio (same margin), rounded up like a quote line; a zero-net line takes the
  quote's margin and card fee on the change;
- the direction is lower, higher or unchanged; every direction applies at once (business owner decision D4b = C), so
  there is no acceptance threshold and no refusal;
- the legal guard: a final quote made as the hold is placed holds at its total; after the hold, a rise above the Pricing
  > Policy value ``final_quote_free_cancel_increase_pct`` (administrator, seeded 8) over the total the agency held at
  gives a free cancel, never a rise at or below it, never a drop; no value in force is 503;
- a hold already at its final quote is priced again only from a supplier answer given after that final quote;
- the final hash is deterministic and differs from any other price;
- the hold answer's final quote carries each line's final and provisional price, never a net or a margin.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from app.b2b import final_quote as fq
from app.pricing import engine, policy_params
from app.pricing.policy_params import PARAMS
from tests.unit.fakes import ScriptedConn

USD = fq.QuoteBasis(currency="USD", rate=None, margin=D("0.20"), card_fee_pct=D("0"))
VND_RATE = engine.FxRate("VND", D("25000"), D("0"))
VND = fq.QuoteBasis(currency="VND", rate=VND_RATE, margin=D("0.20"), card_fee_pct=D("0"))


def test_a_request_change_is_shared_by_priced_net() -> None:
    items = [fq.Item(1, "r1", D("300")), fq.Item(2, "r1", D("100")), fq.Item(2, "r2", D("50"))]
    deltas = fq.line_deltas(items, {"r1": D("480"), "r2": D("50")})
    assert deltas == {1: D("60"), 2: D("20")}


def test_a_request_priced_at_zero_is_shared_by_item_count() -> None:
    items = [fq.Item(1, "r1", D("0")), fq.Item(3, "r1", D("0"))]
    assert fq.line_deltas(items, {"r1": D("40")}) == {1: D("20"), 3: D("20")}
    assert fq.request_ratios(items, {"r1": D("40")}) == {}


MADE = datetime(2026, 1, 10, 9, 0, tzinfo=UTC)


def test_a_provisional_quote_takes_every_answer() -> None:
    rows = [{"request_id": "r1", "answered_at": MADE}, {"request_id": "r2", "answered_at": MADE}]
    assert fq.answered_since(rows, None) == rows


def test_a_final_quote_takes_only_answers_given_after_it() -> None:
    """The answers a final quote already holds (same transaction or before) never price it again; a later one does."""
    before = {"request_id": "r1", "answered_at": MADE - timedelta(hours=2)}
    same = {"request_id": "r2", "answered_at": MADE}
    later = {"request_id": "r3", "answered_at": MADE + timedelta(seconds=1)}
    assert fq.answered_since([before, same, later], MADE) == [later]
    assert fq.answered_since([before, same], MADE) == []


def test_request_ratios_scale_parts_and_items() -> None:
    items = [fq.Item(1, "r1", D("300")), fq.Item(2, "r1", D("100"))]
    assert fq.request_ratios(items, {"r1": D("480")}) == {"r1": D("1.2")}


def test_a_line_keeps_its_price_to_net_ratio() -> None:
    price, net = fq.final_line_price(D("500.00"), D("400"), D("40"), D("0"), USD)
    assert price == D("550.00") and net == D("440.0000")


def test_a_line_price_is_rounded_up_like_a_quote_line() -> None:
    price, _ = fq.final_line_price(D("100.00"), D("80"), D("0.01"), D("0"), USD)
    assert price == D("100.02")  # 100.0125 rounded up to the cent, never down
    vnd, _ = fq.final_line_price(D("2500000.00"), D("80"), D("1"), D("0"), VND)
    assert vnd == D("2532000.00")  # 2531250 up to 1,000 VND


def test_an_unchanged_line_keeps_its_price() -> None:
    assert fq.final_line_price(D("123.45"), D("99"), D("0"), D("0.1"), USD) == (D("123.45"), D("99"))


def test_a_lower_net_lowers_the_price_and_never_below_zero() -> None:
    price, net = fq.final_line_price(D("500.00"), D("400"), D("-100"), D("0"), USD)
    assert price == D("375.00") and net == D("300.0000")
    gone, zero = fq.final_line_price(D("500.00"), D("400"), D("-900"), D("0"), USD)
    assert gone == D("0.00") and zero == D("0.0000")


def test_a_zero_net_line_takes_the_quote_margin_on_the_change() -> None:
    price, _ = fq.final_line_price(D("10.00"), D("0"), D("80"), D("0"), USD)
    assert price == D("110.00")  # 10 + 80 / (1 - 0.20)
    discounted, _ = fq.final_line_price(D("10.00"), D("0"), D("80"), D("0.10"), USD)
    assert discounted == D("100.00")  # the agency discount applies to the change too


@pytest.mark.parametrize(
    ("final", "expected"),
    [(D("90"), "lower"), (D("100"), "unchanged"), (D("100.01"), "higher")],
)
def test_direction(final: D, expected: str) -> None:
    assert fq.direction(D("100"), final) == expected


def test_every_final_price_applies_and_only_the_free_cancel_is_a_policy() -> None:
    """D4b = C: one status, no acceptance threshold, no accept / decline error; the legal guard's threshold is the only
    final quote parameter, approved by the administrator and read by this module."""
    assert fq.STATUSES == ("applied",)
    assert [key for key in PARAMS if key.startswith("final_quote")] == ["final_quote_free_cancel_increase_pct"]
    param = PARAMS["final_quote_free_cancel_increase_pct"]
    assert (param.group, param.used_by, param.unit, param.section) == ("admin", "app.b2b.final_quote", "%", "quotes")
    assert (param.minimum, param.maximum) == (D("0"), D("8"))
    assert "8 is the legal maximum" in param.help
    assert not hasattr(fq, "refusal") and not hasattr(fq, "accept") and not hasattr(fq, "decline")


@pytest.mark.parametrize(("value", "says"), [("8.5", "at most 8"), ("-1", "at least 0")])
def test_the_free_cancel_rise_never_goes_above_the_legal_maximum(value: str, says: str) -> None:
    """The administrator may lower the 8 % figure (counsel, per market), never raise it above the legal maximum."""
    with pytest.raises(policy_params.PolicyValueError, match=says):
        policy_params.normalise("final_quote_free_cancel_increase_pct", value)
    assert policy_params.normalise("final_quote_free_cancel_increase_pct", "8") is not None


@pytest.mark.parametrize(
    ("stage", "held", "final", "above", "expected"),
    [
        ("at_hold", D("100"), D("130"), None, ("at_hold", D("130"), None, None, False)),
        ("after_hold", D("100"), D("108"), D("8"), ("after_hold", D("100"), D("8.0000"), D("8"), False)),
        ("after_hold", D("100"), D("108.01"), D("8"), ("after_hold", D("100"), D("8.0100"), D("8"), True)),
        ("after_hold", D("300"), D("324.0001"), D("8"), ("after_hold", D("300"), D("8.0001"), D("8"), True)),
        ("after_hold", D("100"), D("90"), None, ("after_hold", D("100"), D("-10.0000"), None, False)),
        ("after_hold", D("100"), D("101"), D("0"), ("after_hold", D("100"), D("1.0000"), D("0"), True)),
        ("after_hold", D("0"), D("10"), D("8"), ("after_hold", D("0"), None, D("8"), True)),
    ],
)
def test_the_legal_guard(stage: str, held: D, final: D, above: D | None, expected: tuple) -> None:
    guard = fq.legal_guard(stage, held, final, above)
    assert (guard.stage, guard.held_total, guard.increase_pct, guard.above_pct, guard.free_cancel) == expected


def _guard_conn(carried: D | None) -> ScriptedConn:
    return ScriptedConn().on("SELECT held_total FROM booking.b2b_final_quotes", carried)


@pytest.mark.asyncio
async def test_the_guard_reads_the_policy_only_for_a_rise_after_the_hold() -> None:
    now = datetime(2026, 12, 5, 9, tzinfo=UTC)
    hold = {"id": HOLD}
    at_hold = _guard_conn(None)
    guard = await fq._guard(at_hold, hold, fq.AT_HOLD, D("500"), D("600"), now)
    assert (guard.stage, guard.held_total, guard.free_cancel) == ("at_hold", D("600"), False)
    assert not at_hold.sql("pricing_policy")
    first = await fq._guard(_guard_conn(None), hold, fq.AFTER_HOLD, D("500"), D("560"), now)  # +12 % over 500
    assert (first.held_total, first.increase_pct, first.above_pct, first.free_cancel) == (
        D("500"), D("12.0000"), D("8"), True)  # fmt: skip
    carried = await fq._guard(_guard_conn(D("540")), hold, fq.AFTER_HOLD, D("560"), D("580"), now)  # +7.41 % over 540
    assert (carried.held_total, carried.free_cancel) == (D("540"), False)
    drop = _guard_conn(None)
    lower = await fq._guard(drop, hold, fq.AFTER_HOLD, D("500"), D("450"), now)
    assert (lower.above_pct, lower.free_cancel) == (None, False) and not drop.sql("pricing_policy")


@pytest.mark.asyncio
async def test_no_policy_value_in_force_is_unavailable() -> None:
    conn = _guard_conn(None).on("FROM booking.pricing_policy p", [])
    with pytest.raises(fq.B2BError) as raised:
        await fq._guard(conn, {"id": HOLD}, fq.AFTER_HOLD, D("500"), D("600"), datetime(2026, 12, 5, tzinfo=UTC))
    assert raised.value.error == "unavailable" and "final_quote_free_cancel_increase_pct" in raised.value.message


def test_final_hash_is_deterministic_and_price_sensitive() -> None:
    first = fq.final_hash("a" * 64, "USD", [("L1", D("550.00"))], D("550.00"))
    assert first == fq.final_hash("a" * 64, "USD", [("L1", D("550.00"))], D("550.00"))
    assert len(first) == 64 and first != "a" * 64
    assert first != fq.final_hash("a" * 64, "USD", [("L1", D("550.01"))], D("550.01"))
    assert first != fq.final_hash("b" * 64, "USD", [("L1", D("550.00"))], D("550.00"))


def test_the_staff_view_carries_both_totals() -> None:
    row = {"status": "applied", "direction": "higher", "currency": "USD",
           "provisional_total": D("500.00"), "final_total": D("550.00"), "hold_free_cancel": True}  # fmt: skip
    assert fq.staff_part(row) == {
        "status": "applied",
        "direction": "higher",
        "currency": "USD",
        "provisional_total": "500.00",
        "final_total": "550.00",
        "free_cancel": True,
    }
    assert fq.staff_part(None) is None


HOLD = "00000000-0000-4000-8000-00000000a359"


@pytest.mark.asyncio
async def test_the_hold_answer_names_each_line_before_and_after() -> None:
    final = {
        "id": "f1", "hold_id": HOLD, "provisional_quote_id": "q-prov", "final_quote_id": "q-final", "currency": "USD",
        "provisional_total": D("700.00"), "final_total": D("760.00"), "direction": "higher", "status": "applied",
        "created_at": None, "final_hash": "d" * 64, "stage": "after_hold", "held_total": D("700.00"),
        "increase_pct": D("8.5715"), "free_cancel_above_pct": D("8.0000"), "free_cancel": True,
        "hold_free_cancel": True,
    }  # fmt: skip
    granted = {"id": "f1", "free_cancel_above_pct": D("8.0000")}
    prices = {
        "q-final": [{"line_ref": "L1", "b2b_price": D("560.00")}, {"line_ref": "L2", "b2b_price": D("200.00")}],
        "q-prov": [{"line_ref": "L1", "b2b_price": D("500.00")}],  # L2 was not priced by the provisional quote
    }
    conn = (
        ScriptedConn()
        .on("FROM booking.b2b_final_quotes ff", final)
        .on("FROM booking.b2b_quote_lines WHERE quote_id", lambda quote_id: prices[quote_id])
        .on("WHERE hold_id = $1::uuid AND free_cancel", granted)
    )
    part = await fq.hold_part(conn, HOLD)
    assert part == {
        "status": "applied",
        "direction": "higher",
        "provisional_quote_id": "q-prov",
        "quote_id": "q-final",
        "price_hash": "d" * 64,
        "provisional_total": {"amount": "700.00", "currency": "USD"},
        "total_b2b_price": {"amount": "760.00", "currency": "USD"},
        "lines": [
            {"line_ref": "L1", "b2b_price": {"amount": "560.00", "currency": "USD"},
             "provisional_b2b_price": {"amount": "500.00", "currency": "USD"}},
            {"line_ref": "L2", "b2b_price": {"amount": "200.00", "currency": "USD"}},
        ],
        "stage": "after_hold",
        "held_total": {"amount": "700.00", "currency": "USD"},
        "increase_pct": "8.5715",
        "free_cancel": True,
        "free_cancel_above_pct": "8",
    }  # fmt: skip
    assert "net" not in str(part) and "margin" not in str(part)


@pytest.mark.asyncio
async def test_no_final_quote_no_part() -> None:
    assert await fq.hold_part(ScriptedConn().on("FROM booking.b2b_final_quotes ff", None), HOLD) is None
