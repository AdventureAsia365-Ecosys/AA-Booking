-- id: booking_hotel_assignment_off_itinerary
-- service: booking
-- compares: no hotel AA assigned to a tour night in Booking sits on a night the tour no longer has, or at another destination than the night sleeps
-- needs_empty_queue: yes
-- repair: let the next Booking trip plan sync run (it drops such nights), or remove the night's hotel in Price setup
-- datasets: Booking trip plans and prices
SELECT r.bad AS count
FROM (
SELECT count(*) AS bad, (array_agg(p.source_id ORDER BY p.source_id))[1:10] AS examples
FROM booking.trip_plan_hotel_assignments a
JOIN booking.trip_plans p ON p.id = a.trip_plan_id
JOIN booking.hotels h ON h.id = a.hotel_id
JOIN catalog.v_tour t ON t.source_system = p.source_system
AND t.source_id = p.source_id
WHERE (t.duration_days IS NOT NULL
AND a.night_no >= t.duration_days)
OR EXISTS (SELECT 1
FROM catalog.v_tour_day_route d
WHERE d.tour_id = t.tour_id
AND d.day_index = a.night_no
AND d.overnight_destination_id IS NOT NULL
AND d.overnight_destination_id IS DISTINCT FROM h.destination_id)
) r
