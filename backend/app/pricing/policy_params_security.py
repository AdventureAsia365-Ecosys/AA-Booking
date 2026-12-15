"""The staff sign-in parameters of the pricing policy registry (AA-1111 slice S2, bk-061, root ADR 0006c).

Booking keeps every admin-editable policy value in ``booking.pricing_policy`` (Pricing > Policy, S279), so the
administrator MFA switch is a parameter too, in its own page section "security" ("Staff sign-in"), approved by the
administrator group. :mod:`app.pricing.policy_params` builds a :class:`~app.pricing.policy_params.Param` from each
spec here (plain data, so this module imports nothing from it). Read by :mod:`app.auth.admin_mfa`.

AA-1158 (bk-064, tech lead S285 Q4 / Q5): the two business-owner self-approval switches, in the same section and
approved by the administrator group. Pricing > Policy itself stays two-person, so the business owner never turns them
on or off alone. Read by :mod:`app.auth.self_approval`.

AA-1158 part 2 (bk-067, tech lead S285 Q10): the payout lock after a supplier bank account change, in hours, in the
same section and approved by the administrator group. Read by :mod:`app.suppliers.bank_accounts` and by the database
(``booking.supplier_payouts_bank_lock``, the same value in force). Also the call-back window: how many days back the
approval of a bank account looks for changes of the supplier's contacts (the person who entered the account may not
have changed them; anyone else's change is shown on the approval card). Read by :mod:`app.suppliers.bank_accounts`.

AA-1405 (bk-097, tech lead S311 automation over approval): how many ICT days back the "Decided by rules" watch row of
Today counts the decisions the rules made on their own, in the same section and approved by the administrator group
(the oversight of the system's own decisions is never widened or narrowed by one person). Read by
:mod:`app.rule_decisions`.

AA-1412 (bk-097, S311 owner agenda item 2), relabelled by AA-1416 (tech lead S312: AA never pays a supplier fee by
design): how many ICT days (today included) the "Cancellations with a contract mismatch" watch row of Today lists, same
section and group. Read by :mod:`app.b2b.cancel_mismatch`; the key name stays (bk-097 seeded it).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

BANK_LOCK_HOURS = "supplier_bank_payout_lock_hours"
CONTACT_CHANGE_DAYS = "supplier_bank_contact_change_days"
RULE_DECISIONS_WINDOW_DAYS = "rule_decisions_window_days"
AA_LOSS_WINDOW_DAYS = "cancellation_aa_loss_window_days"

SPECS: tuple[dict[str, Any], ...] = (
    {
        "key": "staff_admin_mfa_required",
        "type": "boolean",
        "unit": None,
        "question": "S285",
        "group": "admin",
        "label": "Administrators need an authenticator code",
        "help": "On: a Booking administrator session signed in without an authenticator app code is refused.",
        "used_by": "app.auth.admin_mfa",
        "section": "security",
    },
    {
        "key": "owner_self_approval_allowed",
        "type": "boolean",
        "unit": None,
        "question": "S285 Q5",
        "group": "admin",
        "label": "The business owner may approve her own work",
        "help": "On: the business owner approves a supplier, contract, price, season, bill, agency payment, price "
        "adjustment or billing entity change she made herself; each one is flagged and listed in the audit log.",
        "used_by": "app.auth.self_approval",
        "section": "security",
    },
    {
        "key": "owner_payout_after_approval_allowed",
        "type": "boolean",
        "unit": None,
        "question": "S285 Q4",
        "group": "admin",
        "label": "The business owner may pay a bill she approved",
        "help": "On: the business owner records the payout of a supplier bill she approved; the payout is flagged. "
        "Nobody else ever pays a bill they approved.",
        "used_by": "app.auth.self_approval",
        "section": "security",
    },
    {
        "key": "owner_self_approval_partner_prices_allowed",
        "type": "boolean",
        "unit": None,
        "question": "S295 D4",
        "group": "admin",
        "label": "The business owner may approve her own agency discounts and rate cards",
        "help": "On (with the switch above): the business owner approves an agency tier discount or contract rate card "
        "she entered herself; each one is flagged and listed in the audit log. Turn it off at the first paying agency.",
        "used_by": "app.auth.self_approval",
        "section": "security",
    },
    {
        "key": BANK_LOCK_HOURS,
        "type": "integer",
        "unit": "hours",
        "question": "S285 Q10",
        "group": "admin",
        "label": "Supplier payouts locked after a bank account change (hours)",
        "help": "No payout to a supplier while a bank account change waits for approval, nor for this many hours after "
        "one is approved.",
        "used_by": "app.suppliers.bank_accounts",
        "section": "security",
        "minimum": Decimal("1"),
        "maximum": Decimal("168"),
    },
    {
        "key": CONTACT_CHANGE_DAYS,
        "type": "integer",
        "unit": "days",
        "question": "S285 Q10",
        "group": "admin",
        "label": "Supplier contact changes checked before a bank account approval (days)",
        "help": "A bank account change is refused when the person who entered it changed the supplier's contacts in "
        "this many days; anyone else's change in that time is shown to the approver before the call-back.",
        "used_by": "app.suppliers.bank_accounts",
        "section": "security",
        "minimum": Decimal("1"),
        "maximum": Decimal("365"),
    },
    {
        "key": RULE_DECISIONS_WINDOW_DAYS,
        "type": "integer",
        "unit": "days",
        "question": "S311",
        "group": "admin",
        "label": "Decided by rules: days shown on Today",
        "help": "Today lists the decisions the system made on its own (lines accepted on the suppliers' full "
        "confirmation) from this many days back; on a Monday it always reaches back to Saturday.",
        "used_by": "app.rule_decisions",
        "section": "security",
        "minimum": Decimal("1"),
        "maximum": Decimal("31"),
    },
    {
        "key": AA_LOSS_WINDOW_DAYS,
        "type": "integer",
        "unit": "days",
        "question": "S311",
        "group": "admin",
        "label": "Cancellations with a contract mismatch: days shown on Today",
        "help": "Today lists the agency cancellations of this many days (today included) where a supplier's fee "
        "could not be passed on to the agency (unknown, above the booking total, or above its contract terms).",
        "used_by": "app.b2b.cancel_mismatch",
        "section": "security",
        "minimum": Decimal("1"),
        "maximum": Decimal("365"),
    },
)
