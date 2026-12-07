"""AA-1381 without a database: the one-tour DMC package price form is one Package grid row (the same rates and the same
problems, each mapped to its form cell), the drawer's prefill reads a tour's package rates back into the form, the
open draft's currency is fixed, and the Quick add DMC body and payment basis are checked. Invented values only."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D
from typing import Any

import pytest

from app.errors import Invalid
from app.suppliers import quick_add
from app.supply import package_price as pp
from app.supply import rate_sheet as rs
from app.supply import rate_sheet_grid as grid
from app.supply.rate_sheet_cells import Problem
from tests.unit.fakes import ScriptedConn

BANDS = ((1, 1), (2, 2), (3, 3), (4, 4), (5, 7), (8, 10), (11, None))
NETS = ("1500", "900", "800", 700, 650.5, "600", "550")


def _body(**over: Any) -> dict[str, Any]:
    body = {
        "tour_key": "inv-tour-1",
        "currency": "USD",
        "valid_from": None,
        "valid_to": None,
        "nets": [{"pax_min": lo, "pax_max": hi, "net": n} for (lo, hi), n in zip(BANDS, NETS, strict=True)],
        "single_supplement": "250",
        "child_net": 400,
        "child_age_min": 2,
        "child_age_max": 11,
        "notes": "twin share",
    }
    return {**body, **over}


def _read(body: dict[str, Any]) -> tuple[list[Any], list[Problem]]:
    problems: list[Problem] = []
    return grid.read_record(pp._record(body), problems, rs.RateRow, pp.FORM_ROW), problems


def test_the_form_is_one_grid_row() -> None:
    rows, problems = _read(_body(valid_from=date(2027, 1, 1)))
    assert problems == []
    assert len(rows) == 9 and {r.sheet for r in rows} == {"Package grid"} and {r.row for r in rows} == {2}
    assert {r.service_code for r in rows} == {"INV-TOUR-1"}
    adults = [r for r in rows if "pax_type" not in r.values]
    assert [(r.values["pax_min"], r.values["pax_max"]) for r in adults] == list(BANDS)
    assert adults[4].values["net_amount"] == D("650.5") and adults[4].column == "Net 5-7 travellers"
    assert all(r.values["valid_from"] == date(2027, 1, 1) and r.values["notes"] == "twin share" for r in rows)
    child = next(r for r in rows if r.values.get("pax_type") == "child")
    assert (child.values["age_min"], child.values["age_max"], child.values["net_amount"]) == (2, 11, D(400))


def test_every_problem_names_its_form_cell() -> None:
    nets = [{"pax_min": 1, "pax_max": 1, "net": "abc"}, {"pax_min": 2, "pax_max": 2, "net": "-5"}]
    rows, problems = _read(_body(nets=nets, child_net=None, child_age_max="x"))
    found = {(p.column, p.code) for p in problems}
    assert ("Net 1 traveller", "invalid_value") in found and ("Net 2 travellers", "invalid_value") in found
    assert ("Child age max", "invalid_value") in found
    err = pp._refuse(problems)
    assert err.code == "package_price_invalid"
    assert {e["field"] for e in err.body()["errors"]} >= {"net:1-1", "net:2-2", "child_age_max"}


def test_overlapping_group_sizes_are_refused() -> None:
    nets = [{"pax_min": 1, "pax_max": 3, "net": 9}, {"pax_min": 2, "pax_max": 4, "net": 8}]
    rows, problems = _read(_body(nets=nets))
    assert rows == [] and [p.code for p in problems] == ["invalid_band_column"]


def test_an_empty_form_reads_no_rate() -> None:
    empty = {"nets": [], "single_supplement": None, "child_net": None, "child_age_min": None, "child_age_max": None}
    rows, problems = _read(_body(**empty))
    assert rows == [] and [p.code for p in problems] == ["missing_column"]


@pytest.mark.parametrize(
    ("column", "field"),
    [
        ("Net 5-7 travellers", "net:5-7"),
        ("Net 11+ travellers", "net:11-"),
        ("Net 1 traveller", "net:1-1"),
        ("Single supplement", "single_supplement"),
        ("Child net", "child_net"),
        ("Valid from", "valid_from"),
        ("Tour key", "tour_key"),
        ("Currency", "currency"),
        ("Title", None),
        (None, None),
    ],
)
def test_field_of(column: str | None, field: str | None) -> None:
    assert pp.field_of(column) == field


def test_the_open_drafts_currency_is_fixed_and_a_new_draft_needs_one() -> None:
    draft = {"title": "Package prices 2027", "currency": "USD"}
    assert [p.code for p in pp._contract_problems({"currency": "thb"}, draft)] == ["currency_mismatch"]
    assert pp._contract_problems({"currency": "usd"}, draft) == []
    assert pp._contract_problems({"currency": None}, draft) == []
    assert [p.code for p in pp._contract_problems({"currency": " "}, None)] == ["required"]
    new = pp._new_contract({"currency": "thb", "valid_to": date(2027, 12, 31)}, date(2027, 1, 5))
    assert new == {"title": "Package prices 2027", "valid_from": date(2027, 1, 5), "valid_to": date(2027, 12, 31),
                   "currency": "THB"}  # fmt: skip


def test_the_prefill_reads_the_first_date_range() -> None:
    contract = {"valid_from": date(2027, 1, 1), "valid_to": date(2027, 12, 31)}
    low, high = (date(2027, 1, 1), date(2027, 4, 30)), (date(2027, 5, 1), None)

    def rate(pax_type: str, net: str, span: tuple[date, date | None], **kw: Any) -> dict[str, Any]:
        return {"pax_type": pax_type, "net_amount": D(net), "valid_from": span[0], "valid_to": span[1],
                "pax_min": kw.get("lo"), "pax_max": kw.get("hi"), "age_min": kw.get("amin"),
                "age_max": kw.get("amax"), "notes": kw.get("notes")}  # fmt: skip

    found = [
        rate("adult", "900", low, lo=2, hi=2, notes="low"),
        rate("single_supplement", "250", low),
        rate("child", "400", low, amin=2, amax=11),
        rate("adult", "990", high, lo=2, hi=2),
    ]
    values = pp._values(found, contract)
    assert values["nets"] == [{"pax_min": 2, "pax_max": 2, "net": "900"}]
    assert (values["single_supplement"], values["child_net"], values["child_age_min"]) == ("250", "400", 2)
    assert values["valid_from"] is None  # = the contract's
    assert values["valid_to"] == date(2027, 4, 30) and values["periods"] == 2 and values["notes"] == "low"


@pytest.mark.asyncio
async def test_quick_add_takes_only_an_active_mapped_basis() -> None:
    conn = ScriptedConn().on(
        "FROM booking.supplier_profile_option WHERE active",
        [{"kind": "terms_basis", "code": "prepayment"}, {"kind": "terms_basis", "code": "deposit_balance"},
         {"kind": "terms_basis", "code": "custom_basis"}],
    )  # fmt: skip
    assert await quick_add.check_terms(conn, {"basis": "prepayment", "due_days": 14}) == {"balance_due_days_before": 14}
    deposit = await quick_add.check_terms(conn, {"basis": "deposit_balance", "deposit_percent": 30, "due_days": 30})
    assert deposit == {"deposit_pct": "30", "deposit_due_days": 0, "balance_due_days_before": 30}
    for bad in ({"basis": "custom_basis"}, {"basis": "after_service"}, {"basis": "prepayment", "deposit_percent": 20}):
        with pytest.raises(Invalid) as exc:
            await quick_add.check_terms(conn, bad)
        assert exc.value.code == "invalid_payment_terms"


def _client() -> Any:
    from tests.unit.test_aa1029_sync_and_rate_sheet import _client as client

    return client()


def test_the_routes_check_their_bodies_before_any_read() -> None:
    with _client() as client:
        no_tour = client.post("/booking/suppliers/SUP-000001/package-price", json={"nets": []})
        bad_band = client.post(
            "/booking/suppliers/SUP-000001/package-price",
            json={"tour_key": "x", "nets": [{"pax_min": 0, "net": 5}]},
        )
        bad_mail = client.post(
            "/booking/suppliers/quick-add",
            json={"company_name": "Invented DMC", "country_code": "VN", "contact_email": "not-a-mail",
                  "currency": "USD", "payment_terms": {"basis": "prepayment"}},
        )  # fmt: skip
        no_terms = client.post(
            "/booking/suppliers/quick-add",
            json={"company_name": "Invented DMC", "country_code": "VNM", "contact_email": "a@b.co", "currency": "USD"},
        )
    assert {r.status_code for r in (no_tour, bad_band, bad_mail, no_terms)} == {422}


@pytest.mark.asyncio
async def test_quick_add_offers_the_active_mapped_bases_and_the_supplier_currencies() -> None:
    conn = ScriptedConn()
    conn.on(
        "FROM booking.supplier_profile_option WHERE active",
        [{"kind": "terms_basis", "code": "deposit_balance"}, {"kind": "terms_basis", "code": "custom_basis"},
         {"kind": "terms_basis", "code": "prepayment"}, {"kind": "terms_method", "code": "bank_transfer"}],
    )  # fmt: skip
    conn.on("FROM booking.fx_rates", [{"code": "VND"}])
    assert await quick_add.options(conn) == {"currencies": ["USD", "VND"], "bases": ["prepayment", "deposit_balance"]}


# ── save / form / quick_add with their collaborators stubbed (the real chain runs in tests/integration) ──────────


class _Tx:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    async def start(self) -> None:
        self.log.append("start")

    async def commit(self) -> None:
        self.log.append("commit")

    async def rollback(self) -> None:
        self.log.append("rollback")

    async def __aenter__(self) -> _Tx:
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None


class _Conn(ScriptedConn):
    def __init__(self) -> None:
        super().__init__()
        self.log: list[str] = []

    def transaction(self, **_: Any) -> _Tx:  # type: ignore[override]
        return _Tx(self.log)


SUPPLIER = {"id": "sup-1", "code": "SUP-900001", "company_name": "Invented DMC", "status": "active"}
DRAFT = {"id": "k-1", "title": "Package prices 2027", "valid_from": date(2027, 1, 1), "valid_to": None,
         "currency": "USD", "status": "draft"}  # fmt: skip


def _stub(monkeypatch: pytest.MonkeyPatch, *, draft: dict[str, Any] | None, old: list[str] = (), fail: str = "",
          supplier: dict[str, Any] = SUPPLIER) -> dict[str, list[Any]]:  # fmt: skip
    calls: dict[str, list[Any]] = {"create_contract": [], "delete": [], "create": []}

    async def resolve(_conn: Any, _ref: str, **_: Any) -> dict[str, Any]:
        return dict(supplier)

    async def open_draft(_conn: Any, _sid: str) -> dict[str, Any] | None:
        return draft

    async def match(_conn: Any, _sid: str, sheet: Any) -> list[dict[str, Any]]:
        return [{"sheet": r.sheet, "row": r.row, "column": r.column, "service_id": "svc-1", "unit": "person",
                 "tour_key": "inv-tour-1", "tour_title": "Invented tour", "package_new": True, "package_status": None,
                 "package_waiting": False, "replaces_supplier_id": None, "replaces_components": False, **r.values}
                for r in sheet.rows]  # fmt: skip

    async def create_contract(_conn: Any, _staff: Any, _sid: str, fields: dict[str, Any], **kw: Any) -> dict[str, Any]:
        calls["create_contract"].append((fields, kw))
        return {**DRAFT, "id": "k-new"}

    async def write(*_: Any) -> None:
        return None

    async def delete_rate(_conn: Any, _staff: Any, rate_id: str) -> None:
        calls["delete"].append(rate_id)

    async def create_rate(_conn: Any, _staff: Any, contract_id: str, data: dict[str, Any]) -> dict[str, Any]:
        if fail and data.get("pax_min") == 5:
            raise Invalid(fail, "the rate is outside the contract")
        calls["create"].append((contract_id, data))
        return data

    async def get_contract(_conn: Any, cid: str, **_: Any) -> dict[str, Any]:
        return {**DRAFT, "id": cid, "currency": "USD "}

    async def today(_conn: Any) -> date:
        return date(2027, 1, 5)

    monkeypatch.setattr(pp.suppliers, "resolve_supplier", resolve)
    monkeypatch.setattr(pp, "open_draft", open_draft)
    monkeypatch.setattr(pp.rate_sheet, "_match", match)
    monkeypatch.setattr(pp.suppliers, "create_contract", create_contract)
    monkeypatch.setattr(pp.suppliers, "get_contract", get_contract)
    monkeypatch.setattr(pp.rate_sheet_package, "write", write)
    monkeypatch.setattr(pp.rates, "delete_rate", delete_rate)
    monkeypatch.setattr(pp.rates, "create_rate", create_rate)
    monkeypatch.setattr(pp.policy_values, "today_utc", today)
    calls["old"] = list(old)
    return calls


def _staff() -> Any:
    from app.auth.staff import Staff

    return Staff("9", None, "C", "contracting", True, "reviewer")


@pytest.mark.asyncio
async def test_a_save_without_an_open_draft_creates_it(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _stub(monkeypatch, draft=None)
    conn = _Conn()
    out = await pp.save(conn, _staff(), "SUP-900001", _body(), dry_run=False)
    ((fields, kw),) = calls["create_contract"]
    assert fields == {"title": "Package prices 2027", "valid_from": date(2027, 1, 5), "valid_to": None,
                      "currency": "USD"} and kw == {"allow_pending": True}  # fmt: skip
    assert len(calls["create"]) == 9 and {c for c, _ in calls["create"]} == {"k-new"}
    assert out["contract"]["created"] is True and out["contract"]["currency"] == "USD" and out["rates"] == 9
    assert out["package"]["tour_key"] == "inv-tour-1" and out["replaced"] == 0 and conn.log[-1] == "commit"


@pytest.mark.asyncio
async def test_a_save_replaces_the_tours_rates_in_the_open_draft(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _stub(monkeypatch, draft=DRAFT)
    conn = _Conn().on("ORDER BY x.valid_from, x.pax_type", [{"id": "r-1"}, {"id": "r-2"}])
    out = await pp.save(conn, _staff(), "SUP-900001", _body(currency=None), dry_run=True)
    assert calls["create_contract"] == [] and calls["delete"] == ["r-1", "r-2"]
    assert out["replaced"] == 2 and out["contract"]["created"] is False and out["dry_run"] is True
    assert conn.log[-1] == "rollback"  # a Check writes nothing


@pytest.mark.asyncio
async def test_a_rate_rule_names_its_cell(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub(monkeypatch, draft=DRAFT, fail="rate_outside_contract")
    conn = _Conn()
    with pytest.raises(Invalid) as exc:
        await pp.save(conn, _staff(), "SUP-900001", _body(currency=None), dry_run=False)
    assert [(e["field"], e["code"]) for e in exc.value.body()["errors"]] == [("net:5-7", "rate_outside_contract")]
    assert conn.log[-1] == "rollback"


@pytest.mark.asyncio
async def test_an_empty_form_and_another_currency_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub(monkeypatch, draft=DRAFT)
    empty = _body(currency=None, nets=[{"pax_min": 2, "pax_max": 2, "net": None}], single_supplement=None,
                  child_net=None, child_age_min=None, child_age_max=None)  # fmt: skip
    with pytest.raises(Invalid) as exc:
        await pp.save(_Conn(), _staff(), "SUP-900001", empty, dry_run=False)
    assert [(e["field"], e["code"]) for e in exc.value.body()["errors"]] == [("net:2-2", "adult_net_required")]
    with pytest.raises(Invalid) as exc:
        await pp.save(_Conn(), _staff(), "SUP-900001", _body(currency="THB"), dry_run=False)
    assert [e["field"] for e in exc.value.body()["errors"]] == ["currency"]


@pytest.mark.asyncio
async def test_an_inactive_dmc_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.errors import Conflict

    _stub(monkeypatch, draft=None, supplier={**SUPPLIER, "status": "inactive"})
    with pytest.raises(Conflict):
        await pp.save(_Conn(), _staff(), "SUP-900001", _body(), dry_run=False)


def _stub_form(monkeypatch: pytest.MonkeyPatch, tour: dict[str, Any] | None, draft: dict[str, Any] | None) -> None:
    from app.pricing import pax_bands

    async def resolve(_conn: Any, _ref: str, **_: Any) -> dict[str, Any]:
        return dict(SUPPLIER)

    async def targets(_conn: Any, _sid: str, keys: set[str]) -> dict[str, Any]:
        return {k: tour for k in keys} if tour else {}

    async def today(_conn: Any) -> date:
        return date(2027, 1, 5)

    class Policy:
        pax_bands = BANDS

    async def policy(*_: Any) -> Policy:
        return Policy()

    async def choices(_conn: Any, _sid: str) -> tuple[list[str], str]:
        return ["USD", "THB"], "THB"

    async def open_draft(_conn: Any, _sid: str) -> dict[str, Any] | None:
        return draft

    monkeypatch.setattr(pp.suppliers, "resolve_supplier", resolve)
    monkeypatch.setattr(pp.rate_sheet_package, "targets", targets)
    monkeypatch.setattr(pp.policy_values, "today_utc", today)
    monkeypatch.setattr(pp.policy_values, "require_staff", policy)
    monkeypatch.setattr(pp.package_grid_export, "currency_choices", choices)
    monkeypatch.setattr(pp, "open_draft", open_draft)
    assert pax_bands.KEY


TOUR = {"tour_key": "inv-tour-1", "tour_title": "Invented tour", "package_status": "active", "service_id": "svc-1",
        "package_new": False}  # fmt: skip
RATE_ROW = {"id": "r", "pax_type": "adult", "pax_min": 2, "pax_max": 2, "age_min": None, "age_max": None,
            "net_amount": D("900"), "valid_from": date(2027, 1, 1), "valid_to": None, "notes": None}  # fmt: skip


@pytest.mark.asyncio
async def test_the_form_prefills_from_the_draft_then_the_published_price(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_form(monkeypatch, TOUR, DRAFT)
    conn = _Conn().on("ORDER BY x.valid_from, x.pax_type", lambda cid, _svc: [RATE_ROW] if cid == "k-1" else [])
    form = await pp.form(conn, "SUP-900001", "inv-tour-1")
    assert form["source"] == "draft" and form["default_currency"] == "USD" and form["values"]["nets"][0]["net"] == "900"
    assert [b["field"] for b in form["bands"]][-1] == "net:11-" and form["new_draft"]["title"] == "Package prices 2027"
    _stub_form(monkeypatch, TOUR, None)
    published = {**DRAFT, "id": "k-pub", "status": "published"}
    conn = (
        _Conn()
        .on("k.status = 'published'", published)
        .on("ORDER BY x.valid_from, x.pax_type", lambda cid, _svc: [RATE_ROW] if cid == "k-pub" else [])
    )
    form = await pp.form(conn, "SUP-900001", "inv-tour-1")
    assert form["source"] == "published" and form["draft"] is None and form["default_currency"] == "THB"
    _stub_form(monkeypatch, {**TOUR, "package_new": True}, None)
    form = await pp.form(_Conn(), "SUP-900001", "inv-tour-1")
    assert form["source"] is None and form["values"] is None


@pytest.mark.asyncio
async def test_the_form_of_an_unknown_tour_is_404(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.errors import NotFound

    _stub_form(monkeypatch, None, None)
    with pytest.raises(NotFound):
        await pp.form(_Conn(), "SUP-900001", "no-such-tour")


@pytest.mark.asyncio
async def test_open_draft_reads_one_row() -> None:
    assert await pp.open_draft(_Conn().on("k.status = 'draft'", dict(DRAFT)), "sup-1") == DRAFT
    assert await pp.open_draft(_Conn(), "sup-1") is None


@pytest.mark.asyncio
async def test_quick_add_creates_the_pending_dmc_its_draft_and_terms(monkeypatch: pytest.MonkeyPatch) -> None:
    made: dict[str, Any] = {}

    async def create_supplier(_conn: Any, _staff: Any, data: dict[str, Any]) -> dict[str, Any]:
        made["supplier"] = data
        return {"id": "sup-9", "code": "SUP-900009"}

    async def create_contract(_conn: Any, _staff: Any, sid: str, fields: dict[str, Any], **kw: Any) -> dict[str, Any]:
        made["contract"] = (sid, fields, kw)
        return {"id": "k-9", "title": fields["title"], "status": "draft", "valid_from": fields["valid_from"],
                "currency": "USD"}  # fmt: skip

    async def put_terms(_conn: Any, _staff: Any, cid: str, terms: dict[str, Any]) -> dict[str, Any]:
        made["terms"] = (cid, terms)
        return terms

    async def resolve(_conn: Any, _ref: str, **_: Any) -> dict[str, Any]:
        return {"id": "sup-9", "code": "SUP-900009", "company_name": "Invented", "status": "pending",
                "country_code": "VN", "categories": ["dmc"]}  # fmt: skip

    monkeypatch.setattr(quick_add.suppliers, "create_supplier", create_supplier)
    monkeypatch.setattr(quick_add.suppliers, "create_contract", create_contract)
    monkeypatch.setattr(quick_add.suppliers, "resolve_supplier", resolve)
    monkeypatch.setattr(quick_add.contract_terms, "put_terms", put_terms)
    conn = ScriptedConn().on("FROM booking.supplier_profile_option WHERE active",
                             [{"kind": "terms_basis", "code": "after_service"}])  # fmt: skip
    conn.on("SELECT (now() AT TIME ZONE 'UTC')::date", date(2027, 1, 5))
    body = {"company_name": "Invented", "country_code": "VN", "contact_email": "a@b.co", "currency": "USD",
            "payment_terms": {"basis": "after_service", "due_days": 30}}  # fmt: skip
    out = await quick_add.quick_add(conn, _staff(), body)
    assert made["supplier"] == {"company_name": "Invented", "categories": ["dmc"], "country_code": "VN",
                                "contact_email": "a@b.co"}  # fmt: skip
    assert made["contract"] == ("sup-9", {"title": "Package prices 2027", "valid_from": date(2027, 1, 5),
                                          "currency": "USD"}, {"allow_pending": True})  # fmt: skip
    assert made["terms"] == ("k-9", {"credit_days_after": 30})
    assert out["supplier"]["status"] == "pending" and out["payment_terms"] == {"credit_days_after": 30}


def test_the_routes_hand_the_body_to_the_services(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.routers import package_price as routes

    seen: dict[str, Any] = {}

    async def form(_conn: Any, ref: str, key: str) -> dict[str, Any]:
        return {"ref": ref, "key": key}

    async def save(_conn: Any, _staff: Any, ref: str, body: dict[str, Any], *, dry_run: bool) -> dict[str, Any]:
        seen["save"] = (ref, body["tour_key"], body["nets"], dry_run)
        return {"ok": True}

    async def options(_conn: Any) -> dict[str, Any]:
        return {"currencies": ["USD"], "bases": []}

    async def add(_conn: Any, _staff: Any, body: dict[str, Any]) -> dict[str, Any]:
        seen["add"] = (body["country_code"], body["currency"])
        return {"ok": True}

    monkeypatch.setattr(routes.package_price, "form", form)
    monkeypatch.setattr(routes.package_price, "save", save)
    monkeypatch.setattr(routes.quick, "options", options)
    monkeypatch.setattr(routes.quick, "quick_add", add)
    with _client() as client:
        got = client.get("/booking/suppliers/SUP-1/package-price", params={"tour_key": "inv-1"})
        saved = client.post(
            "/booking/suppliers/SUP-1/package-price?dry_run=true",
            json={"tour_key": "inv-1", "nets": [{"pax_min": 1, "pax_max": 1, "net": "abc"}]},
        )
        opts = client.get("/booking/suppliers/quick-add/options")
        added = client.post(
            "/booking/suppliers/quick-add",
            json={
                "company_name": "Invented",
                "country_code": "vn",
                "contact_email": "a@b.co",
                "currency": "usd",
                "payment_terms": {"basis": "prepayment"},
            },
        )
    assert got.json() == {"ref": "SUP-1", "key": "inv-1"} and opts.json()["currencies"] == ["USD"]
    assert saved.status_code == 200 and seen["save"] == ("SUP-1", "inv-1", [{"pax_min": 1, "pax_max": 1, "net": "abc"}],
                                                         True)  # fmt: skip
    assert added.status_code == 201 and seen["add"] == ("VN", "USD")
