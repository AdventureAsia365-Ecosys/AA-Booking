-- id: booking_live_tour_without_days
-- service: booking
-- compares: every live tour longer than one day has readable days in the catalogue
-- needs_empty_queue: yes
-- repair: the itinerary has no readable day headings: fix the page text (Review Queue), then publish it again
-- datasets: catalogue
SELECT r.n AS count
FROM (
SELECT count(*) AS n, (array_agg(t.source_id))[1:10] AS source_ids FROM catalog.v_tour t WHERE t.duration_days > 1
AND NOT EXISTS (SELECT 1 FROM catalog.v_tour_day d WHERE d.source_system = t.source_system AND d.source_id =
t.source_id)
) r
