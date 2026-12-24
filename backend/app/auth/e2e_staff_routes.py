"""The routes the Dev-only E2E writers name (root ADR 0006a A10e..A10g), split out of :mod:`app.auth.e2e_staff`.

Constants only: each is one ``(METHOD, route template)`` or a tuple of them. A name here allows nothing by itself:
:mod:`app.auth.e2e_staff` decides which identity may send which write (``E2E_WRITERS``), with which body and grant, and
on which records, and it re-exports every public name, so callers and tests keep reading them there. Imports nothing.

TEMPORARY: removed with the A10 family at go-live (AA-1054), with :mod:`app.auth.e2e_staff`.
"""

from __future__ import annotations

SUPPLIER_REQUEST = ("POST", "/booking/supplier-bookings/{booking_id}/request")
SUPPLIER_CONFIRM = ("POST", "/booking/supplier-bookings/{booking_id}/confirm")
PAYMENT_RECORD = ("POST", "/booking/agency-invoices/{ref}/payments")
PAYMENT_APPROVE = ("POST", "/booking/agency-payments/{payment_id}/approve")
PAYMENT_REJECT = ("POST", "/booking/agency-payments/{payment_id}/reject")
# AA-1087 S278 l18 (root ADR 0006a A10e-1): AA cancels a synthetic departure, so the agency CRM opens its
# aa_cancel_case (crm-13). Body exactly BODY_RULES[DEPARTURE_CANCEL]; trip_plan.write for that request only.
DEPARTURE_CANCEL = ("PATCH", "/booking/catalog/departures/{departure_id}")

# A10e-2 (AA-1091 S279): the AA-1091 pricing steps on synthetic trip plans (root ADR 0006a A10e-2).
PLAN_COMPONENTS = ("PUT", "/booking/catalog/trip-plans/{source_id}/components")
PRICE_IMPORT = ("POST", "/booking/catalog/price-import")
PRICE_WORKBENCH_ACTION = ("POST", "/booking/catalog/price-workbench/actions")
_VERSION = "/booking/catalog/price-versions/{version_id}"
PRICE_VERSION_SAVE = ("PUT", _VERSION)
PRICE_VERSION_SUBMIT = ("POST", f"{_VERSION}/submit")
PRICE_VERSION_APPROVE = ("POST", f"{_VERSION}/approve")
PRICE_VERSION_REJECT = ("POST", f"{_VERSION}/reject")
PRICE_VERSION_WITHDRAW = ("POST", f"{_VERSION}/withdraw")
PRICE_VERSION_APPROVE_BATCH = ("POST", "/booking/catalog/price-versions/approve-batch")  # A10e-10 (+ e2e_staff_pricing)
PRICE_VERSION_SUBMIT_IMPORT = ("POST", f"{_VERSION}/submit-import-file")  # A10e-10
# A10e-11 (AA-1446 S316): a new draft of a synthetic plan, and "Repeat for next year" of the maker's own version.
PRICE_VERSION_CREATE = ("POST", "/booking/catalog/trip-plans/{source_id}/price-versions")
PRICE_VERSION_REPEAT = ("POST", f"{_VERSION}/repeat")
# The decisions both pricing identities may send (the service refuses the maker's own: 403 maker_checker).
PRICE_DECISIONS = (PRICE_VERSION_APPROVE, PRICE_VERSION_REJECT, PRICE_VERSION_WITHDRAW, PRICE_VERSION_APPROVE_BATCH)

