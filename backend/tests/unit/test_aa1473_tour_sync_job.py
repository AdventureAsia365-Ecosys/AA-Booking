"""AA-1473: Booking's tour sync checks as the scheduled job ``bk_tour_sync_check`` (app/ops/tour_sync.py) and the
soft-key orphan checks generated from the contract register (app/ops/soft_keys.py), without a database.

- every shipped check file loads (header, one read-only SELECT, no ``' | '`` in a header value);
- the generated soft-key files equal a fresh render of the register copy (docs/contracts/rules/soft-keys.v1.json);
- a run: one READ ONLY transaction under the statement timeout, counts summed, a gated count above 0 is FAIL, an
  ungated one INFO, a failing query raises (the runner retries);
- the schedule queues one run per slot, and none while ``catalog.v_tour`` is not readable.
Invented table names and keys only.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.jobs.queue import Job
from app.ops import soft_keys, tour_sync

ROOT = Path(__file__).resolve().parents[3]
HEAD = "-- id: {id}\n-- service: booking\n-- compares: c\n-- needs_empty_queue: yes\n-- repair: r\n"


class Conn:
    """Answers each check query with the rows given for a fragment of its SQL; records the transaction mode."""

    def __init__(self, answers: dict[str, list[dict[str, Any]]], fail: str | None = None) -> None:
        self.answers = answers
        self.fail = fail
        self.executed: list[str] = []
        self.readonly: list[bool] = []

    @asynccontextmanager
    async def transaction(self, readonly: bool = False, **_: Any):
        self.readonly.append(readonly)
        yield self

    async def execute(self, sql: str, *args: Any) -> str:
        self.executed.append(sql)
        return "SET"

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        if self.fail and self.fail in sql:
            raise RuntimeError("relation does not exist")
        return next((rows for frag, rows in self.answers.items() if frag in sql), [{"count": 0}])

    @asynccontextmanager
    async def acquire(self):
        yield self


def _write(folder: Path, name: str, text: str) -> Path:
    p = folder / name
    p.write_text(text, encoding="utf-8")
    return p


# ── the shipped files ────────────────────────────────────────────────────────────────────────────────────────────


def test_every_shipped_check_loads_with_a_unique_id() -> None:
    checks = tour_sync.load_all()
    assert len({c.id for c in checks}) == len(checks)
    assert "booking_live_tour_without_plan" in {c.id for c in checks}
    # only the generated orphan counts and the price list of AA-1493 (a person decides) are ungated: reported, never a
    # FAIL of the tour sync check
    reported = {p.stem for p in tour_sync.CHECKS_DIR.glob("soft_key_*.sql")}
    assert {c.id for c in checks if not c.gate} <= reported | {"booking_provisional_price_before_replace"}


def test_the_generated_soft_key_checks_match_the_register_copy() -> None:
    assert soft_keys.drift() == []
    register = json.loads(soft_keys.REGISTER.read_text(encoding="utf-8"))
    ids = {k["id"] for k in register["keys"] if k["consumer"] == "booking"}
    assert "soft_key_trip_plans_tour" in ids
    assert ids == {p.stem for p in tour_sync.CHECKS_DIR.glob("soft_key_*.sql")}


@pytest.mark.parametrize(
    "text",
    [
        "SELECT 1 AS count",
        HEAD.format(id="other") + "SELECT 1 AS count",
        HEAD.format(id="x").replace("service: booking", "service: cis") + "SELECT 1 AS count",
        HEAD.format(id="x").replace(": yes", ": maybe") + "SELECT 1 AS count",
        HEAD.format(id="x") + "-- gate: sometimes\nSELECT 1 AS count",
        HEAD.format(id="x").replace("-- repair: r", "-- repair: a | b") + "SELECT 1 AS count",
        HEAD.format(id="x") + "DELETE FROM booking.invented_table",
        HEAD.format(id="x") + "SELECT 1 AS count; SELECT 2 AS count",
        HEAD.format(id="x") + "WITH g AS (UPDATE booking.invented_table SET a = 1 RETURNING 1) SELECT count(*) FROM g",
    ],
)
def test_a_bad_definition_is_refused(tmp_path: Path, text: str) -> None:
    with pytest.raises(tour_sync.CheckDefinitionError):
        tour_sync.load(_write(tmp_path, "x.sql", text))


def test_a_quoted_keyword_and_a_trailing_semicolon_are_fine(tmp_path: Path) -> None:
    c = tour_sync.load(
        _write(tmp_path, "x.sql", HEAD.format(id="x") + "SELECT count(*) AS count FROM t WHERE a = 'delete';")
    )
    assert c.sql.endswith("'delete'") and c.gate and c.needs_empty_queue and c.datasets == ()


def test_render_refuses_unsafe_names() -> None:
    good = {
        "id": "soft_key_invented_rows",
        "consumer": "booking",
        "table": "booking.invented_rows",
        "columns": ["k1"],
        "targets": [{"view": "catalog.v_invented", "columns": ["k1"]}],
        "gate": False,
        "compares": "every invented row names a known key",
        "repair": "ask the tech lead",
    }
    text = soft_keys.render(good)
    assert "-- gate: no" in text and "NOT EXISTS (SELECT 1 FROM catalog.v_invented t0 WHERE t0.k1 = s.k1)" in text
    for field, value in [
        ("table", "booking.rows; DROP TABLE x"),
        ("columns", ["k1 OR 1=1"]),
        ("targets", [{"view": "catalog.v_x", "columns": ["a", "b"]}]),
        ("id", "orphans"),
        ("gate", "no"),
        ("repair", "line one\nline two"),
    ]:
        with pytest.raises(soft_keys.RegisterError):
            soft_keys.render({**good, field: value})


def test_drift_names_a_hand_edit_and_a_stray_file(tmp_path: Path) -> None:
    register = tmp_path / "soft-keys.v1.json"
    register.write_text(soft_keys.REGISTER.read_text(encoding="utf-8"), encoding="utf-8")
    folder = tmp_path / "checks"
    folder.mkdir()
    for name, text in soft_keys.expected_files(json.loads(register.read_text(encoding="utf-8"))).items():
        _write(folder, name, text)
    assert soft_keys.drift(register, folder) == []
    _write(folder, "soft_key_trip_plans_tour.sql", "-- edited by hand\n")
    _write(folder, "soft_key_gone_rows.sql", "-- left over\n")
    assert soft_keys.drift(register, folder) == [
        "soft_key_gone_rows.sql: not in the register (delete it)",
        "soft_key_trip_plans_tour.sql: differs from the register",
    ]


# ── a run ────────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    _write(
        tmp_path, "a_gated.sql", HEAD.format(id="a_gated") + "-- datasets: catalogue\nSELECT 1 AS count FROM gated_t"
    )
    _write(tmp_path, "b_grouped.sql", HEAD.format(id="b_grouped") + "SELECT n AS count FROM grouped_t")
    _write(tmp_path, "soft_key_c.sql", HEAD.format(id="soft_key_c") + "-- gate: no\nSELECT 1 AS count FROM orphan_t")
    return tmp_path


@pytest.mark.asyncio
async def test_a_clean_run_passes_in_one_read_only_transaction(folder: Path) -> None:
    conn = Conn({})
    out = await tour_sync.run(conn, folder)  # type: ignore[arg-type]
    assert out["result"] == "PASS" and out["failed"] == 0 and out["checked"] == 3
    assert conn.readonly == [True]
    assert conn.executed == [f"SET LOCAL statement_timeout = {tour_sync.STATEMENT_TIMEOUT_MS}"]
    assert out["checks"][0] == {"id": "a_gated", "count": 0, "result": "PASS", "gate": True, "datasets": "catalogue"}


@pytest.mark.asyncio
async def test_gated_counts_fail_ungated_counts_inform_and_groups_are_summed(folder: Path) -> None:
    conn = Conn({"gated_t": [{"count": 0}], "grouped_t": [{"count": 2}, {"count": 3}], "orphan_t": [{"count": 7}]})
    out = await tour_sync.run(conn, folder)  # type: ignore[arg-type]
    assert out["result"] == "FAIL" and out["failed"] == 1
    assert [(c["id"], c["count"], c["result"]) for c in out["checks"]] == [
        ("a_gated", 0, "PASS"),
        ("b_grouped", 5, "FAIL"),
        ("soft_key_c", 7, "INFO"),
    ]


@pytest.mark.asyncio
async def test_only_orphans_never_fail_the_run(folder: Path) -> None:
    out = await tour_sync.run(Conn({"orphan_t": [{"count": 4}]}), folder)  # type: ignore[arg-type]
    assert out["result"] == "PASS" and out["checks"][2]["result"] == "INFO"


@pytest.mark.asyncio
async def test_a_failing_query_raises_so_the_job_is_retried(folder: Path) -> None:
    with pytest.raises(RuntimeError):
        await tour_sync.run(Conn({}, fail="grouped_t"), folder)  # type: ignore[arg-type]


@pytest.mark.parametrize("rows", [[], [{"n": 1}]])
@pytest.mark.asyncio
async def test_a_query_without_a_count_row_is_refused(folder: Path, rows: list[dict[str, Any]]) -> None:
    with pytest.raises(tour_sync.CheckDefinitionError):
        await tour_sync.run(Conn({"gated_t": rows}), folder)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_the_handler_names_the_trigger(monkeypatch: pytest.MonkeyPatch, folder: Path) -> None:
    monkeypatch.setattr(tour_sync, "CHECKS_DIR", folder)
    job = Job(id="j1", kind=tour_sync.KIND, payload={"trigger": "schedule"}, attempt=1, max_attempts=3)
    out = await tour_sync.handle(Conn({}), job)  # type: ignore[arg-type]
    assert out["trigger"] == "schedule" and out["result"] == "PASS"


# ── the schedule ─────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_one_run_per_slot_and_none_while_the_catalogue_is_unreadable(monkeypatch: pytest.MonkeyPatch) -> None:
    ready = {"value": False}
    queued: list[tuple[str, str | None]] = []

    async def view_ready(_conn: Any, view: Any) -> bool:
        assert view.qualified == "catalog.v_tour"
        return ready["value"]

    async def enqueue(_pool: Any, kind: str, payload: dict[str, Any], **kw: Any) -> str:
        queued.append((kind, kw["idempotency_key"]))
        assert payload == {"trigger": "schedule"} and kw["created_by"] == tour_sync.SCHEDULER
        return f"job{len(queued)}"

    monkeypatch.setattr(tour_sync.liveness, "view_ready", view_ready)
    monkeypatch.setattr(tour_sync.queue, "enqueue", enqueue)
    now = {"at": datetime(2026, 12, 24, 1, 0, tzinfo=UTC)}
    hook = tour_sync.CheckSchedule(now=lambda: now["at"])
    assert await hook(Conn({})) is None and queued == []  # type: ignore[arg-type]
    ready["value"] = True
    assert await hook(Conn({})) == "job1"  # type: ignore[arg-type]
    assert await hook(Conn({})) is None  # type: ignore[arg-type]  # same slot: not again
    now["at"] += timedelta(seconds=tour_sync.SLOT_SECONDS)
    assert await hook(Conn({})) == "job2"  # type: ignore[arg-type]
    assert [k for _, k in queued] == [tour_sync.schedule_key(now["at"] - timedelta(seconds=tour_sync.SLOT_SECONDS)),
                                      tour_sync.schedule_key(now["at"])]  # fmt: skip
    assert all(kind == "bk_tour_sync_check" for kind, _ in queued)
