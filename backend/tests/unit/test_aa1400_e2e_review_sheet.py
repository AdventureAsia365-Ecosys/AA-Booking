"""AA-1400 (root ADR 0006a A10e-10): the Dev-only E2E pricing pair on the price-version review sheet.

Through the real app with local RSA keys + fake JWKS and a scripted pool (no network, no DB): the checker's batch
approve and the maker's submit of one import file have exact bodies (else 403 ``e2e_read_only`` before any DB access);
the batch reaches the route only when EVERY version id is the E2E maker's version of a synthetic plan (one query), the
import-file submit only when the path's version and every open draft of its file are; else 403 ``e2e_synthetic_only``
before the staff row sync. The checker never submits the maker's file. The review sheet is a read.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.auth import e2e_staff, e2e_staff_bodies, e2e_staff_pricing
from tests.staff_tokens import LocalCis
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa911_preview_cap import IDENTITY_SELECT, auth
from tests.unit.test_aa1091_e2e_pricing_pair import CHECKER, MAKER, VERSION, _client, _row, _staff_calls, _token

VERSION_2 = "6c5b4a39-2817-4f60-9e8d-1c2b3d4e5f60"
SHA = "b" * 64
BATCH = ("POST", "/booking/catalog/price-versions/approve-batch")
SUBMIT_FILE = ("POST", f"/booking/catalog/price-versions/{VERSION}/submit-import-file")
BATCH_BODY = {"items": [{"id": VERSION, "diff_sha256": SHA}, {"id": VERSION_2, "diff_sha256": SHA}]}
MANY = "SELECT count(*) = $3::int AND coalesce(bool_and(s.is_synthetic), false)"
ONE = "FROM booking.price_list_versions v LEFT JOIN booking.staff_users su"
FILE = "FROM booking.price_list_versions f JOIN booking.price_list_versions v"


@pytest.fixture(autouse=True)
def dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "dev")


def _detail(r: Any) -> Any:
    return r.json().get("detail") if r.headers.get("content-type", "").startswith("application/json") else None


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        (BATCH_BODY, True),
        ({"items": [{"id": VERSION, "diff_sha256": SHA}]}, True),
        ({"items": []}, False),
        ({"items": [{"id": VERSION}]}, False),
        ({"items": [{"id": VERSION, "diff_sha256": SHA, "note": "x"}]}, False),
        ({"items": [{"id": 7, "diff_sha256": SHA}]}, False),
        ({"items": BATCH_BODY["items"], "all": True}, False),
        ({"items": "everything"}, False),
        (None, False),
    ],
)
def test_the_batch_body_check(body: Any, ok: bool) -> None:
    assert e2e_staff_bodies.batch_body_ok(body) is ok


@pytest.mark.parametrize(
    ("body", "ok"), [({"reason": "SYNTHETIC batch"}, True), ({"reason": 3}, False), ({}, False), (None, False)]
)
def test_the_reason_body_check(body: Any, ok: bool) -> None:
    assert e2e_staff_bodies.reason_body_ok(body) is ok


def test_the_pair_holds_the_new_writes_as_reviewed() -> None:
    maker, checker = e2e_staff.E2E_WRITERS[MAKER], e2e_staff.E2E_WRITERS[CHECKER]
    assert e2e_staff.PRICE_VERSION_APPROVE_BATCH in maker.writes & checker.writes
    assert e2e_staff.PRICE_VERSION_SUBMIT_IMPORT in maker.writes - checker.writes
    assert {e2e_staff.PRICE_VERSION_APPROVE_BATCH[1], e2e_staff.PRICE_VERSION_SUBMIT_IMPORT[1]} <= (
        e2e_staff.RECORD_CHECKED
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body", [{"items": [{"id": "not-a-uuid", "diff_sha256": SHA}]}, {"items": []}, {"items": [3]}, None]
)
async def test_a_malformed_batch_is_real_without_a_query(body: Any) -> None:
    conn = ScriptedConn()
    assert await e2e_staff_pricing.check_record(conn, BATCH[1], {}, body) is False
    assert conn.calls == []


@pytest.mark.asyncio
async def test_the_batch_check_counts_distinct_ids_in_one_query() -> None:
    conn = ScriptedConn().on(MANY, True)
    body = {"items": [*BATCH_BODY["items"], {"id": VERSION.upper(), "diff_sha256": SHA}]}
    assert await e2e_staff_pricing.check_record(conn, BATCH[1], {}, body) is True
    assert conn.sql(MANY) == [(sorted([VERSION, VERSION_2]), MAKER, 2)] and len(conn.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("one", "file", "ok"), [(True, True, True), (True, False, False), (False, True, False)])
async def test_the_import_file_check_needs_the_version_and_every_draft(one: bool, file: bool, ok: bool) -> None:
    conn = ScriptedConn().on(FILE, file).on(ONE, one)
    assert (
        await e2e_staff_pricing.check_record(
            conn, e2e_staff.PRICE_VERSION_SUBMIT_IMPORT[1], {"version_id": VERSION}, None
        )
        is ok
    )
    assert conn.sql(ONE)[0] == (VERSION, MAKER)


@pytest.mark.asyncio
async def test_a_database_error_counts_as_real() -> None:
    conn = ScriptedConn().on(MANY, OSError("invented outage"))
    assert await e2e_staff_pricing.check_record(conn, BATCH[1], {}, BATCH_BODY) is False
    assert await e2e_staff_pricing.check_record(ScriptedConn(), "/booking/other", {}, BATCH_BODY) is False


@pytest.mark.parametrize("email", [MAKER, CHECKER])
def test_a_bad_batch_body_is_refused_before_any_db_access(email: str) -> None:
    cis, conn = LocalCis(), ScriptedConn()
    with _client(cis, conn) as c:
        r = c.post(BATCH[1], json={"items": BATCH_BODY["items"], "all": True}, headers=auth(_token(cis, email)))
    assert (r.status_code, _detail(r)) == (403, "e2e_read_only")
    assert conn.calls == []


def test_the_checker_never_submits_the_makers_file() -> None:
    cis, conn = LocalCis(), ScriptedConn()
    with _client(cis, conn) as c:
        r = c.post(SUBMIT_FILE[1], json={"reason": "SYNTHETIC batch"}, headers=auth(_token(cis, CHECKER)))
    assert (r.status_code, _detail(r)) == (403, "e2e_read_only")
    assert conn.calls == []


@pytest.mark.parametrize("synthetic", [False, None])
def test_a_batch_with_a_real_version_is_refused_before_the_staff_sync(synthetic: Any) -> None:
    cis = LocalCis()
    conn = ScriptedConn().on(MANY, synthetic).on(IDENTITY_SELECT, _row(CHECKER))
    with _client(cis, conn) as c:
        r = c.post(BATCH[1], json=BATCH_BODY, headers=auth(_token(cis, CHECKER)))
    assert (r.status_code, _detail(r)) == (403, "e2e_synthetic_only")
    assert _staff_calls(conn) == []


@pytest.mark.parametrize(("email", "method", "path", "body"), [
    (CHECKER, *BATCH, BATCH_BODY),
    (MAKER, *BATCH, BATCH_BODY),  # reaches the service, which refuses the maker's own versions (403 maker_checker)
    (MAKER, *SUBMIT_FILE, {"reason": "SYNTHETIC batch"}),
    (CHECKER, "GET", "/booking/catalog/price-versions/review-sheet", None),
])  # fmt: skip
def test_allowed_review_sheet_calls_reach_the_route(email: str, method: str, path: str, body: Any) -> None:
    cis = LocalCis()
    conn = ScriptedConn().on(MANY, True).on(FILE, True).on(ONE, True).on(IDENTITY_SELECT, _row(email))
    with _client(cis, conn) as c:
        r = c.request(method, path, json=body, headers=auth(_token(cis, email)))
    detail = _detail(r)
    assert r.status_code != 422, r.text
    assert not isinstance(detail, str) or not detail.startswith("e2e_"), (path, r.text)
    assert _staff_calls(conn), path  # past the guard, the staff dependency ran
