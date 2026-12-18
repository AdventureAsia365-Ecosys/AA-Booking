"""AA-1446 (the business owner's pricing request of 18/12/2026): tour price versions up to the longest version, each
typed range up to the longest range, gaps as warnings, "Repeat for next year", and reminders before a version ends.

Done-when checked here without a database: a two-year version with one-year ranges is accepted; a range over one
year and a version over two years are refused; "repeat for next year" moves every range; the 60 / 30 / 7 day
reminders fire once each under a clock override; changing the three settings changes the accepted span and the
steps (no deploy: the values come from the pricing policy in force, never a constant). The overlap refusal and the
database side run in tests/integration/test_aa1446_price_version_spans.py. Invented tours only."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

import pytest

from app.catalog import price_version_expiry, price_version_expiry_mail, price_version_spans
from app.catalog.price_version_spans import Limits
from app.errors import Invalid, Unavailable
from app.jobs.queue import Job
from app.pricing import policy_params, policy_params_price_versions
from tests.unit.fakes import POLICY_FRAGMENT, ScriptedConn, policy_rows

SEEDED = Limits(version_years=2, range_years=1, steps=(7, 30, 60))


def _row(first: date, last: date, *, channel: str = "b2b", currency: str = "USD", pax: tuple = (2, 2)) -> dict:
    return {"channel": channel, "currency": currency, "pax_min": pax[0], "pax_max": pax[1],
            "valid_from": first, "valid_to": last, "amount": "1200.00", "season": "high"}  # fmt: skip


# ── Spans ────────────────────────────────────────────────────────────────────


def test_a_two_year_version_with_one_year_ranges_is_accepted() -> None:
    first, last = date(2026, 11, 1), date(2028, 10, 31)
    price_version_spans.check_version(first, last, SEEDED)
    rows = [_row(date(2026, 11, 1), date(2027, 10, 31)), _row(date(2027, 11, 1), date(2028, 10, 31))]
    price_version_spans.check_rows(rows, SEEDED)


def test_a_version_over_two_years_is_refused_with_its_latest_end() -> None:
    with pytest.raises(Invalid) as err:
        price_version_spans.check_version(date(2026, 11, 1), date(2028, 11, 1), SEEDED)
    assert err.value.code == "version_too_long" and "2028-10-31" in str(err.value)


def test_a_range_over_one_year_is_refused_naming_its_row() -> None:
    rows = [_row(date(2027, 1, 1), date(2027, 6, 30)), _row(date(2027, 7, 1), date(2028, 7, 1))]
    with pytest.raises(Invalid) as err:
        price_version_spans.check_rows(rows, SEEDED)
    assert err.value.code == "range_too_long" and "row 2" in str(err.value) and "2028-06-30" in str(err.value)


def test_a_leap_day_start_counts_as_28_february() -> None:
    assert price_version_spans.add_years(date(2028, 2, 29), 1) == date(2029, 2, 28)
    price_version_spans.check_range(date(2028, 2, 29), date(2029, 2, 27), SEEDED)
    with pytest.raises(Invalid):
        price_version_spans.check_range(date(2028, 2, 29), date(2029, 2, 28), SEEDED)


def test_changed_settings_change_the_accepted_span() -> None:
    longer = Limits(version_years=3, range_years=2, steps=(14,))
    price_version_spans.check_version(date(2026, 11, 1), date(2029, 10, 31), longer)
    price_version_spans.check_range(date(2027, 1, 1), date(2028, 12, 31), longer)
    shorter = Limits(version_years=1, range_years=1, steps=(14,))
    with pytest.raises(Invalid):
        price_version_spans.check_version(date(2026, 11, 1), date(2027, 11, 1), shorter)


@pytest.mark.asyncio
async def test_the_limits_are_read_from_the_policy_in_force() -> None:
    conn = ScriptedConn()
    assert await price_version_spans.load(conn, date(2026, 12, 18)) == SEEDED
    changed = ScriptedConn().on(
        POLICY_FRAGMENT,
        lambda *_: policy_rows(
            price_version_max_years="3", price_range_max_years="2", price_version_reminder_days="[45, 14, 3]"
        ),
    )
    assert await price_version_spans.load(changed, date(2026, 12, 18)) == Limits(3, 2, (3, 14, 45))


@pytest.mark.asyncio
async def test_no_value_in_force_is_503_never_a_fallback() -> None:
    rows = [r for r in policy_rows() if r["param_key"] != "price_version_max_years"]
    conn = ScriptedConn().on(POLICY_FRAGMENT, lambda *_: rows)
    with pytest.raises(Unavailable) as err:
        await price_version_spans.load(conn, date(2026, 12, 18))
    assert err.value.code == "policy_unavailable"


def test_the_three_settings_are_registered_policy_parameters() -> None:
    for key in policy_params_price_versions.KEYS:
        param = policy_params.PARAMS[key]
        assert param.section == "prices" and param.group == "pricing"
        assert param.used_by == "app.catalog.price_version_spans"
    assert policy_params.PARAMS["price_range_max_years"].cross_check(3, {"price_version_max_years": 2})
    assert policy_params.PARAMS["price_version_max_years"].cross_check(1, {"price_range_max_years": 2})
    assert policy_params.PARAMS["price_version_max_years"].cross_check(2, {"price_range_max_years": 1}) is None


# ── Gaps and the next-year copy ──────────────────────────────────────────────


def test_a_gap_between_ranges_and_at_the_ends_is_a_warning_per_series() -> None:
    rows = [
        _row(date(2027, 1, 1), date(2027, 3, 31)),
        _row(date(2027, 5, 1), date(2027, 12, 31)),
        _row(date(2027, 1, 1), date(2027, 12, 31), pax=(3, 4)),
    ]
    gaps = price_version_spans.gaps(rows, date(2027, 1, 1), date(2028, 1, 15))
    assert [(g["pax_min"], g["from"], g["to"]) for g in gaps] == [
        (2, date(2027, 4, 1), date(2027, 4, 30)),
        (2, date(2028, 1, 1), date(2028, 1, 15)),
        (3, date(2028, 1, 1), date(2028, 1, 15)),
    ]
    assert price_version_spans.gaps(rows[2:], date(2027, 1, 1), date(2027, 12, 31)) == []


def test_repeat_for_next_year_moves_every_range_and_keeps_the_rest() -> None:
    rows = [
        _row(date(2027, 1, 1), date(2027, 4, 30)),
        _row(date(2027, 5, 1), date(2027, 9, 30), channel="fixed_departure"),
        _row(date(2027, 10, 1), date(2028, 2, 28)),  # the day before 29 February 2028
        _row(date(2028, 2, 29), date(2028, 3, 31)),
    ]
    moved = price_version_spans.next_year(rows)
    assert [(r["valid_from"], r["valid_to"]) for r in moved] == [
        (date(2028, 1, 1), date(2028, 4, 30)),
        (date(2028, 5, 1), date(2028, 9, 30)),
        # Ranges move as half-open spans, so back-to-back ranges stay back to back: 29 February 2028 becomes 28
        # February 2029, the next range's first day, and the one before it ends the day before.
        (date(2028, 10, 1), date(2029, 2, 27)),
        (date(2029, 2, 28), date(2029, 3, 31)),
    ]
    assert [r["channel"] for r in moved] == ["b2b", "fixed_departure", "b2b", "b2b"]
    assert all(r["amount"] == "1200.00" for r in moved)


@pytest.mark.parametrize(
    ("first", "end", "years"),
    [
        (date(2027, 1, 1), date(2028, 1, 1), 1),  # one year (half-open end)
        (date(2027, 4, 1), date(2027, 10, 1), 1),  # one season
        (date(2026, 11, 1), date(2028, 11, 1), 2),  # two years: the copy starts the day the source ends
        (date(2027, 1, 1), date(2028, 2, 1), 2),  # thirteen months: one year on would overlap the source
        (date(2028, 2, 29), date(2029, 2, 28), 1),  # 29 February counts as 28 February
    ],
)
def test_repeat_moves_by_the_whole_years_the_version_spans(first: date, end: date, years: int) -> None:
    assert price_version_spans.repeat_years(first, end) == years
    assert price_version_spans.add_years(first, years) >= end  # never overlaps the source


def test_repeat_of_a_two_year_version_moves_every_range_two_years() -> None:
    rows = [_row(date(2026, 11, 1), date(2027, 10, 31)), _row(date(2027, 11, 1), date(2028, 10, 31))]
    moved = price_version_spans.next_year(rows, 2)
    assert [(r["valid_from"], r["valid_to"]) for r in moved] == [
        (date(2028, 11, 1), date(2029, 10, 31)),
        (date(2029, 11, 1), date(2030, 10, 31)),
    ]


# ── Reminder steps ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("days_left", "step"),
    [(61, None), (60, 60), (45, 60), (30, 30), (8, 30), (7, 7), (0, 7), (-1, None)],
)
def test_the_step_reached_is_the_smallest_at_least_the_days_left(days_left: int, step: int | None) -> None:
    assert price_version_spans.step_for(days_left, (7, 30, 60)) == step


class Store:
    """``booking.notifications`` under ``notifications_reminder_uq``: one row per version and reminder key."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], dict[str, Any]] = {}

    def insert(self, *args: Any) -> str | None:
        data = json.loads(args[6])
        key = (args[5], data["reminder_key"])
        if key in self.rows:
            return None
        self.rows[key] = data
        return f"n-{len(self.rows)}"


