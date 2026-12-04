"""AA-1359 (bk-083, Jira PR-33 rule R3): the pure parts of the final quote from the suppliers' confirmed nets.

- the net change of a request is shared over its lines by their priced net (by item count when it was priced at 0);
- a line keeps its own price-to-net ratio (same margin), rounded up like a quote line; a zero-net line takes the
  quote's margin and card fee on the change;
- the direction is lower, higher or unchanged; every direction applies at once (business owner decision D4b = C), so
  there is no acceptance threshold, no refusal and no Pricing > Policy parameter for it;
- a hold already at its final quote is priced again only from a supplier answer given after that final quote;
- the final hash is deterministic and differs from any other price;
- the hold answer's final quote carries each line's final and provisional price, never a net or a margin.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from app.b2b import final_quote as fq
from app.pricing import engine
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


def test_every_final_price_applies_and_no_policy_decides_it() -> None:
    """D4b = C: one status, no acceptance threshold, no accept / decline error."""
    assert fq.STATUSES == ("applied",)
    assert not any(key.startswith("final_quote") for key in PARAMS)
    assert not hasattr(fq, "refusal") and not hasattr(fq, "accept") and not hasattr(fq, "decline")


def test_final_hash_is_deterministic_and_price_sensitive() -> None:
    first = fq.final_hash("a" * 64, "USD", [("L1", D("550.00"))], D("550.00"))
    assert first == fq.final_hash("a" * 64, "USD", [("L1", D("550.00"))], D("550.00"))
    assert len(first) == 64 and first != "a" * 64
    assert first != fq.final_hash("a" * 64, "USD", [("L1", D("550.01"))], D("550.01"))
    assert first != fq.final_hash("b" * 64, "USD", [("L1", D("550.00"))], D("550.00"))


def test_the_staff_view_carries_both_totals() -> None:
    row = {"status": "applied", "direction": "higher", "currency": "USD",
           "provisional_total": D("500.00"), "final_total": D("550.00")}  # fmt: skip
    assert fq.staff_part(row) == {
        "status": "applied",
        "direction": "higher",
        "currency": "USD",
        "provisional_total": "500.00",
        "final_total": "550.00",
    }
    assert fq.staff_part(None) is None


HOLD = "00000000-0000-4000-8000-00000000a359"


@pytest.mark.asyncio
async def test_the_hold_answer_names_each_line_before_and_after() -> None:
    final = {
        "id": "f1", "hold_id": HOLD, "provisional_quote_id": "q-prov", "final_quote_id": "q-final", "currency": "USD",
        "provisional_total": D("700.00"), "final_total": D("760.00"), "direction": "higher", "status": "applied",
        "created_at": None, "final_hash": "d" * 64,
    }  # fmt: skip
    prices = {
        "q-final": [{"line_ref": "L1", "b2b_price": D("560.00")}, {"line_ref": "L2", "b2b_price": D("200.00")}],
        "q-prov": [{"line_ref": "L1", "b2b_price": D("500.00")}],  # L2 was not priced by the provisional quote
    }
    conn = (
        ScriptedConn()
        .on("FROM booking.b2b_final_quotes ff", final)
        .on("FROM booking.b2b_quote_lines WHERE quote_id", lambda quote_id: prices[quote_id])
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
    }  # fmt: skip
    assert "net" not in str(part) and "margin" not in str(part)


@pytest.mark.asyncio
async def test_no_final_quote_no_part() -> None:
    assert await fq.hold_part(ScriptedConn().on("FROM booking.b2b_final_quotes ff", None), HOLD) is None
