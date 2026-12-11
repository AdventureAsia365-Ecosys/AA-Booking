"""AA-1412 — the AA-loss warning of an agency cancellation: when it is written (AA loses, or a supplier fee is
unknown; never when AA keeps money), what it holds, that it never raises into the cancel, the watch tile (audit.read,
watch band, in the cross-app registry) and its window. On PostgreSQL through the cancel route:
tests/integration/test_aa1412_aa_loss.py."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import asyncpg
import pytest

from app import audit, my_work
from app import my_work_open_items as open_items
from app import workqueue as wq
from app.auth.staff import Staff
from app.b2b import cancel_costs, cancel_loss
from app.errors import Unavailable
from app.notifications import service as notifications
from app.pricing import policy_params, policy_values
from tests.unit.fakes import ScriptedConn

ADMIN = Staff("a-1", None, "Admin", "admin", True, "admin")
SALES = Staff("u-1", None, "Sales One", "sales", True, "reviewer")
FINANCE = Staff("u-7", None, "Money", "finance", True, "reviewer")

DAY = date(2026, 12, 1)
RESULT = {
    "fee": {"amount": "0.00", "currency": "USD"},
    "fee_basis": {"policy_id": "p-1", "days_before_departure": 30, "fee_pct": "0.00"},
}


def _fee(supplier: str, amount: str | None) -> dict[str, Any]:
    return {
        "ref": f"SR-{supplier}",
        "supplier": supplier,
        "fee": None if amount is None else {"amount": amount, "currency": "USD"},
        "fee_usd": amount,
    }


def _view(net: str | None, *, complete: bool = True, fees: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "agency_fee": {"amount": "0.00", "currency": "USD"},
        "agency_fee_usd": "0.00",
        "supplier_fees": fees if fees is not None else [_fee("Lotus Bay DMC", "16.00")],
        "supplier_fee_total_usd": "16.00",
        "complete": complete,
        "aa_net_usd": net,
        "aa_net": None if net is None else {"amount": net, "currency": "USD"},
        "aa_loses": net is not None and Decimal(net) < 0,
        "policy_scope": "agency",
    }


# ── when ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("view", "reason"),
    [
        (_view("-16.00"), "aa_loses"),
        (_view(None, complete=False, fees=[_fee("Lotus Bay DMC", None)]), "fee_unknown"),
        (_view("4.00"), None),  # AA keeps money: nothing written
        (_view("0.00"), None),
        (None, None),  # no confirmed hold
    ],
    ids=["loses", "unknown", "keeps", "even", "none"],
)
def test_a_row_only_when_aa_pays_or_may_pay(view: dict[str, Any] | None, reason: str | None) -> None:
    assert cancel_loss.reason_of(view) == reason


def test_the_row_holds_the_amounts_the_fee_lines_and_the_policy_scope() -> None:
    fees = [_fee("Lotus Bay DMC", "16.00"), _fee("Jade Hills Transport", "0.00"), _fee("Lotus Bay DMC", "4.00")]
    after = cancel_loss.after_of(_view("-20.00", fees=fees), "aa_loses", RESULT)
    assert after["suppliers"] == ["Lotus Bay DMC"]  # who AA pays, once; a zero fee is not a payment
    assert after["supplier_fees"] == fees and after["aa_net_usd"] == "-20.00"
    assert (after["policy_id"], after["policy_scope"], after["days_before_departure"]) == ("p-1", "agency", 30)
    assert after["reason"] == "aa_loses" and after["aa_loses"] is True and after["complete"] is True
    assert "auto_rule" not in after  # never a rule decision (the bk-097 CHECK would refuse it)


def test_an_unknown_fee_names_the_supplier_it_may_be_owed_to() -> None:
    view = _view(None, complete=False, fees=[_fee("Jade Hills Transport", None)])
    after = cancel_loss.after_of(view, "fee_unknown", RESULT)
    assert after["suppliers"] == ["Jade Hills Transport"] and after["aa_net_usd"] is None


@pytest.mark.parametrize(
    ("after", "text"),
    [
        ({"aa_net_usd": "-16.00", "suppliers": ["Lotus Bay DMC"]}, "-16.00 USD · Lotus Bay DMC"),
        ({"aa_net_usd": None, "suppliers": ["Lotus Bay DMC"]}, "? USD · Lotus Bay DMC"),
        ({"aa_net_usd": "-1.00", "suppliers": ["A1", "B2", "C3", "D4", "E5"]}, "-1.00 USD · A1, B2, C3 +2"),
        ({"aa_net_usd": "-1.00", "suppliers": []}, "-1.00 USD"),
    ],
    ids=["loss", "unknown", "many", "none"],
)
def test_the_today_line_is_the_net_and_the_suppliers(after: dict[str, Any], text: str) -> None:
    assert cancel_loss._reason_text(after) == text


# ── never in the cancel's way ────────────────────────────────────────────────


class _Tx:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_a: Any) -> bool:
        return False


class _Conn(ScriptedConn):
    def transaction(self, **_kw: Any) -> _Tx:  # type: ignore[override]
        return _Tx()


@pytest.mark.asyncio
async def test_a_loss_writes_one_audit_row_and_one_notification(monkeypatch: pytest.MonkeyPatch) -> None:
    written: list[tuple[str, dict[str, Any]]] = []

    async def _view_of(*_a: Any) -> dict[str, Any]:
        return _view("-16.00")

    async def _record(_c: Any, **kw: Any) -> None:
        written.append(("audit", kw))

    async def _notify(_c: Any, **kw: Any) -> None:
        written.append(("notify", kw))

    monkeypatch.setattr(cancel_costs, "aa_view", _view_of)
    monkeypatch.setattr(audit, "record", _record)
    monkeypatch.setattr(notifications, "notify_staff", _notify)
    got = await cancel_loss.record(_Conn(), case_id="c-1", case_code="TC-000123", result=RESULT, today=DAY)
    assert got == "aa_loses"
    [(kind_a, row), (kind_n, note)] = written
    assert kind_a == "audit" and row["action"] == "b2b_cancellation.aa_loss"
    assert row["actor_ref"] == "system:cancel_costs"
    assert row["actor_type"] == "system" and row["entity_label"] == "TC-000123"
    assert kind_n == "notify" and note["type"] == "cancel_cost.aa_loss" and "recipient_ref" not in note  # shared queue
    assert "TC-000123" in note["title"]


@pytest.mark.asyncio
async def test_a_keep_money_cancel_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _view_of(*_a: Any) -> dict[str, Any]:
        return _view("4.00")

    async def _boom(*_a: Any, **_k: Any) -> None:
        raise AssertionError("nothing may be written")

    monkeypatch.setattr(cancel_costs, "aa_view", _view_of)
    monkeypatch.setattr(audit, "record", _boom)
    monkeypatch.setattr(notifications, "notify_staff", _boom)
    assert await cancel_loss.record(_Conn(), case_id="c-1", case_code="TC-1", result=RESULT, today=DAY) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [asyncpg.DataError, asyncpg.InterfaceError, Unavailable, ArithmeticError, KeyError],
    ids=["db", "conn", "unavailable", "math", "key"],
)
async def test_a_failing_warning_never_raises_into_the_cancel(monkeypatch: pytest.MonkeyPatch, error: type) -> None:
    async def _broken(*_a: Any) -> dict[str, Any]:
        raise error("planted")

    monkeypatch.setattr(cancel_costs, "aa_view", _broken)
    assert await cancel_loss.record(_Conn(), case_id="c-1", case_code="TC-1", result=RESULT, today=DAY) is None


# ── the watch tile ───────────────────────────────────────────────────────────


def test_the_tile_is_an_audit_read_watch_row_in_the_registry() -> None:
    tile = my_work.tile_of("cancellations_aa_loss")
    assert tile is not None and tile.capability == "audit.read" and tile.filter == {"action": cancel_loss.ACTION}
    assert "cancellations_aa_loss" in open_items.WATCH_TILES
    assert wq.QUEUES["cancellations_aa_loss"] == ("watch", False)
    assert "cancellations_aa_loss" not in wq.LOCAL_ONLY
    assert my_work.ITEMS["cancellations_aa_loss"] is cancel_loss.items
    assert "cancellations_aa_loss" in [t.key for t in my_work.tiles_for(ADMIN)]
    for staff in (SALES, FINANCE):
        assert "cancellations_aa_loss" not in [t.key for t in my_work.tiles_for(staff)]


def test_the_notification_shows_only_to_audit_read_holders() -> None:
    assert notifications.FAMILY_CAPABILITY["cancel_cost"] == "audit.read"
    assert notifications.can_see_type(ADMIN, cancel_loss.NOTIFY_TYPE)
    assert not notifications.can_see_type(SALES, cancel_loss.NOTIFY_TYPE)
    assert not notifications.can_see_type(FINANCE, cancel_loss.NOTIFY_TYPE)


@pytest.mark.parametrize(
    ("days", "start"), [(30, date(2026, 11, 2)), (1, date(2026, 12, 1)), (7, date(2026, 11, 25))], ids=["30", "1", "7"]
)
def test_the_window_includes_today(days: int, start: date) -> None:
    assert cancel_loss.window_start(date(2026, 12, 1), days) == start


@pytest.mark.asyncio
async def test_no_policy_value_is_not_available(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _load(_conn: Any, on: date) -> policy_values.Policy:
        return policy_values.Policy(on=on, values={}, versions={})

    async def _today(_conn: Any) -> date:
        return date(2026, 12, 1)

    monkeypatch.setattr(policy_values, "load", _load)
    monkeypatch.setattr(policy_values, "today_utc", _today)
    with pytest.raises(Unavailable):
        await cancel_loss.window_days(ScriptedConn())


def test_policy_param_is_an_admin_security_window() -> None:
    param = policy_params.PARAMS["cancellation_aa_loss_window_days"]
    assert (param.type, param.unit, param.group, param.section) == ("integer", "days", "admin", "security")
    assert (param.minimum, param.maximum) == (Decimal("1"), Decimal("365"))
    assert param.used_by == "app.b2b.cancel_loss"
