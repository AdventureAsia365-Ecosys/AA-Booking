"""AA confirms an agency booking only once its suppliers confirmed (AA-1358; Jira PR-33 pipeline step 3 to 4).

The hard rule of the pipeline: AA does not confirm a booking to the agency (``POST /holds/{id}/confirm``, the staff
desk booking) while a supplier of it has not said yes. Each line of the held quote gets a **basis**
(:func:`verdicts`):

- ``contract``: held ``available`` (an allotment or free-sale term of the pricing DMC, or a fixed departure that
  auto-confirms; re-checked under the hold's locks). AA already holds the space by contract, so no supplier is asked
  (AA-1357); the confirm makes it ``confirmed``.
- ``supplier``: held ``on_request`` without a departure and something Booking can ask a supplier for (a tour's
  stored parts, a hotel room or a service line: :func:`app.b2b.supplier_requests.quote_items`). Its state is the
  quote line's row of ``booking.v_supplier_request_lines`` (bk-081): ``confirmed`` or ``price_changed`` (confirmed at
  a new net; the price itself is the final-price slice) let the confirm go on; ``waiting``, ``declined``,
  ``not_requested`` (every request withdrawn or superseded) or no request at all (the quote never asked:
  ``not_requested``) **block** it. After the confirm the line goes to the on-request desk as before, where staff
  accept it (allowed now: its supplier said yes) or its supplier booking answers it (AA-682 D13). Confirming it at
  the AA confirm itself would remove that step but break D13 (a later supplier booking decline would meet an answered
  line), so it waits for the slice that retires "Generate" after the confirm.
  A line the quote answered ``available`` that the hold still held ``on_request`` (a room whose allotment or free
  sale no longer covered it at the hold) is a ``supplier`` line too: its supplier was never asked, so it blocks
  (``not_requested``) until staff ask it from the "Waiting for suppliers" tab and the supplier says yes.
- ``departure``: on request on an AA fixed departure (no supplier request: AA runs the departure); the on-request
  desk answers it after the confirm, as before.
- ``unaskable``: on request with nothing Booking can ask, judged on the component, not on the quote's answer (a tour
  priced by hand whose plan names no operating DMC, or a hotel / service without a supplier; AA-1383: a hand-priced
  tour with a DMC is a ``supplier`` line, asked of that DMC): it goes to the desk,
  where accepting it without a supplier confirmation is an administrator action with a written reason
  (:func:`app.b2b.desk.answer_line`).

**A DMC price hold that lapsed** (AA-1355, root ADR 0024 decision 12, :mod:`app.terms.price_hold`): a ``supplier``
line whose DMC confirmed a new net blocks again once that DMC's stated price hold (counted from its answer) lapsed
before the confirm: AA no longer holds that price, so the DMC is asked again first (staff withdraw the request and ask
from "Waiting for suppliers"). :func:`mark_lapsed` adds it to the verdicts of the confirm (:func:`require`), of the
final quote's readiness and of the staff tab; the agency reads the line as ``waiting`` (AA is asking its supplier
again; no new contract state), staff see ``price_hold_lapsed``. Time-free callers (auto-accept after a confirm, the
on-request desk) keep :func:`verdicts` alone.

A blocked confirm is 409 ``supplier_not_confirmed`` with ``lines`` (each open line's ``line_ref``,
``supplier_state`` and ``due_at``: codes, an id and a time, never a supplier name), and one audit row
``b2b_hold.confirm_refused`` written in its own transaction after the refused one rolled back (:func:`record_refusal`).

**Override** (staff desk booking only, never the agency API): an administrator (``supplier_gate.approve``, approve
class, so no custom role) may book anyway with a reason of :data:`OVERRIDE_REASON_MIN` to :data:`OVERRIDE_REASON_MAX`
characters. The open lines then stay ``on_request`` on the desk (their supplier requests carry on) and the confirm
writes an audit row ``b2b_hold.supplier_gate_overridden`` with the reason and the lines.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

import asyncpg

from app import audit
from app.b2b import supplier_requests
from app.b2b.errors import B2BError
from app.errors import Forbidden, Invalid
from app.terms import price_hold

log = logging.getLogger(__name__)

OK_STATES = ("confirmed", "price_changed")
REFUSAL = "supplier_not_confirmed"
OVERRIDE_REASON_MIN, OVERRIDE_REASON_MAX = 20, 500  # technical-constant: audit text bound, as supplier booking reasons
OVERRIDE_PERMISSION = "supplier_gate.approve"
MAX_LISTED = 5  # technical-constant: how many open lines the refusal message names (the body lists them all)

STATES_SQL = """
SELECT line_no, supplier_state, due_at FROM booking.v_supplier_request_lines WHERE quote_id = $1::uuid
"""


@dataclass(frozen=True)
class Verdict:
    """What a held line needs before AA confirms the booking."""

    line_no: int
    line_ref: str
    basis: str  # contract | supplier | departure | unaskable
    state: str | None = None
    due_at: datetime | None = None
    lapsed: bool = False  # AA-1355: a DMC price hold for its new net lapsed (:func:`mark_lapsed`)

    @property
    def blocking(self) -> bool:
        return self.basis == "supplier" and (self.state not in OK_STATES or self.lapsed)

    @property
    def confirms_now(self) -> bool:
        """The confirm itself makes the line ``confirmed``: AA's contracted space only (every other line goes to the
        on-request desk)."""
        return self.basis == "contract"

    def out(self) -> dict[str, Any]:
        """The agency-facing view of an open line (contract ``SupplierGateLine``). A lapsed DMC price hold reads
        ``waiting`` with no due time: AA is asking the supplier again."""
        if self.lapsed:
            return {"line_ref": self.line_ref, "supplier_state": "waiting", "due_at": None}
        return {
            "line_ref": self.line_ref,
            "supplier_state": self.state or "not_requested",
            "due_at": self.due_at.isoformat() if self.due_at and self.state == "waiting" else None,
        }


def _needs_plan(held: Any, states: dict[int, Any]) -> bool:
    """An on-request line without a departure that has no supplier request row."""
    return held["held_as"] == "on_request" and not held["departure_id"] and held["line_no"] not in states


def _basis(held: Any, states: dict[int, Any], askable: set[int] | None) -> str:
    if held["held_as"] == "available":
        return "contract"
    if held["departure_id"]:
        return "departure"
    if held["line_no"] in states or askable is None or held["line_no"] in askable:
        return "supplier"
    return "unaskable"


async def verdicts(conn: asyncpg.Connection, quote_id: str, held: list[Any]) -> list[Verdict]:
    """One :class:`Verdict` per held line (``held``: rows of ``booking.b2b_hold_lines`` with ``line_no``,
    ``line_ref``, ``held_as``, ``departure_id``). The quote's items are planned only when an on-request line without a
    departure has no supplier request row (to tell "never asked" from "nothing to ask"). Whether a line can be asked
    is decided by its component (a tour's stored parts, a hotel or a service with a supplier), never by the quote's
    answer: a room the quote answered ``available`` but the hold held ``on_request`` (its allotment was used up in
    between, :mod:`app.b2b.room_hold`) is a ``supplier`` line its supplier was never asked about (blocking)."""
    states = {r["line_no"]: r for r in await conn.fetch(STATES_SQL, quote_id)}
    unknown = [h["line_no"] for h in held if _needs_plan(h, states)]
    askable = {i.line_no for i in await supplier_requests.quote_items(conn, quote_id, unknown)} if unknown else None
    out = []
    for h in held:
        row = states.get(h["line_no"])
        out.append(
            Verdict(
                line_no=h["line_no"],
                line_ref=h["line_ref"],
                basis=_basis(h, states, askable),
                state=row["supplier_state"] if row else None,
                due_at=row["due_at"] if row else None,
            )
        )
    return out


async def mark_lapsed(
    conn: asyncpg.Connection,
    quote_id: str,
    found: list[Verdict],
    now: datetime | None = None,
    holds: list[price_hold.DmcHold] | None = None,
) -> list[Verdict]:
    """``found`` with each ``supplier`` line whose DMC price hold for a new net lapsed marked ``lapsed`` (blocking).
    ``holds``: the quote's DMC price holds when the caller already read them (:func:`price_hold.quote_holds`)."""
    now = now or datetime.now(UTC)
    if holds is None:
        holds = await price_hold.quote_holds(conn, quote_id)
    lapsed = price_hold.lapsed_in(holds, now)
    if not lapsed:
        return found
    return [replace(v, lapsed=True) if v.basis == "supplier" and v.line_no in lapsed else v for v in found]


def open_lines(found: list[Verdict]) -> list[Verdict]:
    return [v for v in found if v.blocking]


def refusal(blocked: list[Verdict]) -> B2BError:
    """409 ``supplier_not_confirmed`` naming the open lines (the message lists the first :data:`MAX_LISTED`)."""
    named = ", ".join(f"{v.line_ref} {_named_state(v)}" for v in blocked[:MAX_LISTED])
    more = f" and {len(blocked) - MAX_LISTED} more" if len(blocked) > MAX_LISTED else ""
    return B2BError(
        REFUSAL,
        f"AA confirms once every supplier of the booking has confirmed; {len(blocked)} line(s) still open: "
        f"{named}{more}",
        lines=[v.out() for v in blocked],
    )


def _named_state(v: Verdict) -> str:
    return "waiting (the supplier's price hold lapsed; AA is asking again)" if v.lapsed else v.out()["supplier_state"]


def override_reason(reason: str | None) -> str | None:
    """The trimmed override reason, or None; a reason outside the bounds is ``invalid``."""
    text = " ".join((reason or "").split())
    if not text:
        return None
    if not OVERRIDE_REASON_MIN <= len(text) <= OVERRIDE_REASON_MAX:
        raise B2BError("invalid", f"the override reason is {OVERRIDE_REASON_MIN} to {OVERRIDE_REASON_MAX} characters")
    return text


def staff_override(staff: Any, reason: str | None) -> str | None:
    """A staff member's override reason (staff errors): None when not given, 422 ``invalid_override_reason`` outside
    the bounds, 403 when the staff member is not an administrator (:data:`OVERRIDE_PERMISSION`)."""
    try:
        text = override_reason(reason)
    except B2BError as exc:
        raise Invalid("invalid_override_reason", exc.message) from None
    if text is not None and not staff.can(OVERRIDE_PERMISSION):
        raise Forbidden("forbidden", "only an administrator acts before every supplier confirmed")
    return text


async def require(
    conn: asyncpg.Connection, hold: Any, held: list[Any], caller: Any, override: str | None = None
) -> list[Verdict]:
    """Refuse the confirm while a supplier line is open, unless ``override`` (an administrator's reason, checked by
    the caller) is given: then the override is audited and the confirm goes on. ``caller``: an
    :class:`app.b2b.holds.Caller` (``actor_type``, ``actor``). Returns the verdicts."""
    found = await mark_lapsed(conn, hold["quote_id"], await verdicts(conn, hold["quote_id"], held))
    blocked = open_lines(found)
    if not blocked:
        return found
    if override is None:
        log.info("b2b_confirm_supplier_gate hold=%s open=%s", hold["id"], len(blocked))
        raise refusal(blocked)
    await audit.record(
        conn,
        actor_type=caller.actor_type,
        actor_ref=caller.actor,
        action="b2b_hold.supplier_gate_overridden",
        entity_type="b2b_hold",
        entity_id=hold["id"],
        after={"reason": override, "lines": [v.out() for v in blocked]},
        entity_label=f"hold {hold['id'][:8]}",
        summary=f"Booked before {len(blocked)} supplier line(s) confirmed (administrator override)",
    )
    log.warning("b2b_confirm_supplier_gate_overridden hold=%s open=%s", hold["id"], len(blocked))
    return found


CONFIRM_LINES_SQL = """
UPDATE booking.b2b_hold_lines SET status = 'confirmed'
WHERE hold_id = $1::uuid AND line_ref = ANY($2::text[]) AND held_as = 'available' AND status = 'available'
"""


async def confirm_lines(conn: asyncpg.Connection, hold_id: str, found: list[Verdict]) -> None:
    """At the confirm: the lines held from AA's contracted space become ``confirmed`` (bk-022 sends ``line.confirmed``),
    named one by one (no blanket flip); every on-request line goes to the desk (``app.b2b.desk.open_requests``)."""
    await conn.execute(CONFIRM_LINES_SQL, hold_id, [v.line_ref for v in found if v.confirms_now])


@asynccontextmanager
async def audit_refusal(pool: asyncpg.Pool, hold_id: str, actor_type: str, actor: str) -> AsyncIterator[None]:
    """Wrap a confirm's transaction: a ``supplier_not_confirmed`` refusal leaving it is audited (:func:`record_refusal`)
    and raised again."""
    try:
        yield
    except B2BError as exc:
        if exc.error == REFUSAL:
            await record_refusal(pool, hold_id=hold_id, actor_type=actor_type, actor=actor, exc=exc)
        raise


async def record_refusal(pool: asyncpg.Pool, *, hold_id: str, actor_type: str, actor: str, exc: B2BError) -> None:
    """The audit row of a refused confirm, in its own transaction (the refused one rolled back). Never raises: a
    lost audit row must not change the agency's answer."""
    try:
        async with pool.acquire() as conn, conn.transaction():
            await audit.record(
                conn,
                actor_type=actor_type,
                actor_ref=actor,
                action="b2b_hold.confirm_refused",
                entity_type="b2b_hold",
                entity_id=hold_id,
                after={"error": exc.error, "lines": exc.extra.get("lines", [])},
                entity_label=f"hold {hold_id[:8]}",
                summary=f"AA confirmation refused: {len(exc.extra.get('lines', []))} supplier line(s) not confirmed",
            )
    except (asyncpg.PostgresError, OSError) as err:
        log.warning("b2b_confirm_refusal_audit_failed hold=%s error=%s", hold_id, type(err).__name__)
