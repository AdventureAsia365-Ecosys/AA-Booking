"""AA-1430 without a database: the DMC list fields (shapes, filters), the DMC list workbook (template, parser, upload
safety, template version, bank columns, row shapes), the duplicate keys (tax code, e-mail domain, cleaned name,
similar names as possible duplicates), the count-only sorting of its rows (new / matched / unchanged / possible
duplicate / conflicting / invalid, field diffs, hidden suppliers followed to their replacement, Replaces), the per-row
decisions of apply and the apply right. Invented supplier names only."""

from __future__ import annotations

import io
from typing import Any

import pytest
from openpyxl import Workbook, load_workbook

from app.auth.staff import Staff
from app.errors import Invalid, ServiceError
from app.suppliers import hiding
from app.suppliers import list_fields as lf
from app.suppliers import list_import as li
from app.suppliers import list_match as lm
from app.suppliers import list_sheet as ls

HEAD = ("Supplier code", "Company name", "Country", "Countries served", "Source", "Stage", "Contact email", "Replaces")


def _book(
    rows: list[tuple[Any, ...]],
    head: tuple[str, ...] = HEAD,
    title: str = "DMC list",
    version: int | None = ls.TEMPLATE_VERSION,
) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title
    ws.append(list(head))
    for row in rows:
        ws.append(list(row))
    if version is not None:
        mark = wb.create_sheet(ls.TEMPLATE_SHEET)
        mark.append([ls.TEMPLATE_MARK, version])
        mark.sheet_state = "hidden"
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
        "tax_code": None,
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
    return li.Context(options, countries, list(suppliers), lm.Settings(85, frozenset({"gmail.com", "yahoo.com"})))


def _sort(
    ctx: li.Context, rows: list[tuple[Any, ...]], head: tuple[str, ...] = HEAD, decisions: dict[int, Any] | None = None
) -> list[dict[str, Any]]:
    return [r.out() for r in li.classify(ctx, ls.parse(_book(rows, head), 100), decisions)]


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
    assert err.value.code == "supplier_list_template" and "Company name" in err.value.message
    with pytest.raises(Invalid) as err:
        ls.parse(_book([(None, f"Co {i}", "VN") for i in range(4)]), 3)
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
    assert rows[1]["matched_by"] == "email_domain"
    assert rows[3]["problems"] == ["the same supplier as row 3"]
    assert "Atlantis" in rows[4]["problems"][0]


def test_the_same_supplier_twice_is_a_conflict() -> None:
    rows = _sort(_ctx(), [(None, "Twin Peaks Tours", "VN"), (None, "twin peaks tours", "VN")])
    assert [r["status"] for r in rows] == ["new", "conflicting"]
    assert "row 2" in rows[1]["problems"][0]


def test_a_name_shared_by_two_suppliers_is_a_possible_duplicate() -> None:
    ctx = _ctx(
        _supplier("SUP-000003", "Harbor Lights", "VN"),
        _supplier("SUP-000004", "Harbor Lights", "LA"),
        _supplier("SUP-000005", "Harbor Lights Co., Ltd", None),
    )
    rows = _sort(ctx, [(None, "Harbor Lights", "VN"), ("SUP-000004", "Harbor Lights", "LA"), ("SUP-000099", "X", "VN")])
    assert [r["status"] for r in rows] == ["possible_duplicate", "unchanged", "invalid"]
    assert {c["code"] for c in rows[0]["candidates"]} == {"SUP-000003", "SUP-000005"}
    assert rows[0]["supplier_code"] is None  # never merged on its own
    assert rows[1]["supplier_code"] == "SUP-000004" and rows[1]["matched_by"] == "code"


