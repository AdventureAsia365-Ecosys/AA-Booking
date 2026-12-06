"""The rule registry of contract-driven B2B terms (root ADR 0024 decision 1; AA-1355, slice "DMC commercial rules").

The tech lead's rule (S305, 05/12/2026): the B2B business rules live in the contract of each DMC and each agency, and
Pricing > Policy holds only the defaults. Every negotiable rule has **one owner and one home**: this registry says,
per key,

- its **owner**: the DMC contract (this slice), the agency agreement (a later slice) or AA-internal (never in a
  contract, so never here);
- its **override home**: the nullable typed column of that owner's terms (``booking.supplier_contract_terms`` for a
  DMC, bk-087); NULL there means "use the AA default";
- its **default home**: the Pricing > Policy key that applies when the contract sets nothing, or why there is none
  (``no_default``: ADR 0024 decision 12, a DMC that states no price hold is flagged, never given one);
- its **range**: the bounds the API accepts (the DB CHECK ``supplier_contract_terms_rules_chk`` mirrors them);
- who **approves** a change (a DMC rule is published with its contract by a second person, bk-008), when it is
  **frozen** (``snapshot``), whether the agency may ever see it (a DMC rule never), and its line in the DMC contract
  schedule (the template slice renders these).

Values are never here: the AA defaults live in ``booking.pricing_policy``, the contract values in the contract terms.
``tests/unit/test_aa1355_dmc_rules.py`` checks one home per key and a default (or a reason) for every key, and that no
module outside ``app/terms`` reads a contractable default key from the policy directly.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from app.errors import Invalid

DMC_CONTRACT = "dmc_contract"
AGENCY_AGREEMENT = "agency_agreement"
OWNERS = (DMC_CONTRACT, AGENCY_AGREEMENT)

INTEGER = "integer"
BOOLEAN = "boolean"
DECIMAL = "decimal"

# Where a resolved value came from (ADR 0024 decision 5: every decision records value + source + ref).
CONTRACT = "contract"
DEFAULT = "default"
NOT_STATED = "not_stated"
SOURCES = (CONTRACT, DEFAULT, NOT_STATED)

PCT_PLACES = Decimal("0.01")  # technical-constant: numeric(5,2) precision of a % column


@dataclass(frozen=True)
class Rule:
    key: str  # the override column (and the key in a terms basis)
    owner: str  # one of OWNERS
    type: str  # INTEGER | BOOLEAN | DECIMAL
    unit: str | None
    default_key: str | None  # the Pricing > Policy key of the AA default, or None (then ``no_default`` says why)
    minimum: Decimal | None
    maximum: Decimal | None
    snapshot: str  # when the value is frozen for a decision
    enforced: bool  # True: a behaviour reads it today; False: stored and shown, enforced by a later slice
    schedule_line: str  # the clause line of the counterparty's schedule (English; the template slice renders it)
    no_default: str = ""
    agency_visible: bool = False
    approval: str = "contract_publish"  # a second person publishes the contract with it (bk-008)
    pending: str = ""  # enforced False only: what is missing before the code acts on it


DMC_RULES: tuple[Rule, ...] = (
    Rule(
        "request_answer_hours",
        DMC_CONTRACT,
        INTEGER,
        "hours",
        "supplier_request_answer_hours",
        Decimal("1"),
        Decimal("720"),
        snapshot="supplier_request",
        enforced=True,
        schedule_line="The supplier answers a booking request within {value} hours.",
    ),
    Rule(
        "auto_accept_full_confirm",
        DMC_CONTRACT,
        BOOLEAN,
        None,
        "b2b_auto_accept_full_confirm",
        None,
        None,
        snapshot="supplier_request",
        enforced=True,
        schedule_line="A confirmation of every item of a request binds the supplier at the stated net.",
    ),
    Rule(
        "price_hold_hours",
        DMC_CONTRACT,
        INTEGER,
        "hours",
        None,
        Decimal("1"),
        Decimal("720"),
        snapshot="supplier_request",
        enforced=False,
        schedule_line="A new net the supplier confirms is held for {value} hours.",
        no_default="ADR 0024 decision 12: the DMC must state its price hold; one that states none is asked again.",
        pending="The agency's hold after a price change is not limited by the DMC price hold yet.",
    ),
    Rule(
        "surcharge_notice_days",
        DMC_CONTRACT,
        INTEGER,
        "days",
        "surcharge_notice_days",
        Decimal("0"),
        Decimal("365"),
        snapshot="supplier_request",
        enforced=False,
        schedule_line="The supplier announces a surcharge at least {value} days before the service.",
        pending="Surcharges after confirmation are not built yet.",
    ),
    Rule(
        "surcharge_free_cancel_pct",
        DMC_CONTRACT,
        DECIMAL,
        "%",
        "surcharge_free_cancel_pct",
        Decimal("0.01"),
        Decimal("100"),
        snapshot="supplier_request",
        enforced=False,
        schedule_line="Above a {value} % surcharge AA may cancel free of charge.",
        pending="Surcharges after confirmation are not built yet.",
    ),
)
RULES: dict[str, Rule] = {r.key: r for r in DMC_RULES}
DMC_KEYS = tuple(r.key for r in DMC_RULES)
# The Pricing > Policy keys that are AA defaults of a contractable rule: read through app.terms only (the lint guard).
DEFAULT_KEYS = tuple(sorted({r.default_key for r in RULES.values() if r.default_key}))


def _number(key: str, value: Any) -> Decimal:
    try:
        number = Decimal(str(value).strip()) if not isinstance(value, bool) else None
    except InvalidOperation:
        number = None
    if number is None or not number.is_finite():
        raise Invalid(f"invalid_{key}", f"{key} is a number")
    return number


def parse_value(key: str, value: Any) -> Any:
    """The stored value of one rule (``None`` = inherit the AA default), or 422 ``invalid_<key>`` naming the range."""
    rule = RULES.get(key)
    if rule is None:
        raise Invalid("not_editable", f"not editable: {key}")
    if value is None:
        return None
    if rule.type == BOOLEAN:
        if not isinstance(value, bool):
            raise Invalid(f"invalid_{key}", f"{key} is true, false or empty (the AA default)")
        return value
    number = _number(key, value)
    low, high = rule.minimum, rule.maximum
    if rule.type == INTEGER:
        if isinstance(value, float) or number != number.to_integral_value() or not low <= number <= high:  # type: ignore[operator]
            raise Invalid(f"invalid_{key}", f"{key} is a whole number from {low} to {high}")
        return int(number)
    if number != number.quantize(PCT_PLACES) or not low <= number <= high:  # type: ignore[operator]
        raise Invalid(f"invalid_{key}", f"{key} is a number above 0, at most {high}, with at most 2 decimals")
    return number.quantize(PCT_PLACES)


def parse(data: Mapping[str, Any], keys: tuple[str, ...] = DMC_KEYS) -> dict[str, Any]:
    """Validate a full rules body (every key optional, absent = None) into stored values, or 422 naming the key."""
    unknown = sorted(set(data) - set(keys))
    if unknown:
        raise Invalid("not_editable", f"not editable: {', '.join(unknown)}")
    return {key: parse_value(key, data.get(key)) for key in keys}


def out_value(key: str, value: Any) -> Any:
    """The JSON shape of a value: a % as a decimal text (never a float), the rest as is."""
    if value is None:
        return None
    if RULES[key].type == DECIMAL:
        return format(Decimal(str(value)).quantize(PCT_PLACES), "f")
    return value


def policy_value(key: str, stored: Any) -> Any:
    """The AA default of ``key`` in the rule's own type, from the stored policy shape (a % is a decimal text)."""
    if stored is None:
        return None
    if RULES[key].type == DECIMAL:
        return Decimal(str(stored)).quantize(PCT_PLACES)
    if RULES[key].type == INTEGER:
        return int(stored)
    return bool(stored)
