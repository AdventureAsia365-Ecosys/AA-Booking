"""The per-partner restore drill of Booking (AA-1117, go-live gate line GL-11; root runbook
docs/ops/runbooks/tenant-restore-drill.md section "Booking").

RDS point-in-time recovery restores the whole shared database, never one agency. CIS and TripPlanner prove a
one-tenant restore with their own backup job and drill; Booking had none. This drill proves that one partner agency's
rows can be taken out of ``booking.*`` and put back into tables of the same shape, without touching a live table:

1. **Export.** In one repeatable-read transaction, every table of the agency's footprint is read with its predicate.
   The footprint is every ``booking`` base table that holds one agency's rows: the tables of the tenant erasure (its
   census and the tables it keeps by rule, with the erasure's own predicate) plus :data:`EXTRA`, the tables the erasure
   does not touch because they hold no personal data (invoice lines, rate cards, allotments, case legs and versions,
   supplier requests and bills, ...). A table that carries one of the partner keys (:data:`PARTNER_KEYS`) and is left
   out on purpose is in :data:`EXCLUDED` with its reason; the drill reads the catalog first and does not pass while a
   table with such a key is in neither list (``unlisted_tables``). Each row is ``to_jsonb(row)``; the lines of a
   table are sorted (byte order) and joined with a newline, gzip-compressed, and their sha256 and row count go into
   the manifest (format ``booking-partner-backup/1``, with the excluded tables and their reasons). With ``--out DIR``
   the files are also written there (``tables/<table>.jsonl.gz``, ``manifest.json``, then ``SHA256SUMS``), so they can
   be copied out of the container.
2. **Restore.** Each table file is decompressed again and loaded into a temporary table of the same session made from
   the live table's columns and types (``CREATE TEMP TABLE ... (LIKE booking.<table>) ON COMMIT DROP``) through
   ``jsonb_populate_recordset``. The restored rows are read back the same way as in step 1.
3. **Compare.** Per table: rows in the manifest = rows restored, and the sha256 of the restored lines = the manifest's.
   The whole transaction is rolled back at the end: the drill writes nothing that stays.

Pass (exit 0, ``passed: true``): the partner row exists, no ``booking`` table with a partner key is unlisted, every
table restored all its rows with an equal digest, and the footprint holds at least one row. The report holds table
names, counts, digests and the excluded tables' reasons only, never a value of a row.

CLI, in the Booking API container (``DATABASE_URL`` = role ``booking``) through ECS Exec on ``aa-booking-dev-api``
(orchestrator only)::

    python -m app.b2b.partner_restore_drill --tenant <uuid> [--out /tmp/partner-drill]

Failures print ``{"passed": false, "error": "<code>"}``: ``bad_tenant`` (not a UUID, exit 2), ``not_configured`` (no
``DATABASE_URL``, exit 2), ``no_partner`` (no ``booking.b2b_partners`` row for the tenant, exit 1),
``no_temp_privilege`` (the role may not create temporary tables, exit 1), ``unexpected`` (anything else: the error
class and SQLSTATE only, exit 1). A drill that ran but did not pass exits 3.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import hashlib
import json
import os
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import asyncpg

from app.b2b import tenant_erase

FORMAT = "booking-partner-backup/1"
APPLICATION_NAME = "booking-partner-restore-drill"
# technical-constant: rows per INSERT ... jsonb_populate_recordset statement (statement size, not a policy limit).
RESTORE_BATCH = 500
PARTNER_SQL = "SELECT id::text AS id FROM booking.b2b_partners WHERE tenant_id = $1"
# Byte order (COLLATE "C"), so the digest does not depend on the database's locale.
READ_SQL = 'SELECT to_jsonb(t)::text AS line FROM {table} t{where} ORDER BY to_jsonb(t)::text COLLATE "C"'


# The scopes of one agency (``$1`` = tenant id), built on the erasure's own (one definition of "the agency's cases").
PARTNER = tenant_erase.PARTNER
CASES = tenant_erase.CASES
INVOICES = tenant_erase.INVOICES


def _ids(table: str, where: str) -> str:
    """``SELECT id FROM <table> WHERE <where>``: a scope built from constant names (never a caller's value)."""
    return f"SELECT id FROM booking.{table} WHERE {where}"  # noqa: S608 — constant names


HOLDS = _ids("b2b_holds", f"partner_id IN ({PARTNER})")
QUOTES = _ids("b2b_quotes", f"partner_id IN ({PARTNER})")
VERSIONS = _ids("trip_case_versions", f"trip_case_id IN ({CASES})")
ITINERARY = _ids("trip_case_version_itinerary", f"trip_case_version_id IN ({VERSIONS})")
SUPPLIER_BOOKINGS = _ids("supplier_bookings", f"trip_case_id IN ({CASES})")
BILLS = _ids("supplier_bills", f"trip_case_id IN ({CASES})")
REQUESTS = _ids("supplier_requests", f"partner_id IN ({PARTNER})")
NOTIFICATIONS = _ids("notifications", tenant_erase.CENSUS["booking.notifications"][0])
RATE_CARDS = _ids("partner_rate_cards", f"partner_id IN ({PARTNER})")
ASSORTMENT = _ids("partner_assortment_rules", f"partner_id IN ({PARTNER})")

# The tables of the agency's footprint the erasure does not list (they hold no personal data, so it neither clears
# nor counts them), with the predicate that selects the agency's rows.
EXTRA: dict[str, str] = {
    "booking.agency_invoice_line": f"invoice_id IN ({INVOICES})",
    "booking.b2b_amendments": f"partner_id IN ({PARTNER})",
    "booking.b2b_cancel_adjustments": f"trip_case_id IN ({CASES})",  # AA-1426 (bk-099)
    "booking.b2b_final_quotes": f"partner_id IN ({PARTNER})",
    "booking.b2b_hold_lines": f"hold_id IN ({HOLDS})",
    "booking.b2b_line_reductions": f"partner_id IN ({PARTNER})",
    "booking.b2b_quote_line_parts": f"quote_id IN ({QUOTES})",
    "booking.b2b_quote_lines": f"quote_id IN ({QUOTES})",
    "booking.billing_terms": "party_tenant_id = $1",
    "booking.cancellation_policies": "party_tenant_id = $1",
    "booking.departure_allotments": f"partner_id IN ({PARTNER})",
    "booking.departure_costs": f"supplier_booking_id IN ({SUPPLIER_BOOKINGS})",
    "booking.notification_reads": f"notification_id IN ({NOTIFICATIONS})",
    "booking.ops_files": f"trip_case_id IN ({CASES})",
    "booking.outbox": f"partner_id IN ({PARTNER})",
    "booking.partner_assortment_rules": f"partner_id IN ({PARTNER})",
    "booking.partner_dmc_display": f"partner_id IN ({PARTNER})",  # AA-1447 (bk-103)
    "booking.partner_hotel_display": f"partner_id IN ({PARTNER})",  # AA-1448 (bk-104)
    "booking.partner_price_approvals": (
        f"partner_rate_card_id IN ({RATE_CARDS}) OR partner_assortment_rule_id IN ({ASSORTMENT})"
    ),
    "booking.partner_rate_cards": f"partner_id IN ({PARTNER})",
    "booking.staff_assignments": f"trip_case_id IN ({CASES})",
    "booking.supplier_bill_items": f"bill_id IN ({BILLS}) OR supplier_booking_id IN ({SUPPLIER_BOOKINGS})",
    "booking.supplier_bills": f"trip_case_id IN ({CASES})",
    "booking.supplier_cancel_requests": f"trip_case_id IN ({CASES})",  # AA-1416 (bk-098)
    "booking.supplier_payouts": f"bill_id IN ({BILLS})",
    "booking.supplier_request_items": f"supplier_request_id IN ({REQUESTS})",
    "booking.supplier_request_links": f"supplier_request_id IN ({REQUESTS})",  # AA-1411 (bk-096)
    "booking.supplier_requests": f"partner_id IN ({PARTNER})",
    "booking.trip_case_closures": f"trip_case_id IN ({CASES})",  # AA-1364 (bk-108)
    "booking.trip_case_countries": f"trip_case_id IN ({CASES})",
    "booking.trip_case_legs": f"trip_case_id IN ({CASES})",
    "booking.trip_case_part_waivers": f"trip_case_id IN ({CASES})",
    "booking.trip_case_version_itinerary": f"trip_case_version_id IN ({VERSIONS})",
    "booking.trip_case_versions": f"trip_case_id IN ({CASES})",
    "booking.trip_plan_billing_terms": "party_tenant_id = $1",
    "booking.version_item_costs": f"version_item_id IN ({ITINERARY})",
}

# Tables that carry a partner key but are left out of the drill on purpose, with the reason (written to the manifest).
EXCLUDED: dict[str, str] = {
    "booking.tenant_erasure_log": "the erasure's own reports about a request: evidence of the process, kept by the"
    " erasure and never restored as the agency's business data",
}

# A booking base table with one of these columns holds rows of one agency (or of one of its cases, quotes, holds,
# invoices, bills, requests or notifications): it must be in the footprint or in EXCLUDED.
PARTNER_KEYS: tuple[str, ...] = (
    "bill_id", "hold_id", "invoice_id", "notification_id", "partner_assortment_rule_id", "partner_id",
    "partner_rate_card_id", "party_tenant_id", "quote_id", "supplier_booking_id", "supplier_request_id", "tenant_id",
    "trip_case_id", "trip_case_version_id", "version_item_id",
)  # fmt: skip
KEYED_TABLES_SQL = """
SELECT DISTINCT n.nspname || '.' || c.relname AS name
  FROM pg_catalog.pg_class c
  JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
  JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
 WHERE n.nspname = 'booking' AND c.relkind IN ('r', 'p') AND NOT c.relispartition AND a.attname = ANY($1::text[])
 ORDER BY 1
"""


@dataclass(frozen=True)
class Table:
    """One table of the partner's footprint: ``where`` selects the agency's rows (``$1`` = tenant id)."""

    table: str
    where: str

    @property
    def export_sql(self) -> str:
        return READ_SQL.format(table=self.table, where=f" WHERE {self.where}")

    @property
    def temp_name(self) -> str:
        return "drill_" + self.table.split(".", 1)[1]


def footprint() -> tuple[Table, ...]:
    """The agency's footprint: the census tables of the tenant erasure, the tables it keeps by rule and :data:`EXTRA`,
    one entry per table, sorted by name. A table listed twice must carry the same predicate (a unit test holds it)."""
    wheres: dict[str, str] = {table: where for table, (where, _) in tenant_erase.CENSUS.items()}
    for table, where in tenant_erase.KEPT:
        wheres.setdefault(table, where)
    for table, where in EXTRA.items():
        wheres.setdefault(table, where)
    return tuple(Table(t, wheres[t]) for t in sorted(wheres))


def unlisted(keyed: Sequence[str]) -> list[str]:
    """The catalog's tables with a partner key that are neither in the footprint nor in :data:`EXCLUDED`."""
    listed = {t.table for t in footprint()} | set(EXCLUDED)
    return sorted(set(keyed) - listed)


def excluded_entries() -> list[dict[str, str]]:
    return [{"table": t, "reason": EXCLUDED[t]} for t in sorted(EXCLUDED)]


def digest(lines: Sequence[str]) -> str:
    """sha256 hex of the table's lines joined by a newline (the lines are already in byte order)."""
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def pack(lines: Sequence[str]) -> bytes:
    """The table file: the JSONL lines, gzip-compressed (mtime 0, so the same rows give the same bytes)."""
    return gzip.compress(("\n".join(lines) + ("\n" if lines else "")).encode("utf-8"), mtime=0)


def unpack(blob: bytes) -> list[str]:
    text = gzip.decompress(blob).decode("utf-8")
    return [line for line in text.split("\n") if line]


def judge(tables: list[dict[str, Any]], unlisted_tables: Sequence[str] = ()) -> dict[str, Any]:
    """The verdict of a drill from its per-table entries (``manifest_rows``, ``restored_rows``, ``digest_ok``) and the
    catalog's tables with a partner key that the drill does not list."""
    mismatched = sorted(t["table"] for t in tables if t["manifest_rows"] != t["restored_rows"] or not t["digest_ok"])
    manifest_rows = sum(t["manifest_rows"] for t in tables)
    restored_rows = sum(t["restored_rows"] for t in tables)
    return {
        "passed": not mismatched and not unlisted_tables and manifest_rows > 0,
        "manifest_rows": manifest_rows,
        "restored_rows": restored_rows,
        "mismatched_tables": mismatched,
        "unlisted_tables": sorted(unlisted_tables),
        "empty_footprint": manifest_rows == 0,
    }


def write_files(out: Path, manifest: dict[str, Any], files: dict[str, bytes]) -> str:
    """Write the backup files under ``out`` and return the sha256 of ``SHA256SUMS`` (written last)."""
    (out / "tables").mkdir(parents=True, exist_ok=True)
    sums = []
    for name, blob in sorted(files.items()):
        rel = f"tables/{name}.jsonl.gz"
        (out / rel).write_bytes(blob)
        sums.append(f"{hashlib.sha256(blob).hexdigest()}  {rel}")
    body = json.dumps(manifest, indent=1, sort_keys=True).encode("utf-8")
    (out / "manifest.json").write_bytes(body)
    sums.append(f"{hashlib.sha256(body).hexdigest()}  manifest.json")
    text = ("\n".join(sums) + "\n").encode("utf-8")
    (out / "SHA256SUMS").write_bytes(text)
    return hashlib.sha256(text).hexdigest()


async def _restore(conn: asyncpg.Connection, table: Table, lines: list[str]) -> list[str]:
    await conn.execute(f"CREATE TEMP TABLE {table.temp_name} (LIKE {table.table}) ON COMMIT DROP")
    for start in range(0, len(lines), RESTORE_BATCH):
        batch = "[" + ",".join(lines[start : start + RESTORE_BATCH]) + "]"
        await conn.execute(
            f"INSERT INTO {table.temp_name} SELECT * FROM jsonb_populate_recordset(NULL::{table.table}, $1::jsonb)",  # noqa: S608 — constant names
            batch,
        )
    rows = await conn.fetch(READ_SQL.format(table=table.temp_name, where=""))
    return [r["line"] for r in rows]


async def run_drill(conn: asyncpg.Connection, tenant: uuid.UUID, out: Path | None = None) -> dict[str, Any]:
    """Export, restore and compare one partner's footprint in one transaction that is always rolled back."""
    report: dict[str, Any] = {"tenant_id": str(tenant), "format": FORMAT}
    tx = conn.transaction(isolation="repeatable_read")
    await tx.start()
    try:
        partner = await conn.fetchval(PARTNER_SQL, tenant)
        if partner is None:
            return {**report, "passed": False, "error": "no_partner"}
        report["partner_id"] = partner
        missing = unlisted([r["name"] for r in await conn.fetch(KEYED_TABLES_SQL, list(PARTNER_KEYS))])
        exported: dict[str, list[str]] = {}
        files: dict[str, bytes] = {}
        manifest_tables = []
        for table in footprint():
            lines = [r["line"] for r in await conn.fetch(table.export_sql, tenant)]
            blob = pack(lines)
            exported[table.table] = lines
            files[table.table] = blob
            manifest_tables.append({"table": table.table, "rows": len(lines), "sha256": digest(lines),
                                    "bytes": len(blob)})  # fmt: skip
        manifest = {"format": FORMAT, "tenant_id": str(tenant), "partner_id": partner, "tables": manifest_tables,
                    "excluded": excluded_entries()}  # fmt: skip
        if out is not None:
            report["sha256sums_sha256"] = write_files(out, manifest, files)
        entries = []
        for table, listed in zip(footprint(), manifest_tables, strict=True):
            restored = await _restore(conn, table, unpack(files[table.table]))
            entries.append({
                "table": table.table,
                "manifest_rows": listed["rows"],
                "restored_rows": len(restored),
                "digest_ok": digest(restored) == listed["sha256"],
                "sha256": listed["sha256"],
            })  # fmt: skip
        return {**report, **judge(entries, missing), "tables": entries, "excluded": excluded_entries()}
    finally:
        await tx.rollback()


async def _main(tenant: str, out: str | None) -> int:
    try:
        tenant_id = uuid.UUID(tenant)
    except ValueError:
        print(json.dumps({"passed": False, "error": "bad_tenant"}))
        return 2
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print(json.dumps({"passed": False, "error": "not_configured"}))
        return 2
    conn = await asyncpg.connect(
        dsn, ssl=os.environ.get("DB_SSL", "require"), timeout=10,
        server_settings={"application_name": APPLICATION_NAME},
    )  # fmt: skip
    try:
        report = await run_drill(conn, tenant_id, Path(out) if out else None)
    except asyncpg.InsufficientPrivilegeError:
        report = {"tenant_id": tenant, "passed": False, "error": "no_temp_privilege"}
    except Exception as exc:  # noqa: BLE001 — a drill reports, it never prints a database message
        report = {"tenant_id": tenant, "passed": False, "error": "unexpected", "class": type(exc).__name__,
                  "sqlstate": getattr(exc, "sqlstate", None)}  # fmt: skip
    finally:
        await conn.close()
    print(json.dumps(report, indent=1, default=str))
    if report.get("error"):
        return 1
    return 0 if report["passed"] else 3


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export one partner agency's Booking rows and restore them into temporary tables; compare counts"
        " and digests (writes nothing that stays)."
    )
    parser.add_argument("--tenant", required=True, help="the CIS tenant id of the partner agency")
    parser.add_argument("--out", default=None, help="also write the backup files to this directory")
    args = parser.parse_args(argv)
    return asyncio.run(_main(args.tenant, args.out))


if __name__ == "__main__":
    sys.exit(main())
