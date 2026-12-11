"""AA-1403: the supplier request answer behind a supplier booking, and the confirm that keeps a person on it.

- The read model returns ``request_answer`` (code, ref, answered at / by, status, net) only from the lookup of
  :mod:`app.ops.request_answers`, with its matching rules in one SQL (supplier, quote or final quote, part numbers or
  trip plan, confirmed statuses only, newest answer); the net is hidden without ``pricing.read``.
- ``net_missing`` flags a pending / requested booking without a net ("Create orders" skips it).
- Confirm stays a staff action on a ``requested`` booking: the audit row names the person and says whether the ref was
  kept from the request (``ref_source = supplier_request``) or typed, with the request code; a ``pending`` booking
  is still refused with the state error even when its request has a ref.
"""

from __future__ import annotations

import inspect
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from app.auth.staff import Staff
from app.errors import Conflict
from app.ops import request_answers
from app.ops import supplier_bookings as sb
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa682_supplier_bookings_flows import SALES, SB_ID, audits, booking_row, write_conn

ANSWERED = datetime(2026, 12, 9, 7, 30, tzinfo=UTC)
ANSWER_ROW = {
    "booking_id": SB_ID,
    "code": "SR-000042",
    "supplier_ref": " DMC-7781 ",
    "answered_at": ANSWERED,
    "answered_by": "u-7",
    "answered_by_name": "Desk Seven",
    "status": "confirmed",
    "net_amount": Decimal("480.00"),
    "net_currency": "USD",
}
NO_PRICING = Staff("u-3", None, "Ops Three", "custom_ops", True, "reviewer", custom_permissions=frozenset({"ops.read"}))


def test_the_lookup_holds_every_matching_rule_in_one_statement() -> None:
    sql = " ".join(request_answers.ANSWERS_SQL.split())
    assert "r.supplier_id = k.supplier_id" in sql  # an SB moved to another supplier has no answer
    assert "r.status IN ('confirmed', 'confirmed_new_net')" in sql  # never a cancelled (superseded, withdrawn) one
    assert "ri.quote_id = k.quote_id" in sql and "f.provisional_quote_id = k.quote_id" in sql  # quote or final quote
    assert "k.part_no = ANY(ri.part_nos)" in sql  # one hotel item answers every night of the stay
    assert "ri.trip_plan_id::text = k.trip_plan" in sql and "bh.status = 'confirmed'" in sql  # a hand-priced tour
    assert "ORDER BY k.booking_id, r.answered_at DESC NULLS LAST, r.code DESC" in sql  # the newest answer wins
    assert "DISTINCT ON (k.booking_id)" in sql


@pytest.mark.asyncio
async def test_no_booking_no_read_and_one_answer_per_booking() -> None:
    conn = ScriptedConn()
    assert await request_answers.for_bookings(conn, []) == {}
    assert conn.calls == []
    conn = ScriptedConn().on("DISTINCT ON (k.booking_id)", [ANSWER_ROW])
    out = await request_answers.for_bookings(conn, [SB_ID, SB_ID, None])
    assert conn.calls[0][1] == ([SB_ID],)
    assert out == {
        SB_ID: {
            "code": "SR-000042",
            "supplier_ref": "DMC-7781",
            "answered_at": ANSWERED,
            "answered_by": {"id": "u-7", "name": "Desk Seven"},
            "status": "confirmed",
            "net_amount": Decimal("480.00"),
            "net_currency": "USD",
        }
    }


@pytest.mark.parametrize(
    ("typed", "answer", "expected"),
    [
        ("DMC-7781", {"supplier_ref": "DMC-7781"}, "supplier_request"),
        ("  DMC-7781 ", {"supplier_ref": "DMC-7781"}, "supplier_request"),
        ("DMC-7781-B", {"supplier_ref": "DMC-7781"}, "typed"),
        ("dmc-7781", {"supplier_ref": "DMC-7781"}, "typed"),
        ("DMC-7781", None, "typed"),
        ("DMC-7781", {"supplier_ref": None}, "typed"),
    ],
)
def test_the_ref_source_is_the_request_only_when_kept_unchanged(typed: str, answer: Any, expected: str) -> None:
    assert request_answers.ref_source(typed, answer) == expected


