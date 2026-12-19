"""CI guard ``settings-lint`` (AA-1096, S279 thresholds program, root audit 2026-11-13-S279 section 5.4).

Tech lead rule S279: every threshold, limit, cap, floor, ceiling, quota, budget, retry limit or retention window of
Booking is an admin-editable value (Booking: a parameter of ``booking.pricing_policy``, Pricing > Policy, maker-checker,
versioned, audited), never a code literal, an env var or a config file value alone. This guard covers the governed
packages (:data:`GOVERNED`: B2B, operations, retention, pricing, agency billing) and fails on:

1. a module-level UPPER_CASE constant holding a number whose name reads like policy (``*_MAX``, ``MAX_*``, ``*_DAYS``,
   ``*_HOURS``, ``*_LIMIT``, ``*_PCT``, ``*_ATTEMPTS``, ...), unless its line carries ``# technical-constant: <why>``
   or it is in :data:`BASELINE` (the constants that predate the rule, each classified: a technical bound, or a known
   gap with its follow-up). A new one fails until a person decides: a policy parameter, or a technical constant;
2. a number read from the process environment (``int(os.environ[...])``, ``float(getenv(...))``, ``Decimal(...)``);
3. a :data:`BASELINE` entry whose constant is gone (the baseline only shrinks);
4. a pricing policy parameter that no code reads and that does not say why on the page (``used_by="stored"`` needs
   ``pending``, shown as the "not enforced yet" badge), or a reading module that does not name its key (the other
   direction is ``test_aa1091_policy_guard.test_parameters_in_use_are_read_by_their_module``);
5. a parameter with no seed in the unit-test policy (``tests/unit/fakes.POLICY_SEED``). The migration seed of every
   key is checked on PostgreSQL (``tests/integration/test_aa1091_pricing_policy.py``: every parameter has a value in
   force after the migrations), not here: under MIG-4 the code PR is pushed before its migration is on main.

6. **The rest of ``app/`` is a ratchet** (S280): the same scan over every module outside :data:`GOVERNED` (minus the
   vendored CIS byte copy in :data:`EXCLUDED`) fails on a finding that is not in the JSON baseline of 14/11/2026
   (``snapshots/aa1096_settings_lint_rest_baseline.json``: unclassified, a list that only shrinks). Fix: a pricing
   policy parameter or ``# technical-constant: <why>``. Rewrite that baseline only to remove entries:
   ``python -m tests.unit.test_aa1096_settings_lint`` (from ``backend/``).

7. **No env var for a policy parameter** (AA-1096 l5, tech lead S279: env vars stay one release as an emergency
   override, then go). Booking never had such an override (``booking.pricing_policy`` has no env column and
   Terraform sets none), so the rule is strict from day one: no module of ``app/`` reads an env var (any type, not
   only a number) named after a parameter (``<KEY>`` or ``BOOKING_<KEY>``, upper case), so a value that is a parameter
   can never also come from the environment.

8. **No policy value inline either** (AA-1449, S316: the tech lead had to remind the rule again for price version
   durations). Over every module of ``app/`` (minus :data:`EXCLUDED`) a finding is a number other than 0 in
   ``timedelta(...)`` (``timedelta(<unit>=1)``, the calendar step "next day", is not one), a number compared directly
   with ``.days`` / ``.hours`` / ``.seconds`` / ``.minutes`` / ``.weeks`` / ``total_seconds()``, or a numeric
   default of an argument named like policy (``max_attempts=5``, ``hold_hours=48``; ``limit`` alone is a page size,
   not one). A finding fails unless a line of the expression carries ``# technical-constant: <why>`` or it is in
   ``snapshots/aa1449_inline_literals_baseline.json`` (counts per finding on 19/12/2026, a list that only shrinks).

The scanner is self-tested on planted values. CI: the job "Settings Lint" (.github/workflows/ci.yml) runs this file as
a check of its own (the name is the same in AA-Partner and AA-TripPlanner-Web); "Unit Tests" runs it too.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from app.pricing import policy_params
from tests.unit.fakes import POLICY_SEED

APP = Path(__file__).resolve().parents[2] / "app"
GOVERNED = ("b2b", "ops", "retention", "pricing", "agency_billing")
# Rule 6: the vendored AA-CIS-App byte copy (ADR 0006 §8 rule 9) is linted by its owner; a marker here breaks the copy.
EXCLUDED = ("auth/identity_verifier.py",)
REST_BASELINE = Path(__file__).resolve().parent / "snapshots" / "aa1096_settings_lint_rest_baseline.json"
POLICY_NAME = re.compile(
    r"(^|_)(MAX|MIN|CAP|LIMIT|THRESHOLD|PCT|USD|ATTEMPTS|RETRIES|DAYS|HOURS|MINUTES|SECONDS|TTL|WINDOW|DEFAULT"
    r"|INCREMENTS|BANDS|QUOTA|BUDGET|FLOOR|CEILING|STEPS)(_|$)"
)
ESCAPE = "# technical-constant:"

T = "technical bound (size, page, batch, precision, input range or protocol), not a business policy"
JOB = "job runner mechanics (attempts, batch, pause) like every job kind; follow-up: job-kind settings (audit 3.2)"
GAP = "known gap: a business value still in code; follow-up of AA-1096 (implementation notes, Should know)"
BASELINE: dict[tuple[str, str], str] = {
    ("b2b/agency_pricing.py", "MAX_ROWS"): T,
    ("b2b/agency_pricing.py", "MAX_DISCOUNT"): T + " (the input bound of an agency discount, staff data)",
    ("b2b/allotments.py", "MAX_SEATS"): T,
    ("b2b/allotments.py", "MAX_RELEASE_DAYS"): T,
    ("b2b/cancellation.py", "MAX_TIERS"): T,
    ("b2b/cancellation.py", "MAX_DAYS"): T,
    ("b2b/cancellation.py", "PCT_PLACES"): T,
    ("b2b/components.py", "MAX_RATE_LOOKUPS"): T + " (query budget of one quote)",
    ("b2b/departure_board.py", "MAX_WINDOW"): T,
    ("b2b/departure_board.py", "MAX_PAGE"): T,
    ("b2b/departure_fees.py", "MAX_SEATS"): T,
    ("b2b/departure_fees.py", "MAX_PRICE"): T,
    ("b2b/departure_fees.py", "MAX_NOTE"): T,
    ("b2b/departure_fees.py", "MAX_PAGE"): T,
    ("b2b/departure_ops.py", "MAX_POINT"): T,
    ("b2b/departure_ops.py", "MAX_NOTE"): T,
    ("b2b/departure_watch.py", "MAX_ATTEMPTS"): JOB,
    ("b2b/departure_watch.py", "MAX_LISTED"): T,
    ("b2b/departures.py", "MAX_CAPACITY"): T,
    ("b2b/departures.py", "LIST_DAYS"): T,
    ("b2b/departures.py", "MAX_CUTOFF_DAYS"): T + " (input bound; the value is staff data per departure)",
    ("b2b/departures.py", "MAX_DECISION_DAYS"): T + " (input bound; the default is departure_decision_days_default)",
    ("b2b/departures.py", "MAX_GENERATE_DAYS"): T,
    ("b2b/departures.py", "MAX_GENERATE_DATES"): T,
    ("b2b/desk.py", "MAX_PAGE"): T,
    ("b2b/desk.py", "DEFAULT_WINDOW_BEFORE"): T + " (the desk list's default date filter, a view setting)",
    ("b2b/desk.py", "DEFAULT_WINDOW_AFTER"): T + " (the desk list's default date filter, a view setting)",
    ("b2b/desk.py", "MAX_WINDOW"): T,
    ("b2b/desk_bookings.py", "MAX_PAGE"): T,
    ("b2b/errors.py", "MAX_MESSAGE"): T,
    ("b2b/events.py", "DEFAULT_LIMIT"): T,
    ("b2b/events.py", "MAX_LIMIT"): T,
    ("b2b/expiry.py", "MAX_BATCHES"): JOB,
    ("b2b/expiry.py", "MAX_ATTEMPTS"): JOB,
    ("b2b/invoices.py", "DEFAULT_LIMIT"): T,
    ("b2b/invoices.py", "MAX_LIMIT"): T,
    ("b2b/invoices.py", "MAX_OFFSET"): T,
    ("b2b/plan_components.py", "MAX_COMPONENTS"): T,
    ("b2b/plan_span.py", "MAX_DAYS"): T,
    ("b2b/price_adjustments.py", "MAX_AMOUNT"): T,
    ("b2b/price_adjustments.py", "MAX_REASON"): T,
    ("b2b/quotes.py", "LINE_INCREMENTS"): GAP + " (VND quote line rounding, next to rounding_increment_by_currency)",
    ("b2b/tariff.py", "MAX_ROWS"): T,
    ("b2b/tariff.py", "MAX_CELLS"): T,
    ("b2b/tenant_pull.py", "MAX_ATTEMPTS"): JOB,
    ("b2b/tenant_pull.py", "SLOT_SECONDS"): JOB,
    ("b2b/tenant_pull.py", "NAME_MAX"): T,
    ("b2b/terms.py", "PCT"): T,
    ("ops/files.py", "MAX_BYTES"): T + " (tied to the staff BFF body cap; the retired ops_docs_max_bytes row)",
    ("ops/files.py", "MAX_BASE64_CHARS"): T,
    ("ops/files.py", "PRESIGN_SECONDS"): T,
    ("ops/files.py", "MAX_ACTIVE_PER_ENTITY"): T,
    ("ops/files.py", "MAX_NAME"): T,
    ("ops/lifecycle.py", "MAX_ATTEMPTS"): JOB,
    ("ops/lifecycle.py", "MAX_BATCHES"): JOB,
    ("ops/lifecycle.py", "MAX_CASE_IDS"): T,
    ("ops/lifecycle.py", "MAX_LISTED"): T,
    ("ops/money.py", "MAX_AMOUNT"): T,
    ("ops/money.py", "MAX_SCHEDULE_ROWS"): T,
    ("ops/supplier_bills.py", "MAX_PAGE"): T,
    ("ops/supplier_bills.py", "MAX_LINES"): T,
    ("ops/supplier_bills.py", "MAX_FUTURE_DAYS"): T + " (a bill dated in the future is a typo guard)",
    ("ops/supplier_bookings.py", "MAX_PAGE"): T,
    ("ops/trip_checks.py", "MAX_PAGE"): T,
    ("retention/jobs.py", "RUN_MAX_ROWS"): GAP + " (retention run safety cap; DM-7.2 approval, audit 3.2 low)",
    ("retention/jobs.py", "DEFAULT_PAUSE_MS"): JOB,
    ("retention/jobs.py", "MAX_ATTEMPTS"): JOB,
    ("retention/jobs.py", "OVERRIDE_MIN_AGE_DAYS"): T + " (the floor of a Dev-only test override, env-gated)",
    ("retention/jobs.py", "OVERRIDE_MAX_ROWS"): T + " (the cap of a Dev-only test override, env-gated)",
    ("retention/runner.py", "BATCH_SIZE_MAX"): JOB,
    ("pricing/policy.py", "MAX_ROWS"): T,
    ("pricing/policy_admin.py", "MAX_REASON"): T,
    ("pricing/policy_params.py", "MAX_LIST"): T,
    ("pricing/seasons_admin.py", "REASON_MAX"): T,
    ("pricing/seasons_admin.py", "NAME_MAX"): T,
    ("agency_billing/drafts.py", "MAX_ATTEMPTS"): JOB,
    ("agency_billing/export.py", "MAX_DAYS"): T,
    ("agency_billing/invoices.py", "MAX_LINES"): T,
    ("agency_billing/reminders.py", "MAX_ATTEMPTS"): JOB,
    ("agency_billing/reminders.py", "MAX_INVOICES"): JOB,
}
NUMBER_CALLS = ("int", "float", "Decimal")


def _has_number(node: ast.AST) -> bool:
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return True
        if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) == "Decimal":
            return True
    return False


def _reads_env(node: ast.AST) -> bool:
    for n in ast.walk(node):
        if isinstance(n, ast.Attribute) and n.attr in ("environ", "getenv"):
            return True
        if isinstance(n, ast.Name) and n.id in ("environ", "getenv"):
            return True
    return False


def lint(rel: str, source: str) -> list[str]:
    """What settings-lint refuses in one module (``rel`` = its path under app/)."""
    tree = ast.parse(source)
    lines = source.splitlines()
    found: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        else:
            targets = [node.target] if isinstance(node, ast.AnnAssign) else []
        value = getattr(node, "value", None)
        for target in targets:
            if not (isinstance(target, ast.Name) and target.id.isupper() and value is not None):
                continue
            if not POLICY_NAME.search(target.id) or not _has_number(value):
                continue
            if (rel, target.id) in BASELINE or ESCAPE in lines[node.lineno - 1]:
                continue
            found.append(f"{rel}:{node.lineno}: constant {target.id} = {ast.unparse(value)[:60]}")
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) in NUMBER_CALLS:
            if any(_reads_env(a) for a in [*node.args, *(k.value for k in node.keywords)]):
                found.append(f"{rel}:{node.lineno}: a number read from the environment `{ast.unparse(node)[:60]}`")
    return found


def governed_modules() -> list[str]:
    return sorted(str(p.relative_to(APP)) for d in GOVERNED for p in (APP / d).rglob("*.py"))


@pytest.mark.parametrize("rel", governed_modules())
def test_no_new_policy_constant_or_env_number(rel: str) -> None:
    assert lint(rel, (APP / rel).read_text(encoding="utf-8")) == []


def test_every_baseline_entry_still_exists_and_says_why() -> None:
    for (rel, name), why in BASELINE.items():
        assert why, (rel, name)
        text = (APP / rel).read_text(encoding="utf-8")
        assert f"\n{name} = " in text or f"\n{name}: " in text, f"{rel}: {name} is gone; drop it from BASELINE"


def test_a_stored_parameter_says_why_it_is_not_enforced() -> None:
    for key, param in policy_params.PARAMS.items():
        assert param.section in policy_params.SECTIONS, key
        if param.used_by == "stored":
            assert param.pending.strip(), f"{key}: a stored parameter needs pending (the 'not enforced yet' badge)"
            assert policy_params.describe(param)["not_enforced_reason"] == param.pending
        else:
            assert not param.pending, f"{key}: read by {param.used_by}, so it has no pending text"
            assert policy_params.describe(param)["not_enforced_reason"] is None


def test_every_parameter_is_seeded_in_the_unit_policy() -> None:
    assert set(POLICY_SEED) == set(policy_params.PARAMS), "tests/unit/fakes.POLICY_SEED must seed every parameter"


@pytest.mark.parametrize(
    "planted",
    [
        "HOLD_HOURS = 48\n",
        "MAX_REMINDERS = 5\n",
        "from decimal import Decimal\nFLOOR_PCT = Decimal('0.2')\n",
        "import os\nx = int(os.environ.get('HOLD_HOURS', '48'))\n",
        "from os import getenv\nx = float(getenv('FEE'))\n",
    ],
)
def test_settings_lint_catches_a_planted_value(planted: str) -> None:
    assert lint("b2b/quotes.py", planted)


def test_settings_lint_allows_an_explained_technical_constant() -> None:
    assert lint("b2b/quotes.py", "MAX_PAGE = 100  # technical-constant: page size of a list endpoint\n") == []
    assert lint("b2b/quotes.py", "STATUSES = ('a', 'b')\nNAME = 'x'\n") == []


# --- rule 6: the rest of app/ (ratchet) ------------------------------------------------------------------------------

_FOUND = re.compile(
    r"^(?P<rel>[^:]+):\d+: (?:constant (?P<name>\w+) = |a number read from the environment `(?P<env>.*)`$)"
)


def rest_modules() -> list[str]:
    """Every module of app/ outside GOVERNED and EXCLUDED (path under app/)."""
    out = []
    for p in sorted(APP.rglob("*.py")):
        rel = p.relative_to(APP).as_posix()
        if "__pycache__" in p.parts or rel.split("/", 1)[0] in GOVERNED or rel.startswith(EXCLUDED):
            continue
        out.append(rel)
    return out


def rest_key(finding: str) -> str:
    """A line-number-free key of one lint() finding: ``<rel>:<NAME>`` or ``<rel>:env:<expression>``."""
    m = _FOUND.match(finding)
    assert m, finding
    return f"{m['rel']}:{m['name']}" if m["name"] else f"{m['rel']}:env:{m['env']}"


def rest_findings() -> list[str]:
    keys = set()
    for rel in rest_modules():
        keys |= {rest_key(f) for f in lint(rel, (APP / rel).read_text(encoding="utf-8"))}
    return sorted(keys)


def _rest_baseline() -> list[str]:
    return json.loads(REST_BASELINE.read_text(encoding="utf-8"))["findings"]


def test_no_new_policy_constant_or_env_number_in_the_rest_of_app() -> None:
    new = sorted(set(rest_findings()) - set(_rest_baseline()))
    assert not new, (
        "policy-looking constants / env numbers with no setting (make each a pricing policy parameter, or mark "
        f"'{ESCAPE} <why>'): {new}"
    )


def test_the_rest_baseline_only_shrinks() -> None:
    stale = sorted(set(_rest_baseline()) - set(rest_findings()))
    assert not stale, (
        f"remove these from {REST_BASELINE.name} (python -m tests.unit.test_aa1096_settings_lint): {stale}"
    )


def test_the_rest_scope_skips_the_governed_packages_and_the_vendored_copy() -> None:
    rest = rest_modules()
    assert rest and not any(r.split("/", 1)[0] in GOVERNED for r in rest)
    assert "auth/identity_verifier.py" not in rest and "settings.py" in rest
    assert rest_key("catalog/x.py:12: constant MAX_ROWS = 5") == "catalog/x.py:MAX_ROWS"
    assert (
        rest_key("a.py:3: a number read from the environment `int(os.environ['X'])`") == "a.py:env:int(os.environ['X'])"
    )


# --- rule 8: inline literals (AA-1449) -------------------------------------------------------------------------------

INLINE_BASELINE = Path(__file__).resolve().parent / "snapshots" / "aa1449_inline_literals_baseline.json"
DURATION_ATTRS = ("days", "hours", "seconds", "minutes", "weeks")
PAGE_SIZE_ARGS = ("limit",)


def _literal_number(node: ast.AST | None) -> float | None:
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        node = node.operand
    if isinstance(node, ast.Constant) and type(node.value) in (int, float) and node.value != 0:
        return node.value
    return None


def _is_duration(node: ast.AST) -> bool:
    if isinstance(node, ast.Attribute) and node.attr in DURATION_ATTRS:
        return True
    return isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "total_seconds"


def _call_name(node: ast.Call) -> str:
    return getattr(node.func, "id", getattr(node.func, "attr", ""))


def inline_lint(rel: str, source: str) -> list[str]:
    """Rule 8 findings of one module as ``<rel>:<kind>:<expression>`` (no line number: the baseline survives edits)."""
    tree = ast.parse(source)
    lines = source.splitlines()
    hits: list[tuple[ast.AST, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _call_name(node) == "timedelta":
            values = [_literal_number(a) for a in [*node.args, *(k.value for k in node.keywords)]]
            if any(v is not None and v != 1 for v in values):
                hits.append((node, "timedelta"))
        elif isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            for a, b in zip(sides, sides[1:], strict=False):
                if (_is_duration(a) and _literal_number(b) is not None) or (
                    _is_duration(b) and _literal_number(a) is not None
                ):
                    hits.append((node, "compare"))
                    break
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            args = node.args
            positional = [*args.posonlyargs, *args.args]
            pairs = list(zip(positional[len(positional) - len(args.defaults) :], args.defaults, strict=True))
            pairs += [(a, d) for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True) if d is not None]
            for arg, default in pairs:
                if arg.arg in PAGE_SIZE_ARGS or _literal_number(default) is None:
                    continue
                if POLICY_NAME.search(arg.arg.upper()):
                    hits.append((default, f"default {arg.arg}"))
    found = []
    for node, kind in hits:
        span = lines[node.lineno - 1 : (node.end_lineno or node.lineno)]
        if any(ESCAPE in line for line in span):
            continue
        found.append(f"{rel}:{kind}:{ast.unparse(node)[:80]}")
    return found


def inline_modules() -> list[str]:
    return [
        p.relative_to(APP).as_posix()
        for p in sorted(APP.rglob("*.py"))
        if "__pycache__" not in p.parts and not p.relative_to(APP).as_posix().startswith(EXCLUDED)
    ]


def inline_findings() -> dict[str, int]:
    counts: dict[str, int] = {}
    for rel in inline_modules():
        for f in inline_lint(rel, (APP / rel).read_text(encoding="utf-8")):
            counts[f] = counts.get(f, 0) + 1
    return dict(sorted(counts.items()))


def _inline_baseline() -> dict[str, int]:
    return json.loads(INLINE_BASELINE.read_text(encoding="utf-8"))["findings"]


def test_no_new_inline_policy_literal() -> None:
    base = _inline_baseline()
    new = {k: n for k, n in inline_findings().items() if n > base.get(k, 0)}
    assert not new, (
        "inline durations / limits with no setting (read a pricing policy parameter, or mark the line "
        f"'{ESCAPE} <why>'): {new}"
    )


def test_the_inline_baseline_only_shrinks() -> None:
    current = inline_findings()
    stale = {k: n for k, n in _inline_baseline().items() if current.get(k, 0) < n}
    assert not stale, f"lower these in {INLINE_BASELINE.name} (python -m tests.unit.test_aa1096_settings_lint): {stale}"


@pytest.mark.parametrize(
    "planted",
    [
        "from datetime import timedelta\nHOLD = timedelta(days=30)\n",
        "import datetime as dt\ndef f(a, b):\n    return (b - a).days > 366\n",
        "def f(d):\n    return d.total_seconds() >= 3600\n",
        "def f(d):\n    return 7 < d.days\n",
        "def hold(case, hold_hours=48):\n    return case\n",
        "async def run(*, max_attempts=5):\n    return 1\n",
    ],
)
def test_inline_lint_catches_a_planted_value(planted: str) -> None:
    assert inline_lint("b2b/quotes.py", planted)


@pytest.mark.parametrize(
    "allowed",
    [
        "from datetime import timedelta\nNEXT = timedelta(days=1)\nZERO = timedelta(0)\n",
        "def f(d):\n    return d.days < 0\n",
        "def f(n, facts):\n    return 1 <= n < facts.days\n",
        "def page(limit=50, name='x', flag=True):\n    return limit\n",
        "from datetime import timedelta\nX = timedelta(days=31)  # technical-constant: one calendar month window\n",
        "def f(d):\n    return (\n        d.days\n        > 31  # technical-constant: a calendar month\n    )\n",
    ],
)
def test_inline_lint_allows_a_technical_value(allowed: str) -> None:
    assert inline_lint("b2b/quotes.py", allowed) == []


def _write_inline_baseline(current: dict[str, int]) -> None:
    INLINE_BASELINE.write_text(
        json.dumps(
            {
                "_doc": "AA-1449 settings-lint rule 8 baseline: inline durations, duration comparisons and policy-named"
                " numeric defaults of app/ on 19/12/2026 (finding -> count), not classified yet. Only shrinks.",
                "findings": current,
            },
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":  # rewrite the rule 6 and rule 8 baselines to the current findings (only to remove entries)
    inline = inline_findings()
    if INLINE_BASELINE.exists():  # never adds a finding or raises a count: a new one is fixed or marked instead
        old = _inline_baseline()
        inline = {k: min(n, old[k]) for k, n in inline.items() if k in old}
    _write_inline_baseline(inline)
    print(f"wrote {INLINE_BASELINE.name} ({len(inline)} entries)")
    current = rest_findings()
    REST_BASELINE.write_text(
        json.dumps(
            {
                "_doc": "AA-1096 settings-lint rule 6 baseline: policy-looking constants and env numbers of app/ "
                "outside the governed packages on 14/11/2026, not classified yet. Only shrinks.",
                "findings": current,
            },
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"wrote {REST_BASELINE.name} ({len(current)} entries)")


# ── 7. no env var for a policy parameter (AA-1096 l5) ──────────────────────────────────────────────────────────────


def _env_names_read(tree: ast.AST) -> list[tuple[int, str]]:
    """(line, name) of each env read with a literal name: os.environ.get / os.getenv / getenv / os.environ[...]."""
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
            f = node.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            if name == "getenv" or (name == "get" and "environ" in ast.unparse(f)):
                out.append((node.lineno, str(node.args[0].value)))
        elif isinstance(node, ast.Subscript) and "environ" in ast.unparse(node.value):
            if isinstance(node.slice, ast.Constant):
                out.append((node.lineno, str(node.slice.value)))
    return out


def _parameter_env_names() -> set[str]:
    names = {key.upper().replace(".", "_") for key in policy_params.PARAMS}
    return names | {f"BOOKING_{n}" for n in names}


def env_parameter_findings(files: list[Path] | None = None) -> list[str]:
    forbidden = _parameter_env_names()
    out = []
    for path in files if files is not None else sorted(APP.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        rel = path.relative_to(APP).as_posix() if path.is_relative_to(APP) else path.name
        out += [
            f"{rel}:{line}: env {name} is a pricing policy parameter"
            for line, name in _env_names_read(tree)
            if name in forbidden
        ]
    return out


def test_no_module_reads_an_env_var_named_after_a_policy_parameter() -> None:
    assert env_parameter_findings() == []


def test_the_env_parameter_rule_catches_a_planted_read(tmp_path: Path) -> None:
    key = sorted(policy_params.PARAMS)[0].upper().replace(".", "_")
    src = tmp_path / "zz_planted.py"
    src.write_text(
        f'import os\nA = os.environ.get("{key}")\nB = os.getenv("BOOKING_{key}", "x")\nC = os.environ["ZZ_OK"]\n',
        encoding="utf-8",
    )
    assert len(env_parameter_findings([src])) == 2
