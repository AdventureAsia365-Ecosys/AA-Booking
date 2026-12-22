"""AA-1471 (root ADR 0006a A10e-13) on a real PostgreSQL, through the API: the pilot rehearsal set, the label of a
simulated price and its removal.

- The Dev-only E2E pricing maker prices a tour of the set and no other (403); neither E2E pricing identity chooses the
  set; a real supplier's price, operating DMC or item, or a person's price version, keeps a tour of the set closed.
- Every read that shows a tour's price says ``simulated - rehearsal``; the agency API names no DMC.
- The removal script lists exactly the simulated rows (DRY RUN changes nothing), ``--apply`` ends them, keeps a real
  version, and empties the set.

All names are invented.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.auth.e2e_staff import E2E_PRICING_CHECKER_EMAIL, E2E_PRICING_MAKER_EMAIL
from app.catalog import cost_sheet
from app.simulated import LABEL
from scripts import aa1471_remove_simulated_prices as removal
from tests.integration.conftest import make_sellable
from tests.integration.rehearsal import put_in_set
from tests.integration.test_aa1447_multi_dmc import (  # noqa: F401 — fixtures used by name
    FIXTURES,
    SOURCE_ID,
    _line,
    _m2m,
    _ok,
    _staff,
    admin,
    client,
    dmc,
    dmc_b,
    plan,
    rules,
    two_dmcs,
)
from tests.integration.test_bk020_b2b import ADMIN, CHECKER, TENANT, TODAY, VALID_FROM, VALID_TO, _insert
from tests.staff_tokens import BOOKING_STAFF_CLIENT, LocalCis, LocalM2M
from tests.unit.test_aa1091_e2e_pricing_pair import GROUPS

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Any]
VIEW = (
    "CREATE TABLE catalog.v_tenant_account_v1 (tenant_id uuid, name text, account_status text, suspend_reason text,"
    " in_service boolean, kind text, is_pilot boolean, trade_book boolean, is_synthetic boolean)"
)
DROP = "DROP TABLE IF EXISTS catalog.v_tenant_account_v1"
IN_SET = "e1000000-0000-4000-8000-000000001471"
OUTSIDE = "e1000000-0000-4000-8000-000000001472"
REASON = "The business owner's pilot list, approved by the tech lead"
WINDOW = {"travel_from": VALID_FROM.isoformat(), "travel_to": VALID_TO.isoformat()}


async def _purge(admin: asyncpg.Connection) -> None:  # noqa: F811
    await put_in_set(admin)
    await admin.execute("DELETE FROM booking.b2b_quote_lines")  # a quote line names its price version
    await admin.execute("DELETE FROM booking.b2b_quotes")
    await admin.execute("DELETE FROM catalog.v_tour WHERE source_id = $1", IN_SET)
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        ours = "(SELECT id FROM booking.trip_plans WHERE source_id = ANY($1::text[]))"
        every = [IN_SET, OUTSIDE]
        await admin.execute("ALTER TABLE booking.price_list_version_rows DISABLE TRIGGER USER")
        await admin.execute("ALTER TABLE booking.supplier_rates DISABLE TRIGGER USER")
        await admin.execute("ALTER TABLE booking.supplier_contracts DISABLE TRIGGER USER")
        for table in ("trip_plan_price_history", "trip_plan_prices", "trip_plan_components"):
            await admin.execute(f"DELETE FROM booking.{table} WHERE trip_plan_id IN {ours}", every)  # noqa: S608
        await admin.execute(
            "DELETE FROM booking.price_list_version_rows WHERE version_id IN"  # noqa: S608
            f" (SELECT id FROM booking.price_list_versions WHERE trip_plan_id IN {ours})",
            every,
        )
        await admin.execute(f"DELETE FROM booking.price_list_versions WHERE trip_plan_id IN {ours}", every)  # noqa: S608
        await admin.execute(
            "DELETE FROM booking.audit_logs WHERE action = ANY($1::text[])",
            ["rehearsal_set.updated", removal.REMOVED, removal.CLOSED_ACTION],
        )
        await admin.execute("DELETE FROM booking.trip_plans WHERE source_id = ANY($1::text[])", every)
        for table in ("price_list_version_rows", "supplier_rates", "supplier_contracts"):
            await admin.execute(f"ALTER TABLE booking.{table} ENABLE TRIGGER USER")
    await admin.execute(DROP)


@pytest_asyncio.fixture
async def pilot(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    rules: dict[str, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[dict[str, str]]:
    """Dev, a real agency (not synthetic in CIS) and two trip plans nothing prices; the E2E pair's staff rows."""
    monkeypatch.setenv("ENVIRONMENT", "dev")
    c, cis, _, _ = client
    await _purge(admin)
    await admin.execute(VIEW)
    await admin.execute("GRANT SELECT ON catalog.v_tenant_account_v1 TO booking")
    await admin.execute(
        "INSERT INTO catalog.v_tenant_account_v1 VALUES ($1::uuid, 'Fernbank Travel', 'active', NULL, true, 'agency',"
        " false, true, false)",
        TENANT,
    )
    await put_in_set(admin)
    plans = {key: await _insert(admin, "trip_plans", source_system="cis", source_id=key) for key in (IN_SET, OUTSIDE)}
    keys = {}
    for email in GROUPS:
        await _ok(await c.get("/staff/me", headers=_e2e(cis, email)))
        keys[email] = await admin.fetchval(
            "SELECT cis_user_id FROM booking.staff_users WHERE lower(email) = $1 ORDER BY last_seen_at DESC LIMIT 1",
            email,
        )
    try:
        yield {**plans, "maker": keys[E2E_PRICING_MAKER_EMAIL], "tour": rules["plan"], "service": rules["service"],
               "room": rules["room"]}  # fmt: skip
    finally:
        await _purge(admin)


