"""Service vouchers of a "Book with AA" booking for the agency (AA-1075 bk-12, bk-047; contract booking.b2b.v1 1.7,
1.22).

One voucher per **confirmed supplier booking** of a confirmed B2B booking: what the agency's client shows at the
place of service on the day. Generated from the stored data, never uploaded (B2B cases take no document, DM-6.8):

- the service (the supplier booking's description), the date and local time, the pick-up and drop-off points and the
  voucher note (``supplier_bookings`` bk-047 columns, kept on the Suppliers tab of the case);
- **the place of service only** (AA-1355, root ADR 0024 decision 13, data standards DM-6.11, contract 1.22): for a
  hotel night its hotel's name and address (``place``), and the venue's confirmation number when the DMC passed one
  on (``hotel_confirmation_ref``, bk-069), else the supplier's confirmation ref. Never the DMC company, its net, its
  contract terms, its contact or its notes (1.7 printed the supplier's company name; 1.22 stops it). The support
  contact and the main reference are AA's: the booking reference and AA's 24-hour operations desk;
- the agency line it covers (a booking of a sold tour component, AA-1149, names its tour line);
- the travellers of the agency line it covers by age band (what was sold less partial cancellations), else the case;
- AA's 24-hour operations desk (setting ``b2b_ops_contact`` ``{"label": …}``, a company line AA publishes; no line
  when it is empty).

**When the agency gets them** (ADR 0024 decision 13, AA-1363 scope 1: "vouchers only when the agency has paid in
full and every line is confirmed"; ``release``): the booking is confirmed and not cancelled, the agency paid it in full
(its settlement invoice lines of the booking are ``paid``: a full line, or the deposit and the balance lines, the rule
of the supplier payout gate, :func:`app.ops.payout_gate.agency_paid`), nothing keeps the case from being ready
(``suppliers``: AA-1363, bk-094 ``v_trip_case_supply_blockers``: no agency line on the desk, no part-less tour line
without a confirmed booking, no waiting supplier booking, no item or component without one), and the first service
day is at most ``b2b_voucher_release_days_before`` days away (Pricing > Policy, seeded 7 by bk-090; ops time zone).
Until then the agency route answers no voucher and ``release`` says what it waits for (``payment``, ``suppliers``,
``date``, ``cancelled``) and from which day the date allows it.
Staff (the B2B desk) always preview the vouchers of a confirmed booking with the same ``release``, so they can check
them before the agency can download them; the staff download (the file staff send the agency) is refused 409
``voucher_unpaid`` / ``voucher_lines_open`` while the booking is unpaid or a line is open (AA-1363 scope 1,
:func:`refusal`). While it is refused, the preview cannot stand in for a voucher (:func:`not_valid`): every voucher
loses its confirmation number and every printed page says ``PREVIEW - NOT VALID``. The agency route keeps contract
1.22: no voucher and ``release.waiting_for``, never a 409.

**No traveller names and no prices.** The agency's CRM prints its lead traveller's name on its own copy (CRM-side
merge). A cancelled booking has no valid voucher (the list is empty). JSON (the contract ``BookingVouchers``) or
``format=html``: one self-contained printable file, one voucher per page (inline CSS, no script, every value escaped,
CSP ``default-src 'none'``), downloaded as an attachment. Agency route ``GET /booking/b2b/v1/bookings/{id}/vouchers``
(scope ``read``, its own bookings), staff route ``GET /booking/b2b-desk/bookings/{ref}/vouchers`` (``b2b_desk.read``).
"""

from __future__ import annotations

import html
import json
from datetime import date, datetime, timedelta
from typing import Any

import asyncpg
from fastapi.responses import HTMLResponse

from app.b2b import confirmation
from app.ops import lifecycle, payout_gate
from app.pricing import policy_values

