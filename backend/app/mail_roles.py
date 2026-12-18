"""Role mailboxes of Booking system e-mail (AA-1384, business owner decision D16 of the owner meeting of 04/12/2026).

D16: technical mail (alerts, reports, staff notices) answers to admin@, everything to or from agencies to sales@,
everything to or from suppliers / DMCs to info@. The three addresses are ONE administrator-edited value for CIS and
Booking, the CIS platform setting ``cis.platform.mail_role_mailboxes`` (CIS 529; Platform › Settings, maker-checker,
audited by the CIS settings registry). Booking holds no copy and no grant on the CIS settings tables: it reads the value
in force through the read-only contract view ``catalog.v_mail_role_mailboxes_v1`` (CIS 530, SELECT to role ``booking``
only, like the pilot fence of :mod:`app.auth.pilot_fence`).

- **Roles** (:data:`KIND_ROLES`, the table the tests and docs read): agency = the overdue invoice reminders
  (``bk_agency_invoice_reminders``); supplier = the booking request e-mail, its reminders and the withdrawn notice
  (``bk_supplier_request_mail``) and the purchase order (``bk_supplier_order_send``); technical = the contract expiry
  e-mail to staff (``bk_contract_expiry_watch``).
- **Reply-To.** Every message keeps the From of ``SES_FROM_ADDRESS`` (the verified sender; IAM pins it) and gets
  Reply-To its role's mailbox, so a supplier's or an agency's answer lands in a watched mailbox. On Dev a supplier or
  agency e-mail goes to ``STAFF_NOTIFY_EMAIL`` with a test note; its Reply-To is the role mailbox all the same, so a
  reply from the staff inbox shows where a real answer would go.
- **Internal copy** (Bcc): the roles of ``copy_roles`` (default agency and supplier) in **prod only**; outside prod the
  message already goes to the staff inbox and a copy would put test mail into a business mailbox. Never a copy of a
  message already addressed to the role mailbox.
- **Unreadable** (CIS 530 not applied, no row, a database error, a value that breaks the shape): the message is sent as
  before, with no Reply-To and no copy, logged ``mail_roles_unreadable``; a role whose address is not one plain address
  is left out the same way. Never a literal address in code: the default lives in the CIS seed only.

Read once per job run (:func:`load`), never per message, and never stored.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, replace
from typing import Any

import asyncpg

from app import mailer

log = logging.getLogger(__name__)

VIEW = "catalog.v_mail_role_mailboxes_v1"
ROLES_SQL = f"SELECT mailboxes, version FROM {VIEW}"  # noqa: S608 — fixed name
TECHNICAL, AGENCY, SUPPLIER = "technical", "agency", "supplier"
ROLES = (TECHNICAL, AGENCY, SUPPLIER)
PROD = "prod"

KIND_ROLES = {
    "bk_agency_invoice_reminders": AGENCY,  # app/agency_billing/reminders.py
    "bk_supplier_request_mail": SUPPLIER,  # app/b2b/supplier_request_mail.py (request, reminders, withdrawn)
    "bk_supplier_order_send": SUPPLIER,  # app/finance/supplier_orders.py (purchase order)
    "bk_contract_expiry_watch": TECHNICAL,  # app/supply/contract_expiry_mail.py (staff e-mail)
    "bk_price_version_expiry_watch": TECHNICAL,  # app/catalog/price_version_expiry_mail.py (staff e-mail, AA-1446)
}

# security-invariant: one plain address (no display name, no list, no header injection)
_ADDRESS_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)
ADDRESS_MAX_CHARS = 254  # technical-constant: RFC 5321 path length, a validator bound


@dataclass(frozen=True)
class Mailboxes:
    """The role mailboxes in force; a role missing from ``addresses`` had no valid address (no Reply-To for it)."""

    addresses: dict[str, str]
    copy_roles: frozenset[str]
    version: int


def _address(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text if text and len(text) <= ADDRESS_MAX_CHARS and _ADDRESS_RE.match(text) else None


def parse(raw: Any, version: int = 0) -> Mailboxes | None:
    """The mailboxes of the view's ``mailboxes`` value (jsonb as text or dict); None when it is not an object."""
    value = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(value, dict):
        return None
    addresses: dict[str, str] = {}
    for role in ROLES:
        address = _address(value.get(role))
        if address is None:
            log.warning("mail_roles_bad_address role=%s", role)
            continue
        addresses[role] = address
    copies = value.get("copy_roles", [])
    if not isinstance(copies, list):
        log.warning("mail_roles_bad_copy_roles")
        copies = []
    return Mailboxes(addresses, frozenset(c for c in copies if c in ROLES), int(version or 0))


async def load(pool: asyncpg.Pool | asyncpg.Connection) -> Mailboxes | None:
    """The role mailboxes in force, or None when the view cannot be read (the mail then goes out without them)."""
    try:
        row = await pool.fetchrow(ROLES_SQL)
    except Exception as exc:  # noqa: BLE001 — a mail must never fail because its Reply-To could not be read
        log.warning("mail_roles_unreadable view=%s error_class=%s", VIEW, type(exc).__name__)
        return None
    if row is None:
        log.warning("mail_roles_unreadable view=%s reason=no_row", VIEW)
        return None
    boxes = parse(row["mailboxes"], row["version"])
    if boxes is None:
        log.warning("mail_roles_unreadable view=%s reason=not_object", VIEW)
    return boxes


def route(message: mailer.Message, role: str, boxes: Mailboxes | None, *, environment: str) -> mailer.Message:
    """``message`` with Reply-To its role's mailbox and, in prod for a copy role, a blind copy to it. Unchanged when
    the mailboxes are unknown or the role has no valid address."""
    if role not in ROLES:
        raise ValueError(f"unknown mail role {role!r}")
    address = boxes.addresses.get(role) if boxes is not None else None
    if address is None:
        return message
    bcc: tuple[str, ...] = ()
    if role in boxes.copy_roles and environment == PROD and address.lower() != message.to.strip().lower():
        bcc = (address,)
    return replace(message, reply_to=(address,), bcc=bcc)
