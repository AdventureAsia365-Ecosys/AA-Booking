-- id: booking_service_after_the_last_day
-- service: booking
-- compares: no hotel or service in Booking sits on a day the tour no longer has
-- needs_empty_queue: yes
-- repair: open the tour in Price setup, remove or move the service, then send the price for approval again
-- datasets: Booking trip plans and prices
SELECT r.bad AS count
FROM (
SELECT count(DISTINCT p.id) AS bad, (array_agg(DISTINCT p.source_id))[1:10] AS examples FROM
booking.trip_plan_components c JOIN booking.trip_plans p ON p.id = c.trip_plan_id JOIN catalog.v_tour t ON
t.source_system = p.source_system AND t.source_id = p.source_id WHERE t.duration_days IS NOT NULL AND c.day_no >
t.duration_days
) r
