"""AA-1477: the guard around one plan's rows of the agency tariff (:mod:`app.b2b.tariff`). A plan whose rows raise is
left out, logged with its plan id and the reason, counted (``skipped``) and reported to Sentry once per build; a lost
database connection or a systemic database error still fails the whole read (:data:`INFRA_ERRORS`), and so does a
build where every plan was left out (:func:`app.b2b.tariff.build` answers 503 ``unavailable``, never an empty 200)."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date

import asyncpg
import sentry_sdk

log = logging.getLogger("app.b2b.tariff")  # the tariff's own log, where staff look for a missing tour

# AA-1477: a lost connection fails the whole read (as before); any other error of one plan leaves that plan out only.
# A database error that cannot belong to one plan's data fails the whole read too (review S320): a missing grant,
# table, column or function after a deploy (class 42), a cancelled statement or an admin shutdown (57), a broken
# connection (08) or an aborted transaction (25). Left out per plan, they would empty the tariff for every agency.
INFRA_ERRORS: tuple[type[BaseException], ...] = (
    OSError,
    TimeoutError,
    asyncpg.InterfaceError,
    asyncpg.SyntaxOrAccessError,
    asyncpg.OperatorInterventionError,
    asyncpg.PostgresConnectionError,
    asyncpg.InvalidTransactionStateError,
)


class Skipped:
    """AA-1477: the plans one build left out because building their rows raised, with the first reason of each."""

    def __init__(self) -> None:
        self.reasons: dict[str, str] = {}

    def __contains__(self, plan_id: object) -> bool:
        return plan_id in self.reasons

    def __len__(self) -> int:
        return len(self.reasons)

    @contextmanager
    def guard(self, plan_id: str) -> Iterator[None]:
        """Run one plan's step: an error leaves the plan out (logged with its id), an infrastructure error raises."""
        try:
            yield
        except INFRA_ERRORS:
            raise
        except Exception as exc:  # noqa: BLE001 — any error of one plan's rows must not fail the other plans
            self.add(plan_id, exc)

    def add(self, plan_id: str, exc: Exception) -> None:
        if plan_id in self.reasons:
            return
        self.reasons[plan_id] = f"{type(exc).__name__}: {exc}"[:300]
        log.warning("tariff: plan %s left out: %s", plan_id, self.reasons[plan_id], exc_info=exc)

    def report(self, partner_id: str, on: date) -> None:
        """One Sentry event for the build (never one per plan); no-op when nothing was left out or Sentry is off."""
        if not self.reasons:
            return
        with sentry_sdk.new_scope() as scope:
            scope.set_tag("partner_id", partner_id)
            scope.set_tag("tariff_skipped", len(self.reasons))
            scope.set_extra("skipped_plans", dict(self.reasons))
            scope.set_extra("priced_on", on.isoformat())
            sentry_sdk.capture_message(f"agency tariff: {len(self.reasons)} plan(s) left out", level="warning")

    def view(self) -> list[dict[str, str]]:
        return [{"plan_id": plan, "reason": reason} for plan, reason in sorted(self.reasons.items())]
