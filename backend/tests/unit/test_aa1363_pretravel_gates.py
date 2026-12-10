"""AA-1363 (bk-094) without a database: the pre-travel hard gates.

- the travel plan: ``on_trip`` re-checks the supply and needs the reconfirmation (both reasons, both named in the
  notice); ``pre_departure`` stays blocked ``not_booked`` while a line is open;
- the two day counts are policy parameters with guides; the alert job kind is registered, scheduled once per UTC day,
  ids-only payloads;
- the voucher download refusals, in order (payment first, then the open lines); the agency route keeps 1.22.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from app.b2b import vouchers
from app.jobs import kinds
from app.jobs.worker import PermanentError
from app.ops import lifecycle, open_lines_alert, travel_gates
from app.pricing import policy_guides, policy_params
from tests.unit.fakes import POLICY_SEED

TODAY = date(2027, 5, 10)


def _facts(**over: Any) -> travel_gates.CaseFacts:
    base: dict[str, Any] = {
        "id": "case-1",
        "code": "TC-000101",
        "status": "pre_departure",
        "channel": "b2b",
        "start_date": TODAY,
        "end_date": TODAY + timedelta(days=4),
        "supply_state": "booked",
    }
    return travel_gates.CaseFacts(**{**base, **over})


@pytest.mark.parametrize(
    ("over", "moves", "blocked"),
    [
        ({}, ["on_trip"], None),
        ({"supply_state": "confirming", "blocking": ("desk_open L2",)}, [], ("on_trip", ("not_booked",))),
        ({"unreconfirmed": ("SB-000201",)}, [], ("on_trip", ("not_reconfirmed",))),
        (
            {"supply_state": "confirming", "unreconfirmed": ("SB-000201",)},
            [],
            ("on_trip", ("not_booked", "not_reconfirmed")),
        ),
        ({"start_date": TODAY + timedelta(days=1), "unreconfirmed": ("SB-000201",)}, [], None),  # not the day yet
        ({"status": "confirmed", "supply_state": "confirming"}, [], ("on_trip", ("not_booked",))),
        ({"status": "confirmed", "start_date": TODAY + timedelta(days=5), "supply_state": "confirming"}, [],
         ("pre_departure", ("not_booked",))),
    ],
)  # fmt: skip
def test_the_travel_gates(over: dict[str, Any], moves: list[str], blocked: Any) -> None:
    out = travel_gates.plan(_facts(**over), TODAY, 14)
    assert out.moves == moves and out.blocked == blocked


def test_the_lifecycle_reads_the_moved_plan() -> None:
    assert lifecycle.plan is travel_gates.plan and lifecycle.CaseFacts is travel_gates.CaseFacts
    assert "supplier_reconfirm_days" in lifecycle.POLICY_KEYS


def test_the_notice_names_the_blocking_lines_and_the_bookings_to_reconfirm() -> None:
    facts = _facts(blocking=tuple(f"desk_open L{n}" for n in range(12)), unreconfirmed=("SB-000201",))
    title, message = travel_gates.gate_text(facts, "on_trip", ("not_booked", "not_reconfirmed"), "pre_departure")
    assert title.startswith("TC-000101 cannot move to On trip: lines or suppliers not all confirmed")
    assert "Blocking: desk_open L0" in message and "desk_open L9" in message and "desk_open L10" not in message
    assert "Reconfirm with the supplier: SB-000201." in message


def test_blocker_sentences() -> None:
    assert travel_gates.blocking_text("desk_open L2") == "line L2 is still on the B2B desk"
    assert travel_gates.blocking_text("tour_no_parts T1") == "tour line T1 has no confirmed supplier booking"
    assert travel_gates.blocking_text("booking_waiting SB-000301") == "SB-000301 waits for the supplier"
    assert travel_gates.blocking_text("part_not_booked T1 day 2") == "tour component T1 day 2 has no supplier booking"
    assert travel_gates.blocking_text("other X") == "X is not ready"


def test_the_day_counts_are_policy_parameters_with_guides() -> None:
    for key, seed, bounds in (("supplier_reconfirm_days", "7", (D(1), D(30))), ("open_lines_alert_days", "14",
                                                                                (D(1), D(60)))):  # fmt: skip
        p = policy_params.PARAMS[key]
        assert (p.type, p.unit, p.group, p.section) == ("integer", "days", "pricing", "operations")
        assert (p.minimum, p.maximum) == bounds and POLICY_SEED[key] == seed
        assert set(policy_guides.GUIDES[key]) == {"en", "vi"}
    assert travel_gates.RECONFIRM_DAYS == "supplier_reconfirm_days"
    assert open_lines_alert.ALERT_DAYS == "open_lines_alert_days"


def test_the_alert_kind_is_registered() -> None:
    assert open_lines_alert.KIND == "bk_open_lines_alert" == lifecycle.ALERT_KIND
    assert kinds.EXPECTED_SECONDS[open_lines_alert.KIND] <= 300
    assert open_lines_alert.KIND not in kinds.DEPLOY_GATE_EXEMPT
    assert open_lines_alert.HANDLERS == {open_lines_alert.KIND: open_lines_alert.handle}


class FakePool:
    def __init__(self) -> None:
        self.inserts: list[tuple[Any, ...]] = []

    async def fetchval(self, sql: str, *args: Any) -> str | None:
        assert "INSERT INTO booking.job" in sql
        self.inserts.append(args)
        return f"job-{len(self.inserts)}"


@pytest.mark.asyncio
async def test_the_alert_is_queued_once_per_utc_day_with_an_ids_only_payload() -> None:
    clock = {"now": datetime(2027, 5, 10, 0, 30, tzinfo=UTC)}
    hook = open_lines_alert.OpenLinesDailySchedule(now=lambda: clock["now"])
    pool = FakePool()
    assert await hook(pool) == []
    clock["now"] = datetime(2027, 5, 10, lifecycle.SCHEDULE_UTC_HOUR, 5, tzinfo=UTC)
    assert await hook(pool) == ["job-1"]
    assert pool.inserts[0][0] == "bk_open_lines_alert" and json.loads(pool.inserts[0][1]) == {"trigger": "schedule"}
    assert pool.inserts[0][2] == "bk_open_lines_alert:2027-05-10"
    assert await hook(pool) == [] and len(pool.inserts) == 1


@pytest.mark.parametrize(
    "payload",
    [{"case_ids": "x"}, {"case_ids": []}, {"case_ids": ["TC-000101"]}, {"case_ids": ["0"] * 51}],
)
def test_case_ids_are_trip_case_uuids(payload: dict[str, Any]) -> None:
    with pytest.raises(PermanentError):
        open_lines_alert._case_ids(payload)  # noqa: SLF001


def test_the_alert_text() -> None:
    row = {
        "code": "TC-000102",
        "start_date": TODAY + timedelta(days=1),
        "blocking": ["desk_open L2", "booking_waiting SB-000301"],
        "unreconfirmed": ["SB-000302"],
    }
    title, message, lines = open_lines_alert.alert_text(row, TODAY)
    assert title == "TC-000102: 3 open line(s), travel in 1 day"
    assert lines == [
        "line L2 is still on the B2B desk",
        "SB-000301 waits for the supplier",
        "SB-000302 not reconfirmed before travel",
    ]
    assert message.startswith(f"Travel starts {(TODAY + timedelta(days=1)).isoformat()}. Close these")
    assert open_lines_alert.alert_text({**row, "start_date": TODAY}, TODAY)[0].endswith("travel today")
    assert open_lines_alert.alert_text({**row, "blocking": [], "unreconfirmed": []}, TODAY)[2] == []


@pytest.mark.parametrize(
    ("waiting", "refused"),
    [
        ([], None),
        (["date"], None),
        (["cancelled"], None),
        (["payment", "suppliers", "date"], "voucher_unpaid"),
        (["suppliers"], "voucher_lines_open"),
    ],
)
def test_the_staff_download_refusals(waiting: list[str], refused: str | None) -> None:
    got = vouchers.refusal({"status": "waiting" if waiting else "issued", "waiting_for": waiting})
    assert (got[0] if got else None) == refused
