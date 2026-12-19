"""The approve class of the A10g approve probes (AA-1155 T5, root ADR 0006a A10g), split out of
:mod:`app.auth.e2e_staff` (S316, the 800-line file limit).

The approve class is root spec D4, the same rule as ``app.auth.custom_roles.is_approve_class``, kept here so the
TEMPORARY E2E fence imports nothing of the auth core. Removed with the A10 family at go-live (AA-1054).
"""

from __future__ import annotations

import re
from typing import Any

_APPROVE_SUFFIX = re.compile(r"\.approve(_[a-z0-9_]+)?$")
_APPROVE_NAMED = frozenset(
    {
        "supplier.activate",
        "contract.publish",
        "stop_sale.approve",
        "payout.write",
        "payment.verify",
        "billing_config.write",
        "staff.admin",
        "supplier_bank.read",  # bk-067 (AA-1158 part 2): it decrypts full account numbers
    }
)


def approve_class(permission: str) -> bool:
    return bool(_APPROVE_SUFFIX.search(permission)) or permission in _APPROVE_NAMED


def route_permissions(route: Any) -> frozenset[str]:
    """The permissions the route's gates check (``app.auth.staff.require`` marks each dependency), recursively."""
    found: set[str] = set()
    stack = [getattr(route, "dependant", None)]
    while stack:
        dependant = stack.pop()
        for dep in getattr(dependant, "dependencies", ()) or ():
            permission = getattr(dep.call, "permission", None)
            if isinstance(permission, str):
                found.add(permission)
            stack.append(dep)
    return frozenset(found)
