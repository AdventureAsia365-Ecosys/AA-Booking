"""The in-memory Booking of the supplier pack importer's unit tests (AA-1187 step 2,
``tests/unit/test_aa1187_pack_import.py``): :class:`World` holds the rows the service calls see, :func:`install`
replaces those calls (``suppliers.*``, ``records.*``, ``hotel_master.*``, ``rates.*``, ...) with fakes over it, and
:class:`PackConn` answers the SQL the importer runs itself. A transaction (the outer savepoint and every nested one)
snapshots the world and restores it on rollback. Invented names only."""

from __future__ import annotations

import copy
import itertools
from datetime import date
from typing import Any

import pytest

from app.auth.staff import Staff
from app.errors import Conflict, NotFound
from app.suppliers import service as suppliers
from app.supply import (
    activity_import,
    contract_terms,
    hotel_master,
    rate_review,
    rate_sheet,
    rate_sheet_match,
    rates,
    records,
)
from tests.unit.fakes import ScriptedConn

PLACES = {"hoi an": {"destination_id": "dest-hoi-an", "country_code": "VN"}}
COUNTRY_NAMES = {"viet nam": "VN"}

# ── The in-memory world ───────────────────────────────────────────────────────


class World:
    """Booking's rows as the service calls see them. ``seq`` is outside the snapshot, like a DB sequence."""

    def __init__(self) -> None:
        self.seq = itertools.count(1)
        self.suppliers: dict[str, dict[str, Any]] = {}
        self.hotels: dict[str, dict[str, Any]] = {}
        self.links: dict[tuple[str, str], dict[str, Any]] = {}  # (hotel id, supplier id) -> link
        self.rooms: dict[str, dict[str, Any]] = {}
        self.aliases: list[dict[str, Any]] = []
        self.services: dict[str, dict[str, Any]] = {}
        self.contracts: dict[str, dict[str, Any]] = {}
        self.rates: dict[str, dict[str, Any]] = {}
        self.imports: dict[str, dict[str, Any]] = {}  # contract id -> import record
        self.audit: list[str] = []
        self.near_hotels: set[str] = set()  # names the duplicate check of the hotel master flags
        self.findings: list[dict[str, Any]] = []  # what rate_review.checks answers
        self.fail: dict[str, BaseException] = {}  # service name -> the error it raises
        # AA-1362: the administrator's active payment bases (booking.supplier_profile_option kind terms_basis)
        self.bases: set[str] = set(contract_terms.PROFILE_BASES)

    STATE = ("suppliers", "hotels", "links", "rooms", "aliases", "services", "contracts", "rates", "imports", "audit")

    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy({k: getattr(self, k) for k in self.STATE})

    def restore(self, snap: dict[str, Any]) -> None:
        for k, v in copy.deepcopy(snap).items():
            setattr(self, k, v)

    def new_id(self, kind: str) -> tuple[str, int]:
        n = next(self.seq)
        return f"{kind}-{n}", n

    def counts(self) -> dict[str, int]:
        return {k: len(getattr(self, k)) for k in self.STATE if k != "audit"}

    def add_supplier(self, **kw: Any) -> dict[str, Any]:
        sid, n = self.new_id("sup")
        row = {
            "id": sid,
            "code": f"SUP-{n:06d}",
            "status": "active",
            "country_code": "VN",
            "created_by": "someone",
            "writers": [],
            **kw,
        }
        self.suppliers[sid] = row
        return row

    def add_hotel(self, name: str, *, status: str = "active", rooms: tuple[str, ...] = ()) -> dict[str, Any]:
        hid, n = self.new_id("htl")
        self.hotels[hid] = {"id": hid, "code": f"HTL-{n:06d}", "name": name, "status": status}
        for r in rooms:
            rid, _ = self.new_id("room")
            self.rooms[rid] = {"id": rid, "hotel_id": hid, "name": r, "status": status}
        return self.hotels[hid]

    def add_service(self, supplier: dict[str, Any], title: str, unit: str, **kw: Any) -> dict[str, Any]:
        vid, n = self.new_id("svc")
        row = {
            "id": vid,
            "code": f"SVC-{n:06d}",
            "title": title,
            "unit": unit,
            "status": "active",
            "service_type": "transfer",
            "destination_id": "dest-hoi-an",
            "supplier_id": supplier["id"],
            "supplier_code": supplier["code"],
            **kw,
        }
        self.services[vid] = row
        return row

    def add_contract(self, supplier: dict[str, Any], status: str, *, has_terms: bool = False) -> dict[str, Any]:
        cid, _ = self.new_id("k")
        self.contracts[cid] = {
            "id": cid,
            "supplier_id": supplier["id"],
            "title": "Ember 2027",
            "valid_from": date(2027, 1, 1),
            "valid_to": None,
            "currency": "USD",
            "reference": None,
            "status": status,
            "has_terms": has_terms,
        }
        return self.contracts[cid]

    # ── The importer's own SQL ──

    def supplier_by_name(self, name: str, country: str | None) -> str | None:
        return next(
            (
                s["id"]
                for s in self.suppliers.values()
                if s["company_name"].lower() == name.lower() and s.get("country_code") == country
            ),
            None,
        )

    def hotel_by_code(self, sid: str, code: str) -> str | None:
        return next(
            (
                h
                for (h, s), link in self.links.items()
                if s == sid and (link["supplier_hotel_code"] or "").upper() == code
            ),
            None,
        )

    def _room_hit(self, room: dict[str, Any], name: str, sid: str) -> bool:
        aliases = (
            a["alias"].lower()
            for a in self.aliases
            if a["room_type_id"] == room["id"] and a["supplier_id"] in (None, sid)
        )
        return room["name"].lower() == name.lower() or name.lower() in aliases

    def room(self, hotel_id: str, name: str, sid: str) -> str | None:
        return next(
            (r["id"] for r in self.rooms.values() if r["hotel_id"] == hotel_id and self._room_hit(r, name, sid)), None
        )

    def service_key(self, sid: str, kind: str, title: str, dest: str | None) -> str | None:
        return next(
            (
                v["id"]
                for v in self.services.values()
                if v["supplier_id"] == sid
                and v["service_type"] == kind
                and v["title"].lower() == title.lower()
                and v.get("destination_id") == dest
            ),
            None,
        )

    def contract(self, sid: str, title: str, valid_from: date) -> dict[str, Any] | None:
        return next(
            (
                k
                for k in self.contracts.values()
                if k["supplier_id"] == sid and k["title"].lower() == title.lower() and k["valid_from"] == valid_from
            ),
            None,
        )

    def import_record(self, sid: str, cid: str, prev: Any, sha: str, name: Any, rows: int, *rest: Any) -> None:
        self.imports[cid] = {
            "supplier_id": sid,
            "previous": prev,
            "sha": sha,
            "file_name": name,
            "rows": rows,
            "by": rest[-1],
        }

    def rooms_match(self, sid: str) -> rate_sheet_match.Rooms:
        linked = {h: link for (h, s), link in self.links.items() if s == sid}
        hotels = [
            {
                "hotel_code": self.hotels[h]["code"],
                "dmc_code": (link["supplier_hotel_code"] or "").upper() or None,
                "hotel_id": h,
            }
            for h, link in linked.items()
        ]
        rows = [
            {
                "hotel_code": None,
                "dmc_code": None,
                "hotel_id": r["hotel_id"],
                "name": r["name"],
                "room_type": r["name"].lower(),
                "id": r["id"],
                "status": r["status"],
                "hotel_status": self.hotels[r["hotel_id"]]["status"],
            }
            for r in self.rooms.values()
            if r["hotel_id"] in linked
        ]
        aliases = [
            {
                "hotel_id": self.rooms[a["room_type_id"]]["hotel_id"],
                "id": a["room_type_id"],
                "alias": a["alias"].lower(),
                "own": a["supplier_id"] is not None,
            }
            for a in self.aliases
            if self.rooms[a["room_type_id"]]["hotel_id"] in linked
        ]
        return rate_sheet_match.Rooms(rows, hotels, aliases)