# A10e-3 (AA-1091 S280): the synthetic supply the live check prices from (root ADR 0006a A10e-3).
SUPPLIER_CREATE = ("POST", "/booking/suppliers")
SUPPLIER_DEACTIVATE = ("POST", "/booking/suppliers/{supplier_ref}/deactivate")
RATE_SHEET_IMPORT = ("POST", "/booking/suppliers/{supplier_ref}/rate-sheets")
# A10e-4 (AA-1151 S289): the activity catalogue of the maker's synthetic supplier (+ e2e_staff_supply).
ACTIVITY_SHEET_IMPORT = ("POST", "/booking/suppliers/{supplier_ref}/activity-sheets")
CONTRACT_STATUS = ("PATCH", "/booking/contracts/{contract_id}")
HOTEL_CREATE = ("POST", "/booking/hotels")
HOTEL_DEACTIVATE = ("POST", "/booking/hotels/{hotel_ref}/deactivate")
ROOM_TYPE_CREATE = ("POST", "/booking/hotels/{hotel_ref}/room-types")
SERVICE_CREATE = ("POST", "/booking/services")
SERVICE_DEACTIVATE = ("POST", "/booking/services/{service_ref}/deactivate")
# A10g (AA-1155 T5): approvals a service checks inside a route gated by a write capability (the approve probes of the
# custom-role maker; app.suppliers.service, app.supply.records, app.supply.restrictions).
SUPPLIER_ACTIVATE = ("POST", "/booking/suppliers/{supplier_ref}/activate")
HOTEL_ACTIVATE = ("POST", "/booking/hotels/{hotel_ref}/activate")
SERVICE_ACTIVATE = ("POST", "/booking/services/{service_ref}/activate")
STOP_SALE_DECISION = ("POST", "/booking/supply/stop-sales/{restriction_id}/decision")
# AA-1158 part 2: approve / reject of a supplier bank account (route gate supply.read, the service checks the approval).
SUPPLIER_BANK_DECISION = ("POST", "/booking/supplier-bank-accounts/{account_id}/decision")
# A10e-5 (AA-1153 S289): a second synthetic DMC for the synthetic hotel, and the desk entry that quotes it.
HOTEL_SUPPLIER_LINK = ("POST", "/booking/hotels/{hotel_ref}/suppliers")
DESK_ENTRY = ("POST", "/booking/b2b-desk/entries")
# A10e-6 (AA-1175 / AA-1158 S290): Pricing > Policy decisions of the owner's band changes; synthetic supplier bills.
POLICY_APPROVE = ("POST", "/booking/pricing/policy/{version_id}/approve")
POLICY_REJECT = ("POST", "/booking/pricing/policy/{version_id}/reject")
BILL_CREATE = ("POST", "/booking/supplier-bills")
BILL_APPROVE = ("POST", "/booking/supplier-bills/{bill}/approve")
# A10e-14 (AA-1364 S321): the "supplier bill paid, then close" proof. The finance maker records the payout of a synthetic
# bill (payout.write for that request only); the finance checker closes a synthetic agency's completed trip case.
BILL_PAYOUT = ("POST", "/booking/supplier-bills/{bill}/payouts")
CASE_CLOSE = ("POST", "/booking/trip-cases/{case_ref}/close")
# A10e-7 (S305): a supplier's answer to a booking request (synthetic supplier and synthetic agency only).
SUPPLIER_REQUEST_ANSWER = ("POST", "/booking/b2b-desk/supplier-requests/{ref}/answer")
SUPPLIER_REQUEST_WITHDRAW = ("POST", "/booking/b2b-desk/supplier-requests/{ref}/withdraw")  # A10e-8 (S306)
SUPPLIER_REQUEST_DESK = (SUPPLIER_REQUEST_ANSWER, SUPPLIER_REQUEST_WITHDRAW)  # the staff identity's desk writes
QUICK_ADD = ("POST", "/booking/suppliers/quick-add")  # A10e-9 (AA-1381 S307): a marked pending DMC + its open draft
PACKAGE_PRICE = ("POST", "/booking/suppliers/{supplier_ref}/package-price")  # A10e-9: its synthetic DMC, synthetic tour
# A10e-12 (AA-1457 S318): a SYNTHETIC tour's DMC and hotel choices, and a synthetic agency's overrides for one tour.
TOUR_DMCS = ("PUT", "/booking/pricing/tour-dmcs/{source_id}")
TOUR_HOTELS = ("PUT", "/booking/pricing/tour-hotels/{source_id}")
TOUR_NIGHT_HOTEL = ("PUT", "/booking/pricing/tour-hotels/{source_id}/nights/{night_no}")
PARTNER_DMC_DISPLAY = ("PUT", "/booking/pricing/partner-dmc-display")
PARTNER_HOTEL_DISPLAY = ("PUT", "/booking/pricing/partner-hotel-display")
PARTNER_DMC_REMOVE = ("DELETE", "/booking/pricing/partner-dmc-display/{override_id}")
PARTNER_HOTEL_REMOVE = ("DELETE", "/booking/pricing/partner-hotel-display/{override_id}")
TOUR_CHOICE_REMOVALS = (("DELETE", TOUR_NIGHT_HOTEL[1]), PARTNER_DMC_REMOVE, PARTNER_HOTEL_REMOVE)  # AA-1455
_TOUR_CHOICE_SETS = (TOUR_DMCS, TOUR_HOTELS, TOUR_NIGHT_HOTEL, PARTNER_DMC_DISPLAY, PARTNER_HOTEL_DISPLAY)
TOUR_CHOICES = (*_TOUR_CHOICE_SETS, *TOUR_CHOICE_REMOVALS)
