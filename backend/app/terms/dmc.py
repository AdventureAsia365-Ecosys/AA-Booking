"""DMC commercial rules per supplier contract (root ADR 0024 decisions 2, 3, 5, 7e, 8, 12; AA-1355, bk-087).

**What a DMC contract may set** (:data:`app.terms.registry.DMC_RULES`, nullable columns of
``booking.supplier_contract_terms``): the hours to answer a booking request, whether a full confirmation is accepted
with no staff step, how long the DMC holds a new net it confirmed, and its surcharge clause (notice days, free cancel
above a %). NULL = the AA default of Pricing > Policy (``supplier_request_answer_hours``,
``b2b_auto_accept_full_confirm``, ``surcharge_notice_days``, ``surcharge_free_cancel_pct``); the price hold has no
default (decision 12) and reads "not stated".

**Edited like the rest of the contract terms**: ``PUT /booking/contracts/{id}/commercial-rules`` (``supply.write``)
while the contract is a draft; the writer becomes the draft's maker, a second person publishes it with the contract
(bk-008) and the bk-060 guard fixes it from then on. The upsert names only the five rule columns, so the payment and
cancellation terms (``PUT .../terms``, the supplier pack import) and these rules never overwrite each other.

**Resolution** (:func:`resolve_for_supplier`): contract > AA default, through :func:`app.terms.resolve.merge`. The
contract consulted for a supplier is its newest published contract in force on the first service date of what is asked
(the same newest-first order as the price side, :mod:`app.supply.newest_contract`); none = the AA defaults.

**A decision keeps its rules** (decision 5): a supplier request stores the resolved rules (``terms_basis``) when it is
sent and its due time uses the resolved answer hours; the auto-accept reads the request's basis, never today's
contract (:mod:`app.b2b.auto_accept`).

**Back-to-back warnings** (decision 8, warnings not blocks; :func:`warnings`): against the AA defaults of the agency
side (per-agency overrides are a later slice): no price hold stated, a price hold shorter than the agency's hold after a
price change, an answer time longer than the agency hold, a surcharge notice shorter than the agency's, a free-cancel
threshold above the agency's. Staff see them in the contract drawer and the publish dialog.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.errors import Conflict, Invalid
from app.pricing import policy_values
from app.suppliers import service as suppliers
from app.supply.newest_contract import NEWEST_CONTRACT_FIRST
from app.terms import registry
from app.terms.resolve import Layer, Resolved, basis, merge

# The agency-side AA defaults the warnings compare a DMC rule with (Pricing > Policy).
AGENCY_HOLD_HOURS = "b2b_hold_hours"
AGENCY_HOLD_AFTER_CHANGE_HOURS = "b2b_hold_after_price_change_hours"
AGENCY_SURCHARGE_NOTICE_DAYS = "surcharge_notice_days"
AGENCY_SURCHARGE_FREE_CANCEL_PCT = "surcharge_free_cancel_pct"
WARNING_KEYS = (AGENCY_HOLD_HOURS, AGENCY_HOLD_AFTER_CHANGE_HOURS, AGENCY_SURCHARGE_NOTICE_DAYS,
                AGENCY_SURCHARGE_FREE_CANCEL_PCT)  # fmt: skip

COLUMNS = ", ".join(registry.DMC_KEYS)
RULES_SQL = f"""
SELECT {COLUMNS}, created_by, updated_by, updated_at
FROM booking.supplier_contract_terms WHERE supplier_contract_id = $1::uuid
"""  # noqa: S608 — constant column list
# The supplier's newest published contract in force on a day, with its rules (none: no row).
SUPPLIER_CONTRACT_SQL = f"""
SELECT k.id::text AS contract_id, {", ".join(f"t.{c}" for c in registry.DMC_KEYS)}
FROM booking.supplier_contracts k
LEFT JOIN booking.supplier_contract_terms t ON t.supplier_contract_id = k.id
WHERE k.supplier_id = $1::uuid AND k.status = 'published'
  AND k.valid_from <= $2 AND (k.valid_to IS NULL OR k.valid_to >= $2)
