"""AA-1489 without a database: bk-115 renumbered the suppliers, so a code written before it can name another company
today. The DMC list never hides a supplier from such a code, a count made before the renumbering is not applied after
it, and a sister company in another country or a hidden supplier is told apart by the row. Invented names only."""

from __future__ import annotations

import io
from typing import Any

import pytest
from openpyxl import load_workbook

from app.errors import ServiceError
from app.suppliers import code_series
from app.suppliers import list_import as li
from app.suppliers import list_match as lm
from app.suppliers import list_sheet as ls
from tests.unit.test_aa1430_dmc_list import _book, _ctx, _supplier

OLD, NEW = code_series.FIRST, code_series.RENUMBERED
Row = tuple[Any, ...]


def _results(ctx: li.Context, row: Row, mark: str | None = None, decisions: Any = None) -> list[li.Result]:
    results = li.classify(ctx, ls.parse(_book([row], series=mark), 10), decisions)
    li.plan(results, decisions or {})
    return results


def _replacing(ref: str) -> Row:
    return (None, "Fresh Lagoon Co", "VN", None, None, None, None, ref)


# ── The Replaces column ──────────────────────────────────────────────────────


def _database(series: str) -> li.Context:
    ctx = _ctx(_supplier("SUP-000013", "Old Saffron Co"), _supplier("SUP-000014", "Granite Bay Holidays"))
    ctx.code_series = series
    return ctx


@pytest.mark.parametrize("mark", [None, OLD])
@pytest.mark.parametrize("ref", ["SUP-000014", " sup-000014 ", "SUP-000999"])
def test_a_replaces_code_of_the_old_series_hides_nobody(mark: str | None, ref: str) -> None:
    [row] = _results(_database(NEW), _replacing(ref), mark)
    assert row.status == "invalid" and row.replaces == [] and row.action == "none"
    assert row.problems == [li.OLD_REPLACES]


def test_a_cell_with_several_old_codes_says_it_once() -> None:
    [row] = _results(_database(NEW), _replacing("SUP-000013; SUP-000014"))
    assert row.problems == [li.OLD_REPLACES]


@pytest.mark.parametrize(("mark", "series"), [(None, OLD), (OLD, OLD), (NEW, NEW)])
def test_a_replaces_code_of_the_current_series_works(mark: str | None, series: str) -> None:
    [row] = _results(_database(series), _replacing("SUP-000013"), mark)
    assert row.status == "new" and [s["code"] for s in row.replaces] == ["SUP-000013"]


@pytest.mark.parametrize("mark", [None, OLD, NEW])
def test_an_exact_company_name_works_in_every_file(mark: str | None) -> None:
    [row] = _results(_database(NEW), _replacing("old saffron co"), mark)
    assert row.status == "new" and [s["code"] for s in row.replaces] == ["SUP-000013"]


def test_the_blank_list_says_its_series() -> None:
    data = ls.template(NEW)
    assert load_workbook(io.BytesIO(data))[code_series.SERIES_SHEET].sheet_state == "hidden"
    assert ls.parse(data, 10).code_series == NEW and ls.parse(_book([]), 10).code_series == OLD


# ── Counted before the renumbering, applied after it ─────────────────────────


def test_a_count_from_before_the_renumbering_is_not_applied_after_it() -> None:
    """The same two codes, the companies behind them swapped: the code alone would look unchanged."""
    before = _ctx(
        _supplier("SUP-000013", "Old Saffron Co", id="id-a"), _supplier("SUP-000014", "Granite Bay Holidays", id="id-b")
    )
    after = _ctx(
        _supplier("SUP-000014", "Old Saffron Co", id="id-a"), _supplier("SUP-000013", "Granite Bay Holidays", id="id-b")
    )
    [counted] = _results(before, _replacing("SUP-000013"))
    assert counted.out()["hide_ids"] == counted.shown()["hides"] == ["id-a"]
    decisions = {2: {"row": 2, "expect": counted.shown()}}
    assert _results(before, _replacing("SUP-000013"), decisions=decisions)[0].action == "create"
    with pytest.raises(ServiceError) as err:
        _results(after, _replacing("SUP-000013"), decisions=decisions)
    assert err.value.code == "supplier_list_changed_since_count" and err.value.status_code == 409


