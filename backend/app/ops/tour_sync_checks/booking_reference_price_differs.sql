-- id: booking_reference_price_differs
-- service: booking
-- compares: the reference price Booking shows equals the one of CIS
-- needs_empty_queue: yes
-- repair: wait for the 15-minute catalogue sync of Booking, then plan again
-- datasets: Booking trip plans and prices
SELECT r.bad AS count
FROM (
SELECT count(*) AS bad, (array_agg(p.source_id ORDER BY p.source_id))[1:10] AS examples
FROM booking.trip_plans p
JOIN catalog.v_tour_price_reference_v2 r ON r.source_system = p.source_system
AND r.source_id = p.source_id
WHERE p.source_system = 'cis'
AND (p.reference_price_raw IS DISTINCT
FROM NULLIF(left(btrim(regexp_replace(COALESCE(r.price_raw, ''), '\s+', ' ', 'g')), 500), '') OR (r.reference_status = 'needs_review'
AND p.reference_amount IS NOT NULL) OR (r.reference_status IN ('confirmed', 'parsed')
AND COALESCE(r.reference_basis, 'per_person') IN ('per_person', 'from')
AND r.reference_amount > 0
AND (p.reference_amount IS DISTINCT
FROM r.reference_amount OR upper(btrim(p.reference_currency)) IS DISTINCT
FROM upper(btrim(r.reference_currency)))))
) r
