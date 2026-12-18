"""AA-1446 (contract booking.b2b.v1 1.23): a tour priced from its own price versions stays in the agency product
feed after its last published price ended, marked ``awaiting_prices`` (split out of test_b2b_api.py: file size).
Names are invented."""

from __future__ import annotations

from datetime import UTC, datetime

from tests.staff_tokens import LocalM2M
from tests.unit.test_b2b_api import _client, _conn, _headers


def test_aa1446_a_still_priced_hand_plan_is_not_awaiting_prices() -> None:
    m2m = LocalM2M()
    hand = "8e000000-0000-4000-8000-0000000011a9"
    product = {"source_system": "cis", "sellable": True, "has_fixed_departures": False, "updated_at": datetime.now(UTC)}
    conn = _conn()
    conn.on("WHERE (p.sellable OR $2::timestamptz IS NOT NULL)", [{**product, "trip_plan_id": hand, "source_id": "s"}])
    conn.on("v.status IN ('published', 'superseded')", [{"plan_id": hand, "sellable": True}])  # both reads
    resp = _client(conn, m2m).get("/booking/b2b/v1/products", headers=_headers(m2m.token("booking.b2b/read")))
    assert resp.status_code == 200, resp.text
    [item] = resp.json()["items"]
    assert item["awaiting_prices"] is False and item["components"][0]["component_id"] == f"tp:{hand}"


def test_aa1446_a_hand_priced_plan_whose_prices_ended_stays_listed_awaiting_new_prices() -> None:
    """A sellable plan priced from its own versions whose last b2b price ended (no matrix row from today on) stays in
    the feed with its tp: component and awaiting_prices true; the feed asks with today (UTC) and passes it to the
    products read too (the updated_at of the day after the last price)."""
    m2m = LocalM2M()
    ended, priced = "8e000000-0000-4000-8000-000000001446", "8e000000-0000-4000-8000-000000001447"
    now = datetime.now(UTC)
    conn = _conn()
    product = {"source_system": "cis", "sellable": True, "has_fixed_departures": False, "updated_at": now}
    conn.on(
        "WHERE (p.sellable OR $2::timestamptz IS NOT NULL)",
        [
            {**product, "trip_plan_id": ended, "source_id": "src-ended"},
            {**product, "trip_plan_id": priced, "source_id": "src-priced"},
        ],
    )
    conn.on("FROM booking.trip_plans p WHERE p.id = ANY($1::uuid[])", [
        {"plan_id": ended, "sellable": True}, {"plan_id": priced, "sellable": True},
    ])  # fmt: skip
    conn.on("r.valid_to >= $2", [{"plan_id": priced}])
    resp = _client(conn, m2m).get("/booking/b2b/v1/products", headers=_headers(m2m.token("booking.b2b/read")))
    assert resp.status_code == 200, resp.text
    got = {i["tour"]["source_id"]: i for i in resp.json()["items"]}
    assert got["src-ended"]["awaiting_prices"] is True
    assert [c["component_id"] for c in got["src-ended"]["components"]] == [f"tp:{ended}"]
    assert got["src-priced"]["awaiting_prices"] is False
    [still] = conn.sql("r.valid_to >= $2")
    assert sorted(still[0]) == sorted([ended, priced]) and still[1] == now.date()
    [page] = conn.sql("WHERE (p.sellable OR $2::timestamptz IS NOT NULL)")
    assert page[3] == now.date()
