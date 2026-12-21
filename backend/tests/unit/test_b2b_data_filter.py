"""B2B data filter policy, both directions (root docs/architecture/data-standards/02-data-management.md, "B2B data
filter policy"; tech lead S305). All names and references below are invented.

- **Agency to DMC**: what a supplier reads (the booking request e-mail, its reminders, the job that sends them) carries
  party size, ages, dates, room set-up and services only: never a traveller's name, e-mail or phone, nor the agency's
  own references, even when a query hands the mail more columns than it needs (AA-1383 guards the first send and the
  item fields; this file adds the reminders).
- **DMC to agency**: no ``booking.b2b.v1`` answer or event of the agency API carries the supplier's name, code,
  contact or internal notes, its answer reference, a net or AA's margin. Each agency-facing builder picks its keys, so
  extra supplier columns in a row never leak (the feed event, the final quote, the confirm refusal, the line supplier
  state, the cancel answer), and every response schema of ``/booking/b2b/v1`` is walked for forbidden field names. The
  one reviewed exception: the service documents after AA confirms (a voucher names the place of service and its
  confirmation number, the confirmation lists the supplier confirmation numbers), which the traveller must present.
  Since 1.22 (AA-1355, root ADR 0024 decision 13) a voucher no longer names the supplier (DMC) at all.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app import mailer
from app.b2b import cancellation, confirm_gate, events
from app.b2b import final_quote as fq
from app.b2b import supplier_request_mail as srm
from app.b2b import supplier_requests as sr
from app.catalog import operability
from app.settings import Settings
from tests.unit.fakes import ScriptedConn

NOW = datetime(2027, 6, 1, 9, 0, tzinfo=UTC)
REQ = "55555555-5555-4555-8555-55555555f170"
HOLD = "00000000-0000-4000-8000-00000000f170"
SETTINGS = Settings(database_url="postgresql://u@h/db", environment="dev", ses_from_address="noreply@x.test",
                    staff_notify_email="staff@x.test")  # fmt: skip

# Agency side: what an agency could type into its own references (a traveller's identity).
TRAVELLER = ("Orla Penhallow", "orla.penhallow@example.test", "+44 7700 900456", "PX4417201")
# Supplier side: what a DMC row holds that the agency must never read.
SUPPLIER = {
    "supplier_name": "Invented Saffron Bay Lodge Co",
    "supplier_code": "SUP-INV-0042",
    "supplier_ref": "SBL-CONF-77812",
    "supplier_email": "reservations@saffron-bay.test",
    "supplier_phone": "+84 28 5555 0170",
    "internal_notes": "Invented note: pays late, push for allotment",
    "net_cost_usd": Decimal("123.4567"),
    "margin_applied": Decimal("0.2345"),
}
SECRETS = [str(v) for v in SUPPLIER.values()]


def _leaks(payload: Any) -> list[str]:
    text = json.dumps(payload, default=str)
    return [value for value in SECRETS if value in text]


# ── Agency to DMC ────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("reminder", [0, 1, 2])
async def test_a_reminder_carries_no_traveller_identity_even_with_extra_columns(reminder: int) -> None:
    sent: list[mailer.Message] = []

    async def send(message: mailer.Message) -> str:
        sent.append(message)
        return "m1"

    row = {"id": REQ, "code": "SR-000170", "status": "open", "due_at": NOW, "reminder_count": reminder,
           "supplier_name": SUPPLIER["supplier_name"], "supplier_email": SUPPLIER["supplier_email"],
           # columns the mail never needs: the agency's free text, as if a query returned them
           "proposal_ref": TRAVELLER[0], "line_ref": TRAVELLER[1], "lead_traveller": TRAVELLER[2]}  # fmt: skip
    item = "Invented Saffron Bay - Deluxe: 3 nights from 14 Jun 2027, 2 adults, 1 child (1 double)"
    conn = ScriptedConn().on("AS supplier_email FROM booking.supplier_requests r", row)
    conn.on("SELECT DISTINCT ON (i.item_no)", [{"description": item, "line_ref": TRAVELLER[0]}])
    await srm.run_mail(conn, SETTINGS, send, REQ, reminder)
    (message,) = sent
    for text in (message.subject, message.text, message.html):
        assert [ref for ref in TRAVELLER if ref in text] == []
    assert "2 adults, 1 child" in message.text and "14 Jun 2027" in message.text
    assert ("Reminder" in message.subject) == (reminder > 0)


def test_the_mail_view_shows_only_its_five_keys() -> None:
    # AA-1411: plus the answer link (a random token, no data of the request or the agency).
    view = srm.mail_view("SR-000170", "15 Jun 2027 09:00 (UTC)", ["2 adults"], 1)
    assert tuple(view) == srm.MAIL_VIEW_KEYS == ("code", "due", "items", "reminder", "link")


# ── DMC to agency: the builders ──────────────────────────────────────────────────────────────────────────────────


def test_a_feed_event_never_carries_supplier_columns() -> None:
    row = {"event_id": "e1", "feed_seq": 7, "event_type": "line.supplier_status", "occurred_at": NOW,
           "hold_id": HOLD, "booking_id": None, "line_ref": "opt-1", "departure_id": None, "incident_code": None,
           "decline_code": None, "supplier_state": "price_changed", "supplier_due_at": None, "quote_id": "q1",
           "final_status": None, **SUPPLIER}  # fmt: skip
    out = events.event_out(row)
    assert _leaks(out) == []
    assert not {k for k in out if k in SUPPLIER}


@pytest.mark.asyncio
async def test_the_final_quote_of_a_hold_never_carries_supplier_data() -> None:
    final = {
        "id": "f1", "hold_id": HOLD, "provisional_quote_id": "q-prov", "final_quote_id": "q-final", "currency": "USD",
        "provisional_total": Decimal("700.00"), "final_total": Decimal("760.00"), "direction": "higher",
        "status": "applied", "created_at": NOW, "final_hash": "d" * 64, "stage": "after_hold",
        "held_total": Decimal("700.00"), "increase_pct": Decimal("8.5715"), "hold_kept_until": NOW,
        "terms_basis": '{"limited_by": "dmc", "dmc": {"value": 24, "source": "contract", "ref": "k1"}}', **SUPPLIER,
    }  # fmt: skip
    prices = {
        "q-final": [{"line_ref": "L1", "b2b_price": Decimal("760.00"), **SUPPLIER}],
        "q-prov": [{"line_ref": "L1", "b2b_price": Decimal("700.00"), **SUPPLIER}],
    }
    conn = (
        ScriptedConn()
        .on("FROM booking.b2b_final_quotes ff", final)
        .on("FROM booking.b2b_quote_lines WHERE quote_id", lambda quote_id: prices[quote_id])
    )
    part = await fq.hold_part(conn, HOLD)
    assert part is not None and part["total_b2b_price"] == {"amount": "760.00", "currency": "USD"}
    assert _leaks(part) == [] and "free_cancel" not in part
    # AA-1355 (bk-089): the agency sees the time its hold is kept until, never the DMC basis behind it.
    assert part["hold_kept_until"] == NOW.isoformat().replace("+00:00", "Z")
    assert "terms_basis" not in part and "hold_kept_by" not in part


@pytest.mark.asyncio
async def test_a_confirm_refusal_names_the_state_never_the_supplier() -> None:
    states = [{"line_no": 1, "supplier_state": "waiting", "due_at": NOW, **SUPPLIER}]
    conn = ScriptedConn().on("FROM booking.v_supplier_request_lines", states)
    held = [{"line_no": 1, "line_ref": "opt-1", "held_as": "on_request", "departure_id": None}]
    blocked = confirm_gate.open_lines(await confirm_gate.verdicts(conn, "q1", held))
    refused = confirm_gate.refusal(blocked)
    body = {"error": refused.error, "message": refused.message, **refused.extra}
    assert _leaks(body) == [] and _leaks([v.out() for v in blocked]) == []
    assert blocked[0].out() == {"line_ref": "opt-1", "supplier_state": "waiting", "due_at": NOW.isoformat()}


@pytest.mark.parametrize("operator", [True, False])
def test_a_quote_refused_for_a_supplier_or_operator_never_names_it(operator: bool) -> None:
    """AA-1455: the can-operate refusal of a quote (N3 operating DMC or component supplier not active) goes to the
    agency word for word, so it says why without the supplier's code or name."""
    status = "active" if operator else "pending"
    comp = operability.Comp(day_no=1, room_type_id="rt-1", service_id=None, active=True, code="HTL-INV-1",
                            supplier_code=SUPPLIER["supplier_code"], supplier_status=status)  # fmt: skip
    plan = operability.PlanFacts("plan-1", "src-1", 1, components=[comp])
    if operator:
        plan.operator_code, plan.operator_status = SUPPLIER["supplier_code"], "pending"
    refused = operability.refusal("T1", operability.evaluate(plan, {"rt-1": {"USD"}}, NOW))
    assert "N3" in refused.message
    assert _leaks({"error": refused.error, "message": refused.message, **refused.extra}) == []