def test_a_hidden_supplier_is_followed_to_its_replacement() -> None:
    new = _supplier("SUP-000010", "Saffron Road DMC")
    old = _supplier("SUP-000005", "Saffron Road Old", hidden_at="t", merged_into=new["id"])
    orphan = _supplier("SUP-000006", "Lonely Hidden Co", hidden_at="t")
    rows = _sort(_ctx(new, old, orphan), [(None, "Saffron Road Old", "VN", "KH"), (None, "Lonely Hidden Co", "VN")])
    assert rows[0]["status"] == "matched" and rows[0]["supplier_code"] == "SUP-000010"
    assert "replaced by SUP-000010" in rows[0]["notes"][0]
    assert rows[1]["status"] == "possible_duplicate"  # review 18/12: offered to show again, not a dead end
    assert rows[1]["candidates"][0] | {"similarity": 0} == {
        "code": "SUP-000006", "company_name": "Lonely Hidden Co", "country_code": "VN", "similarity": 0,
        "by": "name", "hidden": True}  # fmt: skip


def test_replaces_names_old_suppliers_by_code_or_exact_name() -> None:
    new = _supplier("SUP-000010", "Saffron Road DMC")
    done = _supplier("SUP-000011", "Already Mapped Co", hidden_at="t", merged_into=new["id"])
    elsewhere = _supplier("SUP-000012", "Mapped Elsewhere Co", hidden_at="t", merged_into="id-other")
    old = _supplier("SUP-000013", "Old Saffron Co")
    older = _supplier("SUP-000014", "Older Saffron Co")
    ctx = _ctx(new, done, elsewhere, old, older)
    rows = _sort(
        ctx,
        [
            ("SUP-000010", "Saffron Road DMC", "VN", None, None, None, None, "old saffron co; SUP-000011; SUP-000013"),
            (None, "Fresh Co", "VN", None, None, None, None, "SUP-000014"),
            (None, "Third Co", "VN", None, None, None, None, "Nobody Co"),
            (None, "Fourth Co", "VN", None, None, None, None, "SUP-000012"),
            ("SUP-000010", "Saffron Road DMC", "VN", None, None, None, None, "SUP-000010"),
        ],
    )
    assert rows[0]["status"] == "matched" and rows[0]["replaces"] == ["SUP-000013"]
    assert rows[1]["status"] == "new" and rows[1]["replaces"] == ["SUP-000014"]
    assert rows[2]["status"] == "invalid"
    assert rows[3]["status"] == "conflicting"
    assert rows[4]["status"] == "invalid"


def test_replaces_across_rows_is_checked_before_apply() -> None:
    """A chain inside the file and two rows replacing one supplier are conflicts; a stored merge link is re-pointed."""
    a, b, c = (_supplier(f"SUP-00003{n}", f"Cedar {n} Co") for n in (1, 2, 3))
    d, e = _supplier("SUP-000034", "Cedar 4 Co"), _supplier("SUP-000035", "Cedar 5 Co")
    pointer = _supplier("SUP-000036", "Cedar 6 Co", hidden_at="t", merged_into=e["id"])
    rows = _sort(
        _ctx(a, b, c, d, e, pointer),
        [
            ("SUP-000031", "Cedar 1 Co", "VN", None, None, None, None, "SUP-000032"),  # A replaces B
            ("SUP-000033", "Cedar 3 Co", "VN", None, None, None, None, "SUP-000031"),  # C replaces A: a chain
            (None, "Birch One Co", "VN", None, None, None, None, "SUP-000034"),  # two rows replace D
            (None, "Birch Two Co", "VN", None, None, None, None, "SUP-000034"),
            (None, "Birch Three Co", "VN", None, None, None, None, "SUP-000035"),  # E, which a hidden one points to
        ],
    )
    assert [r["status"] for r in rows] == ["matched", "conflicting", "conflicting", "conflicting", "new"]
    assert rows[1]["problems"] == ["Replaces: SUP-000031 is the supplier of row 2"]
    assert rows[2]["problems"] == ["Replaces: SUP-000034 is also replaced by row 5"]
    assert rows[4]["replaces"] == ["SUP-000035"] and "SUP-000036 pointed to SUP-000035" in rows[4]["notes"][0]
    ctx = _ctx(a, b)
    sheet = ls.parse(_book([("SUP-000031", "Cedar 1 Co", "VN", None, None, None, None, "SUP-000032; SUP-000032")]), 10)
    assert li._counts(sheet, li.classify(ctx, sheet))["to_hide"] == 1  # the same name twice in one cell


