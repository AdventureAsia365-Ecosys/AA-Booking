"""Duplicate detection of the DMC list import (AA-1430, tech lead 18/12): which stored supplier a row is, if any.

The keys, in order (the first that hits decides):

1. the tax / business registration code (letters and digits only, case ignored); a placeholder ("N/A", "0", "-", a
   code without a digit or shorter than :data:`TAX_KEY_MIN`) is never a key;
2. the domain of the contact e-mail, unless it is on the pricing policy ``supplier_free_mail_domains`` (gmail.com and
   the like are shared by unrelated companies);
3. the cleaned company name (:func:`clean_name`: no accents, case or punctuation, without legal and trade words such
   as Co., Ltd, JSC, Travel, Tours) with the same country (a supplier without a country matches any).

One supplier on a key is a match. Several suppliers on one key, or no exact key but names at least
``supplier_name_match_pct`` similar (same country, visible suppliers only), are **possible duplicates**: the person
links the row to one of them or creates a new supplier; the import never merges on its own. The Supplier code column,
when given, is checked before all of these by :mod:`app.suppliers.list_import`.

Both settings are pricing policy parameters (Pricing > Policy, section hotels, bk-100), never code constants
(settings-lint); :data:`LEGAL_WORDS` is a vocabulary of the name cleaning, not a threshold.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

import asyncpg

from app.pricing import policy_values
from app.pricing.policy_params_hotels import SUPPLIER_FREE_MAIL, SUPPLIER_NAME_MATCH_PCT
from app.supply.hotel_master import similarity

# Words that do not tell two companies apart (legal forms and trade words; Vietnamese "cong ty TNHH" too).
LEGAL_WORDS = frozenset(
    "co company companies corp corporation inc incorporated llc ltd limited jsc jsco plc pte pvt private sdn bhd gmbh"
    " sa sas sarl srl bv ag pt tbk tnhh cty cong ty group the and travel travels tour tours".split()
)
MAX_CANDIDATES = 5  # technical-constant: how many possible duplicates a row lists (display size)
NOT_ALNUM = re.compile(r"[^A-Za-z0-9]+")
TAX_KEY_MIN = 5  # technical-constant: the shortest registration code read as one (shape, not a policy)


@dataclass(frozen=True)
class Settings:
    name_match_pct: int
    free_mail: frozenset[str]


async def settings(conn: asyncpg.Connection) -> Settings:
    """The two match settings in force today (503 ``policy_unavailable`` without one)."""
    policy = await policy_values.require_staff(
        conn, await policy_values.today_utc(conn), SUPPLIER_NAME_MATCH_PCT, SUPPLIER_FREE_MAIL
    )
    return Settings(policy.integer(SUPPLIER_NAME_MATCH_PCT), frozenset(policy.get(SUPPLIER_FREE_MAIL)))


def _words(name: Any) -> list[str]:
    text = unicodedata.normalize("NFKD", str(name or "").replace("đ", "d").replace("Đ", "D"))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", text).split()


def clean_name(name: Any) -> str:
    """ "Công ty TNHH Lantern Trails Travel Co., Ltd" -> "lantern trails"; a name made only of such words keeps them."""
    words = _words(name)
    kept = [w for w in words if w not in LEGAL_WORDS]
    return " ".join(kept or words)


def tax_key(code: Any) -> str:
    """The comparable code, or "" for a placeholder (no digit, too short, all zeros)."""
    key = NOT_ALNUM.sub("", str(code or "")).upper()
    real = len(key) >= TAX_KEY_MIN and any(c.isdigit() for c in key) and key.strip("0") != ""
    return key if real else ""


def mail_domain(email: Any) -> str | None:
    text = str(email or "").strip().lower()
    return text.rsplit("@", 1)[1] or None if "@" in text else None


@dataclass
class Index:
    """The stored suppliers with their keys computed once per run."""

    suppliers: list[dict[str, Any]]
    names: dict[str, str] = field(default_factory=dict)
    taxes: dict[str, str] = field(default_factory=dict)
    domains: dict[str, str | None] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for s in self.suppliers:
            self.names[s["id"]] = clean_name(s["company_name"])
            self.taxes[s["id"]] = tax_key(s.get("tax_code"))
            self.domains[s["id"]] = mail_domain(s.get("contact_email"))


def _same_country(supplier: dict[str, Any], country: str | None) -> bool:
    return country is None or supplier["country_code"] in (country, None)


def exact(index: Index, payload: dict[str, Any], cfg: Settings) -> tuple[str | None, list[dict[str, Any]]]:
    """The first key with a hit and the suppliers it hits: ``("tax_code" | "email_domain" | "name", [...])``."""
    tax = tax_key(payload.get("tax_code"))
    if tax:
        hits = [s for s in index.suppliers if index.taxes[s["id"]] == tax]
        if hits:
            return "tax_code", hits
    domain = mail_domain(payload.get("contact_email"))
    if domain and domain not in cfg.free_mail:
        hits = [s for s in index.suppliers if index.domains[s["id"]] == domain]
        if hits:
            return "email_domain", hits
    name, country = clean_name(payload.get("company_name")), payload.get("country_code")
    hits = [s for s in index.suppliers if index.names[s["id"]] == name and _same_country(s, country)]
    return ("name", hits) if hits else (None, [])


def near(index: Index, payload: dict[str, Any], cfg: Settings) -> list[tuple[dict[str, Any], int]]:
    """Visible suppliers of the same country whose cleaned name is at least ``name_match_pct`` similar, best first."""
    name, country = clean_name(payload.get("company_name")), payload.get("country_code")
    found = []
    for s in index.suppliers:
        if s["hidden_at"] is None and _same_country(s, country):
            score = similarity(name, index.names[s["id"]])
            if score >= cfg.name_match_pct:
                found.append((s, score))
    found.sort(key=lambda pair: (-pair[1], pair[0]["code"]))
    return found[:MAX_CANDIDATES]


def _sister(name: Any, country: str | None, named: dict[str, Any], suppliers: list[dict[str, Any]]) -> bool:
    """Whether another supplier has the name in the given country while ``named`` is in a different one (a supplier
    replaced by ``named``, or its replacement, is not another one)."""
    if not country or not named["country_code"] or named["country_code"] == country:
        return False
    names = {clean_name(name), clean_name(named["company_name"])}
    own = {named["id"], named.get("merged_into")} - {None}
    return any(
        s["country_code"] == country and own.isdisjoint((s["id"], s.get("merged_into")))
        and clean_name(s["company_name"]) in names
        for s in suppliers
    )  # fmt: skip


def same_company(
    name: Any, country: str | None, named: dict[str, Any], suppliers: list[dict[str, Any]], cfg: Settings
) -> bool:
    """Whether the name and country given next to a supplier's code can be that supplier's: the names are at least
    ``name_match_pct`` similar, and no other of ``suppliers`` has the name in the given country (:func:`_sister`)."""
    if similarity(clean_name(name), clean_name(named["company_name"])) < cfg.name_match_pct:
        return False
    return not _sister(name, country, named, suppliers)


def label(name: Any, country: str | None) -> str:
    """The company as a message names it: sister companies differ by their country only."""
    return f"{name} ({country})" if country else str(name)


def score(index: Index, payload: dict[str, Any], supplier: dict[str, Any]) -> int:
    return similarity(clean_name(payload.get("company_name")), index.names[supplier["id"]])
