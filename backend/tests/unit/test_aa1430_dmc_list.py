"""AA-1430 without a database: the DMC list fields (shapes, filters), the DMC list workbook (template, parser, upload
safety) and the count-only sorting of its rows (new / matched / unchanged / conflicting / invalid, hidden suppliers
followed to their replacement, Replaces). Invented supplier names only."""

from __future__ import annotations

import io
from typing import Any

import pytest
from openpyxl import Workbook, load_workbook

from app.errors import Invalid
from app.suppliers import list_fields as lf
from app.suppliers import list_import as li
from app.suppliers import list_sheet as ls

HEAD = ("Supplier code", "Company name", "Country", "Countries served", "Source", "Stage", "Contact email", "Replaces")


def _book(rows: list[tuple[Any, ...]], head: tuple[str, ...] = HEAD, title: str = "DMC list") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title
    ws.append(list(head))
    for row in rows:
        ws.append(list(row))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _supplier(code: str, name: str, country: str | None = "VN", **kw: Any) -> dict[str, Any]:
    base = {
        "id": f"id-{code}",
        "code": code,
        "company_name": name,
        "country_code": country,
        "categories": ["dmc"],
        "countries_served": [],
        "specialties": [],
        "contact_email": None,
        "lead_source": None,
        "contact_stage": None,
        "hidden_at": None,
        "merged_into": None,
    }
    return {**base, **kw}


def _ctx(*suppliers: dict[str, Any]) -> li.Context:
    options = {
        "lead_source": {"trade_fair": "trade_fair", "trade fair": "trade_fair", "existing": "existing"},
        "contact_stage": {"to_contact": "to_contact", "to contact": "to_contact"},
    }
    countries = {"VN": "VN", "viet nam": "VN", "LA": "LA", "laos": "LA", "KH": "KH", "cambodia": "KH"}
    return li.Context(options, countries, list(suppliers))


def _sort(ctx: li.Context, rows: list[tuple[Any, ...]]) -> list[dict[str, Any]]:
    return [r.out() for r in li.classify(ctx, ls.parse(_book(rows), 100))]


# ── list_fields ──────────────────────────────────────────────────────────────


def test_list_fields_are_trimmed_and_deduplicated() -> None:
    out = lf.normalize(
        {
            "countries_served": ["vn", " LA ", "VN", ""],
            "specialties": ["Cycling", "cycling", "  Family  trips "],
            "lead_source": " trade_fair ",
            "contact_stage": "",
            "lead_source_note": "  Hall   3 ",
            "contact_channel2": "   ",
            "document_url": " https://example.org/a.pdf ",
        }
    )
    assert out == {
        "countries_served": ["VN", "LA"],
        "specialties": ["Cycling", "Family trips"],
        "lead_source": "trade_fair",
        "contact_stage": None,
        "lead_source_note": "Hall 3",
        "contact_channel2": None,
        "document_url": "https://example.org/a.pdf",
    }


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"countries_served": ["VNM"]}, "invalid_countries_served"),
        (
            {
                "countries_served": [f"A{chr(65 + i % 26)}" for i in range(26)]
                + ["B" + chr(65 + i) for i in range(26)]
                + ["C" + chr(65 + i) for i in range(9)]
            },
            "invalid_countries_served",
        ),  # fmt: skip
        ({"specialties": ["x" * 61]}, "invalid_specialties"),
        ({"specialties": [f"s{i}" for i in range(21)]}, "invalid_specialties"),
        ({"lead_source": "Trade Fair"}, "invalid_lead_source"),
        ({"document_url": "ftp://example.org"}, "invalid_document_url"),
        ({"lead_source_note": "n" * 201}, "lead_source_note_too_long"),
    ],
)
def test_list_fields_refuse_bad_shapes(body: dict[str, Any], code: str) -> None:
    with pytest.raises(Invalid) as err:
        lf.normalize(dict(body))
    assert err.value.code == code


