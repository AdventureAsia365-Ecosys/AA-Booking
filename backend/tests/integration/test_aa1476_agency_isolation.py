"""AA-1476 (go-live line DATA-05): two SYNTHETIC agencies never see each other's cases, quotes, invoices or
travellers through the B2B API, on a real PostgreSQL as role ``booking``.

Both agencies sit on the same CRM client (one ``aa-m2m`` client serves every agency; the agency comes from
``X-AA-Tenant-Id``), which is the case in production too, so the only thing that keeps them apart is Booking's own
scoping by the partner the request was proven to act for (review:
``docs/security/aa-1476-booking-agency-isolation.md``).

Agency A books a trip (quote -> hold -> confirm: a trip case with its travellers), keeps a second hold open and has an
issued invoice. Agency B then tries every B2B route that takes an id of A's: get by id, update (release, extend,
confirm, cancel, reduce travellers, a hold on A's quote), the printable HTML and the lists (events, invoices). Each
answer is the same 404 an unknown id gets, nothing of A's is changed, and A still reads all of it afterwards. Names and
places are invented; dates are relative to today (bk-020 module constants).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app import outbox
from tests.integration.test_aa1037_g_extras import _purge_billing
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
    DAY1,
    TENANT,
    _departure,
    _hold_body,
    _insert,
    _m2m,
    _ok,
    _plan_line,
    _problem,
    admin,
    client,
    plan,
)
from tests.integration.test_bk021_b2b import rules  # noqa: F401 — the bk-021 cancellation policy, used by name
from tests.staff_tokens import CRM_CLIENT, LocalCis, LocalM2M

FIXTURES = (admin, client, plan, rules)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Any]
TENANT_B = "e2000000-0000-4000-8000-000000001476"
TODAY = date.today()
NUMBER_A = "AAT-2026-001476"
NUMBER_B = "AAT-2026-002476"
ISSUER = {"code": "ITGX76", "legal_entity": "Quillmere Travel Ltd", "invoice_inbox": "billing@quillmere.example",
          "payment_instructions": "Transfer to the account on the contract.", "tax_line": "VAT 0%"}  # fmt: skip
BILL_TO = {"agency_name": "Synthetic agency", "source": "cis", "legal_entity_name": "Synthetic Agency Co",
           "billing_email": "accounts@agency.example"}  # fmt: skip
REASON = {"reason_code": "client_cancelled"}


def _as_b(m2m: LocalM2M, key: str | None = None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {m2m.token()}", "X-AA-Tenant-Id": TENANT_B}
    if key is not None:
        h["Idempotency-Key"] = key
    return h


async def _issued_invoice(admin: asyncpg.Connection, entity: Any, tenant: str, number: str) -> None:  # noqa: F811
    inv = await admin.fetchval(
        "INSERT INTO booking.agency_invoice (party_tenant_id, invoice_kind, period_start, period_end, currency,"
        " subtotal, total, source, created_by, idempotency_key)"
        " VALUES ($1::uuid, 'settlement', $2, $3, 'USD', 120, 120, 'job', 'job:test', $4) RETURNING id::text",
        tenant,
        TODAY,
        TODAY + timedelta(days=30),
        f"aa1476:{tenant}",
    )
    await admin.execute(
        "INSERT INTO booking.agency_invoice_line (invoice_id, invoice_kind, line_no, line_role, description,"
        " unit_price, amount, created_by) VALUES ($1::uuid, 'settlement', 1, 'adjustment', 'Agreed amount', 120, 120,"
        " 'job:test')",
        inv,
    )
    await admin.execute(
        "UPDATE booking.agency_invoice SET status = 'issued', number = $2, issued_at = now(),"
        " issued_by = 'it-1476-fin', issued_on = $3, due_date = $4, billing_entity_id = $5, issuer = $6::jsonb"
        ", bill_to = $7::jsonb WHERE id = $1::uuid",
        inv,
        number,
        TODAY,
        TODAY + timedelta(days=14),
        entity,
        json.dumps(ISSUER),
        json.dumps(BILL_TO),
    )


@pytest_asyncio.fixture
async def two_agencies(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    rules: dict[str, str],  # noqa: F811
) -> AsyncIterator[dict[str, Any]]:
    """A (the bk-020 partner) with a confirmed booking, an open hold and an issued invoice; B with one invoice."""
    await _purge_billing(admin)
    try:
        yield await _seed(client, admin, rules["plan"])
    finally:
        await _purge_billing(admin)


async def _seed(client: Client, admin: asyncpg.Connection, plan_id: str) -> dict[str, Any]:  # noqa: F811
    c, cis, m2m, _ = client
    await _insert(admin, "b2b_partners", tenant_id=TENANT_B, agency_name="Thistlewick Tours", m2m_client_id=CRM_CLIENT)
    entity = await admin.fetchval(
        "INSERT INTO booking.billing_entity (code, legal_entity, invoice_inbox, payment_instructions)"
        " VALUES ('ITGX76', 'Quillmere Travel Ltd', 'billing@quillmere.example',"
        " 'Transfer to the account on the contract.') RETURNING id"
    )
    await _issued_invoice(admin, entity, TENANT, NUMBER_A)
    await _issued_invoice(admin, entity, TENANT_B, NUMBER_B)

    dep = await _departure(c, cis, DAY1, 6)
    body = {
        "proposal_ref": "ISO-A1",
        "proposal_version": 1,
        "currency": "USD",
        "lines": [_plan_line("tour", plan_id, dep["id"])],
    }
    quote = await _ok(await c.post("/b2b/v1/quotes", json=body, headers=_m2m(m2m)), 201)
    held = await _ok(
        await c.post("/b2b/v1/holds", json=_hold_body(quote, "ISO-A1"), headers=_m2m(m2m, "iso-a1-hold")), 201
    )
    confirm = {"price_hash": quote["price_hash"]}
    url = f"/b2b/v1/holds/{held['hold_id']}/confirm"
    booking = await _ok(await c.post(url, json=confirm, headers=_m2m(m2m, "iso-a1-confirm")), 201)
    body2 = {**body, "proposal_ref": "ISO-A2", "lines": [_plan_line("tour", plan_id, dep["id"], adult=1)]}
    quote2 = await _ok(await c.post("/b2b/v1/quotes", json=body2, headers=_m2m(m2m)), 201)
    open_hold = await _ok(
        await c.post("/b2b/v1/holds", json=_hold_body(quote2, "ISO-A2"), headers=_m2m(m2m, "iso-a2-hold")), 201
    )
    await outbox.sequence_pending(admin)  # the events feed pages on committed, stamped rows
    return {"quote": quote, "booking": booking, "open_hold": open_hold, "quote2": quote2}


async def _snapshot(admin: asyncpg.Connection, a: dict[str, Any]) -> list[Any]:  # noqa: F811
    """What a write by B could change on A's side (hold states, the case, its travellers, cancellations)."""
    rows = await admin.fetch(
        "SELECT h.id::text AS hold_id, h.status, h.expires_at, c.status AS case_status, c.pax"
        " FROM booking.b2b_holds h LEFT JOIN booking.trip_cases c ON c.id = h.trip_case_id"
        " WHERE h.id = ANY($1::uuid[]) ORDER BY h.id",
        [a["booking"]["hold_id"], a["open_hold"]["hold_id"]],
    )
    cancels = await admin.fetchval("SELECT count(*) AS n FROM booking.b2b_cancellations")
    reductions = await admin.fetchval("SELECT count(*) AS n FROM booking.b2b_line_reductions")
    return [[dict(r) for r in rows], cancels, reductions]