def test_counts_cover_every_status() -> None:
    ctx = _ctx(_supplier("SUP-000001", "Riverbend Journeys"))
    sheet = ls.parse(_book([(None, "New Co", "VN"), (None, "Riverbend Journeys", "VN"), (None, None, "VN")]), 10)
    counts = li._counts(sheet, li.classify(ctx, sheet))
    assert counts == {"new": 1, "matched": 0, "unchanged": 1, "possible_duplicate": 0, "conflicting": 0,
                      "invalid": 1, "rows": 3, "skipped": 0, "to_hide": 0, "bank_ignored": 0}  # fmt: skip


# ── hiding and the import run, with the database calls faked ─────────────────

STAFF = Staff("u-5", None, "Contracts", "contracting", True, "reviewer")
SALES = Staff("u-6", None, "Sales", "sales", True, "reviewer")


class FakeRecorder(li.list_batches.Recorder):
    """The real buffering; :meth:`save` keeps the counts instead of writing them."""

    saved: dict[str, Any] | None = None

    async def save(self, staff: Any, sha256: str, filename: Any, counts: dict[str, Any]) -> str:
        self.batch_id, self.saved = "batch-1", counts
        return "batch-1"


def _fake_batch(monkeypatch: pytest.MonkeyPatch) -> list[FakeRecorder]:
    made: list[FakeRecorder] = []

    def recorder(conn: Any) -> FakeRecorder:
        made.append(FakeRecorder(conn))
        return made[-1]

    monkeypatch.setattr(li.list_batches, "Recorder", recorder)
    return made


class FakeConn:
    """Answers the two direct queries of :mod:`app.suppliers.hiding` and records the writes."""

    def __init__(self, pointing: str | None = None) -> None:
        self.pointing = pointing
        self.executed: list[tuple[str, tuple[Any, ...]]] = []

    async def fetchval(self, sql: str, *args: Any) -> Any:
        return self.pointing

    async def execute(self, sql: str, *args: Any) -> str:
        self.executed.append((sql, args))
        return "UPDATE 1"


def _fake_suppliers(monkeypatch: pytest.MonkeyPatch, *rows: dict[str, Any]) -> list[dict[str, Any]]:
    by_ref = {r["code"]: r for r in rows} | {r["id"]: r for r in rows}
    audits: list[dict[str, Any]] = []

    async def resolve(conn: Any, ref: str, *, lock: bool = False) -> dict[str, Any]:
        return {"hidden_reason": None, **by_ref[ref]}

    async def record(conn: Any, **kw: Any) -> None:
        audits.append(kw)

    monkeypatch.setattr(hiding.service, "resolve_supplier", resolve)
    monkeypatch.setattr(hiding.audit, "record", record)
    return audits


@pytest.mark.asyncio
async def test_hide_writes_once_and_refuses_bad_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    old, new = _supplier("SUP-000020", "Old Lagoon Co"), _supplier("SUP-000021", "New Lagoon Co")
    gone = _supplier("SUP-000022", "Gone Lagoon Co", hidden_at="t")
    audits = _fake_suppliers(monkeypatch, old, new, gone)
    conn = FakeConn()
    out = await hiding.hide(conn, STAFF, "SUP-000020", reason="  old   list ", merged_into="SUP-000021")
    assert out["changed"] == ["hidden"] and conn.executed[0][1][2:] == ("old list", new["id"])
    assert audits[0]["action"] == "supplier.hidden" and "replaced by SUP-000021" in audits[0]["summary"]
    for kwargs, code in (
        ({"reason": " "}, "hide_reason_required"),
        ({"reason": "x" * 301}, "hide_reason_too_long"),
        ({"reason": "old", "merged_into": "SUP-000020"}, "merge_into_self"),
        ({"reason": "old", "merged_into": "SUP-000022"}, "merge_target_hidden"),
    ):
        with pytest.raises(ServiceError) as err:
            await hiding.hide(conn, STAFF, "SUP-000020", **kwargs)
        assert err.value.code == code
    with pytest.raises(ServiceError) as err:
        await hiding.hide(FakeConn(pointing="SUP-000030"), STAFF, "SUP-000021", reason="old")
    assert err.value.code == "supplier_is_merge_target"


