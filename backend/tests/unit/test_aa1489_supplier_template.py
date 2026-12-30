"""AA-1489: the DMC list template reads address and payment columns, and the count-only run reports every problem of a
row, with the same result as the load. No database (integration: tests/integration/test_aa1489_supplier_template.py).
Every company, place and number is invented."""

from __future__ import annotations

import io
from typing import Any

import asyncpg
import pytest
from openpyxl import load_workbook

from app.errors import Invalid
from app.routers.suppliers import SupplierFields
from app.suppliers import list_cells as lc
from app.suppliers import list_import as li
from app.suppliers import list_sheet as ls
from tests.unit.test_aa1430_dmc_list import STAFF, _book, _ctx, _supplier

HEAD = ls.TEMPLATE_HEADERS
BASE = {"Company name": "Copper Lantern Trails", "Country": "VN", "Categories": "dmc"}


def _rows(*cells: dict[str, Any]) -> list[tuple[Any, ...]]:
    return [tuple({**BASE, **c}.get(label) for label in HEAD) for c in cells]


def _context(*suppliers: dict[str, Any]) -> li.Context:
    ctx = _ctx(*suppliers)
    ctx.options["terms_basis"] = {
        "deposit_balance": "deposit_balance",
        "deposit, then the balance": "deposit_balance",
    }
    ctx.options["terms_method"] = {"bank_transfer": "bank_transfer", "bank transfer": "bank_transfer"}
    ctx.labels = {
        "terms_basis": {"deposit_balance": "Deposit, then the balance"},
        "terms_method": {"bank_transfer": "Bank transfer"},
    }
    return ctx


def _count(ctx: li.Context, *cells: dict[str, Any], decisions: dict[int, Any] | None = None) -> list[li.Result]:
    return li.classify(ctx, ls.parse(_book(_rows(*cells), HEAD), 100), decisions)


# ── The template ─────────────────────────────────────────────────────────────


def test_the_template_has_the_new_columns_and_an_example_in_every_place() -> None:
    sheet = load_workbook(io.BytesIO(ls.template()))[ls.SHEET]
    head, example = ([c.value for c in row] for row in sheet.iter_rows(min_row=1, max_row=2))
    assert {"Address", "Place", "Region", "Postal code", "Deposit", "Balance", "Payment basis", "Payment method",
            "Payment note"} <= set(head)  # fmt: skip
    assert len(ls.EXAMPLE_ROW) == len(HEAD) == len(ls.HEADERS)
    by_label = dict(zip(head, example, strict=True))
    assert (by_label["Postal code"], by_label["Deposit"], by_label["Payment basis"]) == (
        "000000", "30%", "deposit_balance")  # fmt: skip


def test_a_version_2_file_without_the_new_columns_still_loads() -> None:
    old = ("Supplier code", "Company name", "Country", "Categories", "Notes")
    data = _book([(None, "Copper Lantern Trails", "VN", "dmc", "met at a fair")], old, version=2)
    [row] = li.classify(_context(), ls.parse(data, 10))
    assert row.status == "new" and row.payload["internal_notes"] == "met at a fair" and row.note_lines == []
    with pytest.raises(Invalid):
        ls.parse(_book([(None, "Copper Lantern Trails", "VN", "dmc", None)], old, version=4), 10)


def test_the_length_limits_are_those_of_the_supplier_form() -> None:
    for name, limit in lc.MAX_LENGTH.items():
        [found] = [
            m.max_length
            for m in [
                *SupplierFields.model_fields[name].metadata,
                *_inner(SupplierFields.model_fields[name].annotation),
            ]
            if getattr(m, "max_length", None)
        ]
        assert found == limit, name


def _inner(annotation: Any) -> list[Any]:
    found: list[Any] = []
    for arg in getattr(annotation, "__args__", ()):
        for meta in getattr(arg, "__metadata__", ()):
            found += getattr(meta, "metadata", [meta])
    return found


# ── Address and payment columns ──────────────────────────────────────────────


