"""Clean-up shared by the bk-010 integration tests (hotels, room types, services, supplier rates).

Rates of a published contract are fixed and sent / approved version items are locked by triggers, and role
``booking`` may not delete hotels or services at all. The owner of the tables (the live owner of schema booking:
``aa_cis_admin`` before bk-014, ``bk_owner`` after it, X1) switches the user triggers off for the clean-up only,
inside one transaction, so the next test module (bk-008 deletes every supplier and contract) starts from tables with
no bk-010 rows pointing at them.
"""

from __future__ import annotations

import asyncpg

TRIGGERED = ("booking.version_item_costs", "booking.trip_case_version_itinerary", "booking.supplier_rates")


async def purge_supply(conn: asyncpg.Connection) -> None:
    async with conn.transaction():
        owner = await conn.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'booking'")
        if owner != await conn.fetchval("SELECT current_user"):
            await conn.execute(f'SET LOCAL ROLE "{owner}"')
        # bk-026 (AA-682): supplier bookings point at suppliers, room types, services, cases and version items.
        if await conn.fetchval("SELECT to_regclass('booking.supplier_bookings') IS NOT NULL"):
            await conn.execute("UPDATE booking.supplier_bookings SET voucher_file_id = NULL")
            await conn.execute("DELETE FROM booking.ops_files")
            await conn.execute("DELETE FROM booking.supplier_bookings")
        # bk-100 (AA-1430): DMC list import changes point at suppliers (the app never deletes them).
        if await conn.fetchval("SELECT to_regclass('booking.supplier_import_changes') IS NOT NULL"):
            await conn.execute("DELETE FROM booking.supplier_import_changes")
            await conn.execute("DELETE FROM booking.supplier_import_batches")
        # bk-060 (AA-1145): restrictions (stop-sales are never deleted by the app) and contract terms (draft only).
        # bk-068 (AA-1151): add-on offers point at services (never deleted by the app) and their places at offers.
        extra = [
            t
            for t in (
                "booking.supply_restrictions",
                "booking.supplier_contract_terms",
                "booking.addon_offer_places",
                "booking.addon_offers",
            )
            if await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", t)
        ]
        for table in (*TRIGGERED, *extra):
            await conn.execute(f"ALTER TABLE {table} DISABLE TRIGGER USER")
        for table in extra:
            await conn.execute(f"DELETE FROM {table}")
        await conn.execute(
            "UPDATE booking.version_item_costs SET supplier_rate_id = NULL WHERE supplier_rate_id IS NOT NULL"
        )
        await conn.execute(
            "UPDATE booking.trip_case_version_itinerary SET hotel_room_type_id = NULL, service_id = NULL"
            " WHERE hotel_room_type_id IS NOT NULL OR service_id IS NOT NULL"
        )
        await conn.execute("DELETE FROM booking.supplier_rates")
        for table in (*TRIGGERED, *extra):
            await conn.execute(f"ALTER TABLE {table} ENABLE TRIGGER USER")
        # bk-032 (AA-996): a trip plan may name its supplier; the modules that delete every supplier start clean.
        if await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM information_schema.columns"
            " WHERE table_schema = 'booking' AND table_name = 'trip_plans' AND column_name = 'supplier_id')"
        ):
            await conn.execute("UPDATE booking.trip_plans SET supplier_id = NULL WHERE supplier_id IS NOT NULL")
        # bk-019 (AA-972): plan components point at room types and services.
        await conn.execute("DELETE FROM booking.trip_plan_components")
        # bk-023 (AA-835): supplier photos name a hotel or a service (no FK, so they would outlive them).
        await conn.execute("DELETE FROM booking.entity_media")
        await conn.execute("DELETE FROM booking.hotel_room_types")
        await conn.execute("DELETE FROM booking.hotels")
        await conn.execute("DELETE FROM booking.services")
