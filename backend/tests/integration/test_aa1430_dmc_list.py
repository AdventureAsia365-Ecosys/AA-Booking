"""AA-1430 end to end on a real PostgreSQL (role ``booking``), the Done-when of the real DMC list:

- the supplier form takes the new fields (codes checked against the profile choices, served countries against the
  Booking country list);
- the DMC list import: the count-only run writes nothing and sorts the rows (new / matched / conflicting); apply needs
  the count-only sha256, creates the new supplier pending, fills the matched one, hides the replaced old supplier and
  maps it to its replacement; nothing is deleted;
- hidden suppliers leave the list and the template picker unless asked, keep their history, and come back on unhide;
  no chain of replacements; the write routes refuse a reader;
- tech lead 18/12: a possible duplicate is never merged on its own; a blank cell never overwrites; the per-field choice
  writes only the chosen fields; bank columns are never imported; every apply is one batch and "Undo this batch"
  restores the fields, shows the hidden suppliers again and hides the created ones (refused once a supplier changed
  after it); the same file twice changes nothing; an older template is refused; only operations and admin apply.

Reuses the AA-973 fixtures (``admin``, ``client``). Every supplier name is invented."""

from __future__ import annotations

import base64
import io
from typing import Any

import asyncpg
import httpx
import pytest
from openpyxl import Workbook

from app.b2b import departure_ops
from app.db import Database
from app.suppliers import code_series, list_sheet
from app.supply import template_lists
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client are used by name
    MAKER,
    SALES,
    _ok,
    _staff,
    admin,
    client,
)
from tests.staff_tokens import LocalCis, LocalM2M

FIXTURES = (admin, client)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Database]
HEAD = ("Supplier code", "Company name", "Country", "Countries served", "Source", "Stage", "Contact email", "Replaces")


