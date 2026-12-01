"""AA-1189 D2 (bk-079): the per-agency assortment with a scripted connection — the rule order (tour > country > mode),
the rules built from the in-force rows, the 409 ``not_offered`` of a quote line, the products / price parity reads of
an agency, and the staff routes (permissions, shape checks, maker-checker, superseded rows, audit).

Real SQL (in force = the approved row created last, the contract view, the tariff, quotes and holds over HTTP) is
covered by tests/integration/test_bk079_schema.py and tests/integration/test_aa1189_assortment_api.py."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.auth.staff import Staff, current_staff
from app.b2b import assortment
from app.b2b.assortment import Assortment
from app.b2b.errors import B2BError
from app.main import create_app
from app.settings import Settings
from tests.unit.fakes import ScriptedConn
from tests.unit.test_pricing_api import ScriptedDatabase

PARTNER = "7d9f8b00-0000-4000-8000-0000000d2001"
PLAN = "7d9f8b00-0000-4000-8000-0000000d2002"
RULE = "7d9f8b00-0000-4000-8000-0000000d2003"
ADMIN = Staff("11", "admin@example.com", "Admin", "admin", True, "admin")
OTHER_ADMIN = Staff("12", "admin2@example.com", "Admin Two", "admin", True, "admin")
SALES = Staff("13", "sales@example.com", "Sales", "sales", True, "reviewer")
IN_FORCE = "JOIN booking.partner_price_approvals a ON a.partner_assortment_rule_id = r.id"
COUNTRIES = "LEFT JOIN catalog.v_country c ON lower(c.name) = lower(t.country)"
PLAN_KEYS = "WHERE id = ANY($1::uuid[]) AND source_system = 'cis'"


def _rows(*rules: tuple[str, str | None, str | None, str]) -> list[dict[str, Any]]:
    return [{"scope": s, "country_code": c, "source_id": t, "effect": e} for s, c, t, e in rules]


# ── The rule ──────────────────────────────────────────────────────────────────────────────────────────────────


def test_no_rule_offers_every_tour() -> None:
    assert assortment.OPEN.restricted is False
    assert assortment.OPEN.offers("any", "VN") and assortment.OPEN.offers("any", None)


def test_tour_rule_beats_country_rule_beats_mode() -> None:
    deny_vn = Assortment(countries={"VN": "deny"}, tours={"hanoi": "allow"})
    assert deny_vn.refusal("halong", "VN") == assortment.COUNTRY_DENIED
    assert deny_vn.offers("hanoi", "VN")  # the tour rule wins
    assert deny_vn.offers("bangkok", "TH")
    # a country deny cannot be checked without a country: fail closed, unless the tour's own rule allows it
    assert deny_vn.refusal("unknown-country", None) == assortment.COUNTRY_UNKNOWN and deny_vn.offers("hanoi", None)
    assert Assortment(countries={"TH": "allow"}).offers("unknown-country", None)  # no deny: the mode decides
    assert Assortment(mode="allow_list", countries={"TH": "allow"}).refusal("x", None) == assortment.NOT_IN_ALLOW_LIST

    allow_list = Assortment(mode="allow_list", countries={"TH": "allow"}, tours={"chiangmai": "deny", "hanoi": "allow"})
    assert allow_list.offers("bangkok", "TH") and allow_list.offers("hanoi", "VN")
    assert allow_list.refusal("chiangmai", "TH") == assortment.TOUR_DENIED
    assert allow_list.refusal("halong", "VN") == assortment.NOT_IN_ALLOW_LIST
    assert allow_list.refusal("no-country", None) == assortment.NOT_IN_ALLOW_LIST
    assert allow_list.offers("bangkok", "th")  # the country code is compared upper case


def test_rules_from_rows_skip_inherit_and_keep_the_mode() -> None:
    offer = assortment.from_rows(
        _rows(
            ("mode", None, None, "allow_list"),
            ("country", "TH", None, "allow"),
            ("country", "VN", None, "inherit"),
            ("trip_plan", None, "hanoi", "deny"),
        )  # fmt: skip
    )
    assert offer == Assortment(mode="allow_list", countries={"TH": "allow"}, tours={"hanoi": "deny"})
    assert offer.rules() == {
        "mode": "allow_list",
        "restricted": True,
        "countries": [{"country_code": "TH", "effect": "allow"}],
        "tours": [{"source_system": "cis", "source_id": "hanoi", "effect": "deny"}],
    }


@pytest.mark.asyncio
async def test_require_offered_refuses_a_tour_line_outside_the_assortment() -> None:
    conn = (
        ScriptedConn()
        .on(IN_FORCE, _rows(("country", "VN", None, "deny")))
        .on(PLAN_KEYS, [{"id": PLAN, "source_id": "hanoi"}])
        .on(COUNTRIES, [{"source_id": "hanoi", "iso2": "VN"}])
    )
    lines = [("hotel", "rt:7d9f8b00-0000-4000-8000-000000000001"), ("plan", f"tp:{PLAN}")]
    with pytest.raises(B2BError) as caught:
        await assortment.require_offered(conn, PARTNER, lines)  # type: ignore[arg-type]
    err = caught.value
    assert err.error == "not_offered" and err.status_code == 409
    assert err.extra == {"tour": {"source_system": "cis", "source_id": "hanoi"}, "reason": "country_denied"}
    assert "line plan" in err.message


@pytest.mark.asyncio
async def test_require_offered_reads_nothing_more_for_an_open_agency_or_no_tour_line() -> None:
    conn = ScriptedConn()
    await assortment.require_offered(conn, PARTNER, [("plan", f"tp:{PLAN}")])  # type: ignore[arg-type]
    assert not conn.sql(PLAN_KEYS) and not conn.sql(COUNTRIES)
    restricted = ScriptedConn().on(IN_FORCE, _rows(("mode", None, None, "allow_list")))
    await assortment.require_offered(restricted, PARTNER, [("svc", "sv:x")])  # type: ignore[arg-type]
    assert not restricted.sql(IN_FORCE)  # a supply line carries no tour


@pytest.mark.asyncio
async def test_offered_keys_and_count() -> None:
    conn = ScriptedConn().on(
        COUNTRIES,
        [
            {"source_id": "hanoi", "iso2": "VN"},
            {"source_id": "bangkok", "iso2": "TH"},
            {"source_id": "x", "iso2": None},
        ],
    )
    offer = Assortment(countries={"VN": "deny"})
    keys = await assortment.offered_keys(conn, offer, ["hanoi", "bangkok", "x"])  # type: ignore[arg-type]
    assert keys == {"bangkok"}  # x has no country while VN is denied: country_unknown (fail closed)
    assert await assortment.offered_count(conn, offer) == 1  # type: ignore[arg-type]


# ── Staff routes ──────────────────────────────────────────────────────────────────────────────────────────────


def _staff_client(conn: ScriptedConn, staff: Staff) -> TestClient:
    app = create_app(Settings(database_url=None, environment="test"), ScriptedDatabase(conn))
    app.dependency_overrides[current_staff] = lambda: staff
    return TestClient(app)


def _rule_row(status: str = "pending", created_by: str = ADMIN.cis_user_id, **extra: Any) -> dict[str, Any]:
    return {
        "id": RULE, "partner_id": PARTNER, "agency_name": "Invented Egret Travel", "scope": "country",
        "country_code": "VN", "trip_plan_id": None, "source_id": None, "effect": "deny", "note": None,
        "created_at": None, "created_by": created_by, "created_by_name": "Admin", "approved_by": None,
        "approved_by_name": None, "approved_at": None, "owner_self_approved": False, "status": status, **extra,
    }  # fmt: skip


def test_assortment_writes_need_pricing_write_and_approvals_pricing_approve() -> None:
    conn = ScriptedConn()
    client = _staff_client(conn, SALES)
    body = {"partner_id": PARTNER, "scope": "country", "effect": "deny", "country_code": "VN"}
    assert client.post("/booking/pricing/partner-assortment", json=body).status_code == 403
    assert client.post(f"/booking/pricing/partner-assortment/{RULE}/approve").status_code == 403
    assert not conn.sql("INSERT INTO")


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        ({"scope": "mode", "effect": "deny"}, "invalid_rule"),
        ({"scope": "mode", "effect": "all", "country_code": "VN"}, "invalid_rule"),
        ({"scope": "country", "effect": "deny"}, "invalid_rule"),
        ({"scope": "country", "effect": "all", "country_code": "VN"}, "invalid_rule"),
        ({"scope": "trip_plan", "effect": "deny", "country_code": "VN"}, "invalid_rule"),
    ],
)
def test_rule_shape_is_checked_before_any_write(body: dict[str, Any], detail: str) -> None:
    conn = ScriptedConn()
    resp = _staff_client(conn, ADMIN).post("/booking/pricing/partner-assortment", json={"partner_id": PARTNER, **body})
    assert resp.status_code == 422 and resp.json()["detail"] == detail
    assert not conn.sql("INSERT INTO")


def test_unknown_country_is_refused() -> None:
    conn = ScriptedConn().on("SELECT agency_name FROM booking.b2b_partners", {"agency_name": "Invented Egret Travel"})
    body = {"partner_id": PARTNER, "scope": "country", "effect": "deny", "country_code": "zz"}
    resp = _staff_client(conn, ADMIN).post("/booking/pricing/partner-assortment", json=body)
    assert resp.status_code == 422 and resp.json()["detail"] == "invalid_country"
    assert conn.sql("FROM catalog.v_country WHERE iso2")[0] == ("ZZ",)


def test_create_rule_pending_and_audited() -> None:
    conn = (
        ScriptedConn()
        .on("SELECT agency_name FROM booking.b2b_partners", {"agency_name": "Invented Egret Travel"})
        .on("FROM catalog.v_country WHERE iso2", {"iso2": "VN", "name": "Vietnam"})
        .on("INSERT INTO booking.partner_assortment_rules", RULE)
        .on("FROM booking.partner_assortment_rules p JOIN booking.b2b_partners bp", _rule_row())
    )
    body = {"partner_id": PARTNER, "scope": "country", "effect": "deny", "country_code": "vn", "note": "Invented"}
    resp = _staff_client(conn, ADMIN).post("/booking/pricing/partner-assortment", json=body)
    assert resp.status_code == 201, resp.text
    row = resp.json()
    assert (row["status"], row["can_approve"], row["self_approval"]) == ("pending", False, False)
    insert = conn.sql("INSERT INTO booking.partner_assortment_rules")[0]
    assert insert == (PARTNER, "country", "VN", None, "deny", "Invented", ADMIN.cis_user_id)
    audit = conn.sql("INSERT INTO booking.audit_logs")
    assert audit and any("country VN: deny (pending approval)" in str(a) for a in audit)


def test_maker_cannot_approve_own_rule_and_a_superseded_rule_is_refused() -> None:
    approval = "FROM booking.partner_assortment_rules p LEFT JOIN booking.partner_price_approvals a"
    mine = ScriptedConn().on(approval, {"created_by": ADMIN.cis_user_id, "approval_id": None, "superseded": False})
    resp = _staff_client(mine, ADMIN).post(f"/booking/pricing/partner-assortment/{RULE}/approve")
    assert resp.status_code == 403 and resp.json()["detail"] == "own_row"
    assert not mine.sql("INSERT INTO booking.partner_price_approvals")

    old = ScriptedConn().on(approval, {"created_by": ADMIN.cis_user_id, "approval_id": None, "superseded": True})
    resp = _staff_client(old, OTHER_ADMIN).post(f"/booking/pricing/partner-assortment/{RULE}/approve")
    assert resp.status_code == 409 and resp.json()["detail"] == "superseded"

    done = ScriptedConn().on(approval, {"created_by": ADMIN.cis_user_id, "approval_id": "x", "superseded": False})
    resp = _staff_client(done, OTHER_ADMIN).post(f"/booking/pricing/partner-assortment/{RULE}/approve")
    assert resp.status_code == 409 and resp.json()["detail"] == "already_approved"


def test_a_second_person_approves() -> None:
    approval = "FROM booking.partner_assortment_rules p LEFT JOIN booking.partner_price_approvals a"
    conn = (
        ScriptedConn()
        .on(approval, {"created_by": ADMIN.cis_user_id, "approval_id": None, "superseded": False})
        .on(
            "FROM booking.partner_assortment_rules p JOIN booking.b2b_partners bp",
            _rule_row("in_force", approved_by=OTHER_ADMIN.cis_user_id),
        )
    )
    resp = _staff_client(conn, OTHER_ADMIN).post(f"/booking/pricing/partner-assortment/{RULE}/approve")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "in_force"
    assert conn.sql("INSERT INTO booking.partner_price_approvals")[0] == (RULE, OTHER_ADMIN.cis_user_id, False)


def test_preview_counts_offered_tours() -> None:
    conn = (
        ScriptedConn()
        .on("FROM booking.b2b_partners WHERE id", {"id": PARTNER, "agency_name": "Invented Egret", "status": "active"})
        .on(IN_FORCE, _rows(("country", "VN", None, "deny")))
        .on(COUNTRIES, [{"source_id": "hanoi", "iso2": "VN"}, {"source_id": "bangkok", "iso2": "TH"}])
    )
    conn.on("SELECT t.source_id, t.title FROM catalog.v_tour", [{"source_id": "hanoi", "title": "Invented Hanoi Days"}])
    body = _staff_client(conn, SALES).get(f"/booking/pricing/partner-assortment/{PARTNER}/preview").json()
    assert (body["catalog_tours"], body["offered_tours"], body["restricted"]) == (2, 1, True)
    assert body["hidden"] == [
        {"source_id": "hanoi", "country_code": "VN", "reason": "country_denied", "title": "Invented Hanoi Days"}
    ]
    [args] = conn.sql("SELECT t.source_id, t.title FROM catalog.v_tour")
    assert args[0] == ["hanoi"]  # titles of the hidden tours only


def test_preview_keeps_a_hidden_tour_without_a_catalog_title() -> None:
    conn = (
        ScriptedConn()
        .on("FROM booking.b2b_partners WHERE id", {"id": PARTNER, "agency_name": "Invented Egret", "status": "active"})
        .on(IN_FORCE, _rows(("country", "VN", None, "deny")))
        .on(COUNTRIES, [{"source_id": "hanoi", "iso2": "VN"}])
    )
    body = _staff_client(conn, SALES).get(f"/booking/pricing/partner-assortment/{PARTNER}/preview").json()
    assert body["hidden"] == [{"source_id": "hanoi", "country_code": "VN", "reason": "country_denied", "title": None}]


@pytest.mark.asyncio
async def test_refusals_list_every_off_assortment_tour_line() -> None:
    other = "7d9f8b00-0000-4000-8000-0000000d2009"
    conn = (
        ScriptedConn()
        .on(IN_FORCE, _rows(("country", "VN", None, "deny")))
        .on(PLAN_KEYS, [{"id": PLAN, "source_id": "hanoi"}, {"id": other, "source_id": "nowhere"}])
        .on(COUNTRIES, [{"source_id": "hanoi", "iso2": "VN"}, {"source_id": "nowhere", "iso2": None}])
    )
    found = await assortment.refusals(conn, PARTNER, [("a", f"tp:{PLAN}"), ("b", "sv:x"), ("c", f"tp:{other}")])  # type: ignore[arg-type]
    assert [(f["line_ref"], f["reason"]) for f in found] == [("a", "country_denied"), ("c", "country_unknown")]


@pytest.mark.asyncio
async def test_the_staff_desk_books_off_assortment_and_records_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """AA-1189 D2: the desk (AA's own sale) is not refused; the answer and the audit row say off_assortment."""
    from datetime import UTC, date, datetime
    from decimal import Decimal

    from app.b2b import desk_bookings, holds, quotes
    from app.b2b.components import LineAsk

    row_id = "7d9f8b00-0000-4000-8000-0000000d2010"
    off = [{"line_ref": "plan", "tour": {"source_system": "cis", "source_id": "hanoi"}, "reason": "country_denied"}]

    async def refusals(*_a: Any, **_k: Any) -> list[dict[str, Any]]:
        return off

    async def quote_in(*_a: Any, **_k: Any) -> quotes.StoredQuote:
        return quotes.StoredQuote({"price_hash": "h"}, "q1", Decimal("100"), Decimal("80"), Decimal("100"))

    async def place_in(*_a: Any, **_k: Any) -> dict[str, Any]:
        return {"hold_id": "h1", "expires_at": "later"}

    async def confirm_in(*_a: Any, **_k: Any) -> tuple[dict[str, Any], str]:
        return {"booking_id": "c1"}, "TC-1"

    monkeypatch.setattr(assortment, "refusals", refusals)
    monkeypatch.setattr(quotes, "quote_in", quote_in)
    monkeypatch.setattr(holds, "place_in", place_in)
    monkeypatch.setattr(holds, "confirm_in", confirm_in)

    def stored_row(*_args: Any) -> dict[str, Any]:
        return {
            "id": row_id, "status": "booked", "partner_id": PARTNER, "agency_name": "Invented Egret",
            "tenant_id": PARTNER, "agency_ref": "AG-1", "quote_id": "q1", "hold_id": "h1", "hold_expires_at": None,
            "trip_case_id": "c1", "trip_case_code": "TC-1", "currency": "USD", "total_b2b_price": Decimal("100"),
            "quoted_total": Decimal("100"), "floor_total": Decimal("80"), "override_total": None,
            "override_reason": None, "entered_by": ADMIN.cis_user_id, "entered_by_name": "Admin", "entered_at": None,
            "decided_by": None, "decided_by_name": None, "decided_at": None,
        }  # fmt: skip

    conn = (
        ScriptedConn()
        .on("WHERE d.idempotency_key = $1", None)
        .on(
            "FROM booking.b2b_partners WHERE id = $1::uuid",
            {
                "id": PARTNER,
                "tenant_id": PARTNER,
                "m2m_client_id": "c",
                "status": "active",
                "agency_name": "Invented Egret",
            },
        )  # fmt: skip
        .on("coalesce(max(proposal_version), 0) + 1", 1)
        .on("INSERT INTO booking.b2b_desk_bookings", row_id)
        .on("WHERE d.id = $1::uuid", stored_row)
    )
    ask = LineAsk("plan", f"tp:{PLAN}", date(2027, 1, 1), None, 2, 0, 0)
    out = await desk_bookings._enter(
        conn,  # type: ignore[arg-type]
        ADMIN,
        partner_id=PARTNER,
        agency_ref="AG-1",
        currency="USD",
        lines=[quotes.AskLine(ask=ask, rooms=[], departure_id=None)],
        key="k1",
        override_total=None,
        reason=None,
        now=datetime(2027, 1, 1, tzinfo=UTC),
    )
    assert out["status"] == "booked" and out["off_assortment"] == off
    audit = [a for a in conn.sql("INSERT INTO booking.audit_logs") if "b2b_desk_booking.entered" in a]
    assert audit and "off_assortment" in str(audit[0]) and "country_denied" in str(audit[0])
