"""AA-1394 — who sees the business-owner Today (root ADR 0025 decision 5, Note S308).

- ``business_owner``: the caller's CIS record carries ``is_business_owner``
  (:func:`app.auth.self_approval.is_business_owner`: an eligible WORKFORCE session, one uncached read of
  ``shared.v_staff_booking_grant``, False on any doubt, False inside a view-as session).
- ``preview``: the caller asked for it (``?preview=true``) and carries the platform owner marker ``is_owner`` (the tech
  lead, or the Dev-only E2E owner that stands in for him): he checks her page without her account. A Preview-only
  session, an inactive staff row, a view-as session or a session without a WORKFORCE identity never previews.
- otherwise ``None``: the page draws the ordinary Today.

The marker only chooses the layout. Every number below still needs its own capability, and every approval its own
endpoint's checks, so nothing here widens what a person may read or do.

:func:`reader` adds whose queues the page reads: the signed-in person's, or for a preview the business owner's
(:class:`app.auth.owner_reader.OwnerReader`: her maker rule, the capabilities both hold). With his own identity the
preview hid every item the tech lead had entered himself, which is exactly what waits for her.
"""

from __future__ import annotations

import asyncpg

from app.auth import custom_roles, owner_reader, self_approval
from app.auth.owner_reader import Reader
from app.auth.staff import Staff

BUSINESS_OWNER = "business_owner"
PREVIEW = "preview"


async def viewer(conn: asyncpg.Connection, staff: Staff, *, preview: bool = False) -> str | None:
    """``business_owner``, ``preview`` or None (see the module docstring)."""
    if await self_approval.is_business_owner(conn, staff):
        return BUSINESS_OWNER
    if not preview or not staff.active or not staff.cognito_sub or staff.preview or staff.view_as is not None:
        return None
    return PREVIEW if await custom_roles.is_owner(conn, staff.cognito_sub) else None


async def reader(conn: asyncpg.Connection, staff: Staff, *, preview: bool = False) -> tuple[str | None, Reader]:
    """:func:`viewer` and whose queues to read. A preview whose business owner cannot be read (CIS unreachable) is no
    preview: the ordinary Today, never his queues under her name."""
    who = await viewer(conn, staff, preview=preview)
    if who != PREVIEW:
        return who, staff
    hers = await owner_reader.for_preview(conn, staff)
    return (PREVIEW, hers) if hers is not None else (None, staff)