LAST = date(2027, 3, 31)


def _conn(store: Store, *, steps: str = "[7, 30, 60]") -> ScriptedConn:
    def ending(today: date, until: date) -> list[dict[str, Any]]:
        if not today <= LAST <= until:
            return []
        return [{"id": "v-1", "source_id": "invented-tour-1", "version_no": 3, "label": "2027 prices",
                 "travel_from": date(2026, 4, 1), "last_day": LAST, "days_left": (LAST - today).days}]  # fmt: skip

    return (
        ScriptedConn()
        .on(POLICY_FRAGMENT, lambda *_: policy_rows(price_version_reminder_days=steps))
        .on("FROM booking.price_list_versions v", ending)
        .on("FROM catalog.v_tour", [{"source_id": "invented-tour-1", "title": "Invented River Valley Trek"}])
        .on("INSERT INTO booking.notifications", store.insert)
    )


@pytest.mark.asyncio
async def test_with_a_clock_override_each_reminder_step_fires_once() -> None:
    store = Store()
    conn = _conn(store)
    fired: list[int] = []
    for offset in range(70, -3, -1):  # every day from 70 days before the end to 2 days after it, twice a day
        day = LAST - timedelta(days=offset)
        for _ in range(2):
            result = await price_version_expiry.run_watch(conn, today=day)
            fired += [a["step"] for a in result["announced"]]
    assert fired == [60, 30, 7]
    assert {k for _v, k in store.rows} == {f"ending:{LAST}:7", f"ending:{LAST}:30", f"ending:{LAST}:60"}
    first = store.rows[("v-1", f"ending:{LAST}:60")]
    assert first["page"] == price_version_expiry_mail.page("invented-tour-1", "v-1")
    assert (first["days_left"], first["step"], first["version_no"]) == (60, 60, 3)


