-- id: booking_night_mark_after_the_last_day
-- service: booking
-- compares: no "no hotel" mark in Booking sits on a night the tour no longer has
-- needs_empty_queue: yes
-- repair: open the tour in Price setup and remove the mark
-- datasets: Booking trip plans and prices
SELECT r.bad AS count
FROM (
SELECT count(*) AS bad, (array_agg(p.source_id ORDER BY p.source_id))[1:10] AS examples
FROM booking.trip_plans p
JOIN catalog.v_tour t ON t.source_system = p.source_system
AND t.source_id = p.source_id
WHERE t.duration_days IS NOT NULL
AND (EXISTS (SELECT 1
FROM unnest(p.no_hotel_nights) AS n
WHERE n >= t.duration_days) OR EXISTS (SELECT 1
FROM booking.trip_plan_operable_overrides o
CROSS JOIN LATERAL unnest(o.findings) AS f
WHERE o.trip_plan_id = p.id
AND o.revoked_at IS NULL
AND o.expires_at > now()
AND f ~ '^N1:night:[0-9]+$'
AND substring(f
FROM '[0-9]+$')::int >= t.duration_days))
) r