def _upload(
    rows: list[tuple[Any, ...]],
    head: tuple[str, ...] = HEAD,
    version: int | None = list_sheet.TEMPLATE_VERSION,
    series: str = code_series.FIRST,
) -> dict[str, Any]:
    """One file per call (openpyxl stamps the save time: two builds of the same rows differ in bytes). ``series``: the
    database's, for a file with a code in Replaces (AA-1489: 2 once bk-115 is applied)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "DMC list"
    given = "Categories" in head  # a new supplier needs a category (AA-1489): rows that do not test it are DMCs
    ws.append([*head] if given else [*head, "Categories"])
    for row in rows:
        ws.append([*row] if given else [*row, *[None] * (len(head) - len(row)), "dmc"])
    if version is not None:
        mark = wb.create_sheet(list_sheet.TEMPLATE_SHEET)
        mark.append([list_sheet.TEMPLATE_MARK, version])
        mark.sheet_state = "hidden"
    code_series.mark(wb, series)
    buf = io.BytesIO()
    wb.save(buf)
    return {"data_base64": base64.b64encode(buf.getvalue()).decode(), "filename": "dmc-list.xlsx"}


async def _create(c: httpx.AsyncClient, headers: dict[str, str], name: str, **fields: Any) -> dict[str, Any]:
    body = {"company_name": name, "categories": ["dmc"], "country_code": "VN", **fields}
    return await _ok(await c.post("/suppliers", json=body, headers=headers), 201)


async def test_supplier_form_takes_the_list_fields(client: Client) -> None:
    c, cis, _, _ = client
    maker = _staff(cis, MAKER)
    made = await _create(
        c, maker, "Lane Mistral Coast DMC", countries_served=["vn", "LA"], lead_source="trade_fair",
        contact_stage="in_talks", specialties=["Cycling"], contact_channel2="Chat app: @mistral",
        document_url="https://example.org/mistral.pdf",
    )  # fmt: skip
    assert (made["countries_served"], made["lead_source"], made["contact_stage"]) == (
        ["VN", "LA"], "trade_fair", "in_talks")  # fmt: skip
    assert made["hidden_at"] is None and made["merged_into"] is None
    bad = await c.patch(f"/suppliers/{made['code']}", json={"lead_source": "billboard"}, headers=maker)
    assert bad.status_code == 422 and bad.json()["detail"] == "invalid_lead_source"
    bad = await c.patch(f"/suppliers/{made['code']}", json={"countries_served": ["QQ"]}, headers=maker)
    assert bad.status_code == 422 and bad.json()["detail"] == "unknown_country"
    choices = await _ok(await c.get("/supplier-profile-options", headers=maker))
    assert {o["code"] for o in choices["kinds"]["contact_stage"]} >= {"to_contact", "contracted", "not_pursued"}


async def test_count_only_then_apply_hides_the_replaced_supplier(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
) -> None:
    c, cis, _, _ = client
    maker, reader = _staff(cis, MAKER), _staff(cis, SALES)
    known = await _create(c, maker, "Lane Juniper Hills Travel")
    old = await _create(c, maker, "Lane Juniper Old Co")
    template = await c.get("/supplier-lists/template", headers=maker)
    assert template.status_code == 200 and template.content[:2] == b"PK"
    rows = [
        (None, "Lane Lantern Trails", "VN", "VN, LA", "Trade fair", "to_contact", "desk@lantern.example", old["code"]),
        (None, "Lane Juniper Hills Travel", "VN", "KH", "existing", None, "desk@juniper.example"),
        (None, "Lane Nowhere Co", "QQ"),
    ]
    upload = _upload(rows, series=await code_series.series(admin))
    supplier_count = "SELECT count(*) FROM booking.suppliers"
    audit_count = "SELECT count(*) FROM booking.audit_logs"
    before = (await admin.fetchval(supplier_count), await admin.fetchval(audit_count))
    counted = await _ok(await c.post("/supplier-lists", json=upload, headers=maker))
    assert (await admin.fetchval(supplier_count), await admin.fetchval(audit_count)) == before
    assert counted["dry_run"] is True
    assert counted["counts"] == {"new": 1, "matched": 1, "unchanged": 0, "possible_duplicate": 0, "conflicting": 0,
                                 "invalid": 1, "rows": 3, "skipped": 0, "to_hide": 1, "bank_ignored": 0}  # fmt: skip
    refused = await c.post("/supplier-lists?dry_run=false", json=upload, headers=maker)
    assert refused.status_code == 409 and refused.json()["detail"] == "supplier_list_changed"
    read = await _ok(await c.post("/supplier-lists", json=upload, headers=reader))  # a reader may count
    no_apply = await c.post(
        "/supplier-lists?dry_run=false", json={**upload, "expected_sha256": read["sha256"]}, headers=reader
    )
    assert no_apply.status_code == 403 and no_apply.json()["detail"] == "forbidden"

    applied = await _ok(
        await c.post("/supplier-lists?dry_run=false", json={**upload, "expected_sha256": counted["sha256"]},
                     headers=maker)
    )  # fmt: skip
    assert {k: v for k, v in applied["counts"].items() if k != "applied"} == counted["counts"]
    assert applied["counts"]["applied"]["created"] == 1 and applied["batch"]["changes"] == 3
    new = await admin.fetchrow(
        "SELECT id::text AS id, code, status, countries_served, lead_source, contact_stage, categories"
        " FROM booking.suppliers WHERE company_name = 'Lane Lantern Trails'"
    )
    assert (new["status"], list(new["countries_served"]), new["lead_source"], new["contact_stage"]) == (
        "pending", ["VN", "LA"], "trade_fair", "to_contact")  # fmt: skip
    assert list(new["categories"]) == ["dmc"]
    filled = await _ok(await c.get(f"/suppliers/{known['code']}", headers=maker))
    assert (filled["contact_email"], filled["countries_served"], filled["lead_source"]) == (
        "desk@juniper.example", ["KH"], "existing")  # fmt: skip
    hidden = await _ok(await c.get(f"/suppliers/{old['code']}", headers=maker))
    assert hidden["hidden_at"] is not None and hidden["merged_into"] == new["id"]
    assert hidden["merged_into_code"] == new["code"] and "DMC list import" in hidden["hidden_reason"]
    assert await admin.fetchval("SELECT count(*) FROM booking.audit_logs WHERE action = 'supplier_list.imported'") >= 1

    # Hidden suppliers leave the list and the template picker unless asked; the same file again changes nothing.
    listed = await _ok(await c.get("/suppliers?q=Lane%20Juniper&limit=100", headers=maker))
    assert [s["code"] for s in listed["items"]] == [known["code"]]
    only = await _ok(await c.get("/suppliers?q=Lane%20Juniper&hidden=only", headers=maker))
    assert [s["code"] for s in only["items"]] == [old["code"]]
    serves = await _ok(await c.get("/suppliers?serves=la&q=Lane%20Lantern", headers=maker))
    assert [s["code"] for s in serves["items"]] == [new["code"]]
    await admin.execute("UPDATE booking.suppliers SET status = 'active' WHERE id = $1::uuid", old["id"])
    picked = await admin.fetch(template_lists.ACTIVE_SUPPLIERS_SQL, 5000, False)
    assert old["code"] not in {r["code"] for r in picked}
    again = await _ok(await c.post("/supplier-lists", json=upload, headers=maker))
    assert again["counts"]["new"] == 0 and again["counts"]["to_hide"] == 0 and again["counts"]["matched"] == 0
    twice = await _ok(
        await c.post("/supplier-lists?dry_run=false", json={**upload, "expected_sha256": again["sha256"]},
                     headers=maker)
    )  # fmt: skip
    assert twice["batch"]["changes"] == 0 and twice["counts"]["applied"]["updated"] == 0  # same file: 0 changes


async def test_hide_rules_and_unhide(client: Client, admin: asyncpg.Connection) -> None:  # noqa: F811
    c, cis, _, _ = client
    maker, reader = _staff(cis, MAKER), _staff(cis, SALES)
    first = await _create(c, maker, "Lane Coral Bay Tours")
    second = await _create(c, maker, "Lane Coral Reef DMC")
    assert (await c.post(f"/suppliers/{first['code']}/hide", json={"reason": "old"}, headers=reader)).status_code == 403
    assert (await c.post(f"/suppliers/{first['code']}/unhide", headers=reader)).status_code == 403
    self_merge = await c.post(
        f"/suppliers/{first['code']}/hide", json={"reason": "old", "merged_into": first["code"]}, headers=maker
    )
    assert self_merge.status_code == 422 and self_merge.json()["detail"] == "merge_into_self"
    done = await _ok(
        await c.post(f"/suppliers/{first['code']}/hide", json={"reason": "old list", "merged_into": second["code"]},
                     headers=maker)
    )  # fmt: skip
    assert done["merged_into_code"] == second["code"]
    chain = await c.post(f"/suppliers/{second['code']}/hide", json={"reason": "old"}, headers=maker)
    assert chain.status_code == 409 and chain.json()["detail"] == "supplier_is_merge_target"
    third = await _create(c, maker, "Lane Coral Point Co")
    to_hidden = await c.post(
        f"/suppliers/{third['code']}/hide", json={"reason": "old", "merged_into": first["code"]}, headers=maker
    )
    assert to_hidden.status_code == 409 and to_hidden.json()["detail"] == "merge_target_hidden"
    back = await _ok(await c.post(f"/suppliers/{first['code']}/unhide", headers=maker))
    assert back["hidden_at"] is None and back["merged_into"] is None
    actions = await admin.fetch(
        "SELECT action FROM booking.audit_logs WHERE entity_id = $1::uuid AND action LIKE 'supplier.%hidden'",
        first["id"],
    )
    assert sorted(r["action"] for r in actions) == ["supplier.hidden", "supplier.unhidden"]
    assert await admin.fetchval("SELECT count(*) FROM booking.suppliers WHERE id = $1::uuid", first["id"]) == 1


async def test_hidden_guide_leaves_the_departure_picker(client: Client, admin: asyncpg.Connection) -> None:  # noqa: F811
    """The departure guide/driver picker offers what assign() accepts: a hidden supplier is in neither."""
    c, cis, _, _ = client
    maker = _staff(cis, MAKER)
    guide = await _create(c, maker, "Lane Willow Guides", categories=["guide"])
    await admin.execute("UPDATE booking.suppliers SET status = 'active' WHERE id = $1::uuid", guide["id"])

    async def offered() -> set[str]:
        return {r["code"] for r in await admin.fetch(departure_ops.SUPPLIER_OPTIONS_SQL, False)}

    assert guide["code"] in await offered()
    await _ok(await c.post(f"/suppliers/{guide['code']}/hide", json={"reason": "old list"}, headers=maker))
    assert guide["code"] not in await offered()
    await _ok(await c.post(f"/suppliers/{guide['code']}/unhide", headers=maker))
    assert guide["code"] in await offered()


async def test_count_only_sees_chains_and_apply_re_points_stored_links(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
) -> None:
    """What the count-only run lets through, apply does: no chain is left for the hiding rules to refuse."""
    c, cis, _, _ = client
    maker = _staff(cis, MAKER)
    a, b, cc = [await _create(c, maker, f"Lane Maple {n} Travel") for n in ("North", "South", "East")]
    e, pointer = await _create(c, maker, "Lane Maple West Co"), await _create(c, maker, "Lane Maple Old West Co")
    await _ok(
        await c.post(f"/suppliers/{pointer['code']}/hide", json={"reason": "older list", "merged_into": e["code"]},
                     headers=maker)
    )  # fmt: skip
    rows = [
        (a["code"], a["company_name"], "VN", None, None, None, None, b["code"]),  # A replaces B
        (cc["code"], cc["company_name"], "VN", None, None, None, None, a["code"]),  # C replaces A: a chain
        (None, "Lane Maple Harbour DMC", "VN", None, None, None, None, e["code"]),  # E, which a hidden one points to
    ]
    upload = _upload(rows, series=await code_series.series(admin))
    counted = await _ok(await c.post("/supplier-lists", json=upload, headers=maker))
    assert [r["status"] for r in counted["rows"]] == ["matched", "conflicting", "new"]
    assert counted["counts"]["to_hide"] == 2 and pointer["code"] in counted["rows"][2]["notes"][0]
    applied = await _ok(
        await c.post("/supplier-lists?dry_run=false", json={**upload, "expected_sha256": counted["sha256"]},
                     headers=maker)
    )  # fmt: skip
    assert {k: v for k, v in applied["counts"].items() if k != "applied"} == counted["counts"]
    harbour = await admin.fetchval(
        "SELECT id::text FROM booking.suppliers WHERE company_name = 'Lane Maple Harbour DMC'"
    )
    links = {
        r["code"]: (r["hidden"], r["merged_into"], r["hidden_reason"])
        for r in await admin.fetch(
            "SELECT code, hidden_at IS NOT NULL AS hidden, merged_into::text AS merged_into, hidden_reason"
            " FROM booking.suppliers WHERE id = ANY($1::uuid[])",
            [a["id"], b["id"], cc["id"], e["id"], pointer["id"]],
        )
    }
    assert links[a["code"]][:2] == (False, None) and links[cc["code"]][:2] == (False, None)
    assert links[b["code"]][:2] == (True, a["id"])
    assert links[e["code"]][:2] == (True, harbour)
    assert links[pointer["code"]] == (True, harbour, "older list")  # re-pointed, its reason kept


FULL = ("Supplier code", "Company name", "Country", "Contact email", "Contact phone", "Website", "Tax code", "Replaces")


async def _apply(c: httpx.AsyncClient, headers: dict[str, str], upload: dict[str, Any], **extra: Any) -> dict[str, Any]:
    counted = await _ok(await c.post("/supplier-lists", json={**upload, **extra}, headers=headers))
    body = {**upload, **extra, "expected_sha256": counted["sha256"]}
    return await _ok(await c.post("/supplier-lists?dry_run=false", json=body, headers=headers))


async def test_per_field_choice_blank_never_overwrites_and_undo_restores(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
) -> None:
    c, cis, _, _ = client
    maker = _staff(cis, MAKER)
    known = await _create(
        c, maker, "Lane Kestrel Ridge Expeditions", contact_email="ops@kestrel.example",
        contact_phone="+84 28 1111 2222", website="https://kestrel.example",
    )  # fmt: skip
    row = (known["code"], known["company_name"], "VN", "sales@kestrel.example", None, "https://kestrel.example/new",
           "0399-111-222", None)  # fmt: skip
    upload = _upload([row], FULL)
    counted = await _ok(await c.post("/supplier-lists", json=upload, headers=maker))
    [r] = counted["rows"]
    assert r["status"] == "matched"
    assert {d["field"]: (d["old"], d["new"], d["kind"]) for d in r["diff"]} == {
        "contact_email": ("ops@kestrel.example", "sales@kestrel.example", "replace"),
        "website": ("https://kestrel.example", "https://kestrel.example/new", "replace"),
        "tax_code": (None, "0399-111-222", "fill"),
    }
    choice = {"decisions": [{"row": 2, "update": ["contact_email", "tax_code"]}]}
    applied = await _apply(c, maker, upload, **choice)
    stored = await _ok(await c.get(f"/suppliers/{known['code']}", headers=maker))
    assert (stored["contact_email"], stored["tax_code"]) == ("sales@kestrel.example", "0399-111-222")
    assert stored["website"] == "https://kestrel.example"  # not chosen: unchanged
    assert stored["contact_phone"] == "+84 28 1111 2222"  # blank cell: never overwritten
    change = await admin.fetchrow(
        "SELECT kind, before, after FROM booking.supplier_import_changes WHERE batch_id = $1::uuid",
        applied["batch"]["id"],
    )
    assert change["kind"] == "updated" and '"ops@kestrel.example"' in change["before"]
    batches = await _ok(await c.get("/supplier-lists/batches", headers=_staff(cis, SALES)))
    assert batches["items"][0]["id"] == applied["batch"]["id"] and batches["items"][0]["changes"] == 1

    assert (await c.post(f"/supplier-lists/batches/{applied['batch']['id']}/undo", headers=_staff(cis, SALES))
            ).status_code == 403  # fmt: skip
    undone = await _ok(await c.post(f"/supplier-lists/batches/{applied['batch']['id']}/undo", headers=maker))
    assert undone["undone_at"] is not None
    back = await _ok(await c.get(f"/suppliers/{known['code']}", headers=maker))
    assert (back["contact_email"], back["tax_code"], back["website"]) == (
        "ops@kestrel.example", None, "https://kestrel.example")  # fmt: skip
    again = await c.post(f"/supplier-lists/batches/{applied['batch']['id']}/undo", headers=maker)
    assert again.status_code == 409 and again.json()["detail"] == "import_batch_undone"

    # Changed again after the batch: undo refused.
    second = await _apply(c, maker, _upload([row], FULL), decisions=[{"row": 2, "update": "all"}])
    await _ok(await c.patch(f"/suppliers/{known['code']}", json={"contact_title": "Director"}, headers=maker))
    late = await c.post(f"/supplier-lists/batches/{second['batch']['id']}/undo", headers=maker)
    assert late.status_code == 409 and late.json()["detail"] == "import_batch_changed_since"
    assert known["code"] in late.json()["message"]


async def test_undo_hides_created_suppliers_and_shows_the_replaced_again(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
) -> None:
    c, cis, _, _ = client
    maker = _staff(cis, MAKER)
    old = await _create(c, maker, "Lane Osprey Point Old Co")
    row = (None, "Lane Heronsgate Voyages", "VN", None, None, None, None, old["code"])
    applied = await _apply(c, maker, _upload([row], FULL, series=await code_series.series(admin)))
    created = await admin.fetchrow(
        "SELECT id::text AS id, code FROM booking.suppliers WHERE company_name = 'Lane Heronsgate Voyages'"
    )
    assert (await _ok(await c.get(f"/suppliers/{old['code']}", headers=maker)))["merged_into"] == created["id"]
    await _ok(await c.post(f"/supplier-lists/batches/{applied['batch']['id']}/undo", headers=maker))
    shown = await _ok(await c.get(f"/suppliers/{old['code']}", headers=maker))
    assert shown["hidden_at"] is None and shown["merged_into"] is None
    gone = await _ok(await c.get(f"/suppliers/{created['code']}", headers=maker))
    assert gone["hidden_at"] is not None and "Undone" in gone["hidden_reason"]  # hidden, never deleted
    assert await admin.fetchval("SELECT count(*) FROM booking.suppliers WHERE id = $1::uuid", created["id"]) == 1

    # Re-import after the undo: the hidden supplier is offered to link and show again, not a dead end.
    again = _upload([(None, "Lane Heronsgate Voyages", "VN", None, None, None, None, None)], FULL)
    counted = await _ok(await c.post("/supplier-lists", json=again, headers=maker))
    [r] = counted["rows"]
    assert r["status"] == "possible_duplicate" and r["candidates"][0]["code"] == created["code"]
    assert r["candidates"][0]["hidden"] is True
    expect = {"bucket": "possible_duplicate", "diff": [], "hides": []}
    linked = await _apply(c, maker, again, decisions=[{"row": 2, "match": created["code"], "update": [],
                                                       "expect": expect}])  # fmt: skip
    assert linked["counts"]["applied"] == {"created": 0, "updated": 0, "hidden": 0, "shown_again": 1, "repointed": 0,
                                           "skipped_by_choice": 0}  # fmt: skip
    assert (await _ok(await c.get(f"/suppliers/{created['code']}", headers=maker)))["hidden_at"] is None
    await _ok(await c.post(f"/supplier-lists/batches/{linked['batch']['id']}/undo", headers=maker))
    assert (await _ok(await c.get(f"/suppliers/{created['code']}", headers=maker)))["hidden_at"] is not None


async def test_a_possible_duplicate_is_never_merged_on_its_own(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
) -> None:
    c, cis, _, _ = client
    maker = _staff(cis, MAKER)
    known = await _create(c, maker, "Lane Saltmarsh Trail Adventures", contact_phone="+84 28 3333 4444")
    upload = _upload([(None, "Lane Saltmarsh Trails Adventure Co", "VN", None, "+84 28 9999 0000")], FULL)
    counted = await _ok(await c.post("/supplier-lists", json=upload, headers=maker))
    [r] = counted["rows"]
    assert r["status"] == "possible_duplicate" and known["code"] in [x["code"] for x in r["candidates"]]
    count = "SELECT count(*) FROM booking.suppliers WHERE company_name LIKE 'Lane Saltmarsh%'"
    before = await admin.fetchval(count)
    skipped = await _apply(c, maker, upload)
    assert skipped["batch"]["changes"] == 0 and await admin.fetchval(count) == before
    assert (await _ok(await c.get(f"/suppliers/{known['code']}", headers=maker)))["contact_phone"] == "+84 28 3333 4444"
    linked = await _apply(c, maker, upload, decisions=[{"row": 2, "match": known["code"]}])
    assert linked["rows"][0]["status"] == "matched" and await admin.fetchval(count) == before
    created = await _apply(c, maker, upload, decisions=[{"row": 2, "match": "new"}])
    assert created["counts"]["applied"]["created"] == 1 and await admin.fetchval(count) == before + 1


async def test_bank_columns_are_ignored_and_an_older_template_is_refused(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
) -> None:
    c, cis, _, _ = client
    maker = _staff(cis, MAKER)
    head = (*FULL, "Bank account number", "Payment instructions")
    upload = _upload([(None, "Lane Bittern Marsh DMC", "VN", None, None, None, None, None, "0123456789", "wire")], head)
    applied = await _apply(c, maker, upload)
    assert applied["bank_headers"] == ["Bank account number", "Payment instructions"]
    assert "Bank details ignored in " in applied["rows"][0]["notes"][0] and applied["counts"]["bank_ignored"] == 1
    sid = await admin.fetchval("SELECT id FROM booking.suppliers WHERE company_name = 'Lane Bittern Marsh DMC'")
    assert await admin.fetchval("SELECT count(*) FROM booking.supplier_bank_account WHERE supplier_id = $1", sid) == 0
    assert "0123456789" not in str(applied)

    for version in (None, 1):
        old = await c.post("/supplier-lists", json=_upload([(None, "Lane Old Form Co", "VN")], version=version),
                           headers=maker)  # fmt: skip
        assert old.status_code == 422 and old.json()["detail"] == "supplier_list_template"
    missing = await c.post(
        "/supplier-lists",
        json=_upload([(None, "Lane No Country Co")], ("Supplier code", "Company name")),
        headers=maker,
    )
    assert missing.status_code == 422 and missing.json()["detail"] == "supplier_list_template"


async def test_apply_refuses_a_row_changed_since_the_count_and_undo_sees_a_later_audit_row(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
) -> None:
    c, cis, _, _ = client
    maker = _staff(cis, MAKER)
    known = await _create(c, maker, "Lane Plover Sands Journeys", contact_email="ops@plover.example")
    upload = _upload([(known["code"], known["company_name"], "VN", None, None, "https://plover.example", None, None)],
                     FULL)  # fmt: skip
    counted = await _ok(await c.post("/supplier-lists", json=upload, headers=maker))
    expect = {"bucket": "matched", "diff": ["website:fill"], "hides": []}
    assert counted["rows"][0]["bucket"] == "matched" and counted["rows"][0]["diff"][0]["kind"] == "fill"
    await _ok(
        await c.patch(f"/suppliers/{known['code']}", json={"website": "https://old.plover.example"}, headers=maker)
    )  # fmt: skip  — the fill is now a replace
    body = {**upload, "expected_sha256": counted["sha256"],
            "decisions": [{"row": 2, "update": ["website"], "expect": expect}]}  # fmt: skip
    drift = await c.post("/supplier-lists?dry_run=false", json=body, headers=maker)
    assert drift.status_code == 409 and drift.json()["detail"] == "supplier_list_changed_since_count"
    stored = await _ok(await c.get(f"/suppliers/{known['code']}", headers=maker))
    assert stored["website"] == "https://old.plover.example"  # nothing written

    recount = await _ok(await c.post("/supplier-lists", json=upload, headers=maker))
    expect = {"bucket": "matched", "diff": ["website:replace"], "hides": []}
    body = {**upload, "expected_sha256": recount["sha256"],
            "decisions": [{"row": 2, "update": ["website"], "expect": expect}]}  # fmt: skip
    applied = await _ok(await c.post("/supplier-lists?dry_run=false", json=body, headers=maker))
    assert applied["counts"]["applied"]["updated"] == 1
    # A later supplier.* audit row (a change that left updated_at alone) also blocks the undo.
    await admin.execute(
        "INSERT INTO booking.audit_logs (actor_type, actor_ref, action, entity_type, entity_id, created_at)"
        " VALUES ('staff', 'it-1430', 'supplier.bank_requested', 'supplier', $1::uuid, now() + interval '1 second')",
        known["id"],
    )
    late = await c.post(f"/supplier-lists/batches/{applied['batch']['id']}/undo", headers=maker)
    assert late.status_code == 409 and late.json()["detail"] == "import_batch_changed_since"


async def test_bad_filename_and_too_many_update_fields_are_refused(client: Client) -> None:
    c, cis, _, _ = client
    maker = _staff(cis, MAKER)
    upload = _upload([(None, "Lane Snipe Creek Co", "VN")])
    assert (
        await c.post("/supplier-lists", json={**upload, "filename": "bad\x00.xlsx"}, headers=maker)
    ).status_code == 422
    many = {**upload, "decisions": [{"row": 2, "update": ["website"] * 41}]}
    assert (await c.post("/supplier-lists", json=many, headers=maker)).status_code == 422