def test_the_read_model_carries_the_answer_and_hides_its_net_without_pricing() -> None:
    answer = request_answers.answer_out(ANSWER_ROW)
    out = sb.booking_out(booking_row(status="requested"), SALES, answer=answer)
    assert out["request_answer"]["code"] == "SR-000042" and out["request_answer"]["supplier_ref"] == "DMC-7781"
    assert out["request_answer"]["net_amount"] == Decimal("480.00")
    hidden = sb.booking_out(booking_row(status="requested"), NO_PRICING, answer=answer)
    assert hidden["request_answer"]["net_amount"] is None and hidden["request_answer"]["net_currency"] is None
    assert hidden["request_answer"]["supplier_ref"] == "DMC-7781"
    assert answer["net_amount"] == Decimal("480.00")  # the caller's dict is not changed
    assert sb.booking_out(booking_row(status="requested"), SALES)["request_answer"] is None


@pytest.mark.parametrize(
    ("status", "net", "missing"),
    [
        ("pending", None, True),
        ("requested", None, True),
        ("confirmed", None, False),  # facts fixed once confirmed: nothing to act on before a PO
        ("cancelled", None, False),
        ("pending", Decimal("120.00"), False),
    ],
)
def test_a_live_booking_without_a_net_is_flagged(status: str, net: Decimal | None, missing: bool) -> None:
    row = booking_row(status=status, net_amount=net, net_currency="USD" if net is not None else None)
    assert sb.booking_out(row, SALES)["net_missing"] is missing


@pytest.mark.asyncio
async def test_confirm_with_the_kept_ref_records_the_request_and_the_person() -> None:
    conn = write_conn(booking_row(status="requested"), asked=1, case_status="supplier_confirming")
    conn.on("DISTINCT ON (k.booking_id)", [ANSWER_ROW])
    await sb.confirm(conn, SALES, SB_ID, confirmation_ref="DMC-7781")
    (row,) = audits(conn)
    assert row["actor_type"] == "staff" and row["actor_ref"] == "u-1"
    assert row["after"]["ref_source"] == "supplier_request"
    assert row["after"]["supplier_request_code"] == "SR-000042"


@pytest.mark.asyncio
async def test_confirm_with_an_edited_ref_is_typed_and_still_names_the_request() -> None:
    conn = write_conn(booking_row(status="requested"), asked=1, case_status="supplier_confirming")
    conn.on("DISTINCT ON (k.booking_id)", [ANSWER_ROW])
    await sb.confirm(conn, SALES, SB_ID, confirmation_ref="DMC-7781-FINAL")
    (row,) = audits(conn)
    assert row["after"]["confirmation_ref"] == "DMC-7781-FINAL"
    assert row["after"]["ref_source"] == "typed" and row["after"]["supplier_request_code"] == "SR-000042"


@pytest.mark.asyncio
async def test_confirm_without_a_request_answer_is_typed_with_no_request() -> None:
    conn = write_conn(booking_row(status="requested"), asked=1, case_status="supplier_confirming")
    await sb.confirm(conn, SALES, SB_ID, confirmation_ref=" R-1 ")
    (row,) = audits(conn)
    assert row["after"]["confirmation_ref"] == "R-1"
    assert row["after"]["ref_source"] == "typed" and row["after"]["supplier_request_code"] is None


@pytest.mark.asyncio
async def test_a_pending_booking_is_still_refused_even_with_an_answered_request() -> None:
    conn = write_conn(booking_row(status="pending"))
    conn.on("DISTINCT ON (k.booking_id)", [ANSWER_ROW])
    with pytest.raises(Conflict) as exc:
        await sb.confirm(conn, SALES, SB_ID, confirmation_ref="DMC-7781")
    assert exc.value.code == "illegal_transition" and exc.value.extra == {"status": "pending"}
    assert audits(conn) == []


def test_the_confirm_never_runs_as_the_system() -> None:
    confirm, audit_writer = inspect.getsource(sb.confirm), inspect.getsource(sb._audit)
    assert "actor_type" not in confirm and "_audit(" in confirm  # one staff audit row, written by _audit
    assert 'actor_type="staff"' in audit_writer and "actor_ref=staff.cis_user_id" in audit_writer
    assert '"confirmed_by": staff.cis_user_id' in confirm