def test_address_columns_fill_the_fields_and_the_terms_go_to_the_notes() -> None:
    [row] = _count(
        _context(),
        {"Address": "12 Bank Road, Copper Quay 049123", "Place": "Copper Quay", "Region": "North Bank",
         "Postal code": 49123, "Deposit": 0.3, "Balance": "30 days before arrival",
         "Payment basis": "Deposit, then the balance", "Payment method": "bank_transfer", "Payment note": "in USD",
         "Notes": "met at a fair"},
    )  # fmt: skip
    assert row.status == "new" and not row.notes
    assert (row.payload["address"], row.payload["region"], row.payload["postal_code"]) == (
        "12 Bank Road, Copper Quay 049123", "North Bank", "49123")  # fmt: skip
    assert row.payload["internal_notes"].splitlines() == [
        "met at a fair",
        "Place (DMC list): Copper Quay",
        "Payment terms (DMC list): deposit 30%; balance 30 days before arrival; basis Deposit, then the balance; "
        "method Bank transfer; note in USD",
    ]
    assert "payment_terms" not in row.payload and "place" not in row.payload  # terms: contracts only (AA-1362)
    assert row.out()["note_lines"] == row.payload["internal_notes"].splitlines()[1:]


@pytest.mark.parametrize(
    ("cell", "read"),
    [("30%", "30%"), ("30", "30%"), ("0.3", "30%"), ("12,5 %", "12.5%"), ("0", "0%"), ("100", "100%"),
     ("1%", "1%"), ("0.125", "12.5%"), ("0,125", "12.5%"), ("33.33", "33.33%"), ("12,500 %", "12.5%"),
     ("USD 1,500", "USD 1,500"), ("30.12.2027", "30.12.2027"), ("USD 500 per group", "USD 500 per group")],
)  # fmt: skip
def test_a_share_is_a_percentage_or_the_words_given(cell: str, read: str) -> None:
    assert lc.share(cell) == read


@pytest.mark.parametrize(
    "cell", ["1", "500", "-30", "130%", "1,500", "2,000", "30.000", "1 500", "1,500,000", "1.500,50"]
)
def test_an_unclear_share_is_refused(cell: str) -> None:
    with pytest.raises(ValueError):
        lc.share(cell)


def test_an_unknown_payment_choice_is_a_row_problem() -> None:
    [row] = _count(_context(), {"Payment basis": "whenever", "Payment method": "shells", "Deposit": 1})
    assert row.status == "invalid"
    assert [p.split(":")[0] for p in row.problems] == ["Deposit", "Payment basis", "Payment method"]


def test_a_matched_supplier_keeps_its_notes_and_a_second_run_changes_nothing() -> None:
    stored = _supplier(
        "SUP-000011", "Copper Lantern Trails", categories=["dmc"], internal_notes="old friend\nof the house"
    )
    cells = {"Deposit": "30%", "Place": "Copper Quay"}
    [row] = _count(_context(stored), cells)
    [diff] = [d for d in row.diff if d["field"] == "internal_notes"]
    assert diff["kind"] == "add" and diff["new"].startswith("old friend\nof the house\nPlace (DMC list): Copper Quay")
    [again] = _count(_context({**stored, "internal_notes": diff["new"]}), cells)
    assert again.status == "unchanged"
    [changed] = _count(_context({**stored, "internal_notes": diff["new"]}), {**cells, "Deposit": "40%"})
    [diff] = changed.diff
    assert diff["kind"] == "replace" and "deposit 40%" in diff["new"] and "deposit 30%" not in diff["new"]
    li.plan([changed], {})
    assert changed.writes == {}  # a stored line is replaced only when the person chose it


# ── Categories ───────────────────────────────────────────────────────────────


def test_a_blank_category_is_reported_never_defaulted() -> None:
    known = _supplier("SUP-000012", "Tin Harbour Tours", categories=["guide"])
    blank, matched = _count(
        _context(known), {"Categories": None}, {"Company name": "Tin Harbour Tours", "Categories": None}
    )
    assert blank.status == "invalid" and blank.problems == [li.NO_CATEGORY]
    assert matched.supplier is known and "categories" not in matched.payload and not matched.problems


def test_a_blank_category_is_reported_next_to_the_other_problems_of_the_row() -> None:
    [row] = _count(
        _context(), {"Categories": None, "Contact email": "nobody", "Website": "to be found", "Country": "QQ"}
    )
    assert row.status == "invalid" and len(row.problems) == 4 and row.problems[-1] == li.NO_CATEGORY


