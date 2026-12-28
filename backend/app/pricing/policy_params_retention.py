"""The retention parameters of AA-1475 (bk-112) in the pricing policy registry, section "retention": the windows of
notifications, trip case text and audit values, and one dry-run switch per job kind (:mod:`app.retention.policy`).

The tech lead approved the windows on 28/12/2026. The switches are seeded on: each kind only counts until an
administrator switches it off, after the first live run is approved. The bk-112 guards read the same values.

:mod:`app.pricing.policy_params` builds a :class:`~app.pricing.policy_params.Param` from each spec here (plain data,
so this module imports nothing from it but the cross checks).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.pricing import policy_cross_checks as cross

SPECS: tuple[dict[str, Any], ...] = (
    {
        "key": "retention_notification_read_days",
        "type": "integer",
        "unit": "days",
        "question": "S326",
        "group": "admin",
        "label": "Read notifications kept",
        "help": "A notification is deleted this many days after a staff member last read it.",
        "used_by": "app.retention.policy",
        "section": "retention",
        "minimum": Decimal("30"),
        "maximum": Decimal("365"),
        "cross_check": cross.read_not_longer,
    },
    {
        "key": "retention_notification_unread_days",
        "type": "integer",
        "unit": "days",
        "question": "S326",
        "group": "admin",
        "label": "Unread notifications kept",
        "help": "A notification nobody read is deleted this many days after it was made.",
        "used_by": "app.retention.policy",
        "section": "retention",
        "minimum": Decimal("90"),
        "maximum": Decimal("730"),
        "cross_check": cross.unread_not_shorter,
    },
    {
        "key": "retention_case_text_days",
        "type": "integer",
        "unit": "days",
        "question": "S326",
        "group": "admin",
        "label": "Trip case text kept",
        "help": "Notes, inquiry text, status notes and supplier booking notes of a closed or never sold trip case"
        " are redacted this many days after the later of the trip end and the last change; never while an"
        " invoice or bill is unpaid.",
        "used_by": "app.retention.policy",
        "section": "retention",
        "minimum": Decimal("180"),
        "maximum": Decimal("3650"),
    },
    {
        "key": "retention_audit_redact_days",
        "type": "integer",
        "unit": "days",
        "question": "S326",
        "group": "admin",
        "label": "Trip case audit values kept",
        "help": "Old and new values of trip case entries in the audit log are redacted after this many days; the "
        "entry stays, and money and approval entries keep their values.",
        "used_by": "app.retention.policy",
        "section": "retention",
        "minimum": Decimal("365"),
        "maximum": Decimal("3650"),
    },
    {
        "key": "retention_notifications_dry_run",
        "type": "boolean",
        "unit": None,
        "question": "S326",
        "group": "admin",
        "label": "Notifications: count only",
        "help": "While on, the notification clean-up only counts what it would delete.",
        "used_by": "app.retention.policy",
        "section": "retention",
    },
    {
        "key": "retention_case_text_dry_run",
        "type": "boolean",
        "unit": None,
        "question": "S326",
        "group": "admin",
        "label": "Trip case text: count only",
        "help": "While on, the trip case text clean-up only counts what it would redact.",
        "used_by": "app.retention.policy",
        "section": "retention",
    },
    {
        "key": "retention_audit_dry_run",
        "type": "boolean",
        "unit": None,
        "question": "S326",
        "group": "admin",
        "label": "Audit values: count only",
        "help": "While on, the audit value clean-up only counts what it would redact.",
        "used_by": "app.retention.policy",
        "section": "retention",
    },
)