def test_filters_leave_hidden_out_by_default_and_match_served_countries() -> None:
    where: list[str] = []
    args: list[Any] = []

    def add(fragment: str, value: Any) -> None:
        args.append(value)
        where.append(fragment.replace("{p}", f"${len(args)}"))

    lf.filters(add, where, hidden=None, serves="la")
    assert where == ["s.hidden_at IS NULL", "(s.country_code = $1 OR s.countries_served @> ARRAY[$1]::text[])"]
    assert args == ["LA"]
    where.clear()
    lf.filters(add, where, hidden="include", serves=None)
    assert where == []
    lf.filters(add, where, hidden="only", serves=None)
    assert where == ["s.hidden_at IS NOT NULL"]
    with pytest.raises(Invalid):
        lf.filters(add, where, hidden="all", serves=None)


def test_codes_wanted_and_held_by_kind() -> None:
    assert lf.wanted_codes({"lead_source": "referral", "contact_stage": None}) == {"lead_source": {"referral"}}
    assert lf.held_codes({"lead_source": "existing"}) == {"lead_source": {"existing"}, "contact_stage": set()}
    assert lf.held_codes(None) == {"lead_source": set(), "contact_stage": set()}


# ── list_sheet ───────────────────────────────────────────────────────────────


def test_template_reads_back_as_an_empty_list() -> None:
    book = load_workbook(io.BytesIO(ls.template()))
    assert [c.value for c in book["DMC list"][1]] == list(ls.TEMPLATE_HEADERS)
    sheet = ls.parse(ls.template(), 100)
    assert sheet.rows == [] and sheet.skipped == 1


def test_parse_reads_headers_by_name_and_splits_lists() -> None:
    data = _book(
        [
            (
                None,
                "Lantern Trails",
                "Viet Nam",
                "VN; LA / KH",
                "Trade fair",
                None,
                "a@example.org",
                "SUP-000001; Old Co",
            )
        ],
        head=(*HEAD, "Shoe size"),
        title="Sheet9",
    )
    sheet = ls.parse(data, 100)
    assert sheet.ignored_headers == ["Shoe size"]
    [row] = sheet.rows
    assert row.number == 2 and not row.problems
    assert row.values["countries_served"] == ["VN", "LA", "KH"]
    assert row.values["replaces"] == ["SUP-000001", "Old Co"]
    assert row.values["lead_source"] == "Trade fair"


def test_parse_refuses_a_sheet_without_names_and_too_many_rows() -> None:
    with pytest.raises(Invalid) as err:
        ls.parse(_book([("x",)], head=("Country",)), 10)
    assert err.value.code == "supplier_list_no_name_column"
    with pytest.raises(Invalid) as err:
        ls.parse(_book([(None, f"Co {i}") for i in range(4)]), 3)
    assert err.value.code == "supplier_list_too_many_rows"
    with pytest.raises(Invalid):
        ls.parse(b"not a workbook", 10)


def test_a_formula_like_text_and_a_missing_name_are_row_problems() -> None:
    wb = load_workbook(io.BytesIO(_book([(None, "Good Co", "VN"), (None, None, "VN", None, None, None, "=x")])))
    wb.active["B2"] = "=evil"
    wb.active["B2"].data_type = "s"
    buf = io.BytesIO()
    wb.save(buf)
    rows = ls.parse(buf.getvalue(), 10).rows
    assert any("formula" in p for p in rows[0].problems)
    assert "Company name is required" in rows[1].problems


# ── list_import.classify ─────────────────────────────────────────────────────


def test_new_matched_unchanged_conflicting_and_invalid_rows() -> None:
    ctx = _ctx(
        _supplier("SUP-000001", "Riverbend Journeys", contact_email="ops@riverbend.example"),
        _supplier("SUP-000002", "Quiet Pine Travel", countries_served=["VN"], lead_source="existing"),
    )
    rows = _sort(
        ctx,
        [
            (None, "Lantern Trails", "VN", "VN, LA", "trade fair", "to contact"),
            (None, "riverbend  journeys", "VN", "LA", None, None, "OPS@riverbend.example"),
            ("SUP-000002", "Quiet Pine Travel", "VN", "VN", "existing"),
            (None, "Riverbend Journeys", "VN", None, None, None, "other@riverbend.example"),
            (None, "Ghost Co", "Atlantis"),
            (None, "Bad Source Co", "VN", None, "billboard"),
        ],
    )
    assert [r["status"] for r in rows] == ["new", "matched", "unchanged", "conflicting", "invalid", "invalid"]
    assert rows[0]["country_code"] == "VN"
    assert rows[1]["supplier_code"] == "SUP-000001" and rows[1]["changes"] == ["countries_served"]
    assert any("differs" in p for p in rows[3]["problems"])
    assert "Atlantis" in rows[4]["problems"][0]