class Tx:
    """A transaction or savepoint: a snapshot of the world, restored on rollback."""

    def __init__(self, conn: PackConn) -> None:
        self.conn, self.snap = conn, None

    async def start(self) -> None:
        self.snap = self.conn.world.snapshot()
        self.conn.depth += 1

    async def commit(self) -> None:
        self.conn.depth -= 1
        self.conn.outcome.append(("commit", self.conn.depth))

    async def rollback(self) -> None:
        self.conn.world.restore(self.snap)
        self.conn.depth -= 1
        self.conn.outcome.append(("rollback", self.conn.depth))

    async def __aenter__(self) -> Tx:
        await self.start()
        return self

    async def __aexit__(self, kind: Any, *_: Any) -> bool:
        await (self.rollback() if kind else self.commit())
        return False


class PackConn(ScriptedConn):
    def __init__(self, world: World) -> None:
        super().__init__()
        self.world, self.depth, self.outcome = world, 0, []
        w = world
        self.on("FROM booking.countries WHERE lower(name)", lambda name: COUNTRY_NAMES.get(name.lower()))
        self.on("FROM booking.suppliers WHERE lower(btrim(company_name))", w.supplier_by_name)
        self.on(
            "FROM booking.suppliers WHERE country_code = $1",
            lambda country: [dict(s) for s in w.suppliers.values() if s["country_code"] == country],
        )
        self.on("SELECT supplier_hotel_code, is_preferred", lambda h, s: w.links.get((h, s)))
        self.on("SELECT hotel_id::text FROM booking.hotel_supplier_links", w.hotel_by_code)
        self.on("SELECT t.id::text AS id FROM booking.hotel_room_types t", w.room)
        self.on("SELECT 1 FROM booking.hotel_room_types t WHERE t.id", lambda r, n, s: w._room_hit(w.rooms[r], n, s))
        self.on("SELECT id::text AS id FROM booking.services", w.service_key)
        self.on("FROM booking.supplier_contracts k", w.contract)
        self.on(
            "SELECT id::text AS id FROM booking.supplier_rates",
            lambda cid: [{"id": r["id"]} for r in w.rates.values() if r["contract_id"] == cid],
        )
        self.on(
            "SELECT upper(s.code) AS code",
            lambda sid: [{"code": v["code"].upper(), **v} for v in w.services.values() if v["supplier_id"] == sid],
        )
        self.on("INSERT INTO booking.rate_sheet_imports", w.import_record)
        self.on(
            "SELECT kind, code FROM booking.supplier_profile_option WHERE active",
            lambda: [{"kind": "terms_basis", "code": c} for c in sorted(w.bases)],
        )

    def transaction(self, **_: Any) -> Tx:  # type: ignore[override]
        return Tx(self)