async def test_agency_b_never_reads_agency_a_cases_quotes_or_travellers(
    client: Client,  # noqa: F811
    two_agencies: dict[str, Any],
) -> None:
    c, _, m2m, _ = client
    a = two_agencies
    booking_id, hold_id, code = a["booking"]["booking_id"], a["booking"]["hold_id"], a["booking"]["trip_case_code"]
    open_id = a["open_hold"]["hold_id"]
    for path in (
        f"/b2b/v1/holds/{hold_id}",
        f"/b2b/v1/holds/{open_id}",
        f"/b2b/v1/bookings/{booking_id}/confirmation",
        f"/b2b/v1/bookings/{booking_id}/confirmation?format=html",
        f"/b2b/v1/bookings/{code}/confirmation",
        f"/b2b/v1/bookings/{booking_id}/vouchers",
        f"/b2b/v1/bookings/{booking_id}/vouchers?format=html",
    ):
        res = await c.get(path, headers=_as_b(m2m))
        _problem(res, 404, "not_found")
        assert booking_id not in res.text and code not in res.text, path

    # The event feed: B's page carries nothing of A's holds or booking; A's own page does.
    theirs = await _ok(await c.get("/b2b/v1/events?limit=100", headers=_as_b(m2m)))
    a_ids = {booking_id, hold_id, open_id}
    assert not [e for e in theirs["items"] if {e.get("hold_id"), e.get("booking_id")} & a_ids], theirs
    mine = await _ok(await c.get("/b2b/v1/events?limit=100", headers=_m2m(m2m)))
    assert [e for e in mine["items"] if {e.get("hold_id"), e.get("booking_id")} & a_ids], mine

    # A still reads its own booking with its travellers (positive control: the 404s above are not a broken setup).
    doc = await _ok(await c.get(f"/b2b/v1/bookings/{booking_id}/confirmation", headers=_m2m(m2m)))
    assert doc["booking_id"] == booking_id and doc["travellers"]
    assert (await c.get(f"/b2b/v1/holds/{open_id}", headers=_m2m(m2m))).status_code == 200