def test_the_same_supplier_twice_is_a_conflict() -> None:
    rows = _sort(_ctx(), [(None, "Twin Peaks Tours", "VN"), (None, "twin peaks tours", "VN")])
    assert [r["status"] for r in rows] == ["new", "conflicting"]
    assert "row 2" in rows[1]["problems"][0]


def test_a_name_shared_by_two_suppliers_needs_a_code_or_country() -> None:
    ctx = _ctx(_supplier("SUP-000003", "Harbor Lights", "VN"), _supplier("SUP-000004", "Harbor Lights", "LA"))
    rows = _sort(ctx, [(None, "Harbor Lights"), (None, "Harbor Lights", "LA"), ("SUP-000099", "Harbor Lights")])
    assert [r["status"] for r in rows] == ["conflicting", "unchanged", "invalid"]
    assert rows[1]["supplier_code"] == "SUP-000004"


def test_a_hidden_supplier_is_followed_to_its_replacement() -> None:
    new = _supplier("SUP-000010", "Saffron Road DMC")
    old = _supplier("SUP-000005", "Saffron Road Old", hidden_at="t", merged_into=new["id"])
    orphan = _supplier("SUP-000006", "Lonely Hidden Co", hidden_at="t")
    rows = _sort(_ctx(new, old, orphan), [(None, "Saffron Road Old", "VN", "KH"), (None, "Lonely Hidden Co", "VN")])
    assert rows[0]["status"] == "matched" and rows[0]["supplier_code"] == "SUP-000010"
    assert "replaced by SUP-000010" in rows[0]["notes"][0]
    assert rows[1]["status"] == "conflicting"


def test_replaces_names_old_suppliers_by_code_or_exact_name() -> None:
    new = _supplier("SUP-000010", "Saffron Road DMC")
    done = _supplier("SUP-000011", "Already Mapped Co", hidden_at="t", merged_into=new["id"])
    elsewhere = _supplier("SUP-000012", "Mapped Elsewhere Co", hidden_at="t", merged_into="id-other")
    old = _supplier("SUP-000013", "Old Saffron Co")
    ctx = _ctx(new, done, elsewhere, old)
    rows = _sort(
        ctx,
        [
            ("SUP-000010", "Saffron Road DMC", None, None, None, None, None, "old saffron co; SUP-000011"),
            (None, "Fresh Co", "VN", None, None, None, None, "SUP-000013"),
            (None, "Third Co", "VN", None, None, None, None, "Nobody Co"),
            (None, "Fourth Co", "VN", None, None, None, None, "SUP-000012"),
            ("SUP-000010", "Saffron Road DMC", None, None, None, None, None, "SUP-000010"),
        ],
    )
    assert rows[0]["status"] == "matched" and rows[0]["replaces"] == ["SUP-000013"]
    assert rows[1]["status"] == "new" and rows[1]["replaces"] == ["SUP-000013"]
    assert rows[2]["status"] == "invalid"
    assert rows[3]["status"] == "conflicting"
    assert rows[4]["status"] == "invalid"


def test_counts_cover_every_status() -> None:
    ctx = _ctx(_supplier("SUP-000001", "Riverbend Journeys"))
    sheet = ls.parse(_book([(None, "New Co", "VN"), (None, "Riverbend Journeys", "VN"), (None, None, "VN")]), 10)
    counts = li._counts(sheet, li.classify(ctx, sheet))
    assert counts == {"new": 1, "matched": 0, "unchanged": 1, "conflicting": 0, "invalid": 1, "rows": 3,
                      "skipped": 0, "to_hide": 0}  # fmt: skip
