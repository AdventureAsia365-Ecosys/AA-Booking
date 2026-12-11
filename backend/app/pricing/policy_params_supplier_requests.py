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
- AA-1359 (bk-083): ``final_quote_free_cancel_increase_pct`` (seeded 8 the same day) is retired (tech lead decision
  S305: no free-cancel right after a final quote, the agency decides on the reported price; listed in
  :data:`app.pricing.policy_params.RETIRED`, its rows stay as history).
- AA-1355 (bk-087, root ADR 0024 decision 2): two AA defaults of contract-driven terms, :data:`TERMS_SPECS`
  (tech lead decisions of 05/12/2026): ``b2b_auto_accept_full_confirm`` (true; a line is accepted with no staff step
  when its suppliers confirm every item, unless the DMC contract says otherwise; read through
  :mod:`app.terms.registry`) and ``b2b_hold_after_price_change_hours`` (48; the agency's hold after a supplier's final
  price changes it; read by :mod:`app.terms.price_hold` since bk-089, and by the DMC contract warnings).
- AA-1355 (bk-090, root ADR 0024 decision 13): ``b2b_voucher_release_days_before`` (7; the agency gets its traveller
  vouchers only once the booking is paid in full and this many days or fewer before the first service; read by
  :mod:`app.b2b.vouchers`), section "operations", approved by the pricing group.
- AA-1322 (bk-091; UI/UX audit of 01/12/2026): ``b2b_desk_hold_ends_soon_hours`` (24), section "desk": a live agency
  hold that ends within it is listed on the B2B desk inbox (:mod:`app.b2b.desk_inbox`).
- AA-1411 (bk-096; tech lead S311 "light and friendly for the DMC"): the DMC's answer link, section "operations",
  approved by an administrator (:mod:`app.b2b.supplier_request_links`): ``supplier_request_link_answers`` (true: the
  e-mails carry the link and the link takes answers; false: the e-mail asks for a reply as before),
  ``supplier_request_link_valid_days`` (14; a link works this many days after its e-mail, less when the request
  closes) and ``supplier_request_link_per_minute`` (20; how often one link may open or answer the page in a minute,
  per API task; every link not yet opened that minute, real or made up, counts in one shared allowance first).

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

AUTO_ACCEPT_FULL_CONFIRM = "b2b_auto_accept_full_confirm"  # AA-1355 (bk-087)
HOLD_AFTER_PRICE_CHANGE_HOURS = "b2b_hold_after_price_change_hours"  # AA-1355 (bk-087)
VOUCHER_RELEASE_DAYS = "b2b_voucher_release_days_before"  # AA-1355 (bk-090, ADR 0024 decision 13)
DESK_HOLD_ENDS_SOON_HOURS = "b2b_desk_hold_ends_soon_hours"  # AA-1322 (bk-091)
LINK_ANSWERS = "supplier_request_link_answers"  # AA-1411 (bk-096)
LINK_VALID_DAYS = "supplier_request_link_valid_days"  # AA-1411 (bk-096)
LINK_PER_MINUTE = "supplier_request_link_per_minute"  # AA-1411 (bk-096)
LINK_KEYS = (LINK_ANSWERS, LINK_VALID_DAYS, LINK_PER_MINUTE)

