"""A DMC package grid imported again never duplicates its draft (AA-1379; :mod:`app.supply.rate_sheet_grid`).

A workbook with ``Package grid`` rows whose Contract sheet names the Title and Valid from of one of the DMC's **draft**
contracts replaces that draft instead of creating a second one: its rates and seasons are deleted (one
``supplier_contract.rates_replaced`` audit row), its terms take the file's values (``update_contract``), the file's
rates are written and its import record is replaced (bk-077 grants the UPDATE of ``rate_sheet_imports``), so the
second person reviews what the draft now holds. The person re-importing becomes one of the draft's writers, as for any
rate write (bk-064).

Only a draft that holds package rates alone is replaced: a matching draft with hotel or service rates, hotel child
prices or inventory terms is refused (``draft_not_package_only``, nothing written), so a grid never wipes a draft
someone built by hand. A published or expired contract of the same Title and Valid from is left alone: the file is a
new draft, as for any rate sheet (new terms are a new contract).
"""

from __future__ import annotations

from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.suppliers import service as suppliers
from app.supply.rate_sheet_cells import Problem
from app.supply.rate_sheet_grid import SHEET

DRAFT_SQL = """
SELECT k.id::text AS id, k.title,
       EXISTS (SELECT 1 FROM booking.supplier_rates x LEFT JOIN booking.services s ON s.id = x.service_id
               WHERE x.supplier_contract_id = k.id AND s.service_type IS DISTINCT FROM 'package') AS other_rates,
       EXISTS (SELECT 1 FROM booking.hotel_child_policies c WHERE c.supplier_contract_id = k.id)
       OR EXISTS (SELECT 1 FROM booking.supply_restrictions r WHERE r.supplier_contract_id = k.id) AS other_parts
FROM booking.supplier_contracts k
WHERE k.supplier_id = $1::uuid AND k.status = 'draft' AND lower(btrim(k.title)) = lower(btrim($2))
  AND k.valid_from = $3
ORDER BY k.created_at DESC
LIMIT 1
"""
# The Contract sheet's terms (Valid from is the key of the draft, so it stays); an empty cell clears the term.
SHEET_TERMS = ("title", "reference", "valid_to", "currency", "payment_terms", "cancellation_policy")
IMPORT_UPSERT_SQL = (
    "INSERT INTO booking.rate_sheet_imports (supplier_id, supplier_contract_id, previous_contract_id, file_sha256,"
    " file_name, rate_rows, checks, diff, imported_by)"
    " VALUES ($1::uuid, $2::uuid, $3::uuid, $4, $5, $6, $7::jsonb, $8::jsonb, $9)"
    " ON CONFLICT (supplier_contract_id) DO UPDATE SET supplier_id = EXCLUDED.supplier_id,"
    " previous_contract_id = EXCLUDED.previous_contract_id, file_sha256 = EXCLUDED.file_sha256,"
    " file_name = EXCLUDED.file_name, rate_rows = EXCLUDED.rate_rows, checks = EXCLUDED.checks, diff = EXCLUDED.diff,"
    " imported_by = EXCLUDED.imported_by, imported_at = now()"
)


async def reusable_draft(conn: asyncpg.Connection, supplier_id: str, sheet: Any) -> str | None:
    """The id of the DMC's package-only draft a grid workbook replaces, or None (no grid row, no such draft, or a
    draft holding other prices: then a problem on the Contract sheet's Title)."""
    contract = sheet.contract
    if not any(r.sheet == SHEET for r in sheet.rows) or not contract.get("title") or not contract.get("valid_from"):
        return None
    row = await conn.fetchrow(DRAFT_SQL, supplier_id, contract["title"], contract["valid_from"])
    if row is None:
        return None
    if row["other_rates"] or row["other_parts"]:
        why = (
            f"the draft contract '{row['title']}' from {contract['valid_from']} holds hotel or service prices; "
            "give this file another Title (a package grid replaces only a draft of package prices)"
        )
        sheet.problems.append(Problem("Contract", None, "Title", "draft_not_package_only", why))
        return None
    return str(row["id"])


async def replace_draft(
    conn: asyncpg.Connection, staff: Staff, contract_id: str, fields: dict[str, Any]
) -> dict[str, Any]:
    """Empty the draft (rates, seasons) and give it the file's terms; the caller then writes the file's rates."""
    current = await suppliers.get_contract(conn, contract_id, lock=True)
    removed = await conn.fetchval(
        "WITH d AS (DELETE FROM booking.supplier_rates WHERE supplier_contract_id = $1::uuid RETURNING 1)"
        " SELECT count(*)::int FROM d",
        contract_id,
    )
    await conn.execute(
        "DELETE FROM booking.supplier_contract_seasons WHERE supplier_contract_id = $1::uuid", contract_id
    )
    await conn.execute(
        "UPDATE booking.supplier_contracts SET updated_by = $2 WHERE id = $1::uuid", contract_id, staff.cis_user_id
    )  # the re-importer is a writer of the draft (bk-064), as for any rate write
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="supplier_contract.rates_replaced",
        entity_type="supplier_contract",
        entity_id=contract_id,
        before={"rates": removed},
        after={"source": "package_grid"},
        entity_label=current["title"][:200],
        summary=f"Package grid imported again: {removed} rate(s) of the draft replaced",
    )
    terms = {k: fields.get(k) for k in SHEET_TERMS}
    await suppliers.update_contract(conn, staff, contract_id, terms)
    return await suppliers.get_contract(conn, contract_id)