SETTING = "b2b_ops_contact"
RELEASE_DAYS = "b2b_voucher_release_days_before"  # Pricing > Policy (bk-090, ADR 0024 decision 13)
# Why the agency has no voucher yet, in the order the release block lists them.
WAITING = ("cancelled", "payment", "suppliers", "date")
# The place of service (ADR 0024 decision 13): a hotel night names its hotel and address; never the supplier (DMC).
VOUCHERS_SQL = """
SELECT sb.code, coalesce(sb.b2b_line_ref, ql.line_ref) AS line_ref, sb.item_description, sb.service_date,
       sb.service_time, sb.pickup_point, sb.dropoff_point, sb.voucher_note,
       coalesce(nullif(btrim(sb.hotel_confirmation_ref), ''), sb.confirmation_ref) AS confirmation_ref, sb.pax,
       h.name AS place_name, h.address AS place_address
FROM booking.supplier_bookings sb
LEFT JOIN booking.hotel_room_types rt ON rt.id = sb.hotel_room_type_id
LEFT JOIN booking.hotels h ON h.id = rt.hotel_id
LEFT JOIN booking.trip_case_version_itinerary it ON it.id = sb.version_item_id
LEFT JOIN booking.b2b_quote_line_parts qp ON qp.id = sb.quote_part_id
LEFT JOIN booking.b2b_quote_lines ql ON ql.quote_id = $2::uuid AND ql.line_no = coalesce(it.position, qp.line_no)
WHERE sb.trip_case_id = $1::uuid AND sb.status = 'confirmed'
ORDER BY sb.service_date NULLS LAST, sb.service_time NULLS LAST, sb.code
"""
# AA-1363 (bk-094): how many things still keep the case from being ready (an agency line on the desk, a part-less tour
# line without a confirmed booking, a waiting supplier booking, an item or tour component with no booking: every line
# confirmed, booking.v_trip_case_supply_blockers), and the first service day of its live supplier bookings.
SUPPLY_SQL = """
SELECT (SELECT count(*) FROM booking.v_trip_case_supply_blockers x WHERE x.trip_case_id = $1::uuid) AS open,
       (SELECT min(sb.service_date) FROM booking.supplier_bookings sb
         WHERE sb.trip_case_id = $1::uuid AND sb.status IN ('pending', 'requested', 'confirmed')) AS first_service
"""
# AA-1363 scope 1: the staff download of the vouchers (the file staff send the agency) is refused while the agency has
# not paid in full or a line is open, in this order (409 code); the preview (``preview=true``) always answers, marked
# not valid and without confirmation numbers while a refusal holds (:func:`not_valid`).
REFUSALS = (
    ("payment", "voucher_unpaid", "the agency has not paid this booking in full"),
    ("suppliers", "voucher_lines_open", "a line or a supplier booking of this booking is not confirmed yet"),
)


async def ops_contact(conn: asyncpg.Connection) -> dict[str, str] | None:
    """The ``b2b_ops_contact`` setting as ``{label}``; None when it is empty."""
    raw = await conn.fetchval("SELECT value FROM booking.settings WHERE key = $1", SETTING)
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    label = " ".join(str(data.get("label") or "").split())[:200]
    return {"label": label} if label else None


def release_state(
    *,
    cancelled: bool,
    paid: bool,
    open_lines: int,
    first_service: date | None,
    today: date,
    days_before: int,
) -> dict[str, Any]:
    """Whether the agency gets its vouchers (pure): ``status`` ``issued`` | ``waiting``, ``waiting_for`` (codes of
    :data:`WAITING`), ``from_date`` (the first service day less ``days_before``; null without a service day) and
    ``days_before``."""
    from_date = first_service - timedelta(days=days_before) if first_service is not None else None
    waiting = {
        "cancelled": cancelled,
        "payment": not paid,
        "suppliers": open_lines > 0,
        "date": from_date is None or today < from_date,
    }
    reasons = [code for code in WAITING if waiting[code]]
    return {
        "status": "waiting" if reasons else "issued",
        "waiting_for": reasons,
        "from_date": from_date,
        "days_before": days_before,
    }


async def paid_in_full(conn: asyncpg.Connection, hold_id: str | None) -> bool:
    """The agency paid the booking in full: a ``full`` line, or its ``deposit`` and ``balance`` lines, of its
    settlement invoices are paid (approved payments; the rule of the supplier payout gate)."""
    if not hold_id:
        return False
    rows = await conn.fetch(payout_gate.AGENCY_LINES_SQL, [hold_id])
    roles = (r["line_role"] for r in rows if r["status"] == "paid" and r["line_role"] in payout_gate.KINDS)
    return payout_gate.agency_paid(roles, "balance")


