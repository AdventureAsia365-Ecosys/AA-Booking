"""AA-1355 (S308; Jira PR-35 item 1, root ADR 0024 Note S308) without a database: AA sells FIT only and runs a tour
for any party, one traveller included (end to end on PostgreSQL: tests/integration/test_aa1355_one_traveller.py and
the add-on part of tests/integration/test_aa1151_addons_api.py).

- the rate choice (``app.supply.rates.rates_in_force_many``): a party below every band of an ask's rates is chosen
  again for the smallest band's first party and the rate says so (``min_party``); a gap between bands, a party above
  the largest band or an ask without a party is never this rule;
- a hand price list version (``app.b2b.hand_price.pick``): a party below every row of the date takes the smallest
  band's row (currency order kept), noted by ``line_cost``; a gap still finds nothing;
- an add-on offer's ``min_pax`` is never a refusal (``app.supply.addon_rules``);
- the staff note (``app.b2b.party_note``): the largest minimum, every basis once, read back from storage;
- a new desk or supplier booking decline never uses ``minimum_not_met`` (kept readable for older lines)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D
from typing import Any

import pytest

from app.auth.staff import Staff
from app.b2b import desk, hand_price, party_note
from app.b2b.components import LineAsk
from app.errors import Invalid
from app.ops import supplier_bookings
from app.supply import rates
from app.supply.rates import RateAsk
from tests.unit.fakes import LOWEST_BAND_FRAGMENT, ScriptedConn

DAY = date(2031, 3, 3)
SERVICE = "5e000000-0000-4000-8000-000000001355"
PLAN = "7e000000-0000-4000-8000-000000001355"
HOLD = "4e000000-0000-4000-8000-000000001355"


def _rate(pax_min: int) -> dict[str, Any]:
    return {"n": 1, "id": f"r-{pax_min}", "unit": "person", "net_amount": "90.00", "currency": "USD", "season": None,
            "contract_id": "k-1", "age_max": None, "supplier_id": "sup-1", "meal_plan": None}  # fmt: skip


def _conn(lowest: int | None, *, smallest_band: int = 2) -> ScriptedConn:
    """Rates of one service whose bands start at ``smallest_band``: an ask finds a rate only for a party it holds."""

    def answer(*args: Any) -> list[dict[str, Any]]:
        pax = list(args[3])
        return [{**_rate(smallest_band), "n": n} for n, p in enumerate(pax, start=1) if p >= smallest_band]

    conn = ScriptedConn().on("WITH ORDINALITY", answer)
    return conn.on(LOWEST_BAND_FRAGMENT, lambda *args: [{"n": n, "lowest": lowest} for n in range(1, len(args[0]) + 1)])


@pytest.mark.asyncio
async def test_one_traveller_takes_the_smallest_band_and_says_so() -> None:
    conn = _conn(lowest=2)
    [found] = await rates.rates_in_force_many(conn, [RateAsk(None, SERVICE, DAY, 1)])
    assert found is not None and found["id"] == "r-2" and found["min_party"] == 2
    first, again = conn.sql("WITH ORDINALITY")
    assert list(first[3]) == [1] and list(again[3]) == [2]  # asked again for the band's first party
    assert len(conn.lowest_calls) == 1


@pytest.mark.asyncio
async def test_a_party_the_bands_hold_never_reads_the_smallest_band() -> None:
    conn = _conn(lowest=2)
    [found] = await rates.rates_in_force_many(conn, [RateAsk(None, SERVICE, DAY, 3)])
    assert found is not None and "min_party" not in found and conn.lowest_calls == []


@pytest.mark.asyncio
async def test_a_gap_or_an_ask_without_a_party_is_not_the_rule() -> None:
    # The smallest band starts at or below the party (a gap between bands, or a party above the largest): no rate.
    conn = _conn(lowest=1, smallest_band=5)
    assert await rates.rates_in_force_many(conn, [RateAsk(None, SERVICE, DAY, 3)]) == [None]
    assert len(conn.sql("WITH ORDINALITY")) == 1  # never asked again
    # No rate at all for the service: nothing to fall back on.
    assert await rates.rates_in_force_many(_conn(lowest=None, smallest_band=99), [RateAsk(None, SERVICE, DAY, 1)]) == [
        None
    ]
    # An ask without a party (any band) is never asked again.
    none = ScriptedConn().on("WITH ORDINALITY", [])
    assert await rates.rates_in_force_many(none, [RateAsk(None, SERVICE, DAY, None)]) == [None]
    assert none.lowest_calls == []


def _hand(pax_min: int, pax_max: int | None, currency: str = "USD") -> hand_price.HandRow:
    return hand_price.HandRow(PLAN, "v-1", False, date(2031, 1, 1), date(2031, 12, 31), pax_min, pax_max, currency,
                              D("500.00"), single_supplement_amount=D("120.00"))  # fmt: skip


def test_a_hand_version_from_two_prices_one_traveller_from_its_smallest_band() -> None:
    two, five, eur = _hand(2, 4), _hand(5, None), _hand(2, 4, "EUR")
    assert hand_price.pick([five, two, eur], DAY, 1, "USD") is two
    assert hand_price.pick([five, two, eur], DAY, 1, "EUR") is eur  # the currency order still applies
    assert hand_price.pick([two, five], DAY, 3, "USD") is two  # a party the bands hold: unchanged
    assert hand_price.pick([_hand(1, 1), five], DAY, 3, "USD") is None  # a gap: still 409 price_not_published
    assert hand_price.pick([two], date(2032, 1, 1), 1, "USD") is None  # no row on the date
    solo = LineAsk("L1", f"tp:{PLAN}", DAY, None, 1, 0, 0)
    assert hand_price.singles(solo) == 1  # the traveller alone in a room pays the version's single supplement
    assert hand_price.line_cost(two, solo).party == {
        "code": "below_supplier_min_party", "min_party": 2, "basis": ["price_version"]
    }  # fmt: skip
    assert hand_price.line_cost(two, LineAsk("L1", f"tp:{PLAN}", DAY, None, 2, 0, 0)).party is None


def test_the_note_keeps_the_largest_minimum_and_every_basis() -> None:
    note = party_note.add(None, 2, party_note.RATE_BAND)
    assert party_note.add(note, None, party_note.ADDON_OFFER) == note
    both = party_note.merge(party_note.merge(note, 4, party_note.ADDON_OFFER), 3, party_note.RATE_BAND)
    assert both == {"code": "below_supplier_min_party", "min_party": 4, "basis": ["rate_band", "addon_offer"]}
    assert party_note.of_rate(None, {"id": "r"}) is None
    assert party_note.of_rate(None, {"id": "r", "min_party": 2}) == note
    assert party_note.stored('{"code": "below_supplier_min_party", "min_party": 4, "basis": ["rate_band"]}') == {
        "min_party": 4, "basis": ["rate_band"]
    }  # fmt: skip
    assert party_note.stored(None) is None and party_note.stored({"code": "other"}) is None


@pytest.mark.asyncio
async def test_a_new_decline_never_says_the_group_minimum_was_not_met() -> None:
    staff = Staff("u-1", None, "Sales One", "sales", True, "reviewer")
    assert "minimum_not_met" in desk.DECLINE_CODES and "minimum_not_met" not in desk.NEW_DECLINE_CODES  # history kept
    with pytest.raises(Invalid) as exc:
        await supplier_bookings.decline(ScriptedConn(), staff, "00000000-0000-4000-8000-0000000b1355",
                                        decline_code="minimum_not_met")  # fmt: skip
    assert exc.value.code == "invalid_decline_code"
    with pytest.raises(Invalid) as exc:
        await desk.answer_line(ScriptedConn(), staff, HOLD, "L1", accept=False, decline_code="minimum_not_met")
    assert exc.value.code == "invalid_decline_code"
