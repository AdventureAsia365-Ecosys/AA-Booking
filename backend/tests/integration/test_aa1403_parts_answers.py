"""AA-1403 on a tour sold in components, on a real PostgreSQL as role ``booking`` (the AA-1149 fixtures).

The 5-day tour (a hotel on days 1-4 and a transfer every day from supplier 1, a guide on day 3 from supplier 2) is
quoted with ``request_suppliers``, so each supplier gets one request (the four hotel nights are one stay item, its
``part_nos`` the four night parts); both say yes and AA confirms. Generate makes one booking per component. Then:

- every hotel night booking shows the same supplier ref (one item answers the whole stay), the transfers their
  request's ref, the guide its own; the answer names the request and who recorded it;
- a later answer for the same parts wins (newest ``answered_at``), but only once it is on the booking's quote or on
  that quote's final quote (``b2b_final_quotes``): the same answer on an unrelated quote matches nothing;
- a booking moved to another supplier has no answer, and a cancelled request answers for nothing;
- a pending / requested booking without a net carries ``net_missing``.
Names, places and amounts are invented.
"""

from __future__ import annotations

from typing import Any

import asyncpg
import httpx
import pytest

from tests.integration.test_aa1149_tour_split import _accept_if_on_request, _tour, tour  # noqa: F401
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
    SALES,
    _m2m,
    _ok,
    _quote,
    _staff,
    admin,
    client,
    plan,
)
from tests.integration.test_bk021_b2b import rules  # noqa: F401 — fixture used by name
from tests.integration.test_bk022_b2b import _book
from tests.staff_tokens import LocalCis, LocalM2M

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Any]


async def _as_owner(admin: asyncpg.Connection, sql: str, *args: Any) -> Any:  # noqa: F811
    async with admin.transaction():
        owner = await admin.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'booking'")
        await admin.execute(f'SET LOCAL ROLE "{owner}"')
        return await admin.fetch(sql, *args)


async def _bookings(c: httpx.AsyncClient, headers: dict[str, str], case_id: str) -> list[dict[str, Any]]:
    return (await _ok(await c.get(f"/trip-cases/{case_id}/supplier-bookings", headers=headers)))["items"]


def _ref(b: dict[str, Any]) -> str | None:
    return b["request_answer"]["supplier_ref"] if b["request_answer"] else None


