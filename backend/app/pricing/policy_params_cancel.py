"""The agency cancellation fee rule of the pricing policy registry (AA-1416, bk-098; tech lead S312; AA-Booking ADR
0003, Proposed).

When an agency cancels, every DMC booking of the case is cancelled too and the DMC fees by their contract tiers are
passed on to the agency; AA never absorbs one by design. How the agency's fee combines its own schedule fee with the
DMC fees is this parameter (section payments, approved by finance): ``max_policy_or_supplier`` (the higher of the two;
seeded) or ``supplier_plus_policy`` (the DMC fees plus the schedule fee as AA's own fee). The business owner picks
(owner agenda item of ADR 0003). Read by :mod:`app.b2b.cancel_charge`.

:mod:`app.pricing.policy_params` builds a :class:`~app.pricing.policy_params.Param` from each spec here (plain data,
so this module imports nothing from it).
"""

from __future__ import annotations

from typing import Any

CANCEL_FEE_RULE = "b2b_cancel_fee_rule"
CANCEL_FEE_RULES = ("max_policy_or_supplier", "supplier_plus_policy")
KEYS = (CANCEL_FEE_RULE,)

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
)
