-- id: booking_live_tour_without_plan
-- service: booking
-- compares: Booking has a trip plan for every live tour
-- needs_empty_queue: yes
-- repair: wait for the 15-minute catalogue sync of Booking; still missing: read its last run on /booking jobs
-- datasets: Booking trip plans and prices
SELECT r.bad AS count
FROM (
SELECT count(*) AS bad, (array_agg(t.source_id ORDER BY t.source_id))[1:10] AS examples
FROM catalog.v_tour t
WHERE t.source_system = 'cis'
AND NOT EXISTS (SELECT 1
FROM booking.trip_plans p
WHERE p.source_system = 'cis'
AND p.source_id = t.source_id)
) r