def _e2e(cis: LocalCis, email: str) -> dict[str, str]:
    sub = {E2E_PRICING_MAKER_EMAIL: "it-1471-maker", E2E_PRICING_CHECKER_EMAIL: "it-1471-checker"}[email]
    token = cis.workforce.token(GROUPS[email], email=email, sub=sub, client_id=BOOKING_STAFF_CLIENT)
    return {"Authorization": f"Bearer {token}"}


async def _simulate(admin: asyncpg.Connection, maker: str, *suppliers: str) -> None:  # noqa: F811
    """These suppliers become the E2E maker's marked synthetic ones."""
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        await admin.execute("ALTER TABLE booking.suppliers DISABLE TRIGGER USER")
        await admin.execute(
            "UPDATE booking.suppliers SET created_by = $2, company_name = 'SYNTHETIC ' || company_name"
            " WHERE id = ANY($1::uuid[])",
            list(suppliers),
            maker,
        )
        await admin.execute("ALTER TABLE booking.suppliers ENABLE TRIGGER USER")


async def _supplier_of(admin: asyncpg.Connection, service: str) -> str:  # noqa: F811
    return await admin.fetchval("SELECT supplier_id::text FROM booking.services WHERE id = $1::uuid", service)


async def _write(c: httpx.AsyncClient, headers: dict[str, str], tour: str) -> tuple[int, Any]:
    r = await c.post(
        f"/catalog/trip-plans/{tour}/price-versions",
        json={"label": "Rehearsal", "copy_from": "none", "reason": "rehearsal", **WINDOW},
        headers=headers,
    )
    return r.status_code, r.json().get("detail")


