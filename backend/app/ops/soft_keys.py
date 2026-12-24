"""Soft-key orphan checks generated from the contract register (AA-1473; data standards DM-4.2).

A cross-app key has no foreign key (DM-2.3), so nothing else notices a row that points at nothing. The root contract
register lists these keys in ``docs/contracts/rules/soft-keys.v1.json`` (byte copy in this repo at the same path; the
root check ``check_contracts.py`` M1 keeps the copy identical). For every key whose ``consumer`` is ``booking`` this
module renders one tour sync check file ``app/ops/tour_sync_checks/<id>.sql`` that the scheduled job
``bk_tour_sync_check`` (:mod:`app.ops.tour_sync`) runs: the count of keyed rows whose key is in none of the target
views (an orphan). A unit test renders them again from the copy and compares them with the committed files, so a file
edited by hand or a register change without regeneration fails.

Regenerate after the root register changed (copy the root file first), from ``backend/``::

    python -m app.ops.soft_keys --write
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

REGISTER = Path(__file__).resolve().parents[3] / "docs" / "contracts" / "rules" / "soft-keys.v1.json"
CHECKS_DIR = Path(__file__).with_name("tour_sync_checks")
CONSUMER = "booking"
NAME = re.compile(r"^[a-z_][a-z0-9_]*$")
QUALIFIED = re.compile(r"^[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*$")
ID = re.compile(r"^soft_key_[a-z0-9_]{3,60}$")
GENERATED = "app/ops/soft_keys.py from docs/contracts/rules/soft-keys.v1.json; do not edit, regenerate"


class RegisterError(ValueError):
    """The soft-key register cannot be rendered (an unsafe name, a missing field)."""


def _text(key: dict[str, Any], field: str) -> str:
    value = key.get(field)
    if not isinstance(value, str) or not value.strip() or "\n" in value or " | " in value:
        raise RegisterError(f"{key.get('id')}: {field} must be one line of text")
    return value.strip()


def _columns(owner: str, value: Any) -> list[str]:
    if not isinstance(value, list) or not value or not all(isinstance(c, str) and NAME.match(c) for c in value):
        raise RegisterError(f"{owner}: columns must be a non-empty list of plain column names")
    return value


def render(key: dict[str, Any]) -> str:
    """One check file for one soft key: orphans = keyed rows (every key column set) matched by no target."""
    kid = key.get("id")
    if not isinstance(kid, str) or not ID.match(kid):
        raise RegisterError(f"{kid}: the id is soft_key_<name> (lower case)")
    table = key.get("table")
    if not isinstance(table, str) or not QUALIFIED.match(table):
        raise RegisterError(f"{kid}: table must be <schema>.<table>")
    columns = _columns(kid, key.get("columns"))
    targets = key.get("targets")
    if not isinstance(targets, list) or not targets:
        raise RegisterError(f"{kid}: at least one target view")
    if not isinstance(key.get("gate"), bool):
        raise RegisterError(f"{kid}: gate is true or false")
    datasets = key.get("datasets") or []
    if not isinstance(datasets, list) or not all(isinstance(d, str) and "," not in d for d in datasets):
        raise RegisterError(f"{kid}: datasets is a list of dataset names")
    lines = [
        f"-- id: {kid}",
        "-- service: booking",
        f"-- compares: {_text(key, 'compares')}",
        "-- needs_empty_queue: yes",
        f"-- repair: {_text(key, 'repair')}",
        f"-- gate: {'yes' if key['gate'] else 'no'}",
    ]
    if datasets:
        lines.append(f"-- datasets: {', '.join(datasets)}")
    lines += [
        f"-- generated: {GENERATED}",
        "SELECT count(*) AS count",
        f"FROM {table} s",
        "WHERE " + "\nAND ".join(f"s.{c} IS NOT NULL" for c in columns),
    ]
    for n, target in enumerate(targets):
        view = target.get("view") if isinstance(target, dict) else None
        if not isinstance(view, str) or not QUALIFIED.match(view):
            raise RegisterError(f"{kid}: a target view must be <schema>.<view>")
        target_columns = _columns(f"{kid} {view}", target.get("columns"))
        if len(target_columns) != len(columns):
            raise RegisterError(f"{kid} {view}: as many target columns as key columns")
        match = " AND ".join(f"t{n}.{tc} = s.{c}" for tc, c in zip(target_columns, columns, strict=True))
        lines.append(f"AND NOT EXISTS (SELECT 1 FROM {view} t{n} WHERE {match})")  # noqa: S608 — names checked by regex
    return "\n".join(lines) + "\n"


def expected_files(register: dict[str, Any], consumer: str = CONSUMER) -> dict[str, str]:
    """``{file name: text}`` of every check this consumer runs for the register."""
    keys = register.get("keys")
    if register.get("version") != 1 or not isinstance(keys, list):
        raise RegisterError("the register is version 1 with a list of keys")
    out = {}
    for key in keys:
        if key.get("consumer") == consumer:
            out[f"{key['id']}.sql"] = render(key)
    return out


def drift(register_path: Path = REGISTER, folder: Path = CHECKS_DIR) -> list[str]:
    """What differs between the committed generated files and the register (empty when in step)."""
    want = expected_files(json.loads(register_path.read_text(encoding="utf-8")))
    have = {p.name: p.read_text(encoding="utf-8") for p in folder.glob("soft_key_*.sql")}
    problems = [f"{name}: missing" for name in sorted(set(want) - set(have))]
    problems += [f"{name}: not in the register (delete it)" for name in sorted(set(have) - set(want))]
    problems += [
        f"{name}: differs from the register" for name in sorted(set(want) & set(have)) if want[name] != have[name]
    ]
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Render the Booking soft-key orphan checks from the contract register")
    ap.add_argument("--write", action="store_true", help="write the files (default: only report drift)")
    a = ap.parse_args(argv)
    if a.write:
        want = expected_files(json.loads(REGISTER.read_text(encoding="utf-8")))
        for old in CHECKS_DIR.glob("soft_key_*.sql"):
            if old.name not in want:
                old.unlink()
        for name, text in want.items():
            (CHECKS_DIR / name).write_text(text, encoding="utf-8")
    problems = drift()
    for p in problems:
        print(f"soft keys: {p}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
