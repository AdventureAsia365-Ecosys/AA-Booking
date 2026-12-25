"""AA-1480 slice 5 (root docs/architecture/photo-delivery.md): no Booking code builds a photo URL on a CIS host.

CIS publishes the finished URL of every photo size (catalog views, CIS 566) and the API passes it on. A URL joined here
from the CIS host and a photo path would tie every photo to the CIS API being up, and would ignore the CIS setting that
chooses the photo host. Every API and web source file is scanned, comments left out:

- the photo route ``content/photos`` is written nowhere;
- the CIS API host, and the names that hold it, are read only by the two uses that are not photos;
- ``CIS_MEDIA_URL`` stays out of the source, the Dockerfiles, the env files and the workflows.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
ROUTE = re.compile(r"content/+photos")
CIS_HOST = re.compile(r"\bDEV_CIS_API_URL\b|\bcisApiUrl\b|\bCIS_API_URL\b|\bCIS_PUBLIC_API_BASE\b|api-cis\.")
MEDIA = "CIS_MEDIA_URL"
MAY_NAME_HOST = {
    "backend/app/settings.py",  # the issuer and key set of staff tokens
    "frontend/lib/config.ts",  # cisApiUrl(), for the Web Vitals ingest
    "frontend/lib/webVitalsForward.ts",
    "frontend/app/api/web-vitals/route.ts",
}
SOURCE = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}
CONFIG = {".yml", ".yaml", ".json", ".toml", ".sh"}
SKIP_DIRS = {"node_modules", ".next", ".venv", "tests", "e2e", "__pycache__", "out", "coverage"}


def _strip_comments(text: str, suffix: str) -> str:
    """The code without whole-line comments and docstrings; a trailing comment stays (stricter)."""
    if suffix == ".py":
        text = re.sub(r'(?m)^([ \t]*)"""(?:.|\n)*?"""[ \t]*$', "", text)
        return re.sub(r"(?m)^[ \t]*#.*$", "", text)
    text = re.sub(r"(?m)^[ \t]*\{?/\*(?:.|\n)*?\*/\}?[ \t]*$", "", text)
    return re.sub(r"(?m)^[ \t]*//.*$", "", text)


def findings(rel: str, text: str) -> list[str]:
    if MEDIA in text:
        return [f"{rel}: names {MEDIA}; the API sends the finished photo URL"]
    if Path(rel).suffix not in SOURCE:
        return []
    code, out = _strip_comments(text, Path(rel).suffix), []
    if ROUTE.search(code):
        out.append(f"{rel}: names the CIS photo route; use the URL the API sends")
    if CIS_HOST.search(code) and rel not in MAY_NAME_HOST:
        out.append(f"{rel}: reads the CIS API host; photos never need it")
    if rel in MAY_NAME_HOST and re.search(r"(?:photo|media)[^\n]*(?:CIS_API_URL|cisApiUrl|api-cis)", code, re.I):
        out.append(f"{rel}: puts the CIS API host next to a photo")
    return out


def _files() -> list[str]:
    def scanned(p: Path) -> bool:
        named = p.suffix in SOURCE | CONFIG or p.name.startswith((".env", "Dockerfile"))
        return named and ".test." not in p.name and p.is_file()

    return [
        p.relative_to(ROOT).as_posix()
        for top in ("backend", "frontend", ".github")
        for p in sorted((ROOT / top).rglob("*"))
        if not SKIP_DIRS & set(p.relative_to(ROOT).parts) and scanned(p)
    ]


def test_no_source_builds_a_photo_url_on_a_cis_host() -> None:
    files = _files()
    # The scan reaches the readers, the component, the build file and the workflows.
    assert MAY_NAME_HOST | {
        "backend/app/catalog/geo.py",
        "backend/app/catalog/trip_plans.py",
        "frontend/ui/booking/CisPhoto.tsx",
        "frontend/Dockerfile",
        ".github/workflows/deploy-admin-dev.yml",
    } <= set(files)
    assert [f for rel in files for f in findings(rel, (ROOT / rel).read_text(encoding="utf-8"))] == []


@pytest.mark.parametrize(
    ("rel", "code"),
    [
        ("backend/app/x.py", 'url = CIS_API + "/content/photos/" + photo_id'),
        ("backend/app/x.py", 'url = f"https://api-cis.example{path}?size=large"'),
        ("frontend/ui/X.tsx", "<img src={`${DEV_CIS_API_URL}${path}?size=small`} />"),
        ("frontend/lib/x.ts", "const u = cisApiUrl() + path;"),
        ("frontend/lib/config.ts", "export const PHOTO_BASE = DEV_CIS_API_URL;"),
        ("frontend/lib/config.ts", "export const CIS_MEDIA_URL = DEV_CIS_API_URL;"),
        (".github/workflows/x.yml", "  CIS_MEDIA_URL: https://photos.example"),
    ],
)
def test_the_guard_catches_a_joined_url(rel: str, code: str) -> None:
    assert findings(rel, code)


@pytest.mark.parametrize(
    ("rel", "code"),
    [
        ("backend/app/x.py", '"""The route /content/photos/<id>."""\n# api-cis.example/content/photos\nx = 1'),
        ("frontend/lib/x.ts", "// `<CIS API>/content/photos/<id>`\nconst x = photo.url_small;"),
    ],
)
def test_the_guard_ignores_prose(rel: str, code: str) -> None:
    assert findings(rel, code) == []
