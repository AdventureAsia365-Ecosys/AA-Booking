"""The per-booking agency invoice parameter of the pricing policy registry (AA-1361, bk-084; Jira PR-33 pipeline steps
4, 5 and 7, business owner decision D4c default A).

When AA confirms a booking, the job ``bk_booking_invoices`` (:mod:`app.agency_billing.booking_invoices`) issues the
agency's deposit invoice at once, due this many business days later (Mon-Fri in the operations time zone, SQL
``booking.b2b_answer_due``, which caps a count at 10). The deposit % and the balance days stay the agency payment terms
(Agency billing > Settings); this value lives in the existing section "agency billing" of Pricing > Policy, approved by
finance like the reminder steps. bk-084 seeds 3 (decision A). A change applies to invoices issued after it.

:mod:`app.pricing.policy_params` builds a :class:`~app.pricing.policy_params.Param` from each spec here (plain data,
so this module imports nothing from it).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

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
        "invoice is due; a change applies to invoices issued after it.",
        "used_by": "app.agency_billing.booking_invoices",
        "section": "agency_billing",
        "minimum": Decimal("0"),
        "maximum": Decimal("10"),
    },
)
