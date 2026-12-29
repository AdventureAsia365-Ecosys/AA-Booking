"""Real-PostgreSQL fixtures. Needs BOOKING_TEST_ADMIN_DSN; every test here is skipped without it.

The admin DSN must log in as ``aa_cis_admin`` (the role DB Migrate logs in as on Dev) and point at a
throwaway database whose name ends in ``_test`` or ``_ci``: the setup drops schemas ``booking``,
``tripplanner`` and ``catalog`` there. ``aa_cis_admin`` must have the RDS shape, NOT superuser
(X1 plan S5): run ``python -m tests.integration.bootstrap_roles <superuser DSN>`` once per database
first; it also creates ``bk_owner`` and the login role ``booking``.

Every migration file runs as its migration role (``tests.migration_guard.migration_role``), the way
AA-CIS-Infra ``db/run_migration.py`` picks it (X1 XD8): the live owner of schema ``booking``, so the
login role up to bk-014 and ``SET ROLE bk_owner`` after it.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from collections.abc import AsyncIterator, Iterable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest

from app.catalog import trip_plans
from app.db import Database, QueryLogger
from app.settings import Settings
from tests.catalog_perf import QueryRecorder, Statement, statement_findings
from tests.migration_guard import MASTER_ROLE, OWNER_ROLE, OWNER_SCHEMA, migration_role

ADMIN_DSN = os.environ.get("BOOKING_TEST_ADMIN_DSN", "")
MIGRATIONS = sorted((Path(__file__).resolve().parents[3] / "migrations").glob("*.sql"))
STUB_SHARED = Path(__file__).with_name("stub_shared.sql")
STUB_TRIPPLANNER = Path(__file__).with_name("stub_tripplanner.sql")
STUB_CATALOG = Path(__file__).with_name("stub_catalog.sql")
# CI-only value for the step Nghiep does out-of-band on Dev (the login password of role booking). Set by
# tests/integration/bootstrap_roles.py.
BOOKING_TEST_PASSWORD = "ci-only-not-a-real-password"  # noqa: S105


def _require_dsn() -> str:
    if not ADMIN_DSN:
        pytest.skip("BOOKING_TEST_ADMIN_DSN not set")
    parts = urlsplit(ADMIN_DSN)
    database = parts.path.lstrip("/")
    if not (database.endswith("_test") or database.endswith("_ci")):
        pytest.fail(f"refusing to reset database {database!r}: name must end in _test or _ci")
    if parts.username != MASTER_ROLE:
        pytest.fail(f"BOOKING_TEST_ADMIN_DSN must log in as {MASTER_ROLE} (the DB Migrate identity)")
    return ADMIN_DSN


ROLE_SHAPE_SQL = """
SELECT r.rolsuper, r.rolcreaterole, r.rolbypassrls,
       pg_has_role(r.rolname, $1, 'MEMBER') AS owner_member,
       EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'booking' AND rolcanlogin) AS app_login,
       EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles g ON g.oid = m.roleid
                WHERE g.rolname = 'cis_app' AND m.member = r.oid) AS cis_reader_member
  FROM pg_roles r WHERE r.rolname = current_user"""


async def _check_role_shape(conn: asyncpg.Connection) -> None:
    """The RDS shape: the master is no superuser and reaches bk_owner by membership (X1 S3/S5)."""
    shape = await conn.fetchrow(ROLE_SHAPE_SQL, OWNER_ROLE)
    expected = {
        "rolsuper": False,
        "rolcreaterole": True,
        "rolbypassrls": False,
        "owner_member": True,
        "app_login": True,
        "cis_reader_member": True,  # bk-017 grants its contract views to cis_app (AA-858)
    }
    if dict(shape) != expected:
        pytest.fail(
            f"{MASTER_ROLE} does not have the RDS shape ({dict(shape)}, expected {expected}): run "
            "`python -m tests.integration.bootstrap_roles <superuser DSN>` on this database first"
        )


async def live_owner(conn: asyncpg.Connection) -> str | None:
    """Owner of schema booking, the role DB Migrate runs the next booking/ file as (None before bk-001)."""
    return await conn.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = $1", OWNER_SCHEMA)


@contextlib.asynccontextmanager
async def as_booking_owner(conn: asyncpg.Connection) -> AsyncIterator[str]:
    """Run as the live owner of schema booking (SET ROLE when the login role is not it), like DB Migrate."""
    login = await conn.fetchval("SELECT session_user")
    owner = await live_owner(conn) or login
    if owner != login:
        await conn.execute(f'SET ROLE "{owner}"')
    try:
        yield owner
    finally:
        if owner != login:
            await conn.execute("RESET ROLE")


STRAY_SQL = """
SELECT c.relname AS name FROM pg_class c
 WHERE c.relnamespace = $1::regnamespace AND c.relowner = (SELECT oid FROM pg_roles WHERE rolname = session_user)
