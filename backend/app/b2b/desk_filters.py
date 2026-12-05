"""Test data off the B2B desk by default (B2B desk UX, phase 1).

E2E runs book through synthetic agencies (CIS flags them: ``catalog.v_tenant_account_v1.is_synthetic``, CIS 401), and a
requote leaves superseded supplier requests behind. Both used to fill every desk list and count beside the real work.
Every desk list and count now leaves them out unless staff switch on "Show test data" (``include_test=true``):

- :func:`agency_filter`: a SQL condition on the ``booking.b2b_partners`` alias of a query, true for a real agency. The
  view is feature-detected (:func:`app.catalog.liveness.view_ready`): without it (CIS 401 not applied, no grant) nothing
  is hidden, so a missing view never hides real work.
- :data:`NOT_SUPERSEDED`: a supplier request a requote replaced (``cancel_reason = 'superseded'``) is test noise on the
  desk (the agency's newer quote asks again).

One helper for every list and its count, so a tile, a tab badge and the list below them read the same rows.
"""

from __future__ import annotations

import asyncpg

from app.catalog import liveness

ACCOUNT_VIEW = liveness.View("catalog", "v_tenant_account_v1", ("tenant_id", "is_synthetic"))
NOT_SUPERSEDED = "r.cancel_reason IS DISTINCT FROM 'superseded'"


def real_agency_sql(alias: str) -> str:
    """True for an agency CIS does not flag synthetic (``alias``: the query's ``booking.b2b_partners`` alias)."""
    return (
        f"NOT EXISTS (SELECT 1 FROM {ACCOUNT_VIEW.qualified} ta"  # noqa: S608 — constant fragments
        f" WHERE ta.tenant_id = {alias}.tenant_id AND ta.is_synthetic IS TRUE)"
    )


async def agency_filter(conn: asyncpg.Connection, alias: str, include_test: bool) -> str:
    """The SQL condition that hides synthetic agencies (``true`` when test data is shown or the view is missing)."""
    if include_test or not await liveness.view_ready(conn, ACCOUNT_VIEW):
        return "true"
    return real_agency_sql(alias)
