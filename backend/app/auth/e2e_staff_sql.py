"""The SQL fragments the Dev-only E2E writer checks share (split out of :mod:`app.auth.e2e_staff`,
:mod:`app.auth.e2e_staff_supply` and :mod:`app.auth.e2e_staff_tours`, which build their statements from them), and the
**reach** of the E2E pricing maker (A10e-13, AA-1471, root ADR 0006a).

**The pilot rehearsal set.** An administrator lists trip plans in ``booking.settings`` ``rehearsal_set``
(:mod:`app.rehearsal_set`). The maker may write components, DMC packages and price versions on a trip plan only when it
is **in reach** (:data:`PLAN_REACH_EXPR`):

- every price source of the plan is the maker's: its components and DMC packages are its marked synthetic supply, no
  price version of anyone else is on it (:data:`VERSIONS_OK`), and its operating DMC is none or synthetic
  (:data:`SOURCES_OK_LITERAL`, the AA-1469 fence: a real price is never replaced and a rehearsal booking never reaches
  a real supplier), and
- the plan is in the rehearsal set, or it is a SYNTHETIC tour already: linked to the maker's supply, with no agency on
  it that CIS does not mark synthetic.

So the set only lifts "nothing prices it yet" and "a real agency used it". Before A10e-13 every tour no agency had used
was open; a tour outside the set that nothing prices is now refused.

This module imports none of the three, so each may import it. Constants only: the maker's address is written into the
statements as a literal (``*_LITERAL``) or bound by the caller (``$2`` / ``$3``). TEMPORARY: removed with the A10 family
at go-live (AA-1054).
"""

from __future__ import annotations

from app.auth.e2e_staff_bodies import SYNTHETIC_SUPPLY_MARK

# A10e-2 (AA-1091, S279): the pricing maker is the CIS A10d address (AA-CIS-App
# api/core/e2e_staff.E2E_CIS_CS_TEST_STAFF_EMAIL) holding the "Pricing team" preset. Same constant as AA-CIS-Infra
# workforce.E2E_DEV_ONLY_TEST_STAFF / E2E_DEV_ONLY_EXTRA_GROUP_SETS.
E2E_PRICING_MAKER_EMAIL = "e2e-cis-cs@e2e-mail.lumiguides.it.com"
MAKER_LITERAL = f"'{E2E_PRICING_MAKER_EMAIL}'"

# A10e-2: a trip plan is synthetic when no agency that CIS does not mark synthetic is tied to it: a quote line on the
# plan (component ``tp:<plan id>``, app.b2b.components), or a hold line, an allotment or a departure fee on one of its
# departures. A plan no agency has used is synthetic (prices are catalogue-wide: the live check withdraws them after).
# A missing view column or a DB error fails closed (the caller answers False). ``{plan}`` = the plan id expression.
_PLAN_AGENCIES = (
    "SELECT q.partner_id FROM booking.b2b_quote_lines ql JOIN booking.b2b_quotes q ON q.id = ql.quote_id"
    " WHERE lower(ql.component_id) = 'tp:' || {plan}::text"
    " UNION ALL SELECT h.partner_id FROM booking.b2b_hold_lines l JOIN booking.b2b_holds h ON h.id = l.hold_id"
    " JOIN booking.departures d ON d.id = l.departure_id WHERE d.trip_plan_id = {plan}"
    " UNION ALL SELECT a.partner_id FROM booking.departure_allotments a"
    " JOIN booking.departures d ON d.id = a.departure_id WHERE d.trip_plan_id = {plan}"
    " UNION ALL SELECT f.partner_id FROM booking.departure_fees f"
    " JOIN booking.departures d ON d.id = f.departure_id WHERE d.trip_plan_id = {plan}"
)
PLAN_SYNTHETIC_EXPR = (
    "NOT EXISTS (SELECT 1 FROM (" + _PLAN_AGENCIES + ") x"  # noqa: S608 — constant fragments
    " LEFT JOIN booking.b2b_partners p ON p.id = x.partner_id"
    " LEFT JOIN catalog.v_tenant_account_v1 t ON t.tenant_id = p.tenant_id"
    " WHERE t.is_synthetic IS NOT TRUE)"
)