UNION ALL
SELECT p.proname FROM pg_proc p
 WHERE p.pronamespace = $1::regnamespace AND p.proowner = (SELECT oid FROM pg_roles WHERE rolname = session_user)
UNION ALL
SELECT t.typname FROM pg_type t
 WHERE t.typnamespace = $1::regnamespace AND t.typelem = 0 AND t.typrelid = 0
   AND t.typowner = (SELECT oid FROM pg_roles WHERE rolname = session_user)"""


def booking_dsn(admin_dsn: str) -> str:
    parts = urlsplit(admin_dsn)
    host = parts.hostname or "localhost"
    netloc = f"booking:{BOOKING_TEST_PASSWORD}@{host}" + (f":{parts.port}" if parts.port else "")
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


# AA-1091 (bk-051): the S278 margins and cancellation scale are approved rows dated 2026-11-12 in the tables every
# pricing test fills itself; in force on any test day after it, they would re-price every expected number (and take
# the b2b rule's date). Each apply of bk-051 here is followed by this undo (as the file's role), so the other tests keep
# the pre-S278 baseline; tests/integration/test_bk051_schema.py applies the file with keep_s278_seed=True and checks it.
S278_SEED_RULES = ("00000000-0000-4000-8000-0000000b5101", "00000000-0000-4000-8000-0000000b5102")
S278_SEED_CANCELLATION = "00000000-0000-4000-8000-0000000b5103"
S278_SEED_UNDO = f"""
DELETE FROM booking.policy_approvals WHERE pricing_rule_id IN ('{S278_SEED_RULES[0]}', '{S278_SEED_RULES[1]}')
   OR cancellation_policy_id = '{S278_SEED_CANCELLATION}';
DELETE FROM booking.pricing_rules WHERE id IN ('{S278_SEED_RULES[0]}', '{S278_SEED_RULES[1]}');
DELETE FROM booking.cancellation_policies WHERE id = '{S278_SEED_CANCELLATION}';
"""  # noqa: S608 — constant ids


# bk-062's post-check counts exactly the 24 capabilities it seeds on the content + operations role; a later file that
# adds one (bk-067: supplier_bank.write, AA-1158 Q10) would make a re-run of bk-062 raise. DB Migrate never re-runs a
# registered file, so only the re-runs here take those later rows out around bk-062 and put them back right after.
LATER_062_CAPS_OUT = """
DELETE FROM booking.staff_role_capability
 WHERE role_code = 'custom_product_ops_accounting' AND created_by <> 'migration:bk-062'
   AND created_by LIKE 'migration:bk-%'
RETURNING role_code, capability, created_by
"""
LATER_062_CAPS_IN = (
    "INSERT INTO booking.staff_role_capability (role_code, capability, created_by) VALUES ($1, $2, $3)"
    " ON CONFLICT (role_code, capability) DO NOTHING"
)


async def run_062_keeping_later_caps(conn: asyncpg.Connection, sql: str) -> None:
    """Run the bk-062 text with the capabilities later files added to its seed role taken out, then put back."""
    later = []
    if await conn.fetchval("SELECT to_regclass('booking.staff_role_capability') IS NOT NULL AS ok"):
        later = await conn.fetch(LATER_062_CAPS_OUT)
    await conn.execute(sql)
    for row in later:
        await conn.execute(LATER_062_CAPS_IN, row["role_code"], row["capability"], row["created_by"])


# bk-068 creates booking.v_place_addons; bk-070 (AA-1152) appends the column title. CREATE OR REPLACE VIEW cannot drop a
# column, so a re-run of bk-068 after bk-070 would fail ("cannot drop columns from view"). DB Migrate never re-runs a
# registered file, so only the re-runs here drop the view right before bk-068: bk-068 recreates it with its grants and
# comments, and bk-070, later in the same pass, appends the column again. A later file that appends a column adds it
# to LATER_068_VIEW_COLUMNS.
LATER_068_VIEW_COLUMNS = ("title",)
LATER_068_VIEW_HAS_COLUMNS = """
SELECT EXISTS (SELECT 1 FROM pg_attribute
                WHERE attrelid = to_regclass('booking.v_place_addons') AND attname = ANY ($1::text[])
                  AND NOT attisdropped) AS later
