-- id: booking_tour_live_and_retired
-- service: booking
-- compares: no tour is live and retired at the same time in the catalogue the other apps read
-- needs_empty_queue: yes
-- repair: read the lifecycle rows of the tour on /admin/master-content and set the right state again
-- datasets: catalogue
SELECT r.n AS count
FROM (
SELECT count(*) AS n, (array_agg(t.source_id))[1:10] AS source_ids
FROM catalog.v_tour t
JOIN catalog.v_tour_retired r ON r.source_system = t.source_system
AND r.source_id = t.source_id
WHERE r.state IN ('retired','paused')
) r
