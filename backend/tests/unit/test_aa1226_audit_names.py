"""AA-1226: the audit page names its records and the ids inside its diffs (``app.audit_names``), at read time.

- ``page_ids``: each row's ``entity_id`` first, then UUID-shaped values of ``before`` / ``after`` (also inside lists and
  nested objects, to a fixed depth), deduplicated and capped; free text and non-UUID ids are never sent to the database.
- ``resolve``: one UNION read of the Booking tables + one savepointed catalog read for tour titles; a tour-based name
  (trip plan, departure, hold) uses the catalog title; a catalog failure leaves those names out, the page still loads.
- ``list_logs`` returns the map as ``names``.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any

import asyncpg
import pytest

from app import audit, audit_names
from tests.unit.fakes import ScriptedConn

CASE = "c0000000-0000-4000-8000-000000000001"
SUP = "50000000-0000-4000-8000-000000000001"
PLAN = "70000000-0000-4000-8000-000000000001"
DEP = "d0000000-0000-4000-8000-000000000001"
HOLD = "40000000-0000-4000-8000-000000000001"
STAFF = "a0000000-0000-4000-8000-0000000000aa"
TOUR_KEY = "07d2d49d-1111-4000-8000-000000000001"
AT = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)


def name_row(kind: str, id_: str, label: str | None = None, **over: Any) -> dict[str, Any]:
    return {"kind": kind, "id": id_, "label": label, "tour_key": None, "day": None, "agency": None, **over}


def test_page_ids_orders_dedupes_and_ignores_text() -> None:
    items = [
        {"entity_id": CASE, "before": {"supplier_id": SUP.upper(), "notes": "a note"}, "after": None},
        {"entity_id": CASE, "before": None, "after": {"plan_ids": [PLAN, "not-an-id"], "created_by": STAFF}},
        {"entity_id": None, "before": "text", "after": {"count": 3, "who": "u-1"}},
    ]
    assert audit_names.page_ids(items) == [CASE, SUP, PLAN, STAFF]
    # Ids inside nested objects and lists of objects (b2b_hold.placed stores lines[].departure_id), to a fixed depth.
    after = {"lines": [{"departure_id": DEP, "pax": 2}], "deep": {"a": {"b": {"c": PLAN}}}}
    nested = [{"entity_id": HOLD, "before": None, "after": after}]
    assert audit_names.page_ids(nested) == [HOLD, DEP]
    many = [{"entity_id": f"00000000-0000-4000-8000-{i:012d}", "before": None, "after": None} for i in range(500)]
    assert len(audit_names.page_ids(many)) == audit_names.MAX_IDS


@pytest.mark.asyncio
async def test_resolve_names_each_kind() -> None:
    rows = [
        name_row("trip_case", CASE, "TC-000042"),
        name_row("supplier", SUP, "Riverside Hotel Co"),
        name_row("trip_plan", PLAN, tour_key=TOUR_KEY),
        name_row("departure", DEP, tour_key=TOUR_KEY, day=date(2026, 12, 4)),
        name_row("b2b_hold", HOLD, None, tour_key=TOUR_KEY, agency="Lotus Travel"),
        name_row("staff", STAFF, "Sales One"),
    ]
    conn = (
        ScriptedConn()
        .on("WITH ids AS", rows)
        .on("FROM catalog.v_tour", [{"source_id": TOUR_KEY, "title": "Ha Long Bay Cruise"}])
    )
    items = [{"entity_id": i, "before": None, "after": None} for i in (CASE, SUP, PLAN, DEP, HOLD, STAFF)]
    names = await audit_names.resolve(conn, items)
    assert names == {
        CASE: "TC-000042",
        SUP: "Riverside Hotel Co",
        PLAN: "Ha Long Bay Cruise",
        DEP: "Ha Long Bay Cruise · 2026-12-04",
        HOLD: "Lotus Travel · Ha Long Bay Cruise",
        STAFF: "Sales One",
    }
    (ids, staff_ids) = conn.sql("WITH ids AS")[0]
    assert ids == staff_ids and CASE in ids
    assert TOUR_KEY in conn.sql("FROM catalog.v_tour")[0][0]


@pytest.mark.asyncio
async def test_resolve_names_a_cis_tour_id_in_a_diff() -> None:
    conn = ScriptedConn().on("FROM catalog.v_tour", [{"source_id": TOUR_KEY, "title": "Ha Long Bay Cruise"}])
    names = await audit_names.resolve(conn, [{"entity_id": None, "before": None, "after": {"source_id": TOUR_KEY}}])
    assert names == {TOUR_KEY: "Ha Long Bay Cruise"}


@pytest.mark.asyncio
async def test_resolve_without_catalog_keeps_other_names() -> None:
    rows = [
        name_row("trip_plan", PLAN, tour_key=TOUR_KEY),
        name_row("departure", DEP, tour_key=TOUR_KEY, day=date(2026, 12, 4)),
        name_row("b2b_hold", HOLD, "TC-000043", tour_key=TOUR_KEY, agency="Lotus Travel"),
        name_row("trip_case", CASE, "TC-000042"),
    ]
    conn = (
        ScriptedConn()
        .on("WITH ids AS", rows)
        .on("FROM catalog.v_tour", asyncpg.exceptions.InsufficientPrivilegeError("no grant"))
    )
    items = [{"entity_id": i, "before": None, "after": None} for i in (PLAN, DEP, HOLD, CASE)]
    names = await audit_names.resolve(conn, items)
    # No catalog: a plan has no name (the UI shows the record type), a departure is "Departure · day".
    assert names == {DEP: "Departure · 2026-12-04", HOLD: "Lotus Travel · TC-000043", CASE: "TC-000042"}


@pytest.mark.asyncio
async def test_resolve_skips_the_reads_without_ids() -> None:
    conn = ScriptedConn()
    assert await audit_names.resolve(conn, [{"entity_id": None, "before": {"a": "x"}, "after": None}]) == {}
    assert conn.calls == []


@pytest.mark.asyncio
async def test_list_logs_returns_names() -> None:
    row = {
        "id": "e0000000-0000-4000-8000-000000000001",
        "created_at": AT,
        "actor_type": "system",
        "actor_ref": "system:bk_hold_expiry",
        "actor_name": None,
        "action": "b2b_hold.released",
        "entity_type": "b2b_hold",
        "entity_id": HOLD,
        "entity_label": "hold 40000000",
        "summary": "B2B hold of 1 lines until 2026-12-03T00:12+00:00",
        "before": json.dumps({"status": "active"}),
        "after": json.dumps({"status": "released"}),
    }
    conn = (
        ScriptedConn()
        .on("FROM booking.audit_logs l", [row])
        .on("WITH ids AS", [name_row("b2b_hold", HOLD, None, agency="Lotus Travel")])
    )
    out = await audit.list_logs(conn)
    assert out["names"] == {HOLD: "Lotus Travel"}
    assert out["items"][0]["entity_label"] == "hold 40000000"  # the stored label is kept (search text, history)
