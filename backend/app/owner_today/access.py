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
"""

from __future__ import annotations

import asyncpg

from app.auth import custom_roles, self_approval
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
