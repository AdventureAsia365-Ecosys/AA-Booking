"""AA-1189 D3 + D4 without a database (end to end on PostgreSQL: tests/integration/test_aa1189_hand_price_api.py).

D3, hand price versions as the agency price (``app.b2b.hand_price``, contract 1.9):
- the row of a line: its dates (inclusive at both ends) and pax band, the quote currency first, then USD;
- the price: adults, children (the row's child price, else the rule's child %), infants, travellers in single rooms,
  converted when the row is in another currency; then the agency discount and the line rounding of ``price_line``;
  no peak uplift, no early booking; the floor is the version price itself;
- a missing row: 409 ``price_not_published`` naming every such line;
- the price hash covers the version only when a line has one (a component-priced line hashes as before);
- the tariff lists a hand-priced tour from its version rows (``price_version_id``, ``provisional`` on request).
D4, the partner price switch: the business owner self-approves a tier discount or rate card only while both switches
are on; flagged in the approval row and the audit row. All names are invented."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from app.auth import self_approval
from app.b2b import agency_pricing, hand_price, quote_hash, quotes, tariff
from app.b2b.components import LineAsk, LineCost, RoomAsk
from app.b2b.errors import B2BError
from app.errors import Forbidden
from app.pricing import engine, seasons
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa1030_tariff import ON, PLAN_B, RULE, Conn, _basis, _row, wired  # noqa: F401
from tests.unit.test_aa1158_approval_rules import CHECKER, OWNER, owner_conn, switch_off

VERSION = "7e000000-0000-4000-8000-000000001189"
NO_TERMS = agency_pricing.NO_TERMS


def hrow(**over: Any) -> hand_price.HandRow:
    base: dict[str, Any] = {
        "plan_id": PLAN_B,
        "version_id": VERSION,
        "provisional": False,
        "valid_from": date(2027, 1, 1),
        "valid_to": date(2027, 3, 31),
        "pax_min": 2,
        "pax_max": 2,
        "currency": "USD",
        "amount": D("500.00"),
    }
    return hand_price.HandRow(**{**base, **over})


def ask(day: date = date(2027, 2, 1), adult: int = 2, child: int = 0, infant: int = 0, **kw: Any) -> LineAsk:
    return LineAsk("L1", f"tp:{PLAN_B}", day, None, adult, child, infant, **kw)


# ── Which row ───────────────────────────────────────────────────────────────


def test_a_row_holds_its_dates_inclusive_and_its_band() -> None:
    row = hrow(pax_min=2, pax_max=3)
    assert row.holds(date(2027, 1, 1), 2) and row.holds(date(2027, 3, 31), 3)  # both ends of the window
    assert not row.holds(date(2026, 12, 31), 2) and not row.holds(date(2027, 4, 1), 2)
    assert not row.holds(date(2027, 2, 1), 1) and not row.holds(date(2027, 2, 1), 4)
    assert hrow(pax_min=11, pax_max=None).holds(date(2027, 2, 1), 40)  # an open band


def test_the_quote_currency_wins_then_usd() -> None:
    usd, eur, gbp = hrow(), hrow(currency="EUR", amount=D("460")), hrow(currency="GBP", amount=D("400"))
    assert hand_price.pick([gbp, usd, eur], date(2027, 2, 1), 2, "EUR") is eur
    assert hand_price.pick([gbp, usd, eur], date(2027, 2, 1), 2, "SGD") is usd
    assert hand_price.pick([gbp], date(2027, 2, 1), 2, "SGD") is gbp
    assert hand_price.pick([usd], date(2027, 4, 1), 2, "USD") is None  # after the window


def test_singles_follow_the_rooms_else_an_odd_party() -> None:
    assert hand_price.singles(ask(adult=2)) == 0
    assert hand_price.singles(ask(adult=3)) == 1
    assert hand_price.singles(ask(adult=2, rooms=(RoomAsk("single", 2),))) == 2


@pytest.mark.asyncio
async def test_a_line_without_a_published_row_is_price_not_published() -> None:
    conn = ScriptedConn().on("FROM booking.trip_plan_prices r", [])
    with pytest.raises(B2BError) as err:
        await hand_price.resolve(conn, [(ask(), PLAN_B)], "USD", ON)
    assert err.value.error == "price_not_published" and err.value.status_code == 409
    assert err.value.extra == {"line_refs": ["L1"]}
    assert await hand_price.resolve(ScriptedConn(), [], "USD", ON) == {}  # no hand line: no read


def test_a_hand_priced_plan_not_for_sale_gets_the_component_plans_refusal() -> None:
    hand_price.require_sellable([(ask(), PLAN_B)], {PLAN_B: True})
    with pytest.raises(B2BError) as err:
        hand_price.require_sellable([(ask(), PLAN_B)], {PLAN_B: False})
    assert (err.value.error, err.value.status_code) == ("invalid", 422)
    assert err.value.message == "line L1: unknown or unsellable trip plan"  # components.price_lines' text


# ── The price ───────────────────────────────────────────────────────────────


def test_the_hand_price_is_the_agency_price_less_its_discount() -> None:
    lc = LineCost(kind="trip_plan")
    plain = quotes.price_line(_basis(NO_TERMS), lc, PLAN_B, pax=(2, 0, 0), hand=hrow())
    assert (plain.b2b_price, plain.discount, plain.net_usd, plain.note) == (D("1000.00"), D("0"), D("0"), None)
    gold = agency_pricing.AgencyTerms("gold", D("0.06"))
    assert quotes.price_line(_basis(gold), lc, PLAN_B, pax=(2, 0, 0), hand=hrow()).b2b_price == D("940.00")
    peak = seasons.SeasonDay("peak", stop_sale=False)
    assert quotes.price_line(_basis(NO_TERMS), lc, PLAN_B, pax=(2, 0, 0), hand=hrow(), season=peak).b2b_price == (
        D("1000.00")
    )  # the row is the season's price: no peak uplift
    floor = quotes.floor_price(_basis(gold), lc, PLAN_B, pax=(2, 0, 0), hand=hrow())
    assert floor == D("1000.00")  # the version price, before the agency discount


def test_children_infants_and_single_rooms() -> None:
    lc = LineCost(kind="trip_plan")
    priced = hrow(child_amount=D("300"), infant_amount=D("50"), single_supplement_amount=D("120"))
    line = quotes.price_line(_basis(NO_TERMS), lc, PLAN_B, pax=(2, 1, 1), hand=priced, singles=1)
    assert line.b2b_price == D("1470.00")  # 2 x 500 + 300 + 50 + 120
    rule = engine.PricingRule(engine.Channel.B2B, D("0.15"), D("0.10"), D("0"), D("0.03"))
    with_child_pct = quotes.PriceBasis(
        ON, "USD", type(RULE)(rule, RULE.valid_from, child_pct=D("0.5")), {}, _basis(NO_TERMS).fx, NO_TERMS
    )
    assert quotes.price_line(with_child_pct, lc, PLAN_B, pax=(2, 1, 0), hand=hrow()).b2b_price == D("1250.00")


def test_a_row_in_another_currency_is_converted_like_a_sell_price() -> None:
    eur = engine.FxRate("EUR", D("0.9"), D("0.02"))
    basis = _basis(NO_TERMS, "EUR", {"EUR": eur, "THB": engine.FxRate("THB", D("35"))})
    line = quotes.price_line(basis, LineCost(kind="trip_plan"), PLAN_B, pax=(2, 0, 0), hand=hrow(amount=D("350")))
    assert line.b2b_price == D("642.60")  # 700 USD x 0.9 x 1.02
    thb = hrow(currency="THB", amount=D("3500"))  # 7000 THB = 200 USD -> 183.60 EUR
    assert quotes.price_line(basis, LineCost(kind="trip_plan"), PLAN_B, pax=(2, 0, 0), hand=thb).b2b_price == (
        D("183.60")
    )


def test_the_hash_covers_the_version_only_when_a_line_has_one() -> None:
    base = {"line_ref": "L1", "component_id": "tp:x", "service_date": date(2027, 2, 1), "nights": None,
            "pax_adult": 2, "pax_child": 0, "pax_infant": 0, "rooms": [], "unit": "per_line",
            "availability": "on_request", "departure_id": None, "b2b_price": D("1000.00")}  # fmt: skip
    args = {"currency": "USD", "fx": _basis(NO_TERMS).fx, "rule": RULE, "margin": D("0.15"), "total": D("1000.00")}
    live = quote_hash.price_hash(lines=[base], **args)
    assert live == quote_hash.price_hash(lines=[{**base, "price_version_id": None, "provisional": False}], **args)
    pinned = quote_hash.price_hash(lines=[{**base, "price_version_id": VERSION, "provisional": False}], **args)
    provisional = quote_hash.price_hash(lines=[{**base, "price_version_id": VERSION, "provisional": True}], **args)
    assert len({live, pinned, provisional}) == 3
    assert quotes.price_hash is quote_hash.price_hash  # re-exported for the callers of app.b2b.quotes


# ── The tariff ──────────────────────────────────────────────────────────────


def _version_row(**over: Any) -> dict[str, Any]:
    row = {"plan_id": PLAN_B, "version_id": VERSION, "provisional": False, "valid_from": date(2026, 10, 1),
           "valid_to": date(2027, 3, 31), "pax_min": 2, "pax_max": 2, "currency": "USD", "amount": D("500.00"),
           "child_amount": None, "infant_amount": None, "single_supplement_amount": D("90.00"), "net_amount": None,
           "net_currency": None}  # fmt: skip
    return {**row, **over}


@pytest.mark.asyncio
async def test_the_tariff_lists_a_hand_priced_tour_from_its_version(wired: dict[str, Any]) -> None:  # noqa: F811
    wired["terms"] = agency_pricing.AgencyTerms("silver", D("0.03"))
    rows = [_row(PLAN_B, "tour-b", 2, 2, components=0, computed=False)]
    out = await tariff.build(Conn(rows, hand=[_version_row()]), partner_id="p", currency="USD", on=ON)
    [item] = out["items"]
    assert item["price"]["amount"] == "970.00" and item["price_per_person"]["amount"] == "485.00"
    assert item["single_supplement_per_person"]["amount"] == "87.30"  # 90 less 3 %
    assert (item["price_version_id"], item["provisional"], item["availability"]) == (VERSION, False, "available")
    assert out["unpriced"] == [] and wired["calls"] == 0  # no component cost read
    provisional = Conn(rows, hand=[_version_row(provisional=True)])
    [item] = (await tariff.build(provisional, partner_id="p", currency="USD", on=ON))["items"]
    assert (item["provisional"], item["availability"]) == (True, "on_request")


@pytest.mark.asyncio
async def test_a_hand_priced_tour_not_for_sale_is_not_in_the_tariff(wired: dict[str, Any]) -> None:  # noqa: F811
    rows = [_row(PLAN_B, "tour-b", 2, 2, components=0, computed=False)]
    conn = Conn(rows, hand=[_version_row()], unsellable={PLAN_B})
    out = await tariff.build(conn, partner_id="p", currency="USD", on=ON)
    assert out["items"] == [] and out["unpriced"][0]["reason"] == "the trip plan has no bookable components"


@pytest.mark.asyncio
async def test_a_tour_without_components_or_versions_stays_unpriced(wired: dict[str, Any]) -> None:  # noqa: F811
    rows = [_row(PLAN_B, "tour-b", 2, 2, components=0)]
    out = await tariff.build(Conn(rows), partner_id="p", currency="USD", on=ON)
    assert out["items"] == [] and out["unpriced"][0]["reason"] == "the trip plan has no bookable components"
    other_dates = Conn(rows, hand=[_version_row(valid_from=ON + timedelta(days=400), valid_to=ON + timedelta(500))])
    out = await tariff.build(other_dates, partner_id="p", currency="USD", on=ON)
    assert out["unpriced"][0]["reason"] == "no published price version for these dates"


# ── D4: the partner price switch ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_partner_prices_need_both_switches() -> None:
    kind = self_approval.PARTNER_PRICE
    assert await self_approval.check(owner_conn(), OWNER, [OWNER.cis_user_id], message="x", kind=kind) is True
    for key in ("owner_self_approval_allowed", "owner_self_approval_partner_prices_allowed"):
        with pytest.raises(Forbidden):
            await self_approval.check(switch_off(owner_conn(), key), OWNER, [OWNER.cis_user_id], message="x", kind=kind)
    other = switch_off(owner_conn(), "owner_self_approval_partner_prices_allowed")
    assert await self_approval.check(other, OWNER, [OWNER.cis_user_id], message="x") is True  # other approvals stay


DISCOUNT_ID = "7d000000-0000-4000-8000-000000001189"


def _approving(created_by: str, conn: ScriptedConn) -> ScriptedConn:
    conn.on(
        "FROM booking.partner_tier_discounts p LEFT JOIN booking.partner_price_approvals a",
        {"created_by": created_by, "approval_id": None},
    )
    row = {"id": DISCOUNT_ID, "tier_code": "gold", "tier_label": "Gold", "discount_pct": D("0.05"),
           "valid_from": date(2027, 1, 1), "note": None, "created_at": None, "created_by": created_by,
           "created_by_name": "Owner", "approved_by": created_by, "approved_by_name": "Owner", "approved_at": None,
           "owner_self_approved": True, "status": "scheduled"}  # fmt: skip
    return conn.on("FROM booking.partner_tier_discounts p JOIN booking.partner_tiers t", row)


@pytest.mark.asyncio
async def test_the_business_owner_approves_her_own_discount_flagged() -> None:
    conn = _approving(OWNER.cis_user_id, owner_conn())
    out = await agency_pricing.approve_tier_discount(conn, OWNER, DISCOUNT_ID, today=ON)
    assert out["owner_self_approved"] is True
    [approval] = conn.sql("INSERT INTO booking.partner_price_approvals")
    assert approval == (DISCOUNT_ID, OWNER.cis_user_id, True)
    [audit_row] = conn.sql("INSERT INTO booking.audit_logs")
    assert any('"owner_self_approved": true' in str(a) for a in audit_row)
    assert any("self-approved by the business owner" in str(a) for a in audit_row)
    off = _approving(OWNER.cis_user_id, switch_off(owner_conn(), "owner_self_approval_partner_prices_allowed"))
    with pytest.raises(Forbidden) as err:
        await agency_pricing.approve_tier_discount(off, OWNER, DISCOUNT_ID, today=ON)
    assert err.value.code == "own_row" and off.sql("INSERT INTO booking.partner_price_approvals") == []
    other = _approving(OWNER.cis_user_id, owner_conn())
    await agency_pricing.approve_tier_discount(other, CHECKER, DISCOUNT_ID, today=ON)
    assert other.sql("INSERT INTO booking.partner_price_approvals") == [(DISCOUNT_ID, CHECKER.cis_user_id, False)]
