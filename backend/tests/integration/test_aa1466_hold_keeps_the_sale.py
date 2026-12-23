"""AA-1466 (bk-107) end to end on a real PostgreSQL (role ``booking``): a sale cannot change under a hold.

One tour run by two DMCs, each with its published package (the AA-1447 fixtures), and one agency:

- the quote line keeps the DMC of the option that priced it (``b2b_quote_lines.operating_supplier_id``);
- before a hold, an option AA withdrew is not priced: the re-quote answers 201 with the line in ``lines_to_repick``
  (the options the agency may pick now, with the line's price at each, never a DMC's identity), the other line of the
  quote is priced as usual, and a hold of the older quote priced at that option is 409 ``price_option_withdrawn``;
- while the agency holds the tour, staff cannot change its chosen DMC (409 ``dmc_change_blocked_by_hold``) nor its
  operating DMC; once the hold is released they can;
- the hold and the confirm run N1-N3 again: an operating DMC that is no longer active refuses both (409
  ``not_operable``, the line named, no supplier code);
- a line priced by the second DMC's option is judged on that DMC: the tour's default DMC going inactive does not stop
  its hold, the second DMC going inactive refuses its confirm.

All names are invented."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.b2b import dmc_choice, sale_dmc
from app.errors import Conflict
from tests.integration.test_aa1360_package_rates import (  # noqa: F401 — fixtures used by name
    FIXTURES,
    _m2m,
    _ok,
    _staff,
    admin,
    client,
    dmc,
    dmc_b,
    plan,
    rules,
)
from tests.integration.test_aa1447_multi_dmc import two_dmcs  # noqa: F401 — fixture used by name
from tests.integration.test_bk020_b2b import ADMIN, DAY1, SOURCE_ID, TODAY
from tests.staff_tokens import LocalCis, LocalM2M

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Any]
TOURS = f"/pricing/tour-dmcs/{SOURCE_ID}"


@pytest_asyncio.fixture
async def restore(admin: asyncpg.Connection, two_dmcs: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:  # noqa: F811
    """Puts the tour's operating DMC and the DMCs' status back after the test."""
    try:
        yield two_dmcs
    finally:
        async with admin.transaction():
            await admin.execute("SET LOCAL ROLE bk_owner")
            await admin.execute(
                "UPDATE booking.trip_plans SET supplier_id = NULL WHERE id = $1::uuid", two_dmcs["plan"]
            )
            await admin.execute(
                "UPDATE booking.suppliers SET status = 'active' WHERE id = ANY($1::uuid[])",
                [two_dmcs["a"], two_dmcs["b"]],
            )


def _line(plan_id: str, ref: str, option: str | None) -> dict[str, Any]:
    line: dict[str, Any] = {"line_ref": ref, "component_id": f"tp:{plan_id}", "service_date": DAY1, "pax": {"adult": 2}}
    if option is not None:
        line["price_option_ref"] = option
    return line


async def _quote(c: httpx.AsyncClient, m2m: LocalM2M, ref: str, lines: list[dict[str, Any]]) -> httpx.Response:
    body = {"proposal_ref": ref, "proposal_version": 1, "currency": "USD", "lines": lines}
    return await c.post("/b2b/v1/quotes", json=body, headers=_m2m(m2m))


async def _hold(c: httpx.AsyncClient, m2m: LocalM2M, quote: dict[str, Any], ref: str) -> httpx.Response:
    body = {"quote_id": quote["quote_id"], "price_hash": quote["price_hash"], "proposal_ref": ref,
            "proposal_version": 1}  # fmt: skip
    return await c.post("/b2b/v1/holds", json=body, headers=_m2m(m2m, f"{ref}-hold-key"))


async def _stored_dmc(admin: asyncpg.Connection, quote_id: str) -> list[str | None]:  # noqa: F811
    rows = await admin.fetch(
        "SELECT operating_supplier_id::text AS dmc FROM booking.b2b_quote_lines WHERE quote_id = $1::uuid"
        " ORDER BY line_no",
        quote_id,
    )
    return [r["dmc"] for r in rows]


async def test_a_withdrawn_option_waits_for_a_new_pick(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    restore: dict[str, Any],
) -> None:
    c, cis, m2m, _ = client
    plan_id, a, b = restore["plan"], restore["a"], restore["b"]
    ref_a, ref_b = dmc_choice.option_ref(plan_id, a), dmc_choice.option_ref(plan_id, b)
    await _ok(await c.put(TOURS, json={"dmc_display": "all"}, headers=_staff(cis, ADMIN)))

    # The agency picks the second DMC's price: the line keeps that DMC.
    picked = await _ok(await _quote(c, m2m, "AA1466-1", [_line(plan_id, "tour", ref_b)]), 201)
    assert await _stored_dmc(admin, picked["quote_id"]) == [b]
    assert "lines_to_repick" not in picked or picked["lines_to_repick"] is None

    # AA shows the chosen DMC only again: the second DMC's option is withdrawn for this agency.
    await _ok(await c.put(TOURS, json={"dmc_display": "one"}, headers=_staff(cis, ADMIN)))
    again = await _quote(c, m2m, "AA1466-2", [_line(plan_id, "tour", ref_b), _line(plan_id, "other", None)])
    body = await _ok(again, 201)  # never a 422 for the whole quote
    assert [line["line_ref"] for line in body["lines"]] == ["other"]  # the other line keeps working
    other_price = body["lines"][0]["b2b_price"]
    (waiting,) = body["lines_to_repick"]
    assert (waiting["line_ref"], waiting["reason"]) == ("tour", "price_option_withdrawn")
    # the options the agency may pick now, the line priced at each (the same party and day as the other line)
    assert waiting["price_options"] == [{"price_option_ref": ref_a, "default": True, "b2b_price": other_price}]
    assert body["total_b2b_price"] == other_price  # no price switch: the waiting line is not priced
    assert a not in again.text and b not in again.text  # never the DMC's identity

    # A hold of the older quote, priced at the withdrawn option, is refused (the price never switches by itself).
    refused = await _hold(c, m2m, picked, "AA1466-1")
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"] == "price_option_withdrawn" and refused.json()["line_refs"] == ["tour"]

    # An unknown ref is still the 422 it always was.
    unknown = await _quote(c, m2m, "AA1466-3", [_line(plan_id, "tour", "opt_00000000000000000000")])
    assert unknown.status_code == 422 and unknown.json()["error"] == "invalid"

    # A quote whose every line waits holds nothing.
    only = await _ok(await _quote(c, m2m, "AA1466-4", [_line(plan_id, "tour", ref_b)]), 201)
    assert only["lines"] == [] and only["lines_to_repick"][0]["line_ref"] == "tour"
    empty = await _hold(c, m2m, only, "AA1466-4")
    assert empty.status_code == 422 and empty.json()["error"] == "invalid"


async def test_no_dmc_change_under_a_hold(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    restore: dict[str, Any],
) -> None:
    c, cis, m2m, _ = client
    plan_id, a, b = restore["plan"], restore["a"], restore["b"]
    await admin.execute("UPDATE booking.trip_plans SET supplier_id = $2::uuid WHERE id = $1::uuid", plan_id, a)
    quote = await _ok(await _quote(c, m2m, "AA1466-H", [_line(plan_id, "tour", None)]), 201)
    assert await _stored_dmc(admin, quote["quote_id"]) == [a]
    hold = await _ok(await _hold(c, m2m, quote, "AA1466-H"), 201)

    # The chosen DMC (DMCs panel) cannot change while the agency holds the tour.
    blocked = await c.put(TOURS, json={"dmc_display": "one", "supplier_id": b}, headers=_staff(cis, ADMIN))
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["detail"] == "dmc_change_blocked_by_hold" and blocked.json()["hold_ids"] == [hold["hold_id"]]
    # Nor the tour's operating DMC (to another DMC or to none); a first DMC on a tour without one would pass.
    with pytest.raises(Conflict):
        await sale_dmc.guard_change(admin, plan_id, a, b, TODAY)
    with pytest.raises(Conflict):
        await sale_dmc.guard_change(admin, plan_id, a, None, TODAY)
    await sale_dmc.guard_change(admin, plan_id, None, b, TODAY)

    # Released: the change goes through.
    released = await c.delete(f"/b2b/v1/holds/{hold['hold_id']}", headers=_m2m(m2m))
    assert released.status_code in (200, 204), released.text
    await _ok(await c.put(TOURS, json={"dmc_display": "one", "supplier_id": b}, headers=_staff(cis, ADMIN)))
    await sale_dmc.guard_change(admin, plan_id, a, b, TODAY)


async def test_hold_and_confirm_run_n1_n3_again(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    restore: dict[str, Any],
) -> None:
    c, _cis, m2m, _ = client
    plan_id, a = restore["plan"], restore["a"]
    await admin.execute("UPDATE booking.trip_plans SET supplier_id = $2::uuid WHERE id = $1::uuid", plan_id, a)
    code = await admin.fetchval("SELECT code FROM booking.suppliers WHERE id = $1::uuid", a)

    # The operating DMC is suspended after the quote: the hold is refused, naming the line, never the DMC.
    quote = await _ok(await _quote(c, m2m, "AA1466-N", [_line(plan_id, "tour", None)]), 201)
    await admin.execute("UPDATE booking.suppliers SET status = 'inactive' WHERE id = $1::uuid", a)
    refused = await _hold(c, m2m, quote, "AA1466-N")
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"] == "not_operable" and refused.json()["line_refs"] == ["tour"]
    assert code not in refused.text

    # Active again: the hold goes through; suspended before the confirm: the confirm is refused too.
    await admin.execute("UPDATE booking.suppliers SET status = 'active' WHERE id = $1::uuid", a)
    hold = await _ok(await _hold(c, m2m, quote, "AA1466-N"), 201)
    await admin.execute("UPDATE booking.suppliers SET status = 'inactive' WHERE id = $1::uuid", a)
    confirm = await c.post(
        f"/b2b/v1/holds/{hold['hold_id']}/confirm", json={"price_hash": quote["price_hash"]},
        headers=_m2m(m2m, "AA1466-N-confirm"),
    )  # fmt: skip
    assert confirm.status_code == 409, confirm.text
    assert confirm.json()["error"] == "not_operable" and code not in confirm.text
    status = await admin.fetchval("SELECT status FROM booking.b2b_holds WHERE id = $1::uuid", hold["hold_id"])
    assert status == "active"  # nothing booked


async def test_a_line_on_another_dmcs_option_is_judged_on_that_dmc(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    restore: dict[str, Any],
) -> None:
    c, cis, m2m, _ = client
    plan_id, a, b = restore["plan"], restore["a"], restore["b"]
    await admin.execute("UPDATE booking.trip_plans SET supplier_id = $2::uuid WHERE id = $1::uuid", plan_id, a)
    await _ok(await c.put(TOURS, json={"dmc_display": "all"}, headers=_staff(cis, ADMIN)))
    code = await admin.fetchval("SELECT code FROM booking.suppliers WHERE id = $1::uuid", b)
    picked = await _ok(
        await _quote(c, m2m, "AA1466-B", [_line(plan_id, "tour", dmc_choice.option_ref(plan_id, b))]), 201
    )
    assert await _stored_dmc(admin, picked["quote_id"]) == [b]

    # The tour's default DMC stops: the line sold by the second DMC is still held.
    await admin.execute("UPDATE booking.suppliers SET status = 'inactive' WHERE id = $1::uuid", a)
    hold = await _ok(await _hold(c, m2m, picked, "AA1466-B"), 201)

    # The second DMC stops before the confirm: the confirm is refused, naming the line, never the DMC.
    await admin.execute("UPDATE booking.suppliers SET status = 'active' WHERE id = $1::uuid", a)
    await admin.execute("UPDATE booking.suppliers SET status = 'inactive' WHERE id = $1::uuid", b)
    confirm = await c.post(
        f"/b2b/v1/holds/{hold['hold_id']}/confirm", json={"price_hash": picked["price_hash"]},
        headers=_m2m(m2m, "AA1466-B-confirm"),
    )  # fmt: skip
    assert confirm.status_code == 409, confirm.text
    assert confirm.json()["error"] == "not_operable" and confirm.json()["line_refs"] == ["tour"]
    assert code not in confirm.text and b not in confirm.text
    status = await admin.fetchval("SELECT status FROM booking.b2b_holds WHERE id = $1::uuid", hold["hold_id"])
    assert status == "active"  # nothing booked
