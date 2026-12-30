"""Which code columns of each item-by-item template get a dropdown, and the lists behind them (AA-1382).

Three templates, one plan each (:mod:`app.supply.workbook_lists` adds the dropdowns and the ``Lists`` sheet):

- the **rate sheet** (``GET /booking/rate-sheets/template``, and the contract export): Contract Currency, Hotel Meal
  plan, every service sheet's Pax type (the Package sheet adds ``single supplement``), Hotel children Basis and Meal
  plan, Inventory Kind;
- the **supplier pack** (``GET /booking/supplier-packs/template``): Supplier Categories, Country, Payment basis and
  method; Hotels Country and Preferred; Services Type, Unit and Country; Rates Meal plan, Pax type, Currency; Terms
  Currency (the pack's own ``Lists`` names, :func:`app.suppliers.pack_import.lists`);
- the **tour price workbook** (``GET /booking/catalog/price-import/template``): Tours Sellable, Supplier code, Default
  channel; Components Meal plan; Prices Channel, Peak, Currency, Net currency; Departures Auto confirm, Status; Room
  boards Meal plan.

Currencies: a supplier cost currency (rates, Net currency) = USD and the currencies with an approved FX rate; a selling
currency (the workbook's Prices Currency) = the enabled currencies (USD only today, AA-1191).
"""

from __future__ import annotations

from collections.abc import Sequence

import asyncpg

from app.agency_billing import currencies as selling
from app.pricing import engine
from app.supply import rates
from app.supply.rate_sheet_cells import PAX_TYPES

BASE_CURRENCY = engine.BASE_CURRENCY
FX_CURRENCIES_SQL = "SELECT DISTINCT btrim(currency::text) AS code FROM booking.fx_rates ORDER BY 1"
ACTIVE_SUPPLIERS_SQL = (  # AA-1430: hidden old DMCs are not offered
    "SELECT code FROM booking.suppliers WHERE status = 'active' AND hidden_at IS NULL"
    " AND ($2::boolean OR code NOT LIKE 'TEST-%') ORDER BY code LIMIT $1"
)
SUPPLIER_LIST_MAX = 2000  # technical-constant: codes on the Lists sheet (a few hundred suppliers on Dev)

MEAL_PLANS = list(rates.MEAL_PLANS)
INVENTORY_KINDS = ["allotment", "free sale", "on request"]
CHILD_BASES = ["sharing", "extra bed"]
DEPARTURE_STATUSES = ["scheduled", "guaranteed"]
YES_NO = ["yes", "no"]

# ── Rate sheet ───────────────────────────────────────────────────────────────

RATE_SHEET_README = (
    "AA rate sheet: one DMC contract, priced item by item (hotel room nights, services, packages).",
    "Contract sheet: Title, Valid from (YYYY-MM-DD) and Currency are required; pick the currency from the list.",
    "Hotel sheet: one row per room type, season and board. Hotel code = the DMC's code for the hotel (or the AA code "
    "HTL-...). Meal plan: pick from the list (RO, BB, HB, FB, AI).",
    "Transport, Guide, Entrance, Activity, Meal sheets: Service code = SVC-... of this supplier. Pax type: pick adult, "
    "child or infant (empty = adult); a child or infant price has its Age min / Age max.",
    "Package sheet: a DMC's net per person for a whole tour. Tour key = the tour's key on Price setup, or its SKU. "
    "Pax type also takes single supplement.",
    "Net, or Published + Commission %. Dates inside the contract; empty dates = the contract's.",
    "Seasons, Hotel children and Inventory are optional. Codes: see the Lists sheet.",
    "Upload on Suppliers > the supplier > Rates > Import rate sheet: Check first (nothing is saved), then Import. A "
    "second person publishes the draft contract.",
)
RATE_SHEET_LISTS = ("Currency", "Meal plan", "Pax type", "Package pax type", "Basis", "Kind")
_SERVICE_PAX = {"Pax type": ("Pax type", True)}
RATE_SHEET_PLAN = {
    "Contract": {"Currency": ("Currency", True)},
    "Hotel": {"Meal plan": ("Meal plan", True)},
    **{name: _SERVICE_PAX for name in ("Transport", "Guide", "Entrance", "Activity", "Meal")},
    "Package": {"Pax type": ("Package pax type", True)},
    "Hotel children": {"Basis": ("Basis", True), "Meal plan": ("Meal plan", True)},
    "Inventory": {"Kind": ("Kind", True)},
}


def rate_sheet_lists(currencies: Sequence[str] = ()) -> dict[str, list[str]]:
    """The rate sheet's lists (``currencies`` empty: no currency dropdown)."""
    return {
        "Currency": list(currencies),
        "Meal plan": MEAL_PLANS,
        "Pax type": list(PAX_TYPES),
        "Package pax type": [*PAX_TYPES, "single supplement"],
        "Basis": CHILD_BASES,
        "Kind": INVENTORY_KINDS,
    }


async def supplier_currencies(conn: asyncpg.Connection) -> list[str]:
    """USD first, then the currencies with an approved FX rate (a supplier cost currency)."""
    codes = [r["code"] for r in await conn.fetch(FX_CURRENCIES_SQL) if r["code"]]
    return [BASE_CURRENCY, *(c for c in codes if c != BASE_CURRENCY)]


# ── Supplier pack (list names = the pack's Lists sheet, app.suppliers.pack_import.lists) ────

PACK_PLAN = {
    "Supplier": {
        "Categories": ("Categories", False),  # several, comma between
        "Country": ("Country codes", False),  # a name is accepted too
        "Payment basis": ("Payment basis", True),
        "Payment method": ("Payment method", True),
    },
    "Hotels & room types": {"Country": ("Country codes", False), "Preferred": ("Yes / no", False)},
    "Services": {
        "Type": ("Service types", False),  # "transport" is accepted for transfer
        "Unit": ("Units", True),
        "Country": ("Country codes", False),
    },
    "Rates": {"Meal plan": ("Meal plans", True), "Pax type": ("Pax types", True), "Currency": ("Currencies", True)},
    "Terms": {"Currency": ("Currencies", True)},
}

# ── Tour price workbook ──────────────────────────────────────────────────────

PRICE_PLAN = {
    "Tours": {
        "Sellable": ("Yes / no", False),
        "Supplier code": ("Supplier codes", True),
        "Default channel": ("Channels", True),
    },
    "Components": {"Meal plan": ("Meal plans", False)},  # a board name is accepted too
    "Prices": {
        "Channel": ("Price channels", True),
        "Peak": ("Yes / no", False),
        "Currency": ("Selling currencies", True),
        "Net currency": ("Supplier currencies", True),
    },
    "Departures": {"Auto confirm": ("Yes / no", False), "Status": ("Departure status", True)},
    "Room boards": {"Meal plan": ("Meal plans", False)},
}


async def price_workbook_lists(
    conn: asyncpg.Connection, price_channels: Sequence[str], *, include_test: bool = False
) -> dict[str, list[str]]:
    """The tour price workbook's lists (``price_channels`` = the channels the Prices sheet takes)."""
    suppliers = [r["code"] for r in await conn.fetch(ACTIVE_SUPPLIERS_SQL, SUPPLIER_LIST_MAX, include_test)]
    return {
        "Yes / no": YES_NO,
        "Supplier codes": suppliers,
        "Channels": [c.value for c in engine.Channel],
        "Price channels": list(price_channels),
        "Meal plans": MEAL_PLANS,
        "Selling currencies": list(await selling.enabled(conn)),
        "Supplier currencies": await supplier_currencies(conn),
        "Departure status": DEPARTURE_STATUSES,
    }
