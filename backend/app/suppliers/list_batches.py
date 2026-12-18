"""DMC list import batches and their undo (AA-1430, bk-100; tech lead 18/12).

Every apply of a DMC list is one ``booking.supplier_import_batches`` row (who, when, the file sha256 and name, the
counts) and one ``booking.supplier_import_changes`` row per supplier write (``created``, ``updated``, ``hidden``,
``repointed``) with the stored values before and after. Each write keeps its own audit row too (the supplier service
and :mod:`app.suppliers.hiding` write them).

**Undo this batch** (``POST /booking/supplier-lists/batches/{id}/undo``, ``supply.write``), in one transaction:

1. every supplier the batch touched is locked ``FOR UPDATE`` (id order); refused (409 ``import_batch_changed_since``,
   the supplier codes named) when one was changed again after it: its ``updated_at`` or its latest ``supplier.*``
   audit row is later than the batch (the apply's writes share the batch's transaction time); 409
   ``import_batch_undone`` when it ran already;
2. the suppliers the batch hid are shown again;
3. the suppliers it re-pointed point again to the supplier they pointed to;
4. the suppliers it showed again (a row linked to a hidden supplier), and replaced suppliers that were hidden before,
   get their earlier hidden reason and replacement back;
5. the updated fields get their stored values back;
6. the suppliers it created are hidden (never deleted: their code and history stay; they are pending, so nothing uses
   them);
7. the batch is marked undone (``undone_by`` / ``undone_at``) and one ``supplier_list.undone`` audit row is written.

The change rows are kept in memory during the apply and written with the batch at its end (:meth:`Recorder.save`), so
the batch's counts are what apply really wrote.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.errors import Conflict, NotFound
from app.suppliers import hiding, service

LIST_MAX = 50  # technical-constant: page size of the recent batches list (display)
BATCH_COLUMNS = """b.id::text AS id, b.file_sha256, b.filename, b.counts, b.created_by, b.created_at, b.undone_by,
    b.undone_at, (SELECT count(*) FROM booking.supplier_import_changes c WHERE c.batch_id = b.id) AS changes"""


def _json(value: Any) -> str | None:
    return None if value is None else json.dumps(value, default=str, sort_keys=True)


def _batch(row: Any) -> dict[str, Any]:
    out = dict(row)
    out["counts"] = json.loads(out["counts"]) if isinstance(out["counts"], str) else out["counts"]
    return out


@dataclass
class Recorder:
    """The change rows of one apply, in write order; :meth:`save` writes the batch and them at the end."""

    conn: asyncpg.Connection
    batch_id: str | None = None
    rows: list[tuple[str, int | None, str, dict[str, Any] | None, dict[str, Any]]] = field(default_factory=list)

    async def add(
        self, supplier_id: str, row: int | None, kind: str, before: dict[str, Any] | None, after: dict[str, Any]
    ) -> None:
        self.rows.append((supplier_id, row, kind, before, after))

    async def save(self, staff: Staff, sha256: str, filename: str | None, counts: dict[str, Any]) -> str:
        self.batch_id = await self.conn.fetchval(
            "INSERT INTO booking.supplier_import_batches (file_sha256, filename, counts, created_by)"
            " VALUES ($1, $2, $3::jsonb, $4) RETURNING id::text",
            sha256,
            (filename or "").strip()[:200] or None,
            _json(counts),
            staff.cis_user_id,
        )
        for seq, (supplier_id, row, kind, before, after) in enumerate(self.rows, start=1):
            await self.conn.execute(
                "INSERT INTO booking.supplier_import_changes"
                " (batch_id, seq, supplier_id, sheet_row, kind, before, after)"
                " VALUES ($1::uuid, $2, $3::uuid, $4, $5, $6::jsonb, $7::jsonb)",
                self.batch_id,
                seq,
                supplier_id,
                row,
                kind,
                _json(before),
                _json(after),
            )
        return self.batch_id


async def recent(conn: asyncpg.Connection) -> list[dict[str, Any]]:
    """The latest batches, newest first."""
    rows = await conn.fetch(
        f"SELECT {BATCH_COLUMNS} FROM booking.supplier_import_batches b ORDER BY b.created_at DESC LIMIT $1",  # noqa: S608
        LIST_MAX,
    )
    return [_batch(r) for r in rows]


def _decode(value: Any) -> dict[str, Any] | None:
    return json.loads(value) if isinstance(value, str) else value


CHANGED_SINCE = """
SELECT string_agg(s.code, ', ' ORDER BY s.code) FROM booking.suppliers s
 WHERE s.id = ANY($1::uuid[])
   AND (s.updated_at > $2
        OR EXISTS (SELECT 1 FROM booking.audit_logs l
                    WHERE l.entity_type = 'supplier' AND l.entity_id = s.id AND l.action LIKE 'supplier.%'
                      AND l.created_at > $2))