# A10e-5: a supplier (alias ``{a}``, its creator's staff row ``{u}``) is the E2E pricing maker's ($3) synthetic one.
MAKERS = "coalesce(lower({u}.email) = $3 AND {a}.company_name LIKE '" + SYNTHETIC_SUPPLY_MARK + "%', false)"
# The hotel ``r`` of the supplier ``s`` is the maker's and every DMC linked to it is too.
ROOM_HOTEL_OK = (
    MAKERS.format(u="su", a="s") + " AND NOT EXISTS (SELECT 1 FROM booking.hotel_supplier_links l"  # noqa: S608 — constant fragments
    " JOIN booking.suppliers ls ON ls.id = l.supplier_id"
    " LEFT JOIN booking.staff_users lu ON lu.cis_user_id = ls.created_by"
    " WHERE l.hotel_id = r.id AND NOT " + MAKERS.format(u="lu", a="ls") + ")"
)

# A10e-12, the trip plan ``tp``; the maker's address is $2 from here on.
MAKER = MAKERS.replace("$3", "$2")
HOTEL_OK = ROOM_HOTEL_OK.replace("$3", "$2")
SUPPLIER_JOIN = " LEFT JOIN booking.staff_users su ON su.cis_user_id = s.created_by"
PACKAGE_OF_TOUR = "ps.service_type = 'package' AND upper(ps.source_id) = upper(tp.source_id)"
# The plan's chosen DMC is none or the maker's synthetic one.
CHOSEN_OK = (
    "(tp.supplier_id IS NULL OR EXISTS (SELECT 1 FROM booking.suppliers s"  # noqa: S608 — constant fragments
    + SUPPLIER_JOIN
    + " WHERE s.id = tp.supplier_id AND "
    + MAKER.format(u="su", a="s")
    + "))"
)
# The plan has a price source: a component or a DMC package of its tour key.
PRICED = (
    "(EXISTS (SELECT 1 FROM booking.trip_plan_components c WHERE c.trip_plan_id = tp.id)"  # noqa: S608 — constant fragments
    " OR EXISTS (SELECT 1 FROM booking.services ps WHERE " + PACKAGE_OF_TOUR + "))"
)
# Every component is a room type of a synthetic hotel all of whose DMCs are synthetic, or a synthetic supplier's
# service.
COMPONENTS_OK = (
    "NOT EXISTS (SELECT 1 FROM booking.trip_plan_components c"  # noqa: S608 — constant fragments
    " LEFT JOIN booking.hotel_room_types rt ON rt.id = c.hotel_room_type_id"
    " LEFT JOIN booking.hotels r ON r.id = rt.hotel_id"
    " LEFT JOIN booking.services sv ON sv.id = c.service_id"
    " LEFT JOIN booking.suppliers s ON s.id = coalesce(r.supplier_id, sv.supplier_id)"
    + SUPPLIER_JOIN
    + " WHERE c.trip_plan_id = tp.id AND NOT ("
    + HOTEL_OK
    + "))"
)
# Every DMC package of the tour key (case ignored) is a synthetic supplier's.
PACKAGES_OK = (
    "NOT EXISTS (SELECT 1 FROM booking.services ps JOIN booking.suppliers s ON s.id = ps.supplier_id"  # noqa: S608 — constant fragments
    + SUPPLIER_JOIN
    + " WHERE "
    + PACKAGE_OF_TOUR
    + " AND NOT "
    + MAKER.format(u="su", a="s")
    + ")"
)
# A10e-13: no hand price of anyone but the maker is on the plan: a version in force, or waiting for its checker. The
# latest approval wins on a date and components switch a tour's versions off, so either write would replace that price.
# A ``cost_sheet`` version (bk-054) counts only when it holds a hand row, as version_matrix.VERSION_ROWS_SQL reads them:
# a recompute stored the hand rows it kept under that source too. An unknown creator is a person.
VERSIONS_OK = (
    "NOT EXISTS (SELECT 1 FROM booking.price_list_versions rv"
    " LEFT JOIN booking.staff_users ru ON ru.cis_user_id = rv.created_by"
    " WHERE rv.trip_plan_id = tp.id AND rv.status IN ('pending', 'published', 'superseded')"
    " AND (rv.source <> 'cost_sheet' OR EXISTS (SELECT 1 FROM booking.price_list_version_rows rr"
    " WHERE rr.version_id = rv.id AND (NOT rr.computed OR rr.overridden)))"
    " AND (lower(ru.email) = $2) IS NOT TRUE)"
)


