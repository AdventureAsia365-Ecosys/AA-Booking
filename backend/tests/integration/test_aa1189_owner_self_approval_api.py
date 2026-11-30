"""AA-1189 D4 (S295 pricing decision D4, bk-078) over HTTP on a real PostgreSQL, as role ``booking``: the business owner
approves her own agency tier discount and rate card, flagged (the approval row, the row's answer, the audit row); the
self-approvals tab (``GET /audit-logs?owner_self_approved=true``) lists them for every auditor; the tech lead (no
business-owner marker) cannot approve his own row; switching ``owner_self_approval_partner_prices_allowed`` off
puts the business owner back on the second-person rule while her other self-approvals stay.

The business owner and the tech lead sign in with WORKFORCE tokens; the CIS marker is the CI stub of
``shared.v_staff_booking_grant`` (fixtures of test_aa1158_approval_rules_api). All names are invented."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import asyncpg
import httpx
import pytest
import pytest_asyncio

from tests.integration.test_aa1158_approval_rules_api import (  # noqa: F401 — fixtures used by name
    LEAD,
    LEAD_SUB,
    OWNER,
    OWNER_SUB,
    _ok,
    _refused,
    admin,
    admin_of,
    http,
)
from tests.staff_tokens import LocalCis

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

TENANT = "e2000000-0000-4000-8000-000000011890"
SWITCH = "owner_self_approval_partner_prices_allowed"
FAR = datetime.now(UTC).date() + timedelta(days=3000)  # dates no other module uses


async def _purge(conn: asyncpg.Connection) -> None:
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        people = [OWNER, LEAD]
        await conn.execute(
            "DELETE FROM booking.partner_price_approvals WHERE partner_rate_card_id IN (SELECT id FROM"
            " booking.partner_rate_cards WHERE created_by = ANY($1::text[])) OR partner_tier_discount_id IN"
            " (SELECT id FROM booking.partner_tier_discounts WHERE created_by = ANY($1::text[]))",
            people,
        )
        await conn.execute("DELETE FROM booking.partner_rate_cards WHERE created_by = ANY($1::text[])", people)
        await conn.execute("DELETE FROM booking.partner_tier_discounts WHERE created_by = ANY($1::text[])", people)
        await conn.execute("DELETE FROM booking.b2b_partners WHERE tenant_id = $1::uuid", TENANT)
        await conn.execute(
            "DELETE FROM booking.pricing_policy_events WHERE policy_id IN (SELECT id FROM booking.pricing_policy"
            " WHERE created_by = 'it-1189')"
        )
        await conn.execute("DELETE FROM booking.pricing_policy WHERE created_by = 'it-1189'")
    await conn.execute("DELETE FROM booking.audit_logs WHERE entity_type LIKE 'partner_%' AND actor_ref = ANY($1)", [
        OWNER, LEAD
    ])  # fmt: skip


@pytest_asyncio.fixture
async def clean(admin: asyncpg.Connection) -> AsyncIterator[None]:  # noqa: F811
    await _purge(admin)
    try:
        yield
    finally:
        await _purge(admin)


async def _switch_off(admin: asyncpg.Connection) -> None:  # noqa: F811
    """A version 2 of the switch, false, approved, in force today (as a policy approval would leave it)."""
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        last = await admin.fetchrow(
            "SELECT id, version_no FROM booking.pricing_policy WHERE param_key = $1 ORDER BY version_no DESC LIMIT 1",
            SWITCH,
        )
        policy = await admin.fetchval(
            "INSERT INTO booking.pricing_policy (id, param_key, version_no, value, unit, effective_from, reason,"
            " replaces_id, created_by) VALUES ($1, $2, $3, 'false'::jsonb, NULL, (now() AT TIME ZONE 'UTC')::date,"
            " 'it-1189 off', $4, 'it-1189') RETURNING id",
            uuid.uuid4(),
            SWITCH,
            last["version_no"] + 1,
            last["id"],
        )
        for event, actor in (("submitted", "it-1189"), ("approved", "it-1189-checker")):
            await admin.execute(
                "INSERT INTO booking.pricing_policy_events (id, policy_id, maker, event, actor)"
                " VALUES ($1, $2, 'it-1189', $3, $4)",
                uuid.uuid4(),
                policy,
                event,
                actor,
            )


async def test_the_business_owner_self_approves_partner_prices_flagged(
    http: tuple[httpx.AsyncClient, LocalCis],  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    clean: None,
) -> None:
    c, cis = http
    owner, lead = admin_of(cis, OWNER_SUB), admin_of(cis, LEAD_SUB)
    body = {"tier_code": "silver", "discount_pct": "0.04", "valid_from": FAR.isoformat(), "note": "Invented review"}
    row = await _ok(await c.post("/pricing/partner-tier-discounts", json=body, headers=owner), 201)
    assert (row["status"], row["can_approve"], row["self_approval"]) == ("pending", True, True)
    approved = await _ok(await c.post(f"/pricing/partner-tier-discounts/{row['id']}/approve", headers=owner))
    assert approved["owner_self_approved"] is True and approved["status"] == "scheduled"
    flagged = await admin.fetchval(
        "SELECT owner_self_approved FROM booking.partner_price_approvals WHERE partner_tier_discount_id = $1::uuid",
        row["id"],
    )
    assert flagged is True

    partner = {"tenant_id": TENANT, "agency_name": "Invented Plover Travel", "m2m_client_id": "clientit1189"}
    partner_id = (await _ok(await c.post("/b2b-partners", json=partner, headers=lead), 201))["id"]
    card = {"partner_id": partner_id, "discount_pct": "0.05", "valid_from": FAR.isoformat(), "contract_ref": "C-1"}
    made = await _ok(await c.post("/pricing/partner-rate-cards", json=card, headers=owner), 201)
    await _ok(await c.post(f"/pricing/partner-rate-cards/{made['id']}/approve", headers=owner))

    # The self-approvals tab: every auditor sees both, flagged.
    audit = await _ok(await c.get("/audit-logs", params={"owner_self_approved": "true"}, headers=lead))
    assert {row["id"], made["id"]} <= {i["entity_id"] for i in audit["items"]}

    # The tech lead has no marker: his own row waits for a second person.
    later = {**body, "valid_from": (FAR + timedelta(days=1)).isoformat()}
    mine = await _ok(await c.post("/pricing/partner-tier-discounts", json=later, headers=lead), 201)
    assert (mine["can_approve"], mine["self_approval"]) == (False, False)
    _refused(await c.post(f"/pricing/partner-tier-discounts/{mine['id']}/approve", headers=lead), "own_row")
    by_owner = await _ok(await c.post(f"/pricing/partner-tier-discounts/{mine['id']}/approve", headers=owner))
    assert by_owner["owner_self_approved"] is False  # the business owner as an ordinary second person

    # The Dev-phase switch off: her own partner prices need a second person again; other self-approvals stay on.
    await _switch_off(admin)
    last = {**body, "valid_from": (FAR + timedelta(days=2)).isoformat()}
    hers = await _ok(await c.post("/pricing/partner-tier-discounts", json=last, headers=owner), 201)
    assert (hers["can_approve"], hers["self_approval"]) == (False, False)
    _refused(await c.post(f"/pricing/partner-tier-discounts/{hers['id']}/approve", headers=owner), "own_row")
    assert (await _ok(await c.get("/staff/me/self-approval", headers=owner)))["approve"] is True
    await _ok(await c.post(f"/pricing/partner-tier-discounts/{hers['id']}/approve", headers=lead))