def test_a_re_pointed_supplier_is_compared_by_id_too() -> None:
    old = _supplier("SUP-000013", "Old Saffron Co", id="id-b")
    pointer = _supplier("SUP-000015", "Older Saffron Co", id="id-a", hidden_at="t", merged_into="id-b")
    [row] = _results(_ctx(old, pointer), _replacing("SUP-000013"))
    assert row.shown()["hides"] == ["id-a", "id-b"]


# ── Sister companies: one name in two countries ──────────────────────────────

ROW_VN = ("SUP-000021", "Willow Creek DMC", "VN")


def test_a_code_of_the_sister_company_in_another_country_waits_for_the_person() -> None:
    named = _supplier("SUP-000021", "Willow Creek DMC", "LA")
    sister = _supplier("SUP-000004", "Willow Creek DMC Co., Ltd", "VN")
    [row] = _results(_ctx(named, sister), ROW_VN)
    assert row.status == "possible_duplicate" and row.supplier is None and row.writes == {}
    assert [c["code"] for c in row.candidates] == ["SUP-000004", "SUP-000021"]
    assert "SUP-000021 is Willow Creek DMC (LA), not Willow Creek DMC (VN)" in row.notes[0]


def test_the_sister_is_offered_when_the_mail_domain_finds_only_the_named_one() -> None:
    named = _supplier("SUP-000021", "Willow Creek DMC", "LA", contact_email="desk@willow.example")
    sister = _supplier("SUP-000004", "Willow Creek DMC", "VN")
    [row] = _results(_ctx(named, sister), (*ROW_VN, None, None, None, "sales@willow.example"))
    assert {c["code"] for c in row.candidates} == {"SUP-000004", "SUP-000021"}


@pytest.mark.parametrize(
    ("named", "others"),
    [
        (_supplier("SUP-000021", "Willow Creek DMC", "LA"), []),  # nobody else has the name: the country is a change
        (_supplier("SUP-000021", "Willow Creek DMC", "LA"), [_supplier("SUP-000004", "Willow Creek DMC", "KH")]),
        (_supplier("SUP-000021", "Willow Creek DMC", None), [_supplier("SUP-000004", "Willow Creek DMC", "VN")]),
        (
            _supplier("SUP-000021", "Willow Creek DMC", "LA"),  # the namesake was replaced by the named supplier
            [_supplier("SUP-000004", "Willow Creek DMC", "VN", hidden_at="t", merged_into="id-SUP-000021")],
        ),
    ],
)
def test_the_code_still_matches_without_a_sister_in_the_rows_country(
    named: dict[str, Any], others: list[dict[str, Any]]
) -> None:
    [row] = _results(_ctx(named, *others), ROW_VN)
    assert row.candidates == [] and row.supplier is not None and row.supplier["code"] == "SUP-000021"


def test_a_row_without_a_known_country_is_judged_by_its_name() -> None:
    named, sister = _supplier("SUP-1", "Willow Creek DMC", "LA"), _supplier("SUP-2", "Willow Creek DMC", "VN")
    cfg = lm.Settings(85, frozenset())
    assert lm.same_company("Willow Creek", None, named, [named, sister], cfg)
    assert not lm.same_company("Willow Creek", "VN", named, [named, sister], cfg)


# ── The code of a hidden supplier without a replacement ──────────────────────


def test_a_code_of_another_hidden_supplier_offers_the_rows_own_company_first() -> None:
    hidden = _supplier("SUP-000021", "Granite Bay Holidays", hidden_at="t")
    right = _supplier("SUP-000004", "Willow Creek DMC")
    [row] = _results(_ctx(hidden, right), ROW_VN)
    assert row.status == "possible_duplicate"
    assert [(c["code"], c["hidden"]) for c in row.candidates] == [("SUP-000004", False), ("SUP-000021", True)]
    assert "SUP-000021 is Granite Bay Holidays (VN), not Willow Creek DMC (VN)" in row.notes[0]
    assert not any("matches the hidden supplier" in n for n in row.notes)


def test_a_code_of_the_rows_own_hidden_supplier_still_offers_to_show_it_again() -> None:
    [row] = _results(_ctx(_supplier("SUP-000021", "Willow Creek DMC", hidden_at="t")), ROW_VN)
    assert [(c["code"], c["hidden"]) for c in row.candidates] == [("SUP-000021", True)]
    assert "matches the hidden supplier SUP-000021" in row.notes[0]
