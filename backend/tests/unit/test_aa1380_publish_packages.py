"""AA-1380 without a database: publishing a DMC contract is the one approval of its new packages. A package still
waiting for its first approval is activated (one ``service.activated`` row, the business owner's self-approval flag on
it), every package is offered to the link, the self-approval flag of an already active package rides on its link row
(never twice for one package), and a publisher without ``supplier.activate`` leaves the packages waiting."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from app.catalog import package_rates


@dataclass
class _Staff:
    caps: frozenset[str]
    cis_user_id: str = "checker"

    def can(self, cap: str) -> bool:
        return cap in self.caps


class _Conn:
    def __init__(self, rows: list[dict[str, Any]]):
        self.rows, self.executed = rows, []

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        assert "audit_logs" in sql  # the waiting flag reads the status decisions of each package
        return self.rows

    async def execute(self, sql: str, *args: Any) -> None:
        self.executed.append((sql, args))


ROWS = [
    {"service_id": "s-new", "code": "SVC-1", "title": "Package: Invented loop", "status": "inactive",
     "tour_key": "INV-1", "waiting": True},
    {"service_id": "s-live", "code": "SVC-2", "title": "Package: Invented bay", "status": "active",
     "tour_key": "INV-2", "waiting": False},
    {"service_id": "s-held", "code": "SVC-3", "title": "Package: Invented peak", "status": "inactive",
     "tour_key": "INV-3", "waiting": False},  # an approver deactivated it: the publish never undoes that
]  # fmt: skip
CONTRACT = {"id": "k1", "title": "Package prices 2027"}


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    out: dict[str, list[Any]] = {"audit": [], "links": [], "recompute": []}

    async def record(conn: Any, **row: Any) -> None:
        out["audit"].append(row)

    async def link_ready(conn: Any, staff: Any, service_id: str, *, audit_extra: Any = None) -> bool:
        out["links"].append((service_id, dict(audit_extra or {})))
        return service_id != "s-held"  # an inactive package is never linked

    async def recompute(conn: Any, service_ids: list[str]) -> int:
        out["recompute"].append(list(service_ids))
        return len(service_ids)

    monkeypatch.setattr(package_rates.audit, "record", record)
    monkeypatch.setattr(package_rates, "link_ready", link_ready)
    monkeypatch.setattr(package_rates, "_recompute", recompute)
    return out


@pytest.mark.asyncio
async def test_the_publish_activates_waiting_packages_links_and_recomputes(seen: dict[str, list[Any]]) -> None:
    conn = _Conn([dict(r) for r in ROWS])
    staff = _Staff(frozenset({"supplier.activate", "contract.publish"}))
    done = await package_rates.publish_contract(conn, staff, CONTRACT, flagged=False)  # type: ignore[arg-type]
    assert done == {"activated": 1, "linked": 2, "waiting": 0, "recomputed": 2}
    assert [args for _, args in conn.executed] == [("s-new", "checker")]
    (row,) = seen["audit"]
    assert (row["action"], row["entity_id"], row["after"]) == (
        "service.activated", "s-new", {"status": "active", "with_contract": "k1"},
    )  # fmt: skip
    assert [s for s, _ in seen["links"]] == ["s-new", "s-live", "s-held"]
    assert seen["recompute"] == [["s-new", "s-live"]]


@pytest.mark.asyncio
async def test_the_business_owner_flag_is_on_one_row_per_package(seen: dict[str, list[Any]]) -> None:
    conn = _Conn([dict(r) for r in ROWS[:2]])
    staff = _Staff(frozenset({"supplier.activate", "contract.publish"}))
    await package_rates.publish_contract(conn, staff, CONTRACT, flagged=True)  # type: ignore[arg-type]
    assert seen["audit"][0]["after"]["owner_self_approved"] is True  # the activation row of the new package
    assert "self-approval" in seen["audit"][0]["summary"]
    links = dict(seen["links"])
    assert links["s-new"] == {"with_contract": "k1"}  # already flagged on its activation row
    assert links["s-live"] == {"with_contract": "k1", "owner_self_approved": True}


@pytest.mark.asyncio
async def test_a_publisher_without_the_activate_capability_leaves_them_waiting(seen: dict[str, list[Any]]) -> None:
    conn = _Conn([dict(r) for r in ROWS])
    done = await package_rates.publish_contract(conn, _Staff(frozenset({"contract.publish"})), CONTRACT, flagged=False)  # type: ignore[arg-type]
    assert done["activated"] == 0 and done["waiting"] == 1
    assert conn.executed == [] and seen["audit"] == []
