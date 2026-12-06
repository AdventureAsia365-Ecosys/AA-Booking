"""One resolution order for contract-driven terms (root ADR 0024 decision 4; AA-1355): pure, no database.

:func:`merge` takes the layers of one counterparty, most specific first (DMC side today: the contract's terms, then
the AA default of Pricing > Policy), and gives each key its value with the layer it came from. A layer value of
``None`` means "this layer sets nothing" (an override column left NULL), so the next layer answers. A key no layer
sets is :data:`~app.terms.registry.NOT_STATED` (value ``None``): only a rule without an AA default can end there
(ADR 0024 decision 12, the DMC price hold).

The agency side (agency x tour > tour > agency agreement > AA default) uses the same merge with more layers in a later
slice; the CRM and CIS never resolve terms (decision 4).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from app.terms import registry


@dataclass(frozen=True)
class Layer:
    source: str  # registry.CONTRACT | registry.DEFAULT
    ref: str | None  # the contract id of a contract layer, None for the AA default
    values: Mapping[str, Any]


@dataclass(frozen=True)
class Resolved:
    value: Any
    source: str
    ref: str | None

    def out(self, key: str) -> dict[str, Any]:
        return {"value": registry.out_value(key, self.value), "source": self.source, "ref": self.ref}


def merge(layers: Iterable[Layer], keys: Iterable[str]) -> dict[str, Resolved]:
    """Each key's value from the first layer (most specific first) that sets it, else not stated."""
    ordered = list(layers)
    out: dict[str, Resolved] = {}
    for key in keys:
        found = next((layer for layer in ordered if layer.values.get(key) is not None), None)
        out[key] = (
            Resolved(found.values[key], found.source, found.ref)
            if found is not None
            else Resolved(None, registry.NOT_STATED, None)
        )
    return out


def basis(resolved: Mapping[str, Resolved], contract_id: str | None) -> dict[str, Any]:
    """The stored basis of a decision (``supplier_requests.terms_basis``): the contract consulted and each value with
    its source (staff only, ``conf:commercial``)."""
    return {"contract_id": contract_id, "rules": {key: r.out(key) for key, r in resolved.items()}}


def basis_value(stored: Mapping[str, Any] | None, key: str) -> Any:
    """A value of a stored basis, or ``None`` when the basis (a request sent before bk-087) or the key is absent."""
    if not stored:
        return None
    entry = (stored.get("rules") or {}).get(key)
    return entry.get("value") if isinstance(entry, Mapping) else None
