"""AA-1480 slice 4: every catalog answer that carries a CIS photo hands out the URLs the CIS views publish (real
PostgreSQL, role ``booking``, the CI stub of the catalog views).

- Before / after: ``aa1480_answers_before.json`` holds the answers of every changed route over the invented rows below,
  recorded on the code before this change. Every field in it still has the same value; the change only adds fields.
- While the CIS setting ``cis.photos.public_host`` is ``cis_api``, the URL of each photo is the one the staff admin used
  to build itself from the path (CIS host + path + ``?size=``), so every screen loads the same address.
- With the setting on ``cdn`` every URL is the file of the photos CDN, a hand-made place cover is passed as is, and a
  view without the URL columns leaves the URLs null and everything else as it was.

``AA1480_RECORD=1`` writes the recording again (only ever on the code before the change)."""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.db import Database
from app.main import create_app
from app.settings import Settings
from tests.staff_tokens import LocalCis

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

BEFORE = Path(__file__).with_name("aa1480_answers_before.json")
STAFF = "it-1480-content"
HANOI = "d0000000-0000-4000-8000-000000000001"
HOI_AN = "d0000000-0000-4000-8000-000000000003"
LAHORE = "d0000000-0000-4000-8000-000000000005"  # no photo
TOUR_COVER = "aa148000-0000-4000-8000-00000000000a"
TOUR_FIRST_PHOTO = "aa148000-0000-4000-8000-00000000000b"  # photos, but no cover on its catalog row
TOUR_NO_PHOTO = "aa148000-0000-4000-8000-00000000000c"
HAND_MADE = "https://covers.example/fern-gate.jpg?id=7"
SIZES = ("large", "medium", "small")
CIS_API = "https://api-cis.lumiguides.it.com"
CDN = "https://img.lumiguides.it.com"
# What CIS 566 publishes for the path ``/content/photos/<name>`` under each value of the setting.
HOST_SQL = {
    "cis_api": f"'{CIS_API}' || path || '?size={{size}}'",
    "cdn": f"'{CDN}/testland/' || split_part(path, '/', 4) || '-{{width}}.webp?v=0a1b2c3d4e5f'",
}
WIDTHS = {"large": 1600, "medium": 960, "small": 600}
ROUTES = (
    "/catalog/trip-plans?sort=title",
    f"/catalog/trip-plans/{TOUR_COVER}",
    f"/catalog/trip-plans/{TOUR_FIRST_PHOTO}",
    f"/catalog/trip-plans/{TOUR_NO_PHOTO}",
    "/catalog/geo/destinations",
    f"/catalog/geo/destinations/{HANOI}",
    f"/catalog/geo/destinations/{LAHORE}",
    "/catalog/geo/countries",
    "/catalog/geo/countries/VN",
    "/catalog/geo/countries/LA",
    "/catalog/geo/countries/PK",
)


def published(path: str, size: str, host: str) -> str:
    if host == "cis_api":
        return f"{CIS_API}{path}?size={size}"
    return f"{CDN}/testland/{path.rsplit('/', 1)[1]}-{WIDTHS[size]}.webp?v=0a1b2c3d4e5f"


async def publish(conn: asyncpg.Connection, host: str) -> None:
    """The URL columns as CIS 566 fills them for this value of the setting."""
    exprs = {s: HOST_SQL[host].format(size=s, width=WIDTHS[s]) for s in SIZES}
    for view in ("catalog.v_tour_photo", "catalog.v_destination_photo"):
        await conn.execute(f"UPDATE {view} SET " + ", ".join(f"url_{s} = {e}" for s, e in exprs.items()))  # noqa: S608
    cover = ", ".join(f"cover_url_{s} = {e.replace('path', 'cover_photo_path')}" for s, e in exprs.items())
    await conn.execute(f"UPDATE catalog.v_tour SET {cover}")  # noqa: S608


