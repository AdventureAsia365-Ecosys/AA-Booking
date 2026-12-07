"""AA-1355 (bk-089; root ADR 0024 decisions 5, 7c, 7d and 12), without a database: the agency's hold after a price
change and the stale-hash 409.

- :func:`app.terms.price_hold.kept_until`: at least the agency hours from now, never cut short by them (a later expiry
  the agency already had stays), never later than the earliest DMC price lapse (each DMC's stated hold counted from
  its answer, not from now), a hold's growth never past the first departure start; the basis names each value, its
  source and which rule set the time; a DMC price hold that already lapsed is never passed on (``PriceHoldLapsed``);
- the DMC price hold read from a request's stored ``terms_basis`` (none stated, none stored: no limit; 0 hours is
  refused, never "held until its answer");
- the quote's new-net requests (a hand-priced tour's first net left out) and the lapsed lines; the extend ceiling is
  the DMC lapse the held final quote was kept on, none before a price was passed on;
- the supplier gate marks a line whose DMC price hold lapsed as blocking (the agency reads ``waiting``);
- the policy value is the one Pricing > Policy holds (the fake seed 48), never a code literal;
- :func:`app.b2b.final_quote.stale_rise`: a rise over the total the presented hash names is refused, a fall or no
  change is not; the 409 code is in the contract enum.

The SQL runs on PostgreSQL in ``tests/integration/test_aa1355_hold_kept.py``. Names are invented.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from app.b2b import confirm_gate, errors
from app.b2b import final_quote as fq
from app.terms import price_hold as ph
from tests.unit.fakes import ScriptedConn

NOW = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)


NO_DMC = {"value": None, "source": "not_stated", "ref": None, "request_id": None, "answered_at": None, "until": None}


def _dmc(
    request_id: str, hours: int | None, contract: str | None = "k1", answered: datetime = NOW, lines: tuple = ()
) -> ph.DmcHold:
    return ph.DmcHold(request_id, hours, "contract" if hours is not None else "not_stated", contract, answered, lines)


def test_agency_hours_from_now_when_the_hold_ends_sooner() -> None:
    kept = ph.kept_until(NOW, NOW + timedelta(hours=5), 48, [])
    assert kept.until == NOW + timedelta(hours=48)
    assert kept.basis["limited_by"] == "agency"
    assert kept.basis["agency"] == {"key": "b2b_hold_after_price_change_hours", "value": 48, "source": "default",
                                    "ref": None}  # fmt: skip
    assert kept.basis["dmc"] == NO_DMC


def test_a_later_expiry_the_agency_already_had_stays() -> None:
    later = NOW + timedelta(hours=70)
    kept = ph.kept_until(NOW, later, 48, [_dmc("r1", 96)])
    assert kept.until == later and kept.basis["limited_by"] == "hold"


def test_the_shortest_dmc_price_hold_limits_the_hold() -> None:
    kept = ph.kept_until(NOW, NOW + timedelta(hours=10), 48, [_dmc("r2", 36, "k2"), _dmc("r1", 24), _dmc("r3", None)])
    assert kept.until == NOW + timedelta(hours=24)
    assert kept.basis["limited_by"] == "dmc"
    assert kept.basis["dmc"] == {
        "value": 24,
        "source": "contract",
        "ref": "k1",
        "request_id": "r1",
        "answered_at": NOW.isoformat(),
        "until": (NOW + timedelta(hours=24)).isoformat(),
    }
    assert kept.basis["dmc_not_stated"] == 1


def test_each_dmc_hold_counts_from_its_own_answer() -> None:
    """Decision 12: the DMC holds its net from its answer. A answered 10 h ago with 24 h, B now with 48 h: the hold
    ends when A's price lapses (14 h from now), never 24 h from now."""
    holds = [_dmc("rA", 24, answered=NOW - timedelta(hours=10)), _dmc("rB", 48, "k2")]
    kept = ph.kept_until(NOW, NOW + timedelta(hours=5), 48, holds)
    assert kept.until == NOW + timedelta(hours=14) and kept.basis["limited_by"] == "dmc"
    assert kept.basis["dmc"]["request_id"] == "rA"
    assert kept.basis["dmc"]["answered_at"] == (NOW - timedelta(hours=10)).isoformat()
    # A shorter stated hold answered later may still lapse after an older longer one: the earliest lapse wins.
    later = [_dmc("rA", 30, answered=NOW - timedelta(hours=20)), _dmc("rB", 12, "k2")]
    assert ph.kept_until(NOW, NOW + timedelta(hours=5), 48, later).until == NOW + timedelta(hours=10)


