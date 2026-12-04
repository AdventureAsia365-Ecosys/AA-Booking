"""AA-1359 (bk-083, Jira PR-33 rule R3): the pure parts of the final quote from the suppliers' confirmed nets.

- the net change of a request is shared over its lines by their priced net (by item count when it was priced at 0);
- a line keeps its own price-to-net ratio (same margin), rounded up like a quote line; a zero-net line takes the
  quote's margin and card fee on the change;
- lower or equal applies, a rise waits for the agency unless it is within the policy percentage;
- the final hash is deterministic and differs from any other price;
- the policy value is a Pricing > Policy parameter (section quotes, pricing group) with its guide in both languages.
"""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from app.b2b import final_quote as fq
from app.b2b.errors import B2BError
from app.pricing import engine
from app.pricing.policy_guides import GUIDES
from app.pricing.policy_params import PARAMS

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
    ("final", "pct", "expected"),
    [
        (D("90"), D("0"), ("lower", "applied")),
        (D("100"), D("0"), ("lower", "applied")),
        (D("100.01"), D("0"), ("higher", "awaiting_acceptance")),
        (D("105"), D("5"), ("higher", "applied")),
        (D("105.01"), D("5"), ("higher", "awaiting_acceptance")),
    ],
)
def test_judge(final: D, pct: D, expected: tuple[str, str]) -> None:
    assert fq.judge(D("100"), final, pct) == expected


def test_a_rise_from_zero_always_waits() -> None:
    assert fq.judge(D("0"), D("1"), D("100")) == ("higher", "awaiting_acceptance")


def test_final_hash_is_deterministic_and_price_sensitive() -> None:
    first = fq.final_hash("a" * 64, "USD", [("L1", D("550.00"))], D("550.00"))
    assert first == fq.final_hash("a" * 64, "USD", [("L1", D("550.00"))], D("550.00"))
    assert len(first) == 64 and first != "a" * 64
    assert first != fq.final_hash("a" * 64, "USD", [("L1", D("550.01"))], D("550.01"))
    assert first != fq.final_hash("b" * 64, "USD", [("L1", D("550.00"))], D("550.00"))


def test_the_refusal_names_the_final_hash() -> None:
    row = {"final_total": D("550.00"), "provisional_total": D("500.00"), "currency": "USD", "final_hash": "c" * 64}
    exc = fq.refusal(row)
    assert isinstance(exc, B2BError) and exc.status_code == 409
    assert exc.body()["error"] == "final_quote_not_accepted" and exc.body()["price_hash"] == "c" * 64


def test_the_staff_view_carries_both_totals() -> None:
    row = {"status": "awaiting_acceptance", "direction": "higher", "currency": "USD",
           "provisional_total": D("500.00"), "final_total": D("550.00")}  # fmt: skip
    assert fq.staff_part(row) == {
        "status": "awaiting_acceptance",
        "direction": "higher",
        "currency": "USD",
        "provisional_total": "500.00",
        "final_total": "550.00",
    }
    assert fq.staff_part(None) is None


def test_the_accept_percentage_is_a_policy_parameter() -> None:
    param = PARAMS[fq.ACCEPT_INCREASE_PCT]
    assert (param.section, param.group, param.type, param.unit) == ("quotes", "pricing", "decimal", "%")
    assert param.used_by == "app.b2b.final_quote" and (param.minimum, param.maximum) == (D("0"), D("100"))
    assert set(GUIDES[fq.ACCEPT_INCREASE_PCT]) == {"en", "vi"}
