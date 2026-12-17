"""AA-1394 — the business owner as the READER of the approval queues (the tech lead's preview of her Today).

Every approval queue answers "what may this person decide": it leaves out the person's own work unless the self-approval
switches allow it, and some queues ask for the business-owner marker. The preview (``/today?view=owner``,
:mod:`app.owner_today.access`) must show what *she* would see, so a queue read takes a :data:`Reader`: the signed-in
:class:`app.auth.staff.Staff`, or an :class:`OwnerReader`, and asks this module the two questions that differ:

- :func:`key`: whose own work is left out (the caller's, or hers);
- :func:`may_approve_own`: whether that person may approve their own work now (the caller's marker and the switches, or
  for her the switches alone).

An :class:`OwnerReader` is not an identity. It has no staff key, e-mail, role or Cognito subject under the names a write
path reads (``cis_user_id``, ``cognito_sub``, ``role``): a write or an approval handed one fails before its first
statement, and :func:`app.auth.self_approval.check` never sees one. It can only be built by :func:`for_preview`, which
``access`` calls after it has checked the platform owner marker, and its capabilities are never more than the caller's.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import asyncpg

from app.auth import custom_roles, self_approval
from app.auth.staff import PERMISSIONS, Staff

log = logging.getLogger(__name__)

# Her staff key when she never signed in to Booking (or nobody holds the marker): equal to no maker, assignee or owner,
# so nothing is left out as her own work and no work is assigned to her.
NEVER_SIGNED_IN = "business-owner:never-signed-in"

OWNER_SQL = """
SELECT g.booking_role_code, s.cis_user_id
  FROM shared.v_staff_booking_grant g
  LEFT JOIN booking.staff_users s ON s.cognito_sub = g.cognito_sub
 WHERE g.is_business_owner
 ORDER BY s.last_seen_at DESC NULLS LAST
 LIMIT 1
"""


@dataclass(frozen=True)
class OwnerReader:
    """The business owner reading a queue (see the module docstring). ``maker``: her staff key in ``created_by`` /
    ``entered_by`` columns. ``capabilities``: what her Booking role AND the caller both hold."""

    maker: str
    capabilities: frozenset[str]

    def can(self, permission: str) -> bool:
        return permission in self.capabilities


Reader = Staff | OwnerReader


def key(reader: Reader) -> str:
    """Whose own work a queue leaves out, and whose assigned work it lists."""
    return reader.maker if isinstance(reader, OwnerReader) else reader.cis_user_id


async def may_approve_own(conn: asyncpg.Connection, reader: Reader, kind: str = self_approval.APPROVE) -> bool:
    """The reader may approve their own work of ``kind`` now. For reads only: a write asks
    :func:`app.auth.self_approval.check` with the signed-in staff member."""
    if isinstance(reader, OwnerReader):
        return await self_approval.switch_on(conn, kind)
    return await self_approval.may_self_approve(conn, reader, kind)


async def _role_capabilities(conn: asyncpg.Connection, code: str | None) -> frozenset[str] | None:
    """What her Booking role holds; None when CIS names no Booking role for her (the caller's own set then stands)."""
    if not code:
        return None
    if not custom_roles.CUSTOM_CODE.fullmatch(code):
        return frozenset(p for p, roles in PERMISSIONS.items() if code in roles)
    role = await custom_roles.read_role(conn, code)
    return custom_roles.effective(role) if role is not None and not role.archived else frozenset()


async def for_preview(conn: asyncpg.Connection, caller: Staff) -> OwnerReader | None:
    """The business owner as ``caller`` may preview her. None (no preview) when CIS or her role cannot be read. The
    caller's right to preview is checked by :func:`app.owner_today.access.reader`."""
    try:
        async with custom_roles.isolated(conn):
            row = await conn.fetchrow(OWNER_SQL)
        hers = await _role_capabilities(conn, row["booking_role_code"] if row else None)
    except (asyncpg.PostgresError, OSError, custom_roles.Unavailable) as exc:
        log.warning("owner_reader_unavailable error_class=%s", type(exc).__name__)
        return None
    if row is None:
        log.warning("owner_reader_no_business_owner (the preview leaves nobody's work out)")
    held = frozenset(p for p in PERMISSIONS if caller.can(p) and (hers is None or p in hers))
    return OwnerReader((row["cis_user_id"] if row else None) or NEVER_SIGNED_IN, held)


def page_filter(reader: Reader, query: dict[str, str]) -> dict[str, str]:
    """The query string of the list page a queue opens. Unchanged for the signed-in person. In the preview a "mine to
    approve" filter (``approvable=me``, ``review=me``, ``pending_versions=me``) would mean the tech lead, who may find
    none of the items the queue counts, so the filter goes: the price versions open their list of every waiting version,
    the other pages their own default list (some show more than what waits). The suppliers page has no such view for
    bank accounts (``bank=pending`` needs ``approvable=me``): that filter stays."""
    if not isinstance(reader, OwnerReader) or "bank" in query:
        return dict(query)
    out = {k: v for k, v in query.items() if k not in ("approvable", "review")}
    if out.get("pending_versions") == "me":
        out["pending_versions"] = "all"
    return out
