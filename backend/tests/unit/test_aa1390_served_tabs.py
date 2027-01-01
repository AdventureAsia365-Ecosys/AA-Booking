"""AA-1390 — the served counts follow the tabs per role (root ADR 0025 decision 6): a peer app's Today is never sent a
queue whose page the staff admin hides from that person. The queue -> tab map against the registry paths and the
frontend's tab rule, then the route for a narrowed role, an administrator, an unlisted role and an unreadable row."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import my_work, role_tabs
from app import workqueue as wq
from app.auth.staff import PERMISSIONS
from tests.staff_tokens import LocalCis
from tests.unit.test_aa911_preview_cap import auth
from tests.unit.test_aa1389_workqueue_counts import (  # noqa: F401 — `counted` is a fixture this module uses
    PATH,
    _client,
    _conn,
    _row,
    _token,
    counted,
)

REGISTRY = Path(__file__).resolve().parents[3] / "docs/contracts/rules/workqueue.registry.v1.json"


@pytest.fixture(autouse=True)
def _fresh_tabs():
    role_tabs.clear_cache()
    yield
    role_tabs.clear_cache()


def _tab_of(path: str) -> str | None:
    """frontend/lib/rbac.ts tabOf: the longest tab id that is the path or a parent of it."""
    page = path.strip("/")
    return max((t for t in role_tabs.TABS if page == t or page.startswith(t + "/")), key=len, default=None)


def test_every_queue_maps_to_the_tab_of_its_registry_page():
    queues = json.loads(REGISTRY.read_text())["apps"]["booking"]["queues"]
    assert {key: _tab_of(q["path"]) for key, q in queues.items()} == wq.QUEUE_TABS
    assert list(wq.QUEUE_TABS) == list(wq.QUEUES)


def _served(role: str, matrix: role_tabs.Matrix | None) -> list[str]:
    """The keys served to ``role`` while the row holds ``matrix`` (None = the row cannot be read)."""
    cis, conn = LocalCis(), _conn(_row(role=role))

    def row(key: str):
        if key != role_tabs.KEY:
            return settings_row
        if matrix is None:
            raise RuntimeError("the row cannot be read")
        return {"value": json.dumps(matrix), "updated_at": None}

    fragment, settings_row = conn.rules[0]
    conn.on(fragment, row)
    with _client(cis, conn) as c:
        r = c.get(PATH, headers=auth(_token(cis, (f"booking-{role}",), amr=["pwd", "otp"])))
    assert r.status_code == 200 and r.json()["access"] == "granted", r.text
    return [q["key"] for q in r.json()["queues"]]


def _my_work(role: str) -> list[str]:
    return [t.key for t in my_work.TILES if t.key in wq.QUEUES and role in PERMISSIONS[t.capability]]


def test_a_narrowed_role_gets_only_the_queues_of_its_tabs(counted):  # noqa: F811
    assert {"b2b_on_request", "my_open_cases"} <= set(_my_work("sales"))
    keys = _served("sales", {"sales": ["b2b-desk"]})
    assert keys == ["b2b_on_request"] == counted  # a hidden queue is not even counted


def test_a_role_with_no_tab_gets_an_empty_list_not_an_error(counted):  # noqa: F811
    assert _served("sales", {"sales": []}) == [] == counted


@pytest.mark.parametrize("role", ["admin", "finance"])
def test_an_administrator_and_an_unlisted_role_are_not_narrowed(counted, role):  # noqa: F811
    assert _served(role, {"sales": ["b2b-desk"]}) == _my_work(role) != []


@pytest.mark.parametrize("role", ["sales", "contracting"])
def test_an_unreadable_row_serves_the_seed_never_every_tab(counted, role):  # noqa: F811
    seed = role_tabs.SEED[role]
    assert _served(role, None) == [k for k in _my_work(role) if wq.QUEUE_TABS[k] in seed] != []