# ── Website and lengths ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("cell", "url", "remark"),
    [
        ("https://copper.example/a?b=1", "https://copper.example/a?b=1", None),
        ("http://copper.example", "http://copper.example", None),
        ("copper.example", "https://copper.example", None),
        ("www.copper-quay.example/en", "https://www.copper-quay.example/en", None),
        ("copper.example (verify)", "https://copper.example", "verify"),
        ("copper.example(verify)", "https://copper.example", "verify"),
        ("https://copper.example - verify the domain", "https://copper.example", "verify the domain"),
        ("VERIFY: copper.example.", "https://copper.example", "VERIFY"),
        ("desk@copper.example or www.copper.example", "https://www.copper.example", "desk@copper.example or"),
        ("tin.example / https://copper.example", "https://copper.example", "tin.example"),
    ],
)
def test_the_website_keeps_the_address_and_moves_the_remark(cell: str, url: str, remark: str | None) -> None:
    assert lc.website(cell) == (url, remark)


@pytest.mark.parametrize(
    "cell", ["verify", "desk@copper.example", "john.smith@copper.example", "n/a", "http//copper.example", "copper"]
)
def test_a_cell_without_an_address_gives_none(cell: str) -> None:
    assert lc.website(cell) == (None, None)


def test_website_and_name_are_checked_in_the_count() -> None:
    good, none, long_name = _count(
        _context(),
        {"Website": "copper.example (verify)"},
        {"Company name": "Tin Harbour Tours", "Website": "verify"},
        {"Company name": "N" * 201, "Address": "A" * 501},
    )
    assert good.status == "new" and good.payload["website"] == "https://copper.example"
    assert good.payload["internal_notes"] == "Website remark (DMC list): verify"
    assert good.notes == ["Website: read as https://copper.example; the rest of the cell goes to the notes"]
    assert none.status == "invalid" and none.problems == ["Website: no web address can be read in 'verify'"]
    assert long_name.status == "invalid" and long_name.problems == [
        "Company name: at most 200 characters (this cell has 201)",
        "Address: at most 500 characters (this cell has 501)",
    ]


# ── Bank details ─────────────────────────────────────────────────────────────


def test_the_note_names_the_cells_with_bank_details_and_never_shows_them() -> None:
    [row] = _count(
        _context(),
        {"Notes": "bank account no 5550001112223", "Payment note": "pay 5550001112223", "Address": "IBAN 5550001112223",
         "Payment method": "bank 5550001112223", "Website": "copper.example bank acct 5550001112223",
         "Specialties": "cycling; swift 5550001112223"},
    )  # fmt: skip
    assert row.status == "new" and "5550001112223" not in str(row.out()) + str(row.payload)
    [note] = row.notes
    named = {"Notes", "Payment note", "Address", "Payment method", "Website", "Specialties"}
    assert set(note.removeprefix("Bank details ignored in ").split(":")[0].split(", ")) == named


@pytest.mark.parametrize(
    ("column", "text"),
    [("address", "5 Bank Street 049123"), ("terms_note", "from 2027-01-31, 30 days"), ("deposit", "USD 1500000"),
     ("tax_code", "VN0123456789012"), ("contact_phone", "+84 912 345 678"), ("terms_method", "Bank transfer"),
     ("terms_method", "BANK TRANSFER"), ("terms_note", "30% by BANK TRANSFER"),
     ("internal_notes", "BANK TRANSFER ONLY"),
     ("terms_note", "DEPOSITS BY BANK TRANSFER, CUSTOMER PAYS THE FEE"),
     ("terms_note", "Bank draft or SWIFT transfer; rates 2026-2027"), ("terms_note", "bank transfer, season 2026-27"),
     ("terms_note", "bank transfer before 2027-01-31"), ("internal_notes", "bank transfer by 31.01.2027.")],
)  # fmt: skip
def test_ordinary_cells_are_not_bank_details(column: str, text: str) -> None:
    assert not lc.bank_details(column, text)


@pytest.mark.parametrize("column", ["terms_method", "terms_note", "internal_notes"])
@pytest.mark.parametrize(
    "text",
    ["BANK TRANSFER ZZQAVN22", "BANK TRANSFER TO ZZQAVNQX", "Swift ZZQAVNQXZZZ", "BANK TRANSFER 5550001112223",
     "bank transfer to 555 000 1112", "bank transfer to 2026-2027-5550", "bank transfer to 555 2026-2027",
     "bank transfer to 2026-2027 555", "bank transfer 2026-2027, account 5550001112", "bank acct 20262027"],
)  # fmt: skip
def test_a_code_or_an_account_next_to_the_words_bank_transfer_is_still_dropped(column: str, text: str) -> None:
    assert lc.bank_details(column, text)


# ── A possible duplicate that cannot be created ──────────────────────────────


