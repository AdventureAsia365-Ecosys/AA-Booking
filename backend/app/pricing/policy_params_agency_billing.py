"""The per-booking agency invoice parameter of the pricing policy registry (AA-1361, bk-084; Jira PR-33 pipeline steps
4, 5 and 7, business owner decision D4c of 04/12/2026).

When AA confirms a booking, the job ``bk_booking_invoices`` (:mod:`app.agency_billing.booking_invoices`) issues the
agency's deposit invoice at once. Decision D4c: its due day follows the supplier contracts that priced the booking
(:mod:`app.agency_billing.booking_terms`); when none of them sets a deposit, it is due this many business days later
(the AA default; Mon-Fri in the operations time zone, SQL ``booking.b2b_answer_due``, which caps a count at 10). The
AA default deposit % and balance days stay the agency payment terms (Agency billing > Settings); this value lives in
the existing section "agency billing" of Pricing > Policy, approved by finance like the reminder steps. bk-084 seeds 3.
A change applies to invoices issued after it.

:mod:`app.pricing.policy_params` builds a :class:`~app.pricing.policy_params.Param` from each spec here (plain data,
so this module imports nothing from it). AA-1416 (bk-098): the agency cancellation fee rule (another money rule of the
agency, section payments) rides along at the end (:mod:`app.pricing.policy_params_cancel`).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.pricing import policy_params_cancel

DEPOSIT_DUE_BUSINESS_DAYS = "agency_deposit_due_business_days"
KEYS = (DEPOSIT_DUE_BUSINESS_DAYS,)

SPECS: tuple[dict[str, Any], ...] = (
    {
        "key": DEPOSIT_DUE_BUSINESS_DAYS,
        "type": "integer",
        "unit": "business days",
        "question": "PR-33",
        "group": "finance",
        "label": "Deposit due after confirmation",
        "help": "Business days (Mon-Fri, operations time zone) after AA confirms a booking that the agency's deposit "
        "invoice is due when no supplier contract of the booking sets a deposit; a change applies to invoices issued "
        "after it.",
        "used_by": "app.agency_billing.booking_invoices",
        "section": "agency_billing",
        "minimum": Decimal("0"),
        "maximum": Decimal("10"),
    },
    *policy_params_cancel.SPECS,  # AA-1416 (bk-098)
)
