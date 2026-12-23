"""The agency tariff as the agency gets it (:mod:`app.b2b.tariff`): the contract body (:func:`agency_view`) and the
CSV file (:func:`to_csv`, the same columns for staff and the agency). AA-1477 (1.26): a row without an end date
(``9999-12-31``, :data:`app.dates.FOREVER`) is ``valid_to: null`` in the JSON and :data:`NO_END_DATE` in the CSV, never
that date; the build's rows are copied, never changed (the staff JSON keeps the stored date)."""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from typing import Any

from app.b2b import includes
from app.dates import is_open_ended

CSV_COLUMNS: tuple[str, ...] = (
    "tour_key",
    "title",
    "country",
    "duration_days",
    "season",
    "valid_from",
    "valid_to",
    "pax_min",
    "pax_max",
    "priced_for_pax",
    "currency",
    "price_per_person",
    "price_for_party",
    "agency_discount_pct",
    "rrp_per_person",
    "rrp_currency",
    "child_price_per_person",
    "infant_price",
    "single_supplement_per_person",
    "availability",  # 1.12 (AA-1188): available | on_request
    "departure_adjusted",  # 1.12: true when a departure inside the row's dates has a price adjustment
    "includes",  # 1.16 (AA-1369): what the price includes ("4 nights BB, 2 dinners"; empty without components)
    "cis_inclusions",  # 1.16: the CIS inclusions lines, joined with " | "
    "cis_exclusions",  # 1.16: the CIS exclusions lines, joined with " | "
    "price_option_ref",  # 1.24 (AA-1447): the DMC price option of a tour priced by DMC packages (empty otherwise)
    "simulated_label",  # 1.25 (AA-1471): "simulated - rehearsal" on a simulated price (empty otherwise)
)
NO_END_DATE = "no end date"  # AA-1477: the agency CSV's valid_to of a row without an end date
# Spreadsheet formula injection (OWASP CSV injection): a text cell starting with one of these is prefixed with "'".
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def agency_view(tariff: dict[str, Any]) -> dict[str, Any]:
    """The contract body (``booking.b2b.v1`` ``Tariff``): no unpriced rows, no rate card ids."""
    return {
        **{k: tariff[k] for k in ("currency", "priced_on", "basis", "tier_code", "fx", "truncated")},
        # 1.12 (AA-1188)
        **{k: tariff.get(k) for k in ("group_on_request_min_pax", "early_booking_days", "catalog_tours")},
        "tours_priced": tariff.get("tours_priced", 0),
        "skipped": tariff.get("skipped", 0),  # 1.26 (AA-1477): the count only, never a plan id or a reason
        "items": [_agency_item(item) for item in tariff["items"]],
    }


def _agency_item(item: dict[str, Any]) -> dict[str, Any]:
    """One agency row: no rate card id; 1.26 (AA-1477): ``valid_to`` null for a row without an end date."""
    out = {k: v for k, v in item.items() if k != "rate_card_id"}
    if is_open_ended(out.get("valid_to")):
        out["valid_to"] = None
    return out


def _cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(FORMULA_START) else text


def to_csv(tariff: dict[str, Any]) -> str:
    """One line per tariff row, columns :data:`CSV_COLUMNS` (an open pax band has an empty ``pax_max``)."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for item in tariff["items"]:
        rrp = item["rrp_per_person"]
        writer.writerow(
            _cell(v)
            for v in (
                item["tour"]["source_id"],
                item["title"],
                item["country"],
                item["duration_days"],
                item["season"],
                item["valid_from"],
                NO_END_DATE if is_open_ended(item["valid_to"]) else item["valid_to"],  # AA-1477
                item["pax_min"],
                item["pax_max"],
                item["priced_for_pax"],
                item["price"]["currency"],
                item["price_per_person"]["amount"],
                item["price"]["amount"],
                item["agency_discount_pct"],
                rrp["amount"] if rrp else None,
                rrp["currency"] if rrp else None,
                (item.get("child_price_per_person") or {}).get("amount"),
                (item.get("infant_price") or {}).get("amount"),
                (item.get("single_supplement_per_person") or {}).get("amount"),
                item.get("availability"),
                "true" if item.get("departure_adjusted") else "false",
                *includes.csv_cells(item.get("includes")),
                *(item.get(k) for k in ("price_option_ref", "simulated_label")),  # 1.24 (AA-1447), 1.25 (AA-1471)
            )
        )
    return out.getvalue()


def filename(agency_name: str, currency: str, on: date) -> str:
    """``aa-tariff-<agency slug>-<currency>-<date>.csv`` (ASCII only, for a Content-Disposition header)."""
    slug = re.sub(r"[^a-z0-9]+", "-", agency_name.lower()).strip("-")[:40] or "agency"
    return f"aa-tariff-{slug}-{currency.lower()}-{on.isoformat()}.csv"
