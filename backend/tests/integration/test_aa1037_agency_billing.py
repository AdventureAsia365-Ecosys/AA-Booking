"""AA-1037 R4 slice 1 on a real PostgreSQL (bk-041 / bk-042), as role ``booking``: the slice's Done-when end to end.

- SaaS: the draft job reads the CIS subscriptions (``catalog.v_tenant_billing_v1``, CIS 377, stood in by a table of
  its exact columns around each test) and writes one draft per agency and month; a re-run changes nothing; issue gives
  the next AAS- number with the CIS bill-to snapshot; the e-invoice number is recorded once; finance A records a
  payment (Idempotency-Key replay), A approving is 403 ``maker_checker``, finance B approves -> paid, and the billing
  status shows the paid-through day;
- settlement: fees only since AA-1361 (a confirmed booking's deposit / balance / full are per-booking invoices,
  tests/integration/test_aa1361_booking_invoices.py);
- configuration: terms validation, an agency override, a country tax rule applied at issue;
- permissions: sales reads no agency billing.

Names and places are invented."""

from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.agency_billing import cis as cis_view
from app.agency_billing import drafts
from app.catalog import liveness
from app.db import Database
from app.main import create_app
from app.settings import Settings
from tests.integration import ops
from tests.staff_tokens import LocalCis

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

FIN_A, FIN_B, SALES = "it-1037-fin-a", "it-1037-fin-b", "it-1037-sales"
CIS_ROLE = {FIN_A: "reviewer", FIN_B: "reviewer", SALES: "reviewer"}  # the row's role is kept (bridge never sets it)
CLIENT = "aa1037client"
NAME = "it-1037"
# Copied verbatim from the closing check of CIS api/migrations/381_tenant_billing_catalog_view.sql.
CIS_377_COLUMNS = (
    "tenant_id uuid, name text, kind text, legal_entity_name text, tax_id text, billing_email text, "
    "billing_address text, billing_country text, product text, plan_key text, plan_name text, "
    "price_usd_monthly numeric(10,2), price_unit text, seats_included integer, price_extra_seat_usd numeric(10,2), "
    "seats integer, subscription_status text"
)
COLUMNS_SQL = """
SELECT string_agg(a.attname || ' ' || format_type(a.atttypid, a.atttypmod), ', ' ORDER BY a.attnum)
FROM pg_attribute a WHERE a.attrelid = $1::regclass AND a.attnum > 0 AND NOT a.attisdropped
"""
BILLING_TABLES = ("booking.agency_payment", "booking.agency_invoice_line", "booking.agency_invoice")

Client = tuple[httpx.AsyncClient, LocalCis]


