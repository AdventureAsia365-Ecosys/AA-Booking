"""The age bands of a trip plan (AA-1075, bk-15, bk-047): the oldest ages at the child and infant prices (None = the
defaults in settings ``b2b_child_age_max`` / ``b2b_infant_age_max``).

One write for the single form (``PUT /booking/catalog/trip-plans/{key}/age-bands``,
:func:`app.catalog.trip_plans.save_age_bands`) and the price setup workbook's Tours sheet (AA-1187,
:mod:`app.catalog.price_import_pack`), so both check, write and audit the same way."""

from __future__ import annotations

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.errors import Invalid, NotFound

# technical-constant: the bounds of the CHECK trip_plans_age_bands_chk (bk-047), the same as the form's body
CHILD_AGE_MIN, CHILD_AGE_MAX = 2, 17
INFANT_AGE_MIN, INFANT_AGE_MAX = 0, 4
LOCK_SQL = (
    "SELECT id::text AS id, child_age_max, infant_age_max FROM booking.trip_plans"
    " WHERE source_system = 'cis' AND source_id = $1 FOR UPDATE"
)


async def write_age_bands(
    conn: asyncpg.Connection, staff: Staff, source_id: str, *, child_age_max: int | None, infant_age_max: int | None
) -> bool:
    """Set both ages (the infant age below the child age; 422 ``invalid_age_bands``); the plan needs its commercial
    row (404 ``trip_plan_not_found``). One audit row ``trip_plan.age_bands_set`` when they change; True then."""
    if child_age_max is not None and infant_age_max is not None and infant_age_max >= child_age_max:
        raise Invalid("invalid_age_bands", "the infant age must be below the child age")
    row = await conn.fetchrow(LOCK_SQL, source_id)
    if row is None:
        raise NotFound("trip_plan_not_found", "save the commercial details of this tour first")
    if (row["child_age_max"], row["infant_age_max"]) == (child_age_max, infant_age_max):
        return False
    try:
        await conn.execute(
            "UPDATE booking.trip_plans SET child_age_max = $2, infant_age_max = $3, updated_by = $4"
            " WHERE id = $1::uuid",
            row["id"],
            child_age_max,
            infant_age_max,
            staff.cis_user_id,
        )
    except asyncpg.CheckViolationError as exc:
        raise Invalid("invalid_age_bands", exc.constraint_name or "check violation") from exc
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="trip_plan.age_bands_set",
        entity_type="trip_plan",
        entity_id=row["id"],
        before={"child_age_max": row["child_age_max"], "infant_age_max": row["infant_age_max"]},
        after={"child_age_max": child_age_max, "infant_age_max": infant_age_max},
        entity_label=source_id[:80],
        summary=f"Age bands: child up to {child_age_max or 'default'}, infant up to {infant_age_max or 'default'}",
    )
    return True
