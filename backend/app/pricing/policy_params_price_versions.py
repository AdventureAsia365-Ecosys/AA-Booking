"""The price version span and expiry reminder parameters of the pricing policy registry (AA-1446, bk-102; the
business owner's pricing request of 18/12/2026).

A tour's price version (:mod:`app.catalog.price_versions`) may cover up to two years of travel, each date range typed
in it (a price row, a season range of a calendar) at most one year, and the pricing staff are reminded before a
version runs out. Tech lead 18/12: the three numbers are settings an administrator changes on Pricing > Policy (the
Booking settings registry: versioned, maker-checker, audited), never constants in code; so is who gets the end
e-mail (review S315). bk-102 seeds 2 years, 1 year, the steps 7, 30 and 60 days and the roles mailed (admin and
contracting, the roles that make price versions); the tables keep only a technical bound against broken data (a
season range at most ten years, bk-102). Read by :mod:`app.catalog.price_version_spans` and (the roles)
:mod:`app.catalog.price_version_expiry_mail`.

:mod:`app.pricing.policy_params` builds a :class:`~app.pricing.policy_params.Param` from each spec here (plain data,
so this module imports nothing from it but the cross checks).

AA-1438 (bk-105) adds ``tour_dmc_confirm_max``: the most trip plans one bulk confirm of the suggested tour DMCs
changes (:mod:`app.catalog.tour_dmc_suggest`), a price setup value in the same section. AA-1471 (bk-106) adds
``rehearsal_set_max``: the most trip plans the pilot rehearsal set may hold (:mod:`app.rehearsal_set`).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.pricing import policy_cross_checks as cross
from app.pricing.policy_params_ops import STAFF_ROLE_CHOICES

VERSION_MAX_YEARS = "price_version_max_years"
RANGE_MAX_YEARS = "price_range_max_years"
REMINDER_STEPS = "price_version_reminder_days"
KEYS = (VERSION_MAX_YEARS, RANGE_MAX_YEARS, REMINDER_STEPS)
# AA-1438 (bk-105): the bulk confirm cap of the suggested tour DMCs (app.catalog.tour_dmc_suggest), a price setup
# value kept here with the other price setup parameters.
TOUR_DMC_CONFIRM_MAX = "tour_dmc_confirm_max"
# AA-1471 (bk-106): the most trip plans of the pilot rehearsal set (app.rehearsal_set); goes with the set at go-live.
REHEARSAL_SET_MAX = "rehearsal_set_max"
# Read by the end e-mail only (app.catalog.price_version_expiry_mail), not by the span checks.
REMINDER_MAIL_ROLES = "price_version_reminder_mail_roles"

SPECS: tuple[dict[str, Any], ...] = (
    {
        "key": VERSION_MAX_YEARS,
        "type": "integer",
        "unit": "years",
        "question": "PR-33",
        "group": "pricing",
        "label": "Longest price version",
        "help": "How many years of travel dates one price version of a tour may cover; a longer version is refused.",
        "used_by": "app.catalog.price_version_spans",
        "section": "prices",
        "minimum": Decimal("1"),
        "maximum": Decimal("5"),
        "cross_check": cross.version_covers_range,
    },
    {
        "key": RANGE_MAX_YEARS,
        "type": "integer",
        "unit": "years",
        "question": "PR-33",
        "group": "pricing",
        "label": "Longest date range",
        "help": "How many years one date range typed in may cover: a price row of a version, a season range of a "
        "calendar; a longer range is refused (add another range for the next year).",
        "used_by": "app.catalog.price_version_spans",
        "section": "prices",
        "minimum": Decimal("1"),
        "maximum": Decimal("5"),
        "cross_check": cross.range_within_version,
    },
    {
        "key": REMINDER_STEPS,
        "type": "integers",
        "unit": "days",
        "question": "PR-33",
        "group": "pricing",
        "label": "Price version end reminders",
        "help": "Days before a published price version ends (with no later version after it) that the pricing staff "
        "are reminded on Today and by one e-mail, once per step.",
        "used_by": "app.catalog.price_version_spans",
        "section": "prices",
        "minimum": Decimal("1"),
        "maximum": Decimal("365"),
    },
    {
        "key": REMINDER_MAIL_ROLES,
        "type": "codes",
        "unit": None,
        "question": "PR-33",
        "group": "pricing",
        "label": "Price version end e-mail: staff roles",
        "help": "The active Booking staff of these roles, and of custom roles cloned from them that can still make "
        "price versions, get the price version end e-mail at each reminder step; empty = no e-mail.",
        "used_by": "app.catalog.price_version_expiry_mail",
        "section": "prices",
        "choices": STAFF_ROLE_CHOICES,
    },
    {
        "key": TOUR_DMC_CONFIRM_MAX,
        "type": "integer",
        "unit": "tours",
        "question": "S317",
        "group": "pricing",
        "label": "Most tours per DMC confirm",
        "help": "How many trip plans one bulk confirm of the DMCs suggested from the CIS tour-supplier link may "
        "change; a confirm of every pending tour stops there and says how many are left.",
        "used_by": "app.catalog.tour_dmc_suggest",
        "section": "prices",
        "minimum": Decimal("1"),
        "maximum": Decimal("2000"),
    },
    {
        "key": REHEARSAL_SET_MAX,
        "type": "integer",
        "unit": "tours",
        "question": "S318",
        "group": "pricing",
        "label": "Most tours in the rehearsal set",
        "help": "How many trip plans the pilot rehearsal set may hold: the tours an administrator lets the test "
        "account price with simulated prices before the pilot starts. A larger set is refused.",
        "used_by": "app.rehearsal_set",
        "section": "prices",
        "minimum": Decimal("1"),
        "maximum": Decimal("100"),
    },
)
