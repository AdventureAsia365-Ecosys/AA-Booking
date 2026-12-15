"""The integration bootstrap refuses a local cluster that AA-Partner's bootstrap already set up (lesson S296).

Two lanes ran the Booking and the Partner integration tests on one local Postgres: Partner's bootstrap sets the shared
role ``booking`` to NOLOGIN and this one sets it back to LOGIN, so each run broke the other app's tests. The guard is the
refusal itself; CI starts a fresh container per job and never meets it.
"""

from __future__ import annotations

import asyncio
import inspect

import pytest

from tests.integration import bootstrap_roles


class _FakeConn:
    def __init__(self, *, crm_app: bool, databases: tuple[str, ...] = ()) -> None:
        self._crm_app = crm_app
        self._databases = databases

    async def fetchval(self, query: str, *args: object) -> object:
        assert "pg_roles" in query and args == ("crm_app",)
        return 1 if self._crm_app else None

    async def fetch(self, query: str, *args: object) -> list[dict[str, str]]:
        assert "pg_database" in query
        wanted = args[0]
        return [{"datname": name} for name in self._databases if name in wanted]


def test_refuses_a_cluster_with_the_crm_runtime_role() -> None:
    with pytest.raises(SystemExit, match="this cluster serves the other app's tests; use a separate cluster"):
        asyncio.run(bootstrap_roles.refuse_shared_cluster(_FakeConn(crm_app=True)))


def test_refuses_a_cluster_with_the_crm_test_database() -> None:
    with pytest.raises(SystemExit, match="database crm_ci exists"):
        asyncio.run(bootstrap_roles.refuse_shared_cluster(_FakeConn(crm_app=False, databases=("crm_ci",))))


def test_passes_a_fresh_cluster() -> None:
    asyncio.run(bootstrap_roles.refuse_shared_cluster(_FakeConn(crm_app=False, databases=("booking_ci",))))
    assert asyncio.run(bootstrap_roles.foreign_app_marks(_FakeConn(crm_app=False))) == []


def test_bootstrap_checks_before_touching_any_role() -> None:
    source = inspect.getsource(bootstrap_roles.bootstrap)
    assert 0 < source.index("await refuse_shared_cluster(conn)") < source.index("await _ensure_role(")
