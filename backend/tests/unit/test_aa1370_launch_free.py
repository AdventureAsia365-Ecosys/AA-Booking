"""AA-1370 (CIS 520, contract tenant.entitlements.v1 1.13) — launch pricing in the monthly software draft: a tenant CIS
marks ``bill_free`` with ``bill_free_reason`` ``launch`` is drafted at zero with the list price in each line
("launch, free"), counted ``launch_free``; a pilot stays "pilot, free"; a free row without a reason (before CIS 520) is
a pilot; the run counts the agencies whose every line is free (``free_tenants``); the reason column is read only when
CIS serves it. On PostgreSQL: tests/integration/test_aa1370_launch_free_pg.py. Names are invented."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.agency_billing import cis, drafts
from app.catalog import liveness
from tests.unit.fakes import VIEW_READY_FRAGMENT
from tests.unit.test_aa1116_saas_draft import NOV, saas_conn, sub


@pytest.fixture(autouse=True)
def _fresh_cache() -> None:
    liveness.reset_cache()


def test_a_launch_free_tenant_is_drafted_at_zero_with_the_list_in_the_text() -> None:
    lines, flags = drafts.saas_lines(
        [sub("content", "content.growth", "349", bill_free=True, bill_free_reason="launch"),
         sub("crm", "crm.core", "19", price_unit="seat", seats=1, seats_min=3, bill_free=True,
             bill_free_reason="launch", discount_pct=Decimal("30.00"), discount_kind="founding")],
        NOV,
    )  # fmt: skip
    assert [(ln["line_role"], ln["unit_price"]) for ln in lines] == [("subscription", Decimal(0))] * 2
    assert lines[0]["description"].endswith("Growth (Content), November 2026: launch, free (list 349.00 USD)")
    assert lines[1]["description"].endswith("launch, free (list 57.00 USD)")
    assert (flags["launch_free"], flags["pilot_free"], flags["discounted"]) == (2, 0, 0)


def test_the_reason_picks_the_label() -> None:
    assert drafts.free_reason({"bill_free_reason": "launch"}) == "launch"
    assert drafts.free_reason({"bill_free_reason": "pilot", "is_pilot": True}) == "pilot"
    assert drafts.free_reason({"bill_free_reason": None, "is_pilot": True}) == "pilot"     # before CIS 520
    assert drafts.free_reason({}) == "pilot"
    lines, flags = drafts.saas_lines([sub("content", "content.growth", "149", bill_free=True, is_pilot=True,
                                          bill_free_reason="pilot")], NOV)  # fmt: skip
    assert lines[0]["description"].endswith("pilot, free (list 149.00 USD)") and flags["pilot_free"] == 1


def test_charge_drafts_the_list_price() -> None:
    lines, flags = drafts.saas_lines([sub("content", "content.growth", "349", bill_free=False)], NOV)
    assert lines[0]["unit_price"] == Decimal(349) and "free" not in lines[0]["description"]
    assert flags["launch_free"] == 0


@pytest.mark.asyncio
async def test_the_run_counts_free_tenants() -> None:
    c = saas_conn([sub("content", "content.growth", "349", billing_currency="USD", bill_free=True,
                       bill_free_reason="launch")])  # fmt: skip
    out = await drafts.run_saas(c, period="2026-11", tenant_id=None, actor="job:x")
    assert (out["free_tenants"], out["launch_free"], out["pilot_free"], out["invoices_created"]) == (1, 1, 0, 1)
    assert "bill_free_reason" in next(flat for flat, _ in c.calls if "FROM catalog.v_tenant_billing_v1" in flat)
    liveness.reset_cache()
    paid = await drafts.run_saas(saas_conn([sub("content", "content.growth", "349", billing_currency="USD")]),
                                 period="2026-11", tenant_id=None, actor="job:x")  # fmt: skip
    assert (paid["free_tenants"], paid["launch_free"]) == (0, 0)


@pytest.mark.asyncio
async def test_the_reason_is_read_only_when_cis_serves_it() -> None:
    c = saas_conn([sub("content", "content.growth", "149", billing_currency="USD")])
    c.on(VIEW_READY_FRAGMENT, lambda *a: "bill_free_reason" not in a[-1])   # a CIS before 520
    rows = await cis.subscriptions(c)
    assert rows and rows[0]["bill_free_reason"] is None
