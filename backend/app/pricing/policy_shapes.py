"""Shared pieces of the pricing policy value checks (split out of :mod:`app.pricing.policy_params`, file size limit;
AA-1175): the error every check raises, the map-shaped values and the lists of codes or domains (AA-1430).
:mod:`app.pricing.policy_params` re-exports :class:`PolicyValueError`; :mod:`app.pricing.pax_bands` raises it too, so
neither imports the other's module."""

from __future__ import annotations

import json
import re
from typing import Any

COUNTRY_RE = re.compile(r"^(\*|[A-Z]{2})$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
DOMAIN_RE = re.compile(r"^(?=.{4,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")
STORED_MAX = 2000  # technical-constant: the bk-050 CHECK pricing_policy_value_chk (length of value::text)


class PolicyValueError(ValueError):
    """A value outside its type or allowed range; the message says what is allowed."""


def currency_map(value: Any, key: str, max_items: int) -> dict[str, str]:
    """``{"<ISO country>" | "*": "<ISO currency>"}`` with a ``"*"`` entry, sorted by country."""
    if not isinstance(value, dict) or not value or len(value) > max_items:
        raise PolicyValueError(f"{key}: a map of country to currency is required")
    out = {}
    for country, currency in value.items():
        if not isinstance(country, str) or not COUNTRY_RE.match(country):
            raise PolicyValueError(f"{key}: {country!r} is not an ISO country code or *")
        if not isinstance(currency, str) or not CURRENCY_RE.match(currency):
            raise PolicyValueError(f"{key}: {currency!r} is not an ISO currency code")
        out[country] = currency
    if "*" not in out:
        raise PolicyValueError(f"{key}: an entry for * (every other country) is required")
    return dict(sorted(out.items()))


def code_list(value: Any, key: str, choices: tuple[str, ...]) -> list[str]:
    """``codes``: a sorted list of distinct codes from ``choices``."""
    if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
        raise PolicyValueError(f"{key}: a list of codes is required")
    unknown = sorted(set(value) - set(choices))
    if unknown:
        raise PolicyValueError(f"{key}: unknown code(s) {', '.join(unknown)} (allowed: {', '.join(choices)})")
    return sorted(set(value))


def domain_list(value: Any, key: str) -> list[str]:
    """``domains``: a sorted list of distinct lower-case domain names (``["gmail.com", ...]``; a leading ``@`` is
    dropped); empty is allowed. The whole list fits the stored value's bound."""
    if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
        raise PolicyValueError(f"{key}: a list of domain names is required")
    out = sorted({v.strip().lower().lstrip("@") for v in value if v.strip()})
    bad = [d for d in out if not DOMAIN_RE.match(d)]
    if bad:
        raise PolicyValueError(f"{key}: {', '.join(bad[:5])} is not a domain name (like example.com)")
    if len(json.dumps(out)) > STORED_MAX:
        raise PolicyValueError(f"{key}: the list is at most {STORED_MAX} characters")
    return out
