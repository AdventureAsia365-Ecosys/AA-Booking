"""The supplier request parameters of the pricing policy registry (AA-1357, bk-081; PR-33 pipeline steps 1 to 3).

Before the agency quotes its client, AA asks every supplier of an on-request line whether it can serve it
(:mod:`app.b2b.supplier_requests`). How long the supplier has to answer and how often AA reminds it are policy values
(tech lead S279: every timing is an admin-edited setting, never a code literal), in the existing section
"operations" of Pricing > Policy, approved by the pricing group (product / contracting) like the other supply
timings. The S302 gap analysis (question 3) chose the defaults bk-081 seeds: 24 hours to answer, a first reminder
after 12 hours, then every 8 hours, at most 6 reminders. AA-1383 (bk-085; owner meeting of 04/12/2026, D4a option C:
"reply within 24 h, reminders at hour 12 and hour 20, then an overdue alert"): the second reminder is its own value
(``supplier_request_second_reminder_hours``, seeded 20) and no automatic reminder falls at or after the due time, so
the interval only spaces reminders after the second one while the answer is not yet due.

- the answer window is copied onto each request when it is sent (``answer_hours``), so a later edit changes the due
  time of new requests only;
- the reminder timings are read by the reminder run (:mod:`app.b2b.supplier_request_mail`) every time it schedules
  the next reminder, so an edit applies to the next reminder of every open request.
- AA-1359 (bk-083, PR-33 R3, D4b = C legal guard, S305): ``final_quote_free_cancel_increase_pct`` (section quotes,
  approved by the administrator, seeded 8): a final quote made while the agency's hold was live that raises the total
  by more than this percentage over the total the agency held at gives the agency a right to cancel at no charge
  (:mod:`app.b2b.final_quote`); the value used is kept on the final quote row.

:mod:`app.pricing.policy_params` builds a :class:`~app.pricing.policy_params.Param` from each spec here (plain data,
so this module imports nothing from it).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

ANSWER_HOURS = "supplier_request_answer_hours"
FIRST_REMINDER_HOURS = "supplier_request_first_reminder_hours"
REMINDER_EVERY_HOURS = "supplier_request_reminder_every_hours"
MAX_REMINDERS = "supplier_request_max_reminders"
SECOND_REMINDER_HOURS = "supplier_request_second_reminder_hours"  # AA-1383 (bk-085)
KEYS = (ANSWER_HOURS, FIRST_REMINDER_HOURS, SECOND_REMINDER_HOURS, REMINDER_EVERY_HOURS, MAX_REMINDERS)  # the timings
# What the reminder run reads, in the order app.b2b.supplier_request_mail.next_reminder takes them.
CADENCE_KEYS = (FIRST_REMINDER_HOURS, SECOND_REMINDER_HOURS, REMINDER_EVERY_HOURS, MAX_REMINDERS)
# AA-1359 (bk-083): the rise after the hold beyond which the agency may cancel at no charge (legal guard of D4b = C).
FREE_CANCEL_INCREASE_PCT = "final_quote_free_cancel_increase_pct"

_SENDER = "app.b2b.supplier_requests"
_REMINDER = "app.b2b.supplier_request_mail"
_FINAL = "app.b2b.final_quote"
SPECS: tuple[dict[str, Any], ...] = (
    {
        "key": ANSWER_HOURS,
        "type": "integer",
        "unit": "hours",
        "question": "PR-33",
        "group": "pricing",
        "label": "Supplier request: hours to answer",
        "help": "How long a supplier has to answer a booking request before it shows as overdue; a change applies "
        "to requests sent after it.",
        "used_by": _SENDER,
        "section": "operations",
        "minimum": Decimal("1"),
        "maximum": Decimal("720"),
    },
    {
        "key": FIRST_REMINDER_HOURS,
        "type": "integer",
        "unit": "hours",
        "question": "PR-33",
        "group": "pricing",
        "label": "Supplier request: first reminder after (hours)",
        "help": "Hours after a booking request is sent that the supplier and the staff get the first reminder when "
        "the supplier has not answered.",
        "used_by": _SENDER,
        "section": "operations",
        "minimum": Decimal("1"),
        "maximum": Decimal("720"),
    },
    {
        "key": SECOND_REMINDER_HOURS,
        "type": "integer",
        "unit": "hours",
        "question": "PR-33",
        "group": "pricing",
        "label": "Supplier request: second reminder after (hours)",
        "help": "Hours after a booking request is sent that the supplier and the staff get the second reminder when "
        "the supplier has still not answered; no reminder goes out at or after the due time (the overdue alert does).",
        "used_by": _REMINDER,
        "section": "operations",
        "minimum": Decimal("1"),
        "maximum": Decimal("720"),
    },
    {
        "key": REMINDER_EVERY_HOURS,
        "type": "integer",
        "unit": "hours",
        "question": "PR-33",
        "group": "pricing",
        "label": "Supplier request: remind again every (hours)",
        "help": "Hours between two reminders after the second one, while the answer is not yet due (with 24 hours to "
        "answer and the second reminder at 20 hours, none).",
        "used_by": _REMINDER,
        "section": "operations",
        "minimum": Decimal("1"),
        "maximum": Decimal("168"),
    },
    {
        "key": MAX_REMINDERS,
        "type": "integer",
        "unit": None,
        "question": "PR-33",
        "group": "pricing",
        "label": "Supplier request: most reminders",
        "help": "The most reminders one booking request gets; after the last one the staff follow up by hand.",
        "used_by": _REMINDER,
        "section": "operations",
        "minimum": Decimal("0"),
        "maximum": Decimal("50"),
    },
    {
        "key": FREE_CANCEL_INCREASE_PCT,
        "type": "decimal",
        "unit": "%",
        "question": "PR-33",
        "group": "admin",
        "label": "Final quote: rise after the hold that allows a free cancel (above %)",
        "help": "When the suppliers' confirmed nets raise AA's price after the agency placed its hold by more than "
        "this percentage of the price it held at, the agency may cancel the booking at no charge (8 is the legal "
        "maximum).",
        "used_by": _FINAL,
        "section": "quotes",
        "minimum": Decimal("0"),
        # EU PTD / UK PTR: a rise above 8 % lets the traveller withdraw at no charge. Counsel may lower the figure per
        # market, never raise it (legal register, root ADR 0023), like surcharge_free_cancel_pct.
        "maximum": Decimal("8"),
    },
)
