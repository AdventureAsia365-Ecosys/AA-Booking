"""The per-partner restore drill without a database (AA-1117, go-live gate GL-11): the footprint, the file format, the
digest, the verdict and the CLI refusals. The SQL on PostgreSQL: tests/integration/test_aa1117_partner_restore_drill.py.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

import pytest

from app.b2b import partner_restore_drill as drill
from app.b2b import tenant_erase

TENANT = uuid.UUID("00000000-0000-4000-8000-000000111701")


def test_footprint_covers_every_table_the_erasure_reads_and_the_extra_tables_once() -> None:
    tables = drill.footprint()
    names = [t.table for t in tables]
    assert names == sorted(set(names)), "one entry per table, sorted"
    assert set(names) == set(tenant_erase.CENSUS) | {t for t, _ in tenant_erase.KEPT} | set(drill.EXTRA)
    assert "booking.b2b_partners" in names
    # The money and trip records the erasure does not list (no personal data) are drilled too.
    for table in ("booking.agency_invoice_line", "booking.partner_rate_cards", "booking.departure_allotments",
                  "booking.trip_case_legs", "booking.trip_case_versions", "booking.supplier_bills",
                  "booking.outbox"):  # fmt: skip
        assert table in names, table


def test_extra_and_excluded_do_not_overlap_the_erasure_or_each_other() -> None:
    erased = set(tenant_erase.CENSUS) | {t for t, _ in tenant_erase.KEPT}
    assert not set(drill.EXTRA) & erased, "an erasure table keeps the erasure's predicate"
    assert not set(drill.EXCLUDED) & ({t.table for t in drill.footprint()}), "a table is drilled or excluded"
    assert all(reason.strip() for reason in drill.EXCLUDED.values()), "every excluded table names its reason"
    assert drill.excluded_entries() == [{"table": t, "reason": drill.EXCLUDED[t]} for t in sorted(drill.EXCLUDED)]


def test_every_extra_predicate_is_scoped_to_the_tenant() -> None:
    for table, where in drill.EXTRA.items():
        assert "$1" in where, table
        assert table.startswith("booking."), table


def test_unlisted_names_the_keyed_tables_the_drill_does_not_list() -> None:
    listed = [t.table for t in drill.footprint()] + list(drill.EXCLUDED)
    assert drill.unlisted(listed) == []
    assert drill.unlisted([*listed, "booking.zz_invented_partner_notes"]) == ["booking.zz_invented_partner_notes"]


def test_a_table_listed_by_census_and_kept_carries_one_predicate() -> None:
    census = {t: where for t, (where, _) in tenant_erase.CENSUS.items()}
    for table, where in tenant_erase.KEPT:
        if table in census:
            assert census[table] == where, table


def test_export_sql_reads_one_table_in_byte_order_with_the_tenant_parameter() -> None:
    for t in drill.footprint():
        assert t.export_sql.startswith(f"SELECT to_jsonb(t)::text AS line FROM {t.table} t WHERE ")
        assert t.export_sql.endswith('ORDER BY to_jsonb(t)::text COLLATE "C"')
        assert "$1" in t.export_sql
        assert t.temp_name == "drill_" + t.table.removeprefix("booking.")


def test_pack_and_unpack_round_trip_and_are_stable() -> None:
    lines = ['{"id": "a", "note": "invented"}', '{"id": "b", "note": "line two"}']
    blob = drill.pack(lines)
    assert drill.unpack(blob) == lines
    assert drill.pack(lines) == blob, "mtime 0: the same rows give the same bytes"
    assert drill.unpack(drill.pack([])) == []


def test_digest_is_the_sha256_of_the_joined_lines() -> None:
    assert drill.digest(["x", "y"]) == hashlib.sha256(b"x\ny").hexdigest()
    assert drill.digest([]) == hashlib.sha256(b"").hexdigest()


def _entry(table: str, manifest: int, restored: int, ok: bool = True) -> dict[str, Any]:
    return {"table": table, "manifest_rows": manifest, "restored_rows": restored, "digest_ok": ok}


def test_judge_passes_only_when_every_table_matches_and_rows_exist() -> None:
    good = drill.judge([_entry("booking.a", 2, 2), _entry("booking.b", 0, 0)])
    assert good == {"passed": True, "manifest_rows": 2, "restored_rows": 2, "mismatched_tables": [],
                    "unlisted_tables": [], "empty_footprint": False}  # fmt: skip
    short = drill.judge([_entry("booking.a", 2, 1)])
    assert short["passed"] is False and short["mismatched_tables"] == ["booking.a"]
    changed = drill.judge([_entry("booking.b", 1, 1, ok=False), _entry("booking.a", 1, 1)])
    assert changed["mismatched_tables"] == ["booking.b"]
    empty = drill.judge([_entry("booking.a", 0, 0)])
    assert empty["passed"] is False and empty["empty_footprint"] is True
    missing = drill.judge([_entry("booking.a", 2, 2)], ["booking.zz_invented"])
    assert missing["passed"] is False and missing["unlisted_tables"] == ["booking.zz_invented"]


def test_write_files_lists_every_file_in_sha256sums(tmp_path: Path) -> None:
    files = {"booking.b2b_partners": drill.pack(['{"id": "p"}'])}
    manifest = {"format": drill.FORMAT, "tables": [{"table": "booking.b2b_partners", "rows": 1}]}
    sums_digest = drill.write_files(tmp_path, manifest, files)
    sums = (tmp_path / "SHA256SUMS").read_text().splitlines()
    assert [line.split("  ")[1] for line in sums] == ["tables/booking.b2b_partners.jsonl.gz", "manifest.json"]
    for line in sums:
        want, rel = line.split("  ")
        assert hashlib.sha256((tmp_path / rel).read_bytes()).hexdigest() == want
    assert hashlib.sha256((tmp_path / "SHA256SUMS").read_bytes()).hexdigest() == sums_digest
    assert json.loads((tmp_path / "manifest.json").read_text())["format"] == "booking-partner-backup/1"


class _Tx:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    async def start(self) -> None:
        self.log.append("begin")

    async def rollback(self) -> None:
        self.log.append("rollback")


class _Conn:
    """A connection that has the partner row and one row per table; the temp tables echo what was inserted."""

    def __init__(self, *, partner: bool = True, corrupt: str | None = None, extra_keyed: tuple[str, ...] = ()) -> None:
        self.partner = partner
        self.corrupt = corrupt
        self.extra_keyed = extra_keyed
        self.log: list[str] = []
        self.loaded: dict[str, list[str]] = {}

    def transaction(self, isolation: str) -> _Tx:
        assert isolation == "repeatable_read"
        return _Tx(self.log)

    async def fetchval(self, sql: str, *args: Any) -> Any:
        assert sql == drill.PARTNER_SQL and args == (TENANT,)
        return "11111111-1111-4111-8111-111111111111" if self.partner else None

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, str]]:
        if sql == drill.KEYED_TABLES_SQL:
            assert args == (list(drill.PARTNER_KEYS),)
            names = [t.table for t in drill.footprint()] + list(drill.EXCLUDED) + list(self.extra_keyed)
            return [{"name": n} for n in sorted(names)]
        if sql.startswith("SELECT to_jsonb(t)::text AS line FROM booking."):
            table = sql.split(" FROM ", 1)[1].split(" ", 1)[0]
            return [{"line": json.dumps({"id": f"{table}-1", "note": "invented"})}]
        temp = sql.split(" FROM ", 1)[1].split(" ", 1)[0]
        rows = self.loaded.get(temp, [])
        if temp == self.corrupt:
            rows = [r.replace("invented", "changed") for r in rows]
        return [{"line": r} for r in sorted(rows)]

    async def execute(self, sql: str, *args: Any) -> str:
        self.log.append(sql.split(" (", 1)[0] if sql.startswith("CREATE") else sql.split(" SELECT", 1)[0])
        if sql.startswith("INSERT INTO "):
            temp = sql.split()[2]
            self.loaded.setdefault(temp, []).extend(json.dumps(r) for r in json.loads(args[0]))
        return "OK"


@pytest.mark.asyncio
async def test_run_drill_restores_every_table_and_always_rolls_back(tmp_path: Path) -> None:
    conn = _Conn()
    report = await drill.run_drill(conn, TENANT, tmp_path)  # type: ignore[arg-type]
    assert report["passed"] is True
    assert report["manifest_rows"] == report["restored_rows"] == len(drill.footprint())
    assert {t["table"] for t in report["tables"]} == {t.table for t in drill.footprint()}
    assert all(t["digest_ok"] for t in report["tables"])
    assert len(report["sha256sums_sha256"]) == 64
    assert conn.log[0] == "begin" and conn.log[-1] == "rollback"
    assert any(s.startswith("CREATE TEMP TABLE drill_b2b_partners") for s in conn.log)
    assert "invented" not in json.dumps(report), "the report never carries a row value"
    assert report["unlisted_tables"] == []
    assert report["excluded"] == drill.excluded_entries()
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["excluded"] == drill.excluded_entries()


@pytest.mark.asyncio
async def test_run_drill_does_not_pass_while_a_keyed_table_is_unlisted() -> None:
    conn = _Conn(extra_keyed=("booking.zz_invented_partner_notes",))
    report = await drill.run_drill(conn, TENANT)  # type: ignore[arg-type]
    assert report["passed"] is False
    assert report["unlisted_tables"] == ["booking.zz_invented_partner_notes"]
    assert report["mismatched_tables"] == []
    assert conn.log[-1] == "rollback"


@pytest.mark.asyncio
async def test_run_drill_reports_a_changed_restore() -> None:
    conn = _Conn(corrupt="drill_trip_cases")
    report = await drill.run_drill(conn, TENANT)  # type: ignore[arg-type]
    assert report["passed"] is False
    assert report["mismatched_tables"] == ["booking.trip_cases"]
    assert "sha256sums_sha256" not in report
    assert conn.log[-1] == "rollback"


@pytest.mark.asyncio
async def test_run_drill_without_a_partner_row_stops_and_rolls_back() -> None:
    conn = _Conn(partner=False)
    report = await drill.run_drill(conn, TENANT)  # type: ignore[arg-type]
    assert report == {"tenant_id": str(TENANT), "format": drill.FORMAT, "passed": False, "error": "no_partner"}
    assert conn.log == ["begin", "rollback"]


def test_cli_refuses_a_bad_tenant_and_a_missing_dsn(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    assert drill.main(["--tenant", "not-a-uuid"]) == 2
    assert json.loads(capsys.readouterr().out) == {"passed": False, "error": "bad_tenant"}
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert drill.main(["--tenant", str(TENANT)]) == 2
    assert json.loads(capsys.readouterr().out) == {"passed": False, "error": "not_configured"}