async def release(conn: asyncpg.Connection, doc: dict[str, Any]) -> dict[str, Any]:
    """The release block of one booking (see the module docstring); :class:`policy_values.PolicyUnavailable` when the
    release days have no approved value (the routes answer 503)."""
    tz = await lifecycle.ops_timezone(conn)
    today = await lifecycle.ops_today(conn, tz)
    days = (await policy_values.require(conn, today, RELEASE_DAYS)).integer(RELEASE_DAYS)
    supply = await conn.fetchrow(SUPPLY_SQL, doc["booking_id"])
    first = (supply["first_service"] if supply else None) or doc.get("start_date")
    return release_state(
        cancelled=doc["status"] != "confirmed",
        paid=await paid_in_full(conn, doc.get("hold_id")),
        open_lines=int(supply["open"] or 0) if supply else 0,
        first_service=first,
        today=today,
        days_before=days,
    )


def _place(r: Any) -> dict[str, Any] | None:
    name = " ".join(str(r["place_name"] or "").split())[:200]
    if not name:
        return None
    address = " ".join(str(r["place_address"] or "").split())[:300]
    return {"name": name, "address": address or None}


async def load(
    conn: asyncpg.Connection, ref: str, *, partner_id: str | None, now: datetime, staff: bool = False
) -> dict[str, Any] | None:
    """The vouchers of one confirmed B2B booking (``ref`` = booking id, or for staff also the case code), or None.

    The agency (``staff`` false) gets the vouchers only once ``release`` says ``issued``; staff always see them."""
    doc = await confirmation.load(conn, ref, partner_id=partner_id, now=now)
    if doc is None:
        return None
    pax_by_line = {line["line_ref"]: line["pax"] for line in doc["lines"]}
    state = await release(conn, doc)
    vouchers: list[dict[str, Any]] = []
    if doc["status"] == "confirmed" and (staff or state["status"] == "issued"):
        quote_id = await conn.fetchval(
            "SELECT quote_id::text FROM booking.b2b_holds WHERE id = $1::uuid", doc["hold_id"]
        )
        for r in await conn.fetch(VOUCHERS_SQL, doc["booking_id"], quote_id):
            vouchers.append(
                {
                    "voucher_no": r["code"],
                    "line_ref": r["line_ref"],
                    "service": " ".join(str(r["item_description"]).split())[:500],
                    "service_date": r["service_date"],
                    "service_time": r["service_time"].strftime("%H:%M") if r["service_time"] else None,
                    "pickup_point": r["pickup_point"],
                    "dropoff_point": r["dropoff_point"],
                    "place": _place(r),
                    "confirmation_ref": r["confirmation_ref"],
                    "travellers": dict(pax_by_line.get(r["line_ref"]) or doc["travellers"]),
                    "note": r["voucher_note"],
                }
            )
    return {
        "booking_id": doc["booking_id"],
        "trip_case_code": doc["trip_case_code"],
        "proposal_ref": doc["proposal_ref"],
        "status": doc["status"],
        "issued_at": now,
        "start_date": doc["start_date"],
        "end_date": doc["end_date"],
        "ops_contact": await ops_contact(conn),
        "release": state,
        "vouchers": vouchers,
        "_agency_name": doc.get("_agency_name"),
        "_issuer": doc.get("issuer"),
        "_staff": staff,
    }


def refusal(state: dict[str, Any]) -> tuple[str, str] | None:
    """(409 code, message) that refuses the staff download of vouchers in this release state, or None (AA-1363)."""
    waiting = set(state.get("waiting_for") or ())
    return next(((code, text) for reason, code, text in REFUSALS if reason in waiting), None)


NOT_VALID = "PREVIEW - NOT VALID"


def not_valid(doc: dict[str, Any]) -> dict[str, Any]:
    """The staff preview of vouchers whose download is refused (AA-1363 scope 1): a copy in which no voucher can be used
    at the place of service. Every voucher loses its confirmation number and is marked ``not_valid`` (JSON); the HTML
    prints :data:`NOT_VALID` on every voucher page, not only above the first."""
    return {
        **doc,
        "not_valid": True,
        "vouchers": [{**v, "confirmation_ref": None, "not_valid": True} for v in doc["vouchers"]],
    }


def public(doc: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in doc.items() if not k.startswith("_")}


VOUCHER_STYLE = (
    confirmation.STYLE
    + """
.voucher{page-break-after:always;border:1px solid #d1d9e0;border-radius:8px;padding:20px;margin-bottom:24px}
.voucher:last-child{page-break-after:auto}.no{font-family:monospace;font-size:15px}
.notice{border:1px solid #d4a72c;background:#fff8c5;border-radius:8px;padding:10px 14px;margin-bottom:16px}
.void{position:relative;border:2px dashed #cf222e}
.void::after{content:"PREVIEW - NOT VALID";position:absolute;top:45%;left:0;right:0;text-align:center;
transform:rotate(-18deg);font-size:44px;font-weight:700;color:rgba(207,34,46,.22);pointer-events:none}
.stamp{color:#cf222e;font-weight:700;letter-spacing:.04em;margin:0 0 8px}
"""
)


