"""AA-1446 (the business owner's pricing request of 18/12/2026) on a real PostgreSQL, as role ``booking``:

1. A two-year price version with one-year ranges is accepted, submitted and approved; a range over one year and a
   version over two years are refused; overlapping ranges are refused; a gap between ranges comes back as a warning.
2. "Repeat for next year" makes a draft of the same tour with every range one calendar year on, ready to edit.
3. The three settings are pricing policy values: a new approved version of them changes the accepted span and the
   reminder steps at once (no deploy), and the season range table bound no longer stops a longer range.
4. The daily reminder under a clock override: at 60, 30 and 7 days before the last travel day each step is announced
   once (a second run the same day writes nothing) and mailed once (a fake sender stands in for SES).

Names, places and amounts are invented; the shared price chain fixtures make the tour and the pricing rule."""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal

import asyncpg
import pytest

from app import mailer
from app.catalog import price_version_expiry, price_version_repeat, price_versions, trip_plan_sync
from app.errors import Invalid
from app.jobs.queue import Job
from app.pricing import seasons_admin
from app.supply.contract_expiry_mail import Mailer
from tests.integration.price_versions_helper import purge_price_versions
from tests.integration.test_aa1029_price_chain import (  # noqa: F401 — fixtures used by name
    CHECKER,
    MAKER,
    STAFF_TOUR,
    TODAY,
    _rule,
    _staff,
    _tours,
    admin,
    pool,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Y = TODAY.year + 2  # a future year: nothing of today's data prices it
POLICY_MAKER = "it-1446-policy"


def _row(first: date, last: date, amount: str = "900", **over: object) -> dict[str, object]:
    row: dict[str, object] = {"channel": "b2b", "season": None, "valid_from": first, "valid_to": last,
                              "pax_min": 2, "pax_max": 2, "currency": "USD", "amount": Decimal(amount)}  # fmt: skip
    row.update(over)
    return row


async def _plan(admin: asyncpg.Connection, pool: asyncpg.Pool) -> str:  # noqa: F811
    await _tours(admin)
    await trip_plan_sync.run(pool)
    await _rule(pool)
    return str(await admin.fetchval("SELECT id FROM booking.trip_plans WHERE source_id = $1", STAFF_TOUR))


async def _draft(conn: asyncpg.Connection, first: date, last: date, rows: list[dict[str, object]]) -> dict:
    draft = await price_versions.create_draft(
        conn, _staff(MAKER), STAFF_TOUR, {"copy_from": "none", "travel_from": first, "travel_to": last}
    )
    body = {"label": "Invented two-year prices", "travel_from": first, "travel_to": last, "items": rows}
    return await price_versions.save_draft(conn, _staff(MAKER), draft["id"], body)


async def _policy(admin: asyncpg.Connection, key: str, value: object, unit: str) -> None:  # noqa: F811
    """A new approved version of ``key`` in force from today (maker and checker invented)."""
    last = await admin.fetchrow(
        "SELECT id, version_no FROM booking.pricing_policy WHERE param_key = $1 ORDER BY version_no DESC LIMIT 1", key
    )
    pid = await admin.fetchval(
        "INSERT INTO booking.pricing_policy (param_key, version_no, value, unit, effective_from, reason, replaces_id,"
        " created_by) VALUES ($1, $2, $3::jsonb, $4, $5, 'invented settings check', $6, $7) RETURNING id",
        key,
        last["version_no"] + 1,
        json.dumps(value),
        unit,
        TODAY,
        last["id"],
        POLICY_MAKER,
    )
    await admin.execute(
        "INSERT INTO booking.pricing_policy_events (policy_id, maker, event, actor) VALUES"
        " ($1, $2, 'submitted', $2), ($1, $2, 'approved', $3)",
        pid,
        POLICY_MAKER,
        CHECKER,
    )


async def _clean(admin: asyncpg.Connection, plan: str | None) -> None:  # noqa: F811
    await admin.execute("DELETE FROM booking.notifications WHERE type = $1", price_version_expiry.NOTIFICATION_TYPE)
    await admin.execute(
        "DELETE FROM booking.pricing_policy_events WHERE policy_id IN"
        " (SELECT id FROM booking.pricing_policy WHERE created_by = $1)",
        POLICY_MAKER,
    )
    await admin.execute("DELETE FROM booking.pricing_policy WHERE created_by = $1", POLICY_MAKER)
    if plan:
        async with admin.transaction():
            await admin.execute("SET LOCAL ROLE bk_owner")
            await purge_price_versions(admin, [plan])


class FakeSes:
    def __init__(self) -> None:
        self.sent: list[mailer.Message] = []

    async def __call__(self, message: mailer.Message) -> str:
        self.sent.append(message)
        return f"msg-{len(self.sent)}"


async def test_two_year_version_ranges_overlap_gaps_and_repeat(admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:  # noqa: F811
    plan = await _plan(admin, pool)
    first, last = date(Y, 11, 1), date(Y + 2, 10, 31)
    year1 = _row(date(Y, 11, 1), date(Y + 1, 10, 31), "900", season="low")
    year2 = _row(date(Y + 1, 11, 1), date(Y + 2, 10, 31), "950", season="low")
    try:
        async with pool.acquire() as conn, conn.transaction():
            # A version over two years is refused when made and when saved.
            with pytest.raises(Invalid) as err:
                await price_versions.create_draft(
                    conn,
                    _staff(MAKER),
                    STAFF_TOUR,
                    {"copy_from": "none", "travel_from": first, "travel_to": last + timedelta(days=1)},  # fmt: skip
                )
            assert err.value.code == "version_too_long"
        async with pool.acquire() as conn, conn.transaction():
            draft = await _draft(conn, first, last, [year1])
            vid = draft["id"]
            # A range over one year is refused; overlapping ranges are refused (same channel, currency, pax band).
            with pytest.raises(Invalid) as err:
                over = _row(date(Y + 1, 11, 1), date(Y + 2, 11, 1))
                await price_versions.save_draft(conn, _staff(MAKER), vid, {"travel_from": first, "travel_to": last,
                                                                           "items": [year1, over]})  # fmt: skip
            assert err.value.code in ("range_too_long", "row_outside_window")
        async with pool.acquire() as conn, conn.transaction():
            with pytest.raises(Invalid) as err:
                await price_versions.save_draft(
                    conn,
                    _staff(MAKER),
                    vid,
                    {"travel_from": first, "travel_to": last, "items": [_row(date(Y + 1, 1, 1), date(Y + 2, 6, 30))]},
                )
            assert err.value.code == "range_too_long"
        async with pool.acquire() as conn, conn.transaction():
            with pytest.raises(Invalid) as err:
                await price_versions.save_draft(
                    conn, _staff(MAKER), vid,
                    {"travel_from": first, "travel_to": last,
                     "items": [year1, _row(date(Y + 1, 10, 1), date(Y + 2, 9, 30))]},
                )  # fmt: skip
            assert err.value.code == "overlapping_prices"
        # One year priced so far: the second year is a gap (a warning only).
        async with pool.acquire() as conn:
            got = await price_versions.get_version(conn, _staff(MAKER), vid)
        assert [(g["from"], g["to"]) for g in got["gaps"]] == [(date(Y + 1, 11, 1), last)]
        # Both one-year ranges: accepted, no gap, submitted and approved.
        async with pool.acquire() as conn, conn.transaction():
            saved = await price_versions.save_draft(
                conn, _staff(MAKER), vid, {"travel_from": first, "travel_to": last, "items": [year1, year2]}
            )
            assert saved["gaps"] == [] and saved["row_count"] == 2
            sent = await price_versions.submit(conn, _staff(MAKER), vid, "Invented two-year supplier prices")
            published = await price_versions.approve(conn, _staff(CHECKER, "admin"), vid, sent["diff_sha256"])
        assert published["status"] == "published"
        # Repeat of a two-year version: a draft of the same tour, every range moved on by the two whole years the
        # version spans, so it starts the day after the source ends and never re-prices the source's second year.
        async with pool.acquire() as conn, conn.transaction():
            nxt = await price_version_repeat.repeat_next_year(conn, _staff(MAKER), vid)
        assert (nxt["status"], nxt["replaces_id"], nxt["tariff_year"]) == ("draft", vid, published["tariff_year"] + 2)
        assert (nxt["travel_from"], nxt["travel_to"]) == (last + timedelta(days=1), date(Y + 4, 10, 31))
        assert nxt["travel_from"] > published["travel_to"]  # no overlap with the source
        assert [(r["valid_from"], r["valid_to"], r["amount"]) for r in nxt["items"]] == [
            (date(Y + 2, 11, 1), date(Y + 3, 10, 31), "900.00"),
            (date(Y + 3, 11, 1), date(Y + 4, 10, 31), "950.00"),
        ]
        assert await admin.fetchval(
            "SELECT count(*) FROM booking.audit_logs WHERE action = 'price_version.repeated' AND entity_id = $1::uuid",
            nxt["id"],
        ) == 1  # fmt: skip
    finally:
        await _clean(admin, plan)


async def test_settings_change_the_span_and_the_steps_without_a_deploy(
    admin: asyncpg.Connection,  # noqa: F811
    pool: asyncpg.Pool,  # noqa: F811
) -> None:
    plan = await _plan(admin, pool)
    first, last = date(Y, 11, 1), date(Y + 3, 10, 31)  # three years
    try:
        async with pool.acquire() as conn, conn.transaction():
            with pytest.raises(Invalid):
                await price_versions.create_draft(
                    conn, _staff(MAKER), STAFF_TOUR, {"copy_from": "none", "travel_from": first, "travel_to": last}
                )
        await _policy(admin, "price_version_max_years", 3, "years")
        await _policy(admin, "price_range_max_years", 2, "years")
        async with pool.acquire() as conn, conn.transaction():
            draft = await _draft(conn, first, last, [_row(date(Y, 11, 1), date(Y + 2, 10, 31))])
        assert draft["row_count"] == 1
        # The season range bound is the setting too (the table keeps a ten-year technical bound).
        async with pool.acquire() as conn, conn.transaction():
            dest = "d0000000-0000-4000-8000-000000000001"  # the catalog stub destination
            cal = await seasons_admin.create_calendar(
                conn, _staff(MAKER), {"owner_kind": "destination", "destination_id": dest, "name": "Invented Coast"}
            )
            proposed = await seasons_admin.propose_range(
                conn, _staff(MAKER), cal["id"],
                {"kind": "season", "season_code": "high", "date_from": date(Y, 1, 1), "date_to": date(Y + 1, 6, 30),
                 "note": "Invented long high season"},
            )  # fmt: skip
            assert proposed["state"] == "pending"
            raise _Rollback  # leave no calendar behind
    except _Rollback:
        pass
    finally:
        await _clean(admin, plan)
    # The reminder steps: the list follows the new steps at once.
    await _policy(admin, "price_version_reminder_days", [14, 90], "days")
    try:
        async with pool.acquire() as conn:
            listed = await price_version_expiry.ending(conn, today=TODAY)
        assert listed["steps"] == [14, 90]
    finally:
        await _clean(admin, None)


class _Rollback(Exception):  # noqa: N818 — a control-flow marker of this test
    pass


async def test_each_reminder_step_is_announced_and_mailed_once(admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:  # noqa: F811
    plan = await _plan(admin, pool)
    first, last = date(Y, 1, 1), date(Y, 12, 31)
    try:
        async with pool.acquire() as conn, conn.transaction():
            draft = await _draft(conn, first, last, [_row(first, last)])
            sent = await price_versions.submit(conn, _staff(MAKER), draft["id"], "Invented one-year prices")
            await price_versions.approve(conn, _staff(CHECKER, "admin"), draft["id"], sent["diff_sha256"])
        await admin.execute(
            "UPDATE booking.staff_users SET email = 'it-1446-maker@example.test', active = true WHERE cis_user_id = $1",
            MAKER,
        )
        ses = FakeSes()
        mail = Mailer(ses, "test", "https://booking.example.test")
        steps_seen: list[int] = []
        for offset in (75, 60, 59, 45, 30, 29, 7, 3, 0):
            day = last - timedelta(days=offset)
            job = Job(id=f"j-1446-{offset}", kind=price_version_expiry.KIND, payload={"day": day.isoformat()},
                      attempt=1, max_attempts=3)  # fmt: skip
            for _ in range(2):  # a second run the same day writes and sends nothing
                out = await price_version_expiry.handle_watch(pool, job, mail)
                steps_seen += [a["step"] for a in out["announced"]]
        assert steps_seen == [60, 30, 7]
        keys = await admin.fetch(
            "SELECT data ->> 'reminder_key' AS k, data -> 'mail' ->> 'done' AS done FROM booking.notifications"
            " WHERE type = $1 AND entity_id = $2::uuid ORDER BY (data ->> 'step')::int DESC",
            price_version_expiry.NOTIFICATION_TYPE,
            draft["id"],
        )
        assert [(r["k"], r["done"]) for r in keys] == [
            (f"ending:{last}:60", "true"),
            (f"ending:{last}:30", "true"),
            (f"ending:{last}:7", "true"),
        ]
        mine = [m for m in ses.sent if m.to == "it-1446-maker@example.test"]
        assert len(mine) == 3 and all("Lặp cho năm sau" in m.text for m in mine)
        # A later published version that follows it stops the reminders of the tour.
        async with pool.acquire() as conn:
            assert [i["id"] for i in (await price_version_expiry.ending(conn, today=last - timedelta(days=5)))["items"]]
        async with pool.acquire() as conn, conn.transaction():
            nxt = await price_version_repeat.repeat_next_year(conn, _staff(MAKER), draft["id"])
            # A one-year version repeats one year on, back to back with the source.
            assert (nxt["travel_from"], nxt["travel_to"]) == (date(Y + 1, 1, 1), date(Y + 1, 12, 31))
            sent = await price_versions.submit(conn, _staff(MAKER), nxt["id"], "Invented next-year prices")
            await price_versions.approve(conn, _staff(CHECKER, "admin"), nxt["id"], sent["diff_sha256"])
        async with pool.acquire() as conn:
            assert (await price_version_expiry.ending(conn, today=last - timedelta(days=5)))["items"] == []
    finally:
        await _clean(admin, plan)
