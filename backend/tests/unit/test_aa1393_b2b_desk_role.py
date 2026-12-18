"""AA-1393 (bk-092): the Booking custom role "B2B desk" is exactly the built-in Sales role minus ``bill.read`` (no
supplier bills, payouts or bank names), never the approve class, and every capability is one a custom role may hold;
it is refused the supplier bank account list (even masked) that ``supply.read`` alone used to open. Reads the
migration file; no database.

AA-1432 (owner meeting 17/12/2026): the custom role is retired and the built-in Sales role, shown as "B2B desk", lost
``bill.read`` itself, so the seeded custom role now equals Sales and both are refused the bank list."""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from app.auth import custom_roles
from app.auth.staff import PERMISSIONS, Staff
from app.errors import Forbidden
from app.suppliers import bank_accounts

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "092_b2b_desk_custom_role.sql"


def _seeded() -> set[str]:
    text = MIGRATION.read_text(encoding="utf-8")
    block = re.search(r"SELECT 'custom_b2b_desk', c, 'migration:bk-092'\s+FROM unnest\(ARRAY\[(.*?)\]\)", text, re.S)
    assert block is not None
    return set(re.findall(r"'([a-z0-9_.]+)'", block.group(1)))


def _sales() -> set[str]:
    return {cap for cap, roles in PERMISSIONS.items() if "sales" in roles}


def test_the_b2b_desk_is_sales_without_supplier_bills() -> None:
    assert _seeded() == _sales()  # AA-1432: Sales (shown as "B2B desk") no longer holds bill.read either
    assert "bill.read" not in _sales()


def test_the_b2b_desk_never_reaches_money_outside_its_trip_cases() -> None:
    seeded = _seeded()
    assert not {c for c in seeded if c.startswith(("bill.", "payout.", "supplier_bank.", "agency_billing."))}
    assert "profit.read" not in seeded and "payment.verify" not in seeded
    assert not {c for c in seeded if custom_roles.is_approve_class(c)}
    assert seeded <= custom_roles.assignable()


def test_the_row_and_the_count_guard_agree() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert "VALUES ('custom_b2b_desk', 'B2B desk', 'sales', 'migration:bk-092', 'migration:bk-092')" in text
    assert f"IF n <> {len(_seeded())} THEN" in text
    assert text.splitlines()[0].startswith("-- Migration bk-092")
    assert "-- migrate:" not in text


def _staff(role: str, caps: frozenset[str] | None = None) -> Staff:
    return replace(Staff(f"it-1393-{role}", None, role, role, True, None), custom_permissions=caps)


class _NoReads:
    """A connection that fails the test on any query: the refusal comes before a read."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"the bank list read the database ({name}) before refusing")


def test_the_b2b_desk_is_refused_the_bank_list_before_any_read() -> None:
    desk = _staff("custom_b2b_desk", frozenset(_seeded()))
    assert desk.can("supply.read") and not bank_accounts.can_list(desk)
    with pytest.raises(Forbidden):
        asyncio.run(bank_accounts.list_for(_NoReads(), desk, "SUP-000001"))  # type: ignore[arg-type]


@pytest.mark.parametrize("role", sorted(PERMISSIONS["supply.read"] & PERMISSIONS["bill.read"]))
def test_every_built_in_supply_and_bill_reader_keeps_the_bank_list(role: str) -> None:
    assert bank_accounts.can_list(_staff(role))


def test_the_built_in_b2b_desk_is_refused_the_bank_list_too() -> None:
    """AA-1432: the standard role that replaces the custom one keeps its guarantee."""
    sales = _staff("sales")
    assert sales.can("supply.read") and not bank_accounts.can_list(sales)
    assert bank_accounts.hidden_audit_families(sales) == ("supplier_bank_account",)


def test_a_bank_capability_alone_keeps_the_masked_list() -> None:
    enterer = _staff("custom_ops", frozenset({"supply.read", "supplier_bank.write"}))
    assert bank_accounts.can_list(enterer)
    assert not bank_accounts.can_list(_staff("custom_reader", frozenset({"supply.read"})))


def test_the_bank_activity_hides_with_the_bank_list() -> None:
    """The supplier page's activity and the admin audit log leave out the bank rows by the bank list rule."""
    desk = _staff("custom_b2b_desk", frozenset(_seeded()))
    assert bank_accounts.hidden_audit_families(desk) == (bank_accounts.AUDIT_FAMILY,) == ("supplier_bank_account",)
    assert bank_accounts.hidden_audit_families(None) == ("supplier_bank_account",)
    for role in sorted(PERMISSIONS["supply.read"] & PERMISSIONS["bill.read"]):
        assert bank_accounts.hidden_audit_families(_staff(role)) == (), role


def test_the_audit_log_leaves_out_the_hidden_families_in_sql() -> None:
    from app import audit  # noqa: PLC0415
    from tests.unit.fakes import ScriptedConn  # noqa: PLC0415

    conn = ScriptedConn()
    asyncio.run(audit.list_logs(conn, hidden_families=("supplier_bank_account",)))  # type: ignore[arg-type]
    sql, args = next(c for c in conn.calls if "FROM booking.audit_logs l" in c[0])
    assert "split_part(l.action, '.', 1) <> ALL($1::text[])" in sql and args[0] == ["supplier_bank_account"]
    conn = ScriptedConn()
    asyncio.run(audit.list_logs(conn))  # type: ignore[arg-type]
    sql, _ = next(c for c in conn.calls if "FROM booking.audit_logs l" in c[0])
    assert "split_part" not in sql