async def test_the_maker_prices_a_tour_of_the_set_and_no_other(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    pilot: dict[str, str],
) -> None:
    c, cis, _, _ = client
    maker, checker = _e2e(cis, E2E_PRICING_MAKER_EMAIL), _e2e(cis, E2E_PRICING_CHECKER_EMAIL)
    boss = _staff(cis, ADMIN)

    async def choose(plan_ids: list[str], headers: dict[str, str] = boss) -> httpx.Response:
        return await c.put("/rehearsal-set", json={"plan_ids": plan_ids, "reason": REASON}, headers=headers)

    # Before the set: a tour nothing prices is closed to the maker.
    assert await _write(c, maker, IN_SET) == (403, "e2e_synthetic_only")
    # Neither E2E identity chooses the set; an administrator does.
    for headers in (maker, checker):
        assert (await choose([pilot[IN_SET]], headers)).status_code == 403
    chosen = await _ok(await choose([pilot[IN_SET], pilot["tour"]]))
    blocked = {i["source_id"]: i["blocked_by"] for i in chosen["items"]}
    assert blocked == {IN_SET: [], SOURCE_ID: ["real_component"]} and chosen["max_plans"] == 50

    # In the set 201, outside 403, a tour of the set that a real supplier prices 403, the checker 403.
    assert (await _write(c, maker, IN_SET))[0] == 201
    assert await _write(c, maker, OUTSIDE) == (403, "e2e_synthetic_only")
    assert await _write(c, maker, SOURCE_ID) == (403, "e2e_synthetic_only")
    assert await _write(c, checker, IN_SET) == (403, "e2e_read_only")
    listed = await _ok(await c.get(f"/catalog/trip-plans/{IN_SET}/price-versions", headers=boss))
    assert [v["simulated_label"] for v in listed["items"]] == [LABEL]

    # Components: the maker's synthetic supply only, on a tour of the set only.
    url = "/catalog/trip-plans/{}/components"
    item = {"items": [{"day_no": 1, "service_id": pilot["service"]}]}
    real = await c.put(url.format(IN_SET), json=item, headers=maker)
    assert (real.status_code, real.json()["detail"]) == (403, "e2e_synthetic_only")
    supplier = await _supplier_of(admin, pilot["service"])
    await _simulate(admin, pilot["maker"], supplier)
    assert (await c.put(url.format(OUTSIDE), json=item, headers=maker)).status_code == 403
    assert (await c.put(url.format(IN_SET), json=item, headers=checker)).status_code == 403
    assert (await c.put(url.format(IN_SET), json=item, headers=maker)).status_code == 200

    # A DMC package of its synthetic DMC: the same rule.
    price = f"/suppliers/{supplier}/package-price?dry_run=true"
    outside = await c.post(price, json={"tour_key": OUTSIDE}, headers=maker)
    assert (outside.status_code, outside.json()["detail"]) == (403, "e2e_synthetic_only")
    await _ok(await c.put(url.format(IN_SET), json={"items": []}, headers=maker))
    inside = await c.post(price, json={"tour_key": IN_SET}, headers=maker)
    assert inside.status_code != 403, inside.text  # past the fence: the route answers for the empty price form

    # A real operating DMC closes the tour again (a rehearsal booking would reach a real supplier), and so does
    # leaving the set.
    dmc_id = await _insert(admin, "suppliers", company_name="Otter Bend DMC", categories=["dmc"], country_code="VN",
                           created_by=CHECKER)  # fmt: skip
    await admin.execute("UPDATE booking.trip_plans SET supplier_id = $2::uuid WHERE source_id = $1", IN_SET, dmc_id)
    assert await _write(c, maker, IN_SET) == (403, "e2e_synthetic_only")
    await admin.execute("UPDATE booking.trip_plans SET supplier_id = NULL WHERE source_id = $1", IN_SET)
    assert (await _write(c, maker, IN_SET))[0] == 201
    await _ok(await choose([]))
    assert await _write(c, maker, IN_SET) == (403, "e2e_synthetic_only")


