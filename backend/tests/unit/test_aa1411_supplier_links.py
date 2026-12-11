"""AA-1411 (bk-096): the DMC's answer link, without a database (:mod:`app.b2b.supplier_request_links`, the public routes
of :mod:`app.routers.supplier_links`, the link in the e-mails and the answer hours of :mod:`app.terms.price_hold`).

- a token is 43 URL-safe characters, stored only as its SHA-256, and opens one request;
- the page states: open / answered take an answer; locked (booked), closed, expired, unknown, off, busy do not;
- an answer carries the version the page showed: a stale page writes nothing; a saved one goes through the desk's own
  :func:`app.b2b.supplier_requests.answer_locked` with actor ``supplier:link``;
- a new price asks for the DMC's price hold when the contract states none; the hold then counts from the answer;
- the switch off (or no value): no link in the e-mail, every page says to reply;
- the rate window per link found this minute, and one shared window counted BEFORE the lookup for every other token
  (a flood of made-up tokens is cut off without a database read and never fills the window map);
- a declined request whose case moved on is closed; a new price through the link is above 0.

All names are invented."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.auth.staff import get_pool
from app.b2b import supplier_answer_change as change
from app.b2b import supplier_request_links as links
from app.b2b import supplier_request_mail as srm
from app.b2b import supplier_requests as sr
from app.errors import Conflict, Invalid
from app.main import create_app
from app.routers import supplier_links as route
from app.settings import Settings
from app.terms import price_hold
from tests.unit.fakes import POLICY_FRAGMENT, ScriptedConn, policy_rows

NOW = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)
REQ = "00000000-0000-4000-8000-000000014110"
TOKEN = "A" * 43
FIND = "FROM booking.supplier_requests r JOIN booking.suppliers s"
LINK = "FROM booking.supplier_request_links l"
CHANGE = "AS passed_on"
ITEMS = "SELECT DISTINCT ON (i.item_no)"
NOT_STATED = {"contract_id": None, "rules": {"price_hold_hours": {"value": None, "source": "not_stated"}}}
STATED = {"contract_id": "c-1", "rules": {"price_hold_hours": {"value": 36, "source": "contract"}}}


@pytest.fixture(autouse=True)
def _fresh_windows() -> None:
    links.LIMITER.clear()


def _row(status: str = "open", **extra: Any) -> dict[str, Any]:
    answered = status != "open"
    return {"id": REQ, "code": "SR-014110", "status": status, "supplier_name": "Invented Kestrel Lodge",
            "reminder_count": 0, "due_at": NOW + timedelta(hours=20),
            "answered_at": NOW - timedelta(hours=1) if answered else None,
            "answered_by": "supplier:link" if answered else None,
            "supplier_ref": "KL-1" if status.startswith("confirmed") else None,
            "new_net_amount": Decimal("410.00") if status == "confirmed_new_net" else None,
            "new_net_currency": "USD" if status == "confirmed_new_net" else None,
            "decline_code": "sold_out" if status == "declined" else None,
            "answer_price_hold_hours": None, "answer_note": None, **extra}  # fmt: skip


def _link(expires: datetime = NOW + timedelta(days=14), basis: Any = NOT_STATED, country: str = "TH") -> dict[str, Any]:
    return {"link_id": "l-1", "request_id": REQ, "expires_at": expires, "opened_at": None, "country_code": country,
            "terms_basis": basis}  # fmt: skip


def _conn(row: dict[str, Any] | None = None, link: dict[str, Any] | None = None, *, booked: bool = False,
          passed_on: bool = False, moved_on: bool = False) -> ScriptedConn:  # fmt: skip
    conn = ScriptedConn()
    conn.on(ITEMS, [{"description": "Invented Kestrel Lodge - Deluxe: 2 rooms, 3 nights from 10 Mar 2027",
                     "service_date": date(2027, 3, 10), "nights": 3, "quantity": 2, "pax": 4,
                     "net_amount": Decimal("400.00"), "net_currency": "USD", "quote_id": "q1", "line_ref": "L1",
                     "item_no": 1}])  # fmt: skip
    conn.on(CHANGE, {"booked": booked, "passed_on": passed_on, "moved_on": moved_on})
    conn.on("FROM booking.settings WHERE key", '"Asia/Bangkok"')
    if row is not None:
        conn.on(FIND, row)
    if link is not None:
        conn.on(LINK, link)
    return conn


# ── tokens ───────────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_token_is_random_url_safe_and_stored_only_as_its_hash() -> None:
    one, two = links.new_token(), links.new_token()
    assert one != two and links.well_formed(one) and len(one) == 43
    assert links.token_hash(one) != one and len(links.token_hash(one)) == 64
    assert not links.well_formed("short") and not links.well_formed("A" * 42 + "!")
    assert links.link_url("https://booking.example.test/", one) == f"https://booking.example.test/supplier-answer/{one}"


@pytest.mark.asyncio
async def test_issue_stores_the_hash_with_the_valid_days_and_nothing_when_off() -> None:
    conn = ScriptedConn()
    token = await links.issue(conn, REQ, 2, NOW)
    (args,) = conn.sql("INSERT INTO booking.supplier_request_links")
    assert args == (REQ, 2, links.token_hash(token), NOW, NOW + timedelta(days=14))
    off = ScriptedConn().on(POLICY_FRAGMENT, lambda *_: policy_rows(supplier_request_link_answers="false"))
    assert await links.issue(off, REQ, 0, NOW) is None
    assert off.sql("INSERT INTO booking.supplier_request_links") == []


# ── pure parts ───────────────────────────────────────────────────────────────────────────────────────────────────


def test_language_follows_the_supplier_country() -> None:
    assert [links.language(c) for c in ("VN", "vn ", "TH", None)] == ["vi", "vi", "en", "en"]


def test_net_total_needs_one_currency_and_every_net() -> None:
    a = {"net_amount": Decimal("100.50"), "net_currency": "USD"}
    assert links.net_total([a, a]) == ("201.00", "USD")
    assert links.net_total([a, {"net_amount": Decimal(1), "net_currency": "THB"}]) == (None, None)
    assert links.net_total([a, {"net_amount": None, "net_currency": None}]) == (None, None)
    assert links.net_total([]) == (None, None)


@pytest.mark.parametrize(
    ("status", "expires_in", "booked", "moved_on", "state"),
    [
        ("open", 1, False, False, "open"),
        ("confirmed", 1, False, False, "answered"),
        ("declined", 1, False, False, "answered"),
        ("declined", 1, False, True, "closed"),
        ("confirmed_new_net", 1, True, False, "locked"),
        ("cancelled", 1, False, False, "closed"),
        ("open", -1, False, False, "expired"),
    ],
)
def test_page_states(status: str, expires_in: int, booked: bool, moved_on: bool, state: str) -> None:
    link = _link(NOW + timedelta(days=expires_in))
    assert links.state_of(_row(status), link, NOW, booked, moved_on) == state


def test_the_answer_shown_says_who_gave_it() -> None:
    assert links.answer_out(_row("open")) is None
    assert links.answer_out(_row("declined"))["via"] == "link"
    desk = links.answer_out(_row("confirmed_new_net", answered_by="staff-9"))
    assert desk["via"] == "desk" and desk["new_net_amount"] == "410.00"


def test_the_link_page_never_shows_a_note_the_desk_wrote() -> None:
    desk_row = _row("confirmed", answered_by="staff-9") | {"answer_note": "Internal: phoned the owner"}
    assert links.answer_out(desk_row, public=True)["note"] is None
    assert links.answer_out(desk_row)["note"] == "Internal: phoned the owner"
    link_row = _row("confirmed") | {"answer_note": "Peak week"}
    assert links.answer_out(link_row, public=True)["note"] == "Peak week"


def test_the_page_choice_maps_to_the_desk_outcomes() -> None:
    assert links._choice({"choice": "confirm"}) == ("confirmed", {"note": None})
    assert links._choice({"choice": "decline"})[1]["decline_code"] == "supplier_unavailable"
    outcome, args = links._choice({"choice": "new_price", "new_net_amount": Decimal(5), "new_net_currency": "THB",
                                   "price_hold_hours": 48, "note": "Low season"})  # fmt: skip
    assert outcome == "confirmed_new_net" and args["price_hold_hours"] == 48 and args["currency"] == "THB"
    for bad in ({"choice": "maybe"}, {"choice": "decline", "decline_reason": "late"}):
        with pytest.raises(Invalid):
            links._choice(bad)


def test_answer_extras_bound_the_hold_and_the_note() -> None:
    assert change.answer_extras("confirmed_new_net", 48, "  ok ") == (48, "ok")
    assert change.answer_extras("confirmed", 48, "") == (None, None)  # a hold only goes with a new net
    for args in (("confirmed_new_net", 0, None), ("confirmed_new_net", 721, None), ("declined", None, "x" * 501)):
        with pytest.raises(Invalid):
            change.answer_extras(*args)


def test_a_price_hold_given_with_the_answer_counts_when_the_contract_states_none() -> None:
    given = price_hold.dmc_hold("r1", NOT_STATED, NOW, (1,), answered_hours=24)
    assert (given.hours, given.source, given.until(NOW)) == (24, price_hold.ANSWER_SOURCE, NOW + timedelta(hours=24))
    contract = price_hold.dmc_hold("r1", STATED, NOW, (1,), answered_hours=24)
    assert (contract.hours, contract.source) == (36, "contract")
    assert price_hold.dmc_hold("r1", NOT_STATED, NOW).hours is None


# ── the page ─────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_page_shows_what_is_asked_and_notes_the_first_open() -> None:
    conn = _conn(_row(), _link(country="VN"))
    page = await links.view(conn, TOKEN, NOW)
    assert page["state"] == "open" and page["language"] == "vi" and page["version"] == ""
    assert page["needs_price_hold"] is True and page["can_confirm_as_asked"] is True
    assert page["currencies"] == ["USD"]  # the request's own currency first, then the enabled ones (USD here)
    request = page["request"]
    assert request["code"] == "SR-014110" and request["net_total"] == "400.00" and request["time_zone"]
    assert set(request["items"][0]) == {"description", "service_date", "nights", "quantity", "pax", "net_amount",
                                        "net_currency"}  # fmt: skip
    assert conn.sql("SET opened_at = $2") == [("l-1", NOW)]
    assert conn.sql(LINK)[0] == (links.token_hash(TOKEN),)


@pytest.mark.asyncio
async def test_closed_and_expired_pages_say_little() -> None:
    page = await links.view(_conn(_row("cancelled"), _link()), TOKEN, NOW)
    assert page["state"] == "closed" and page["request"] == {"code": "SR-014110",
                                                               "supplier_name": "Invented Kestrel Lodge"}  # fmt: skip
    expired = await links.view(_conn(_row(), _link(NOW - timedelta(minutes=1))), TOKEN, NOW)
    assert expired["state"] == "expired" and "items" not in expired["request"]


@pytest.mark.asyncio
async def test_unknown_off_and_busy() -> None:
    assert (await links.view(_conn(), TOKEN, NOW))["state"] == "unknown"
    assert (await links.view(_conn(), "not-a-token", NOW))["state"] == "unknown"
    off = _conn(_row(), _link()).on(POLICY_FRAGMENT, lambda *_: policy_rows(supplier_request_link_answers="false"))
    assert (await links.view(off, TOKEN, NOW))["state"] == "off"
    missing = _conn(_row(), _link()).on(POLICY_FRAGMENT, [])
    assert (await links.view(missing, TOKEN, NOW))["state"] == "off"  # no value in force: fail closed
    links.LIMITER.clear()
    states = [(await links.view(_conn(_row(), _link()), TOKEN, NOW))["state"] for _ in range(21)]
    assert states[:20] == ["open"] * 20 and states[20] == "busy"


@pytest.mark.asyncio
async def test_unknown_links_share_one_window() -> None:
    states = [(await links.view(_conn(), links.new_token(), NOW))["state"] for _ in range(21)]
    assert states.count("unknown") == 20 and states[-1] == "busy"


@pytest.mark.asyncio
async def test_a_flood_of_made_up_tokens_is_cut_off_before_the_database() -> None:
    for _ in range(20):
        await links.view(_conn(), links.new_token(), NOW)
    assert len(links.LIMITER._counts) == 1  # made-up tokens never get a key of their own (nothing to fill or flush)
    flood = _conn(_row(), _link())
    for token in (links.new_token(), "not-a-token", TOKEN):  # a real token new this minute waits too
        assert (await links.view(flood, token, NOW))["state"] == "busy"
    assert flood.sql(LINK) == []  # refused before any lookup


@pytest.mark.asyncio
async def test_a_link_found_this_minute_keeps_its_own_window_during_a_flood() -> None:
    assert (await links.view(_conn(_row(), _link()), TOKEN, NOW))["state"] == "open"
    for _ in range(25):
        await links.view(_conn(), links.new_token(), NOW)
    assert (await links.view(_conn(_row(), _link()), TOKEN, NOW))["state"] == "open"


@pytest.mark.asyncio
async def test_a_declined_request_whose_case_moved_on_is_closed() -> None:
    page = await links.view(_conn(_row("declined"), _link(), moved_on=True), TOKEN, NOW)
    assert page["state"] == "closed" and "items" not in page["request"]
    body = {"choice": "confirm", "version": links.version_of(_row("declined"))}
    conn = _conn(_row("declined"), _link(), moved_on=True)
    after = await links.answer(conn, TOKEN, body, NOW)
    assert after["state"] == "closed" and conn.sql("SET status = $2") == []


@pytest.mark.asyncio
async def test_a_newer_live_request_turns_the_change_into_a_friendly_conflict() -> None:
    conn = _conn(_row("declined")).on(
        "SET status = $2, answered_at = now()", asyncpg.UniqueViolationError("supplier_requests_live_uq")
    )
    with pytest.raises(Conflict) as exc:
        await sr.answer_locked(conn, _row("declined"), actor_ref=sr.LINK_ACTOR, outcome="confirmed",
                               supplier_ref="SR-014110")  # fmt: skip
    assert exc.value.code == change.MOVED_ON and conn.sql("INSERT INTO booking.audit_logs") == []


def test_a_new_price_through_the_link_is_above_zero() -> None:
    for amount in (Decimal(0), Decimal("-1")):
        with pytest.raises(Invalid):
            links._choice({"choice": "new_price", "new_net_amount": amount, "new_net_currency": "USD"})


@pytest.mark.asyncio
async def test_a_new_net_already_passed_on_cannot_go_back_to_as_asked() -> None:
    page = await links.view(_conn(_row("confirmed_new_net"), _link(), passed_on=True), TOKEN, NOW)
    assert page["state"] == "answered" and page["can_confirm_as_asked"] is False


# ── answers ──────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_an_answer_takes_the_desk_path_as_supplier_link(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    async def answer_locked(conn: Any, row: Any, **kw: Any) -> dict[str, Any]:
        seen.append(kw)
        return {}

    monkeypatch.setattr(sr, "answer_locked", answer_locked)
    conn = _conn(_row(), _link(NOW + timedelta(days=2), STATED))
    page = await links.answer(conn, TOKEN, {"choice": "confirm", "version": ""}, NOW)
    assert page["result"] == "saved"
    assert seen == [{"actor_ref": "supplier:link", "outcome": "confirmed", "supplier_ref": "SR-014110", "note": None}]
    assert conn.sql("SET answer_count = answer_count + 1") == [("l-1", NOW)]
    (notice,) = conn.sql("INSERT INTO booking.notifications")
    assert "supplier_request.link_answer" in notice


@pytest.mark.asyncio
async def test_a_stale_page_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    async def answer_locked(*_: Any, **__: Any) -> dict[str, Any]:
        raise AssertionError("never called")

    monkeypatch.setattr(sr, "answer_locked", answer_locked)
    conn = _conn(_row("confirmed"), _link())
    page = await links.answer(conn, TOKEN, {"choice": "decline", "version": ""}, NOW)
    assert page["result"] == "stale" and page["answer"]["outcome"] == "confirmed"
    assert conn.sql("SET answer_count") == []
    closed = await links.answer(_conn(_row("cancelled"), _link()), TOKEN, {"choice": "confirm"}, NOW)
    assert closed["state"] == "closed" and closed["result"] is None


@pytest.mark.asyncio
async def test_a_new_price_asks_for_the_hold_when_the_contract_states_none() -> None:
    body = {"choice": "new_price", "new_net_amount": Decimal("420"), "new_net_currency": "USD", "version": ""}
    with pytest.raises(Invalid) as exc:
        await links.answer(_conn(_row(), _link()), TOKEN, body, NOW)
    assert exc.value.code == "price_hold_needed"


@pytest.mark.asyncio
async def test_a_refused_change_shows_the_page_with_its_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    async def answer_locked(*_: Any, **__: Any) -> dict[str, Any]:
        raise Conflict("new_net_passed_on", "already with the agency")

    monkeypatch.setattr(sr, "answer_locked", answer_locked)
    row = _row("confirmed_new_net")
    page = await links.answer(_conn(row, _link()), TOKEN, {"choice": "confirm", "version": links.version_of(row)}, NOW)
    assert page["result"] == "new_net_passed_on"


@pytest.mark.asyncio
async def test_the_desk_path_records_the_link_actor_and_the_answer_it_replaces() -> None:
    conn = _conn(_row("declined"))
    out = await sr.answer_locked(conn, _row("declined"), actor_ref=sr.LINK_ACTOR, outcome="confirmed_new_net",
                                 supplier_ref="SR-014110", new_net=Decimal("405"), currency="usd",
                                 price_hold_hours=48, note="Rooms freed up")  # fmt: skip
    assert out["status"] == "confirmed_new_net"
    (args,) = conn.sql("SET status = $2, answered_at = now()")
    assert args == (REQ, "confirmed_new_net", "supplier:link", "SR-014110", Decimal("405.00"), "USD", None, 48,
                    "Rooms freed up")  # fmt: skip
    (audit,) = conn.sql("INSERT INTO booking.audit_logs")
    assert audit[0] == "system" and "supplier:link" in audit and "supplier_request.confirmed_new_net" in audit
    assert '"status": "declined"' in str(audit) and '"via": "link"' in str(audit)


# ── the e-mail ───────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_email_carries_the_link_and_still_the_reply_way() -> None:
    url = "https://booking.example.test/supplier-answer/" + TOKEN
    view = srm.mail_view("SR-014110", "1 Mar 2027 09:00 (UTC)", ["Invented item"], 1, url)
    text, html = srm.render_text(view), srm.render_html(view)
    assert url in text and url in html and "Or reply to this e-mail quoting SR-014110" in text
    plain = srm.mail_view("SR-014110", "1 Mar 2027 09:00 (UTC)", ["Invented item"], 0)
    assert "supplier-answer" not in srm.render_text(plain) and "Please reply" in srm.render_text(plain)


# ── the routes ───────────────────────────────────────────────────────────────────────────────────────────────────


def test_routes_need_the_header_and_pass_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, Any]] = []
    page = links._bare("unknown")

    async def view(pool: Any, token: str) -> dict[str, Any]:
        calls.append(("view", token))
        return page

    async def answer(pool: Any, token: str, body: dict[str, Any]) -> dict[str, Any]:
        calls.append(("answer", body["choice"]))
        return {**page, "result": "saved"}

    monkeypatch.setattr(route.links, "view", view)
    monkeypatch.setattr(route.links, "answer", answer)
    app = create_app(Settings(database_url=None, environment="test"))
    app.dependency_overrides[get_pool] = lambda: ScriptedConn()
    with TestClient(app) as client:
        assert client.get("/booking/supplier-link/v1").status_code == 422
        got = client.get("/booking/supplier-link/v1", headers={"X-Supplier-Link": TOKEN})
        assert got.status_code == 200 and got.json()["state"] == "unknown"
        posted = client.post("/booking/supplier-link/v1/answer", headers={"X-Supplier-Link": TOKEN},
                             json={"choice": "confirm", "version": ""})  # fmt: skip
        assert posted.json()["result"] == "saved"
        bad = client.post("/booking/supplier-link/v1/answer", headers={"X-Supplier-Link": TOKEN},
                          json={"choice": "new_price", "price_hold_hours": 0})  # fmt: skip
        assert bad.status_code == 422
        zero = client.post("/booking/supplier-link/v1/answer", headers={"X-Supplier-Link": TOKEN},
                           json={"choice": "new_price", "new_net_amount": "0", "new_net_currency": "USD"})  # fmt: skip
        assert zero.status_code == 422
    assert calls == [("view", TOKEN), ("answer", "confirm")]