ORDER BY {NEWEST_CONTRACT_FIRST}
LIMIT 1
"""  # noqa: S608 — constant fragments
UPSERT_SQL = f"""
INSERT INTO booking.supplier_contract_terms (supplier_contract_id, created_by, {COLUMNS})
VALUES ($1::uuid, $2, {", ".join(f"${i}" for i in range(3, len(registry.DMC_KEYS) + 3))})
ON CONFLICT (supplier_contract_id) DO UPDATE SET
    {", ".join(f"{c} = EXCLUDED.{c}" for c in registry.DMC_KEYS)}, updated_by = EXCLUDED.created_by
"""  # noqa: S608 — constant column list


def contract_values(row: Mapping[str, Any] | None) -> dict[str, Any]:
    """The five rules a contract row sets (``None`` each without a row)."""
    return {key: (row[key] if row is not None else None) for key in registry.DMC_KEYS}


def default_values(policy: policy_values.Policy) -> dict[str, Any]:
    """The AA default of each DMC rule (``None`` for a rule without one), in the rule's own type."""
    return {
        r.key: registry.policy_value(r.key, policy.get(r.default_key)) if r.default_key else None
        for r in registry.DMC_RULES
    }


def resolve(
    contract_id: str | None, row: Mapping[str, Any] | None, policy: policy_values.Policy
) -> dict[str, Resolved]:
    """Contract > AA default for every DMC rule."""
    layers = [Layer(registry.DEFAULT, None, default_values(policy))]
    if contract_id is not None:
        layers.insert(0, Layer(registry.CONTRACT, contract_id, contract_values(row)))
    return merge(layers, registry.DMC_KEYS)


async def require_defaults(conn: asyncpg.Connection, on: date) -> policy_values.Policy:
    """The policy in force with every DMC default present (:class:`~app.pricing.policy_values.PolicyUnavailable`
    otherwise: there is no default in code)."""
    return await policy_values.require(conn, on, *registry.DEFAULT_KEYS)


async def resolve_for_supplier(
    conn: asyncpg.Connection, supplier_id: str, on: date, policy: policy_values.Policy
) -> tuple[str | None, dict[str, Resolved]]:
    """The contract consulted for ``supplier_id`` on ``on`` (or None) and the resolved DMC rules."""
    row = await conn.fetchrow(SUPPLIER_CONTRACT_SQL, supplier_id, on)
    contract_id = row["contract_id"] if row is not None else None
    return contract_id, resolve(contract_id, row, policy)


async def basis_for_supplier(
    conn: asyncpg.Connection, supplier_id: str, on: date, policy: policy_values.Policy
) -> dict[str, Any]:
    """The ``terms_basis`` a supplier request stores when it is sent (decision 5)."""
    contract_id, resolved = await resolve_for_supplier(conn, supplier_id, on, policy)
    return basis(resolved, contract_id)


def _warn(code: str, key: str, text: str) -> dict[str, str]:
    return {"code": code, "key": key, "message": text}


def warnings(resolved: Mapping[str, Resolved], agency: Mapping[str, Any]) -> list[dict[str, str]]:
    """The back-to-back warnings of one contract's resolved rules against the agency-side AA defaults (``agency``:
    the values of :data:`WARNING_KEYS`). Pure; warnings, never blocks (decision 8)."""
    out: list[dict[str, str]] = []
    hold = resolved["price_hold_hours"]
    after_change = agency.get(AGENCY_HOLD_AFTER_CHANGE_HOURS)
    if hold.value is None:
        out.append(
            _warn(
                "price_hold_not_stated",
                "price_hold_hours",
                "The contract states no price hold: ask the DMC how long it holds a new net it confirms.",
            )
        )
    elif after_change is not None and hold.value < int(after_change):
        out.append(
            _warn(
                "price_hold_short",
                "price_hold_hours",
                f"The DMC holds a new net {hold.value} h, less than the {after_change} h an agency keeps its hold "
                "after a price change: the agency's hold ends with the DMC's.",
            )
        )
    answer, agency_hold = resolved["request_answer_hours"].value, agency.get(AGENCY_HOLD_HOURS)
    if answer is not None and agency_hold is not None and answer > int(agency_hold):
        out.append(
            _warn(
                "answer_after_hold",
                "request_answer_hours",
                f"The DMC may answer in {answer} h, after an agency hold of {agency_hold} h ends.",
            )
        )
    notice, agency_notice = resolved["surcharge_notice_days"].value, agency.get(AGENCY_SURCHARGE_NOTICE_DAYS)
    if notice is not None and agency_notice is not None and notice < int(agency_notice):
        out.append(
            _warn(
                "surcharge_notice_short",
                "surcharge_notice_days",
                f"The DMC announces a surcharge {notice} days ahead, less than the {agency_notice} days AA owes the "
                "agency.",
            )
        )
    pct, agency_pct = resolved["surcharge_free_cancel_pct"].value, agency.get(AGENCY_SURCHARGE_FREE_CANCEL_PCT)
    if pct is not None and agency_pct is not None and Decimal(str(pct)) > Decimal(str(agency_pct)):
        out.append(
            _warn(
                "surcharge_free_cancel_above_agency",
                "surcharge_free_cancel_pct",
                f"AA may cancel this DMC free only above a {registry.out_value('surcharge_free_cancel_pct', pct)} % "
                f"surcharge, while the agency may cancel free above {agency_pct} %.",
            )
        )
    return out


