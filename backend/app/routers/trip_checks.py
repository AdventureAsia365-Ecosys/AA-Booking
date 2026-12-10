"""Staff trip checks and the case lifecycle runs (bk-027; AA-682 slice S2: ``app.ops.trip_checks``,
``app.ops.lifecycle``).

Read ``ops.read``, write ``ops.write`` (admin, sales, contracting). Staff tokens only (never M2M); preview and E2E
sessions stay read-only by the global rule in ``app.auth.staff``.

- ``GET /trip-checks`` (``status``, ``due_before``, ``assignee``, ``code``, ``case``, ``q``, ``upcoming``): checks
  across the open sold cases, soonest due first (the /trip-checks page). ``counts`` = open / overdue / done / not
  applicable / all under the same owner, check, case and search filters (the page's tabs); each row's ``trip_case``
  carries ``checks`` (the trip's total / done / not applicable) and ``sales_name`` (AA-996). ``upcoming`` (AA-1318):
  only the B2B trips that have not departed (the Overdue tab; the overdue count leaves departed trips and the kept
  read-only b2c cases out, AA-1323).
- ``GET /trip-checks/readiness`` (``state`` attention / ready / all, ``q``): the readiness board (AA-1323), one row
  per upcoming B2B trip on the check board with its checks counted, the overdue ones, the next due date and the
  supplier state; ``counts`` = the three tabs under ``q``.
- ``GET /trip-cases/{ref}/checks``: one case's checks, board counts and the derived checks (suppliers, payment).
- ``POST /trip-cases/{ref}/checks``: add a custom check.
- ``PATCH /trip-checks/{id}``: status, assignee, due date, note, custom title, emergency contact (B2C only).
- ``GET /case-lifecycle/runs``: the latest ``bk_case_lifecycle`` / ``bk_ops_reminders`` / ``bk_open_lines_alert``
  runs (mode, moves, counts).

AA-1363 (bk-094, the pre-travel gates, :mod:`app.ops.pretravel`):

- ``GET /trip-cases/{ref}/readiness``: what keeps a sold trip from being ready (the blocking lines) and the supplier
  bookings still to reconfirm before it goes on trip (503 ``policy_unavailable`` without the reconfirm days in force).
- ``POST /supplier-bookings/{id}/reconfirm``: staff record that the supplier reconfirmed a confirmed booking (409
  ``not_confirmed`` otherwise; audited).
- ``POST /open-lines-alert/runs`` ``{dry_run, case_ids}``: queue the daily open-lines alert now (a DRY RUN by default).
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from app import b2c
from app.auth.staff import Staff, get_pool, require
from app.errors import NotFound
from app.ops import lifecycle, open_lines_alert, pretravel
from app.ops import trip_checks as service

router = APIRouter(prefix="/booking", tags=["operations"])

Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
CanRead = Annotated[Staff, Depends(require("ops.read"))]
CanWrite = Annotated[Staff, Depends(require("ops.write"))]
CaseRef = Annotated[str, Path(min_length=1, max_length=64, description="Trip case UUID or code (TC-000123)")]
CheckId = Annotated[UUID, Path(description="trip check UUID")]
BookingId = Annotated[UUID, Path(description="supplier booking UUID")]
StaffKey = Annotated[str, Field(min_length=1, max_length=200)]


class NewCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    due_date: date | None = None
    assignee_ref: StaffKey | None = None
    note: str | None = Field(default=None, max_length=2000)


class CheckChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["open", "done", "not_applicable"] | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    due_date: date | None = None
    assignee_ref: StaffKey | None = None
    note: str | None = Field(default=None, max_length=2000)
    emergency_contact_name: str | None = Field(default=None, max_length=200)
    emergency_contact_phone: str | None = Field(default=None, pattern=r"^\+?[0-9][0-9 ().-]{3,38}[0-9]$")


@router.get("/trip-checks")
async def list_checks(
    staff: CanRead,
    pool: Pool,
    status: Annotated[Literal["open", "done", "not_applicable", "all"], Query()] = "open",
    due_before: Annotated[date | None, Query(description="due on or before this date")] = None,
    assignee: Annotated[str | None, Query(max_length=200, description="staff key, me or none")] = None,
    code: Annotated[Literal["pre_trip_recheck", "emergency_contact", "insurance", "custom"] | None, Query()] = None,
    case: Annotated[str | None, Query(max_length=64, description="trip case code or UUID")] = None,
    q: Annotated[str | None, Query(max_length=100, description="case code or check title")] = None,
    limit: Annotated[int, Query(ge=1, le=service.MAX_PAGE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    upcoming: Annotated[bool, Query(description="only trips that have not departed (the Overdue tab)")] = False,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await service.list_checks(
            conn,
            staff,
            status=status,
            due_before=due_before,
            assignee=assignee,
            code=code,
            case=case,
            q=q,
            limit=limit,
            offset=offset,
            upcoming=upcoming,
        )


@router.get("/trip-checks/readiness")
async def readiness(
    _: CanRead,
    pool: Pool,
    state: Annotated[Literal["attention", "ready", "all"], Query()] = "attention",
    q: Annotated[str | None, Query(max_length=100, description="part of the trip case code")] = None,
    limit: Annotated[int, Query(ge=1, le=service.MAX_PAGE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await service.readiness(conn, state=state, q=q, limit=limit, offset=offset)


@router.get("/trip-cases/{ref}/checks")
async def case_checks(ref: CaseRef, staff: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await service.list_for_case(conn, staff, ref)


@router.post("/trip-cases/{ref}/checks", status_code=201, responses=b2c.GONE_RESPONSE)
async def add_check(body: NewCheck, ref: CaseRef, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        await b2c.refuse_b2c_case_write(conn, ref)  # AA-1037: a b2c case is read-only
        return await service.create_custom(conn, staff, ref, body.model_dump())


@router.patch("/trip-checks/{check_id}", responses=b2c.GONE_RESPONSE)
async def patch_check(body: CheckChanges, check_id: CheckId, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        await b2c.refuse_b2c_check_write(conn, str(check_id))  # AA-1037: a b2c case is read-only
        return await service.update(conn, staff, str(check_id), body.model_dump(exclude_unset=True))


@router.get("/case-lifecycle/runs")
async def lifecycle_runs(_: CanRead, pool: Pool, limit: Annotated[int, Query(ge=1, le=50)] = 20) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await lifecycle.recent_runs(conn, limit)


# ── AA-1363: the pre-travel gates ────────────────────────────────────────────


class AlertRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dry_run: bool = True
    case_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=lifecycle.MAX_CASE_IDS)


@router.get("/trip-cases/{ref}/readiness")
async def case_readiness(ref: CaseRef, _: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        found = await pretravel.readiness(conn, ref)
    if not found:
        raise NotFound("trip_case_not_found", f"trip case {ref} not found")
    return found


@router.post("/supplier-bookings/{booking_id}/reconfirm", responses=b2c.GONE_RESPONSE)
async def reconfirm_booking(booking_id: BookingId, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        await b2c.refuse_b2c_supplier_booking_write(conn, str(booking_id))  # AA-1037: a b2c case is read-only
        return await pretravel.reconfirm(conn, staff, str(booking_id))


@router.post("/open-lines-alert/runs", status_code=202)
async def run_open_lines_alert(body: AlertRun, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        ids = [str(i) for i in body.case_ids] if body.case_ids else None
        return await open_lines_alert.enqueue_now(conn, staff, dry_run=body.dry_run, case_ids=ids)