def literal(fragment: str) -> str:
    """The fragment with the maker's address written in (``$2`` / ``$3`` otherwise bound by the caller)."""
    return fragment.replace("$3", MAKER_LITERAL).replace("$2", MAKER_LITERAL)


# ── A10e-13 (AA-1471): the rehearsal set and the maker's reach, the trip plan ``tp`` ─────────────────────────────────
REHEARSAL_SET_KEY = "rehearsal_set"
IN_SET_EXPR = (
    "EXISTS (SELECT 1 FROM booking.settings rs WHERE rs.key = '"  # noqa: S608 — constant fragments
    + REHEARSAL_SET_KEY
    + "' AND rs.value -> 'plan_ids' ? tp.id::text)"
)
# Every price source of the plan and its operating DMC are none or the maker's (the AA-1469 fence, and VERSIONS_OK).
SOURCES_OK_LITERAL = literal(" AND ".join((CHOSEN_OK, COMPONENTS_OK, PACKAGES_OK, VERSIONS_OK)))
# A SYNTHETIC tour outside the set must be linked to its supply: a package service alone (a rate sheet import makes one
# for any tour key) never opens a tour.
_LINKED = "EXISTS (SELECT 1 FROM booking.trip_plan_components lc WHERE lc.trip_plan_id = tp.id)"
PLAN_REACH_EXPR = (
    "("
    + SOURCES_OK_LITERAL
    + " AND ("
    + IN_SET_EXPR
    + " OR ("
    + PLAN_SYNTHETIC_EXPR.format(plan="tp.id")
    + " AND "
    + _LINKED
    + ")))"
)
# The items a component write names: $1 the distinct room type ids, $2 the distinct service ids; True only when each is
# known and the maker's synthetic supply (a real supplier's item never prices a rehearsal tour).
ITEMS_SYNTHETIC_SQL = (
    "SELECT (SELECT count(*) = cardinality($1::uuid[]) AND coalesce(bool_and("  # noqa: S608 — constant fragments
    + ROOM_HOTEL_OK.replace("$3", MAKER_LITERAL)
    + "), true) FROM booking.hotel_room_types rt JOIN booking.hotels r ON r.id = rt.hotel_id"
    " JOIN booking.suppliers s ON s.id = r.supplier_id" + SUPPLIER_JOIN + " WHERE rt.id = ANY($1::uuid[]))"
    " AND (SELECT count(*) = cardinality($2::uuid[]) AND coalesce(bool_and("
    + MAKERS.format(u="su", a="s").replace("$3", MAKER_LITERAL)
    + "), true) FROM booking.services sv JOIN booking.suppliers s ON s.id = sv.supplier_id"
    + SUPPLIER_JOIN
    + " WHERE sv.id = ANY($2::uuid[])) AS items_synthetic"
)
# The codes a price setup workbook names: $1 hotel, $2 service, $3 supplier codes (distinct); as above.
CODES_SYNTHETIC_SQL = (
    "SELECT (SELECT count(*) = cardinality($1::text[]) AND coalesce(bool_and("  # noqa: S608 — constant fragments
    + ROOM_HOTEL_OK.replace("$3", MAKER_LITERAL)
    + "), true) FROM booking.hotels r JOIN booking.suppliers s ON s.id = r.supplier_id"
    + SUPPLIER_JOIN
    + " WHERE r.code = ANY($1::text[]))"
    " AND (SELECT count(*) = cardinality($2::text[]) AND coalesce(bool_and("
    + MAKERS.format(u="su", a="s").replace("$3", MAKER_LITERAL)
    + "), true) FROM booking.services sv JOIN booking.suppliers s ON s.id = sv.supplier_id"
    + SUPPLIER_JOIN
    + " WHERE sv.code = ANY($2::text[]))"
    " AND (SELECT count(*) = cardinality($3::text[]) AND coalesce(bool_and("
    + MAKERS.format(u="su", a="s").replace("$3", MAKER_LITERAL)
    + "), true) FROM booking.suppliers s"
    + SUPPLIER_JOIN
    + " WHERE s.code = ANY($3::text[])) AS codes_synthetic"
)