def _resolved_out(resolved: Mapping[str, Resolved], defaults: Mapping[str, Any]) -> dict[str, Any]:
    return {key: {**r.out(key), "default": registry.out_value(key, defaults.get(key))} for key, r in resolved.items()}


async def get_rules(conn: asyncpg.Connection, contract_id: str) -> dict[str, Any]:
    """The contract's rules as set, as resolved (value, source, AA default), its back-to-back warnings and the
    agency-side defaults those warnings compare with (``agency_defaults``, the values of :data:`WARNING_KEYS`)."""
    contract = await suppliers.get_contract(conn, contract_id)
    row = await conn.fetchrow(RULES_SQL, contract["id"])
    policy = await policy_values.require_staff(conn, await policy_values.today_utc(conn), *registry.DEFAULT_KEYS)
    resolved = resolve(contract["id"], row, policy)
    agency = {key: policy.values.get(key) for key in WARNING_KEYS}
    return {
        "contract_id": contract["id"],
        "contract_status": contract["status"],
        "rules": {key: registry.out_value(key, value) for key, value in contract_values(row).items()},
        "resolved": _resolved_out(resolved, default_values(policy)),
        "warnings": warnings(resolved, agency),
        # The agency-side AA defaults the warnings compare with (Pricing > Policy, editable): the contract drawer names
        # them in its hints rather than a number of its own (None: no value in force).
        "agency_defaults": agency,
        "updated_by": (row["updated_by"] or row["created_by"]) if row else None,
        "updated_at": row["updated_at"] if row else None,
    }


async def put_rules(
    conn: asyncpg.Connection, staff: Staff, contract_id: str, data: Mapping[str, Any]
) -> dict[str, Any]:
    """Replace the five rules of a draft contract (``supply.write``); the writer becomes the draft's maker."""
    values = registry.parse(data)
    contract = await suppliers.get_contract(conn, contract_id, lock=True)
    if contract["status"] != "draft":
        raise Conflict(
            "contract_locked", f"the rules of a {contract['status']} contract are fixed; create a new contract instead"
        )
    before = contract_values(await conn.fetchrow(RULES_SQL, contract["id"]))
    try:
        await conn.execute(UPSERT_SQL, contract["id"], staff.cis_user_id, *values.values())
    except (asyncpg.CheckViolationError, asyncpg.ObjectNotInPrerequisiteStateError) as exc:  # the DB backstop
        raise Invalid("invalid_rules", str(exc)) from exc
    await conn.execute(
        "UPDATE booking.supplier_contracts SET updated_by = $2 WHERE id = $1::uuid", contract["id"], staff.cis_user_id
    )
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="supplier_contract.rules_set",
        entity_type="supplier_contract",
        entity_id=contract["id"],
        before=json.loads(json.dumps({k: registry.out_value(k, v) for k, v in before.items()})),
        after={k: registry.out_value(k, v) for k, v in values.items()},
        entity_label=contract["title"],
        summary="Set the commercial rules (answer time, auto-accept, price hold, surcharge clause)",
    )
    return await get_rules(conn, contract["id"])