"""


async def _changed_since(conn: asyncpg.Connection, batch: Any, supplier_ids: list[str]) -> None:
    await conn.execute(
        "SELECT 1 FROM booking.suppliers WHERE id = ANY($1::uuid[]) ORDER BY id FOR UPDATE", supplier_ids
    )
    codes = await conn.fetchval(CHANGED_SINCE, supplier_ids, batch["created_at"])
    if codes:
        raise Conflict(
            "import_batch_changed_since",
            f"{codes} changed after this import: undo refused; change them back by hand",
        )


async def _restore_hidden(conn: asyncpg.Connection, staff: Staff, change: Any) -> None:
    before = _decode(change["before"]) or {}
    if before.get("hidden_at") is None:
        await hiding.unhide(conn, staff, change["supplier_id"])
    else:
        await hiding.hide(
            conn, staff, change["supplier_id"], reason=before["hidden_reason"], merged_into=before.get("merged_into")
        )


async def undo(conn: asyncpg.Connection, staff: Staff, batch_id: str) -> dict[str, Any]:
    """Revert one batch (module docstring); returns the batch as stored after the undo."""
    batch = await conn.fetchrow(
        "SELECT id::text AS id, created_at, undone_at FROM booking.supplier_import_batches WHERE id = $1::uuid"
        " FOR UPDATE",
        batch_id,
    )
    if batch is None:
        raise NotFound("import_batch_not_found", "no such DMC list import")
    if batch["undone_at"] is not None:
        raise Conflict("import_batch_undone", "this import was undone already")
    changes = await conn.fetch(
        "SELECT supplier_id::text AS supplier_id, kind, before, after FROM booking.supplier_import_changes"
        " WHERE batch_id = $1::uuid ORDER BY seq",
        batch_id,
    )
    await _changed_since(conn, batch, sorted({c["supplier_id"] for c in changes}))
    by_kind: dict[str, list[Any]] = {}
    for change in changes:
        by_kind.setdefault(change["kind"], []).append(change)
    hidden = by_kind.get("hidden", [])
    was_visible = [c for c in hidden if (_decode(c["before"]) or {}).get("hidden_at") is None]
    for change in was_visible:  # first: the suppliers it hid point nowhere again
        await _restore_hidden(conn, staff, change)
    for change in by_kind.get("repointed", []):
        await _restore_hidden(conn, staff, change)
    for change in (c for c in hidden if c not in was_visible):  # then nothing points to them any more
        await _restore_hidden(conn, staff, change)
    for change in by_kind.get("updated", []):
        await service.update_supplier(conn, staff, change["supplier_id"], _decode(change["before"]) or {})
    reason = f"Undone DMC list import {batch_id[:8]}"
    for change in by_kind.get("created", []):
        await hiding.hide(conn, staff, change["supplier_id"], reason=reason)
    await conn.execute(
        "UPDATE booking.supplier_import_batches SET undone_by = $2, undone_at = now() WHERE id = $1::uuid",
        batch_id,
        staff.cis_user_id,
    )
    summary = {kind: len(rows) for kind, rows in by_kind.items()}
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="supplier_list.undone",
        entity_type="supplier_list",
        entity_id=batch_id,
        after={"batch_id": batch_id, "reverted": summary},
        entity_label=f"DMC list import {batch_id[:8]}",
        summary=f"Undid the DMC list import: {summary.get('updated', 0)} updates reverted, "
        f"{summary.get('hidden', 0)} suppliers shown again, {summary.get('created', 0)} created suppliers hidden",
    )
    row = await conn.fetchrow(
        f"SELECT {BATCH_COLUMNS} FROM booking.supplier_import_batches b WHERE b.id = $1::uuid",  # noqa: S608
        batch_id,
    )
    return _batch(row)