async def test_each_component_shows_its_suppliers_answer(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    tour: dict[str, str],  # noqa: F811
) -> None:
    try:
        c, cis, m2m, _ = client
        sales = _staff(cis, SALES)
        booking = await _book(c, m2m, "PREFILL-1403", [_tour(tour["plan"])], admin)
        await _accept_if_on_request(c, cis, booking)
        case_id = booking["booking_id"]
        hold = await admin.fetchrow(
            "SELECT quote_id::text AS quote_id, partner_id::text AS partner_id FROM booking.b2b_holds"
            " WHERE id = $1::uuid",
            booking["hold_id"],
        )
        made = await _ok(await c.post(f"/trip-cases/{case_id}/supplier-bookings/generate", headers=sales))
        assert made["created"] == 10
        requests = {
            r["supplier_id"]: (r["code"], r["supplier_ref"])
            for r in await admin.fetch("SELECT supplier_id::text, code, supplier_ref FROM booking.supplier_requests")
        }
        assert len(requests) == 2  # one request per supplier

        items = await _bookings(c, sales, case_id)
        rooms = [b for b in items if b["hotel_room_type_id"]]
        transfers = [b for b in items if b["service_id"] == tour["service"]]
        [guide] = [b for b in items if b["supplier"]["id"] == tour["guide_co"]]
        assert len(rooms) == 4 and len(transfers) == 5
        code1, ref1 = requests[rooms[0]["supplier"]["id"]]
        assert {(b["request_answer"]["code"], _ref(b)) for b in rooms + transfers} == {(code1, ref1)}
        assert rooms[0]["request_answer"]["answered_by"]["id"] == "it-1358"  # who recorded the answer
        assert (guide["request_answer"]["code"], _ref(guide)) == requests[tour["guide_co"]]
        assert not any(b["net_missing"] for b in items)  # every part carries its priced net

        # A later answer for the hotel nights, first on an unrelated quote: it answers nothing.
        other = await _ok(await _quote(c, m2m, "PREFILL-1403-OTHER", [_tour(tour["plan"])]), 201)
        q2 = other["quote_id"]
        supplier1 = rooms[0]["supplier"]["id"]
        [newer] = await _as_owner(
            admin,
            "INSERT INTO booking.supplier_requests (partner_id, proposal_ref, supplier_id, fingerprint, first_quote_id,"
            " due_at, answer_hours, created_by) VALUES ($1::uuid, 'PREFILL-1403', $2::uuid, repeat('b', 64), $3::uuid,"
            " now() + interval '1 day', 24, 'it-1403') RETURNING id::text, code",
            hold["partner_id"],
            supplier1,
            q2,
        )
        await _as_owner(
            admin,
            "INSERT INTO booking.supplier_request_items (supplier_request_id, quote_id, line_no, line_ref, item_no,"
            " part_nos, hotel_room_type_id, service_id, trip_plan_id, service_date, nights, quantity, pax, rooms,"
            " net_amount, net_currency, description)"
            " SELECT $1::uuid, $2::uuid, i.line_no, i.line_ref, i.item_no, i.part_nos, i.hotel_room_type_id,"
            " i.service_id, i.trip_plan_id, i.service_date, i.nights, i.quantity, i.pax, i.rooms, i.net_amount,"
            " i.net_currency,"
            " i.description FROM booking.supplier_request_items i WHERE i.quote_id = $3::uuid"
            " AND i.hotel_room_type_id IS NOT NULL",
            newer["id"],
            q2,
            hold["quote_id"],
        )
        await _as_owner(
            admin,
            "UPDATE booking.supplier_requests SET status = 'confirmed', answered_at = now() + interval '1 minute',"
            " answered_by = 'it-1403', supplier_ref = 'NEWER-1403' WHERE id = $1::uuid",
            newer["id"],
        )
        items = await _bookings(c, sales, case_id)
        assert {_ref(b) for b in items if b["hotel_room_type_id"]} == {ref1}

        # Once that quote is the booking's final quote, the newest answer wins for the nights it names (not the
        # transfers).
        await _as_owner(
            admin,
            "INSERT INTO booking.b2b_final_quotes (hold_id, partner_id, provisional_quote_id, final_quote_id, currency,"
            " provisional_total, final_total, direction, status, stage, held_total, free_cancel, created_by)"
            " VALUES ($1::uuid, $2::uuid, $3::uuid, $4::uuid, 'USD', 100, 100, 'unchanged', 'applied', 'at_hold', 100,"
            " false, 'it-1403')",
            booking["hold_id"],
            hold["partner_id"],
            hold["quote_id"],
            q2,
        )
        items = await _bookings(c, sales, case_id)
        assert {(b["request_answer"]["code"], _ref(b)) for b in items if b["hotel_room_type_id"]} == {
            (newer["code"], "NEWER-1403")
        }
        assert {_ref(b) for b in items if b["service_id"] == tour["service"]} == {ref1}

        # A booking moved to another supplier has no answer; a cancelled request answers for nothing.
        moved = transfers[0]
        patch = {"supplier_id": tour["guide_co"], "service_id": None}
        out = await _ok(await c.patch(f"/supplier-bookings/{moved['id']}", json=patch, headers=sales))
        assert out["request_answer"] is None
        await _as_owner(
            admin,
            "UPDATE booking.supplier_requests SET status = 'cancelled', cancelled_at = now(), cancelled_by = 'it-1403',"
            " cancel_reason = 'staff_withdrawn' WHERE supplier_id = $1::uuid",
            tour["guide_co"],
        )
        one = await _ok(await c.get(f"/supplier-bookings/{guide['id']}", headers=sales))
        assert one["request_answer"] is None

        # A live booking with no net is flagged (Create orders would skip it).
        cleared = await _ok(
            await c.patch(
                f"/supplier-bookings/{guide['id']}", json={"net_amount": None, "net_currency": None}, headers=sales
            )  # fmt: skip
        )
        assert cleared["net_missing"] is True and cleared["status"] == "pending"
    finally:  # the final quote row first: the fixtures' purge deletes holds and quotes
        await _as_owner(admin, "DELETE FROM booking.b2b_final_quotes WHERE created_by = 'it-1403'")
