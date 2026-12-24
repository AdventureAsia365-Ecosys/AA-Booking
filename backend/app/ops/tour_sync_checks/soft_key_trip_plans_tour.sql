-- id: soft_key_trip_plans_tour
-- service: booking
-- compares: every Booking trip plan names a tour key that CIS serves or has retired (no orphan plan)
-- needs_empty_queue: yes
-- repair: an orphan plan names a tour CIS never served or deleted: find the key on the Booking trip plan list and ask the tech lead whether to retire the plan
-- gate: no
-- datasets: Booking trip plans and prices
-- generated: app/ops/soft_keys.py from docs/contracts/rules/soft-keys.v1.json; do not edit, regenerate
SELECT count(*) AS count
FROM booking.trip_plans s
WHERE s.source_system IS NOT NULL
AND s.source_id IS NOT NULL
AND NOT EXISTS (SELECT 1 FROM catalog.v_tour t0 WHERE t0.source_system = s.source_system AND t0.source_id = s.source_id)
AND NOT EXISTS (SELECT 1 FROM catalog.v_tour_retired t1 WHERE t1.source_system = s.source_system AND t1.source_id = s.source_id)
