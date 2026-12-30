"""AA-1430 review minors (two independent reviews, 18/12) without a database: consent drift (apply refuses a row that
changed since the count), the locked read of apply, placeholder tax codes, bank values in free-text cells, request
bounds, a hidden supplier offered to show again, and the batch counts taken from what was written. Invented names."""

from __future__ import annotations

from typing import Any

import pytest

from app.errors import ServiceError
from app.suppliers import list_import as li
from app.suppliers import list_match as lm
from app.suppliers import list_sheet as ls
from tests.unit.test_aa1430_dmc_list import FULL, STAFF, _book, _ctx, _fake_batch, _sort, _supplier

# ── review 18/12: consent drift, locks, placeholder tax codes, bank text, bounds, hidden candidates, real counts ───


def _classified(ctx: li.Context, rows: list[tuple[Any, ...]], decisions: dict[int, Any]) -> list[li.Result]:
    results = li.classify(ctx, ls.parse(_book(rows, FULL), 10), decisions)
    li.plan(results, decisions)
    return results


def test_apply_refuses_a_row_that_changed_since_the_count() -> None:
    stored = _supplier("SUP-000071", "Riverbend Journeys", contact_email="ops@riverbend.example", website=None)
    row = [("SUP-000071", "Riverbend Journeys", "VN", "new@riverbend.example", None, None, "https://riverbend.example")]
    [counted] = li.classify(_ctx(stored), ls.parse(_book(row, FULL), 10))
    shown = counted.shown()
    assert shown == {"bucket": "matched", "diff": ["contact_email:replace", "website:fill"], "hides": []}
    ok = _classified(_ctx(stored), row, {2: {"row": 2, "update": ["website"], "expect": shown}})
    assert ok[0].writes == {"website": "https://riverbend.example"}
    moved = _supplier("SUP-000071", "Riverbend Journeys", contact_email="ops@riverbend.example",
                      website="https://old.example")  # someone filled the website meanwhile: now a replace  # fmt: skip
    with pytest.raises(ServiceError) as err:
        _classified(_ctx(moved), row, {2: {"row": 2, "update": ["website"], "expect": shown}})
    assert err.value.code == "supplier_list_changed_since_count" and err.value.status_code == 409
    two = [*row, (None, "Fresh Cove Co", "VN")]
    with pytest.raises(ServiceError):  # once one decision says what was shown, every row needs one
        _classified(_ctx(stored), two, {2: {"row": 2, "update": ["website"], "expect": shown}})
    dup = _supplier("SUP-000072", "Fresh Cove Travel Adventures")
    counted_new = {"row": 3, "expect": {"bucket": "new", "diff": [], "hides": []}}
    with pytest.raises(ServiceError):  # counted new, now a possible duplicate
        _classified(_ctx(stored, _supplier("SUP-000073", "Fresh Cove Co Ltd")), two,
                    {2: {"row": 2, "update": ["website"], "expect": shown}, 3: counted_new})  # fmt: skip
    assert dup["code"] == "SUP-000072"


@pytest.mark.asyncio
async def test_apply_reads_the_suppliers_locked() -> None:
    seen: list[str] = []

    class Conn:
        async def fetch(self, sql: str, *args: Any) -> list[Any]:
            seen.append(sql)
            return []

        async def fetchval(self, sql: str, *args: Any) -> Any:
            seen.append(sql)
            return True

    async def settings(conn: Any) -> lm.Settings:
        return lm.Settings(85, frozenset())

    import app.suppliers.list_match as match_module

    original = match_module.settings
    match_module.settings = settings  # type: ignore[assignment]
    try:
        ctx = await li.context(Conn(), lock=True)  # type: ignore[arg-type]
        await li.context(Conn())  # type: ignore[arg-type]
    finally:
        match_module.settings = original  # type: ignore[assignment]
    assert ctx.code_series == "2" and "supplier_test_code_seq" in seen[-1]  # read after the codes (AA-1489)
    supplier_reads = [s for s in seen if "booking.suppliers s" in s]
    assert supplier_reads[0].endswith("ORDER BY s.id FOR UPDATE OF s") and "FOR UPDATE" not in supplier_reads[1]
    assert "updated_at > $2" in li.list_batches.CHANGED_SINCE and "audit_logs" in li.list_batches.CHANGED_SINCE


def test_placeholder_tax_codes_are_never_a_match_key() -> None:
    for placeholder in ("N/A", "NA", "0", "000000", "-", "1234", "NONE YET"):
        assert lm.tax_key(placeholder) == "", placeholder
    assert lm.tax_key("0312-345") == "0312345"
    shared = _supplier("SUP-000081", "Other Name Co", tax_code="N/A")
    [row] = _sort(_ctx(shared), [(None, "Brand New Trails", "VN", None, None, "N/A")], head=FULL)
    assert row["status"] == "new" and row["matched_by"] is None