async def _clear(conn: asyncpg.Connection) -> None:
    await conn.execute(
        "TRUNCATE catalog.v_tour, catalog.v_tour_photo, catalog.v_destination_photo, catalog.stub_destination_state"
    )


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _clear(conn)
    await conn.execute(
        "INSERT INTO booking.staff_users (cis_user_id, name, role, active)"
        " VALUES ($1, 'Content', 'content_creator', true)"
        " ON CONFLICT (cis_user_id) DO UPDATE SET role = EXCLUDED.role, active = true",
        STAFF,
    )
    await conn.executemany(
        "INSERT INTO catalog.v_tour (source_id, tour_id, title, country, duration_days, cover_photo_path, photo_count)"
        " VALUES ($1, $1::text::uuid, $2, $3, 4, $4, $5)",
        [
            (TOUR_COVER, "Amber Ridge Walk", "Vietnam", "/content/photos/c", 2),
            (TOUR_FIRST_PHOTO, "Birch Lake Loop", "Laos", None, 2),
            (TOUR_NO_PHOTO, "Cedar Gate Days", "Laos", None, 0),
        ],
    )
    await conn.executemany(
        "INSERT INTO catalog.v_destination_photo (photo_id, destination_id, path, position)"
        " VALUES ($1::text::uuid, $2::text::uuid, $3, $4)",
        [
            ("f0000000-0000-4000-8000-000000000001", HANOI, "/content/photos/a", 1),
            ("f0000000-0000-4000-8000-000000000002", HANOI, "/content/photos/b", 2),
            ("f0000000-0000-4000-8000-000000000003", HOI_AN, "/content/photos/a", 1),
        ],
    )
    await conn.executemany(
        "INSERT INTO catalog.v_tour_photo (photo_id, source_id, path, place_label, position)"
        " VALUES ($1::text::uuid, $2, $3, $4, $5)",
        [
            ("f0000000-0000-4000-8000-000000000011", TOUR_COVER, "/content/photos/c", "Fern Gate", 1),
            ("f0000000-0000-4000-8000-000000000012", TOUR_COVER, "/content/photos/a", None, 2),
            ("f0000000-0000-4000-8000-000000000013", TOUR_FIRST_PHOTO, "/content/photos/d", "Moss Steps", 1),
            ("f0000000-0000-4000-8000-000000000014", TOUR_FIRST_PHOTO, "/content/photos/e", None, 2),
        ],
    )
    try:
        yield conn
    finally:
        await _clear(conn)
        await conn.execute("DELETE FROM booking.staff_users WHERE cis_user_id = $1", STAFF)
        await conn.close()


