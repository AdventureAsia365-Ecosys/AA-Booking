-- id: soft_key_trip_case_legs_tour
-- service: booking
-- compares: every keyed trip case leg names a tour key that CIS serves or has retired (no orphan leg)
-- needs_empty_queue: yes
-- repair: an orphan leg names a tour CIS never served or deleted: open the trip case and ask the tech lead which tour the leg means
-- gate: no
-- generated: app/ops/soft_keys.py from docs/contracts/rules/soft-keys.v1.json; do not edit, regenerate
SELECT count(*) AS count
FROM booking.trip_case_legs s
WHERE s.source_system IS NOT NULL
AND s.source_id IS NOT NULL
AND NOT EXISTS (SELECT 1 FROM catalog.v_tour t0 WHERE t0.source_system = s.source_system AND t0.source_id = s.source_id)
AND NOT EXISTS (SELECT 1 FROM catalog.v_tour_retired t1 WHERE t1.source_system = s.source_system AND t1.source_id = s.source_id)