def test_a_lapsed_dmc_price_hold_is_never_passed_on() -> None:
    """The reviewer's case: A confirmed at T0 with 24 h, B at T0+30 h: A's price lapsed 6 h ago."""
    holds = [_dmc("rA", 24, answered=NOW - timedelta(hours=30)), _dmc("rB", 48, "k2")]
    with pytest.raises(ph.PriceHoldLapsed) as caught:
        ph.kept_until(NOW, NOW + timedelta(hours=5), 48, holds)
    assert caught.value.hold.request_id == "rA"
    assert holds[0].lapsed(NOW) and holds[0].state(NOW) == "lapsed"
    assert not holds[1].lapsed(NOW) and holds[1].state(NOW) == "held"
    exact = _dmc("rC", 24, answered=NOW - timedelta(hours=24))  # lapses at this very moment
    assert exact.lapsed(NOW)
    assert _dmc("rD", None).state(NOW) == "not_stated" and not _dmc("rD", None).lapsed(NOW)


def test_zero_hours_is_refused_not_held_until_the_answer() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        _dmc("r0", 0)


def test_the_dmc_hold_may_shorten_a_longer_hold() -> None:
    """Decision 12: AA bears no gap; the DMC's price lapses then, so the hold ends then."""
    kept = ph.kept_until(NOW, NOW + timedelta(hours=60), 48, [_dmc("r1", 12)])
    assert kept.until == NOW + timedelta(hours=12) and kept.basis["limited_by"] == "dmc"


def test_growth_never_passes_the_first_departure_start() -> None:
    start = NOW + timedelta(hours=30)
    kept = ph.kept_until(NOW, NOW + timedelta(hours=6), 48, [], departure_start=start)
    assert kept.until == start and kept.basis["limited_by"] == "departure"
    # A departure start before today's expiry never shortens the hold.
    kept = ph.kept_until(NOW, NOW + timedelta(hours=6), 48, [], departure_start=NOW + timedelta(hours=2))
    assert kept.until == NOW + timedelta(hours=6)


def test_dmc_hold_from_the_stored_basis() -> None:
    stored = {"contract_id": "k9", "rules": {"price_hold_hours": {"value": 72, "source": "contract", "ref": "k9"}}}
    assert ph.dmc_hold("r1", stored, NOW, [2, 3]) == ph.DmcHold("r1", 72, "contract", "k9", NOW, (2, 3))
    none = {"contract_id": "k9", "rules": {"price_hold_hours": {"value": None, "source": "not_stated", "ref": None}}}
    assert ph.dmc_hold("r2", none) == ph.DmcHold("r2", None, "not_stated", None)
    assert ph.dmc_hold("r3", None) == ph.DmcHold("r3", None, "not_stated", None)  # sent before bk-087
    # No answer time on record (a row written by hand): counted from now.
    assert ph.dmc_hold("r4", stored).until(NOW) == NOW + timedelta(hours=72)


@pytest.mark.asyncio
async def test_the_agency_hours_come_from_pricing_policy() -> None:
    conn = ScriptedConn()
    assert await ph.agency_hours(conn, NOW.date()) == 48  # the fake policy seed, as bk-087 seeds it


BASIS20 = '{"contract_id": "k1", "rules": {"price_hold_hours": {"value": 20, "source": "contract", "ref": "k1"}}}'
BASIS6 = '{"contract_id": "k2", "rules": {"price_hold_hours": {"value": 6, "source": "contract", "ref": "k2"}}}'
QUOTE_REQUESTS = "AS unpriced_tour FROM booking.supplier_requests r"


def _rows() -> list[dict]:
    """Three new-net requests of one quote: r1 (20 h, answered 2 h ago, line 1), r2 (6 h, answered 8 h ago: lapsed,
    lines 2 and 3), r3 a hand-priced tour's first net (never passed on: left out even though it lapsed)."""
    return [
        {"id": "r1", "terms_basis": BASIS20, "answered_at": NOW - timedelta(hours=2), "line_nos": [1],
         "unpriced_tour": False},
        {"id": "r2", "terms_basis": BASIS6, "answered_at": NOW - timedelta(hours=8), "line_nos": [2, 3],
         "unpriced_tour": False},
        {"id": "r3", "terms_basis": BASIS6, "answered_at": NOW - timedelta(hours=9), "line_nos": [4],
         "unpriced_tour": True},
    ]  # fmt: skip


@pytest.mark.asyncio
async def test_quote_holds_and_lapsed_lines() -> None:
    conn = ScriptedConn().on(QUOTE_REQUESTS, _rows())
    holds = await ph.quote_holds(conn, "q1")
    assert [h.request_id for h in holds] == ["r1", "r2"]
    assert conn.sql(QUOTE_REQUESTS)[0] == ("q1",)
    assert await ph.lapsed_lines(conn, "q1", NOW) == {2, 3}
    assert ph.lapsed_in(holds, NOW) == {2, 3}
    fresh = ScriptedConn().on(QUOTE_REQUESTS, _rows()[:1])
    assert await ph.lapsed_lines(fresh, "q1", NOW) == set()