@pytest_asyncio.fixture
async def read(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[Any]:
    settings = Settings(database_url=migrated_booking_dsn, db_ssl="disable", environment="test", git_sha="ci")
    db, cis = Database(settings), LocalCis()
    transport = httpx.ASGITransport(app=create_app(settings, db, cis.verifier()))
    headers = {"Authorization": f"Bearer {cis.token(sub=STAFF, cis_role='reviewer')}"}
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://booking/booking", headers=headers) as c:

            async def answers() -> dict[str, Any]:
                out = {}
                for route in ROUTES:
                    r = await c.get(route)
                    assert r.status_code == 200, f"{route}: {r.text}"
                    out[route] = steady(r.json())
                return out

            yield answers
    finally:
        await db.close()


def steady(node: Any) -> Any:
    """The answer without the clock fields (the stub rows are stamped now())."""
    if isinstance(node, dict):
        return {k: steady(v) for k, v in node.items() if k not in ("updated_at", "published_at")}
    return [steady(v) for v in node] if isinstance(node, list) else node


def missing(before: Any, after: Any, at: str = "") -> list[str]:
    """Where ``after`` lost or changed something ``before`` had; added fields are fine."""
    if isinstance(before, dict) and isinstance(after, dict):
        return [m for k, v in before.items() for m in missing(v, after.get(k, "<absent>"), f"{at}.{k}")]
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        return [m for i, v in enumerate(before) for m in missing(v, after[i], f"{at}[{i}]")]
    return [] if before == after else [f"{at}: {before!r} -> {after!r}"]


def photos(node: Any) -> Iterator[tuple[str | None, dict[str, str | None]]]:
    """Every (path, {size: url}) of an answer: covers and gallery photos."""
    if isinstance(node, dict):
        if "cover_photo_path" in node:
            yield node["cover_photo_path"], {s: node[f"cover_url_{s}"] for s in SIZES}
        if "path" in node:
            yield node["path"], {s: node[f"url_{s}"] for s in SIZES}
    for child in node.values() if isinstance(node, dict) else node if isinstance(node, list) else ():
        yield from photos(child)


async def test_the_answers_keep_every_field_they_had(read: Any, admin: asyncpg.Connection) -> None:
    await publish(admin, "cis_api")
    after = await read()
    if os.environ.get("AA1480_RECORD"):
        BEFORE.write_text(json.dumps(after, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    assert missing(json.loads(BEFORE.read_text(encoding="utf-8")), after) == []


@pytest.mark.parametrize("host", ["cis_api", "cdn"])
async def test_every_photo_carries_the_url_cis_publishes(read: Any, admin: asyncpg.Connection, host: str) -> None:
    await publish(admin, host)
    answers = await read()
    for route, answer in answers.items():
        for path, urls in photos(answer):
            assert urls == {s: published(path, s, host) if path else None for s in SIZES}, (route, path)
    if host == "cdn":
        assert CIS_API not in json.dumps(answers)
    plans = {i["source_id"]: i for i in answers[ROUTES[0]]["items"]}
    # The row without a cover on its catalog row shows its first photo, path and URLs of the same photo.
    assert plans[TOUR_FIRST_PHOTO]["cover_url_small"] == published("/content/photos/d", "small", host)
    vn, la = answers["/catalog/geo/countries/VN"], answers["/catalog/geo/countries/LA"]
    assert vn["cover_url_large"] == published("/content/photos/a", "large", host)
    assert la["cover_url_large"] == published("/content/photos/d", "large", host)
    assert [p["url_small"] for p in vn["photo_items"]] == [
        published(f"/content/photos/{n}", "small", host) for n in ("a", "b", "c")
    ]


async def test_a_hand_made_place_cover_is_passed_as_is(read: Any, admin: asyncpg.Connection) -> None:
    await publish(admin, "cdn")
    await admin.execute(
        "INSERT INTO catalog.stub_destination_state (destination_id, hand_made_cover) VALUES ($1::text::uuid, $2)",
        LAHORE,
        HAND_MADE,
    )
    place = (await read())[f"/catalog/geo/destinations/{LAHORE}"]
    assert place["cover_photo_path"] is None and place["photos"] == []
    assert {place[f"cover_url_{s}"] for s in SIZES} == {HAND_MADE}


async def test_photos_without_a_published_url_keep_their_path(read: Any) -> None:
    answers = await read()  # the stub rows carry no URL: the page shows its neutral tile
    found = [p for a in answers.values() for p in photos(a)]
    assert any(path for path, _ in found)
    assert all(url is None for _, urls in found for url in urls.values())


async def test_a_photo_view_without_the_url_columns_degrades_as_before(read: Any, admin: asyncpg.Connection) -> None:
    await publish(admin, "cis_api")
    full = await read()
    await admin.execute("ALTER TABLE catalog.v_destination_photo RENAME COLUMN url_medium TO url_medium_off")
    try:
        answers = await read()
    finally:
        await admin.execute("ALTER TABLE catalog.v_destination_photo RENAME COLUMN url_medium_off TO url_medium")
    # Countries keep their counts, paths and captions; only the URLs are missing. A place has no photo list.
    vn, whole = answers["/catalog/geo/countries/VN"], full["/catalog/geo/countries/VN"]
    assert vn["photos"] == 3 and vn["cover_photo_path"] == "/content/photos/a" and vn["cover_url_large"] is None
    assert [(p["path"], p["caption"]) for p in vn["photo_items"]] == [
        (p["path"], p["caption"]) for p in whole["photo_items"]
    ]
    assert answers[f"/catalog/geo/destinations/{HANOI}"]["photos"] == []


async def test_a_photo_saved_twice_shows_once_in_the_plan(read: Any, admin: asyncpg.Connection) -> None:
    """Two rows of one file share the path (CIS 290): the gallery shows the first one and keeps the order."""
    await admin.executemany(
        "INSERT INTO catalog.v_tour_photo (photo_id, source_id, path, place_label, position)"
        " VALUES ($1::text::uuid, $2, $3, $4, $5)",
        [
            ("f0000000-0000-4000-8000-000000000021", TOUR_COVER, "/content/photos/c", "Fern Gate", 3),
            ("f0000000-0000-4000-8000-000000000022", TOUR_COVER, "/content/photos/b", None, 4),
        ],
    )
    await publish(admin, "cis_api")
    plan = (await read())[f"/catalog/trip-plans/{TOUR_COVER}"]
    assert [(p["path"], p["position"]) for p in plan["photos"]] == [
        ("/content/photos/c", 1),
        ("/content/photos/a", 2),
        ("/content/photos/b", 4),
    ]
    assert plan["photos"][0]["photo_id"] == "f0000000-0000-4000-8000-000000000011"