def _hidden() -> dict[str, Any]:
    return _supplier("SUP-000013", "Copper Lantern Trails", hidden_at="2026-12-01T00:00:00Z", hidden_reason="undone")


def test_a_row_equal_to_a_stored_supplier_cannot_be_created_again() -> None:
    [row] = _count(_context(_hidden()), {})
    assert row.status == "possible_duplicate" and "SUP-000013 already has this name" in str(row.create_blocked)
    decisions = {2: {"match": "new", "expect": row.shown()}}
    [chosen] = results = _count(_context(_hidden()), {}, decisions=decisions)
    assert chosen.status == "invalid" and chosen.problems == [row.create_blocked]
    li.plan(results, decisions)  # what was shown still holds: no 409, the row is left out
    assert chosen.action == "none"
    [linked] = _count(_context(_hidden()), {}, decisions={2: {"match": "SUP-000013"}})
    assert linked.status == "matched" and linked.create_blocked is None


@pytest.mark.parametrize(
    ("cells", "reason"),
    [({}, "SUP-000013 already has this name"),
     ({"Company name": "Tin Harbour Tours", "Categories": None}, "Categories is blank")],
)  # fmt: skip
def test_the_code_of_a_hidden_supplier_does_not_hide_why_a_new_one_is_refused(
    cells: dict[str, Any], reason: str
) -> None:
    cells = {"Supplier code": "SUP-000013", **cells}
    [row] = _count(_context(_hidden()), cells)
    assert row.status == "possible_duplicate" and reason in str(row.create_blocked)
    decisions = {2: {"match": "new", "expect": row.shown()}}
    [chosen] = results = _count(_context(_hidden()), cells, decisions=decisions)
    assert chosen.status == "invalid" and chosen.problems == [row.create_blocked]
    li.plan(results, decisions)
    assert chosen.action == "none"
    [linked] = _count(_context(_hidden()), cells, decisions={2: {"match": "SUP-000013"}})
    assert linked.status == "matched" and linked.unhide and not linked.problems


def test_the_code_of_a_hidden_supplier_with_a_free_name_can_be_created_and_an_unknown_code_has_one_problem() -> None:
    [free] = _count(
        _context(_hidden()),
        {"Supplier code": "SUP-000013", "Company name": "Tin Harbour Tours"},
        decisions={2: {"match": "new"}},
    )
    assert free.status == "new" and free.create_blocked is None
    [unknown] = _count(_context(_hidden()), {"Supplier code": "SUP-000099", "Categories": None})
    assert unknown.problems == ["Supplier code SUP-000099 does not exist"]


def test_a_similar_name_without_a_category_says_it_before_the_choice() -> None:
    near = _supplier("SUP-000014", "Copper Lantern Trail")
    [row] = _count(_context(near), {"Categories": None})
    assert row.status == "possible_duplicate" and row.create_blocked == li.NO_CATEGORY
    [free] = _count(_context(near), {}, decisions={2: {"match": "new"}})
    assert free.status == "new" and free.create_blocked is None


def test_a_country_the_load_would_refuse_is_not_offered() -> None:
    stored = _supplier("SUP-000015", "Tin Harbour Tours", contact_email="desk@tin.example")
    twin = _supplier("SUP-000016", "Tin Harbour Tours", "LA")
    placed = {**stored, "destination_id": "00000000-0000-4000-8000-000000000001"}
    cells = {"Company name": "Tin Harbour Tours", "Country": "LA", "Contact email": "desk@tin.example"}
    for ctx in (_context(stored, twin), _context(placed)):
        [row] = _count(ctx, cells)
        assert row.supplier is not None and row.supplier["code"] == "SUP-000015"
        assert "country_code" not in row.changes and row.notes[-1].startswith("Country: stays VN")


# ── The load ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_value_only_the_database_refuses_names_its_row_not_the_value(monkeypatch: pytest.MonkeyPatch) -> None:
    async def create(conn: Any, staff: Any, payload: dict[str, Any]) -> dict[str, Any]:
        raise asyncpg.CheckViolationError("row (secret value) is refused")

    monkeypatch.setattr(li.service, "create_supplier", create)
    results = _count(_context(), {})
    li.plan(results, {})
    with pytest.raises(Invalid) as err:
        await li.apply(None, STAFF, results, None)  # type: ignore[arg-type]
    assert err.value.code == "supplier_list_row_refused" and "row 2" in err.value.message
    assert "secret" not in err.value.message and err.value.__suppress_context__
