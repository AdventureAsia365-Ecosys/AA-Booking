"""AA-1469 on a real PostgreSQL (role ``booking``): the DMC suggestion confirm keeps the SYNTHETIC fence, and the
one-off repoint script lists and repoints the mixed pairs.

``catalog.v_tour_supplier_v1`` (CIS 557) is stood in by a table with its exact columns and the booking-only grant.
The E2E pricing maker (by its address) made one synthetic DMC; another staff user made a real one.

- Confirm every pending plan: a SYNTHETIC plan (priced only by the synthetic DMC's package) linked to the real DMC is
  skipped ``synthetic_plan_real_dmc``; a real plan linked to the synthetic DMC is skipped ``synthetic_dmc_real_plan``;
  the matching pairs and an unpriced plan are confirmed. The skipped plans keep an empty supplier.
- The script: a SYNTHETIC plan given the real DMC (the S318 state) is listed, a DRY RUN writes nothing, ``--apply``
  repoints it to the synthetic DMC with an audit row, and the re-run lists no SYNTHETIC plan with a real DMC.

All names are invented."""

from __future__ import annotations

import importlib.util
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from app.auth import e2e_staff
from app.auth.pilot_fence import E2E_MAIL_DOMAIN
from app.auth.staff import Staff
from app.catalog import liveness
from app.catalog import tour_dmc_suggest as sug
from tests.integration.conftest import activate_supplier
from tests.integration.supply import purge_supply

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

CIS_557_COLUMNS = "source_system text, source_id text, supplier_id uuid, updated_at timestamp with time zone"
TAG = "it-1469"
MAKER_KEY, OTHER_KEY = "it-1469-maker", "it-1469-other"
STAFF = Staff("it-1469-admin", None, "Invented Admin", "admin", True, None)
E2E_STAFF = Staff(STAFF.cis_user_id, f"e2e-any@{E2E_MAIL_DOMAIN}", "Invented E2E", "admin", True, None)
TODAY = date(2027, 3, 1)
TOURS = {
    "syn_real": "33333333-1469-4000-8000-000000000001",  # synthetic package, CIS links the real DMC
    "real_syn": "33333333-1469-4000-8000-000000000002",  # real package, CIS links the synthetic DMC
    "syn_syn": "33333333-1469-4000-8000-000000000003",  # synthetic package, synthetic DMC
    "real_real": "33333333-1469-4000-8000-000000000004",  # real package, real DMC
    "unpriced": "33333333-1469-4000-8000-000000000005",  # no price source, real DMC
}
SERVICE_SQL = (
    "INSERT INTO booking.services (supplier_id, service_type, title, unit, source_system, source_id)"
    " VALUES ($1::uuid, 'package', $2, 'person', 'cis', $3)"
)
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "aa1469_synthetic_supplier_fence.py"


async def _purge(conn: asyncpg.Connection) -> None:
    await purge_supply(conn)
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        await conn.execute(
            "DELETE FROM booking.audit_logs WHERE entity_type = 'trip_plan' AND after->>'source_id' = ANY($1::text[])",
            list(TOURS.values()),
        )
        await conn.execute("DELETE FROM booking.trip_plans WHERE source_id = ANY($1::text[])", list(TOURS.values()))
        await conn.execute(f"DELETE FROM booking.suppliers WHERE company_name LIKE '%{TAG} %'")  # noqa: S608
        await conn.execute(
            "DELETE FROM booking.staff_users WHERE cis_user_id = ANY($1::text[])",
            [MAKER_KEY, OTHER_KEY, STAFF.cis_user_id],
        )
    await conn.execute("DROP TABLE IF EXISTS catalog.v_tour_supplier_v1")
    liveness.reset_cache()


async def _seed(conn: asyncpg.Connection) -> dict[str, Any]:
    out: dict[str, Any] = {}
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        for key, email in (
            (MAKER_KEY, e2e_staff.E2E_PRICING_MAKER_EMAIL),
            (OTHER_KEY, "wren@invented.example"),
            (STAFF.cis_user_id, "admin@invented.example"),
        ):
            await conn.execute(
                "INSERT INTO booking.staff_users (cis_user_id, role, active, name, email)"
                " VALUES ($1, 'contracting', true, $1, $2)",
                key,
                email,
            )
        for case, name, creator in (
            ("syn", f"SYNTHETIC {TAG} Plover DMC", MAKER_KEY),
            ("real", f"{TAG} Thistle DMC", OTHER_KEY),
        ):
            out[case] = await conn.fetchval(
                "INSERT INTO booking.suppliers (company_name, categories, country_code, created_by, updated_by)"
                " VALUES ($1, ARRAY['dmc'], 'VN', $2, $2) RETURNING id::text",
                name,
                creator,
            )
            await activate_supplier(conn, out[case])
            out[f"{case}_code"] = await conn.fetchval(
                "SELECT code FROM booking.suppliers WHERE id = $1::uuid", out[case]
            )
        for key in TOURS.values():
            await conn.execute(
                "INSERT INTO booking.trip_plans (source_system, source_id, sellable) VALUES ('cis', $1, false)", key
            )
        for name, dmc in (("syn_real", "syn"), ("syn_syn", "syn"), ("real_syn", "real"), ("real_real", "real")):
            await conn.execute(SERVICE_SQL, out[dmc], f"Invented package {name}", TOURS[name])
    await conn.execute(f"CREATE TABLE catalog.v_tour_supplier_v1 ({CIS_557_COLUMNS})")
    await conn.execute("GRANT SELECT ON catalog.v_tour_supplier_v1 TO booking")
    links = {"syn_real": "real", "real_syn": "syn", "syn_syn": "syn", "real_real": "real", "unpriced": "real"}
    for name, dmc in links.items():
        await conn.execute(
            "INSERT INTO catalog.v_tour_supplier_v1 VALUES ('cis', $1, $2::uuid, now())", TOURS[name], out[dmc]
        )
    liveness.reset_cache()
    return out