_SENDER = "app.b2b.supplier_requests"
_LINKS = "app.b2b.supplier_request_links"
_REMINDER = "app.b2b.supplier_request_mail"
SPECS: tuple[dict[str, Any], ...] = (
    {
        "key": ANSWER_HOURS,
        "type": "integer",
        "unit": "hours",
        "question": "PR-33",
        "group": "pricing",
        "label": "Supplier request: hours to answer",
        "help": "How long a supplier has to answer a booking request before it shows as overdue, unless its "
        "contract sets its own time; a change applies to requests sent after it.",
        "used_by": "app.terms.registry",  # AA-1355: the AA default of a DMC contract rule (app.terms.dmc resolves it)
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
    # AA-1355 (bk-087, root ADR 0024): the AA defaults of contract-driven terms, in the sections they act on.
    {
        "key": HOLD_AFTER_PRICE_CHANGE_HOURS,
        "type": "integer",
        "unit": "hours",
        "question": "ADR 0024",
        "group": "pricing",
        "label": "Hold kept after a price change",
        "help": "Hours an agency keeps its hold after a supplier's final price changes it; never longer than the "
        "DMC's stated price hold.",
        "used_by": "app.terms.price_hold",  # AA-1355 (bk-089): a final quote keeps the agency's hold this long
        "section": "holds",
        "minimum": Decimal("1"),
        "maximum": Decimal("720"),
    },
    {
        "key": AUTO_ACCEPT_FULL_CONFIRM,
        "type": "boolean",
        "unit": None,
        "question": "ADR 0024",
        "group": "pricing",
        "label": "Accept a line on the supplier's full confirmation",
        "help": "When every supplier of an on-request line confirms, the line is accepted with no staff step; a DMC "
        "contract may say otherwise.",
        "used_by": "app.terms.registry",
        "section": "desk",
    },
    # AA-1355 (bk-090, root ADR 0024 decision 13): when the agency gets its traveller vouchers.
    {
        "key": VOUCHER_RELEASE_DAYS,
        "type": "integer",
        "unit": "days",
        "question": "ADR 0024",
        "group": "pricing",
        "label": "Traveller vouchers issued (days before the first service)",
        "help": "The agency gets its traveller vouchers once the booking is paid in full, every supplier confirmed and "
        "the first service is this many days away or fewer.",
        "used_by": "app.b2b.vouchers",
        "section": "operations",
        "minimum": Decimal("0"),
        "maximum": Decimal("60"),
    },
    # AA-1322 (bk-091): the B2B desk inbox lists a live agency hold that ends within this many hours.
    {
        "key": DESK_HOLD_ENDS_SOON_HOURS,
        "type": "integer",
        "unit": "hours",
        "question": "S300",
        "group": "pricing",
        "label": "Desk inbox: hold ends soon (hours)",
        "help": "A live agency hold that ends within this many hours is listed on the B2B desk inbox, so staff chase "
        "its open suppliers or remind the agency before it ends.",
        "used_by": "app.b2b.desk_inbox",
        "section": "desk",
        "minimum": Decimal("1"),
        "maximum": Decimal("168"),
    },
    # AA-1411 (bk-096): the DMC answers through one friendly link (tech lead S311); an administrator approves.
    {
        "key": LINK_ANSWERS,
        "type": "boolean",
        "unit": None,
        "question": "S311",
        "group": "admin",
        "label": "Supplier request: answer link",
        "help": "The supplier request e-mails carry a link where the supplier confirms, declines or gives a new price "
        "with no sign-in; off: the e-mails ask for a reply and the link pages say to reply.",
        "used_by": _LINKS,
        "section": "operations",
    },
    {
        "key": LINK_VALID_DAYS,
        "type": "integer",
        "unit": "days",
        "question": "S311",
        "group": "admin",
        "label": "Supplier request: answer link works for (days)",
        "help": "Days an answer link works after its e-mail went out; it stops sooner when the request is withdrawn or "
        "the booking is confirmed.",
        "used_by": _LINKS,
        "section": "operations",
        "minimum": Decimal("1"),
        "maximum": Decimal("60"),
    },
    {
        "key": LINK_PER_MINUTE,
        "type": "integer",
        "unit": None,
        "question": "S311",
        "group": "admin",
        "label": "Supplier request: answer link uses per minute",
        "help": "How many times one answer link may open or answer its page in a minute (per API task); every link "
        "not yet opened that minute, real or made up, counts in one shared allowance before the database is read.",
        "used_by": _LINKS,
        "section": "operations",
        "minimum": Decimal("5"),
        "maximum": Decimal("600"),
    },
)
