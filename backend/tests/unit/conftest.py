"""Unit test isolation: the catalog view feature detection (AA-986 L5) and the trip-plan destinations (AA-996) are
per-process caches; every test starts without them, so a test that scripts a ready view or a tour's places never leaks
into the next one."""

from __future__ import annotations

import os as _os
from collections.abc import Iterator

import pytest

from app.auth import pilot_fence
from app.catalog import liveness, trip_plans

# S272 incident: under a git hook git exports GIT_DIR / GIT_WORK_TREE / GIT_INDEX_FILE; a test that runs git in tmp_path
# with the inherited env rewrites the real clone. No unit test may inherit them.
for _name in (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
    "GIT_PREFIX",
):
    _os.environ.pop(_name, None)


@pytest.fixture(autouse=True)
def _fresh_catalog_detection() -> Iterator[None]:
    liveness.reset_cache()
    trip_plans.DESTINATIONS_CACHE.clear()
    pilot_fence.reset()
    yield
    liveness.reset_cache()
    trip_plans.DESTINATIONS_CACHE.clear()
    pilot_fence.reset()



# AA-1466: the older hold / confirm / quote test files whose fake connections answer none of app.b2b.sale_dmc's reads.
SALE_DMC_OFF = frozenset({
    "test_aa1088_trip_length", "test_aa1356_fit_only", "test_aa1358_confirm_gate", "test_aa1361_booking_invoices",
    "test_b2b_api", "test_b2b_hold_flow",
})  # fmt: skip


@pytest.fixture(autouse=True)
def _sale_dmc_off(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """AA-1466: in the files of :data:`SALE_DMC_OFF` the hold and confirm re-checks pass and no quote line names a
    DMC. The re-checks themselves are tested in ``test_aa1466_hold_keeps_the_sale.py`` (unit) and on PostgreSQL."""
    if request.module.__name__.rsplit(".", 1)[-1] not in SALE_DMC_OFF:
        return
    from app.b2b import sale_dmc

    async def passes(*_args: object, **_kwargs: object) -> None:
        return None

    async def no_dmc(_conn: object, component_ids: list[str], _costs: object) -> list[None]:
        return [None] * len(component_ids)

    monkeypatch.setattr(sale_dmc, "check_at_hold", passes)
    monkeypatch.setattr(sale_dmc, "check_at_confirm", passes)
    monkeypatch.setattr(sale_dmc, "for_lines", no_dmc)