"""


async def run_068_dropping_later_view(conn: asyncpg.Connection, sql: str) -> None:
    """Run the bk-068 text after dropping booking.v_place_addons if a later file appended columns to it."""
    if await conn.fetchval(LATER_068_VIEW_HAS_COLUMNS, list(LATER_068_VIEW_COLUMNS)):
        await conn.execute("DROP VIEW booking.v_place_addons")
    await conn.execute(sql)


# AA-1430: bk-100 appended hidden and merged_into to booking.v_supply_suppliers (bk-073, contract
# supply.supplier.v1), so a re-run of bk-073 after bk-100 would fail ("cannot drop columns from view"), as for bk-068
# above. Only the re-runs here drop the view right before bk-073: bk-073 recreates it with its grants and comment, and
# bk-100, later in the same pass, appends the columns again. A later file that appends a column adds it to
# LATER_073_VIEW_COLUMNS.
LATER_073_VIEW_COLUMNS = ("hidden", "merged_into")
LATER_073_VIEW_HAS_COLUMNS = """
SELECT EXISTS (SELECT 1 FROM pg_attribute
                WHERE attrelid = to_regclass('booking.v_supply_suppliers') AND attname = ANY ($1::text[])
                  AND NOT attisdropped) AS later
"""


async def run_073_dropping_later_view(conn: asyncpg.Connection, sql: str) -> None:
    """Run the bk-073 text after dropping booking.v_supply_suppliers if a later file appended columns to it."""
    if await conn.fetchval(LATER_073_VIEW_HAS_COLUMNS, list(LATER_073_VIEW_COLUMNS)):
        await conn.execute("DROP VIEW booking.v_supply_suppliers")
    await conn.execute(sql)


# AA-1390: a later file (*_workqueue_relay_settings.sql) adds five relay keys to the bk-093 settings row, so a re-run of
# bk-093 after it would fail (its CHECK allows the three serve keys only). DB Migrate never re-runs a registered file,
# so only the re-runs here take the keys out right before bk-093; the later file, in the same pass, puts them back with
# its CHECK. A later file that adds a key to the row adds it to LATER_093_KEYS.
LATER_093_KEYS = ("relay_enabled", "relay_fresh_s", "relay_stale_max_s", "relay_timeout_ms", "relay_max_parallel")
LATER_093_KEYS_OUT = """
UPDATE booking.settings SET value = value - $1::text[] WHERE key = 'workqueue' AND value ?| $1::text[]
"""


async def run_093_without_later_keys(conn: asyncpg.Connection, sql: str) -> None:
    """Run the bk-093 text after taking the keys later files added out of the workqueue settings row."""
    await conn.execute(LATER_093_KEYS_OUT, list(LATER_093_KEYS))
    await conn.execute(sql)


# AA-1046: bk-076 (destructive) dropped the B2C objects files bk-001..bk-036 create or alter (customers and their
# identities, OTPs and sessions, media_files, the customer invoices and payments, v_ops_inquiry_inbox,
# trip_cases.customer_id). A RE-RUN after the drop (the idempotency checks of this suite) starts at bk-037: DB Migrate
# never runs a registered file again, and re-running an older one fails on a dropped object or recreates it (S271,
# each of bk-001, 002, 005, 014, 018, 020, 024, 025, 028, 030, 035, 036 did; the files between them only re-grant what
# the next of those revokes, so a re-run that skips some of them leaves grants the first pass never left). The first
# pass always runs every file.
SUPERSEDED_BY_BK076 = frozenset(range(1, 37))


async def superseded_by_bk076(conn: asyncpg.Connection, file_no: int, *gone: str) -> bool:
    """True once bk-076 is registered: then ``file_no`` must be one of the files it supersedes and every relation in
    ``gone`` must be absent. Replaces a pytest.skip so CI (which refuses skips) still checks the superseded state."""
    if not await conn.fetchval("SELECT 1 FROM shared.schema_versions WHERE version = 'bk-076'"):
        return False
    assert file_no in SUPERSEDED_BY_BK076, f"bk-{file_no:03d} is not listed as superseded by bk-076"
    for name in gone:
        assert await conn.fetchval("SELECT to_regclass($1)", name) is None, f"{name} survived bk-076"
    return True


BK076 = 76


async def apply_migrations(
    conn: asyncpg.Connection,
    *,
    first_pass: bool = False,
    only: Iterable[int] | None = None,
    keep_s278_seed: bool = False,
) -> None:
    """Same call as AA-CIS-Infra db/run_migration.py: the whole file, simple protocol, as its migration role.

    Each file runs as ``migration_role(bk-NNN)``: the login role ``aa_cis_admin`` up to bk-014, ``SET ROLE
    bk_owner`` from bk-015 on. On the first pass that must be the role DB Migrate picks (the live owner of schema
    booking when the file starts, XD8): a mismatch fails here, before the Dev apply. A re-run (the idempotency
    check) uses the same per-file role; DB Migrate itself never re-runs a registered file. After a switched file
    the login role may own nothing in schema booking (the runner's ownership post-check). ``only`` limits the run to
    those bk- numbers, in file order (e.g. ``range(1, 18)`` = the state before bk-018). A re-run once bk-076 is
    registered skips :data:`SUPERSEDED_BY_BK076`.
    """
    login = await conn.fetchval("SELECT session_user")
    wanted = None if only is None else set(only)
    dropped = not first_pass and bool(
        await conn.fetchval("SELECT 1 FROM shared.schema_versions WHERE version = $1", f"bk-{BK076:03d}")
    )
    for path in MIGRATIONS:
        if wanted is not None and int(path.name[:3]) not in wanted:
            continue
        if dropped and int(path.name[:3]) in SUPERSEDED_BY_BK076:
            continue
        role = migration_role(int(path.name[:3]))
        if first_pass:
            runner_role = await live_owner(conn) or login
            assert runner_role == role, f"{path.name}: DB Migrate would run it as {runner_role}, the guard says {role}"
        if role != login:
            await conn.execute(f'SET ROLE "{role}"')
        try:
            if path.name.startswith("062_"):
                await run_062_keeping_later_caps(conn, path.read_text(encoding="utf-8"))
            elif path.name.startswith("068_"):
                await run_068_dropping_later_view(conn, path.read_text(encoding="utf-8"))
            elif path.name.startswith("073_"):
                await run_073_dropping_later_view(conn, path.read_text(encoding="utf-8"))
            elif path.name.startswith("093_"):
                await run_093_without_later_keys(conn, path.read_text(encoding="utf-8"))
            else:
                await conn.execute(path.read_text(encoding="utf-8"))
            if path.name.startswith("051_") and not keep_s278_seed:
                await conn.execute(S278_SEED_UNDO)
        finally:
            if role != login:
                await conn.execute("RESET ROLE")
        if role != login:
            stray = [r["name"] for r in await conn.fetch(STRAY_SQL, OWNER_SCHEMA)]
            assert not stray, f"{path.name} ran as {role} but left objects owned by {login}: {stray}"


# AA-1356 (bk-080, Jira PR-33 rule R1): the seed hides fixed departures from agencies. The integration tests of the
# (dormant) departure code run with the switch on: a newer version, approved by another actor, written once after the
# migrations; tests/integration/test_aa1356_fit_only.py turns it off and on again the same way. Nothing happens while
# the key has no version (a branch whose migrations stop before bk-080).
OFFERED_PARAM = "b2b_fixed_departures_offered"
SWITCH_SQL = """
WITH last AS (
    SELECT id, version_no FROM booking.pricing_policy WHERE param_key = $1 ORDER BY version_no DESC LIMIT 1
), added AS (
    INSERT INTO booking.pricing_policy (param_key, version_no, value, effective_from, reason, replaces_id, created_by)
    SELECT $1, last.version_no + 1, to_jsonb($2::boolean), (now() AT TIME ZONE 'UTC')::date,
           'integration tests (AA-1356)', last.id, 'it-aa1356-maker'
    FROM last
    RETURNING id
), submitted AS (
    INSERT INTO booking.pricing_policy_events (policy_id, maker, event, actor)
    SELECT id, 'it-aa1356-maker', 'submitted', 'it-aa1356-maker' FROM added
)
INSERT INTO booking.pricing_policy_events (policy_id, maker, event, actor)
SELECT id, 'it-aa1356-maker', 'approved', 'it-aa1356-checker' FROM added
"""


async def set_departures_offered(conn: asyncpg.Connection, offered: bool) -> None:
    """A newer approved version of ``b2b_fixed_departures_offered`` in force today (no-op before bk-080)."""
    await conn.execute(SWITCH_SQL, OFFERED_PARAM, offered)


async def _reset_and_migrate(admin_dsn: str) -> None:
    conn = await asyncpg.connect(admin_dsn)
    try:
        await _check_role_shape(conn)
        # Role booking stays (bootstrap_roles.py, as on Dev): its grants go with the dropped objects.
        await conn.execute("DROP SCHEMA IF EXISTS booking CASCADE")
        await conn.execute("DROP SCHEMA IF EXISTS tripplanner CASCADE")
        await conn.execute("DROP SCHEMA IF EXISTS catalog CASCADE")
        await conn.execute(STUB_SHARED.read_text(encoding="utf-8"))
        await conn.execute("DELETE FROM shared.schema_versions WHERE version LIKE 'bk-%'")
        await apply_migrations(conn, first_pass=True)
        await set_departures_offered(conn, True)  # AA-1356: the departure tests run with departures offered
        await conn.execute(STUB_TRIPPLANNER.read_text(encoding="utf-8"))
        await conn.execute(STUB_CATALOG.read_text(encoding="utf-8"))
    finally:
        await conn.close()


@pytest.fixture(scope="session")
def migrated_admin_dsn() -> str:
    dsn = _require_dsn()
    asyncio.run(_reset_and_migrate(dsn))
    return dsn


@pytest.fixture(scope="session")
def migrated_booking_dsn(migrated_admin_dsn: str) -> str:
    return booking_dsn(migrated_admin_dsn)


# ── AA-1034 R0: the frozen B2C tables (bk-036 REVOKEs INSERT on them from role booking) ──────────────────────────
# The B2C code is retired (AA-1046); the schema tests of the old B2C migrations that insert a traveller row as role
# booking mark themselves with `b2c_insert_regranted`, which gives role booking INSERT back for the test and takes it
# away again afterwards (the bk-036 state). tests/integration/test_bk036_schema.py tests the revoke itself.
B2C_TABLES = ("customers", "customer_identities", "customer_otps", "customer_sessions")


async def _set_b2c_insert(admin_dsn: str, grant: bool) -> None:
    conn = await asyncpg.connect(admin_dsn)
    try:
        if await conn.fetchval("SELECT to_regclass('booking.customers')") is None:
            return  # AA-1046: bk-076 dropped them (only a module that rebuilt the schema before it still has them)
        async with as_booking_owner(conn):
            verb = "GRANT INSERT ON {} TO booking" if grant else "REVOKE INSERT ON {} FROM booking"
            await conn.execute(verb.format(", ".join(f"booking.{t}" for t in B2C_TABLES)))
    finally:
        await conn.close()


def _run_set_b2c_insert(admin_dsn: str, grant: bool) -> None:
    # A fresh event loop in its own thread: a sync fixture may run while pytest-asyncio owns the test's loop.
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(asyncio.run, _set_b2c_insert(admin_dsn, grant)).result()


@pytest.fixture
def b2c_insert_regranted(migrated_admin_dsn: str) -> Iterator[None]:
    _run_set_b2c_insert(migrated_admin_dsn, True)
    try:
        yield
    finally:
        _run_set_b2c_insert(migrated_admin_dsn, False)


# ── AA-1046: the b2c write guard, off for the tests of the services behind it ─────────────────────────────────────────
# A staff write on a b2c trip case (kept history) answers 410 (app.b2c; tests/unit/test_aa1046_b2c_retired.py).
# The API tests of the operations services (supplier bookings, vouchers, checks, bills) still drive them over HTTP on
# the sold b2c case of tests/integration/ops.py: a module that does so uses `b2c_guard_off`.


@pytest.fixture
def b2c_guard_off(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import b2c

    async def passes(*_: object) -> None:
        return None

    for name in (
        "refuse_b2c_case_write",
        "refuse_b2c_supplier_booking_write",
        "refuse_b2c_check_write",
        "refuse_b2c_file_upload",
        "refuse_b2c_file_remove",
    ):
        monkeypatch.setattr(b2c, name, passes)


# ── AA-996 perf guard: every catalog read of every route a test exercises ─────
# Every Database a test builds records its statements; at teardown each statement that reads a parse-backed catalog
# view (v_tour_day, v_tour_place_name, v_tour_place, _tour_day_text) is EXPLAINed once per session against the stub,
# whose views have the live plan shape (stub_catalog.sql). A scan of the itinerary rows without a tour_id condition
# parses every tour's itinerary on Dev (#130: ~1.5 s a read, 503 on the list): the test that ran it fails at teardown.
_explained: set[str] = set()


async def _plan_problems(statements: list[Statement]) -> list[str]:
    conn = await asyncpg.connect(ADMIN_DSN)
    try:
        return await statement_findings(conn, statements)
    finally:
        await conn.close()


@pytest.fixture(autouse=True)
def _fresh_destinations_cache() -> Iterator[None]:
    """AA-996: the list destinations are cached per process by tour_id; every test starts without them."""
    trip_plans.DESTINATIONS_CACHE.clear()
    yield
    trip_plans.DESTINATIONS_CACHE.clear()


@pytest.fixture(autouse=True)
def catalog_read_guard(monkeypatch: pytest.MonkeyPatch) -> Iterator[QueryRecorder]:
    recorder = QueryRecorder()
    build = Database.__init__

    def recording_init(self: Database, settings: Settings, query_loggers: Sequence[QueryLogger] = ()) -> None:
        build(self, settings, query_loggers=(*query_loggers, recorder))

    monkeypatch.setattr(Database, "__init__", recording_init)
    yield recorder
    new = {s.flat: s for s in recorder.parse_backed() if s.flat not in _explained}
    if not new or not ADMIN_DSN:
        return
    _explained.update(new)
    # A fresh event loop in its own thread: the test's loop is closed or owned by pytest-asyncio.
    with ThreadPoolExecutor(max_workers=1) as pool:
        problems = pool.submit(asyncio.run, _plan_problems(list(new.values()))).result()
    if problems:
        pytest.fail(
            "catalog read parses every itinerary (AA-996 perf guard; key parse-backed views by tour_id):\n"
            + "\n".join(problems)
        )


# ── AA-1158 (bk-064): fixture shortcuts past the approval rules the API now enforces ─────────────────────────────────
# A fixture connection as aa_cis_admin is a member of bk_owner, which the bk-064 shape guards exempt (as DB Migrate
# run-script): these set up state a test needs, never what the test checks (tests/integration/test_aa1158_* do).


async def activate_supplier(conn: asyncpg.Connection, supplier_ref: str) -> None:
    """Activate a pending supplier as the owner connection (no second person; the rule is tested elsewhere)."""
    await conn.execute(
        "UPDATE booking.suppliers SET status = 'active' WHERE id::text = $1 OR code = $1",
        supplier_ref,
    )


async def make_sellable(conn: asyncpg.Connection, source_id: str, sellable: bool = True) -> None:
    """Switch a fixture trip plan sellable without the AA-1158 Q9 price gate (the gate is tested elsewhere)."""
    await conn.execute(
        "UPDATE booking.trip_plans SET sellable = $2 WHERE source_system = 'cis' AND source_id = $1",
        source_id,
        sellable,
    )
