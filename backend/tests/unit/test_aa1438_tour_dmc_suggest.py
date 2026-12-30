"""AA-1438: the operating DMC suggested from the CIS tour-supplier link.

- :func:`resolve` (pure): the linked supplier, its merge target when it is an old hidden DMC (following the chain,
  never looping), and never a hidden, inactive or non-DMC supplier.
- The list item, the totals, the pick of a confirm (explicit items checked against the suggestion, "every pending"
  capped by the setting) and the price setup file prefill (visible suggestion, empty export base).
- HTTP: every built-in role against the three routes (GET ``pricing.read``, confirm and undo ``pricing.write``), body
  validation, and the converted values the service gets. The service is stubbed; its database behaviour is in
  tests/integration/test_aa1438_tour_dmc_suggest.py.

All names are invented."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.auth import admin_mfa, e2e_staff
from app.auth.e2e_owner import E2E_OWNER_EMAIL
from app.auth.staff import E2E_TEST_STAFF_EMAIL, STAFF_ROLES, Staff, current_staff, get_pool
from app.catalog import price_import_pack as pack
from app.catalog import tour_dmc_suggest as sug
from app.main import create_app
from app.settings import Settings
from tests.staff_tokens import LocalCis
from tests.unit.fakes import POLICY_FRAGMENT, ScriptedConn, policy_rows
from tests.unit.test_aa911_preview_cap import IDENTITY_SELECT, auth, cognito_row
from tests.unit.test_aa911_preview_cap import client as token_client

OLD = "aa143800-0000-4000-8000-000000000001"
NEW = "aa143800-0000-4000-8000-000000000002"
NEWER = "aa143800-0000-4000-8000-000000000003"
HOTEL = "aa143800-0000-4000-8000-000000000004"
BATCH = "aa143800-0000-4000-8000-0000000000b1"


def _s(sid: str, *, code: str = "DMC", status: str = "active", hidden: bool = False, merged: str | None = None,
       categories: tuple[str, ...] = ("dmc",)) -> sug.Supplier:  # fmt: skip
    return sug.Supplier(sid, code, f"Invented {code}", status, hidden, merged, categories)


def _by_id(*suppliers: sug.Supplier) -> dict[str, sug.Supplier]:
    return {s.id: s for s in suppliers}


# ── resolve ──────────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_linked_active_dmc_is_suggested_as_the_cis_link() -> None:
    out = sug.resolve(NEW, _by_id(_s(NEW, code="LUMA")))
    assert out.supplier is not None and out.supplier.code == "LUMA"
    assert (out.reason, out.skip_reason) == (sug.CIS_LINK, None)


def test_an_old_hidden_dmc_is_replaced_by_its_merge_target_along_the_chain() -> None:
    suppliers = _by_id(_s(OLD, hidden=True, merged=NEW), _s(NEW, hidden=True, merged=NEWER), _s(NEWER, code="TERN"))
    out = sug.resolve(OLD, suppliers)
    assert out.supplier is not None and out.supplier.id == NEWER
    assert out.reason == sug.MERGED


@pytest.mark.parametrize(
    ("suppliers", "why"),
    [
        ((_s(OLD, hidden=True),), "supplier_hidden"),  # hidden, not merged
        ((_s(OLD, hidden=True, merged=NEW), _s(NEW, hidden=True, merged=OLD)), "supplier_hidden"),  # a merge cycle
        ((_s(OLD, hidden=True, merged=NEW),), "supplier_hidden"),  # the target is unknown
        ((_s(OLD, status="inactive"),), "supplier_inactive"),
        ((_s(OLD, status="suspended"),), "supplier_inactive"),
        ((_s(OLD, categories=("hotel", "transport")),), "not_dmc"),
        ((_s(OLD, hidden=True, merged=NEW), _s(NEW, status="inactive")), "supplier_inactive"),  # the target too
        ((_s(OLD, hidden=True, merged=HOTEL), _s(HOTEL, categories=("hotel",))), "not_dmc"),
        ((), "unknown_supplier"),
    ],
)
def test_a_supplier_that_cannot_operate_the_tour_is_never_suggested(suppliers: tuple[Any, ...], why: str) -> None:
    out = sug.resolve(OLD, _by_id(*suppliers))
    assert (out.supplier, out.reason, out.skip_reason) == (None, None, why)


def test_no_link_and_a_tour_out_of_the_catalog_say_so() -> None:
    assert sug.resolve(None, {}).skip_reason == "not_linked"
    assert sug.resolve(NEW, _by_id(_s(NEW)), in_catalog=False).skip_reason == "not_in_catalog"


# ── list item, totals, pick ──────────────────────────────────────────────────────────────────────────────────────


def _row(source_id: str, *, current: str | None = None, cis: str | None = NEW, in_catalog: bool = True) -> dict:
    return {"plan_id": f"plan-{source_id}", "source_id": source_id, "supplier_id": current, "in_catalog": in_catalog,
            "cis_supplier_id": cis, "linked_at": None, "sku": None, "title": None}  # fmt: skip


SUPPLIERS = _by_id(_s(NEW, code="LUMA"), _s(OLD, hidden=True, merged=NEW))


def test_items_carry_state_suggestion_and_reason() -> None:
    pending = sug.item_of(_row("t-1"), SUPPLIERS)
    assert pending["state"] == sug.PENDING and pending["suggested"] == {
        "id": NEW,
        "code": "LUMA",
        "name": "Invented LUMA",
    }
    merged = sug.item_of(_row("t-2", cis=OLD), SUPPLIERS)
    assert (merged["state"], merged["reason"], merged["cis_supplier_id"]) == (sug.PENDING, sug.MERGED, OLD)
    same = sug.item_of(_row("t-3", current=NEW), SUPPLIERS)
    assert (same["state"], same["matches"]) == (sug.SET, True)
    other = sug.item_of(_row("t-4", current=NEWER), SUPPLIERS)
    assert (other["state"], other["matches"]) == (sug.SET, False)
    none = sug.item_of(_row("t-5", cis=None), SUPPLIERS)
    assert (none["state"], none["suggested"], none["skip_reason"]) == (sug.NONE, None, "not_linked")
    assert sug.totals([pending, merged, same, other, none]) == {"plans": 5, "pending": 2, "set": 2, "none": 1}


def test_a_test_supplier_is_offered_to_the_runs_only() -> None:
    """AA-1489: its TEST- code decides; a plan that already carries it stays set."""
    known = _by_id(_s(NEW, code="TEST-000012"))
    staff = sug.item_of(_row("t-1"), known)
    assert (staff["state"], staff["suggested"], staff["skip_reason"]) == (sug.NONE, None, "test_supplier")
    assert sug.item_of(_row("t-1"), known, include_test=True)["state"] == sug.PENDING
    assert sug.item_of(_row("t-1", current=NEW), known)["state"] == sug.SET


def _items() -> list[dict[str, Any]]:
    rows = [_row("t-1"), _row("t-2"), _row("t-3"), _row("t-4", current=NEWER), _row("t-5", cis=None)]
    return [sug.item_of(r, SUPPLIERS) for r in rows]


def test_every_pending_stops_at_the_cap_and_says_how_many_are_left() -> None:
    chosen, skipped, remaining = sug._pick(_items(), None, 2)
    assert [c["source_id"] for c in chosen] == ["t-1", "t-2"] and skipped == [] and remaining == 1
    chosen, _, remaining = sug._pick(_items(), None, 10)
    assert len(chosen) == 3 and remaining == 0


def test_explicit_items_confirm_only_the_current_suggestion_of_a_plan_without_supplier() -> None:
    wanted = [
        {"source_id": "t-1", "supplier_id": NEW},
        {"source_id": "t-2", "supplier_id": NEWER},  # not the suggestion any more
        {"source_id": "t-4", "supplier_id": NEW},  # staff already set a supplier
        {"source_id": "t-5", "supplier_id": NEW},  # nothing suggested
        {"source_id": "t-9", "supplier_id": NEW},  # no such plan
    ]
    chosen, skipped, remaining = sug._pick(_items(), wanted, 10)
    assert [c["source_id"] for c in chosen] == ["t-1"] and remaining == 0
    assert {s["source_id"]: s["reason"] for s in skipped} == {
        "t-2": "suggestion_changed",
        "t-4": "supplier_set",
        "t-5": "not_linked",
        "t-9": "not_found",
    }


# ── price setup file prefill ─────────────────────────────────────────────────────────────────────────────────────


def test_the_price_file_shows_the_suggestion_but_its_export_base_keeps_the_empty_supplier() -> None:
    plan = {"supplier_code": None, "suggested_supplier_code": "LUMA"}
    assert pack.tour_cells(plan)[0] == "LUMA"
    assert pack.tour_cells(plan, base=True)[0] is None
    kept = {"supplier_code": "OWN", "suggested_supplier_code": "LUMA"}  # never shown over a supplier staff set
    assert pack.tour_cells(kept)[0] == "OWN" and pack.tour_cells(kept, base=True)[0] == "OWN"


def test_the_workbook_note_counts_the_prefilled_suggestions() -> None:
    assert pack.suggestion_note({"t-1": {"supplier_code": "OWN"}}) is None
    note = pack.suggestion_note({"t-1": {"suggested_supplier_code": "LUMA"}, "t-2": {"suggested_supplier_code": "X"}})
    assert note is not None and note.startswith("Supplier code of 2 tour(s)")


# ── HTTP ─────────────────────────────────────────────────────────────────────────────────────────────────────────

BASE = "/booking/pricing/tour-dmc-suggestions"
READERS = {"admin", "sales", "contracting", "finance"}  # pricing.read
WRITERS = {"admin", "contracting"}  # pricing.write


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, tuple[Any, ...]]]:
    seen: list[tuple[str, tuple[Any, ...]]] = []

    def stub(name: str) -> Any:
        async def run(*args: Any, **kwargs: Any) -> dict[str, Any]:
            seen.append((name, (*args[1:], *kwargs.values())))  # without the connection
            return {"called": name}

        return run

    for name in ("suggestions", "confirm", "undo"):
        monkeypatch.setattr(sug, name, stub(name))
    return seen


@pytest.fixture
def as_role() -> Iterator[Any]:
    clients: list[TestClient] = []

    def make(role: str) -> TestClient:
        app = create_app(Settings(database_url=None, environment="test"))
        app.dependency_overrides[current_staff] = lambda: Staff(
            f"{role}-1438", None, "Invented Person", role, True, None
        )
        app.dependency_overrides[get_pool] = lambda: ScriptedConn()
        client = TestClient(app)
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.close()


ROUTES = [
    ("get", BASE, None, READERS),
    ("post", f"{BASE}/confirm", {"all_pending": True}, WRITERS),
    ("post", f"{BASE}/undo", {"batch_id": BATCH}, WRITERS),
]


@pytest.mark.parametrize("role", STAFF_ROLES)
@pytest.mark.parametrize(("method", "url", "body", "allowed"), ROUTES)
def test_role_x_route(
    role: str, method: str, url: str, body: Any, allowed: set[str], calls: list[Any], as_role: Any
) -> None:
    res = as_role(role).request(method, url, json=body)
    if role in allowed:
        assert res.status_code == 200, res.text
        assert len(calls) == 1
    else:
        assert res.status_code == 403, res.text
        assert calls == []  # refused before the service runs


def test_every_built_in_role_is_covered() -> None:
    assert set(STAFF_ROLES) == {"admin", "sales", "contracting", "content_creator", "finance"}


def test_the_service_gets_converted_values(calls: list[Any], as_role: Any) -> None:
    c = as_role("admin")
    assert c.get(f"{BASE}?state=pending").status_code == 200
    items = [{"source_id": "t-1", "supplier_id": NEW}]
    assert c.post(f"{BASE}/confirm", json={"items": items}).status_code == 200
    assert c.post(f"{BASE}/confirm", json={"all_pending": True}).status_code == 200
    assert c.post(f"{BASE}/undo", json={"batch_id": BATCH}).status_code == 200
    assert c.get(f"{BASE}?source_id=t-1").status_code == 200  # AA-1455: one tour (the DMC panel)
    (_, get_args), (_, explicit), (_, every), (_, undo), (_, one) = calls
    assert get_args == ("pending", None, False) and one == (None, "t-1", False)  # AA-1489: staff, no test supplier
    assert explicit[1] == [{"source_id": "t-1", "supplier_id": NEW}] and every[1] is None
    assert undo[1] == BATCH


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"all_pending": False},
        {"items": [], "all_pending": False},
        {"items": [{"source_id": "t-1", "supplier_id": NEW}], "all_pending": True},
        {"items": [{"source_id": "t-1", "supplier_id": "not-a-uuid"}]},
        {"all_pending": True, "extra": 1},
    ],
)
def test_a_confirm_body_names_items_or_all_pending(body: dict[str, Any], calls: list[Any], as_role: Any) -> None:
    assert as_role("admin").post(f"{BASE}/confirm", json=body).status_code == 422
    assert calls == []


def test_an_unknown_state_filter_is_refused(calls: list[Any], as_role: Any) -> None:
    assert as_role("admin").get(f"{BASE}?state=everything").status_code == 422


# ── Dev live step: which E2E identity can run the bulk confirm ───────────────────────────────────────────────────────
# The live step (docs/context/pricing.md) runs confirm and undo as the A10h E2E owner: a plain administrator session on
# Dev (app.auth.e2e_owner), not read-only and not an E2E writer, so it holds pricing.write. The read-only E2E admin
# (A10a) and every A10e writer (fixed route allow-lists, synthetic plans only) are refused before the service runs.

E2E_OWNER_GROUPS = ["booking-admin", "cis-admin"]


@pytest.fixture
def e2e_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    monkeypatch.setenv("ENVIRONMENT", "dev")
    admin_mfa.reset()
    opened: list[TestClient] = []

    def send(email: str, groups: list[str], role: str, method: str, url: str, body: Any) -> Any:
        cis = LocalCis()
        conn = (
            ScriptedConn()
            .on(IDENTITY_SELECT, {**cognito_row(role), "email": email})
            .on(POLICY_FRAGMENT, lambda *_: policy_rows(staff_admin_mfa_required="false"))
        )
        c = token_client(cis, conn)
        opened.append(c)
        token = cis.workforce.token(groups, email=email, amr=["email_otp"])
        return c.request(method, url, json=body, headers=auth(token))

    yield send
    for c in opened:
        c.close()


@pytest.mark.parametrize(("method", "url", "body", "_allowed"), ROUTES[1:])
def test_the_e2e_owner_reaches_confirm_and_undo_on_dev(
    method: str, url: str, body: Any, _allowed: Any, calls: list[Any], e2e_client: Any
) -> None:
    res = e2e_client(E2E_OWNER_EMAIL, E2E_OWNER_GROUPS, "admin", method, url, body)
    assert res.status_code == 200, res.text
    assert len(calls) == 1


def _refused_identities() -> list[tuple[str, list[str], str]]:
    rows = [(E2E_TEST_STAFF_EMAIL, ["booking-admin"], "admin")]
    for email, writer in sorted(e2e_staff.E2E_WRITERS.items()):
        rows.append((email, sorted(writer.groups), "contracting"))
    return rows


@pytest.mark.parametrize(("method", "url", "body", "_allowed"), ROUTES[1:])
@pytest.mark.parametrize(("email", "groups", "role"), _refused_identities())
def test_the_read_only_e2e_admin_and_the_e2e_writers_cannot_confirm_or_undo(
    method: str, url: str, body: Any, _allowed: Any, email: str, groups: list[str], role: str,
    calls: list[Any], e2e_client: Any,
) -> None:  # fmt: skip
    res = e2e_client(email, groups, role, method, url, body)
    assert res.status_code == 403, res.text
    assert res.json()["detail"] == "e2e_read_only", res.text  # not on its allow-list: refused before any DB read
    assert calls == []


@pytest.mark.parametrize("status", ["active", "pending"])
def test_an_active_or_pending_dmc_is_suggested(status: str) -> None:
    """S317 (tech lead): a DMC waiting for activation is suggested too; operability N3 still blocks selling."""
    out = sug.resolve(OLD, _by_id(_s(OLD, status=status)))
    assert out.supplier is not None and out.supplier.id == OLD and out.reason == sug.CIS_LINK
    assert out.skip_reason is None


def test_a_hidden_dmc_merged_into_a_pending_one_suggests_the_target() -> None:
    out = sug.resolve(OLD, _by_id(_s(OLD, hidden=True, merged=NEW), _s(NEW, status="pending")))
    assert out.supplier is not None and out.supplier.id == NEW and out.reason == sug.MERGED