@pytest.mark.asyncio
async def test_changed_steps_apply_on_the_next_run_without_a_deploy() -> None:
    store = Store()
    conn = _conn(store, steps="[14, 45]")
    fired = []
    for offset in range(70, -1, -1):
        result = await price_version_expiry.run_watch(conn, today=LAST - timedelta(days=offset))
        fired += [a["step"] for a in result["announced"]]
    assert fired == [45, 14]


@pytest.mark.asyncio
async def test_a_dry_run_writes_nothing() -> None:
    store = Store()
    result = await price_version_expiry.run_watch(_conn(store), today=LAST - timedelta(days=30), dry_run=True)
    assert result["announced_count"] == 1 and store.rows == {}


@pytest.mark.asyncio
async def test_the_job_without_mail_announces_and_says_mail_is_skipped() -> None:
    store = Store()
    job = Job(id="j-1", kind=price_version_expiry.KIND, payload={"day": str(LAST - timedelta(days=7))},
              attempt=1, max_attempts=3)  # fmt: skip
    out = await price_version_expiry.handle_watch(_conn(store), job, None)
    assert out["announced_count"] == 1 and out["mail"] == {"outcome": "skipped", "reason": "mail not configured"}


def test_the_e_mail_names_the_version_in_english_and_vietnamese_and_no_price() -> None:
    row = {"source_id": "invented-tour-1", "version_id": "v-1", "version_no": 3, "label": "2027 prices",
           "last_day": LAST, "days_left": 30}  # fmt: skip
    msg = price_version_expiry_mail.render(row, to="maker@example.test", environment="dev", admin_url="https://b.test")
    assert msg.subject.startswith("[Dev] Tour prices end 2027-03-31")
    assert "Repeat for next year" in msg.text and "Lặp cho năm sau" in msg.text
    assert "https://b.test/pricing/workbench?tour=invented-tour-1&tab=versions&version=v-1" in msg.text
    assert "1200" not in msg.text