async def purge(conn: asyncpg.Connection) -> None:
    """Every agency billing row and the partners / quotes / holds / cases of these tests (the guards are switched off
    for the purge only, as bk_owner, like ``ops.purge_ops``)."""
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        for t in BILLING_TABLES:
            await conn.execute(f"ALTER TABLE {t} DISABLE TRIGGER USER")
        for t in BILLING_TABLES:
            await conn.execute(f"DELETE FROM {t}")  # noqa: S608
        for t in BILLING_TABLES:
            await conn.execute(f"ALTER TABLE {t} ENABLE TRIGGER USER")
        await conn.execute("DELETE FROM booking.billing_terms WHERE party_tenant_id IS NOT NULL")
        await conn.execute("DELETE FROM booking.tax_rule WHERE code LIKE 'IT1037%'")
        await conn.execute("UPDATE booking.billing_entity SET is_default = false WHERE code LIKE 'IT1037%'")
        await conn.execute("DELETE FROM booking.billing_entity WHERE code LIKE 'IT1037%'")
        await conn.execute("DELETE FROM booking.invoice_sequence")
        partners = "SELECT id FROM booking.b2b_partners WHERE agency_name LIKE 'it-1037%'"
        # AA-1361: the cancel tests leave cancellation rows (they reference the holds and cases)
        await conn.execute("DELETE FROM booking.supplier_cancel_requests")  # AA-1416 (bk-098)
        await conn.execute(f"DELETE FROM booking.b2b_cancellations WHERE partner_id IN ({partners})")  # noqa: S608
        await conn.execute(f"DELETE FROM booking.b2b_holds WHERE partner_id IN ({partners})")  # noqa: S608
        await conn.execute(f"DELETE FROM booking.b2b_quotes WHERE partner_id IN ({partners})")  # noqa: S608
        cases = "SELECT id FROM booking.trip_cases WHERE notes LIKE 'it-1037%'"
        await conn.execute(f"DELETE FROM booking.trip_case_status_history WHERE trip_case_id IN ({cases})")  # noqa: S608
        await conn.execute("DELETE FROM booking.trip_cases WHERE notes LIKE 'it-1037%'")
        await conn.execute("DELETE FROM booking.b2b_partners WHERE agency_name LIKE 'it-1037%'")
        await conn.execute("DELETE FROM booking.audit_logs WHERE entity_type IN ('agency_invoice', 'agency_payment',"
                           " 'billing_entity', 'tax_rule', 'billing_terms')")  # fmt: skip
    await conn.execute("DROP TABLE IF EXISTS catalog.v_tenant_billing_v1")


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await purge(conn)
    await ops.staff(conn, (FIN_A, "finance"), (FIN_B, "finance"), (SALES, "sales"))
    await conn.execute(f"CREATE TABLE catalog.v_tenant_billing_v1 ({CIS_377_COLUMNS})")
    await conn.execute("GRANT SELECT ON catalog.v_tenant_billing_v1 TO booking")
    assert await conn.fetchval(COLUMNS_SQL, cis_view.VIEW.qualified) == CIS_377_COLUMNS
    missing = set(cis_view.COLUMNS) - {c.split(" ", 1)[0] for c in CIS_377_COLUMNS.split(", ")}
    assert not missing, f"Booking selects {missing} that CIS 377 does not have"
    liveness.reset_cache()
    try:
        yield conn
    finally:
        await purge(conn)
        liveness.reset_cache()
        await conn.close()