async def test_agency_b_cannot_change_agency_a_holds_or_booking(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    two_agencies: dict[str, Any],
) -> None:
    c, _, m2m, _ = client
    a = two_agencies
    booking_id, open_id = a["booking"]["booking_id"], a["open_hold"]["hold_id"]
    before = await _snapshot(admin, a)

    _problem(await c.delete(f"/b2b/v1/holds/{open_id}", headers=_as_b(m2m)), 404, "not_found")
    extend = await c.post(
        f"/b2b/v1/holds/{open_id}/extend", json={"reason": "client_recheck"}, headers=_as_b(m2m, "iso-b-extend")
    )
    _problem(extend, 404, "not_found")
    confirm = await c.post(
        f"/b2b/v1/holds/{open_id}/confirm",
        json={"price_hash": a["quote2"]["price_hash"]},
        headers=_as_b(m2m, "iso-b-confirm"),
    )
    _problem(confirm, 404, "not_found")
    # A hold of B's own on A's quote: the quote is not B's.
    steal = await c.post(
        "/b2b/v1/holds", json=_hold_body(a["quote2"], "ISO-B1"), headers=_as_b(m2m, "iso-b-hold")
    )  # fmt: skip
    _problem(steal, 404, "not_found")
    for dry in ("true", "false"):
        cancel = await c.post(
            f"/b2b/v1/bookings/{booking_id}/cancel?dry_run={dry}",
            json=REASON,
            headers=_as_b(m2m, f"iso-b-cancel-{dry}"),
        )
        _problem(cancel, 404, "not_found")
        reduce = await c.post(
            f"/b2b/v1/bookings/{booking_id}/lines/tour/reduce?dry_run={dry}",
            json={"adult": 1, "reason_code": "client_cancelled"},
            headers=_as_b(m2m, f"iso-b-reduce-{dry}"),
        )
        _problem(reduce, 404, "not_found")

    assert await _snapshot(admin, a) == before
    # A's own dry-run cancel still finds the booking (positive control).
    preview = await _ok(
        await c.post(f"/b2b/v1/bookings/{booking_id}/cancel?dry_run=true", json=REASON, headers=_m2m(m2m, "iso-a-dry"))
    )
    assert preview["booking_id"] == booking_id and preview["dry_run"] is True


async def test_each_agency_lists_and_reads_only_its_own_invoices(
    client: Client,  # noqa: F811
    two_agencies: dict[str, Any],
) -> None:
    c, _, m2m, _ = client
    for headers, own, other in ((_m2m(m2m), NUMBER_A, NUMBER_B), (_as_b(m2m), NUMBER_B, NUMBER_A)):
        page = await _ok(await c.get("/b2b/v1/invoices", headers=headers))
        assert [i["number"] for i in page["items"]] == [own]
        assert (await _ok(await c.get(f"/b2b/v1/invoices/{own}", headers=headers)))["number"] == own
        _problem(await c.get(f"/b2b/v1/invoices/{other}", headers=headers), 404, "invoice_not_found")
