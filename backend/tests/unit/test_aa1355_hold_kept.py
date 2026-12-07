"""AA-1355 (bk-093; root ADR 0024 decisions 5, 7c, 7d and 12), without a database: the agency's hold after a price
change and the stale-hash 409.

- :func:`app.terms.price_hold.kept_until`: at least the agency hours from now, never cut short by them (a later expiry
  the agency already had stays), never later than the shortest DMC price hold stated, a hold's growth never past the
  first departure start; the basis names each value, its source and which rule set the time;
- the DMC price hold read from a request's stored ``terms_basis`` (none stated, none stored: no limit);
- the policy value is the one Pricing > Policy holds (the fake seed 48), never a code literal;
- :func:`app.b2b.final_quote.stale_rise`: a rise over the total the presented hash names is refused, a fall or no
  change is not; the 409 code is in the contract enum.

The SQL runs on PostgreSQL in ``tests/integration/test_aa1355_hold_kept.py``. Names are invented.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from app.b2b import errors
from app.b2b import final_quote as fq
from app.terms import price_hold as ph
from tests.unit.fakes import ScriptedConn

NOW = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)


def _dmc(request_id: str, hours: int | None, contract: str | None = "k1") -> ph.DmcHold:
    return ph.DmcHold(request_id, hours, "contract" if hours is not None else "not_stated", contract)


def test_agency_hours_from_now_when_the_hold_ends_sooner() -> None:
    kept = ph.kept_until(NOW, NOW + timedelta(hours=5), 48, [])
    assert kept.until == NOW + timedelta(hours=48)
    assert kept.basis["limited_by"] == "agency"
    assert kept.basis["agency"] == {"key": "b2b_hold_after_price_change_hours", "value": 48, "source": "default",
                                    "ref": None}  # fmt: skip
    assert kept.basis["dmc"] == {"value": None, "source": "not_stated", "ref": None, "request_id": None}


def test_a_later_expiry_the_agency_already_had_stays() -> None:
    later = NOW + timedelta(hours=70)
    kept = ph.kept_until(NOW, later, 48, [_dmc("r1", 96)])
    assert kept.until == later and kept.basis["limited_by"] == "hold"


def test_the_shortest_dmc_price_hold_limits_the_hold() -> None:
    kept = ph.kept_until(NOW, NOW + timedelta(hours=10), 48, [_dmc("r2", 36, "k2"), _dmc("r1", 24), _dmc("r3", None)])
    assert kept.until == NOW + timedelta(hours=24)
    assert kept.basis["limited_by"] == "dmc"
    assert kept.basis["dmc"] == {"value": 24, "source": "contract", "ref": "k1", "request_id": "r1"}
    assert kept.basis["dmc_not_stated"] == 1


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
    assert ph.dmc_hold("r1", stored) == ph.DmcHold("r1", 72, "contract", "k9")
    none = {"contract_id": "k9", "rules": {"price_hold_hours": {"value": None, "source": "not_stated", "ref": None}}}
    assert ph.dmc_hold("r2", none) == ph.DmcHold("r2", None, "not_stated", None)
    assert ph.dmc_hold("r3", None) == ph.DmcHold("r3", None, "not_stated", None)  # sent before bk-087


@pytest.mark.asyncio
async def test_the_agency_hours_come_from_pricing_policy() -> None:
    conn = ScriptedConn()
    assert await ph.agency_hours(conn, NOW.date()) == 48  # the fake policy seed, as bk-087 seeds it


@pytest.mark.asyncio
async def test_for_final_quote_reads_the_requests_and_the_departure() -> None:
    basis = '{"contract_id": "k1", "rules": {"price_hold_hours": {"value": 20, "source": "contract", "ref": "k1"}}}'
    conn = (
        ScriptedConn()
        .on("FROM booking.supplier_requests r WHERE r.id = ANY", [{"id": "r1", "terms_basis": basis}])
        .on("FROM booking.b2b_hold_lines l JOIN booking.departures d", None)
    )
    kept = await ph.for_final_quote(conn, "h1", NOW + timedelta(hours=1), ["r1", "r1"], NOW)
    assert kept.until == NOW + timedelta(hours=20) and kept.basis["dmc"]["request_id"] == "r1"
    assert conn.sql("FROM booking.supplier_requests r")[0] == (["r1"],)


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
