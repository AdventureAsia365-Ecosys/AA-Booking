"""What a supplier's activation also activates (AA-1187 step 2, the supplier pack; root guide "Price setup").

A supplier pack import (:mod:`app.suppliers.pack_import`) creates a supplier **pending** activation together with its
hotels and services. Those records are created ``inactive`` (a record of a pending supplier never starts active:
``app.supply.records.create_record(allow_pending=True)``), and no other path can create a record for a pending supplier
(the forms need an active supplier). So the second person decides two things only, as the tech lead set it: activating
the supplier, and publishing its contract.

When a supplier goes from ``pending`` to ``active`` (``app.suppliers.service.set_status``, same transaction, same
approver), the hotels and services it **first listed** that are still ``inactive`` become ``active``, each with its own
audit row (``hotel.activated`` / ``service.activated``, "with the supplier"). The activation drawer shows the counts
first (:func:`waiting`).

Who made them: the supplier's makers (its creator and the writers of its data while not live, bk-064) **and** whoever
created those records (:func:`makers`). A pack imported into a pending supplier someone else created, with no change
to the supplier's own fields, leaves the bk-064 ``writers`` as they were (the trigger adds a writer on a data change
only), so the importer is found through the records' ``created_by``; every record of a pending supplier comes from a
pack (the forms need an active supplier, and a supplier never goes back to pending). The maker-checker rule covers all
of them: the activator is none of these makers (403 ``maker_checker``; bk-064 CHECK for the supplier's own makers),
except the business owner, flagged. Room types follow their hotel; DMC links are active from the start (they price
nothing until a contract of an active supplier is published).
"""

from __future__ import annotations

from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff

KINDS = (("hotel", "booking.hotels", "name"), ("service", "booking.services", "title"))
# A creator ({p}) of a waiting record of the supplier ({s}); also a fragment of the suppliers list filter NOT_A_MAKER.
CREATED_BY_SQL = (
    "(EXISTS (SELECT 1 FROM booking.hotels h"
    " WHERE h.supplier_id = {s} AND h.status = 'inactive' AND h.created_by = {p})"
    " OR EXISTS (SELECT 1 FROM booking.services v"
    " WHERE v.supplier_id = {s} AND v.status = 'inactive' AND v.created_by = {p}))"
)
# The suppliers list filter (``service.NOT_A_MAKER``, {p} = the caller, s = the supplier row): the caller is none of the
# supplier's makers, its creator and the writers of its not-live data (bk-064), nor a creator of a pending supplier's
# waiting records (:func:`makers`).
NOT_A_MAKER = (
    "NOT ({p} = ANY (array_remove(array_append(s.writers, s.created_by), NULL)))"
    " AND NOT (s.status = 'pending' AND " + CREATED_BY_SQL.format(s="s.id", p="{p}") + ")"
)
CREATORS_SQL = """
SELECT created_by FROM booking.hotels WHERE supplier_id = $1::uuid AND status = 'inactive' AND created_by IS NOT NULL
UNION
SELECT created_by FROM booking.services WHERE supplier_id = $1::uuid AND status = 'inactive' AND created_by IS NOT NULL
ORDER BY 1
"""
WAITING_SQL = """
SELECT (SELECT count(*) FROM booking.hotels h
         WHERE h.supplier_id = $1::uuid AND h.status = 'inactive' AND h.created_by = ANY($2::text[]))::int AS hotels,
       (SELECT count(*) FROM booking.services v
         WHERE v.supplier_id = $1::uuid AND v.status = 'inactive' AND v.created_by = ANY($2::text[]))::int AS services
"""


async def makers(conn: asyncpg.Connection, supplier: dict[str, Any], supplier_makers: list[str]) -> list[str]:
    """The makers of a pending ``supplier``'s activation: its own (``supplier_makers``) and the creators of the records
    its activation takes live; any other supplier: its own only."""
    if supplier.get("status") != "pending":
        return supplier_makers
    creators = [r["created_by"] for r in await conn.fetch(CREATORS_SQL, supplier["id"])]
    return list(dict.fromkeys([*supplier_makers, *creators]))


async def waiting(conn: asyncpg.Connection, supplier: dict[str, Any], supplier_makers: list[str]) -> dict[str, int]:
    """The hotels and services the activation of a pending ``supplier`` would activate too (0 / 0 otherwise): those
    :func:`makers` made, as :func:`activate_with` picks them."""
    if supplier.get("status") != "pending":
        return {"hotels": 0, "services": 0}
    row = await conn.fetchrow(WAITING_SQL, supplier["id"], await makers(conn, supplier, supplier_makers))
    return {"hotels": row["hotels"], "services": row["services"]}


async def activate_with(
    conn: asyncpg.Connection, staff: Staff, supplier: dict[str, Any], target: str, makers: list[str]
) -> dict[str, int]:
    """Activate the records :func:`waiting` counts when ``supplier`` (as it was before the move) goes from pending to
    ``target`` active; right after the supplier's own activation, same transaction. Any other move: nothing."""
    counts = {"hotels": 0, "services": 0}
    if target != "active" or supplier.get("status") != "pending" or not makers:
        return counts
    for entity, table, name in KINDS:
        rows = await conn.fetch(
            f"UPDATE {table} SET status = 'active', updated_by = $3"  # noqa: S608 — constant table and column names
            f" WHERE supplier_id = $1::uuid AND status = 'inactive' AND created_by = ANY($2::text[])"
            f" RETURNING id::text AS id, code, {name} AS name",
            supplier["id"],
            makers,
            staff.cis_user_id,
        )
        for r in rows:
            await audit.record(
                conn,
                actor_type="staff",
                actor_ref=staff.cis_user_id,
                action=f"{entity}.activated",
                entity_type=entity,
                entity_id=r["id"],
                before={"status": "inactive"},
                after={"status": "active", "with_supplier": supplier["code"]},
                entity_label=f"{r['code']} {r['name']}",
                summary=f"Activated with supplier {supplier['code']} (supplier pack)",
            )
        counts[f"{entity}s"] = len(rows)
    return counts
