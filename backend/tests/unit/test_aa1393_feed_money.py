"""AA-1393 (S308 security review): money rows of the shared staff notification queue show only to staff who read that
money. The "B2B desk" custom role (Sales without ``bill.read``) never sees ``supplier_bill.*`` rows; a money family
that is not mapped shows to nobody (default deny); every notification type the code writes is either not money or
mapped. No database: the SQL rule is checked over HTTP in tests/integration/test_aa1393_b2b_desk_money_api.py."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import pytest

from app.auth.staff import PERMISSIONS, Staff
from app.notifications import service as notifications
from tests.unit.fakes import ScriptedConn

APP = Path(__file__).resolve().parents[2] / "app"
MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "092_b2b_desk_custom_role.sql"
BILL_TYPES = ("supplier_bill.approved", "supplier_bill.due", "supplier_bill.early_payout_requested")
WRITTEN = re.compile(r'^\s*[A-Z_]*(?:TYPE|NOTIFY|NOTIFICATION)[A-Z_]* = "([a-z0-9_]+\.[a-z0-9_.]+)"', re.M)
LITERAL = re.compile(r'\btype="([a-z0-9_]+\.[a-z0-9_.]+)"')


def _desk_caps() -> frozenset[str]:
    text = MIGRATION.read_text(encoding="utf-8")
    block = re.search(r"SELECT 'custom_b2b_desk', c, 'migration:bk-092'\s+FROM unnest\(ARRAY\[(.*?)\]\)", text, re.S)
    assert block is not None
    return frozenset(re.findall(r"'([a-z0-9_.]+)'", block.group(1)))


def _staff(role: str, caps: frozenset[str] | None = None) -> Staff:
    return replace(Staff(f"u-1393-{role}", None, role, role, True, None), custom_permissions=caps)


DESK = _staff("custom_b2b_desk", _desk_caps())


def _written_types() -> set[str]:
    found: set[str] = set()
    for path in APP.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        found.update(WRITTEN.findall(text))
        found.update(LITERAL.findall(text))
    return found


def _is_money(type_: str) -> bool:
    return re.search(notifications.MONEY_FAMILY, type_.split(".", 1)[0]) is not None


def test_every_written_money_type_is_mapped() -> None:
    written = _written_types()
    assert set(BILL_TYPES) <= written  # the scan finds the three supplier bill rows
    unmapped = {t for t in written if _is_money(t) and t.split(".", 1)[0] not in notifications.FAMILY_CAPABILITY}
    assert unmapped == set()


def test_every_mapped_family_is_money_and_every_capability_exists() -> None:
    """A mapped family outside MONEY_FAMILY would show to everyone (the SQL lets a non-money family through)."""
    for family, capability in notifications.FAMILY_CAPABILITY.items():
        assert _is_money(f"{family}.x"), family
        assert capability in PERMISSIONS, capability


@pytest.mark.parametrize("type_", BILL_TYPES)
def test_the_desk_never_sees_a_bill_row_and_a_bill_reader_does(type_: str) -> None:
    assert not DESK.can("bill.read") and not notifications.can_see_type(DESK, type_)
    for role in sorted(PERMISSIONS["bill.read"]):
        assert notifications.can_see_type(_staff(role), type_), role
    assert not notifications.can_see_type(_staff("content_creator"), type_)


def test_the_desk_keeps_its_work_rows() -> None:
    for type_ in ("b2b.on_request", "trip_case.assigned", "supplier_request.overdue", "b2b_desk.override_pending"):
        assert notifications.can_see_type(DESK, type_), type_


def test_an_unmapped_money_family_shows_to_nobody() -> None:
    admin = _staff("admin")
    assert notifications.can_see_type(admin, "supplier_bill.approved")
    assert not notifications.can_see_type(admin, "refund.issued")
    assert not notifications.can_see_type(admin, "supplier_commission.paid")


@pytest.mark.parametrize(
    "type_", ["supplier_cost.changed", "departure_cost.updated", "case_cost.approved", "supplier_net.changed"]
)
def test_a_cost_or_net_family_reads_with_the_bills(type_: str) -> None:
    """A future cost / net rate row (what AA pays a supplier) is money: the desk never sees it, a bill reader does."""
    assert _is_money(type_)
    assert not notifications.can_see_type(DESK, type_)
    assert notifications.can_see_type(_staff("contracting"), type_)


def test_an_unmapped_cost_margin_or_net_family_shows_to_nobody() -> None:
    admin = _staff("admin")
    for type_ in ("hotel_cost.changed", "trip_margin.low", "tour_profit.updated", "net_rate.changed"):
        assert _is_money(type_) and not notifications.can_see_type(admin, type_), type_


def test_net_counts_only_as_a_whole_word_of_the_family() -> None:
    for family in ("network", "internet", "cabinet"):
        assert not _is_money(f"{family}.x"), family
        assert notifications.can_see_type(DESK, f"{family}.x"), family


def test_the_families_reach_every_feed_query() -> None:
    assert "supplier_bill" not in notifications.money_families(DESK)
    assert "supplier_bill" in notifications.money_families(_staff("contracting"))
    assert "$2::text[]" in notifications.VISIBLE


@pytest.mark.asyncio
async def test_feed_count_and_mark_read_bind_the_families() -> None:
    conn = ScriptedConn().on("SELECT count(*) FROM booking.notifications", 0).on("ORDER BY n.created_at DESC", [])
    await notifications.list_feed(conn, DESK)
    feed, count = conn.sql("ORDER BY n.created_at DESC")[0], conn.sql("SELECT count(*)")[0]
    assert feed[1] == count[1] == notifications.money_families(DESK)
    marking = ScriptedConn()
    await notifications.mark_read(marking, DESK, ids=["00000000-0000-4000-8000-000000000001"], all_=False)
    await notifications.mark_read(marking, DESK, ids=None, all_=True)
    for args in marking.sql("INSERT INTO booking.notification_reads"):
        assert args[1] == notifications.money_families(DESK)


def test_aa1446_the_price_version_reminders_show_only_to_the_staff_who_make_price_versions() -> None:
    """Not money, but meant for the pricing staff: the desk, sales, finance and content never see them in the bell."""
    type_ = "price_version.ending"
    assert not _is_money(type_)
    for role in ("admin", "contracting"):
        assert notifications.can_see_type(_staff(role), type_), role
        assert "price_version" in notifications.money_families(_staff(role)), role
    for role in ("sales", "finance", "content_creator"):
        assert not _staff(role).can("price_version.write"), role
        assert not notifications.can_see_type(_staff(role), type_), role
    assert not notifications.can_see_type(DESK, type_)
    assert "price_version" not in notifications.money_families(DESK)
    assert "<> ALL(ARRAY['price_version']::text[])" in notifications.VISIBLE
    for family, capability in notifications.ROLE_FAMILY_CAPABILITY.items():
        assert capability in PERMISSIONS and not _is_money(f"{family}.x"), family
