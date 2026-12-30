"""AA-1394 — the business-owner Today (``GET /booking/today/owner``, :mod:`app.owner_today`): who sees it, the
"Only you decide" band (order, capability, counts from the My work tiles, the decision rows), the funnel window, the
sellable tours by country and the pilot agencies. Real lists: tests/integration/test_aa1394_owner_today.py."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from app import my_work, pilot
from app.auth import custom_roles, owner_reader, self_approval
from app.auth.staff import Staff
from app.b2b import agency_pricing, assortment
from app.catalog import price_versions as versions
from app.owner_today import access, business, decide, price_versions, prices, rows, summary
from tests.unit.fakes import ScriptedConn

OWNER = Staff("bo-1", None, "Business owner", "admin", True, "admin", cognito_sub="sub-bo")
LEAD = Staff("tl-1", None, "Tech lead", "admin", True, "admin", cognito_sub="sub-tl")
SALES = Staff("s-1", None, "Staff", "sales", True, "sales", cognito_sub="sub-s")
FINANCE = Staff("f-1", None, "Finance", "finance", True, "finance", cognito_sub="sub-f")


def _markers(monkeypatch: pytest.MonkeyPatch, *, owner: set[str], lead: set[str]) -> None:
    async def is_bo(_conn: Any, staff: Staff) -> bool:
        return staff.cis_user_id in owner

    async def is_owner(_conn: Any, sub: str | None) -> bool:
        return sub in lead

    monkeypatch.setattr(self_approval, "is_business_owner", is_bo)
    monkeypatch.setattr(custom_roles, "is_owner", is_owner)


# ── who sees it ──────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_only_the_business_owner_or_the_tech_lead_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    _markers(monkeypatch, owner={"bo-1"}, lead={"sub-tl"})
    conn = ScriptedConn()
    assert await access.viewer(conn, OWNER) == "business_owner"
    assert await access.viewer(conn, OWNER, preview=True) == "business_owner"
    assert await access.viewer(conn, LEAD) is None  # the marker decides, not the role
    assert await access.viewer(conn, LEAD, preview=True) == "preview"
    assert await access.viewer(conn, SALES, preview=True) is None  # no owner marker: no preview


@pytest.mark.asyncio
async def test_no_preview_from_a_capped_session(monkeypatch: pytest.MonkeyPatch) -> None:
    _markers(monkeypatch, owner=set(), lead={"sub-tl"})
    conn = ScriptedConn()
    for capped in (
        Staff("tl-1", None, "Tech lead", "admin", True, "admin", cognito_sub="sub-tl", preview=True),
        Staff("tl-1", None, "Tech lead", "admin", False, "admin", cognito_sub="sub-tl"),
        Staff("tl-1", None, "Tech lead", "admin", True, "admin", cognito_sub="sub-tl", view_as=object()),
        Staff("tl-1", None, "Tech lead", "admin", True, "admin", cognito_sub=None),
    ):
        assert await access.viewer(conn, capped, preview=True) is None


@pytest.mark.asyncio
async def test_a_person_who_is_not_her_gets_nothing_else(monkeypatch: pytest.MonkeyPatch) -> None:
    _markers(monkeypatch, owner=set(), lead=set())
    conn = ScriptedConn()
    got = await summary.summary(conn, SALES)
    assert got["contract"] == "owner_today.v1" and got["viewer"] is None
    assert set(got) == {"contract", "viewer", "as_of"}
    assert not [sql for sql, _ in conn.calls if "booking." in sql and "setting" not in sql and "policy" not in sql]


# ── decision rows ────────────────────────────────────────────────────────────


def test_money_is_in_usd_from_the_bills_own_rate() -> None:
    assert rows.money(Decimal("2500000"), "VND", Decimal("25000")) == {
        "value": "2500000.00",
        "currency": "VND",
        "usd": "100.00",
    }
    assert rows.money("120.5", "USD", None)["usd"] == "120.50"
    assert rows.money("10", "THB", None)["usd"] is None  # no rate: never a guess


def test_a_row_has_every_field() -> None:
    got = rows.item(
        "bank", "SUP-1", "Hanoi Hotel", "/suppliers/SUP-1?tab=bank", since=datetime(2026, 12, 1, tzinfo=UTC)
    )
    assert got["id"] == "bank:SUP-1" and got["since"] == "2026-12-01T00:00:00+00:00"
    assert set(got) == {
        "id",
        "kind",
        "ref",
        "label",
        "href",
        "detail",
        "amount",
        "change",
        "price_change",
        "version",
        "text",
        "since",
        "due_at",
    }


def _tile(key: str, count: int, filt: dict[str, str]) -> dict[str, Any]:
    return {
        "key": key,
        "capability": my_work.tile_of(key).capability,
        "available": True,
        "count": count,
        "oldest_at": None,
        "filter": filt,
    }


@pytest.mark.asyncio
async def test_the_band_order_and_counts_come_from_the_my_work_tiles(monkeypatch: pytest.MonkeyPatch) -> None:
    async def count_tile(_conn: Any, staff: Staff, key: str) -> dict[str, Any] | None:
        tile = my_work.tile_of(key)
        if not staff.can(tile.capability):
            return None
        return _tile(key, 0, dict(tile.filter))

    async def no_prices(_conn: Any, _staff: Staff, _n: int) -> dict[str, Any]:
        return {"count": 2, "oldest_at": None, "items": []}

    monkeypatch.setattr(my_work, "count_tile", count_tile)
    monkeypatch.setattr(prices, "pending", no_prices)
    conn = ScriptedConn()
    got = await decide.band(conn, OWNER)
    assert [q["key"] for q in got] == [
        "price_versions_to_approve",
        "supplier_bills_to_pay",
        "supplier_bills_to_approve",
        "supplier_bank_to_approve",
        "terms_clauses_to_approve",
        "agency_prices_to_approve",
        "billing_changes_to_approve",
    ]
    assert got[0]["href"] == "/pricing/workbench?pending_versions=me"
    assert got[1]["href"] == "/billing?bill_status=approved&approvable=me"
    assert got[3]["href"] == "/suppliers?bank=pending&approvable=me"
    assert got[4]["href"] == "/agency-billing?tab=settings&clauses=to_approve"  # the drafts she may approve
    assert got[5]["count"] == 2
    # finance holds only the billing-change approval of these: no payout, bill, bank, terms or price queue
    assert [q["key"] for q in await decide.band(conn, FINANCE)] == ["billing_changes_to_approve"]
    assert await decide.band(conn, SALES) == []


@pytest.mark.asyncio
async def test_a_bank_change_names_the_account_by_bank_and_last_four_only(monkeypatch: pytest.MonkeyPatch) -> None:
    async def kind(_conn: Any, _staff: Staff) -> str:
        return "business_owner"

    async def no_self(*_a: Any, **_k: Any) -> bool:
        return False

    monkeypatch.setattr(decide.bank_accounts, "approver_kind", kind)
    monkeypatch.setattr(self_approval, "may_self_approve", no_self)
    row = {
        "id": "x",
        "supplier_code": "SUP-7",
        "company_name": "Hanoi Hotel",
        "bank_name": "VCB",
        "account_last4": "6789",
        "currency": "VND",
        "entered_at": datetime(2026, 12, 2, tzinfo=UTC),
        "prev_bank": "ACB",
        "prev_last4": "1234",
    }
    conn = ScriptedConn().on("FROM booking.supplier_bank_account a", [row])
    [got] = await decide._bank_items(conn, OWNER, 5)
    assert got["change"] == {"before": "ACB •••• 1234", "after": "VCB •••• 6789"}
    assert got["ref"] == "SUP-7" and got["href"] == "/suppliers/SUP-7?tab=bank"
    assert conn.sql("FROM booking.supplier_bank_account a")[0] == (
        "bo-1",
        5,
        False,
    )  # not her own entry, no test supplier


@pytest.mark.asyncio
async def test_a_terms_draft_last_edited_by_her_is_not_hers_to_approve() -> None:
    at = datetime(2026, 12, 3, tzinfo=UTC)
    row = {
        "code": "price_error",
        "heading": "Price errors",
        "body": "If a price is wrong...",
        "version": 3,
        "updated_at": at,
        "total": 1,
        "oldest": at,
    }
    conn = ScriptedConn().on("FROM booking.partner_terms_clause", [row])
    got = await decide._clauses(conn, OWNER, 5)
    assert got["count"] == 1 and got["items"][0]["version"] == 3
    assert got["items"][0]["change"] == {"before": None, "after": "Price errors (version 3)"}
    assert got["items"][0]["href"] == "/agency-billing?tab=settings&clauses=to_approve"
    assert conn.sql("partner_terms_clause")[0] == ("bo-1",)


@pytest.mark.asyncio
async def test_agency_prices_list_only_the_rows_she_may_approve(monkeypatch: pytest.MonkeyPatch) -> None:
    day = date(2026, 12, 1)
    old = {
        "id": "d-0",
        "tier_code": "gold",
        "tier_label": "Gold",
        "status": "in_force",
        "can_approve": False,
        "discount_pct": Decimal("0.03"),
        "valid_from": day,
        "created_at": datetime(2026, 11, 1, tzinfo=UTC),
    }
    new = {
        **old,
        "id": "d-1",
        "status": "pending",
        "can_approve": True,
        "discount_pct": Decimal("0.06"),
        "created_at": datetime(2026, 12, 2, tzinfo=UTC),
    }
    own = {**new, "id": "d-2", "can_approve": False}  # her own row, switches off: not hers to approve

    async def discounts(*_a: Any, **_k: Any) -> list[dict[str, Any]]:
        return [old, new, own]

    async def empty(*_a: Any, **_k: Any) -> list[dict[str, Any]]:
        return []

    monkeypatch.setattr(agency_pricing, "list_tier_discounts", discounts)
    monkeypatch.setattr(agency_pricing, "list_rate_cards", empty)
    monkeypatch.setattr(assortment, "list_rules", empty)
    got = await prices.pending(ScriptedConn(), OWNER, 5)
    assert got["count"] == 1
    assert got["items"][0]["change"] == {"before": "3%", "after": "6%"}
    assert got["items"][0]["label"] == "Tier Gold"


# ── business parts ───────────────────────────────────────────────────────────


def test_the_month_window() -> None:
    assert business.month_of(date(2026, 12, 8)) == (date(2026, 12, 1), date(2026, 12, 31))
    assert business.month_of(date(2028, 2, 10)) == (date(2028, 2, 1), date(2028, 2, 29))


@pytest.mark.asyncio
async def test_the_funnel_booked_count_uses_the_case_list_filter() -> None:
    conn = (
        ScriptedConn()
        .on("FROM booking.b2b_quotes x", 9)
        .on("FROM booking.b2b_holds x", 4)
        .on("FROM booking.trip_cases tc", {"count": 2, "oldest_at": None})
    )
    got = await business.funnel(conn, OWNER, date(2026, 12, 8))
    assert got == {
        "available": True,
        "from": "2026-12-01",
        "to": "2026-12-31",
        "quotes": 9,
        "quotes_href": "/b2b-desk?tab=quotes&from=2026-12-01&to=2026-12-31&test=1",
        "holds": 4,
        "holds_href": "/b2b-desk?tab=holds&from=2026-12-01&to=2026-12-31&test=1",
        "booked": 2,
        "booked_href": "/cases?source=crm&from=2026-12-01&to=2026-12-31",
    }
    assert "tc.source_system = $1" in conn.calls[-1][0]
    # the quote and hold counts read the desk lists' own condition, every agency (test data on), whole UTC days
    start, end = datetime(2026, 12, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)
    assert conn.sql("FROM booking.b2b_quotes x") == [(start, end)]
    assert conn.sql("FROM booking.b2b_holds x") == [(start, end)]
    assert "is_synthetic" not in " ".join(sql for sql, _ in conn.calls)
    assert await business.funnel(conn, FINANCE, date(2026, 12, 8)) is None  # no b2b_desk.read


def test_sellable_by_country() -> None:
    plans = [
        {"country": "Vietnam", "next_step": "done"},
        {"country": "Vietnam", "next_step": "load_rates"},
        {"country": "Vietnam", "next_step": "not_served"},
        {"country": "Laos", "next_step": "done"},
        {"country": "Laos", "next_step": "done"},
        {"country": None, "next_step": "not_served"},
    ]
    got = business.by_country(plans)
    assert [(c["country"], c["served"], c["sellable"]) for c in got] == [("Laos", 2, 2), ("Vietnam", 2, 1)]
    assert got[1]["href"] == "/pricing/workbench?country=Vietnam&next_step=done"
    assert got[1]["served_href"] == "/pricing/workbench?country=Vietnam&served=true"


@pytest.mark.asyncio
async def test_pilots_unknown_when_the_view_cannot_be_read(monkeypatch: pytest.MonkeyPatch) -> None:
    async def unknown(_conn: Any) -> None:
        return None

    monkeypatch.setattr(pilot, "pilot_tenants", unknown)
    assert await business.pilots(ScriptedConn(), OWNER) == {"available": False, "agencies": []}
    assert await business.pilots(ScriptedConn(), SALES) is None  # no agency_billing.read


# ── tour price versions in the band, and the preview as the business owner ──

KEY = "3f1c0a2e-0000-4000-8000-000000000001"
HERS = owner_reader.OwnerReader("bo-1", frozenset(p for p in LEAD.permissions))


def _diff_row(kind: str, old: str | None, new: str) -> dict[str, Any]:
    return {"kind": kind, "old_amount": old, "new_amount": new, "currency": "USD"}


def test_the_change_of_a_version_comes_from_its_frozen_diff() -> None:
    many = {
        "rows": [_diff_row("added", None, "10"), _diff_row("changed", "10", "12"), _diff_row("changed", "11", "12")],
        "summary": {"added": 1, "up": 2, "down": 0, "removed": 0},
    }
    got = price_versions.change_of(many)
    assert (got["added"], got["up"], got["down"], got["removed"]) == (1, 2, 0, 0)
    assert got["before"] is None and got["after"] is None  # several prices: the counts only
    one = {
        "rows": [_diff_row("changed", "900.00", "950.00"), _diff_row("unchanged", "5", "5")],
        "summary": {"added": 0, "up": 1, "down": 0, "removed": 0},
    }
    got = price_versions.change_of(json.dumps(one))  # jsonb as text
    assert (got["before"], got["after"], got["currency"]) == ("900.00", "950.00", "USD")
    gone = {**one, "summary": {**one["summary"], "removed": 1}}
    assert price_versions.change_of(gone)["after"] is None
    # under 0.05 % the diff's own up / down are 0 (its percentage is rounded): the amounts still moved
    small = {
        "rows": [_diff_row("changed", "2450.00", "2451.00"), _diff_row("changed", "2301.00", "2300.00")],
        "summary": {"added": 0, "up": 0, "down": 0, "removed": 0},
    }
    got = price_versions.change_of(small)
    assert (got["up"], got["down"], got["before"]) == (1, 1, None)
    got = price_versions.change_of({**small, "rows": small["rows"][:1]})
    assert (got["up"], got["down"], got["before"], got["after"]) == (1, 0, "2450.00", "2451.00")
    for unreadable in (None, {"rows": [], "migrated": True}):
        assert price_versions.change_of(unreadable)["up"] is None  # never a made-up 0


def _version_row() -> dict[str, Any]:
    return {
        "id": "v-1",
        "source_id": KEY,
        "version_no": 3,
        "travel_from": date(2027, 4, 1),
        "travel_to": date(2027, 11, 1),
        "diff": None,
        "submitted_at": datetime(2026, 12, 16, tzinfo=UTC),
    }


@pytest.mark.asyncio
async def test_a_price_version_row_names_the_tour_and_opens_its_diff() -> None:
    conn = (
        ScriptedConn()
        .on("FROM booking.price_list_versions v JOIN", [_version_row()])
        .on("FROM catalog.v_tour", [{"source_id": KEY, "title": "Lantern Coast Walk"}])
    )
    [got] = await price_versions.items(conn, HERS, 5)
    assert got["label"] == "Lantern Coast Walk" and got["version"] == 3 and got["kind"] == "price_version"
    assert got["price_change"]["travel_to"] == "2027-10-31"  # inclusive, as the page shows it
    assert got["href"] == f"/pricing/workbench?tour={KEY}&tab=versions&version=v-1"
    # a tour that left the catalog: the first block of its key, never the UUID
    conn = ScriptedConn().on("FROM booking.price_list_versions v JOIN", [_version_row()]).on("FROM catalog.v_tour", [])
    assert (await price_versions.items(conn, HERS, 5))[0]["label"] == "Tour 3f1c0a2e"
    assert await price_versions.items(ScriptedConn(), SALES_NO_PRICES, 5) == []


SALES_NO_PRICES = owner_reader.OwnerReader("x", frozenset({"price_version.approve"}))


@pytest.mark.asyncio
async def test_the_preview_reads_as_her_within_his_rights(monkeypatch: pytest.MonkeyPatch) -> None:
    _markers(monkeypatch, owner={"bo-1"}, lead={"sub-tl"})
    conn = ScriptedConn().on("WHERE g.is_business_owner", {"booking_role_code": "finance", "cis_user_id": "bo-1"})
    who, reader = await access.reader(conn, LEAD, preview=True)
    assert who == "preview" and owner_reader.key(reader) == "bo-1"
    assert reader.can("billing_config.approve") and not reader.can("payout.write")  # her role, not his
    assert not owner_reader.OwnerReader("bo-1", frozenset()).can("payout.write")
    assert await access.reader(conn, OWNER, preview=True) == ("business_owner", OWNER)
    assert await access.reader(conn, SALES, preview=True) == (None, SALES)  # no marker: his own queues
    nobody = ScriptedConn().on("WHERE g.is_business_owner", None)
    _, reader = await access.reader(nobody, LEAD, preview=True)
    assert owner_reader.key(reader) == owner_reader.NEVER_SIGNED_IN


@pytest.mark.asyncio
async def test_a_write_path_refuses_the_reader() -> None:
    for name in ("cis_user_id", "cognito_sub", "email", "role"):
        assert not hasattr(HERS, name)
    with pytest.raises(AttributeError):
        await self_approval.check(ScriptedConn(), HERS, ["tl-1"], message="no")
    with pytest.raises(AttributeError):
        await versions._checker(ScriptedConn(), {"created_by": "tl-1"}, HERS, approve=True)


def test_preview_links_open_everything_waiting() -> None:
    assert owner_reader.page_filter(LEAD, {"pending_versions": "me"}) == {"pending_versions": "me"}
    assert owner_reader.page_filter(HERS, {"pending_versions": "me"}) == {"pending_versions": "all"}
    assert owner_reader.page_filter(HERS, {"bill_status": "received", "approvable": "me"}) == {
        "bill_status": "received"
    }
    assert owner_reader.page_filter(HERS, {"review": "me"}) == {}
    bank = {"bank": "pending", "approvable": "me"}
    assert owner_reader.page_filter(HERS, bank) == bank  # the page has no wider view for bank accounts
    assert decide._clauses_href(LEAD) == decide.CLAUSES_HREF and decide._clauses_href(HERS) == decide.CLAUSES_ALL_HREF