def install(monkeypatch: pytest.MonkeyPatch, w: World) -> None:  # noqa: C901 — one fake per service call
    def failing(name: str) -> None:
        if name in w.fail:
            raise w.fail[name]

    async def resolve_supplier(_c: Any, ref: str, *, lock: bool = False) -> dict[str, Any]:
        found = next((s for s in w.suppliers.values() if ref in (s["id"], s["code"])), None)
        if found is None:
            raise NotFound("supplier_not_found", f"no supplier {ref}")
        return dict(found)

    async def create_supplier(_c: Any, staff: Staff, data: dict[str, Any]) -> dict[str, Any]:
        failing("create_supplier")
        row = w.add_supplier(**data, status="pending", created_by=staff.cis_user_id)
        w.audit.append(f"supplier.created {row['code']}")
        return dict(row)

    async def update_supplier(_c: Any, _s: Staff, ref: str, changes: dict[str, Any]) -> dict[str, Any]:
        failing("update_supplier")
        row = w.suppliers[ref]
        changed = sorted(k for k, v in changes.items() if row.get(k) != v)
        row.update(changes)
        return {**row, "changed": changed}

    async def create_contract(_c: Any, _s: Staff, ref: str, data: dict[str, Any], *, allow_pending: bool = False):
        assert allow_pending  # the pack's draft for a pending supplier
        k = w.add_contract(w.suppliers[ref], "draft")
        k.update(data)
        return dict(k)

    async def update_contract(_c: Any, _s: Staff, cid: str, changes: dict[str, Any]) -> dict[str, Any]:
        w.contracts[cid].update({k: v for k, v in changes.items() if k != "status"})
        return dict(w.contracts[cid])

    async def get_contract(_c: Any, cid: str, *, lock: bool = False) -> dict[str, Any]:
        return dict(w.contracts[cid])

    async def resolve(_c: Any, kind: records.Kind, ref: str, *, lock: bool = False) -> dict[str, Any]:
        table = w.hotels if kind is records.HOTEL else w.services
        found = next((r for r in table.values() if ref in (r["id"], r["code"])), None)
        if found is None:
            raise NotFound(f"{kind.entity}_not_found", f"no {kind.entity} {ref}")
        return dict(found)

    async def create_record(_c: Any, kind: records.Kind, _s: Staff, data: dict[str, Any], *, allow_pending=False):
        assert allow_pending
        supplier = w.suppliers[data["supplier_id"]]
        status = "inactive" if supplier["status"] == "pending" else "active"
        if kind is records.SERVICE:
            return dict(
                w.add_service(
                    supplier,
                    data["title"],
                    data["unit"],
                    status=status,
                    **{k: v for k, v in data.items() if k in ("service_type", "destination_id")},
                )
            )
        failing("create_hotel")
        if data["name"] in w.near_hotels and not data.get("not_duplicate_reason"):
            raise Conflict("hotel_possible_duplicate", f"{data['name']} looks like a hotel already in Booking")
        hotel = w.add_hotel(data["name"], status=status)
        hotel["data"] = data
        w.links[(hotel["id"], supplier["id"])] = {"supplier_hotel_code": None, "is_preferred": False}
        return dict(hotel)

    async def create_room_type(_c: Any, _s: Staff, hotel_id: str, values: dict[str, Any], *, allow_inactive=False):
        assert allow_inactive
        rid, _ = w.new_id("room")
        w.rooms[rid] = {"id": rid, "hotel_id": hotel_id, "name": values["name"], "status": "inactive"}
        return dict(w.rooms[rid])

    async def add_link(_c: Any, _s: Staff, hotel_id: str, link: dict[str, Any], *, allow_pending: bool = False):
        assert allow_pending
        w.links[(hotel_id, link["supplier_id"])] = {k: v for k, v in link.items() if k != "supplier_id"}

    async def update_link(_c: Any, _s: Staff, hotel_id: str, sid: str, changes: dict[str, Any]) -> None:
        if changes.get("is_preferred"):  # the hotel master keeps one preferred DMC per hotel
            for (h, _), link in w.links.items():
                if h == hotel_id:
                    link["is_preferred"] = False
        w.links[(hotel_id, sid)].update(changes)

    async def add_alias(_c: Any, _s: Staff, room_id: str, alias: str, sid: str) -> None:
        w.aliases.append({"room_type_id": room_id, "alias": alias, "supplier_id": sid})

    async def put_terms(_c: Any, _s: Staff, cid: str, terms: dict[str, Any]) -> None:
        w.contracts[cid].update(has_terms=bool(terms), terms=terms)

    async def create_rate(_c: Any, _s: Staff, cid: str, data: dict[str, Any]) -> dict[str, Any]:
        failing("create_rate")
        rid, _ = w.new_id("rate")
        w.rates[rid] = {"id": rid, "contract_id": cid, **data}
        return w.rates[rid]

    async def delete_rate(_c: Any, _s: Staff, rid: str) -> None:
        del w.rates[rid]

    async def checks(_c: Any, _sid: str, _k: Any, matched: list[Any], _seasons: Any, *, exclude: str | None = None):
        previous = next((k for k in w.contracts.values() if k["status"] == "published"), None)
        return w.findings, {"added": len(matched), "exclude": exclude}, previous

    async def place(_c: Any, token: str) -> tuple[dict[str, Any] | None, str | None]:
        found = PLACES.get(token.lower())
        return (dict(found), None) if found else (None, f"no CIS place named '{token}'")

    async def max_rows(_c: Any) -> int:
        return 2000

    async def load(_c: Any, sid: str) -> rate_sheet_match.Rooms:
        return w.rooms_match(sid)

    for module, name, fake in (
        (suppliers, "resolve_supplier", resolve_supplier),
        (suppliers, "create_supplier", create_supplier),
        (suppliers, "update_supplier", update_supplier),
        (suppliers, "create_contract", create_contract),
        (suppliers, "update_contract", update_contract),
        (suppliers, "get_contract", get_contract),
        (records, "resolve", resolve),
        (records, "create_record", create_record),
        (records, "create_room_type", create_room_type),
        (hotel_master, "add_link", add_link),
        (hotel_master, "update_link", update_link),
        (hotel_master, "add_alias", add_alias),
        (contract_terms, "put_terms", put_terms),
        (rates, "create_rate", create_rate),
        (rates, "delete_rate", delete_rate),
        (rate_review, "checks", checks),
        (activity_import, "_place", place),
        (rate_sheet, "max_rows", max_rows),
        (rate_sheet_match, "load", load),
    ):
        monkeypatch.setattr(module, name, fake)