def test_a_line_supplier_state_is_the_state_and_due_time_only() -> None:
    out = sr.state_out({"line_ref": "opt-1", "supplier_state": "confirmed", "due_at": NOW, **SUPPLIER})
    assert out == {"state": "confirmed", "due_at": None}


def test_a_cancel_answer_carries_the_policy_fee_only() -> None:
    fee = cancellation.Fee(days_before=20, fee_pct=Decimal("50"), fee=Decimal("380.00"), refundable=Decimal("380.00"))
    out = cancellation._result("b1", dry_run=True, policy_id="p1", fee=fee, currency="USD", cancelled_at=None)
    assert set(out["fee_basis"]) == {"policy_id", "days_before_departure", "fee_pct"}  # 1.19: no free_cancel
    assert _leaks(out) == []


# ── DMC to agency: every response schema of the agency API ───────────────────────────────────────────────────────

OPENAPI = Path(__file__).resolve().parents[3] / "docs" / "api" / "openapi.json"
AGENCY_PREFIX = "/booking/b2b/v1/"
# Field names that would carry supplier identity, contact, notes, answer references, nets or AA's margin.
FORBIDDEN = re.compile(
    r"^supplier(_(name|code|id|ref|reference|contact|email|phone|notes?|confirmations?))?$"
    r"|(^|_)margins?(_|$)|(^|_)markups?(_|$)|(^|_)net(_|$)|net_cost|supplier_(net|cost|rate)"
    r"|internal_notes?|^contact_(name|email|phone|title)$|(^|_)dmc(_|$)|confirmation_ref"
)
# The reviewed exception (service documents after AA confirms: what the traveller presents to the provider).
EXCEPTIONS = {
    # 1.22 (AA-1355, ADR 0024 d13): no ("Voucher", "supplier") any more: a voucher names the place, never the DMC.
    ("Voucher", "confirmation_ref"),  # the venue's confirmation number, printed on the voucher
    ("ConfirmationLine", "supplier_confirmations"),  # the same numbers on the booking confirmation
}


