"""AA-1451 (tech lead 18/12/2026): only Admin approves; Product & operations (``contracting``) enters only.

- The ten approvals ``contracting`` held after the AA-1150 / AA-1155 split are Admin's alone, and ``contracting`` keeps
  every write that makes the work they approve.
- A ``contracting`` approver is refused 403 ``forbidden`` in the service before its own-entry rule; an administrator
  who made the record himself still meets the maker-checker rule (403 ``maker_checker``).
- The Dev E2E pricing checker keeps its ``booking-contracting`` group and holds each approval only on its own decision
  write (route-scoped grant), never on a read.
The flows on PostgreSQL are in the integration tests of AA-1150, AA-1155, AA-1158 and the bills.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.auth import e2e_staff
from app.auth.staff import APPROVER_ROLES, PERMISSIONS, Staff
from app.catalog import price_versions as pv
from app.errors import Forbidden
from app.pricing import seasons_admin as sa
from tests.unit import test_aa1091_price_versions_service as pvt
from tests.unit import test_aa1091_seasons_admin as sat

# The approval -> the write that makes the work it approves.
APPROVALS = {
    "pricing.approve": "pricing.write",
    "supplier.activate": "supply.write",
    "contract.publish": "supply.write",
    "stop_sale.approve": "stop_sale.write",
    "addon.approve": "addon.write",
    "b2b_desk.approve": "b2b_desk.write",
    "bill.approve": "bill.write",
    "pricing_policy.approve": "pricing_policy.write",
    "price_version.approve": "price_version.write",
    "season.approve": "season.write",
}
PRODUCT = Staff("product-1451", None, "Invented Buyer", "contracting", True, None)
OWN_ADMIN = Staff("admin-1451", None, "Invented Admin", "admin", True, None)
FIXTURE = Path(__file__).resolve().parents[3] / "frontend" / "lib" / "rbac.permissions.fixture.json"


def test_the_ten_approvals_are_admin_only_and_contracting_keeps_the_writes() -> None:
    assert frozenset({"admin"}) == APPROVER_ROLES
    for approval, write in APPROVALS.items():
        assert PERMISSIONS[approval] == APPROVER_ROLES, approval
        assert not PRODUCT.can(approval) and OWN_ADMIN.can(approval), approval
        assert PRODUCT.can(write), write


def test_the_frontend_fixture_gives_contracting_no_approval() -> None:
    builtin = json.loads(FIXTURE.read_text(encoding="utf-8"))["builtin"]
    assert not set(APPROVALS) & set(builtin["contracting"])
    assert set(APPROVALS) <= set(builtin["admin"])


def test_the_e2e_pricing_checker_holds_an_approval_only_on_its_decisions() -> None:
    checker = e2e_staff.E2E_WRITERS[e2e_staff.E2E_PRICING_CHECKER_EMAIL]
    assert checker.groups == frozenset({"booking-contracting"})
    assert set(checker.writes) == set(checker.grants) == set(e2e_staff.PRICING_CHECKER_GRANTS)
    assert set().union(*checker.grants.values()) <= set(APPROVALS)
    assert checker.grants_for("GET", e2e_staff.PRICE_VERSION_APPROVE[1]) == frozenset()  # a read holds none
    for writer in e2e_staff.E2E_WRITERS.values():  # no other identity holds an approval
        if writer is not checker:
            assert not set().union(set(), *writer.grants.values()) & set(APPROVALS), writer.name


@pytest.mark.asyncio
async def test_a_price_version_decision_refuses_contracting_before_the_own_entry_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(pv, "today", lambda: pvt.DAY)
    pending = pvt.version(status="pending", diff_sha256=pvt.SHA)
    for call in (
        lambda s: pv.approve(pvt.db(pending), s, pvt.VID, pvt.SHA),
        lambda s: pv.reject(pvt.db(pending), s, pvt.VID, "Too high"),
    ):
        with pytest.raises(Forbidden) as err:
            await call(PRODUCT)
        assert err.value.code == "forbidden"
        with pytest.raises(Forbidden) as err:  # an administrator who made it himself
            await call(Staff(pending["created_by"], None, "Invented Maker", "admin", True, None))
        assert err.value.code == "maker_checker"


@pytest.mark.asyncio
async def test_a_season_decision_refuses_contracting() -> None:
    waiting: dict[str, Any] = sat.calendar(
        pending_default_season="high", default_requested_by="someone-else", default_request_reason="Busy"
    )
    with pytest.raises(Forbidden) as err:
        await sa.decide_default(sat.db(cal=waiting), PRODUCT, sat.CAL, approve=True)
    assert err.value.code == "forbidden"
    with pytest.raises(Forbidden) as err:
        rng = sat.range_row(created_by="someone-else")
        await sa.decide_range(sat.db(cal=sat.calendar(), rng=rng), PRODUCT, sat.RANGE, "approve")
    assert err.value.code == "forbidden"
