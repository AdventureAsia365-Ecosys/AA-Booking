"""Body checks of the Dev-only E2E writers (root ADR 0006a A10e-1..A10e-13), beside :mod:`app.auth.e2e_staff`.

A leaf module: pure functions of the parsed JSON body, no database, no import of the auth core.
:mod:`app.auth.e2e_staff` maps each allow-listed write to one of them (``BODY_CHECKS``) and runs it before any DB access
(403 ``e2e_read_only`` when it answers False). Split out of that file so it stays within the code-health size cap.

TEMPORARY: removed with the A10 family at go-live (AA-1054), with :mod:`app.auth.e2e_staff`.
"""

from __future__ import annotations

from typing import Any

# Every supplier, hotel and service name the maker creates starts with this (checked on the create body, and the
# supplier keeps it: a renamed supplier is no longer synthetic).
SYNTHETIC_SUPPLY_MARK = "SYNTHETIC"

# A10e-2: the only workbench actions the pricing maker sends (switch sellable on and back off; never a provisional
# price or a recompute).
PRICING_WORKBENCH_ACTIONS = frozenset({"make_sellable", "make_not_sellable"})
# The body field of a body-checked write that names the trip plans it touches (each one is checked synthetic).
BODY_TOUR_KEYS = "tour_keys"


def workbench_body_ok(body: Any) -> bool:
    """Exactly ``{"action": <a PRICING_WORKBENCH_ACTIONS value>, "tour_keys": [<tour key>, ...]}``, at least one key,
    every key a string (the route's own model bounds the count; each key is then checked synthetic)."""
    if not isinstance(body, dict) or set(body) != {"action", BODY_TOUR_KEYS}:
        return False
    keys = body[BODY_TOUR_KEYS]
    return (
        body["action"] in PRICING_WORKBENCH_ACTIONS
        and isinstance(keys, list)
        and len(keys) > 0
        and all(isinstance(k, str) for k in keys)
    )


def _fields_ok(body: Any, required: frozenset[str], allowed: frozenset[str], marked: str | None = None) -> bool:
    """A JSON object holding every ``required`` key and no key outside ``allowed``; ``marked``, when given, names a
    text field that must start with :data:`SYNTHETIC_SUPPLY_MARK`."""
    if not isinstance(body, dict) or not required <= set(body) or not set(body) <= allowed:
        return False
    return marked is None or (isinstance(body[marked], str) and body[marked].strip().startswith(SYNTHETIC_SUPPLY_MARK))


# A10e-3 create bodies: the marked name and the facts the matcher and the cost sheet read; never a contact, address,
# note, link or photo (no personal or free-text data is written by an E2E identity).
_SUPPLIER_FIELDS = frozenset({"company_name", "categories", "country_code", "destination_id"})
_HOTEL_FIELDS = frozenset({"supplier_id", "name", "destination_id", "country_code", "star_rating"})
_SERVICE_FIELDS = frozenset(
    {"supplier_id", "service_type", "title", "unit", "destination_id", "country_code", "source_id"}
)
_ROOM_TYPE_FIELDS = frozenset({"name", "max_occupancy", "bed_types"})
# A contract moves only by its status, sent alone (publish by the checker; expire at cleanup), or a publish with the
# reason a contract without cancellation tiers needs (AA-1486; the route's own length limit).
NO_TIERS_REASON_MAX = 500  # technical-constant: ContractPatch.no_tiers_reason max_length
CONTRACT_STATUSES = frozenset({"published", "expired"})


def supplier_body_ok(body: Any) -> bool:
    return _fields_ok(body, frozenset({"company_name", "categories"}), _SUPPLIER_FIELDS, "company_name")


def hotel_body_ok(body: Any) -> bool:
    return _fields_ok(body, frozenset({"supplier_id", "name"}), _HOTEL_FIELDS, "name")


def service_body_ok(body: Any) -> bool:
    return _fields_ok(body, frozenset({"supplier_id", "service_type", "title"}), _SERVICE_FIELDS, "title")


def room_type_body_ok(body: Any) -> bool:
    return _fields_ok(body, frozenset({"name"}), _ROOM_TYPE_FIELDS)