def _agency_response_fields() -> set[tuple[str, str]]:
    doc = json.loads(OPENAPI.read_text(encoding="utf-8"))
    schemas = doc["components"]["schemas"]
    seen: set[str] = set()

    def refs(node: Any) -> None:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str):
                name = ref.rsplit("/", 1)[-1]
                if name not in seen:
                    seen.add(name)
                    refs(schemas[name])
            for value in node.values():
                refs(value)
        elif isinstance(node, list):
            for value in node:
                refs(value)

    for path, ops in doc["paths"].items():
        if path.startswith(AGENCY_PREFIX):
            for op in ops.values():
                if isinstance(op, dict):
                    refs(op.get("responses", {}))
    fields: set[tuple[str, str]] = set()

    def props(name: str, node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "properties" and isinstance(value, dict):
                    fields.update((name, prop) for prop in value)
                props(name, value)
        elif isinstance(node, list):
            for value in node:
                props(name, value)

    for name in seen:
        props(name, schemas[name])
    return fields


def test_no_agency_response_field_carries_supplier_data() -> None:
    fields = _agency_response_fields()
    assert len(fields) > 100  # the walk found the agency API (Hold, Quote, Event, Booking...)
    hits = {(schema, prop) for schema, prop in fields if FORBIDDEN.search(prop)}
    # A new hit fails; so does a stale exception (the list stays exactly what the documents need).
    assert hits == EXCEPTIONS
    assert not {prop for _, prop in fields if prop in ("free_cancel", "free_cancel_above_pct")}  # 1.19


def test_the_suggested_tour_dmc_never_reaches_the_agency_api() -> None:
    """AA-1438: the DMC suggested from the CIS tour-supplier link is a staff route under /booking/pricing only; no
    agency path and no agency response schema names the suggestion (the walk above refuses any supplier field)."""
    doc = json.loads(OPENAPI.read_text(encoding="utf-8"))
    paths = [p for p in doc["paths"] if "dmc-suggestion" in p]
    assert sorted(paths) == [
        "/booking/pricing/tour-dmc-suggestions",
        "/booking/pricing/tour-dmc-suggestions/confirm",
        "/booking/pricing/tour-dmc-suggestions/undo",
    ]
    assert not [p for p in doc["paths"] if p.startswith(AGENCY_PREFIX) and "suggest" in p]
    fields = _agency_response_fields()
    assert not {(s, f) for s, f in fields if "suggest" in f or s.startswith("DmcConfirm")}
