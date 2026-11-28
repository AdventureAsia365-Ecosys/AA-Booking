"""What a supplier's activation also activates (AA-1187 step 2, the supplier pack; root guide "Price setup").

A supplier pack import (:mod:`app.suppliers.pack_import`) creates a supplier **pending** activation together with its
hotels and services. Those records are created ``inactive`` (a record of a pending supplier never starts active:
``app.supply.records.create_record(allow_pending=True)``), and no other path can create a record for a pending supplier
(the forms need an active supplier). So the second person decides two things only, as the tech lead set it: activating
the supplier, and publishing its contract.

When a supplier goes from ``pending`` to ``active`` (``app.suppliers.service.set_status``, same transaction, same
approver), the hotels and services it **first listed** that are still ``inactive`` and were created by one of the
supplier's makers (its creator or a writer of its data while it was not live, bk-064) become ``active``, each with its
own audit row (``hotel.activated`` / ``service.activated``, "with the supplier"). A record someone else created stays
as it is (it needs its own activation). The activation drawer shows the counts first (:func:`waiting`).

The maker-checker rule is the supplier's: its activator is none of its makers (403 ``maker_checker`` + bk-064 CHECK),
except the business owner, flagged. Room types follow their hotel; DMC links are active from the start (they price
nothing until a contract of an active supplier is published).
"""

from __future__ import annotations

from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff

KINDS = (("hotel", "booking.hotels", "name"), ("service", "booking.services", "title"))
WAITING_SQL = """
SELECT (SELECT count(*) FROM booking.hotels h
         WHERE h.supplier_id = $1::uuid AND h.status = 'inactive' AND h.created_by = ANY($2::text[]))::int AS hotels,
       (SELECT count(*) FROM booking.services v
         WHERE v.supplier_id = $1::uuid AND v.status = 'inactive' AND v.created_by = ANY($2::text[]))::int AS services
"""


async def waiting(conn: asyncpg.Connection, supplier: dict[str, Any], makers: list[str]) -> dict[str, int]:
    """The hotels and services the activation of a pending ``supplier`` would activate too (0 / 0 otherwise)."""
    if supplier.get("status") != "pending" or not makers:
        return {"hotels": 0, "services": 0}
    row = await conn.fetchrow(WAITING_SQL, supplier["id"], makers)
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