def contract_body_ok(body: Any) -> bool:
    if not isinstance(body, dict):
        return False
    if set(body) == {"status", "no_tiers_reason"}:
        reason = body["no_tiers_reason"]
        return body["status"] == "published" and isinstance(reason, str) and 1 <= len(reason) <= NO_TIERS_REASON_MAX
    return set(body) == {"status"} and body["status"] in CONTRACT_STATUSES


def no_body(body: Any) -> bool:
    """A deactivation carries no reason text (empty body or ``{}``)."""
    return body is None or body == {}


# A10e-5 (AA-1153 S289): link the maker's synthetic hotel to a second synthetic DMC. The DMC's own code and the
# preferred flag only; both ends are checked synthetic from the path and the body (app.auth.e2e_staff_supply).
_LINK_FIELDS = frozenset({"supplier_id", "supplier_hotel_code", "is_preferred"})


def link_body_ok(body: Any) -> bool:
    return _fields_ok(body, frozenset({"supplier_id"}), _LINK_FIELDS)


# A10e-5: a desk entry (quote, hold, confirm for an agency) of room lines only. The agency reference carries the mark
# (the synthetic agency's CRM shows it), no price override, no departure seat, no room type named outside the line.
DESK_ROOM_PREFIX = "rt:"
_DESK_FIELDS = frozenset({"partner_id", "agency_ref", "currency", "lines"})
_DESK_LINE_FIELDS = frozenset(
    {"line_ref", "component_id", "service_date", "nights", "pax", "rooms", "meal_plan", "child_ages"}
)


def desk_room_ids(body: Any) -> list[str]:
    """The room type ids of a desk entry's lines (the text after ``rt:``); [] when the body is not one."""
    lines = body.get("lines") if isinstance(body, dict) else None
    if not isinstance(lines, list):
        return []
    ids = [line.get("component_id") for line in lines if isinstance(line, dict)]
    return [i[len(DESK_ROOM_PREFIX) :] for i in ids if isinstance(i, str) and i.lower().startswith(DESK_ROOM_PREFIX)]


def _desk_line_ok(line: Any) -> bool:
    if not isinstance(line, dict) or not {"component_id", "pax"} <= set(line) or not set(line) <= _DESK_LINE_FIELDS:
        return False
    rooms = line.get("rooms") or []
    return isinstance(rooms, list) and all(isinstance(r, dict) and r.get("room_type_id") is None for r in rooms)


def desk_entry_body_ok(body: Any) -> bool:
    """Exactly the entry fields (no ``override_total`` / ``override_reason``), the agency reference marked, at least one
    line, every line an ``rt:`` room line without ``departure_id`` and without a room's own ``room_type_id``."""
    if not _fields_ok(body, _DESK_FIELDS, _DESK_FIELDS, "agency_ref"):
        return False
    lines = body["lines"]
    if not isinstance(lines, list) or not lines or not all(_desk_line_ok(line) for line in lines):
        return False
    return len(desk_room_ids(body)) == len(lines)


# A10e-6 (AA-1175 S290): the checker's rejection of the E2E owner's band change carries a marked reason only.
def policy_reject_body_ok(body: Any) -> bool:
    return _fields_ok(body, frozenset({"reason"}), frozenset({"reason"}), "reason")


# A10e-6 (AA-1158 S290): the maker's supplier bill. The supplier's bill number carries the mark; a trip case, never a
# departure; no notes text; lines are exactly a supplier booking and an amount (the bk-045 trigger holds each line to
# the bill's supplier and case). The supplier and the case are then checked synthetic (app.auth.e2e_staff_finance).
_BILL_REQUIRED = frozenset(
    {"supplier_id", "trip_case", "bill_number", "currency", "amount", "issue_date", "due_date", "lines"}
)
_BILL_LINE_FIELDS = frozenset({"supplier_booking_id", "amount"})


def bill_body_ok(body: Any) -> bool:
    if not _fields_ok(body, _BILL_REQUIRED, _BILL_REQUIRED | {"notes"}, "bill_number"):
        return False
    lines = body["lines"]
    return (
        body.get("notes") is None
        and isinstance(body["trip_case"], str)
        and bool(body["trip_case"].strip())
        and isinstance(lines, list)
        and len(lines) > 0
        and all(isinstance(line, dict) and set(line) == _BILL_LINE_FIELDS for line in lines)
    )