KEPT_DMC_UNTIL = "terms_basis -> 'dmc' ->> 'until' FROM booking.b2b_final_quotes"


@pytest.mark.asyncio
async def test_the_extend_ceiling_is_the_dmc_lapse_the_final_quote_was_kept_on() -> None:
    """ADR 0024 caps only the agency's hold after a price change: the ceiling is the DMC lapse stored on the final
    quote the hold holds. A provisional quote (no price passed on yet, other suppliers may still be pending) has no
    ceiling, even when one of its new nets already has a stated (or lapsed) price hold: the supplier gate keeps that
    price from being passed on, and the final quote made later sets its own ceiling."""
    until = NOW + timedelta(hours=18)
    final = ScriptedConn().on(KEPT_DMC_UNTIL, until.isoformat())
    assert await ph.extend_ceiling(final, "h1", "fq1") == until
    assert final.sql(KEPT_DMC_UNTIL) == [("fq1", "h1")]  # this hold's final quote only
    assert not final.sql(QUOTE_REQUESTS)  # never the provisional quote's open requests
    provisional = ScriptedConn().on(QUOTE_REQUESTS, _rows())  # r2 lapsed, but nothing was passed on
    assert await ph.extend_ceiling(provisional, "h1", "q1") is None
    # The extension runs past it untouched; under a final quote it stops at the DMC lapse, or is 409 at it.
    wanted = NOW + timedelta(hours=24)
    assert await ph.capped_extension(provisional, "h1", "q1", NOW + timedelta(hours=2), wanted) == wanted
    assert await ph.capped_extension(final, "h1", "fq1", NOW + timedelta(hours=2), wanted) == until
    with pytest.raises(errors.B2BError) as caught:
        await ph.capped_extension(final, "h1", "fq1", until, wanted)
    assert caught.value.error == "extend_limit"


@pytest.mark.asyncio
async def test_for_final_quote_reads_the_requests_and_the_departure() -> None:
    conn = (
        ScriptedConn()
        .on(QUOTE_REQUESTS, _rows()[:1])
        .on("FROM booking.b2b_hold_lines l JOIN booking.departures d", None)
    )
    kept = await ph.for_final_quote(conn, "h1", "q1", NOW + timedelta(hours=1), NOW)
    assert kept.until == NOW + timedelta(hours=18) and kept.basis["dmc"]["request_id"] == "r1"
    assert kept.basis["dmc"]["until"] == (NOW + timedelta(hours=18)).isoformat()
    lapsed = ScriptedConn().on(QUOTE_REQUESTS, _rows()).on("FROM booking.b2b_hold_lines l", None)
    with pytest.raises(ph.PriceHoldLapsed):
        await ph.for_final_quote(lapsed, "h1", "q1", NOW + timedelta(hours=1), NOW)


@pytest.mark.asyncio
async def test_the_gate_blocks_a_line_whose_dmc_price_hold_lapsed() -> None:
    found = [
        confirm_gate.Verdict(1, "L1", "supplier", "price_changed"),
        confirm_gate.Verdict(2, "L2", "supplier", "price_changed"),
        confirm_gate.Verdict(4, "L4", "contract"),
    ]
    marked = await confirm_gate.mark_lapsed(ScriptedConn().on(QUOTE_REQUESTS, _rows()), "q1", found, NOW)
    assert [v.blocking for v in marked] == [False, True, False]
    assert marked[1].lapsed and marked[1].out() == {"line_ref": "L2", "supplier_state": "waiting", "due_at": None}
    refusal = confirm_gate.refusal(confirm_gate.open_lines(marked))
    assert refusal.error == "supplier_not_confirmed" and "price hold lapsed" in refusal.message
    assert "r2" not in refusal.message  # never a request id or supplier to the agency
    # Nothing lapsed: the verdicts come back as they were.
    assert await confirm_gate.mark_lapsed(ScriptedConn(), "q1", found, NOW) == found


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("seen", "current", "refused"),
    [("700.00", "760.00", True), ("700.00", "650.00", False), ("700.00", "700.00", False), (None, "760.00", False)],
)
async def test_stale_rise(seen: str | None, current: str, refused: bool) -> None:
    conn = ScriptedConn().on("JOIN booking.b2b_quotes q ON q.id = ff.provisional_quote_id", D(seen) if seen else None)
    assert await fq.stale_rise(conn, "h1", "a" * 64, D(current)) is refused


def test_the_409_code_is_in_the_contract_enum() -> None:
    err = errors.B2BError("final_quote_changed", "rose", price_hash="b" * 64, final_quote={"status": "applied"})
    assert err.status_code == 409
    assert err.body()["error"] == "final_quote_changed" and err.body()["price_hash"] == "b" * 64
