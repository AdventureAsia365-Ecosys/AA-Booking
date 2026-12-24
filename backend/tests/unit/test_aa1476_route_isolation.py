"""AA-1476 (go-live line DATA-05): every route is either an agency route scoped by ``app.b2b.access``, a staff route,
or one of the few reviewed open routes, and the review page lists exactly the agency and open routes the code has.

A new ``/booking/b2b/v1`` route, or a route without staff auth, fails here until it is added to
``docs/security/aa-1476-booking-agency-isolation.md`` with its scoping evidence.
"""

from __future__ import annotations

import importlib
import pkgutil
import re
from pathlib import Path
from typing import Any

from fastapi.routing import APIRoute

import app.routers as routers_pkg

REVIEW = Path(__file__).resolve().parents[3] / "docs" / "security" / "aa-1476-booking-agency-isolation.md"
B2B_PREFIX = "/booking/b2b/v1/"
B2B_DEP = "app.b2b.access.require_scope.<locals>.dependency"
STAFF_DEP = "app.auth.staff.current_staff"
ROW = re.compile(r"^\| `(GET|POST|PUT|PATCH|DELETE) (/booking/[^`]*)` \|", re.MULTILINE)


def _routes() -> list[tuple[str, APIRoute]]:
    found: list[tuple[str, APIRoute]] = []
    for info in pkgutil.iter_modules(routers_pkg.__path__):
        router = getattr(importlib.import_module(f"app.routers.{info.name}"), "router", None)
        found.extend((info.name, r) for r in getattr(router, "routes", ()) if isinstance(r, APIRoute))
    return found


def _deps(dependant: Any, out: set[str]) -> set[str]:
    for sub in dependant.dependencies:
        out.add(f"{getattr(sub.call, '__module__', '?')}.{getattr(sub.call, '__qualname__', '?')}")
        _deps(sub, out)
    return out


def _classified() -> dict[str, set[tuple[str, str]]]:
    kinds: dict[str, set[tuple[str, str]]] = {"b2b": set(), "staff": set(), "open": set()}
    for _, route in _routes():
        deps = _deps(route.dependant, set())
        kind = "b2b" if B2B_DEP in deps else "staff" if STAFF_DEP in deps else "open"
        kinds[kind].update((m, route.path) for m in route.methods)
    return kinds


def _reviewed() -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    rows = set(ROW.findall(REVIEW.read_text(encoding="utf-8")))
    b2b = {r for r in rows if r[1].startswith(B2B_PREFIX)}
    return b2b, rows - b2b


def test_agency_routes_are_exactly_the_b2b_prefix_and_never_take_staff_auth() -> None:
    kinds = _classified()
    assert kinds["b2b"], "no agency route found: the walk is broken"
    assert all(path.startswith(B2B_PREFIX) for _, path in kinds["b2b"]), kinds["b2b"]
    others = kinds["staff"] | kinds["open"]
    assert not [r for r in others if r[1].startswith(B2B_PREFIX)], "a /booking/b2b/v1 route without require_scope"
    for _, route in _routes():
        deps = _deps(route.dependant, set())
        assert not (B2B_DEP in deps and STAFF_DEP in deps), f"{route.path} takes both agency and staff auth"


def test_every_agency_route_is_on_the_review_page() -> None:
    reviewed, _ = _reviewed()
    code = _classified()["b2b"]
    assert sorted(code - reviewed) == [], "agency route(s) missing from the AA-1476 review page"
    assert sorted(reviewed - code) == [], "the AA-1476 review page lists agency route(s) the code no longer has"


def test_every_route_without_staff_or_agency_auth_is_a_reviewed_open_route() -> None:
    _, reviewed = _reviewed()
    code = _classified()["open"]
    assert sorted(code - reviewed) == [], "route(s) with neither staff nor agency auth, not on the review page"
    assert sorted(reviewed - code) == [], "the AA-1476 review page lists open route(s) the code no longer has"
    assert len(_classified()["staff"]) > 100  # the walk saw the staff routes too