def test_bank_details_in_free_text_cells_are_dropped() -> None:
    head = ("Supplier code", "Company name", "Country", "Notes", "Second channel", "Source note")
    data = _book(
        [
            (None, "Iban Co", "VN", "pay to VN12 3456 7890 1234 5678 90", "WhatsApp +84 912 345 678", "Fair hall 3"),
            (None, "Swift Co", "VN", "met at the fair", None, "bank BFTVVNVX acct 0071000123456"),
            (None, "Plain Co", "VN", "call 0912 345 678 after 5 pm", "LINE @plain", "Stand B12"),
        ],
        head,
    )
    rows = ls.parse(data, 10).rows
    assert rows[0].bank_ignored and "internal_notes" not in rows[0].values
    assert rows[0].values["contact_channel2"] == "WhatsApp +84 912 345 678"  # a phone without a bank word stays
    assert rows[1].bank_ignored and "lead_source_note" not in rows[1].values
    assert not rows[2].bank_ignored and rows[2].values["internal_notes"].startswith("call")
    out = [r.out() for r in li.classify(_ctx(), ls.parse(data, 10))]
    assert "7890" not in str(out) and "0071000123456" not in str(out) and ls.bank_note(["Notes"]) in out[0]["notes"]


def test_decision_and_filename_bounds() -> None:
    from pydantic import ValidationError

    from app.routers.suppliers import SupplierListDecision, SupplierListUpload

    SupplierListDecision(row=2, update=["website"] * 40)
    with pytest.raises(ValidationError):
        SupplierListDecision(row=2, update=["website"] * 41)
    with pytest.raises(ValidationError):
        SupplierListDecision(row=2, update=["x" * 41])
    SupplierListUpload(data_base64="abcd", filename="DMC list 2026 (fair).xlsx")
    for bad in ("evil\x00.xlsx", "line\nbreak.xlsx", "tab\t.xlsx"):
        with pytest.raises(ValidationError):
            SupplierListUpload(data_base64="abcd", filename=bad)


@pytest.mark.asyncio
async def test_linking_a_hidden_supplier_shows_it_again_and_counts_what_was_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hidden = _supplier("SUP-000091", "Kestrel Bay Voyages", hidden_at="t", hidden_by="u-1",
                       hidden_reason="Undone DMC list import 1234abcd")  # fmt: skip
    ctx = _ctx(hidden, _supplier("SUP-000092", "Quiet Pine Travel", website="https://pine.example"))
    calls: list[tuple[str, str]] = []

    async def max_rows(conn: Any) -> int:
        return 100

    async def context(conn: Any, *, lock: bool = False, include_test: bool = False) -> li.Context:
        return ctx

    async def unhide(conn: Any, staff: Any, ref: str) -> dict[str, Any]:
        calls.append(("unhide", ref))
        return {}

    async def update(conn: Any, staff: Any, ref: str, changes: dict[str, Any]) -> dict[str, Any]:
        calls.append(("update", ref))
        return {"changed": []}  # the stored value already equals the new one: not an update

    async def record(conn: Any, **kw: Any) -> None:
        calls.append(("audit", kw["summary"]))

    recs = _fake_batch(monkeypatch)
    monkeypatch.setattr(li.rate_sheet, "max_rows", max_rows)
    monkeypatch.setattr(li, "context", context)
    monkeypatch.setattr(li.hiding, "unhide", unhide)
    monkeypatch.setattr(li.service, "update_supplier", update)
    monkeypatch.setattr(li.audit, "record", record)
    data = _book([(None, "Kestrel Bay Voyages", "VN"), ("SUP-000092", "Quiet Pine Travel", "VN", None, None, None,
                   "https://pine.example/new")], FULL)  # fmt: skip
    counted = await li.run(None, STAFF, data, dry_run=True)  # type: ignore[arg-type]
    assert counted["rows"][0]["bucket"] == "possible_duplicate" and counted["rows"][0]["candidates"][0]["hidden"]
    decisions = [
        {
            "row": 2,
            "match": "SUP-000091",
            "update": [],
            "expect": {"bucket": "possible_duplicate", "diff": [], "hides": []},
        },
        {"row": 3, "update": ["website"], "expect": {"bucket": "matched", "diff": ["website:replace"], "hides": []}},
    ]
    out = await li.run(None, STAFF, data, dry_run=False, expected_sha256=counted["sha256"], decisions=decisions)  # type: ignore[arg-type]
    assert ("unhide", "id-SUP-000091") in calls and out["rows"][0]["unhide"] is True
    assert out["counts"]["applied"]["updated"] == 0 and out["counts"]["applied"]["shown_again"] == 1
    assert [r[2] for r in recs[0].rows] == ["hidden"] and recs[0].rows[0][4] == {"hidden_at": None}
    assert any(c[0] == "audit" and "0 updated" in c[1] for c in calls)