@pytest_asyncio.fixture
async def client(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[Client]:
    settings = Settings(database_url=migrated_booking_dsn, db_ssl="disable", environment="test", git_sha="ci")
    db, cis = Database(settings), LocalCis()
    app = create_app(settings, db, cis.verifier())
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://booking/booking") as c:
            yield c, cis
    finally:
        await db.close()


@pytest_asyncio.fixture
async def pool(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Pool]:
    p = await asyncpg.create_pool(migrated_booking_dsn, min_size=1, max_size=2)
    try:
        yield p
    finally:
        await p.close()


def _as(cis: LocalCis, sub: str, key: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {cis.token(sub=sub, cis_role=CIS_ROLE[sub])}"}
    if key:
        headers["Idempotency-Key"] = key
    return headers


async def _ok(response: httpx.Response, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json()


def _err(response: httpx.Response, status: int, detail: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["detail"] == detail, response.json()


async def _partner(admin: asyncpg.Connection, label: str) -> tuple[str, str]:
    tid = str(uuid.uuid4())
    pid = await admin.fetchval(
        "INSERT INTO booking.b2b_partners (tenant_id, agency_name, status, billing_currency, m2m_client_id)"
        " VALUES ($1::uuid, $2, 'active', 'USD', $3) RETURNING id::text",
        tid,
        f"{NAME} {label}",
        CLIENT,
    )
    return tid, pid


async def _subscription(admin: asyncpg.Connection, tid: str, product: str, plan: str, price: str | None, *,
                        unit: str = "tenant", seats: int | None = None, included: int | None = None,
                        extra: str | None = None) -> None:  # fmt: skip
    await admin.execute(
        "INSERT INTO catalog.v_tenant_billing_v1 VALUES ($1::uuid, 'Juniper Ridge', 'demo', 'Juniper Ridge Travel Co',"
        " 'TX-0042', 'accounts@juniper.example', '12 Lantern Street, Hillbrook', 'TH', $2, $3, $4, $5, $6, $7, $8,"
        " $9, 'active')",
        tid,
        product,
        plan,
        plan.split(".")[1].title(),
        Decimal(price) if price else None,
        unit,
        included,
        Decimal(extra) if extra else None,
        seats,
    )


async def _entity(c: httpx.AsyncClient, cis: LocalCis) -> dict[str, Any]:
    body = {"code": "IT1037AA", "legal_entity": "Lantern Bay Travel Ltd", "tax_code": "0100000001",
            "country_iso2": "VN", "payment_instructions": "Transfer to the account on the contract.",
            "is_default": True}  # fmt: skip
    made = await _ok(await c.post("/billing-entities", json=body, headers=_as(cis, FIN_A)), 201)
    # AA-1158: the payment details and the default flag wait for a second person (FIN_B approves, FIN_A may not).
    assert made["payment_instructions"] is None and made["is_default"] is False
    change = made["pending_change"]["id"]
    own = await c.post(
        f"/billing-entity-changes/{change}/decision", json={"action": "approve"}, headers=_as(cis, FIN_A)
    )
    assert own.status_code == 403 and own.json()["detail"] == "maker_checker"
    await _ok(await c.post(f"/billing-entity-changes/{change}/decision", json={"action": "approve"},
                           headers=_as(cis, FIN_B)))  # fmt: skip
    entities = await _ok(await c.get("/billing-entities", headers=_as(cis, FIN_A)))
    return next(e for e in entities["items"] if e["id"] == made["id"])


async def _hold(admin: asyncpg.Connection, pid: str, tid: str, *, total: str, confirmed: datetime, departs: date,
                tag: str) -> str:  # fmt: skip
    case = await admin.fetchval(
        "INSERT INTO booking.trip_cases (channel, party_tenant_id, status, start_date, end_date, pax, currency,"
        " source_system, notes) VALUES ('b2b', $1::uuid, 'confirmed', $2, $3, 2, 'USD', 'crm', $4) RETURNING id::text",
        tid,
        departs,
        departs + timedelta(days=5),
        f"{NAME}-{tag}",
    )
    quote = await admin.fetchval(
        "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
        " fx_rate_per_usd, fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct,"
        " rounding, priced_on, total_b2b_price, price_hash, valid_until, created_at)"
        " VALUES ($1::uuid, $2, $3, 1, 'USD', 1, 0, $4, 'test', $4, 0.2, 0, 'none', $4, $5, $6, $7, $8)"
        " RETURNING id::text",
        pid,
        CLIENT,
        f"PR-{tag}",
        confirmed.date(),
        Decimal(total),
        "a" * 64,
        confirmed + timedelta(days=2),
        confirmed - timedelta(hours=2),
    )
    return await admin.fetchval(
        "INSERT INTO booking.b2b_holds (partner_id, m2m_client_id, quote_id, proposal_ref, proposal_version,"
        " idempotency_key, status, expires_at, trip_case_id, confirmed_at, created_at)"
        " VALUES ($1::uuid, $2, $3::uuid, $4, 1, $5, 'confirmed', $6, $7::uuid, $8, $9) RETURNING id::text",
        pid,
        CLIENT,
        quote,
        f"PR-{tag}",
        f"hold-{tag}-{uuid.uuid4().hex[:8]}",
        confirmed + timedelta(days=2),
        case,
        confirmed,
        confirmed - timedelta(hours=1),
    )


async def _lines(admin: asyncpg.Connection, tid: str, kind: str) -> list[asyncpg.Record]:
    return await admin.fetch(
        "SELECT i.period_start, i.status, l.line_role, l.amount FROM booking.agency_invoice_line l"
        " JOIN booking.agency_invoice i ON i.id = l.invoice_id WHERE i.party_tenant_id = $1::uuid"
        " AND i.invoice_kind = $2 AND NOT l.voided ORDER BY i.period_start, l.line_no",
        tid,
        kind,
    )


async def test_saas_done_when(client: Client, admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:
    c, cis = client
    tid, _ = await _partner(admin, "Juniper Ridge")
    await _subscription(admin, tid, "content", "content.growth", "799.00")
    await _subscription(admin, tid, "crm", "crm.team", "30.00", unit="seat", seats=3)
    await _entity(c, cis)

    first = await drafts.run_saas(pool, period="2026-11", tenant_id=tid, actor="job:test")
    assert (first["invoices_created"], first["lines_added"]) == (1, 2)
    again = await drafts.run_saas(pool, period="2026-11", tenant_id=tid, actor="job:test")
    assert (again["invoices_created"], again["drafts_updated"]) == (0, 1)
    page = await _ok(await c.get("/agency-invoices", params={"tenant_id": tid}, headers=_as(cis, FIN_A)))
    assert page["total"] == 1 and page["items"][0]["status"] == "draft"
    inv = page["items"][0]
    assert Decimal(inv["total"]) == Decimal("889.00")  # 799 + 3 x 30, prices exclude tax (seed rule 0 %)

    issued = await _ok(await c.post(f"/agency-invoices/{inv['id']}/issue", headers=_as(cis, FIN_A)))
    assert re.fullmatch(rf"AAS-{datetime.now(UTC).year}-000001", issued["number"])
    assert issued["bill_to"]["source"] == "cis" and issued["bill_to"]["tax_id"] == "TX-0042"
    assert issued["issuer"]["legal_entity"] == "Lantern Bay Travel Ltd"
    assert issued["footer_wording"].startswith("Prices exclude tax")
    _err(await c.patch(f"/agency-invoices/{inv['id']}", json={"staff_note": "x"}, headers=_as(cis, SALES)), 403,
         "forbidden")  # fmt: skip
    number = issued["number"]
    done = await _ok(await c.patch(f"/agency-invoices/{number}", json={"e_invoice_no": "C26TLB-00012"},
                                   headers=_as(cis, FIN_A)))  # fmt: skip
    assert done["e_invoice_no"] == "C26TLB-00012"
    _err(await c.patch(f"/agency-invoices/{number}", json={"e_invoice_no": "again"}, headers=_as(cis, FIN_A)), 409,
         "e_invoice_no_set")  # fmt: skip

    body = {"amount": "889.00", "method": "bank_transfer", "received_on": date.today().isoformat(),
            "reference": "TRX 77", "document_ref": "statement 2026-11 line 4"}  # fmt: skip
    paid = await _ok(await c.post(f"/agency-invoices/{number}/payments", json=body,
                                  headers=_as(cis, FIN_A, "pay-it1037-1")), 201)  # fmt: skip
    again = await _ok(await c.post(f"/agency-invoices/{number}/payments", json=body,
                                   headers=_as(cis, FIN_A, "pay-it1037-1")))  # fmt: skip
    assert again["replayed"] is True and again["id"] == paid["id"]
    _err(await c.post(f"/agency-payments/{paid['id']}/approve", headers=_as(cis, FIN_A)), 403, "maker_checker")
    ok = await _ok(await c.post(f"/agency-payments/{paid['id']}/approve", headers=_as(cis, FIN_B)))
    assert ok["status"] == "approved" and ok["invoice_status"] == "paid"
    # AA-1321: the paid invoice names who issued it and who approved the payment, and when.
    doc = await _ok(await c.get(f"/agency-invoices/{number}", headers=_as(cis, FIN_A)))
    [pay] = doc["payments"]
    staff = await admin.fetch("SELECT cis_user_id, name FROM booking.staff_users")
    names = {r["cis_user_id"]: r["name"] for r in staff}
    assert (doc["issued_by_name"], pay["recorded_by_name"]) == (names[FIN_A], names[FIN_A])
    assert (pay["approved_by"], pay["approved_by_name"]) == (FIN_B, names[FIN_B]) and pay["approved_at"]
    assert pay["owner_self_approved"] is False
    listed = await _ok(await c.get("/agency-payments", params={"invoice": number, "state": "all"},
                                   headers=_as(cis, FIN_A)))  # fmt: skip
    assert listed["items"][0]["owner_self_approved"] is False
    status = await _ok(await c.get("/agency-billing/status", headers=_as(cis, FIN_B)))
    mine = next(s for s in status["items"] if s["tenant_id"] == tid)
    assert mine["status"] == "ok" and mine["paid_through"] == "2026-11-30"
    _err(await c.get("/agency-invoices", headers=_as(cis, SALES)), 403, "forbidden")


async def test_status_counts_equal_the_list_totals(
    client: Client, admin: asyncpg.Connection, pool: asyncpg.Pool
) -> None:
    """AA-1321: the number on each status chip is the total of the list it opens, for the same kind, agency and q."""
    c, cis = client
    await _entity(c, cis)
    juniper, _ = await _partner(admin, "Juniper Ridge")
    saffron, _ = await _partner(admin, "Saffron Coast")
    ids: dict[str, list[str]] = {}
    for tid, months in ((juniper, range(1, 7)), (saffron, range(1, 3))):
        await _subscription(admin, tid, "content", "content.growth", "799.00")
        for month in months:
            await drafts.run_saas(pool, period=f"2026-{month:02d}", tenant_id=tid, actor="job:test")
        page = await _ok(await c.get("/agency-invoices", params={"tenant_id": tid}, headers=_as(cis, FIN_A)))
        ids[tid] = [i["id"] for i in page["items"]]
    # Juniper: 1 draft, 5 issued (1 overdue, 1 with a payment waiting, 1 paid, 1 void, 1 plain); Saffron: 1 issued.
    for ref in (*ids[juniper][1:], ids[saffron][0]):
        await _ok(await c.post(f"/agency-invoices/{ref}/issue", headers=_as(cis, FIN_A)))
    _, late, waiting, paid, void, _ = ids[juniper]
    # The guard freezes an issued invoice (its due date never moves back in the app): the test turns it off once.
    async with admin.transaction():
        await admin.execute("ALTER TABLE booking.agency_invoice DISABLE TRIGGER agency_invoice_guard")
        await admin.execute("UPDATE booking.agency_invoice SET due_date = current_date - 3 WHERE id = $1::uuid", late)
        await admin.execute("ALTER TABLE booking.agency_invoice ENABLE TRIGGER agency_invoice_guard")
    body = {"method": "bank_transfer", "received_on": date.today().isoformat(), "document_ref": "statement line 4"}
    await _ok(await c.post(f"/agency-invoices/{waiting}/payments", json={**body, "amount": "10.00"},
                           headers=_as(cis, FIN_A, "pay-it1321-1")), 201)  # fmt: skip
    whole = await _ok(await c.post(f"/agency-invoices/{paid}/payments", json={**body, "amount": "799.00"},
                                   headers=_as(cis, FIN_A, "pay-it1321-2")), 201)  # fmt: skip
    await _ok(await c.post(f"/agency-payments/{whole['id']}/approve", headers=_as(cis, FIN_B)))
    await _ok(await c.post(f"/agency-invoices/{void}/void", json={"reason": "wrong plan"}, headers=_as(cis, FIN_A)))

    statuses = ("all", "draft", "issued", "overdue", "waiting", "paid", "void")
    seen = {}
    filters: tuple[dict[str, str], ...] = ({"tenant_id": juniper}, {"kind": "saas", "q": NAME}, {"kind": "settlement"},
                                           {"tenant_id": saffron, "q": "Saffron"}, {"q": "no such agency"})  # fmt: skip
    for n, scope in enumerate(filters):
        pages = {s: await _ok(await c.get("/agency-invoices", params={**scope, "status": s, "limit": 1},
                                          headers=_as(cis, FIN_A))) for s in statuses}  # fmt: skip
        assert all(p["counts"] == pages["all"]["counts"] for p in pages.values()), scope
        assert {s: p["total"] for s, p in pages.items()} == pages["all"]["counts"], scope
        seen[n] = pages["all"]["counts"]
    assert seen[0] == {"all": 6, "draft": 1, "issued": 3, "overdue": 1, "waiting": 1, "paid": 1, "void": 1}
    assert (seen[1]["all"], seen[1]["draft"]) == (8, 2)
    assert seen[3] == {"all": 2, "draft": 1, "issued": 1, "overdue": 0, "waiting": 0, "paid": 0, "void": 0}
    assert set(seen[4].values()) == {0}


async def test_saas_price_missing_and_extra_seats(admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:
    tid, _ = await _partner(admin, "Saffron Coast")
    await _subscription(admin, tid, "content", "content.enterprise", None)
    await _subscription(admin, tid, "tripplanner", "tripplanner.site", "99.00", seats=4, included=2, extra="10.00")
    out = await drafts.run_saas(pool, period="2026-11", tenant_id=tid, actor="job:test")
    assert out["price_missing"] == 1 and out["lines_added"] == 3
    rows = await _lines(admin, tid, "saas")
    assert [(r["line_role"], r["amount"]) for r in rows] == [
        ("subscription", Decimal("0.00")),
        ("subscription", Decimal("99.00")),
        ("extra_seats", Decimal("20.00")),
    ]


async def test_settlement_draft_keeps_fees_only(client: Client, admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:
    """AA-1361 (bk-084): a confirmed booking's deposit, balance and full invoices are per-booking invoices
    (tests/integration/test_aa1361_booking_invoices.py, with the issue, payment and void flow); the monthly settlement
    draft bills nothing for a booking that is not cancelled."""
    c, cis = client
    await _entity(c, cis)
    tid, pid = await _partner(admin, "Marigold Bay")
    await _hold(admin, pid, tid, total="1000.00", confirmed=datetime(2026, 9, 10, 8, tzinfo=UTC),
                departs=date(2026, 12, 20), tag="far")  # fmt: skip
    await _hold(admin, pid, tid, total="400.00", confirmed=datetime(2026, 9, 25, 8, tzinfo=UTC),
                departs=date(2026, 10, 15), tag="near")  # fmt: skip
    for period in ("2026-09", "2026-10", "2026-11", "2026-12"):
        out = await drafts.run_settlement(pool, period=period, tenant_id=tid, actor="job:test")
        assert (out["agencies"], out["invoices_created"], out["lines_added"]) == (0, 0, 0)
    assert await _lines(admin, tid, "settlement") == []


async def test_configuration(client: Client, admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:
    c, cis = client
    await _entity(c, cis)
    tid, _ = await _partner(admin, "Driftwood Isles")
    terms = {"deposit_pct": "0.3000", "balance_days_before_departure": 30, "saas_due_days": 14,
             "settlement_due_days": 14, "warn_after_days": 10, "suspend_after_days": 5}  # fmt: skip
    _err(await c.put("/billing-terms/default", json=terms, headers=_as(cis, FIN_A)), 422, "invalid_terms")
    override = await _ok(await c.put(f"/billing-terms/agencies/{tid}", json={**terms, "suspend_after_days": 45},
                                     headers=_as(cis, FIN_A)))  # fmt: skip
    assert override["suspend_after_days"] == 45
    # AA-1191: a save that leaves out the read-only SaaS currency keeps a stored VND, even while only USD is enabled
    await admin.execute("UPDATE booking.billing_terms SET saas_currency = 'VND' WHERE party_tenant_id = $1::uuid", tid)
    kept = await _ok(await c.put(f"/billing-terms/agencies/{tid}", json={**terms, "deposit_pct": "0.2500",
                                 "suspend_after_days": 45}, headers=_as(cis, FIN_A)))  # fmt: skip
    assert (kept["saas_currency"], kept["deposit_pct"]) == ("VND", "0.2500")
    listed = await _ok(await c.get("/billing-terms", headers=_as(cis, FIN_B)))
    assert {t["agency_name"] for t in listed["items"]} >= {None, f"{NAME} Driftwood Isles"}
    rule = {"code": "IT1037TH", "invoice_kind": "saas", "recipient_country": "TH", "rate": "0.0700",
            "line_wording": "VAT 7%", "effective_from": "2026-01-01"}  # fmt: skip
    await _ok(await c.post("/tax-rules", json=rule, headers=_as(cis, FIN_A)), 201)
    await _subscription(admin, tid, "content", "content.starter", "299.00")
    await drafts.run_saas(pool, period="2026-11", tenant_id=tid, actor="job:test")
    inv = await admin.fetchval("SELECT id::text FROM booking.agency_invoice WHERE party_tenant_id = $1::uuid", tid)
    issued = await _ok(await c.post(f"/agency-invoices/{inv}/issue", headers=_as(cis, FIN_A)))
    assert (Decimal(issued["tax_amount"]), Decimal(issued["total"])) == (Decimal("20.93"), Decimal("319.93"))
    assert issued["issuer"]["tax_line"] == "VAT 7%"
    assert (await c.delete(f"/billing-terms/agencies/{tid}", headers=_as(cis, FIN_A))).status_code == 204
    run = await _ok(await c.post("/agency-billing/runs", json={"kind": "settlement", "period": "2026-10"},
                                 headers=_as(cis, FIN_A)), 202)  # fmt: skip
    assert run["kind"] == "bk_settlement_draft" and run["period"] == "2026-10"
    runs = await _ok(await c.get("/agency-billing/runs", headers=_as(cis, FIN_A)))
    assert runs["items"][0]["id"] == run["job_id"]
    await admin.execute("DELETE FROM booking.job WHERE id = $1::uuid", run["job_id"])
