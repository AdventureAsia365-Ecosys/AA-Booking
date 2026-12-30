"""AA-1489: the supplier code says whether a supplier belongs to a test run, and who may see one."""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.auth.pilot_fence import E2E_MAIL_DOMAIN
from app.auth.staff import Staff
from app.suppliers import code_series

STAFF = Staff("u-1489", "staff@example.test", "Invented Staff", "admin", True, None)


@pytest.mark.parametrize(
    ("code", "test"), [("TEST-000001", True), ("SUP-000001", False), ("SUP-TEST-1", False), ("", False), (None, False)]
)
def test_the_code_is_the_mark(code: str | None, test: bool) -> None:
    assert code_series.is_test(code) is test


@pytest.mark.parametrize("code", ["SUP-000001", "TEST-000001", "SUP-1234567"])
def test_both_series_are_codes(code: str) -> None:
    assert code_series.CODE_RE.fullmatch(code)


@pytest.mark.parametrize("code", ["TEST-1", "OLD-000001", "test-000001", "TEST-000001x"])
def test_anything_else_is_not_a_code(code: str) -> None:
    assert not code_series.CODE_RE.fullmatch(code)


def test_only_an_e2e_identity_sees_test_suppliers() -> None:
    assert code_series.sees(replace(STAFF, email=f"e2e-any@{E2E_MAIL_DOMAIN}"))
    assert not code_series.sees(STAFF)  # an admin too
    assert not code_series.sees(replace(STAFF, email=None))
    assert not code_series.sees(object())  # an owner session carries no address


def test_the_sql_names_the_alias_and_the_reader() -> None:
    assert code_series.unless("$3", "sp") == "($3::boolean OR sp.code NOT LIKE 'TEST-%')"