async def test_the_set_is_capped_known_dev_only_and_audited(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    pilot: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    c, cis, _, _ = client
    boss = _staff(cis, ADMIN)

    async def choose(plan_ids: list[str], reason: str = REASON) -> httpx.Response:
        return await c.put("/rehearsal-set", json={"plan_ids": plan_ids, "reason": reason}, headers=boss)

    many = await choose([f"e1000000-0000-4000-8000-0000000{n:05d}" for n in range(51)])
    assert many.status_code == 422 and "at most 50" in many.text
    unknown = await choose([pilot[IN_SET], "e1000000-0000-4000-8000-00000000dead"])
    assert unknown.status_code == 422 and "unknown_trip_plan" in unknown.text
    assert (await choose([pilot[IN_SET]], reason="short")).status_code == 422
    await _ok(await choose([pilot[IN_SET]]))
    row = await admin.fetchrow(
        "SELECT actor_ref, before::text AS before, after::text AS after FROM booking.audit_logs"
        " WHERE action = 'rehearsal_set.updated'"
    )
    assert row["actor_ref"] == ADMIN and json.loads(row["before"]) == {"plan_ids": []}
    assert json.loads(row["after"]) == {"plan_ids": [pilot[IN_SET]], "reason": REASON}
    monkeypatch.setenv("ENVIRONMENT", "prod")
    assert (await choose([pilot[OUTSIDE]])).status_code == 403
    assert (await _ok(await choose([])))["items"] == []


async def _approved(
    admin: asyncpg.Connection,  # noqa: F811
    plan_id: str,
    no: int,
    maker: str,
    start: Any,
    end: Any,
    *,
    until: str = "published",
    source: str = "staff",
    computed: bool = False,
    overridden: bool = False,
) -> str:
    """A price version of ``maker`` for these travel dates, with one b2b row (a hand row unless ``computed``), taken to
    the status ``until``."""
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        version = await admin.fetchval(
            "INSERT INTO booking.price_list_versions (trip_plan_id, version_no, label, tariff_year, travel_from,"
            " travel_to, created_by, source) VALUES ($1::uuid, $2, 'Invented list', $3, $4, $5, $6, $7)"
            " RETURNING id::text",
            plan_id,
            no,
            start.year,
            start,
            end,
            maker,
            source,
        )
        # Only bk-054 wrote a computed row into a version (its guard refuses one since).
        await admin.execute("ALTER TABLE booking.price_list_version_rows DISABLE TRIGGER USER")
        await admin.execute(
            "INSERT INTO booking.price_list_version_rows (version_id, position, channel, travel_from, travel_to,"
            " pax_min, pax_max, currency, amount, computed, overridden, net_amount, net_currency, priced_on)"
            " VALUES ($1::uuid, 1, 'b2b', $2, $3, 1, NULL, 'USD', 1234, $4, $5, CASE WHEN $4 THEN 1000 END,"
            " CASE WHEN $4 THEN 'USD' END, CASE WHEN $4 THEN $2::date END)",
            version,
            start,
            end,
            computed,
            overridden,
        )
        await admin.execute("ALTER TABLE booking.price_list_version_rows ENABLE TRIGGER USER")
        if until == "draft":
            return version
        await admin.execute(
            "UPDATE booking.price_list_versions SET status = 'pending', reason = 'invented', submitted_at = now(),"
            " diff = '{}'::jsonb, impact = '{}'::jsonb, diff_sha256 = repeat('a', 64) WHERE id = $1::uuid",
            version,
        )
        if until == "pending":
            return version
        await admin.execute(
            "UPDATE booking.price_list_versions SET status = 'published', approved_by = $2, approved_at = now()"
            " WHERE id = $1::uuid",
            version,
            CHECKER,
        )
    return version


async def test_a_real_price_version_closes_the_tour_and_keeps_its_own_label(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    pilot: dict[str, str],
) -> None:
    c, cis, m2m, db = client
    maker, boss, agency, plan_id = _e2e(cis, E2E_PRICING_MAKER_EMAIL), _staff(cis, ADMIN), _m2m(m2m), pilot[IN_SET]
    supplier = await _supplier_of(admin, pilot["service"])
    await _simulate(admin, pilot["maker"], supplier)
    await put_in_set(admin, [IN_SET])

    async def reach() -> tuple[list[str], int]:
        (item,) = (await _ok(await c.get("/rehearsal-set", headers=boss)))["items"]
        return item["blocked_by"], (await _write(c, maker, IN_SET))[0]

    # The maker's own published version and a person's draft leave the tour open.
    first, middle, last = (TODAY + timedelta(days=d) for d in (30, 90, 150))
    mine = await _approved(admin, plan_id, 1, pilot["maker"], first, middle)
    await _approved(admin, plan_id, 2, ADMIN, middle, last, until="draft")
    assert await reach() == ([], 201)

    # A person's version closes it as soon as it waits for its checker: no version, component, package or tour choice.
    waiting = await _approved(admin, plan_id, 10, ADMIN, middle, last, until="pending")
    assert await reach() == (["real_price_version"], 403)
    await admin.execute(
        "UPDATE booking.price_list_versions SET status = 'published', approved_by = $2, approved_at = now()"
        " WHERE id = $1::uuid",
        waiting,
        CHECKER,
    )
    assert await reach() == (["real_price_version"], 403)
    item = {"items": [{"day_no": 1, "service_id": pilot["service"]}]}
    refused = [
        await c.put(f"/catalog/trip-plans/{IN_SET}/components", json=item, headers=maker),
        await c.post(f"/suppliers/{supplier}/package-price?dry_run=true", json={"tour_key": IN_SET}, headers=maker),
        await c.put(f"/pricing/tour-dmcs/{IN_SET}", json={"dmc_display": "one", "supplier_id": None}, headers=maker),
    ]
    assert [(r.status_code, r.json()["detail"]) for r in refused] == [(403, "e2e_synthetic_only")] * 3

    # Both versions price the tour on their own dates: each row and quote line carries its own version's label.
    await admin.execute(
        "INSERT INTO catalog.v_tour (source_id, title, country, duration_days) VALUES ($1, 'Invented Fern 2D',"
        " 'Vietnam', 2)",
        IN_SET,
    )
    await make_sellable(admin, IN_SET)
    pool = await db.pool()
    async with pool.acquire() as conn, conn.transaction():
        pricing = await cost_sheet.load_pricing(conn, cost_sheet.today())
        await cost_sheet.recompute_plan(conn, plan_id, pricing, actor_ref=ADMIN)
    tariff = await _ok(await c.get("/b2b/v1/tariff", headers=agency))
    rows = {i["price_version_id"]: i["simulated_label"] for i in tariff["items"] if i["tour"]["source_id"] == IN_SET}
    assert rows == {mine: LABEL, waiting: None}
    products = await _ok(await c.get("/b2b/v1/products", headers=agency))
    (label,) = [i["simulated_label"] for i in products["items"] if i["tour"]["source_id"] == IN_SET]
    assert label == LABEL  # the tour has a simulated price
    lines = [{**_line(plan_id, None), "line_ref": ref, "service_date": day.isoformat()}
             for ref, day in (("mine", first), ("theirs", middle))]  # fmt: skip
    body = {"proposal_ref": "AA1471-3", "proposal_version": 1, "currency": "USD", "lines": lines}
    quote = await _ok(await c.post("/b2b/v1/quotes", json=body, headers=agency), 201)
    assert {x["line_ref"]: x["simulated_label"] for x in quote["lines"]} == {"mine": LABEL, "theirs": None}


@pytest.mark.parametrize("computed", [False, True], ids=["hand-row", "overridden-row"])
async def test_a_hand_price_kept_in_a_cost_sheet_version_closes_the_tour(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    pilot: dict[str, str],
    computed: bool,
) -> None:
    """bk-054 versioned a recomputed set as ``cost_sheet`` with the staff's hand rows in it: those are real prices."""
    c, cis, _, _ = client
    maker, boss = _e2e(cis, E2E_PRICING_MAKER_EMAIL), _staff(cis, ADMIN)
    first, middle, last = (TODAY + timedelta(days=d) for d in (30, 90, 150))
    system = "system:bk_price_recompute"
    await put_in_set(admin, [IN_SET])

    async def reach() -> tuple[list[str], int]:
        (item,) = (await _ok(await c.get("/rehearsal-set", headers=boss)))["items"]
        return item["blocked_by"], (await _write(c, maker, IN_SET))[0]

    # Computed rows only: nothing a person priced, the tour stays open.
    await _approved(admin, pilot[IN_SET], 1, system, first, middle, source="cost_sheet", computed=True)
    assert await reach() == ([], 201)
    await _approved(
        admin, pilot[IN_SET], 10, system, middle, last, source="cost_sheet", computed=computed, overridden=computed
    )
    assert await reach() == (["real_price_version"], 403)


async def test_simulated_prices_are_labelled_then_removed_and_real_ones_stay(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    two_dmcs: dict[str, Any],  # noqa: F811
    pilot: dict[str, str],
) -> None:
    c, cis, m2m, db = client
    boss, agency = _staff(cis, ADMIN), _m2m(m2m)
    tour, a, b = two_dmcs["plan"], two_dmcs["a"], two_dmcs["b"]

    async def labels() -> dict[str, set[Any]]:
        products = await _ok(await c.get("/b2b/v1/products", headers=agency))
        tariff = await _ok(await c.get("/b2b/v1/tariff", headers=agency))
        prices = await _ok(await c.get(f"/catalog/trip-plans/{SOURCE_ID}/prices", headers=boss))
        page = await _ok(await c.get(f"/catalog/trip-plans/{SOURCE_ID}", headers=boss))
        bench = await _ok(await c.get("/catalog/price-workbench", headers=boss))
        dmcs = await _ok(await c.get(f"/pricing/tour-dmcs/{SOURCE_ID}", headers=boss))
        assert "DMC" not in json.dumps([products, tariff]) and a not in json.dumps([products, tariff])
        return {
            "products": {i["simulated_label"] for i in products["items"] if i["tour"]["source_id"] == SOURCE_ID},
            "tariff": {i["simulated_label"] for i in tariff["items"] if i["tour"]["source_id"] == SOURCE_ID},
            "prices": {prices["simulated_label"]},
            "tour": {page["simulated_label"]},
            "workbench": {i["simulated_label"] for i in bench["items"] if i["tour_key"] == SOURCE_ID},
            "dmcs": {dmcs["simulated_label"]},
        }

    async def quoted(ref: str) -> dict[str, Any]:
        """The label of a quote line on the tour, on a hotel room and on a service (what a product lists)."""
        ids = {"tour": f"tp:{tour}", "room": f"rt:{pilot['room']}", "service": f"sv:{pilot['service']}"}
        lines = [{**_line(tour, None), "line_ref": ref_, "component_id": cid} for ref_, cid in ids.items()]
        body = {"proposal_ref": ref, "proposal_version": 1, "currency": "USD", "lines": lines}
        quote = await _ok(await c.post("/b2b/v1/quotes", json=body, headers=agency), 201)
        return {line["line_ref"]: line["simulated_label"] for line in quote["lines"]}

    # Two real DMCs price the tour: no label anywhere.
    real = await labels()
    assert set(real) == {"products", "tariff", "prices", "tour", "workbench", "dmcs"}
    assert all(v == {None} for v in real.values()), real
    assert await quoted("AA1471-1") == {"tour": None, "room": None, "service": None}

    # The same tour priced only by the E2E maker's synthetic DMCs: every read says so.
    red_river = await _supplier_of(admin, pilot["service"])
    await _simulate(admin, pilot["maker"], a, b, red_river)
    await admin.execute("UPDATE booking.trip_plans SET supplier_id = $2::uuid WHERE id = $1::uuid", tour, a)
    simulated = await labels()
    assert all(v == {LABEL} for v in simulated.values()), simulated
    assert await quoted("AA1471-2") == {"tour": LABEL, "room": LABEL, "service": LABEL}

    # A maker's hand version and a real person's one on another tour of the set, for different dates.
    start = TODAY + timedelta(days=30)
    mine = await _approved(admin, pilot[IN_SET], 1, pilot["maker"], start, start + timedelta(days=60))
    theirs = await _approved(admin, pilot[IN_SET], 2, ADMIN, start + timedelta(days=60), start + timedelta(days=120))
    await put_in_set(admin, [IN_SET, SOURCE_ID])

    pool = await db.pool()
    async with pool.acquire() as conn:  # role booking, as in the api container
        dry = await removal.run(conn, apply=False)
        again = await removal.run(conn, apply=False)
    assert dry == again and dry["mode"] == "dry_run" and "result" not in dry  # nothing changed
    assert [r["id"] for r in dry["rows"]["versions"]] == [mine]
    assert {r["plan_id"] for name in ("components", "price_rows", "operating_dmcs") for r in dry["rows"][name]} == {
        tour
    }
    assert dry["counts"]["contracts"] == 3 and sorted(dry["rehearsal_set"]) == sorted([pilot[IN_SET], tour])
    assert (await labels()) == simulated

    async with pool.acquire() as conn:
        done = await removal.run(conn, apply=True)
        empty = await removal.run(conn, apply=False)
    assert done["ok"] and done["counts"] == dry["counts"] and done["result"]["sellable_switched_off"] == [tour]
    assert not any(empty["counts"].values()) and empty["rehearsal_set"] == []
    states = dict(await admin.fetch("SELECT id::text, status FROM booking.price_list_versions"))
    assert states[mine] == "withdrawn" and states[theirs] == "published"  # a real version is never touched
    rows = await admin.fetch(
        "SELECT DISTINCT trip_plan_id::text AS plan, version_id::text AS version FROM booking.trip_plan_prices"
        " WHERE trip_plan_id = ANY($1::uuid[])",
        [tour, pilot[IN_SET]],
    )
    assert [(r["plan"], r["version"]) for r in rows] == [(pilot[IN_SET], theirs)]
    left = await admin.fetchrow("SELECT supplier_id, sellable FROM booking.trip_plans WHERE id = $1::uuid", tour)
    assert (left["supplier_id"], left["sellable"]) == (None, False)
    audited = await admin.fetchval("SELECT count(*) FROM booking.audit_logs WHERE action = $1", removal.REMOVED)
    assert audited == 2
