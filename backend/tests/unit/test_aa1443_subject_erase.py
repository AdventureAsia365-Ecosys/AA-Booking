"""AA-1443 (GL-28): the Booking subject erasure without a database (the real SQL runs in
tests/integration/test_aa1443_subject_erase.py). Plan hash, subject resolution, guards, the DRY RUN / apply / verify
flow, refusals with their audit row, and the CLI argument checks. All ids are invented constants."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

import pytest

from app.catalog import liveness
from app.retention import subject_erase as se
from tests.unit.fakes import VIEW_READY_FRAGMENT, ScriptedConn

CASE = uuid.UUID("00000000-0000-4000-8000-000001443101")
INBOX = uuid.UUID("00000000-0000-4000-8000-000001443102")
TENANT = uuid.UUID("00000000-0000-4000-8000-000001443103")
OPENING = uuid.UUID("00000000-0000-4000-8000-000001443104")
DIGEST = "d" * 32


@pytest.fixture(autouse=True)
def _fresh_cache() -> None:
    liveness.reset_cache()


class Conn(ScriptedConn):
    """ScriptedConn whose UPDATEs report a row count (``rows`` per call, in order)."""

    def __init__(self, rows: int = 1) -> None:
        super().__init__()
        self.rows = rows
        self.left = False  # after the apply, the plan finds nothing

    async def execute(self, sql: str, *args: Any) -> str:
        self._answer(sql, args)
        flat = " ".join(sql.split())
        if flat.startswith("UPDATE booking.inbox_events"):
            self.left = True
            return f"UPDATE {len(args[0])}"
        if flat.startswith("UPDATE "):
            return f"UPDATE {self.rows}"
        return "OK"


def scripted(
    *, rows: int = 1, tenants: list[uuid.UUID] | None = None, pilot: bool = False, synthetic: bool = True,
    b2c: bool = False,
) -> Conn:  # fmt: skip
    """A b2b case of one synthetic agency by default (``b2c``: a b2c case, no agency)."""
    c = Conn(rows)
    c.on(VIEW_READY_FRAGMENT, True)
    c.on("FROM catalog.v_tenant_account_v1", {"is_pilot": pilot, "is_synthetic": synthetic})
    agencies = [] if b2c else (tenants if tenants is not None else [TENANT])
    c.on("WITH given AS", {"cases": [CASE], "inbox": [INBOX], "tenants": agencies, "b2c": [CASE] if b2c else []})
    c.on("SELECT count(*)::int AS n", lambda *_: {"n": 0 if c.left else rows, "digest": DIGEST})
    c.on("SELECT count(*)::int FROM booking.", 2)
    c.on("FROM booking.inbox_events e,", [{"id": INBOX, "status": "processed", "payload": '{"customer": {}}',
                                            "error": None}] * rows)  # fmt: skip
    c.on("action = 'subject.erase_dry_run'", OPENING)
    return c


def audit_actions(c: ScriptedConn) -> list[str]:
    return [args[3] for args in c.sql("INSERT INTO booking.audit_logs")]


def test_plan_hash_binds_the_subject_and_ignores_order() -> None:
    subject = se.Subject([CASE], [INBOX], [])
    t = [{"table": "a", "action": "redact", "rows": 1, "digest": DIGEST}, {"table": "b", "action": "keep",
                                                                           "rows": 2, "digest": None}]  # fmt: skip
    lines = sorted(f"{x['table']}|{x['action']}|{x['rows']}|{x['digest'] or ''}" for x in t)
    expected = hashlib.sha256("\n".join([f"{se.CONTRACT}|{CASE}|{INBOX}", *lines]).encode()).hexdigest()
    assert se.plan_hash(subject, t) == expected == se.plan_hash(subject, list(reversed(t)))
    assert se.plan_hash(se.Subject([CASE], [], []), t) != expected


def test_every_statement_reads_the_subject_row_only() -> None:
    for step in se.STEPS:
        assert "p.cases" in step.where or "p.inbox" in step.where
        assert step.update.startswith(f"UPDATE {step.table} SET ") and se.SUBJECT in step.update
    assert "$1" not in "".join(s.where for s in se.STEPS)  # parameters only through the subject row
    assert se.STEPS[-1].table == "booking.audit_logs"  # the audit rows last
    sql = se.digest_sql("booking.trip_cases", "id = ANY (p.cases)", "updated_at")
    assert "md5(" in sql and "AT TIME ZONE 'UTC'" in sql and se.SUBJECT in sql
    assert "''" in se.digest_sql("booking.inbox_events", se.INBOX_WHERE, None)


@pytest.mark.asyncio
async def test_dry_run_counts_and_writes_one_audit_row() -> None:
    c = scripted(b2c=True)
    report = await se.run(c, [CASE], [], "dry_run")
    assert report["status"] == "ok" and se.HASH_RE.match(report["plan_hash"])
    tables = {t["table"]: t for t in report["tables"]}
    assert tables["booking.trip_cases"]["rows"] == 1 and "digest" not in tables["booking.trip_cases"]
    assert tables["booking.retired_b2c_record"] == {
        "table": "booking.retired_b2c_record",
        "action": "manual",
        "rows": 1,
    }
    assert tables["booking.agency_invoice"] == {"table": "booking.agency_invoice", "action": "keep", "rows": 2}
    assert audit_actions(c) == ["subject.erase_dry_run"]
    after = json.loads(c.sql("INSERT INTO booking.audit_logs")[0][7])
    assert after["trip_case_ids"] == [str(CASE)] and after["plan_hash"] == report["plan_hash"]
    assert not [s for s, _ in c.calls if s.startswith("UPDATE ")]  # nothing changed


@pytest.mark.asyncio
async def test_apply_redacts_the_planned_rows_and_records_before_after() -> None:
    dry = await se.run(scripted(), [CASE], [INBOX], "dry_run")
    c = scripted()
    report = await se.run(c, [CASE], [INBOX], "apply", expected=dry["plan_hash"], apply_enabled=True)
    assert report["status"] == "ok", report
    assert report["dry_run_audit_id"] == str(OPENING)
    assert c.sql("SELECT set_config($1, $2, true)") == [(se.ERASE_SETTING, str(OPENING))]
    assert all(t["rows_after"] == 0 for t in report["tables"] if t["action"] == "redact")
    assert audit_actions(c) == ["subject.erased"]


@pytest.mark.parametrize(
    ("expected", "code"),
    [("not-a-hash", "approval_missing"), ("f" * 64, "plan_changed")],
)
@pytest.mark.asyncio
async def test_apply_refusals_write_only_the_refusal(expected: str, code: str) -> None:
    c = scripted()
    report = await se.run(c, [CASE], [], "apply", expected=expected, apply_enabled=True)
    assert report["status"] == "refused" and report["error_code"] == code
    assert audit_actions(c) == ["subject.erase_refused"]
    assert not c.sql("SELECT set_config($1, $2, true)")


@pytest.mark.asyncio
async def test_apply_without_a_dry_run_row_is_refused() -> None:
    c = scripted().on("action = 'subject.erase_dry_run'", None)
    report = await se.run(c, [CASE], [], "apply", expected="a" * 64, apply_enabled=True)
    assert report["error_code"] == "dry_run_missing"


@pytest.mark.asyncio
async def test_apply_rolls_back_when_a_statement_touches_other_rows() -> None:
    dry = await se.run(scripted(), [CASE], [INBOX], "dry_run")
    c = scripted()
    c.rows = 5  # the UPDATEs answer 5 rows, the plan said 1
    with pytest.raises(RuntimeError, match="touched 5 rows, planned 1"):
        await se.run(c, [CASE], [INBOX], "apply", expected=dry["plan_hash"], apply_enabled=True)


@pytest.mark.parametrize(("pilot", "account"), [(True, True), (False, False)])
@pytest.mark.asyncio
async def test_outside_prod_an_apply_never_touches_the_pilot_or_an_unheld_agency(pilot: bool, account: bool) -> None:
    c = scripted(tenants=[TENANT], pilot=pilot)
    if not account:
        c.on("FROM catalog.v_tenant_account_v1", None)
    dry = await se.run(c, [CASE], [], "dry_run")
    assert dry["status"] == "ok"  # a DRY RUN still shows the plan
    report = await se.run(c, [CASE], [], "apply", expected=dry["plan_hash"], apply_enabled=True)
    assert report["error_code"] == "pilot_refused"
    prod = await se.run(scripted(tenants=[TENANT], pilot=pilot), [CASE], [], "apply", expected=dry["plan_hash"],
                        prod=True, apply_enabled=True)  # fmt: skip
    assert prod["status"] == "ok"


@pytest.mark.parametrize(
    "conn",
    [
        lambda: scripted(synthetic=False),  # a real agency on Dev
        lambda: scripted(b2c=True),  # a b2c case has no synthetic marker
        lambda: scripted(tenants=[]),  # no agency case at all
    ],
    ids=["real_agency", "b2c", "no_agency"],
)
@pytest.mark.asyncio
async def test_outside_prod_an_apply_needs_a_synthetic_agency(conn: Any) -> None:
    dry = await se.run(conn(), [CASE], [], "dry_run")
    c = conn()
    report = await se.run(c, [CASE], [], "apply", expected=dry["plan_hash"], apply_enabled=True)
    assert report["status"] == "refused" and report["error_code"] == "not_synthetic"
    assert audit_actions(c) == ["subject.erase_refused"] and not c.sql("SELECT set_config($1, $2, true)")
    ok = await se.run(conn(), [CASE], [], "apply", expected=dry["plan_hash"], prod=True, apply_enabled=True)
    assert ok["status"] == "ok", ok  # prod erases a real traveller


@pytest.mark.parametrize("prod", [False, True])
@pytest.mark.asyncio
async def test_an_apply_needs_the_switch_in_every_environment(prod: bool) -> None:
    dry = await se.run(scripted(), [CASE], [], "dry_run")
    c = scripted()
    report = await se.run(c, [CASE], [], "apply", expected=dry["plan_hash"], prod=prod)
    assert report["status"] == "refused" and report["error_code"] == "apply_disabled"
    assert not [s for s, _ in c.calls if s.startswith("UPDATE ")]
    assert (await se.run(scripted(), [CASE], [], "dry_run"))["status"] == "ok"  # a DRY RUN never needs it


def test_the_switch_reads_like_the_settings() -> None:
    assert se.APPLY_FLAG == "TENANT_ERASE_APPLY_ENABLED"
    assert se.apply_enabled({se.APPLY_FLAG: " TRUE "}) and se.apply_enabled({se.APPLY_FLAG: "1"})
    assert not se.apply_enabled({}) and not se.apply_enabled({se.APPLY_FLAG: "false"})


@pytest.mark.asyncio
async def test_unknown_or_empty_subject_is_refused() -> None:
    c = scripted().on("WITH given AS", {"cases": [], "inbox": [], "tenants": []})
    assert (await se.run(c, [CASE], [], "dry_run"))["error_code"] == "unknown_subject"
    assert (await se.run(scripted(), [], [], "dry_run"))["error_code"] == "unknown_subject"


@pytest.mark.asyncio
async def test_verify_ok_only_when_nothing_is_left() -> None:
    c = scripted(rows=0)
    assert (await se.run(c, [CASE], [], "verify"))["status"] == "ok"
    assert audit_actions(c) == ["subject.erase_verified"]
    left = await se.run(scripted(rows=1), [CASE], [], "verify")
    assert left["status"] == "refused" and left["error_code"] == "census_not_zero"


@pytest.mark.parametrize(
    "argv",
    [["--trip-case", "nope"], [], ["--trip-case", str(CASE), "--mode", "apply"]],
)
def test_cli_refuses_bad_arguments(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert se.main(argv) == 2
    assert "error" in json.loads(capsys.readouterr().out)


def test_cli_needs_a_database_url(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert se.main(["--inbox-event", str(INBOX)]) == 2
    assert json.loads(capsys.readouterr().out) == {"error": "DATABASE_URL not set"}