@pytest.mark.asyncio
async def test_the_reminder_roles_are_the_setting_seeded_to_the_roles_that_make_price_versions() -> None:
    assert await price_version_expiry_mail.roles(ScriptedConn(), LAST) == ["admin", "contracting"]
    changed = ScriptedConn().on(
        POLICY_FRAGMENT, lambda *_: policy_rows(price_version_reminder_mail_roles='["contracting", "sales"]')
    )
    assert await price_version_expiry_mail.roles(changed, LAST) == ["contracting", "sales"]
    spec = policy_params.PARAMS[policy_params_price_versions.REMINDER_MAIL_ROLES]
    assert (spec.type, spec.section, spec.group) == ("codes", "prices", "pricing")


@pytest.mark.asyncio
async def test_the_e_mail_goes_to_the_roles_of_the_setting_and_an_empty_list_sends_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import mail_roles  # noqa: PLC0415 — only this test stubs it
    from app.supply import contract_expiry_mail  # noqa: PLC0415

    asked: list[tuple[list[str], str]] = []

    async def recipients(_conn: Any, roles: list[str], capability: str) -> list[Any]:
        asked.append((roles, capability))
        return []

    async def boxes(_pool: Any) -> None:
        return None

    monkeypatch.setattr(contract_expiry_mail, "recipients", recipients)
    monkeypatch.setattr(mail_roles, "load", boxes)

    async def send(_message: Any) -> str:
        return "msg-1"

    mail = price_version_expiry_mail.Mailer(send, "dev", "https://b.test")
    conn = ScriptedConn().on(POLICY_FRAGMENT, lambda *_: policy_rows(price_version_reminder_mail_roles='["sales"]'))
    out = await price_version_expiry_mail.run(conn, mail, today=LAST)  # type: ignore[arg-type]
    assert out["outcome"] == "no_recipients" and asked == [(["sales"], "price_version.write")]
    off = ScriptedConn().on(POLICY_FRAGMENT, lambda *_: policy_rows(price_version_reminder_mail_roles="[]"))
    out = await price_version_expiry_mail.run(off, mail, today=LAST)  # type: ignore[arg-type]
    assert out["outcome"] == "off" and len(asked) == 1