@pytest.mark.asyncio
async def test_hide_again_with_the_same_values_and_unhide(monkeypatch: pytest.MonkeyPatch) -> None:
    hidden = _supplier("SUP-000023", "Quiet Cove Co", hidden_at="t", hidden_reason="old")
    shown = _supplier("SUP-000024", "Loud Cove Co")
    audits = _fake_suppliers(monkeypatch, hidden, shown)
    conn = FakeConn()
    assert (await hiding.hide(conn, STAFF, "SUP-000023", reason="old"))["changed"] == []
    assert (await hiding.unhide(conn, STAFF, "SUP-000024"))["changed"] == []
    assert (await hiding.unhide(conn, STAFF, "SUP-000023"))["changed"] == ["hidden"]
    assert [a["action"] for a in audits] == ["supplier.unhidden"] and len(conn.executed) == 1


@pytest.mark.asyncio
async def test_run_counts_only_then_applies_the_same_file(monkeypatch: pytest.MonkeyPatch) -> None:
    pointer = _supplier("SUP-000003", "Older Riverbend Co", hidden_at="t", merged_into="id-SUP-000002")
    ctx = _ctx(_supplier("SUP-000001", "Riverbend Journeys"), _supplier("SUP-000002", "Old Riverbend Co"), pointer)
    calls: list[tuple[str, Any]] = []

    async def max_rows(conn: Any) -> int:
        return 100

    async def context(conn: Any, *, lock: bool = False) -> li.Context:
        return ctx

    async def create(conn: Any, staff: Any, payload: dict[str, Any]) -> dict[str, Any]:
        calls.append(("create", payload["company_name"], payload["categories"]))
        return {"id": "id-new", "code": "SUP-000099"}

    async def update(conn: Any, staff: Any, ref: str, changes: dict[str, Any]) -> dict[str, Any]:
        calls.append(("update", ref, sorted(changes)))
        return {**changes, "changed": sorted(changes)}

    async def hide(conn: Any, staff: Any, ref: str, *, reason: str, merged_into: str) -> dict[str, Any]:
        calls.append(("hide", ref, merged_into))
        return {}

    async def record(conn: Any, **kw: Any) -> None:
        calls.append(("audit", kw["action"], kw["after"]["counts"]["new"]))

    recs = _fake_batch(monkeypatch)
    monkeypatch.setattr(li.rate_sheet, "max_rows", max_rows)
    monkeypatch.setattr(li, "context", context)
    monkeypatch.setattr(li.service, "create_supplier", create)
    monkeypatch.setattr(li.service, "update_supplier", update)
    monkeypatch.setattr(li.hiding, "hide", hide)
    monkeypatch.setattr(li.audit, "record", record)
    data = _book([(None, "Fresh Lagoon Co", "VN", None, None, None, None, "SUP-000002"), (None, "Riverbend Journeys",
                  "VN", "LA")])  # fmt: skip
    counted = await li.run(None, STAFF, data, dry_run=True)  # type: ignore[arg-type]
    assert counted["counts"]["new"] == 1 and counted["counts"]["to_hide"] == 1 and calls == []
    with pytest.raises(ServiceError) as err:
        await li.run(None, STAFF, data, dry_run=False, expected_sha256="0" * 64)  # type: ignore[arg-type]
    assert err.value.code == "supplier_list_changed"
    await li.run(None, STAFF, data, dry_run=False, expected_sha256=counted["sha256"])  # type: ignore[arg-type]
    assert calls == [
        ("create", "Fresh Lagoon Co", ["dmc"]),
        ("hide", "id-SUP-000003", "id-new"),  # re-pointed first: no chain
        ("hide", "id-SUP-000002", "id-new"),
        ("update", "id-SUP-000001", ["countries_served"]),
        ("audit", "supplier_list.imported", 1),
    ]
    rec = recs[0]
    assert [(r[0], r[2]) for r in rec.rows] == [
        ("id-new", "created"),
        ("id-SUP-000003", "repointed"),
        ("id-SUP-000002", "hidden"),
        ("id-SUP-000001", "updated"),
    ]
    assert rec.rows[3][3:] == ({"countries_served": []}, {"countries_served": ["LA"]})
    assert rec.saved is not None and rec.saved["applied"] == {"created": 1, "updated": 1, "hidden": 1, "shown_again": 0,
                                                              "repointed": 1, "skipped_by_choice": 0}  # fmt: skip


