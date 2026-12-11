"""AA-1365 (changes after AA confirmed an agency booking) without a database: the supplier's cancellation fee from its
contract tiers (tier edges, the statuses that cost nothing, no figure without a net or tiers), AA's net in the cancel
dry run, the agency's own cancellation policy first, the amendment plan (date shift, party change, refusals) and the
same-class alternatives text. Names and places are invented; integration tests: test_aa1365_after_confirm.py."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D
from typing import Any

import pytest

from app.b2b import alternatives, booking_amend, cancel_costs, cancellation
from app.errors import Invalid
from app.supply import contract_terms

TODAY = date(2031, 5, 1)
TIERS = cancellation.parse_tiers(
    [{"min_days": 30, "fee_pct": 0}, {"min_days": 14, "fee_pct": 25}, {"min_days": 7, "fee_pct": 50},
     {"min_days": 0, "fee_pct": 100}]
)  # fmt: skip


def _exposure(**over: Any) -> cancel_costs.Exposure:
    base: dict[str, Any] = {
        "source": cancel_costs.SOURCE_BOOKING,
        "id": "b1",
        "ref": "SB-000901",
        "status": "confirmed",
        "supplier": "Lantern Cove Travel",
        "service_date": date(2031, 5, 15),
        "net": D("400.00"),
        "currency": "USD",
        "terms": contract_terms.Terms(cancellation_tiers=TIERS),
    }
    return cancel_costs.Exposure(**(base | over))


@pytest.mark.parametrize(
    ("service_day", "pct", "fee"),
    [
        (date(2031, 5, 31), "0.00", "0.00"),  # 30 days: the 30-day tier
        (date(2031, 5, 30), "25.00", "100.00"),  # 29 days
        (date(2031, 5, 15), "25.00", "100.00"),  # exactly 14 days
        (date(2031, 5, 14), "50.00", "200.00"),  # 13 days
        (date(2031, 5, 8), "50.00", "200.00"),  # exactly 7 days
        (date(2031, 5, 7), "100.00", "400.00"),  # 6 days
        (date(2031, 4, 28), "100.00", "400.00"),  # after the service: the 0-day tier
    ],
)
def test_the_supplier_fee_follows_the_contract_tiers(service_day: date, pct: str, fee: str) -> None:
    got = cancel_costs.supplier_fee(_exposure(service_date=service_day), TODAY)
    assert got.basis == cancel_costs.BASIS_TIERS
    assert (format(got.fee_pct, "f"), format(got.fee, "f")) == (pct, fee)


def test_a_vnd_fee_is_rounded_to_the_whole_dong() -> None:
    got = cancel_costs.supplier_fee(_exposure(net=D("1234567"), currency="VND"), TODAY)
    assert got.fee == D("308642")  # 25 % half-up to 1 VND


def test_statuses_and_missing_data_give_no_invented_fee() -> None:
    asked = cancel_costs.supplier_fee(_exposure(status="requested"), TODAY)
    assert (asked.basis, asked.fee) == (cancel_costs.BASIS_NOT_CONFIRMED, D("0"))
    no_net = cancel_costs.supplier_fee(_exposure(net=None), TODAY)
    assert (no_net.basis, no_net.fee) == (cancel_costs.BASIS_NO_NET, None)
    no_tiers = cancel_costs.supplier_fee(_exposure(terms=contract_terms.EMPTY), TODAY)
    assert (no_tiers.basis, no_tiers.fee, no_tiers.days_before) == (cancel_costs.BASIS_NO_TIERS, None, 14)


def test_aa_net_is_the_agency_fee_less_the_supplier_fees() -> None:
    fees = [(cancel_costs.supplier_fee(_exposure(), TODAY), D("100"))]
    out = cancel_costs.summarise(D("250.00"), "USD", D("1"), fees)
    assert (out["agency_fee_usd"], out["supplier_fee_total_usd"], out["aa_net_usd"]) == ("250.00", "100.00", "150.00")
    assert out["complete"] and not out["aa_loses"]
    assert out["supplier_fees"][0]["basis"] == "contract_tiers"


def test_a_cancel_can_cost_aa_money_in_the_quote_currency() -> None:
    fees = [(cancel_costs.supplier_fee(_exposure(service_date=date(2031, 5, 3)), TODAY), D("400"))]
    out = cancel_costs.summarise(D("2500000"), "VND", D("25000"), fees)  # 100 USD agency fee, 400 USD to the supplier
    assert out["aa_net_usd"] == "-300.00" and out["aa_loses"]
    assert out["aa_net"] == {"amount": "-7500000", "currency": "VND"}


def test_an_unknown_supplier_fee_leaves_aa_net_open() -> None:
    fees = [
        (cancel_costs.supplier_fee(_exposure(), TODAY), D("100")),
        (cancel_costs.supplier_fee(_exposure(terms=contract_terms.EMPTY, ref="SB-000902"), TODAY), None),
    ]
    out = cancel_costs.summarise(D("250.00"), "USD", D("1"), fees)
    assert not out["complete"] and out["aa_net_usd"] is None and out["aa_net"] is None
    assert out["supplier_fee_total_usd"] == "100.00"


def test_the_policy_scope_names_whose_schedule_it_is() -> None:
    assert cancellation.scope_of({"party_tenant_id": "t", "trip_plan_id": None}) == "agency"
    assert cancellation.scope_of({"party_tenant_id": None, "trip_plan_id": "p"}) == "tour"
    assert cancellation.scope_of({"party_tenant_id": None, "trip_plan_id": None}) == "default"


def test_the_agency_policy_is_read_first() -> None:
    order = cancellation.IN_FORCE_SQL.split("ORDER BY", 1)[1]
    assert order.index("party_tenant_id IS NULL") < order.index("trip_plan_id IS NULL")


# ── Amendments ───────────────────────────────────────────────────────────────


def _line(no: int, ref: str, component: str, day: date, *, adults: int = 2, children: int = 0, **over: Any) -> dict:
    base = {
        "line_no": no, "line_ref": ref, "component_id": component, "service_date": day, "nights": None,
        "pax_adult": adults, "pax_child": children, "pax_infant": 0,
        "rooms": '[{"occupancy": "double", "count": 1, "room_type_id": null}]', "departure_id": None,
        "availability": "on_request",
    }  # fmt: skip
    return base | over


START = date(2031, 6, 1)
TOUR = "tp:a1000000-0000-4000-8000-000000001365"
ROOM = "rt:a2000000-0000-4000-8000-000000001365"


def test_new_dates_move_every_line_and_keep_the_rooms() -> None:
    lines = [_line(1, "T1", TOUR, START), _line(2, "R1", ROOM, date(2031, 6, 3), nights=2)]
    plan = booking_amend.plan(lines, old_start=START, new_start=date(2031, 6, 11), party=None)
    assert plan.shift == 10
    assert [x.ask.service_date for x in plan.lines] == [date(2031, 6, 11), date(2031, 6, 13)]
    assert plan.lines[1].ask.nights == 2
    assert plan.lines[0].rooms == [{"occupancy": "double", "count": 1, "room_type_id": None}]


def test_a_new_party_replaces_every_line_party_and_resets_the_rooms() -> None:
    lines = [_line(1, "T1", TOUR, START), _line(2, "R1", ROOM, START)]
    party = booking_amend.Party(3, 1, 0)
    plan = booking_amend.plan(lines, old_start=START, new_start=None, party=party)
    assert plan.shift == 0 and plan.old_party == booking_amend.Party(2, 0, 0) and plan.new_party == party
    assert {(x.ask.adult, x.ask.child) for x in plan.lines} == {(3, 1)}
    assert all(x.rooms == [] and x.ask.rooms == () for x in plan.lines)


@pytest.mark.parametrize(
    ("lines", "party", "new_start", "error"),
    [
        ([_line(1, "T1", TOUR, START)], None, START, "nothing_to_amend"),
        ([_line(1, "T1", TOUR, START, departure_id="d1")], None, date(2031, 6, 8), "amend_departure_line"),
        ([_line(1, "T1", TOUR, START), _line(2, "S1", ROOM, START, adults=1)], (4, 0, 0), None, "amend_mixed_party"),
        ([], None, date(2031, 6, 8), "nothing_to_amend"),
    ],
)
def test_amendments_that_are_refused(
    lines: list[dict], party: tuple[int, int, int] | None, new_start: date | None, error: str
) -> None:
    with pytest.raises(Invalid) as exc:
        booking_amend.plan(
            lines, old_start=START, new_start=new_start, party=booking_amend.Party(*party) if party else None
        )
    assert exc.value.code == error


def test_mixed_parties_may_still_move_dates() -> None:
    lines = [_line(1, "T1", TOUR, START), _line(2, "S1", ROOM, START, adults=1)]
    plan = booking_amend.plan(lines, old_start=START, new_start=date(2031, 6, 2), party=None)
    assert [x.ask.adult for x in plan.lines] == [2, 1]


def test_the_request_key_stays_within_64_characters() -> None:
    assert booking_amend.request_ref("P-1", 2) == "P-1~amend-2"
    long = booking_amend.request_ref("X" * 64, 12)
    assert len(long) == 64 and long.endswith("~amend-12")


# ── Alternatives ─────────────────────────────────────────────────────────────


def test_candidates_with_a_rate_come_first() -> None:
    ranked = alternatives.rank(
        [{"title": "Bay Inn", "has_rate": False}, {"title": "Cliff Lodge", "has_rate": True},
         {"title": "Amber House", "has_rate": True}]
    )  # fmt: skip
    assert [c["title"] for c in ranked] == ["Amber House", "Cliff Lodge", "Bay Inn"]


def test_the_offer_text_names_the_choices_and_never_a_price() -> None:
    items = [
        {"description": "Harbour Inn - Deluxe, 2 nights", "service_date": date(2031, 6, 3), "nights": 2,
         "candidates": [{"component_id": "rt:r1", "title": "Bay Inn - Deluxe", "net": {"amount": "80.00"}},
                        {"component_id": "rt:r2", "title": "Cliff Lodge - Superior", "net": None}]},
    ]  # fmt: skip
    text = alternatives.offer_text("SR-000777", items, {"rt:r1"})
    assert "Bay Inn - Deluxe [rt:r1]" in text and "Cliff Lodge" not in text
    assert "80" not in text and "SR-000777" in text


def test_the_declined_net_per_unit() -> None:
    item = {"net_amount": D("300.00"), "quantity": 1, "nights": 3, "room_type_id": "r", "service_id": None}
    assert alternatives._unit_net(item) == "100.00"
    service = {"net_amount": D("90.00"), "quantity": 3, "nights": 1, "room_type_id": None, "service_id": "s"}
    assert alternatives._unit_net(service) == "30.00"
