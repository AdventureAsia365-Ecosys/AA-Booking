"""AA-1355 (root ADR 0024, slice "DMC commercial rules", bk-087) over HTTP on a real PostgreSQL, as role ``booking``.

- a draft contract's commercial rules: read with the AA defaults (golden: nothing set = today's values, only the
  "price hold not stated" warning), set by contracting (the writer becomes the draft's maker, audited), refused out of
  range (422), refused to sales (403), fixed once published (409); the payment terms and the rules never overwrite
  each other;
- the rules a supplier request is sent under: the supplier's newest published contract in force on the first service
  day, else the AA defaults;
- the auto-accept reads the request's stored basis: a request sent under "no auto-accept" holds its line for staff.

All names are invented."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import date
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.b2b import auto_accept
from app.db import Database
from app.main import create_app
from app.pricing import policy_values
from app.settings import Settings
from app.terms import dmc
from app.terms.resolve import basis_value
from tests.staff_tokens import CRM_CLIENT, M2M_ISSUER, LocalCis, LocalM2M

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MAKER, CHECKER, SALES = "it-1355r-maker", "it-1355r-checker", "it-1355r-sales"
PREFIX = "it-1355r"
CLIENT = "it1355rules"
TENANT = "e2000000-0000-4000-8000-000000001355"
DAY = date(2027, 6, 1)


async def _clean(admin: asyncpg.Connection) -> None:
    suppliers = f"SELECT id FROM booking.suppliers WHERE company_name LIKE '{PREFIX}%'"
    contracts = f"SELECT id FROM booking.supplier_contracts WHERE supplier_id IN ({suppliers})"  # noqa: S608
    partners = "(SELECT id FROM booking.b2b_partners WHERE m2m_client_id = $1)"
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        await admin.execute(
            "DELETE FROM booking.supplier_request_items WHERE supplier_request_id IN (SELECT id FROM"
            f" booking.supplier_requests WHERE partner_id IN {partners})",  # noqa: S608 — constant fragment
            CLIENT,
        )
        await admin.execute(f"DELETE FROM booking.supplier_requests WHERE partner_id IN {partners}", CLIENT)  # noqa: S608
        await admin.execute("DELETE FROM booking.b2b_quotes WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.b2b_partners WHERE m2m_client_id = $1", CLIENT)
        await admin.execute(f"DELETE FROM booking.audit_logs WHERE entity_id IN ({contracts})")  # noqa: S608
        # A published contract's terms are fixed (bk-060): the cleanup steps past that guard, in this transaction only.
        await admin.execute("ALTER TABLE booking.supplier_contract_terms DISABLE TRIGGER supplier_contract_terms_guard")
        await admin.execute(f"DELETE FROM booking.supplier_contract_terms WHERE supplier_contract_id IN ({contracts})")  # noqa: S608
        await admin.execute("ALTER TABLE booking.supplier_contract_terms ENABLE TRIGGER supplier_contract_terms_guard")
        await admin.execute(f"DELETE FROM booking.supplier_contracts WHERE supplier_id IN ({suppliers})")  # noqa: S608
        await admin.execute(f"DELETE FROM booking.services WHERE supplier_id IN ({suppliers})")  # noqa: S608
        await admin.execute(f"DELETE FROM booking.suppliers WHERE company_name LIKE '{PREFIX}%'")  # noqa: S608


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _clean(conn)
    for staff_id, role in ((MAKER, "contracting"), (CHECKER, "admin"), (SALES, "sales")):
        await conn.execute(
            "INSERT INTO booking.staff_users (cis_user_id, role, active, name) VALUES ($1, $2, true, $1)"
            " ON CONFLICT (cis_user_id) DO UPDATE SET role = EXCLUDED.role, active = true",
            staff_id,
            role,
        )
    try:
        yield conn
    finally:
        await _clean(conn)
        await conn.close()


@pytest_asyncio.fixture
async def app_conn(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_booking_dsn)
    try:
        yield conn
    finally:
        await conn.close()


@pytest_asyncio.fixture
async def client(
    admin: asyncpg.Connection, migrated_booking_dsn: str
) -> AsyncIterator[tuple[httpx.AsyncClient, LocalCis]]:
    cis = LocalCis()
    settings = Settings(
        database_url=migrated_booking_dsn,
        db_ssl="disable",
        environment="test",
        git_sha="ci",
        cognito_m2m_issuer=M2M_ISSUER,
        cognito_m2m_crm_client_id=CRM_CLIENT,
    )
    db = Database(settings)
    app = create_app(settings, db, cis.verifier(), m2m_verifier=LocalM2M().verifier())
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://booking/booking") as c:
            yield c, cis
    finally:
        await db.close()


def _staff(cis: LocalCis, sub: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {cis.token(sub=sub, cis_role='reviewer')}"}


async def _ok(response: httpx.Response, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json() if response.content else None


async def _supplier(admin: asyncpg.Connection, name: str) -> str:
    return await admin.fetchval(
        "INSERT INTO booking.suppliers (company_name, categories, country_code, created_by)"
        " VALUES ($1, ARRAY['dmc'], 'VN', $2) RETURNING id::text",
        f"{PREFIX} {name}",
        MAKER,
    )


async def _contract(admin: asyncpg.Connection, supplier: str, title: str, valid_from: date = date(2027, 1, 1)) -> str:
    return await admin.fetchval(
        "INSERT INTO booking.supplier_contracts (supplier_id, title, valid_from, valid_to, currency, created_by)"
        " VALUES ($1::uuid, $2, $3, DATE '2027-12-31', 'USD', $4) RETURNING id::text",
        supplier,
        title,
        valid_from,
        MAKER,
    )


async def _publish(admin: asyncpg.Connection, contract: str) -> None:
    await admin.execute(
        "UPDATE booking.supplier_contracts SET status = 'published', published_by = $2, published_at = now()"
        " WHERE id = $1::uuid",
        contract,
        CHECKER,
    )


async def test_rules_of_a_draft_over_http(
    client: tuple[httpx.AsyncClient, LocalCis], admin: asyncpg.Connection
) -> None:
    c, cis = client
    maker, sales = _staff(cis, MAKER), _staff(cis, SALES)
    k = await _contract(admin, await _supplier(admin, "Heron Coast DMC"), "Heron 2027")

    first = await _ok(await c.get(f"/contracts/{k}/commercial-rules", headers=sales))  # supply.read
    assert all(v is None for v in first["rules"].values())
    assert {key: (r["value"], r["source"]) for key, r in first["resolved"].items()} == {
        "request_answer_hours": (24, "default"),
        "auto_accept_full_confirm": (True, "default"),
        "price_hold_hours": (None, "not_stated"),
        "surcharge_notice_days": (20, "default"),
        "surcharge_free_cancel_pct": ("8.00", "default"),
    }
    assert [w["code"] for w in first["warnings"]] == ["price_hold_not_stated"]
    assert first["agency_defaults"]["b2b_hold_after_price_change_hours"] == 48  # the bk-087 seed, not a UI literal

    rules = {"request_answer_hours": 72, "auto_accept_full_confirm": False, "price_hold_hours": 24,
             "surcharge_free_cancel_pct": "10"}  # fmt: skip
    assert (await c.put(f"/contracts/{k}/commercial-rules", json=rules, headers=sales)).status_code == 403
    bad = await c.put(f"/contracts/{k}/commercial-rules", json={**rules, "price_hold_hours": 0}, headers=maker)
    assert bad.status_code == 422 and "invalid_price_hold_hours" in bad.text
    saved = await _ok(await c.put(f"/contracts/{k}/commercial-rules", json=rules, headers=maker))
    assert saved["resolved"]["request_answer_hours"] == {"value": 72, "source": "contract", "ref": k, "default": 24}
    assert saved["resolved"]["surcharge_notice_days"]["source"] == "default"
    assert saved["rules"]["surcharge_free_cancel_pct"] == "10.00"
    assert [w["code"] for w in saved["warnings"]] == [
        "price_hold_short",
        "answer_after_hold",
        "surcharge_free_cancel_above_agency",
    ]
    audit = await admin.fetchrow(
        "SELECT actor_ref, after::text AS after FROM booking.audit_logs WHERE entity_id = $1::uuid"
        " AND action = 'supplier_contract.rules_set'",
        k,
    )
    assert audit["actor_ref"] == MAKER and json.loads(audit["after"])["price_hold_hours"] == 24
    assert MAKER in await admin.fetchval("SELECT writers FROM booking.supplier_contracts WHERE id = $1::uuid", k)

    # The payment terms and the rules never overwrite each other.
    await _ok(await c.put(f"/contracts/{k}/terms", json={"credit_days_after": 30}, headers=maker))
    after_terms = await _ok(await c.get(f"/contracts/{k}/commercial-rules", headers=maker))
    assert after_terms["rules"]["request_answer_hours"] == 72
    await _ok(await c.put(f"/contracts/{k}/commercial-rules", json={"price_hold_hours": 48}, headers=maker))
    terms = await _ok(await c.get(f"/contracts/{k}/terms", headers=maker))
    assert terms["terms"]["credit_days_after"] == 30

    await _publish(admin, k)
    locked = await c.put(f"/contracts/{k}/commercial-rules", json=rules, headers=maker)
    assert locked.status_code == 409 and "contract_locked" in locked.text
    fixed = await _ok(await c.get(f"/contracts/{k}/commercial-rules", headers=sales))
    assert fixed["contract_status"] == "published" and fixed["rules"]["price_hold_hours"] == 48


async def test_a_supplier_request_takes_the_contract_in_force(
    admin: asyncpg.Connection, app_conn: asyncpg.Connection
) -> None:
    sup = await _supplier(admin, "Kestrel Valley DMC")
    old = await _contract(admin, sup, "Kestrel 2027 a")
    new = await _contract(admin, sup, "Kestrel 2027 b", valid_from=date(2027, 5, 1))
    draft = await _contract(admin, sup, "Kestrel 2027 draft")
    for contract, hours in ((old, 6), (new, 12), (draft, 2)):
        await admin.execute(
            "INSERT INTO booking.supplier_contract_terms (supplier_contract_id, created_by, request_answer_hours)"
            " VALUES ($1::uuid, $2, $3)",
            contract,
            MAKER,
            hours,
        )
    await _publish(admin, old)
    await _publish(admin, new)
    policy = await policy_values.require(app_conn, DAY, "supplier_request_answer_hours", "b2b_auto_accept_full_confirm")

    in_force = await dmc.basis_for_supplier(app_conn, sup, DAY, policy)  # both cover June: the newest publish wins
    assert in_force["contract_id"] == new and basis_value(in_force, "request_answer_hours") == 12
    early = await dmc.basis_for_supplier(app_conn, sup, date(2027, 2, 1), policy)  # only the older covers February
    assert early["contract_id"] == old and basis_value(early, "request_answer_hours") == 6
    none = await dmc.basis_for_supplier(app_conn, sup, date(2028, 2, 1), policy)  # no contract: the AA defaults
    assert none["contract_id"] is None and none["rules"]["request_answer_hours"]["source"] == "default"
    assert none["rules"]["auto_accept_full_confirm"] == {"value": True, "source": "default", "ref": None}


async def test_auto_accept_reads_the_request_basis(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    sup = await _supplier(admin, "Plover Ridge DMC")
    partner = await admin.fetchval(
        "INSERT INTO booking.b2b_partners (tenant_id, agency_name, m2m_client_id) VALUES ($1::uuid, 'Agency 1355', $2)"
        " RETURNING id::text",
        TENANT,
        CLIENT,
    )
    quote = await admin.fetchval(
        "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
        " fx_rate_per_usd, fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct,"
        " rounding, priced_on, total_b2b_price, price_hash, valid_until)"
        " VALUES ($1::uuid, $2, 'crm-line:it-1355r', 1, 'USD', 1, 0, current_date, 'base', current_date, 0.2, 0,"
        " 'cent', current_date, 900, repeat('a', 64), now() + interval '7 days') RETURNING id::text",
        partner,
        CLIENT,
    )
    service = await admin.fetchval(
        "INSERT INTO booking.services (supplier_id, service_type, title) VALUES ($1::uuid, 'activity', 'Invented ride')"
        " RETURNING id::text",
        sup,
    )
    for no, (line, accept) in enumerate((("L1", True), ("L2", False), ("L3", None)), start=1):
        basis = None if accept is None else {"contract_id": None, "rules": {"auto_accept_full_confirm": {
            "value": accept, "source": "contract", "ref": None}}}  # fmt: skip
        request = await app_conn.fetchval(
            "INSERT INTO booking.supplier_requests (partner_id, proposal_ref, supplier_id, fingerprint, first_quote_id,"
            " due_at, answer_hours, next_reminder_at, created_by, terms_basis)"
            " VALUES ($1::uuid, 'crm-line:it-1355r', $2::uuid, repeat($3, 64), $4::uuid, now() + interval '24 hours',"
            " 24, NULL, 'b2b:it', $5::jsonb) RETURNING id::text",
            partner,
            sup,
            str(no),
            quote,
            None if basis is None else json.dumps(basis),
        )
        await app_conn.execute(
            "INSERT INTO booking.supplier_request_items (supplier_request_id, quote_id, line_no, line_ref, item_no,"
            " service_id, service_date, nights, quantity, pax, description)"
            " VALUES ($1::uuid, $2::uuid, $3, $4, 1, $5::uuid, current_date + 30, 1, 1, 2, 'Invented ride, 2 pax')",
            request,
            quote,
            no,
            line,
            service,
        )
    assert await auto_accept.held_by_rules(app_conn, quote, ["L1", "L2", "L3"]) == {"L2"}
    assert await auto_accept.held_by_rules(app_conn, quote, ["L1", "L3"]) == set()