@pytest.mark.asyncio
async def test_a_refused_row_names_its_row_and_an_empty_sheet_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    async def max_rows(conn: Any) -> int:
        return 100

    async def context(conn: Any, *, lock: bool = False) -> li.Context:
        return _ctx()

    async def create(conn: Any, staff: Any, payload: dict[str, Any]) -> dict[str, Any]:
        raise Invalid("destination_country_mismatch", "the place is elsewhere")

    monkeypatch.setattr(li.rate_sheet, "max_rows", max_rows)
    monkeypatch.setattr(li, "context", context)
    monkeypatch.setattr(li.service, "create_supplier", create)
    _fake_batch(monkeypatch)
    data = _book([(None, "Fresh Lagoon Co", "VN")])
    counted = await li.run(None, STAFF, data, dry_run=True)  # type: ignore[arg-type]
    with pytest.raises(Invalid) as err:
        await li.run(None, STAFF, data, dry_run=False, expected_sha256=counted["sha256"])  # type: ignore[arg-type]
    assert err.value.message.startswith("row 2: ")
    with pytest.raises(Invalid) as err:
        await li.run(None, STAFF, ls.template(), dry_run=True)  # type: ignore[arg-type]
    assert err.value.code == "supplier_list_empty"


# ── tech lead 18/12: duplicate keys, diffs, decisions, template, bank columns, row shapes, the apply right ─────────

FULL = ("Supplier code", "Company name", "Country", "Contact email", "Contact phone", "Tax code", "Website")


def test_clean_name_strips_accents_case_and_legal_words() -> None:
    assert lm.clean_name("Công ty TNHH Đèn Lồng Travel Co., Ltd") == "den long"
    assert lm.clean_name("LANTERN TRAILS JSC") == lm.clean_name("Lantern-Trails Tours") == "lantern trails"
    assert lm.clean_name("Travel Co Ltd") == "travel co ltd"  # only such words: kept
    assert lm.tax_key(" 0312-345.678 ") == "0312345678"
    assert lm.mail_domain("Sales@Lantern.Example ") == "lantern.example" and lm.mail_domain("no-at") is None


def test_the_keys_in_order_tax_code_then_mail_domain_then_name() -> None:
    by_tax = _supplier("SUP-000041", "Totally Other Name", tax_code="0312345678")
    by_mail = _supplier("SUP-000042", "Another Name", contact_email="ops@lantern.example")
    by_name = _supplier("SUP-000043", "Lantern Trails Co., Ltd")
    free = _supplier("SUP-000044", "Gmail User Co", contact_email="someone@gmail.com")
    rows = _sort(
        _ctx(by_tax, by_mail, by_name, free),
        [
            (None, "Lantern Trails", "VN", "sales@lantern.example", None, "0312-345-678"),
            (None, "Lantern Trails", "VN", "sales@lantern.example"),
            (None, "Lantern Trails JSC", "VN", "x@gmail.com"),
        ],
        head=FULL,
    )
    assert [(r["supplier_code"], r["matched_by"]) for r in rows] == [
        ("SUP-000041", "tax_code"), ("SUP-000042", "email_domain"), ("SUP-000043", "name")]  # fmt: skip
    assert all(r["status"] != "possible_duplicate" for r in rows)


