"""The agency cancellation fee rule of the pricing policy registry (AA-1416, bk-098; tech lead S312; AA-Booking ADR
0003, Proposed).

When an agency cancels, every DMC booking of the case is cancelled too and the DMC fees by their contract tiers are
passed on to the agency; AA never absorbs one by design. How the agency's fee combines its own schedule fee with the
DMC fees is this parameter (section payments, approved by finance): ``max_policy_or_supplier`` (the higher of the two;
seeded) or ``supplier_plus_policy`` (the DMC fees plus the schedule fee as AA's own fee). The business owner picks
(owner agenda item of ADR 0003). Read by :mod:`app.b2b.cancel_charge`.

AA-1426 (bk-099): when a DMC confirms its fee after the cancel, the agency's charge follows by adjustments
(:mod:`app.b2b.cancel_adjust`). ``b2b_cancel_adjustment_waive_limit_usd``: an increase up to this amount is not billed
(seeded 0: every increase is billed).

:mod:`app.pricing.policy_params` builds a :class:`~app.pricing.policy_params.Param` from each spec here (plain data,
so this module imports nothing from it).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

CANCEL_FEE_RULE = "b2b_cancel_fee_rule"
CANCEL_FEE_RULES = ("max_policy_or_supplier", "supplier_plus_policy")
ADJUSTMENT_WAIVE_LIMIT = "b2b_cancel_adjustment_waive_limit_usd"
KEYS = (CANCEL_FEE_RULE, ADJUSTMENT_WAIVE_LIMIT)

SPECS: tuple[dict[str, Any], ...] = (
    {
        "key": CANCEL_FEE_RULE,
        "type": "code",
        "unit": None,
        "question": "S312",
        "group": "finance",
        "label": "Agency cancellation fee covers the supplier fees",
        "help": "How an agency's cancellation fee covers what the suppliers (DMCs) charge for cancelling: the higher "
        "of the agency's own fee and the supplier fees passed on, or the supplier fees plus the agency's own fee.",
        "used_by": "app.b2b.cancel_charge",
        "section": "payments",
        "choices": CANCEL_FEE_RULES,
    },
    {
        "key": ADJUSTMENT_WAIVE_LIMIT,
        "type": "decimal",
        "unit": "USD",
        "question": "S312",
        "group": "finance",
        "label": "Cancellation fee increase not billed up to",
        "help": "When a supplier (DMC) confirms its cancellation fee after the agency was charged, an increase of the "
        "agency's charge up to this amount is not billed; 0 bills every increase.",
        "used_by": "app.b2b.cancel_adjust",
        "section": "payments",
        "minimum": Decimal("0"),
        "maximum": Decimal("1000"),
    },
)