@pytest_asyncio.fixture
async def seeded(migrated_admin_dsn: str, migrated_booking_dsn: str) -> AsyncIterator[tuple[Any, dict[str, Any]]]:
    admin = await asyncpg.connect(migrated_admin_dsn)
    await _purge(admin)
    try:
        out = await _seed(admin)
        booking = await asyncpg.connect(migrated_booking_dsn)
        try:
            yield booking, out
        finally:
            await booking.close()
    finally:
        await _purge(admin)
        await admin.close()


async def _suppliers(conn: asyncpg.Connection) -> dict[str, str | None]:
    rows = await conn.fetch(
        "SELECT source_id, supplier_id::text AS supplier_id FROM booking.trip_plans WHERE source_id = ANY($1::text[])",
        list(TOURS.values()),
    )
    by_key = {r["source_id"]: r["supplier_id"] for r in rows}
    return {name: by_key[key] for name, key in TOURS.items()}


async def test_confirm_never_crosses_the_synthetic_fence(seeded: tuple[Any, dict[str, Any]]) -> None:
    booking, s = seeded
    async with booking.transaction():
        out = await sug.confirm(booking, E2E_STAFF, None, TODAY)  # AA-1489: only an E2E identity is offered both kinds
    ours = {r["source_id"]: (r["outcome"], r.get("reason")) for r in out["results"] if r["source_id"] in TOURS.values()}
    assert ours == {
        TOURS["syn_real"]: ("skipped", sug.SYNTHETIC_PLAN_REAL_DMC),
        TOURS["real_syn"]: ("skipped", sug.SYNTHETIC_DMC_REAL_PLAN),
        TOURS["syn_syn"]: ("confirmed", sug.CIS_LINK),
        TOURS["real_real"]: ("confirmed", sug.CIS_LINK),
        TOURS["unpriced"]: ("confirmed", sug.CIS_LINK),
    }
    assert await _suppliers(booking) == {
        "syn_real": None,
        "real_syn": None,
        "syn_syn": s["syn"],
        "real_real": s["real"],
        "unpriced": s["real"],
    }


async def test_an_explicit_item_across_the_fence_is_skipped(seeded: tuple[Any, dict[str, Any]]) -> None:
    booking, s = seeded
    wanted = [{"source_id": TOURS["syn_real"], "supplier_id": s["real"]}]
    async with booking.transaction():
        out = await sug.confirm(booking, STAFF, wanted, TODAY)
    assert (out["confirmed"], out["results"]) == (
        0,
        [{"source_id": TOURS["syn_real"], "outcome": "skipped", "reason": sug.SYNTHETIC_PLAN_REAL_DMC}],
    )


async def test_the_script_repoints_a_synthetic_plan_with_a_real_dmc(seeded: tuple[Any, dict[str, Any]]) -> None:
    booking, s = seeded
    spec = importlib.util.spec_from_file_location("aa1469_it_script", SCRIPT)
    assert spec and spec.loader
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    # The S318 state: the synthetic tour carries the real DMC (the real tour keeps none).
    await booking.execute(
        "UPDATE booking.trip_plans SET supplier_id = $2::uuid WHERE source_id = $1", TOURS["syn_real"], s["real"]
    )
    await booking.execute(
        "UPDATE booking.trip_plans SET supplier_id = $2::uuid WHERE source_id = $1", TOURS["real_syn"], s["syn"]
    )
    known = [TOURS["syn_real"]]

    dry = await script.run(booking, apply=False, target_code=s["syn_code"], known=known)
    ours = {p["source_id"]: p["reason"] for p in dry["pairs"] if p["source_id"] in TOURS.values()}
    assert ours == {TOURS["syn_real"]: sug.SYNTHETIC_PLAN_REAL_DMC, TOURS["real_syn"]: sug.SYNTHETIC_DMC_REAL_PLAN}
    assert [(p["source_id"], p["to"]) for p in dry["planned"]] == [(TOURS["syn_real"], s["syn"])]
    assert (await _suppliers(booking))["syn_real"] == s["real"]  # the DRY RUN wrote nothing

    applied = await script.run(booking, apply=True, target_code=s["syn_code"], known=known)
    assert (applied["ok"], applied["repointed"]) == (True, 1)
    assert (await _suppliers(booking))["syn_real"] == s["syn"]
    audit = await booking.fetchrow(
        "SELECT actor_type, before->>'supplier_id' AS was, after->>'supplier_id' AS now FROM booking.audit_logs"
        " WHERE action = $1 AND after->>'source_id' = $2",
        script.REPOINTED,
        TOURS["syn_real"],
    )
    assert (audit["actor_type"], audit["was"], audit["now"]) == ("system", s["real"], s["syn"])

    again = await script.run(booking, apply=False, target_code=s["syn_code"], known=known)
    assert not [
        p for p in again["pairs"] if p["source_id"] in TOURS.values() and p["reason"] == sug.SYNTHETIC_PLAN_REAL_DMC
    ]
    assert again["planned"] == []


async def test_the_script_refuses_a_real_target(seeded: tuple[Any, dict[str, Any]]) -> None:
    booking, s = seeded
    spec = importlib.util.spec_from_file_location("aa1469_it_script_real", SCRIPT)
    assert spec and spec.loader
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    report = await script.run(booking, apply=True, target_code=s["real_code"], known=[TOURS["syn_real"]])
    assert (report["ok"], report["target_problem"], report["repointed"]) == (False, "target_not_synthetic", 0)