def test_a_similar_name_is_a_possible_duplicate_the_person_resolves() -> None:
    known = _supplier("SUP-000051", "Lantern Trail Adventures")
    hidden = _supplier("SUP-000052", "Lantern Trail Adventure", hidden_at="t")
    rows = [(None, "Lantern Trails Adventure Co", "VN")]
    [row] = _sort(_ctx(known, hidden), rows, head=FULL)
    assert row["status"] == "possible_duplicate" and row["supplier_code"] is None
    assert [c["code"] for c in row["candidates"]] == ["SUP-000051"]  # hidden ones are never offered
    assert row["candidates"][0]["similarity"] >= 85 and row["candidates"][0]["by"] == "similar_name"
    [linked] = _sort(_ctx(known, hidden), rows, head=FULL, decisions={2: {"match": "sup-000051"}})
    assert (linked["status"], linked["supplier_code"], linked["matched_by"]) == ("unchanged", "SUP-000051", "linked")
    [created] = _sort(_ctx(known, hidden), rows, head=FULL, decisions={2: {"match": "new"}})
    assert created["status"] == "new" and created["resolution"] == "new"
    with pytest.raises(Invalid) as err:
        _sort(_ctx(known, hidden), rows, head=FULL, decisions={2: {"match": "SUP-000052"}})
    assert err.value.code == "supplier_list_bad_decision"
    with pytest.raises(Invalid):
        _sort(_ctx(known), rows, head=FULL, decisions={9: {"match": "new"}})
    assert _sort(_ctx(_supplier("SUP-000053", "Lantern Trail Adventures", "LA")), rows, head=FULL)[0]["status"] == "new"


def test_the_diff_lists_old_and_new_and_a_blank_never_overwrites() -> None:
    stored = _supplier("SUP-000061", "Riverbend Journeys", contact_email="ops@riverbend.example", website=None,
                       contact_phone="+84 28 0000 0000")  # fmt: skip
    rows = _sort(
        _ctx(stored),
        [
            (
                "SUP-000061",
                "Riverbend Journeys",
                "VN",
                "sales@riverbend.example",
                None,
                None,
                "https://riverbend.example",
            )
        ],
        head=FULL,
    )
    assert rows[0]["status"] == "matched"
    assert rows[0]["diff"] == [
        {"field": "contact_email", "old": "ops@riverbend.example", "new": "sales@riverbend.example", "kind": "replace"},
        {"field": "website", "old": None, "new": "https://riverbend.example", "kind": "fill"},
    ]
    assert "contact_phone" not in rows[0]["changes"]  # the blank phone cell keeps the stored phone


def _planned(update: Any) -> li.Result:
    stored = _supplier("SUP-000061", "Riverbend Journeys", contact_email="ops@riverbend.example", website=None)
    ctx = _ctx(stored)
    sheet = ls.parse(_book([("SUP-000061", "Riverbend Journeys", "VN", "new@riverbend.example", None, None,
                             "https://riverbend.example")], FULL), 10)  # fmt: skip
    results = li.classify(ctx, sheet)
    li.plan(results, {2: {"row": 2, "update": update}} if update is not None else {})
    return results[0]


def test_apply_writes_all_the_chosen_fields_only_or_skips() -> None:
    assert _planned("all").writes == {"contact_email": "new@riverbend.example", "website": "https://riverbend.example"}
    assert _planned(["contact_email"]).writes == {"contact_email": "new@riverbend.example"}
    skipped = _planned("skip")
    assert skipped.action == "skip" and skipped.writes == {}
    default = _planned(None)  # no choice: fill empty fields only, never replace a stored value
    assert default.writes == {"website": "https://riverbend.example"} and "contact_email" in default.notes[-1]
    with pytest.raises(Invalid) as err:
        _planned(["tax_code"])
    assert err.value.code == "supplier_list_bad_decision"