# A10e-14 (AA-1364 S321): the finance maker's payout of a synthetic bill. A bank transfer with a marked reference, the
# amount and the day; no note text, no duplicate-reference override (the bill is checked synthetic in
# app.auth.e2e_staff_finance; the amount and the three-person rule stay the service's and the DB's).
_PAYOUT_FIELDS = frozenset({"amount", "method", "paid_on", "reference"})
PAYOUT_METHOD = "bank_transfer"


def payout_body_ok(body: Any) -> bool:
    return _fields_ok(body, _PAYOUT_FIELDS, _PAYOUT_FIELDS, "reference") and body["method"] == PAYOUT_METHOD


# A10e-7 (S305): a supplier's answer to a booking request. The supplier's reference is marked (so an E2E answer is told
# apart in the data); a decline names its code and no reference.
_ANSWER_FIELDS = frozenset({"outcome", "supplier_ref", "new_net_amount", "new_net_currency", "decline_code"})
ANSWER_OUTCOMES = frozenset({"confirmed", "confirmed_new_net", "declined"})


def answer_body_ok(body: Any) -> bool:
    if not _fields_ok(body, frozenset({"outcome"}), _ANSWER_FIELDS) or body["outcome"] not in ANSWER_OUTCOMES:
        return False
    ref = body.get("supplier_ref")
    if body["outcome"] == "declined":
        return ref is None
    return isinstance(ref, str) and ref.strip().startswith(SYNTHETIC_SUPPLY_MARK)


# A10e-9 (AA-1381 S307): Quick add DMC. The route's five fields only: the marked company name and a contact e-mail on
# the reserved ``example.invalid`` domain (RFC 2606: never delivered, never a real person); the payment terms are the
# route's own codes and numbers (no free text).
QUICK_ADD_EMAIL_DOMAIN = "example.invalid"
_QUICK_ADD_FIELDS = frozenset({"company_name", "country_code", "contact_email", "currency", "payment_terms"})
_QUICK_TERMS_FIELDS = frozenset({"basis", "deposit_percent", "due_days"})


def quick_add_body_ok(body: Any) -> bool:
    if not _fields_ok(body, _QUICK_ADD_FIELDS, _QUICK_ADD_FIELDS, "company_name"):
        return False
    email = body["contact_email"]
    local, at, domain = email.strip().lower().rpartition("@") if isinstance(email, str) else ("", "", "")
    return (
        bool(local and at)
        and domain == QUICK_ADD_EMAIL_DOMAIN
        and _fields_ok(body["payment_terms"], frozenset({"basis"}), _QUICK_TERMS_FIELDS)
    )


# A10e-9: the one-tour DMC package price (``?dry_run=true`` is a query flag, not body). The route's own fields, the tour
# key a text (its trip plan is then checked synthetic, app.auth.e2e_staff_supply), no notes text.
PACKAGE_TOUR_KEY = "tour_key"
_PACKAGE_PRICE_FIELDS = frozenset(
    {PACKAGE_TOUR_KEY, "currency", "valid_from", "valid_to", "nets", "single_supplement", "child_net",
     "child_age_min", "child_age_max", "notes"}
)  # fmt: skip


def package_price_body_ok(body: Any) -> bool:
    if not _fields_ok(body, frozenset({PACKAGE_TOUR_KEY}), _PACKAGE_PRICE_FIELDS):
        return False
    return isinstance(body[PACKAGE_TOUR_KEY], str) and body.get("notes") is None


# A10e-10 (AA-1400): the review sheet's batch approve and the submit of one import file.
_BATCH_ITEM_FIELDS = frozenset({"id", "diff_sha256"})


def batch_body_ok(body: Any) -> bool:
    """Exactly ``{"items": [{"id": <text>, "diff_sha256": <text>}, ...]}``, at least one item (the route's own model
    checks the values; every id is then checked to be the maker's version of a synthetic plan)."""
    if not isinstance(body, dict) or set(body) != {"items"} or not isinstance(body["items"], list) or not body["items"]:
        return False
    return all(
        isinstance(i, dict) and set(i) == _BATCH_ITEM_FIELDS and all(isinstance(v, str) for v in i.values())
        for i in body["items"]
    )


