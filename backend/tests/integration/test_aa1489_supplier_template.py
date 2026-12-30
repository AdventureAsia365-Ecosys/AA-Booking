"""AA-1489 on a real PostgreSQL (role ``booking``): one synthetic DMC list with every gap of the issue. The count-only
run names each row problem, the load gives each row the same result and never fails as a whole, the good rows are
pending with their address, website and stated payment terms, and "Undo this batch" hides them. Every name is
invented."""

from __future__ import annotations

from typing import Any

import asyncpg
import pytest

from app.suppliers import list_import, list_sheet
from tests.integration.test_aa1430_dmc_list import Client, _create, _upload
from tests.integration.test_bk020_b2b import MAKER, _ok, _staff, admin, client  # noqa: F401 — fixtures used by name

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

ACCOUNT = "5550001112223"


def _file(*cells: dict[str, Any]) -> dict[str, Any]:
    base = {"Country": "VN", "Categories": "dmc"}
    rows = [tuple({**base, **c}.get(label) for label in list_sheet.TEMPLATE_HEADERS) for c in cells]
    return _upload(rows, list_sheet.TEMPLATE_HEADERS)


def _results(out: dict[str, Any]) -> list[tuple[Any, ...]]:
    return [(r["row"], r["status"], r["problems"], r["notes"], r["note_lines"]) for r in out["rows"]]


async def test_every_gap_is_a_row_problem_and_the_load_gives_the_counted_result(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
) -> None:
    c, cis, _, _ = client
    maker = _staff(cis, MAKER)
    upload = _file(
        {"Company name": "Lane Copper Quay Trails", "Address": "12 Bank Road", "Place": "Copper Quay",
         "Region": "North Province", "Postal code": "049123", "Deposit": "30%", "Balance": "30 days before arrival",
         "Payment basis": "deposit_balance", "Payment method": "Bank transfer", "Payment note": "in USD",
         "Website": "copperquay.example (verify)", "Notes": f"bank account no {ACCOUNT}"},
        {"Company name": "Lane Blank Category Co", "Categories": None},
        {"Company name": "Lane Verify Site Co", "Website": "verify"},
        {"Company name": "Lane " + "N" * 200},
        {"Company name": "Lane Plain Host Co", "Website": "www.plainhost.example"},
    )  # fmt: skip
    counted = await _ok(await c.post("/supplier-lists", json=upload, headers=maker))
    assert [r["status"] for r in counted["rows"]] == ["new", "invalid", "invalid", "invalid", "new"]
    assert counted["rows"][1]["problems"] == [list_import.NO_CATEGORY]
    assert counted["rows"][0]["notes"][0].startswith("Website: read as https://copperquay.example")
    assert "Bank details ignored in Notes:" in counted["rows"][0]["notes"][1] and ACCOUNT not in str(counted)
    names = "SELECT count(*) FROM booking.suppliers WHERE company_name LIKE 'Lane %'"
    before = await admin.fetchval(names)

    expect = [{"row": r["row"], "expect": {"bucket": r["bucket"], "diff": [], "hides": []}} for r in counted["rows"]]
    body = {**upload, "expected_sha256": counted["sha256"], "decisions": expect}
    applied = await _ok(await c.post("/supplier-lists?dry_run=false", json=body, headers=maker))
    assert _results(applied) == _results(counted) and applied["counts"]["applied"]["created"] == 2
    assert await admin.fetchval(names) == before + 2
    made = dict(await admin.fetchrow("SELECT * FROM booking.suppliers WHERE company_name = 'Lane Copper Quay Trails'"))
    assert (made["status"], made["address"], made["region"], made["postal_code"], made["website"]) == (
        "pending", "12 Bank Road", "North Province", "049123", "https://copperquay.example")  # fmt: skip
    assert made["payment_terms"] is None and made["internal_notes"].splitlines() == [
        "Place (DMC list): Copper Quay",
        "Payment terms (DMC list): deposit 30%; balance 30 days before arrival; basis Deposit, then the balance; "
        "method Bank transfer; note in USD",
        "Website remark (DMC list): verify",
    ]
    for table in ("booking.audit_logs", "booking.supplier_import_changes", "booking.suppliers"):
        assert await admin.fetchval(f"SELECT count(*) FROM {table} t WHERE t::text LIKE '%{ACCOUNT}%'") == 0  # noqa: S608

    await _ok(await c.post(f"/supplier-lists/batches/{applied['batch']['id']}/undo", headers=maker))
    hidden = "SELECT count(*) FROM booking.suppliers WHERE hidden_at IS NOT NULL AND company_name = ANY($1)"
    assert await admin.fetchval(hidden, ["Lane Copper Quay Trails", "Lane Plain Host Co"]) == 2


@pytest.mark.parametrize("with_code", [False, True])
async def test_creating_a_stored_supplier_again_is_a_row_problem_and_the_other_rows_load(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    with_code: bool,
) -> None:
    c, cis, _, _ = client
    maker = _staff(cis, MAKER)
    tin = f"Lane Tin Harbour Tours{' Two' if with_code else ''}"
    stored = await _create(c, maker, tin)
    await _ok(await c.post(f"/suppliers/{stored['code']}/hide", json={"reason": "undone import"}, headers=maker))
    coded = {"Supplier code": stored["code"]} if with_code else {}
    zinc = f"Lane Zinc Meadow Voyages{' Two' if with_code else ''}"
    upload = _file({"Company name": tin, **coded}, {"Company name": zinc})
    counted = await _ok(await c.post("/supplier-lists", json=upload, headers=maker))
    assert counted["rows"][0]["status"] == "possible_duplicate"
    assert stored["code"] in counted["rows"][0]["create_blocked"]

    decisions = [
        {"row": 2, "match": "new", "expect": {"bucket": "possible_duplicate", "diff": [], "hides": []}},
        {"row": 3, "expect": {"bucket": "new", "diff": [], "hides": []}},
    ]
    chosen = await _ok(await c.post("/supplier-lists", json={**upload, "decisions": decisions}, headers=maker))
    body = {**upload, "decisions": decisions, "expected_sha256": counted["sha256"]}
    applied = await _ok(await c.post("/supplier-lists?dry_run=false", json=body, headers=maker))
    assert _results(applied) == _results(chosen)
    assert [r["status"] for r in applied["rows"]] == ["invalid", "new"]
    assert applied["counts"]["applied"]["created"] == 1
    count = "SELECT count(*) FROM booking.suppliers WHERE company_name = $1"
    assert await admin.fetchval(count, tin) == 1
    assert await admin.fetchval(count, zinc) == 1