WAITING_TEXT = {
    "cancelled": "the booking is cancelled",
    "payment": "the booking is not paid in full yet",
    "suppliers": "a service is not confirmed by its supplier yet",
    "date": "it is not yet close enough to departure",
}


def notice(doc: dict[str, Any]) -> str:
    """The line above the vouchers while they are not issued (escaped): to the agency, when they come; to staff, that
    the agency cannot download them yet."""
    state = doc.get("release") or {}
    if state.get("status") != "waiting":
        return ""
    why = "; ".join(WAITING_TEXT[c] for c in state.get("waiting_for", []) if c in WAITING_TEXT)
    when = state.get("from_date")
    days = state.get("days_before")
    lead = "Preview: not yet issued to the agency" if doc.get("_staff") else "The vouchers are not issued yet"
    tail = (
        f" Vouchers are issued once the booking is paid in full, every service is confirmed and from "
        f"{confirmation._day(when)} ({days} days before the first service)."
        if when is not None
        else " Vouchers are issued once the booking is paid in full and every service is confirmed, close to departure."
    )
    return f'<p class="notice"><strong>{html.escape(lead)}:</strong> {html.escape(why)}.{html.escape(tail)}</p>'


def render_html(doc: dict[str, Any]) -> str:
    """One page per voucher (inline CSS, no script). Every value is escaped."""
    e = html.escape
    contact = doc["ops_contact"]
    contact_text = contact["label"] if contact else ""
    void = bool(doc.get("not_valid"))
    stamp = (
        f'<p class="stamp">{e(NOT_VALID)}: not issued to the agency; the confirmation number is withheld.</p>'
        if void
        else ""
    )
    pages = []
    for v in doc["vouchers"]:
        place = v.get("place") or {}
        facts = [
            ("Booking reference", doc["trip_case_code"]),
            ("Service", v["service"]),
            ("Date", confirmation._day(v["service_date"])),
            ("Time", v["service_time"] or "-"),
            ("Pick-up", v["pickup_point"] or "-"),
            ("Drop-off", v["dropoff_point"] or "-"),
            ("Travellers", confirmation._travellers(v["travellers"])),
            *([("Place", place["name"])] if place.get("name") else []),
            *([("Address", place["address"])] if place.get("address") else []),
            ("Confirmation number", "Withheld until issued" if void else v["confirmation_ref"] or "-"),
            ("Agency reference", doc["proposal_ref"]),
        ]
        if contact_text:
            facts.append(("AA operations (24 h)", contact_text))
        rows = "".join(f"<dt>{e(k)}</dt><dd>{e(str(val))}</dd>" for k, val in facts)
        note = f"<p><strong>Note:</strong> {e(v['note'])}</p>" if v["note"] else ""
        pages.append(
            f'<section class="voucher{" void" if void else ""}">{stamp}'
            f'<p class="muted">{e(doc.get("_issuer") or "")}</p>'
            f'<h1>Service voucher <span class="no">{e(v["voucher_no"])}</span></h1>'
            f"<dl>{rows}</dl>{note}"
            '<p class="muted">Lead traveller: ______________________ (filled in by the agency)</p>'
            "</section>"
        )
    waiting = notice(doc)
    empty = "" if waiting else '<p class="muted">No voucher: no service is confirmed by a supplier yet.</p>'
    body = waiting + ("".join(pages) if pages else empty)
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>Vouchers {e(doc['trip_case_code'])}</title><style>{VOUCHER_STYLE}</style></head><body>"
        f"{body}"
        "<footer><p>Traveller names are held by the agency and are not part of this voucher. Prices are not shown."
        '</p><p class="noprint">To keep a PDF, print this page and choose "Save as PDF".</p></footer>'
        "</body></html>"
    )


def html_response(doc: dict[str, Any]) -> HTMLResponse:
    safe = "".join(ch for ch in doc["trip_case_code"] if ch.isalnum() or ch in "-_") or "booking"
    return HTMLResponse(
        render_html(doc),
        headers={
            "Content-Disposition": f'attachment; filename="vouchers-{safe}.html"',
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
            "Cache-Control": "no-store",
        },
    )
