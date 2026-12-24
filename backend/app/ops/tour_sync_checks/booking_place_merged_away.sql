-- id: booking_place_merged_away
-- service: booking
-- compares: no Booking hotel, service, add-on offer or supplier points at a place CIS merged into another
-- needs_empty_queue: yes
-- repair: open the record in Booking and pick the place again
-- datasets: Booking trip plans and prices
SELECT r.n AS count
FROM (
SELECT sum(c)::bigint AS n, jsonb_object_agg(t, c) AS by_table
FROM (SELECT 'addon_offer_places' AS t, count(*) AS c
FROM booking.addon_offer_places x
JOIN catalog.v_destination_redirect r ON r.destination_id = x.destination_id
UNION ALL SELECT 'hotels', count(*)
FROM booking.hotels x
JOIN catalog.v_destination_redirect r ON r.destination_id = x.destination_id
UNION ALL SELECT 'services', count(*)
FROM booking.services x
JOIN catalog.v_destination_redirect r ON r.destination_id = x.destination_id
UNION ALL SELECT 'suppliers', count(*)
FROM booking.suppliers x
JOIN catalog.v_destination_redirect r ON r.destination_id = x.destination_id
UNION ALL SELECT 'destination_profiles', count(*)
FROM booking.destination_profiles x
JOIN catalog.v_destination_redirect r ON r.destination_id = x.destination_id
UNION ALL SELECT 'season_calendars', count(*)
FROM booking.season_calendars x
JOIN catalog.v_destination_redirect r ON r.destination_id = x.destination_id) q
) r