def test_bank_columns_are_never_read_and_the_row_says_where_to_enter_them() -> None:
    head = (*HEAD, "Bank account number", "SWIFT", "Payment instructions")
    data = _book([(None, "Lantern Trails", "VN", None, None, None, None, None, "123-456", "ABCDVNVX", "wire it")], head)
    sheet = ls.parse(data, 10)
    [row] = sheet.rows
    assert sheet.bank_headers == ["Bank account number", "SWIFT", "Payment instructions"]
    assert row.bank_ignored and "123-456" not in str(row.values) and "ABCDVNVX" not in str(row.values)
    [out] = [r.out() for r in li.classify(_ctx(), sheet)]
    assert out["status"] == "new" and ls.BANK_NOTE in out["notes"]
    assert li._counts(sheet, li.classify(_ctx(), sheet))["bank_ignored"] == 1


def test_an_older_template_or_a_missing_column_is_refused_before_counting() -> None:
    for version, says in ((None, "no template version"), (1, "template version 1")):
        with pytest.raises(Invalid) as err:
            ls.parse(_book([(None, "Lantern Trails", "VN")], version=version), 10)
        assert err.value.code == "supplier_list_template" and says in err.value.message
    with pytest.raises(Invalid) as err:
        ls.parse(_book([(None, "Lantern Trails")], head=("Supplier code", "Company name")), 10)
    assert "missing column(s): Country" in err.value.message
    marks = load_workbook(io.BytesIO(ls.template()))[ls.TEMPLATE_SHEET]
    assert marks.sheet_state == "hidden" and marks["B1"].value == ls.TEMPLATE_VERSION


def test_bad_email_phone_country_and_missing_country_are_invalid_with_a_reason() -> None:
    rows = _sort(
        _ctx(),
        [
            (None, "Mail Co", "VN", "not-an-address"),
            (None, "Phone Co", "VN", None, "call me"),
            (None, "Short Phone Co", "VN", None, "12-34"),
            (None, "Nowhere Co", "QQ"),
            (None, "No Country Co", None),
            (None, "Good Co", "VN", "a@good.example", "+84 (28) 3822-0000"),
        ],
        head=FULL,
    )
    assert [r["status"] for r in rows] == ["invalid"] * 5 + ["new"]
    assert rows[0]["problems"] == ["Contact email: not-an-address is not an e-mail address"]
    assert rows[1]["problems"] == ["Contact phone: call me is not a phone number"]
    assert rows[2]["problems"] == ["Contact phone: 12-34 is not a phone number"]
    assert "QQ" in rows[3]["problems"][0] and rows[4]["problems"] == ["Country is required"]


@pytest.mark.asyncio
async def test_only_operations_and_admin_apply_a_reader_may_count(monkeypatch: pytest.MonkeyPatch) -> None:
    async def max_rows(conn: Any) -> int:
        return 100

    async def context(conn: Any, *, lock: bool = False) -> li.Context:
        return _ctx()

    monkeypatch.setattr(li.rate_sheet, "max_rows", max_rows)
    monkeypatch.setattr(li, "context", context)
    data = _book([(None, "Fresh Lagoon Co", "VN")])
    counted = await li.run(None, SALES, data, dry_run=True)  # type: ignore[arg-type]
    with pytest.raises(ServiceError) as err:
        await li.run(None, SALES, data, dry_run=False, expected_sha256=counted["sha256"])  # type: ignore[arg-type]
    assert err.value.code == "forbidden" and err.value.status_code == 403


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

    async def settings(conn: Any) -> lm.Settings:
        return lm.Settings(85, frozenset())

    import app.suppliers.list_match as match_module

    original = match_module.settings
    match_module.settings = settings  # type: ignore[assignment]
    try:
        await li.context(Conn(), lock=True)  # type: ignore[arg-type]
        await li.context(Conn())  # type: ignore[arg-type]
    finally:
        match_module.settings = original  # type: ignore[assignment]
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
    assert "7890" not in str(out) and "0071000123456" not in str(out) and ls.BANK_NOTE in out[0]["notes"]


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

    async def context(conn: Any, *, lock: bool = False) -> li.Context:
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
