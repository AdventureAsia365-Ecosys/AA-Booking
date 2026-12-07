"""Quick add DMC (AA-1381; the S304 data-entry plan, option E, slice S3): a new DMC from five fields, ready for its
package prices, without the supplier form or the supplier pack.

``GET /booking/suppliers/quick-add/options`` (``supply.read``, :func:`options`): the currencies and payment bases the
drawer offers. ``POST /booking/suppliers/quick-add`` (``supply.write``): company name, country (ISO-2), contact
e-mail, currency and payment terms (``basis``: an active administrator choice of kind ``terms_basis`` that the
contract mapping knows, ``contract_terms.PROFILE_BASES``; ``deposit_percent`` with the deposit + balance basis;
``due_days``). In one transaction:

1. the supplier, **pending** activation, category ``dmc`` (:func:`app.suppliers.service.create_supplier`: the same
   checks and ``supplier.created`` audit row as the form; a second person activates it, maker-checker unchanged);
2. its **open package draft** (:mod:`app.supply.package_price`): a draft contract titled ``Package prices <year>``,
   valid from today (UTC), in the currency (``create_contract`` with ``allow_pending``, as the supplier pack);
3. the payment terms on that draft's structured terms (``contract_terms.from_profile`` + ``put_terms``): since AA-1362
   (bk-086) contract terms are the only supplier payment terms, so currency and terms live on the draft.

The one-tour package price form then writes the DMC's tours into that draft; the approver activates the DMC and
publishes the draft (its publish switches the packages on, AA-1380).
"""

from __future__ import annotations

from typing import Any

import asyncpg

from app.auth.staff import Staff
from app.errors import Invalid
from app.pricing import policy_values
from app.suppliers import profile_options
from app.suppliers import service as suppliers
from app.supply import contract_terms, package_grid_export, template_lists

CATEGORY = "dmc"


async def options(conn: asyncpg.Connection) -> dict[str, Any]:
    """The drawer's choices: the supplier cost currencies (USD, then the approved FX currencies) and the payment bases
    it accepts (the active ``terms_basis`` choices the contract mapping knows, in the mapping's order)."""
    active = (await profile_options.active_codes(conn)).get("terms_basis", set())
    return {
        "currencies": await template_lists.supplier_currencies(conn),
        "bases": [b for b in contract_terms.PROFILE_BASES if b in active],
    }


async def check_terms(conn: asyncpg.Connection, terms: dict[str, Any]) -> dict[str, Any]:
    """The contract payment fields of the form's terms (422 ``invalid_payment_terms`` for a basis that is not an
    active choice the contract mapping knows, or a deposit with another basis)."""
    basis = terms.get("basis")
    active = (await profile_options.active_codes(conn)).get("terms_basis", set())
    if basis not in active or basis not in contract_terms.PROFILE_BASES:
        raise Invalid("invalid_payment_terms", f"not an active payment basis: {basis} (Suppliers > Profile choices)")
    if terms.get("deposit_percent") is not None and basis != "deposit_balance":
        raise Invalid("invalid_payment_terms", "a deposit percentage goes with the deposit + balance basis only")
    return contract_terms.from_profile(terms)


async def quick_add(conn: asyncpg.Connection, staff: Staff, body: dict[str, Any]) -> dict[str, Any]:
    """Create the pending DMC, its open package draft and the draft's payment terms (call inside a transaction)."""
    payment = await check_terms(conn, body["payment_terms"])
    created = await suppliers.create_supplier(
        conn,
        staff,
        {
            "company_name": body["company_name"],
            "categories": [CATEGORY],
            "country_code": body["country_code"],
            "contact_email": body["contact_email"],
        },
    )
    today = await policy_values.today_utc(conn)
    contract = await suppliers.create_contract(
        conn,
        staff,
        created["id"],
        {"title": package_grid_export.draft_title(today), "valid_from": today, "currency": body["currency"]},
        allow_pending=True,
    )
    if payment:
        await contract_terms.put_terms(conn, staff, contract["id"], payment)
    supplier = await suppliers.resolve_supplier(conn, created["id"])
    return {
        "supplier": {k: supplier[k] for k in ("id", "code", "company_name", "status", "country_code", "categories")},
        "contract": {k: contract[k] for k in ("id", "title", "status", "valid_from", "currency")},
        "payment_terms": payment,
    }