def reason_body_ok(body: Any) -> bool:
    """Exactly ``{"reason": <text>}`` (the route bounds its length)."""
    return isinstance(body, dict) and set(body) == {"reason"} and isinstance(body["reason"], str)


# A10e-11 (AA-1446, S316): a new draft version of a synthetic plan. Only the route's own fields (its model checks the
# values); ``copy_from`` only ``none`` or ``in_force`` (the plan's own prices), never another version id.
_DRAFT_CREATE_FIELDS = frozenset(
    {"copy_from", "label", "tariff_year", "travel_from", "travel_to", "sale_from", "sale_to", "reason"}
)
_DRAFT_COPY_FROM = frozenset({"none", "in_force"})


def draft_create_body_ok(body: Any) -> bool:
    """A JSON object of the create route's fields only; ``copy_from`` absent, ``none`` or ``in_force``."""
    if not isinstance(body, dict) or not set(body) <= _DRAFT_CREATE_FIELDS:
        return False
    copy_from = body.get("copy_from", "in_force")
    # A list or object is unhashable: check the type first so the fence refuses with 403, never a 500.
    return isinstance(copy_from, str) and copy_from in _DRAFT_COPY_FROM


# A10e-12 (AA-1457, S318): a SYNTHETIC tour's DMC and hotel choices and a synthetic agency's override for one tour.
# Only the route's own fields (its model checks the values); never a note (no free text is written by an E2E
# identity), and an agency override names its tour (never "every tour"). The records are checked in
# :mod:`app.auth.e2e_staff_tours`.
_TOUR_DMC_FIELDS = frozenset({"dmc_display", "supplier_id"})
_NIGHT_HOTEL_FIELDS = frozenset({"hotel_id", "room_type_id"})
_PARTNER_DMC_FIELDS = frozenset({"partner_id", "source_id", "dmc_display"})
_PARTNER_HOTEL_FIELDS = frozenset({"partner_id", "source_id", "hotel_display"})


def tour_dmcs_body_ok(body: Any) -> bool:
    """``{"dmc_display": …}`` with an optional ``supplier_id``."""
    return _fields_ok(body, frozenset({"dmc_display"}), _TOUR_DMC_FIELDS)


def tour_hotels_body_ok(body: Any) -> bool:
    """Exactly ``{"hotel_display": …}``."""
    return isinstance(body, dict) and set(body) == {"hotel_display"}


def night_hotel_body_ok(body: Any) -> bool:
    """``{"hotel_id": …, "room_type_id": …}``; a ``note`` only when null."""
    return _fields_ok(body, _NIGHT_HOTEL_FIELDS, _NIGHT_HOTEL_FIELDS | {"note"}) and body.get("note") is None


def _override_ok(body: Any, required: frozenset[str], allowed: frozenset[str]) -> bool:
    return (
        _fields_ok(body, required, allowed | {"note"})
        and body.get("note") is None
        and isinstance(body["source_id"], str)
    )


def partner_dmc_body_ok(body: Any) -> bool:
    """One agency, one tour (``source_id`` a string), the mode and an optional ``supplier_id``; a null note only."""
    return _override_ok(body, _PARTNER_DMC_FIELDS, _PARTNER_DMC_FIELDS | {"supplier_id"})


def partner_hotel_body_ok(body: Any) -> bool:
    """One agency, one tour (``source_id`` a string) and the mode; a null note only."""
    return _override_ok(body, _PARTNER_HOTEL_FIELDS, _PARTNER_HOTEL_FIELDS)


def components_body_ok(body: Any) -> bool:
    """A10e-13 (AA-1471): the component editor's body, ``{"items": [...]}`` of objects (what each item names is checked
    against the maker's synthetic supply, :mod:`app.auth.e2e_staff_pricing`)."""
    if not isinstance(body, dict) or set(body) != {"items"} or not isinstance(body["items"], list):
        return False
    return all(isinstance(i, dict) for i in body["items"])
